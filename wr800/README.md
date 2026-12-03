# WR800 只读适配器 + 桥接层

零依赖、默认只读的原厂 Web API 客户端，加上一层可给 HA / MCP / MQTT 消费的 HTTP 桥接。
设备 host / 密码来自参数或环境变量，**不硬编码、不写日志**；Cookie / 认证头不落盘。

## 文件

| 文件 | 作用 |
|---|---|
| `client.py` | `WR800Client`：登录、只读查询、显式 `allow_write=True` 的写方法；`decode_sms_content` 解码 UTF-16 短信 |
| `probe.py` | 命令行只读探测脚本（设备侧字段） |
| `mock_server.py` | 离线假设备（127.0.0.1:18080），写操作只记日志 |
| `bridge.py` | HTTP 适配层：状态/短信/容量/探针接口、缓存、脱敏、写操作两段确认 |
| `net_probe.py` | 外部网络质量探针（中间节点对公网/WAN IP 做 TCP connect，非设备侧） |
| `mqtt_publisher.py` | 把 `/api/status` 发布到 MQTT；paho 优先，否则零依赖 MQTT 3.1.1 最小实现 |
| `test_bridge.py` | 起 mock + bridge，用 urllib 回归全部端点 |
| `ha_wr800.yaml.example` | HA RESTful 配置示例 |

## 架构

```
 HA REST / MCP / 浏览器 ─┐
                          ├─HTTP JSON─▶ bridge.py (:8080) ──proc_get/post──▶ WR800 设备
 MQTT publisher ──────────┘                │                      (192.168.100.1)
                                           │
  net_probe.py ──外部 TCP connect──▶ 公网目标 / WAN IP        ← 不是设备侧测量
                                           │
                                           └─MQTT PUBLISH─▶ broker (中间节点)
```

- 设备侧只读：信号/注册/电池/短信字段由 bridge 经 `client.py` 读。
- 外部测量：延迟/丢包由 `net_probe.py` 在中间节点发起（设备 Web API 未暴露 ping 入口）。
- MQTT 客户端跑在**中间节点**，不是设备上；要在设备本机跑需 shell + C。
- HA 不直接持有设备密码：密码只在 bridge 侧。

## 快速开始

```bash
# 0. 离线回归（不需要任何设备、不需要 paho）
python3 wr800/test_bridge.py

# 1. 起 mock 假设备
python3 wr800/mock_server.py --port 18080

# 2. 起 bridge（密码走环境变量，不进命令行历史）
export WR800_PASSWORD=admin
python3 wr800/bridge.py --host 127.0.0.1:18080 --port 8080

# 3. 只读端点
curl http://127.0.0.1:8080/api/status
curl 'http://127.0.0.1:8080/api/sms?limit=10&mask=number'
curl http://127.0.0.1:8080/api/sms/count

# 4. 写操作：两段确认
TOKEN=$(curl -s 'http://127.0.0.1:8080/api/sms/send/preview?number=10086&message=hello' \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["confirm_token"])')
curl -X POST http://127.0.0.1:8080/api/sms/send -H 'Content-Type: application/json' \
     -d "{\"number\":\"10086\",\"message\":\"hello\",\"confirm_token\":\"$TOKEN\"}"

# 5. 外部网络探针（中间节点）
python3 wr800/net_probe.py --target 223.5.5.5 --port 53 --count 4 --timeout 1.0
curl 'http://127.0.0.1:8080/api/probe?target=127.0.0.1&port=18080&count=2'

# 6. MQTT 上报（无 broker 时优雅退出）
python3 wr800/mqtt_publisher.py --broker 127.0.0.1:1883 --topic wr800/status --interval 30
# 强制走内置零依赖 MQTT 实现：加 --no-paho
# broker 也可由环境变量 WR800_MQTT_BROKER 提供
```

