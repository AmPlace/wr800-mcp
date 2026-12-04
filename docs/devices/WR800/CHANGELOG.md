# WR800 变更日志（按时间追加，不删旧记录）

> 模板：`## 日期 · 阶段N：标题` + 目标/环境/已实现/修改文件/接口/测试/踩坑/决策/回滚/后续/Git commit。
> 证据等级：原厂实现 / 静态发现 / 模拟测试 / 真机实测 / 待验证 / 已否定。

---

## 2026-12-03 · 阶段一：设备识别与原厂 API 探索

- **目标**：认识设备，不改固件。
- **环境**：WR800 MZ32SA，固件 P42U14 W_03_20230926，Wi-Fi + USB NCM。
- **已实现**：只读 API 摸清（zxic_web_new；299 cmd / 90 goformId / 20 能力开关）；平台判定 ZX297520V3（固件串 + USB 19d2:1557 + SDK）；接口速查。
- **修改文件**：无设备修改；产物 `WR800-第一阶段报告.md`、`derived/api/inventory.json`。
- **接口**：`/reqproc/proc_get`（读）、`/reqproc/proc_post`（写）；登录 Base64 密码。
- **测试**：真机只读查询；搜网返回三家 PLMN（≠ 可注册）。
- **踩坑**：`goformId=SysCtlUtil` 误用（实为 cmd 参数，阶段五纠正）；联通外置卡未识别。
- **决策**：不刷机、只读优先。
- **回滚**：无修改。
- **证据**：静态发现 + 真机只读。

## 2026-12-03 · 阶段二：固件获取与逆向

- **目标**：拿到本机精确固件与可恢复副本。
- **已实现**：GitLab `ZX7520v3_Firmwares/xinxun-mifi/MZ32S` 找到精确分支；解包 rootfs（goahead/zte_mifi/libatutils）；确认 SDK 串与本机一致。
- **修改文件**：无设备修改；`derived/refs/WR800-stock/`、`固件获取报告.md`。
- **测试**：文件哈希对比；共享 firmware 仓库 commit `2a9c0349c888e4e4bee0f07a73e198a413eb8fea`。
- **决策**：公开固件仅作对照，不能当本机独有备份（阶段五补做本机备份）。

## 2026-12-03 · 阶段三：能力评估与 MCP

- **目标**：评估可编程能力，开发 MCP。
- **已实现**：Python WR800 Bridge（HTTP :8080）、Python MCP Server（stdio/HTTP，14 工具）、原生 C MicroMCP 雏形（协议层/设备层分离）。
- **修改文件**：`wr800/*`、`micromcp/*`。
- **测试**：mock 回归（17/17）、客户端兼容（32/32）、QEMU（非真机）。
- **证据等级**：模拟测试（此阶段 C 版未在真机运行）。

## 2026-12-03 · 阶段四：Root 获取与 MicroMCP 真机运行

- **目标**：获得本机执行权限并跑 MicroMCP。
- **已实现**：纠正参数名 `cmd=SysCtlUtil&action=System_MODE&debug_enable=1` → debug 模式 → USB 0581 → ADB 无鉴权 root（`uid=0`）；MicroMCP 真机 push + stdio/HTTP 验证；三段排错修复栈溢出/HTTP 头分隔/sizeof 指针。
- **测试**：真机 root、stdio、HTTP、RSS 104-136KB；多次重启。
- **修改文件**：`micromcp/*`。
- **Git**：`76876fc`（root + 真机验证）、`8f8dda4`（栈/头修复）。
- **证据等级**：真机实测。

## 2026-12-03 · 阶段五：持久化自启动

- **目标**：开机自启，不依赖 Mac/ADB。
- **已实现**：本机完整 MTD 备份（Mac `backup/`，含敏感数据不入库）；`path_sh` 指向 `/mnt/userdata/sbin` + 自定义 global.sh（防重复/有限重试/日志限大小/loopback+token）；4 次重启验证。
- **回滚**：`nv set path_sh=/sbin`。
- **Git**：`fd05bdd`（方案评估）、`f4b18f9`（实施 + 4 次重启）。
- **证据等级**：真机实测（备份 SHA256、重启 boot_id 变化）。

