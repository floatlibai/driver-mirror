// Optional Linux adapter for ordinary torch_npu caching allocator segments.
// Load only inside dedicated worker processes, before importing torch_npu.
#include "checkpoint.h"
#include <acl/acl.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>

bool ckpt_from_torch(void *caller)
{
    Dl_info info{};
    if (!dladdr(caller, &info) || !info.dli_fname)
        return false;
    const char *p = strrchr(info.dli_fname, '/');
    return strcmp(p ? p + 1 : info.dli_fname, "libtorch_npu.so") == 0;
}

static aclError route(decltype(&aclrtMalloc) real, void *caller, void **out, size_t size, aclrtMemMallocPolicy policy)
{
    if (out && size && ckpt_from_torch(caller)) {
        int target = ckpt_device();
        if (target >= 0) {
            if (getenv("CKPT_TRACE"))
                fprintf(stderr, "torch aclrtMalloc %zu policy %d\n", size, int(policy));
            if (policy == ACL_MEM_MALLOC_HUGE_FIRST || policy == ACL_MEM_MALLOC_HUGE_ONLY) {
                int device = -1;
                int rc = aclrtGetDevice(&device);
                if (rc)
                    return rc;
                if (device == target) {
                    *out = ckpt_alloc(size, device, nullptr);
                    return *out ? ACL_SUCCESS : 207001;
                }
            }
        }
    }
    return real ? real(out, size, policy) : ACL_ERROR_INTERNAL_ERROR;
}

extern "C" aclError aclrtMalloc(void **out, size_t size, aclrtMemMallocPolicy policy)
{
    static auto real = reinterpret_cast<decltype(&aclrtMalloc)>(dlsym(RTLD_NEXT, "aclrtMalloc"));
    return route(real, __builtin_return_address(0), out, size, policy);
}

extern "C" aclError aclrtMallocAlign32(void **out, size_t size, aclrtMemMallocPolicy policy)
{
    static auto real = reinterpret_cast<decltype(&aclrtMallocAlign32)>(dlsym(RTLD_NEXT, "aclrtMallocAlign32"));
    return route(real, __builtin_return_address(0), out, size, policy);
}

extern "C" aclError aclrtFree(void *ptr)
{
    static auto real = reinterpret_cast<decltype(&aclrtFree)>(dlsym(RTLD_NEXT, "aclrtFree"));
    if (ptr && ckpt_from_torch(__builtin_return_address(0)) && ckpt_covers(ptr, 1)) {
        ckpt_free(ptr, 0, ckpt_device(), nullptr);
        return ckpt_state_get() == CK_RUNNING ? ACL_SUCCESS : ACL_ERROR_INTERNAL_ERROR;
    }
    return real ? real(ptr) : ACL_ERROR_INTERNAL_ERROR;
}
