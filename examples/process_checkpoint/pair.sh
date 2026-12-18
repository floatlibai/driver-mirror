#!/bin/bash
set -eu
ulimit -c 0
export GLOO_SOCKET_IFNAME=lo HCCL_SOCKET_IFNAME=lo HCCL_IF_IP=127.0.0.1
export TASK_QUEUE_ENABLE=${TASK_QUEUE_ENABLE:-1} OMP_NUM_THREADS=2 HCCL_CONNECT_TIMEOUT=120
rc=0
timeout -k 8s 240 python -u pair.py "$@" >"$1.log" 2>&1 || rc=$?
echo "exit $rc" >>"$1.log"
tail -20 "$1.log" |cut -c1-240
npu-smi info >"$1/post.txt"
exit "$rc"
