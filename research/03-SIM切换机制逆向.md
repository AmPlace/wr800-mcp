# WR800 SIM 切换机制逆向（本机精确固件）

- 时间：2026-12-03 13:38
- 来源：本机精确固件 `derived/refs/WR800-stock/pull/`（W_03_20230926）反汇编 + 脚本分析
- 方法：rizin `aaaa`/`pdf` 反汇编 goahead，读取 fl_auto_switch_card_slot.sh 全文

---

## 1. 切卡命令的真实实现（fcn.00011a30）

`goahead` 处理 `ESIM_SLOT_SELECT` 的函数 `fcn.00011a30`，反汇编得到的完整逻辑：

```
1. 读 Web 参数 esimSelected → r8
2. 读 auth 类参数 → 与 cfg 值 strcmp/strcasecmp 校验
3. sprintf(string, "fl_set_esim_slot set %s", esimSelected)
4. system(string)                        ← 执行 shell 命令
5. cfg_get_item("fl_esim_slot") 读回
6. strcmp(读回值, esimSelected)：相同 → "success"，不同 → "failure"
```

**关键结论**：
- 返回 `success` 只代表 `fl_esim_slot` NV 标志被写成了目标值，**不代表基带真的切到了那张卡**。
- 真正切卡靠外部命令 `fl_set_esim_slot`（不在 goahead 里，是独立可执行）。
- 所以之前"返回 success 但读到的还是内置电信卡"不矛盾：软件标志切了，SIM 通道未必切。

## 2. 自动切卡回落的真凶（fl_auto_switch_card_slot.sh）

脚本全文（`pull/sbin/fl_auto_switch_card_slot.sh`，206 行）关键逻辑：

```
main():
  sim_version = nv get fl_sim_version      # 本机=2 → 2卡版本
  ping_interval = nv get fl_switch_sim_ping_interval
  while 1:
    curr_state = nv get ppp_status
    if ppp_connected:
      network_chk()                        # 收包检测 + ping www.ping.cn/baidu/qq/8.8.8.8
      if 网络通: fl_used_connected_flag=1; 重置计数; sleep 60; continue
    if nv get fl_used_connected_flag == 0: sleep 1; continue   ← 标志0则跳过切卡
    if dial_mode==manual_dial or user_initiate_disconnect: 重置; continue
    disconnect_duration += ping_interval
    if disconnect_duration >= 60:
      curr_card_slot = nv get fl_esim_slot
      # 2卡版本：slot 1→2, slot 2→1（来回切）
      if sim_version==3: 0→2→1→0...
      else (2卡): 1→2→1...
      fl_set_esim_slot set <新槽> 1
      disconnect_duration=0; switch_count++
    sleep ping_interval
```

**这精确解释了现场现象**：切到 slot 2（外置）后，因为 ppp 一直 disconnected、断网满 60 秒，脚本自动把槽位切回 1（内置电信）。45-70 秒掉回 undetected 就是这么来的。

## 3. rmc 也参与切卡

`pull/bin/rmc` 字符串：
```
fl_esim_slot
fl_set_esim_slot set 0 &
fl_set_esim_slot set 1 &
fl_set_esim_slot set 2 &
```

社区教程的 `killall -9 rmc` + `nv set fl_autoswitchsim=0` 就是停掉这套自动切卡。

## 4. 停止自动切卡的开关（从固件确认）

| 项 | 值/位置 | 作用 |
|---|---|---|
| `fl_autoswitchsim` | nv，本机=1 | 自动切卡总开关（社区教程置0） |
| `fl_used_connected_flag` | nv | 为 0 时脚本第127行直接跳过切卡 |
| `fl_sim_version` | nv | 2=两卡版本，3=三卡版本；决定切换顺序 |
| `fl_switch_sim_ping_interval` | nv | 检测间隔 |
| `/etc/rc` | `fl_set_esim_slot sync` | 启动时同步槽位 |

## 5. ZUSLOT / 热插拔（modem 层）

`pull/sbin/zte_mifi` 字符串：
```
ZUSLOT
zuslot simcard plugin / plugout
zuslot simcard plugin,sendmsg to MODULE_ID_MAIN_CTRL
at_hotplug_proc / hotplug_msg_parse
need_restart_when_sim_insert
at_check_simcard_status
```
modem 层有 SIM 插拔检测（`+ZUSLOT` AT 命令），但 `need_restart_when_sim_insert=no`，所以插卡不触发重新初始化。

## 6. 未解问题（下一步）

1. `fl_set_esim_slot` 这个可执行在哪、怎么驱动硬件 SIM 开关？（决定"切到 slot2 为何仍读到内置卡"）
2. 外置卡座是否真的连到 slot 2 通道？（需电路测量，用户已描述卡座轻微损坏）
3. `esimSelected=1`(ESIM2) 和 `=2`(SIM) 都返回 success 且读到同一张电信卡——是否两个逻辑槽都指向同一物理通道？

---

## 附：关键证据定位

| 结论 | 文件/地址 |
|---|---|
| ESIM_SLOT_SELECT 执行 system(fl_set_esim_slot set) | goahead `fcn.00011a30` @ `0x11a30` |
| fl_esim_slot 读回校验 | goahead @ `0x11ae2` |
| 自动切卡脚本 | `pull/sbin/fl_auto_switch_card_slot.sh:168-197` |
| rmc 切卡调用 | `pull/bin/rmc` strings |
| 启动同步 | `pull/etc/rc`: `/bin/fl_set_esim_slot sync` |
