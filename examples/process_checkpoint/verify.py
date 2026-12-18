import ctypes as c
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import card

name, kind, rounds, dev = sys.argv[1:5]
dev, rounds = int(dev), int(rounds)
out = Path(name)
out.mkdir(exist_ok=False)
lib = c.CDLL("./libcheckpoint.so")
acl = c.CDLL("libascendcl.so")
lib.ckpt_saved_bytes.restype = c.c_uint64
lib.ckpt_alloc.restype = c.c_void_p
lib.ckpt_alloc.argtypes = [c.c_ssize_t, c.c_int, c.c_void_p]
lib.ckpt_register_acl.argtypes = [c.c_void_p, c.c_size_t]
lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]
pid = os.getpid()
identity = (pid, Path("/proc/self/stat").read_text().split()[21])
n = int(os.getenv("MIB", "1024")) << 20


def sample(tag):
    assert identity == (os.getpid(), Path("/proc/self/stat").read_text().split()[21])
    raw = subprocess.check_output(["npu-smi", "info"], text=True)
    (out / (tag + ".txt")).write_text(raw)
    usage = card.usage(raw)
    rss = next(
        x
        for x in Path("/proc/self/status").read_text().splitlines()
        if x.startswith("VmRSS")
    )
    print("sample", tag, identity, usage, rss, time.time(), flush=True)
    return usage


def checked(f, *args):
    t = time.monotonic()
    rc = f(*args)
    print(f.__name__, rc, round(time.monotonic() - t, 4), flush=True)
    if rc:
        raise RuntimeError((f.__name__, rc, lib.ckpt_state_get()))


def digest(x):
    return hashlib.sha256(x).hexdigest()


trainer = None


def train(cmd):
    if not trainer:
        return
    if cmd:
        print(cmd, file=trainer.stdin, flush=True)
    for line in trainer.stdout:
        print("trainer", line.strip(), flush=True)
        if line.strip() == "READY":
            return
    raise RuntimeError("trainer exited", trainer.wait())


if os.getenv("DUAL"):
    trainer = subprocess.Popen(
        [sys.executable, "-u", "trainer.py", str(dev), name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    train("")
baseline = [sample("idle" + str(i)) for i in range(3)]
idle = baseline[-1]
if kind in ("torch", "native"):
    import gc

    import torch
    import torch_npu

    torch.npu.set_device(dev)
    checked(lib.ckpt_start, dev)
    alloc = torch.npu.memory.NPUPluggableAllocator(
        os.path.abspath("libcheckpoint.so"), "ckpt_alloc", "ckpt_free"
    )
    pool = torch.npu.memory.MemPool(alloc._allocator)
    host = torch.randint(0, 256, (n,), dtype=torch.uint8)
    if kind == "native":
        data = host.to(f"npu:{dev}")
        lib.ckpt_covers.argtypes = [c.c_void_p, c.c_size_t]
    else:
        with torch.npu.memory.use_mem_pool(pool):
            data = host.to(f"npu:{dev}")
    addr = data.data_ptr()

    def update(i):
        host[0] = i % 256
        data.copy_(host)
        return digest(host.numpy())

    def verify():
        assert addr == data.data_ptr()
        assert torch.equal(
            (data[:4096].float() * 3 + 1).cpu(), host[:4096].float() * 3 + 1
        )
        actual = digest(data.cpu().numpy())
        torch.npu.synchronize()
        gc.collect()
        torch.npu.empty_cache()
        return actual
else:
    checked(acl.aclInit, None)
    checked(acl.aclrtSetDevice, dev)
    checked(lib.ckpt_start, dev)
    p = c.c_void_p()
    if kind == "acl":
        checked(acl.aclrtMalloc, c.byref(p), n, 0)
        checked(lib.ckpt_register_acl, p, n)
    else:
        p.value = lib.ckpt_alloc(n, dev, None)
        assert p.value
    addr = p.value
    host = bytearray(os.urandom(n))
    buf = (c.c_char * n).from_buffer(host)

    def update(i):
        host[0] = i % 256
        checked(acl.aclrtMemcpy, p, n, buf, n, 1)
        return digest(host)

    def verify():
        c.memset(buf, 0, n)
        checked(acl.aclrtMemcpy, buf, n, p, n, 2)
        return digest(host)


print("addr", hex(addr), flush=True)
for i in range(rounds):
    before = update(i)
    assert before == verify()
    print("before", before, flush=True)
    sample(f"active{i}")
    free, total = c.c_size_t(), c.c_size_t()
    checked(acl.aclrtGetMemInfo, 1, c.byref(free), c.byref(total))
    print("active free MiB", free.value >> 20)
    if kind == "native":
        for segment in torch.npu.memory_snapshot():
            base, size = segment["address"], segment["total_size"]
            covers = lib.ckpt_covers(base, size)
            print("segment", hex(base), size, covers)
            assert covers
    checked(lib.ckpt_backup, 16 << 30)
    print("bytes", lib.ckpt_saved_bytes(), flush=True)
    assert lib.ckpt_saved_bytes() >= n
    checked(lib.ckpt_release)
    t = time.monotonic()
    assert lib.ckpt_state_get() == 2
    for dt in (0, 3, 10):
        if dt:
            time.sleep(max(0, t + dt - time.monotonic()))
        m = sample(f"sleep{i}-{dt}")
        delta = card.delta(idle, m, dev)
        print("delta", delta, flush=True)
    train(f"borrow{i} {free.value}")
    checked(lib.ckpt_restore, 16 << 30)
    if kind in ("torch", "native"):
        torch_npu._C._recovery_all_npu_stream(dev)
    checked(lib.ckpt_unlock)
    after = verify()
    print("after", after, hex(addr), flush=True)
    assert after == before
    sample(f"awake{i}")
    train("check")
if kind in ("torch", "native"):
    del data, pool, alloc
    gc.collect()
    torch.npu.empty_cache()
else:
    if kind == "acl":
        checked(lib.ckpt_unregister_acl, p)
        checked(acl.aclrtFree, p)
    else:
        lib.ckpt_free(p, n, dev, None)
    checked(acl.aclrtResetDeviceForce, dev)
    checked(acl.aclFinalize)
assert lib.ckpt_state_get() == 0
if trainer:
    print("stop", file=trainer.stdin, flush=True)
    assert trainer.wait(timeout=30) == 0
print("DATA PASS")
