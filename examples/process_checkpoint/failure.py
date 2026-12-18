"""Recoverable allocation failures and state-machine checks on a private device."""

import ctypes as c
import errno
import hashlib
import os
import sys
import threading

dev = int(sys.argv[1])
lib = c.CDLL("./libcheckpoint.so")
acl = c.CDLL("libascendcl.so")
lib.ckpt_saved_bytes.restype = c.c_uint64
lib.ckpt_alloc.restype = c.c_void_p
lib.ckpt_alloc.argtypes = [c.c_ssize_t, c.c_int, c.c_void_p]
lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]
n = 32 << 20
lib.ckpt_backup_timed.argtypes = [c.c_uint64, c.c_int32]


class Region(c.Structure):
    _fields_ = [("address", c.c_void_p), ("size", c.c_uint64)] + [
        (k, c.c_uint32) for k in ("raw", "policy", "mapped", "saved")
    ]


def probe(verified):
    caps = (c.c_uint32 * 4)()
    expect(lib.ckpt_probe, dev, caps)
    print("capabilities", list(caps))
    assert caps[0] == 15 and caps[2] == verified


def inventory(mapped, saved):
    count = c.c_size_t()
    expect(lib.ckpt_list, None, c.byref(count))
    assert count.value == 3
    rows = (Region * 3)()
    count.value = 2
    expect(lib.ckpt_list, rows, c.byref(count), rc=-errno.ENOSPC)
    assert count.value == 3 and not rows[0].address
    expect(lib.ckpt_list, rows, c.byref(count))
    assert {row.address for row in rows} == {p.value for p in ptrs}
    for row in rows:
        assert row.size == n and not row.raw
        assert row.mapped == mapped and row.policy == (row.address == ptrs[2].value)
        assert row.saved == (saved and not row.policy)


def expect(f, *args, rc=0):
    actual = f(*args)
    print(f.__name__, actual, lib.ckpt_state_get(), flush=True)
    assert actual == rc, (actual, rc)


expect(acl.aclInit, None)
expect(acl.aclrtSetDevice, dev)
expect(lib.ckpt_start, dev)
probe(0)
raw = c.c_void_p()
expect(acl.aclrtMalloc, c.byref(raw), n, 0)
expect(lib.ckpt_register_acl, c.c_void_p(raw.value + 4096), n - 4096, rc=-errno.ERANGE)
expect(lib.ckpt_register_acl, raw, 4 * n, rc=-errno.ERANGE)
expect(lib.ckpt_register_acl, raw, n)
expect(lib.ckpt_unregister_acl, raw)
expect(acl.aclrtFree, raw)
expect(lib.ckpt_backup_timed, n, 0, rc=-errno.EINVAL)
expect(lib.ckpt_release, rc=-errno.EBUSY)
expect(lib.ckpt_restore, n, rc=-errno.EBUSY)
expect(lib.ckpt_backup, n, rc=-errno.ENODATA)
ptrs = [c.c_void_p(lib.ckpt_alloc(n, dev, None)) for _ in range(3)]
assert all(p.value for p in ptrs)
host = [os.urandom(n) for _ in ptrs]
for ptr, source in zip(ptrs, host):
    expect(acl.aclrtMemcpy, ptr, n, source, n, 1)
buf = c.create_string_buffer(n)


def verify():
    for ptr, source in zip(ptrs[:2], host[:2]):
        expect(acl.aclrtMemcpy, buf, n, ptr, n, 2)
        assert hashlib.sha256(buf).digest() == hashlib.sha256(source).digest()


expect(lib.ckpt_policy_set, ptrs[-1], 1)
inventory(True, False)
other = []
t = threading.Thread(target=lambda: other.append(lib.ckpt_backup(n)))
t.start()
t.join()
assert other == [-errno.EPERM]
expect(lib.ckpt_backup, n, rc=-errno.ENOMEM)
assert lib.ckpt_saved_bytes() == 0 and lib.ckpt_state_get() == 0
verify()
expect(lib.ckpt_backup, 2 * n)
expect(lib.ckpt_backup, 2 * n, rc=-errno.EBUSY)
inventory(True, True)
expect(lib.ckpt_cancel)
probe(1)
verify()
expect(lib.ckpt_backup, 2 * n)
assert lib.ckpt_saved_bytes() == 2 * n
expect(lib.ckpt_release)
inventory(False, True)
expect(lib.ckpt_probe, dev, (c.c_uint32 * 4)(), rc=-errno.EBUSY)
expect(lib.ckpt_release, rc=-errno.EBUSY)
expect(lib.ckpt_unlock, rc=-errno.EBUSY)
expect(lib.ckpt_restore, n, rc=-errno.ENOMEM)
assert lib.ckpt_saved_bytes() == 2 * n and lib.ckpt_state_get() == 2
expect(lib.ckpt_restore, 3 * n)
expect(lib.ckpt_restore, 3 * n, rc=-errno.EBUSY)
inventory(True, True)
expect(lib.ckpt_unlock)
probe(7)
inventory(True, False)
expect(lib.ckpt_unlock, rc=-errno.EBUSY)
verify()
for ptr in ptrs:
    lib.ckpt_free(ptr, n, dev, None)
assert lib.ckpt_state_get() == 0 and not lib.ckpt_saved_bytes()
expect(acl.aclrtResetDeviceForce, dev)
expect(acl.aclFinalize)
print("ROLLBACK PASS")
