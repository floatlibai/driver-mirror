#include <acl/acl.h>
#include <driver/ascend_hal.h>
#include <cstdio>
#include <cstdlib>
#include <unistd.h>
int main(int argc, char** argv) {
    int dev = argc > 1 ? atoi(argv[1]) : 0;
    int pid = getpid();
    auto check = [&](const char *stage) {
        printf("%s dev=%d halSupportFeature(%d)=%d\n", stage, dev,
            int(FEATURE_SVM_PROCESS_DEVICE_MEM_SNAPSHOT),
            halSupportFeature(dev, FEATURE_SVM_PROCESS_DEVICE_MEM_SNAPSHOT));
    };
    check("before");
    if (aclInit(nullptr) || aclrtSetDevice(dev)) return 1;
    check("after set");
    void* ptr = nullptr;
    if (aclrtMalloc(&ptr, 64ULL<<20, ACL_MEM_MALLOC_HUGE_FIRST)) return 2;
    if (aclrtMemset(ptr,64ULL<<20,12,64ULL<<20) || aclrtSynchronizeDevice()) return 3;
    check("after malloc");
    aclrtSnapShotBackupArgs args{};
    args.backupFlags = ACL_RT_SNAPSHOT_BACKUP_INCLUDE_OPTIONAL;
    int lock = aclrtSnapShotProcessLock(pid, nullptr);
    printf("Lock rc=%d\n",lock);
    if (lock) return 4;
    auto rc = aclrtSnapShotProcessBackup(pid, &args);
    aclrtProcessState s;
    auto r = aclrtSnapshotProcessGetState(pid, &s);
    printf("Backup flags=%u rc=%d getState=%d state=%d\n",args.backupFlags,rc,r,(int)s);
    fflush(stdout);
    sleep(2);
    _exit(rc ? 5 : 0);
}
