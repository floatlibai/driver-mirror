"""A3 dual-die original process group checkpoint. Coordinate over CPU only."""
import os,time,sys,ctypes as c
from pathlib import Path
from datetime import timedelta
import torch
import torch_npu
import torch.distributed as dist
from tensor import check
rank,root,rounds=int(sys.argv[1]),Path(sys.argv[2]).resolve(),int(sys.argv[3])
def barrier(tag):
    (root/f"{tag}.{rank}").touch()
    deadline=time.monotonic()+60
    while not (root/f"{tag}.{1-rank}").exists():
        if time.monotonic()>deadline: raise RuntimeError(tag)
        time.sleep(.01)
def main():
    acl=c.CDLL('libascendcl.so')
    hal=c.CDLL('libascend_hal.so')
    tsd=c.CDLL('libtsdclient.so')
    pid=os.getpid()
    device=int(os.getenv("STRIDE","1"))*rank
    torch.npu.set_device(device)
    native=os.getenv('HCOMM_SLOTS')
    if native:
        h=c.CDLL('libhcomm.so')
        check(h.HcommSnapshotEnable)
    dist.init_process_group(backend='hccl',rank=rank,world_size=2,init_method=(root/'rendezvous').as_uri(),timeout=timedelta(seconds=50))
    pg=dist.group.WORLD
    flags=(c.c_uint32*16)(1)
    a=torch.full((int(os.getenv('ELEMENTS',1<<20)),),rank+1,device='npu',dtype=torch.bfloat16 if os.getenv('BF16') else torch.float32)
    ptr=a.data_ptr()
    def collective(i):
        assert pg is dist.group.WORLD and ptr==a.data_ptr()
        a.fill_(i*10+rank+1)
        dist.all_reduce(a,group=pg)
        torch.npu.synchronize()
        assert (a.cpu()==i*20+3).all()
        print("PROBE collective",rank,pid,i,hex(ptr),float(a[0].cpu()),flush=True)
    if os.getenv("MEM_DIAG"):
        class M(c.Structure):
            _fields_=[(n,c.c_size_t) for n in "arena ordblks smblks hblks hblkhd usmblks fsmblks uordblks fordblks keepcost".split()]
        libc=c.CDLL(None)
        libc.mallinfo2.restype=M
        def memory(i):
            def rss():
                return int(Path('/proc/self/status').read_text().split('VmRSS:')[1].split()[0])
            x=rss()
            libc.malloc_trim(0)
            m=libc.mallinfo2()
            print("MEM",i,x,rss(),m.uordblks//1024,m.hblkhd//1024,m.arena//1024,len(os.listdir('/proc/self/task')),flush=True)
            if i in (0,1,5,10,20,rounds):
                (root/f"maps-{i}-{rank}").write_text(Path('/proc/self/smaps').read_text())
    graph=None
    collective(0)
    if os.getenv('GATHER'):
        gather=torch.empty_like(a.repeat(2))
        dist.all_gather_into_tensor(gather,a,group=pg)
        torch.npu.synchronize()
    if os.getenv('GRAPH'):
        graph=torch.npu.NPUGraph()
        stream=torch.npu.Stream()
        torch.npu.synchronize()
        with torch.npu.graph(graph,stream=stream):
            if os.getenv('GATHER'):
                dist.all_gather_into_tensor(gather,a,group=pg)
            dist.all_reduce(a,group=pg)
        def replay(i):
            a.fill_(i*100+rank+1)
            torch.npu.synchronize()
            graph.replay()
            torch.npu.synchronize()
            if os.getenv('GATHER'):
                for k,chunk in enumerate(gather.cpu().chunk(2)):
                    print("PROBE chunk",rank,i,k,chunk[:4],chunk.min(),chunk.max(),flush=True)
                    assert (chunk==i*100+k+1).all()
                print('PROBE gathered',rank,i,hex(gather.data_ptr()),flush=True)
            assert (a.cpu()==i*200+3).all()
            print('PROBE replay',rank,i,hex(a.data_ptr()),flush=True)
            a.fill_(i*20+3)
        replay(0)
    if os.getenv("MEM_DIAG"):memory(0)
    for i in range(1,rounds+1):
        torch.npu.synchronize()
        barrier(f'active{i}')
        start=time.monotonic()
        if native:
            count=c.c_uint32()
            check(h.HcommSnapshotDetach,c.byref(count))
            assert count.value==1
            torch.npu.synchronize()
            barrier(f'disconnected{i}')
        if os.getenv('PG_RELINK'):
            # Diagnostic only: keep the Python group, invalidate transport before backup.
            assert torch_npu.distributed.reinit_process_group(pg,rebuild_link=True) is pg
            torch.npu.synchronize()
            barrier(f'relink{i}')
        check(acl.aclrtSnapShotProcessLock,pid,None)
        check(acl.aclrtSnapShotProcessBackup,pid,c.byref(flags))
        barrier(f'backed{i}')
        size=c.c_uint64()
        if os.getenv('NATIVE_RT'):
            check(c.CDLL('libruntime.so').rtSnapShotProcessDetach,c.byref(size))
        else:
            check(hal.halProcessResDetach,rank,c.byref(size))
            check(tsd.TsdClose,rank)
        print('PROBE asleep',i,size.value,flush=True)
        barrier(f'sleep{i}')
        print('PROBE detached', i, time.time(), time.monotonic()-start, flush=True)
        dwell=float(os.getenv("PAIR_SLEEP","4"))
        if os.getenv('LONG_SAMPLE') and i in (1,rounds//2,rounds):
            dwell=max(dwell,10.75)
        time.sleep(dwell)
        start=time.monotonic()
        check(acl.aclrtSnapShotProcessRestore,pid,c.byref(flags))
        check(acl.aclrtSnapShotProcessUnlock,pid,None)
        if native:
            from rendezvous import exchange_callback
            exchange=exchange_callback(root,i)
            check(h.HcommSnapshotRestore,exchange,None)
        barrier(f'wake{i}')
        print('PROBE restored', i, time.time(), time.monotonic()-start,
              len(os.listdir('/proc/self/fd')), Path('/proc/self/status').read_text().split('VmRSS:')[1].split()[0],
              flush=True)
        assert (a.cpu()==(i-1)*20+3).all()
        if graph and os.getenv("TRACE_PROBE"): assert c.CDLL("./stack.so").arm_stack_probe()==0
        first = bool(os.getenv("GRAPH_FIRST"))
        if not first:
            collective(i)
        if graph and not os.getenv("INSPECT_ONLY"):
            replay(i)
        if first:
            collective(i)
        if os.getenv("MEM_DIAG"):memory(i)
    barrier('done')
    dist.destroy_process_group()
    print('PROBE done',rank,flush=True)
main()
