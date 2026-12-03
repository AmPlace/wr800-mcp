#!/usr/bin/env python3
"""WR800 MCP Server —— 把 WR800 的能力暴露给 AI Agent（标准 MCP 协议）。

特性：
- 标准 MCP：JSON-RPC 2.0；initialize / tools/list / tools/call / ping / resources/list / prompts/list。
- 双传输：stdio（本地 MCP 客户端）与 HTTP（Streamable HTTP 简化版，远程接入，可加 Bearer 令牌）。
- 复用 WR800Bridge（bridge.py）与 WR800Client（client.py），不重复实现设备逻辑。
- 每个工具标记能力状态：verified(真实可用) / unverified(待验证) / unsupported(不支持)。
- 默认只读；写工具需进程级 --allow-write，发短信再叠加两段确认令牌（复用 bridge 的 HMAC 机制）。
- 保留原有 HTTP API（bridge.py）与 MQTT（mqtt_publisher.py），本服务是并列入口，不替换它们。

用法：
    # 本地 stdio（MCP 客户端配置 command=python3, args=[...,'--stdio']）
    export WR800_PASSWORD=admin
    python3 wr800/mcp_server.py --stdio

    # HTTP 远程接入
    python3 wr800/mcp_server.py --http --bind 0.0.0.0 --port 8081 \
        --auth-token <random-token> --allow-write

    # 离线模拟测试
    python3 wr800/mock_server.py --port 18080 &
    python3 wr800/mcp_server.py --http --host 127.0.0.1:18080 --port 8081
"""

import argparse
import json
import os
import secrets
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bridge import WR800Bridge, mask_number, _safe_error
from client import WR800Error

SERVER_NAME = "wr800-mcp"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05", "2024-10-07")
DEFAULT_PROTOCOL = "2024-11-05"

# ---- 能力状态 ----
VERIFIED = "verified"        # 真实可用：本机实测或固件确证且已测
UNVERIFIED = "unverified"    # 待验证：固件/前端存在，但 Web 白名单或实机未确认
UNSUPPORTED = "unsupported"  # 不支持：原厂 Web 无此能力

# 不支持的能力（明确告知 Agent，避免幻觉）
UNSUPPORTED_CAPABILITIES = [
    {"name": "at_passthrough", "reason": "原厂 Web 无 AT 透传 goformId（research/08 §2）"},
    {"name": "neighboring_cell", "reason": "固件全量搜索无邻区 cmd/AT（research/08 §2）"},
    {"name": "lte_ca", "reason": "固件无 LTE CA 字段（research/08 §1）"},
    {"name": "band_web", "reason": "Web 无 band cmd；仅 AT 层有设置式（research/08 §1）"},
    {"name": "id_sendat", "reason": "本机固件不存在该 goformId（research/10 §1.4）"},
    {"name": "pcmdb", "reason": "固件与前端均无此字符串（research/08 §4）"},
    {"name": "zcellinfo", "reason": "本机只有 AT+ZNCELLINFO?，无 AT+ZCELLINFO（research/08 §0）"},
    {"name": "web_shell", "reason": "原厂 Web 无代码执行/CGI 上传入口（research/10 §1.3）"},
]

SIGNAL_FIELDS = ["rssi", "rscp", "lte_rsrp", "lte_rsrq", "lte_snr", "cell_id",
                 "lte_pci", "lte_sinr", "lte_earfcn", "tac_code",
                 "global_cell_id", "cell_id_list", "cell_not_correct"]
TRAFFIC_FIELDS = ["realtime_tx_bytes", "realtime_rx_bytes", "realtime_time",
                  "realtime_tx_thrpt", "realtime_rx_thrpt", "monthly_tx_bytes",
                  "monthly_rx_bytes", "monthly_time", "date_month", "traffic_alined_delta"]


def _schema(props=None, required=None):
    return {"type": "object", "properties": props or {}, "required": required or []}


