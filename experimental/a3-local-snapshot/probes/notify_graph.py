"""Isolate the SQE for a local exported MC2 notify from the HCOMM transport."""
import ctypes as c
import os
import torch
import torch_npu
from tensor import check

torch.npu.set_device(0)
rt=c.CDLL("libruntime.so")
acl=c.CDLL("libascendcl.so")
stream=torch.npu.Stream()
handle=c.c_void_p()
check(rt.rtNotifyCreateWithFlag,0,c.byref(handle),int(os.getenv("MC2","1")))
name=c.create_string_buffer(65)
if not os.getenv("LOCAL_ONLY"):check(rt.rtIpcSetNotifyName,handle,name,len(name))
a=torch.zeros(1,device="npu")
g=torch.npu.NPUGraph()
torch.npu.synchronize()
with torch.npu.graph(g,stream=stream):
    s=c.c_void_p(torch.npu.current_stream().npu_stream)
    check(rt.rtNotifyRecord,handle,s)
    check(rt.rtNotifyWait,handle,s)
    a.add_(1)

def replay():
    a.zero_()
    torch.npu.synchronize()
    g.replay()
    torch.npu.synchronize()
    assert a.item()==1
    print("PROBE local replay",flush=True)

replay()
check(rt.rtNotifyDestroy,handle)
torch.npu.synchronize()
pid=os.getpid()
opts=(c.c_uint32*16)(1)
for i in range(2):
    check(acl.aclrtSnapShotProcessLock,pid,None)
    check(acl.aclrtSnapShotProcessBackup,pid,c.byref(opts))
    size=c.c_uint64()
    check(rt.rtSnapShotProcessDetach,c.byref(size))
    check(acl.aclrtSnapShotProcessRestore,pid,c.byref(opts))
    check(acl.aclrtSnapShotProcessUnlock,pid,None)
    replay()
del g
print('PROBE done',flush=True)
