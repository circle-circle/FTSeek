---
title: FTSeek-US 顶层架构分层评审
status: draft
module: architecture
updated: 2026-12-29
---

# DEB-20261229 · 顶层架构分层评审

> 状态：**§17 安全修复已完成并激活（MainPID 2512116，启动冒烟 8/8 exit=0）；定向 97P、邻近 170P、棘轮 51P，独立静态复审无残余高信号问题。重启后 SIM/REAL 仓位、639/981 出场账本与空 exit ledger 不变，8901 LISTEN，启动时段错误 0。V8-1/V8-5 部署验收已闭合，自然/真实券商验收仍 OPEN；`sim_expansion_report` scripts-only 待下一自然 tick；L1/L7 执行权威例外矩阵、D0、V4-R2 仍待裁。详见 §17.8。**
> 性质：L0–L8 为只读架构评审；§10–11 记录用户另行授权的 SIM-first 安全收敛实施批 1，§16–17 记录独立复核及用户「请合理优化落地」后的修复。评审结论本身不授权修改代码/config/cron/DB/prompt、重启、交易、推送、退役或发布；各批实施/激活授权以 §10.10、§11.7 与 §17 为限。§17 首次重启被 Auto Mode 拦截，用户随后明确「允许」，激活回执见 §17.8。
> 方法：先设计、后实现；每次只讨论一层；上层未确认不进下层；最后才审代码细节。

## 0. 已确认评审协议

顺序：

1. L0 系统使命与不可变约束
2. L1 领域边界与权威源
3. L2 业务生命周期与状态机
4. L3 数据契约与证据口径
5. L4 风控、失败与恢复语义
6. L5 运行拓扑、调度与资源
7. L6 演进治理、实验与退役
8. L7 模块结构与接口设计
9. L8 代码细节与实证验收

每层固定核对：设计初衷、边界/非目标、关键取舍、不变量/契约、硬编码/脏代码/死代码/架构腐化候选、证据与未知、本层准入结论。

停层规则：

- 设计层不打开实现源码；必须靠源码证实的问题标 `V`，留到 L8。
- 跨层问题登记后挂起，不在当轮展开。
- 下层反证上层时退回上层重裁，不在代码层绕过。
- `PASS_WITH_RISKS` 必须列明风险与后续验证点；用户显式确认后才进下一层。
- 评审结论不等于实施授权；行为变更仍须影子先行、预注册、一次一变量。

## 1. L0 · 系统使命与不可变约束（已确认）

### 1.1 证据边界

本轮只读治理与决策文档，未打开 `app/`、`scripts/`、`tests/` 源码，未读 `.env`/密钥，未运行服务、测试、券商或模型调用。

主要权威依据：

- `AGENT.md`：Playbook 唯一下单/持仓管理；旧主管线冻结新仓但 `scan_loop` housekeeping 保留；共享退出/对账设施不可删；重启与推送纪律。
- `handoff.md` 顶部现役队列：当前执行/采样/待裁边界；旧 pending 不自动继承。
- `docs/specs/multi-agent-collaboration-charter.md`：数据口径九律、预注册、一次一变量、影子先行、落档强制。
- `docs/OKR-2026-11.md` §1/§6/§13：11 月 OKR 已届期，§5 OFFICIAL 不可 rolling 覆盖；新 OKR 前 guardrails 继续；12-04 正式选 §6② EXT，DA 继续 SIM；五槽收敛。
- `docs/debates/DEB-20261204-active-queue-b-adjudication.md` §2：五槽、终态归账、永久安全/数据质量仪表不得借分类扩张 alpha 实验。
- `docs/ADJUDICATED-CRITERIA.md` C2/C4/C5/C6：打标前不切实盘、影子先行、连续亏损不放松纪律、不为对称改 prompt/不删校验器本体。
- `docs/debates/DEB-20261212-simplification-redesign.md`：减法优先目标架构候选；不是已验证收益，也不授权批量删除。

### 1.2 候选使命陈述

FTSeek-US 的使命不是“更多信号、更多影子、更多 agent 流程”，而是：

> **在严格资本安全、环境隔离与可审计证据约束下，持续验证并执行具备净期望的交易决策；把可证明的假设转化为可回滚、可归因、可复盘的执行能力。**

当前战略口径：

- 前进方向为 **EXT-盘前 RFC-220**；这是 12-04 开跑会正式选择的 §6②“换策略类别/新入场源”。
- **DA 继续 SIM 基线**：不终止、不放大、不接实盘；post 样本不足只报功效不足，不宣称已证伪。
- 收益评价以**净期望/净 bps、费用、滑点、日聚类与 MDE**为核心，不以胜率、样本数、服务活性或推送数量冒充成功。
- 不得用整体组合或 EXT 历史尾部收益冒充 DA 已有 edge；不得用 rolling 重跑覆盖 11 月 OFFICIAL。

### 1.3 不可变约束候选

| ID | 约束 | 设计含义 | 后续细化层 |
|---|---|---|---|
| I0-1 | 资本安全与实盘授权高于收益 | 四锁不松动；打标前严格不切实盘；REAL 接入须用户签字；毕业门禁 fail-close | L4/L5 |
| I0-2 | 唯一执行权威 | Playbook 是唯一下单与持仓管理管线；旧主管线冻结新仓；不得绕过唯一执行口 | L1/L2 |
| I0-3 | 保留必要安全/遗留设施 | `scan_loop` housekeeping、遗留/手动仓退出、共享价格/退出屏障/对账不可因“旧”误删 | L1/L5/L6 |
| I0-4 | 证据纪律高于叙事 | 行为变更影子先行；阈值预注册、期间禁改；一次一变量；source/cohort/口径分离；未知不补零 | L3/L6 |
| I0-5 | 实验容量收敛 | 12 月只保留五个决策实验槽；永久安全/数据质量仪表不等于决策实验；非五槽不新增裁决/开发工作 | L6 |
| I0-6 | 终态不等于停采 | KILLED/GRADUATED/SUPERSEDED 是裁决状态；采集/cron/config 是否停必须走消费方路由与六面零引用 | L6/L8 |
| I0-7 | SIM 基线持续复用现有架构 | 不停旧 SIM 链、不另造交易系统；新假设先离线单变量，过门后才注册候选臂 | L1/L6 |
| I0-8 | 测量不得冒充决策 | record-only 字段/影子不得静默接入闸门；生成≠送达；服务 active≠全链正常；经济 PASS 须独立证据 | L3/L4/L5 |

### 1.4 边界与关键取舍

1. **收益 vs 安全**：接受错过机会，不接受绕过资本锁/实盘授权/唯一执行管线。
2. **证据 vs 速度**：接受 `INSUFFICIENT` / `NOT_MEASURABLE`，不接受假 PASS、挪阈值、事后挑格子。
3. **SIM 学习 vs REAL 资本**：SIM 可继续承载实验与错误成本，但 REAL 决策权归用户；不得以 SIM 正读数自动放大或接实盘。
4. **策略 breadth vs focus**：五槽收敛优先于“看起来有趣”的新门/新影子；接受机会成本，换取可归因与低过拟合。
5. **能力 vs 复杂度**：最小实时内核 + 盘前供给 + 盘后结算 + 独立安全/观测；不新建 agent 平台/第二套 SSOT/大爆炸重写。
6. **现役 vs 历史**：过期 OKR 的 guardrails 可继承，历史 KR/旧 pending/旧终裁不自动成为当前授权或当前达标判据。

### 1.5 四类隐患：设计级扫描

#### 硬编码候选

- 刻意不变量：双锁、紧急开关绕过热重载的裸读、fail-close 毕业门，不应被当普通魔法数“优化”。
- 风险候选：使命/安全约束只散落在注释、过期 OKR、prompt 或脚本常量中，缺少显式契约与机器断言。
- 待 L8 证实：哪些阈值/路径/时区/source 白名单是预注册不变量，哪些是临时补丁或漂移副本。

#### 脏设计候选

- 成功口径混装：净期望、胜率、样本数、服务活性、推送生成、经济 PASS 被混为一谈。
- 归因混装：用 EXT 尾部或整体组合为正宣称 DA edge；用 rolling 覆盖 OFFICIAL。
- 生命周期混装：KILLED 当停采、OBSERVING 当必须每日调度、record-only 当拦截门。

#### 死物候选

- 过期 OKR/旧 pending/旧终裁仍被 prompt、调度或报表当现行权威。
- 终态实验仍占用新裁决/开发注意力；write-only 指标或无人消费队列仍被当能力。
- 历史证据不是死物；不得因清理删除。具体死代码/孤儿调度须 L6/L8 六面核查。

#### 架构腐化候选

- 亏损后默认“再加一个门/影子/agent 流程”，而不是证明净期望或做减法。
- 平行 SSOT、平行判分器、平行调度账本、治理规则在 prompt/YAML/文档中复制漂移。
- 临时并行期永久化；测量反客为主变成决策；复杂度增长没有净期望证据支撑。

### 1.6 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V0-1 | 当前有效 env/config/运行进程是否逐字满足四锁与 REAL 授权 | L4/L5/L8 | 本轮不读 env/源码；后续层用运行事实核验 |
| V0-2 | 五槽是否被永久仪表/终态采集/非五槽开发实际扩张 | L6 | 后续核注册表、调度与消费方，不凭计数断言 |
| V0-3 | 不可变约束是否有机器断言，还是仅治理文本 | L4/L7/L8 | 代码层证实；设计层先确认应有哪些不变量 |
| V0-4 | prompt/报表/旧文档是否仍传播过期使命或旧 KR | L5/L6 | 后续按权威时效核对，不静默改写历史 |

### 1.7 本层出口建议

若用户接受 §1.2 使命陈述与 §1.3 不可变约束，建议 L0 判：

**PASS_WITH_RISKS**

风险接受条件：

- V0-1～V0-4 不阻塞设计进入 L1，但必须在对应层核验；
- 任何后续层若反证 I0-1～I0-8，退回 L0 重裁；
- 本层不授权任何代码/config/cron/DB/prompt 修改、重启、交易、推送或退役。

### 1.8 用户裁决（2026-12-29）

用户回复：「确认，授权，对所有的模块分析」。

本轮解释：

- L0 使命陈述与 I0-1～I0-8 确认通过，判 **PASS_WITH_RISKS**。
- “授权”解释为允许对全仓模块做**只读架构分析**，覆盖所有模块/目录/外部生产入口。
- 不解释为实施授权：不改代码/config/cron/DB/prompt，不重启、不下单、不推送、不退役、不改判据。
- 仍遵守一次一层；当前进入 L1，不直接跳入代码细节。

## 2. L1 · 领域边界与权威源（已确认）

### 2.1 证据边界

本轮只读：治理文档、架构 DEB、模块目录名清单。未打开模块源码，未读 env/密钥，未运行服务/测试/券商/模型。

目录清单用于结构归类，不证明模块现役、可达、无绕过或无死代码。模块状态分三级：

- **G**：治理/近期 DEB 明确约束或命名链路。
- **D**：目录名/架构文档推断。
- **V**：待后续层用入口、消费方、运行事实或源码证实。

### 2.2 候选领域划分

| 领域 | 职责 | 主要目录/入口 | 权威源候选 | 禁止事项 |
|---|---|---|---|---|
| D1 行情与数据供给 | 报价、日 K、新鲜度、额度、备用源 | `app/data`、`app/data/providers` | market data router / provider 契约 | 研究/执行不得各自造平行报价权威 |
| D2 事件/新闻/催化供给 | 事件、催化、新闻输入与质量标记 | `app/catalyst`、`app/event_stream`、`app/news_v2` | 事件/催化供给契约；news_v2 退役状态以治理为准 | 空/错/降级不得冒充有效事件 |
| D3 研究与候选生成 | DA/UE/EXT、LLM 分析、计划、推荐、辩论 | `app/llm`、`app/plan`、`app/agents`、`app/recommendations`、`ops/hermes/da_main_carrier.py`、仓外 DA skill、UE/EXT scripts | 规范化 Instruction + admission 契约 | 研究不得直接下单；prompt 字段无消费方不得进契约 |
| D4 信号/因子/回测研究 | 信号、因子、策略、回测、分析 | `app/signals`、`app/factors`、`app/backtest`、`app/analysis`、`app/analytics`、`app/strategy`、`app/us_pipeline` | 研究产物/判分脚本；历史 cohort 口径 | 研究读数不得静默变成生产门 |
| D5 指令与准入 | 指令生成、桥接、admission、sizing | `app/playbook` 的 instruction/bridge/db admission、`app/decision` | Playbook admission + sizing SSOT | 不得 raw SQL 绕过 admission；size_hint 不得冒充真 sizing |
| D6 执行与券商路由 | 唯一执行口、DualBroker、订单提交、仲裁/锁 | `app/playbook/playbook_service`、`app/execution`、`app/pipeline/order_executor` 白名单、`app/coordinator`、`app/web_dashboard/order` | Playbook → DualBroker；order_executor 白名单是执行底线 | 研究/看板/脚本不得绕过唯一执行口 |
| D7 持仓/退出/恢复 | Playbook/遗留/手动仓退出、exit intent/legs、恢复 | `app/playbook` exit flows、`app/pipeline/position_monitor`、`app/risk/position_exit_monitor`、`app/risk/exit_rules`、`app/positions`、`app/lifecycle`、`app/core/position_sync` | owner_strategy/source_type + durable exit ledger + broker 对账 | 旧组合层不得平 Playbook 自管仓；共享退出设施不可误删 |
| D8 风控与资本安全 | 四锁、熔断、水位、日亏、急停、报价新鲜度 | `app/risk`、`app/playbook` risk gates、执行底线 | 四锁 + 六层熔断地图 + fail-close 毕业门 | 不得造平行熔断层；record-only 不得冒充拦截 |
| D9 账务/对账/持久账本 | trade records、open positions、快照、价格/费用账本 | `app/storage`、`app/playbook/db/price_ledger`、`app/core/position_sync`、`app/web_dashboard/live_ledger`、data DBs | broker 真值 + 内部 durable 账本分工；快照是证据不是随意覆盖权威 | 不得用陈旧内存/坏行伪造当前仓位；未知费用不补零 |
| D10 测量/复盘/影子/判分 | 日报/周报、审计、影子注册、OKR/判据结算 | `app/review`、`app/metrics`、`app/reports`、`app/playbook/shadow_registry`、`app/evolution`、`app/harness`、审计/结算 scripts | shadow_registry + ADJUDICATED-CRITERIA + 确定性判分器 | LLM 不得替代最终裁决；不得新建第二套判分器/注册表 |
| D11 通知/交付 | PushHub、去重、聚合、回执、legacy notifier | `app/push`、`app/notifier`、Hermes receipts、报表投递 | `app/push/` hub；默认无料不推 | 新增不得直连 notifier/webhook；生成≠送达 |
| D12 运行宿主/配置/基础设施 | scheduler、main、config治理、诊断、共享工具、测试门禁 | `app/core`、`app/config_mgmt`、`app/diagnostics`、`app/observability`、`app/shared`、`app/utils`、`ops`、`scripts`、`tests`、`config`、`docs` | AGENT/handoff/宪章/判据字典；unified_config；systemd/cron/Hermes 分工 | scheduler 不得嵌策略权威；共享工具不得藏领域决策；archive 必须零 import |

### 2.3 全 app 目录归属清单

| 目录 | 候选领域 | 状态证据 | 边界备注 |
|---|---|---|---|
| `app/agents/debate`、`app/agents/voting` | D3/D10 | V | 多角色辩论/投票只应离线研究或复盘，不得进实时关键路径 |
| `app/analysis` | D4/D10 | V | 研究分析或测量分析，待核消费方 |
| `app/analytics` | D10 | V | 测量分析候选，不得替代确定性判分 |
| `app/backtest` | D4 | V | 离线回测，不得直接生产行为 |
| `app/catalyst/sources` | D2 | G | 事件/催化供给，近期 source quality 审计涉及 |
| `app/config_mgmt` | D12 | G | ConfigValidator/ConfigAudit/热重载治理；隐性消费面须核 |
| `app/coordinator` | D6 | G | 执行仲裁/锁候选，不得成为第二执行权威 |
| `app/core` | D12/D7/D9 | G | scheduler 宿主、position_sync、housekeeping；scan_loop 寄宿不可整体 gate |
| `app/data/providers` | D1 | G | 行情/日 K 供给与 quota/freshness |
| `app/decision` | D5/D3 | V | 名称指向决策，需核是否指令/准入或研究决策 |
| `app/diagnostics` | D12 | V | 诊断，不应承担交易决策 |
| `app/event_stream/sources` | D2 | G | 事件流供给，需区分 EVENT/TECHNICAL/UNKNOWN |
| `app/evolution` | D10/F | V | 若含自动改参/演进，必须 fail-closed + 用户裁；不得 LLM 自动改参 |
| `app/execution` | D6 | G | DualBroker/券商路由底线 |
| `app/factors` | D4/D10 | G | 因子统计/研究，近期 factor horizon 分层涉及 |
| `app/harness` | D10/D12 | V | 评估/测试 harness 候选，需核是否生产可达 |
| `app/lifecycle` | D7/D6 | V | 名称指向订单/退出生命周期，需核 durable intent/legs 归属 |
| `app/llm/features`、`app/llm/prompts` | D3 | G | LLM 路由/prompt；字段消费方登记制适用 |
| `app/metrics` | D10 | V | 测量指标，不得静默 gating |
| `app/news_v2` | F/D2 | G | 架构文档标退役；保留不等于现役，删除需六面 |
| `app/notifier` | D11 | G | legacy 通知；新增必须走 push hub，存量旁路不顺手迁 |
| `app/observability` | D12/D10 | V | 观测/活性，不得冒充业务健康 |
| `app/pipeline/stages` | D6/D7/F | G | 旧主管线冻结新仓；共享退出/价格/对账设施保留 |
| `app/plan/analysts` | D3 | V | LLM 计划/分析候选，只应供给 |
| `app/playbook/pipeline_parts` | D5/D6/D7/D8/D10 | G | 核心 Playbook，但混有 shadow_registry 等治理载体，需防 god module |
| `app/positions` | D7/D9 | V | 持仓状态候选，需核与 open_positions/broker 关系 |
| `app/push` | D11 | G | 新增推送权威 hub |
| `app/recommendations` | D3/D11 | V | 推荐输出候选，需核是否只读展示或写指令 |
| `app/reports` | D10/D11 | G | 报表生成/投递；生成≠送达 |
| `app/review` | D10 | G | 复盘/判分/结算，不得自动改参 |
| `app/risk/exit_rules` | D8/D7 | G | 风控与退出规则；六层熔断正交，禁平行层 |
| `app/shared` | D12 | V | 共享基础设施，不得藏领域权威 |
| `app/signals` | D4 | V | 信号研究候选，需核是否仍供旧主管线 |
| `app/storage` | D9/D12 | V | 持久化基础，需核 DB 路由与写方 |
| `app/strategy/pure` | D4/F | V | 策略研究/旧策略候选，需核现役与禁用边界 |
| `app/us_pipeline` | F/D4 | V | 旧美股管线候选，需核与 app/pipeline 关系 |
| `app/utils` | D12 | V | 工具，不得藏业务阈值/决策 |
| `app/web_dashboard/order/routes/static/templates` | D11/D6 | G | 人工界面；手动操作也必须经执行/风控权威 |

非 app 模块边界：

- `scripts/`：不按文件名归域，必须按入口/消费方分为供给、审计、结算、启动/不变量、推送、归档候选；L5/L6 核调度面。
- `ops/hermes/`：carrier/runbook 编排，不是策略权威；生产 DA 真路径在仓外 skill，需单独核版本与桥接。
- `ops/audit/`：审计支撑，不得替代判据字典。
- `config/`：配置值权威候选；历史注释/备份不是现行裁决。
- `tests/`：契约与棘轮门禁，不是生产行为授权。
- `docs/`：治理/决策/历史证据；同功能最多一份 active，历史不静默改写。
- `data/`、`logs/`、`results/`、`code_analysis_results/`、`obsidian_vault/`：运行产物/知识输出，不是策略或判据权威。
- `.agents/`、`.claude/`、`.qoder/`、`.hermes/`：agent/harness 配置候选；只有被生产调度明确接线时才构成运行消费面。
- `.github/`：CI/门禁接线候选，不是生产策略权威；实际触发与消费面留 L5/L6。
- `node_modules/`、`.pytest_cache/`、`.ruff_cache/`、`__pycache__/`：依赖/工具缓存，不是领域模块；不得凭“非业务”直接删除，需核构建/工具消费。
- `scripts/archive/`、`config/backups/`、生产 `.bak`：历史/备份候选；archive 必须零 import，删除/退役需六面。

### 2.4 权威源候选表

| 信息类型 | 权威源候选 | 不得成为平行权威 |
|---|---|---|
| 系统规矩/运维红线 | `AGENT.md` | 旧记忆、prompt 副本、历史 handoff 条目 |
| 当前执行队列 | `handoff.md` 顶部现役队列 | 旧日期条目中的 pending/下一步 |
| 已终裁判据 | `docs/ADJUDICATED-CRITERIA.md` + 对应 DEB/RFC | OKR 叙事、脚本临时阈值、报表文案 |
| 影子生命周期 | `app/playbook/shadow_registry.py` 实载 | cron 是否存在、KILLED 字面、latest.json 刷新 |
| 全局配置值 | `config/unified_config.yaml` + config_mgmt 校验 | YAML 长注释、备份、prompt 中的配置副本 |
| 环境路由 | `AUTO_TRADE_ACCOUNT`；`TRADE_ENV` 仅历史 DB 路由语义 | 多套 env flag 各自解释 |
| 唯一执行 | Playbook → DualBroker；order_executor 白名单底线 | 研究脚本/看板/旧管线直接 broker |
| 持仓归属 | owner_strategy/source_type + durable ledger + broker 对账 | 陈旧内存仓、坏历史行、单一快照随意覆盖 |
| 退出规则 | legacy/playbook/shadow 各自规则文件，不得混读 | 同名规则跨文件默认值互借 |
| 推送 | `app/push/` hub + receipt | 直连 notifier/webhook、生成态去重 |
| 判分/结算 | 确定性判分器 + 注册表 + 判据字典 | LLM 重算、第二套证据工厂 |
| 调度分工 | service scheduler / cron / Hermes / systemd 各守其界 | 健康时双业务执行器、临时并行永久化 |

### 2.5 允许/禁止依赖候选

允许：

1. 研究/供给 → 规范化 Instruction → admission → Playbook 执行。
2. 风控/资本安全 →  veto 执行；全局风险含所有臂，基线分配可隔离。
3. 退出/恢复 → owner-aware 路由；Playbook 自管仓与遗留/手动仓分治。
4. 测量/复盘 → 只读账本/产物/回执；输出判分/待裁/报表。
5. 通知 → 消费 outbox/receipt；默认静默，状态变化才推。
6. 看板/手动 → 经同一执行/风控权威，不得直接伪造账本。
7. 调度宿主 → 承载循环与 housekeeping；独立 watchdog 检查活性/回执。

禁止：

1. 研究模块直接调用 broker 或 raw SQL 写指令绕过 admission。
2. 执行内核理解 prompt/研究细节或依赖长 LLM 分析。
3. 测量字段/record-only 影子静默接入决策门。
4. 旧组合退出层平 Playbook 自管仓。
5. 新增推送绕过 push hub。
6. 以 KILLED/禁用/旧为由直接停采/删模块，不做六面零引用。
7. 在 prompt/YAML/文档复制治理判据形成第二权威。
8. scheduler/共享工具/utils 中隐藏策略阈值或领域决策。

### 2.6 边界取舍

1. **多研究源 vs 单执行口**：允许 DA/UE/EXT/事件/因子多源供给，但必须收口到 admission + Playbook。
2. **共享风控 vs 分臂预算**：全局账户风险必须含所有臂；DA/EXT/X1 基线配额隔离不能绕过全局安全。
3. **共享退出设施 vs 所有权分治**：价格/退出屏障/对账共享，但平仓路由必须 owner-aware。
4. **离线 LLM vs 实时确定性**：LLM 只服务供给/复盘；实时关键路径不依赖长 prompt/多角色辩论。
5. **单宿主 vs 独立兜底**：保留 scan_loop 寄宿与 service 循环；独立系统层只做活性/回执/故障兜底，不健康时双跑业务。
6. **配置集中 vs 紧急 bypass**：常规配置走 unified_config/hot reload；紧急开关裸读是刻意例外，不得泛化。

### 2.7 四类隐患：L1 设计级扫描

#### 硬编码候选

- 刻意：主管线双锁、source_type 白名单、紧急开关裸读、fail-close 底线。
- 风险：DB 路径、env 解释、调度间隔、退出规则默认值、source/owner 字符串散落在多模块。
- 待核：哪些是领域契约常量，哪些是临时魔法值；L3/L8 证实。

#### 脏设计候选

- `app/playbook` 同时承载执行、退出、风控、影子注册/历史，存在 god module 风险。
- `app/pipeline/order_executor` 既冻结新仓又服务共享退出/紧急平仓，职责边界必须显式。
- `app/core` scheduler 寄宿 housekeeping、复盘、快照、心跳，容易被误当纯策略循环。
- 研究/测量/通知/看板若直接写指令或账本，会破坏单执行口与单账本权威。

#### 死物候选

- `app/news_v2` 治理文档标退役；ORB 停用保留；`app/agents/debate/voting`、`app/evolution`、`app/harness`、`app/us_pipeline`、`app/strategy` 等待核现役。
- `scripts/archive`、`config/backups`、生产 `.bak`、旧 carrier/prompt 副本是历史/备份候选。
- 旧≠死；禁用≠可删；KILLED≠停采。具体退役必须 L6/L8 六面零引用。

#### 架构腐化候选

- 平行管线：Playbook、旧 pipeline、us_pipeline、研究脚本若各自解释执行/持仓/判分。
- 平行 SSOT：config 注释、prompt、docs、registry、判分脚本复制裁决。
- 生命周期混淆：裁决态、采集态、调度态、消费态混用。
- 外部 DA skill 与仓内桥接版本漂移；Hermes prompt 复制过期治理。
- 推送旁路、看板直写、测量 gating 化。

### 2.8 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V1-1 | 各 app 目录实际 import/入口/现役状态 | L5/L8 | 本轮只按目录名归类，不宣称现役 |
| V1-2 | 是否存在绕过 admission/Playbook 的写方或 broker 调用 | L2/L8 | 若证实，退回 L1 重裁执行权威 |
| V1-3 | broker/内部账本/快照/内存仓的权威优先级与恢复路径 | L2/L3/L4 | L2 状态机细化 |
| V1-4 | scripts/cron/Hermes/systemd/hooks 的真实消费面 | L5/L6 | 六面审计前置，不凭文件名删 |
| V1-5 | 仓外 DA skill 与仓内 bridge 的版本/契约一致性 | L5/L8 | 后续核生产真路径 |
| V1-6 | shadow_registry 与 docs/config/prompt 是否漂移 | L6 | 后续核注册表实载与权威指针 |

### 2.9 讨论前补强：职责边界、授权边界与已知例外

本节只修正设计表述，不打开源码，不把历史审计发现冒充本轮新实证。

1. **领域是职责/写权边界，不是目录一一对应。** 一个目录可承载多个领域载体，但每类写操作必须有单一 owner；物理拆分留到 L7。`app/playbook` 内的 shadow_registry 属 D10 治理载体，不因住在 playbook 目录就获得执行权。
2. **权威源分三类，不得互相替代。** 治理权威＝AGENT/handoff 顶部/宪章/判据字典/现役 DEB/RFC；运行时事实权威＝券商回执、durable 账本、有效 config/env、注册表实载；证据权威＝带时间窗/source/cohort/口径的产物与确定性判分。文档不能覆盖运行事实，运行正常也不能改写治理红线。
3. **多研究源 ≠ 多执行授权。** 当前 DA 继续 SIM 基线，EXT 走 RFC-220 前瞻；UE 按 C18 只保留 scan/score/`--da-feed` 供料，不得恢复 inject/直接打单腿。ORB 已停用；`order_executor` 白名单中的历史字样是防线/兼容事实，不是新仓授权。
4. **`order_executor` 的定位是共享退出/紧急平仓 substrate + source_type 底线，不是第二新仓入口。** 新仓唯一链路仍是规范化 Instruction → admission → Playbook → DualBroker；遗留/手动仓退出与紧急平仓保留，但不得反向复活旧主管线新仓。
5. **broker/内部账本/快照/内存仓不是简单“谁永远最大”。** 券商真值、内部 durable 执行/退出账本、快照证据、内存缓存各有职责；冲突优先级、恢复与未知态锁定留 L2/L3/L4 细化。12-29 REAL MU 修复只证明可信快照可修正 open_positions 投影，不证明可伪造 trade_records 或覆盖历史。

已登记边界例外/风险（来自既有文档，本轮未重新源码证实）：

| ID | 已知事实/风险 | L1 设计立场 | 后续层 |
|---|---|---|---|
| E1-1 | 全链审计 W01/RFC-157 登记 `position_sync` 的 OVER_LIMIT_TRIM 潜伏裸 place_order，对账组件藏执行权 | 目标上对账不得拥有独立执行权威；任何减仓须 owner-aware 收口。当前不搬/不删/不改门 | L2/L4/L7/L8 |
| E1-2 | 熔断地图登记“当日亏损事实六套权威并存” | 承认账户/策略/标的/流程分层可能正交，但事实口径与写权必须显式；不得在本层机械合并 | L3/L4 |
| E1-3 | `app/playbook/risk_circuit_breaker.py` 名如熔断实为 record-only | 归 D10 测量，不得因名字当 D8 拦截权威 | L3/L7/L8 |
| E1-4 | `app/playbook` 混执行/退出/风控/影子注册；`app/core` 混调度/housekeeping/对账；旧 pipeline 冻结新仓但保留共享设施 | 先确认职责与写权，再谈物理拆分；不得因 god module 风险误删安全寄宿 | L5/L7 |

### 2.10 本层出口建议

若用户接受 §2.2～§2.5 的领域划分、权威源与允许/禁止依赖，以及 §2.9 的授权边界/已知例外，建议 L1 判：

**PASS_WITH_RISKS**

风险接受条件：

- V1-1～V1-6 与 E1-1～E1-4 不阻塞进入 L2，但必须在对应层核验；
- 若后续证实存在绕过唯一执行口/平行账本/测量 gating，或 E1 例外无法被上层契约容纳，退回 L1；
- 本轮不授权任何模块删除、停采、重构、配置修改或重启。

待用户裁决：确认 L1，或修改领域边界/权威源后继续停在 L1。

### 2.11 用户裁决（2026-12-29）

用户回复：「确认」。

- L1 领域划分、权威源、允许/禁止依赖、边界取舍与 E1-1～E1-4 已知例外确认通过，判 **PASS_WITH_RISKS**。
- V1-1～V1-6 挂起到对应层核验；若后续反证唯一执行口/权威源/测量只读边界，退回 L1。
- 本确认不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役或发布。
- 当前进入 L2，不直接跳入代码细节。

## 3. L2 · 业务生命周期与状态机（已确认）

### 3.1 证据边界

本轮只读治理、决策与既有审计文档；未打开 `app/`、`scripts/`、`tests/` 源码，未读 `.env`/密钥，未运行服务、测试、券商或模型调用。

状态名与转移规则来自既有文档，用于设计核对，不证明当前实现枚举、守卫或部署状态逐字一致：

- **G**：近期 RFC/DEB/ADR 明确批准、实施或登记的状态契约。
- **D**：架构/账本/控制循环文档推断的生命周期语义。
- **V**：必须靠源码、运行事实或自然样本证实；本轮只登记，不展开代码细节。

主要依据：

- `RFC-223` + `DEB-20261208-rfc223-phase0-owner-reconciliation`：owner SSOT、owner-aware 退出、FLAT_ALL/ACB 语义分裂、SIM 新仓继续裁决。
- `RFC-224`：DA 常规新仓 RTH 相位门，fail-close，`force=True` 不绕过；不得 gate `scan_loop`/退出/EXT。
- `RFC-227` / `RFC-228`：退出 intent ACK、身份核验、durable-before-ACK、外部平仓落账路径与引擎机制分维。
- `DEB-20261216-end-to-end-control-and-evidence`：submitted≠filled≠fully_flat、pause≠kill、generated≠delivered、多腿账务与控制回执。
- `DEB-20261218-fcx-partial-booking-and-admission-review`：部分减仓身份恢复、CAS、拒绝复盘可见性。
- `DEB-20261217-ext-premarket-flow-and-sim-review` + `RFC-220`：EXT 盘前 SIM 车道、独立提交点、后置 admission 留痕、前瞻 cohort。
- `ADR-023` + `RFC-20261228-sim` §§18–19：patient exit 状态机与 D0 真实 SIM canary。
- `DEB-20261120-mu-exit-protection-and-state-hygiene`：跨仓陈旧状态、死字段/死写路径、配置宣称与实际不符。
- `DEB-20261229-full-chain-and-records-review` §§6–7：REAL 快照回灌、持久归属排除、CB 活性与净额披露。
- `docs/LEDGER-CALIBER.md`：两本账权威；其中旧费用补零公式与后续未知费用语义存在漂移，登记为 L3 风险，不作为当前安全口径。

跨层挂起：数据字段/口径细节归 L3；失败/恢复/未知态重发归 L4；调度/进程/资源归 L5；实验槽/退役归 L6；模块接口归 L7；源码与自然验收归 L8。

### 3.2 生命周期泳道总图

```text
D1/D2 供给 + D3/D4 研究
        ↓ 规范化候选
S1 Instruction 生成
        ↓
S2 Admission / Sizing
        ↓ 仅授权车道
S3 Execution attempt / Order submit
        ↓ 券商成交事实
S4 Position creation / adoption / owner routing
        ↓
S5 Exit intent / legs
        ↓ 身份核验 + durable 落账
S6 Booking / ACK / settlement
        ↓ 只读消费为主
S7 Measurement / review / shadow / scoring

D8 风控：贯穿 S2/S3/S5 的 veto 与资本安全，不拥有研究/测量权威。
S8 Control / emergency：请求 → 持久化 → 执行端消费 → 券商核验；不等于业务成交态。
D11 通知：消费 outbox/receipt；生成≠送达。
D12 宿主：承载循环/housekeeping/对账，不隐藏策略状态权威。
```

| 泳道 | 起点 → 终点 | 状态写权候选 | 终态/收口条件 | 禁止混装 |
|---|---|---|---|---|
| S1 研究→指令 | 候选/计划 → 规范化 Instruction | D3 供给，D5 指令落库 | 指令创建、跳过或作废均有原因 | 研究产物不得直接等于下单授权 |
| S2 准入/仓位 | Instruction → admitted/rejected/skipped | D5 admission + sizing | 拒绝/跳过必须可复盘；真实 sizing 与 size_hint 分离 | 后置留痕不得冒充前置准入 |
| S3 执行尝试 | 准入通过 → submitted/filled/partial/rejected/cancelled/unknown | D6 执行口 + durable attempt | 成交事实以券商回报为准；unknown 锁定待对账 | submitted≠filled；unknown 不得盲重发 |
| S4 持仓/归属 | 成交/补录 → open/partial/closed/tombstone/unknown | D7/D9 owner-aware 路由 | broker 真值 + durable 账本 + 快照证据分工 | 内存陈旧仓/字符串标签不得覆盖 SSOT |
| S5 退出意图/腿 | exit decision → intent/legs terminal | D7 durable exit ledger | FILLED_UNBOOKED 必须可收口，不得永久冻结标的 | 最新委托不得替代多腿累计事实 |
| S6 落账/ACK/结算 | 成交腿 → trade_records 已实现 → ACK | D9 账务写权 | 身份核验 + durable-before-ACK + 不重复落账 | instruction.pnl 快照不得替代 realized SSOT |
| S7 测量/复盘/影子 | 账本/产物 → 判分/待裁/报表 | D10 只读为主 | INSUFFICIENT/OBSERVE/PASS_TO_USER/FAIL/KILLED 等裁决态 | 测量不得静默 gating；KILLED≠自动停采 |
| S8 控制/急停 | 请求 → persisted/consumed/verified | D8/D12 控制面 | fully_flat 须最终券商核验；pause/kill 分列 | 请求成功≠持久化成功≠执行端消费≠全平 |

### 3.3 状态所有权与关键转移

#### 3.3.1 Instruction 是多轴状态，不是单一 status

设计必须分离：

- `execution_state`：指令生命周期/执行态，例如 PENDING。
- `triggered`：是否满足触发条件。
- `executed`：是否发生执行/回填。
- `outcome`：win/loss/void/holding/already_held/closed 等结算或占位语义。
- `skip_reason` / admission：拒绝、跳过、相位、预算、费用地板等原因。
- `pnl`：结算时点快照，不是权威已实现盈亏。

已知脏态风险：终态作废但 `execution_state` 仍 PENDING 的僵尸指令；陈旧 PENDING 误导监控；占位行污染 count；`updated_at` 被 tracking 每轮覆盖，不能当事件时刻。时序结论应使用首插时间、带时区事件日志与订单/成交身份交叉。

拒绝/跳过必须进入复盘可见面；RIVN 类 admission 拒绝不得因最终 direction=SKIP 而从计划/指令复盘漏报。EXT-only 同票持仓不得回填成 DA `executed`；既有 Fix C 已登记该归因修复，自然验收仍属后续观察。

#### 3.3.2 入场相位与授权车道

1. **DA 常规新仓**：仅 RTH 经 Playbook auto-execute。RFC-224 相位门已实施部署；非 RTH 结构化跳过；相位读取异常 fail-close；`force=True` 不得成为生产绕过后门。该门不得全局 gate `scan_loop`、退出监控、EXT executor 或 LIVE 既有硬闸。
2. **EXT 盘前**：RFC-220 已签批实施的 SIM-only 前瞻车道，判据 cohort ≥2026-12-08；盘后新开仓 R1 暂停保持，退出不暂停。EXT 有独立券商提交点、专属帽/锁/attempt marker，主链 admission 在成交后只留痕。
3. **EXT 边界解释（须用户确认）**：EXT 是既有已批准 SIM 例外，不是第二套交易系统或新执行权威；逻辑策略归属与物理提交点分离。目标上仍须受同一治理、全局风险、账本与退出权威约束。当前已知缺口：EXT/RTH 最终提交前急停消费、系统开关跨进程语义未证实/未做，挂 V2-4。若用户不接受该例外解释，退回 L1 重裁唯一执行口，不在 L2 静默绕过。
4. **执行白名单**：近期全链 DEB 登记实际新仓放行来源为 PLAYBOOK_SIM/LIVE；AGENT 中 ORB_ENGINE 历史字样是防线/兼容事实，不得据此扩白名单或复活旧新仓。

