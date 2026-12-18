# Cooperative A3 checkpoint probes

Use a disposable container with one complete, idle A3 card (two dies),
a matching installed HAL, CANN, npu-smi and torch_npu. Read the
[ownership and failure contract](../../src/ascend_hal/svm/checkpoint/README.md)
first. The experiments assume a trusted, quiescent process per logical
device. Do not use Python optimization flags. Assertions check device
operations. Run pressure and borrower probes only on exclusive devices.
They fill almost all available HBM. No system driver installation is needed.

From the repository root, stage into a new working directory inside the container.

```bash
mkdir -m 700 /tmp/ckpt
cp -R examples/process_checkpoint/. src/ascend_hal/svm/checkpoint/. /tmp/ckpt/
cd /tmp/ckpt
bash build.sh
bash verify.sh acl acl 1 0
TASK_QUEUE_ENABLE=1 LD_PRELOAD=$PWD/libtorch_checkpoint.so bash verify.sh native native 2 0
python -u failure.py 0 >failure.log && echo 'exit 0' >>failure.log
LD_PRELOAD=$PWD/libtorch_checkpoint.so python -u event_check.py
```

The native case above means an ordinary PyTorch tensor routed through
the optional preload bridge. The separate native/ directory probes the
vendor snapshot API in a fresh process. A device can lack Feature 15
while the cooperative bridge works. On the tested release an explicit
backup failed with 207000 and a legacy backup retained HBM. Avoid probing
the vendor API in a live worker. A legacy restore can hang.

For the full probe set, use the vLLM-Ascend test image with CaMem, Gloo
and HCCL. Dual compares an independent holder's capacity with its
capacity while the inference tensor is asleep. Pair exercises rank
rollback after a single-rank backup and restore budget failure.

```bash
python -u mixed.py mix 0 >mix.log && echo 'exit 0' >>mix.log
MIB=2048 DUAL=1 TIMEOUT=300 TASK_QUEUE_ENABLE=1 LD_PRELOAD=$PWD/libtorch_checkpoint.so bash verify.sh dual native 2 0
INTEGRATED=1 GRAPH_HCCL=1 FAIL_RANK=1 LD_PRELOAD=$PWD/libtorch_checkpoint.so bash pair.sh pair 2 0
python audit.py .
```

Optional checks include pressure.py for actual restore OOM and vmm.py
for the HAL mapping lifecycle. Run each in its own process. From a host
with DCMI and access to that container, run
`bash stress.sh CONTAINER PHYSICAL_CARD` then `python3 stability.py stress`
for 100 tensor cycles. The monitor covers each interval from the first
sleep sample through the ten-second sample. Device logs and host samples
may contain local process information. Keep the evidence private.
