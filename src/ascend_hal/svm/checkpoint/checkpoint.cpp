// Experimental Ascend HAL extension. Only private, enrolled allocations
// and a dedicated, drained, single-device runtime are supported.
#include "checkpoint.h"
#include <acl/acl.h>
#include <driver/ascend_hal.h>
#include <unistd.h>
#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstdio>
#include <map>
#include <mutex>
#include <thread>

namespace {
struct Region {
    size_t bytes;
    bool raw;
    bool mapped = true;
    bool keep = true;
    drv_mem_handle_t *handle = nullptr;
    void *image = nullptr;
};
struct Session {
    std::mutex lock;
    int device = -1;
    int state = CK_RUNNING;
    pid_t pid = getpid();
    uint32_t verified = 0;
    std::thread::id owner;
    std::map<void *, Region> regions;
};
// Torch may release storage from its exit handlers after C++ static destruction.
Session &session()
{
    static auto *s = new Session;
    return *s;
}
#define GUARD()          \
    auto &s = session(); \
    std::lock_guard<std::mutex> guard(s.lock)
#define REQUIRE_STATE(x)                                                                  \
    do {                                                                                  \
        if (s.pid != getpid() || s.device < 0 || s.owner != std::this_thread::get_id()) { \
            return -EPERM;                                                                \
        }                                                                                 \
        if (s.state != (x)) {                                                             \
            return -EBUSY;                                                                \
        }                                                                                 \
    } while (false)
constexpr size_t page = 2UL << 20;

drv_mem_prop properties(int device)
{
    drv_mem_prop prop{};
    prop.side = MEM_DEV_SIDE;
    prop.devid = device;
    prop.pg_type = MEM_HUGE_PAGE_TYPE;
    prop.mem_type = MEM_HBM_TYPE;
    return prop;
}

int map_pages(int device, void *base, Region &r)
{
    auto prop = properties(device);
    int rc = halMemCreate(&r.handle, r.bytes, &prop, 0);
    if (rc)
        return rc;
    rc = halMemMap(base, r.bytes, 0, r.handle, 0);
    if (!rc)
        r.mapped = true;
    return rc;
}

int detach(void *base, Region &r)
{
    if (r.mapped) {
        int rc = r.raw ? aclrtFree(base) : int(halMemUnmap(base));
        if (rc)
            return rc;
        r.mapped = false;
    }
    if (r.handle) {
        int rc = halMemRelease(r.handle);
        if (rc)
            return rc;
        r.handle = nullptr;
    }
    return 0;
}

int attach(int device, void *base, Region &r)
{
    if (!r.raw)
        return map_pages(device, base, r);
    // Direct ACL allocation has no VA reservation. Never substitute a
    // different address, even if the CPU image is intact.
    void *tmp = nullptr;
    int rc = aclrtMalloc(&tmp, r.bytes, ACL_MEM_MALLOC_HUGE_FIRST);
    if (rc)
        return rc;
    if (tmp != base) {
        if (aclrtFree(tmp)) {
            session().state = CK_FAILED;
            return -EIO;
        }
        return -EADDRNOTAVAIL;
    }
    r.mapped = true;
    return 0;
}

int transfer(void *base, const Region &r, bool restore)
{
    for (size_t i = 0; i < r.bytes;) {
        size_t n = std::min<size_t>(r.bytes - i, 64UL << 20);
        auto *host = static_cast<char *>(r.image) + i;
        auto *dev = static_cast<char *>(base) + i;
        int rc = restore ? aclrtMemcpy(dev, n, host, n, ACL_MEMCPY_HOST_TO_DEVICE) :
                           aclrtMemcpy(host, n, dev, n, ACL_MEMCPY_DEVICE_TO_HOST);
        if (rc)
            return rc;
        i += n;
    }
    return 0;
}

void clear(Session &s)
{
    for (auto &[addr, r] : s.regions) {
        free(r.image);
        r.image = nullptr;
    }
}

int release_all(Session &s)
{
    for (auto &[addr, r] : s.regions) {
        int rc = detach(addr, r);
        if (rc) {
            s.state = CK_FAILED;
            return rc;
        }
    }
    // This drops the caller's process context, never performs a board reset.
    int rc = aclrtResetDeviceForce(s.device);
    s.state = rc ? CK_FAILED : CK_ASLEEP;
    return rc;
}
} // namespace

int ckpt_query(int device, uint32_t *features)
{
    if (!features)
        return -EINVAL;
    *features = 0;
    if (device < 0)
        return -EINVAL;
    int current = -1;
    int rc = aclrtGetDevice(&current);
    if (rc || current != device)
        return rc ? rc : -ENODEV;
    auto prop = properties(device);
    size_t minimum = 0;
    rc = halMemGetAllocationGranularity(&prop, MEM_ALLOC_GRANULARITY_MINIMUM, &minimum);
    if (rc)
        return rc;
    if (!minimum || page % minimum)
        return -ENOTSUP;
    *features = CK_PRIVATE_VMM | CK_RELEASE_CONTEXT | CK_REATTACH | CK_RAW_BEST_EFFORT;
    return 0;
}

