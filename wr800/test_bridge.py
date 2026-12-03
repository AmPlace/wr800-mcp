#!/usr/bin/env python3
"""bridge.py / net_probe.py / MQTT 最小实现 的离线回归测试。

起一个 mock 假设备（127.0.0.1 临时端口）+ 一个 bridge（临时端口），
用 urllib 走真实 HTTP 请求回归所有端点；不接触真实设备、不刷机、不写设备。
写操作只在 mock 上留下日志条目，不产生真实副作用。

运行：
    python3 wr800/test_bridge.py
"""

import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mock_server  # noqa: E402
from bridge import WR800Bridge, make_handler, encode_sms_content  # noqa: E402
from client import WR800Error  # noqa: E402
from net_probe import probe as net_probe  # noqa: E402
from mqtt_publisher import MqttTinyClient, _encode_remaining_length  # noqa: E402
import mqtt_publisher  # noqa: E402

PASS = 0
FAIL = []
mock_port = None
br_port = None
bridge = None
mock_srv = None
br_srv = None


def check(name, fn):
    global PASS
    try:
        fn()
        PASS += 1
        print("PASS  {}".format(name))
    except Exception as e:
        FAIL.append((name, e))
        print("FAIL  {} -> {}: {}".format(name, type(e).__name__, e))
        traceback.print_exc()


def call(method, path, body=None, timeout=6):
    url = "http://127.0.0.1:{}{}".format(br_port, path)
    if body is None:
        req = urllib.request.Request(url, method=method)
    else:
        req = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def preview(number, message):
    q = urllib.parse.urlencode({"number": number, "message": message})
    code, data = call("GET", "/api/sms/send/preview?" + q)
    assert code == 200, data
    return data["confirm_token"]


def send_logs():
    return [x for x in mock_server.WRITE_LOG if x["goformId"] == "SEND_SMS"]


# ---------------- 测试用例 ----------------

def t_login_status():
    code, d = call("GET", "/api/status")
    assert code == 200, d
    for k in ("wan_ipaddr", "network_type", "network_provider", "signalbar",
              "modem_main_state", "ppp_status", "battery_vol_percent",
              "battery_charging", "wifi_cur_state", "cr_version",
              "sim_imsi_prefix", "sms_unread"):
        assert k in d, "missing field: " + k
    assert d["wan_ipaddr"] == "10.123.45.67", d
    assert d["network_type"] == "LTE", d
    assert d["network_provider"] == "CHINA MOBILE", d
    assert str(d["signalbar"]) == "4", d
    assert d["ppp_status"] == "ppp_connect", d
    assert d["battery_vol_percent"] == "87", d
    assert d["cr_version"].startswith("MZ32SA"), d
    expect_imsi = str(mock_server.STATUS.get("sim_imsi")
                      or mock_server.DEVICE_INFO.get("imsi", ""))
    assert d["sim_imsi_prefix"] == expect_imsi[:6], d
    blob = json.dumps(d, ensure_ascii=False)
    assert expect_imsi and expect_imsi not in blob, "完整 IMSI 泄露"
    assert d["sms_unread"] is None or isinstance(d["sms_unread"], dict), d


def t_login_explicit():
    ok, code = bridge.login_check()
    assert ok is True, (ok, code)
    assert str(code) == "0", (ok, code)


def t_sms_list():
    code, items = call("GET", "/api/sms")
    assert code == 200 and isinstance(items, list), items
    assert len(items) == 3, items
    assert items[0]["number"] == "10086", items[0]
    assert "余额充足" in items[0]["content"], items[0]
    assert items[0]["unread"] is True, items[0]
    assert items[0]["date"], items[0]


def t_sms_limit():
    code, items = call("GET", "/api/sms?limit=2")
    assert code == 200 and len(items) == 2, items


def t_sms_mask_number():
    code, items = call("GET", "/api/sms?mask=number")
    assert code == 200, items
    assert items[0]["number"] == "10*86", items[0]
    assert "余额充足" in items[0]["content"], items[0]


def t_sms_mask_all():
    code, items = call("GET", "/api/sms?mask=all")
    assert code == 200, items
    assert items[0]["number"] == "10*86", items[0]
    assert items[0]["content"].startswith("[REDACTED len="), items[0]
    assert "余额充足" not in items[0]["content"], items[0]


def t_sms_unread_only():
    code, items = call("GET", "/api/sms?unread_only=true")
    assert code == 200, items
    assert len(items) == 3, items  # mock 样本 tag 全为 "1"
    assert all(x["unread"] for x in items), items


def t_sms_capacity():
    for path in ("/api/sms/count", "/api/sms/capacity"):
        code, d = call("GET", path)
        assert code == 200, d
        assert d.get("sms_nv_total") == "500", d
        assert d.get("sms_sim_total") == "250", d


