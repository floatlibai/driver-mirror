#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
f=src/ascend_hal/svm/v2/devmm/devmm_svm.c
{ echo '#define ASCEND_EXPERIMENTAL_SVM_SLEEP 1';cat "ascend-driver/$f"; } >"stock-src/$f"
r=src/ascend_hal/svm/v2/devmm/devmm_record
{ echo '#define ASCEND_EXPERIMENTAL_SVM_SLEEP 1';cat "ascend-driver/$r.c"; } >"stock-src/$r.c"
cp "ascend-driver/$r.h" "stock-src/$r.h"
CMAKE_POLICY_VERSION_MINIMUM=3.5 cmake --build stock-build --target ascend_hal --parallel 12 >detach.log 2>&1
mkdir -p "$1"
cp stock-build/src/ascend_hal/build/libascend_hal.so "$1"/
nm -D "$1"/libascend_hal.so |grep halSvmSnapshotDetach
