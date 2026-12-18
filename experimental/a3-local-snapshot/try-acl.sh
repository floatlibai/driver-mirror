#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
f=src/ascend_hal/pbl/commlib/drv_comm_intf.c
{ echo '#define ASCEND_EXPERIMENTAL_SVM_SLEEP 1';cat "ascend-driver/$f"; } >"stock-src/$f"
sed -i '/^#define CFG_FEATURE_DEVMNG_IOCTL 1/d; /^drvError_t drv_get_h2d_dev_info(/i #define CFG_FEATURE_DEVMNG_IOCTL 1' stock-src/src/ascend_hal/dms/drv_devmng/ascend910/devdrv_manager_run_info.c
f=src/ascend_hal/dms/fault/dms_fault.c
sed -e 's/ioarg.input_len = (unsigned int)sizeof(struct dms_read_event_ioctl);/ioarg.input_len = sizeof(input.cmd_src) + sizeof(input.timeout);/' -e 's/ioarg.input_len = sizeof(struct dms_get_event_ioctl);/ioarg.input_len = sizeof(get_event_input.dev_id);/' "ascend-driver/$f" >"stock-src/$f"
python3 legacy-fault.py
bash try-detach.sh "$1"
