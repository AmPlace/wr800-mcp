# 本机代码执行与 Root 可行性（保留原厂）

- 时间：2026-12-03
- 来源：本机精确固件 `derived/refs/WR800-stock/` 反汇编（rizin）+ 公开仓库;未接触设备、未写操作
- 证据分级:[固件确证]/[公开案例佐证]/[推测]/[未找到]

## 0. 重大修正与核心判断

**[固件确证] 之前所有 `SET_DEVICE_MODE` POST 测试注定失败——用错了接口。**

反汇编 `zte_goform_set_cmd_process`:set 命令表基址 `0x3db20`、每项 `0x38` 字节、共 93 项;`SET_DEVICE_MODE` **不在 93 项表中**,只出现在免登录白名单(`0xff20`)。POST 时过白名单后走 `unknown goform id` → `failure`。这完美解释了实测全 failure。

**[固件确证] 真正能写 debug 模式的是 GET 端点 `SysCtlUtil`。**

```
zte_goform_get_cmd_process:
  0xfbb4  strcmp("SysCtlUtil", goformId)
  0xfbc8  get_param("action")          -> r6
  0xfbd6  get_param("debug_enable")    -> r0
  0xfbe0  strcmp("System_MODE", r6)
  0xfbe8  bl fcn.00010a8c              ; 写 usb_modetype NV + bootmode
```
该分支在登录检查之前 → **免登录**。

**[固件确证] `auth` 参数被读取但完全未使用**——反汇编 `fcn.00010a8c`:`0x10ab0` 读 auth 到 r0,下一条即被 `0x10ab8 mov r0,r7` 覆盖,从未参与判断。合法 `debug_enable` 就是数字 0/1/2/3(switch: 0=user, 1=debug, 2=factory, 3=amt)。补三参数无效。

**核心判断:原厂固件不存在纯远程 getshell 入口。** 所有代码执行路径需一次性物理 USB 接入(或拆机短接);Web 层只能改启动/USB 模式标志,不能直接执行代码,也不能写 `telnetd_enable`。

## 1. 可行性排序

| 排名 | 路径 | 保留原厂/不写flash | 前置 | 证据 |
|---|---|---|---|---|
| 1 | Web 免登录切 debug → 19D2:0581 ADB 无鉴权 root | 是(仅改NV+bootmode,可回滚) | 需一次性 USB 接 PC | 固件确证+公开佐证 |
| 2 | Web/AMT 切 AMT → 19D2:0201 二进制AT帧 `0x00c1` popen root | 是(同芯片已验证) | USB串口驱动+实机;本机Web AT入口不存在 | 固件确证+公开佐证 |
| 3 | BootROM CVE/loader RAM-boot U-Boot | flash不写,但非原厂系统内程序 | 拆机短接BOOT/GND | 公开佐证 |

## 2. 推荐路径

**首选(路径1)** — 可测试完整请求【写操作】:
```
GET /reqproc/proc_get?goformId=SysCtlUtil&action=System_MODE&debug_enable=1
```
期望:写 `usb_modetype=debug`;重启后 USB 变 `19D2:0581`;ADB 无鉴权 root(f32pro 同芯片已验证 `uid=0(admin) gid=0(root)`)。
**回滚**:`debug_enable=0` + `REBOOT_DEVICE`(后者在93项表idx8+免登录白名单)。

**备选(路径2)** — `debug_enable=3` 切 AMT:
- 本机 `bin/zte_amt`(26628B)含 `popen`/`Amt_ExecuteCmd`/`amt_set_bootmode` → 二进制帧协议在本机存在[固件确证]
- `/etc/rc:128-137`:bootmode==amt 时起 `zte_amt -p 10027` + `adbd`,**goahead 不启动**(AMT态无Web)
- AMT 帧格式:`4字节LE长度|02|2字节BE命令|参数|XOR|02`;`0x00c1` → popen exec,发 `id` 返回 root;命令≤255B、输出~2KiB
- 恢复:`0x1000` 参数 `00` 写正常启动标记 + 重启

**兜底(路径3)** — BootROM loader RAM 启动,需物理接触,用户不在设备旁。

## 3. Web 层其它入口的结论

