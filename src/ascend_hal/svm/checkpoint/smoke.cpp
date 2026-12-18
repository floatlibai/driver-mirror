// Standalone, single-process check. Run on an idle logical device only.
#include "checkpoint.h"
#include <acl/acl.h>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unistd.h>
#include <vector>

#define CHECK(expr) do { if (!(expr)) { \
    std::fprintf(stderr, "%s failed at line %d (state=%d)\n", #expr, __LINE__, ckpt_state_get()); \
    return EXIT_FAILURE; } } while (0)

int main(int argc, char **argv)
{
    if (argc != 2)
        return EXIT_FAILURE;
    char *end = nullptr;
    long index = std::strtol(argv[1], &end, 10);
    CHECK(end != argv[1] && *end == '\0' && index >= 0 && index < 16);
    const int device = static_cast<int>(index);
    CHECK(aclInit(nullptr) == 0);
    CHECK(aclrtSetDevice(device) == 0);
    ckpt_capabilities caps{};
    CHECK(ckpt_probe(device, &caps) == 0 && !caps.verified);
    CHECK(ckpt_start(device) == 0);
    constexpr size_t bytes = 32UL << 20;
    std::vector<unsigned char> orig(bytes), copy(bytes);
    for (size_t i = 0; i < bytes; ++i)
        orig[i] = static_cast<unsigned char>((i ^ (i >> 14)) * 31 + 1);
    const auto pid = getpid();
    void *ptr = ckpt_alloc(bytes, device, nullptr);
    CHECK(ptr != nullptr);
    for (int i = 0; i < 2; ++i) {
        orig[0]++;
        CHECK(aclrtMemcpy(ptr, bytes, orig.data(), bytes, ACL_MEMCPY_HOST_TO_DEVICE) == 0);
        CHECK(ckpt_backup(bytes - 1) == -ENOMEM && ckpt_state_get() == CK_RUNNING);
        CHECK(ckpt_backup(bytes) == 0 && ckpt_saved_bytes() == bytes);
        CHECK(ckpt_release() == 0);
        ckpt_region region{};
        size_t n = 1;
        CHECK(ckpt_list(&region, &n) == 0 && n == 1);
        CHECK(region.saved && !region.mapped && region.address == reinterpret_cast<uintptr_t>(ptr));
        CHECK(ckpt_restore(bytes - 1) == -ENOMEM && ckpt_state_get() == CK_ASLEEP);
        CHECK(ckpt_restore(bytes) == 0);
        if (i == 0) {
            CHECK(ckpt_rollback_restore() == 0);
            CHECK(ckpt_saved_bytes() == bytes && ckpt_restore(bytes) == 0);
        }
        CHECK(ckpt_unlock() == 0 && ckpt_saved_bytes() == 0);
        CHECK(aclrtMemcpy(copy.data(), bytes, ptr, bytes, ACL_MEMCPY_DEVICE_TO_HOST) == 0);
        CHECK(copy == orig && pid == getpid());
        CHECK(ckpt_probe(device, &caps) == 0);
        CHECK(caps.verified == (CK_DID_BACKUP | CK_DID_DETACH | CK_DID_RESTORE));
        std::printf("round=%d pid=%d address=%p bytes=%zu native=%u verified=%u\n",
                    i, pid, ptr, bytes, caps.native_snapshot, caps.verified);
    }
    ckpt_free(ptr, bytes, device, nullptr);
    CHECK(ckpt_state_get() == CK_RUNNING);
    CHECK(aclrtResetDeviceForce(device) == 0);
    CHECK(aclFinalize() == 0);
    return EXIT_SUCCESS;
}
