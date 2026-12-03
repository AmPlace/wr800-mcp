# WR800 全量独立工程审查报告

- 日期：2026-12-03
- 审查者角色：独立资深嵌入式 Linux / 网络 / 安全 / 架构审查者（非项目开发者）
- 性质：**只读审查**，未修改任何主体源码、部署配置或设备状态；未部署 HA/MQTT，未插卡，未做破坏性验证
- 审查基线：
  - `wr800-mcp` HEAD `1dc2c3c`（工作区干净）
  - `micromcp` HEAD `5a6d1fe`（工作区干净）
  - 真机部署：MicroMCP MD5 `b0093ec729dd…`、uplink-manager MD5 `406b6c8afaff…`，与本地编译产物一致
  - 真机运行：boot `a9aa84a5…`、uptime 958s、debug USB 0581、path_sh=/mnt/userdata/sbin、forward=0、NAT=0、无默认路由、原厂 4 服务在跑
- 方法：4 个独立子代理分维度审查（C 安全 / 网络 Shell / MQTT 文档 / 测试证据）+ lead 交叉核对关键证据
- 证据等级：真机实测 / 离线回归 / 静态分析 / 理论可行 / 待验证 / 已否定

---

## 0. 结论摘要

项目整体架构清晰、职责分层合理（设备侧唯一网络控制层 + 中间节点传输层 + HA 展示层），原厂功能保持完好，脱敏与"模拟≠真机"标注总体诚实。**但当前代码存在 3 个确定的 C 内存安全 P0（可被远程/本地输入触发崩溃），以及多个 P1 功能与恢复正确性问题**。建议按本报告分级修复后再扩展能力。本轮不实施修复。

| 级别 | 数量 | 摘要 |
|---|---|---|
| P0 | 3 | C 栈溢出/负长度 memcpy（桌面可复现，无需 SIM） |
| P1 | 13 | 恢复命令证据冲突、进程杀错、路由/DNS/隔离/状态假成功、MQTT 鉴权与多设备 |
| P2 | 15 | 能力标注、文档过时、测试口径、健壮性 |
| P3 | 12 | 低风险编码/文档细节 |

---

## 1. P0 — 严重（可触发崩溃/内存破坏）

### P0-1 `t_send` confirm_token 无上界 strncpy 栈溢出
- **位置**：`micromcp/wr800_backend.c:375`（`char tok[512]` 读入，`:377` `strncpy(b64, tok, dot-tok)`，`b64[256]`）
- **触发**：`--allow-write` 下调用 `wr800_sms_send`，`confirm_token` 传入 300 字符无边界前缀 + `.` + 内容，`dot-tok≈300 > 256`
- **证据**：`b64[256]`，拷贝长度直接取指针差无 clamp；lead 已核对源码属实
- **影响**：覆盖同帧 `hex[65]/calc[65]/mac[32]` 及后续栈；进程崩溃/潜在可控流；MCP 远程可达（带 allow-write）
- **修复**：`size_t d=dot-tok; if(d>=sizeof(b64)) return error; memcpy(b64,tok,d); b64[d]=0;` 并校验 hex 段 ≤64
- **SIM**：不需要（桌面 mock 可复现）

### P0-2 `mcp_jparse` 解析栈 `stack[64]` 无深度检查
- **位置**：`micromcp/mcp_core.c:53,61`（`int stack[64],sp=0; stack[sp++]=n++;`，无 `sp<64` 判定；出栈仅 `sp>0`）
- **触发**：提交 >64 层嵌套 JSON；token 数约 130 < 512 不触发 token 上限，但 `sp` 越界写 `stack[64]`
- **证据**：lead 核对 `mcp_core.c:50-72` 属实
- **影响**：可控栈写（值为 token 索引），崩溃/潜在代码执行；HTTP 与 stdio 均可达，**无需鉴权即可到达解析**
- **修复**：push 前 `if(sp>=64) return -1;`，或容量提升到 `MCP_MAX_TOKENS` 并移入 bss
- **SIM**：不需要