def t_preview():
    tok = preview("10086", "hello preview")
    assert "." in tok, tok
    code, d = call("GET", "/api/sms/send/preview?" +
                   urllib.parse.urlencode({"number": "10086", "message": "hello preview"}))
    assert code == 200, d
    assert d["expires_in"] == 120, d
    assert d["preview"]["number"] == "10*86", d
    assert d["preview"]["message_length"] == len("hello preview"), d


def t_send_requires_token():
    code, d = call("POST", "/api/sms/send", {"number": "10086", "message": "x"})
    assert code == 400, d
    assert "confirm_token" in d.get("error", ""), d
    assert len(send_logs()) == 0, "无令牌却执行了写操作"


def t_send_bad_token():
    code, d = call("POST", "/api/sms/send",
                   {"number": "10086", "message": "x", "confirm_token": "bad.token"})
    assert code == 400, d
    assert "invalid confirm_token" in d.get("error", ""), d
    assert len(send_logs()) == 0, "错误令牌却执行了写操作"


def t_send_token_mismatch():
    tok = preview("10086", "original")
    code, d = call("POST", "/api/sms/send",
                   {"number": "10086", "message": "TAMPERED", "confirm_token": tok})
    assert code == 400, d
    assert "does not match" in d.get("error", ""), d
    assert len(send_logs()) == 0, "篡改正文却执行了写操作"


def t_send_ok():
    msg = "测试hello"
    tok = preview("10086", msg)
    before = len(send_logs())
    code, d = call("POST", "/api/sms/send",
                   {"number": "10086", "message": msg, "confirm_token": tok})
    assert code == 200, d
    assert d.get("sent") is True, d
    logs = send_logs()
    assert len(logs) == before + 1, logs
    entry = logs[-1]
    assert entry["data"]["Number"] == "10086", entry
    assert entry["data"]["MessageBody"] == encode_sms_content(msg), entry
    assert bridge.audit and bridge.audit[-1]["op"] == "SEND_SMS", bridge.audit
    assert msg not in json.dumps(bridge.audit, ensure_ascii=False), "审计记录了正文"


def t_send_token_reuse():
    msg = "once only"
    tok = preview("10086", msg)
    body = {"number": "10086", "message": msg, "confirm_token": tok}
    code, d = call("POST", "/api/sms/send", body)
    assert code == 200, d
    code, d = call("POST", "/api/sms/send", body)
    assert code == 400, d
    assert "already used" in d.get("error", ""), d


def t_write_guard_client():
    try:
        bridge.client.send_sms("10086", "x", allow_write=False)
        assert False, "client 未开启写守卫"
    except WR800Error as e:
        assert "allow_write" in str(e), e


def t_health_404():
    code, d = call("GET", "/api/health")
    assert code == 200 and d.get("ok") is True, d
    code, d = call("GET", "/api/nope")
    assert code == 404 and "error" in d, d


def t_error_no_password_leak():
    secret = "TOPSECRET_PWD_9"
    b2 = WR800Bridge(host="127.0.0.1:{}".format(mock_port), password=secret)
    ok, code = b2.login_check()
    assert ok is False and str(code) != "0", (ok, code)
    # 端到端：错误密码下 bridge 返回统一 JSON 错误，且不回显密码
    b2_srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(b2))
    p2 = b2_srv.server_address[1]
    threading.Thread(target=b2_srv.serve_forever, daemon=True).start()
    try:
        try:
            urllib.request.urlopen(
                "http://127.0.0.1:{}/api/status".format(p2), timeout=6)
            assert False, "错误密码却返回 200"
        except urllib.error.HTTPError as e:
            assert e.code == 502, e.code
            body = e.read().decode("utf-8")
            assert secret not in body, body
            assert "error" in json.loads(body), body
    finally:
        b2_srv.shutdown()
        b2_srv.server_close()


def t_cache_logic():
    calls = []

    def prod():
        calls.append(1)
        return {"v": 1}

    a, hit1 = bridge.cache.get_or("__test_cache__", 5, prod)
    b, hit2 = bridge.cache.get_or("__test_cache__", 5, prod)
    assert a == b == {"v": 1}, (a, b)
    assert hit1 is False and hit2 is True, (hit1, hit2)
    assert len(calls) == 1, calls


def t_probe_external():
    r = net_probe("127.0.0.1", br_port, 2, 0.5)
    assert r["scope"] == "external", r
    assert r["success"] >= 1 and r["packet_loss_pct"] == 0, r
    assert isinstance(r["avg_latency_ms"], float), r
    r2 = net_probe("127.0.0.1", 65534, 2, 0.3)
    assert r2["packet_loss_pct"] == 100, r2
    assert r2["avg_latency_ms"] is None, r2