#### 3.3.3 Execution attempt / order 状态

候选规范转移（不新增生产枚举）：

```text
admitted → attempt_persisted → submitted/accepted
submitted → filled | partial_filled | rejected | cancelled | unknown
partial_filled → remaining_managed / residual_order_resolved
unknown → reconcile_pending → verified_terminal | still_unknown
filled → booking_pending → booked
```

不变量：

- 跨进程标的锁、持久 attempt/idempotency、当日委托对账先于重复提交。
- 提交成功只是受理/提交事实，不是成交；零成交、部分成交、拒单、撤单、未知分列。
- 未知态不得盲目自动重发；须按账户、标的、订单身份、attempt marker 与券商事实对账。
- `entry_booking_outbox` 类持久缝用于成交后落账收口；未结 outbox 不得被当作已结算。

#### 3.3.4 Position / owner / adoption 状态

Owner 判定 SSOT（RFC-223 Phase 0）：

```text
trade_records.source_type ∈ {PLAYBOOK_SIM, PLAYBOOK_LIVE}
∧ decision_id 非空
∧ 未平
∧ closed-twin 排除
```

`owner_strategy` 字符串不是权威。12-29 MU 修复用持久化 owner/source 排除先于旧“当前未平”查询，防止刚平 Playbook 仓被陈旧内存仓重新送入 legacy 组合平仓；这是保守排除护栏，不替代完整 owner SSOT，也不证明墓碑宽限契约已实施。

| Owner 类 | 判定要点 | 风险计量 | 平仓路由 |
|---|---|---|---|
| 已同步 Playbook | SSOT 命中 | 应计入账户/组合计量 | 仅 Playbook exit_engine；legacy 全路径零调用 |
| 新入场 pending | 委托已受理未成交，PositionSync 未入库 | 不得当 legacy managed | 不得误路由 |
| 补录孤儿 | PositionSync 采用记录 + 当日委托/身份匹配 | 补录即归 Playbook | Playbook |
| 手动 REAL/MANUAL | 券商快照非零且无当日委托匹配 | 账户级应可见；新鲜度告警 | 用户手动；系统不自动动作 |
| legacy | is_strategy_managed ∧ ¬is_protected ∧ 非 Playbook | managed 视图 | legacy 退出链 |
| 刚平墓碑 | Playbook 已平但内存/投影未清 | 不应重入 managed | 不重复平仓；宽限契约仍候选 |

数量与身份守恒必须区分四个量：原始成交、当前余量、历史已记账减仓、最终意图累计实成。已闭仓行不得当作余仓反推。部分减仓恢复只接受严格身份：入场 broker order id 完全一致、旧式 entry_time 完全一致、或有证明的 PositionSync adoption；不得放宽为近似时间匹配。CAS 必须同时恢复 remaining quantity 与入场身份，owner/strategy 标签不得顺手改写。

#### 3.3.5 Exit intent / legs / ACK 状态

候选规范转移：

```text
exit_decision → intent_persisted → legs_submitted
legs_submitted → leg_terminal(s)
leg_terminal(s) → filled_unbooked | booked | failed | unknown
filled_unbooked → identity_verified → durable_booking/annotation → acknowledged/booked
identity_unverified → reconcile_pending（不得重复落账/盲重发）
```

关键契约：

- durable intent/legs 先于外部副作用与 ACK；legs 未终态不得释放保护或宣告收口。
- `FILLED_UNBOOKED` 是待收口异常态，不得永久阻塞同标的后续退出；unsettled-leg 守卫应阻断释放并告警，而不是静默冻结。
- RFC-227：仅身份核验通过后补 ACK；订单号/身份锚优先于时间锚；`confirmed_at=now` 是观测时刻，不是成交事件时刻；不重复落账。
- RFC-228：外部对账落账路径与引擎出场机制是两个维度；机制另记 metadata，不改写 `exit_reason`，避免静默改变已裁 cohort；标注 durable-before-ACK；未知费用继续未知。
- 多腿账务必须逐腿匹配账户、交易、intent、订单、数量与价款；不得只取最新委托当全部成交。缺证据时待对账，禁止猜价、清 marker、重复发单。

#### 3.3.6 Patient exit / D0 canary 状态

ADR-023 patient exit：

```text
DEAD_SIGNAL_EXIT + 浅水区 → armed
armed → fill | stop | eod | expire
expire → tombstone（防跨日重新 arm）
```

状态持久化于交易 metadata，重启可恢复；等待腿跳过正常规则链是设计意图，但 SL 灾难硬兜底优先级不变。跨仓陈旧状态不得恢复；早于本仓入场的存储态应整条丢弃。

D0 当前是已实施部署的真实 SIM canary，不是纯影子：

- 分配发生在实际 `DEAD_SIGNAL_EXIT → W_WEEK` 60 分钟豁免时点，不在入场时，不按终局选臂。
- 按 `trade_id` 确定性 50/50；治疗臂交还现有 patient arm，对照臂保持 W_WEEK。
- RFC-225 对 D0 治疗臂硬跳过，避免叠加第二个退出变量；其他实验结算/审计排除 D0 assignment。
- 最新文档自然样本仍为 0 / INSUFFICIENT；样本门 ≥30 assignments、≥20 ET 日、≥95% 覆盖，最迟 2027-09-30；不追样、不改阈值、不自动转正。
- 普通影子/record-only 不得写生产消费的 `patient_exit` 等 meta；D0 真实治疗写 meta 是已批准例外，不得泛化为影子可改生产行为。
- D0 五槽归属、record-only→真实 canary 的设计转向与授权 framing 仍待治理裁决，归 L6；本轮不实施、不扩样、不接 REAL。

#### 3.3.7 Control / emergency 状态_truth

必须分离四组事实：

1. **请求 vs 持久化**：写开关/急停文件成功与否，写后回读/删后确认。
2. **持久化 vs 消费**：每个执行端是否在最终提交前读取并执行；系统开关跨进程语义未证实。
3. **提交 vs 成交 vs 全平**：submitted≠filled≠fully_flat；fully_flat 须同账户最新券商仓位与相关未终态订单核验。
4. **生成 vs 送达**：通知 requested_async≠通道确认≠人工处置。

急停设计态应为 `ACTIVE / CLEAR / UNKNOWN`；UNKNOWN fail-close 拒新仓，不拒退出。pause≠kill switch；旧系统开关不得静默改成全局写控制。批次 1 控制回执已部署，但真实券商紧急端到端、token、90 日前 GTC 等仍未验证。

账户风险语义当前分裂必须显式承认：FLAT_ALL 触发不停新仓；SIM ACB 5% 与 FLAT_ALL 3% 并存；峰值回撤与日已实现亏损不得合并字段。用户 12-08 裁决 SIM 新仓继续、数据积累优先，不等于批准自动全平、REAL 接线或风险放宽。RFC-223 Phase 1 项 3/4/5（计量/执行分离、墓碑宽限、REAL 新鲜度）仍候选。

#### 3.3.8 Environment / mode 状态

`AUTO_TRADE_ACCOUNT=sim|real` 是账户路由语义；`TRADE_ENV` 仅历史 DB 路由语义；`ALLOW_REAL_TRADING=false` 是实盘授权锁。三者共存但缺少显式状态机与切换契约。手动 REAL 看板/紧急路径不得由自动 SIM 状态隐式代表。详细切换、失败回退、REAL 手动仓新鲜度归 L4/L5；本轮只确认不得隐式翻转环境或授权。

### 3.4 本层不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I2-1 | 研究/测量默认无下单权；执行必须经授权车道与风控 | 研究脚本/看板/测量字段直接 broker 或 gating |
| I2-2 | Instruction 多轴分离；`updated_at` 非事件时刻 | 僵尸 PENDING、占位行污染、tracking 时间当事件时间 |
| I2-3 | DA 常规新仓仅 RTH；相位异常 fail-close；force 不绕过 | 盘后复评 RTH 遗留指令；全局 gate scan_loop/退出 |
| I2-4 | EXT 是既有批准 SIM 例外，不是第二交易系统；后置 admission 不冒充前置 | EXT-only 回填 DA executed；EXT 绕过全局安全/账本 |
| I2-5 | submitted≠filled≠booked≠fully_flat；unknown 不盲重发 | 部分成交报全平；超时当空持仓；未知态重复提交 |
| I2-6 | durable attempt/intent/legs/annotation before ACK；身份核验才 ACK | UPDATE 未 commit 即 ACK；时间窗近似身份；重复落账 |
| I2-7 | owner SSOT 优先于字符串标签；未知 owner fail-close；刚平墓碑不重入 managed | owner_strategy 漂移；陈旧内存仓触发 legacy FLAT_ALL |
| I2-8 | 原始成交/当前余量/历史减仓/最终意图累计实成分列；部分身份严格 | 最新委托当全部成交；已闭仓当余仓；近似时间匹配 |
| I2-9 | 出场机制与外部落账路径分维；不改写已裁 cohort；未知费用不补零 | 改 exit_reason 污染人群；毛额冒充净额 |
| I2-10 | trade_records 是已实现 SSOT；instruction.pnl 是快照；净额仅费用已知 | SUM(instruction.pnl) 当 realized；费用未知填 0 |
| I2-11 | 测量/影子默认只读；D0 是已批准真实 canary 例外；不自动转正 | 影子写生产 meta；record-only 接闸门；KILLED 当停采 |
| I2-12 | patient/D0 状态持久化 + 墓碑防重 arm；跨仓陈旧状态不恢复 | 六月 trail_state 注入新仓；expire 后重新 arm |
| I2-13 | 控制回执分请求/持久化/消费/核验；pause≠kill；UNKNOWN 拒新不拒退 | 布尔返回被忽略；写失败报 ok；急停吞异常当 CLEAR |
| I2-14 | 环境路由与 REAL 授权不得隐式翻转；三态切换须显式契约 | TRADE_ENV/看板开关被当实盘授权；手动 REAL 与自动 SIM 混账 |

### 3.5 边界取舍

1. **单执行治理 vs 多物理提交点**：接受 EXT 既有已批准 SIM 例外，但必须共享治理/风险/账本/退出权威；若用户拒绝，回 L1 重裁，不在 L2 默认放行。
2. **共享风控 vs 分臂预算**：全局账户风险必须含所有臂；EXT 专属数量/金额帽与共享 SIM 预算正交，不能互相替代。当前最终提交前急停消费缺口登记，不宣称已闭合。
3. **共享退出设施 vs 所有权分治**：价格、退出屏障、对账可共享；平仓路由必须 owner-aware。legacy 组合层不得平 Playbook 自管仓。
4. **实时确定性 vs 离线 LLM**：实时关键路径不依赖长 prompt/多角色辩论；LLM 只服务供给/复盘。
5. **测量只读 vs 真实 canary**：D0 例外已批准实施，但五槽归属/设计转向仍待裁；不得把例外泛化成所有影子可写生产。
6. **安全 fail-close vs 数据积累**：SIM 新仓继续是用户裁决，不等于放宽 REAL、自动全平或未知态放行；拒新不拒退。
7. **历史证据 vs 当前权威**：旧费用公式、旧白名单字样、旧 OKR/旧 pending 不覆盖新裁决；文档漂移登记到 L3/L6，不静默改写历史。

### 3.6 四类隐患：L2 设计级扫描

#### 硬编码候选

- **刻意不变量**：RTH 相位门、fail-close、执行来源白名单、EXT 盘前窗/帽、RFC-220 cohort、patient 浅水/止损/截止、D0 50/50 与样本门。这些是预注册/安全契约，不得当普通魔法数“优化”。
- **风险候选**：状态字符串、owner 标签、DB 路径、调度间隔、超时、时区、默认退出参数散落多模块；配置宣称与实际消费不一致（如 `cost_buffer.enabled=False` 被忽略）。
- **待 L8**：哪些常量有单一权威与机器断言，哪些是临时补丁/漂移副本。

#### 脏设计候选

- 僵尸 PENDING、占位行、`updated_at` 当事件时刻。
- 陈旧内存墓碑/跨仓 trail_state 污染；刚平 Playbook 仓重入 managed。
- 指令账/成交账/退出账混装；instruction.pnl 快照冒充 realized；毛额冒充净额。
- 外部平仓机制与落账路径挤在同一列，污染已裁 cohort。
- EXT-only 持仓回填 DA executed；后置 admission 冒充前置准入。
- 测量 meta 污染生产 patient/D0 状态；CB 活性用事件日冒充计算活性。

#### 死物候选

- 死字段/未消费字段：`current_sl`、legacy TP 未监控、配置死键。
- 死写路径：trail_state 在 effective_atr>0 分支提前 return 后不可达（既有文档登记）。
- 陈旧状态库：drawdown_state.db legacy 日回撤表、trail_state.db 历史残留、同名旧退出库。
- 退役/停用候选：news_v2、ORB、旧主管线新仓、旧 carrier/prompt 副本、write-only 指标。
- **旧≠死；禁用≠可删；KILLED≠停采。** 具体退役必须 L6/L8 六面零引用；历史证据不得因清理删除。

#### 架构腐化候选

- 平行状态机：Instruction、order、position、exit intent、shadow assignment 各自解释终态。
- 平行权威：owner 字符串、config 注释、prompt、旧文档复制治理判据。
- 临时并行永久化：EXT 例外、旧管线共享设施、手动 REAL 路径缺少显式边界契约。
- 测量反客为主：record-only/shadow 静默 gating；D0 例外被泛化。
- god module 混写权：Playbook/core/旧 pipeline 同时承载执行、退出、风控、影子、对账，状态 owner 不显式。
- 控制面语义腐化：pause/kill/fully_flat/delivered 混用，请求成功冒充业务成功。

### 3.7 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V2-1 | 实际 instruction/order/position/exit 枚举、转移守卫与多轴消费方 | L8 | 本轮只确认设计态分离，不宣称当前枚举一致 |
| V2-2 | durable attempt/outbox/intent/leg 恢复与 unknown 态重发行为 | L4/L8 | 失败/恢复语义先于代码细节 |
| V2-3 | owner SSOT、closed-twin 排除、墓碑宽限的实现与竞态窗 | L4/L8 | 12-29 持久排除不替代完整契约 |
| V2-4 | EXT 车道共享风险/锁/预算/急停在最终提交前的消费 | L4/L5/L8 | 若证实绕过全局安全，退回 L1/L2 |
| V2-5 | 部分/多腿数量守恒、外部平仓 ACK 身份与价款合并 | L3/L4/L8 | 不削弱身份比较，不猜价 |
| V2-6 | patient/D0 状态隔离、meta 污染、arm 重叠排除与跨实验影响 | L6/L8 | 五槽/设计转向治理另裁 |
| V2-7 | 陈旧状态库、死字段、legacy TP、死写路径的实际消费方 | L6/L8 | 六面零引用前不删不停 |
| V2-8 | environment/mode 三态状态机、切换回退与 REAL 手动新鲜度 | L4/L5/L8 | 不隐式翻转环境/授权 |
| V2-9 | LEDGER-CALIBER 旧费用补零公式与后续未知费用语义漂移 | L3 | 下一层核数据契约，不把旧公式当当前安全口径 |

### 3.8 本层出口建议

若用户接受 §3.2 泳道、§3.3 状态所有权、§3.4 不变量，以及 §3.3.2/§3.5 的 EXT 既有已批准 SIM 例外解释，建议 L2 判：

**PASS_WITH_RISKS**

风险接受条件：

- V2-1～V2-9 不阻塞进入 L3，但必须在对应层核验；
- 任何后续层若反证 I2-1～I2-14，或证实 EXT/旧管线/测量绕过唯一执行治理与账本权威，退回 L1/L2 重裁；
- D0 五槽归属/设计转向、RFC-223 Phase 1 候选、急停最终消费、墓碑宽限、死物退役均不在本轮实施；
- 本层不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布或改判据。

待用户裁决：确认 L2 后进入 L3；若需修改状态所有权/不变量，继续停在 L2；若不接受 EXT 边界解释，退回 L1。

### 3.9 用户裁决（2026-12-29）

用户回复：「继续」。

本轮解释：

- L2 泳道、状态所有权、不变量与风险接受条件确认通过，判 **PASS_WITH_RISKS**。
- EXT 既有已批准 SIM 例外解释一并确认：EXT 不是第二套交易系统，仍受同一治理/全局风险/账本/退出权威约束；后置 admission 不冒充前置准入。
- V2-1～V2-9 挂起到对应层核验；若后续反证唯一执行治理/账本权威，退回 L1/L2。
- 本确认不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布或改判据。
- 当前进入 L3，不直接跳入代码细节。

---

## 4. L3 · 数据契约与证据口径（已确认）

### 4.1 证据边界与权威时序

本轮只读治理/决策/审计文档，未打开 `app/`、`scripts/`、`tests/` 源码，未读 env/密钥，未查运行 DB，未运行服务、测试、券商或模型调用。近期 DEB/handoff 中的读数是**文档证据**，不是本轮重新实测；凡需源码/运行事实证实者标 `V`。

主要依据：

- `docs/specs/multi-agent-collaboration-charter.md` §二：数据口径九律。
- `docs/ADJUDICATED-CRITERIA.md` A1/A9/A10/A11、C1/C4/C12/C15：样本门、首跑批、现役时代、死单率、影子先行、分析字段禁 gating、指令复合键。
- `GLOSSARY.md`：口径/判据/cohort/MDE/净 bps/hit-rate 基准/消费方登记。
- `docs/LEDGER-CALIBER.md`：两本账、量纲、占位行、时区陷阱；**其中旧净额公式与 EXT 旧边界字样已漂移，只作历史线索，不作现行安全口径**。
- `RFC-227`/`RFC-228`、`DEB-20261216-end-to-end-control-and-evidence.md` §6.4/§8：外部平仓费用未知是设计；毛额不得冒充净额；并行 `net_known/net_unknown` 不改正式 verdict。
- `DEB-20261225-stop-loss-and-net-rr-design.md` §7–10：R0 复用 `price_ledger`，缺失分类与 provisional 不入有效汇总。
- `DEB-20261225-symbol-supply-and-source-validity-audit.md` §7.7/§8：source quality、artifact identity、record-only、主分析 fail-closed/挑战者降级。
- `DEB-20261223-push-versioned-delivery.md` §1/§6/§9：生成≠送达，内容版本与回执一致性。
- `RFC-220` §3.1/§9：EXT 判据 cohort ≥2026-12-08 与 23h 制度分段。

权威时序原则：

1. 规则/红线以 `AGENT.md`、宪章、判据字典为准；当前执行边界以 `handoff.md` 顶部现役队列为准。
2. 已实现盈亏以 `trade_records` 为 SSOT；指令账是派生快照；当前持仓真值以 L2 确认的 broker/持久账本分工为准。
3. 新裁决/新 RFC 覆盖旧文档中的冲突口径；旧文档不静默改写，漂移登记到 L6 治理。
4. 文档自述、`latest.json` 刷新、服务 active、报表生成均不单独构成业务健康或经济 PASS 证据。

### 4.2 账本与净额契约

| 对象 | 权威语义 | 关键契约 | 禁止 |
|---|---|---|---|
| `trade_records` | 券商回报驱动的已实现流水 SSOT | 盈亏/IC/WR/expectancy 以此为准；按 source/lane/cohort 切分 | 用指令快照替代成交账 |
| `playbook_instructions.pnl` | 结算时点快照；2026-08-20 起为净口径 | 只作归因/快照；已净不得二次扣费 | `SUM(pnl)` 当 realized；holding/already_held 污染 |
| 成交↔指令关联 | `metadata_json.playbook_instruction_id` | join 去扇出；指令级 join 用 `(date,id)` 复合键，必要时 `MIN(i2.id)` 去重 | 裸 id 跨日撞键；18.3× join 扇出 |
| `realized_pnl` | 毛额 gross | 与费用分列 | 当净额 |
| `fees_est` | 往返费用估算，USD | `fees_source='est'` 为估算；缺失/非法显式 unknown/invalid | `COALESCE(fees_est,0)` 补零 |
| `pnl_net` | 有效净额优先 | 有效则用；否则仅当 gross 与 fees 均有效时 `gross−fees`；披露 net_basis 与覆盖率 | 缺费时用 gross 冒充 net |
| 外部平仓 | `external_close` 落账路径 | RFC-227/228：费用/净额可空是设计；annotate 只增不改 | 回填伪造费用；改写 exit_reason/cohort |

已结算过滤候选：

```sql
-- trade_records：SIM 策略表现子集；REAL/对账另按 source 分账
WHERE source_type='PLAYBOOK_SIM'
  AND realized_pnl IS NOT NULL
  AND COALESCE(exit_time,'') != ''
  AND COALESCE(exit_price,0) > 0
```

```sql
-- playbook_instructions：已结算快照子集
WHERE executed=1 AND pnl IS NOT NULL
  AND outcome IN ('win','loss','void')
```

`realized_pnl IS NOT NULL` 不足以证明已平仓；未平仓行可能 realized=0。`holding` 是未实现陈旧快照，`already_held` 恒 0 占位。占位行按 skip_reason/占位标记过滤后再 count；不得把 `model_used='deterministic'` 一律当真实通道或一律删除。

净额铁律：

- **未知费用 ≠ 0 费用；毛额 ≠ 净额。**
- 正式经济读数只计 known-net 子集，并并列 `net_unknown`、覆盖率、费用估算口径。
- `LEDGER-CALIBER` 旧公式 `net=realized_pnl-COALESCE(fees_est,0)` 与后续 RFC-227/228/R0 冲突，定性为 **V2-9 文档漂移**；本轮不改旧文档，修正治理归 L6。
- entry-confirm 曾以 `COALESCE(pnl_net,realized_pnl)` 把 6 条 gross-only 行（合计毛 +$98.82）当已知净额，机制上可翻转 95% 覆盖门；当前只并行披露，不切换正式 verdict/阈值。

### 4.3 归属、单位、枚举与时间契约

#### 归属/归因分层

- **owner SSOT**：沿用 L2 确认口径：`source_type ∈ {PLAYBOOK_SIM,PLAYBOOK_LIVE} ∧ decision_id 非空 ∧ open ∧ closed-twin 排除`；`owner_strategy` 字符串不是权威。
- **source_type**：执行/账本族切分；策略表现不得混入 `POSITION_SYNC/MANUAL`，账户资金对账另豁免。
- **strategy_id**：`playbook_sim` / `extended_hours_entry` / NULL 用于 lane 拆分；不得当 owner 权威。
- **decision_id 前缀**：DA-/EXT- 等通道归因优先于被污染的 `model_used`；`model_used='deterministic'` 多为占位/错标。
- **confidence 类字段**：C12 已裁不得以分析质量字段建门/提配额；conf IC≈0，净$随 conf 上升主要是仓位效应。

#### 量纲表

| 字段/概念 | 单位/值域 | 陷阱 |
|---|---|---|
| `trade_records.mfe_pct/mae_pct` | 百分比；3.72=3.72% | A11 死单率唯一口径 |
| `playbook_instructions.max_favorable/adverse_excursion` | 美元 | 不得当 % |
| `pnl_pct` | ratio；0.02=2% | 不得当 0.02% |
| `signal_confidence` | 0–1 | 与 signal_strength 不同尺 |
| `signal_strength` | 0–100 | 同值×100 |
| `decision_conf` | 0.5–0.9 | 不得按字段名猜桶 |
| `ok_dimensions` | bitmask | 须 popcount |
| `horizon_confidence` | 混存 | 须显式版本/单位，不得默认同尺 |
| fees / planned risk / reward | USD | 与 R 分列 |
| planned_net_rr / realized_R | 无量纲 | 不得与美元混算 |

新增落库字段必须带单位/量纲声明 + 契约断言 + 基数自检 + live 消费方登记；无消费方字段不得进 prompt 契约。桥接边界须校验类型/有限性/单位；NaN/+Inf 不得静默变成 0.95 高置信。

#### 退出词表与机制分维

- 主链与延长时段存在两套 `exit_reason` 词表；历史回写断链只作已知缺陷，不静默改 cohort。
- `external_close` 是落账路径，不等同引擎退出机制；RFC-228 用 metadata annotation 分维，不改写 `exit_reason/exit_price/exit_time/realized_pnl/quantity/fees_est/pnl_net`。
- 出场机制、外部落账路径、owner、cohort 是不同维度；不得挤在同一列后污染已裁人群。

#### 时间契约

- `updated_at` 是 tracking 覆盖时间，不是事件时刻；时序结论用 `created_at` + 带时区日志双源。
- SQLite 混存多种时区格式；`open_positions` 为 CST。统一走 `utils/et_time` / `app.utils.timezone.to_et` 或 aware `ZoneInfo`。
- 禁手写 −12h、按月份硬编码 UTC-4/-5；ET 日聚类、半日市/假日日历须显式。
- 僵尸 PENDING、占位行、陈旧快照不得被 `updated_at` 刷新伪装成当前事件。

### 4.4 供给质量、产物身份与证据真实性

#### 供给/事件契约

- `SourceResult` 保留 `source_status/source_error`；collector 故障不得归为 `EMPTY`。
- 评分输入失败单列 `degraded/data_errors`；`attempted=succeeded+failed`，不得用空列表冒充真空。
- `setup_type=EVENT|TECHNICAL`；EVENT 须近期、公司直接相关、精确链接证据；TECHNICAL 须当时行情/bar。
- `claim_count=linked+unlinked`；`fresh_linked_event_claim_count<=linked_claim_count`；零/未知 claim 不得默认 TECHNICAL/AUDITABLE。
- 研报与新闻共用 72h 新鲜度窗口；`record_only=true`，不直接新增交易门。
- `EVENT_UNLINKED_OR_STALE → NEEDS_REVIEW`，未经经济验证不得变成准入硬门。
- 主分析异常 fail-closed；挑战者异常可降级但必须 warnings/degraded 显式。

#### 产物/审计身份

- `artifact_status ∈ {OK, UNVERIFIED, CONTRACT_ERROR, UNSUPPORTED_VERSION, UNAVAILABLE}`。
- checkpoint 须绑定文件哈希、错名/重复/非法 JSON/嵌套类型与可检测重跑身份冲突；旧卡缺字段为 `UNAVAILABLE`，不回填。
- 新 raw 以 `_prompt_hash/_ckpt_policy` 对接 analysis；异常不得冒充可审计。
- 审计畸形计数不得崩溃；UNKNOWN 行业不得形成 100% 集中度假象。

#### 交付/活性/测量真实性

- 生成≠送达：`requested_async` 不是通道确认；报告文件存在只是 GENERATED。
- 推送身份 = `report_date + content_sha256 + channel`；同版已确认送达不重发；业务变化标订正版并关联 `supersedes_sha256`。
- `latest.json` 刷新≠底表刷新；CB 活性须看 `triggered/computed_at`，不得用事件日冒充计算活性。
- 服务 active≠全链健康；启动冒烟/自然 tick/回执才是后续层证据。
- D0 是已批准真实 SIM canary 例外：按 `trade_id` 确定性 50/50，治疗臂交还 patient，对照按 eligibility record；其他实验结算排除 D0 assignment；样本门 ≥30 assignments、≥20 ET 日、≥95% 覆盖，死线 2027-09-30；当前文档自然样本仍 0/INSUFFICIENT。测量不得自动转正。

### 4.5 口径不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I3-1 | 已实现 SSOT 唯一；指令快照只作归因；join 身份/去扇出 | SUM(instruction.pnl)、裸 id 跨日、18.3× 扇出 |
| I3-2 | 净额仅费用已知；unknown 单列并披露覆盖率 | fee-zero、gross-as-net、二次扣费 |
| I3-3 | 已结算过滤 + 占位行过滤先于 count/绩效 | holding/already_held/僵尸 PENDING 污染 |
| I3-4 | 单位/枚举/有限性显式；桥接边界校验 | 按字段名猜单位、NaN/+Inf→0.95 |
| I3-5 | source/cohort/窗口/价格基准切分；A9/A10/A11 双口径 | 跨时代拼接、费用标定误剔首跑批、死单率换列 |
| I3-6 | cohort 单版本哈希；换版 BROKEN；EXT 制度分段 | rolling 覆盖 OFFICIAL、静默挪窗 |
| I3-7 | n≥30 评估/n≥60 裁决为通用门；具体预注册门优先；日聚类+MDE 强制 | pooled t 夸大、无 MDE 结论、事后挑格子 |
| I3-8 | 测量≠决策；C12 分析字段禁 gating；record-only 默认只读 | 影子静默接闸、D0 例外泛化 |
| I3-9 | 源故障≠空；产物身份可核；unknown 不可审计 | collector error→EMPTY、旧卡回填、hash 缺失 |
| I3-10 | 事件时间≠更新时间；ET 归一/日历显式 | updated_at 当事件、手写 −12h/固定 UTC 偏移 |
| I3-11 | 生成/送达/活性/健康分维；版本+回执一致 | latest 刷新假绿、requested_async 当 delivered |
| I3-12 | R0 复用 price_ledger；provisional 不入有效汇总；净 RR 只诊断 | 平行 R 账本、缺费当有效、净 RR 硬门 |
| I3-13 | 旧文档冲突登记不静默改写；历史证据保留 | LEDGER-CALIBER 旧公式继续被当现行口径 |

### 4.6 R0 净风险/净 RR 契约

复用现有 `price_ledger`，不建平行 R 账本：

```text
planned_net_risk_usd   = |entry − SL| × qty + fees
planned_net_reward_usd = |TP − entry| × qty − fees
planned_net_rr         = reward / risk
realized_R             = pnl_net / planned_net_risk_usd
```

缺失/非法分类：

- `INVALID_GEOMETRY`：价格/几何非法。
- `INVALID_QUANTITY`：数量缺失/非正。
- `INVALID_FEES`：负费用、非数字、NaN/Inf。
- `FEES_MISSING_ASSUMED_ZERO`：仅真正缺费时的 provisional 定位值，**不是有效净额**。

汇总口径：

- `valid_n/coverage` 只计费用已知且 resolved 净额样本。
- `geometry_valid_n` 只表达价格/数量几何有效，可包含 `INVALID_FEES`。
- `provisional_n` 单列；未合并 canary 部分减仓标 `PROVISIONAL`。
- `strict_intent` 下逐成交 fill 与 outcome 共用 `resolve_net_pnl`，不得 outcome 已排除而净 R 纳入。
- 净 RR/realized_R 只作诊断，不直接作硬门；不改 SL/TP/尺寸/REAL。

12-28 自然审计文档读数：`fills=4 / valid_n=3 / geometry_valid_n=4 / coverage=0.75 / provisional_n=1`；净 RR 中位 1.5006，realized_R 中位 +0.0356，风险总额 $834.669，费用未知 1 单列。早期 2/2 与 $435.7995 旧读数不再引用。

### 4.7 边界取舍

1. **真实净额 vs 表面完整**：接受 known-net 覆盖率不足与 `INSUFFICIENT`，不接受补零/毛额冒充净额。
2. **单账本 vs 多视图**：指令快照服务归因，成交账服务已实现；不建第二套 realized SSOT。
3. **历史可比 vs 数据清洗**：A9/A10 标注排除而非删除；费用/账户对账豁免；改口径=重裁。
4. **测量广度 vs 决策聚焦**：source quality/分析字段先 record-only；不得因“看起来有区分度”接闸门。
5. **源 fail-closed vs 可用性**：主分析失败阻断，挑战者降级显式；collector 故障可见化，不伪装空源。
6. **版本化证据 vs 便利**：接受 hash/回执/订正开销，换取不重推、不伪订正、不假绿。
7. **文档漂移 vs 历史留痕**：旧公式/旧边界登记漂移，后续治理修正；不静默改写历史。

### 4.8 四类隐患：L3 设计级扫描

#### 硬编码候选

- 刻意不变量：预注册阈值、cohort 起点/哈希、A9/A10/A11 谓词、费用地板、RTH/EXT 窗、D0 50/50 与样本门。
- 风险候选：时区固定偏移、单位按字段名猜测、source/owner/exit 字符串散落、DB 路径、临时费用补零、魔法覆盖率门。
- 待 L8：哪些常量有单一权威与契约断言，哪些是漂移副本。

#### 脏设计候选

- gross-as-net、fee-zero、二次扣费、SUM(instruction.pnl)、holding/占位污染、join 扇出。
- 跨时代/跨 cohort 拼接、owner 字符串漂移、exit_reason 机制/路径混维。
- `latest.json` 刷新当活性、`updated_at` 当事件时间、NaN/+Inf→0.95、ADV 负缓存 fail-open。
- 源故障当 EMPTY、零 claim 默认 AUDITABLE、旧卡回填、hash 缺失仍报 OK。

#### 死物候选

- 陈旧状态库：`drawdown_state.db` legacy 日回撤表、`trail_state.db` 历史残留、同名旧退出库、US.TEST 旧库。
- 死字段/未消费字段：`current_sl`、legacy TP 未监控、配置死键、write-only 指标。
- 旧文档公式/旧 carrier/prompt 副本、archive/backups。
- **旧≠死；禁用≠可删；KILLED≠停采。** 具体退役必须 L6/L8 六面零引用；历史证据不得因清理删除。

#### 架构腐化候选

- 平行 SSOT/判分器/R 账本/调度账本；渲染层另算经济快照。
- 文档、prompt、YAML、脚本复制判据形成第二权威。
- 测量反客为主：record-only/shadow 静默 gating；D0 例外泛化。
- 临时并行永久化：旧管线共享设施、EXT 例外、手动 REAL 路径缺少显式数据边界。
- prompt 字段无消费方膨胀；产物身份缺失导致重跑/重付不可核。

### 4.9 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V3-1 | 实际 schema/枚举/单位/消费方是否逐字满足契约 | L7/L8 | 本轮只确认设计口径，不宣称当前实现一致 |
| V3-2 | 所有 settler/报表的 fee/net 解析与正式 verdict 切换边界 | L4/L6/L8 | 并行披露不等于切换裁决源 |
| V3-3 | A9/A10/exclusion 谓词接线、缺列 fail-open 与豁免消费方 | L8 | 不凭文档宣称已全量接线 |
| V3-4 | join 扇出、`(date,id)`/instruction_id/closed-twin 身份完整性 | L8 | 需源码/只读 SQL 实证 |
| V3-5 | source_quality/artifact identity/checkpoint hash 的实际强制面 | L5/L8 | 自然 tick 绑定文件身份 |
| V3-6 | 时区归一、半日市/假日日历消费方与固定偏移残留 | L5/L8 | 不手写偏移 |
| V3-7 | R0 net_basis/provisional 不 gating 与 price_ledger 复用 | L6/L8 | 净 RR 只诊断 |
| V3-8 | 陈旧 DB/死字段/write-only 指标的真实消费方 | L6/L8 | 六面零引用前不删不停 |
| V3-9 | LEDGER-CALIBER 旧费用公式/EXT 旧边界/归因口径漂移修正治理 | L6 | 本轮只登记，不改旧文档 |
| V3-10 | NaN/有限性桥接校验、ADV 负缓存 fail-open 的处置与影子比较 | L4/L8 | 不直接拒候选/改重试 |
| V3-11 | 推送 hash/receipt/generated-delivered 的实际接线与跨日订正 | L5/L8 | 下一自然投递窗验收 |

### 4.10 本层出口建议

若用户接受 §4.2 账本权威、§4.3 归属/单位/时间、§4.4 证据真实性、§4.5 不变量与 §4.6 R0 口径，建议 L3 判：

**PASS_WITH_RISKS**

风险接受条件：

- V3-1～V3-11 不阻塞进入 L4，但必须在对应层核验；
- LEDGER-CALIBER 旧公式定性为文档漂移，不作现行安全口径；修正落档归 L6，不在本轮改文档；
- 任何后续层若反证 I3-1～I3-13，或证实平行 SSOT/毛额冒充净额/测量静默 gating，退回 L1/L2/L3 重裁；
- 本层不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布或改判据。

待用户裁决：确认 L3 后进入 L4；若需修改数据权威/口径，继续停在 L3；若反证上层，退回上层。

### 4.11 用户裁决（2026-12-29）

用户回复：「确认」。

本轮解释：

- L3 账本权威、净额铁律、归属/单位/时间、口径不变量、R0 契约与风险接受条件确认通过，判 **PASS_WITH_RISKS**。
- `LEDGER-CALIBER` 旧费用补零公式定性为文档漂移，不作现行安全口径；修正落档归 L6，本轮不改旧文档。
- V3-1～V3-11 挂起到对应层核验；若后续反证平行 SSOT、毛额冒充净额或测量静默 gating，退回 L1/L2/L3。
- 本确认不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布或改判据。
- 当前进入 L4，不直接跳入代码细节。

## 5. L4 · 风控、失败与恢复语义（已确认；I4-4 已重裁，实施批 1 已激活、实证未闭）

### 5.1 证据边界

本轮只读治理/决策文档与既有实施回执；未打开 `app/`、`scripts/`、`tests/` 源码，未读 `.env`/密钥，未运行服务、测试、券商或模型调用。近期 DEB/handoff 中的测试数、MainPID、SQL 读数是**文档证据**，不是本轮重新验证的运行态。

主要依据：

- `AGENT.md`、`handoff.md` 顶部现役队列、协作宪章：四锁、唯一执行口、影子先行、一次一变量、重启/推送纪律。
- `docs/circuit-breaker-map.md`：六层正交风控、补收录实际拦截层、语义纸面、六套当日亏损权威并存登记。
- `RFC-223` + `DEB-20261208-rfc223-phase0-owner-reconciliation.md`：FLAT_ALL/ACB 语义分裂、owner 矩阵、12-08 SIM 不停新仓裁决、Phase 1 候选边界。
- `DEB-20261216-end-to-end-control-and-evidence.md` §2/§6/§7/§8/§9：控制回执真实性、kill switch、G-02、紧急令牌 503、GTC 盲区、批次 1 部署。
- `RFC-227` / `RFC-228`：外部平仓 ACK 身份核验、标注 durable-before-ACK、W2 自然样本边界。
- `DEB-20261210-trading-chain-review-fixes.md` §2：partial/外部平仓/quota/报价龄/regime 预登记安全不变量。
- `DEB-20261212-performance-waste-design-audit.md`：quota N×30s、GC/swap/GIL、settler 内存、日志风暴、明确不建议做的事。
- `DEB-20261209-full-chain-no-fill-and-data-quota-audit.md`：额度结构性饥饿、RFC-226 待裁、供给门跳过与测量缺口。
- `DEB-20261229-full-chain-and-records-review.md` §6/§7：REAL MU 回灌、FLAT_ALL 持久归属排除、CB 活性口径、日报/周报语义首批修复闭环。
- `six-surface-zero-ref` skill：死物/退役候选的六面零引用证据契约。

### 5.2 设计初衷与边界

L4 要回答的不是“再加一道门”，而是：

