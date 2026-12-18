#!/bin/bash
# Stage only the matching runtime libraries. Keep the host and the image install intact.
set -euo pipefail
cd "$(dirname "$0")"
prefix=${1:?stage directory}
hal=${2:?directory containing the tested HAL}
[[ $prefix =~ ^[a-z][a-z0-9_-]+$ ]]
mkdir -p "$prefix"/{share/info/runtime,x86_64-linux/{lib64,data/ascendcl_config}}
cp ascend-runtime/src/acl/config/swFeatureList.json "$prefix/x86_64-linux/data/ascendcl_config/"
version=$(sed -nE 's/.*set_cann_package\(npu-runtime VERSION "([^"]+)"\).*/Version=\1/p' ascend-runtime/version.cmake)
[[ "$version" =~ ^Version=[0-9]+\.[0-9]+\.[0-9]+$ ]]
echo "$version" >"$prefix/share/info/runtime/version.info"
dest="$prefix/x86_64-linux/lib64"
cp rt-build/src/runtime/libruntime{,_common,_v100}.so "$hal/libascend_hal.so" "$dest/"
sha256sum "$dest"/*.so
nm -D "$dest/libruntime.so" |grep ' T rtSnapShotProcessDetach$'
nm -D "$dest/libascend_hal.so" |grep ' T halProcessResDetach$'