def _s(name, desc, status, schema=None, read_only=True, needs_write_flag=False):
    """工具定义：description 前缀统一标记能力状态，便于 Agent 判断可信度。"""
    tag = {"verified": "真实可用", "unverified": "待验证", "unsupported": "不支持"}[status]
    ann = {"readOnlyHint": read_only, "destructiveHint": False, "openWorldHint": False}
    return {
        "name": name,
        "description": "[{}] {}".format(tag, desc),
        "inputSchema": schema or _schema(),
        "annotations": ann,
        "_capability": status,
        "_needs_write_flag": needs_write_flag,
    }


TOOLS = [
    _s("wr800_capabilities", "列出本 MCP 暴露的全部工具及其能力状态（verified/unverified/unsupported），"
       "以及不支持的能力清单。调用此工具可了解哪些结果可信。", VERIFIED),
    _s("wr800_device_info", "读取设备型号、固件/SDK 版本、硬件版本、IMEI、SIM IMSI 前缀"
       "（不返回完整 IMSI/ICCID）。", VERIFIED),
    _s("wr800_status", "综合状态：WAN IP、网络类型/运营商、信号格、modem 状态、PPP、电量、"
       "Wi-Fi、固件版本、未读数。", VERIFIED),
    _s("wr800_network", "网络注册与连接摘要：制式、运营商、modem/PPP 状态、WAN IP、信号格。", VERIFIED,
       _schema({"detail": {"type": "boolean", "description": "true=附带全部状态字段"}})),
    _s("wr800_signal_detail", "细粒度射频指标：RSRP/RSRQ/SINR/RSSI/PCI/EARFCN/cell_id/TAC。"
       "固件内部存在，但 goahead cmd 白名单可能不暴露——结果可能为空。", UNVERIFIED,
       _schema({"fields": {"type": "array", "items": {"type": "string"},
                           "description": "自定义字段列表；默认使用内置信号字段集"}})),
    _s("wr800_sms_list", "读取短信列表（含 UTF-16 解码）。号码/正文可选择脱敏。当前设备无可用 SIM 时为空。",
       VERIFIED, _schema({
           "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
           "unread_only": {"type": "boolean", "default": False},
           "mask": {"type": "string", "enum": ["none", "number", "all"], "default": "none"},
       })),
    _s("wr800_sms_capacity", "短信容量：NV/SIM 总容量与已用（收/发/草稿）。", VERIFIED),
    _s("wr800_sms_unread", "未读短信计数（设备侧/NV 与 SIM）。固件有 cmd，实机字段待验证。", UNVERIFIED),
    _s("wr800_traffic", "数据流量统计：实时/月累计字节、时长、速率、时间、校准偏移。"
       "固件每秒轮询这些字段，但 Web 返回实机未验证。", UNVERIFIED,
       _schema({"fields": {"type": "array", "items": {"type": "string"},
                           "description": "自定义字段列表；默认使用内置流量字段集"}})),
    _s("wr800_sim_slot", "SIM 槽位能力/当前选择（simcard_type/esimSlot/sim_slot）。"
       "接口存在但槽位语义与物理卡座对应未验证。", UNVERIFIED),
    _s("wr800_network_scan", "触发蜂窝网络扫描并读取结果（三家 PLMN、RAT）。"
       "注意：触发扫描会短暂改变 modem 状态；属于写操作但无配置持久化。", VERIFIED,
       _schema({"result_only": {"type": "boolean", "default": True,
                                "description": "true=只读取最近一次扫描结果，不触发新扫描"}}),
       read_only=False, needs_write_flag=True),
    _s("wr800_net_quality", "外部网络质量探针（延迟/丢包）。在中间节点对公网目标发起，"
       "不是设备侧测量。", VERIFIED,
       _schema({"target": {"type": "string", "default": "223.5.5.5"},
                "port": {"type": "integer", "default": 53},
                "count": {"type": "integer", "minimum": 1, "maximum": 20, "default": 4}})),
    _s("wr800_sms_send_preview", "发短信第一段：生成与号码/正文绑定、120 秒有效、"
       "一次性的确认令牌，并返回脱敏预览。不实际发送。", VERIFIED,
       _schema({"number": {"type": "string"}, "message": {"type": "string"}},
               ["number", "message"]), read_only=False, needs_write_flag=True),
    _s("wr800_sms_send", "发短信第二段：必须携带上一步的 confirm_token，且令牌与号码/正文匹配。"
       "未开启 --allow-write 时不可用。", VERIFIED,
       _schema({"number": {"type": "string"}, "message": {"type": "string"},
                "confirm_token": {"type": "string"}}, ["number", "message", "confirm_token"]),
       read_only=False, needs_write_flag=True),
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


class MCPServer:
    """与传输无关的 MCP 逻辑层。"""

    def __init__(self, bridge, allow_write=False):
        self.bridge = bridge
        self.allow_write = allow_write

    # ---------- JSON-RPC ----------

    @staticmethod
    def _ok(id_, result):
        return {"jsonrpc": "2.0", "id": id_, "result": result}

    @staticmethod
    def _err(id_, code, message, data=None):
        e = {"code": code, "message": message}
        if data is not None:
            e["data"] = data
        return {"jsonrpc": "2.0", "id": id_, "error": e}

    @staticmethod
    def _text(obj):
        return {"content": [{"type": "text",
                             "text": json.dumps(obj, ensure_ascii=False, indent=1)}]}

    def negotiate(self, requested):
        return requested if requested in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL

    def handle(self, req):
        """处理一条 JSON-RPC 请求；notification（无 id）返回 None。"""
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
            return self._err(None, -32600, "Invalid Request")
        id_ = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if id_ is None:
            return None  # notification：不响应
        try:
            if method == "initialize":
                cap = params.get("capabilities") or {}
                proto = self.negotiate(params.get("protocolVersion"))
                return self._ok(id_, {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"listChanged": False},
                        "prompts": {"listChanged": False},
                        "logging": {},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": "WR800 只读设备节点。先调用 wr800_capabilities 了解每项能力的可信度；"
                                    "写操作需 --allow-write 且短信需两段确认令牌。",
                })
            if method == "ping":
                return self._ok(id_, {})
            if method == "tools/list":
                tools = []
                for t in TOOLS:
                    item = {k: t[k] for k in ("name", "description", "inputSchema", "annotations")}
                    tools.append(item)
                return self._ok(id_, {"tools": tools})
            if method == "tools/call":
                name = params.get("name")
                args = params.get("arguments") or {}
                if name not in TOOL_MAP:
                    return self._ok(id_, {"content": [{"type": "text",
                                        "text": "unknown tool: {}".format(name)}], "isError": True})
                return self._ok(id_, self._call_tool(name, args))
            if method in ("resources/list", "prompts/list"):
                return self._ok(id_, {"resources": [], "prompts": []})
            if method in ("resources/read", "prompts/get"):
                return self._err(id_, -32602, "no resources/prompts defined")
            return self._err(id_, -32601, "Method not found: {}".format(method))
        except Exception as e:
            return self._err(id_, -32603, "Internal error: {}".format(_safe_error(e, self.bridge)))

    # ---------- 工具实现 ----------

    def _call_tool(self, name, args):
        t = TOOL_MAP[name]
        if t["_needs_write_flag"] and not self.allow_write:
            return {"content": [{"type": "text",
                    "text": "工具 {} 已禁用：服务未开启 --allow-write（默认只读）。".format(name)}],
                    "isError": True}
        try:
            result = getattr(self, "_tool_" + name)(args)
        except WR800Error as e:
            return {"content": [{"type": "text", "text": "error: {}".format(_safe_error(e, self.bridge))}],
                    "isError": True}
        except Exception as e:
            return {"content": [{"type": "text",
                    "text": "error: {}".format(_safe_error(e, self.bridge))}], "isError": True}
        # 在结果里附带能力状态，便于 Agent 二次判断
        if isinstance(result, dict):
            result = dict(result)
            result["_capability"] = t["_capability"]
        return self._text(result)

    def _raw(self, fn, *a, **kw):
        self.bridge._ensure_login()
        return fn(*a, **kw)

    def _tool_wr800_capabilities(self, args):
        return {
            "tools": [{"name": t["name"], "capability": t["_capability"],
                       "read_only": t["annotations"]["readOnlyHint"],
                       "needs_write_flag": t["_needs_write_flag"]} for t in TOOLS],
            "unsupported": UNSUPPORTED_CAPABILITIES,
            "notes": "verified=本机实测/固件确证; unverified=固件存在但未实机验证; unsupported=原厂Web无此能力",
            "note": "此工具结果恒为 verified（元信息），不依赖设备可达。",
        }

    def _tool_wr800_device_info(self, args):
        di = self._raw(self.bridge.client.device_info)
        keep = ["cr_version", "wa_version", "hw_version", "imei", "msisdn"]
        out = {k: di.get(k, "") for k in keep}
        imsi = di.get("sim_imsi") or di.get("imsi") or ""
        out["sim_imsi_prefix"] = str(imsi)[:6]
        return out

    def _tool_wr800_status(self, args):
        return self.bridge.status()

    def _tool_wr800_network(self, args):
        st = self.bridge.status()
        keys = ["network_type", "sub_network_type", "network_provider", "modem_main_state",
                "ppp_status", "wan_ipaddr", "signalbar", "simcard_roam"]
        if args.get("detail"):
            return dict(st)
        return {k: st.get(k, "") for k in keys}

    def _tool_wr800_signal_detail(self, args):
        fields = [str(x) for x in args.get("fields", [])] or SIGNAL_FIELDS
        fields = [f for f in fields if f.isalnum() or f == "_"][:50]
        raw = self._raw(self.bridge.client.status, fields)
        return {"fields": fields, "values": raw,
                "warning": "固件内部存在这些键，但 goahead cmd 白名单可能不返回；空值不代表无信号。"}

    def _tool_wr800_sms_list(self, args):
        return self.bridge.sms_list(
            limit=args.get("limit", 20),
            unread_only=bool(args.get("unread_only", False)),
            mask=args.get("mask", "none"))

    def _tool_wr800_sms_capacity(self, args):
        return self.bridge.capacity()

    def _tool_wr800_sms_unread(self, args):
        raw = self._raw(self.bridge.client.sms_unread)
        return {"sms_dev_unread_num": raw.get("sms_dev_unread_num", ""),
                "sms_sim_unread_num": raw.get("sms_sim_unread_num", "")}

    def _tool_wr800_traffic(self, args):
        fields = [str(x) for x in args.get("fields", [])] or TRAFFIC_FIELDS
        fields = [f for f in fields if (f.isalnum() or f == "_")][:50]
        raw = self._raw(self.bridge.client.status, fields)
        return {"fields": fields, "values": raw,
                "warning": "固件存在这些字段，Web 返回值实机未验证（research/08 §5）。"}

    def _tool_wr800_sim_slot(self, args):
        raw = self._raw(self.bridge.client.sim_slot)
        return {"values": raw, "warning": "槽位编号与物理卡座对应关系未验证（research/03/06）。"}

    def _tool_wr800_network_scan(self, args):
        if args.get("result_only", True):
            return self._raw(self.bridge.client.scan_result)
        res = self._raw(self.bridge.client.network_scan, allow_write=True)
        return {"trigger": res, "note": "扫描是写操作但无配置持久化；结果请再调用 result_only=true 读取。"}

    def _tool_wr800_net_quality(self, args):
        return self.bridge.probe(args.get("target"), args.get("port", 53),
                                 args.get("count", 4))

    def _tool_wr800_sms_send_preview(self, args):
        number = str(args.get("number", ""))
        message = str(args.get("message", ""))
        if not number or not message:
            raise WR800Error("number and message required")
        return self.bridge.create_preview(number, message)

    def _tool_wr800_sms_send(self, args):
        number = str(args.get("number", ""))
        message = str(args.get("message", ""))
        token = str(args.get("confirm_token", ""))
        if not number or not message or not token:
            raise WR800Error("number, message and confirm_token required")
        return self.bridge.verify_and_send(number, message, token)