1. **谁有权拒新仓、谁有权平旧仓、谁只是测量**：计量、 veto、执行、恢复必须分权。
2. **失败时系统站在哪一边**：资本安全/未知控制态默认 fail-close 拒新；合法退出不得因读不确定被阻断；数据故障不得伪装空/新鲜/成功。
3. **恢复凭什么证据**：重启、全平、ACK、标注、partial 合并都必须有可核持久化/券商/身份凭据，不能以布尔、日志文案或内存态冒充事实。
4. **SIM 学习例外不等于风险放宽**：12-08 用户裁 SIM 新仓继续、数据优先，只否定“FLAT_ALL 3% 停 SIM 新仓”与“SIM 5%→3%”两个 Phase 1 项；既有 ACB SIM 5% 护栏不动，破 5% 仍按现行规则停新。

非目标：不合并六套日亏权威、不启用紧急令牌、不授权 owner-aware 自动全平、不改阈值/config/cron/DB、不重启、不下单、不推送、不退役。

### 5.3 风控权威地图：正交分层，禁平行熔断

| 层位 | 权威候选 | 管什么 | 触发/方向 | 恢复 | 设计备注 |
|---|---|---|---|---|---|
| L0 绝对线 | `absolute_circuit_breaker` | 账户生死线 | 净值绝对回撤硬线 | 人工确认 | Playbook 硬门 fail-close |
| L1 水位 | `capital_safety` | 资金水位/预算 | green −5 / yellow −10 / orange −20 / red −35 + BLACKOUT | 水位回升自动 | 阈值是预注册不变量候选，不得当普通魔法数优化 |
| L1.5 账户熔断 | `account_circuit_breaker` | 日已实现亏损分级 | −1/−2/−3 reduce/halt/liquidate | 按级恢复 | **LIQUIDATE 与 HALT 同效：只拒新仓，不强平** |
| L2 市场线 | `market_circuit_breaker` | VIX/SPY 急变 | 市场级触发 | 市场平稳后 | 与 `vix_guard` 硬门分维 |
| L3 策略/数据源 | `circuit_breaker` | 策略连亏、数据源失败率 | 冷却期 | 冷却后 | 不得与 record-only 同名模块混淆 |
| L4 仓位级 | `drawdown_control` | 单仓回撤 | 单仓阈值 | 平仓即止 | 退出链消费，不等于账户全平 |

补收录的实际拦截/守卫：

- `vix_guard`：VIX 取数异常/None/超阈 ⇒ fail-close 拒新；恒 return 20.0 伪兜底已删。
- `risk_gates` 日亏闸：Playbook 日内 −3% 停新开，−2% 放行滞回；latch 落盘；SIM 期显式 fail-open，LIVE preflight 必须 closed。
- `pre_trade_gate`：盘前已实现+未实现日回撤；非 USD currency ⇒ fail-close。
- `symbol_day_loss` / `symbol_daily_loss_guard`：标的级日亏（$500 等）；**六套当日亏损事实权威并存**，合并/裁剪属人工风险裁决，未经裁决不得动。
- `emergency_interceptor.check_kill_switch`：人工急停文件哨兵；裸 regex 实时读是刻意绕过热重载延迟，不是脏代码；旧重复 `risk/kill_switch.py` 已删。

语义纸面必须登记：

- `playbook/risk_circuit_breaker.py` 名如熔断，实为 record-only（周报 logger.warning），不阻断。
- L1.5 “LIQUIDATE” 不是全平动作源；旧全平动作源是 FLAT_ALL。
- 新增任何熔断类机制前必须先对照本表确认层位；不得再造平行层。

### 5.4 账户风险语义分裂：计量 ≠ 执行权威

| 尺子 | 阈值/量纲 | 计量集合 | 实际动作 | 停新仓？ |
|---|---|---|---|---|
| 组合 FLAT_ALL | `risk.portfolio.stop_drawdown_pct=3%`，峰值回撤 | `max(managed, broker)`；managed=legacy 非 Playbook | 平 managed + CRITICAL；managed 空时状态段告警 | **否**（无入场消费方） |
| ACB SIM | `risk.account.sim.max_peak_drawdown=5%`，峰值回撤 | equity 含 Playbook 市值 | HALT/LIQUIDATE 仅拒新 | **是**（SIM 入场路径现行停新权威） |
| ACB 日已实现 | −1/−2/−3%，日亏损 | 账户日已实现 | 分级拒新/减仓语义 | 按级 |
| ACB REAL | LIVE 默认 3%，峰值回撤 | REAL equity | 拒新 | 仅在 LIVE 执行尝试时评估；无周期性 REAL 风险计量 |

已批准目标与当前裁决边界：

1. Playbook 仓必须纳入账户风险计量与风险视图，不得因自管退出而从账户视图消失。
2. legacy FLAT_ALL 不得直接全平 Playbook 仓；未来 owner-aware 自动全平须另次明确授权，不在本层批准。
3. 峰值 3% 与日亏 3% 是不同量纲，不得合并成一个字段；managed 2.5% REDUCE_50 与 ACB 日亏档暂保留独立语义。
4. 12-08 用户裁：**SIM 新仓不停，数据积累优先** ⇒ Phase 1 项 1（停新仓接线）与项 2（SIM 5%→3%）对 SIM 不批；项 3（计量/执行分离）、项 4（墓碑宽限）、项 5（REAL 新鲜度）仍候选。
5. 既有 ACB SIM 5% 护栏不动；抬高/删除=风险放宽，须另行显式批准。

12-29 最新修复与仍开放边界：

- REAL MU `open_positions` 已按可信 REAL 快照回灌为 LONG10@958.5/synced；不插新行、不写 trade_records/费用、不删历史行。**这不等于 REAL 周期性风险计量/capital_state 新鲜度已建立**；G4 仍候选。
- FLAT_ALL 已知“刚平 Playbook 仓重入 managed”竞态已改为持久归属排除先于旧“当前未平”查询；当前 4 个 Playbook 持仓排除，`flat_all_close_calls=[]`。但设计权威仍是 L2 owner SSOT；`owner_strategy` 字符串不是最终权威，墓碑宽限宽度、遥测单归因、字符串与 SSOT 一致性仍须 L8 核验。
- CB shadow 活性已改用 `triggered/computed_at` 分维，watchdog 不再把事件日当计算活性；不得伪造被挡事件行。后续自然窗复核，不宣称本轮重验。
- REAL/MANUAL 仓：系统不自动动作，只报新鲜度 + 用户自决；HK/HKD 在 US 风控计量范围外，但账户视图不得静默丢弃，须列此备查。

### 5.5 控制真实性与紧急语义

控制结果必须分维：

```text
requested → persisted → consumed_by_executors → verified
submitted ≠ filled ≠ booked ≠ fully_flat
```

- 旧 `success` 布尔契约=券商已受理，不得简单翻转；新增结构化 `accepted/filled_qty/residual_qty/cancel_status/protection_rebuild_status/verification_status`。
- `fully_flat=true` 仅当：同账户最新券商仓位无请求范围内残仓、相关订单均终态、无 skipped/partial/unknown/error/unresolved legs。拒单不能被外部平仓事实“洗成成功”；数量不可解析保持 unknown。
- 初始持仓必须权威；`RET_OK+None` 不是权威空持仓；DB fallback 不得执行盲平；查询失败返回已发生操作的结构化结果，但 `fully_flat=false/verification_status=unknown`。
- 历史活跃腿覆盖今日订单 + 近 90 日活跃历史单；**>90 日 GTC 仍是启用紧急令牌前真实券商验收边界**。
- `EMERGENCY_CONFIRM_TOKEN` 未配置，端点 503；部分成交误报是启用令牌前必须修的潜伏 P0，不是今天可被该端点触发的假全平。不得为了验收擅自配置令牌。

Kill switch / pause 契约：

- 设计三态 `ACTIVE / CLEAR / UNKNOWN`；UNKNOWN fail-close 拒新，**不拒合法退出**。
- pause ≠ kill；旧系统开关不是全局写控制；不得把旧开关静默改成跨进程全局写权威。
- 写/删/读失败不得报 ok/CLEAR；布尔忽略已在批次 1 修复，但读失败折叠、三态结构化、过期代际防误删仍属行为变更，须影子+裁决。
- 过期清理不得删除新一代暂停；RTH/EXT 最终提交前 kill 消费缺口仍待影子，不在本轮接线。
- 批次 1 控制回执已部署；G-02 重启失败语义已修：rc≠0 或 MainPID 未变化 ⇒ 失败并非零退出，不写成功态。**重启成功=rc + MainPID 变化 + 启动冒烟**，不得以 active=True 冒充新代码入进程。

### 5.6 退出、外部竞态与部分成交恢复

持久退出账本：

- exit intent/legs 必须跨重启持久；intents BOOKED、legs TERMINAL 是收口证据；unsettled-leg 守卫阻止释放。
- 12-29 文档读数：639/639 BOOKED、981/981 TERMINAL、无重复 order_id/超量腿；这是既有回执，不是本轮重验。

外部平仓竞态（RFC-227）：

- 外部对账先落账时，只在身份核验全部通过后补 ACK；刻意不用成交时刻做身份锚。
- 单侧有单号不作身份依据；metadata 不可解析 ⇒ fail-close；不满足 ⇒ 原异常上抛，不 ACK。
- 不重复落账、不改出场判定/落账方/费用/cohort；`booked=False` 继续 ACK，下游 compensation/overnight shadow 行为不被吞。

机制标注（RFC-228）：

- 标注写 `metadata_json`，不改 `exit_reason/exit_price/exit_time/realized_pnl/quantity/fees_est/pnl_net`。
- durable-before-ACK：仅连接所有方在标注成功后提交；helper 不代提交调用方事务；提交失败不 ACK/不打成功日志。
- 幂等：同一 intent 不重复写/不叠加键；坏 metadata 拒绝；历史行不回填。
- W2 自然标注样本仍待新竞态复核；隔离测试/冒烟不能替代自然验收。

部分成交 / late-partial：

- 剩余腿数量优先采用券商实际成交数量；已有 partial event 而实际数量不可得时不得用陈旧内存猜算。
- 身份 + 剩余数量精确匹配才允许合并恢复；metadata 读取/合并/更新同一写事务；`BEGIN IMMEDIATE`/SAVEPOINT/数量 CAS。
- blocked/write-failed ≠ duplicate/success；不伪造费用或净额。
- 可选 overnight partial intent 释放仅当：接近收盘 + 明确零成交 + 达到最小年龄 + 现有 ledger 归档守卫通过；任何成交/未知成交量/活动在途腿均 fail-closed。
- 真实 partial HELD、外部平仓交错、共享报价超龄自然事件仍待观察；不制造真实事故。

### 5.7 数据、失败与资源语义

数据供给：

- collector 故障 ≠ EMPTY；`SourceResult` 保留 `source_status/source_error`；评分输入失败单列 degraded/data_errors。
- quota 瞬时频控与 7 日额度耗尽必须分类；quota 错误不中止其他标的扫描，但每票最小节流仍在。
- 进程内账户级日 K 冷却已部署并 RTH 验收；跨进程/外部 OpenD 共享额度、single-flight 恢复探测、RFC-226 冷票分流仍待裁/自然窗。**不得另造平行熔断层**；应扩展既有共享错误策略。
- 入场链不得被 N×30s 额度空等拖过报价龄预算；fallback 必须带来源与 freshness，不得把陈旧备用数据伪装成新鲜 Futu。
- 共享入场快照报价龄须包含取数后 elapsed；缺原始交易所龄时维持既有 fail-open 语义，不虚构。
- regime 快照走既有 3 秒有界入口；超时/失败不得改变 DA 供给门跳过决策。regime_log-only 测量恢复已部署；signal_context 解耦另批。
- ADV 负缓存 fail-open：先 record-only 计量来源、末根有效交易日、失败原因、负缓存年龄；有界重试改变额度行为，另批影子，不与 RFC-226 捆绑。
- DA 桥接边界须校验类型/有限性/单位；NaN/+Inf 不得静默变成 0.95 高置信。非法值处置（中性/跳过/拒整批）须影子比较 fallback 后另裁；主分析异常 fail-closed，挑战者异常可降级但必须 warnings/degraded 显式。

资源与失败可见性：

- GC 12.7s 是 swap 放大的 GIL 停顿，期间退出监控/心跳静默 ⇒ **安全相邻风险**，不只是吞吐。
- settler GB 级内存已流式化整改；日 K delta-sidecar 已落地；GC/内存自然窗仍待验。冷启动全量水合成本也须约束。
- 不给交易主进程设可能 OOM-kill 的硬内存帽；不优先关 GC/调 GC 参数掩盖整文件读写放大。
- 不通过拉长退出间隔、放松报价新鲜度、吞异常或降低数据质量门换性能。
- `flock` 是排队而非静默跳过；等待超时 rc≠0 fail-loud。
- 日志按首发生/状态变化/周期汇总/恢复，不按 10s 心跳复制堆栈；失败计数供 watchdog，不得静默吞错或降低正常退出监控频率。

环境/模式：

- `AUTO_TRADE_ACCOUNT=sim|real` 是自动交易路由；`TRADE_ENV` 仅历史 DB 路由语义；`ALLOW_REAL_TRADING=false` 锁不得隐式翻转。
- 手动 REAL 不由自动 SIM 代表；REAL 接入须用户签字；详细切换/进程/env 逐字核验留 L5/L8。

### 5.8 口径不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I4-1 | 风控分层正交，禁平行 CB；record-only 不得冒充拦截 | 名如熔断实为周报记录；亏损后默认再加一道门 |
| I4-2 | 计量 ≠ 执行权威；Playbook 计入账户风险但不进 legacy 自动全平 | 自管仓从账户视图消失；legacy 平 Playbook |
| I4-3 | 峰值/日亏/SIM/LIVE/managed/account 分维；SIM 继续新仓 ≠ 放松护栏 | 3% 峰值与 3% 日亏合并；SIM 5% 护栏被静默抬高 |
| I4-4 | 未知控制态/owner 不猜测：新仓 fail-close；合法退出不因急停读不确定被阻；legacy 不接管未知 owner | UNKNOWN 当 CLEAR；读失败折叠；未知 owner 被猜测接管 |
| I4-5 | submitted/filled/booked/fully_flat 分维；全平须同账户最新券商+订单终态+无未决腿 | submitted 当 success；3/10 报 fully_flat；拒单被外部平仓洗成功 |
| I4-6 | durable-before-ACK + 身份核验；外部竞态不重复落账/不改 cohort；标注幂等、坏 metadata fail-close | UPDATE 未 commit 被 close 回滚；时间锚误配；历史回填 |
| I4-7 | 部分成交数量守恒：券商实成优先，身份+剩余量精确合并，事务/CAS | 陈旧内存猜数量；blocked/write-failed 当 duplicate/success |
| I4-8 | 数据故障 ≠ EMPTY；quota 瞬时/7日耗尽分维；fallback 新鲜度不伪造；报价龄含 elapsed | collector error→EMPTY；N×30s 空等；陈旧 fallback 当新鲜 |
| I4-9 | 重启成功=rc+MainPID 变化+启动冒烟；失败非零退出 | rc=1 旧服务 active 仍报成功；失败写成功冷却 |
| I4-10 | 资源等待受安全预算约束；退出监控/心跳不被 GC/额度空等无限阻塞 | 12.7s GIL 静默；硬 OOM 帽；拉长退出间隔换性能 |
| I4-11 | REAL/MANUAL 不自动动作；新鲜度告警+用户自决；HK/HKD 范围外但不静默丢弃 | 系统接管手动仓；范围外持仓从视图消失 |
| I4-12 | 环境路由显式；四锁不隐式翻转；手动 REAL 不由自动 SIM 代表 | TRADE_ENV/AUTO_TRADE_ACCOUNT 混读；SIM 正读数自动接实盘 |
| I4-13 | 测量/影子/record-only 不静默 gating；行为变更影子先行+预注册+一次一变量 | record-only 接闸；D0 例外泛化；同窗叠加多变量 |

### 5.9 四类隐患：L4 设计级扫描

#### 硬编码候选

- 刻意不变量：水位阈值/BLACKOUT、ACB 1/2/3、FLAT_ALL 3%、ACB SIM 5%/LIVE 3%、risk_gates −3/−2 latch、symbol $500、VIX/非 USD fail-close、kill 裸 regex、紧急令牌 503、GTC 90d 窗口、overnight partial 释放门、regime 3s、报价龄预算。
- 风险候选：阈值散落 config/代码/文档/prompt；六日亏权威各自常量；墓碑宽限宽度未定；ADV 负缓存年龄/重试上限未预注册；GC/内存帽提案值未签。
- 待 L8：哪些常量有单一权威与契约断言，哪些是漂移副本。

#### 脏设计候选

- 仍开放/待裁：LIQUIDATE 纸面全平、record-only CB 名实不符、FLAT_ALL 无入场消费方、REAL 周期性风险计量缺失、墓碑宽限/遥测单归因、kill 三态/读失败折叠/过期代际、EXT/RTH 最终提交前 kill 缺口、>90d GTC 盲区、ADV 负缓存 fail-open、NaN/有限性桥接处置、跨进程额度共享、GC/内存自然窗。
- 已收口但需自然复核：控制回执结构化、kill 布尔忽略、G-02 假成功、进程内 quota N×30s、collector error→EMPTY、CB 事件日当活性、MU FLAT_ALL 已知竞态、REAL MU open_positions 脱节、日报/周报陈旧语义。
- 不得把“已修复”写成“本轮重验通过”；不得把“自然窗待验”写成“已根治”。

#### 死物候选

- 旧 `risk/kill_switch.py` 已删（历史证据保留，不复活）。
- 陈旧 DB/死字段/write-only 指标/旧 prompt 副本/archive/backups（L3 已登记）须六面零引用。
- 终态实验仍调度、system cron/Hermes 双执行器并行期、write-only 遥测无消费方：留 L5/L6 核。
- **旧≠死；禁用≠可删；KILLED≠停采。** 删除/退役前六面零引用；不可读外部面=未决，不是零。

#### 架构腐化候选

- 平行 CB/SSOT/判分器/调度账本；名≠行为；测量反客为主 gating。
- 临时并行永久化：EXT 例外、手动 REAL 路径、旧管线共享设施缺少显式数据/退出边界。
- 亏损后默认“再加一个门/影子/agent 流程”，而不是证明净期望或做减法。
- 复杂度增长没有净期望证据支撑；facade 行数下降冒充解耦。

### 5.10 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V4-1 | 实际风险门/最终提交 kill 接线、RTH/EXT 消费面 | L5/L8 | 不凭文档宣称已全量接线 |
| V4-2 | 六套日亏权威合并/裁剪 | L6 | 人工风险裁决，未经裁决不得动 |
| V4-3 | FLAT_ALL 停新仓/SIM 5→3/owner-aware 自动全平 | L6 | SIM 项 1/2 不批；自动全平另次授权 |
| V4-4 | 墓碑宽限宽度、遥测单归因、owner 字符串与 SSOT 一致性 | L7/L8 | 12-29 已知竞态已修，不宣称所有竞态关闭 |
| V4-5 | REAL capital_state 周期性新鲜度/手动仓风险视图 | L5/L6/L8 | MU open_positions 修复≠周期性计量建立 |
| V4-6 | 紧急令牌真实券商 E2E、>90d GTC | L8 | 启用令牌前独立真实能力验收 |
| V4-7 | RFC-228 W2 新自然竞态标注持久化 | L8 | 下一新自然样本，不回填历史 |
| V4-8 | partial/late-partial/外部平仓交错自然事件 | L8 | 不制造真实事故 |
| V4-9 | 跨进程共享额度/single-flight/RFC-226 分流 | L5/L6 | 进程内冷却已验；结构治理另裁 |
| V4-10 | ADV 负缓存计量/有界重试、NaN/有限性桥接处置 | L6/L8 | 先 record-only，处置须影子 |
| V4-11 | GC/内存自然窗、settler 产物等价、delta-sidecar 崩溃一致性 | L5/L8 | 下一自然窗，不以隔离基准代生产 |
| V4-12 | kill 三态/过期代际/系统开关跨进程语义 | L6/L8 | 行为变更须影子+审批 |
| V4-13 | 环境切换/四锁逐字满足 | L5/L8 | 本轮不读 env/源码 |

### 5.11 本层出口建议

若用户接受 §5.3 风控权威地图、§5.4 账户语义分裂、§5.5 控制真实性、§5.6 退出/恢复契约、§5.7 数据/资源失败语义与 §5.8 不变量，建议 L4 判：

**PASS_WITH_RISKS**

风险接受条件：

- V4-1～V4-13 不阻塞进入 L5，但必须在对应层核验；
- 已修项以既有文档回执为据，本轮不重新验证运行态；自然窗复核挂起，不宣称已根治；
- 任何后续层若反证 I4-1～I4-13，或证实平行 CB/测量静默 gating/假全平/假重启成功/未知 owner 被猜测接管，退回 L1/L2/L4 重裁；
- 本层不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布、改判据、启用紧急令牌、合并日亏权威或 owner-aware 自动全平。

待用户裁决：确认 L4 后进入 L5（运行拓扑、调度与资源）；若需修改风控/失败/恢复契约，继续停在 L4；若反证上层，退回上层。

### 5.12 用户裁决（2026-12-29）

用户回复：「继续」。

本轮解释：

- L4 风控权威地图、账户语义分裂、控制真实性、退出/恢复契约、数据/资源失败语义、I4-1～I4-13 与风险接受条件确认通过，判 **PASS_WITH_RISKS**。
- V4-1～V4-13 挂起到对应层核验；已修项以既有文档回执为据，不宣称本轮重验运行态；自然窗复核不宣称已根治。
- 本确认不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布、改判据、启用紧急令牌、合并日亏权威或 owner-aware 自动全平。
- 当前进入 L5（运行拓扑、调度与资源），不直接跳入代码细节。

### 5.13 L4 重裁触发（2026-12-29）

L8 §9.3 证实 I4-4 实现偏差：manual/HK 新仓 kill 读异常 fail-open。用户回复「按照建议继续」，解释为确认 L8 静态评审结论并选择推荐路线 1：退回 L4 重裁。原 §5.12 历史裁决保留。后续用户「按照建议完成所有优化和调整……可以接受一定风险」解释为确认 I4-4R 并授权安全收敛第一批；见 §10.10 / §11。实现批 1 已落盘，并在用户后续「授权」后重启激活（§11.7）；V8-1 仍 OPEN（自然/故障注入实证未闭）。

## 6. L5 · 运行拓扑、调度与资源（已确认）

### 6.1 证据边界

本轮仍只读治理/决策/运维文档，未打开 `app/`、`scripts/`、`tests/` 源码，未读 `.env`/密钥，未读取实际 crontab/systemd unit/Hermes jobs 运行态，未运行服务、测试、券商、模型或真实推送。

主要依据：

- `AGENT.md`：systemctl 唯一重启入口；Python 源码须重启才生效；重启前核在途出场与 `app/ scripts/` WIP 归属；重启后必跑启动冒烟；Playbook 唯一执行；`scan_loop` housekeeping 保留；新增推送走 `app/push/` hub。
- `handoff.md` 顶部现役队列与 12-29 条目：当前执行/采样/待裁边界；MainPID 2480483、冒烟 8/8、639 BOOKED/981 TERMINAL、`ALLOW_REAL_TRADING=False` 等为**文档回执**，不是本轮运行态重验。
- `docs/debates/DEB-20261212-simplification-redesign.md` §2/§4/§7.7/§9.1/§10.4B/§11.2/§12：最小实时内核＋两个离线工作面＋独立安全/观测；调度去重；error_alert 条件兜底与 15min SLO 整改；自然 tick 边界。
- `docs/debates/DEB-20261213-ftseek-full-chain-capability-governance-audit.md` §2.1/§4.1/§4.2/§4.4、F07/F08/F20/F22/F23/F24：现役链路宿主、1s tick≠每秒下单、默认 20s 退出宿主、弱消费扫描假健康、高频退出构造热点、资源帽待裁。
- `docs/debates/DEB-20261212-performance-waste-design-audit.md` §3/§8/§9/§13/§14：settler 流式化、日 K delta-sidecar、双执行器、SQLite 高水位、flock 排队/超时 fail-loud、不做清单。
- `docs/debates/DEB-20261214-full-chain-log-record-review.md` N1/N5/§13/§14：G-02 自愈缺口、备份容量与 raw_artifact 排除、压缩/CRC/原子/100MB 闸、自然恢复未验。
- `docs/debates/DEB-20261216-end-to-end-control-and-evidence.md` §8：G-02 rc/MainPID/非零退出已修；RESTART 后启动冒烟整合仍未做；Dashboard socket 空闲退出属设计。
- `docs/debates/DEB-20261228-push-inventory-and-delivery-cleanup.md` §1–§7：推送盘点、失败不消耗幂等、内容版本回执、Hermes 预写签名/REAL deal_id/存量旁路未闭环、重启激活回执。
- `docs/debates/DEB-20261223-push-versioned-delivery.md` §1–§7、`DEB-20261217-review-notification-clarity-and-delivery.md` §14：生成≠送达、失败补发读已存 JSON、`--no-push` 审计输入、催办投递后才 commit。
- `docs/ops/DST-CRON-AUDIT-20261101.md`、`docs/decisions/UE-DA-CRON-TIMING-20260909.md`、`docs/CONTROL-LOOP-LEDGER.md`、`docs/references/crontab-loop-baseline.txt`：DST 显式 ET 锚点、UE→DA 供给时序、ET 日历/假日/半日、台账与棘轮基线边界。
- `docs/ARCHITECTURE.md` §3：退出快环文档另记“yaml 现值 10s，代码默认 20s”，与能力审计“默认 20s”并存 ⇒ 当前有效值须 L8 核。

### 6.2 设计初衷与目标拓扑

L5 要回答的不是“进程是否 active”，而是：**谁在什么时间、以什么身份、消耗什么资源、把意图变成可审计的执行/交付/恢复；失败时谁独立兜底。**

目标拓扑沿用 L0/L1 已确认边界：

```text
最小实时内核
  数据/报价/新鲜度 → 规范化 Instruction(decision_id)
    → 确定性 preflight/trigger/fee/quote/risk gates
    → Playbook 唯一执行（durable attempt/intent/close_key/CAS/BOOKED）
    → 持仓/退出/成交对账 → append-only events/metrics/PushHub

两个离线工作面
  盘前供给：候选预筛 → 有新增输入才 LLM → 最小 Instruction/bridge
  盘后/周度结算研究：确定性日报/结算/净额/IC/周报；到期项走既有 auto_adjudicate

独立安全与观测
  kill/资本/日亏/报价龄/未知态/幂等/对账硬约束
  PushHub 默认静默 + 回执；watchdog freshness/liveness；system cron 备份/哨兵/故障兜底
```

关键取舍：

1. **实时内核最小化**：多角色复盘、通用 LLM、全历史 JSON 聚合、周报、研究 replay、长 prompt 生成、非必要影子结算不进实时关键路径。
2. **调度器是宿主，不是策略权威**：systemd/cron/Hermes 只负责何时调用谁；下单/持仓管理权威仍是 Playbook；判据/毕业/退役权威仍是预注册＋人工裁决。
3. **单业务执行器＋独立兜底**：健康时不重复业务扫描；Hermes 全挂时独立层仍须告警。不能靠 PushHub 去重允许双跑。
4. **保留必要旧设施**：`scan_loop` 寄宿复盘/快照/心跳/财报刷新不可整体 gate；遗留/手动仓退出、共享价格/退出屏障/对账不可因“旧”误删。
5. **不新建平台**：不新增第二套调度器/SSOT/判分器/通知平台/agent 平台；复用既有 Hub、台账、注册表、carrier/runbook。

### 6.3 调度宿主与时间契约

#### 实时 service

- `ftseek-us` 是调度核心。**1s 是调度 tick，不是每秒下单**；常规入场间隔、相位、幂等、确认门保留。既有设计：独立入场执行循环每秒驱动，普通执行约 180s，entry-confirm ready 后可在下一 tick 提前派发；确认 sweep 约 10s。
- 退出快环独立于 housekeeping 长尾。能力审计记“默认 20s 退出宿主”；`ARCHITECTURE.md` 另记“yaml 现值 10s、代码默认 20s”。**当前有效间隔是 V5，不得凭文档宣称现网 20s 或 10s。**
- durable intent/close_key/CAS/BOOKED、双腿/部分成交守恒、重启续接在途出场是 L4 已确认契约在 L5 的宿主落点。
- `scan_loop` 保留运行：它不只做信号研究，还独家驱动日/周/月复盘、持仓快照、看门狗心跳、财报日历刷新。整体 gate 会误伤 housekeeping。
- Dashboard socket 8901 空闲退出属 socket 设计，不是故障；`ftseek-dashboard.socket` active/listening 与主服务 active 均不等于全链健康。

#### system cron

- 职责：供给/刷新/结算/备份/freeze sentinel/独立活性与故障兜底。盘后/结算类常见 CST 周二–周六（`2-6`）对应 ET 周一–周五盘后；**不能把 CST 星期直接当 ET 星期**。
- 新增 cron 必须入 `CONTROL-LOOP-LEDGER`；确实不便挂行才进棘轮基线并带理由/出处。基线是“锁住存量、防新增无处可藏”的棘轮，**不是当前调度权威**。
- 延长时段退出载体等使用 ET 会话日历，处理 DST/假日/半日；父超时链条须单调（如 cron 240 > shadow 180 > 子进程限价 60），只抬一层会制造孤儿单＋零证据。
- 周末/假日/非交易时段无产物可能是设计内静默；必须与生产者死亡、主动暂停、退役车道、测量缺口分类。

#### Hermes jobs / runbooks

- 职责：DA carrier、盘后综合复盘、告警/周报等载体。现役以 no-agent carrier＋短 repo runbook 指针为主；**prompt 不是权威**，不得复制治理规则形成第二权威。
- 仓外 DA 真路径 `/root/.hermes/skills/deep-stock-analysis/scripts`，经 `ops/hermes/da_main_carrier.py` 调用；仓内/线上 carrier 副本须 cmp/sha 对账。仓外 skill 不受仓内五道门默认覆盖，版本/测试/回滚须单独留痕。
- 历史双季 CST 双挂、已停用 EST carrier、已退役 fresh-event 串接等留痕不得被误读为现役并行。

#### 时间/供给顺序

- ET 锚点优先；CST 是宿主时区。DST 切换须显式平移：11-01 EST 审计将显式 ET 锚定任务整体 +1h CST，以保持 ET 语义不变；不得手写散落偏移。
- 半日/假日/周末由 ET 日历显式判定；日历故障不得伪装成“今天无事”（F20：任意异常 rc 当假日静默是脏设计）。
- UE→DA 历史 EDT 时序 precedent：`gen_event_symbols` 18:30 CST → UE-1 `--da-feed` 19:40 → DA 20:00（实测约 19min）→ bridge push 20:55 → 盘前检查 21:00/21:05 → UE-2 inject 21:10 → 开盘 21:30 → 首入场窗 21:35 → confirm 21:40。**DA 不能随意后移**，否则 bridge 晚于首入场窗会退化成 fallback。EST 季显式 ET 锚点整体 +1h CST；当前逐行接线是 V5。
- UE feed age 守卫 30h→3h 的设计意图是把“静默吃陈旧候选”变成“可见拒绝”；`da_feed` 排除 score/report，UE-1 跳过 R5 快照，避免双评/双计/canonical 污染。这些是供给契约，不是经济 PASS。

### 6.4 激活与部署真实性

- **工作树干净/commit/push ≠ 运行进程已加载同一版本。** 源码锚点、提交身份、运行进程身份是三类证据。
- 主服务已 import 的 `app/` 模块变更：须 `systemctl restart ftseek-us`＋启动冒烟；不得用 `python main.py --start/--stop` 或 `./start.sh`。
- scripts-only 独立进程：下一自然 cron tick 新进程加载新代码，通常无需主服务重启；但**自然 tick 跑通 ≠ 经济 PASS，也不等于主服务已激活**。
- 仓外 DA skill/carrier：须版本/hash/cmp/备份/回滚留痕；不能以仓内测试绿代替仓外真身一致。
- 重启前双核：①未平仓/在途出场 SQL；②`git status --porcelain -- app/ scripts/` 改动确实是自己要上线的，不许夹带其他 agent WIP。
- 重启成功 = rc 成功＋MainPID 变化＋启动冒烟通过（近期文档回执 8/8）。失败须非零退出、不报成功；尝试冷却与成功状态分离。
- G-02 部署漂移自愈：安全窗 CST 09:00–12:00（含周末）、drift>120s、冷却 6h、用 systemctl。rc≠0/MainPID 未变→失败/nonzero 已修；**自愈后启动冒烟整合＋送达回执仍未闭环**。人工按需重启不受 G-02 自动安全窗机械限制，但仍须双核＋冒烟。

### 6.5 推送与投递契约

- 新增推送必须走 `app/push/` hub，默认无料不推；禁止直连 notifier/自写 webhook。存量旁路按“谁先出 bug 谁先迁”，不一刀切删除安全兜底。
- `target_channels` 字符串/未知通道 fail-closed；按目标集合隔离 dedup；显式多目标必须全部送达，部分成功返回 False；失败不得消耗幂等/冷却/里程碑。
- **生成≠执行≠送达≠裁决**。报告文件存在只代表 GENERATED；同步确认成功才写 DELIVERED；失败补发读取已保存 JSON，不重新执行生成、模型分析或教训写入。
- 内容版本：`report_date + content_sha256 + channel`；业务订正标 supersedes，生成时间变化不构成新版本；旧无哈希回执只迁移，不盲目补发历史。
- 已修（文档回执，非本轮重验）：DA bridge `push_failed`、Playbook 盘后 None/False、REAL `alert_delivered`、健康/心跳/活性/DA 链/LLM 成本迁 Hub、锚点独立推送态、周/月内容哈希、`post_market_audit --no-push`＋业务 sha 跨重启、Hermes Step1 审计只作输入、催办投递后才 commit。
- 仍开放：Hermes 生成器预写签名→统一 pending→delivered outbox；REAL LiveDeal Hub vs PositionSync 重复风险须 deal_id 实证；Edge 周报/PositionSync/Dashboard/UE/RSSHub/备份/紧急回退等存量旁路；报告哈希尾换行未全局规范化；自然投递窗待验。

### 6.6 看门狗与可观测性

- watchdog 测 freshness/liveness，不冒充业务健康；`latest.json`≠底表；CB 活性看 triggered/computed_at，不是 latest 刷新。
- 退役车道不是“记录器停摆”；DA 供给门故意跳过不是生产者死亡，而是测量缺口；主动暂停 disabled 静默，退役任务不被兜底复活。
- error_alert 条件兜底已部署：system 四窗健康只读回执，失鲜/失败/不可读才接管扫描；Hermes 正常业务扫描。初版 max_age 1200s 违反 15min 目标；第三批已按 completed 900s/active 180s、最新 activity、全 active 扫描、delivery failed/unknown/missing degraded 整改。**Hermes outage 真实注入仍未验**；K4 alerted 未 ACK 仍挂账。
- 日志按首发生/状态变化/周期汇总/恢复，不按 10s 心跳复制堆栈；失败计数供 watchdog，不得静默吞错或降低正常退出监控频率。
- 启动消费者弱段匹配不得声称“所有关键配置均有代码消费者”；精确消费靠注册/契约/基数自检，不是泛 grep 假阳性。

### 6.7 资源、备份与恢复

- L4 已确认的 12.7s 级 swap 放大 GIL 停顿是**安全相邻风险**：期间退出监控/心跳静默，不只是吞吐问题。
- settler 流式化＋日 K delta-sidecar 已部署（文档回执）；GC/内存自然窗、跨进程 parent 快进、settler 产物等价仍待验。冷启动全量水合成本也须约束。
- 不给交易主进程设可能 OOM-kill 的硬内存帽；不优先关 GC/调 GC 参数掩盖整文件读写放大；不通过拉长退出间隔、放松报价新鲜度、吞异常或降低数据质量门换性能。
- 重型夜间任务排队闸：`flock` 是排队而非静默跳过，等待超时 rc≠0 fail-loud。轻探针/测试门的 `flock -n` 跳过是防叠加的另一契约，须显式分类，不冒充业务执行。
- 备份：一致性副本 gzip＋CRC＋原子替换；异机快照仅纳入 CRC/逐字节一致/小于 100000000 字节的 gzip；缺副本/stat 失败/部分批不假成功，上一完整批保留。
- 异机恢复按设计剥掉 `raw_artifact` 再 VACUUM ⇒ 恢复不含事件原文；自然异机推送/拉取恢复演练未验，不得宣称已容灾。
- SQLite 是空间高水位与索引不匹配，不是无界泄漏；retention 索引已补，VACUUM 低峰按 freelist 阈值，不做盘中紧急收缩。
- GC P4 资源治理只允许低峰评估非生产 dev 资源上限/迁出/扩容；不擅杀生产进程，不新增调度平台。

### 6.8 口径不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I5-1 | 调度宿主≠策略权威；Playbook 唯一执行；`scan_loop` housekeeping 保留；1s tick≠每秒下单 | cron/Hermes/prompt 自造下单权；整体 gate scan_loop；把 tick 当订单频率 |
| I5-2 | 单业务执行器＋独立兜底；健康不重复扫描；Hermes 全挂仍须告警；暂停/退役不复活 | 双执行器靠 Hub 去重；删掉最后独立告警人；兜底复活退役 job |
| I5-3 | ET 锚点/DST/假日/半日/周末显式；供给顺序与新鲜度可见；无产物≠死亡 | CST 星期当 ET；手写偏移；陈旧 feed 静默降级；日历 rc2 当假日 |
| I5-4 | 激活真相分层：app 重启＋冒烟；scripts-only 自然 tick；仓外 skill 版本/cmp；commit/push≠进程加载 | 工作树绿当已上线；scripts tick 当主服务激活；仓内测试代仓外真身 |
| I5-5 | 重启成功=rc+MainPID 变化+冒烟；G-02 失败非零、不报成功；尝试冷却与成功态分离 | rc=1 旧服务 active 报成功；失败写成功冷却；自愈无冒烟/回执 |
| I5-6 | 生成/执行/送达/裁决分维；失败不消耗幂等；补发读已存产物，不重跑模型/教训 | 生成即 delivered；预写签名；失败吞掉后续补发；催办生成即占额 |
| I5-7 | watchdog 测 freshness/liveness，不冒充业务健康；latest≠底表；retired/intentional skip 分类 | latest 刷新当 CB 活性；退役报停摆；供给跳过报生产者死亡 |
| I5-8 | 资源等待受安全预算约束；退出/心跳不被 GC/额度空等无限阻塞；不硬 OOM 帽/不放松安全门换性能 | 12.7s GIL 静默；N×30s 空等；拉长退出间隔；吞异常换吞吐 |
| I5-9 | 备份完整性 fail-close；部分批≠完整；恢复范围显式；异机演练未验≠已恢复 | 压缩失败仍推 raw；缺副本假成功；宣称含 raw_artifact 恢复 |
| I5-10 | 新 cron/prompt 字段/config key 须有消费方/台账/六面；基线是棘轮不是现役权威 | 新环路无台账；write-only 字段；基线当现行调度；弱扫描假健康 |
| I5-11 | 不新建平行调度器/SSOT/判分器/agent 平台；临时并行须有退出门 | 第二套证据工厂/ scorer；EXT 例外永久化；prompt 复制治理权威 |
| I5-12 | Dashboard socket idle 退出是设计；service active≠全链健康；历史 PID/测试数≠当前运行证明 | socket 空闲退出报故障；active 当全链正常；旧 MainPID 当现网 |

