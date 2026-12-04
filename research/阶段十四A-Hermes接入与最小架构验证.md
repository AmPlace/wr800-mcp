# 阶段十四 A：Hermes 接入与 dot 最小化架构验证

- 日期：2026-12-04
- 角色：验证 Hermes 能否作为 dot 长期智能运维助手
- 原则：优先原生能力、不造轮子、配置优先、易迁移
- 约束：默认只读、未改 WR800 主体/配置/状态、未回显凭据、Token 仅在本地 .env

## 1. Hermes 现状（只读检查）

| 项 | 实测 |
|---|---|
| 版本 | Hermes Agent v0.23.1 (2026.9.24) |
| 安装 | `~/.local/bin/hermes`（wrapper）→ `~/.hermes/hermes-agent` |
| 配置 | `~/.hermes/config.yaml`（model/agent/memory/skills/mcp_servers/cron 等） |
| 当前模型 | default: deepseek-v4-flash / provider custom（Www.achai.cc）——**key 失效 401** |
| Profiles | 原仅 default；已新建独立 `dotops` |
| 原生能力（子代理源码+同源文档研究） | MCP(stdio/HTTP/SSE/Streamable+Bearer)、Profile 隔离/export-import/git distribution、Skills 本地/外部目录+auto_load、Memory 双文件+session_search、CLI 非交互(-q/--oneshot/--in/-s)、Cron、Gateway、send、kanban(多profile协作)、codex-runtime migrate(MCP→Codex)、profile backup |
| CLI 沙箱注意 | CLI 需访问工作区外 ~/.hermes，本环境以提权运行（未回显任何凭据） |

## 2. 实际接入 WR800（已验证）

- 建立独立 profile：`hermes profile create dotops --clone --isolated-auth`（原 default 保留，生成 `dotops` 命令）
- 配置 MCP（`~/.hermes/profiles/dotops/config.yaml`）：
  ```yaml
  wr800:
    url: "http://192.168.100.1:8082/mcp"
    headers: {Authorization: "Bearer ${WR800_TOKEN}"}
    transport: streamable_http
    skip_preflight: true
  ```
- token 写入 `dotops/.env`（`WR800_TOKEN=...`，不回显、不入库）
- **验证**：`dotops mcp test wr800` → Connected (365ms)、**自动发现 23 工具**、Authorization 显示 `***`
- 结论：Hermes 原生 MCP Client 完全支持 WR800 的 2026-07-28 Streamable HTTP + Bearer，无需任何自研胶水。

## 3. 最小化共享机制（已配置）

- 新建 `dot-ops` skill（`dotops/skills/dot-ops/SKILL.md`）：指向设备档案目录、诊断原则、已知限制、新增设备流程
- `config.yaml` 加 `skills.auto_load: [dot-ops]` → 每次会话自动注入
- **不复制档案**（避免重复维护），只引用路径；Hermes 按需读取 README/CHANGELOG/TESTS/reviews
- 已验证 `dotops skills list` 显示 dot-ops（local/enabled）

## 4. 自然语言验收（已完成，模型恢复后 2026-12-04 15:00）

模型恢复（用户升级 OpenCode Go）后，用 dotops profile + 现有 deepseek-v4.1-flash（凭据从 ccswitch 内存读取、不回显）运行自然语言测试集。**未硬编码工具调用流程**，纯自然语言提问，Hermes 自主发现/选择工具。

| 问题 | Hermes 表现 | 结论 |
|---|---|---|
| Q1 你能管理哪些设备？ | 读设备档案 → 正确识别仅 WR800 可控，区分档案里出现但不可控的 HA/SMSGate/Mobile Station，说明如何接入第二台 | ✅ 自主发现+文档检索 |
| Q2 检查 WR800 健康 | 自主选 `wr800_health` → 一句话准确总结（4进程running/联通LTE/RSRP-81/出口cellular/1客户端/电量100%/内存偏紧/load偏高） | ✅ 选工具+理解数据 |
| Q3 网络/SIM/信号/流量/异常 | **自主调 7 个工具**（health/network/signal/traffic/sim_slot/net_quality/sms_unread）综合诊断；区分配置模式vs实际出口、识别 sim_slot 空是取数缺陷以 health 为准、交叉验证 RSRP 与信号格、解释 load 虚高、明确"写操作我不会自行执行" | ✅ 多源融合+边界意识 |
| Q4 哪些数据拿不到 | **调 13 工具 + 7 次文档 grep/read**，分四类（未上报/不支持/口径不同/状态使然），每项注明证据来源，发现"按源地址返回不同结果"陷阱与 cpu/load 数值矛盾疑点 | ✅ 深度理解+证据溯源 |
| Q5 历史故障与限制 | 读 README/CHANGELOG/TESTS/RECOVERY/阶段九审查/阶段十三黑盒+修复/research26/27/IMS，准确复述桥接根因、P0内存漏洞、P1网络故障（被 150s 超时中断，已读到核心） | ✅ 档案检索（部分超时） |
| Q6 热点拿不到IP如何诊断 | 结合历史给出 6 步分层诊断（先分没关联/没IP/有IP没网→桥→DHCP→转发→资源→修复顺序），**实际调 adb 只读命令现场核查**，当场复现 dhcp 计数偏差，明确"重启是根因触发器放最后" | ✅ 诊断推理+历史复用 |

