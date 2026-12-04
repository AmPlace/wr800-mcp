# WR800 恢复与回滚

> 原则：备份先行、可逆优先、不故意破坏验证救砖。所有命令需 ADB root（debug 模式）。

## 1. 备份索引（Mac 本地，严禁入库）

位置：`/Volumes/1/code/MZ32A/backup/`（工作区，不在任何 git 仓库内）

| 文件 | 内容 | SHA256（前 12） |
|---|---|---|
| `device-mtd/mtd0.bin` | zloader | `50fb7b18a4fd` |
| `device-mtd/mtd1.bin` | nvrofs（含 NV/IMEI，**敏感**） | `ac8abeddff90` |
| `device-mtd/mtd2.bin` | uboot | `661131d41591` |
| `device-mtd/mtd3.bin` | uboot-mirr | `661131d41591` |
| `device-mtd/mtd4.bin` | imagefs | `655e61c27567` |
| `device-mtd/mtd5.bin` | rootfs | `58fe0a97b3e7` |
| `device-mtd/mtd6.bin` | resource | `e9e922f0cf97` |
| `device-mtd/mtd7.bin` | userdata（短信/配置/eSIM，**敏感**） | `63386fcfa6a4` |
| `device-mtd/full16M.bin` | 完整 16MiB 合并 | `c0eb39f0d656` |
| `device-fs/nv_dump.txt` | NV 全量（**敏感**） | 本地保存 |
| `device-fs/network_scripts.txt` | 网络脚本 | 本地保存 |
| `device-fs/etc_rc.txt` | inittab + rc | 本地保存 |

> 完整 SHA256 见 `backup/README.md`。这些文件含 IMEI/短信/凭据/eSIM，**不得上传 GitHub**。

## 2. 分级恢复能力（诚实标注）

| 方式 | 状态 | 说明 |
|---|---|---|
| ADB root + NV/配置回滚 | **已验证可用** | 日常回滚首选 |
| 完整镜像写回 | 理论可用 | 有备份 + root；未做故意破坏验证 |
| BootROM USB 下载（loader/CVE） | 理论后备 | 需拆机短接 BOOT + tloader/tboot，无现成 tloader |
| 编程器（CH341 等） | 未验证 | 拆机 + 硬件 |

## 3. 已验证的回滚命令

### 恢复原厂蜂窝模式（uplink-manager）
```sh
adb shell '/mnt/userdata/uplink/uplink-ctl RESTORE'
```

### 恢复原厂脚本路径（关自启动）
```sh
adb shell 'nv set path_sh=/sbin; sync'
```

### 关闭 debug 模式回 user（需重启生效）
```sh
curl -sS 'http://192.168.100.1/reqproc/proc_get?cmd=SysCtlUtil&action=System_MODE&debug_enable=0'
curl -sS -X POST 'http://192.168.100.1/reqproc/proc_post' --data 'goformId=REBOOT_DEVICE'
```

### 完全卸载自研组件（保留原厂）
```sh
adb shell 'kill $(ps | grep "[u]plink-manager" | awk "{print \$1}")'
adb shell 'kill $(ps | grep "[/]mnt/userdata/micromcp" | awk "{print \$1}")'
# 删除 global.sh 中两个 autostart 块（MicroMCP + Uplink Manager）
adb shell 'rm -rf /mnt/userdata/uplink /mnt/userdata/micromcp /mnt/userdata/sbin /mnt/userdata/mtdread /mnt/userdata/conntest /mnt/userdata/wpactrl'
```

### 设备失联时的硬件恢复
- 断电重启：NV 配置改变不影响系统启动本身（多次验证）
- debug 模式卡住：重新按阶段四切回 user
- 避免短接未知测试点；BootROM 兜底仅在确认 tloader 后由有经验者操作

## 4. 恢复流程验证记录

- 阶段五：两次重启确认 userdata 文件保留（md5 一致）
- 阶段六：Token 轮换、SO_BINDTODEVICE 绑定失败即退出（不降级）
- 阶段七：RESTORE 验证 NAT 清零（masq=0）、profiles 清空、mode=cellular-only
- 阶段八：全量回归 155/155；真机 uptime 9778s 长稳

## 5. 阶段十一热点修复回滚

若热点异常（iPhone 连上掉IP）：
```sh
# 检查 wlan0 是否在 br0
adb shell 'brctl show br0'
# 手动临时修复
adb shell 'ip link set wlan0 up; brctl addif br0 wlan0'
# 永久回滚 bridge fix：删除 /mnt/userdata/sbin/global.sh 中 "WiFi AP bridge fix" 块
# 备份：global.sh.bak-pre-bridgefix / global.sh.bak-pre-autoslot
```

## 6. 注意事项

- 原厂 rootfs（mtd5）从未修改；所有自研组件在可写 userdata
- `/etc/rc`、`/etc_rw` 未改；自启动靠 `path_sh` NV 指向 userdata 脚本
- 不修改 eSIM Profile、Bootloader、基带 NV
- 备份含敏感数据，只存 Mac 本地
