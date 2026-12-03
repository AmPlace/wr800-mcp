#!/bin/sh
# CIDR 重叠算法回归（阶段十 P1-7 / 审查报告 P1-7）
# 编译含同款 overlap 逻辑的独立测试并运行；6/6 通过则 exit 0
set -e
BIN=/tmp/um_cidr_test
cc -O2 -Wall "$(dirname "$0")/test_cidr.c" -o "$BIN"
"$BIN"
