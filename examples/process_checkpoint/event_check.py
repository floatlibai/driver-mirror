import ctypes as c
import os
import torch
import torch_npu

dev = 0
lib = c.CDLL("./libcheckpoint.so")
bridge = c.CDLL("./libtorch_checkpoint.so")
bridge.ckpt_events_enable()
lib.ckpt_backup.argtypes = lib.ckpt_restore.argtypes = [c.c_uint64]
torch.npu.set_device(dev)
assert lib.ckpt_start(dev) == 0
s = torch.npu.Stream()
evt = torch.npu.Event()
x = torch.arange(0, 4096, dtype=torch.float, device="npu")
expect = torch.arange(0, 4096, dtype=torch.float)
addr = x.data_ptr()


def exercise():
    buf = torch.empty(4096, dtype=torch.float, pin_memory=True)
    with torch.npu.stream(s):
        buf.copy_(x, non_blocking=True)
        evt.record(s)
    torch.npu.current_stream().wait_event(evt)
    evt.synchronize()
    assert evt.query()
    assert torch.equal(buf, expect) and x.data_ptr() == addr
    del buf
    torch.npu.synchronize()
    print("event PASS", os.getpid(), hex(addr))


for i in range(3):
    exercise()
    torch.npu.empty_cache()
    torch.npu.host_empty_cache()
    assert lib.ckpt_backup(1 << 30) == 0
    assert bridge.ckpt_events_detach() == 0
    assert lib.ckpt_release() == 0
    assert lib.ckpt_restore(1 << 30) == 0
    torch_npu._C._recovery_all_npu_stream(dev)
    count = c.c_size_t()
    assert (
        bridge.ckpt_events_attach(
            c.c_void_p(torch.npu.current_stream().npu_stream), c.byref(count)
        )
        == 0
    )
    print("rebound", count.value)
    assert count.value
    torch.npu.synchronize()
    assert lib.ckpt_unlock() == 0
    assert evt.query()
exercise()
