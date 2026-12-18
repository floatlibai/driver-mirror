/* The legacy subscription contains only cmd_src and timeout. Apply the
 * per-subscriber checks from dms_event_distribute before converting IDs.
 * DRV_ERROR_NO_EVENT goes through halReadFaultEvent's remaining timeout loop.
 * Never swallow visibility errors or a failed host PID lookup. */
static int legacy_match_event(int dev_id, const struct dms_event_filter *filter, const struct dms_event_para *event)
{
    bool visible = false;
    int rc = uda_dev_is_exist(event->deviceid, &visible);
    const unsigned long long flags = filter->filter_flag;
    unsigned int logical = 0;
    if (rc != 0) {
        return rc;
    }
    if (!visible) {
        return DRV_ERROR_NO_EVENT;
    }
    if (dev_id != -1) {
        rc = drvDeviceGetIndexByPhyId(event->deviceid, &logical);
        if (rc != 0) {
            return rc;
        }
        if (logical != (unsigned int)dev_id) {
            return DRV_ERROR_NO_EVENT;
        }
    }
    if ((flags & ~15ULL) != 0) {
        return DRV_ERROR_NOT_SUPPORT;
    }
    if (((flags & 1U) && event->event_id != filter->event_id) ||
        ((flags & 2U) && event->severity < filter->severity) ||
        ((flags & 4U) && event->node_type != filter->node_type &&
         (event->sub_node_type == 0 || event->sub_node_type != filter->node_type))) {
        return DRV_ERROR_NO_EVENT;
    }
    if (flags & 8U) {
        int pid = 0;
        int host = (int)drvDeviceGetBareTgid();
        if (host <= 0 || memcpy_s(&pid, sizeof(pid), event->event_info, sizeof(pid)) != 0) {
            return DRV_ERROR_INNER_ERR;
        }
        if (pid != host) {
            return DRV_ERROR_NO_EVENT;
        }
    }
    return 0;
}
