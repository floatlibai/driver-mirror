"""Probe the calling process only. Never touch a second process's context."""

import ctypes as C
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time

backend, mode, mib, rounds, prefix = sys.argv[1:]
size = int(mib) << 20
lib = C.CDLL("libascendcl.so")
pid = os.getpid()
print("pid", pid, "backend", backend, "mode", mode, "MiB", mib, flush=True)


def sample(stage):
    raw = subprocess.check_output(["npu-smi", "info"], text=True)
    Path(f"results/{prefix}-{stage}.txt").write_text(raw)
    usage = [
        int(x.replace("/", " / ").split()[-4]) for x in raw.splitlines() if "0000:" in x
    ]
    procs = [x for x in raw.splitlines() if "python" in x]
    rss = next(
        x
        for x in Path("/proc/self/status").read_text().splitlines()
        if x.startswith("VmRSS")
    )
    print(stage, usage, procs, rss, flush=True)


def state():
    s = C.c_int(-1)
    rc = lib.aclrtSnapshotProcessGetState(pid, C.byref(s))
    print("state", rc, s.value, flush=True)
    return s.value


def snap(op):
    args = None
    if op in ("Backup", "Restore") and mode != "legacy":
        args = (C.c_uint32 * 16)(int(mode))
    start = time.monotonic()
    rc = getattr(lib, "aclrtSnapShotProcess" + op)(pid, args)
    print(op, "rc", rc, "seconds", round(time.monotonic() - start, 4), flush=True)
    s = state()
    if rc:
        lib.aclGetRecentErrMsg.restype = C.c_char_p
        print("acl error", lib.aclGetRecentErrMsg(), flush=True)
        if s == 1 and op != "Unlock":
            snap("Unlock")
        if s == 3 or op == "Unlock":
            # Avoid entering the NPU runtime again with an invalid process state.
            os._exit(3)
        raise RuntimeError(op)
    assert s == {"Lock": 1, "Backup": 2, "Restore": 1, "Unlock": 0}[op], s


def check(rc):
    if rc:
        raise RuntimeError(rc)


sample("idle")
if backend == "acl":
    check(lib.aclInit(None))
    dev = int(os.getenv("TEST_DEV", "0"))
    check(lib.aclrtSetDevice(dev))
    ptr = C.c_void_p()
    check(lib.aclrtMalloc(C.byref(ptr), C.c_size_t(size), 0))
    host = bytearray(os.urandom(size))
    buf = (C.c_char * size).from_buffer(host)

    def prepare(i):
        host[0] = i
        check(lib.aclrtMemcpy(ptr, C.c_size_t(size), buf, C.c_size_t(size), 1))
        return hashlib.sha256(host).hexdigest()

    def verify():
        C.memset(buf, 0, size)
        check(lib.aclrtMemcpy(buf, C.c_size_t(size), ptr, C.c_size_t(size), 2))
        return hashlib.sha256(host).hexdigest()

    print("ptr", hex(ptr.value))
else:
    import torch
    import torch_npu

    torch.npu.set_device(int(os.getenv("TEST_DEV", "0")))
    host = torch.randint(0, 256, (size,), dtype=torch.uint8)
    data = host.npu()
    addr = data.data_ptr()
    print("ptr", hex(addr), torch.__version__, torch_npu.__version__)

    def prepare(i):
        host[0] = i
        data.copy_(host)
        assert (
            data[:1024].float().sum().cpu().item() == host[:1024].float().sum().item()
        )
        torch.npu.synchronize()
        return hashlib.sha256(host.numpy()).hexdigest()

    def verify():
        assert data.data_ptr() == addr
        digest = hashlib.sha256(data.cpu().numpy()).hexdigest()
        assert torch.equal((data[:4096].float() + 3).cpu(), host[:4096].float() + 3)
        torch.npu.synchronize()
        return digest


import feature  # noqa: F401  (report device capability before calling Runtime)

print(
    "HAL",
    sorted(
        set(
            x.split()[-1]
            for x in Path("/proc/self/maps").read_text().splitlines()
            if "libascend_hal.so" in x
        )
    ),
)
assert state() == 0
for i in range(int(rounds)):
    expected = prepare(i)
    check(lib.aclrtSynchronizeDevice())
    print(i, "sha256 before", expected)
    time.sleep(1.5)
    sample(f"{i}-active")
    snap("Lock")
    snap("Backup")
    for j, pause in enumerate((0, 2, 5)):
        time.sleep(pause)
        sample(f"{i}-backup{j}")
    if not os.getenv("UNLOCK_ONLY"):
        snap("Restore")
    snap("Unlock")
    actual = verify()
    print(i, "sha256 after", actual)
    assert actual == expected
    sample(f"{i}-restored")
if backend == "acl":
    check(lib.aclrtFree(ptr))
    check(lib.aclrtResetDevice(dev))
    check(lib.aclFinalize())
print("PASS")
