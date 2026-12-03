#!/usr/bin/env python3
"""外部网络质量探针 —— 在【中间节点】运行，对公网目标或设备 WAN IP 测延迟/丢包。

明确边界（research/07 §4、research/08 §0）：
- 这是【外部测量】，不是设备侧能力。设备固件虽含 busybox ping/traceroute，
  但原厂 Web API 没有暴露调用入口，未验证；信号/注册/电池才走设备侧读取。
- 本脚本用标准库 socket 的 TCP connect（发 SYN 测建连耗时），不需要 root 权限，
  也不读取、不写入 WR800 设备。
- 输出 JSON：平均/最小/最大延迟(ms) 与丢包率(%)，可直接被 bridge 的 /api/probe 或 HA 消费。

用法：
    python3 wr800/net_probe.py --target 223.5.5.5 --port 53 --count 4 --timeout 1.0
"""

import argparse
import json
import socket
import time

DEFAULT_TARGET = "223.5.5.5"   # 公共 DNS，常开 53/TCP
DEFAULT_PORT = 53


def probe(target=DEFAULT_TARGET, port=DEFAULT_PORT, count=4, timeout=1.0):
    """对 target:port 做 count 次 TCP connect，返回延迟统计与丢包率。

    丢包率按"建连失败/超时次数 / 总次数"计。延迟只统计成功样本。
    """
    samples = []
    failures = 0
    for _ in range(max(1, int(count))):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((target, int(port)), timeout=timeout):
                pass
            samples.append((time.perf_counter() - t0) * 1000.0)
        except OSError:
            failures += 1
    total = len(samples) + failures
    return {
        "scope": "external",           # 明确标注：外部测，非设备侧
        "target": target,
        "port": int(port),
        "count": total,
        "success": len(samples),
        "avg_latency_ms": round(sum(samples) / len(samples), 2) if samples else None,
        "min_latency_ms": round(min(samples), 2) if samples else None,
        "max_latency_ms": round(max(samples), 2) if samples else None,
        "packet_loss_pct": round(failures * 100.0 / total, 1) if total else None,
        "method": "tcp_connect",
    }


def main():
    ap = argparse.ArgumentParser(description="external TCP latency/loss probe (not device-side)")
    ap.add_argument("--target", default=DEFAULT_TARGET)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--count", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=1.0)
    args = ap.parse_args()
    print(json.dumps(probe(args.target, args.port, args.count, args.timeout),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
