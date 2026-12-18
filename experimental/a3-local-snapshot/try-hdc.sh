#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
f=src/sdk_driver/hdc/command/ioctl/hdcdrv_cmd_ioctl.h
k=/usr/local/Ascend/driver/kernel/hdc_host/hdcdrv_cmd.h
test "$(grep -c 'reserve_comm;' "$k")" = 0
test "$(grep -c 'reserve_comm;' "ascend-driver/$f")" = 38
sed -e '/unsigned long long reserve_comm;/d' -e '/struct hdcdrv_cmd_close {/,/^};/ { /unsigned int session_cur_alloc_idx;/d; /unsigned long long task_start_time;/a\    unsigned int session_cur_alloc_idx;
}' "ascend-driver/$f" >"stock-src/$f"
CMAKE_POLICY_VERSION_MINIMUM=3.5 cmake --build stock-build --target ascend_hal --parallel 12 >hdc.log 2>&1
mkdir -p hdc
cp stock-build/src/ascend_hal/build/libascend_hal.so hdc/
