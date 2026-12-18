import ctypes as c
import subprocess
import sys
import time

l = c.CDLL("libascendcl.so")
h = c.CDLL("libascend_hal.so")


def call(f, *a):
    rc = f(*a)
    print(f.__name__, rc)
    if rc:
        sys.exit(1)


def mem():
    for line in subprocess.check_output(["npu-smi", "info"], text=True).splitlines():
        if "0000:" in line or "python" in line:
            print(line)


p = c.c_void_p()
a = c.c_void_p()
prop = (c.c_uint32 * 8)(1, 0, 0, 1, 0)
n = 64 << 20
mem()
call(l.aclInit, None)
call(l.aclrtSetDevice, 0)
call(h.halMemAddressReserve, c.byref(p), n, 0, None, 0)
for i in range(2):
    if i:
        call(l.aclrtSetDevice, 0)
    print(hex(p.value))
    call(h.halMemCreate, c.byref(a), n, prop, 0)
    call(h.halMemMap, p, n, 0, a, 0)
    call(l.aclrtMemset, p, n, 123, n)
    call(l.aclrtSynchronizeDevice)
    mem()
    call(h.halMemUnmap, p)
    call(h.halMemRelease, a)
    if i:
        call(h.halMemAddressFree, p)
    call(l.aclrtResetDeviceForce, 0)
    mem()
    time.sleep(1)
    mem()
call(l.aclFinalize)
