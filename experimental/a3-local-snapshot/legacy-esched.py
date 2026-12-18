from pathlib import Path
def change(name,fn):
    p=Path('src')/name
    s=(Path('ascend-driver')/p).read_bytes()
    new=fn(s.decode().replace('\r\n','\n'))
    if b'\r\n' in s:new=new.replace('\n','\r\n')
    (Path('stock-src')/p).write_bytes(new.encode())
change('sdk_driver/esched/command/ioctl/esched_ioctl.h',lambda s:s.replace('    unsigned int dst_devid;\n    ESCHED_QUERY_TYPE type;', '    ESCHED_QUERY_TYPE type;'))
def query(s):
    a=s.index('\n{',s.index('drvError_t halEschedQueryInfoEx('))
    b=s.index('\n}',a)
    s=s[:a]+'''
{
    if (devId != dstDevId) {
        return DRV_ERROR_NOT_SUPPORT;
    }
    return halEschedQueryInfo(devId, type, inPut, outPut);'''+s[b:]
    return s.replace('    para.dst_devid = SCHED_INVALID_DEVID;\n','')
change('ascend_hal/esched/comm/event_sched.c',query)
# No feature bitmap on 26.2.rc1. Always require the direct split mode
# check (no SR-IOV exception).
change('ascend_hal/queue/dc/agent/client/remote/que_clt_pcie/queue_client.c',lambda s:s.replace('if (!queue_has_dev_feature(dev_id, QUEUE_FEATURE_SUPPORT_SRIOV)) {','{'))
def wait(s):
    s=query(s)
    s=s.replace('    para.input.msg_len = event_buffer->msg_len;\n    para.input.msg = event_buffer->msg;', '''    char msg[EVENT_MAX_MSG_LEN] = {0};
    para.input.msg_len = sizeof(msg);
    para.input.msg = msg;''')
    k='    event->comm.pid = para.event.pid;'
    return s.replace(k,'''    if (para.event.msg_len > sizeof(msg) || para.event.msg_len > event_buffer->msg_len ||
        (para.event.msg_len != 0 && memcpy_s(event_buffer->msg, event_buffer->msg_len, msg, para.event.msg_len) != 0)) {
        return DRV_ERROR_INVALID_VALUE;
    }
'''+k,1)
change('ascend_hal/esched/comm/event_sched.c',wait)
# Use the 26.2.rc1 CP protocol subevent numbers, verified against the matching
# kernel/inc/driver/ascend_hal_define.h. Never send later protocol commands.
def cp(s):
    import re
    ids = Path('/usr/local/Ascend/driver/kernel/inc/driver/ascend_hal_define.h').read_text()
    assert re.search(r'DRV_SUBEVENT_SVM_ADD_GRP_PROC_MSG\s*=\s*128,\s*DRV_SUBEVENT_SVM_PROCESS_CP_MMAP_MSG,\s*DRV_SUBEVENT_SVM_PROCESS_CP_MUNMAP_MSG,',ids)
    return s.replace('= DRV_SUBEVENT_SVM_PROCESS_CP_MMAP_MSG;', '= 129U;').replace('= DRV_SUBEVENT_SVM_PROCESS_CP_MUNMAP_MSG;', '= 130U;')
change('ascend_hal/svm/v2/devmm/devmm_proc_event.c',cp)
change('ascend_hal/dms/chip/soc/dms_soc.c',lambda s:s.replace('ioarg.output_len = sizeof(dms_query_chip_info_t);','''_Static_assert(sizeof(dms_query_chip_info_t) - sizeof(chip_info->resv) == 104U, "legacy chip info ABI");
    ioarg.output_len = sizeof(dms_query_chip_info_t) - sizeof(chip_info->resv);'''))
def master(s):
    return s.replace('#include "devmng_common.h"', '''#include "devmng_common.h"
#include "devdrv_ioctl.h"
#include "drv_devmng_adapt.h"''').replace('ret = DmsGetMasterDevInTheSameOs(phy_id, &tmp_value);','''{
                struct devdrv_get_device_os_para query = {phy_id, 0};
                mmIoctlBuf buf = {0};
                drv_ioctl_param_init(&buf, &query, sizeof(query));
                ret = drv_common_ioctl(&buf, DEVDRV_MANAGER_GET_MASTER_DEV_IN_THE_SAME_OS);
                tmp_value = query.master_dev_id;
            }''')
change('ascend_hal/dms/drv_devmng/ascend910/devdrv_manager_topology.c',master)
def peer(s):
    import re
    k=Path('/usr/local/Ascend/driver/kernel')
    cmds=(k/'drv_devmng_inc/devdrv_manager_common.h').read_text()
    user=(k/'npu_inc/devdrv_user_common.h').read_text()
    for name,n in [('P2P_ATTR',111),('GET_P2P_CAPABILITY',143)]:
        assert re.search(r'DEVDRV_MANAGER_'+name+r'\s+_KA_IO\(DEVDRV_MANAGER_MAGIC, '+str(n)+r'\)',cmds)
    assert 'struct devdrv_p2p_attr { unsigned int op; unsigned int dev_id; unsigned int peer_dev_id; int status; };' in ' '.join(user.split())
    s=s.replace('#include "dms_p2p_com.h"', '''#include "dms_p2p_com.h"
#include "devdrv_ioctl.h"
#include "mmpa_api.h"
void drv_ioctl_param_init(mmIoctlBuf *buf, void *in, int len);
int drv_common_ioctl(mmIoctlBuf *buf, int cmd);''')
    i=s.index('    struct urd_cmd cmd = {0};')
    j=s.index('    int ret;',i)
    s=s[:i]+'''    mmIoctlBuf buf = {0};
    struct { unsigned int op, dev_id, peer_dev_id; int status; } arg =
        {p2p_attr->op, p2p_attr->dev_id, p2p_attr->peer_dev_id, 0};
    struct { unsigned int dev_id; unsigned long long capability; } cap = {p2p_attr->dev_id, 0};
'''+s[j:]
    i=s.index('    urd_usr_cmd_fill(&cmd, DMS_MAIN_CMD_BASIC, DMS_SUBCMD_DEV_P2P_ATTR')
    j=s.index('    if (ret != 0)',i)
    return s[:i]+'''    if (p2p_attr->op == DEVDRV_P2P_CAPABILITY_QUERY) {
        drv_ioctl_param_init(&buf, &cap, sizeof(cap));
        ret = drv_common_ioctl(&buf, DEVDRV_MANAGER_GET_P2P_CAPABILITY);
        p2p_attr->capability = cap.capability;
    } else if ((p2p_attr->op == DEVDRV_P2P_QUERY || p2p_attr->op == DEVDRV_P2P_ADD ||
                p2p_attr->op == DEVDRV_P2P_DEL) && p2p_attr->type <= 1U) {
        drv_ioctl_param_init(&buf, &arg, sizeof(arg));
        ret = drv_common_ioctl(&buf, DEVDRV_MANAGER_P2P_ATTR);
        p2p_attr->status = (ret == 0) ? DRV_P2P_STATUS_ENABLE : DRV_P2P_STATUS_DISABLE;
    } else {
        return DRV_ERROR_NOT_SUPPORT;
    }
'''+s[j:]
change('ascend_hal/dms/board/dms_p2p_attr.c',peer)
