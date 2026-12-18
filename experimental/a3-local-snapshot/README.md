# Local device detach experiment on Ascend A3

This directory is for an isolated development machine. It contains a version-specific user-space port for the 26.2.rc1 host ABI, including ioctl layouts. Review the generated stock-src diff before running. This is experimental, with no support for replacing host libraries, kernel modules or firmware. It does not change the result of the feature query. An installed HAL with feature 15 disabled cannot use this path.

## Reproduce

Use x86_64, Ascend910_9382, HAL 7.35.23, CANN 9.3.0.P253, the matching host driver tree mounted read-only, two exclusively assigned dies of physical card 1 mapped as logical devices 0 and 1, and a private writable directory in the vllm-ascend nightly-ci-main-a3 container. Check the card, host RAM and absence of any other jobs first. Disable core files and protect results as they can contain device addresses and rendezvous data. Never publish the root-* files.

Export three source trees into a fresh directory (avoid symlinks or a build within a checkout). Use git archive for this driver branch as ascend-driver, floatlibai/runtime-mirror feat/a3-native-snapshot as ascend-runtime and floatlibai/hcomm feat/a3-native-snapshot as ascend-hcomm. Tested source revisions f067aee, 308f7a0 and 529010e respectively. Start from the common parent.

```bash
set -euo pipefail
umask 077
ulimit -c 0
cp -r ascend-driver/experimental/a3-local-snapshot/. .
bash run-original.sh installed
python3 fetch-runtime.py ascend-runtime
python3 fetch-runtime.py ascend-hcomm/scripts
bash fetch-jammy.sh
bash build-a3.sh
bash build-hcomm.sh
bash stage-hcomm.sh local-comm
libs=$PWD/local-runtime/x86_64-linux/lib64
NATIVE_RT=1 VMM=1 GRAPH=1 python3 monitor.py "$libs" 3 mix
python3 metrics.py results/mix
NATIVE_RT=1 INJECT=1 LD_LIBRARY_PATH="$libs:$LD_LIBRARY_PATH" python3 probes/tensor.py 1
LD_LIBRARY_PATH="$libs:$LD_LIBRARY_PATH" python3 probes/discard.py
PYTHONPATH=$PWD NATIVE_RT=1 GRAPH=1 GRAPH_FIRST=1 HCOMM_SLOTS=1 HCCL_OP_EXPANSION_MODE=AIV \
  LD_LIBRARY_PATH="$PWD/local-comm:$LD_LIBRARY_PATH" python3 run-pair.py "$libs" pair 2
PYTHONPATH=$PWD NATIVE_RT=1 GRAPH=1 GRAPH_FIRST=1 HCOMM_SLOTS=1 HCCL_OP_EXPANSION_MODE=AIV \
  HCCL_DETERMINISTIC=true BF16=1 ELEMENTS=4096 LD_LIBRARY_PATH="$PWD/local-comm:$LD_LIBRARY_PATH" \
  python3 run-pair.py "$libs" small 2
```

Build scripts use isolated scratch trees and the two upstream dependency manifests. Staging only copies libraries under the working directory. Keep the complete Runtime trio together. A vendor extension that opens its own absolute runtime path can load a second singleton. Check loaded library paths before relying on results. Roll back by terminating these test processes, checking both dies for idle HBM and empty process lists, and discarding the private container after saving redacted results.

## Ownership and ordering

One device per process. Quiesce all submitters, including communication. All participants must detach their transports before any process releases memory. Acquire the process lock and back up with INCLUDE_OPTIONAL. Optional sorted, non-overlapping byte intervals exclude only private VMM bytes the caller promises to replace after restoration. Keep the original logical allocation metadata, backup and process alive. Detach closes physical resources, then wait for independent HBM and process accounting before lending the card. After borrowers exit, restore the full image, unlock and collectively reconnect transport state. Missing weight bytes require a separate application update before inference. Invalid ordering must fail. If a destructive phase fails, isolate and replace the entire group. There is no atomic rollback after a partial close.

The monitor is a single-card smoke test. Pair logs include graph replays, all-reduce data checks, process IDs and address values. The monitor and pair timing boundaries differ from an HTTP service. The pair test does not implement an external training handoff. No general support for shared VMM, third-party registrations, arbitrary IPC, multiple devices per process or a migrating process is claimed. The ABI adapter requires separate qualification of fault handling and RAS event filters before any production use.

### Legacy fault path and handoff

The 26.2.rc1 ioctl accepts only source and timeout for the current-event subscription. The adapter uses the HAL visibility list and checks the subscription device, event ID, minimum severity, node and bare host TGID before converting a delivered event to a local device index. Mismatches consume the existing timeout budget. Lookup failures remain errors. The predicate fixture can be compiled independently.

```bash
cc -std=c11 -Wall -Wextra -Werror probes/test-fault.c -o test-fault
./test-fault
```

For the experimental SnapshotWorker, assign an empty mode-0700 directory and start the observer with the stock libraries before selecting the staged libraries. The launcher must exec vllm in the same PID after the observer has written ok. Pass the absolute path as rl_config.snapshot_directory. Set CARDS to the comma-separated physical card IDs and WIDTH to the number of worker processes for the whole launch. The example below prepares a single-card launch. Only use a local, private dev API. With this worker always restore weights before KV. Level 2 also requires a successful parameter update between those calls.

```bash
run=$(mktemp -d)
CARDS=1 WIDTH=1 python3 gate.py "$run" "$$" >"$run/observer.log" 2>&1 &
observer=$!
for i in {1..200}; do
    test -e "$run/ok" && break
    kill -0 "$observer" || exit 1
    sleep .1
done
test -e "$run/ok" || exit 1
# In the same shell, exec the local service using the dedicated run directory.
```

The observer polls DCMI and requires two consecutive readings without device processes and no more than 10 MiB positive HBM delta per physical card. Borrowing and return are caller-controlled. Check free HBM and process state again before wake. This observer expects two 64 GiB dies per physical card and rejects a noisy or occupied baseline.
