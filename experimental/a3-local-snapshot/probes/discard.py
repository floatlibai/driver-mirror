"""Bare VMM mixed storage. Keep padding, replace two byte ranges, check a one-shot policy."""
import ctypes as c
import os

import torch
import torch_npu
from tensor import check


class Span(c.Structure):
    _fields_ = [('start',c.c_uint64),('size',c.c_uint64)]


def main():
    torch.npu.set_device(0)
    hal=c.CDLL('libascend_hal.so')
    rt=c.CDLL('libruntime.so')
    acl=c.CDLL('libascendcl.so')
    va,handle=c.c_void_p(),c.c_void_p()
    n=16<<20
    prop=(c.c_uint32*8)(1,0,0,1,0)
    check(hal.halMemAddressReserve,c.byref(va),c.c_size_t(n),c.c_size_t(0),None,c.c_uint64(0))
    check(hal.halMemCreate,c.byref(handle),c.c_size_t(n),prop,c.c_uint64(0))
    check(hal.halMemMap,va,c.c_size_t(n),c.c_size_t(0),handle,c.c_uint64(0))
    spans=[(17,1<<20),((4<<20)+9,3<<20)]
    policy=(Span*2)(*(Span(va.value+offset,length) for offset,length in spans))
    assert hal.halSnapshotSetDiscardRanges((Span*2)(policy[1],policy[0]),2)!=0
    assert hal.halSnapshotSetDiscardRanges((Span*2)(policy[0],policy[0]),2)!=0
    assert hal.halSnapshotSetDiscardRanges((Span*1)(Span((1<<64)-50,90)),1)!=0
    gold=torch.arange(n,dtype=torch.uint8)
    got=torch.empty_like(gold)
    def write(start,length):
        check(acl.aclrtMemcpy,c.c_void_p(va.value+start),c.c_size_t(length),
              c.c_void_p(gold.data_ptr()+start),c.c_size_t(length),1)
    write(0,n)
    pid=os.getpid()
    opts=(c.c_uint32*16)(1)
    images=[]
    for i in range(3):
        torch.npu.synchronize()
        check(acl.aclrtSnapShotProcessLock,pid,None)
        if i==1:
            check(hal.halSnapshotSetDiscardRanges,policy,2)
        check(acl.aclrtSnapShotProcessBackup,pid,c.byref(opts))
        size=c.c_uint64()
        check(rt.rtSnapShotProcessDetach,c.byref(size))
        images.append(size.value)
        check(acl.aclrtSnapShotProcessRestore,pid,c.byref(opts))
        check(acl.aclrtSnapShotProcessUnlock,pid,None)
        if i==1:
            for off,length in spans:
                gold[off:off+length].bitwise_xor_(91)
                write(off,length)
        check(acl.aclrtMemcpy,c.c_void_p(got.data_ptr()),c.c_size_t(n),va,c.c_size_t(n),2)
        assert torch.equal(got,gold)
        print('PROBE verified',i,pid,hex(va.value),images[-1],flush=True)
    assert images[0]==images[2]==images[1]+sum(n for _,n in spans),images
    check(hal.halMemUnmap,va)
    check(hal.halMemRelease,handle)
    check(hal.halMemAddressFree,va)
    print('PROBE done',images)


if __name__=='__main__':
    main()