### P0-3 `tools/call` 未闭合 arguments 触发负长度 memcpy
- **位置**：`micromcp/mcp_core.c:199`（`int st=t[k].start,en=t[k].end; if(en-st<(int)MCP_BUF){memcpy(args,req+st,en-st);...}`）；未闭合对象 `end=-1`（`:59`）使 `en-st` 为负，隐式转 `size_t` 成极大值
- **同类**：`wr800_backend.c:204` `put_val` 的 `kn=t[k].end-t[k].start` 无 `kn>=0` 判定
- **触发**：`{"...","method":"tools/call","params":{"name":"wr800_status","arguments":{"x":1}}`（arguments 少一个 `}`）
- **证据**：lead 核对 `mcp_core.c:55-62,195-203` 属实
- **影响**：确定崩溃（远程 DoS），无需鉴权即可进入解析
- **修复**：`if(en<st || en-st>=MCP_BUF)` 视为错误；用 `size_t` 且先校验非负
- **SIM**：不需要

---

## 2. P1 — 高（功能错误/恢复失效/流量与稳定性风险）

### P1-1 恢复文档命令存在三方证据冲突（恢复可能失效）
- **位置**：`docs/devices/WR800/RECOVERY.md:49` 写 `cmd=SysCtlUtil&action=System_MODE&debug_enable=0`；`research/14-运行权限风险评估.md:33/65/79/190` 写 `goformId=SysCtlUtil&...`；项目历史基线记录显示**真机成功切 debug 用的是 `cmd=SysCtlUtil`**
- **触发**：按文档回滚 debug 模式关 ADB
- **证据**：三处文档参数名互相矛盾，lead 已核对；本审查**未在真机执行该命令**（会关闭 ADB，属设备状态修改）
- **影响**：恢复文档不可靠，关键时刻可能救不回 user 模式
- **修复**：查历史真机操作日志确定哪个参数名成功，统一全部文档；补一条可归档的实测
- **SIM**：不需要，但需真机只读核对历史或一次性受控验证

### P1-2 `restore_cellular` 杀 wpa_mini 用错 pidfile 字段（真机已验证进程存活）
- **位置**：`uplink/uplink-manager.c:267` `kill $(cat /tmp/wpa_mini.pid)`；pidfile 真机内容 `2128 9607`（PID+启动 jiffies，第二字段非 PID），实际主进程 2125
- **证据**：真机 cellular-only 下 wpa_mini(2125)、udhcpc(2145) 仍存活；子代理实测
- **影响**：切回 cellular 未真正停 Wi-Fi 引擎/DHCP，租约续期可复活路由；换 SSID 时旧进程可能争用 wlan0-vxd
- **修复**：只取第一字段 + 校验 `/proc/<pid>/cmdline`，按 `/tmp/wpa_mini_udhcpc.pid` 精确停 DHCP
- **SIM**：不需要（真机已验证）

### P1-3 udhcpc 未按接口精确停止
- **位置**：`uplink-manager.c:267-268`（只处理 wpa_mini.pid，不处理 udhcpc pid）
- **影响**：同 P1-2，租约可重新加 IP/默认路由；`relay.state`（真机 `old_forward=0 nat=1 fwd=1`）在 wpa_mini 退出时改写 ip_forward
- **修复**：按接口精确 kill wlan0-vxd 的 udhcpc（不 killall，正确方向已有）
- **SIM**：需 AP/插卡验证最终路由竞争

### P1-4 wifi-only 未真正隔离蜂窝数据出口（静态推断）
- **位置**：全代码无禁用 PDP/蜂窝路由动作；`wifi_connect` 总带 `-N`，manager 再 `ip route replace default`（无 metric/fwmark）
- **触发**：两条默认路由并存时内核按 metric 选路可能仍走蜂窝；或被 `replace` 覆盖后 RESTORE 不恢复原蜂窝路由形成黑洞
- **证据**：静态分析（当前无 SIM，无法实测）
- **影响**：STATUS 显示 nat_active=1 但流量可能走蜂窝；回退后无出口
- **修复**：以 metric/策略路由隔离；保存并恢复原默认路由
- **SIM**：**必须插卡验证**（`ip route`/`ip rule`/PDP/traceroute -i）

