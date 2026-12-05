# MQTT Agent 架构与设备端 TLS 可行性研究（2026-12-06，离线）

## 1. 架构决策（用户定稿）
WR800 最终只保留两个自研常驻服务：`wr800-mqtt-agent`（对外通信/遥测/命令）+ `uplink-manager`（本地网络自治）。淘汰 MicroMCP Server（HTTP 8082/MCP 协议层/Bearer）、Mac publisher/bridge、独立 Python Bridge。HA 为中枢，Hermes 经 HA 官方 MCP 接入。

- 复用 `micromcp/wr800_backend.c` 的原厂 API 直读/脱敏/NV/内核读取函数；淘汰 MCP JSON-RPC/HTTP/Bearer 层。
- 23 个 MCP Tool 不原样搬运：只读查询合并为一个状态快照 JSON；命令只做最小闭环（set_mode/reconnect）。
- 主题基于 device_id（非 IP），沿用现有 HA Discovery 11 实体的 identifiers/uniq_id，IP 变化不重复设备。
- 传输分水岭：家庭可信 LAN → 明文 MQTT + topic ACL（方案 D）；外出公网直连 8883 → mbedTLS 静态（方案 A）。

## 2. 设备端 TLS 可行性（只读审计结论）
- 设备出厂**无任何 TLS 库**（rootfs/pull/16MB 镜像均无 libssl/libcrypto/mbedtls/wolfssl；goahead 纯 HTTP；strings 搜 TLS 关键字 0 命中）；原厂上行明文 HTTP/80。
- 工具链 sysroot 无 TLS 库/头，但同工具链已有编译 mbedTLS 3.6.8 crypto 子集先例（zxic-chnct-ims 项目），路径已通。
- 资源：MemTotal 22072KB / free ~4488KB；userdata 3776KB 可用 3564KB；/dev/urandom + /dev/rtc0 在位。

| 方案 | ROM | RAM | 新常驻 | 结论 |
|---|---|---|---|---|
| D 明文+ACL | 0 | 0 | 无 | 默认/V1，家庭 LAN 足够 |
| A mbedTLS 静态裁剪 | 100–200KB | 60–120KB | 无 | 外出公网直连时用，综合最优 |
| F bearSSL | 30–80KB | 10–40KB | 无 | 极限备选，生态弱 |
| C OpenSSL | 1–3MB | 数百KB+ | 无 | 排除（体积/uClibc 编译难） |
| B wolfSSL | 40–100KB | 20–60KB | 无 | 本地零基础，GPLv3 |
| E 中间代理终结 | 0 | 0 | NAS/Mac 常驻 | 放 Mac 违背去 Mac；放 NAS 回到 D |

- 证书：CA 放 userdata PEM 可轮换；X509 时间校验需注意设备时间不准（无 NTP）；mTLS 不建议（无 secure element）。
- **待实测**：mbedTLS 完整 TLS 栈在此 gcc 4.9.3 + uClibc 0.9.33.2 交叉编译 + 真机 8883 握手；ROM/RAM 数字为公开数据/同类外推，未在本目标实测。

## 3. 离线骨架（本次完成，未部署）
- `wr800-mqtt-agent/DESIGN.md`：定位/主题/字段/命令集/状态机/配置/TLS 方案
- `config.example`：占位符配置（无凭据）
- `src/mqtt_client.{h,c}`：零依赖 MQTT 3.1.1 组包/解析（CONNECT+LWT+auth/PUBLISH/SUBSCRIBE/PING/DISCONNECT），native 编译 + 单元测试通过
- `src/agent.{h,c}`、`src/main.c`：配置读取/命令白名单(uplink-ctl)/采集桩/主循环骨架；native + ASan/UBSan 编译运行通过
- 采集层为明确标注的桩（`online:false`），TODO V1.1 移植 backend；状态机骨架不启动常驻循环。

## 4. 约束与下一步
- 本轮不部署、不改真机/HA/路由器、不新增常驻服务部署。
- V1.1 待办：移植 backend 采集函数、接入 mbedTLS（如需外出 TLS）、补全状态机（CONNECT/Discovery/上报/SUBSCRIBE/重连退避）、命令 nonce/ts 防重放、broker topic ACL 配置。
- 验收顺序：新 Agent 与 MicroMCP 并存 → HA 实体/命令链路验收 → 再摘旧自启动。
