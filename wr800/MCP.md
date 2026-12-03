# WR800 MCP Server 使用与接入文档

标准 MCP（JSON-RPC 2.0）服务器，把 WR800 的能力暴露给 AI Agent。零第三方依赖，复用 `bridge.py` / `client.py`。

## 1. 设计原则

- **复用不重写**：设备逻辑全在 `WR800Bridge`，MCP 只是传输层 + 工具定义。
- **能力透明**：每个工具标记 `verified`（真实可用）/ `unverified`（待验证）/ `unsupported`（不支持），结果里也带 `_capability`。Agent 应先调 `wr800_capabilities` 判断可信度。
- **默认只读**：写工具需进程级 `--allow-write`；发短信再叠加 bridge 的两段确认令牌（HMAC、120s、绑定号码+正文、一次性）。
- **并列入口**：不替换 HTTP API（`bridge.py`）和 MQTT（`mqtt_publisher.py`），三者共用同一 `WR800Bridge`，可同时运行。
- **轻量可移植**：标准库实现，单文件；离线 mock 回归；可部署 PVE/Docker。

## 2. 传输模式

### stdio（本地 MCP 客户端，如 Claude Desktop / Cline）

```bash
export WR800_PASSWORD=admin
python3 wr800/mcp_server.py --stdio --host 192.168.100.1
```

客户端配置示例：
```json
{
  "mcpServers": {
    "wr800": {
      "command": "python3",
      "args": ["/abs/path/wr800/mcp_server.py", "--stdio", "--host", "192.168.100.1"],
      "env": {"WR800_PASSWORD": "admin"}
    }
  }
}
```

### HTTP（远程接入，Streamable HTTP 简化版）

```bash
python3 wr800/mcp_server.py --http \
  --bind 0.0.0.0 --port 8081 \
  --auth-token $(openssl rand -hex 16) \
  --host 192.168.100.1
```

- MCP 端点：`POST /mcp`（body 为 JSON-RPC 2.0，返回 `application/json`）
- 健康检查：`GET /health`
- 认证：`Authorization: Bearer <token>` 或 `X-Auth-Token`
- **绑定非本地地址时不带 `--auth-token` 会拒绝启动**
- 会话 ID 通过 `Mcp-Session-Id` 响应头返回（客户端可忽略）

远程访问建议放在反向代理 + TLS 之后，不要把 8081 直接暴露公网。

## 3. 工具清单（14 个）

| 工具 | 能力状态 | 只读 | 说明 |
|---|---|---|---|
| `wr800_capabilities` | verified | ✓ | 列出全部工具能力状态 + 不支持清单 |
| `wr800_device_info` | verified | ✓ | 型号/固件/SDK/硬件版本/IMEI/IMSI 前缀（脱敏） |
| `wr800_status` | verified | ✓ | 综合状态（WAN/网络/信号/电量/未读） |
| `wr800_network` | verified | ✓ | 网络注册与连接摘要 |
| `wr800_signal_detail` | unverified | ✓ | RSRP/PCI/EARFCN/cell_id（Web 白名单可能不返回，结果可能空） |
| `wr800_sms_list` | verified | ✓ | 短信列表（UTF-16 解码，号码/正文可脱敏） |
| `wr800_sms_capacity` | verified | ✓ | 短信容量（NV/SIM） |
| `wr800_sms_unread` | unverified | ✓ | 未读计数（固件有 cmd，实机未验证） |
| `wr800_traffic` | unverified | ✓ | 流量统计（Web 返回实机未验证） |
| `wr800_sim_slot` | unverified | ✓ | SIM 槽位能力/当前选择 |
| `wr800_network_scan` | verified | ✗ | 扫网/读扫描结果（需 `--allow-write` 才能触发新扫描） |
| `wr800_net_quality` | verified | ✓ | 外部延迟/丢包探针（中间节点测，非设备侧） |
| `wr800_sms_send_preview` | verified | ✗ | 发短信第一步：生成确认令牌（需 `--allow-write`） |
| `wr800_sms_send` | verified | ✗ | 发短信第二步：带令牌发送（需 `--allow-write`） |

**不支持清单**（`wr800_capabilities` 返回）：AT 透传、邻区、LTE CA、band(Web)、ID_SENDAT、pcmdb、ZCELLINFO、Web shell——原厂 Web 无此能力（详见 `research/08/10`）。

## 4. 工具调用示例

读状态：
```json
{"jsonrpc":"2.0","id":1,"method":"tools/call",
 "params":{"name":"wr800_status","arguments":{}}}
```