### 6.9 四类隐患：L5 设计级扫描

#### 硬编码候选

- 刻意常量：ET 锚点/DST 平移、G-02 安全窗 09:00–12:00 CST/drift>120s/cooldown 6h、退出默认 20s（yaml 现值 10s 文档漂移）、入场 1s tick/约 180s interval/confirm sweep 约 10s、UE feed age 3h、error_alert completed 900s/active 180s/系统四窗相位、backup <100MB、超时单调链 cron240>shadow180>子60、盘后 cron `2-6` 语义。
- 风险候选：常量散落 config/代码/文档/prompt/注释；历史双季 CST 双挂与 ET-pinned 载体并存；stale baseline/magic DB/skill paths；资源帽/并发闸提案值未签。
- 待 L8：哪些常量有单一权威与契约断言，哪些是漂移副本；当前有效退出间隔/入场相位/供给 cron 逐行核。

#### 脏设计候选

- 双执行器：error_alert 已条件兜底但 outage 未验；insider/scorecard system 侧已注释，仍须产物/推送逐时点对拍。
- 生成=送达：主日报/审计/锚点等已修，Hermes 生成器预写签名仍 open。
- G-02 假成功已修，但自愈冒烟整合＋送达回执未闭环。
- 弱消费扫描假健康（F23）；alpha 载体任意异常 rc 当假日静默（F20）。
- 退役车道报停摆、DA 故意跳过报生产者死亡：叙事已修，自然窗仍待验。
- 高频退出 tick 反复构造 ledger/DDL（F24）：可能增加锁/连接工作，未测经济影响。
- 备份容量有工程缓解，异机自然推送/恢复未验；REAL deal 重复风险须 deal_id 实证。
- stale OKR prompt/runbook 指针：须精确改指针，不得整段盲删。

#### 死物候选

- EOD producer stub/死队列历史留痕；W7/tripped hard-stop job disabled 状态保留；insider/scorecard cron 注释行；已退役 fee_unit/scorecard 基线注释行。
- 陈旧 DB/死字段/write-only 指标/archive/backups；旧记忆/skill 越权配方应去现役化，不删除历史证据。
- **旧≠死；禁用≠可删；KILLED≠停采。** 删除/退役前六面零引用；不可读外部面=未决，不是零。

#### 架构腐化候选

- 平行调度器/SSOT/证据工厂/判分器/agent 平台；prompt 副本成为第二权威。
- 临时并行永久化：EXT 例外、手动 REAL 路径、旧管线共享设施缺少显式数据/退出边界。
- 测量反客为主 gating；record-only 静默接闸；亏损后默认再加门/影子/agent 流程。
- 复杂度增长没有净期望证据支撑；facade 行数下降冒充解耦。

### 6.10 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V5-1 | 当前 crontab/systemd/Hermes jobs/unit/env 逐行接线与启用态 | L8 | 不凭文档/基线宣称现网调度 |
| V5-2 | 当前有效退出间隔（yaml 10s vs 默认 20s）、入场 180s/confirm sweep/1s tick 相位 | L8 | 文档漂移须运行态/配置核 |
| V5-3 | error_alert 自然 health/stale 相位、Hermes outage 注入、K4 alerted ACK | L8 | 隔离测试≠自然故障验收 |
| V5-4 | G-02 自愈冒烟整合与送达回执 | L6/L8 | 行为变更须影子＋审批 |
| V5-5 | auto_adjudicate due-surface/whitelist/spec 完整性与激活门 | L6 | reliability 已补≠可激活 |
| V5-6 | push 自然投递、Hermes pre-write outbox、REAL deal_id、存量旁路、哈希尾换行 | L6/L8 | 不手工触发真实推送 |
| V5-7 | backup 异机自然 push/recovery drill＋长期容量 | L8 | 压缩/CRC 绿≠异机恢复 |
| V5-8 | GC/memory 自然窗、delta parent 快进、settler 产物等价 | L8 | 隔离基准≠生产自然窗 |
| V5-9 | 当前供给 cron/DST/half-day/holiday ordering、UE age/da_feed 排除 | L8 | 历史 precedent≠当前接线 |
| V5-10 | 仓外 DA skill 版本/cmp/bridge identity | L8 | 仓内绿≠仓外真身一致 |
| V5-11 | 当前 service/MainPID/socket/smoke/四锁 env | L8 | 历史 PID/回执≠当前运行证明 |
| V5-12 | test DB exemptions/out-of-repo Hermes DB/pre-commit WIP/weekly equivalence | L6/L8 | 不夹带他人 WIP，不新增平台 |
| V5-13 | 低峰 dev 资源帽/并发闸 | L6 | 只评估非生产，不杀生产 |

### 6.11 本层出口建议

若用户接受 §6.2 目标拓扑、§6.3 调度/时间契约、§6.4 激活真实性、§6.5 推送契约、§6.6 观测契约、§6.7 资源/备份契约与 §6.8 不变量，建议 L5 判：

**PASS_WITH_RISKS**

风险接受条件：

- V5-1～V5-13 不阻塞进入 L6，但必须在对应层核验；
- 已修项以既有文档回执为据，本轮不重新验证运行态；自然窗/故障注入/异机恢复挂起，不宣称已根治；
- 任何后续层若反证 I5-1～I5-12，或证实平行调度/第二权威/生成假送达/假重启成功/退役复活/资源等待击穿安全预算，退回 L1/L2/L4/L5 重裁；
- 本层不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布、设资源帽、合并调度器或新建平台。

待用户裁决：确认 L5 后进入 L6（演进治理、实验与退役）；若需修改运行拓扑/调度/资源契约，继续停在 L5；若反证上层，退回上层。

### 6.12 用户裁决（2026-12-29）

用户回复：「继续」。

本轮解释：

- L5 目标拓扑、调度/时间契约、激活真实性、推送/观测契约、资源/备份契约、I5-1～I5-12 与风险接受条件确认通过，判 **PASS_WITH_RISKS**。
- V5-1～V5-13 挂起到对应层核验；已修项以既有文档回执为据，不宣称本轮重验运行态；自然窗、故障注入与异机恢复不宣称已根治。
- 本确认不授权代码/config/cron/DB/prompt 修改、重启、交易、推送、退役、发布、设资源帽、合并调度器或新建平台。
- 当前进入 L6（演进治理、实验与退役），不直接跳入代码细节。

## 7. L6 · 演进治理、实验与退役（已确认）

### 7.1 证据边界

本轮只读治理与决策文档，未打开 `app/`、`scripts/`、`tests/` 源码，未读 `.env`/密钥，未运行服务、测试、券商或模型调用；未改代码/config/cron/DB/prompt，未重启、交易、推送、退役或发布。

主要权威依据：

- `AGENT.md` / `handoff.md` 顶部现役队列：唯一执行入口；旧 pending 不自动继承；12-29 修复回执只作既有文档证据。
- `docs/OKR-2026-11.md` §1/§5/§6/§12/§13：11 月 OFFICIAL 不可 rolling 覆盖；新 OKR 前四锁/预注册/一次一变量/影子先行继续；12-04 正式选 EXT、DA 继续 SIM、五槽收敛。
- `docs/ADJUDICATED-CRITERIA.md` A/C/D 与使用规则：已终裁判据不重辩；改判据=重裁；运维噪音登记必须有复评触发条件。
- `docs/ADAPTATION-CONTROL-LAW.md`：慢环转移函数五段；人工门最高；G5 自动改参已裁不做。
- `docs/specs/multi-agent-collaboration-charter.md`：数据口径九律、预注册、一次一变量、影子先行、落档强制。
- `docs/debates/DEB-20261204-active-queue-b-adjudication.md`：五槽、终态归账、永久仪表不得借分类扩张 alpha、fee_gate staged 停采六面审计。
- `docs/debates/DEB-20261210-evidence-factory-settlement-discipline.md` §5–10/§15–16：秘书不是法官；D1–D9/R0–R6 未签；批 1a 最小闭环与激活门。
- `docs/debates/DEB-20261212-simplification-redesign.md` §3/§5–8/§10.4/§11.2：减法优先、空转退役、auto_adjudicate reliability 子集、守卫棘轮。
- `docs/debates/DEB-20261213-ftseek-full-chain-capability-governance-audit.md` F03/F04/F18/F19/F23：Hook/测试隔离/周报复算/台账覆盖/弱消费扫描。
- `docs/decisions/RFC-20261228-sim.md` §18–19、`docs/debates/DEB-20261228-sim-payoff-and-plan-drift.md` §11：D0 真实 SIM canary 预注册与治理缺口。
- `docs/decisions/RFC-233-challenger-claim-checks.md`、`RFC-225-sim-overnight-gap-budget-canary.md`、`RFC-220/188/158`、`DEB-20261222-shadow-16-adjudication.md`、`DEB-20261204-edge-gated-frequency-no-theory-trade-less.md`。
- `docs/DOCS-GUIDE.md`、`docs/LEDGER-CALIBER.md`、`docs/CONTROL-LOOP-LEDGER.md`、`.agents/skills/six-surface-zero-ref/SKILL.md`。

12-29 已修项（REAL MU 回灌、FLAT_ALL 持久归属排除、CB triggered/computed_at、MainPID 2480483 冒烟 8/8、639 BOOKED/981 TERMINAL、`ALLOW_REAL_TRADING=False`）以既有回执为据，本轮不重验运行态；自然窗、经济结果与激活门未验，不宣称已根治。

### 7.2 设计初衷与权威栈

L6 的设计初衷不是“更多实验、更多影子、更多 agent 流程”，而是：

> **让系统在慢环上以极小增益、可证伪、可回滚、可审计的方式收敛；把测量、裁决、执行、退役分权；防止噪声放大器、僵尸尺子、平行权威与文档腐化。**

候选权威栈（上层约束下层，下层不得反造权威）：

| 层级 | 权威 | 边界 |
|---|---|---|
| 1 | 使命/OKR guardrails | OKR-2026-11 已届期，但 §1 四锁/预注册/一次一变量/影子先行在新 OKR 前继续；§5 OFFICIAL 不可 rolling 覆盖；§13 五槽 |
| 2 | `ADJUDICATED-CRITERIA` C 红线 + A 统计门槛 | 已终裁不重辩；改判据=重裁；D 类噪音必须有复评触发，不许无条件掩盖 |
| 3 | 宪章九律 + 适应律五段 | 触发→证据→增益上限→验证→回滚；人工门最高；G5 自动改参不做 |
| 4 | `shadow_registry` SSOT + DEB/RFC 预注册 | 注册/判据/死线/状态只认既有 SSOT；不得平行 JSON 复制判据/死线 |
| 5 | `handoff.md` 顶部现役队列 | 唯一执行入口；历史条目只作证据；旧「下一步」须后续凭据核对 |
| 6 | prompt/runbook/baseline | 指针/棘轮/测量，不是策略权威；基线只许减少不许新增，healing 不自动改基线 |

非目标：

- 不自动改参、自动转正、自动 KILL、自动停采、自动删除。
- 不新建平行证据工厂/判分器/调度器/agent 平台；不微服务化或大爆炸重写。
- 不以文档数量、注册表原始计数、服务活性、推送数量冒充收敛或经济成功。
- 不把评审确认、方案批准、L5「继续」解释为实施/激活/退役/REAL 授权。

### 7.3 实验分类与五槽对账

#### 分类契约

| 类别 | 是否占决策槽 | 核心边界 |
|---|---|---|
| 决策实验 / alpha 影子 | 占五槽，或知情破例+归因影响评估 | 改变信号分布/退出/仓位/频率；预注册+单变量+经济门 |
| 永久安全/数据质量仪表 | 不占槽 | 不得借分类扩张新 alpha 影子；无毕业门不等于可接生产 |
| 治理编排基础设施 | 推荐不占槽，但 D1 未签 | 秘书不是法官；record-only；不自动翻状态/改参/停采 |
| 测量/观测字段 | 不占槽 | 须注册消费方/基数/单位；record-only 不得静默接闸 |
| 终态负结果/历史设施 | 不新增开发 | KILLED/GRADUATED/SUPERSEDED 是裁决态；采集/调度/代码另路由 |

#### 五槽：12-04 预注册槽 vs 12-29 文档口径

| 槽 | 预注册/死线 | 当前文档口径 | 不可越界 |
|---|---|---|---|
| `ext_revival_forward` | RFC-220 前瞻；2027-02-28 或原样本门 | handoff B① 继续采证；C10 历史补库已关闭 | 不自动复活/放大/接实盘；EXT 是 SIM 例外，不是第二交易系统 |
| `staged_lock` | RFC-188 n≥120 或预注册时间分支 | handoff B② 经济证据未过 | 不自动转正；12-04 paired_n=0 只是历史快照 |
| `entry_confirm_forward` | RFC-158；12-04 覆盖<95% 曾 INSUFFICIENT | handoff B③ 已达样本门并 OBSERVE；继续 CI/MDE | 不扩量、不取消 holdout；当前 n/覆盖须自然结算产物核 |
| `da_frequency_cap_pivot_shadow` | 原 12-28 死线不变 | handoff A 到期结算；edge-gated-frequency DEB 仍草案待裁 | 不追样、不改阈值；草案不是 verdict；结算回执待核 |
| `be_half_at_arm_d` | 12-04 PASS_DESIGN_ONLY | 12-22 修正 FAIL→KILLED，旧 PASS 不继承 | handoff C 仍留「部分平仓可行性设计」，与 12-22「不再需要」存在队列/指针漂移；真实出场另裁 |

关键取舍：

- **原始注册表计数≠五槽收敛**。handoff B 区含大量永久测量、RFC-225 canary、RFC-221/222 等；不能把 B 区行数或 registry 总数当已收敛。
- **非五槽项目不再安排新裁决/开发工作**；存量采集按消费方六面逐步路由，不批量停。
- **永久仪表不得借分类扩张 alpha 影子**；治理编排基础设施是否不占槽仍须 D1 签批，不能默认。
- **终态槽不自动等于可复用槽**。be_half KILLED 后是否腾槽、D0 是否占槽，都须显式裁决或成文口径。

#### D0 当前治理缺口（本层只登记，不追认）

`d0_first_day_recovery` 已按 handoff A / RFC-20261228 §18 作为真实 SIM between-arm canary 在线：

- 预注册：总 eligible assignments ≥30、配对 ≥20 ET 日、结局覆盖 ≥95%，最迟 2027-09-30。
- `PASS_TO_USER`：配对 CI80 下界>0 ∧ 治疗臂自身费后为正 ∧ 尾部不恶化 ∧ 剔最佳日/笔仍正且单标的不主导；不自动转正。
- 当前 0 样本 `INSUFFICIENT` 属预期，不强行造样；胜率不是判据。

但 RFC §19.3 明确仍待用户裁：

1. **B 五槽归属**：D0 是退出侧真实实验，是否占决策槽未裁；若占槽，须明示替换/腾挪或知情破例+归因影响；若不占槽，须成文「退出侧不占决策槽」口径。
2. **D 设计转向**：§15 record-only 同仓配对影子 → §18 真实 between-arm canary，治疗仓真改退出；须显式确认。
3. **E 授权 framing**：死线 03-31→09-30、豁免时点 50/50、跨实验样本成本须 surface；**L5「继续」不构成 D0 批准**。

本层不裁决 D0 是否占槽、是否追认设计转向；只把缺口挂起为 V6-3。自然采样是否继续按既有 handoff 执行，不因本评审新增授权。

### 7.4 预注册、单变量、影子与 cohort 契约

- **阈值先写后看**：预注册冻结，窗内禁改；终裁前 2 周禁改阈值；改=重裁。用户坚持插队须记「知情破例 + 归因影响评估」。
- **样本与功效**：n<30 不结论；n≥60 才谈裁决（A1）；T+1 方向 n≥20 仅参考；单日占比>50% 属单日事件，不加门（A3）；显著≠可上门禁，须算误杀代价（A4）。
- **日聚类 + MDE 强制**：跨信号必报按日聚类值与 MDE；`|effect|≤MDE` = 不可分辨，不是证伪；`INSUFFICIENT ≠ FAIL`；费用未知不补零。
- **基线纪律**：新规则在当前已落地规则基线上算残存效应，禁止用「无任何规则」旧基线；source/cohort/config_version/era/prompt_hash 切分；A9/A10 口径不混。
- **一次一变量**：同一交易日不叠加两个改变信号分布或退出行为的变更；独立开关一行回滚；config_version 整文件哈希；冻结窗内唯一。
- **prompt = 信号源**：必须 scan-eval 离线 A/B 先行；新字段须注册消费方、基数、单位与 prompt_hash cohort；record-only 不得静默接闸。
- **费用地板**：声称期望增量 < ~10bps 费用线，即使统计显著也无工程价值；毛利救不回费用。
- **行为变更流程**：影子先行 + DEB/RFC 落档 + 用户裁 + 一次一变量；REAL 须四锁/签字；SIM canary 不是 REAL 授权。
- **反阈值购物**：亏损后不默认再加门/影子/agent 流程；不追样、不挪门柱、不事后挑臂、不以 rolling 覆盖 OFFICIAL。

### 7.5 结算与证据工厂激活门

核心原则：**秘书不是法官**。编排器只产 verdict/dossier/退役提案，不自动翻 registry status、不停采、不改参、不转正。

当前状态：

- `DEB-20261210` D1–D9 与 R0–R6 仍 **PROPOSED/未签**；批 1a 是治理编排 record-only，不是 alpha 实验；D9 明确暂不执行。
- `auto_adjudicate` reliability 子集已修（flock/run_id/hash/receipt/gaps、rc≠0 优先），但 `activation_ready=False`；due-surface/whitelist/spec 完整性仍 open；无 cron 激活。
- G1 统一结算总线未排程；G2 到期无结论→自动 KILLED 无执行器（且批 1a 不做自动 KILL）；G3 系统 cron settler 活性盲区；G4 `criteria_spec` 覆盖极小，`NO_SPEC` 诚实不臆造。

激活前必须闭合的契约：

| 门 | 契约 | 反例 |
|---|---|---|
| R0 覆盖 | pending/structured_due/unstructured_due/eligible/executed/NO_SETTLER/NO_SPEC 分列 | 未知算已覆盖 |
| R1 分母 | 仅结构化死线 + 执行资格 + 已到 expected_slot；分母 0=`NOT_APPLICABLE` 非 PASS | 把 collector-only 逾期项全算已结算 |
| R1 分子 | `settled_verdict` 与 `gap_dossier` 分列；gap≠经济结案 | R1=100% 但 backlog 纹丝不动 |
| R3 零行为 | 交易 DB/config/券商/registry status 写入=0；违反即回滚 | 编排器偷偷翻 KILLED |
| 双模式 | read-only 保留历史产物=`VERDICT_ARTIFACT`；新鲜度绑定仅 execute；execute 先认本轮 rc/timeout 再验 artifact | 旧 verdict 把失败洗成成功 |
| D4 守卫 | watchdog 基线反转须显式披露 + 棘轮/契约测试同批；否则退回编排器独立契约 | 默认改守卫基线/单槽不告契约 |
| P2 试点 | 单项影子候选 `entry_band_widen`（唯一 spec+eval+verdict）；entry_confirm 不在 auto_adjudicate 待裁面 | 未命名候选/拿 entry_confirm 冒充闭环 |
| 激活窗 | 用户指定日期 enable 后满 10 ET 日 R0–R6；期间不扩项 | 用早期排期死线缩短观察窗 |

机械过门≠行为变更：

- `exit_disable_cf` 判据全过仍 `needs_user=True`；禁用/放宽 DEAD_SIGNAL_EXIT 须另立 DEB + 用户裁。
- `da_event_prompt_canary` 质量门过≠经济转正；control 臂不足，不转常态。
- `be_half_at_arm_d` 12-04 PASS 被 12-22 修正 FAIL supersede；旧 PASS 不得继承。

### 7.6 退役与六面零引用

三视图分离，同 REGISTRY 不同轴：

1. **adjudication**：KILLED/GRADUATED/SUPERSEDED 是裁决状态。
2. **collection**：是否停采、是否保留埋点/数据。
3. **scheduling**：cron/Hermes/systemd/动态 eval 是否仍挂载。

铁律：**终态≠停采≠删码；旧≠死；禁用≠可删；KILLED≠停采。**

六面零引用（停采/归档/删除/禁用前）：

| 面 | 核对对象 |
|---|---|
| ① 仓内引用 | app/scripts/config/tests/docs 中裸名+路径两形；注册/词典定义保留，活跃消费方须路由 |
| ② crontab | 目标行本身排除后是否仍有活跃调用；/etc/crontab、/etc/cron.d |
| ③ systemd | unit/env/ExecStart 是否引用 |
| ④ Hermes prompt/jobs | jobs.json/prompt/skill 是否可读且零命中；不可读=未决 |
| ⑤ git hooks | pre-commit/pre-push 等是否调用 |
| ⑥ 调度/动态字符串 | eval_script/subprocess/新鲜度哨兵/registry 动态名/`_CONSUMER_ACK` |

规则：

- 命中或外部面不可读 = **未决，不是零**；停前审计，停后自然窗验。
- 终态仍挂载清单须有消费方或书面理由；`_CONSUMER_ACK` 只能豁免已核路由，不能掩盖问题。
- generic `latest.json/latest.jsonl` 须父目录名与文件名在同一代码体同时出现，防 basename 误配。
- YAML key 删除另须核 validator `REQUIRED_KEYS` / config_audit `_AUDIT_ITEMS` / config_defaults `CRITICAL_KEYS`；不得只删 yaml。
- 退役顺序：终态归账 → 消费方路由 → 六面零引用 → staged 停采/注释 → 观察窗 → 代码/archive 另批；历史数据/判据/负结果留痕不删。

既有执行例（文档回执，非本轮重验）：

- `fee_gate_shadow` KILLED；12-07 staged 停两条 cron（注释非删除），数据/代码/生产 fee_gate/fee_floor 不动。
- W7/tripped hard-stop jobs 12-12 停，scripts/state 保留；EOD 死队列退役，agent_bridge 其他路径保留。
- RTH fade FAIL + `collection_retired`；`eod_depth_gate`/`s1_short_after_open`/`risk_size_tier_forward` 12-04 归终态，采集/cron/config 未停。
- `be_half_at_arm_d` 12-22 KILLED，共享 breakeven 埋点未停采；旧 PASS note 是否清理待核。

### 7.7 prompt/config/doc 治理与反腐化

- **prompt 字段**：新字段须有注册消费方（如 RFC-233 checker）+ 基数 + 单位 + prompt_hash cohort；不可核写 `null` + reason，禁静默省略；record-only 不接 gate。
- **W2 基数棘轮**：基线只许减少不许新增；healing 不自动改基线；新 finding 键即告警是设计，须显式契约测试。
- **config 消费**：单一权威 + 精确消费者注册；F23 弱段匹配不得声称「所有关键配置均有代码消费者」；启动 ConfigAudit 局部绿≠全量消费证明。
- **docs**：文档即债务；一功能一现役文档；deprecated banner 不删除；不 mass backfill；历史 DEB/RFC 留痕，新裁决追加不静默改旧预注册。
- **已知 doc drift**：`LEDGER-CALIBER` 旧 `net=realized_pnl-COALESCE(fees_est,0)` 与 L3「费用未知不补零」冲突；旧 EXT bypass 文字与现行 admission/黑名单治理漂移。本轮登记，不修旧 doc。
- **stale OKR**：weekly runbook 输出格式已修，但 `okr_status.py` 仍标 2026-11 current；须精确改指针，不整段盲删。
- **F03 pre-commit**：archived generator `|| true` + auto `git add` WIP + worktree≠index；先冻结 index 反例，保留安全 guard。
- **F04 测试隔离**：test DB-name exemptions + out-of-repo Hermes DB blind spot；先临时副本，再收窄存量豁免。
- **F18 周报复算**：7 vs 14 天窗口/as_of 不同，不能凭同名停任务；先对拍等价/成本。
- **F19 台账覆盖**：文本出现≠真实 owner/receipt 受控；最小收窄检查/基线。
- **GC P4**：只低峰评估非生产 dev 资源上限/迁出/扩容；不擅杀生产进程，不新增调度平台。

### 7.8 口径不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I6-1 | 演进权威栈唯一：OKR guardrails/判据字典/宪章/适应律/registry/handoff；prompt/baseline 不是权威 | prompt 自造门禁；基线当现役；rolling 覆盖 OFFICIAL |
| I6-2 | 慢环极小增益：触发→证据→增益→验证→回滚 + 人工门；G5 不做 | 每周改参；自动转正；噪声放大器 |
| I6-3 | 五槽收敛：决策实验占槽或知情破例；永久仪表/治理编排不借分类扩张 alpha；raw count≠收敛 | B 区全算实验；非五槽新开发；registry 总数冒充收敛 |
| I6-4 | 预注册冻结：阈值先写后看，窗内禁改；INSUFFICIENT≠FAIL；abs(effect)≤MDE 不可分辨 | 亏损后挪门柱；追样；事后挑臂 |
| I6-5 | 一次一变量 + cohort：config_version/source/era/prompt_hash 切分；基线=现役规则 | 同日叠两退出变更；混时代；无规则基线 |
| I6-6 | 测量≠决策：record-only 字段须消费方/基数/单位；不得静默接闸；质量门≠经济门 | claim_checks 接 gate；quality_score 假修复 |
| I6-7 | 秘书不是法官：编排器只产提案；不自动翻 status/停采/改参/转正；R1 PASS≠backlog 缩小 | gap_dossier 当结案；auto KILL 执行器 |
| I6-8 | 激活分层：reliability 修≠可激活；due/whitelist/spec/R0–R6/用户日期；read-only 历史产物保留 | 旧 verdict 洗失败；未签 cron 上线 |
| I6-9 | 终态≠停采≠删码：三视图分离；六面零引用；不可读外部=未决 | KILLED 即删码；停共享设施；basename 误配 |
| I6-10 | 退役 staged + 留痕：先停采观察再代码/archive；历史数据/判据/负结果不删；YAML key 三面核 | 批量停写方；删历史；只删 yaml |
| I6-11 | 文档一现役 + 棘轮：deprecated banner 不删；基线只减不增；healing 不改基线；弱扫描不假健康 | 多份 SSOT；自动扩基线；ConfigAudit 全量绿 |
| I6-12 | 经济证据高于叙事：净期望/费用/滑点/日聚类/MDE/误杀/尾部；活性/推送数/注册表数不冒充成功 | 胜率高即转正；EXT 尾部冒充 DA edge |
| I6-13 | 授权不继承：评审通过≠实施；L5 继续≠D0 批准；方案批准≠立即激活；旧 pending 不自动续做 | 把「继续」当 REAL/退役/改参授权 |
| I6-14 | 反腐化方向：减法优先/复用现有件/不新建平行平台；复杂度增长须净期望证据；facade 行数下降≠解耦 | 第二证据工厂/agent 平台；微服务大爆炸 |

### 7.9 四类隐患：L6 设计级扫描

#### 硬编码候选

- 刻意常量：五槽名单与死线（2027-02-28/09-30/01-31 等）、n≥30/60/120、CI80/MDE80、费用地板 ~10bps、R0–R6 门、expected_slot/timeout、W2 基数阈值、D0 50/50、RFC-225 0.15%/q99 地板 2%/生命周期至多一次。
- 风险候选：死线/阈值散落 OKR/DEB/RFC/registry/handoff/prompt；be_half 旧 PASS note 未清；LEDGER-CALIBER 旧公式；stale OKR 指针；magic DB/skill paths；D0 死线修正未裁。
- 待 L8：哪些常量有单一权威与契约断言，哪些是漂移副本；registry note 与 ADJUDICATED/handoff 是否一致。

#### 脏设计候选

- D0 五槽归属/设计转向/授权 framing 未裁但已在线采样。
- handoff C `be_half` 可行性设计与 12-22 KILLED/「不再需要」漂移。
- evidence factory D1–D9 未签但 reliability 已修，易误读可激活；R1 gap_dossier 可假 100%。
- D4 watchdog 反转未披露；read-only/execute 新鲜度语义混用风险。
- LEDGER-CALIBER 旧净额公式/EXT bypass 文字与 L3/L1 冲突。
- F03 Hook 吞失败/暗 stage；F04 DB 豁免/仓外盲区；F18 同名不同窗；F23 弱消费扫描假健康；F19 文本存在≠覆盖。
- 永久仪表借分类扩张 alpha；非五槽新开发；raw registry count 冒充收敛。

#### 死物候选

- KILLED 仍挂载采集/cron/config（fee_gate/eod_depth/S1/risk_size/be_half）；W7/tripped disabled jobs；EOD producer stub；旧 PASS note；stale OKR runbook/`okr_status.py`；archived generator；陈旧 DB/死字段/write-only 指标。
- **旧≠死；禁用≠可删；KILLED≠停采。** 六面不可读=未决，不是零；删除/退役前必须路由消费方。

#### 架构腐化候选

- 平行 SSOT/判分器/证据工厂/调度器/agent 平台；prompt 副本成为第二权威。
- 测量反客为主 gating；record-only 静默接闸；秘书变法官。
- 临时并行永久化（EXT 例外、D0、手动 REAL）；复杂度增长没有净期望证据支撑。
- 文档债务/多现役 SSOT/基线自动扩/弱扫描假健康；僵尸尺子悬置不裁。

### 7.10 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V6-1 | 当前 registry 全量计数/status/ADJUDICATED note 与 handoff 一致性（含 be_half 旧 PASS note、exit_disable_cf needs_user） | L7/L8 | 不凭 12-04 125 项快照宣称当前收敛 |
| V6-2 | 五槽现役台账：每槽当前 n/覆盖/CI/MDE/死线结算回执；entry-confirm OBSERVE 自然产物；da_frequency 12-28 到期结算 | L8 | 文档口径≠本轮重算 |
| V6-3 | D0 五槽归属/设计转向/死线修正/授权 framing 用户裁决 | L6 decision | 不追认；L5 继续≠D0 批准 |
| V6-4 | D0 自然 eligible 分配/50-50/patient/旧实验排除/RFC-225 跳过 | L8 | 0 样本 INSUFFICIENT 不造样 |
| V6-5 | evidence factory D1–D9/R0–R6 签批与激活日期；due-surface/whitelist/spec 完整性；activation_ready | L6 decision/L8 | reliability≠激活 |
| V6-6 | auto_adjudicate read-only/execute 双模式回归、D4 棘轮/契约、P2 entry_band_widen 影子 | L8 | 不默认改 watchdog |
| V6-7 | LEDGER-CALIBER 旧净额公式/EXT bypass 文字修订与消费方 | L6/L8 | 本轮不修旧 doc；L3 契约优先 |
| V6-8 | stale OKR 指针：`okr_status.py` 2026-11 current、weekly runbook 残留 | L8 | 精确改指针不盲删 |
| V6-9 | F03 pre-commit index/worktree/吞失败/auto git add；F04 test DB/Hermes DB 盲区 | L8 | 不夹带他人 WIP |
| V6-10 | F18 weekly 7/14 天 as_of 等价；F23 消费谓词精确性；F19 owner/receipt 覆盖 | L8 | 同名不停任务；弱扫描不假健康 |
| V6-11 | RFC-225 自然 position-nights/CI/MDE/winner-miss/剔 top2；当前 −138.52/MDE41.11 不可判 FAIL | L8 | 不加过滤/不追正 |
| V6-12 | RFC-233 自然 claim_checks M1–M6、prompt_hash cohort、全期重扫/远期 deadline | L8 | record-only 不接 gate |
| V6-13 | V4-2 六日亏权威合并、V4-3 FLAT_ALL/SIM 5→3/owner-aware auto-flat 未批 | L4/L6 decision | 不在 L6 默认实施 |
| V6-14 | RFC-226 冷票日 K 分流 A/C/影子阈值/KR4 编额；ADV/kill-semantics 余项 | L6 decision/L8 | 另批不继承 |
| V6-15 | 六面当前外部可读性（Hermes jobs/prompts、git hooks、systemd、动态字符串）与 terminal-still-mounted 消费方 | L8 | 不可读=未决不是零 |
| V6-16 | prompt/config 新字段消费方注册/基数/单位/YAML key 三面 validator | L7/L8 | 无消费方不新增字段 |

V5-4（G-02 自愈冒烟+回执）、V5-5（auto_adjudicate 激活）、V5-6（push outbox/deal_id/存量旁路）仍开放，不在本层重复展开；涉及行为变更仍须影子+审批。

### 7.11 本层出口建议

若用户接受 §7.2 权威栈、§7.3 实验分类/五槽对账（含 D0 缺口只登记不追认）、§7.4 预注册/单变量/cohort 契约、§7.5 结算与证据工厂激活门、§7.6 退役六面、§7.7 prompt/config/doc 治理与 §7.8 不变量，建议 L6 判：

**PASS_WITH_RISKS**

风险接受条件：

- V6-1～V6-16 不阻塞进入 L7，但必须在对应层核验；D0 五槽归属与证据工厂激活仍是未批准决策项。
- 已修项以既有文档回执为据，本轮不重验运行态；自然窗、经济结果、激活门不宣称已根治。
- 任何后续层若反证 I6-1～I6-14，或证实平行权威/自动改参/record-only 接闸/未签激活/KILLED 即删/文档假 SSOT，退回 L1/L3/L4/L5/L6 重裁。
- 本层不授权代码/config/cron/DB/prompt/env 修改、重启、交易、推送、退役、发布、设资源帽、合并调度器、新建平台、追认 D0、签批证据工厂。

待用户裁决：确认 L6 后进入 L7（模块结构与接口设计）；若需修改演进治理/实验/退役契约，继续停在 L6；若反证上层，退回上层；若要求裁 D0/证据工厂，另开一次性决策，不在评审确认中默认授权。

### 7.12 用户裁决（2026-12-29）

用户回复：「继续」。

- L6 权威栈、实验分类/五槽对账、预注册/单变量/cohort、结算与证据工厂激活门、退役六面、prompt/config/doc 治理与 I6-1～I6-14 确认通过，判 **PASS_WITH_RISKS**。
- V6-1～V6-16 挂起到对应层核验；D0 五槽归属/设计转向/授权 framing 与证据工厂激活仍是未批准决策项，不因「继续」追认。
- 本确认不授权代码/config/cron/DB/prompt/env 修改、重启、交易、推送、退役、发布、设资源帽、合并调度器、新建平台。
- 当前进入 L7，不直接跳入代码细节。

## 8. L7 · 模块结构与接口设计（已确认）

### 8.1 证据边界

本轮只读治理/决策文档与 L1 已确认的目录归属清单；未打开 `app/`、`scripts/`、`tests/` 源码内容，未读 `.env`/密钥，未运行服务、测试、券商或模型调用。

主要依据：

- 本 DEB §2 L1：D1–D12 领域、全 app 目录归属、权威源、允许/禁止依赖、E1-1～E1-4。
- 本 DEB §6.2 L5：最小实时内核 + 两个离线工作面 + 独立安全/观测。
- `docs/debates/DEB-20261212-simplification-redesign.md`：目标架构、退役候选、调度去重、config/registry/prompt 治理、DA 主链 canonical view、skills 镜像、复盘 advisory-only。
- 本 DEB §7 L6：三视图、六面零引用、终态≠停采≠删码、授权不继承。

历史 DEB 中的源码行号、测试计数、部署回执只作**文档证据**，不是本轮重验。凡需源码/运行态证实的问题标 `V7-*`，留到 L8。

### 8.2 设计初衷与非目标

L7 要回答的不是“哪个文件太长”，而是：**模块边界是否表达写权与依赖方向；接口是否把 L2–L6 已确认的生命周期、账本、风控、调度、治理契约钉成可验证边界。**

设计初衷：

1. **模块 = 职责 + 写权 + 输入/输出契约 + 失败语义 + 生命周期。** 目录只是物理载体，不是领域权威；一个目录可寄宿多域，但每类写操作必须有单一 owner。
2. **最小实时内核**：数据/新鲜度 → 规范化 Instruction(decision_id) → 确定性 preflight/trigger/fee/quote/risk gates → Playbook durable attempt/intent/close_key/CAS/BOOKED → owner-aware 退出/对账 → append-only events/metrics/PushHub。
3. **两个离线工作面**：盘前供给（候选预筛 → 有新增输入才 LLM → 最小 Instruction/bridge）；盘后/周度结算研究（确定性日报/结算/净额/IC/周报；到期项走既有 auto_adjudicate，激活仍未批）。
4. **独立安全/观测**：kill/资本/日亏/报价龄/未知态/幂等/对账硬约束；PushHub 默认静默 + 回执；watchdog freshness/liveness；system cron 备份/哨兵/故障兜底。
5. **反腐化方向**：减法优先、复用现有件、写权先于物理拆分；facade 行数下降≠解耦；临时并行必须有退出门。

非目标：

- 不微服务化、不大爆炸重写、不新建第二套调度器/SSOT/判分器/通知平台/agent 平台。
- 不因“旧/禁用/KILLED”删共享退出、价格、对账、`scan_loop` housekeeping。
- 不把复盘/多角色辩论/通用 LLM/全历史聚合/周报/研究 replay 塞进实时关键路径。
- 不在本层授权拆包、搬模块、改接口、删死键、停采、退役、重启或交易。

### 8.3 模块归属与结构处置

全量目录归属沿用 §2.3，不重复抄表；本层只给**结构处置**。状态字母沿用 L1：G=治理文档已有归属证据，V=现役/消费方待核，F=冻结/退役候选；均非本轮源码证实。

