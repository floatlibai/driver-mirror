#!/bin/bash
set -eu
g++ -std=c++17 -O2 -fPIC -Wall -Wextra -Werror -shared checkpoint.cpp \
    -I"$ASCEND_HOME_PATH/include" -I"$ASCEND_HOME_PATH/include/driver" \
    -L"$ASCEND_HOME_PATH/lib64" -L/usr/local/Ascend/driver/lib64/driver \
    -Wl,-z,defs -lascendcl -lascend_hal -pthread -o libcheckpoint.so.new
mv libcheckpoint.so.new libcheckpoint.so
g++ -std=c++17 -O2 -fPIC -Wall -Wextra -Werror -shared torch_bridge.cpp torch_events.cpp \
    -I"$ASCEND_HOME_PATH/include" -L"$ASCEND_HOME_PATH/lib64" -L. \
    -Wl,-z,defs,-rpath,'$ORIGIN' -lcheckpoint -lascendcl -ldl -o libtorch_checkpoint.so.new
mv libtorch_checkpoint.so.new libtorch_checkpoint.so
