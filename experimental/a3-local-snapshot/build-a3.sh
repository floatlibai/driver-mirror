#!/bin/bash
# Only in a disposable test container with the matching read-only host driver mount.
set -euo pipefail
cd "$(dirname "$0")"
test -f /.dockerenv
test -z "${LD_PRELOAD:-}"
test -z "${PYTHONOPTIMIZE:-}"
grep -qx 'Version=26.2.rc1' /usr/local/Ascend/driver/version.info
grep -qx 'ascendhal_version=7.35.23' /usr/local/Ascend/driver/version.info
test "$(uname -m)" = x86_64
test -c /dev/davinci2 && test -c /dev/davinci3
test ! -e stock-src
mkdir -p results installed
npu-smi info >results/hardware.txt
grep -q 'No running processes found in NPU 1 ' results/hardware.txt
bash build-hal.sh stock >stock.log 2>&1
bash try-dms.sh
bash try-svm.sh
bash try-hdc.sh
bash try-trs.sh trs
python3 legacy-esched.py
bash try-acl.sh local-hal
bash build-runtime.sh >runtime.log 2>&1
bash stage-runtime.sh local-runtime local-hal