int ckpt_probe(int device, ckpt_capabilities *out)
{
    if (!out)
        return -EINVAL;
    *out = {};
    GUARD();
    if (s.pid != getpid() || s.state != CK_RUNNING)
        return -EBUSY;
    if (s.device >= 0 && (s.device != device || s.owner != std::this_thread::get_id()))
        return -EPERM;
    int rc = ckpt_query(device, &out->cooperative);
    if (rc)
        return rc;
    out->native_snapshot = halSupportFeature(device, FEATURE_SVM_PROCESS_DEVICE_MEM_SNAPSHOT);
    out->verified = s.verified;
    return 0;
}

int ckpt_list(ckpt_region *out, size_t *count)
{
    GUARD();
    if (!count || s.pid != getpid() || s.device < 0)
        return -EINVAL;
    size_t capacity = out ? *count : 0;
    *count = s.regions.size();
    if (!out)
        return 0;
    if (capacity < *count)
        return -ENOSPC;
    for (const auto &[addr, r] : s.regions) {
        *out++ = {reinterpret_cast<uintptr_t>(addr), r.bytes, r.raw,
                  r.keep ? CK_KEEP : CK_DISCARD, r.mapped, r.image != nullptr};
    }
    return 0;
}

int ckpt_device()
{
    GUARD();
    return s.pid == getpid() ? s.device : -1;
}

int ckpt_describe(ckpt_inventory *out)
{
    GUARD();
    if (!out || s.pid != getpid() || s.device < 0)
        return -EINVAL;
    *out = {};
    for (const auto &[addr, r] : s.regions) {
        out->regions++;
        (r.keep ? out->keep : out->discard) += r.bytes;
        if (r.mapped)
            out->mapped += r.bytes;
        if (r.image)
            out->saved += r.bytes;
    }
    return 0;
}

int ckpt_covers(void *addr, size_t bytes)
{
    GUARD();
    if (!addr || !bytes || s.pid != getpid())
        return 0;
    auto it = s.regions.find(addr);
    return it != s.regions.end() && !it->second.raw && it->second.bytes >= bytes;
}

int ckpt_start(int device)
{
    GUARD();
    if (s.device >= 0 || device < 0 || s.pid != getpid())
        return -EINVAL;
    uint32_t features = 0;
    int rc = ckpt_query(device, &features);
    if (rc)
        return rc;
    s.owner = std::this_thread::get_id();
    s.device = device;
    return 0;
}

int ckpt_state_get()
{
    GUARD();
    return s.state;
}

int ckpt_register_acl(void *addr, size_t bytes)
{
    GUARD();
    REQUIRE_STATE(CK_RUNNING);
    if (!addr || !bytes)
        return -EINVAL;
    uintptr_t begin = reinterpret_cast<uintptr_t>(addr);
    if (bytes > UINTPTR_MAX - begin)
        return -EOVERFLOW;
    auto next = s.regions.lower_bound(addr);
    if (next != s.regions.end() && reinterpret_cast<uintptr_t>(next->first) < begin + bytes)
        return -EEXIST;
    if (next != s.regions.begin()) {
        auto prev = std::prev(next);
        if (begin - reinterpret_cast<uintptr_t>(prev->first) < prev->second.bytes)
            return -EEXIST;
    }
    // A suballocation cannot be freed safely. HAL reports the padded
    // allocation extent, so the caller must still supply the logical size.
    DVdeviceptr allocation = 0;
    size_t extent = 0;
    int range_rc = halMemGetAddressRange(begin, &allocation, &extent);
    if (range_rc)
        return range_rc;
    if (allocation != begin || bytes > extent)
        return -ERANGE;
    for (auto ptr : {begin, begin + bytes - 1}) {
        aclrtPtrAttributes attr{};
        int rc = aclrtPointerGetAttributes(reinterpret_cast<void *>(ptr), &attr);
        if (rc)
            return rc;
        if (attr.location.type != ACL_MEM_LOCATION_TYPE_DEVICE || attr.location.id != static_cast<unsigned>(s.device))
            return -EXDEV;
    }
    try {
        if (!s.regions.emplace(addr, Region{bytes, true}).second)
            return -EEXIST;
    } catch (...) {
        return -ENOMEM;
    }
    return 0;
}

int ckpt_unregister_acl(void *addr)
{
    GUARD();
    REQUIRE_STATE(CK_RUNNING);
    auto it = s.regions.find(addr);
    if (it == s.regions.end() || !it->second.raw)
        return -ENOENT;
    s.regions.erase(it);
    return 0;
}