| 入口 | 结论 | 证据 |
|---|---|---|
| `telnetd_enable=y` | **无 Web 接口可写**;goahead 5673 字符串中 telnet 命中 0;开机 `/etc/rc:201-203` 跑 `start_telnetd.sh`,需 nv=y 才起 4719。telnet 是"拿 shell 后的持久化",非入口 | 固件确证 |
| HTTPSHARE/上传/OTA | **不可行**:完整 rootfs 无任何 `*.cgi` 文件,`/etc_ro/cgi-bin` 不存在;HTTPSshare 落 SD 卡/sqlite 不经脚本;`GOFORM_SET_SAMPLE` 是 6 字节空 stub | 固件确证 |
| `ID_SENDAT` | **本机固件不存在**(goahead/所有二进制/JS 均无此串);Cloud370 的 Web→AMT 入口不可移植 | 固件确证 |
| HAX `REMOVE_WHITE_SITE` 注入 | 本机 goformId 存在(命中1)+有栈溢出记录,但跨机型(Kuwfi C920)、白名单拦截待实测 | 推测 |

## 4. 资源与兼容约束

- **C**:原厂 `ELF32 ARM EABI5`,解释器 `/lib/ld-uClibc.so.0`,uClibc 0.9.33.2。最稳=静态链接+soft-float(`arm-linux-gnueabi-gcc -march=armv7-a -mfloat-abi=soft -static -Os`)。
- **最小程序**:Cloud370 的 139 字节手写 ELF(仅 write/exit syscall),32 字节分块 printf 上传、chmod 700 执行,真机跑通[公开佐证]。
- **Go**:`GOOS=linux GOARCH=arm GOARM=5 CGO_ENABLED=0`(软浮点必须GOARM=5);同芯片 OOM 教训见 research/09;无本机实测数据[未找到]。
- **Rust**:同芯片实测[未找到];老内核3.4+uClibc兼容需实测。
- **内核无容错**:`panic_on_oops=1`/`panic_on_oom=2`/`hung_task_timeout_secs=0` → oops/OOM 立即复位。

## 5. 避坑(详见 research/09)

busybox wget 抓本机 goahead 会阻塞触发看门狗复位;iw monitor 必崩;setsid 用绝对路径;adb push 后必 chmod 755;sed 的 `&` 写坏 /etc/rc;USB 重枚举清理进程。

## 6. 下一步可测清单(用户不在设备旁,只列不执行;【写】=改NV/标志/文件系统)

| # | 操作 | 类型 | 目的 | 回滚 |
|---|---|---|---|---|
| 1 | `GET proc_get?goformId=SysCtlUtil&action=System_MODE&debug_enable=0` | 【写】 | 建立回滚基线 | 自身 |
| 2 | 同上 `debug_enable=1` | 【写】 | 验证新发现;期望写 usb_modetype=debug | `=0`+REBOOT |
| 3 | `REBOOT_DEVICE`(proc_post) | 【写】 | 让USB模式生效 | 再次重启 |
| 4 | PC查USB是否变19D2:0581、adb devices、免鉴权`id` | 【读】 | 验证路径1 | — |
| 5 | 若成功:`adb shell nv set telnetd_enable=y;sync`+重启 | 【写】 | 开持久telnet 4719 | 设n+重启 |
| 6 | `debug_enable=3`+REBOOT,查是否19D2:0201 | 【写】 | 验证AMT触发 | `=0`+重启 |
| 7 | 若成功:对AT Interface发帧`0x00c1`+`id` | 【写】 | 验证popen root | `0x1000`+00 |
| 8 | `0x00c1`+139字节静态ELF上传执行 | 【写】 | 验证运行自写程序 | 删/tmp文件 |

## 7. 未找到/存疑

- 未找到可直接写 `telnetd_enable` 或定出 `auth` 合法值的 goformId
- 未找到 Web 上传并执行脚本的 CGI 路径(固件内无 CGI 可执行文件)
- 存疑(需实机):`SysCtlUtil` GET 免登录写入是否真返回 success;debug 模式 ADB 是否真无鉴权;`debug_enable=3` 是否真触发 AMT

关键证据:`pull/bin/goahead`(`0x10a8c` handler/`0xfd80` set分发/`0xfb80` get分发/`0x3db20` 93项表)、`pull/lib/libamt.so`、`pull/etc/rc:109-203`、`info/nv.txt`。
