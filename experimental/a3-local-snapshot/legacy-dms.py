"""Isolated ABI diagnosis for the 26.2.rc1 host only."""
from pathlib import Path
import sys
path = Path(sys.argv[1]) / 'src/ascend_hal/pbl/urd/urd_user.c'
s=path.read_text()
assert s.count('DAVINCI_INTF_MODULE_URD')==2 and s.count('ret = ioctl(fd, cmd, ioarg);')==1
s=s.replace('DAVINCI_INTF_MODULE_URD','"DMS"')
s=s.replace('ret = ioctl(fd, cmd, ioarg);','''/* kernel/dev_inc/inc/dms_cmd_def.h, dms_ioctl_arg */
    struct dms_ioctl_arg_262 {
        unsigned int msg_source, main_cmd, sub_cmd;
        const char *filter;
        unsigned int filter_len;
        void *input;
        unsigned int input_len;
        void *output;
        unsigned int output_len;
    } arg = {0, ioarg->cmd.main_cmd, ioarg->cmd.sub_cmd, ioarg->cmd.filter,
        ioarg->cmd.filter_len, ioarg->cmd_para.input, ioarg->cmd_para.input_len,
        ioarg->cmd_para.output, ioarg->cmd_para.output_len};
    _Static_assert(sizeof(arg) == 64, "unexpected legacy DMS ABI");
    if (cmd == URD_CONFIG_IOCTL_CMD) {
        return DRV_ERROR_NOT_SUPPORT;
    }
    ret = ioctl(fd, (cmd == URD_QUERY_IOCTL_CMD) ? URD_IOCTL_CMD : cmd, &arg);''')
path.write_text(s)
base=Path(sys.argv[1])/'src/ascend_hal/dms'
def edit(p,src,dst):
    path=base/p
    s=path.read_text()
    assert src in s
    path.write_text(s.replace(src,dst))
edit('drv_devmng/ascend910/devdrv_manager_run_info.c','"asdrv_pbl"','"drv_davinci_intf_host"')
for p in ('dc/dms_user_common_adapt.c','common/dms_user_common.c'):
    edit(p,'DAVINCI_INTF_MODULE_URD','"DMS"')
p='common/dms_user_common.c'
s=(base/p).read_text().replace('    struct urd_ioctl_arg urd_ioarg = {0};','')
s=s[:s.index('    /* ioarg translate')] + '''    ioctlBuf.inbuf = (void *)ioarg;
    ioctlBuf.inbufLen = sizeof(*ioarg);
''' + s[s.index('    ioctlBuf.outbuf = ioctlBuf.inbuf;'):]
s=s.replace('ret = ioctl(fd, cmd, ioarg);','''struct dms_ioctl_arg arg = {0, ioarg->cmd.main_cmd, ioarg->cmd.sub_cmd, ioarg->cmd.filter,
        ioarg->cmd.filter_len, ioarg->cmd_para.input, ioarg->cmd_para.input_len,
        ioarg->cmd_para.output, ioarg->cmd_para.output_len};
    _Static_assert(sizeof(arg) == 64, "unexpected legacy DMS ABI");
    if (cmd == URD_CONFIG_IOCTL_CMD) {
        return DRV_ERROR_NOT_SUPPORT;
    }
    ret = ioctl(fd, (cmd == URD_QUERY_IOCTL_CMD) ? URD_IOCTL_CMD : cmd, &arg);''')
(base/p).write_text(s)
base=base.parent
p='inc/devdrv_user_common.h'
s=(base/p).read_bytes().decode().replace('\r\n','\n')
start=s.index('struct devdrv_manager_hccl_devinfo {')
end=s.index('};',start)
body=s[start:end]
body=body.replace('long long ctrl_cpu_occupy_bitmap','int ctrl_cpu_occupy_bitmap').replace('long long ai_cpu_bitmap','int ai_cpu_bitmap')
body=body.replace('    unsigned int ts_num;', '    unsigned int num_dev;\n    unsigned int devids[DEVDRV_MAX_DAVINCI_NUM];\n    unsigned int ts_num;')
body=body.replace('    unsigned int host_device_connect_type;\n','')
body=body.replace('    unsigned long long real_time_ms;\n','').replace('    unsigned char product_type;', '    unsigned long long real_time_ms;\n    /* following fields not returned by the legacy kernel */\n    unsigned int host_device_connect_type;\n    unsigned char product_type;')
s=s[:start]+body+s[end:]
(base/p).write_bytes(s.replace('\n','\r\n').encode())
p=base/'dms/drv_devmng/ascend910/devdrv_manager_run_info.c'
s=p.read_text().replace('struct devdrv_manager_devids','struct devdrv_manager_hccl_devinfo')
p.write_text(s)
