# 个人 AI 设备档案 · WR800

> 模板起点：新讯 WR800（MZ32SA / MZ32S_V1.2）。以后每折腾完一台设备复制一份，记录设备信息、待验证能力、未来用途。不急着统一架构，也不急着全部联网。

## 1. 身份卡片

| 项 | 值 |
|---|---|
| 别名 | 家里的备用网络口 / 短信节点 |
| 商品型号 | 新讯 WR800（外壳 MZ32A） |
| PCB 丝印 | MZ32S_V1.2 |
| SoC | 中兴微 ZX297520V3（7520V3） |
| 固件 | MZ32SA_CN_XX_TH_P42U14_W_03_20230926 |
| SDK | 7520V3SCSDKV2.01.01.02P42U14 |
| 内核 | Linux 3.4.110-rt140（2023-09-26） |
| 内存/存储 | 22MB RAM / 16MiB NOR（可写 userdata 3.5MB） |
| 联网 | Wi-Fi AP（192.168.100.1）+ USB NCM 网卡（19D2:1557） |
| 管理 | `http://192.168.100.1`，admin，Web 接口 zxic_web_new |
| 档案建立 | 2026-12-03 |

## 2. 现有能力（已确认）

- 原厂热点服务（保留，不动）
- 内置 eSIM：电信贴片 SIM（ICCID 898611… / IMSI 46011…），无套餐，No Service
- 电量/充电/在线状态：Web 只读接口已实测
- 运营商/流量：接口存在，部分已验证
- 短信：后端接口完整（收发/容量/已读/USSD），待插卡实机验证
- 搜网：能扫到三家 PLMN（46001/46011/46000）
- adbd 常驻进程、busybox shell、telnetd 在固件（默认关）

## 3. 待验证能力（不阻塞主线）

| 能力 | 状态 | 前置 |
|---|---|---|
| 外置联通卡识别 | 未成功（设备读到的是内置电信卡） | 卡座硬件检查/修复 |
| 原始信号 rsrp/pci/tac | 固件内部有，Web 白名单未暴露 | root/shell 或实测 cmd 白名单 |
| 本机运行 Shell/C 程序 | **已取得 root + MicroMCP 开机自启动**：方案 A（path_sh + global.sh）4 次重启验证通过，防重复/有限重试/日志限大小/loopback+token；详见 research/16 | 当前 debug 模式；回滚：`nv set path_sh=/sbin` |
| USSD | 后端完整，UI 隐藏 | 插卡实机 |
| MQTT 客户端本机运行 | 需 shell + C/静态程序 | 本机代码执行 |

## 4. 未来用途（按优先级）

| 用途 | 可行性 | 需 Root | 备注 |
|---|---|---|---|
| 保留原厂热点 + eSIM | 原有功能 | 否 | 不动 |
| 电量/充电/在线状态监控 | 已有接口 | 否 | 接入 AI 生态 |
| 运营商及流量监控 | 部分已验证 | 否 | 接口在 |
| 接入 Mobile Station 收发短信 | 待实机验证 | 优先否 | 需明确 Mobile Station 具体产品 |
| 家庭网络 4G 备用出口 | 值得尝试 | 否 | 需切换/通知路径 |
| 独立网络质量探针 | 外部运行即可 | 否 | 设备出状态，外部测延迟 |
| 随身自动上报状态 | 本机运行可能需 shell | 可能 | 或外部节点代报 |
| 微型 MQTT 客户端 | 本机运行可能需 shell | 可能 | 或跑在中间节点 |
| 基站/频段/详细信号采集 | 固件内部有 | 可能 | 需 shell |
| 运行自编小程序 | 未实现 | 需入口 | Shell/C 优先 |

## 5. 定位与原则

- **不刷机、不替换原厂系统**：保留 eSIM 与热点服务是前提。
- **两条线并行**：实用线（已有接口接入个人 AI 生态）+ 探索线（本机代码执行/Root，不以 Root 为前提）。
- **关键认知**：Root 与代码执行是两回事。只要有正常 Shell 权限 + 可执行目录，就能跑很多普通程序，不一定需要最高权限。卡点是"本机程序运行入口"，不是 Root 本身。
- **保留原厂前提**：不换系统、不刷机；内置 eSIM 与热点服务必须继续工作。目标是把 WR800 变成"自带蜂窝网络的微型 Linux 计算机"，但不为此立即更换 OS。
- **本机代码路径**：优先 Shell/C，再 Go/Rust；内存存储极小，需验证资源消耗与旧内核（3.4.110）兼容性。
- **小节点思路**：设备负责传感与通信，重逻辑跑在家里的服务器/PVE/NAS。
- **不急着串联**：先把每台设备记清楚，积累到一定程度再连成生态。

## 6. 实用线已落地（2026-12-03，零设备依赖）

