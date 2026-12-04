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

## 4. 自然语言验收 —— 阻塞（如实记录）

**未能完成**。尝试两种方式均失败：
1. default profile 自带 custom key（Www.achai.cc / deepseek-v4-flash）→ HTTP 401 Invalid token（既有配置失效）
2. ccswitch 本地代理（`http://127.0.0.1:15721`，deepseek-v4.1-flash 等 35 模型）→ 全部 HTTP 429：**OpenCode Go 月度额度已用尽，4天1小时后重置**（升级 Go Plus/Extra Usage 可继续）

因此无法用官方 SDK 之外的"自然语言→Hermes 自主选工具→诊断"链路验收。已验证的是 MCP Client 层（工具发现），未验证的是 LLM 推理层（工具选择/数据理解/诊断结论/文档检索）。

**Token 消耗**：模型调用均失败（401/429），无有效 token 消耗计费记录；MCP 层调用 2 次（test + list），仅本地网络。

**需用户决策**：提供可用模型（修复 default key / 升级 OpenCode Go / 配置其它 provider），或等 4 天额度重置后再做自然语言验收。不虚构验收成果。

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

## 6. 安全问题

- Token 存 dotops/.env（`${WR800_TOKEN}` 引用），CLI 显示 `***`，未回显、未入日志/仓库
- MCP 默认只读，写工具需 --allow-write + 二次确认（沿用 WR800 机制）
- 完整设备标识/短信隐私未出现在报告
- Hermes CLI 需提权访问 ~/.hermes（环境沙箱限制，非 Hermes 缺陷）

## 7. 结论与下一步

- **已达成**：Hermes 原生接入 WR800（23 工具自动发现）、dotops 独立 profile、dot-ops skill 共享知识、最简架构方案。
- **未达成**：自然语言验收（模型 401/429 阻塞）；HA/MQTT/语音接入（按约束本阶段不部署）；正式 dot 仓库（按约束不建）。
- **是否达日常使用标准**：MCP 接入层达标；LLM 运维助手需在模型恢复后完成自然语言验收才能判定。
- **下一步**：用户提供可用模型后，用 dotops profile 跑阶段十四A的自然语言测试集（设备发现/健康/网络SIM信号/文档检索/热点诊断）；再决定是否建最小 dot 仓库。
