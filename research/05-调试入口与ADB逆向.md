# 调试入口与 ADB 失败的逆向结论（本机固件）

- 时间：2026-12-03 13:20–13:38
- 来源：本机精确固件 `pull/bin/goahead`、`pull/sbin/zte_mifi` 的 rizin 反汇编 + 字符串分析
- 工具：rizin 0.9.1（`aaaa`/`axt`/`pdf`），capstone（ARM Thumb 辅助）

## 1. SET_DEVICE_MODE handler 完整逻辑（fcn.00010a8c @ 0x10a8c）

反汇编还原的伪代码：

```c
debug_enable = web_param("debug_enable");
auth = web_param("auth");             // 0x10aa2-0x10ab0 读取并校验
usb_modetype = nv_get_item("usb_modetype");
slog("[goahead]debug_enable->%s current->%s", debug_enable, usb_modetype);

if (!*debug_enable) {                  // 0x10ae0 cbnz
    slog("...debug_enable is empty string");
    return fail("...is empty!");
}
int v = atoi(debug_enable);            // 0x10af8
if (v > 3) {                           // 0x10afc cmp r0,3
    slog("...is illegal string");
    return fail("...is illegal!");
}
switch(v) {                            // 0x10b28 tbb [pc,r0]
    case 0: nv_set_item("usb_modetype", "user");    break;  // 0x10b30
    case 1: nv_set_item("usb_modetype", "debug");   break;  // 0x10b54
    case 2: nv_set_item("usb_modetype", "factory"); break;  // 0x10b78
    case 3: /* amt, 仅日志 */                       break;  // 0x10ba0
}
amt_set_bootmode(...);
nv_commit();
return success("set_devicemode successfully!");    // 0x10bc0
```

**关键修正**：合法值是**数字 0/1/2/3**（`atoi` 解析），不是字符串 `user/debug/factory/amt`。字符串是 switch 写入 NV 的目标值。

## 2. 为什么实测 failure

- 之前提交过 `debug_enable=1`，返回 failure。但 handler 还读 `auth` 参数并校验（0x10aa2-0x10ab0）。`auth` 未传或不对会走失败分支。
- 企鹅助手/社区用的参数名是 `debug_enable`/`usb_modetype`/`auth` 三元组，与本机反汇编一致。
- **未做的验证**：补测同时带齐三个参数（`debug_enable=1&usb_modetype=debug&auth=<值>`）。`auth` 的值尚未从固件里确定，可能是切卡密码或设备特定值。

## 3. 真正的调试目标可能是 telnetd

本机固件里确认存在：
- `usr/sbin/telnetd`
- `/sbin/start_telnetd.sh`
- NV 键 `telnetd_enable`（默认 `n`）
- 社区固件里 telnet 端口 4719

即"开门"的目标可能是 telnet 而非 ADB。ADB 虽在 `bin/adbd`（两版都在），但 USB 用户模式（19D2:1557）不暴露 ADB 接口。

## 4. 版本差分定论（W_01 → W_03，来自 ver-diff）

**无实质功能限制增加**。逐项：

| 项 | 结论 |
|---|---|
| 能力开关（set.js） | 全一致（HAS_ESIM_SELECT/HAS_FOTA/HAS_LOGIN=true, HAS_USSD=false...） |
| goformId 集合 | 一致（449 个）；`SET_DEVICE_MODE` 出现 2→1 是 rodata 重复副本合并，非白名单变更 |
| 默认 NV（default_parameter_sys） | SAME（`fl_autoswitchsim=1` 等） |
| SIM 前端逻辑（esim_change 等） | 无变化 |
| zte_mifi SIM 字符串 | 完全一致（`xianXX_lock unlock`、`switchSim`、`AT+ZICCID?`） |
| 真实差异 | 仅 SD 卡共享路径校验增强（`exist_error`）+ 放宽首次改密提醒 + UI 时序 |

**推论**：V1.2 的 ADB 失败**不是删功能、不是改 SIM 逻辑，是认证/参数层**。厂商 commit 自述"modified the method of enabling debug mode"在可比文本层未找到对应改动，可能是编译期代码重排。

W_05 变体（非本机）才移植了 remo 系统：改用 `SysCtlUtal`、`REMO_SIM_SELECT`、`REMO_SIM_TYPE_SELECT_R1865`、`remo_sim_admin_password` 校验——不能外推到本机 W_03。

## 5. 已实测失败的入口（勿重复）

| 入口 | 变体 | 结果 |
|---|---|---|
| `SET_DEVICE_MODE` | 数字 1/2/3、字符串 user/debug/factory/amt、5 种密码、超级账号 | 全 failure |
| `SysCtlUtil`（正确拼写）/ `SysCtlUtal`（企鹅助手拼写） | action=System_MODE + 各值 | 全 failure |
| `ID_SENDAT` | ATI / AT+ZICCID? / AT+ZMODE? | 全 failure |
| `goform/goform_set_cmd_process` | 老接口 | 404（本机不存在） |
| `/cgi-bin/*` | — | 空回复 |

## 6. 下一步（若继续挖调试入口）

- 从固件中确定 `auth` 参数的来源与合法值（反汇编 0x10aa2 调用的 `fcn.0000dcd8` 与 cfg_get_item 的键名）。
- 补测三参数齐备的 `SET_DEVICE_MODE`。
- 评估 `telnetd_enable=1` 是否可通过某个 goformId 写入（Web 白名单需确认）。

## 7. 补充澄清(2026-12-03 13:52):adbd 常驻但不可达

- `info/ps.txt:79` 显示 `712 admin 0:00 adbd` —— adbd 进程**确实常驻**。
- 但实机 USB 当前是 user 模式(19D2:1557,只有 NCM 网卡),`adb devices` 为空。
- `info/nv.txt`: `usb_devices_debug=diag,adb,serial,mass_storage`(debug 模式才暴露 ADB), `telnetd_enable=n`。
- 结论:**进程在 ≠ 接口可达**。ADB 和 telnet 都是"开关未开",不是程序缺失。这条进一步支持"开门=改 NV 开关/参数",而非"功能被删"。
- 同芯片公开案例(Cloud370 笔记):Web `ID_SENDAT&at_str_data=AT+ZVERSIONTYPE=1` 可切到 AMT 模式(19D2:0201),再通过二进制 AT 帧 `0x00c1` 命令 `popen()` 拿 root —— 但本机实测 `ID_SENDAT` 返回 failure,此路本机不通,不可套用。
