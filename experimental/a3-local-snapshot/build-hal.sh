#!/bin/bash
# Build the user-mode HAL in isolation. Only omit independent packaging targets.
set -euo pipefail
cd "$(dirname "$0")"
prefix=${1:-original}
[[ $prefix =~ ^[a-z][a-z0-9_-]*$ ]] || exit 2
src="$PWD/$prefix-src"
out="$PWD/$prefix-build"
test ! -e "$src"
cp -a ascend-driver "$src"
sed -i '/rdma-core.cmake/d' "$src/cmake/external_dependencies.cmake"
sed -i '/add_subdirectory(roce)/d' "$src/src/ascend_hal/CMakeLists.txt"
cmake -S "$src" -B "$out" -DPRODUCT_SIDE=host -DENABLE_OPEN_SRC=y -DBUILD_COMPONENT=DRIVER_COMPAT \
  -DPRODUCT=ascend910B -DASCEND910_93_EX=TRUE -DC_SEC_INCLUDE=/usr/local/Ascend/driver/kernel/libc_sec/include \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_POLICY_VERSION_MINIMUM=3.5
export CMAKE_POLICY_VERSION_MINIMUM=3.5
cmake --build "$out" --target ascend_hal --parallel 16
mkdir -p "$prefix"
cp "$out/src/ascend_hal/build/libascend_hal.so" "$prefix"/
sha256sum "$prefix"/libascend_hal.so
ldd -r "$prefix"/libascend_hal.so
