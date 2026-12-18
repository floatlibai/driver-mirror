#pragma once
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#ifdef __cplusplus
extern "C" {
#endif

/* Cooperative one-device session, called only from its owner thread except
 * for allocator callbacks. The caller must quiesce all device submitters. */
enum ckpt_state {
    CK_RUNNING,
    CK_SAVED,
    CK_ASLEEP,
    CK_RESTORING,
    CK_FAILED
};
enum ckpt_policy {
    CK_KEEP,
    CK_DISCARD
};
/* Cooperative backend capabilities. Never reports native Feature 15. */
enum ckpt_feature {
    CK_PRIVATE_VMM = 1,
    CK_RELEASE_CONTEXT = 2,
    CK_REATTACH = 4,
    CK_RAW_BEST_EFFORT = 8
};
/* An advertised native flag is not proof of successful physical release.
 * verified remains zero until this session actually completes the operations. */
enum ckpt_observation {
    CK_DID_BACKUP = 1,
    CK_DID_DETACH = 2,
    CK_DID_RESTORE = 4
};
struct ckpt_capabilities {
    uint32_t cooperative;
    uint32_t native_snapshot;
    uint32_t verified;
    uint32_t reserved;
};
struct ckpt_region {
    uintptr_t address;
    uint64_t bytes;
    uint32_t raw, policy, mapped, saved;
};
struct ckpt_inventory {
    uint64_t regions, keep, discard, mapped, saved;
};
int ckpt_query(int device, uint32_t *features);
int ckpt_probe(int device, struct ckpt_capabilities *out);
/* Query required count with out=NULL. A short buffer is never partially filled. */
int ckpt_list(struct ckpt_region *out, size_t *count);
int ckpt_describe(struct ckpt_inventory *out);
int ckpt_covers(void *addr, size_t bytes);
int ckpt_device(void);
int ckpt_start(int device);
int ckpt_state_get(void);
int ckpt_register_acl(void *addr, size_t bytes);
int ckpt_unregister_acl(void *addr);
void *ckpt_alloc(ssize_t bytes, int device, void *stream);
void ckpt_free(void *addr, size_t bytes, int device, void *stream);
int ckpt_policy_set(void *addr, int policy);
int ckpt_backup(uint64_t host_limit);
/* Only the runtime drain is bounded. Host copies and context teardown
 * still require an external process supervisor. */
int ckpt_backup_timed(uint64_t host_limit, int32_t drain_ms);
int ckpt_cancel(void);
int ckpt_release(void);
int ckpt_restore(uint64_t device_limit);
/* Roll back a successful local restoration if a peer failed, before
 * publishing streams or allowing any device work. The image stays owned. */
int ckpt_rollback_restore(void);
int ckpt_unlock(void);
uint64_t ckpt_saved_bytes(void);
#ifdef __cplusplus
}
#endif