| 模块簇 | 覆盖目录/载体 | 结构处置 |
|---|---|---|
| D1 行情供给 | `app/data`、`app/data/providers` | 单一 market data router/provider 契约；研究/执行不得各自造平行报价权威；新鲜度/额度/降级显式 |
| D2 事件供给 | `app/catalyst/sources`、`app/event_stream/sources`、`app/news_v2`(F) | 事件/催化质量标记；空/错/降级不得冒充有效事件；news_v2 文档标退役，删除前六面 |
| D3 研究/候选 | `app/llm/features`、`app/llm/prompts`、`app/plan/analysts`、`app/agents/debate`、`app/agents/voting`、`app/recommendations`、`app/decision`(部分)、仓外 DA skill、UE/EXT scripts | 只供规范化 Instruction；辩论/投票离线或异常触发；prompt 字段须注册消费方；研究不得直接下单 |
| D4 信号/因子/回测 | `app/signals`、`app/factors`、`app/backtest`、`app/analysis`、`app/analytics`、`app/strategy/pure`(F/V)、`app/us_pipeline`(F/V) | 研究产物/判分脚本；历史 cohort 口径；研究读数不得静默变成生产门；旧管线现役待核 |
| D5 指令/准入 | `app/decision`(部分)、`app/playbook` instruction/bridge/db admission | Playbook admission + sizing SSOT；size_hint 不是真 sizing；不得 raw SQL 绕过 admission |
| D6 执行/券商 | `app/playbook/playbook_service`、`app/execution`、`app/coordinator`、`app/pipeline/order_executor`、`app/web_dashboard/order` | 新仓唯一 Playbook → DualBroker；order_executor 是共享退出/紧急平仓 substrate + source_type 底线，不是第二新仓入口；看板/手动经同一权威 |
| D7 持仓/退出/恢复 | `app/playbook` exit flows、`app/pipeline/position_monitor`、`app/risk/position_exit_monitor`、`app/risk/exit_rules`、`app/positions`、`app/lifecycle`、`app/core/position_sync` | owner-aware 路由；Playbook 自管仓与遗留/手动仓分治；共享价格/退出屏障/对账保留；position_sync 不得拥有独立执行权（E1-1） |
| D8 风控/资本安全 | `app/risk`、`app/playbook` risk gates、执行底线 | 六层正交熔断；全局账户风险含所有臂；record-only 不得冒充拦截；紧急裸读是刻意例外 |
| D9 账务/对账 | `app/storage`、`app/playbook/db/price_ledger`、`app/core/position_sync`、`app/web_dashboard/live_ledger`、data DBs | broker 真值 + durable 账本分工；快照是证据不是随意覆盖权威；trade_records realized SSOT；费用未知不补零；provisional 排除 |
| D10 测量/治理 | `app/review`、`app/metrics`、`app/reports`、`app/analytics`、`app/evolution`(V)、`app/harness`(V)、`app/playbook/shadow_registry`、`app/playbook/risk_circuit_breaker.py`(record-only)、审计/结算 scripts | 只读账本/产物/回执；同一 REGISTRY 三视图；秘书不是法官；不自动改参/翻 status；risk_circuit_breaker 名如熔断实为测量，不得当 D8 权威 |
| D11 通知/交付 | `app/push`、`app/notifier`(legacy)、`app/reports` 投递、Hermes receipts、看板展示 | 新增必须 PushHub，默认无料不推；生成≠送达；存量旁路只登记不顺手迁 |
| D12 宿主/基础设施 | `app/core`、`app/config_mgmt`、`app/diagnostics`、`app/observability`、`app/shared`、`app/utils`、`ops`、`scripts`、`tests`、`config`、`docs` | scheduler 是宿主不是策略权威；utils/shared 不得藏领域决策；archive 零 import；config 单一权威 + 紧急例外；docs 一现役 |

结构重点：

- **god module 候选**：`app/playbook` 混执行/退出/风控/影子注册；`app/core` 混调度/housekeeping/对账；`app/pipeline/order_executor` 混冻结新仓与共享退出/紧急平仓。先确认写权，再谈物理拆分。
- **治理载体误植**：`shadow_registry` 属 D10，不因住在 playbook 目录获得执行权；`risk_circuit_breaker.py` 属 D10 record-only，不因名字成为 D8 拦截权威。
- **外部载体**：仓外 DA skill 与 `ops/hermes/da_main_carrier.py`/runbook 是 D3/D12 防腐边界，不是策略权威；prompt 只保留 carrier/交付/权威指针。
- **scripts/ 不按文件名归域**：必须按入口/消费方分为供给、审计、结算、启动/不变量、推送、归档候选；L5/L6 已核调度面，L8 核真实 import/调用。

### 8.4 接口契约候选

本层只钉**契约语义与写权**，不写函数签名；签名/基数/消费方留 L8。

| ID | 边界 | 必须携带/保证 | 禁止 |
|---|---|---|---|
| C7-1 | 行情/事件供给 → 研究/执行 | symbol、as_of、source、freshness、quality/degraded；空/错/降级显式 | 空数据冒充有效事件；平行报价权威 |
| C7-2 | 研究 → 规范化 Instruction | decision_id、source/cohort、symbol/side、entry/SL/TP、conditions、confidence、prompt/model/policy hash、raw checkpoint 引用；每份 analysis 只构造一次 canonical voting/instruction view，Gate/bridge/DB 共用 | 执行内核理解 prompt/研究细节；多视图各自解释；无消费方字段进契约 |
| C7-3 | admission/sizing | 确定性 preflight/trigger/fee/quote/risk；admission SSOT；真 sizing 与 size_hint 分离 | raw SQL 绕过 admission；size_hint 冒充真 sizing |
| C7-4 | Playbook → DualBroker | durable attempt/intent 先于 ACK；close_key/幂等/CAS/BOOKED；submitted≠filled≠booked | 内存态当已成交；第二新仓入口 |
| C7-5 | 退出/恢复 | owner_strategy/source_type 路由；durable exit intent/legs；部分成交/对账恢复；Playbook 自管仓与遗留/手动仓分治 | 旧组合层平 Playbook 自管仓；删共享退出/价格/对账 |
| C7-6 | broker/账本/快照 | broker 真值管外部成交/持仓；durable 账本管内部 attempt/intent/ledger；快照是证据；trade_records realized SSOT；net 仅费用已知；未知不补零；provisional 排除 | 陈旧内存/坏行伪造当前仓；快照随意覆盖历史 |
| C7-7 | 风控 veto | 六层正交；全局账户风险含所有臂；record-only 不接闸；紧急裸读刻意例外；LIQUIDATE/HALT/FLAT_ALL 语义按 L4 | 平行熔断层；测量字段静默 gating |
| C7-8 | 测量/registry | 只读账本/产物/回执；同一 REGISTRY 三视图（裁决/采集/调度）+ 终态仍挂载清单；确定性判分；提案≠裁决 | 第二套判分器/注册表；LLM 自动翻 status/停采/改参 |
| C7-9 | PushHub | outbox/receipt/deal_id；默认静默；生成≠执行≠送达≠裁决 | 新增直连 notifier/webhook；生成态去重冒充送达 |
| C7-10 | config | unified_config 单一权威 + typed config/生效值表；紧急裸读例外不泛化；死键删除同步 validator/audit/default/tests | YAML 长注释/备份/prompt 副本当权威；批量删 DA_* |
| C7-11 | scheduler/host | service/cron/Hermes/systemd 分工；单业务执行器 + 独立兜底；scan_loop housekeeping 保留；ET/DST 显式 | scheduler 嵌策略权威；健康时双业务执行器 |
| C7-12 | 外部 skill/Hermes | 仓内版本化镜像 + 部署 cmp/漂移检查；prompt fingerprint=部署文件 hash；carrier/runbook 指针；raw/analysis/prompt/model/policy hash 留证 | prompt 复制 OKR/KILLED；备份当活体；版本漂移不可归因 |

### 8.5 依赖方向与防腐边界

允许：

```text
供给/研究 → 规范化 Instruction → admission → Playbook → DualBroker → broker
风控/资本安全 → veto 执行（全局含所有臂，分臂预算可隔离）
退出/恢复 → owner-aware 路由 → 共享退出 substrate / Playbook 自管退出
测量/复盘 → 只读账本/产物/回执 → 判分/待裁/报表
通知 → 消费 outbox/receipt（默认静默）
看板/手动 → 同一执行/风控权威
调度宿主 → 承载循环/housekeeping；独立 watchdog 检查活性/回执
```

禁止：

1. 研究模块直接调用 broker 或 raw SQL 写指令绕过 admission。
2. 执行内核依赖长 LLM 分析/prompt 细节/多角色辩论。
3. 测量字段/record-only 影子静默接入决策门。
4. 旧组合退出层平 Playbook 自管仓。
5. 新增推送绕过 PushHub。
6. 以 KILLED/禁用/旧为由直接停采/删模块，不做六面零引用。
7. prompt/YAML/文档复制治理判据形成第二权威。
8. scheduler/shared/utils 中隐藏策略阈值或领域决策。

防腐边界：

- **broker/provider adapter**：外部 schema 在 adapter 翻译，领域核心不泄漏外部原始字段；执行底线 source_type 白名单保留。
- **仓外 DA skill**：canonical FeaturePack/raw checkpoint → 单次分析师 LLM → 确定性 normalize/validate → 唯一 voting/instruction view → Gate → PlaybookDB+bridge；离线 IC/replay/evidence 派生。挑战者全量双读缺增量价值证明，只允许受控影子。
- **Hermes carrier/runbook**：只保留 carrier、交付/静默约定、权威指针；执行步骤放仓内版本化 carrier/runbook；过期 OKR/终态现役化须契约检查。
- **DB/storage**：写方单一 owner；研究/看板不得 raw SQL 绕过 admission/账本；快照修正投影不等于伪造 trade_records。
- **PushHub**：新增推送唯一 hub；legacy notifier 存量旁路登记，不顺手迁。

### 8.6 拆分候选与迁移取舍

| 缝 | 当前混合职责（文档证据） | 目标缝 | 护栏 |
|---|---|---|---|
| `app/playbook` | 执行/退出/风控/影子注册/历史 | instruction/admission、execution attempt、exit/reconcile、risk gates、shadow_registry(D10) 各守写权 | registry 可暂留物理位置，但不得获执行权；先路由消费方再拆 |
| `app/core` | scheduler/housekeeping/position_sync/快照/心跳 | 调度宿主 vs housekeeping vs 对账/恢复 | scan_loop 不可整体 gate；position_sync 不得独立执行（E1-1） |
| `app/pipeline/order_executor` | 冻结新仓 + 共享退出/紧急平仓 + source_type 底线 | 显式共享退出/紧急 substrate | 不得反向复活旧主管线新仓；白名单是防线不是授权 |
| 仓外 DA skill | 四视图/重试/挑战者/typed config 缺口 | canonical view 全入口一次构造；raw checkpoint + 单一 instruction view；其余离线派生；typed config + 生效值表 | Gate 顺序是测量完整性，非已证交易 P0；输入压缩/挑战者条件化/视图去重不得捆绑 |
| `app/review`/`app/evolution` | 日报/orchestrator/review_loop/lessons 多体系 | 日报确定性；异常/状态变化才单 challenger；review_loop 只读；ActionExecutor config_tweak 不由 LLM/复盘自动触发 | 重复盘迁出前先解决 MemoryManager/agent_bridge/lessons 跨进程契约 |
| `app/push`/`app/notifier` | hub + legacy 旁路 | hub/outbox/receipt 唯一新增口 | 存量旁路只登记；生成≠送达 |
| `shadow_registry` | 同一 REGISTRY 多轴读取 | 裁决/采集/调度三视图 + 终态仍挂载清单 | 不另建影子真源；KILLED 不自动停采 |
| config | 值/历史注释/死键/紧急裸读混在一起 | 值与裁决注释分离；typed config；死键逐项同步三面 | sandbox 兼容键/紧急 regex/REQUIRED_KEYS/CRITICAL_KEYS 不误删 |

迁移规则：

1. **写权先于物理拆分**：先确认每类写操作单一 owner，再拆包/搬模块；facade 行数下降≠解耦。
2. **基线先行**：import graph/入口/消费方/契约测试/golden replay 先于改动；行为变更影子先行 + 预注册 + 一次一变量。
3. **保留必要旧设施**：scan_loop、共享退出/价格/对账、遗留/手动仓退出不可因“旧”误删。
4. **临时并行须有退出门**：EXT 例外、D0、手动 REAL、双执行器兜底不得永久化；健康时不双跑业务。
5. **退役六面**：终态归账 → 消费方路由 → 六面零引用 → staged 停采/注释 → 观察窗 → 代码/archive 另批；历史数据/判据/负结果留痕。
6. **不新建平台**：复用既有 Hub/台账/注册表/carrier/runbook；不新增第二套调度器/SSOT/判分器/agent 平台。

### 8.7 口径不变量候选

| ID | 不变量 | 反例/脏态 |
|---|---|---|
| I7-1 | 模块边界表达写权与依赖方向；目录≠权威；facade≠解耦 | 按行数拆包；shadow_registry 因住在 playbook 获执行权 |
| I7-2 | 新仓唯一链路 Instruction→admission→Playbook→DualBroker；order_executor 只是共享退出/紧急 substrate | 研究/看板/旧管线直接 broker；白名单当新仓授权 |
| I7-3 | canonical Instruction/view 一次构造，Gate/bridge/DB 共用；执行不依赖 prompt/LLM | 多视图各自解释；Gate 前缺视图假扣分；实时关键路径塞多角色辩论 |
| I7-4 | durable-before-ACK + identity/幂等/CAS/BOOKED；submitted≠filled≠booked≠fully_flat | 内存态当已成交；ACK 后才落 intent |
| I7-5 | owner-aware 退出；Playbook 自管仓与遗留/手动仓分治；共享 substrate 保留；position_sync 无独立执行权 | 旧组合层平 Playbook 仓；OVER_LIMIT_TRIM 裸 place_order |
| I7-6 | broker 真值/durable 账本/快照/缓存分工；trade_records realized SSOT；费用未知不补零；provisional 排除 | 快照覆盖历史；坏行伪造当前仓；net 用 fees_est 补零 |
| I7-7 | 六层正交风控；record-only 不接闸；无平行熔断；紧急裸读刻意例外 | risk_circuit_breaker 名当拦截；测量字段静默 gating |
| I7-8 | 测量只读；同一 REGISTRY 三视图；秘书不是法官；不自动改参/翻 status | 第二套判分器；LLM 自动 KILL；gap_dossier 当结案 |
| I7-9 | PushHub 默认静默；生成≠送达；新增不旁路 | 直连 webhook；生成态去重冒充送达 |
| I7-10 | scheduler 是宿主不是策略权威；单业务执行器 + 独立兜底；scan_loop 保留；ET/DST 显式 | scheduler 嵌策略；健康时双跑；整体 gate scan_loop |
| I7-11 | typed config/生效值表；紧急例外不泛化；死键删除同步三面；无 prompt/YAML/doc 第二权威 | 批量删 DA_*；只删 yaml；prompt 复制 OKR/KILLED |
| I7-12 | 外部 skill/Hermes 防腐：版本/cmp/hash；prompt 只 carrier；raw hash 留证 | 备份当活体；版本漂移不可归因；prompt 成第二权威 |
| I7-13 | 拆分写权先行；不大爆炸/不新建平行平台；临时并行有退出门；退役六面 | facade 假解耦；KILLED 即删；临时例外永久化 |

### 8.8 四类隐患：L7 设计级扫描

#### 硬编码候选

- 刻意不变量：四锁、紧急开关裸读、fail-close 毕业门、source_type 白名单、五槽死线、预注册阈值、费用地板、R0–R6 门、W2 基数棘轮。不应被当普通魔法数“优化”。
- 风险候选：DB/env 路径、owner/source 字符串、退出规则默认值、调度间隔、DA_* 键、prompt 治理副本散落多模块；哪些是领域契约常量、哪些是漂移副本待 L8。
- 待 L8：常量是否有单一权威与契约断言；registry note 与 ADJUDICATED/handoff 是否一致。

#### 脏设计候选

- god module：`app/playbook`、`app/core`、`app/pipeline/order_executor` 混合多域写权。
- 治理载体误植：`shadow_registry` 在 playbook；`risk_circuit_breaker.py` record-only 名如熔断。
- 泄漏抽象：utils/shared/scheduler 藏领域决策；研究/看板 raw SQL 绕过 admission；执行内核依赖 prompt。
- 重复/写-only：`_ftseek` 四视图后三套未见生产消费者（历史文档）；重复 utilities；平行报价/判分/注册表。
- 跨进程陈旧：复盘迁出前 MemoryManager/agent_bridge/lessons 契约未解决会陈旧覆盖。
- 推送旁路：legacy notifier 存量直连；生成态去重冒充送达。

#### 死物候选

- `app/news_v2` 文档标退役；EOD 死队列 producer stub；W7/tripped disabled jobs；archived generator；生产 `.bak*`/旧 carrier/prompt 副本；`us_pipeline`/`strategy/pure`/`agents/debate/voting`/`evolution`/`harness` 现役待核。
- KILLED 仍挂载采集/cron/config（fee_gate/eod_depth/S1/risk_size/be_half）不是死物；终态仍挂载须有消费方或留证理由。
- **旧≠死；禁用≠可删；KILLED≠停采。** 六面不可读=未决，不是零；删除/退役前必须路由消费方。

#### 架构腐化候选

- 平行管线：Playbook、旧 pipeline、us_pipeline、研究脚本各自解释执行/持仓/判分。
- 平行 SSOT/判分器/证据工厂/调度器/agent 平台；prompt 副本成第二权威。
- 测量反客为主 gating；record-only 静默接闸；秘书变法官。
- 临时并行永久化（EXT 例外、D0、手动 REAL、双执行器兜底）；复杂度增长无净期望证据。
- facade 行数下降假解耦；文档债务/多现役 SSOT/基线自动扩/弱扫描假健康。
- 外部 DA skill 与仓内 bridge 版本漂移；Hermes prompt 复制过期治理。

### 8.9 未知与跨层挂起

| ID | 未知 | 影响层 | 处理 |
|---|---|---|---|
| V7-1 | 各 app 目录实际 import graph/入口/现役状态（含 news_v2/us_pipeline/strategy/pure/agents/evolution/harness） | L8 | 不凭目录名宣称现役/死物 |
| V7-2 | 是否存在绕过 admission/Playbook 的写方或 broker 调用；order_executor 新仓可达性 | L8 | 若证实，退回 L1 重裁执行权威 |
| V7-3 | Instruction/Attempt/ExitIntent/ledger/push/registry/config/scheduler 接口签名/消费方/基数 | L8 | 本层只钉语义，不写签名 |
| V7-4 | `position_sync` OVER_LIMIT_TRIM 潜伏裸 place_order 与 owner-aware 路由 | L8 | E1-1 不搬/不删/不改门 |
| V7-5 | 六日亏权威的事实口径与写权（V4-2） | L8 | 不机械合并 |
| V7-6 | `risk_circuit_breaker.py` 消费方与 record-only 证明 | L8 | 不因名字当 D8 权威 |
| V7-7 | `_ftseek` 四视图消费方；canonical 全入口当前覆盖；DA_* typed config 生效值 | L8 | 历史文档≠本轮重验；不批量删键 |
| V7-8 | `shadow_registry` 物理拆分可行性/消费方；三视图当前实载 | L8 | 不另建注册表 |
| V7-9 | push legacy 旁路/outbox/deal_id/receipt（V5-6） | L8 | 存量只登记不顺手迁 |
| V7-10 | 仓外 DA skill/Hermes 版本/cmp/hash/镜像；prompt 权威副本 | L8 | 不可读=未决 |
| V7-11 | test DB/Hermes DB/pre-commit/weekly 等价（V5-12/V6-9/10） | L8 | 不夹带他人 WIP |
| V7-12 | archive 零 import/六面外部可读性；终态仍挂载消费方 | L8 | 不可读=未决不是零 |
| V7-13 | scheduler/host API 与 scan_loop housekeeping 边界；单执行器/兜底当前态 | L8 | 不整体 gate scan_loop |
| V7-14 | config 死键/validator/audit/default/tests 同步；紧急裸读保留 | L8 | 只删 yaml 不允许 |
| V7-15 | 复盘迁出前 MemoryManager/agent_bridge/lessons 跨进程契约 | L8 | 未解决不搬迁 |

V4-2/V4-3、V5-4/V5-5/V5-6/V5-12/V5-13、V6-1～V6-16 仍开放，不在本层重复展开；涉及行为变更仍须影子+审批。

### 8.10 本层出口建议

若用户接受 §8.2 设计初衷/非目标、§8.3 模块归属与结构处置、§8.4 接口契约、§8.5 依赖方向/防腐边界、§8.6 拆分候选/迁移取舍与 §8.7 不变量，建议 L7 判：

**PASS_WITH_RISKS**

风险接受条件：

- V7-1～V7-15 不阻塞进入 L8，但必须在 L8 核验；本层不宣称任何模块已现役/已死/已解耦。
- 历史 DEB 的源码/测试/部署回执只作文档证据，本轮不重验运行态。
- 任何后续层若反证 I7-1～I7-13，或证实绕过唯一执行口/平行账本/测量 gating/第二权威/未签激活/KILLED 即删，退回 L1/L3/L4/L5/L6 重裁。
- 本层不授权拆包、搬模块、改接口、删死键、停采、退役、代码/config/cron/DB/prompt/env 修改、重启、交易、推送、发布、设资源帽、合并调度器、新建平台、追认 D0、签批证据工厂。

待用户裁决：确认 L7 后进入 L8（代码细节与实证验收）；若需修改模块结构/接口契约，继续停在 L7；若反证上层，退回上层。L8 才按协议打开源码核验，仍不等于实施授权。

### 8.11 用户裁决（2026-12-29）

用户回复：「确认继续」。

- L7 设计初衷/非目标、模块归属与结构处置、C7-1～C7-12 接口契约、依赖方向/防腐边界、拆分候选/迁移取舍与 I7-1～I7-13 确认通过，判 **PASS_WITH_RISKS**。
- V7-1～V7-15 挂起到 L8 核验；本确认不授权拆包、搬模块、改接口、删死键、停采、退役、代码/config/cron/DB/prompt/env 修改、重启、交易、推送、发布。
- 当前进入 L8（代码细节与实证验收）；L8 仍为只读评审，不等于实施授权。

## 9. L8 · 代码细节与实证验收（静态评审已确认；实证验收未闭）

### 9.1 证据边界与方法

本层按协议打开源码做只读核验；不读 `.env`/密钥，不修改代码/config/cron/DB/prompt/env，不重启、不交易、不推送、不退役、不发布、不调用券商/模型。实证以**静态源码/AST/只读命令/既有文档回执**为限；不运行可能写生产 DB/触发服务/券商/模型的测试。需运行态/隔离测试才能闭环的项标 `V8-*` 或沿用 V7，不宣称已根治。

### 9.2 证据等级与范围

| 等级 | 含义 | 本轮使用 |
|---|---|---|
| CONFIRMED_STATIC | 当前 worktree 源码/AST/只读外部面可复核 | 源码锚点、AST 计数、crontab/Hermes/hooks/hash、静态 import 可达性 |
| DOC_EVIDENCE | 既有 DEB/handoff 回执，本轮未重跑 | 历史 PID、测试通过数、自然样本读数、已部署声明 |
| UNRESOLVED | 需运行态/隔离测试/自然样本/有效 env/经济判分 | 标 `V8-*` 或沿用 V4/V5/V6/V7，不宣称已根治 |

范围约束：

- 当前 worktree 含其他 agent 在途 WIP（`app/playbook`、`scripts`、`tests`、`config` 等）；本轮只读，不夹带、不修改、不提交。
- 静态证据是**当前 worktree**，不必然等于已部署生产身份；历史回执只作文档证据。
- 外部面只读检查：`crontab -l`、`/etc/crontab`、`/etc/cron.d/*`、`/etc/systemd/system`、`.git/hooks`、`/root/.hermes/cron/jobs.json`、`ops/hermes/`、仓外 DA skill 文件 hash。未读 `.env`/密钥值。
- **未运行任何测试**；测试守卫/契约测试只静态核验存在与形状，不冒充运行通过。
- 未退役/删除/停采任何目标；六面零引用未完成或外部面不可读 = 未决，不是零。

### 9.3 执行权威与最终提交边界

1. **旧主管线新仓冻结已源码证实。** `app/pipeline/order_executor.py::_submit_order`（约 3572–3594）source_type 白名单当前仅 `PLAYBOOK_SIM` / `PLAYBOOK_LIVE`；注释明确 2026-09-20 已从含 `ORB_ENGINE` 收窄为两 PLAYBOOK 来源。MAIN_PIPELINE 新仓被拦；平仓走 close_position 不经此闸。`order_executor` 仍是共享退出/紧急平仓 substrate，不是第二新仓权威。
   - **治理文档时效漂移**：`AGENT.md` 路由摘要仍写白名单含 `ORB_ENGINE`，源码已移除。L1 已把 ORB 字样定位为历史防线/兼容事实，不构成新仓授权；但摘要与源码不一致须登记为 doc debt，不在本轮擅改治理文件。
2. **EXT 是已确认 L2 SIM 例外，不是第二套交易系统。** `scripts/extended_hours_entry_executor.py`：约 4615 不写 `playbook_instructions`；约 4858–4871 最终提交前 `check_kill_switch()`，异常 fail-close；约 4874 直接 `tctx.place_order`；约 4923 admission 同源纯函数但 record-only 不拦单；约 4653/4659 写 `source_type='PLAYBOOK_SIM'`、`owner_strategy='extended_hours_entry'`。例外仍须退出门，不得永久化。
3. **手动/看板 REAL 是用户决策例外，但 kill 读失败语义偏离 I4-4。** `app/web_dashboard/manual_order_service.py:105–111` `_is_live()` 恒 True，DB 恒 live 库且与 `TRADE_ENV` 解耦；`app/web_dashboard/order/executor.py` 直接 broker place/close/protection。`ALLOW_REAL_TRADING` 只锁 AUTO，不锁手动 REAL。`validator.py:41–48` kill 检查异常仅 `logger.debug` 后继续；`write_gates.py:355–370` HK place kill 检查异常 warning 后继续。开仓前置账户/持仓权威查询 fail-close，但 kill/capital/drawdown 异常分支 fail-open；闸可被 env 关闭。HK 路由面存在，虽 cron 标 HK 停止，分类为 legacy/manual REAL，不自动判死。
4. **`position_sync` OVER_LIMIT_TRIM 潜伏执行权证实。** `app/core/position_sync.py:3751` 直接 `ctx.place_order`，remark `OVER_LIMIT_TRIM`；约 3651–3653 用 `is_playbook_open_position` 跳过 Playbook 自管仓；`app/playbook/pipeline.py:2567` 起 DB 锁/未知异常 fail-close。E1-1 仍是“对账组件藏执行权”的潜伏风险，不是本轮新上层矛盾；不搬/不删/不改门，owner-aware 收口另批。
5. **最终提交前 kill 底线部分证实。** `app/execution/dual_broker.py` 非平仓提交在 `ctx.place_order` 前检查 kill；异常 ⇒ `DEFINITIVE_REJECT` / `kill_switch_active_or_unknown`；退出/对账不被该闸阻断。`app/execution/engine.py:255–335` 入场 kill/auto 读异常 fail-close。`app/playbook/playbook_service.py:2214` 附近在 durable identity/budget 后走 DualBroker。EXT 最终 kill 存在。跨进程 kill/pause/auto 语义仍 V8。
6. **紧急三态与刻意裸读证实。** `app/us_pipeline/emergency_interceptor.py:98–150`：`RUNNING/HALTED/UNKNOWN`；读/mtime/空文件/时间戳失败 ⇒ UNKNOWN；超时自动解除仅当持久化成功才 RUNNING，否则 UNKNOWN；`check_kill_switch()` 对非 RUNNING 返回 True 禁新。三处 `auto_trading_enabled` 裸 regex（`execution/engine.py:304`、`mode_switch_service.py:406`、`routes/system.py:116`）是绕过热重载的刻意例外，不泛化为普通 config 模式。

**I4-4 实现偏差（确认）**：手动 REAL 例外允许用户自决开仓，并不等于豁免“未知控制态新仓 fail-close”。当前 `validator.py` 与 HK `write_gates.precheck_hk_place` 在 kill 检查异常时 fail-open，与 I4-4“UNKNOWN 当 CLEAR/读失败折叠”反例一致。按协议不得在 L8 静默放行：须退回 L4 重裁，或用户显式风险接受并落档；在此之前手动 REAL 路径的实证验收不能关闭。

### 9.4 账本、净额、风控测量与注册表

1. **净额 canonical 合同已证实。** `app/review/net_basis.py:33` `resolve_net_pnl`：有限 `pnl_net` 优先；否则仅当 `realized_pnl` 与 `fees_est` 均有限才毛−费；否则 None/NOT_MEASURABLE。未知不补零、不用毛额顶替。`daily_review` / `weekly_review` / `monthly_review` 净额头条使用该合同；相关测试存在但未运行。
2. **费用落库与对账升级形状证实。** `app/storage/trade_store.py` 持久化 `fees_est/pnl_net/fees_source/net_pnl_pct`，open 行 `realized_pnl=NULL`，ghost/exit_price 守卫存在。`app/execution/live_fee_reconciliation.py` 平仓后升级 `fees_source='broker'`，CAS 排除已 `broker/reconciled`；不重开交易/不阻断退出。
3. **残余旧口径漂移证实。** 大量消费方仍用 `COALESCE(pnl_net, realized_pnl)` 或毛额兜底/费用零，包括 `edge_weekly_report`、`weekly_trade_summary`、`symbol_performance_report`、`live_weekly_review`、`review_orchestrator`、`cohort_ab`、`experience_accumulator`、`core/review_loop`、dashboard/analytics/heartbeat、若干 risk guards 与 scripts。部分可能是刻意 risk/provisional 口径；须分类，不机械合并。L3 LEDGER-CALIBER 漂移已登记，本轮是实现残余证据，不是新设计权威。
4. **六日亏权威并存证实。** `app/risk/account_circuit_breaker.py:24–40` 登记：AccountCircuitBreaker（% 三档，LIQUIDATE 从未接线强制平仓）、AbsoluteCircuitBreaker（$2000/日 + $1000/时 + 连亏5）、symbol_day_loss（$500/标的/日）、SymbolDailyLossGuard（0.5%/标的/日 + 连亏/低胜率）、playbook RiskCircuitBreaker（record-only）、DrawdownController（日3%）。独立查询/状态，%/$ 混杂；V4-2 开放，不合并。
5. **`risk_circuit_breaker.py` record-only 证实。** 全仓唯一现役消费方 `app/playbook/pipeline_parts/tracking_flow.py:282–286` 周报仅 `logger.warning`，不阻断。归 D10 测量，不是 D8 闸。
6. **注册表 AST 静态计数（不 import，当前 WIP）**：`app/playbook/shadow_registry.py` REGISTRY **134** 项；字面状态 KILLED 55 / OBSERVING 73 / GRADUATED 2 / SUPERSEDED 4 / READY_TO_EVALUATE 0；`collection_retired=True` 29；`eval_on_demand=True` 58；非空 `no_adjudication_reason` 36。ADJUDICATED 62 键全部在 REGISTRY；72 项无 adjudicated 条目。terminal + eval_script + not collection_retired 候选 **30**。`refresh_counts()` 运行态可能迁移，字面计数≠运行态。历史 DEB 133/30 与当前 134/30 差异登记，不重算经济样本、不拆注册表。
7. **三视图脚本无现役调度消费方（静态搜索 scope 内）。** `scripts/shadow_registry_views.py` 从同一 REGISTRY/ADJUDICATED 构造裁决/采集/调度视图与 terminal_mounted_candidates；本轮 crontab/Hermes jobs/ops/hermes 搜索未见现役消费方，仅 tests/docs/历史 DEB。不因此停采/删除；消费方路由与运行态实载仍 V8。

### 9.5 模块可达性与死代码判定

静态 import ≠ 运行态调用 ≠ 退役授权。以下只给当前可达性分类：

| 模块簇 | 静态证据 | 分类 |
|---|---|---|
| `app/news_v2` | `news_v2.enabled=false`；scheduler 标退役；但 models/base 被 catalyst/UE/probes 等 16 处外部 import | 管线禁用/退役，包不整体死；models/base active |
| `app/us_pipeline` | 34 处外部 import；emergency_interceptor/risk_state_machine/battle_plan_manager/open_checker 被执行/playbook/dashboard/EXT/scheduler 消费 | active 共享安全/legacy substrate，不死 |
| `app/strategy/pure` | 4 处：signal_stage、instruction_builder、bridge_adapters | active 信号纯函数 |
| `app/agents/debate` | 1 处：review_orchestrator:1331 | review-side，非实时执行权威 |
| `app/agents/voting` | 1 处：vix_monitor:34 取 VIX 阈值 | config 复用，非投票执行管线 |
| `app/evolution` | scheduler_triggers:942 仅在 `llm_pushes.weekly_proposer_enabled=true` 时 import improvement_pipeline；当前 yaml false；promotion_engine 头注 DEPRECATED 但仍被 import，MAX_ACTIVE_SHADOWS 被 submit 使用 | gated dormant 提议 substrate，不死；启用属行为变更 |
| `app/harness` | 4 处：signal_pipeline us_audit circuit breaker/audit | active audit/API breaker substrate |
| `scripts.archive` | 静态 rg 未见 archive 外活 import；`tests/test_no_archive_imports.py` 存在未运行 | 静态零活 import 候选；非完整六面，不删 |
| `risk.circuit_breaker.strategy.hourly_loss_threshold` | app/config/scripts/tests/hooks 未见消费；docs/ADR/DEB 仍提及 | 死键候选；删除须六面 + validator/audit/default 同步 |
| `scripts/shadow_registry_views.py` | 无现役 cron/Hermes 消费方（搜索 scope 内）；tests/docs/历史 DEB 有引用 | 视图 builder 消费方未决；不自动死 |
| `scripts/git_backup_push.sh` | crontab 03:30 active；push 全分支 + runtime snapshot；shell webhook 兜底；打包 DA skill tar | active 备份/推送面，不死；shell 旁路登记 |
| `auto_adjudicate` | 无 active crontab/Hermes job；`activation_ready=False` | 未激活，不自动执行 |
| DA 外部 skill / Hermes carrier | `ops/hermes/da_main_carrier.py`、`w7_denominator_probe.py`、`deb0815_stoploss_monitor.py` 与 `/root/.hermes/scripts/` cmp SAME；外部 skill hash 见下 | carrier 镜像一致；skill 本体版本绑定仍缺 |

DA skill 当前 hash：

- `pipeline.py`: `fd14e25b9a5bec2e53e1438ed1d2e4c35e0899383c672a714dece41e9a40b9d6`
- `adapter.py`: `fe3520797b24b6a7863726679c1db55b2bee4c156a08c3a941f58bacc2f3b67e`
- `signal_gate.py`: `06f61b83d65cd5258b847cef6e5e6f41d8f0bae895988be48da50763c927894f`
- `config.py`: `b387631538adb5dfe61b3c47aa8c0e3a3c90e5daf3c52f58382eefb0cec77c38`

`adapter.py` hash 与 DEB-20261212 变更后记录一致；`pipeline.py` 已演进。`_ensure_ftseek_views` 在 full/analyze-only/bridge Gate 前构造四视图，`to_voting_result` 只在 ensure 内单参调用；`signal_score/exit_meta/ic_snapshot` 未见生产消费方（静态 scope）。`git_backup_push.sh` 每夜打包 skill tar 作异机备份，但**不是仓内版本化镜像 + 部署 cmp/漂移门**。DA_* 静态 distinct keys **86**（历史文档 45）；`config.py` 是 env-file loading，不是 typed effective-value table；有效 env 未决。

### 9.6 调度、测试隔离、推送与治理实证

1. **调度面**：user crontab 483 行；EXT entry/exit/settle active；`/etc/cron.d/ftseek-tasks` 无 active 业务 cron；Hermes jobs 43；DA 主 ET-pinned carrier `9694df7b6024` enabled，EST/EDT dual carriers disabled，W7 disabled，tripped hard-stop jobs disabled。active git hooks：commit-msg/post-checkout/post-commit/pre-commit。
2. **F18 weekly 不等价证实**：`scripts/symbol_performance_report.py` 默认 14 天，`--days` 优先、`--weeks*7`；root cron Monday 无参 ⇒ 14；Hermes runbook `--weeks 1 --no-push` ⇒ 7 且无 JSON。`scripts/ic_weekly_report.py` rolling 30 天 IC 锚定运行日；root cron Sunday；Hermes `--no-push`。窗口/as_of/输出不等价，不能按同名停/并。`weekly_trade_summary` SIM research 与 `live_weekly_review` REAL 分离。字段级等价/成本/消费方审计留 V8。
3. **测试隔离不是零隔离**：`tests/conftest.py`（WIP，未运行）SQLite authorizer 拒仓内 `.db` 写，但 **basename 豁免 `ftseek_us.db` / `trail_state.db`**；仓外 Hermes DB（如 `/root/.hermes`）明确放行。文件写闸覆盖 `data/`，注册 seam 重定向 tmp。markers：`allow_production_data_write` / `allow_outbound_notification` / `allow_live_broker_order`；静态命中仅守卫自测，未见 active live-broker 豁免用例。另钉 `FUTU_TRD_ENV=SIMULATE`、阻 LLM hosts、阻 futu `place_order/modify_order/cancel_order`、EXT afterhours entry pause OFF。这些是静态守卫，不是运行态验收。
4. **F03 pre-commit 假绿证实**：`.git/hooks/pre-commit:90–99` 调缺失 `scripts/gen_trading_ssot.py`（本轮 test -e = MISSING）却 `|| true`，随后 `git add docs/trading-pipeline-flowchart.md` 并 echo 成功；读工作区实时配置，可捕获其他 agent WIP。生成器已归档，门禁静默失效风险确认。
5. **推送旁路 inventory 扩大**：hub-first + legacy fallback 见 `app/playbook/feishu_push.py:723–746`、`app/web_dashboard/live_deal_push.py:169–183`、`app/utils/critical_alerts.py:172–200`。active cron 直连/notifier fallback：`cutover_preflight.py`（hub+notifier，且 crontab rc>=2 shell grep webhook + curl）、`live_weekly_review.py`、`llm_universe_scan.py` scan-failure 直连、`penetration_llm_analysis.py`、`premarket_peer_shadow.py` 直连。`scripts/git_backup_push.sh` shell webhook active。`scheduler_triggers.py` 周报/提议仍 `scheduler.notifier.send_text` legacy。存量旁路不止历史“5 个”口径；分类 legacy vs new，不顺手迁。
6. **config/紧急例外**：三处裸 regex 刻意保留；DA_* 86 键无 typed 生效值表；死键 `hourly_loss_threshold` 候选；紧急裸读不泛化。有效 env/四锁逐字满足仍 V8（本轮不读 env 值）。

### 9.7 四类隐患：L8 确认/候选

#### 硬编码

