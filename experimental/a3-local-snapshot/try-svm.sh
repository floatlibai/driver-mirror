#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
k=/usr/local/Ascend/driver/kernel
grep -qx 'ascendhal_version=7.35.23' /usr/local/Ascend/driver/version.info
gcc -I$k/dev_inc/inc -I$k/inc/driver -include sys/types.h probes/size.c -o size
test "$(./size)" = "344 41584d43"
diff results/info-{installed,dms}.txt
python3 legacy-svm.py
CMAKE_POLICY_VERSION_MINIMUM=3.5 cmake --build stock-build --target ascend_hal --parallel 12 >svm.log 2>&1
mkdir -p abi
cp stock-build/src/ascend_hal/build/libascend_hal.so abi/
