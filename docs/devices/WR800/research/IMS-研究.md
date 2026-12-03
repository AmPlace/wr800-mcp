# WR800 IMS / SMS-over-IP / VoLTE 只读研究

- 时间：2026-12-03
- 性质：**静态发现 + 公开参考项目分析**，非真实通信验证
- 约束：未修改基带 NV、运营商配置、原厂固件；无可用 SIM

## 1. 本机 NV 字段（真机 nv show，静态读取）

```
SMS_OVER_IP=1          IMS_REG_SUB_EXPIRES=600000
NET_IMS_CAP=0          G_IMS_CMGF=0
IMS_APN=               IMS_SMS_URI_TYPE=0
IMS_URI_TYPE=0         IMS_CC_URI_TYPE=0
IMS_CONFURI=           IMS_REG_EXPIRES=600000
380_THEN_CSFB=0        cvmod_ims=3
```

关键判断：`NET_IMS_CAP=0`（IMS 能力未启用）、`IMS_APN=`（空）——**原厂 IMS 未配置激活**。`SMS_OVER_IP=1` 只是能力标记，不代表 SMS-over-IMS 正在运行。

## 2. 原厂二进制交叉引用（zte_mifi / libatutils）

- IMS 相关 AT：`AT+CEREG`（EPS 注册状态）、`AT+ZIMSAMRW`（AMR 编码）、`AT+CSMS=1`（SMS 服务选择）
- `FD1_VOLTE_TO_ATCTL` / `FD2_VOLTE_TO_ATCTL`（VoLTE 转发到 AT 控制）
- PDP/IMS APN 逻辑：`cgcontrdp_auto_act ims=%d cid=%d apn=%s`、`pdp_act_func creg stat=%s,cereg stat=%s ims=%d`
- **未发现**：`AT+ZIMSREG` / IMS 注册状态查询 AT；goahead Web 层无任何 IMS 状态 cmd/goform

结论：应用处理器侧**没有可用的 IMS 注册状态查询接口**；IMS 注册细节在基带侧（ZSP880 DSP），应用层只能通过 CEREG + PDP 状态间接推断。

## 3. 参考项目 zxic-chnct-ims（公开，同品牌同芯片）

- 机制：用户态实现 IMS 注册（AKA 鉴权 + SIP over IP），不依赖原厂 IMS 栈
- 用 `AT+ZPDPACT=0,<cid>` 激活 IMS PDP，收到短信写原厂 `/etc_rw/sms.db`，原厂界面显示未读
- SIM 命令：优先 ZSIM 再 CSIM；电信已验证、联通实验性
- **不适用本机**：它用 `goformId=EXECUTE_AT_COMMAND&at_cmd=` 走 Web AT 通道，本机 93 项 set 命令表**无此 goform**（research/11 已确认）→ 该实现无法直接移植

## 4. WISP 上网时保持蜂窝驻网/收短信的可行性（静态分析）

- 阶段七实测：Wi-Fi STA/WISP 通过 wlan0-vxd，蜂窝 modem（zte_mifi）独立运行，两者不共享接口
- 理论上 Wi-Fi 上网时 SIM 仍可保持注册（modem 与数据出口解耦），但 **SMS 实际接收未验证**（无 SIM）
- 风险：原厂网络服务重置路由/NAT 时可能触发 modem 重注册；需插卡实测

## 5. 结论

| 项 | 状态 |
|---|---|
| 本机有 IMS/SMS-over-IP 配置字段 | 静态发现（真机 nv show） |
| 原厂 IMS 未激活 | 静态判断（NET_IMS_CAP=0, IMS_APN 空） |
| 应用侧无 IMS 注册查询接口 | 静态确认（无 AT、无 Web cmd） |
| 参考项目机制 | 公开资料（不适用于本机 Web AT 缺失） |
| 三网 IMS 注册 / SMS 收发 / VoLTE | **待真机验证**（需 SIM） |

不得将本节静态发现描述为真实通信验证。
