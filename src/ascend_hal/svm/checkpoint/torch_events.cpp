// Only for drained, private, single-device torch_npu workers. No exported
// events, graph-external event dependencies or cross-epoch timing.
#include <acl/acl.h>
#include <atomic>
#include <cerrno>
#include <dlfcn.h>
#include <mutex>
#include <unordered_map>

bool ckpt_from_torch(void *);
namespace {
struct Event {
    aclrtEvent handle;
    uint32_t flags;
    bool recorded;
    bool extended;
};
struct Events {
    std::mutex mutex;
    std::unordered_map<aclrtEvent, Event> tracked;
    std::atomic<bool> enabled{false};
    bool detached = false;
};
Events &events()
{
    static auto *p = new Events;
    return *p;
}
#define NEXT(name) reinterpret_cast<decltype(&name)>(dlsym(RTLD_NEXT, #name))

aclError create(aclrtEvent *out, uint32_t flags, bool extended, void *caller)
{
    static auto ex = NEXT(aclrtCreateEventExWithFlag);
    static auto normal = NEXT(aclrtCreateEventWithFlag);
    auto fn = extended ? ex : normal;
    if (!fn)
        return ACL_ERROR_INTERNAL_ERROR;
    auto &pool = events();
    if (!out || !pool.enabled || !ckpt_from_torch(caller))
        return fn(out, flags);
    if (flags & ACL_EVENT_IPC)
        return ACL_ERROR_INVALID_PARAM;
    aclrtEvent raw = nullptr;
    int rc = fn(&raw, flags);
    if (rc)
        return rc;
    // Stable tokens prevent address reuse from aliasing an older epoch.
    try {
        std::lock_guard<std::mutex> guard(pool.mutex);
        if (!pool.detached) {
            auto node = new char;
            try {
                pool.tracked.emplace(node, Event{raw, flags, false, extended});
            } catch (...) {
                delete node;
                throw;
            }
            *out = node;
            return 0;
        }
    } catch (...) {
    }
    NEXT(aclrtDestroyEvent)(raw);
    return ACL_ERROR_INTERNAL_ERROR;
}

aclrtEvent resolve(aclrtEvent token, int recorded = -1)
{
    auto &pool = events();
    if (!pool.enabled)
        return token;
    std::lock_guard<std::mutex> guard(pool.mutex);
    auto it = pool.tracked.find(token);
    if (it == pool.tracked.end())
        return token;
    if (recorded != -1)
        it->second.recorded = recorded;
    return it->second.handle;
}
} // namespace

extern "C" void ckpt_events_enable()
{
    events().enabled = true;
}

extern "C" int ckpt_events_detach()
{
    auto &pool = events();
    std::lock_guard<std::mutex> guard(pool.mutex);
    if (pool.detached)
        return -EBUSY;
    // Device close owns destruction. Never forward old handles after close.
    pool.detached = true;
    for (auto &pair : pool.tracked)
        pair.second.handle = nullptr;
    return 0;
}

extern "C" int ckpt_events_attach(aclrtStream stream, size_t *count)
{
    auto &pool = events();
    std::lock_guard<std::mutex> guard(pool.mutex);
    if (!pool.detached || !count)
        return -EINVAL;
    *count = 0;
    auto record = NEXT(aclrtRecordEvent);
    for (auto &pair : pool.tracked) {
        auto &e = pair.second;
        auto fn = e.extended ? NEXT(aclrtCreateEventExWithFlag) : NEXT(aclrtCreateEventWithFlag);
        int rc = fn(&e.handle, e.flags);
        if (rc)
            return rc;
        if (e.recorded && (rc = record(e.handle, stream)))
            return rc;
        ++*count;
    }
    pool.detached = false;
    return 0;
}

extern "C" aclError aclrtCreateEventExWithFlag(aclrtEvent *out, uint32_t flags)
{
    return create(out, flags, true, __builtin_return_address(0));
}

extern "C" aclError aclrtCreateEventWithFlag(aclrtEvent *out, uint32_t flags)
{
    return create(out, flags, false, __builtin_return_address(0));
}

extern "C" aclError aclrtDestroyEvent(aclrtEvent event)
{
    static auto fn = NEXT(aclrtDestroyEvent);
    auto &pool = events();
    {
        std::lock_guard<std::mutex> guard(pool.mutex);
        auto it = pool.tracked.find(event);
        if (it != pool.tracked.end()) {
            auto token = event;
            event = it->second.handle;
            pool.tracked.erase(it);
            delete static_cast<char *>(token);
            if (!event)
                return 0;
        }
    }
    return fn(event);
}

#define FORWARD(name, signature, args) \
    extern "C" aclError name signature { \
        static auto fn = NEXT(name); \
        return fn ? fn args : ACL_ERROR_INTERNAL_ERROR; \
    }
FORWARD(aclrtRecordEvent, (aclrtEvent e, aclrtStream s), (resolve(e, 1), s))
FORWARD(aclrtRecordEventWithFlag, (aclrtEvent e, aclrtStream s, uint32_t f), (resolve(e, 1), s, f))
FORWARD(aclrtResetEvent, (aclrtEvent e, aclrtStream s), (resolve(e, 0), s))
FORWARD(aclrtSynchronizeEvent, (aclrtEvent e), (resolve(e)))
FORWARD(aclrtSynchronizeEventWithTimeout, (aclrtEvent e, int32_t t), (resolve(e), t))
FORWARD(aclrtStreamWaitEvent, (aclrtStream s, aclrtEvent e), (s, resolve(e)))
FORWARD(aclrtStreamWaitEventWithFlag, (aclrtStream s, aclrtEvent e, uint32_t t, uint32_t f), (s, resolve(e), t, f))
FORWARD(aclrtStreamWaitEventWithTimeout, (aclrtStream s, aclrtEvent e, int32_t t), (s, resolve(e), t))
FORWARD(aclrtQueryEventStatus, (aclrtEvent e, aclrtEventRecordedStatus *v), (resolve(e), v))
FORWARD(aclrtQueryEventWaitStatus, (aclrtEvent e, aclrtEventWaitStatus *v), (resolve(e), v))
FORWARD(aclrtEventElapsedTime, (float *ms, aclrtEvent a, aclrtEvent b), (ms, resolve(a), resolve(b)))
FORWARD(aclrtEventGetTimestamp, (aclrtEvent e, uint64_t *v), (resolve(e), v))
