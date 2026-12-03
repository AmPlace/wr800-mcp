# WR800 Wi-Fi STA / WISP / 蜂窝回退 — 驱动能力与临时验证

- 时间：2026-12-03 17:48-18:10
- 凭据：测试用家庭 Wi-Fi（SSID/密码不写入本文档、不入库，仅设备临时配置使用后清除）
- 状态：静态分析 + 真机临时验证（可逆，已恢复干净基线）

## 1. 参考项目分析（alice-nl80211-webui-zxic）

| 项 | 结论 |
|---|---|
| 交付物 | `wpa_mini`（293KB 动态版）/ `wpa_mini.run`（自解压） |
| 引擎 | 精简 wpa_supplicant 2.4，纯 WPA2-PSK / RSN / CCMP / PBKDF2-SHA1，nl80211 STA |
| 接口 | 默认 `wlan0-vxd`（虚拟无线接口） |
| 关键选项 | `-i` 接口、`-s` SSID、`-p` 密码、`-M` 加默认路由、`-N` NAT共享(隐含-M)、`-F` 保前台、`-n` 只写配置 |
| WebUI | 默认 0.0.0.0:51401 —— **本机未启用**（用户禁止无鉴权 WebUI），全程用 one-shot 模式 |
| 依赖 | 本机 libnl-3/libnl-genl-3/uClibc/libgcc_s 齐全 → 动态版直接可跑（已验证 `-h`/`-n` 正常） |

## 2. 本机硬件能力（真机）

| 项 | 结果 |
|---|---|
| wlan0-vxd | 存在，DOWN，MAC 00:90:4c:a6:58:81 |
| wlan0 | hostapd AP（daxigua_mifi），nl80211 驱动 |
| 系统工具 | 有 wpa_supplicant v2.10 / hostapd；无 iw/iwconfig/iwlist/wpa_cli |
| 系统 wpa_supplicant ctrl | 能初始化但 ctrl socket 不响应（wpactrl 超时）——改用 wpa_mini 自带引擎 |
| **AP+STA 并发** | ✅ 成立：wlan0(AP) 与 wlan0-vxd(STA) 同时 UP |

## 3. STA 连接验证（真机，one-shot 无 WebUI）

| 步骤 | 结果 |
|---|---|
| `wpa_mini -i wlan0-vxd -s <SSID> -p <PSK> -n` | 配置生成，PSK 正确 |
| one-shot 连接（纯连接，无 -M/-N） | wlan0-vxd 获 DHCP `192.168.1.170/24` |
| ping 上游网关 192.168.1.1 | 通（17-40ms） |
| 原厂 LAN/MCP | 不受影响（MCP 200） |
| DNS | 原厂 resolv.conf 未被改 |

## 4. WISP / NAT 共享验证（真机，-N）

| 项 | 结果 |
|---|---|
| ip_forward | 0 → **1** |
| NAT POSTROUTING | 新增 `MASQUERADE 192.168.100.0/24 → 0.0.0.0/0` |
| 默认路由 | `default via 192.168.1.1 dev wlan0-vxd` |
| br0 源经 NAT 上网 | conntest 223.5.5.5:53 → CONNECT_OK；ping -I 192.168.100.1 223.5.5.5 通（60-82ms） |
| DNS | www.baidu.com 解析成功 |
| MCP | 仍 200 |

**结论**：无 SIM 数据连接时，WR800 可通过 Wi-Fi 独立联网，并把网络共享给 br0（Wi-Fi 热点客户端 + USB 网卡客户端）。这验证了"低月租卡收短信 + 家庭 Wi-Fi 上网"场景的可行性。

## 5. 原厂网络服务的覆盖行为（真机，关键）

| 场景 | 观察 |
|---|---|
| 重启后 | STA 配置全部丢失：ip_forward=0、NAT 空、无默认路由、wlan0-vxd 无 IP |
| 结论 | **原厂网络管理服务启动时重置路由/NAT**——one-shot 连接是纯临时的；持久 WISP 必须在原厂服务之后由自启动脚本重新配置 |
| Wi-Fi 断开后 | 默认路由被清（good），但 ip_forward=1 与 MASQ 规则残留（bad）——自动回退需补清理逻辑 |

## 6. 自动回退分析（静态 + 真机边界）

- 当前无可用 SIM（wan1-8 DOWN），无法实测"Wi-Fi 断 → 蜂窝接管"
- 但已验证：重启能清零所有 Wi-Fi 状态 → 恢复原厂蜂窝出口路径
- wpa_mini 断网清理不彻底（forward/MASQ 残留）→ 实现 Auto 模式时需补：断网时 `ip_forward=0` + 清 MASQ + 恢复原厂默认路由

## 7. 三模式设计（待实现，未实施）

| 模式 | 行为 | 状态 |
|---|---|---|
| Wi-Fi Only | STA 连接 + -N 共享，禁用蜂窝数据 | 能力已验证，持久化未做 |
| Cellular Only | 原厂默认（当前） | 现状 |
| Auto | Wi-Fi 优先，断开回退蜂窝 | 需补断网清理 + 健康检查 |

## 8. 接入 MicroMCP（待做）

计划新增只读工具：wifi_sta_status、wifi_scan（缓存结果）、wifi_mode_get；写工具（连接/切换）需 --allow-write + 二次确认。

## 9. 清理与基线（真机）

- 测试后清除设备 /tmp 下 wpa_mini.conf/log/wpa_ctrl_*/wpa_scan.conf
- global.sh 不含 Wi-Fi 凭据（grep 0 匹配）
- 重启恢复干净基线：forward=0、MASQ=0、无默认路由、MicroMCP 1 个、原厂服务 4 个
- root ADB 保留（用户要求，供后续路由研究）

## 10. 证据分级

| 类别 | 内容 |
|---|---|
| 静态分析 | 参考项目选项/引擎、原厂服务覆盖机制、三模式设计 |
| 真机验证 | 硬件能力、AP+STA并发、STA DHCP、WISP NAT、br0上网、重启清零、断网残留、基线恢复 |
| 未实施 | 持久 WISP、三模式、自动回退、MicroMCP 工具（本阶段只做能力验证） |
