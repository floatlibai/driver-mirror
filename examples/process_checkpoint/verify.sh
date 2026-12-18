#!/bin/bash
set -eu
ulimit -c 0
export TASK_QUEUE_ENABLE=${TASK_QUEUE_ENABLE:-0} OMP_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
rc=0
timeout -k 8s "${TIMEOUT:-180}" python -u verify.py "$@" >"$1.log" 2>&1 || rc=$?
echo "exit $rc" >>"$1.log"
tail -14 "$1.log"|cut -c1-180
sleep 3
npu-smi info >"$1/post.txt"
exit "$rc"
