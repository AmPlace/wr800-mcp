# actual_uplink 语义修复（离线，2026-12-05）

## 问题
`wr800_health.network.actual_uplink` 在 auto 双链路并存时错误报 `cellular`：旧逻辑 `if(ppp_status contains connected)→cellular` 优先命中，即使 Wi-Fi STA 已连、NAT 已起、探测全通。阶段十五末切 auto 模式时发现：真机 `ppp_connected + sta_connected=1 + nat_active=1`，字段仍报 cellular。

## 只读核查的真机选路机制（证据）
- `ip rule`: `32765: from 10.26.246.229 lookup 11`（蜂窝源走 table 11）
- 主表 default：`via 192.168.1.1 dev wlan0-vxd`（Wi-Fi）+ `via 10.26.246.229 dev wan1 scope link`（蜂窝）
- table 11 default: `via 10.26.246.229 dev wan1`
- `ip route get 8.8.8.8 from 192.168.100.1` → `via 192.168.1.1 dev wlan0-vxd`（LAN 客户端实际走 Wi-Fi）
- NAT POSTROUTING: wan1 MASQ 877包、wlan0-vxd MASQ 10包
- uplink-manager 源码：默认路由由 udhcpc 写，manager 只装 MASQ；注释明确不重复 ip route replace

结论：LAN 客户端出口由内核路由（ip route get）决定，不是 ppp_status。

## 修复（wr800_backend.c，仅离线）
- 新增只读 helper：`route_iface()` 用 `ip route get 203.0.113.1 from 192.168.100.1` 解析 LAN 源出接口（纯内核 FIB 查询，不发包）；`nat_rule_bytes()` 读 iptables MASQ 字节计数（读计数器，不发包）。
- `actual_uplink` 改为基于 LAN 出口 + 蜂窝/Wi-Fi NAT 是否真的承载流量：
  - LAN出口 wlan0-vxd + 蜂窝NAT在用 → `mixed`
  - LAN出口 wlan0-vxd + 蜂窝未承载 → `wifi`
  - LAN出口 wan1/clat4 + Wi-Fi NAT在用 → `mixed`；否则 `cellular`
  - 路由解析失败 → `unknown`
- 新增 `uplink_basis` 字段说明判断依据（如"LAN出口=wlan0-vxd且蜂窝NAT承载(62194字节)"）。
- ppp_status 保留但仅作背景，不再决定出口。
- outputSchema 更新：actual_uplink 枚举 cellular/wifi/mixed/unknown + uplink_basis；工具描述同步。

## 前后行为对照
| 场景 | 修复前 | 修复后 |
|---|---|---|
| 真机 auto（ppp_connected+sta+nat，LAN走WiFi，蜂窝也在用） | cellular（错） | mixed（依据蜂窝NAT字节>0） |
| 仅Wi-Fi | wifi | wifi |
| 仅蜂窝 | cellular | cellular |
| 蜂窝出口但Wi-Fi NAT在用 | cellular | mixed |
| 无路由 | cellular（若ppp在） | unknown |

## 测试（离线）
- 假 ip/iptables 命令注入 PATH + native + mock，5场景全对（mixed/wifi/cellular/mixed/unknown）。
- 全量回归 149 项通过（22+64+11+9+43）。
- ASan/UBSan：CLEAN。
- 无发包审计：health 新增仅 ip route get（内核FIB查表）+ iptables -L（读计数器），无 ping/curl/DNS/connect/轮询/后台线程。原有 dev_get 读原厂 API 是既有行为，非本轮新增。
- 单次调用耗时（本地）：平均 130ms（含进程启动），新增 helper 开销极小。
- ⚠️ 真机 TX/RX 计数对比未做（本轮不部署真机）——固件部署后需实测确认无额外外网流量。理论依据：ip route get/iptables -L 不发包。

## 二进制
- ARM stripped: 100848 B, **MD5 2b6718c6e5f18d9d57ae19614bd6ee7a**
- 仅本地 out/，未推送真机。

## 回退方案
- 真机当前运行旧二进制 MD5（阶段十三修复版），本轮未改真机。
- 若部署后发现 actual_uplink 异常：`/mnt/userdata/micromcp.bak-pre-2026`（阶段十二备份）或部署前的当前二进制备份恢复；重启由 global.sh 自启。
- 本轮无真机变更，回退=不部署即可。

## 证据分级
- 真机选路机制：真机只读实测（adb ip route/rule + ip route get + iptables）
- 修复逻辑/多场景/ASan/回归：离线实测（native+mock+假命令）
- 真机 TX/RX 无变化：待部署验证（本轮约束不部署）
