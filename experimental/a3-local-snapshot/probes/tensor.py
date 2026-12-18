"""Same-process tensor, operator, stream and event test with default torch_npu settings."""
import ctypes as c
import os,sys,time
from pathlib import Path
import torch
import torch_npu

def check(api,*args):
    t=time.monotonic()
    rc=api(*args)
    print("PROBE",api.__name__,rc,round((time.monotonic()-t)*1e3,3),flush=True)
    if rc:raise RuntimeError(api.__name__,rc)

def run():
    print("PROBE versions",torch.__version__,torch_npu.__version__,{k:os.getenv(k) for k in ['TASK_QUEUE_ENABLE','ACLNN_CACHE_LIMIT','PYTORCH_NPU_ALLOC_CONF']})
    torch.npu.set_device(0)
    acl=c.CDLL('libascendcl.so')
    hal=c.CDLL('libascend_hal.so')
    rt=c.CDLL('libruntime.so') if os.getenv('NATIVE_RT') else None
    pid=os.getpid()
    flags=(c.c_uint32*16)(1)
    data=torch.arange(1<<24,dtype=torch.int32)
    stream=torch.npu.Stream()
    event=torch.npu.Event()
    with torch.npu.stream(stream):
        t=data.to('npu')
        x=torch.arange(512*512).reshape(512,512).remainder(31).to(torch.bfloat16).to('npu')
        y=x@x.T
        event.record()
    event.synchronize()
    gold=y.cpu()
    assert torch.equal(t.cpu(),data)
    graph=None
    if os.getenv("GRAPH")=="1":
        graph=torch.npu.NPUGraph()
        torch.npu.synchronize()
        with torch.npu.graph(graph,stream=stream):
            graph_out=x@x.T
        graph.replay()
        torch.npu.synchronize()
        assert torch.equal(graph_out.cpu(),gold)
        print("PROBE captured",hex(graph_out.data_ptr()))
    pressure=int(os.getenv('PRESSURE_MIB','0'))
    if pressure:
        block=torch.full((pressure<<20,),73,dtype=torch.uint8,device='npu')
        block_ptr=block.data_ptr()
    vmm=os.getenv("VMM")=="1"
    if vmm:
        va,handle=c.c_void_p(),c.c_void_p()
        n=c.c_size_t(64<<20)
        prop=(c.c_uint32*8)(1,0,0,1,0)
        check(hal.halMemAddressReserve,c.byref(va),n,c.c_size_t(0),None,c.c_uint64(0))
        check(hal.halMemCreate,c.byref(handle),n,prop,c.c_uint64(0))
        check(hal.halMemMap,va,n,c.c_size_t(0),handle,c.c_uint64(0))
        check(acl.aclrtMemcpy,va,n,c.c_void_p(data.data_ptr()),n,1)
        got=torch.empty_like(data)
        check(acl.aclrtMemcpy,c.c_void_p(got.data_ptr()),n,va,n,2)
        assert torch.equal(got,data)
        print("PROBE vmm",hex(va.value),hex(handle.value))
    addr=t.data_ptr()
    ctx=c.c_void_p()
    check(acl.aclrtGetCurrentContext,c.byref(ctx))
    for i in range(int(sys.argv[1])):
        torch.npu.synchronize()
        print("PROBE active",i,pid,hex(addr),hex(ctx.value),torch.npu.memory_reserved(),flush=True)
        if os.getenv('HANDSHAKE'): assert input()=='sleep'
        check(acl.aclrtSnapShotProcessLock,pid,None)
        check(acl.aclrtSnapShotProcessBackup,pid,c.byref(flags))
        size=c.c_uint64()
        if rt:
            check(rt.rtSnapShotProcessDetach,c.byref(size))
            if os.getenv('INJECT'):
                for fn,args in [(rt.rtSnapShotProcessDetach,(c.byref(c.c_uint64()),)),
                                (rt.rtSnapShotProcessRestore,()),(rt.rtSnapShotProcessUnlock,())]:
                    code=fn(*args)
                    print('PROBE rejected',fn.__name__,code)
                    assert code!=0
        else:
            check(hal.halProcessResDetach,0,c.byref(size))
            check(c.CDLL('libtsdclient.so').TsdClose,0)
        print("PROBE asleep",i,size.value,flush=True)
        if os.getenv('HANDSHAKE'): assert input()=='wake'
        else: time.sleep(float(os.getenv("SLEEP_SECONDS","3")))
        check(acl.aclrtSnapShotProcessRestore,pid,c.byref(flags))
        check(acl.aclrtSnapShotProcessUnlock,pid,None)
        after=c.c_void_p()
        check(acl.aclrtGetCurrentContext,c.byref(after))
        assert ctx.value==after.value and t.data_ptr()==addr and os.getpid()==pid
        assert torch.equal(t.cpu(),data)
        print("PROBE tensor",i,"ok",flush=True)
        if vmm:
            got.zero_()
            check(acl.aclrtMemcpy,c.c_void_p(got.data_ptr()),n,va,n,2)
            assert torch.equal(got,data), "VMM content mismatch"
            current=c.c_void_p()
            check(hal.halMemRetainAllocationHandle,c.byref(current),va)
            assert current.value==handle.value
            check(hal.halMemRelease,current)
            print("PROBE vmm restored",i,hex(va.value),hex(current.value))
        assert torch.equal(y.cpu(),gold)
        with torch.npu.stream(stream):
            z=x@x.T
            event.record()
        event.synchronize()
        assert torch.equal(z.cpu(),gold)
        if graph:
            graph_out.zero_()
            torch.npu.synchronize()
            graph.replay()
            torch.npu.synchronize()
            assert torch.equal(graph_out.cpu(),gold)
            print("PROBE replayed",i,hex(graph_out.data_ptr()))
        assert torch.equal((t+1).cpu(),data+1)
        del z
        if pressure:
            assert block_ptr==block.data_ptr()
            for chunk in block.split(64<<20):
                assert (chunk.cpu()==73).all()
        print("PROBE verified",i,hex(t.data_ptr()),flush=True)

    if vmm:
        check(hal.halMemUnmap,va)
        check(hal.halMemRelease,handle)
        check(hal.halMemAddressFree,va)
if __name__=='__main__':run()