def t_probe_endpoint():
    q = urllib.parse.urlencode({"target": "127.0.0.1", "port": br_port, "count": 2})
    code, d = call("GET", "/api/probe?" + q)
    assert code == 200, d
    assert d["scope"] == "external" and d["success"] >= 1, d
    assert d["avg_latency_ms"] is not None, d


def t_mqtt_remaining_length():
    assert _encode_remaining_length(0) == b"\x00"
    assert _encode_remaining_length(127) == b"\x7f"
    assert _encode_remaining_length(128) == b"\x80\x01"
    assert _encode_remaining_length(321) == b"\xc1\x02"


def t_mqtt_tiny_wire():
    """用假 broker 校验 CONNECT/PUBLISH 报文字节，不连真实 broker。"""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(5)
    port = srv.getsockname()[1]
    captured = {}

    def fake_broker():
        try:
            conn, _ = srv.accept()
            p1 = conn.recv(4096)
            conn.sendall(b"\x20\x02\x00\x00")  # CONNACK: accepted
            p2 = conn.recv(4096)
            captured["p1"], captured["p2"] = p1, p2
            conn.close()
        except Exception as e:
            captured["err"] = str(e)
        finally:
            srv.close()

    t = threading.Thread(target=fake_broker, daemon=True)
    t.start()
    c = MqttTinyClient("wr800-test")
    c.connect("127.0.0.1", port)
    c.publish("wr800/status", {"wan_ipaddr": "10.0.0.1"})
    time.sleep(0.4)
    c.disconnect()
    t.join(2)
    assert "err" not in captured, captured
    p1, p2 = captured.get("p1", b""), captured.get("p2", b"")
    assert p1 and p1[0] == 0x10 and b"MQTT" in p1, p1
    assert p2 and p2[0] == 0x30 and b"wr800/status" in p2, p2
    assert b"10.0.0.1" in p2, p2


def t_mqtt_no_broker_exits():
    old = sys.argv
    sys.argv = ["mqtt_publisher.py"]
    try:
        assert mqtt_publisher.main() == 0
    finally:
        sys.argv = old


def main():
    global mock_port, br_port, bridge, mock_srv, br_srv

    mock_srv = ThreadingHTTPServer(("127.0.0.1", 0), mock_server.Handler)
    mock_port = mock_srv.server_address[1]
    threading.Thread(target=mock_srv.serve_forever, daemon=True).start()

    bridge = WR800Bridge(host="127.0.0.1:{}".format(mock_port), password="admin",
                         status_ttl=30, sms_ttl=0.2, token_ttl=120)
    br_srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(bridge))
    br_port = br_srv.server_address[1]
    threading.Thread(target=br_srv.serve_forever, daemon=True).start()

    print("mock device : http://127.0.0.1:{}/reqproc/".format(mock_port))
    print("bridge      : http://127.0.0.1:{}/\n".format(br_port))

    tests = [
        ("GET /api/status 字段完整且 IMSI 脱敏", t_login_status),
        ("显式登录成功", t_login_explicit),
        ("GET /api/sms 解码与结构", t_sms_list),
        ("GET /api/sms?limit", t_sms_limit),
        ("号码脱敏 mask=number", t_sms_mask_number),
        ("正文脱敏 mask=all", t_sms_mask_all),
        ("未读过滤 unread_only", t_sms_unread_only),
        ("GET /api/sms/count 与 /capacity", t_sms_capacity),
        ("GET /api/sms/send/preview 返回令牌", t_preview),
        ("POST 无令牌被拒", t_send_requires_token),
        ("POST 错误令牌被拒", t_send_bad_token),
        ("POST 令牌与正文不匹配被拒", t_send_token_mismatch),
        ("POST 正确令牌发送成功且写日志", t_send_ok),
        ("POST 令牌一次性不可重用", t_send_token_reuse),
        ("client 写守卫 allow_write", t_write_guard_client),
        ("health 与 404", t_health_404),
        ("错误响应不泄露密码", t_error_no_password_leak),
        ("缓存 TTL 命中逻辑", t_cache_logic),
        ("外部 TCP 探针", t_probe_external),
        ("GET /api/probe", t_probe_endpoint),
        ("MQTT 剩余长度编码", t_mqtt_remaining_length),
        ("MQTT CONNECT/PUBLISH 报文", t_mqtt_tiny_wire),
        ("MQTT 无 broker 优雅退出", t_mqtt_no_broker_exits),
    ]
    for name, fn in tests:
        check(name, fn)

    mock_srv.shutdown()
    br_srv.shutdown()
    mock_srv.server_close()
    br_srv.server_close()

    print("\n结果: {} passed, {} failed (mock WRITE_LOG 共 {} 条)".format(
        PASS, len(FAIL), len(mock_server.WRITE_LOG)))
    if FAIL:
        for name, e in FAIL:
            print("  FAILED: {} -> {}".format(name, e))
        sys.exit(1)
    print("全部通过。")


if __name__ == "__main__":
    main()
