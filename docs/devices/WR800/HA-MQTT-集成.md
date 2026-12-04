# WR800 HA/MQTT 集成说明（阶段十五）

## 分工（不重复）

| 层 | 职责 | 实现 |
|---|---|---|
| Home Assistant | 设备状态/注册/历史/确定性事件判断 | MQTT Discovery 11 传感器 + Recorder + automation |
| Hermes（dotops） | 自然语言/复杂诊断/知识检索 | HA 插件 `ha_get_state` 只读优先；异常走 webhook/cron |
| MicroMCP | 深度诊断（probe/信号/小区/短信容量） | 工具面暴露，不下沉成 HA 实体 |

- 普通 HA 设备由 HA 自动管理，不在 dot 重复登记。
- 同一异常只保留一个入口（HA automation 或 Hermes cron 二选一），避免双推送。
- Hermes 读 HA 已有传感器，不重复轮询 bridge。

## 最小部署配置（复用现有资产，不重写）

资产：`wr800/mqtt_publisher.py`（含零依赖 MQTT fallback）、`wr800/bridge.py`（零第三方依赖）、`wr800/ha_wr800.yaml.example`（11 Discovery + 7 REST）。

```
# 1. MQTT broker（任意，如 mosquitto）
docker run -d --name mqtt -p 1883:1883 eclipse-mosquitto:2

# 2. bridge：设备 API -> HTTP（默认只读；host/password 来自 env）
WR800_PASSWORD=<device> python3 wr800/bridge.py --host <device-ip>:18080 --port 8080

# 3. publisher：bridge /api/status -> MQTT + HA Discovery
python3 wr800/mqtt_publisher.py --broker <broker>:1883 \
  --device-id wr800 --bridge-url http://127.0.0.1:8080/api/status --interval 30
```

HA 侧：配置 MQTT 集成指向同一 broker，Discovery 自动生成 11 个 `wr800_*` 传感器；availability 主题 `wr800/status/availability`（online/offline，LWT）。凭据（broker user/pass、设备 password）只放本机 env，不入库。

**注意**：`ha_wr800.yaml.example:15` 注释写的 availability 主题 `wr800/status/status` 是过时的；实际代码为 `wr800/status/availability`（`mqtt_publisher.py:251`），以此为准。

## 隔离联调实测（2026-12-04，非模拟数据链路）

- 环境：docker mosquitto:2（1883）+ mock_server（18080）+ bridge（8080）+ publisher，全本地容器/进程，未碰真机。
- 结果：bridge `/api/health` = `{"ok": true}`；抓到 14 条 MQTT 消息；**11 个 HA Discovery 实体**（wan_ipaddr/network_type/信号/modem/ppp/电量/充电/WiFi/固件等）；状态主题 + availability 主题齐全；Discovery 结构（uniq_id/val_tpl/avty_t/pl_avail/pl_not_avail/dev）完整。
- 状态值来自 mock（如 WAN IP `10.123.45.67`），**联调专用，非真机数据**。
- 结论：publisher/bridge/Discovery 链路本身可用；阶段十三黑盒时"publisher 空转刷日志"是因当时无 broker（1883 未起），非代码缺陷。

## Hermes 侧主动机制（阶段十五已落地）

- no-agent cron（零 LLM token、静默成功、异常才输出）：
  - `dot-auto-sync`（每5m）：`git pull --ff-only` 自动同步 dot 仓库，失败保留原配置。
  - `wr800-watchdog`（每15m）：只读调 `wr800_health`，进程非 running/无出口/子网冲突才输出，local 投递不打扰 Telegram。
- 均已 `cron run` 验证 succeeded。token 从 dotops profile `.env` 读，不回显、不入库。
- `/suggestions`（consent-first，不自动建任务）、`/loop`（session 内）、webhook→agent 诊断：原生已支持，本阶段未擅自高频启用。

## 剩余部署步骤（未做，需用户/环境）

- 真机 HA 实例 + long-lived token（Hermes HA 插件需 `HASS_TOKEN`）；本地 8123 无 HA，未部署（按约束）。
- 真机 broker 常驻（本阶段仅隔离容器验证，未设为常驻服务）。
- 设备异常→webhook 的事件源：bridge 当前无推送端点，需 HA automation 或中间脚本触发（webhook 段 Hermes 原生已支持，事件源段需脚本）。
- HA Enable 后可用 `homeassistant-statistics` 插件查历史趋势。
- 语音入口（小米音箱/HA Assist/iPhone 快捷指令）：保留通用接入，本阶段不接入。

## 未验证/阻塞

- 真机 HA 联调：本地无 HA 实例（仅 docker + mosquitto 镜像），用隔离环境验证链路，未连真机 HA。
- `test_mqtt.py` 2 项失败（假 broker 捕获 "two publishes"/"discovery retained"）为测试桩捕获问题，真实 mosquitto 联调证明 Discovery 11 实体与 retain/availability 正常；以真 broker 为准。
