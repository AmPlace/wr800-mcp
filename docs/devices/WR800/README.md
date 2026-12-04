# WR800 / MZ32SA 设备档案

> 个人设备基础设施成员。所有历史以本档案 + Git 提交为准，不依赖任何单次 AI 对话。
> 归档规范见 [`../../README.md`](../../README.md)（设备总索引）。

## 身份

| 项 | 值 |
|---|---|
| 商品型号 | 新讯 WR800（外壳标 MZ32A） |
| PCB | MZ32S_V1.2 |
| SoC | ZTE/ZXIC Sanechips ZX297520V3（7520V3），Cortex-A53 armv7l 软浮点 |
| 固件 | `MZ32SA_CN_XX_TH_P42U14_W_03_20230926`（2023-09-26） |
| SDK | `7520V3SCSDKV2.01.01.02P42U14` |
| 内核 | Linux 3.4.110-rt140，uClibc 0.9.33.2 |
| 资源 | 22MB RAM / 16MiB SPI-NOR（userdata 可写 3.5MB） |
| 管理 | `http://192.168.100.1`，Web 接口 zxic_web_new |
| 核心原厂服务 | goahead / zte_mifi / hostapd / dnsmasq |
| 设备 ID | `wr800-mz32sa` |

## 定位

轻量、稳定、可自动化、可被 AI Agent 管理的嵌入式通信边缘节点。保留原厂蜂窝、SIM/eSIM、热点与短信能力，增加 WISP 双上行、本地自恢复、状态监控与 HA/MQTT 接入。

## 当前架构与模块职责

> **HA First（2026-12-05）**：MicroMCP 是 WR800 的深度诊断/底层直读工具与工程资产，**不再是 dot 所有设备的默认接入标准**。新设备优先 HA 官方/社区集成、HA 原生 MQTT/REST/Webhook。WR800 保留 MicroMCP 与 uplink-manager 是因为 root 底层控制、NV/内核直读和本地网络故障恢复 HA 无法替代。完整决策见 dot `docs/HA-First-架构调整.md`。

```
WR800 设备（原厂固件，未刷机、未改 eSIM/基带）
├─ 原厂服务         goahead/zte_mifi/hostapd/dnsmasq（保持）
├─ MicroMCP         设备本机 C MCP Server，21 工具，SO_BINDTODEVICE br0 + Bearer token
│                   工具：14 设备 + 7 网络；写操作需 --allow-write
├─ uplink-manager   设备本机双上行管理器（cellular-only/wifi-only/auto）
│                   调 wpa_mini STA，管理 NAT/路由/探测，TCP 18629 控制
├─ wpa_mini         Wi-Fi STA 引擎（one-shot，无 WebUI）
└─ global.sh        幂等启动 MicroMCP + uplink-manager（trap HUP）
中间节点（PVE/NAS/Mac）：
├─ Python Bridge    HTTP :8080，统一底层接口 + 两段确认令牌
├─ Python MCP       :8081，14 工具，外部备用/调试（复用 Bridge）
├─ MQTT publisher   Discovery + LWT + retain + 重连，状态上报（复用 Bridge /api/status）
└─ Home Assistant   通用设备管理/自动化/状态展示（MQTT Discovery 优先）
```

**职责边界原则**：网络控制业务逻辑只有一份（uplink-manager 在设备本机）；MQTT/MCP/Bridge 只做传输与展示，不各维护控制逻辑。

## 当前能力（真机验证）

- 设备识别、固件/版本/SIM/网络状态只读查询
- root 获取（debug 模式 → USB 0581 → ADB 无鉴权 root）
- MicroMCP 开机自启 + LAN 直连（192.168.100.1:8082，网卡级隔离）
- 持久化自启动（path_sh + global.sh，多次重启验证）
- Wi-Fi STA / AP+STA 并发 / WISP NAT 共享（临时验证）
- 双上行三模式、状态机、NAT 隔离、配置持久化
- MQTT Discovery / LWT / 状态上报（离线验证）

## 限制与待验证

- 外置 SIM 卡座未成功识别（内置电信贴片可读）；卡座状态待硬件检查
- **蜂窝自动回退 / 混合短信 / VoLTE / 三网 IMS**：无可用 SIM，**待真机验证**
- IMS 相关字段为静态发现，原厂 Web 无 IMS 状态接口，应用处理器侧无 IMS 注册查询 AT
- Wi-Fi 热点客户端直连 MCP 未实测（USB 网卡同网段验证通过）

## 恢复

见 [`RECOVERY.md`](RECOVERY.md)。备份在 Mac 本地 `backup/`（含敏感数据，**严禁入库**）。

## 变更与证据

- [`CHANGELOG.md`](CHANGELOG.md) — 八阶段开发历史
- [`TESTS.md`](TESTS.md) — 测试矩阵与证据等级
- [`RECOVERY.md`](RECOVERY.md) — 恢复流程与备份索引
- [`research/`](research/) — 逆向笔记、接口证据、踩坑记录
