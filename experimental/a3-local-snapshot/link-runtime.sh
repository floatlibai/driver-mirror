#!/bin/bash
# Only the disposable image's overlay. Do not run on a host or a bound CANN install.
set -euo pipefail
cd "$(dirname "$0")"
test -f /.dockerenv
dir=$(realpath "$ASCEND_HOME_PATH/lib64")
test "$dir" = /usr/local/Ascend/cann-9.3.0.P253/x86_64-linux/lib64
test "$(findmnt -n -o TARGET -T "$dir")" = /
test "$(findmnt -n -o FSTYPE -T "$dir")" = overlay
test "$(npu-smi info|grep -c 'No running processes found in NPU')" = 4
files=(libruntime{,_v100,_common}.so)
rollback() {
    for name in "${files[@]}";do
        if [[ -e $dir/$name.original-a3 ]];then mv -Tf "$dir/$name.original-a3" "$dir/$name";fi
    done
}
if [[ $1 == rollback ]]; then rollback; exit; fi
[[ $1 == local-runtime ]]
path="$PWD/$1/x86_64-linux/lib64"
for name in "${files[@]}";do
    test -s "$path/$name"
    test -f "$dir/$name" && test ! -L "$dir/$name" || exit 2
    test ! -e "$dir/$name.original-a3"
done
trap rollback ERR INT TERM
for name in "${files[@]}";do
    mv "$dir/$name" "$dir/$name.original-a3"
    ln -s "$path/$name" "$dir/$name"
    test "$dir/$name" -ef "$path/$name"
done
LD_LIBRARY_PATH="$path:$LD_LIBRARY_PATH" python3 - <<'PY'
import ctypes,os
a=ctypes.CDLL('libruntime.so')
b=ctypes.CDLL(os.environ["ASCEND_HOME_PATH"]+'/lib64/libruntime.so')
assert a._handle==b._handle and a.rtSnapShotProcessDetach
print("single runtime handle")
PY
trap - ERR INT TERM
