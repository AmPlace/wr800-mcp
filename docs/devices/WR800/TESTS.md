# WR800 测试矩阵与证据

> 证据等级：**真机实测** / 模拟测试 / 静态发现 / 待验证 / 已否定。
> 无 SIM 的通信类测试一律标待验证，不用模拟结果代替。

## 1. 离线回归（模拟测试，全部通过）

| 测试脚本 | 覆盖 | 结果 |
|---|---|---|
| `micromcp/test_micromcp.py` | MicroMCP stdio/HTTP/工具/写授权 | 17/17 |
| `micromcp/test_client_compat.py` | 标准 MCP 客户端完整会话 | 32/32 |
| `micromcp/test_http_auth.py` | Bearer 鉴权/Content-Length/半开连接/GET 路由 | 9/9 |
| `micromcp/test_memory_safety.py` | 三个 P0 恶意输入+合法输入（阶段十新增） | 7/7 |
| `uplink/test_uplink.py` | Uplink 控制协议/模式/profile/凭据脱敏/动态字段 | 18/18 |
| `wr800/test_mqtt.py` | MQTT LWT/retain/Discovery/模板/多设备/鉴权 | 17/17 |
| `wr800/test_bridge.py` | Python bridge 7 端点 | 23/23 |
| `wr800/test_mcp.py` | Python MCP 传输 | 32/32 |
| **合计** | | **155/155** |

## 1b. 阶段八收尾实测

- 真实 mosquitto broker（Docker 临时容器）：11 个 Discovery 主题、状态反馈、LWT online→offline、val_tpl 双花括号全部通过；HA 本体未部署，记录为阻塞（验证到 broker 层）。
- 修复版二进制真机部署：MicroMCP MD5 b0093ec7、uplink MD5 05a0960a，与本地一致。

## 1c. 阶段八补充实测

- 动态网关/DNS：真机学到 gw=192.168.1.1、dns=223.5.5.5 119.29.29.29、subnet=192.168.1.0、conflict=0（不再硬编码）。
- NAT 幂等：状态机多轮循环 MASQ 恒 1；切回 cellular 后 MASQ=0、forward=0（无残留）。
- 重启13/14/15：boot_id 变化、uplink/micromcp 各 1、原厂 4 服务。
- 不同网段实测：受限于单一测试 Wi-Fi，未做；去硬编码靠源码审查 + 动态学习证明。

## 2. 真机实测（2026-12-03）

| 项 | 结果 | 证据 |
|---|---|---|
| 设备识别/版本 | cr_version/wa_version/hw_version 正确 | proc_get 只读 |
| debug 入口/root | cmd=SysCtlUtil 纠正后 → 0581 → ADB uid=0 | research/14 |
| MicroMCP 自启 | 多次重启进程 1 个、监听 192.168.100.1:8082 | research/14/18 |
| 网卡隔离 | lo 源连 8082 失败、LAN 200、SO_BINDTODEVICE | research/18 |
| Token 轮换 | 旧 401 / 新 200 | research/18 |
| 持久化 | 两次重启 userdata 文件保留、md5 一致 | research/14 |
| path_sh 自启 | 4 次重启自动运行、防重复 | research/16 |
| Wi-Fi STA | wlan0-vxd DHCP 192.168.1.170、ping 网关通 | research/19 |
| AP+STA 并发 | wlan0 AP + wlan0-vxd STA 同时 UP | research/19 |
| WISP NAT | br0 源经 NAT 上网、DNS 通 | research/19 |
| 原厂服务重置 | 重启清空 NAT/路由 → 需自启重配 | research/19 |
| uplink 三模式/自动连接 | wifi-only + profile → 自动连、NAT 装、8 次稳定 | research/20 |
| NAT 清理 | cellular-only → forward=0/masq=0 | research/20 |
| 错误密码 | 连接失败但系统稳定、有限重试 | research/20 |
| 配置持久化 | 重启后 mode/profiles 保留、600 权限 | research/20 |
| MCP 写授权 | mode_set 无 --allow-write 被拒 | research/20 |
| 长稳 | uptime 9778s（~2.7h）无重启 | 本阶段实测 |
| 资源 | MicroMCP RSS 120KB / uplink 112KB / CPU 0:00 | 本阶段实测 |
| 无 SIM 状态 | sms_capacity 返回 0、接口正常 | 本阶段实测 |

## 3. 静态发现（非实测）

- 299 cmd / 90 goformId / 能力开关（原厂 JS 静态提取）
- IMS 字段：`SMS_OVER_IP=1`、`NET_IMS_CAP=0`、`G_IMS_CMGF=0`、`IMS_APN=`（空）、`cvmod_ims=3`、`IMS_REG_EXPIRES=600000`
- zte_mifi IMS AT：`AT+CEREG`、`AT+ZIMSAMRW`、`AT+CSMS=1`、`FD*_VOLTE_TO_ATCTL`；**无 IMS 注册查询 AT、无 Web IMS 接口**
- 参考项目 zxic-chnct-ims 用 `goformId=EXECUTE_AT_COMMAND`（本机 93 项表无此 goform → 不适用）
- 归档规范日志（Downloads）为历史补录，非原始证据；以本档案 + Git 为准

## 4. 待验证（有 SIM 后必须真机验收）