## 2026-12-03 · 阶段六：安全局域网访问

- **目标**：LAN 设备直连 MCP，不暴露公网。
- **已实现**：绑 `192.168.100.1:8082` + `SO_BINDTODEVICE br0`（网卡级隔离）；Bearer 严格解析；HTTP 加固（超时/长度/GET 路由）；Token 轮换（旧值失效）。
- **测试**：无 forward LAN 直连 200；无/错/body token 401；lo 源隔离、LAN 正常；两次重启。
- **Git**：`af2abb3`、`4271b02`、`165038b`、`3fa4fe7`。
- **踩坑**：绑定 LAN IP ≠ 绑网卡 → 补 SO_BINDTODEVICE；文档曾泄漏 token → 轮换 + 全文档脱敏。
- **证据等级**：真机实测。

## 2026-12-03 · 阶段七：双上行网络管理器

- **目标**：Wi-Fi + 蜂窝统一管理。
- **已实现**：`uplink-manager`（三模式/状态机/探测/NAT/配置持久化），复用 wpa_mini one-shot（无 WebUI）；MicroMCP 扩展至 21 工具（+7 网络工具）。
- **关键决策**：Unix DGRAM socket 在本机 sendto 回复失败 → 改 TCP 127.0.0.1:18629。
- **测试**：自启、自动连接、NAT 安装/清理、错误密码稳定、配置持久化、MCP 写授权、恢复原厂。
- **Git**：`179479e`（管理器）、`86d4d50`（7 工具）。
- **待验证**：蜂窝自动回退、混合短信（无 SIM，明确标记 unverified-no-sim）。
- **证据等级**：真机实测（大部分）/ 待验证（回退）。

## 2026-12-03 · 阶段八：架构收敛、HA 集成、IMS 研究与建档

- **目标**：收敛职责、补 HA MQTT Discovery、IMS 只读研究、建立长期档案。
- **已实现**：
  - 审查全实现（Python/C/Git/阶段记录），识别冗余与 bug。
  - 修高危 bug：MicroMCP b64/g_va 越界、uplink SCAN 空壳/`killall udhcpc` 全局杀伤/凭据注入。
  - MQTT publisher 补 Discovery + LWT + retain + 断线重连（单文件增量，不建 C 守护）；HA yaml 修 RSRP 错配与静态令牌缺陷。
  - IMS 只读静态研究（NV 字段 + zte_mifi 交叉引用 + 参考项目）。
  - 建立 `docs/devices/WR800/` 档案；归档规范写入 AGENTS.md。
- **测试**：全离线 141 项通过；真机资源 RSS 120/112KB、uptime 9778s。
- **修改文件**：见下方 Git 提交。
- **决策**：MQTT Discovery 优先；Python MCP 保留为备用；不重写稳定底层；不冒充实测。
- **待验证**：三网 IMS/短信/VoLTE/蜂窝回退（需 SIM）。
- **Git**：本阶段提交见文末追加。

---

> 后续阶段在此追加，不删改上述历史。更正旧结论以「更正」条目追加并注明依据。

---

## 2026-12-03 · 阶段八收尾：验收与音频可行性研究

- **目标**：不扩大功能，完成收尾验收（二进制部署/MQTT 实测/音频研究/测试方案/档案同步）。
- **已实现**：
  - 发现阶段八 bug 修复只改源码未重新编译 → 重新交叉编译并 push 修复版到真机（MD5 一致）。
  - 安全修复真机回归：401/200、网卡隔离、SCAN 诚实返回、写授权拒绝、原厂 DHCP 正常。
  - 真实 mosquitto broker 验证 HA Discovery 11 实体 + 状态 + LWT 在线/离线；期间发现并修复 val_tpl 单花括号 bug（HA 模板语法）。
  - 内核音频/VoLTE 只读研究（linux-3.4）：有音频数据面驱动、无呼叫控制面、WR800 未启用音频硬件。
  - 补功耗方案/长期稳定性/插卡三网验收矩阵。
