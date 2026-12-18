#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target=${1:?new output directory}
[[ $target =~ ^[a-z][a-z0-9_-]+$ ]]
mkdir "$target"
src=h-build/src
cp "$src/libhcomm.so" "$src"/legacy/ascend910/{algorithm/libhccl_alg,platform/libhccl_plf}.so \
   "$src"/legacy/ascend950/libhccl_v2.so \
   "$src"/base_comm/resources/hccp/{rdma_agent/{client/libra,hdc/libra_hdc,peer/libra_peer},rdma_service/librs}.so "$target"
ln -s libhcomm.so "$target/libhccl_fwk.so"
nm -D "$target/libhcomm.so" | grep ' T HcommSnapshotRestore$'
sha256sum "$target"/*.so
