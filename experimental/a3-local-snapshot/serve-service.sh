#!/bin/bash
# Run in a private, disposable container, with stock library paths.
set -euo pipefail
umask 077
ulimit -c 0
cd "$(dirname "$0")"
root=$PWD
run=${1:?fresh run name}
mode=${2:?dense, tp, mtp or dp}
[[ $run =~ ^[a-zA-Z][a-zA-Z0-9_-]*$ && $root =~ ^/[a-zA-Z0-9_./-]+$ ]]
[[ -z ${LD_PRELOAD:-} && -z ${PYTHONOPTIMIZE:-} && $LD_LIBRARY_PATH != *local-runtime* && $LD_LIBRARY_PATH != *local-comm* ]]
test -f /.dockerenv
test -s "${MODEL_DIR:?}/config.json"
test -s local-runtime/x86_64-linux/lib64/libascend_hal.so
test -s vllm_ascend/worker/snapshot_worker.py
args=()
case "$mode" in
    dense) export CARDS=1 WIDTH=1
           args=(--served-model-name dense --tensor-parallel-size 1 --dtype bfloat16 --kv-cache-memory-bytes 1073741824);;
    tp|mtp|dp)
        export CARDS=2,3 WIDTH=4
        args=(--served-model-name dsv4 --tensor-parallel-size 4 --gpu-memory-utilization 0.90
              --tokenizer-mode deepseek_v4 --quantization ascend --block-size 32
              --model-loader-extra-config '{"enable_multithread_load":true,"num_threads":6}')
        if [[ "$mode" == dp ]]; then
            export CARDS=0,1,2,3 WIDTH=8
            args+=(--data-parallel-size 2 --enable-expert-parallel --api-server-count 1)
            test "$ASCEND_HOME_PATH/lib64/libruntime.so" -ef local-runtime/x86_64-linux/lib64/libruntime.so
        elif [[ "$mode" == mtp ]]; then
            args+=(--speculative-config '{"method":"mtp","num_speculative_tokens":1}')
        fi
        test -s local-comm/libhcomm.so;;
    *) exit 2;;
esac
export CKPT_RUN="$root/results/$run"
mkdir -p results
mkdir -m700 "$CKPT_RUN"
exec >"$CKPT_RUN/server.log" 2>&1
echo $$ >"$CKPT_RUN/pid"
python3 gate.py "$CKPT_RUN" $$ >"$CKPT_RUN/gate.log" 2>&1 &
gate=$!
for i in {1..200};do
    test ! -e "$CKPT_RUN/ok" || break
    kill -0 "$gate"
    sleep .1
done
test -e "$CKPT_RUN/ok"
export PYTHONPATH="$root:${PYTHONPATH:-}"
config=$(printf '{"rl_config":{"enabled":true,"sleep_mode_extra_cleanup":true,"snapshot_directory":"%s"}}' "$CKPT_RUN")
if [[ $mode != dense ]]; then
    export LD_LIBRARY_PATH="$root/local-comm:$LD_LIBRARY_PATH"
    export HCCL_BUFFSIZE=200 HCCL_OP_EXPANSION_MODE=AIV
    export ATB_MATMUL_SHUFFLE_K_ENABLE=0 CLOSE_MATMUL_K_SHIFT=1
fi
export LD_LIBRARY_PATH="$root/local-runtime/x86_64-linux/lib64:$LD_LIBRARY_PATH"
export VLLM_SERVER_DEV_MODE=1 OMP_NUM_THREADS=4 OMP_PROC_BIND=false
export VLLM_WORKER_MULTIPROC_METHOD=spawn HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
export HCCL_DETERMINISTIC=true LCCL_DETERMINISTIC=1
export ASCEND_GLOBAL_LOG_LEVEL=3 ASCEND_SLOG_PRINT_TO_STDOUT=1
exec vllm serve "$MODEL_DIR" --host 127.0.0.1 --port 38612 \
    --enable-sleep-mode --max-model-len 4096 --max-num-batched-tokens 2048 --max-num-seqs 4 \
    --compilation-config '{"cudagraph_mode":"FULL_DECODE_ONLY","cudagraph_capture_sizes":[1,2,4]}' \
    "${args[@]}" --additional-config "$config" --worker-cls vllm_ascend.worker.snapshot_worker.SnapshotWorker \
    --worker-extension-cls verify_weights.Verify
