# Local device detach experiment on Ascend A3

This directory is for an isolated development machine. It contains a version-specific user-space port for the 26.2.rc1 host ABI, including ioctl layouts. Review the generated stock-src diff before running. This is experimental, with no support for replacing host libraries, kernel modules or firmware. It does not change the result of the feature query. An installed HAL with feature 15 disabled cannot use this path.

## Reproduce

Use x86_64, Ascend910_9382, HAL 7.35.23, CANN 9.3.0.P253, the matching host driver tree mounted read-only, two exclusively assigned dies of physical card 1 mapped as logical devices 0 and 1, and a private writable directory in the vllm-ascend nightly-ci-main-a3 container. Check the card, host RAM and absence of any other jobs first. Disable core files and protect results as they can contain device addresses and rendezvous data. Never publish the root-* files.

Export three source trees into a fresh directory (avoid symlinks or a build within a checkout). Use git archive for this driver branch as ascend-driver, floatlibai/runtime-mirror feat/a3-native-snapshot as ascend-runtime and floatlibai/hcomm feat/a3-native-snapshot as ascend-hcomm. Use the commits linked in the service section below. Start from the common parent.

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

## Service validation

Use isolated test containers only. The image used here is
`swr.cn-north-12.myhuaweicloud.com/atlas_inference/vllm-ascend@sha256:df24f5dff49857f9526bbc63fe48bbdbf17211c1d868fdcf7416645887656769`.
It has torch_npu 2.13.0.post1, vLLM 62d4bc3c7e and vLLM-Ascend 2bd343b55. The driver and firmware on the host stay unchanged. Source trees are [Driver](https://github.com/floatlibai/driver-mirror/pull/2), [Runtime](https://github.com/floatlibai/runtime-mirror/pull/1), [HCOMM](https://github.com/floatlibai/hcomm/pull/1), and [SnapshotWorker](https://github.com/floatlibai/vllm-ascend/pull/1). Use the matching observer in this directory with the worker. Never run a development API on a shared network. The verification extension can modify a live parameter and must be removed outside this test.

The ACL test overwrites a 64 MiB allocation after backup to check actual restoration of content. The probes below assume the same card 1 assignment as the build. Use separate fresh output names.

```bash
libs=$PWD/local-runtime/x86_64-linux/lib64
g++ -std=c++17 -O2 -I"$ASCEND_HOME_PATH/include" -I"$ASCEND_HOME_PATH/include/driver" \
  probes/acl-runtime.cc -L"$libs" -L"$ASCEND_HOME_PATH/lib64" -lascendcl -lascend_hal -lruntime -o acl-runtime
LD_LIBRARY_PATH="$libs:$LD_LIBRARY_PATH" timeout -k 4 60 ./acl-runtime
PYTHONPATH=. python3 probes/test_gate.py
PYTHONPATH=$PWD NATIVE_RT=1 GRAPH=1 GRAPH_FIRST=1 HCOMM_SLOTS=1 HCCL_OP_EXPANSION_MODE=AIV \
  HCCL_DETERMINISTIC=true BF16=1 ELEMENTS=4096 GATHER=1 LD_LIBRARY_PATH="$PWD/local-comm:$LD_LIBRARY_PATH" \
  python3 run-pair.py "$libs" gather 2
PYTHONPATH=$PWD NATIVE_RT=1 GRAPH=1 GRAPH_FIRST=1 HCOMM_SLOTS=1 HCCL_OP_EXPANSION_MODE=AIV \
  PAIR_SLEEP=1 LONG_SAMPLE=1 LD_LIBRARY_PATH="$PWD/local-comm:$LD_LIBRARY_PATH" \
  python3 run-pair.py "$libs" stress 100 >stress.log
python3 report_pair.py results/stress 100 --short
```

Copy this kit, local-runtime and local-comm to a fresh private working directory on the target. Prepare an overlay by copying the package from the matching image, preserving its binary extensions. Export the vLLM-Ascend PR contents to the directory denoted by ASCEND_PR. Use stock library paths in the shell. Both the service and the client must run inside the same private PID namespace, from the same working directory.

```bash
set -euo pipefail
umask 077
ulimit -c 0
cp -a /vllm-workspace/vllm-ascend/vllm_ascend .
cp "$ASCEND_PR/vllm_ascend/ascend_config.py" vllm_ascend/
cp "$ASCEND_PR/vllm_ascend/worker/snapshot_worker.py" vllm_ascend/worker/
```

For each row below start one service in a separate terminal with `MODEL_DIR=/absolute/model/path bash serve-service.sh NAME MODE`. Inspect results/NAME/server.log and wait for a successful GET on http://127.0.0.1:38612/health before running the client. Keep the same device mapping for both commands. Do not override the default queue or ACLNN cache settings. Set unlimited memlock. Provide the manager, SVM and HDC nodes, the driver's read-only mount and npu-smi. For distributed runs use an isolated host with the correct HCCN configuration and sufficient host RAM for both checkpoint data and page cache.

| NAME | MODE | Physical die IDs | Model | Client |
|---|---|---|---|---|
| rl | dense | 2,3 | Private writable Qwen-RL copy | `CARDS=1 WIDTH=1 python3 verify_rl.py rl` |
| dense | dense | 2,3 | Qwen3-0.6B BF16 | `CARDS=1 WIDTH=1 python3 verify_dense.py dense 100` |
| tp | tp | 4–7 | DeepSeek-V4-Flash W4A8 | `CARDS=2,3 WIDTH=4 MODEL=dsv4 python3 verify_dense.py tp 1` |
| mtp | mtp | 4–7 | Same weights, one draft token | `CARDS=2,3 WIDTH=4 MODEL=dsv4 LOAN_WIDTH=4 python3 verify_dense.py mtp 1` |
| dp | dp | 0–7 | Same weights, DP2 × TP4, EP8 | `CARDS=0,1,2,3 WIDTH=8 MODEL=dsv4 python3 verify_dense.py dp 2` |

For RL keep the original Qwen3-0.6B in the current directory. Make a separate writable copy with `cp -rL Qwen3-0.6B Qwen-RL` in an empty destination. The verifier changes one byte in a copied BF16 tensor, installs the new file by rename and restores the original contents in round 4. Only use that copy for this run. The dense test launches a memory borrower in round 4. The MTP test launches four concurrent training probes. These probes fill nearly all free HBM, so require exclusive access. The driver does not reserve the device against unrelated jobs.

For DP only, on this disposable overlay, before launch use `bash link-runtime.sh local-runtime`. It verifies that absolute and normal dlopen resolve to a single Runtime. A bound or shared toolkit is unsupported. After terminating the service and confirming all four cards are idle use `bash link-runtime.sh rollback` in the same directory, before discarding the staged files. Stop on the first failure, archive private logs and replace the whole group. After a clean stop, verify process tables and HBM again. No driver reload or host reboot is part of this procedure.

Use `python3 report_service.py results/NAME` for full Level 1 checks, `python3 report_rl.py results/rl` for the staged update, and `python3 report_borrow.py results/mtp` for the loan audit. After the one-cycle TP check, while the same service is active, the fixed 24-token comparison uses `CARDS=2,3 WIDTH=4 MODEL=dsv4 python3 compare_tp.py tp 10 1`. The measured intervals exclude the ten-second wait, hashing and inference. A new service requires a fresh name.

The observer records physical handoff and, with the new worker, runs a second two-sample check after all workers request recall. Occupancy resets the consecutive count. A timeout or observer failure leaves the worker group unavailable. The scheduler must drain all requests, close borrower admission, and wait for borrowers to exit before wake. These checks are observations and cannot provide an exclusive lease.

For the historical full-image comparison use `python3 summarize.py four.csv`. Labels native, rebuild, driver and snapshot represent stock sleep, process recreation, cooperative checkpoint and the first experimental full-image implementation. Each arm has 10 cycles on the same physical cards. The old arms use npu-smi and the third idle sample. The experimental arms use DCMI and six-sample idle medians. Each physical-card statistic pools 20 samples. P95 uses nearest rank. The full-image implementation retained KV. Two extra verification RPCs after its ten successful cycles returned HTTP 500 due to an invalid verification action and a subsequent error response. The script now uses the supported baseline action.

After the four successful RL rounds, the following optional commands reuse that exact service. Run them only on the exclusive card. The negative test keeps 512 MiB allocated while requesting wake, verifies that the observer withholds admission and checks the borrowed data before exit. The stress run then compares full weight hashes and four greedy completions every cycle. It samples all 100 returns and the 3 s and 10 s marks on cycles 1, 50 and 100.

```bash
PYTHONPATH=. CARDS=1 WIDTH=1 python3 probes/recall.py rl
CARDS=1 WIDTH=1 python3 stress_dense.py rl 100 5
python3 report_rl.py results/rl
python3 report_stress.py results/rl
```

The service stack used the source in driver commit ddf0fed plus this kit, Runtime 308f7a0, HCOMM 62b7762 and vLLM-Ascend 383446d4c. Earlier measurements used previous commits. In particular the simultaneous MTP loan used cd2e7e2 and bbed9abb0, with the caller validating return before wake. Device IDs, toolkit, image and baseline controls are part of the test conditions. Never force the feature bit or ignore an ABI mismatch.

## Staged TP4 measurements

Run `python3 summarize.py staged.csv` to compare all four arms with the latest staged worker. See [measurements.json](measurements.json) for the full summaries, including the separate full-hash run, DP, RL and MTP tests. Times with suffix ms are milliseconds. Memory deltas use MiB. The three earlier reference arms are shared with four.csv. The last arm uses the new observer, MC2 changes and a separate container with the same image. Part of this last run overlapped a dense service on other dies, so host bandwidth was shared.

| Method | Mean Sleep s | Mean Wake s | Mean sum s | Max at return / 3 s / 10 s MiB | Samples within 10 MiB | Mean host copy GiB |
|---|---:|---:|---:|---:|---:|---:|
| Stock sleep | 10.115 | 12.621 | 22.736 | 5314 / 1500 / 1499 | 0/60 | 156.92 |
| Worker recreation | 21.965 | 61.084 | 83.050 | 7 / 6 / 4 | 60/60 | 150.954 |
| Cooperative | 14.742 | 14.915 | 29.657 | 4 / 2 / 3 | 60/60 | 156.95 |
| Staged process snapshot | 14.403 | 13.862 | 28.265 | 5 / 4 / 4 | 60/60 | 161.779 |

The staged worker returned with an empty device process table at all 60 samples. All 88 fixed-workload completions matched in text, IDs and token logprobs. The separate full-hash run reached 10 MiB at return. Historical host copy sizes use CaMem logs rounded to 0.01 GiB per worker plus the extra retained regions for the cooperative run, or the bytes written to shared memory by the recreation arm. Snapshot copies use HAL-reported bytes. These are logical payloads. No bus counters or production throughput measurements were taken.

Observed failures include a stale graph address in small AllGather, a zero MC2 window on EP8 after wake, and a shutdown-time EngineDeadError after MPClient completion in the passing DP run. The first two have reproductions or regression coverage above. Real RAS faults and atomic rollback after a partial destructive close are unqualified. If recovery fails, keep the service unavailable and replace the entire group.