### P1-5 ip_forward 全局无条件置 0
- **位置**：`uplink-manager.c:233`（置 1）、`:259`（置 0）；原厂多处脚本共享该全局开关，wpa_mini relay 也存 old_forward 恢复
- **触发**：wifi-only→cellular 且有 SIM/PDP 激活时置 0 破坏蜂窝共享
- **修复**：进入时保存原值、退出时恢复，而非硬写 0
- **SIM**：需验证影响窗口

### P1-6 网关自读自写循环
- **位置**：`read_upstream_route:157-167` 从 `ip route show dev wlan0-vxd` 读 `default via`，而 manager 自己用 `ip route replace`（:240/:370）写同接口；udhcpc 也加默认路由，两条路由先后无优先级保证
- **影响**：续租/重连后可能读回自己写的旧网关并永久延续
- **修复**：从权威源（DHCP 租约文件/wpa_mini 状态）读网关，或写路由时打 metric 标记并跳过自身
- **SIM**：需可用 AP 动态确认收敛

### P1-7 网段冲突检测硬编码 /24 且只告警不阻断
- **位置**：`detect_conflict:188-194` 只比 IPv4 前三段、忽略已解析的 `sta_prefix`，br0 硬编码 /24；`:374` 仅 WARN，`:366` 照常装 NAT
- **漏判**：`192.168.101.5/23`（含 br0 192.168.100.x）、`192.168.20.5/16`
- **修复**：用 `ip & mask` + 掩码比较（参考 wpa_mini `ifaces_same_subnet`），读 br0 真实 netmask，检出后阻断或升级处理
- **SIM**：可用 AP 复现

### P1-8 网关消失不清旧路由 / DNS 变化不生效
- **位置**：`:215` 清空 ST.gw，但 `:367` `ST.gw[0] && strcmp(...)` 因 gw 空短路，旧默认路由残留；`ST.dns` 仅日志/STATUS，不写 resolv.conf、不 reload dnsmasq
- **影响**：wifi-only 永久路由黑洞；上游 DNS 变化被忽略
- **修复**：gw 由非空变空时显式 `ip route del default dev wlan0-vxd`；DNS 作为真实配置输出

### P1-9 网络命令失败仍报成功
- **位置**：`install_wifi_uplink:233/236/241` 忽略 `system()` 返回码，随后无条件 `nat_active=1`；`wifi_connect:294-296` 同样无条件 `return 0`
- **触发**：iptables 缺失/权限不足、proc 只读、路由被拒
- **影响**：STATUS 假成功，运营者误判上网就绪
- **修复**：分项记录 forward_ok/nat_ok/route_ok，全成功才置 nat_active

### P1-10 MQTT broker 鉴权不支持
- **位置**：`wr800/mqtt_publisher.py:80-89`（CONNECT flags 无 user/pass 位）、`:125-140`、CLI `:204-212`
- **触发**：HA 常见带用户名/密码的 mosquitto → CONNACK 非 0 → 永久退出
- **修复**：CONNECT 加 user/pass 字段、Paho `username_pw_set`、CLI/环境变量增加凭据
- **SIM**：不需要

### P1-11 MQTT availability 不反映数据新鲜度
- **位置**：`mqtt_publisher.py:244`（bridge 不可达时 skip，不发 offline）、`:228`（online 仅连接时发一次）
- **影响**：bridge 挂掉但 MQTT 连接正常时，HA 仍显示 online + 陈旧数据，与 `ha_wr800.yaml.example:16` 声称的"状态过期自动 unavailable"矛盾
- **修复**：连续 N 轮 fetch 失败显式发 offline 或独立 data-freshness 主题

### P1-12 MQTT 多设备标识全硬编码
- **位置**：`mqtt_publisher.py:47,69,184,197,206,219`（device id/client id/uniq_id/config topic/topic/will topic 均字面量）
- **影响**：第二台 WR800 接入同 broker 会覆盖实体、合并设备、互相标离线
- **修复**：device_id 参数化注入所有标识（本轮仅建议，不实施）
- **SIM**：需第二台设备验证（修复本身纯软件）

