#!/usr/bin/env python3
"""WR800 HTTP 桥接层（标准库 http.server，零第三方依赖）。

架构：
    HA / MCP / MQTT publisher / 浏览器
        --HTTP JSON--> 本桥接层 (:8080)
            --proc_get / proc_post--> WR800 设备

设计要点：
- 默认只读。唯一的写操作（发短信）必须两段确认：
    1) GET  /api/sms/send/preview?number=&message=  → confirm_token
    2) POST /api/sms/send  {"number","message","confirm_token"} → 才真正调用 send_sms(allow_write=True)
- 设备 host / 密码来自 --host / --password 或环境变量 WR800_HOST / WR800_PASSWORD，不硬编码。
- 密码、Cookie、完整 IMSI/ICCID 不出现在任何响应与日志中。
- 内置 TTL 缓存（状态 30s、短信 10s、容量 30s），避免高频打设备 goahead。
- 错误统一 JSON {"error": "..."}。

用法：
    export WR800_PASSWORD=admin
    python3 wr800/bridge.py --host 127.0.0.1:18080 --port 8080
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from client import WR800Client, WR800Error, decode_sms_content

# 状态批量查询后对外暴露的白名单字段
STATUS_OUT_KEYS = [
    "wan_ipaddr", "network_type", "sub_network_type", "network_provider",
    "signalbar", "modem_main_state", "ppp_status",
    "battery_vol_percent", "battery_charging", "wifi_cur_state", "cr_version",
]


def encode_sms_content(text):
    """明文 → 设备发送格式：UTF-16BE 每码元 4 位 hex（与 mock_server._enc 一致）。"""
    return text.encode("utf-16-be").hex().upper()


def mask_number(number):
    """号码脱敏：保留头尾，中间打星。短号特殊处理。"""
    n = str(number)
    if len(n) <= 4:
        return n[:1] + "*" * max(0, len(n) - 1)
    if len(n) <= 8:
        return n[:2] + "*" * max(0, len(n) - 4) + n[-2:]
    return n[:3] + "*" * (len(n) - 7) + n[-4:]


def _to_int(value, default, lo, hi):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


class _Cache:
    """线程安全的 TTL 缓存；producer 抛异常时不写缓存。"""

    def __init__(self):
        self._data = {}
        self._lock = threading.RLock()

    def get_or(self, key, ttl, producer):
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if item and now < item[0]:
                return item[1], True
        value = producer()
        with self._lock:
            self._data[key] = (now + ttl, value)
        return value, False


class WR800Bridge:
    """桥接业务逻辑：登录、状态拼装、短信解码/脱敏、写操作两段确认。"""

    def __init__(self, host, password=None, status_ttl=30, sms_ttl=10,
                 login_ttl=600, token_ttl=120, bind="127.0.0.1"):
        self.client = WR800Client(host=host, password=password)
        self.cache = _Cache()
        self.status_ttl = status_ttl
        self.sms_ttl = sms_ttl
        self.capacity_ttl = max(30, sms_ttl)
        self.login_ttl = login_ttl
        self.token_ttl = token_ttl
        self.bind = bind
        self._login_ts = 0.0
        self._login_lock = threading.Lock()
        self._token_secret = secrets.token_bytes(32)
        self._used_nonces = set()
        self._nonce_lock = threading.Lock()
        self.audit = []  # 写操作审计：只记长度/时间，不记号码与正文

    # ---------- 认证 ----------

    def _ensure_login(self):
        now = time.time()
        if self._login_ts and now - self._login_ts < self.login_ttl:
            return
        with self._login_lock:
            now = time.time()
            if self._login_ts and now - self._login_ts < self.login_ttl:
                return
            ok, code = self.client.login()
            if not ok:
                raise WR800Error("device login failed (code={})".format(code))
            self._login_ts = now

    def login_check(self):
        """显式的登录探测（测试用），返回 (ok, code) 或抛 WR800Error。"""
        with self._login_lock:
            ok, code = self.client.login()
            if ok:
                self._login_ts = time.time()
            return ok, code

    # ---------- 只读查询 ----------

    def status(self):
        self._ensure_login()

        def produce():
            st = self.client.status()
            di = self.client.device_info()
            out = {k: st.get(k, "") for k in STATUS_OUT_KEYS}
            # 只暴露 IMSI 前缀（MCC+MNC），绝不返回完整标识。
            imsi = di.get("sim_imsi") or di.get("imsi") or di.get("SIM_IMSI") or ""
            out["sim_imsi_prefix"] = str(imsi)[:6]
            # 未读计数：cmd 在部分固件/mock 上为空，容错为 None。
            try:
                unread = self.client.sms_unread()
                dev = unread.get("sms_dev_unread_num", "")
                sim = unread.get("sms_sim_unread_num", "")
                out["sms_unread"] = {
                    "device": int(dev) if str(dev).strip().isdigit() else None,
                    "sim": int(sim) if str(sim).strip().isdigit() else None,
                }
            except Exception:
                out["sms_unread"] = None
            return out

        value, _ = self.cache.get_or("status", self.status_ttl, produce)
        return value

    def sms_list(self, limit=20, unread_only=False, mask="none"):
        """返回短信列表。mask: none=原样 / number=号码脱敏 / all=号码+正文脱敏。

        说明：固件 tag 语义依赖版本；本实现按 mock 样本与常见约定取 tag=="1" 为未读，
        实机需验证（research/08 §3 的 SET_MSG_READ tag=0 是"置为已读"动作参数，非存储值）。
        """
        self._ensure_login()
        limit = _to_int(limit, 20, 1, 200)
        key = "sms:{}:{}:{}".format(limit, bool(unread_only), mask)

        def produce():
            raw = self.client.sms_list(page=0, per_page=max(limit, 20), mem_store=1)
            out = []
            for m in raw.get("messages", []):
                tag = str(m.get("tag", ""))
                unread = (tag == "1")
                if unread_only and not unread:
                    continue
                txt = decode_sms_content(m.get("content", ""))
                number = str(m.get("number", ""))
                out.append({
                    "id": m.get("id", ""),
                    "number": mask_number(number) if mask in ("number", "all") else number,
                    "content": "[REDACTED len={}]".format(len(txt)) if mask == "all" else txt,
                    "date": m.get("date", ""),
                    "tag": tag,
                    "unread": unread,
                })
                if len(out) >= limit:
                    break
            return out

        value, _ = self.cache.get_or(key, self.sms_ttl, produce)
        return value

    def capacity(self):
        self._ensure_login()
        value, _ = self.cache.get_or(
            "capacity", self.capacity_ttl, lambda: self.client.sms_capacity())
        return value

    # ---------- 外部网络探针（不是设备侧测量） ----------

    def probe(self, target=None, port=53, count=4):
        from net_probe import probe as _probe
        target = target or "223.5.5.5"
        port = _to_int(port, 53, 1, 65535)
        count = _to_int(count, 4, 1, 20)
        key = "probe:{}:{}:{}".format(target, port, count)
        value, _ = self.cache.get_or(key, 5, lambda: _probe(target, port, count))
        return value

    # ---------- 写操作：两段确认 ----------

    def create_preview(self, number, message):
        """第一阶段：只生成与 number/message 绑定、短时有效、一次性的确认令牌。"""
        expire = int(time.time()) + self.token_ttl
        nonce = secrets.token_hex(8)
        payload = {"n": str(number), "m": str(message), "exp": expire, "nonce": nonce}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = hmac.new(self._token_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return {
            "confirm_token": b64 + "." + sig,
            "expires_in": self.token_ttl,
            "preview": {
                "number": mask_number(number),
                "message_length": len(str(message)),
                "message": str(message)[:40] + ("…" if len(str(message)) > 40 else ""),
            },
        }

    def verify_and_send(self, number, message, token):
        """第二阶段：校验令牌后才调用 client.send_sms(allow_write=True)。"""
        try:
            b64, sig = str(token).split(".", 1)
        except ValueError:
            raise WR800Error("invalid confirm_token")
        expect = hmac.new(self._token_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expect):
            raise WR800Error("invalid confirm_token")
        try:
            pad = "=" * ((4 - len(b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
        except Exception:
            raise WR800Error("invalid confirm_token")
        if payload.get("n") != str(number) or payload.get("m") != str(message):
            raise WR800Error("confirm_token does not match number/message")
        if int(payload.get("exp", 0)) < int(time.time()):
            raise WR800Error("confirm_token expired")
        nonce = str(payload.get("nonce", ""))
        with self._nonce_lock:
            if nonce in self._used_nonces:
                raise WR800Error("confirm_token already used")
            self._used_nonces.add(nonce)

        self._ensure_login()
        res = self.client.send_sms(
            str(number), encode_sms_content(str(message)), allow_write=True)
        self.audit.append({
            "ts": int(time.time()), "op": "SEND_SMS",
            "message_length": len(str(message)), "result": res.get("result", ""),
        })
        if len(self.audit) > 100:
            self.audit.pop(0)
        return {"sent": True, "result": res.get("result", "")}


def _safe_error(exc, bridge):
    """避免异常文本里意外夹带密码或 Cookie。"""
    msg = str(exc) or exc.__class__.__name__
    pwd = getattr(bridge.client, "_password", None)
    if pwd:
        msg = msg.replace(pwd, "***")
    return msg


def make_handler(bridge):
    """生成绑定 bridge 实例的 Handler，便于测试里用临时端口挂载。"""

    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass  # 静默：不记录 query（message 可能出现在 URL 里）

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, exc, code):
            self._json({"error": _safe_error(exc, bridge)}, code)

        def _q(self):
            parsed = urllib.parse.urlparse(self.path)
            return ({k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()},
                    parsed.path)

        def _body(self):
            n = _to_int(self.headers.get("Content-Length", "0"), 0, 0, 1 << 20)
            raw = self.rfile.read(n).decode("utf-8", "replace")
            try:
                return json.loads(raw)
            except ValueError:
                raise WR800Error("invalid JSON body")

        def do_GET(self):
            q, path = self._q()
            try:
                if path == "/api/health":
                    self._json({"ok": True})
                elif path == "/api/status":
                    self._json(bridge.status())
                elif path == "/api/sms":
                    limit = _to_int(q.get("limit"), 20, 1, 200)
                    unread = str(q.get("unread_only", "")).lower() in ("1", "true", "yes")
                    self._json(bridge.sms_list(limit, unread, q.get("mask", "none")))
                elif path in ("/api/sms/count", "/api/sms/capacity"):
                    self._json(bridge.capacity())
                elif path == "/api/sms/send/preview":
                    number = q.get("number", "")
                    message = q.get("message", "")
                    if not number or not message:
                        self._json({"error": "number and message required"}, 400)
                    else:
                        self._json(bridge.create_preview(number, message))
                elif path == "/api/probe":
                    self._json(bridge.probe(
                        q.get("target"), q.get("port", 53), q.get("count", 4)))
                else:
                    self._json({"error": "not found"}, 404)
            except WR800Error as e:
                self._error(e, 502)
            except Exception as e:
                self._error(e, 500)

        def do_POST(self):
            _, path = self._q()
            if path != "/api/sms/send":
                self._json({"error": "not found"}, 404)
                return
            try:
                data = self._body()
            except WR800Error as e:
                self._error(e, 400)
                return
            number = str(data.get("number", ""))
            message = str(data.get("message", ""))
            token = str(data.get("confirm_token", ""))
            if not number or not message:
                self._json({"error": "number and message required"}, 400)
                return
            if not token:
                self._json({"error": "confirm_token required; call GET /api/sms/send/preview first"}, 400)
                return
            try:
                self._json(bridge.verify_and_send(number, message, token))
            except WR800Error as e:
                self._error(e, 400)
            except Exception as e:
                self._error(e, 500)

    return BridgeHandler


def main():
    ap = argparse.ArgumentParser(description="WR800 HTTP bridge (read-only by default)")
    ap.add_argument("--host", default=os.environ.get("WR800_HOST", "192.168.100.1"),
                    help="设备地址，可含端口，如 127.0.0.1:18080")
    ap.add_argument("--password", default=os.environ.get("WR800_PASSWORD"),
                    help="设备管理员密码；建议用环境变量 WR800_PASSWORD")
    ap.add_argument("--port", type=int, default=8080, help="桥接层监听端口")
    ap.add_argument("--bind", default="127.0.0.1",
                    help="监听地址；HA/Docker 需跨容器时设 0.0.0.0 并自行做网络隔离")
    ap.add_argument("--status-ttl", type=int, default=30)
    ap.add_argument("--sms-ttl", type=int, default=10)
    args = ap.parse_args()

    bridge = WR800Bridge(args.host, args.password, args.status_ttl, args.sms_ttl,
                         bind=args.bind)
    srv = ThreadingHTTPServer((args.bind, args.port), make_handler(bridge))
    print("WR800 bridge on http://{}:{}/ -> device {}".format(args.bind, args.port, args.host))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbridge stopped; write audit entries:", len(bridge.audit))
        srv.server_close()


if __name__ == "__main__":
    main()