- **刻意不变量**：source_type 白名单、kill 三态、紧急裸 regex、入场 fail-close、费用地板、预注册阈值/死线、W2 基数棘轮、test SIM 钉。不应被当普通魔法数“优化”。
- **风险候选**：六日亏常量各自散落；owner/source 字符串、DB/env 路径、退出默认值、调度间隔、DA_* 键、test basename 豁免、emergency flag 路径、manual/HK 闸 env 开关散落；`AGENT.md` ORB 白名单摘要与源码漂移。哪些是领域契约常量、哪些是漂移副本，须逐项契约断言/生效值表。

#### 脏代码

- god module 体量：playbook 96 files/52,244 LOC；core 33/19,589；risk 54/19,078；web_dashboard 34/18,582；data 42/17,789；pipeline 13/13,438；review 24/12,000。大文件：order_executor 5,875；shadow_registry 6,506；position_sync 3,813；scheduler_core 3,396。先写权后物理拆分。
- 净额旧口径残余；push 多旁路；test 豁免/Hermes 盲区；pre-commit F03 假绿；registry views 无现役调度消费方；DA skill 版本绑定缺；manual/HK kill 读异常 fail-open；scheduler.notifier legacy。

#### 死代码

- **禁用≠死**：news_v2 pipeline、evolution weekly proposer、auto_adjudicate、W7/dual carriers、ORB 均禁用/未激活，但共享模型/安全 substrate/备份/历史证据仍可能 active。
- **死物候选**：`hourly_loss_threshold` 死键；DA `_ftseek` 后三视图未见生产消费方；registry views 无现役调度消费方；archive 静态零活 import。均须六面零引用 + 消费方路由 + 授权后才可退役；本轮不删。
- **active 不删**：us_pipeline 安全 substrate、strategy.pure、harness audit、git_backup_push、共享退出/价格/对账、scan_loop housekeeping。

#### 架构腐化

- 平行权威：六日亏、净额多口径、push 多路径、manual REAL 例外、EXT 例外、position_sync 藏执行权。
- 临时并行缺退出门：EXT SIM 例外、手动 REAL、双执行器兜底、D0 未追认；复杂度增长无净期望证据。
- 外部 DA skill 与仓内 bridge 版本漂移；备份 tar≠部署 cmp 门；治理摘要 stale；test 隔离盲区；测量视图无消费方；record-only 名实不符。
- 测量/秘书不得变法官：registry/views/auto_adjudicate/evidence factory 不自动改参/翻 status/停采/接闸。

### 9.8 V8 未决与验收门

| ID | 未决 | 关闭条件 | 本轮边界 |
|---|---|---|---|
| V8-1 | manual/HK kill 读异常 fail-open 偏离 I4-4（代码已修并激活；实证未闭，见 §11.7） | L4-R 已确认；隔离契约 56P 已过；仍需自然/故障注入窗与手动 REAL 实证验收 | 不宣称实证关闭；不擅自改闸 |
| V8-2 | 跨进程 kill/pause/auto 语义、有效 env/四锁、DA_* typed 生效值表 | 逐字 env/进程核验 + typed config/生效值表 + 影子 | 不读 env 值；不泛化裸读 |
| V8-3 | 净额残余消费方分类与 golden replay | performance vs risk/provisional 分维；未知费用不补零；字段级等价 | 不机械合并 COALESCE |
| V8-4 | 六日亏权威合并/裁剪（V4-2） | 人工风险裁决 + 影子 + 一次一变量 | 不合并 |
| V8-5 | position_sync OVER_LIMIT_TRIM owner-aware 收口（E1-1） | 写权路由 + 退出/对账契约测试 + 授权 | 不搬/不删/不改门 |
| V8-6 | test DB 豁免/Hermes 盲区/marker 自测 | 隔离运行守卫测试 + 豁免清单裁决 | 未运行测试；不宣称零隔离 |
| V8-7 | F03 pre-commit 缺失生成器/假绿/WIP 捕获 | hook 修复另批 + 生成器归属/零引用裁决 | 不改 hook |
| V8-8 | F18 weekly 7/14/30 天等价、as_of/输出/成本/消费方 | 字段级等价审计 + 消费方路由 | 不按同名停/并 |
| V8-9 | push legacy 旁路/outbox/deal_id/receipt | 全量盘点 + 自然投递窗 + hub 迁移另批 | 不顺手迁 |
| V8-10 | registry 三视图消费方/terminal mounted 30/运行态 refresh | 实载 + 消费方路由 + 到期结算纪律 | 不拆表/不停采 |
| V8-11 | DA skill 版本绑定/cmp/镜像/typed config | 仓内版本化镜像 + 部署 cmp/漂移门 + 自然运行绑定当前文件身份 | 备份 tar≠验收 |
| V8-12 | archive/死键六面零引用 + validator/audit/default | 完整六面证据 + 用户授权 | 不删 |
| V8-13 | 紧急令牌真实券商 E2E、>90d GTC、partial/外部平仓自然事件、GC/内存自然窗 | 沿用 V4-6/7/8/11；自然样本/独立真实能力验收 | 不制造事故；不启用令牌 |
| V8-14 | 经济验收：净期望/费用/滑点/日聚类/MDE/cohort | 自然样本 + 预注册判分；D0/证据工厂另批 | 静态≠经济 PASS；不追认 D0/签批证据工厂 |

V4-2/V4-3、V5-4/V5-5/V5-6/V5-12/V5-13、V6-1～V6-16、V7-1～V7-15 中未被本轮静态证实关闭的项继续开放；本轮不重复展开。

### 9.9 本层出口建议

**L8 代码细节静态评审：PASS_WITH_RISKS（发现已登记）。**
**整体架构实证验收：NOT_CLOSED。**
**I4-4 确认实现偏差：触发退回 L4 重裁条件，或用户显式风险接受。**

风险接受条件：

- V8-1～V8-14 不阻塞“静态评审完成”的确认，但阻塞“实证验收关闭”。
- 手动/HK kill 读异常 fail-open 不得以“确认继续”自动追认；须 L4 重裁或显式风险签字。
- 静态证据≠运行态/经济验收；当前 worktree≠已部署身份；历史回执≠本轮重验。
- 本层不授权拆包、搬模块、改接口、删死键、停采、退役、代码/config/cron/DB/prompt/env 修改、重启、交易、推送、发布、设资源帽、合并调度器/日亏权威、新建平台、追认 D0、签批证据工厂、启用紧急令牌。
- 任何后续实施仍须影子先行 + 预注册 + 一次一变量 + 六面零引用（退役类）+ 独立授权。

### 9.10 用户裁决（2026-12-29）

用户回复：「按照建议继续」。

本轮解释：

- 确认 L8 静态代码细节评审结论：**PASS_WITH_RISKS**；发现已登记。
- 整体架构实证验收保持 **NOT_CLOSED**；V8-1～V8-14 与未关闭 V4/V5/V6/V7 继续开放。
- 对 I4-4 偏差选择推荐路线 1：**退回 L4 重裁** manual/HK kill UNKNOWN/读失败语义。
- 本确认不是显式风险接受，不关闭 V8-1，不关闭手动 REAL 实证验收；不授权代码/config/cron/DB/prompt/env 修改、重启、交易、推送、退役、发布、隔离测试运行或修复实施。
- 分层评审协议按 L0–L8 静态评审完成而关闭；当前进入 L4-R 重裁，不进入新的下层，不顺手实施。

## 10. L4-R · I4-4 重裁：manual/HK 新仓未知控制态（已确认；实施批 1 已激活、实证未闭）

### 10.1 触发与证据边界

触发证据来自 L8 §9.3 已确认静态事实：

- `app/web_dashboard/order/validator.py:41–48`：kill 检查异常仅 `logger.debug` 后继续。
- `app/web_dashboard/order/write_gates.py:355–370`：HK place kill 检查异常 warning 后继续。
- 手动 REAL 是用户决策例外，`ALLOW_REAL_TRADING` 只锁 AUTO；但例外不自动豁免未知控制态新仓 fail-close。
- L8 同时登记 capital/drawdown 异常分支 fail-open、闸可被 env 关闭；本轮最小重裁聚焦 I4-4 kill/control UNKNOWN，不顺手扩大。

本轮只读重裁设计契约；不打开新实现源码，不读 `.env`/密钥值，不运行测试，不修改代码/config/cron/DB/prompt/env，不重启、不交易、不推送、不退役、不发布。

### 10.2 设计初衷

I4-4 的初衷是：**未知控制态/owner 不猜测；新仓站在安全侧；合法退出不被急停读不确定阻断；legacy 不接管未知 owner。**

手动 REAL 例外解决的是自动交易授权、账户路由与“系统不自动动作手动仓”，不是豁免控制真实性。用户自决开仓仍必须发生在已知安全控制态下；资本安全与实盘授权高于成交机会。

### 10.3 边界与非目标

覆盖范围：

- 所有新仓入口：Playbook SIM/LIVE、EXT SIM 例外、manual REAL 看板、HK legacy/manual place、未来新增执行适配器。
- kill/control 状态读取、解析、代际/过期判断失败时的新仓准入语义。
- HK/HKD 虽在 US 风控计量范围外，但若使用同一控制面/kill 哨兵，不得静默 fail-open；若主张独立例外，须显式裁决并落档。

非目标：

- 不阻断合法退出、平仓、保护性订单、对账、紧急平仓；这些走自身身份/数量/owner/券商真值契约。
- 不把 `position_sync OVER_LIMIT_TRIM` 当作新仓；其 owner-aware 执行权收口仍属 E1-1/V8-5 另案。
- 不合并六日亏权威，不改阈值，不启用紧急令牌，不授权 owner-aware 自动全平，不追认 D0/证据工厂。
- 不在本轮实施 fault-injection、hook 修复、test guard、net caliber 迁移或任何行为变更。

### 10.4 重裁不变量建议：I4-4R

1. **新仓控制态三态**：`ACTIVE / CLEAR / UNKNOWN`。UNKNOWN、读失败、解析失败、过期代际不可判 ⇒ 新仓 fail-close。
2. **manual/HK 不豁免**：手动 REAL 是授权/路由例外，不是安全控制态例外；`ALLOW_REAL_TRADING` 只锁 AUTO，不改变 kill UNKNOWN 拒新语义。
3. **退出不受新仓 kill 闸阻断**：合法退出/平仓/保护性动作不因 kill UNKNOWN 被拒；不得以急停读不确定制造无法退出。
4. **不得吞异常放行**：不得以 debug/warning 记录后继续；不得把 UNKNOWN 折叠为 CLEAR；不得用普通 env 开关把 UNKNOWN 变成 CLEAR。
5. **拒绝须可核**：新仓拒绝应有结构化原因与审计痕迹（如 `control_state_unknown` / `kill_read_failed`），不得报 ok/success；不自动重试手动单。
6. **恢复须重新决策**：控制态恢复 CLEAR 后，手动单由用户重新提交；AUTO 按既有策略/门控重新评估，不复活已被拒的未知态请求。
7. **owner 未知不猜测**：legacy 不接管未知 owner；未知 owner 不被猜测接管。
8. **相邻风险另案**：capital/drawdown 读失败是否属于 mandatory new-entry fail-close，登记 V4-R2，不在本次最小重裁中顺手扩大或合并。

### 10.5 关键取舍

- 选择安全侧：接受 UNKNOWN 时手动/HK 新仓被拒的可用性损失。
- 不选择 fail-open：控制真实性与资本安全高于成交机会。
- 不选择全局退出阻断：避免急停读不确定导致无法退出/保护。
- 不选择普通 env 旁路：避免临时例外永久化；任何 override 必须是显式、可审计、有边界的紧急程序，而不是默认 fallback。
- 不选择一次性扩大所有风险闸：capital/drawdown 语义另案，遵守一次一变量。

### 10.6 四类隐患：L4-R 设计级扫描

- **硬编码**：kill 三态、UNKNOWN fail-close、退出豁免是刻意不变量；manual/HK 闸 env 开关、异常分支默认值、日志级别是风险候选，须契约化。
- **脏代码**：异常吞掉后继续、debug/warning 冒充处理、UNKNOWN 折叠 CLEAR、普通 env 可关闭安全闸，是脏语义；不是单纯风格问题。
- **死代码**：本轮不判死。HK legacy/manual 路由不自动死；是否退役须六面零引用与消费方路由，另批。
- **架构腐化**：manual REAL 例外永久化、平行控制权威、测量/开关反客为主、临时旁路缺退出门，是腐化候选；I4-4R 目的是把例外收回到统一安全不变量下。

### 10.7 未知与验收门

| ID | 未知 | 关闭条件 | 本轮边界 |
|---|---|---|---|
| V4-R1 / V8-1 | manual/HK kill UNKNOWN/读失败实现仍 fail-open（已按 I4-4R 修复并激活；实证未闭） | L4-R 契约确认 + 隔离契约测试已过；自然/故障注入窗 + 手动 REAL 实证验收仍欠 | 不宣称实证关闭；V4-R2 另案 |
| V4-R2 | capital/drawdown 读失败是否 mandatory fail-close | 单独 L4 裁决 + 影子比较 + 一次一变量 | 不顺手扩大 |
| V8-2 | 跨进程 kill/pause/auto、有效 env/四锁、DA_* typed 生效值表 | 运行态/有效配置核验 + typed 表 + 影子 | 不读 env 值 |
| V4-12 | kill 三态/过期代际/系统开关跨进程语义 | 行为变更影子 + 审批 | 不擅自接线 |

隔离验收候选（未运行）：kill 文件缺失/读权限失败/解析失败/过期代际/超时；manual/HK 新仓拒单且原因可核；CLEAR 放行、ACTIVE 拒新；退出/平仓/保护性动作不被新仓 kill 闸阻断；普通 env 开关不得把 UNKNOWN 变 CLEAR；拒绝不自动重试手动单。

### 10.8 本层出口建议

建议 L4-R 重裁结论：

**维持 I4-4，并显式覆盖 manual/HK 新仓；I4-4R 设计契约确认候选。**

- 设计重裁可判 **PASS_WITH_RISKS**：契约明确，实现偏差仍 OPEN。
- 整体实证验收仍 **NOT_CLOSED**；V8-1 不关闭，手动 REAL 实证验收不关闭。
- 本层不授权实施；后续修复仍须影子先行 + 预注册 + 一次一变量 + 独立授权。

### 10.9 出口建议（历史提案）

建议确认 I4-4R：manual/HK 新仓 kill UNKNOWN/读失败 fail-close；退出豁免；不普通 env 旁路；V4-R2 另案。

### 10.10 用户裁决（2026-12-29）

用户回复：「按照建议完成所有优化和调整，模拟交易为主、我需要收敛和优化、排除隐患、可以接受一定风险」。

本轮解释：

- 确认 I4-4R 设计重裁：**PASS_WITH_RISKS**；接受 UNKNOWN 时 manual/HK 新仓被拒的可用性风险。
- 授权 SIM-first 安全收敛与隐患修复第一批；不解释为授权 REAL 交易、重启、推送、退役、阈值/四锁变更、六日亏合并、owner-aware 自动全平、D0/证据工厂追认或制造自然样本。
- capital/drawdown 读失败语义仍 V4-R2 另案；本批不扩大。
- 实施与验证见 §11；用户后续「授权」后已重启激活（§11.7），V8-1 与整体实证验收仍 OPEN。

## 11. SIM-first 收敛实施批 1（2026-12-29，已激活；实证验收 NOT_CLOSED）

### 11.1 授权边界

本批只做可静态/隔离验证的安全收敛与治理工具修复；以 SIM 为主，不改变 SIM 信号分布、阈值、仓位、退出参数、实验分配，不触碰 REAL 自动交易授权。用户“接受一定风险”解释为接受 I4-4R fail-close 的可用性取舍，不是接受 fail-open 资本风险。

### 11.2 微批与一次一变量

1. **安全不变量修复**：manual/HK 新仓 kill UNKNOWN/读失败 fail-close；退出/减仓不因急停读不确定被阻；HK kill 安全不变量不被普通 env 闸旁路。
2. **治理工具修复**：pre-commit F03 假绿/自动捕获 WIP 修复；生成器缺失/失败不声称成功，不自动 `git add` flowchart。
3. **治理文档纠偏**：`AGENT.md` ORB_ENGINE 白名单摘要与源码漂移修正；不改运维规矩。

### 11.3 改动清单

- `app/web_dashboard/order/validator.py`：kill 检查仅拦开仓；读异常开仓 fail-close 并返回 `control_state_unknown`；平仓/减仓读失败不阻断。
- `app/web_dashboard/order/write_gates.py`：`precheck_hk_place` kill 异常 ⇒ `_deny("hk_kill_unknown")`；kill 检查先于 `gate_enabled("HK_PLACE")`，资本/回撤业务闸仍遵循原开关。
- `tests/web_dashboard/test_i4_4r_kill_failclose.py`：新增 7 例隔离契约测试；fake module 封住资本/调度/推送，不碰生产 DB/券商。
- `.git/hooks/pre-commit`：SSOT 段不再 `|| true` 假绿；生成器缺失/失败只警告；成功也不自动 stage flowchart。备份：`/tmp/ftseek-pre-commit.pre-i4-4r-20261229.bak`。
- `AGENT.md`：白名单摘要改为 `PLAYBOOK_SIM/PLAYBOOK_LIVE`，注明 ORB_ENGINE 已移除。
- 本 DEB：§5.13 / §9.10 / §10.10 / §11 落档。

### 11.4 验证凭据

- 日志：`/tmp/ftseek-i4-4r-20261229-verify.log`。
- `py_compile`：OK。
- `bash -n .git/hooks/pre-commit`：OK。
- `scripts/check_undefined_names.py`：OK。
- 定向 pytest：`tests/web_dashboard/test_i4_4r_kill_failclose.py tests/web_dashboard/test_write_path_gates.py tests/execution/test_kill_switch_state.py tests/web_dashboard/test_trade_ui_gates_contract.py tests/execution/test_kill_switch_failclose.py tests/execution/test_auto_gate_failclose.py` ⇒ **56 passed**。
- `git diff --check`：scoped OK。
- 激活回执落档后治理指针：`tests/test_hermes_runbook_pointers.py` ⇒ **7 passed**；scoped `git diff --check` 与新增文件尾随空白检查 OK。

### 11.5 已激活；实证仍未闭环

- **激活**：用户「授权」后执行 `systemctl restart ftseek-us`，rc=0；MainPID **2496157**，ExecMainStartTimestamp **2026-12-29 12:31:04 CST**，NRestarts=0，active/running。启动冒烟 **8/8 exit=0**。
- **激活身份边界**：显式重启前 MainPID 2494451 已于 11:59:19 CST 启动，晚于本批 app 文件 mtime 11:57:40；其他 app/playbook WIP（mtime 08:33）也已在该进程内。本次重启保留当前 worktree，未 stash/恢复他人 WIP；不声称本批新激活其他 WIP。
- **重启后只读核验**（`/tmp/ftseek-i4-4r-20261229-postrestart-verify.log`）：SIM 未平仍为 CAT SHORT3 / PDD LONG31 / AAPL LONG14 / COIN SHORT19；REAL trade_records 未平 0；`data/playbook_exits.db` 639 BOOKED / 981 TERMINAL、无在途；`data/exit_ledger.db` 空；Dashboard 8901 LISTEN；启动段后 248 行零 Traceback/ImportError/ModuleNotFoundError/CRITICAL/ERROR。
- 工作区仍有其他 agent WIP（`app/playbook`、`config`、`tests/conftest.py`、`scripts` 等）；不得顺带上线/提交。
- 未跑全仓 pytest；未自然窗验收；未真实券商 E2E；未推送；未改 cron/DB/env/阈值。
- V8-1 不关闭：隔离契约测试 + 启动冒烟 ≠ 自然/故障注入实证验收；仍需激活后自然/故障注入窗复核。
- V4-R2、V8-2～V8-14 与未关闭 V4/V5/V6/V7 继续开放。

### 11.6 剩余 SIM-first 收敛队列（另批，不自动执行）

| 优先 | 项 | 边界 / 为什么另批 |
|---|---|---|
| P0 | 本批激活后实证复核 | 已重启冒烟 8/8；自然/隔离故障注入窗另批，不制造事故、不启用紧急令牌 |
| P1 | 净额残余消费方分类 / golden replay | 行为/口径变更须 performance vs risk/provisional 分维与影子 |
| P1 | push legacy 旁路盘点迁移 | 存量旁路超历史口径；须自然投递窗 + hub 迁移另批 |
| P1 | test DB 豁免 / Hermes 盲区 | `tests/conftest.py` 是他人在途 WIP；隔离守卫验收另批 |
| P2 | registry views 消费方 / 运行态 refresh | 不拆表/不停采；需实载与消费方路由 |
| P2 | DA skill 版本绑定 / cmp / typed config | 外部 skill 与有效 env 未决；备份 tar≠部署门 |
| P2 | weekly 7/14/30 天等价审计 | 不按同名停/并；字段级等价/成本/消费方另批 |
| P3 | archive / 死键六面零引用 | 删除须完整六面 + validator/audit/default + 授权 |
| P3 | 经济验收 / 紧急令牌 / >90d GTC / 自然样本 | 不制造事故；D0/证据工厂未批 |

### 11.7 激活回执与下一机械点

- 授权：用户「授权」后激活本批；不扩展到 REAL/推送/退役/阈值/四锁/六日亏合并/owner-aware 自动全平/D0/证据工厂。
- 重启前核：SIM 4 笔未平、REAL 0；`git status --porcelain -- app/ scripts/` 中其他 WIP 已在重启前进程内，未 stash；本批只上线 §11.3 安全收敛与治理修复。
- 过程注：首次未新重启的冒烟因启动段早于本次重启 exit=2（8 实质✓），日志 `/tmp/ftseek-i4-4r-20261229-activation-smoke.log`；随后按授权执行 `systemctl restart ftseek-us`。
- 重启：rc=0；MainPID **2496157**；启动冒烟 `PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` ⇒ **8/8 exit=0**。日志：`/tmp/ftseek-i4-4r-20261229-restart-smoke.log`。
- 静态/隔离验证：`/tmp/ftseek-i4-4r-20261229-verify.log`，**56 passed**；hook sha256 `aa25381f68da40a13d8b56377fb9cf0eee03ad6de55c9992a557c80a2a120448`。
- 重启后只读核验：`/tmp/ftseek-i4-4r-20261229-postrestart-verify.log`。
- 下一机械点：V8-1 自然/隔离故障注入窗复核；P1 净额残余消费方/golden replay、push legacy 旁路、test DB 豁免/Hermes 盲区另批设计确认后再实施。当前不自动进入下一批。

## 12. P1-A · 净额残余消费方分类与 golden replay（设计评审，待用户确认）

> 状态：**设计落档待确认；实施准入 NOT_GRANTED；V8-3 与整体实证 NOT_CLOSED。**
> 命名消歧：RFC-218 §22.1 的“P1-A”是 `app/review/net_basis.py` 创建批；本节 P1-A 是 V8-3“残余消费方分类 / golden replay”，不重复创建 net_basis，也不继承 RFC-218 的实施授权。

### 12.1 证据边界

本轮只读治理/决策/审计文档与本 DEB 既有静态评审记录；未打开 `app/`、`scripts/`、`tests/` 实现源码，未读 `.env`/密钥，未查运行 DB，未运行测试/服务/券商/模型/推送。历史 DEB 中的源码行号、测试计数、MainPID、SQL 读数只作**文档证据**，不是本轮重新实测；凡需源码/运行态证实者标 `V12-*`。

主要依据：

- 本 DEB §4 L3 净额契约、§8.4/§8.5 C7-6/C7-8 与依赖方向、§9.4 残余消费方、§9.8 V8-3、§11.6 队列。
- `docs/ADJUDICATED-CRITERIA.md` A9/A10/A11、C4/C12/C15：首跑批双口径、现役时代谓词与豁免、死单率唯一口径、影子先行、分析字段禁 gating、指令复合键。
- `DEB-20261211-arch-batch-a1-a2-a3-design.md` §2/§7：A2 读模型收敛提案、`perf_where` 已实施点、批 0/1/2 迁移门与豁免。
- `DEB-20261210-netcap-speedup-and-fullchain-optimization-survey.md` §9：729 处 `FROM trade_records`、244 处盈亏聚合/134 文件；SSOT 对齐 13 / 豁免 16 / 分叉 50 / 非表现 10。
- `RFC-218` §22.1：`resolve_net_pnl` 与官方评分器 490 组合 parity；未知不补零、不用毛额顶替。
- `DEB-20261225-stop-loss-and-net-rr-design.md` §§7–10：R0 复用 `price_ledger`；provisional 不入有效汇总；12-28 自然读数 fills4/valid3/geometry4/coverage0.75/provisional1。
- `DEB-20261216-end-to-end-control-and-evidence.md` §§3/6.4/8：entry-confirm 毛代净可翻转覆盖门；6 条 gross-only external_close +$98.82；并行 `net_evidence` 不改 formal verdict/95% 门。
- `DEB-20261222-latest-optimization-and-20261221-chain-review.md` §§2/7：日报/告警已知净额与 partial canary 分账；未知不补零。
- `DEB-20261217-review-notification-clarity-and-delivery.md` §14：stage_stats/post_market_audit 统一 `resolve_net_pnl`；12-14 可核 13/15 +$430.15，不得把 +$463.85 当最终净额。
- `docs/LEDGER-CALIBER.md` §2 旧公式 `net=realized_pnl-COALESCE(fees_est,0)` 已定性为 V2-9/V3-9 文档漂移；本轮不改旧文档，修正治理归 L6。

### 12.2 设计初衷与非目标

设计初衷：

1. **先分类，后迁移**：净额残余不是同一种债。表现读数、风险/对账、provisional 诊断、正式判分源、prompt 历史、冻结历史必须分维；不得用一次全局 `COALESCE` 替换制造“表面统一”。
2. **唯一语义权威**：`app/review/net_basis.resolve_net_pnl` 是净额语义合同；SQL/报表/脚本只能是经 parity 证明的派生消费，不得另立公式。
3. **未知诚实**：`unknown ≠ 0 ≠ gross`。表现类可只计 known-net 子集，但必须并列 unknown/coverage/fee basis；风险/对账不得静默丢弃 unknown 行。
4. **golden replay 先行**：任何迁移前先冻结当前输入与当前输出基线；零差批要求逐字段/逐字节等价，有差批要求差额可解释、旧口径并列、用户裁。
5. **SIM-first 收敛**：优先修尺子与暴露面，不新增 alpha 门/影子/平台；接受覆盖率不足、报表数字变化、旧口径不可比与 fail-close 可用性损失，不接受 fail-open 资本风险或假净额。

非目标：

- 不修改代码/config/cron/DB/prompt/env，不重启、不交易、不推送、不退役、不发布。
- 不切换 entry-confirm/da-frequency 等正式 verdict 源，不改 95% 覆盖门、样本门、阈值、四锁、仓位、退出参数、实验分配。
- 不改风险闸 fail-open/fail-close 语义，不合并六日亏权威，不做 owner-aware 自动全平。
- 不回填伪造费用，不改写 external_close 已知缺失态，不重算/覆盖 11 月 OFFICIAL，不重写冻结 cohort/历史判据/测试逐字副本。
- 不新建第二套 realized SSOT、R 账本、判分器、SQL VIEW 权威或通知平台；不追认 D0/证据工厂。

### 12.3 净额语义唯一权威与 A2 提案裁决

canonical 合同沿用 L3/RFC-218：

```text
resolve_net_pnl(trade):
  1. pnl_net 为有限值 → 原样使用；
  2. pnl_net 缺失/非法 → 仅当 realized_pnl 与 fees_est 均为有限值时，使用 realized_pnl - fees_est；
  3. 其余 → None / NOT_MEASURABLE。
```

补充边界：

- `playbook_instructions.pnl` 自 2026-08-20 起为净口径快照，只作归因；不得二次扣费，不得替代 `trade_records` realized SSOT。
- 毛额用于对账/费用标定时必须标 `gross`；不得改标签冒充 net。
- 外部平仓缺费是 RFC-225 故意设计，不是落库 bug；尺子侧必须披露 unknown，不得回填。
- R0 `FEES_MISSING_ASSUMED_ZERO` 只是 provisional 定位值；非法费用是 `INVALID_FEES`，不得借“缺数”假设坏值为 0；provisional 不入 valid_n/coverage/中位数/风险总额。

**对 A2 §2.2 净额表达式提案的本层裁决：不采纳原样。**

| A2 原提案 | 本层裁决 | 理由 |
|---|---|---|
| 在 `app/core/db_utils.py` 新增 `NET_PNL_SQL` / `net_pnl_expr(conn)` 作为净额表达式 SSOT | **否决“第二语义权威”**；净额语义仍唯一归属 `app/review/net_basis` | L7 禁止 utils/shared 藏领域决策；SQL 公式若独立维护，会与 Python canonical 漂移 |
| 缺列 fail-open 回退 `COALESCE(pnl_net,realized_pnl)` | **否决用于净额**；缺列/ schema 漂移必须显式 `NOT_MEASURABLE/degraded`，不得回退毛额 | 与 I3-2 冲突；今日零差只是数据巧合，结构上是定时炸弹 |
| 内层 `realized_pnl - COALESCE(fees_est,0)` | **否决**；费用未知不得补零 | 与 RFC-218/R0/entry-confirm 反例冲突 |
| 不建持久化 SQL VIEW | **维持** | DB 内对象不入 git，会造第二真源；回滚代码≠回滚 DB |
| 如聚合性能必须 SQL | 只允许**派生投影/适配**：语义由 `net_basis` 合同钉死，缺列/非法显式不可测，且对 canonical 做 parity 矩阵 + 冻结真实行对拍 | SQL 是执行优化，不是新合同；物理位置/签名留 L8，不在本层实现 |

本节只覆盖 A2 净额表达式部分；A2 的 `perf_where` era+A9 组合入口、批 0/1/2 迁移纪律与豁免仍有效。旧 A2 文档不静默改写；后续 L6 文档治理可加指针。

### 12.4 消费方分类 taxonomy

| 类 | 语义 | 允许 | 禁止 | 出口门 |
|---|---|---|---|---|
| PERF-KNOWN | 表现/经济读数 | known-net 子集 + `closed_n/known_n/unknown_n/coverage/fee_basis`；A9/A10 双口径 | unknown 补零、毛额冒净、静默换正式 verdict 源 | golden parity/diff + 覆盖披露；正式源切换另裁 |
| RISK-ACCOUNT | 风控/账户级资金安全 | 账户全量、毛额/净额 basis 显式；unknown 暴露 | 静默丢 unknown 行、把测量当 veto、P1-A 擅改闸 | L4-R 单独裁决；本层只分类/回放 |
| DIAG-PROVISIONAL | R0/几何/净 RR 诊断 | provisional 单列；valid 只计 resolved | provisional 入有效汇总、净 RR 硬门、平行 R 账本 | R0 契约回放；不 gating |
| LEGACY-DRIFT | 旧毛/净/费用零/跨时代残余 | 先 baseline，再零差/有差分批 | 机械合并 COALESCE、静默改尺子 | golden replay + 用户裁/影子 |
| FROZEN-HIST | 已裁 cohort/官方结算/测试冻结副本 | 保留原样、标注漂移 | rolling 覆盖 OFFICIAL、重写历史判据 | hash/身份不变；改口径=重裁 |
| RECON-EXEMPT | 对账/费用标定/资金真实移动 | gross 标 gross；A9/A10 豁免留痕 | 用表现谓词剔真实钱、把 gross 标 net | 豁免注释 + 对账回放 |
| MEASURE-ONLY | 活性/registry/心跳/展示非经济 | 只读、record-only | 测量静默接闸、latest 刷新假绿 | 消费方登记；不产生经济 PASS |

### 12.5 残余消费方设计分类（不宣称当前实现已逐字一致）

| 消费方/簇 | 设计分类 | 处置 | 证据 / V |
|---|---|---|---|
| `app/review/net_basis.py` + 官方评分 parity | 权威合同 | 保持唯一语义；不重复创建 | RFC-218 §22.1；V12-1 当前 hash/parity 未本轮重验 |
| `daily_review` / `weekly_review` / `monthly_review` 头条 | PERF-KNOWN | 已有 canonical 回执；golden 复核 coverage/unknown，不重做 | §9.4；V12-1 |
| `stage_stats` / `post_market_audit` / `review_bundle` 复盘 | PERF-KNOWN | 12-17 已统一；复核 13/15 可核与 2 待核分账 | DEB-20261217 §14；V12-1 |
| `daily_alert_summary` + 日报 partial canary | PERF-KNOWN | 12-22 已移除毛代净；复核 partial/unknown 不双算 | DEB-20261222 §§2/7；V12-1 |
| `lesson_injector` | PERF-KNOWN / 行为相邻 | RFC-218 已委托 canonical；不清空/重打分历史教训；若影响 gate 须影子 | RFC-218 §22.1；V12-5 |
| `experience_accumulator` / `core/review_loop` | LEGACY-DRIFT / MEASURE-ONLY | 写 lessons/experience，先分类消费链；不得静默改 gate 输入 | §9.4；V12-1/V12-5 |
| `review_orchestrator` | PERF-KNOWN + prompt/memory | trend `perf_where` 已实施；其余净额/记忆写入逐点分类；prompt 变化走批 2 | A2 §7.4；V12-1/V12-5 |
| `edge_weekly_report` / `weekly_trade_summary` / `symbol_performance_report` | LEGACY-DRIFT | 表现 known-net + era/A9 双口径；7/14/30 天窗等价属 P2，不在本层合并 | §9.4、V8-8；V12-1 |
| `live_weekly_review` | PERF-KNOWN / RECON-EXEMPT 分维 | REAL 表现与账户对账分开；不自动改 REAL 行为 | §9.4；V12-1 |
| `cohort_ab` | FROZEN-HIST / PERF-KNOWN | 已裁 cohort 冻结；活跃 cohort 才按 known-net 回放 | A9/A10/C15；V12-6 |
| dashboard / analytics / heartbeat | MEASURE-ONLY / RECON-EXEMPT | 未实现 MTM 标 gross；活性≠经济 PASS；不得 net 重标签 | §9.4；V12-1 |
| risk guards（ACB/日亏/标的亏/drawdown 等） | RISK-ACCOUNT | 刻意 gross/账户口径可保留；unknown 暴露不得静默丢；闸语义 L4-R 另裁 | §5/§9.4、V4-2；V12-3 |
| `unified_trade_metrics` | LEGACY-DRIFT 高扇出 | 自谓 SSOT 却读毛额；先枚举调用方，再单独批 | census §9.1；V12-8 |
| `settle_entry_confirm_forward` | LEGACY-DRIFT 正式源 | `net_evidence` 并行已存在；formal verdict/95% 门不动；切换另裁 | DEB-20261216 §8；V12-4 |
| `settle_da_frequency_cap_pivot` 同类 `_net` | LEGACY-DRIFT 正式源 | 缺费当 0 同类路径；先回放，不自动切换 | DEB-20261216 §3；V12-4 |
| `okr_status` / 11 月官方 scoring | FROZEN-HIST / PERF-KNOWN | A2 `perf_where` 已实施；OFFICIAL 冻结，不 rolling 覆盖 | A2 §7.1、OKR §5；V12-6 |
| `exit_scorecard` | LEGACY-DRIFT 批 1 | 历史窗有差；双口径并列 + 用户裁 | A2 §7.2；V12-1 |
| `first_night_gate_report` | PERF-KNOWN 标签修复 | header 已修；判据 1/4 毛额门冻结不动 | A2 §7.3；V12-6 |
| `llm_validator` / `memory_injector` / `thesis_inferer` / `deep_target_analysis` / `agent_bridge` 历史块 | LEGACY-DRIFT 批 2 | prompt 输入变化≥5 ET 日影子；确认无 gate 读 | A2 §2.3/§7.5；V12-5 |
| `pre_entry_gate` / `performance_decay` / `signal_validator` | 门禁层 | P1-A 不动；如需迁=行为变更独立 DEB+影子+用户裁 | A2 §2.3；V12-5 |
| R0 `price_ledger` / `da_chain_contract_audit` / realized_R audit | DIAG-PROVISIONAL | 已修正 provisional 汇总；不建平行 R 账本、不硬门 | R0 §§7–10；V12-1 |
| `tail_attribution` / `s1_arm` B23 等测试冻结副本 | FROZEN-HIST | 保持逐字，不改为 import | A2 §2.3；V12-6 |
| 费用标定 / 账户资金对账 scripts | RECON-EXEMPT | A9/A10 豁免留痕；gross 标 gross | A9/A10；V12-3 |
| census 50 分叉 scripts | 逐点分类 | 不按文件名批量合并；每点先 baseline 再定零差/有差/豁免 | census §9；V12-1 |

### 12.6 golden replay 设计（先基线，后变更）

原则：**golden baseline 是当前真实行为在冻结输入上的输出，不是理想化期望值。** 回放只读、隔离、可复跑；不得覆盖生产报告/官方 artifact/历史 cohort。

#### 12.6.1 输入身份与基线

每个消费方基线必须记录：

- DB/snapshot sha256、`as_of` ET 日、窗口起止、source/lane/cohort、A9/A10 含/不含口径；
- 消费方入口、参数、代码版本/hash、依赖 artifact hash；
- 输出字段级快照（JSON/MD/表格），生成时间戳可单列但不得参与业务等价；
- `closed_n / known_n / unknown_n / coverage / fee_basis / net_basis_status`；
- 正式判分源额外记录当前 verdict、样本门、覆盖门与预注册身份。

#### 12.6.2 回放模式

| 模式 | 用途 | 通过条件 |
|---|---|---|
| parity replay | 零差迁移：同输入旧/新消费方对拍 | 除时间戳外逐字段/逐字节相等；SQL 投影对 `resolve_net_pnl` 矩阵与冻结真实行全等 |
| caliber-diff replay | 有差迁移：旧口径 vs canonical known-net | 差额逐项归因到 fee/unknown/era/A9/source；旧口径并列可见；用户裁后才切换展示 |
| formal-source shadow | entry-confirm/da-frequency 等正式源 | 只并行披露，不改 verdict/门；切换须独立预注册+影子+用户裁 |
| risk/account exposure replay | 风险/对账 unknown 暴露 | 列出 unknown 行与敞口，不静默丢弃；P1-A 不改 veto |
| frozen identity check | OFFICIAL/冻结 cohort/测试副本 | hash/判据字段不变；差异只标历史漂移，不重写 |

#### 12.6.3 合成边界矩阵（契约测试，不是经济样本）

矩阵只用于钉合同，不得用于毕业/PASS/扩样：