### P1-13 global.sh 开机首次 source 可阻塞原厂网络事件
- **位置**：`global.sh:100-105` 等 goahead 最多 30s；`path_sh` 指向 userdata 后 20+ 原厂网络脚本 source 此 global.sh
- **影响**：开机首次网络事件可阻塞 30s，uplink 自启动被推迟；"不阻塞原厂网络事件"仅在 micromcp 已运行时成立
- **修复**：MicroMCP 启动改为不等待或缩短等待，避免在网络事件 source 路径做长等待

---

## 3. P2 — 中（一致性/健壮性/证据）

| # | 问题 | 位置 | 要点 |
|---|---|---|---|
| P2-1 | 能力标注数不符 | `wr800_backend.c:223-236` vs `:468-489` | `wr800_capabilities` 报 14，实际注册 21，漏 7 网络工具 |
| P2-2 | uplink 能力状态冲突 | `wr800_backend.c:483-489`（unverified）vs `uplink-manager.c:311`（verified）/`:317`（mixed） | 需统一 |
| P2-3 | HTTP body 定位不兼容 LFLF | `mcp_core.c:297` 只找 `\r\n\r\n`，读取侧 `:287` 兼容 `\n\n` | LFLF 请求体被当空 |
| P2-4 | 网关注入面（理论） | `uplink-manager.c:220/240/370`，gw 来自路由表未 `inet_pton` 校验即拼 shell | 恶意 DHCP/路由理论注入；真机网关合法 |
| P2-5 | socket FD 泄漏 | `mcp_core.c:275` bind/listen 失败未 close | 一次性 |
| P2-6 | HTTP write 短写 | `mcp_core.c:313` 未循环写 | 响应可能截断 |
| P2-7 | Content-Length 边界读 | `mcp_core.c:291` `p[-1]/p[-2]` 未判 `p>=req+2` | 1-2 字节越界读 |
| P2-8 | HMAC secret 短读 | `wr800_backend.c:199` `/dev/urandom` read 未校验 ==32 | secret 可全 0（需 allow-write 配合），逻辑静态可证 |
| P2-9 | 重复 SSID / JSON 转义 / 换行注入 | `uplink-manager.c:426-444,434` | 配置注入，限本机控制面 |
| P2-10 | token 明文泄露 | `global.sh:78` 0755 + 进程 cmdline `--token`（真机 ps 可见） | 任何本地用户可读 token |
| P2-11 | 传输层无鉴权默认 | `mcp_core.c:235` 空 token 返回 1；`main.c` 默认无 token | 默认部署无鉴权（设计，需文档强提示） |
| P2-12 | 初次 MQTT 连接失败直接退出 | `mqtt_publisher.py:231-235` | 需外部 supervisor，仓库无托管 |
| P2-13 | tiny client 不发 PING | `mqtt_publisher.py:112-113` 定义未调用 | 长不可达时 keepalive 隐患 |
| P2-14 | 测试数文档不一致 | CHANGELOG:82/104、RECOVERY:71=141；TESTS:17=144 | 口径矛盾 |
| P2-15 | TESTS.md uplink MD5 标注过时 | `TESTS.md:22` 写 `17c1e4c4`，真机/本地为 `406b6c8a` | 虚假证据标注 |

另：`DESIGN.md:8/20/23/37`（Unix DGRAM、竖线分隔、TCP/ICMP）、`micromcp/README` 等 14 工具数、CHANGELOG commit 未关联、RECOVERY `nv set path_sh=/sbin` 回滚无实测证据，均属 P2 文档正确性，详见第 6 节。

---

## 4. P3 — 低（细节/合规说明）

