"""Physical HBM pressure, independent holder. Run only on an idle die."""

import ctypes as c
import hashlib
import os
import subprocess
import sys

acl = c.CDLL("libascendcl.so")
lib = c.CDLL("./libcheckpoint.so")
lib.ckpt_alloc.restype = c.c_void_p
lib.ckpt_alloc.argtypes = [c.c_ssize_t, c.c_int, c.c_void_p]
lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]
lib.ckpt_saved_bytes.restype = c.c_uint64
dev = int(sys.argv[1])


def check(f, *args):
    rc = f(*args)
    if rc:
        raise RuntimeError((f.__name__, rc))


def free():
    a, b = c.c_size_t(), c.c_size_t()
    check(acl.aclrtGetMemInfo, 1, c.byref(a), c.byref(b))
    return a.value >> 20


check(acl.aclInit, None)
check(acl.aclrtSetDevice, dev)
if len(sys.argv) > 2:
    blocks = []
    key = os.urandom(4096)
    while free() > 1600:
        p = c.c_void_p()
        check(acl.aclrtMalloc, c.byref(p), 256 << 20, 1)
        blocks.append(p)
        check(acl.aclrtMemcpy, p, len(key), key, len(key), 1)
    print("HOLD", os.getpid(), len(blocks) * 256, free(), flush=True)
    if sys.stdin.readline().strip() != "release":
        sys.exit(1)
    buf = c.create_string_buffer(len(key))
    for p in reversed(blocks):
        check(acl.aclrtMemcpy, buf, len(key), p, len(key), 2)
        assert buf.raw == key
        check(acl.aclrtFree, p)
    print("RETURN", os.getpid(), free(), flush=True)
    assert sys.stdin.readline().strip() == "stop"
else:
    check(lib.ckpt_start, dev)
    n = 1 << 30
    ptrs = [c.c_void_p(lib.ckpt_alloc(n, dev, None)) for i in range(2)]
    assert all(p.value for p in ptrs)
    buf = c.create_string_buffer(64 << 20)
    hashes = []
    for p in ptrs:
        for i in range(16):
            key = os.urandom(1 << 16) * 1024
            hashes.append(hashlib.sha256(key).digest())
            check(
                acl.aclrtMemcpy,
                c.c_void_p(p.value + i * len(key)),
                len(key),
                key,
                len(key),
                1,
            )
    print("prepared", os.getpid(), free(), [hex(p.value) for p in ptrs])
    check(lib.ckpt_backup, 2 * n)
    check(lib.ckpt_release)
    child = subprocess.Popen(
        [sys.executable, "-u", __file__, str(dev), "holder"],
        stdout=subprocess.PIPE,
        stdin=subprocess.PIPE,
        text=True,
    )

    def wait(word):
        line = child.stdout.readline()
        print(line.strip())
        assert line.startswith(word)

    wait("HOLD")
    rc = lib.ckpt_restore(4 * n)
    print("restore under pressure", rc, lib.ckpt_state_get(), lib.ckpt_saved_bytes())
    assert rc and lib.ckpt_state_get() == 2 and lib.ckpt_saved_bytes() == 2 * n
    print("release", file=child.stdin, flush=True)
    wait("RETURN")
    check(lib.ckpt_restore, 4 * n)
    check(lib.ckpt_unlock)
    for k, p in enumerate(ptrs):
        for i in range(16):
            check(
                acl.aclrtMemcpy,
                buf,
                len(buf),
                c.c_void_p(p.value + i * len(buf)),
                len(buf),
                2,
            )
            assert hashlib.sha256(buf).digest() == hashes[16 * k + i]
        lib.ckpt_free(p, n, dev, None)
    assert lib.ckpt_state_get() == 0
    print("stop", file=child.stdin, flush=True)
    assert child.wait(timeout=30) == 0
    print("PRESSURE PASS", os.getpid())
check(acl.aclrtResetDeviceForce, dev)
check(acl.aclFinalize)
