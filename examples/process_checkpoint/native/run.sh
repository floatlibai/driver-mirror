#!/bin/bash
set -eu
cd "$(dirname "$0")"
ulimit -c 0
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2
export ASCEND_GLOBAL_LOG_LEVEL=3 ASCEND_SLOG_PRINT_TO_STDOUT=1 ASCEND_PROCESS_LOG_PATH=$PWD/snapshot-logs
mkdir -p results "$ASCEND_PROCESS_LOG_PATH"
rc=0
timeout -k 8s 160s python -u probe.py "$@" >"results/$5.log" 2>&1 || rc=$?
echo "exit $rc" >>"results/$5.log"
cat "results/$5.log" | cut -c1-245
npu-smi info >"results/$5-end.txt"
exit "$rc"