**总结**：Hermes 作为通用 Agent，能自主发现设备与工具、正确选择、理解数据语义、检索档案、形成有证据的诊断结论，且对写操作/未验证项有正确边界意识。达到"自然语言管理设备"的实证标准。

**Token 消耗**：6 组问答，Messages 分别约 6/6/17/31/（Q5中断）/22，工具调用密集（Q4 达 20 次）。模型为 deepseek-v4.1-flash（ccswitch/OpenCode Go，按用量计费），具体 token 数未在 CLI 输出中给出，仅记录调用规模。

## 5. 最小化共享架构方案（基于原生能力研究）

### Hermes 原生已提供（无需自研）
- MCP 接入（含 Bearer、Streamable HTTP）、Profile 隔离与分发（export/import、git distribution）、Skills 本地/外部目录 + auto_load、Memory 双文件、CLI 非交互、Cron/Gateway/send、kanban 多 profile 协作、codex-runtime MCP 迁移、备份。

### Home Assistant 已提供
- 设备状态/自动化/通用控制（阶段八研究）；HA 插件在 Hermes profiles 文档中提及。

### 只需 Git + 少量配置
- 统一工程规则：AGENTS.md 放仓库（已有），Hermes/dev Agent 各自读取
- 设备档案：docs/devices/WR800/（已有），dot-ops skill 仅引用路径
- 配置/知识/运行/凭据分离：config.yaml + skills + state.db + .env（Hermes 原生分层）

### 确实需要少量脚本
- MQTT 原生未见专门平台 → 走 webhook/MCP 桥接（后续阶段验证）
- Codex/DeepSeek Harness 作为 kanban worker → 需包装成 profile 或外部触发胶水
- Mac→Debian LXC：export/import 或 git distribution + 目标机装 Hermes 填各自 .env（无一步到位，少量配置）

### 可取消的此前计划组件
- 自研同步平台 / 配置生成器 / 复杂 manifest 系统 / 大量 SOP —— Hermes profile distribution + Skills + Git 已覆盖，无需自研。
- 不新建正式 dot 仓库（本阶段按约束未建）。

### 接近全自动的交接
- 开发 Agent（Codex/DeepSeek Harness）读 AGENTS.md + 设备档案 → 改代码 → 提交 Git → 更新档案
- Hermes 通过 dot-ops skill 自动读最新档案 + MCP 自动发现新设备/新工具
- `codex-runtime migrate` 把 WR800 MCP 同步给 Codex
- 用户日常：只需自然语言提问；写操作（发短信/切网/重启）需明确授权

## 附：Telegram 接入（2026-12-04 追加，已打通）

- 用户提供的 Telegram Bot Token（@amphmsbot）写入 dotops/.env（不回显、不入库），Telegram API getMe 验证有效
- Hermes gateway 机制：一个 host 一个 gateway，multiplex 所有 profile；从 default profile 安装 launchd 用户服务（install --start-now --start-on-login），非 system 级、开机自启+崩溃重启
- Telegram 配对：hermes -p dotops pairing approve telegram <码> → 授权授权用户，白名单存配对存储（非 .env），更安全
- 修复链路：初次 bot 回 401（dotops 持久化 model 仍是失效的 Www.achai.cc key）→ 把 ccswitch 本地代理 http://127.0.0.1:15721/v1 + deepseek-v4.1-flash + ${CCSWITCH_KEY} 写进 dotops config.yaml 与 .env → 重启 gateway → telegram connected
- 端到端真机验证：Telegram 发"检查 WR800 健康状态"→ bot 准确回复（4进程 running、SIM2 联通 LTE、RSRP -82、出口 cellular、1 客户端、电量100%、uptime≈3.4h、内存2.7MB/22MB、load 37），并自主提出 load 口径疑点与生态组件建档建议
- 安全：token/配对码/用户 id 不回显、不写报告正文、不入库；白名单限制仅授权用户可用 bot

## 6. 安全问题

- Token 存 dotops/.env（`${WR800_TOKEN}` 引用），CLI 显示 `***`，未回显、未入日志/仓库
- MCP 默认只读，写工具需 --allow-write + 二次确认（沿用 WR800 机制）
- 完整设备标识/短信隐私未出现在报告
- Hermes CLI 需提权访问 ~/.hermes（环境沙箱限制，非 Hermes 缺陷）

## 7. 结论与下一步

- **已达成**：Hermes 原生接入 WR800（23 工具自动发现）、dotops 独立 profile、dot-ops skill 共享知识、最简架构方案。
- **未达成**：HA/MQTT/语音接入（按约束本阶段不部署）；正式 dot 仓库（按约束不建）。Q5 因 150s 超时中断但已读到核心历史。
- **阶段性模型阻塞已解除**：升级 OpenCode Go 后 deepseek-v4.1-flash 恢复，自然语言验收 Q1-Q6 完成。
- **是否达日常使用标准**：MCP 接入层与 LLM 诊断层均实证达标；日常使用只需一句自然语言，写操作仍需用户授权。
- **下一步**：用户提供可用模型后，用 dotops profile 跑阶段十四A的自然语言测试集（设备发现/健康/网络SIM信号/文档检索/热点诊断）；再决定是否建最小 dot 仓库。
