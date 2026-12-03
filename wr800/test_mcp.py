#!/usr/bin/env python3
"""MCP Server 回归测试：起 mock 设备 + MCP HTTP 服务，验证标准协议与授权。

运行：python3 wr800/test_mcp.py
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS  ", name)
    else:
        FAIL += 1
        print("FAIL  ", name, detail)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def rpc(url, method, params=None, id_=1, token=None, path="/mcp"):
    payload = json.dumps({"jsonrpc": "2.0", "id": id_, "method": method,
                          "params": params or {}}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url + path, data=payload, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8")), r.status
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8")), e.code


def call(url, name, args=None, id_=2, token=None):
    r, _ = rpc(url, "tools/call", {"name": name, "arguments": args or {}}, id_, token)
    c = r.get("result", {}).get("content", [])
    if not c:
        return r, None
    try:
        return r, json.loads(c[0]["text"])
    except ValueError:
        return r, c[0]["text"]


def main():
    mock_port = free_port()
    mcp_port = free_port()
    env = dict(os.environ)
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_server.py"),
                             "--port", str(mock_port)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    time.sleep(0.8)
    url = "http://127.0.0.1:{}".format(mcp_port)
    # 只读模式
    mcp = subprocess.Popen([sys.executable, os.path.join(HERE, "mcp_server.py"), "--http",
                            "--host", "127.0.0.1:{}".format(mock_port),
                            "--port", str(mcp_port), "--bind", "127.0.0.1",
                            "--password", "admin"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    time.sleep(1.0)
    try:
        # 1. health
        with urllib.request.urlopen(url + "/health", timeout=5) as r:
            h = json.loads(r.read())
        check("health", h.get("ok") is True and h.get("server") == "wr800-mcp")

        # 2. initialize
        init, st = rpc(url, "initialize", {"protocolVersion": "2025-03-26",
                                           "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
        check("initialize protocol", init["result"]["protocolVersion"] == "2025-03-26", init)
        check("initialize serverInfo", init["result"]["serverInfo"]["name"] == "wr800-mcp")
        check("initialize tools capability", "tools" in init["result"]["capabilities"])

        # 3. tools/list
        tl, _ = rpc(url, "tools/list")
        tools = {t["name"]: t for t in tl["result"]["tools"]}
        check("tools/list count >= 14", len(tools) >= 14, len(tools))
        check("tools have inputSchema", all("inputSchema" in t for t in tools.values()))
        check("tools have annotations", all("annotations" in t for t in tools.values()))

        # 4. 能力标记
        r, caps = call(url, "wr800_capabilities")
        statuses = {x["name"]: x["capability"] for x in caps["tools"]}
        check("capability verified marked", statuses.get("wr800_status") == "verified")
        check("capability unverified marked", statuses.get("wr800_traffic") == "unverified")
        check("unsupported list present", len(caps["unsupported"]) >= 5, caps.get("unsupported"))

        # 5. 只读工具
        r, info = call(url, "wr800_device_info")
        check("device_info version", info.get("cr_version", "").startswith("MZ32SA_"), info)
        check("device_info imsi masked", len(info.get("sim_imsi_prefix", "")) == 6, info)
        check("device_info capability tag", info.get("_capability") == "verified")

        r, status = call(url, "wr800_status")
        check("status fields", "wan_ipaddr" in status and "battery_vol_percent" in status, status)
        check("status capability tag", status.get("_capability") == "verified")

        r, sms = call(url, "wr800_sms_list", {"limit": 5, "mask": "all"})
        check("sms list decoded", isinstance(sms, list) and len(sms) >= 1, sms)
        check("sms masked", sms and "[REDACTED" in sms[0]["content"], sms)

        r, cap = call(url, "wr800_sms_capacity")
        check("sms capacity", "sms_nv_total" in cap, cap)

        r, net = call(url, "wr800_net_quality", {"target": "223.5.5.5", "count": 2})
        check("net quality external", net.get("scope") == "external", net)

        # 6. 待验证工具带 warning
        r, sig = call(url, "wr800_signal_detail")
        check("signal unverified warning", isinstance(sig, dict) and "warning" in sig, sig)
        check("signal capability tag", sig.get("_capability") == "unverified")
        r, traf = call(url, "wr800_traffic")
        check("traffic unverified warning", isinstance(traf, dict) and "warning" in traf, traf)

        # 7. 默认只读：写工具被拒
        r, prev = call(url, "wr800_sms_send_preview", {"number": "10086", "message": "hi"}, id_=30)
        txt = r.get("result", {}).get("content", [{}])[0].get("text", "")
        check("write blocked without --allow-write", "--allow-write" in txt, txt)

        # 8. 认证令牌（未设置 token 的服务，随便带也通过；这里验证端点不报错）
        r, _ = rpc(url, "ping", token="anything")
        check("ping", "result" in r)

        # 9. 错误方法
        r, _ = rpc(url, "no/such/method")
        check("method not found", r.get("error", {}).get("code") == -32601, r)
    finally:
        mcp.terminate(); mcp.wait()
        mock.terminate(); mock.wait()

    # 10. 写模式：起第二个 MCP（--allow-write），测两段确认
    mock2_port = free_port()
    mcp2_port = free_port()
    mock2 = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_server.py"),
                              "--port", str(mock2_port)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    url2 = "http://127.0.0.1:{}".format(mcp2_port)
    mcp2 = subprocess.Popen([sys.executable, os.path.join(HERE, "mcp_server.py"), "--http",
                             "--host", "127.0.0.1:{}".format(mock2_port),
                             "--port", str(mcp2_port), "--bind", "127.0.0.1",
                             "--password", "admin", "--allow-write",
                             "--auth-token", "secret-test-token"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    try:
        # 未带令牌 → 401
        payload = json.dumps({"jsonrpc": "2.0", "id": 40, "method": "tools/list",
                              "params": {}}).encode("utf-8")
        req = urllib.request.Request(url2 + "/mcp", data=payload,
                                     headers={"Content-Type": "application/json"})
        unauthorized = False
        try:
            urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as e:
            unauthorized = (e.code == 401)
        check("auth token enforced", unauthorized)

        r, prev = call(url2, "wr800_sms_send_preview",
                       {"number": "10086", "message": "你好"}, id_=41, token="secret-test-token")
        check("preview returns token", isinstance(prev, dict) and prev.get("confirm_token"), prev)
        check("preview masked number", prev.get("preview", {}).get("number") != "10086", prev)

        # 错令牌 → 拒
        r, bad = call(url2, "wr800_sms_send",
                      {"number": "10086", "message": "你好", "confirm_token": "bad.token"},
                      id_=42, token="secret-test-token")
        check("bad token rejected", r.get("result", {}).get("isError") is True, r)

        # 真发送
        r, sent = call(url2, "wr800_sms_send",
                       {"number": "10086", "message": "你好",
                        "confirm_token": prev["confirm_token"]},
                       id_=43, token="secret-test-token")
        check("send with token ok", isinstance(sent, dict) and sent.get("sent") is True, sent)

        # 令牌重用 → 拒
        r, reused = call(url2, "wr800_sms_send",
                         {"number": "10086", "message": "你好",
                          "confirm_token": prev["confirm_token"]},
                         id_=44, token="secret-test-token")
        check("token reuse rejected", r.get("result", {}).get("isError") is True, r)

        # 扫网（写模式可用）
        r, scan = call(url2, "wr800_network_scan", {"result_only": True},
                       id_=45, token="secret-test-token")
        check("network scan result readable", isinstance(scan, dict), scan)
    finally:
        mcp2.terminate(); mcp2.wait()
        mock2.terminate(); mock2.wait()

    print("\n结果: {} passed, {} failed".format(PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
