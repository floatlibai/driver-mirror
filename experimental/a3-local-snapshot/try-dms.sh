#!/bin/bash
set -eu
cd "$(dirname "$0")"
cp -p ascend-driver/src/ascend_hal/pbl/urd/urd_user.c stock-src/src/ascend_hal/pbl/urd/
cp -p ascend-driver/src/ascend_hal/inc/devdrv_user_common.h stock-src/src/ascend_hal/inc/
cp -a ascend-driver/src/ascend_hal/dms/. stock-src/src/ascend_hal/dms/
python3 legacy-dms.py stock-src
CMAKE_POLICY_VERSION_MINIMUM=3.5 cmake --build stock-build --target ascend_hal --parallel 12 >dms.log 2>&1
mkdir -p dms
cp stock-build/src/ascend_hal/build/libascend_hal.so dms/
g++ -I"$ASCEND_HOME_PATH/include" -I"$ASCEND_HOME_PATH/include/driver" probes/info.cc -L/usr/local/Ascend/driver/lib64/driver -lascend_hal -o info
for d in installed stock dms; do
  LD_LIBRARY_PATH="$PWD/$d:$LD_LIBRARY_PATH" ./info >results/info-$d.txt || true
  echo "$d"; cat results/info-$d.txt
done
diff -u results/info-{installed,dms}.txt
