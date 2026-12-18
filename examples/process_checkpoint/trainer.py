"""Independent resident training-side process. Retain context and a sentinel."""

import ctypes as c
import os
import subprocess
import sys
import time
from pathlib import Path

dev = int(sys.argv[1])
out = Path(sys.argv[2])
l = c.CDLL("libascendcl.so")
memcmp = c.CDLL(None).memcmp
memcmp.argtypes = [c.c_void_p, c.c_void_p, c.c_size_t]


def run(f, *args):
    rc = f(*args)
    if rc:
        raise RuntimeError(f.__name__, rc)


run(l.aclInit, None)
run(l.aclrtSetDevice, dev)
ctx = c.c_void_p()
run(l.aclrtGetCurrentContext, c.byref(ctx))


def freebytes():
    f, t = c.c_size_t(), c.c_size_t()
    run(l.aclrtGetMemInfo, 1, c.byref(f), c.byref(t))
    return f.value


sentinel = c.c_void_p()
run(l.aclrtMalloc, c.byref(sentinel), 2 << 20, 0)
key = os.urandom(4096)
run(l.aclrtMemcpy, sentinel, len(key), key, len(key), 1)
chunk = 256 << 20
host = bytearray(os.urandom(chunk))
src = (c.c_ubyte * chunk).from_buffer(host)
dst = (c.c_ubyte * chunk)()


def sentinel_check():
    now = c.c_void_p()
    run(l.aclrtGetCurrentContext, c.byref(now))
    assert now.value == ctx.value
    run(l.aclrtMemcpy, dst, len(key), sentinel, len(key), 2)
    assert bytes(dst[: len(key)]) == key
    print(
        "sentinel PASS",
        os.getpid(),
        Path("/proc/self/stat").read_text().split()[21],
        hex(ctx.value),
        freebytes() >> 20,
        flush=True,
    )


def borrow(label):
    # Leave at least 128 MiB slack. Use the same policy on both runs.
    ptrs = []
    start = time.monotonic()
    free = freebytes()
    count = (free - (int(os.getenv("SLACK_MIB", "128")) << 20)) // chunk
    assert 0 < count <= 256
    for i in range(count):
        ptr = c.c_void_p()
        rc = l.aclrtMalloc(c.byref(ptr), chunk, 1)
        if rc:
            print("limit", rc, i, flush=True)
            break
        ptrs.append(ptr)
        src[0] = i
        run(l.aclrtMemcpy, ptr, chunk, src, chunk, 1)
    print(
        "filled",
        label,
        len(ptrs) * 256,
        "MiB",
        freebytes() >> 20,
        "MiB free",
        flush=True,
    )
    (out / (label + ".txt")).write_bytes(subprocess.check_output(["npu-smi", "info"]))
    for i, ptr in enumerate(ptrs):
        src[0] = i
        run(l.aclrtMemcpy, dst, chunk, ptr, chunk, 2)
        assert memcmp(src, dst, chunk) == 0
    for ptr in reversed(ptrs):
        run(l.aclrtFree, ptr)
    print(
        "verified",
        label,
        len(ptrs) * 256,
        round(time.monotonic() - start, 3),
        flush=True,
    )
    return len(ptrs) * chunk


sentinel_check()
control = borrow("control")
sentinel_check()
print("READY", flush=True)
for command in sys.stdin:
    cmd = command.strip()
    if cmd == "stop":
        break
    if cmd.startswith("borrow"):
        label, floor = cmd.split()
        loan = borrow(label)
        assert loan >= control - chunk and loan > int(floor)
    sentinel_check()
    print("READY", flush=True)
run(l.aclrtFree, sentinel)
run(l.aclrtResetDeviceForce, dev)
run(l.aclFinalize)