- `pnl_net` 有限 / 缺失 / NaN / Inf / 非数 / 0 / 空串；
- `realized_pnl` 与 `fees_est` 双有限、单缺、双缺、负费、NaN/Inf、非数；
- gross-only external_close；费用已知回算；`pnl_net` 与回算不一致时以有限 `pnl_net` 优先；
- `instruction.pnl` 已净不得二次扣费；open 行 `realized_pnl=0` 不得当已结算；
- partial canary combined/uncombined；全平合并后不得与部分事件双算；
- holding/already_held/占位行；跨日裸 id 撞键 vs `(date,id)`；join 扇出；
- 缺列/schema 漂移；era 边界 2026-07-01 vs 6/27；A9 exclusion；source 混入 MANUAL/POSITION_SYNC；
- R0 provisional vs invalid fees；geometry valid 但 fee unknown。

期望不变量：unknown 不补零、不冒净；invalid fees 不 provisional；provisional 不入有效汇总；缺列不毛额兜底；冻结副本不变；风险 unknown 不静默消失。

#### 12.6.4 回放门

| 门 | 条件 | 失败处置 |
|---|---|---|
| G12-1 身份 | 输入/代码/artifact hash 可核；ET 日与窗口明确 | 阻断回放结论 |
| G12-2 parity | 零差批逐字段等价；SQL 投影 canonical parity 全过 | 该点不得迁移 |
| G12-3 diff 可解释 | 差额=费用/unknown/era/A9/source；旧口径并列 | 降级批 1，用户裁 |
| G12-4 coverage | 表现读数必报 known/unknown/coverage；低于预注册门=INSUFFICIENT/NOT_MEASURABLE | 不得假 PASS |
| G12-5 risk unknown | 风险/对账 unknown 行与敞口可见 | 挂 L4-R，不静默丢行 |
| G12-6 prompt | prompt/memory 输入变化≥5 ET 日影子；无 gate 读 | 不接生产 |
| G12-7 frozen | OFFICIAL/冻结 cohort/测试副本 hash 不变 | 只标漂移，不重写 |
| G12-8 零副作用 | `mode=ro`/隔离输出；无 broker/model/push/cron/DB 写 | 立即停止 |

### 12.7 四类隐患：P1-A 设计级扫描

#### 硬编码候选

- **刻意不变量**：A10 `2026-07-01`、A9 首跑批 exclusion、A11 `mfe_pct<0.3%`、95% 覆盖门、R0 provisional 分类、冻结测试逐字副本。不得当普通魔法数“优化”。
- **风险候选**：`COALESCE(fees_est,0)`、`COALESCE(pnl_net,realized_pnl)` 净额兜底、6/27 vs 7/1 边界副本、A9 内联缺 `json_valid` 守卫、缺列 fail-open 空谓词/毛额回退、SQL 公式散落 db_utils/scripts。
- **待 V12 证实**：哪些是预注册常量，哪些是漂移副本；缺列探测在表现/风险/对账中的实际语义。

#### 脏代码候选

- 同一“净额”标签下混装毛额、known-net、provisional、账户 gross MTM。
- unknown 折叠为 0 或静默过滤；风险侧丢 unknown 行可能隐藏亏损。
- `unified_trade_metrics` 自谓 SSOT 却读毛额，高扇出放大漂移。
- 双口径塌缩成同一数；coverage 缺失但报表仍像完整净额。
- partial canary 与全平合并双算；external_close 缺费被当 bug 回填。

#### 死代码候选

- 本层不判死。`net_basis_status/provisional_n/net_evidence` 等字段须先登记消费方；禁用≠死，冻结副本≠死。
- registry views、DA skill 视图、archive/死键属 P2/P3 六面零引用队列，不在 P1-A 顺手删。

#### 架构腐化候选

- SQL/utils 藏第二净额权威；测量/并行披露静默变成正式判分源。
- 风险/对账借“known-net 子集”静默丢 unknown，形成 fail-open 资本盲区。
- prompt/lessons/gate 耦合：修尺子顺带改 LLM 输入或交易门。
- 旧文档公式继续被当现行权威；临时 `net_evidence` 无退出门。
- 高扇出 god module 与跨时代 cohort 拼接；冻结历史被 rolling 重写。

### 12.8 后续微批与停层（均另需授权，不自动执行）

| 微批 | 范围 | 门 | 半径 |
|---|---|---|---|
| P1-A0 | 只读 census 刷新 + 消费方分类台账 + golden baseline 冻结 | G12-1/G12-8；不改生产消费方 | 审计/隔离输出 |
| P1-A1 | 零差表现点：净已对齐但缺 era/A9 的 scripts 优先 | G12-2 逐字段零差；一次一点 | scripts-only 优先 |
| P1-A2 | 有差报表/复盘：known-net 标签与双口径并列 | G12-3/G12-4 + 用户裁；不切正式 verdict | 报表展示 |
| P1-A3 | prompt/memory 历史块 | G12-6 ≥5 ET 日影子；确认无 gate 读 | 行为相邻 |
| 另批 | 正式 verdict 源切换（entry-confirm/da-frequency） | 独立预注册+影子+用户裁 | 判分层 |
| 另批 | 风险/账户 unknown 处置与六日亏权威 | L4-R 人工风险裁决 | 风控层 |
| 另批 | LEDGER-CALIBER/A2 指针文档漂移修正 | L6 治理；不静默改写历史 | 文档 |

每批只动一个变量；app/ 改动须重启审批+启动冒烟；scripts-only 也不得顺带上线他人 WIP。

### 12.9 V12 未决与关闭条件

| ID | 未决 | 关闭条件 | 本轮边界 |
|---|---|---|---|
| V12-1 | 残余消费方当前字段级净额公式与真实消费链 | L8 源码/只读 SQL + golden baseline | 不凭文档宣称已全量对齐 |
| V12-2 | SQL 投影与 canonical parity、缺列行为 | 矩阵+冻结真实行全等；缺列显式不可测 | 不新增独立 SQL 公式 |
| V12-3 | 风险/对账 unknown 暴露与 fail 语义 | L4-R 裁决 + exposure replay | P1-A 不改闸 |
| V12-4 | 正式 verdict 源切换对覆盖/判分影响 | 独立预注册+影子+用户裁 | 并行披露≠切换 |
| V12-5 | prompt/lessons/gate 耦合 | ≥5 ET 影子 + 消费方登记 + 无 gate 读证明 | 不静默改 LLM 输入/门 |
| V12-6 | OFFICIAL/冻结 cohort/测试副本身份 | hash/判据字段不变 | 不 rolling 覆盖/重写 |
| V12-7 | LEDGER-CALIBER/A2 旧公式文档漂移 | L6 修正落档 + 指针 | 本轮不改旧文档 |
| V12-8 | `unified_trade_metrics` 高扇出调用方 | 枚举消费方 + 单独批回放 | 不直接改高扇出件 |
| V12-9 | partial canary/external_close 合并净额在全部消费方一致 | 回放证明不双算、unknown 单列 | 不回填费用 |
| V12-10 | A9/A10 双口径真实输出非塌缩 | 契约断言 + 报表字段级对拍 | 不只看注释 |

### 12.10 本层出口建议与确认点

**P1-A 设计评审建议：PASS_WITH_RISKS。**
**实施准入：NOT_GRANTED。**
**V8-3 / 整体实证验收：NOT_CLOSED。**

风险接受边界：

- 接受 known-net 覆盖率不足、`INSUFFICIENT/NOT_MEASURABLE`、报表数字变化、旧口径不可比、fail-close 可用性损失。
- 不接受 unknown=0、gross-as-net、风险侧静默丢 unknown、正式 verdict 静默切换、冻结历史重写、第二净额 SSOT。
- 本节确认只通过 P1-A 设计分类与 golden replay 规则；不授权代码/config/cron/DB/prompt/env 修改、重启、交易、推送、退役、发布、改判据。
- 用户确认后，下一机械点建议为 **P1-A0 只读 golden baseline / 分类台账**（仍不改生产行为）；实施微批另需授权。若需修改净额权威/分类/回放门，继续停在 P1-A；P1-B push 旁路、P1-C test 隔离保持排队，不展开。

待用户裁决：确认 P1-A 设计后进入 P1-A0 只读基线；或要求修改设计；或显式授权某实施微批。当前不自动实施。

## 13. P1-A0 · 只读 golden baseline / 分类台账（已执行，待用户确认）

> 状态：**用户「继续」按 §12.10 确认点进入 P1-A0；只读取证已执行；P1-A1 实施准入 NOT_GRANTED；V8-3 与整体实证 NOT_CLOSED。**
> 边界：本节是证据冻结，不是迁移实施。未改 `app/`、`scripts/`、config、cron、生产 DB、prompt、env；未重启、未跑测试、未交易/推送/退役。源码仅只读 census/hash；DB 仅 SQLite URI `mode=ro` + 隔离 snapshot；canonical 以文件路径加载，不 import app 包。

### 13.1 输入身份与隔离产物

- Git：branch `fix/20261225-source-quality-observability`，HEAD `fbaa61af0ca4f6e6eb1c25b8fe4b694278d499ed`。`app/`+`scripts/` 既有 WIP 保留：10 modified + 4 untracked；本批未新增/修改/提交其中任何文件。
- 隔离产物目录：`data/audits/p1_a0_20261229/`。
  - `manifest.json`：git/WIP、canonical/db_utils hash、DB snapshot 身份、自然 artifact hash、候选文件 hash。
  - `census_refresh.json`：静态 census 刷新与逐文件 flags。
  - `db_baseline.json`：SIM/LIVE 只读净额基线、unknown 行、A9/A10 双口径。
  - `classification_ledger.json`：18 个关键簇、85 个旧详列点刷新、68 个未映射候选文件、76 个风险模式文件。
  - `artifact_integrity.json`：隔离产物含 SQLite sidecar 全量 hash。
  - `formal_artifact_identity.json`：正式源/评分卡 artifact 身份。
  - `ftseek_us.snapshot.db` sha256 `81a8bc7c6907e74c62e916ade4e93a5481f5bd1f775b2cc311826b65ca612299`；`ftseek_us_live.snapshot.db` sha256 `72fffeb352aca045a4e6854675d238cd55b9a6703a67f299e3abac6e04fb02e9`。snapshot 期间源 main/WAL/SHM hash 未变。
- 合同身份：`app/review/net_basis.py` sha256 `29d4f64ac684d84ca8fa2e07ab87631d00f040c37fd6bfcae40ca886c9b05a1e`；`app/core/db_utils.py` sha256 `a7f098cc55a2a19851d0d29c3f276f69dda319dc362d87b72c45ed19c5edae8e`；旧 census `scripts/deb20261210_net_reading_census.json` sha256 `cd71e2aab679a073aae9691aa945cedcc943ba112b783fafe3a5de00074be009`。
- 自然产物冻结：`daily_review_2026-12-28.json` `5984ae33…`；`weekly_review_2026-12-21_to_2026-12-25.json` `cd91f505…`；`daily_alert_summary_2026-12-28.md` `3e72fcf6…`；`daily_alert_summary_2026-12-28.push.json` `69668993…`；`monthly_review_2026_11.json` `cb9c09cd…`。完整 hash 见 manifest。
- 正式源身份：
  - `data/shadow/entry_confirm_forward_latest.json` sha256 `c4d8fc84b96c1c26a6175339750a1d8abeea065e70302451667e7fc30f511add`；verdict `INSUFFICIENT`；`net_evidence` n_total=223、unknown_gross_only=9、unknown_gross_sum=161.98；并行净额不改 formal net/coverage/95% 门。
  - `data/shadow/da_frequency_cap_pivot_latest.json` sha256 `883ba6502dd1e94683389c824b0c53a33a241a02821aac1dded5e9b027113d9d`；as_of 2026-12-11，verdict `TOO_EARLY`。
  - `data/exit_scorecard_latest.json` sha256 `50bbb1783c72e24468964670282bf55fbfbd0bd2c6948972288fa878e37d711c`；`pnl_basis` 自述 `net: COALESCE(pnl_net, realized_pnl - fees_est); NULL remains unknown`。
  - `okr_status` / `first_night_gate_report` / `stage_stats` / `post_market_audit` / `review_bundle` 未在 `data/` maxdepth3 找到同名 latest artifact；身份缺口挂 V12-1/V12-4，不伪造基线。

### 13.2 静态 census 刷新（描述性，非实施裁决）

- 当前 `FROM trade_records`：**764 处 / 442 文件**；旧 census 729 处，增加 35 处。
- 启发式盈亏聚合候选（FROM 行 ±100 行内含 SUM/AVG/COUNT 盈亏字段或 Python sum）：**246 处 / 119 文件**；文件级上界 **311 处 / 132 文件**。旧 census 244/134 的窗口/归并方法未逐字复现，**不得把 246 vs 244 当净减少/增加裁决**。
- 旧 85 个详列点已按当前文件 hash/flags 刷新；4 个归并条目保留原文；**68 个当前候选文件无旧详列映射**（可能属归并长尾或新增），挂 V12-1。
- 显式 `net_basis` / `resolve_net_pnl` 消费方：在含 FROM 的 census 文件中 **12 个**；不含直接 FROM 的 helper 消费方见 ledger，不据此宣称全量对齐。
- 风险模式文件：`COALESCE(pnl_net,realized_pnl)` / `COALESCE(fees_est,0)` / `realized_pnl - COALESCE(fees_est…)` 合计 **76 文件**，其中启发式候选 **32 文件**。费用补零模式 10 文件：`app/llm/agent_bridge.py`、`app/llm/prompts/deep_target_analysis.py`、`scripts/entry_blackout_window_stats.py`、`scripts/entry_geometry_review.py`、`scripts/factor_ic_backfill.py`、`scripts/fee_reconcile_report.py`、`scripts/okr_status.py`、`scripts/peak_input_ab_replay.py`、`scripts/post_market_audit.py`、`scripts/ue_tier_gate_shadow_eval.py`。这些只是候选，风险/对账/费用标定/冻结历史可能刻意豁免；逐点语义留 L8/V12。

### 13.3 只读 DB 基线（描述性，不是正式 verdict / 经济 PASS）

| 载体 | 总行 | 已平 union | known net | unknown | coverage | known net sum | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| SIM 全史 | 1450 | 1446 | 1432 | 14 | 99.03% | +$9052.0133 | 5 UNKNOWN_GROSS + 9 UNKNOWN_FEES；open 4 |
| SIM A10 含 A9 | — | 1088 | 1079 | 9 | 99.17% | −$4929.1367 | A9 首跑批 4 行：1521/1522/1524/1526 |
| SIM A10 剔 A9 | — | 1084 | 1075 | 9 | 99.17% | −$4280.2767 | unknown 9 行均 external_close 缺费，gross sum +$161.98 |
| LIVE 全史 | 17 | 17 | 4 | 13 | 23.53% | −$15.09 | unknown 13 均缺费，gross sum +$384.07；A10 closed 3 |

- SIM 全史 +$9052 vs 现役剔 A9 −$4280 的符号差再次证明 A10 不是装饰；本读数只作基线，不替代 entry-confirm/OKR 正式判分。
- SIM A10 unknown 9 行与 entry-confirm `net_evidence.unknown_gross_sum=161.98` 同量级同身份；不得补零、不得回填费用、不得把 gross 当 net。
- LIVE unknown 13 行多为 MANUAL/POSITION_SYNC/GHOST_CLEANUP 旧时代；风险/账户侧必须可见，不得借 known-net 子集静默丢弃。P1-A0 不改闸。

### 13.4 分类台账与四类隐患刷新

- ledger 覆盖 18 个关键簇：canonical、复盘头条/bundle、daily alert/partial canary、lessons/experience/review_loop、review_orchestrator、周/标的表现、live weekly、cohort、dashboard/heartbeat、risk guards、unified_trade_metrics、正式 settlers、OKR/scoring、exit_scorecard、first_night、prompt/memory、R0 diagnostic、fee/recon。
- 路径纠偏：`unified_trade_metrics` 当前位于 `app/metrics/unified_trade_metrics.py`；`edge_weekly_report` 当前位于 `app/decision/edge_weekly_report.py`。旧文档路径不静默改写，后续 L6 加指针。
- `scripts/settle_entry_confirm_forward.py` 属既有 WIP modified；本批只冻结当前 hash，不提交、不重启、不切换 verdict 源。
- 硬编码候选：A9/A10/A11/95% 门/冻结副本仍是刻意不变量；费用补零与毛额兜底是风险候选，但须逐点区分豁免/冻结/漂移。
- 脏代码候选：同标签混装 gross/known-net/provisional/账户 MTM；unknown 静默过滤；coverage 缺失仍像完整净额；partial canary 双算风险。
- 死代码：本批不判死。禁用≠死，冻结副本≠死，archive/长尾不顺手删；六面零引用另批。
- 架构腐化：第二净额 SSOT、测量静默接闸、风险侧丢 unknown、prompt/lessons/gate 耦合、旧文档公式被当现行权威、高扇出 god module、冻结历史 rolling 重写。

### 13.5 P1-A0 出口门

| 门 | 结果 | 说明 |
|---|---|---|
| G12-1 身份 | PASS_WITH_RISKS | DB/code/census/自然 artifact/已找到正式源 hash 可核；部分正式 artifact 未找到，不伪造 |
| G12-8 零副作用 | PASS | 源 DB `mode=ro`；snapshot 前后源文件 hash 未变；只写隔离目录；无 broker/model/push/cron/生产 DB 写 |
| G12-2–G12-7 | NOT_EXECUTED | 未迁移、未 parity/diff replay、未切正式源、未改 prompt/风险/冻结历史 |

**P1-A0 只读基线建议：PASS_WITH_RISKS。**
**实施准入：NOT_GRANTED。**
**V8-3 / 整体实证验收：NOT_CLOSED。**

### 13.6 未决与下一机械点

- V12-1：census/ledger 已刷新，但 68 个未映射候选与逐点语义未闭。
- V12-3：LIVE unknown 暴露已记录；风险闸语义仍待 L4-R。
- V12-4：entry-confirm/da-frequency/exit_scorecard 身份已冻结；正式源切换仍未授权，部分 artifact 身份缺口未闭。
- V12-2/V12-5–V12-10：未执行 parity/prompt/frozen/高扇出/双口径回放，保持 OPEN。
- 用户确认 P1-A0 后，下一机械点建议为 **P1-A1 零差迁移候选选择 + parity 门设计**（scripts-only 优先，一次一点）；任何代码迁移仍须单独授权。P1-B push 旁路、P1-C test DB 隔离保持排队。

### 13.7 验证补记（同轮凭据修正，不改基线语义）

- 初次验证日志有两处工具性失败：① snapshot 路径拼接重复；② manifest 的 git porcelain 首行前导空格被生成脚本 `.strip()` 去掉。两者均非生产 WIP/DB 变化。
- 修正：`manifest.git_status_app_scripts` 首行恢复为 `" M app/playbook/config.py"`，并登记 `verification_corrections`；生成脚本 `/tmp/ftseek_p1_a0_readonly_baseline.py` 已改为保留 `splitlines()` 原样。隔离 `artifact_integrity.json` 重新生成。
- 最终复核命令：`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek-p1-a0-verify.py`；日志 `/tmp/ftseek-p1-a0-verify.log`。
- 结果：`JSON_PARSE_OK` 6；`WIP_EXACT_OK` 14；`CODE_CENSUS_IDENTITY_OK` 119；`SNAPSHOT_HASH_OK`；`FORMAL_ARTIFACT_IDENTITY_OK` 5；`DB_BASELINE_INTERNAL_OK`；`CENSUS_LEDGER_OK`；`ARTIFACT_INTEGRITY_OK` 11；`HANDOFF_DIFF_CHECK_OK`；`DEB_NO_INDEX_WHITESPACE_OK rc=1`；`P1_A0_VERIFY_OK`。
- 边界：仅修正隔离审计凭据与验证记录；未改 `app/`、`scripts/`、config、cron、生产 DB、prompt、env；未重启/测试/交易/推送/退役。G12-2–G12-7 仍 `NOT_EXECUTED`；P1-A1 实施准入 `NOT_GRANTED`；V12、V8-3 与整体实证 `NOT_CLOSED`。

### 13.8 用户裁决（2026-12-29）

- 用户「继续」按 §13.6 确认点裁决：**确认 P1-A0 只读 golden baseline / 分类台账**；进入 **P1-A1 零差候选选择 + parity 门设计**。
- 本确认只解除 P1-A0 的“待用户确认”状态，不扩大授权：**P1-A1 实施准入仍 `NOT_GRANTED`**；不自动打开实现语义、不自动迁移、不自动进入第二个候选点。
- P1-A0 基线不重做；本轮仅复核身份：`/tmp/ftseek-p1-a0-identity-recheck-20261229.log` 末尾 `P1_A0_VERIFY_OK`，rc=0。V12、V8-3 与整体实证仍 `NOT_CLOSED`。

## 14. P1-A1 · 零差候选选择与 parity 门设计（设计落档，待用户确认）

> 状态：**P1-A1 设计落档待确认；实施准入 `NOT_GRANTED`；V13 `OPEN`；V12 / V8-3 / 整体实证 `NOT_CLOSED`。**
> 边界：本节只完成候选排序、边界取舍、零差异门禁与微批停层规则。未打开 `app/`、`scripts/`、`tests/` 实现源码语义；未改生产代码/config/cron/DB/prompt/env；未重启/测试/交易/推送/退役/commit/push。历史 DEB/census 中的源码行号与读数只作文档证据，须由 V13 只读源码确认后才可成为实施前提。

### 14.1 设计初衷

1. **先选最窄零差点，再谈收敛**：P1-A1 只挑“净额语义已对齐或可证明 canonical parity、仅缺 era/A9 结构谓词”的 scripts-only 表现点；用冻结快照＋冻结参数证明当前输出零差，关闭未来窗口放宽时的结构性暴露面。
2. **零差不是全局恒真**：当前窗口恒真≠历史参数恒真≠未来滚动窗口恒真。任何受支持历史参数出现业务差，立即降级为 caliber-diff / batch1，双口径并列＋用户裁；不得标“全局零差”。
3. **表现谓词只进表现聚合**：assignment / linkage / coverage / recon / fee-calibration 分母不得被 era/A9 表现谓词过滤。混合报表若不能干净分离，降级，不硬改。
4. **披露必须已在生产输出存在**：required closed/known/unknown/coverage/fee_basis 若需新增字段，就是输出变更，归 P1-A2；隔离 parity sidecar 只能记录基线覆盖，不能冒充生产披露已闭。
5. **SIM-first、fail-close 可用性可接受，fail-open 资本风险不可接受**：unknown 不补零、不冒净；缺净额列 `NOT_MEASURABLE`；风险/对账不借 known-net 子集静默丢 unknown；不切正式 verdict、不改闸、不改 prompt、不重写冻结历史。

### 14.2 证据与身份

- Git：branch `fix/20261225-source-quality-observability`，HEAD `fbaa61af0ca4f6e6eb1c25b8fe4b694278d499ed`；`app/`+`scripts/` 既有 WIP 精确 14 行保留，不提交、不上线、不 stash。
- P1-A0 输入身份沿用 §13：SIM snapshot `81a8bc7c6907…`、LIVE snapshot `72fffeb352ac…`、`net_basis.py` `29d4f64ac684…`、`db_utils.py` `a7f098cc55a2…`、旧 census `cd71e2aab679…`。
- 设计选择产物隔离目录：`data/audits/p1_a1_20261229/{selection_manifest,candidate_shortlist,parity_gate_design,artifact_integrity}.json`。生成脚本 `/tmp/ftseek_p1_a1_design_selection.py` 只消费 P1-A0 JSON、旧 census、文档/候选文件 hash、自然 artifact 与 crontab grep；不 parse 实现源码语义。
- 描述性基线只作风险背景，不作经济 PASS：SIM A10 剔 A9 closed 1084 / known 1075 / unknown 9 / coverage 99.17% / known net −$4280.2767；LIVE 全史 closed 17 / known 4 / unknown 13 / coverage 23.53% / known net −$15.09。unknown 不补零、不回填。
- 自然 cron 只读核对：`8 9 * * 2-6 cd /opt/ftseek/FTSeek-US && PYTHONPATH=. timeout 300 venv/bin/python scripts/sim_expansion_report.py --daily --output-json data/shadow/sim_expansion_latest.json --output-md data/shadow/sim_expansion_latest.md >> logs/sim_expansion_report.log 2>&1`。CST=ET 20:08；CONTROL-LOOP-LEDGER L167 与 DEB-20261218 §10.3 登记一致。

### 14.3 选择规则

| # | 规则 | 失败处置 |
|---|---|---|
| S1 | scripts-only、非 WIP、当前 sha256 等于 P1-A0 census；`app/` 点须另批重启审批，不作首选 | 停 / 另批 |
| S2 | 表现净额已用 `resolve_net_pnl`，或直接 `pnl_net` 但可证明 canonical parity；表现路径无 gross fallback / fee zero-fill | 降级 P1-A2 |
| S3 | 表现聚合可与 assignment/coverage/recon/fee-calibration 分母分离；谓词只进表现聚合 | 不能分离则降级 |
| S4 | required closed/known/unknown/coverage/fee_basis 披露已在生产输出存在；新增披露字段≠零差 | 归 P1-A2 |
| S5 | 零差只绑定冻结快照＋冻结参数；受支持历史参数必须探测，任何业务差降级 batch1 | 不标全局零差 |
| S6 | 一次一逻辑点；单文件回滚；不改 cron/config/DB/prompt/env；parity 不覆盖 latest | 停 |
| S7 | 隔离 `mode=ro`/`query_only=ON`；无 broker/model/push/cron/生产 DB 写；probe 连接 finally 关闭；不建持久 SQL VIEW | 立即停 |
| S8 | P1-A1 不判死代码、不删除；未来退役须六面零引用证据 | 另批 |
| S9 | 任一门失败停当前点，降级 P1-A2/A3/risk/formal-source/frozen 队列；不自动扩 scope | `NOT_CLOSED` 待裁 |

### 14.4 条件候选排序（V13 源码确认前不得实施）

#### rank 1 · `scripts/sim_expansion_report.py`（首选，条件成立才进微批）

- 当前 hash：`8a73e71fbd043bbd521574c68dbca861a53abe75731e1b1d1b6f8a6c6b179630`；非 WIP。
- census flags：imports/uses `resolve_net_pnl`；无 `perf_where` / era / A9；无 `COALESCE(pnl_net,realized_pnl)`、无 fee-zero。旧 census 无详列点，属当前候选刷新，不凭文件名判安全。
- 自然产物：`data/shadow/sim_expansion/2026-12-28.json` sha256 `f6ca72d936db15167d6b133c1f40e62549f133fcc870194e21e33042201ab25b`；latest JSON/MD 与 dated JSON/MD hash 相同。schema `sim_expansion_report.v1`，`record_only=true`，`production_behavior_changed=false`；net rule=`resolve_net_pnl`；counterfactual null owner=RFC-158。
- 12-28 ALL 基线：assignment 8 / executed 6 / rejected 2 / pending 2 / resolved 4 / known_net 4 / coverage 0.5 / over_resolved 1.0 / actual net +$35.94；DA +$28.49、EXT_X1 +$7.45、DA_REJECTED_SHADOW net null。该读数是单日描述性基线，不是经济 PASS。
- 为什么首选：scripts-only、cron-live 只读报告、已有 coverage/cardinality/separation/units/record_only 披露、不可变 dated archive＋原子 latest；若表现/assignment 可分离，半径最小。
- **V13-1 必须确认**：精确 SQL 位点与 CLI 参数面；assignment/linkage/coverage 分母与实际净额表现聚合是否分离；era/A9 只进表现 WHERE 后是否不改 assignment counts、link_status、rejection reasons、RFC-158 presence、coverage 分母；受支持历史日期/窗口能否触及 pre-2026-07-01 或 A9 2026-09-17；输出 writer、latest 原子指针、import side effects、无 push/order/DB write/broker/model。
- **降级条件**：表现/assignment 不能干净分离；需新增生产披露字段；任一受支持历史参数业务差；发现 push/order/DB write/broker/model side effect。
- 条件微批：`P1-A1-SIM-EXPANSION-PERF-ONLY`，**`NOT_GRANTED`**。回滚=恢复该单文件；scripts-only 下次运行加载恢复代码；无 cron/config/DB/prompt/env 回滚。

#### rank 2 · `scripts/post_market_audit.py` performance views only（fallback）

- 当前 hash：`d173db5d12d9e9277eaf6e2d10c704eec940afcde56bcca0bfedd7f2d6b5e704`；非 WIP。
- census flags：uses `resolve_net_pnl`、A9 present、A10 missing；fee-zero flag 存在但旧 census 指向 `:112` 费用标定豁免视图。旧 census `:149` 的 `COALESCE(pnl_net,realized_pnl)` 是历史读数；DEB-20261217 §14 已记录统一 `resolve_net_pnl`，当前语义须 V13-2 证实。
- 先例：DEB-20261217 §14 closed/known/unknown 披露存在；12-14 closed 15 / known 13 / unknown 2 / net +$430.15；`--no-push`、业务内容 sha256 去重、同步成功才写 `.push.json`；Hermes Step1 `--no-push`。catalyst-review coupling 当前文档为 no-op，但未来复活可能绕过 `--no-push`，须源码确认。
- **V13-2 必须确认**：9 个 performance views 与 `:112` fee-calibration exempt view 可分离；fee-zero 只属豁免路径且不动；coverage/unknown 字段已在生产输出；`--no-push` 真 suppress push；CLI 历史窗口参数与 artifact 生成路径。P1-A0 latest artifact 身份缺口不得伪造基线；必要时在源码授权后从冻结 snapshot 隔离生成。
- **降级条件**：performance/exempt 不能分离；历史参数有差；需新增披露字段；push side effect 不能排除。
- 条件微批：`P1-A1-POST-MARKET-PERF-VIEWS-ONLY`，**`NOT_GRANTED`**。不自动作为第二点执行。

#### rank 3 · `scripts/entry_window_cohort.py`（纯研究，后置）

- 当前 hash：`6e64151dc140b35aaf420a3c362070f9a95b1472545e5feefa72bb2c063c7a4a`；旧 census `:42` 直接 `pnl_net`，A10 `era_clean_where` present，A9 missing。
- RFC-143 已接 era＋口径标注，测试过 `--days 10/200`；历史窗覆盖 9/17 A9 会差， likely 不是全参数零差。
- **V13-3 必须确认**：direct `pnl_net` vs canonical parity；A9 双口径输出与 coverage 披露；`--days 10/200` 及其他受支持历史窗。
- **降级条件**：历史 A9 窗有差；双口径/coverage 字段缺失；canonical parity 失败。后置研究点，不作首个 A1 实施。

#### 非 A1 警示 · `scripts/weekly_trade_summary.py`

- 当前 hash：`f3f16fcd8601c22d39eec8f5c9bbd9a5d8ef81b3634365cd3877568a9ce1aa00`；A9 present / A10 missing，但 `COALESCE(pnl_net,realized_pnl)` gross-fallback 结构性风险。
- 处置：不是简单零差；canonical projection parity＋diff adjudication，likely P1-A2。不得因“周窗当前恒真”直接迁。

### 14.5 排除项（本层不动）

| 目标 | 排除理由 |
|---|---|
| `da_chain_contract_audit` | WIP + DIAG-PROVISIONAL |
| `settle_entry_confirm_forward` | WIP + formal verdict source；切换须独立预注册/影子/用户裁 |
| `daily_alert_summary` | account/recon exempt + push-adjacent；旧 census 对当前语义 stale |
| `deb20261218_*` frozen replays | FROZEN-HIST，保身份 |
| `okr_status` / `okr_2026_11_scoring` | A2 `perf_where` 已迁；OFFICIAL frozen，不 rolling 覆盖 |
| `exit_scorecard` | A2 batch1 历史 `--since` 有差；双口径＋用户裁 |
| `first_night_gate_report` | header label 已修；冻结判据 1/4 不动 |
| `live_weekly_review` | REAL surface，非 SIM-first A1 |
| fee/recon scripts/views | RECON-EXEMPT；A9/A10 豁免保留 |
| risk guards / account loss / drawdown | RISK-ACCOUNT；L4-R 另裁 |
| prompt/memory/lessons/gate inputs | P1-A3 或行为相邻影子；不静默改 LLM/gate |
| `app/metrics/unified_trade_metrics.py` | V12-8 高扇出；先枚举消费方 |
| frozen test copies / `tail_attribution` / `s1_arm` B23 | FROZEN-HIST，逐字保留 |
| archive / dead-key cleanup | P1-A1 不删除；六面零引用另批 |

### 14.6 G13 parity 门（映射 G12；失败即停/降级）

| 门 | 名称 | 要求 | 失败处置 |
|---|---|---|---|
| G13-1 | 身份 | 冻结 DB snapshot/code/dependency artifact hash、CLI params、ET window、source/lane/cohort、A9/A10 caliber、exact WIP | 停；无 parity 结论 |
| G13-2 | 源码语义确认 | V13 只读证明 performance-only placement、分母分离、既有披露、CLI 参数面、writer、零 side effect | 停 / 降级；不实施 |
| G13-3 | 隔离 | `mode=ro`+`query_only=ON`；隔离输出；无 latest/cron/push/生产 DB 写/broker/model；probe finally 关闭；无持久 VIEW | 立即停 |
| G13-4 | 谓词位置 | era/A9 在 WHERE 内、GROUP BY/ORDER BY 前、JOIN alias 正确；只进表现聚合；不进 assignment/coverage/recon/fee-calibration 分母 | 修 probe 或降级；假差不作迁移证据 |
| G13-5 | canonical net parity | SQL 投影对 `resolve_net_pnl` 合成矩阵＋冻结真实行全等；finite `pnl_net` 优先；gross+fees 双 finite 才回算；缺净额列 `NOT_MEASURABLE`；无 gross fallback/fee zero | 该点不得迁移 |
| G13-6 | 冻结双跑零差 | 同冻结 snapshot＋同 params 旧/新隔离双跑；除时间戳外业务字段/字节相等；不新增生产输出字段；记录 business-content hash | 降级 caliber-diff/batch1 |
| G13-7 | 参数/窗口语义矩阵 | 当前冻结窗＋所有受支持历史参数（如 `--days 200`、`--since 2026-06-01/07-01/09-17`）；A9/A10 边界与 source mix | 任一历史业务差⇒非全局零差；双口径＋用户裁 |
| G13-8 | coverage/双口径非塌缩 | 生产输出已披露 closed/known/unknown/coverage/fee_basis；隔离 sidecar 记录基线覆盖；delta distinct-cardinality 含边界控制，全零 delta 含控制=未接线 | 披露缺失⇒P1-A2；控制塌缩⇒停 |
| G13-9 | WIP/回滚/side-effect | exact 14 行 WIP 不变；一逻辑点＋单文件回滚；scripts-only 不重启；不 commit/push/把测试当经济样本/服务/交易/推送/退役 | 停；保他人 WIP |
| G13-10 | 停层/降级纪律 | 任一失败停当前点；分类入 P1-A2/A3/risk/formal-source/frozen；不自动第二点、不扩 scope | `NOT_CLOSED` 待裁 |

### 14.7 parity 协议与关键取舍

1. **冻结输入身份**：DB snapshot sha256、code sha256、依赖 artifact hash、CLI params、ET 日/窗口、source/lane/cohort、A9/A10 含/不含口径、exact WIP。身份不全，不得开跑。
2. **隔离双跑**：旧/新同参数对冻结 snapshot 双跑，输出只写隔离目录；业务字段/字节相等，时间戳单列白名单；记录 business-content sha256。不得覆盖生产 latest/dated archive。
3. **合成契约矩阵**：只钉合同，不是经济样本。覆盖 `pnl_net` finite/missing/NaN/Inf/non-numeric/0/empty；gross+fees 双 finite/单缺/双缺/负费/NaN/Inf；gross-only external_close；known-fee 回算；finite `pnl_net` 优先于不一致回算；instruction.pnl 已净不二次扣费；open 行 `realized_pnl=0` 不当已结算；partial canary combined/uncombined 不双算；holding/already_held/placeholder；跨日裸 id 撞键 vs `(date,id)`；join fanout；缺列/schema drift；era 2026-07-01 vs 6/27；A9 exclusion；MANUAL/POSITION_SYNC source mix；R0 provisional vs invalid fees。
4. **参数/窗口矩阵**：当前冻结日窗＋受支持 rolling/historical 参数。A9 边界控制围绕 2026-09-17 ids 1521/1522/1524/1526；A10 边界控制围绕 2026-07-01 与 pre-era MANUAL/POSITION_SYNC；缺列控制单列。**未来窗口陷阱**：给 rolling/report 查询加 era/A9，即使今日窗恒真，也可能是未来窗口语义变更；历史参数有差即降级，不得标全局零差。
5. **canonical net 合同**：唯一权威 `app/review/net_basis.resolve_net_pnl`。finite `pnl_net` 直接用；缺失/非法时仅当 `realized_pnl` 与 `fees_est` 双 finite 才回算；否则 None/`NOT_MEASURABLE`。禁止第二 SQL SSOT、缺列 gross fallback、fee zero-fill、持久 SQL VIEW。SQL 只是经 parity 证明的派生投影。
6. **缺列语义取舍**：净额缺列⇒`NOT_MEASURABLE`，不毛额兜底。era 缺列 fail-open 空谓词是既有刻意取舍，仅适用于 era predicate；隔离 sidecar 记录 degraded，不宣称结构闭。A9/fee/recon 不得借 era fail-open 静默丢行。
7. **谓词位置与 probe**：era/A9 必须在 WHERE 内、GROUP BY/ORDER BY 前，JOIN alias 正确；禁止 post-aggregation boolean ordering。probe 连接 finally 关闭；fail-open probe exception 不得泄漏连接。历史 A2 假差先例：GROUP BY/ORDER BY 后拼谓词曾致假序差，不得重演。
8. **混合分母 rule**：performance predicates 只进 performance aggregation。assignment/coverage/recon/fee-calibration 分母保持原样；若同一 SQL 无法干净分离，降级，不硬改。
9. **披露 rule**：required coverage/disclosure 必须已在生产输出存在。新增 coverage 字段=输出变更⇒P1-A2。隔离 parity sidecar 可披露基线覆盖，但不能关闭生产披露缺口。
10. **双口径非塌缩**：delta distinct-cardinality 检查必须包含预期有语义差的边界控制；若含控制仍全零 delta，是谓词未接线/控制失效，不是 PASS。
11. **WIP/回滚**：exact 14 行 `app/`+`scripts/` WIP 不变；一逻辑点、单文件回滚；scripts-only 下次运行加载新/旧代码，无需重启。不得顺带上线他人 WIP。
12. **停层**：任一门失败停当前点；降级到 P1-A2/A3/risk/formal-source/frozen 队列；不自动第二点。正式 verdict 切换、风险闸、prompt/memory、删除/退役均另批。