## bridge 端点

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/health` | GET | 健康检查 `{"ok":true}` |
| `/api/status` | GET | 登录 → 状态批量字段 → JSON；含 `sim_imsi_prefix`（仅前 6 位）与 `sms_unread`（若可读） |
| `/api/sms?limit=&unread_only=&mask=` | GET | 短信 JSON 列表，`content` 已 UTF-16 解码；`mask=number`/`all` 脱敏 |
| `/api/sms/count` | GET | 容量，兼容别名 `/api/sms/capacity` |
| `/api/sms/send/preview?number=&message=` | GET | 第一阶段：返回 `confirm_token`（短时有效、绑定号码+正文、一次性） |
| `/api/sms/send` | POST | 第二阶段：`{"number","message","confirm_token"}`，校验通过才真正发短信 |
| `/api/probe?target=&port=&count=` | GET | 外部 TCP 探针结果（延迟均值/极值、丢包率） |

错误统一为 `{"error": "..."}`（HTTP 400/404/500/502），不回显密码或 Cookie。

## 安全设计

- 默认只读；`client.py` 的 `switch_slot` / `set_apn_auto` / `set_bearer_auto` / `send_sms` / `reboot` / `network_scan` 必须显式 `allow_write=True`。
- bridge 只暴露“发短信”一条写接口，且必须 `preview` 拿令牌 → `POST` 带令牌；篡改号码/正文、错误/过期/重用令牌一律 400。
- 令牌 ≠ 设备管理员密码，由 bridge 进程内随机密钥 HMAC 签发，120s 有效、一次性。
- IMSI 只输出前 6 位；号码/正文可脱敏；写审计只记长度与时间，不记正文。
- 缓存：状态 30s、短信 10s、容量 30s、探针 5s，避免高频打设备。
- `login()` 用 Base64 密码（对应固件 `PASSWORD_ENCODE=true`）；登录态 600s 复用。
- `--bind` 默认 `127.0.0.1`；HA/Docker 跨容器需设 `0.0.0.0` 并自行做网络隔离。
- 注意：`loginfo` 不绑 Cookie（本机实测为全局态），能到达设备 LAN 者可读短信；请做网络隔离。

## 接口来源

本机精确固件 `pull/etc_ro/web/js/com.js` + `pull/bin/goahead` 字符串 + 实测：

- 认证：`POST /reqproc/proc_post` `goformId=LOGIN&password=Base64(pwd)` → `result=0`
- 登录态：`GET /reqproc/proc_get?cmd=loginfo` → `ok`（不绑 Cookie）
- 状态：`multi_data=1&cmd=a,b,c`
- 短信读：`cmd=sms_data_total&page&data_per_page&mem_store&tags&order_by` → `messages[]`
- 短信容量：`cmd=sms_capacity_info`；未读计数：`cmd=sms_unread_num`
- 短信内容：每 4 位 hex = 一个 UTF-16 码元（`decode_sms_content`）；发送方向反向编码为 UTF-16BE hex

## 实测状态（2026-12-03）

`python3 wr800/test_bridge.py`：**23 passed, 0 failed**。覆盖登录/状态字段与 IMSI 脱敏、短信解码与脱敏、未读过滤、容量、令牌预览、无/错/篡改/重用令牌拒绝、正确令牌发送并写 mock 日志、client 写守卫、错误不泄露密码、缓存、外部探针、MQTT 报文与无 broker 退出。全程不接触真实设备。

早期 `client.py` 对 mock 的登录/状态/短信/UTF-16 解码/写守卫亦全部通过。

## 需实机验证（只列不测）

1. 真机 `sim_imsi` 出现在状态批量查询还是设备信息；`sms_imsi_prefix` 取值与 MCC+MNC 映射。
2. `cmd=sms_unread_num` 在插卡后的字段名与取值（当前 mock 返回空，bridge 容错为 `null`）。
3. `sms_data_total` 的 `tag` 语义：当前按 `tag=="1"` 判未读，真机需确认。
4. `mem_store=0/1` 与 NV/SIM 的对应；bridge 当前固定读 `mem_store=1`。
5. `SEND_SMS` 的 `encode_type=UNICODE` + UTF-16BE hex 是否被真机接受（含 emoji 的 surrogate pair）。
6. 真机登录态是否绑 Cookie / 会话超时；bridge 当前 600s 重登。
7. 状态批量字段白名单：`lte_rsrp`/`cell_id` 等“前端有、后端 Web 无”的字段真机响应。
8. 缓存 TTL（30s/10s）是否适配真机 goahead 承受能力。
9. `ha_wr800.yaml.example` 的 `rest_command` 目前用静态 `!secret wr800_confirm_token`；需改为先调 `/preview` 再 POST 的两段式调用才能通过 bridge 校验。
10. 外部探针目标选择（CGNAT 下设备 WAN IP 可达性、运营商网络质量目标）。
11. 设备本机跑 MQTT 需 shell + C；当前原型只覆盖中间节点。
