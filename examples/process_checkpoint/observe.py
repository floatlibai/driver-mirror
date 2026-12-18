import ctypes as c
import sys
import time
from pathlib import Path


class HBM(c.Structure):
    _fields_ = [
        ("size", c.c_ulonglong),
        ("freq", c.c_uint),
        ("used", c.c_ulonglong),
        ("temp", c.c_int),
        ("util", c.c_uint),
    ]


class Proc(c.Structure):
    _fields_ = [("pid", c.c_int), ("used", c.c_ulong)]


lib = c.CDLL("/usr/local/Ascend/driver/lib64/driver/libdcmi.so")
assert lib.dcmi_init() == 0
card = int(sys.argv[3]) if len(sys.argv) > 3 else 4
path = Path("/proc/" + sys.argv[1] + "/stat")
for _ in range(8000):
    if not path.exists() or path.read_text().split()[21] != sys.argv[2]:
        break
    line = [time.time()]
    for chip in (0, 1):
        h = HBM()
        p = (Proc * 4096)()
        num = c.c_int(4096)
        r = lib.dcmi_get_device_hbm_info(card, chip, c.byref(h))
        rc = lib.dcmi_get_device_resource_info(card, chip, p, c.byref(num))
        line.append(
            [
                chip,
                r,
                h.used,
                rc,
                [(p[i].pid, p[i].used) for i in range(num.value) if p[i].pid > 0]
                if rc == 0
                else [],
            ]
        )
    print(line, flush=True)
    time.sleep(0.5)
