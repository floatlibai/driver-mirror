#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 legacy-trs.py
CMAKE_POLICY_VERSION_MINIMUM=3.5 cmake --build stock-build --target ascend_hal --parallel 12 >trs.log 2>&1
mkdir -p "$1"
cp stock-build/src/ascend_hal/build/libascend_hal.so "$1"/
