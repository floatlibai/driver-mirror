#!/bin/bash
set -eu
cd "$(dirname "$0")"
g++ -std=c++17 -I"$ASCEND_HOME_PATH/include" -I"$ASCEND_HOME_PATH/include/driver" test.cc -L"$ASCEND_HOME_PATH/lib64" -L/usr/local/Ascend/driver/lib64/driver -lascendcl -lascend_hal -o ./snapcheck
export ASCEND_GLOBAL_LOG_LEVEL=3 ASCEND_SLOG_PRINT_TO_STDOUT=1
timeout -k 5s 60s ./snapcheck "$1"