# ---- stdio 传输 ----

def serve_stdio(mcp):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            print(json.dumps(MCPServer._err(None, -32700, "Parse error")), flush=True)
            continue
        resp = mcp.handle(req)
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)


# ---- HTTP 传输（Streamable HTTP 简化版：POST JSON-RPC，返回 application/json） ----

def make_http_handler(mcp, auth_token=None, session_id=None):
    class MCPHTTPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass  # 不记录请求内容（可能含短信正文）

        def _json(self, obj, code=200, extra_headers=None):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self):
            if not auth_token:
                return True
            h = self.headers.get("Authorization", "")
            if h == "Bearer " + auth_token:
                return True
            return self.headers.get("X-Auth-Token") == auth_token

        def do_GET(self):
            if self.path in ("/health", "/mcp/health"):
                self._json({"ok": True, "server": SERVER_NAME})
            else:
                self._json({"error": "not found; MCP endpoint is POST /mcp"}, 404)

        def do_POST(self):
            if self.path not in ("/mcp", "/"):
                self._json({"error": "not found"}, 404)
                return
            if not self._authorized():
                self._json({"error": "unauthorized"}, 401)
                return
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n <= 0 or n > (1 << 20):
                    raise ValueError("invalid body length")
                req = json.loads(self.rfile.read(n).decode("utf-8", "replace"))
            except Exception:
                self._json(MCPServer._err(None, -32700, "Parse error"), 400)
                return
            headers = {"Mcp-Session-Id": session_id} if session_id else None
            resp = mcp.handle(req)
            if resp is None:
                self._json({}, 202, headers)  # notification
            else:
                self._json(resp, 200, headers)

    return MCPHTTPHandler


