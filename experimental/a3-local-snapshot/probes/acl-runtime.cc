#include <acl/acl.h>
#include <driver/ascend_hal.h>
#include <cstdio>
#include <unistd.h>
#include <vector>
#include <cstdlib>
#include <algorithm>
#include <chrono>
extern "C" int rtSnapShotProcessDetach(uint64_t*);
using Clock=std::chrono::steady_clock;
#define CALL(expr) do {auto t=Clock::now();int rc=(expr);printf("PROBE %s rc=%d us=%ld\n",#expr,rc,std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-t).count());if(rc) _exit(1);} while(0)
int main() {
    setbuf(stdout,nullptr);
    auto pid=getpid();
    CALL(aclInit(nullptr));
    CALL(aclrtSetDevice(0));
    if(!halSupportFeature(0,FEATURE_SVM_PROCESS_DEVICE_MEM_SNAPSHOT)) _exit(2);
    aclrtContext ctx=nullptr,after=nullptr;
    CALL(aclrtGetCurrentContext(&ctx));
    aclrtStream stream=nullptr;
    aclrtEvent event=nullptr;
    CALL(aclrtCreateStream(&stream));
    CALL(aclrtCreateEvent(&event));
    constexpr size_t n=64UL<<20;
    void* ptr=nullptr;
    CALL(aclrtMalloc(&ptr,n,ACL_MEM_MALLOC_HUGE_FIRST));
    std::vector<unsigned char> src(n),dst(n,0xac);
    for(size_t i=0;i<n;i++) src[i]=(i*113U)^(i>>14)^(i>>22);
    CALL(aclrtMemcpy(ptr,n,src.data(),n,ACL_MEMCPY_HOST_TO_DEVICE));
    CALL(aclrtRecordEvent(event,stream));
    CALL(aclrtSynchronizeEvent(event));
    CALL(aclrtResetEvent(event,stream));
    CALL(aclrtSynchronizeDevice());
    printf("PROBE active %d %p %p\n",pid,ptr,ctx);
    aclrtSnapShotBackupArgs b{};
    b.backupFlags=ACL_RT_SNAPSHOT_BACKUP_INCLUDE_OPTIONAL;
    CALL(aclrtSnapShotProcessLock(pid,nullptr));
    CALL(aclrtSnapShotProcessBackup(pid,&b));
    CALL(drvMemcpy((DVdeviceptr)ptr,n,(DVdeviceptr)dst.data(),n));
    uint64_t bytes=0;
    CALL(rtSnapShotProcessDetach(&bytes));
    printf("PROBE detached bytes=%lu\n",bytes);
    printf("PROBE sleep\n");
    sleep(3);
    aclrtSnapShotRestoreArgs r{};
    r.restoreFlags=ACL_RT_SNAPSHOT_RESTORE_INCLUDE_OPTIONAL;
    CALL(aclrtSnapShotProcessRestore(pid,&r));
    CALL(aclrtSnapShotProcessUnlock(pid,nullptr));
    CALL(aclrtGetCurrentContext(&after));
    CALL(aclrtMemcpy(dst.data(),n,ptr,n,ACL_MEMCPY_DEVICE_TO_HOST));
    if(ctx!=after||src!=dst){printf("PROBE mismatch %p %p %ld\n",ctx,after,std::mismatch(src.begin(),src.end(),dst.begin()).first-src.begin());_exit(3);}
    printf("PROBE restored %d %p %p data=ok\n",getpid(),ptr,after);
    CALL(aclrtMemsetAsync(ptr,n,0x5b,n,stream));
    CALL(aclrtRecordEvent(event,stream));
    CALL(aclrtSynchronizeEvent(event));
    CALL(aclrtSynchronizeStream(stream));
    CALL(aclrtMemcpy(dst.data(),n,ptr,n,ACL_MEMCPY_DEVICE_TO_HOST));
    if (!std::all_of(dst.begin(),dst.end(),[](auto c){return c==0x5b;})) _exit(4);
    printf("PROBE original stream=%p event=%p data=ok\n",stream,event);
    CALL(aclrtDestroyEvent(event));
    CALL(aclrtDestroyStream(stream));
    CALL(aclrtFree(ptr));
    CALL(aclrtResetDevice(0));
    CALL(aclFinalize());
}
