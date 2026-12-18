"""Limited 910_9382 host adaptation for the legacy eSched/TRS ioctl dialect."""
from pathlib import Path
def edit(f,func):
    src=Path('ascend-driver/src')/f
    data=src.read_bytes()
    s=data.decode().replace('\r\n','\n')
    out=func(s)
    assert out!=s
    if b'\r\n' in data:out=out.replace('\n','\r\n')
    (Path('stock-src/src')/f).write_bytes(out.encode())
def esched(s):
    # Legacy kernel does not implement ESCHED_FEATURE_GET. The only feature
    # consumed by this host code is the Cloud V4 predicate. Require 910_9382
    # on every visible device and reject all other versions.
    start=s.index('    static struct esched_feature_get_arg all_features;')
    end=s.index('\n}', start)
    return '#include "ascend_hal.h"\n#include <string.h>\n'+s[:start]+'''    uint32_t count = 0;
    uint32_t devs[ESCHED_FEATURE_DEV_NUM] = {0};
    uint32_t i;
    (void)fd;
    if (drvGetDevNum(&count) != DRV_ERROR_NONE || count == 0 || count > ESCHED_FEATURE_DEV_NUM ||
        drvGetDevIDs(devs, count) != DRV_ERROR_NONE) {
        return DRV_ERROR_INVALID_DEVICE;
    }
    for (i = 0; i < count; i++) {
        char soc[64] = {0};
        if (devs[i] >= ESCHED_FEATURE_DEV_NUM || halGetSocVersion(devs[i], soc, sizeof(soc)) != DRV_ERROR_NONE ||
            strcmp(soc, "Ascend910_9382") != 0) {
            return DRV_ERROR_NOT_SUPPORT;
        }
        g_esched_dev_feature[devs[i]][ESCHED_SOC_PLATFORM_CLOUD_V4] = 0;
    }
    return DRV_ERROR_NONE;'''+s[end:]
edit('ascend_hal/esched/esched_host_adapt.c',esched)
def header(s):
    s=s.replace('    struct trs_res_id_usr_para usr_para;\n','')
    s=s.replace('    uint8_t sq_mem_local_flag;\n','')
    s=s.replace('    uint8_t uio_flag;','    uint8_t uio_flag;\n    uint8_t sq_mem_local_flag;')
    return s.replace("27, struct halSqCqInputInfo","25, struct halSqCqInputInfo").replace("28, struct halSqCqInputInfo","26, struct halSqCqInputInfo")
edit('sdk_driver/trsdrv/trs/trs_core/command/ioctl/trs_ioctl.h',header)
def guard(s):
    key='    int ret, errno_tmp;\n\n    do {'
    assert s.count(key)==1
    return s.replace(key,'''    int ret, errno_tmp;
    if (cmd == TRS_SET_CLOSE_TYPE || cmd == TRS_UB_INFO_QUERY || cmd == TRS_DMA_DESC_CREATE ||
        cmd == TRS_TS_CMDLIST_MAP_UNMAP) {
        return DRV_ERROR_NOT_SUPPORT;
    }

    do {''')
edit('ascend_hal/trs/core/trs_dev_drv.c',guard)
p=Path("stock-src/src/ascend_hal/trs/core/trs_dev_drv.c")
s=p.read_bytes()
needle=b"ret = trs_dev_feature_query(dev_id, &dev_ctx[dev_id].feature_bitmap);"
assert s.count(needle)==1
p.write_bytes(s.replace(needle,needle+b"""
        /* Legacy DMS lacks the optional bitmap. No TRS bits are defined in
         * this ABI. Report all queried optional capabilities as unavailable. */
        _Static_assert(TRS_FEATURE_MAX == 0, "audit TRS features for legacy ABI");
        if (ret == DRV_ERROR_NOT_SUPPORT) {
            (void)memset_s(&dev_ctx[dev_id].feature_bitmap, sizeof(trs_feat_bitmap_t), 0, sizeof(trs_feat_bitmap_t));
            dev_ctx[dev_id].feature_inited = true;
            return DRV_ERROR_NONE;
        }""".replace(b"\n",b"\r\n")))
