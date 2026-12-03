# WR800 Uplink Manager 设计

## 架构
```
global.sh (幂等启动)  →  uplink-manager (常驻守护/状态机)
                              │ 调用 wpa_mini (STA引擎)
                              │ 管理 NAT/路由/DNS (仅自身规则)
                              │ TCP loopback 127.0.0.1:18629 (控制接口)
                              ▼
                        uplink-ctl / MicroMCP backend
```

## 模式
- cellular-only（默认）：不碰 Wi-Fi，保持原厂蜂窝行为
- wifi-only：优先 Wi-Fi，断网不回退蜂窝数据（但保留 modem 注册/短信）
- auto：Wi-Fi 优先，探测失败 N 次回退蜂窝，Wi-Fi 恢复后切回

## 配置（/mnt/userdata/uplink/，600 权限）
- mode：当前模式
- profiles.conf：保存的 Wi-Fi 网络（ssid<TAB>psk<TAB>autoconnect）
- state：运行时状态（不持久化凭据到日志）

## 控制协议（TCP loopback 127.0.0.1:18629，TAB 分隔参数）
命令 → 响应（JSON）：
- STATUS → uplink_status
- CAPS → uplink_capabilities
- SCAN → wifi_scan
- WIFI_STATUS → wifi_status
- PROFILES → wifi_profiles（凭据脱敏）
- MODE_GET → uplink_mode_get
- MODE_SET <mode> → uplink_mode_set（需授权）
- PROFILE_ADD <ssid> <psk> → 保存网络（需授权）
- PROFILE_DEL <ssid> → 删除（需授权）
- RESTORE → 恢复原厂蜂窝模式（需授权）

## 探测
设备侧从 wlan0-vxd 出口仅做 ICMP ping（网关+公网 IP），连续 3 次失败标记不可用；外部 TCP connect 探针另由中间节点 net_probe.py 提供。避免频繁切换：成功/失败均有冷却期。

## NAT/路由隔离
仅添加带标记的规则（注释或特定链），清理时只删自身规则，不动原厂。
