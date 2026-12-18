#!/bin/bash
# Run on the host. One complete idle A3 card must be visible to the container.
set -euo pipefail
c=${1:?container}
card=${2:?physical card number}
[[ $card =~ ^[0-9]+$ ]] || exit 2
here=$(cd "$(dirname "$0")" && pwd)
mkdir stress
cd stress
info=$(docker exec "$c" npu-smi info)
test "$(grep -c '0000:' <<<"$info")" = 2
grep -q "No running processes found in NPU $card " <<<"$info"
python3 -u "$here/observe.py" $$ "$(cut -d' ' -f22 /proc/$$/stat)" "$card" >monitor.log 2>monitor.err &
observer=$!
trap 'kill "$observer" 2>/dev/null || true' EXIT
sleep 1
test -s monitor.log
rc=0
docker exec -w /tmp/ckpt "$c" bash -c '
  test ! -e stress100 || exit 1
  MIB=64 TIMEOUT=3400 TASK_QUEUE_ENABLE=1 LD_PRELOAD=$PWD/libtorch_checkpoint.so bash verify.sh stress100 native 100 0
' >tail.log 2>&1 || rc=$?
echo "$rc" >stress.status
docker exec -w /tmp/ckpt "$c" find stress100 -type f -name '*.txt' -printf '%f %T@\n' >samples.tsv
docker cp "$c:/tmp/ckpt/stress100.log" .
docker cp "$c:/tmp/ckpt/stress100" .
exit "$rc"
