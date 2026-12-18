#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
ulimit -c 0
mkdir -p results
g++ -std=c++17 -I"$ASCEND_HOME_PATH/include" -I"$ASCEND_HOME_PATH/include/driver" probes/original.cc \
  -L"$ASCEND_HOME_PATH/lib64" -L/usr/local/Ascend/driver/lib64/driver -lascendcl -lascend_hal -o original-check
for mode in "$@";do
   dir=results/"$mode"
   mkdir "$dir"
   npu-smi info >"$dir/pre.txt"
   test "$(grep -c 'No running processes found in NPU 1 ' "$dir/pre.txt")" = 1
   (
      if [[ $mode != installed ]];then export LD_LIBRARY_PATH="$PWD/$mode:$LD_LIBRARY_PATH";fi
      ldd ./original-check >"$dir/ldd"
      grep libascend_hal "$dir/ldd"
      export ASCEND_GLOBAL_LOG_LEVEL=1 ASCEND_SLOG_PRINT_TO_STDOUT=1
      rc=0
      timeout -k 4s 35s stdbuf -oL ./original-check 0 >"$dir/probe.log" 2>&1 || rc=$?
      echo "$rc" >"$dir/status"
      grep -E 'halSupportFeature\(|Lock rc|Backup flags|ERROR|\[ERR' "$dir/probe.log"|tail -10|cut -c1-195 || true
      echo "$mode exit $rc"
   )
   sleep 3
   npu-smi info >"$dir/post.txt"
done
