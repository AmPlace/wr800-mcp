# 阶段十一 · 热点故障根因分析现场证据（只读采集）

- 时间：2026-12-04 03:45 +08:00
- 现场：整机重启后 boot=68faa0df-73f4-404b-9956-8d77f662a4a3，uptime 约 4 分钟
- 约束：本轮只采集、不修改、不重启、不切卡

## 现场1 hostapd 进程
- PID 1008, State S(正常,非僵尸), PPid 662(zte_mifi), cmdline `/bin/hostapd -d /etc_rw/wifi/hostapd.conf ` (尾部有空格=原厂传参格式)
- wlan0 UP, wlan0-vxd DOWN, br0 UP + 192.168.100.1/24

## 现场2 服务与端口
- zte_mifi PID 662 (ppid 1)
- hostapd PID 1008 (ppid 662) ← 原厂链正常
- udhcpd PID 1447 (ppid **1**) ← 父进程是 init，非 zte_mifi
- dnsmasq PID 2467 (ppid **1**) ← 同上
- 监听: udp 0.0.0.0:67(DHCP), udp/tcp :53(DNS), tcp :::80(Web) 全部在听

## 现场3 配置（原厂默认，未被我的兼容改动污染）
- channel=0(自动), ieee80211ac=1, ieee80211ax=1, ieee80211n=1, hw_mode=g
- ap_max_inactivity=10, wpa=2, wpa_pairwise=TKIP, rsn_pairwise=CCMP
- (重启后 zte_mifi 把 conf 重写回原厂值，证明手改 conf 不持久)

## 现场4 自研服务状态
- uplink-manager PID 931 运行中
- 自动切卡块已执行: .slot_boot=当前boot_id, auto-slot.log 显示切到联通卡(CIMI 46001)
- **rmc 已死**(被自动切卡块 kill -9)

## 关键疑点（待对照验证）
1. udhcpd/dnsmasq ppid=1（脱离原厂链）——是原厂脚本 `&` 起后被 init 收养，还是手动残留？需对照冷启动 vs 手动恢复
2. rmc 被自研切卡块杀死——是否影响 AP/DHCP 生命周期？
3. iPhone "连上几秒掉"是否与 hostapd 无关，而是 DHCP 租约/关联被某进程干扰？

## 待做的对照实验（用户要求第6/7步）
- 单变量1：仅确认 hostapd 正常与否对 iPhone 连接的影响
- 单变量2：仅 udhcpd/DHCP 对"拿IP后掉线"的影响
- 单变量3：逐项验证 channel / CCMP / 802.11ax / inactivity，不同时改多个
- 单变量4：启用/停用自研服务(global.sh 追加块)对热点的回归影响

## 证据等级
- 以上均为真机只读实测（ps/proc/netstat/conf）
- 结论: 待对照实验，不预设根因