- **修复 bug**：mqtt val_tpl `{{}}` 被 str.format 吞成单花括号（改字符串拼接）+ 测试断言。
- **测试**：全离线 141/141 + MQTT 13/13；真机重启12 安全回归全过；真实 broker LWT/Discovery 通过。
- **阻塞**：HA 本体当前环境未部署（仅验证到 broker 层，HA 侧显式记录）；无 SIM 通信类保持待验证。
- **Git commit**：本阶段提交见文末追加。

---

## 2026-12-03 · 阶段八补充：动态网关与 NAT 幂等修复

- **目标**：不扩大功能，修复 uplink-manager 网络配置问题。
- **已实现**：
  - 去除硬编码网关 `PROBE_GW 192.168.1.1`：网关从 `ip route show dev wlan0-vxd` 动态读（udhcpc 设置），DNS 从 resolv.conf 动态读，网段从 IP 解析。
  - STATUS 新增 gw/dns/subnet/conflict 字段；网段冲突（上游 == br0 192.168.100.x）明确报告 WARN。
  - 路由更新：记录 installed_gw，DHCP 续租/重连导致网关变化时自动 replace 默认路由。
  - NAT 幂等修复：本机 iptables 1.4.3.2 不支持 `-C`（每次状态机循环重复加 MASQ），改为"先删再加"+ remove 循环删净。
- **测试**：离线 18/18；真机重启13/14/15；动态学到 gw=192.168.1.1/dns=223.5.5.5,119.29.29.29/subnet=192.168.1.0/conflict=0；install→remove 循环 MASQ 1→0 无残留；重启后原厂 4 服务正常。
- **限制**：不同网段实测受限于只有一个测试 Wi-Fi（192.168.1.x）；去硬编码由源码审查（无硬编码残留）+ 动态学习成功证明。
- **未验证**：wifi-only 上网同时收短信、Auto 蜂窝回退（无 SIM，明确不声称实测）。
- **文档**：新增用户日常操作指南（research/23）。
- **Git commit**：本阶段提交见文末。

---

## 2026-12-03 · 阶段九：独立全量工程审查（只读）

- **目标**：以独立审查者身份对全部成果做证据驱动工程 Review，不修改主体源码/设备状态。
- **审查基线**：wr800-mcp `1dc2c3c`、micromcp `5a6d1fe`；真机部署二进制 MD5 与本地一致（MicroMCP b0093ec7、uplink 406b6c8a）。
- **方法**：4 个独立子代理（C 安全/网络 Shell/MQTT 文档/测试证据）+ lead 交叉核对关键证据；全程只读。
- **结果**：P0×3（C 栈溢出/负长度 memcpy，桌面可复现）、P1×13、P2×15、P3×12。
  - P0：confirm_token strncpy 无上界、mcp_jparse stack[64] 无边界、未闭合 arguments 负长度 memcpy（lead 逐行核对属实）。
  - P1 要点：恢复命令三方证据冲突（cmd= vs goformId=，待核对）、杀 wpa_mini pidfile 解析错误（真机进程存活）、udhcpc 未精确停止、wifi-only 无主动蜂窝隔离（静态，需 SIM）、ip_forward 全局复位、网关自读自写、冲突检测硬编码 /24、命令失败仍报成功、MQTT 鉴权/新鲜度/多设备。
  - 确认正确：原厂 MASQ 不误删、MQTT wire/Discovery、两段确认、脱敏、端口一致性、research/23 指南。
- **组件建议**：保留核心（MicroMCP/uplink/wpa_mini/bridge），可选接入（Python MCP/MQTT/HA），废弃归档（monolithic/micromcp.c）。
- **本阶段结论**：先修 P0 再谈扩展；本轮不实施修复、不部署 HA/MQTT、不插卡、不虚构通信验证。
- **恢复/回滚**：无变更（只读审查）。
- **Git/证据**：审查报告 `docs/devices/WR800/reviews/2026-12-03-full-engineering-review.md`；基线 commit wr800-mcp `1dc2c3c`、micromcp `5a6d1fe`。

---

## 2026-12-03 · 阶段十：集中修复与验收

