#!/bin/sh
# 可信上行管理入口 —— 撤销（幂等）
# 场景：STA 断开、IP 变化、切换至非可信 Wi-Fi、设备重启前。
# 只终止本脚本启动的第二实例，不碰 br0 入口 / 原厂服务 / 防火墙。
PIDF="/tmp/micromcp-upstream.pid"
if [ -f "$PIDF" ]; then
  pid=$(cat "$PIDF" 2>/dev/null)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null && echo "upstream-mcp: stopped pid=$pid"
    # 有界等待退出（最多 3 秒，不等则 KILL）
    i=0; while kill -0 "$pid" 2>/dev/null && [ $i -lt 6 ]; do sleep 0.5; i=$((i+1)); done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
  else
    echo "upstream-mcp: pid $pid not running (already stopped)"
  fi
  rm -f "$PIDF"
else
  echo "upstream-mcp: no pidfile (not enabled)"
fi
exit 0
