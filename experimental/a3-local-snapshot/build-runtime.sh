#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export CMAKE_POLICY_VERSION_MINIMUM=3.5
cmake -S ascend-runtime -B rt-build -DENABLE_OPEN_SRC=True -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_INSTALL_PREFIX="$PWD/rt-local" \
  -DASCEND_INSTALL_PATH="$ASCEND_HOME_PATH" -DCANN_3RD_LIB_PATH="$PWD/runtime-cache" \
  -DENABLE_BUILD_DEVICE=OFF -DENABLE_SIGN=OFF -DENABLE_UT=OFF -DPACKAGE_TYPE=run \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
cmake --build rt-build --target runtime runtime_v100 -j 12