- P3-1 `b64enc` 剩余 1 字节编码错误（`wr800_backend.c:29`，得 `XXA=` 而非 `XX==`，两端同实现故可用）
- P3-2 `mcp_jstr` 的 `\uXXXX` 解码为 `?`（短信正文走独立 utf16hex 不受影响）
- P3-3 JSON-RPC id 仅整数、无批量请求（`mcp_core.c:161`）
- P3-4 `mcp_appj`/`json_str` 边界产生未闭合字符串（不越界）
- P3-5 `t_probe` 标只读但发起 TCP connect（有副作用但轻量）
- P3-6 `t_fields` schema 声明 array 但按字符串解析
- P3-7 `put_fields` 空循环占位、无白名单（原样透传）
- P3-8 `PROFILE_ADD` 回显 ssid 未 JSON 转义（`uplink-manager.c:434`）
- P3-9 `uplink-ctl.c:14/22` 与 `conntest.c:14` 参数拼接 off-by-one（conntest 的 SRCIP 需 5 参数）
- P3-10 小工具 FD/头文件问题（`wpactrl.c` connect/send 失败未 close；timeval 依赖隐式包含）
- P3-11 `mtdread.c:14` 栈上 `char buf[65536]`（占设备 128KB 栈一半，需真机验证深度）
- P3-12 源码注释残留 Unix DGRAM / `SOCK_PATH` 死代码
- 测试层：`test_micromcp.py:85` 标签陈旧（"tools/list 14"但断言 21）、`test_mcp.py:96` 下界 `>=14` 过松、套件不校验 PASS 总数（结构性假成功风险）、半开连接测试时序脆弱、测试二进制未与源码 MD5 绑定

---

## 5. 组件处置建议

| 组件 | 建议 | 理由 |
|---|---|---|
| MicroMCP（C，`mcp_core`+`wr800_backend`+`main`） | **保留 + 优先修 P0** | 设备侧诊断/独立访问核心；协议层与设备层分离清晰；修 3 个 P0 后可长期用 |
| uplink-manager + uplink-ctl | **保留 + 修 P1** | 设备侧唯一网络控制层，符合职责分层；恢复/隔离/状态类 P1 需修 |
| wpa_mini（外部预置二进制） | **保留** | one-shot STA 引擎，复用而非重造；WebUI 未启用符合约束 |
| global.sh（userdata 自启动块） | **保留 + 修 P1-13/P2-10** | path_sh 方案已多次重启验证；需缩短等待、token 移出命令行 |
| Python Bridge + WR800Client | **保留（统一底层接口）** | MQTT/MCP/HA 共用的数据源与两段确认，勿重复实现 |
| Python MCP Server（14 工具） | **可选保留（备用/调试）** | 与 C 版工具重复但运行时不同，按 AGENTS.md 保留为备用，勿删 |
| MQTT publisher + HA yaml | **可选接入层** | 链路正确；本轮不部署 HA；修 P1-10/11/12 后再规模化 |
| `micromcp_monolithic.c` / `micromcp.c` | **废弃归档** | 历史单文件版，与模块化版重复且含已修缺陷；标注 deprecated，不参与构建 |
| 备份 `backup/` | **保留（本地）** | 敏感数据不入库，仅存 SHA256 索引，符合规范 |

---

## 6. 当前真实能力矩阵

| 能力 | 等级 | 说明 |
|---|---|---|
| 设备识别/状态只读 | 真机实测 | proc_get 字段、版本、SIM 脱敏可读 |
| root 获取 | 真机实测 | debug→0581→ADB uid=0 |
| MicroMCP 开机自启 + LAN 直连 | 真机实测 | 多次重启、网卡隔离、Bearer 鉴权 |
| 持久化自启动（path_sh） | 真机实测 | 4+ 次重启验证 |
| Wi-Fi STA / AP+STA / WISP NAT | 真机实测 | DHCP、NAT、公网/DNS 通 |
| uplink 三模式 + 自动连接 + NAT 幂等 | 真机实测 | install→remove 循环 MASQ 1→0 |
| 动态网关/DNS 获取 | 真机实测(单一网段) | 学到 192.168.1.x；非 /24 与多网段未测 |
| DHCP 续租/网关变化更新 | 静态分析 | 代码路径存在，动态收敛未实测 |
| MQTT Discovery/LWT/retain | 真实 broker 验证 | 11 实体、online/offline；HA 本体未部署 |
| 蜂窝自动回退 | 待验证 | 无 SIM |
| Wi-Fi 上网同时收短信 | 待验证 | 无 SIM |
| IMS/SMS-over-IP/VoLTE | 静态发现/理论 | 无 IMS 查询接口、内核无呼叫控制面 |
| VoLTE 双向通话 | 已否定（本设备） | 无音频硬件、驱动未启用、无控制面 |
| 外置 SIM 识别 | 待硬件排查 | 卡座状态未确认 |

