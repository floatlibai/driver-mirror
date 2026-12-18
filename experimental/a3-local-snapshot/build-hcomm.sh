#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export CMAKE_POLICY_VERSION_MINIMUM=3.5
if ! command -v pkg-config >/dev/null; then
    (
        cd runtime-cache/jammy
        sha256sum -c <<'SUM'
e15c608b6a6547898ea83051f30226e7ceacb806da9c75f7d890511fa6e5e762  glib.deb
69da4190d948d0bf7444ead040791b7924bd1a08a10ec13cd7f0bb9baab09c53  pkg.deb
SUM
        dpkg-deb -x glib.deb local
        dpkg-deb -x pkg.deb local
    )
    export PATH="$PWD/runtime-cache/jammy/local/usr/bin:$PATH"
    export LD_LIBRARY_PATH="$PWD/runtime-cache/jammy/local/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
    pkg-config --version
fi
cmake -DHCOMM_ROOT_SLOTS=ON -S ascend-hcomm -B h-build -DCMAKE_BUILD_TYPE=Release -DPRODUCT_SIDE=host -DENABLE_OPEN_SRC=True \
 -DASCEND_INSTALL_PATH="$ASCEND_HOME_PATH" -DASCEND_CANN_PACKAGE_PATH="$ASCEND_HOME_PATH" \
 -DCANN_3RD_LIB_PATH="$PWD/runtime-cache" -DCMAKE_INSTALL_PREFIX="$PWD/h-stage" \
 -DENABLE_BUILD_DEVICE=OFF -DENABLE_TEST=OFF -DENABLE_ST=OFF -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
cmake --build h-build --target hcomm -j12
