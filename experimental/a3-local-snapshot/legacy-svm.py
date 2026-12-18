"""Emit a fail-closed ABI adapter for the local mounted 26.2.rc1 headers."""
import re
from pathlib import Path
target=Path('stock-src/src/ascend_hal/svm/v2/common/devmm_svm_init.c')
k=Path('/usr/local/Ascend/driver/kernel/dev_inc/inc/svm_cmd.h')
source=Path('ascend-driver/src/sdk_driver/svm/v2/command/ioctl/svm_ioctl.h')
def cmds(p):
    return {name:(kind,int(n)) for name,kind,n in re.findall(r'#define\s+(\w+)\s+(_IO\w*)\(DEVMM_SVM_MAGIC,\s*(\d+),\s*struct devmm_ioctl_arg\)',p.read_text())}
a,b=cmds(source),cmds(k)
assert b['DEVMM_SVM_ALLOC_PROC_STRUCT']==('_IOW',67)
table=['    _Static_assert(sizeof(struct devmm_ioctl_arg) == 344, "svm arg ABI");','    switch (request) {']
for name in sorted(b):
    if name not in a or name.startswith('DEVMM_SVM_PAGEFAULT_INFO_'):
        continue
    kind,n=b[name]
    assert kind==a[name][0]
    table.append(f'        case {name}: request = {kind}(DEVMM_SVM_MAGIC, {n}, struct devmm_ioctl_arg); break;')
table+=['        default: return DRV_ERROR_NOT_SUPPORT;', '    }']
s=Path(str(target).replace('stock-src/','ascend-driver/')).read_bytes()
key=b'    ret = ioctl(fd, request, arg);'
assert s.count(key)==1
target.write_bytes(s.replace(key,('\r\n'.join(table)+'\r\n').encode()+key))