发短信（两段）：
```json
// 第一步
{"jsonrpc":"2.0","id":2,"method":"tools/call",
 "params":{"name":"wr800_sms_send_preview",
           "arguments":{"number":"10086","message":"你好"}}}
// → confirm_token

// 第二步
{"jsonrpc":"2.0","id":3,"method":"tools/call",
 "params":{"name":"wr800_sms_send",
           "arguments":{"number":"10086","message":"你好",
                        "confirm_token":"<上一步返回>"}}}
```

## 5. 安全设计

- 密码只在 `WR800Bridge`/`WR800Client` 内存，不进任何响应与日志；异常文本会替换掉密码。
- IMSI 只暴露前 6 位（MCC+MNC）；`sms_list` 的 `mask` 参数可脱敏号码/正文。
- 写操作默认关闭；令牌与号码+正文绑定、短时、一次性；审计只记长度/时间。
- HTTP 模式强制令牌 + 建议 TLS；stdio 模式无网络暴露。

## 6. 离线测试

```bash
python3 wr800/test_mcp.py
# 结果: 32 passed, 0 failed
```

测试会起 mock 设备 + MCP HTTP 服务，覆盖：协议握手、tools/list、能力标记、全部只读工具、写工具默认拒绝、令牌认证、两段发短信、令牌错/重用拒绝。stdio 模式另测通过。

离线模拟设备：`python3 wr800/mock_server.py --port 18080`，然后 `mcp_server.py --host 127.0.0.1:18080`。

## 7. 部署（PVE / Docker）

### PVE（推荐，直接跑）

在 PVE 的 LXC（Python 3.8+）或一台常驻小虚拟机：
```bash
git clone <repo> && cd wr800
export WR800_PASSWORD=admin
nohup python3 mcp_server.py --http --bind 0.0.0.0 --port 8081 \
  --auth-token <token> --host 192.168.100.1 > mcp.log 2>&1 &
```
systemd unit 见附录。

### Docker

`wr800/Dockerfile`：
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY client.py bridge.py net_probe.py mqtt_publisher.py mcp_server.py ./
ENV WR800_HOST=192.168.100.1
EXPOSE 8081
CMD ["python3","mcp_server.py","--http","--bind","0.0.0.0","--port","8081"]
```

```bash
docker build -t wr800-mcp wr800/
docker run -d --name wr800-mcp -p 8081:8081 \
  -e WR800_PASSWORD=admin -e MCP_AUTH_TOKEN=<token> \
  wr800-mcp
```

> Docker 内访问宿主机网段的 WR800 需确保网络可达（host 网络或桥接同段）；密码/令牌用 `-e` 或 env_file，不写进镜像。

## 8. 附录：systemd unit

```ini
[Unit]
Description=WR800 MCP Server
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/wr800
Environment=WR800_PASSWORD=admin
Environment=MCP_AUTH_TOKEN=<token>
ExecStart=/usr/bin/python3 /opt/wr800/mcp_server.py --http --bind 127.0.0.1 --port 8081 --host 192.168.100.1
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

用 127.0.0.1 + 反向代理（nginx/Caddy + TLS）更安全。

## 9. 与现有能力的关系

```
WR800 设备（原厂固件，零改动）
   │ /reqproc/proc_get|proc_post
   ├── WR800Client (client.py)
   ├── WR800Bridge (bridge.py)
   │      ├── HTTP API  (bridge.py :8080)   ← HA / 浏览器
   │      ├── MQTT      (mqtt_publisher.py) ← 状态上报
   │      └── MCP       (mcp_server.py :8081) ← AI Agent  ← 本次新增
   └── net_probe.py (外部探针)
```

三者共享 bridge 的缓存、脱敏与两段确认，行为一致。

## 局域网访问（第六阶段，真机验证）

设备上 MicroMCP 绑定 `192.168.100.1:8082`（LAN 地址，非 0.0.0.0），连上 WR800 热点的设备可直连，无需 ADB/forward：

```bash
curl -X POST http://192.168.100.1:8082/mcp \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <你的token>' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"wr800_status","arguments":{}}}'
```

**安全边界**：
- 明文 HTTP，仅限可信局域网；不要暴露到公网/蜂窝侧
- 严格 Bearer token 鉴权（token 不入库、不写日志）
- 默认只读；绑定 LAN 地址隔离蜂窝 WAN
- 需要不可信网络时用外部 TLS 反向代理

详见 `research/17-安全局域网访问记录.md`（在 wr800-mcp 仓库）。