- **目标**：按阶段九审查报告逐项修复，不扩大功能、不部署 HA/新服务。
- **已修复**：P0×3（ASan/UBSan 复现→修复→无崩溃）、P1×11（进程清理/forward 恢复/去自读自写/CIDR/假成功/MQTT 鉴权/新鲜度/多设备/global.sh 缩短）、P2×11、部分 P3。
- **已验证无需修复**：P1-1（RECOVERY 命令经原始证据确认正确，审查误判）、P2-2（能力状态属不同层级）、P2-11（默认部署带 token-file）。
- **延后**：P2-9 配置注入（低影响）、P1-8 DNS 重载、P3 若干低影响项、需 SIM 蜂窝场景。
- **测试**：155/155 + CIDR 6/6（归档 `docs/test-logs/2026-12-03-phase10-full-regression.txt`）；真机重启16/17、P0 不崩溃、token 隐藏、进程清理、NAT 幂等、工具一致性。
- **部署**：MCP MD5 673760f6、uplink MD5 05a0960a；回退备份 `*.bak-pre-fix`。
- **资源**：MCP RSS 92KB（修复前120）、uplink 104KB（修复前112）、CPU 0:00。
- **重要真 bug**：`micromcp/build.sh` 原误用废弃单文件 `micromcp.c`，已改为模块化三文件；废弃文件加 DEPRECATED 头标注。
- **Git/证据**：`research/24-阶段十修复与验收.md`；追踪矩阵按审查报告原编号。

---

## 2026-12-04 · 阶段十一：实体SIM与原厂热点稳定性修复及验收

- **目标**：先根因分析后修复，单变量，不虚构通信验证。
- **根因（真机）**：整机重启后 wlan0 未加入 br0，WiFi客户端(关联wlan0)拿不到br0的DHCP→几秒掉IP。非信道/CCMP/ax/inactivity、非hostapd僵尸、非rmc。
- **最小修复**：global.sh 加幂等"WiFi AP bridge fix"块（延迟15s，wlan0不在桥才addif，不改无线参数/不碰原厂进程）。
- **验收（真机）**：三次重启+冷启全通过（桥+进程各1无重复）；iPhone/Watch稳定+租约留存；DNS/网关/真实HTTP(TCP非ping)通过；三模式cellular/wifi/auto；WiFi上行+热点并发；auto断Wi-Fi回退蜂窝；联通卡自动选择LTE驻网；7h长稳(uptime 25699s)。
- **未验证（如实）**：短信实际收发、WiFi上网同时收短信（需真实短信+批量查询）；IMS无接口且NET_IMS_CAP=0；VoLTE本设备不可行(research/22)。
- **回滚**：删 global.sh 的 bridge fix 块；备份 global.sh.bak-pre-bridgefix / bak-pre-autoslot。
- **证据**：research/26-热点故障根因与修复.md、research/27-阶段十一验收记录.md、derived/stability/stage11-rootcause-site.md。

---

## 2026-12-04 · 阶段十二：MCP 2026-07-28 协议升级与黑盒修复

- **目标**：直接采用 2026-07-28 无状态协议（不保留旧兼容层），修复独立黑盒问题，补可观测性。
- **协议升级（实质）**：移除 initialize/ping/会话；新增 server/discover；每请求 _meta 带版本；resultType/ttlMs/cacheScope；-32020/21/22；tools/call structuredContent；HTTP 仅 POST。
- **黑盒修复**：wifi_status 畸形 JSON；mcp_appj 缺 null 结尾（间歇双引号根因）；fields string 解析；IMEI/IMSI/ICCID 脱敏（前6后2/前6）；mode_set 参数定义；扫描权限分离；23 工具真实 description/schema/outputSchema；过时状态清理；status/network 分工。
- **可观测性**：新增 wr800_health 聚合工具（系统/进程/热点/SIM/网络/电源，真实数据源，取不到标 unavailable）。
- **测试**：全量 239 项；官方 SDK 2.3.0 真机黑盒 43/43（连续3次稳定）；ASan/UBSan 无崩溃。
- **部署**：ARM MD5 ceb2cc63，真机一致；二进制 68252→96408B，RSS 92→264KB（仍在预算内）。
- **回滚**：micromcp.bak-pre-2026；新协议无旧兼容层，如需旧客户端由上层 Bridge 处理。
- **证据**：research/28-阶段十二协议升级与黑盒修复.md。

