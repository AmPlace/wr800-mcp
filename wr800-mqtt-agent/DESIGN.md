# wr800-mqtt-agent 设计（阶段：离线骨架，未部署）

轻量 C MQTT 客户端，部署在 WR800 本地，取代 MicroMCP 的"对外通信"职责。设备本地网络控制仍由 uplink-manager 承担。HA First 架构。

## 定位
- **常驻服务**：设备端只保留 `wr800-mqtt-agent` + `uplink-manager` 两个。
- **淘汰**：MicroMCP（HTTP 8082 + MCP 协议层 + Bearer）；Mac/中间节点 publisher/bridge（新链路验收后）。
- **复用**：`micromcp/wr800_backend.c` 的原厂 API 直读/脱敏/NV/内核读取函数；`uplink/uplink-manager` 的 MODE_SET 控制面（loopback 18629）。

## 主题设计（基于 device_id，与 IP 无关）
```
<base>/status               状态快照 JSON（retain=false，周期上报）
<base>/availability        online/offline（retain=true，LWT=offline）
<base>/command_result      命令执行结果 JSON（retain=false）
<base>/command/set_mode    HA 下发 ← 订阅（payload: {"mode":"auto","nonce":"...","ts":...}）
<homeassistant>/sensor/<device_id>_<key>/config   Discovery（retain=true）
```
- base = `<device_id>`，device_id 固定非敏感（如 `wr800_mz32sa_01`），与现有 HA Discovery 的 identifiers/uniq_id 保持一致，IP 变化不重复设备。
- 11 个 Discovery 实体沿用 `mqtt_publisher.py STATUS_ENTITIES`（wan_ipaddr/network_type/…/cr_version），不新增 lte_rsrp。

## 状态快照字段（按真实接口，示意）
```
{"online":true,"firmware":"MZ32SA...","uptime":12345,
 "network_mode":"auto","uplink":"wifi","wan_connected":true,
 "wifi_sta_connected":true,"wan_ipaddr":"...","rsrp":-81}
```
字段来自 backend 的 t_status/t_network/t_uplink_status/wr800_health，脱敏规则沿用（身份字段不输出原值）。

## 命令集（最小，先只做闭环）
- `set_mode`：mode ∈ cellular-only/wifi-only/auto → 调 uplink-ctl MODE_SET（loopback 18629）→ 回 command_result `{cmd,mode,ok,result}`。
- `reconnect`：触发 uplink-manager RESTORE（先不做，V2）。
- 命令安全：broker topic ACL（wr800 账号只能 pub 自己的主题、sub 自己的 command/*）；payload 带 nonce + ts 防重放；uplink-ctl 控制面是 loopback，外部不可直连。
- **不做**：短信（继续 SMSGate 或后续 V2）、23 个 MCP Tool 原样搬运。

## 状态机（有界、幂等、无常驻额外进程）
1. 启动读配置（broker host/port/user/pass/device_id/interval/tls），校验必填。
2. 连接 broker（有界超时，失败指数退避 1s→30s capped），LWT 注册 offline。
3. 发布 Discovery（retain）+ availability online。
4. 周期（默认 30s）采集状态、publish；接收 command 主题消息、执行、回 result。
5. 断线：availability 由 broker LWT 标 offline；重连后重新发 Discovery+online。
6. 无 while 轮询设备 CPU/网络探测（健康被动读，网络诊断按需用 uplink-ctl STATUS）。

## 传输/TLS（研究成果，见 docs research TLS 报告）
设备出厂无任何 TLS 库（libssl/libcrypto/mbedtls/wolfssl 全无，goahead 纯 HTTP，原厂上行明文 HTTP/80）；工具链 sysroot 也无 TLS 库/头，但同工具链已有编译 mbedTLS 3.6.8 crypto 子集的先例（路径通）。

- **方案 D（默认/V1）**：明文 MQTT + 家庭可信 LAN/WISP + broker topic ACL + 每设备 token。设备端零改动、零 ROM/RAM 开销，契合 AGENTS.md §8。适用于"仅家庭 LAN 连 NAS Broker"。
- **方案 A（外出公网直连 8883 时）**：mbedTLS 3.6.x 裁剪静态链入 agent 单进程（只开 TLS1.2 client/X509/PEM/ECDSA/AES-GCM/SHA256/CTR_DRBG/entropy；关 TLS1.3/DTLS/self-test）。裁剪 ROM ~100–200KB、RAM 峰值 ~60–120KB；userdata 3.5MB / free RAM 4.5MB 可容纳；无新常驻、rootfs 零改动。CA 放 userdata 的 PEM（可轮换不重编译）。**待实测**：此 gcc 4.9.3 + uClibc 0.9.33.2 交叉编译完整 TLS 栈 + 真机握手；X509 时间校验需注意设备时间可能不准（无 NTP，/dev/rtc0 时间异常）。mTLS 不建议（无 secure element，私钥明文存 userdata 风险大于收益）。
- 排除方案：OpenSSL 静态（1–3MB，uClibc 编译困难）、wolfSSL（本地零基础）、中间代理终结（放 Mac 违背去 Mac 常驻；放 NAS 本质回到 D）。
- **决策分水岭**：先按 D 落地闭环；若确认"外出蜂窝必须直连公网 NAS:8883"，再上 A。不在 rootfs 装任何库，全部静态链入 agent，放 /mnt/userdata/。

## 配置（机器专属，不入库）
```
BROKER_HOST=NAS_LAN_IP
BROKER_PORT=1883        # 或 8883 (TLS)
MQTT_USERNAME=wr800
MQTT_PASSWORD=...       # 只在设备本地配置文件 600，不入库
DEVICE_ID=wr800_mz32sa_01
REPORT_INTERVAL=30
TLS_CA=/mnt/userdata/wr800/ca.pem   # 可选
```

## 目录/文件（本次离线骨架）
- `DESIGN.md`（本文件）
- `config.example`（占位符，无真实凭据）
- `src/`（C 骨架，后续实现）

## 约束
- 本轮不部署、不改真机、不改 HA、不新增常驻服务部署（仅设计+离线源码骨架）。
- 与 HA First 一致：MQTT 标准接入、HA 统一管理、Hermes 经 HA。