---

## 7. 文档与源码不一致清单

| # | 文档 | 文档说法 | 代码/实际 |
|---|---|---|---|
| 1 | `uplink/DESIGN.md:8,23` | Unix DGRAM /tmp/uplink.sock | TCP 127.0.0.1:18629 |
| 2 | `uplink/DESIGN.md:20` | `ssid\|psk\|autoconnect` | TAB 分隔 |
| 3 | `uplink/DESIGN.md:37` | TCP/ICMP 探测 | 设备侧仅 ICMP |
| 4 | `micromcp/README.md:3,21` 等 | 14 工具 | 21（14+7） |
| 5 | `CHANGELOG.md:82,104`/`RECOVERY.md:71` | 141/141 | `TESTS.md:17`=144/144 |
| 6 | `TESTS.md:22` | uplink MD5 17c1e4c4 | 真机/本地 406b6c8a |
| 7 | `RECOVERY.md:49` vs `research/14` | cmd= vs goformId= 冲突 | 三方矛盾，待核对 |
| 8 | `research/20:59` | RESTORE 清 profiles | 代码 RESTORE 不清 profiles（真机残留已验证） |
| 9 | `CHANGELOG.md:86,106,122` | commit"见文末追加" | 文末无 commit 列表 |
| 10 | `ha_wr800.yaml.example:16` | 状态过期自动 unavailable | bridge 不可达不发 offline |

一致项：端口（8082/8081/8080/18629/51401 未启用）、Python MCP 14 工具、MQTT wire 格式与 Discovery 结构、两段确认实现、脱敏实践、research/23 操作指南命令——均核对无误。

---

## 8. 建议修复方案与验收条件（本轮不实施）

1. **先修 3 个 P0**（P0-1/2/3）：加长度/clamp/负值校验；验收 = mock 构造恶意输入不再崩溃 + 全量回归 144/144 + 真机重新交叉编译部署。
2. **修恢复正确性问题**（P1-1/2/3）：核对并统一 debug 命令文档、修 pidfile 解析、按接口精确停 udhcpc；验收 = 真机 RESTORE 后 wpa_mini/udhcpc 均退出、无残留路由、恢复命令可归档实测。
3. **修网络正确性与状态**（P1-4~9）：metric/策略路由隔离、保存恢复 ip_forward、冲突掩码算法+阻断、网关消失清路由、DNS 真实生效、命令失败不报成功；验收 = 不同网段 AP + 插卡场景的路由/流量路径实测。
4. **修 MQTT**（P1-10/11/12）：broker 鉴权、数据新鲜度 offline、device_id 参数化；验收 = 带鉴权 broker 接入、bridge 停止后实体转 unavailable、双设备无冲突。
5. **文档与测试对齐**（P2）：统一 144 口径、修 MD5 标注、DESIGN.md 三处、工具数、commit 关联、补一次可归档 144/144 输出；验收 = 文档与源码零矛盾清单清零。
6. **需 SIM 才能验收**：蜂窝回退、Wi-Fi+短信共存、ip_forward 蜂窝边界、双默认路由选路——插卡后按 `research/21` 三网矩阵执行。

---

## 9. 证据与合规

- 本审查全程只读，未执行 MODE_SET/PROFILE_*/RESTORE 等写操作，未拆机/刷机/改基带/擦分区/破坏原厂服务
- 未插卡，未产生任何蜂窝通信/IMS/VoLTE/短信实测结论
- 3 个 P0 由 lead 逐行核对源码确认；其余问题来自 4 个独立子代理 + 真机只读佐证
- 对 P1-1（debug 命令）存在三方证据冲突，本审查不武断判定，列为"待核对"并给出核对方法
- 报告归档于本目录，关联基线 commit：wr800-mcp `1dc2c3c`、micromcp `5a6d1fe`