def main():
    ap = argparse.ArgumentParser(description="WR800 MCP Server (standard JSON-RPC 2.0)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stdio", action="store_true", help="MCP over stdin/stdout")
    mode.add_argument("--http", action="store_true", help="MCP over HTTP (remote)")
    ap.add_argument("--host", default=os.environ.get("WR800_HOST", "192.168.100.1"),
                    help="设备地址，可含端口（离线测试用 127.0.0.1:18080）")
    ap.add_argument("--password", default=os.environ.get("WR800_PASSWORD"),
                    help="设备管理员密码；建议环境变量 WR800_PASSWORD")
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8081)
    ap.add_argument("--auth-token", default=os.environ.get("MCP_AUTH_TOKEN"),
                    help="HTTP 模式 Bearer 令牌；绑定非本地地址时强烈建议设置")
    ap.add_argument("--allow-write", action="store_true",
                    help="启用写工具（扫网触发/发短信）；默认关闭=纯只读")
    args = ap.parse_args()

    bridge = WR800Bridge(args.host, args.password)
    mcp = MCPServer(bridge, allow_write=args.allow_write)

    if args.stdio:
        serve_stdio(mcp)
        return

    if args.bind not in ("127.0.0.1", "localhost", "::1") and not args.auth_token:
        print("refusing to bind non-local address without --auth-token", file=sys.stderr)
        sys.exit(2)
    sid = secrets.token_hex(8)
    srv = ThreadingHTTPServer((args.bind, args.port),
                              make_http_handler(mcp, args.auth_token, sid))
    print("WR800 MCP on http://{}:{}/mcp (session {}) -> device {}".format(
        args.bind, args.port, sid[:8], args.host), file=sys.stderr)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    main()
