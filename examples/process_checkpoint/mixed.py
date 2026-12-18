import ctypes as c
import gc
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import card

name, dev = sys.argv[1], int(sys.argv[2])
out = Path(name)
out.mkdir()
identity = (os.getpid(), Path("/proc/self/stat").read_text().split()[21])


def sample(tag):
    assert identity == (os.getpid(), Path("/proc/self/stat").read_text().split()[21])
    raw = subprocess.check_output(["npu-smi", "info"], text=True)
    (out / (tag + ".txt")).write_text(raw)
    m = card.usage(raw)
    print(
        "sample",
        tag,
        identity,
        m,
        next(
            x
            for x in Path("/proc/self/status").read_text().splitlines()
            if x.startswith("VmRSS")
        ),
    )
    return m


baseline = [sample("idle" + str(i)) for i in range(3)][-1]
import torch
import torch_npu
from vllm_ascend.device_allocator.camem import CaMemAllocator

torch.npu.set_device(dev)
lib = c.CDLL("./libcheckpoint.so")
lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]
lib.ckpt_saved_bytes.restype = c.c_uint64


def checked(f, *args):
    start = time.monotonic()
    ret = f(*args)
    print(f.__name__, ret, round(time.monotonic() - start, 4))
    if ret:
        raise RuntimeError(ret)


checked(lib.ckpt_start, dev)
manager = CaMemAllocator.get_instance()
alloc = torch.npu.memory.NPUPluggableAllocator(
    os.path.abspath("libcheckpoint.so"), "ckpt_alloc", "ckpt_free"
)
pool = torch.npu.memory.MemPool(alloc._allocator)
host = torch.randint(0, 256, (64 << 20,), dtype=torch.uint8)
with torch.npu.memory.use_mem_pool(pool):
    carry = host.npu()
with manager.use_memory_pool("weights"):
    weights = host.npu()
with manager.use_memory_pool("kv_cache"):
    kv = torch.full_like(weights, 72)
pointers = [t.data_ptr() for t in (carry, weights, kv)]
print("pointers", pointers)


def digest(t):
    return hashlib.sha256(t.cpu().numpy()).hexdigest()


def asleep(tag):
    records = [d for d in manager.pointer_to_data.values() if d.tag == tag]
    assert records
    return all(d.is_asleep for d in records)


for level in (1, 2):
    weights[0] = int(host[0].item()) ^ 31
    before = digest(weights)
    torch.npu.synchronize()
    sample(f"active{level}")
    manager.sleep(("weights",) if level == 1 else ())
    assert asleep("weights") and asleep("kv_cache")
    for data in manager.pointer_to_data.values():
        if data.cpu_backup_tensor is not None:
            # A host registration belongs to the device context being closed.
            manager._release_cpu_backup(data.cpu_backup_tensor)
    gc.collect()
    torch.npu.empty_cache()
    checked(lib.ckpt_backup, 256 << 20)
    print("driver bytes", lib.ckpt_saved_bytes())
    assert 64 << 20 <= lib.ckpt_saved_bytes() < 80 << 20
    checked(lib.ckpt_release)
    t = time.monotonic()
    for dt in (0, 3, 10):
        if dt:
            time.sleep(max(0, t + dt - time.monotonic()))
        m = sample(f"sleep{level}-{dt}")
        print(
            "delta",
            card.delta(baseline, m, dev),
        )
    checked(lib.ckpt_restore, 256 << 20)
    torch_npu._C._recovery_all_npu_stream(dev)
    checked(lib.ckpt_unlock)
    manager.wake_up(["weights"])
    assert not asleep("weights") and asleep("kv_cache")
    print("weights stage", level)
    if level == 1:
        assert digest(weights) == before
    else:
        weights.copy_(host)
        assert digest(weights) == digest(host) and digest(weights) != before
        weights[0] = int(host[0].item()) ^ 31
    assert digest(carry) == digest(host)
    manager.wake_up(["kv_cache"])
    assert not asleep("kv_cache")
    kv.fill_(19)
    assert digest(weights) == before and kv[:2048].float().sum().item() == 19 * 2048
    assert [t.data_ptr() for t in (carry, weights, kv)] == pointers
    print("verified", level, before, digest(weights))
    sample(f"awake{level}")
del kv, weights, carry
gc.collect()
manager.release_pools()
del pool, alloc
gc.collect()
torch.npu.empty_cache()
print("MIXED PASS")