void *ckpt_alloc(ssize_t bytes, int device, void *)
{
    GUARD();
    if (device != s.device || device < 0 || bytes <= 0 || s.state != CK_RUNNING || s.pid != getpid())
        return nullptr;
    size_t n = (size_t(bytes) + page - 1) & ~(page - 1);
    void *base = nullptr;
    if (halMemAddressReserve(&base, n, 0, nullptr, 0))
        return nullptr;
    Region r{n, false, false};
    if (!map_pages(device, base, r)) {
        try {
            if (s.regions.emplace(base, r).second)
                return base;
        } catch (...) {
        }
    }
    if (detach(base, r) || halMemAddressFree(base))
        s.state = CK_FAILED;
    return nullptr;
}

void ckpt_free(void *addr, size_t, int, void *)
{
    GUARD();
    auto it = s.regions.find(addr);
    if (s.state != CK_RUNNING || s.pid != getpid() || it == s.regions.end() || it->second.raw ||
        detach(addr, it->second) || halMemAddressFree(addr)) {
        s.state = CK_FAILED;
        fprintf(stderr, "ckpt_free failed for %p\n", addr);
        return;
    }
    s.regions.erase(it);
}

int ckpt_policy_set(void *addr, int policy)
{
    GUARD();
    REQUIRE_STATE(CK_RUNNING);
    auto it = s.regions.find(addr);
    if (it == s.regions.end() || (policy != CK_KEEP && policy != CK_DISCARD))
        return -EINVAL;
    it->second.keep = policy == CK_KEEP;
    return 0;
}

uint64_t ckpt_saved_bytes()
{
    GUARD();
    uint64_t n = 0;
    for (const auto &[addr, r] : s.regions)
        if (r.image)
            n += r.bytes;
    return n;
}

int ckpt_backup(uint64_t host_limit)
{
    return ckpt_backup_timed(host_limit, 30000);
}

int ckpt_backup_timed(uint64_t host_limit, int32_t drain_ms)
{
    if (drain_ms <= 0)
        return -EINVAL;
    GUARD();
    REQUIRE_STATE(CK_RUNNING);
    if (s.regions.empty())
        return -ENODATA;
    int current = -1;
    int rc = aclrtGetDevice(&current);
    if (rc || current != s.device)
        return rc ? rc : -EXDEV;
    for (const auto &[addr, r] : s.regions) {
        if (!r.keep)
            continue;
        if (r.bytes > host_limit)
            return -ENOMEM;
        host_limit -= r.bytes;
    }
    rc = aclrtSynchronizeDeviceWithTimeout(drain_ms);
    if (rc)
        return rc;
    for (auto &[addr, r] : s.regions) {
        if (!r.keep)
            continue;
        if (!(r.image = malloc(r.bytes))) {
            clear(s);
            return -ENOMEM;
        }
        rc = transfer(addr, r, false);
        if (rc) {
            clear(s);
            return rc;
        }
    }
    s.verified |= CK_DID_BACKUP;
    s.state = CK_SAVED;
    return 0;
}

int ckpt_cancel()
{
    GUARD();
    REQUIRE_STATE(CK_SAVED);
    clear(s);
    s.state = CK_RUNNING;
    return 0;
}

int ckpt_release()
{
    GUARD();
    REQUIRE_STATE(CK_SAVED);
    int current = -1;
    int rc = aclrtGetDevice(&current);
    if (rc || current != s.device)
        return rc ? rc : -EXDEV;
    rc = release_all(s);
    if (!rc)
        s.verified |= CK_DID_DETACH;
    return rc;
}

int ckpt_restore(uint64_t device_limit)
{
    GUARD();
    REQUIRE_STATE(CK_ASLEEP);
    int rc = aclrtSetDevice(s.device);
    if (rc)
        return rc;
    for (auto &[addr, r] : s.regions) {
        rc = r.bytes > device_limit ? -ENOMEM : attach(s.device, addr, r);
        if (!rc && r.keep)
            rc = transfer(addr, r, true);
        if (rc) {
            if (s.state == CK_FAILED)
                return rc;
            int cleanup = release_all(s);
            return cleanup ? cleanup : rc;
        }
        device_limit -= r.bytes;
    }
    s.state = CK_RESTORING;
    return 0;
}

int ckpt_rollback_restore()
{
    GUARD();
    REQUIRE_STATE(CK_RESTORING);
    int current = -1;
    int rc = aclrtGetDevice(&current);
    if (rc || current != s.device)
        return rc ? rc : -EXDEV;
    return release_all(s);
}

int ckpt_unlock()
{
    GUARD();
    REQUIRE_STATE(CK_RESTORING);
    s.verified |= CK_DID_RESTORE;
    clear(s);
    s.state = CK_RUNNING;
    return 0;
}