| 文件 | 作用 | 状态 |
|---|---|---|
| `wr800/client.py` | Web API 客户端（含 sms_unread），写操作默认禁用 | 实机只读实测 + mock 回归通过 |
| `wr800/bridge.py` | HTTP 适配层：/api/status、/api/sms/*、/api/probe；HMAC 两段式发短信确认 | 23 项回归全通过 |
| `wr800/mock_server.py` | 离线模拟设备（含中文短信） | 回归通过 |
| `wr800/mqtt_publisher.py` | MQTT 状态上报（paho 优先，零依赖兜底） | 回归通过 |
| `wr800/net_probe.py` | 外部 TCP 探针（延迟/丢包） | 回归通过 |
| `wr800/test_bridge.py` | 23 项回归测试 | 23 passed, 0 failed |
| `wr800/ha_wr800.yaml.example` | HA 最小配置（rest_command 需改两段式） | 待接入 |
| `wr800/mcp_server.py` | **MCP Server**（标准 JSON-RPC 2.0，stdio + HTTP 双传输） | 32 项回归 + stdio 实测通过 |
| `wr800/MCP.md` | MCP 使用/接入/部署文档（PVE/Docker/systemd） | 完成 |
| `wr800/Dockerfile` / `wr800-mcp.service` | 容器与 systemd 部署文件 | 完成 |
| `micromcp/` | **原生 C 版 MicroMCP**（mcp_core 协议层 + wr800_backend 设备层；21 工具含 7 个网络能力，SO_BINDTODEVICE 网卡隔离，Token 轮换） | 真机自启动 + LAN 直连 + 58 项回归通过 |
| `uplink/` | **Uplink Manager**（三模式/状态机/wpa_mini STA/NAT/7 个网络工具控制端） | 真机自启动+自动连接+NAT+错误密码+重启验证；蜂窝回退待 SIM |

**架构**：设备零改动 → bridge.py（跑在家里的服务器，密码只留这里）→ HA / MQTT / AI Agent / 短信转发；延迟丢包由外部节点测。

## 6.5 探索线关键结论（2026-12-03 14:20）

- **Root ≠ 代码执行**：有 Shell + 可执行目录就能跑普通程序，不必最高权限。卡点是"本机运行入口"。
- **ADB 失败真相**：`SET_DEVICE_MODE` 不在 POST 命令表，只在白名单 → POST 全失败（之前用错接口）。**正确入口：`GET /reqproc/proc_get?goformId=SysCtlUtil&action=System_MODE&debug_enable=1`**（免登录，反汇编确认）。
- **代码执行路径**：① 切 debug → USB 0581 → ADB 无鉴权 root（首选，同芯片已验证）② 切 AMT → 0201 二进制 AT 帧 popen root ③ BootROM RAM 启动（兜底，需拆机）。
- **工具链**：`riuzenn/zte-4g-portable-wifi-gcc-and-dynamically-linked-binaries` 与本机全维度匹配，编译自写 C 成立；静态链接 + soft-float 最稳。
- **社区新玩法**：电信 IMS 收短信写原厂短信库（zxic-chnct-ims）、IPv6 公网直连端点、shadow-mount 可回退底座。
- **原则**：保留原厂系统/eSIM/热点，不刷机；写操作先说明影响与回滚，用户不在设备旁只列不执行。见 `research/10`、`research/11`。

## 7. 关键资料索引（本工作区）

| 内容 | 位置 |
|---|---|
| 全过程总索引 | `research/00-总索引.md` |
| 设备识别/API/平台判定 | `WR800-第一阶段报告.md` |
| 精确固件获取 | `固件获取报告.md`、`derived/firmware/FIRMWARE_INVENTORY.md` |
| 精确固件本体 | `derived/refs/WR800-stock/`（3 分支 + 8 分区 + rootfs） |
| SIM 切换逆向 | `research/03`、`research/04` |
| ADB/Root 逆向 | `research/05` |
| 外置卡诊断 | `research/06` |
| 接入路径 | `research/07` |
| 通信能力表 | `research/08` |
| 能力评估总结 | `设备能力评估总结.md` |
| 只读客户端/离线mock/HA配置 | `wr800/` |

## 8. 阶段十三 P1/P2 修复记录（2026-12-04，待部署）

- 基线：阶段十二 `b0298e5`（MCP 2026-07-28，23 工具）；来源：独立黑盒报告 `out/blackbox-reviews/阶段十三-独立黑盒验收报告.md`
- 分支：`micromcp`=`fix/phase13-p1-p2`；`wr800-mcp`=`docs/phase13-fix`（未合并、未部署、未重启、未改真机）
- 修复：P1-1 数组工具 structuredContent；P1-2 status/network 字段错位（put_fields 奇偶配对）；P1-3 header/body 版本不一致→-32020；P2-5 sms_capacity 虚构字段更正；P2-6 uplink_capabilities 伪字段（同源）；P2-7 health 热点 ARP 口径（br0）+ 指标区分；P3 net_quality fd 复用
- P2-4 结论：signal/traffic 空值=原厂 Web cmd 白名单数据源限制（`research/08`），非代码回归，不虚构数据，仅诚实标注
- 测试：复现 5 项 → verify 23/23 → 全量回归（22+64+11+9+44）→ 官方 SDK 严格校验通过 → ASan/UBSan 0 finding
- 新 ARM 二进制：`micromcp/out/micromcp-arm-stripped`，98,288 B，MD5 `839786eadb89357e18b220c8b823281e`（回退 MD5 `ceb2cc632355368384a056f9b55b2536`）
- 状态：**离线修复完成，等待 60 分钟稳定性测试结束后统一部署 + 真机官方 SDK 复验**；P2-6/P2-7 真机确认待部署后做
- 详细修复清单/根因证据/回退/复验流程：`out/blackbox-reviews/阶段十三-P1P2修复报告.md`
