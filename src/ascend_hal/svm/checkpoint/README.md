# Cooperative Ascend process checkpoint

This experimental companion library links to an installed host HAL and CANN.
It owns private device allocations in a dedicated single-device process.
Build with `bash build.sh` in this directory, or use
`cmake -S . -B build && cmake --build build`. The full driver build can opt
in with `-DASCEND_BUILD_CHECKPOINT=ON`. Installing, unloading or replacing
system drivers is unnecessary for the standalone build.

## Ownership

Call `aclrtSetDevice` first. The owner thread calls `ckpt_start` once.
The session lasts for the process lifetime. Never fork an active session.
Each rank must hold an exclusive reference to its own contexts, events,
and streams. Another process can hold a separate context on the same die.
Quiesce submitters, stop scheduling, release cross-rank communication and
graph registrations, and drain pending operations before creating an image.
Refuse IPC, RDMA registrations, user-managed contexts, peer mappings, or
shared handles that the caller cannot track. The extension cannot discover
all third-party device users.

* Private allocations use `ckpt_alloc` and `ckpt_free`. The HAL reservation
  survives removal of its HBM mapping. KEEP data is copied in chunks of
  at most 64 MiB. DISCARD data must be initialized after restore.
* An optional Linux preload library redirects direct libtorch_npu.so
  HUGE_FIRST and HUGE_ONLY allocator calls into this allocator. Validate
  every active PyTorch segment against the registered pools or `ckpt_covers`.
  Leave CaMem allocation, offload and remapping to the application.
* `ckpt_register_acl` is a best-effort path for a private whole allocation
  obtained with aclrtMalloc and HUGE_FIRST. The caller supplies the exact
  logical length. HAL reports a padded extent. The range check rejects an
  interior pointer and lengths exceeding that extent. The runtime may assign
  a different VA during restoration, in which case restoration fails with
  -EADDRNOTAVAIL. Unregister before calling aclrtFree in RUNNING.

## Lifecycle

| API | Prerequisite | Result |
| --- | --- | --- |
| ckpt_probe | selected device, RUNNING | Report cooperative interfaces, native feature flag and historical session observations separately |
| ckpt_backup_timed | RUNNING, drained callers | Bound the device drain in milliseconds, check the host budget, copy KEEP regions and enter SAVED |
| ckpt_cancel | SAVED | Drop the image and return to RUNNING |
| ckpt_release | SAVED, all ranks prepared | Detach all owned mappings and close the process device context with aclrtResetDeviceForce. Keep the image in ASLEEP |
| ckpt_restore | ASLEEP, borrower has returned HBM | Select the device, recreate mappings, restore bytes and enter RESTORING |
| ckpt_rollback_restore | RESTORING, before publishing device handles | Detach again and keep the image in ASLEEP |
| ckpt_unlock | RESTORING, all ranks ready | Free images and return to RUNNING |

Device drain defaults to 30 seconds. Budgets are byte limits. The caller must
reserve host headroom across workers. Driver calls, allocation and copying
still need an external watchdog. Invalid states return -EBUSY. Most local
errors are negative errno values. Vendor calls may return positive ACL or
HAL errors. Consult `ckpt_state_get` after any error. Retry restore only in
ASLEEP. Isolate and terminate a FAILED session. Do not resume a partially
restored group.

ASLEEP means local mappings were detached. Require a physical-card HBM
sample and unanimous CPU-side confirmation before lending memory.
`ckpt_describe` and `ckpt_list` report the registered regions only.
`CK_DID_DETACH` records a successful local release call. It makes no claim
about card-wide consumption. Before resuming inference, recover streams,
rebind cached kernels to the new context, and restore the upper-layer
mappings, HCCL groups and graphs. Remain paused until every rank completes.

## On-device check and event adapter

Configure with `-DCKPT_BUILD_SMOKE=ON`, then run `build/checkpoint_smoke 0`
on an unused logical device. The executable checks bytes, pointers and
rollback. Measure physical HBM independently for acceptance.

The optional torch bridge has a separate event lifecycle. In an isolated
worker enable tracking before first event creation. Quiesce all streams
and release graph and HCCL resources. Call ckpt_events_detach immediately
before closing the context. After successful group restore, recover the
framework streams, call ckpt_events_attach with a valid stream, then
synchronize that stream. Any failure after event detach or during rebind
is terminal for that worker. The bridge substitutes private tokens at the
torch_npu ACL boundary and rebuilds previously recorded events on a
drained stream. Never pass these tokens to other libraries, IPC, tracing
extensions or unwrapped runtime APIs. Timings from an earlier context
are not preserved.