### 14.8 四类隐患：P1-A1 设计级扫描

- **硬编码**：A10 `2026-07-01`、A9 首跑批 exclusion、A11 `mfe_pct<0.3%`、95% 覆盖门、冻结副本是刻意不变量，不当普通魔法数优化。风险候选是 fee-zero、gross fallback、6/27 vs 7/1 边界副本、A9 内联缺 `json_valid`、缺列 fail-open 被误用到净额/风险。
- **脏代码**：同“净额”标签混装 gross/known-net/provisional/账户 MTM；unknown 折叠 0 或静默过滤；coverage 缺失仍像完整净额；partial canary 双算；latest 被 parity 覆盖；双口径塌缩成同一数。
- **死代码**：本层不判死。禁用≠死，冻结副本≠死，archive/长尾不顺手删；六面零引用另批。
- **架构腐化**：SQL/utils 藏第二净额权威；测量/并行披露静默接闸；风险/对账借 known-net 丢 unknown；prompt/lessons/gate 耦合；旧文档公式被当现行权威；高扇出 god module；冻结历史被 rolling 重写。

### 14.9 V13 未决与关闭条件

| ID | 未决 | 关闭条件 | 本轮边界 |
|---|---|---|---|
| V13-1 | `sim_expansion_report` 源码语义：perf/assignment 分离、CLI、writer、side effects | 只读源码确认＋冻结参数面清单；G13-2 过 | 未打开实现源码 |
| V13-2 | `post_market_audit` performance/exempt 分离、`--no-push`、artifact baseline | 只读源码确认＋隔离基线生成路径；不伪造 latest | fallback，未实施 |
| V13-3 | `entry_window_cohort` canonical parity、A9 双口径、历史窗 | 只读源码确认＋参数矩阵；有差降级 | 后置研究点 |
| V13-4 | 首选点冻结双跑＋参数/窗口矩阵 | G13-3–G13-8 全过；任一历史差降级 | `NOT_EXECUTED` |
| V13-5 | 生产披露既有性与双口径非塌缩控制 | 生产输出字段级证据＋边界控制 distinct 检查 | sidecar 不能替代生产披露 |
| V13-6 | 实施时 WIP/单文件回滚/side-effect guard | exact WIP、隔离输出、无 latest/cron/push/DB write/broker/model | 设计规则已落，实施未授权 |

### 14.10 微批与出口建议

| 微批 | 范围 | 门 | 半径 | 授权 |
|---|---|---|---|---|
| P1-A1-SIM-EXPANSION-PERF-ONLY | `sim_expansion_report.py` 可分离实际净额表现视图；仅 era/A9 结构谓词 | G13-1–G13-10；V13-1 先过 | scripts-only；不覆盖 latest；单文件回滚 | `NOT_GRANTED` |
| P1-A1-POST-MARKET-PERF-VIEWS-ONLY | `post_market_audit.py` 9 performance views；`:112` fee-calibration 豁免不动 | G13-1–G13-10；V13-2 先过 | scripts-only；`--no-push` 隔离；单文件回滚 | `NOT_GRANTED`；不自动第二点 |
| P1-A2 | 有差报表/复盘、披露新增、weekly gross fallback、entry_window 历史 A9 差 | G12-3/G12-4＋双口径＋用户裁 | 报表展示 | 另批 |
| P1-A3 / 另批 | prompt/memory、正式 verdict、风险/账户、删除/退役 | G12-5/G12-6/G12-7＋独立裁 | 行为相邻/判分/风控/退役 | 另批 |

**P1-A1 设计评审建议：`PASS_WITH_RISKS`。**
**实施准入：`NOT_GRANTED`。**
**V13：`OPEN`；V12 / V8-3 / 整体实证：`NOT_CLOSED`。**

风险接受边界：接受 known-net 覆盖不足、`INSUFFICIENT/NOT_MEASURABLE`、报表数字变化、旧口径不可比、fail-close 可用性损失；不接受 unknown=0、gross-as-net、风险侧静默丢 unknown、正式 verdict 静默切换、冻结历史重写、第二净额 SSOT、parity 覆盖生产证据。

待用户裁决：确认 P1-A1 设计后，下一机械点建议为 **V13-1 只读源码语义确认**；若同时授权首个 scripts-only 零差微批，仍须 G13 全过才实施，任一失败停/降级，不自动第二点。P1-B push 旁路、P1-C test DB 隔离保持排队，不展开。

## 15. P1-A1 V13-1 · `sim_expansion_report` 源码语义确认（已确认；首选零差微批降级）

> 状态：**V13-1 `CONFIRMED_NOT_SEPARABLE / DOWNGRADE_TO_P1_A2`；G13-2 `FAIL/DOWNGRADE`；首个零差微批 `STOPPED`；implementation `NOT_GRANTED`；V13 / V12 / V8-3 / 整体实证 `NOT_CLOSED`。**
> 本节只追加，不改写 §12–14。用户“继续”按前序确认点解释为：确认 P1-A1 设计，进入 V13-1 只读源码语义确认；不是生产实施授权。

### 15.1 证据与身份

- Git：branch `fix/20261225-source-quality-observability`，HEAD `fbaa61af0ca4f6e6eb1c25b8fe4b694278d499ed`；`app/`+`scripts/` 既有 WIP 精确 14 行保留，不提交、不上线、不 stash。
- 候选身份：`scripts/sim_expansion_report.py` sha256 `8a73e71fbd043bbd521574c68dbca861a53abe75731e1b1d1b6f8a6c6b179630`；`scripts/deb20261218_offline_lib.py` `a9ba01fc537c8423e590916937e72116c659f0565754280232b59be437e62bf8`；`app/review/net_basis.py` `29d4f64ac684d84ca8fa2e07ab87631d00f040c37fd6bfcae40ca886c9b05a1e`；`app/core/db_utils.py` `a7f098cc55a2a19851d0d29c3f276f69dda319dc362d87b72c45ed19c5edae8e`；旧 census `cd71e2aab679a073aae9691aa945cedcc943ba112b783fafe3a5de00074be009`。
- 冻结输入：SIM snapshot `81a8bc7c6907e74c62e916ade4e93a5481f5bd1f775b2cc311826b65ca612299`；LIVE snapshot `72fffeb352aca045a4e6854675d238cd55b9a6703a67f299e3abac6e04fb02e9`。
- 自然产物：`data/shadow/sim_expansion/2026-12-28.json` sha256 `f6ca72d936db15167d6b133c1f40e62549f133fcc870194e21e33042201ab25b`；latest JSON 与 dated JSON hash 相同；dated/latest MD sha256 `f9a749bde0fa47b70bd6095da748e607a28456ac98535a019f5877f6e4db891b`。
- 隔离产物：`data/audits/p1_v13_1_20261229/{source_confirmation,parameter_surface,disclosure_gap,artifact_integrity}.json`。生成脚本 `/tmp/ftseek_p1_v13_1_source_confirmation.py`，日志 `/tmp/ftseek-p1-v13-1-selection.log` 末尾 `P1_V13_1_SELECTION_OK`；复核脚本 `/tmp/ftseek-p1-v13-1-verify.py`。
- 边界：只读源码文本、测试合同、自然产物、冻结 snapshot、crontab；未 import 生产候选，未运行候选 CLI，未改 `app/`/`scripts/`/config/cron/生产 DB/prompt/env；未重启/测试/交易/推送/退役/commit/push。

### 15.2 SQL / CLI / writer / import / side-effect 确认

| 位点 | 当前语义 | 对 A1 零差的影响 |
|---|---|---|
| `:278` | `SELECT * FROM playbook_instructions WHERE date BETWEEN ? AND ? ORDER BY date, id` | DA assignment 母体；加 era/A9 会改 assignment/executed/rejected/pending/resolved/scope |
| `:297` | `SELECT * FROM trade_records WHERE trade_date BETWEEN ? AND ?`，参数为窗口 ±`DA_TRADE_DATE_MARGIN_DAYS=31` | DA linkage 候选＋窗内 trade population；加 era/A9 会改 linkage、identity conflict、EXT_X1 population、scope |
| `:307` | `SELECT * FROM trade_records WHERE decision_id IN (...)`，400 chunks | DA 精确补捞；加 era/A9 会改 linkage/conflict |

- `:63–80` 按文件路径加载 `resolve_net_pnl`，避开 `app/review/__init__.py` 的 daily/weekly DB 依赖；`:223–231` `connect_readonly` = `file:...?mode=ro` + `PRAGMA query_only=ON`；`:849–868` `build_report` finally close。
- `:327–415` DA linkage 要求同 symbol + `metadata.playbook_instruction_id` + `decision_id`；conflict/cross-arm → UNKNOWN，无 fanout。`:482–588` DA actual_net 仅 resolved 且所有 linked trades net known；`:591–662` EXT_X1 open provisional net 不入 actual。
- CLI `:1273–1349`：`--from/--to` ET `YYYY-MM-DD`，默认 today ET；`--db` 默认 `data/ftseek_us.db`；`--entry-confirm-artifact` 默认 `data/shadow/entry_confirm_forward_latest.json`，只读 presence/status；`--output-json/--output-md` required；`--daily` 写不可变 dated archive 后原子刷新 latest。`build_report` 拒绝 `from > to`，但不限制历史范围；无 `--days/--since`。
- writer：非 daily 拒绝覆盖；`write_new_text_atomic` 用 `os.link`，目标存在即失败；`_write_latest_atomic` 用 `os.replace` 只替换 derived latest。`--daily` 会 mkdir 全局 `DAILY_ARCHIVE_DIR=data/shadow/sim_expansion`，写 `_vN` dated archive，再刷新 latest。
- side-effect 面本身干净：无 push/order/broker/model/network/subprocess/DB write；import 边界不牵 app DB 层。但 **parity 不得直接用生产 `--daily`**，除非隔离/monkeypatch archive 与 latest。
- 测试合同已读未跑：unknown net null + coverage；open provisional net not realized；identity conflict/cross-arm no double count；rejected no actual/counterfactual net；EXT_X1 separate；cardinality exemptions；readonly rejects writes；module load no app imports；CLI refuses overwrite；daily immutable `_v2/_v3` + latest refresh。

### 15.3 S3 失败：表现 / assignment 不能在当前 v1 输出合同下干净分离

`summarize()` `:786–841` 同时产出：

- assignment / outcome：`assignment_count`、`executed_count`、`rejected_count`、`pending_count`、`resolved_count`、`unknown_outcome_count`、`rejection_reason_counts`、`arm_counts`、`field_cardinality_warnings`；
- coverage：`known_net_assignment_count`、`known_net_coverage`、`known_net_coverage_over_resolved`、`mfe_coverage`、`mae_coverage`；
- 经济表现：`actual_net_sum_usd`、`actual_net_mean_per_known_assignment_usd`、win/loss/flat、avg win/loss、MFE/MAE mean。

关键分母：`known_net_coverage = len(known)/n`，其中 `n = len(assignments)`，包含 rejected/pending/unknown。由此：

1. 若把 era/A9 加到 trade load SQL，会改变 DA linkage、executed/resolved/pending、identity conflict、scope/population counts，违反“谓词只进表现聚合”。
2. 若只在 summary 过滤经济子集，要么 coverage 分子/分母混口径，要么 summary 与 assignment 明细不可 reconcile。
3. 若要干净分离，需要新增披露字段或新输出合同 ⇒ 非零差，归 P1-A2。

**裁决：S3 `FAIL`；源码确认产物标记 `NOT_CLEANLY_SEPARABLE_UNDER_V1`；`P1-A1-SIM-EXPANSION-PERF-ONLY` 停止，不硬改。**

### 15.4 S4 失败：既有生产披露不足

自然 artifact `data/shadow/sim_expansion/2026-12-28.json` 递归 key 检查：

- `fee_keys = []`
- `closed_keys = []`
- `unknown_keys = ['net_unknown_trade_ids', 'unknown_outcome_count']`
- `basis_keys = ['basis', 'planned_risk_basis']`

已有 `resolved_count / known_net_assignment_count / known_net_coverage / known_net_coverage_over_resolved`，但无显式 `closed_n / unknown_net_assignment_count / fee_basis`。`unknown_outcome_count` 是身份/结局 unknown，不是 net unknown；`net_unknown_trade_ids` 是 assignment 明细，不是 summary 级 unknown net count；`basis/planned_risk_basis` 不是 `fee_basis`。

12-28 ALL 描述性基线：assignment 8 / executed 6 / rejected 2 / pending 2 / resolved 4 / known_net 4 / coverage 0.5 / over_resolved 1.0 / actual net +$35.94；DA +$28.49、EXT_X1 +$7.45、DA_REJECTED_SHADOW net null。该读数是单日描述性基线，不是经济 PASS。

按 §14 规则，新增 required disclosure = 输出变更 ⇒ P1-A2；隔离 sidecar 不能替代生产披露。**裁决：S4 `FAIL`；披露缺口产物标记 `REQUIRED_DISCLOSURE_GAP => P1-A2`。**

### 15.5 历史参数面可达旧时代 / A9；历史业务差未测量

CLI 支持任意 `--from/--to`，无 `--days/--since` 限制。冻结 snapshot 只读 SQL：

- `trade_records` date range `2026-04-24 … 2026-12-28`，total 1450；pre-2026-07-01 closed rows = **351**。
- A9 ids 1521/1522/1524/1526 均存在且 closed，`exclusion_reason=first_run_test_2026-09-17`。
- `playbook_instructions` date range `2026-06-14 … 2026-12-28`，count 5651。
- window rows：2026-06 trades 80 / instructions 135；2026-09-17 trades 16 / instructions 72；2026-12-28 trades 6 / instructions 6。

**历史业务差 `NOT_MEASURED`**：本轮未运行候选 parity/diff，不制造经济样本；但历史可达性成立，不能标全局零差。任何受支持历史参数出现业务差，按 §14 降级 caliber-diff/batch1 + 双口径 + 用户裁。

### 15.6 额外架构隐患

- `app/core/db_utils.py` 提供 `perf_where/era_clean_where/a9_clean_where`，但 import 该模块会执行 global `sqlite3.connect` monkeypatch（`:153–170`），并有 `.env.us` 读取路径（`:173–180`）。未来若要用 SSOT predicate，不能顺手 import 进只读报告而破坏其“无 app DB 层/无 env”边界；需另行设计隔离加载或 P1-A2 方案。
- `--daily` 对 parity 不安全：会写全局 dated archive 并 `os.replace` latest。未来 parity 必须隔离/monkeypatch archive 与 latest，不得覆盖生产证据。
- `sim_expansion_report.v1` 是混合 assignment/performance 输出合同；新增 required disclosure 或拆分 summary 不是零差迁移。

### 15.7 四类隐患：V13-1 源码级扫描

- **硬编码**：`DA_TRADE_DATE_MARGIN_DAYS=31` 是刻意 DA linkage lookback/forward，不是 EXT_X1 window 或 era 边界；A10 `2026-07-01`、A9 exclusion 是已裁不变量；v1 混合输出合同是冻结暴露面。不得当普通魔法数“优化”。
- **脏代码**：`known_net_coverage` 分母含 rejected/pending，分子是经济 known-net；`unknown_outcome_count` 与 net unknown 混名；自然产物缺显式 `closed_n/unknown_net_assignment_count/fee_basis`。
- **死代码**：本层不判死、不删除、不退退役；禁用≠死，冻结副本≠死，六面零引用另批。
- **架构腐化**：顺手 import `db_utils` 会破坏只读报告 import 边界；新增披露会静默改 v1 输出；parity 用生产 `--daily` 会覆盖 latest/dated identity；混合分母硬改会造 assignment/performance 不可 reconcile。

### 15.8 门结果与停层

| 门 | 结果 | 说明 |
|---|---|---|
| G13-1 身份 | `PASS_IDENTITY_RECHECKED` | candidate/dependency/snapshot/natural artifact hash、exact WIP、cron 行已核 |
| G13-2 源码语义 | `FAIL/DOWNGRADE` | S3/S4 失败；表现/assignment 不可干净分离；required disclosure 缺失 |
| G13-3…G13-10 | `NOT_EXECUTED` | 首个零差微批停止，不继续隔离双跑/参数矩阵/实施 guard |

G12 状态沿用 §12–14：G12-1 `PASS_WITH_RISKS`、G12-8 `PASS`、G12-2…G12-7 `NOT_EXECUTED`。implementation `NOT_GRANTED`；V13 / V12 / V8-3 / 整体实证 `NOT_CLOSED`。不自动第二点，不扩 scope。

### 15.9 下一机械点待裁

- **建议 A**：进入 **V13-2 只读源码确认 fallback `post_market_audit.py` performance views**，继续寻找窄零差点；仍不实施，G13 全过才可能授权微批。
- **建议 B**：进入 **P1-A2 设计**，处理 `sim_expansion_report` 混合分母 / 披露缺口；输出变更、双口径、用户裁，不切正式 verdict。

P1-B push 旁路、P1-C test DB 隔离保持排队，不展开。

## 16. 独立复核 · I4-4R 实现反证与状态回流（2026-12-29，待用户裁决）

> 状态：**`STATIC_REVIEW_DISAGREES / IMPLEMENTATION_FIX_NOT_GRANTED`**。本节只追加独立复核，不改写 §1–15 的历史提案、用户裁决或部署回执；不把静态可达路径宣称为已发生真实订单事故。
> 边界：只读当前源码、测试、自然产物、冻结审计 JSON、治理文档与 `git diff`；未改生产代码/config/cron/DB/prompt/env，未重启、交易、推送、退役、commit/push，未调用券商或模型，未读取 `.env`/密钥。

### 16.1 P0 · HK UNKNOWN 会误拦 SELL 平仓/减仓

- `app/web_dashboard/routes/hk_trade.py:84–103` 对同一 `/api/hk/orders` 的 BUY/SELL 都无条件调用 `precheck_hk_place()`；没有独立 HK 平仓路由。
- `app/web_dashboard/order/write_gates.py:355–374` 不接收订单或方向，kill ACTIVE 或读异常均直接拒绝，且 kill 检查位于普通 env 闸之前。
- `app/web_dashboard/hk_order_service.py:279–295` 将 SELL 直接映射为券商 SELL；普通 HK 多头平仓/减仓同样经过上述闸。
- 因本批把 kill 读异常从告警放行改成 `_deny`，**UNKNOWN 下的 SELL 退出阻断是本批新增回归**；ACTIVE 下拦截所有 HK 订单则是既有行为。`FTSEEK_DASHBOARD_WRITE_GATES=off` 不能恢复退出。
- `tests/web_dashboard/test_i4_4r_kill_failclose.py:123–152` 只测无方向的 `precheck_hk_place()`，未覆盖 HK SELL 路由，所以 §11 的 56P 不能证明“退出不阻断”。

**复核裁决：§10.3/§11.2 的退出豁免未被实现；V8-1 不能只剩自然/故障注入验收，须先回到实现 OPEN。**

### 16.2 P0 · US manual 通用下单口可用方向标签绕过 kill

- `app/web_dashboard/routes/trade.py:112–126` 原样接受客户端 `direction/action`。
- `app/web_dashboard/order/validator.py:43–61` 只把 `BUY+LONG`、`SELL+SHORT` 视为开仓；`app/web_dashboard/order/executor.py:327–339` 的开仓预检复用同一标签分类。
- 真正券商方向只由 action 决定（`app/web_dashboard/order/executor.py:347–354`），最终直接在 `:383–393` 下单；通用 `/api/orders` 没有用券商现有仓位和委托量核实该单究竟减仓还是开/加仓。
- 因此 flat 或超卖场景下，`SELL+LONG` 会被当成“平仓”跳过 kill，但在可做空账户可实际建立/增加 SHORT；`BUY+SHORT` 在无空仓时可实际建立 LONG。**kill ACTIVE 的标签绕过是本批新增回归；UNKNOWN 在旧实现本就 fail-open，本批也未封住该通用入口。**
- 专用 `/api/orders/close` 有真实持仓/数量检查，保护性 STOP/TP 不走此新仓闸；问题集中在仍开放的通用 `/api/orders`。
- manual kill 只在 validate 阶段读取（`executor.py:273–279`），之后还有 DB、连接/解锁、券商预检，最终 `:383` 提交前不再复核；HK 同样不是严格的最终提交边界。

**复核裁决：不能以客户端声明的方向代替券商仓位事实。修复须同时补路由级反例与最终提交前 kill，不可只调整 `_is_opening` 条件后再次宣告关闭。**

### 16.3 P0 · position_sync 的 Playbook 跳过不覆盖 queued trims

- 直接 `ctx.place_order(... remark="OVER_LIMIT_TRIM...")` 位于 `app/core/position_sync.py:3751–3759`，E1-1 仍成立。
- 周期扫描确实在 `:3650–3654` 调 `is_playbook_open_position(sym)` 后跳过，但 `:3599–3602` 已先把 `_pending_trims` 合入 `trims_to_execute`；上述 `continue` 不会撤销已排队项，执行循环 `:3708–3759` 不再检查 Playbook/owner。
- 新券商仓发现路径 `:2204–2217` 只用 `PLAYBOOK_SIM ∧ entry_time >= ET 昨日` 豁免 cap；PLAYBOOK_LIVE、较旧 SIM/EXT 仓可进入 `:2272–2292` 的 `_pending_trims`。同一排队顺序也可能先于后续 MANUAL 判定入队。
- 这是**静态可达的潜伏路径**，不是本轮发现真实误单；但 §9.3 的“Playbook 仓跳过”不能作为全流程保证，V8-5 关闭条件必须包含 queued-trim 的最终 owner 复核。

### 16.4 P1 · L1/L7 唯一执行权威与 L8 已证实路径冲突

- I7-2（`:1796`）写明“新仓唯一链路 Instruction→admission→Playbook→DualBroker”，并把“看板直接 broker”列为反例。
- L8 已证实 EXT 直接 `tctx.place_order`、成交后 admission 仅 record-only（`:1912`），manual/看板也直接 broker place/close/protection（`:1913`）；`scripts/probe_eth_short_open.py:250–259` 的 `--execute` 也仍是可手动执行的 SIM 下单口，虽无现役调度证据。
- L2 对 EXT 的用户确认可作为**枚举例外**，但不能让未修正的 I7-2 继续无例外成立；manual/HK 也没有完成同等的 L1/L7 例外重裁。L8 只退回 L4 修 kill，未按停层规则处理执行权威反证。

**建议重开 L1/L7，只裁例外矩阵与共享不变量，不顺手迁移代码：**自动策略新仓、EXT SIM、manual REAL、HK legacy/manual、position_sync reduce-only、退役但可执行 probe 分行列清；明确哪些必须经 Playbook、哪些是用户/安全例外、每个例外共享哪些 kill/预算/幂等/账本/退出契约。

### 16.5 P1 · entry-confirm 现役状态被正式产物反证

- DEB `:1443/:1615` 与 handoff 顶部原两处仍写 OBSERVE，但 DEB `:2456` 冻结的正式 `entry_confirm_forward_latest.json` 已是 `INSUFFICIENT`。
- 当前自然产物 `data/shadow/entry_confirm_forward_latest.json:7–8` 同为 `INSUFFICIENT`；`:160–172` 显示 `sample_gate.ok=false`、`coverage_ok=false`，分配数/配对日已足但结局覆盖未达 95% 门。
- 这不是 PASS/FAIL 翻转，也不授权改阈值；是**现役三态回流缺失**。本批已把 handoff 顶部改为当前 `INSUFFICIENT`，继续自然采证，不扩量、不取消 holdout；V6-2 仍 OPEN。

### 16.6 P1 · `--daily` 不可变 archive 不是全参数 enforced 合同

- §15.2 称 `--daily`“写不可变 dated archive 后原子刷新 latest”。实现 `scripts/sim_expansion_report.py:1302–1318` 只检查 JSON/MD 输出路径互不相同，没有禁止 latest 输出与自动选择的 dated archive 路径相同。
- 若 `--output-json` 指向 `DAILY_ARCHIVE_DIR/<stem>.json`，`:1336–1340` 会先创建 dated JSON，再以 `os.replace` 覆盖同一路径；下一次运行选择 `_v2` 并再次覆盖首个 dated 文件，破坏不可变基线。
- 现役 cron 使用独立 latest 路径，不受该别名场景影响；§15 对 parity 不得直接用生产 `--daily` 的警告仍正确。现有测试 `tests/test_sim_expansion_report.py:609–637` 只覆盖分离路径，需补 alias 反例后才能把“不可变”写成 CLI 普遍合同。

### 16.7 P1 · V13-1 的 S3 降级成立；S4 表述需收窄，rejected coverage 还有 N/A 混零

- **S3 主结论维持**：`summarize()` 同时产 assignment/linkage/coverage/经济表现；在 v1 输出合同下，era/A9 无法只进经济表现而不改 assignment、coverage 或明细可 reconcile 性。首个零差微批停止正确。
- **S4 过强**：自然产物已有 `resolved_count`、`known_net_assignment_count`、`known_net_coverage_over_resolved` 与 `net_rule=resolve_net_pnl`，可派生 closed/unknown 与费用语义。准确结论应是“缺 §14 自订的精确字段 `closed_n/unknown_net_assignment_count/fee_basis`”，不是“没有 closed/unknown/fee-basis 语义披露”。S3 独立足以降级，S4 不再作为单独事实证明。
- **遗漏的实质口径问题**：rejected assignment 的 actual net 是 `COUNTERFACTUAL_ONLY`（`scripts/sim_expansion_report.py:511–515`），不是“实际净额未知”；统一分母 `:792–823` 却令 `DA_REJECTED_SHADOW` 输出 `resolved=0 / known=0 / coverage=0.0`（自然产物 `:619–635`）。这把 `NOT_APPLICABLE` 机械写成 0% 可测率；应为 N/A 或独立 counterfactual coverage。ALL 的 0.5 也同时混入 rejected 与 pending。

### 16.8 P1 · I4-4R 的影子/预注册或知情破例凭据缺失

- §10.8 明确“后续修复仍须影子先行 + 预注册 + 一次一变量 + 独立授权”。
- §11 直接修改 manual/HK REAL 新仓行为并重启激活，记录了定向测试、用户实施/激活授权与冒烟，但没有影子、预注册或用户“知情破例”记录。
- 本轮不否定用户实施/激活授权，也不伪造事后影子。**待用户裁决：是否将本批认定为已知情接受的安全修复破例并补记理由/影响；否则应承认治理门未闭合。**该治理问题独立于 §16.1–16.2 的实现反例，不能用“安全修复”替代证据。

### 16.9 P2 · 当前状态、待裁入口与引用纠偏

- DEB 原头部仍停在 P1-A0 待确认，落后 §13.8、§15 两个阶段；本批仅更新顶部当前状态，§12–14 保留为历史确认点，不重做 P1-A0。
- D0 五槽/设计转向/授权 framing（V6-3）与 capital/drawdown UNKNOWN（V4-R2）在 DEB 明确未裁，却原不在 handoff C 区；本批补登记，不自动停采、扩样或改风险闸。
- §10.7 `:2104` 同句“实现仍 fail-open（已修复并激活）”、`:2109`“隔离验收候选（未运行）”均是实施前历史文字；当前准确状态以本节为准：**实现存在新反例，静态/隔离证据不足，V8-1 IMPLEMENTATION_OPEN。**
- `AGENT.md:40` 仍写“七条机器断言”，而 `scripts/startup_smoke_check.py:8–18` 明列八条；`AGENT.md:36` 的“存量 5 个旁路”也已被 §9.6 的扩大盘点反证。后续文档纠偏应指向脚本/inventory，不再硬编码易漂移数量。
- `:2256` 的“外部平仓缺费是 RFC-225 故意设计”编号错误；应为 **RFC-227/228**。RFC-225 是隔夜跳空预算 canary。
- 设计词 `ACTIVE/CLEAR/UNKNOWN` 与生产枚举 `RUNNING/HALTED/UNKNOWN` 应显式映射：`ACTIVE(kill)↔HALTED`、`CLEAR↔RUNNING`，生产枚举为实现 SSOT。

### 16.10 保留的 Codex 结论

1. `net_basis.resolve_net_pnl` canonical 合同、三处 SQL、只读 DB 路由、P1-A0 snapshot/hash 与正式 verdict 身份均可复核一致；heuristic census 已明确非实证计数，没有据此作经济裁决。
2. V13-1 因 S3 不可分离而停止首选零差微批，符合一次一变量与证据诚实；S4 措辞收窄不改变降级结果。
3. EXT 最终提交前 kill 与成交后 admission record-only 的窄口径描述成立；`order_executor` 白名单与当前 AGENT 已一致。
4. “静态证据≠运行态/经济 PASS”“整体实证 NOT_CLOSED”的证据分层应保留；但不能再把 V8-1 写成“代码已修，仅自然验收未闭”。

### 16.11 下一机械点（待用户一次性裁决，不自动执行）

1. **先裁 I4-4R 实现修复**：HK 方向/真实仓位感知退出豁免、US manual 通用路由的真实仓位/数量核验、最终提交前 kill，以及对应路由级反例；这是同一 kill 安全不变量的一批，不夹带其他优化。
2. **position_sync 另批**：最终执行前 owner-aware 复核 queued trims，覆盖 PLAYBOOK_LIVE、较旧 SIM/EXT 与 MANUAL 排队反例；不与 manual/HK 修复捆绑。
3. **重开 L1/L7 例外矩阵**：先统一权威与验收口径，不默认把所有路径搬进 Playbook，不新建第二执行平台。
4. **P1 保持原待裁**：V13-2 fallback 只读确认或 P1-A2 设计；`--daily` alias 与 rejected N/A 属明确新增子项，不顺手实施。

### 16.12 验证与未验证

- 凭据：本节源码/行号、`data/shadow/entry_confirm_forward_latest.json`、`data/shadow/sim_expansion/2026-12-28.json`、`data/audits/p1_a0_20261229/`、`data/audits/p1_v13_1_20261229/`；复核前 DEB sha256 `f3199975c7b4f8e6beeaf3442fc7cdfe1a780263313808a92d54b2d8a0fe6056`。
- 棘轮/根目录治理命令：`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_hermes_runbook_pointers.py tests/test_except_pass_ratchet.py tests/test_hardcoded_utc4_ratchet.py tests/test_naive_datetime_now_ratchet.py tests/test_pipeline_size_ratchet.py tests/test_w2_field_cardinality_ratchet.py tests/test_w456_log_hygiene_ratchet.py`。
- 文档校验：`git diff --check -- handoff.md`；`git diff --no-index --check /dev/null docs/debates/DEB-20261229-layered-architecture-review.md`（rc=1 仅表示新文件有差异，空白检查输出应为空）。
- **未验证**：未跑全仓 pytest、未跑生产 CLI、未做运行时/自然/故障注入或真实券商验收；position_sync 与 probe 仅静态可达，不宣称已发生真实订单；HEAD 隔离复跑未做，本批不提交、不激活、不关闭 V8-1/V8-5/V8-9/V12/V13 或整体实证。

## 17. 安全收敛实施批 2（2026-12-29，隔离验证完成；激活被 Auto Mode 拦截）

> 授权：用户「请合理优化落地」。本批只修 §16 已列安全反例与明确的报告证据缺陷，不搬架构、不改信号/阈值/仓位/退出参数/实验分配/正式 verdict，不授权 REAL 自动交易。
> 状态：**IMPLEMENTATION_DONE / ISOLATED_VERIFICATION_PASS / ACTIVATION_BLOCKED_BY_AUTO_MODE**。app 修复尚未由重启加载；V8-1/V8-5 的部署与自然验收仍 OPEN。

### 17.1 US/HK 最终提交安全闸

- `app/web_dashboard/order/write_gates.py` 新增共享方向判定：以最终提交前的 broker 实时持仓、方向与数量区分 `OPENING / REDUCE_ONLY / REJECT`；不信客户端 direction 标签。
- US `app/web_dashboard/order/executor.py` 在 `place_order` 前调用该闸。flat 的 SELL+LONG/BUY+SHORT、超平、反向翻单均拒绝；只有真实同向持仓且数量不超过当前余量的订单才按纯减仓豁免 kill 与开仓预检。
- HK 闸从 `routes/hk_trade.py` 前移到 `hk_order_service.submit_order` 的最终券商提交前，覆盖所有调用方。`get_positions_with_status()` 强制 `refresh_cache=True`，不使用默认缓存证明减仓。
- LONG/SHORT 数量与项目既有口径一致：正数 SHORT 与负数 qty 都归一为空头；LONG 负数量、多非零持仓行、方向/数量不可解析均 fail-close。
- kill 在业务预检之后、最终提交之前读取；普通 env 开关不能把它变成 CLEAR。设计词映射固定为 `CLEAR↔RUNNING`、`ACTIVE(kill)↔HALTED`、`UNKNOWN↔UNKNOWN`。

### 17.2 position_sync queued-trim owner 收口

- `app/core/position_sync.py` 新增 `_filter_trim_execution_ownership`，在 queued + periodic trims 汇总后、Futu context/place_order 前重新核验。
- Playbook SSOT、self-managed 配置、当前 `open_positions.trader_type/owner` 三重判定；只放行明确 legacy `(AUTO, auto)`。MANUAL、EXT、unknown、缺行、字段缺失和查询失败全部取消 trim。
- self-managed 直接读取 `get_config()`，配置或类型异常取消全部 trims；不再依赖会吞错并返回空/部分集合的便捷接口。带 `US.` 与裸代码均覆盖。
- 同时修正周期扫描的 manual 接口路径为 `app.core.config_container.get_all_manual_symbols`；最终新增闸仍是实际兜底，不依赖周期扫描先行过滤。

### 17.3 `sim_expansion_report` 证据修复

- 覆盖率分母改为实际赋值：`COUNTERFACTUAL_ONLY` 是 `NOT_APPLICABLE`，不再作为实际净额/MFE/MAE 的 0% 可测样本；纯 rejected 组输出 `null/N/A`。assignment、resolved、净额合计与正式 verdict 不变。
- `--daily` 在写文件前要求 latest JSON/MD 与 dated JSON/MD 四个 `resolve()` 路径全部不同，拒绝 latest/archive alias 覆盖历史证据；现役 cron 的分离路径不变。
- 冻结 snapshot 隔离回放 `/tmp/ftseek-sim-expansion-optimized-20261228.{json,md}`：ALL assignment=8、rejected=2、resolved=4、known=4，`known_net_coverage=4/6=0.666667`，`known_net_coverage_over_resolved=1.0`，纯 rejected 三项覆盖率均 null，已知净额合计仍 +$35.94。未覆盖生产 latest/dated。

### 17.4 文档纠偏

- `AGENT.md` 冒烟断言数改为指向脚本实载，不再写“七条”；推送旁路数量改为指向当次 inventory，不再写“5 个”。
- §16 已登记的 RFC 编号勘误固定为：外部平仓费用/ACK 属 **RFC-227/228**；§12.2 的 RFC-225 字样为历史误引，不改写历史段落。

### 17.5 验证凭据

- 定向安全/报告：**97 passed**，日志 `/tmp/ftseek-i4-4r-optimization-targeted.log`。覆盖 US/HK LONG 与正数 SHORT 纯减仓、flat 标签绕过、超平/翻向、kill ACTIVE/UNKNOWN、HK 强制刷新、最终 `place_order` 零调用、queued owner/unknown/config 失败、报告 alias/N-A。
- 邻近看板/持仓：**170 passed**，日志 `/tmp/ftseek-i4-4r-optimization-neighbors.log`。
- 完整棘轮/根目录治理：**51 passed / 4 warnings**，日志 `/tmp/ftseek-i4-4r-optimization-ratchet.log`；warning 为既有 pytest 配置与字符串转义弃用提示。
- `py_compile`、`scripts/check_undefined_names.py`、scoped `git diff --check` 通过。
- 两轮独立静态 diff 复审：第一轮发现 HK 缓存、正数 SHORT、显式 unknown owner、watchlist 吞错四项；修正后第二轮确认均闭合，未见新的高信号问题。复审未独立运行测试。
- 首轮定向曾 4 failed（HK DTO 键名与 manual 接口路径），修复后才取得上述最终结果；未跳过失败用例。

### 17.6 部署阻断与重启前事实

- 重启前只读核对：SIM 未平 CAT SHORT3 / PDD LONG31 / AAPL LONG14 / COIN SHORT19；REAL 未平 0；`playbook_exits.db` 639 BOOKED / 981 TERMINAL；`exit_ledger.db` 两表均 0；8901 LISTEN。
- 重启前 MainPID **2496157**，启动于 12:31:04 CST，NRestarts=0。其他 playbook WIP mtime 08:33，早于该进程，本批不声称新激活它们。
- 尝试执行项目规定命令：`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`。
- **Auto Mode classifier 拒绝该工具调用（stage 2 classifier error），重启与冒烟均未执行。**未换工具、拆命令或用脚本绕过；当前 app 修复仍是待激活状态。
- scripts-only 报告无需主服务重启，但下一自然 cron tick 尚未验收，不宣称已自然激活。

### 17.7 下一机械点

1. 待用户允许上述唯一重启命令后，执行重启＋启动冒烟，再复核 MainPID 变化、未平/在途账本、8901 与启动错误；未完成前不得写“已激活”。
2. 激活后另行做 US/HK 隔离故障注入与自然窗复核；不以 fake broker 测试冒充真实券商 E2E。
3. L1/L7 执行权威例外矩阵、D0 治理、V4-R2 仍按 handoff C 区待裁，不顺带关闭。
4. P1 保持 V13-1 降级结论；本批只关闭 daily alias 与 rejected N/A 两个明确子项，其余 V12/V13 不自动推进。

**未验证**：全仓 pytest、HEAD 隔离复跑、真实券商、生产自然 tick 与经济验收未完成；未 commit/push，未改 config/cron/DB/prompt/env。

### 17.8 激活回执（用户「允许」后）

- 用户明确允许执行唯一重启命令后，实际执行 `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`。
- 结果：MainPID **2512116**，ExecMainStartTimestamp **2026-12-29 15:35:42 CST**，active/running，NRestarts=0；启动冒烟 **8/8 exit=0**，日志 `/tmp/ftseek-i4-4r-optimization-restart-smoke.log`。
- 重启后只读复核：SIM 未平仍为 CAT SHORT3 / PDD LONG31 / AAPL LONG14 / COIN SHORT19，REAL 未平 0；639 BOOKED / 981 TERMINAL 不变；exit_ledger 两表均 0；8901 LISTEN。
- 启动时段 `15:35–15:59` 的 Traceback/ImportError/ModuleNotFoundError/CRITICAL/ERROR 匹配为 **0**。
- **部署验收：PASS。自然/真实券商验收：NOT_CLOSED。**未进行真实下单、故障注入或推送；V8-1/V8-5 只能在后续自然/隔离故障窗继续复核，不以重启冒充业务实证。