---

## 2026-12-04 · 阶段十四 A：Hermes 接入与最小化架构验证

- **目标**：验证 Hermes 作为 dot 长期运维助手；建立最简通用自动化基础。
- **已验证（真机/CLI）**：Hermes v0.23.1；建立独立 dotops profile（保留 default）；原生 MCP Client 接入 WR800（Connected 365ms、23 工具自动发现、Bearer 脱敏）；创建 dot-ops skill + auto_load（设备档案按需引用，最小共享）；原生能力源码研究（MCP/Profile/Skills/Memory/Cron/Gateway/kanban/codex-runtime）。
- **阻塞（如实）**：自然语言验收未完成——default custom key 401、ccswitch 代理 OpenCode Go 月额度 429（4天后重置）。MCP 层验证通过，LLM 推理层未验证；无有效 token 消耗。
- **架构结论**：Hermes 原生覆盖 MCP/Profile/Skills/Memory/分发/备份；HA 覆盖设备状态；Git+少量配置覆盖工程规则与档案；可取消自研同步/配置生成/manifest 系统；需少量脚本的仅 MQTT 桥接与异构 Agent 胶水。
- **约束遵守**：未改 WR800 主体/配置/状态，未建正式 dot 仓库，未部署 HA/MQTT，未回显凭据。
- **证据**：research/阶段十四A-Hermes接入与最小架构验证.md。

---

## 2026-12-04 · 阶段十五：自动化完善、主动式 Agent 与 HA 集成

- **目标**：从单设备智能运维升级为低维护、近全自动、支持主动交互的通用基础设施。
- **自动交接（实测）**：Hermes dotops 新建 no-agent cron `dot-auto-sync`（每5m，`git pull --ff-only`，零 LLM token，失败保留原配置）。实测模拟远端 push 071c049 → cron 自动拉取、dotops clone HEAD 更新；新会话读出同步后的最新 README 标记（184733）。普通资料更新按需读文件生效，无需 `/new`。
- **主动机制（实测）**：no-agent cron `wr800-watchdog`（每15m，只读调 wr800_health，进程异常/无出口/子网冲突才输出，local 投递不打扰 Telegram，token 从 profile .env 读）；`cron run` 验证 succeeded。`/suggestions`(consent-first)、`/loop`(session内)、webhook→agent 诊断：原生已支持，未擅自高频启用。
- **HA/MQTT 联调（实测，非模拟链路）**：docker mosquitto:2 + mock_server + bridge + publisher 隔离联调——bridge health `{"ok": true}`、抓到14条MQTT消息、**11个HA Discovery实体**、状态+availability主题齐全、Discovery结构完整。证明阶段十三"publisher 空转"是当时无 broker（1883未起），非代码缺陷。真机 HA 未部署（本地无 HA 实例，按约束）。
- **分工**：HA 管状态/历史/事件；Hermes 管自然语言/诊断；MicroMCP 管深度诊断；普通 HA 设备不在 dot 重复登记；同一异常单一入口。
- **新增长期维护**：2个 no-agent cron（dot-auto-sync/wr800-watchdog）+ 2个脚本（dot仓库 scripts/sync-dot.sh、Hermes profile wr800-watchdog.sh）+ HA-MQTT-集成.md。
- **未验证/阻塞**：真机 HA 实例与 long-lived token（未部署）；设备异常→webhook 事件源需 HA automation/脚本（bridge 无推送端点）；test_mqtt.py 2项假broker捕获失败（真broker联调正常，以真broker为准）。
- **约束遵守**：未碰 PVE/LXC/Telegram 配置/WR800真机/MicroMCP主体；无凭据入库；证据分级标注。

---

## 2026-12-05 · actual_uplink 语义修复（离线，未部署）