| 能力 | 阻塞原因 | 验收条件 |
|---|---|---|
| 三网识卡/LTE 注册 | 无可用 SIM | 插移动/联通/电信卡 |
| IMS 注册状态 | 无 SIM + 应用侧无查询接口 | 有效 SIM + 可观测注册 |
| SMS 实际收发（蜂窝 + SMS-over-IP） | 无 SIM | 实收实发短信 |
| Wi-Fi 上网期间同时收短信 | 无 SIM | WISP 连接 + SIM 驻网 |
| 蜂窝自动回退（Auto） | 无 SIM | Wi-Fi 断 → 蜂窝接管 |
| VoLTE 通话 | 无 SIM + 无语音接口 | 单独验收，不与短信混 |
| Wi-Fi 热点客户端直连 MCP | 测试时 Mac Wi-Fi 未连 WR800 热点 | 连 daxigua_mifi 后访问 :8082 |

## 5. 已否定

- 旧 WR800 V1.1 的 `SET_DEVICE_MODE` POST 法：本机 V1.2 不适用（实测 failure + 公开原文佐证）
- 本机存在 AT-over-Web goform：否（93 项表无）
- Web 层存在 IMS 状态接口：否
- `zxic-chnct-ims` 可直接在 WR800 用：否（依赖本机不存在的 EXECUTE_AT_COMMAND）

## 阶段十一新增实测（2026-12-04）
- 热点根因：wlan0 未入 br0（真机 brctl/ARP/MAC/租约对比）
- 最小修复：bridge fix 开机自动 addif wlan0（重启验证 bridge-fix.log）
- 三次重启+冷启：boot 全变、桥/进程幂等无重复（真机）
- 网络：DNS 域名解析、网关、真实 TCP(110.242.68.3:80/223.5.5.5:53) 非 ping（真机）
- 三模式：cellular-only / wifi-only(STA+热点并发) / auto(断Wi-Fi回退蜂窝)（真机）
- 联通卡自动选择+LTE驻网（真机 IMSI 46001）
- 7h长稳：uptime 25699s、租约留存、进程稳定（真机）
- 全量回归 161 项通过（离线）
- 待验证：短信收发/WiFi+短信、IMS(无接口)、VoLTE(不可行)

## 阶段十二新增（2026-12-04）
- MCP 2026-07-28 协议：server/discover、版本协商(-32022)、resultType/ttlMs/cacheScope、无 initialize(-32601)、结构化输出（真机+SDK）
- 官方 SDK 2.3.0 黑盒真机 43/43（连续3次）：discover/list_tools/call_tool/严格 outputSchema 校验
- 脱敏：无15位连续数字、无原始 imsi/iccid/imei 字段；imei 前6后2、imsi 前6
- ASan/UBSan：P0 恶意输入无崩溃；mcp_appj null 结尾修复后 health 连续稳定
- 全量 239 项（22+64+11+9+43+18+23+32+17）
- ARM 部署 MD5 ceb2cc63，真机一致；资源：二进制 96KB、RSS 264KB

## 指标口径说明（2026-12-04 实测，避免误判）

- **load avg ≈ 37 不是过载/失控**：`/proc/loadavg`=37.26/37.23/37.21 `1/130`（仅 1 个可运行），`/proc/stat` idle 约 88%、单核 cpu0，纹丝不动的 37 来自 30+ 个常驻内核 D 状态线程（dwc_otg_thread、zx29_mmc0/1、rpMsg_Hisr、LTE_LPM_INTHISR、UICCMng 等，ppid=2 kthreadd）。Linux loadavg 计入 D 状态线程，属该固件常态，非采集 bug、非进程失控。
- **MemFree 低（~2MB）不是内存不足**：MemTotal 22072KB、MemFree 2048KB、**Cached 5712KB**（可回收 page cache）、AnonPages 仅 2480KB。真实可用 ≈ MemFree+Cached ≈ 7.7MB（35%）；无 Swap、无泄漏。评估内存请同时看 Cached/AnonPages，不要只看 MemFree。
- 自研组件 RSS 极小：micromcp ~288KB、uplink-manager ~108KB；最大是原厂 zte_mifi ~2.1MB、goahead ~1MB。
- RSRP 两次采样 -80/-82 dBm 属正常波动（同字段、不同时刻），非取数路径 bug。
- 结论：三项"看似异常"均为口径误读，设备健康、无需修复。

## actual_uplink 语义修复测试（2026-12-05，离线）
- 5场景（假ip/iptables+native+mock）：双链路→mixed、仅Wi-Fi→wifi、仅蜂窝→cellular、蜂窝出口但WiFi在用→mixed、无路由→unknown，全对。
- actual_uplink 现基于内核 ip route get（不发包）+ NAT计数；新增 uplink_basis 依据字段。
- 全量回归149项；ASan/UBSan CLEAN；无外网发包审计（无ping/curl/DNS/轮询）；单次耗时~130ms。
- ARM 100848B MD5 2b6718c6e5f18d9d57ae19614bd6ee7a，未部署；真机TX/RX对比待部署验证。

## 动态地址与局域网接入测试（2026-12-05，离线）
- uplink/upstream-mcp-enable.sh：蜂窝接口拒绝、无IP/无效IP拒绝、缺token拒绝、幂等、启动参数(bind 0.0.0.0 + iface wlan0-vxd + 独立token + 无allow-write)全通过。
- disable.sh 幂等；4脚本 sh -n 通过。
- 客户端固定IP扫描：均 env 可覆盖；HA Discovery identifiers/uniq_id/topic 基于 device_id（IP变化不重复）。
- 真机项（同上游Wi-Fi访问/IP变化/重连/多设备/非可信拒绝）未执行——设备不在线、本轮不部署，见 research/31。