- **问题**：auto 双链路并存时 health 的 actual_uplink 因 ppp_connected 优先命中错报 cellular（切 auto 后实测：ppp_connected+sta+nat 全真，字段仍 cellular）。
- **根因（真机只读核查）**：LAN 客户端实际出口由内核路由决定——ip rule `from 10.26.246.229 lookup 11` + 主表 default via wlan0-vxd；`ip route get 8.8.8.8 from 192.168.100.1` → wlan0-vxd。ppp_status 不是出口依据。
- **修复**：actual_uplink 改为基于 ip route get(内核查表不发包) + NAT 字节计数，返回 cellular/wifi/mixed/unknown + 新增 uplink_basis 依据字段；不调 if/else 优先级、不重构 uplink-manager、不发包不探测不轮询。
- **测试**：5场景专项全对（mixed/wifi/cellular/mixed/unknown）、全量回归149项、ASan/UBSan CLEAN、单次耗时~130ms、无外网发包审计通过。
- **ARM二进制**：100848B，MD5 2b6718c6e5f18d9d57ae19614bd6ee7a，仅本地 out/，未部署。
- **回退**：本轮无真机变更；异常则不部署/用既有备份恢复。
- **待验证**：真机 TX/RX 计数无变化（部署后才能实测，本轮约束不部署）。
- **证据**：research/30-actual-uplink语义修复.md。

---

## 2026-12-05 · 动态地址与局域网接入改进（离线，未部署）

- **问题**：MicroMCP 绑死 br0，连上游 Wi-Fi 后局域网无稳定入口。
- **方案**：br0 入口不动；新增第二实例脚本（uplink/upstream-mcp-enable.sh / disable.sh），默认关闭、显式启用、绑 wlan0-vxd（SO_BINDTODEVICE 隔离蜂窝）、独立 token、只读、幂等、有界，不改防火墙/原厂。稳定名称靠上游 dnsmasq + 设备名（非 IP）；HA Discovery 已基于 device_id，IP 变化不重复。
- **离线测试**：enable 安全拒绝（蜂窝/无IP/无效IP/缺token）+幂等+启动参数、disable 幂等、4脚本语法、固定IP扫描、HA标识确认——全通过；修正 ha_wr800.yaml availability 注释。
- **真机验证方案已整理（未执行：设备不在线、本轮不部署）**：热点直连/同上游Wi-Fi/动态IP变化/断线重连/多设备区分/非可信与错误令牌拒绝/HA兼容。
- **回退**：无真机变更，disable 即可；未改路由器/设备/防火墙。
- **未验证**：上游 dnsmasq 能力、本固件 udhcpc -h/-x、第二实例真机部署（均需设备在线）。
- **证据**：research/31-动态地址与局域网接入.md；通用原则见 dot/AGENTS.md §8。

---

## 2026-12-05 · 架构收敛：HA First（离线，基于代码审计）

- **决策依据**：只读审计实际源码（非报告）——uplink-manager(root/iptables/NAT/5s状态机/auto回退)与原厂API/NV直读 HA 无法替代，必须保留设备本地；MicroMCP 只读状态类工具 HA 已有 REST/MQTT 同类出口；源码不支持"设备端必须有 MCP"。
- **决定**：MicroMCP 保留为深度诊断工程资产，不再是默认接入标准；只读状态出口逐步让位 HA；Python MCP(mcp_server.py) 与 DEPRECATED 单文件归档；bridge 保留写端点（两段确认短信 HA 无法单次完成）；uplink-manager/固件/逆向/Root/备份资产完整保留。
- **真机只读核查**：设备在线、健康（uptime~13h），br0:8082 MicroMCP + uplink-manager + 原厂服务全在；auto 模式 Wi-Fi STA 已连 192.168.1.170。本轮未改真机。
- **HA 侧待部署**：明天 PVE HAOS 后最小验证（Mosquitto + bridge/publisher 11实体 + Hermes homeassistant 插件 ha_get_state + device_id 唯一性 + automation→webhook）。
- **证据**：dot `docs/HA-First-架构调整.md`；离线资产（actual_uplink 修复/trusted-uplink 入口）仍未部署。
