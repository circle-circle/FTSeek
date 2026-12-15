# DEB-20261212 · 历史规则、复杂工作流、Prompt 与 Skills 减法重设计

> 状态（2026-12-13 §11 更新）：§8/§9 两批已实施并合入 `main`；§10 独立复查确认的 A–F 缺口已按 §11 第三批最小修复——**A/B/D/E/F 闭环，C 仅 reliability 子集（runner 激活门仍 open）**。本批 scripts/tests/docs＋仓外 DA 两文件，不激活/不重启；自然窗待验。
> 原提案状态（历史，已被 §8–§10 更新）：重设计提案，未实施。依据全文静态普查、关键文件阅读、生产日志/产物、crontab/Hermes jobs 与仓外 DA skill 核查。
> 原提案边界（历史）：本批不改代码/config/cron/prompt/DB，不重启；不把“旧”直接等同于“可删”，不新增平行 SSOT/证据平台。
> 现行约束：Playbook 唯一下单与持仓管理管线；`scan_loop` 的 housekeeping、遗留/手动仓退出、独立告警、原始有效影子采集不得误伤。

## 0. 总结论

系统当前的主要问题不是缺少新机制，而是**多套历史机制在现役边界外持续消耗资源并复制规则**。继续建设自动证据工厂、多角色复盘或新治理平台，会进一步提高理解、验证和运维成本。

建议进入“减法优先”周期，目标不是删文件数，而是形成：

1. **一个最小实时交易内核**：取数 → 指令 → 确定性门禁 → 执行 → 持仓/退出 → 幂等事件。
2. **两个离线工作面**：盘前供给、盘后/周度结算研究；重活和 LLM 不进入实时关键路径。
3. **一个业务执行器/逻辑任务**：独立系统层只做备份、活性检查和故障兜底，不长期双跑。
4. **每类信息只有一个权威来源**：AGENT、handoff、ADJUDICATED/DEB、shadow_registry、unified_config 各守其界；Hermes prompt、cron 注释和 YAML 长注释不再复制裁决规则。
5. **LLM 只服务于可执行决策**：每个输出字段有 live 消费方；通用长分析、无人消费队列、低产出多角色复盘取消或转条件触发。

## 1. 普查证据与根因

### 1.1 规模与现役复杂度

- `handoff.md`：6,901 行、约 1.79MB、577 个日期段；顶部边界后约 98.9% 是历史流水，含大量旧 pending 文本。
- `docs/`：676 份 Markdown；599 份无 status。`DOCS-GUIDE.md` 已明确不做大回填，现役/历史主要靠物理混放导致难以区分。
- `unified_config.yaml`：3,829 行，其中 1,278 行注释；12-06 普查有 61 个 orphan + 6 个 definition-only 叶子（只作候选，须逐键核消费）。
- `shadow_registry.py`：6,429 行、133 项：OBSERVING 73、KILLED 54、SUPERSEDED 4、GRADUATED 2；内嵌 verdict/notes 长历史。
- root crontab：150 条未注释任务，其中 143 条属于 FTSeek-US；Hermes 43 个 job（33 enabled、30 no_agent、3 agent，其余 paused/completed）。
- 仓外 DA skill 约 17MB，生产目录含 124 个 `.bak*` 文件、约 11MB；`llm_synth.py` 约 3,769 行，`pipeline.py` 约 3,171 行。
- 实时/复盘核心：`scheduler_triggers.py` 1,649 行、`review_orchestrator.py` 2,563 行、`review_loop.py` 1,142 行、`agent_bridge.py` 1,393 行、`auto_execute_flow.py` 2,543 行、`playbook_service.py` 3,095 行。

这些数字不是删除指标，而是说明继续叠加规则的边际成本。

### 1.2 四个结构性根因

1. **现役与历史混放**：配置、注册表、prompt 和调度同时携带历史裁决全文，后来者无法快速判断哪个规则仍生效。
2. **裁决、采集、执行三个生命周期混用**：KILLED 被误读为可停采；OBSERVING 被误读为必须每天跑；迁移“并行期”长期存在。
3. **通用 LLM 工作流替代了简单确定性流程**：多角色辩论、EOD 队列、长 prompt 和多层 fallback 不一定有下游消费者。
4. **生产源与历史备份混放**：大量 `.bak`、旧 carrier、旧 prompt 副本使“哪个是生产真源”依赖人工记忆。

## 2. 目标架构

### 2.1 最小实时内核

```text
Futu/Router + 本地日K/新鲜度/备用源
              ↓
    规范化 Instruction（含稳定 decision_id）
              ↓
  确定性 preflight / trigger / fee / quote / risk gates
              ↓
  Durable ExecutionAttempt（幂等、未知态锁定、对账）
              ↓
       Position + ExitIntent
              ↓
 Append-only events / metrics / PushHub outbox
```

实时侧只保留必要循环：

- 行情订阅/健康；
- Playbook 入场；
- Playbook/遗留与手动仓退出；
- 成交/在途订单对账；
- housekeeping（保留 scan_loop 寄宿任务）；
- 独立 watchdog。

**明确不进入实时关键路径**：多角色复盘、通用 LLM 分析、全历史 JSON 聚合、周报、研究 replay、长 prompt 生成、非必要影子结算。

### 2.2 两个离线工作面

**盘前供给**

- 确定性候选预筛；
- 只给有新增输入的候选做 LLM 分析；
- 输出最小可执行 Instruction；
- 独立 challenger 只在高影响或分歧场景触发；
- 生成桥接文件后，实时内核不再理解 prompt/研究细节。

**盘后/周度结算研究**

- 确定性日报、结算、费用/IC/净额统计；
- 每日到期项只走修复后的 `auto_adjudicate`，不再新增第二套结算器；
- 周报/例外复盘按状态变化触发；
- 重型任务有独立内存预算和排队，轻量活性检查不与业务重复执行。

### 2.3 独立安全与可观测性

- kill switch、资本/日亏、报价新鲜度、订单未知态、幂等与持仓对账保持硬约束；
- PushHub 统一通知，默认无料不推；
- Hermes executions/receipt + 产物 freshness + system watchdog；
- system cron 负责备份、freeze sentinel、独立活性/故障兜底；
- Hermes 停掉时，独立层必须在 15 分钟内告警，但健康时不重复业务扫描。

## 3. 分域处置方案

### 3.1 立即可候选退役的确定空转（实施前六面核查）

| 项 | 当前证据 | 处置 |
|---|---|---|
| W7 分母探针 `8a989cf4501d` | 已裁决后仍每工作日执行；脚本自述不进不变量判据，现役监测已有 `_check_chg_denominator` | 停调度，保留脚本/历史产物；原不变量监测每日对拍 |
| 旧硬止损 `0104bac6e9fd` / `582b61f0e1a4` | `deb0815_stoploss_state.json` 已 `tripped=true`，脚本每 30 分钟永久早退；11-20 已退出该自动值守层 | 停两个调度，state/jsonl 保留，不清 tripped；其他组合/日亏/退出守卫不动 |
| EOD 异步请求队列 | requests 每日新增至 12-12，responses 最新停在 6-13；`search_lessons` 返回值直接丢弃 | 停生产写入和死读，保留 agent_bridge 其他活路径；先做 Hermes/动态消费面核查 |
| 生产目录历史备份 | DA skill 124 个 `.bak*`、约 11MB | 原样移到仓外归档，保留 hash；活跃源先建立 git 版本化镜像和 cmp 防漂移 |

这些不是“清理历史证据”，只是停止没有现役消费者的执行。

### 3.2 调度去重与结算闭环

- `error_alert.py` 当前 system+Hermes 合计 136 次/交易日。目标正常态 68 次：保留一个业务执行器，system 侧改为检查 Hermes receipt/freshness，失鲜才独立告警/兜底；必须做 Hermes outage 故障注入。
- insider 与周六 scorecards 可先单执行，产物/推送逐时点对拍；error_alert 最后做，不能全删 system 最后告警人。
- `cf_pullback_limit_replay` 两次运行合并为一次输入扫描同时产 v1/v2，或按输入变化触发；原始影子与遥测消费者不动。
- 先修 `auto_adjudicate` 已知 P0：旧 verdict 覆盖失败、main 恒 rc0、到期面不全、无 spec 项被误跑、串行超时、无自身 receipt。修好后才作为唯一日结入口；NO_SPEC/COLLECTOR_ONLY 如实输出，禁止自动翻注册表状态。

### 3.3 治理文档与配置

**handoff**

- 顶部现役队列逐字保留；
- 2026-11-30 及以前日期流水按月原样归档，当前文件只留现役队列、最近一个月流水和归档指针；
- 新条目只写状态、下一机械点、DEB/凭据链接，长论证留原 DEB；
- 归档前后历史文本 hash/行数一致，不改写历史。

**docs**

- 不做 676 份大回填、不新建总注册表；
- 继续“同功能最多一份 active”；文档被实质修改时顺手加 deprecated 指向；
- 新文档默认更短，只有跨会话决策才建，纯 bugfix 用 commit。

**unified_config**

- 配置值与历史裁决注释分离；长注释回指原 DEB，不在 YAML 复制裁决全文；
- 真死键逐项删除并同步 validator/config_audit/default/测试；
- `scheduler.min_signal_strength` 与 `strategies.defaults.min_strength` 属生产遮蔽但 sandbox 仍读的兼容键，先标 legacy/sandbox，不能直接陪葬删除；
- `risk.circuit_breaker.strategy.hourly_loss_threshold` 已明示死键，可做首个零行为变化候选；
- 紧急开关裸 regex、隐性 config 消费面、 REQUIRED_KEYS/CRITICAL_KEYS 不在“优化”中误删。

**shadow_registry**

保持同一 REGISTRY，不另建影子真源，拆三个读取视图：

1. 裁决视图：status + ADJUDICATED/recheck；
2. 采集视图：collection_retired + 活跃消费者；
3. 调度视图：eval_on_demand + 真实挂载/receipt。

新增“终态仍挂载”清单，每项必须有消费者或留证理由。KILLED 只关闭转正路径，不自动停采；长期 verdict/notes 只写摘要+DEB 锚点，历史原文不批量改写。

**Hermes prompts**

当前盘后 prompt 仍写“当前阶段（2026-11）”和“11 月判分块尚未建设”，已成为过期治理副本。三个 enabled agent job 的 prompt 合计约 22,066 字符。

目标：Hermes 只保留 carrier、交付/静默约定和权威指针；执行步骤放仓内版本化 carrier/runbook。禁止在 prompt 内复制 OKR、KILLED 项或历史规则。增加过期 OKR/终态现役化契约检查。

### 3.4 复盘与自动改参

当前复盘链同时存在日报、orchestrator、review_loop、EOD queue、lessons 等多个体系；多角色字段自注实际为同一模型分饰三角（`review_orchestrator.py:641-644`），近期日志还出现 `quality=low`、0/0 claim、0 LLM Issue、0 ReviewLoop 问题。

建议：

- 日报保留确定性交易/费用/风险统计；
- 多角色日辩与周辩改为**异常/状态变化时一个独立 challenger**，健康日常不调用；
- `review_loop` 默认只读，输出建议和证据，不自动改参；
- `ActionExecutor` 的 config_tweak 路径不再由 LLM/复盘自动触发；任何参数变更仍走预注册 DEB/RFC + 用户裁决；
- 重复盘迁出交易进程前，先解决 MemoryManager、agent_bridge 快照刷新与 lessons 跨进程契约，不能直接搬迁造成陈旧覆盖。

### 3.5 Skills 与生产源治理

- 活跃 DA skill 建立仓内版本化镜像与部署 cmp/漂移检查，延续 `ops/hermes/da_main_carrier.py` 的已验证模式；
- 线上只保留活跃源，`.bak*` 原样归档，不在生产目录承担“版本管理”；
- prompt 指纹必须与部署文件 hash/版本一致，避免“备份是最新版、活体不是”的不可归因；
- 不为每个小修新增长期 backup，git commit 是默认回滚，手工热修才保留限时备份。

### 3.6 DA 主链：先修 Gate 顺序，再做 prompt/辩论减法

**P0 正确性前置：Gate 当前在 canonical view 生成前执行。**

- `signal_gate.evaluate_signal()` 从 `analysis["_ftseek"]["voting_result"]` 读取 conditions、entry/SL/TP（`signal_gate.py:98-103`），RR 分支在 `:229-248`。
- 但 fresh 主链在 `pipeline.py:1794-1811` 先执行 Gate，直到 `:1918-1926` 才构造 `_ftseek`。
- 独立复核 2026-12-01～12-11 的 197 个 actionable checkpoint：**197/197 都出现“无conditions”并 `quality_score -= 5`，`strategy_hint.risk_reward` 为 0/197**。
- 现有测试通过手工预置 `_ftseek` 避开了真实顺序，不能作为生产无病证明。

修复方向不是再补 fallback，而是只构造一次 canonical voting/instruction view，在 Gate 前完成，Gate、bridge、DB 共用。必须先用历史 checkpoint 反事实重放，披露 Gate 分数/决策/下游指令变化，再决定是否改变 live 行为。

**目标 DA 链：**

```text
确定性候选筛选
→ 每标的采集一次
→ canonical FeaturePack + 不可变 raw/prompt checkpoint
→ 单次分析师 LLM
→ 确定性 normalize/validate（score band、价格、conditions、来源、RR）
→ 唯一 voting/instruction view
→ Signal Gate
→ PlaybookDB + bridge 共用
→ 离线 IC/replay/evidence 派生
```

**辩论与 prompt 的实测减法空间：**

- 同一批 321 候选：主分析 **14,494,935 tok**，挑战者 **7,550,054 tok**，合计 **22,044,989 tok**；方向对为 BUY 63、SELL_SHORT 98、双方 SKIP 124、actionable 挑战者弃权 36，**BUY↔SELL_SHORT 改向为 0**。
- 124 个分析师已 SKIP 的候选仍消耗 **2,542,638 challenger tok**，样本内无一救回。不能据此说辩论完全无信息（AGREE 置信提升/风险文本存在），但全量双读缺乏增量价值证明，应转为 actionable 且满足预注册条件的受控影子。
- 挑战者数据视图仍保留主输入约 65.9% 字符，并追加分析师输出；生产 prompt 中社区正文约 23.7%、全量技术面约 12.7%。原文留 raw checkpoint，模型输入改为去重聚合、代表证据和已算指标，不重复发送全文。输入改变必须 shadow，不可直接截断上线。
- `_ftseek` 同时落 voting_result/signal_score/exit_meta/ic_snapshot 四套视图，后三套未见生产消费者，`signal_score` 还内嵌 `llm_raw`；改为 checkpoint 保存原始 LLM 结果 + 单一 instruction view，其余按需离线派生。证据卡也可从 raw 离线重建，不必每次进 live bridge/DB 载荷。
- 当前源码理论上限远高于“2 次 LLM”：主调用重试、挑战者四档和契约 repair 叠加。T4 同模型自辩不是可用性必需，可优先退役；T1-T3 独立容错、传输重试、checkpoint resume/single-flight 保留。结构修补优先确定性校验/局部规则修复，不再默认追加第三次模型调用。

**Skills 配置与历史文件：**

- 当前源码有 45 个去重 `DA_*` 键，`.env.us` 显式设置仅 6 个；不是全删，而是 typed config + 当前生效值表，timeout/cache/resume/concurrency 保留，历史回滚分支用 golden replay 后分批移除。
- `SKILL.md` 的“1 次调用”与双模型、3000 与当前 131072 max_tokens 自相矛盾；正文瘦身须保留 frontmatter/CHANGELOG 版本棘轮。
- `prompt_distill_v2` 已 KILLED 且收益差，不应作为活跃 prompt 路径继续维护。
- 有效 raw/analysis/prompt/model/policy hash 是回放证据，不能清；滚动 `.raw.json.bak` 才按保留策略处理。
- 4 个测试直接加载的技能备份（shortk/earnings/srcstatus/challenger）先改成合成 OFF fixture/golden contract，再归档，不能按“非生产”直接删除。

**验收：**先证明 Gate 顺序修复后的决策差异，再分别评估输入压缩、挑战者条件化和视图去重；三项不得捆绑成一次变更。每次比较 schema 合格率、证据正确性、SKIP/方向、Gate 分布、下游执行分布与总 token，不能用“方向不变”单独证明质量未损失。

## 4. 目标调度形态

| 层 | 保留职责 | 不再承担 |
|---|---|---|
| 实时 service | 行情、入出场、持仓/订单对账、housekeeping、watchdog | LLM 复盘、全历史结算、周报、研究 replay |
| Hermes no_agent | 盘前 DA carrier、盘后/周度确定性 carrier、异常 challenger | 复制治理规则的 prompt、长期双执行 |
| system cron | 备份、freeze sentinel、独立 receipt/故障兜底 | 健康时重复业务扫描、无限“并行期” |
| 人工裁决 | 新策略、改参、毕业/转正、退役 | 由 LLM 或自动流程替代最终决策 |

## 5. 迁移顺序

### Phase 0 · 冻结新增复杂度并建立基线

- 暂停新增 gate、shadow、debate、prompt 字段和长期 carrier；只许安全修复、测量和减法。
- **先做 DA Gate 调用顺序反事实重放**（§3.6 P0）：确认影响面并单独裁决，不能混在 prompt 减法中上线。
- 输出每个任务的 consumer、owner、receipt、成本、最近产物和回滚方式，不先删。

### Phase 1 · 摘确定空转（低风险先行）

1. W7、tripped 硬止损；
2. EOD 死队列/死读；
3. 过期 Hermes OKR 文案改指针；
4. 生产 `.bak` 原样归档并建立活跃源镜像。

验收：原有效产物与监测不缺， REAL/交易行为零变化。

### Phase 2 · 现役/历史分离

1. handoff 按月归档；
2. registry 三视图与终态挂载清单；
3. config 真死键先行，兼容键单独处理；
4. docs 只做增量生命周期，不做大回填。

验收：现役队列逐字不变、历史 hash 一致、有效配置值逐键不变。

### Phase 3 · 单执行器与唯一日结

1. insider/scorecards 单执行；
2. error_alert 条件式独立兜底并故障注入；
3. 修 auto_adjudicate P0 后挂日环；
4. replay 合并/按输入变化执行。

验收：产物和推送不多不少，error_alert 正常 136→68，故障时独立告警仍存在。

### Phase 4 · Prompt/复盘影子改造

- 先离线 A/B，再逐项替换；一次只改一个 prompt/调用链；
- 多角色复盘与 DA challenger 分开结算，不捆绑；
- 只有出现明确消费者收益才保留新形态，否则退回更简单路径。

### Phase 5 · 实时内核逐步解耦

- 按 preflight/context/sizing/submit/confirm/book/reconcile 提取纯阶段；
- 每步冻结输入做返回、skip、DB 副作用对拍；
- 老主线/ORB 只在六面零引用证明后退役，不因“旧”强删共享退出设施。

## 6. 总验收与不做清单

### 总验收

- 产物、推送、原始影子、有效消费者不多不少；
- Playbook 入出场、退出、手动仓与 REAL 授权不被误改；
- 任何 prompt/调用链变化都有同输入 A/B、成本、质量和下游分布对照；
- 任一阶段可独立回滚，启动冒烟 8/8 与相关棘轮通过；
- 不用任务数/文件行数下降冒充交易或治理收益。

### 不做

1. 不整体关闭 scan_loop、原始影子或遗留/手动仓退出；
2. 不把 KILLED 等同于可停采，不自动翻注册表状态；
3. 不新建第二套 SSOT、证据工厂、判分器或调度账本；
4. 不让 LLM 自动改参或替代用户最终裁决；
5. 不做大爆炸重写、676 份文档回填或全量旧代码清洗；
6. 不把备份删除当优化，不把“部署”当“自然窗与行为等价已验证”。

## 7. Codex 独立复查与更新建议（2026-12-12 晚，只读证伪式）

> 本轮按宪章独立重跑关键读数，不引用作者自述；§0–6 原文保留。
> 总结论：**减法方向成立，但两处必须降级/更正**：①原 §3.6 的 DA Gate 顺序问题是**测量完整性缺陷**，不是已证交易 P0；②原 §3.4 的“复盘自动改参风险”已被 ConfigWriter 人工门 fail-closed 遏制，剩余是建议语义/假成功/死分支。退役项从“立即”改为“六面证据＋用户裁后条件退役”。
> 边界：本轮不改代码/config/cron/prompt/DB，不重启，不新增 gate/shadow/SSOT；所有实施仍另批、一次一变量。

### 7.1 独立重跑基线

| 项 | 本轮独立读数 |
|---|---|
| DA checkpoint（2026-12-01～12-11，排除 `.raw.json`） | **321 份 / 9 ET 日**；SKIP 124 / SELL_SHORT 113 / BUY 84；actionable 197 |
| Token | primary **14,494,935**；challenger **7,550,054**；合计 **22,044,989**；`_usage`/`challenger_usage` 字段 321/321 存在 |
| 方向对 | BUY/BUY 63；SHORT/SHORT 98；双方 SKIP 124；actionable 挑战者弃权 36；BUY↔SHORT 改向 **0** |
| SKIP 挑战者成本 | **2,542,638 tok**；样本内无一 SKIP 被救回 actionable |
| Gate 落盘分布 | 全量 BLOCK 135 / WARN 107 / PASS 79；actionable BLOCK 11 / WARN 107 / PASS 79 |
| EOD 队列 | requests **170**（最新 `eod_us_20261212_053435.json`）；responses **68**（最新 `eod_us_20260613_075022.json`，mtime 2026-06-13 21:19）；queue DB `generate_eod_review` **pending 170 / completed 87**（状态串是 `completed`，不是 `done`） |
| review_effects | 102 actions / 59 success / 91 rollbacks；notification-only success **27 条历史行**（均为“提高计划外交易门槛”，最新 2026-07-17）；最近 15 条 success=0（14 条白名单拒绝＋1 条无修复方案） |
| issue_registry | 12 项：active 7 / new 5 / **resolved 0**；当前未见假 resolved 状态，但代码路径可产生 |
| ConfigWriter 人工门 | `config_writer_auto_apply` 在 `config/unified_config.yaml` **缺键**（默认 false）；2026-08-28 门后 L1 审计 **0/29** |
| 旧硬止损 state | `tripped=true`，net **−4908.07**，n 838，stop_line **−4840.06**，baseline **−3340.06** |
| Hermes | 43 jobs / 33 enabled / 3 enabled agent（`no_agent=false`）；prompt 10,822＋4,606＋6,638=**22,066** 字符；盘后仍含“11 月判分”过期块；周日 prompt 含旧 OKR 但也含 **2026-11-30 更正** |

### 7.2 攻击点 A：Gate 顺序是测量完整性，不是已证交易 P0

**原结论成立的部分**：引用的 `pipeline.py:1794-1811/1918-1926` 是仓外 DA skill pipeline（`/root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py`），不是 app pipeline。fresh 路径与 `run_analyze_only` 都先调 `signal_gate.evaluate_signal(analysis)`，后构造 `analysis["_ftseek"]`。`signal_gate.py:98-103` 从 `_ftseek.voting_result` 读 conditions/entry/SL/TP；缺视图会触发“无conditions”扣 5 分，并使 `strategy_hint.risk_reward` 缺键。

**必须更正的部分**：Gate 输出的 `quality_score`/`strategy_hint`/conditions 扣分不进入最终 decision/tier/仓位；下游指令的 conditions/RR 仍由 canonical `vr`/DB 自行供给：

- tier 路径用 `score`＋`_decision_conf`＋bearish-buy 硬拦截（`signal_gate.py:375-465`）；`ADJUDICATED-CRITERIA D3` 已裁 `quality_score` 只作测量、零门禁。
- bridge 只消费 `decision` 做 BLOCK 过滤（`pipeline.py:2230-2240`）；WARN 用 adapter confidence 降权（:2241-2248），不是 gate quality。
- DB 自行从 `vr` 重算 RR（:2421-2438）；bridge/DB 的 `position_size_hint` 来自 scanner 候选，不是 gate `strategy_hint`。
- `strategy_hint` 的可见消费是报告格式化与 `da_gate_decisions.jsonl` 遥测；本轮静态消费面未见 live 下单/仓位/退出消费。

**隔离反事实重放**（日志 `/tmp/deb20261212_simplification_gate_replay.log`）：

- 不常规 import `signal_gate`（避免 `strategy_memory`/config 建 DB/目录）；AST 只抽取 `evaluate_signal`，stub `get_strategy_hint→{}`、`_load_claim_ic_for_gate→None`、`_load_regime_for_gate→checkpoint._regime`；进程内默认 `DA_GATE_DISAGREE_NO_LIFT=1`、`DA_GATE_P0_SHADOW=1`。
- 每份 checkpoint 深拷贝双臂：before 删除 `_ftseek`；after 注入落盘 canonical `_ftseek.voting_result`。adapter 纯内存 exec，重算 canonical 与落盘 **321/321 全等**。
- 这是**配对 view-only 反事实**，不是完整历史复现：外部 memory/claim-IC/regime 被中性化；落盘 gate 与 before 重放的 decision/tier/conf/pos **321/321 一致**，quality 仅 50/321 一致（外部漂移所致）。

| 字段 | before→after 变化 |
|---|---|
| decision / tier / decision_conf / position_size_hint | 全量 321 与 actionable 197 均 **0 变化** |
| actionable `strategy_hint.risk_reward` 键存在 | **0/197 → 197/197** |
| actionable “无conditions” reason | **197 → 0** |
| actionable quality_score | 197/197 变化：+5（144）/ +15（53） |
| 未取整 RR 分箱 | ≥2：53；1≤RR<2：144；<1：0（显示 round 后 ≥2 为 54，其中 US.NTES 原始 RR=1.9999999999999876） |
| 全量 quality_score | 265/321 变化（含 SKIP 因补视图后出现 RR 调整）；决策字段仍 0 变化 |

**更新建议**：把 §3.6 的“P0 正确性前置”降级为**测量/报告/遥测完整性修复**。仍应把 canonical voting/instruction view 提前到 Gate 前、只构造一次并供 Gate/bridge/DB 共用，以消除假扣分与 RR 缺键；但按本轮重放，预期 live 决策/仓位零变化。若后续消费方追踪或重放证明 live decision/sizing/exit 受影响，再升级并按行为变更影子先行。不得与 prompt 压缩、挑战者条件化捆绑上线。

**指标勘误**：原文“RR 为 0/197”易误读为数值 0；独立重算为 **197/197 `strategy_hint.risk_reward` 键缺失**，且 197/197 canonical conditions 非空。

### 7.3 攻击点 B：review 自动改参已 fail-closed，剩余是语义/假成功

`app/core/config_writer.py:395-409,453-465` 已有人工确认门：非 L0 写盘必须 `deployment.feature_flags.config_writer_auto_apply=true`，缺键/异常均拒绝；`tests/core/test_config_writer_human_gate.py` 覆盖拒写/fail-closed。本轮 YAML 缺键、8-28 后 L1 审计 0，**不能宣称当前存在活体自动写盘风险**。

剩余真实问题：

1. `auto_fix=True`/“自动修复”文案误导；`low_win_rate`、`market_regime_unknown` 无 executor 分支，实际返回“无自动修复方案”。
2. `_execute_llm_issue` 通知-only 返回 `success=True`；`_increase_bypass_threshold` 同样通知-only success（历史 27 行）；`_add_to_restricted_list` 可在未实际写限制列表时 success。
3. `run_review_loop:1036-1043` 对任何 success 标 registry resolved，包括通知-only；当前 registry resolved=0，未见既成假 resolved，但路径可产生。
4. 直连 `notifier.send_text` 绕过 PushHub（legacy）。

**更新建议**：review 链改为显式 advisory-only；清理死 auto-fix 分支、假 success/假 resolve 语义；通知走 PushHub、默认静默；**保留既有 ConfigWriter 人工门**，不另造新门。多角色日辩/周辩转异常/状态变化触发仍须单独影子与用户裁。

### 7.4 攻击点 C：EOD 死队列成立，六面零活跃下游消费者

`scheduler_triggers.py:346-469` 收集数据后，`bridge.search_lessons(...)` 返回值在 :431 被丢弃，:436 写 `generate_eod_review`，:454 异步 `_check_eod_response`  poll 600s。`agent_bridge.py:579-676` 入队，:1313-1365 查响应，:77-225 队列类；`poll_pending` 只有定义、无调用方。

| Surface | 命令 ID | Hits | 分类 |
|---|---|---|---|
| Repo | C1 | 5 文件 | `app/core/scheduler_triggers.py`、`app/llm/agent_bridge.py` 为 producer/definition；DEB-20261211、DEB-20260903 与本 DEB 为记录；无活跃下游消费者 |
| Crontab | C2 | 0 | live crontab＋/etc/crontab＋/etc/cron.d＋仓内 baseline 均无命中 |
| Systemd | C3 | 0 | `systemctl cat ftseek-us`＋/etc/systemd/system 递归无命中 |
| Hermes prompt | C4 | 0 | jobs.json 全字符串字段无命中 |
| Git hooks | C5 | 0 | active hooks（排除 *.sample）无命中 |
| Scheduler/dynamic | C6 | producer 调用 :436/:454；其余为定义 | `poll_pending` 无调用方；`getattr` 命中均与本队列无关；无 producer/dead-read 之外的动态消费者 |

**Exact commands**（日志 `/tmp/deb20261212_simplification_six_surface.log`；C2/C3/C4/C5 rc=1 表示零命中）：

```bash
# C1
rg -l --hidden -g '!.git/**' -g '!*.db' -g '!*.sqlite*' 'generate_eod_review|eod_us_|_check_eod_response|poll_pending' .
# C2
{ crontab -l; cat /etc/crontab; cat /etc/cron.d/*; cat docs/references/crontab-loop-baseline.txt; } | grep -nE 'generate_eod_review|eod_us_|hermes_queue|ftseek/requests|ftseek/responses'
# C3
{ systemctl cat ftseek-us; grep -RInE 'generate_eod_review|eod_us_|hermes_queue|ftseek/requests|ftseek/responses' /etc/systemd/system; } | grep -nE 'generate_eod_review|eod_us_|hermes_queue|ftseek/requests|ftseek/responses'
# C4
grep -nE 'generate_eod_review|eod_us_|_check_eod_response|poll_pending|hermes_queue|ftseek/requests|ftseek/responses' /root/.hermes/cron/jobs.json
# C5
find .git/hooks -type f ! -name '*.sample' -exec grep -nE 'generate_eod_review|eod_us_|hermes_queue|ftseek/requests|ftseek/responses' {} +
# C6
rg -n 'poll_pending|_check_eod_response|generate_eod_review' app scripts ops
rg -n '_load_script_module|importlib|import_module|getattr' app/core/scheduler_triggers.py app/llm/agent_bridge.py
```

**更新建议**：停 `generate_eod_review` 生产写入与 `_check_eod_response` 死读，保留 `agent_bridge` 其他活路径、queue DB 与历史 requests/responses。实施前把本六行证据随变更落档并获用户裁；不得因“死队列”删除整个 agent_bridge。

### 7.5 攻击点 D：W7 / tripped 硬止损是条件退役，不是立即删除

| Surface（命令见下） | W7 `w7_denominator_probe` / `8a989cf4501d` | 旧硬止损 `deb0815_stoploss_monitor` / 两 job |
|---|---|---|
| Repo（R1） | 7 文件：真身＋壳体＋test＋4 docs（含本 DEB）；git tracked 且工作树净 | 12 文件：monitor＋contract test＋config 注释＋handoff＋8 docs（含本 DEB）；state 文件 |
| Crontab（R2） | 0 | 0 |
| Systemd（R3） | 0 | 0 |
| Hermes（R4） | 3 字段命中 / 1 enabled job：`8a989cf4501d`，`33 21 * * 1-5` | 4 字段命中 / 2 enabled jobs：`0104bac6e9fd`/`582b61f0e1a4`，`*/30` 两段 |
| Git hooks（R5） | 0 | 0 |
| Scheduler/dynamic（R6） | 壳体 `subprocess.run` 按路径加载真身；test importlib；无 app 消费者；线上 shim cmp 一致 | monitor 读 state；test importlib；无 app 消费者；线上 shim cmp 一致 |

R1 合计 17 文件（W7 7＋stop 12，重叠 2）。Hermes enabled job 本身是活跃调度消费者，因此这里不是“零消费者可直删”，而是**用户裁后停 job**；test/脚本引用阻塞删文件，不阻塞停 job。**Exact commands**（同日志；R2/R3/R5 rc=1 表示零命中）：

```bash
R='w7_denominator_probe|8a989cf4501d|deb0815_stoploss_monitor|0104bac6e9fd|582b61f0e1a4|deb0815_stoploss_state'
# R1
rg -l --hidden -g '!.git/**' -g '!*.db' -g '!*.sqlite*' "$R" .
# R2
{ crontab -l; cat /etc/crontab; cat /etc/cron.d/*; cat docs/references/crontab-loop-baseline.txt; } | grep -nE "$R"
# R3
{ systemctl cat ftseek-us; grep -RInE "$R" /etc/systemd/system; } | grep -nE "$R"
# R4
grep -nE "$R" /root/.hermes/cron/jobs.json
# R5
find .git/hooks -type f ! -name '*.sample' -exec grep -nE "$R" {} +
# R6
rg -n "$R" app scripts ops tests
rg -n '_load_script_module|importlib|import_module|getattr|subprocess.run' ops/hermes/w7_denominator_probe.py ops/hermes/deb0815_stoploss_monitor.py scripts/w7_denominator_probe.py
cmp -s /root/.hermes/scripts/w7_denominator_probe.py ops/hermes/w7_denominator_probe.py
cmp -s /root/.hermes/scripts/deb0815_stoploss_monitor.py ops/hermes/deb0815_stoploss_monitor.py
```

- **W7**：原 DEB-20260922 §10.5 暂缓理由是“探针真身/测试 WIP 未提交”；本轮真身/壳体/测试均已 tracked 且干净，该特定阻塞已消失。每日不变量 `_check_chg_denominator` 仍提供可见性。建议用户裁后**停 job**，保留脚本/测试/诊断档；若裁保留，须先补 `judge_version` 并处理 v1/v2 混存，不得按旧 `stale_pair_hit` 聚合。
- **旧硬止损**：`tripped=true` 后脚本早退，便宜但不是零成本；11-20 用户知情恢复 `auto_execute` 后该累计止损层已退出自动值守。建议用户裁后**停两个 job**，state/jsonl 保留，**不清 tripped**；其他组合/日亏/退出守卫不动。
- 两项都是“停调度”，不是删文件。测试会阻塞删脚本，但不阻塞停 job；仍须六面证据＋用户裁。

### 7.6 攻击点 E：auto_adjudicate P0 成立，但已有归属

`scripts/auto_adjudicate.py` 旧 verdict 优先于本次 exec failure、`main` 恒 rc0、默认 600s 串行、未挂 cron 的问题仍成立；既有 `DEB-20261210-evidence-factory-settlement-discipline.md` §13/§16 已详细列 P0 与修订门（含 dry 读数 pending=14 / COLLECTOR_ONLY=13 / VERDICT_ARTIFACT=1）。本 DEB 应**引用该归属**，不重复造第二套结算器，也不把本轮复查当作实施授权。修好执行证据优先级/新鲜度/退出码/receipt 后，才可作为唯一日结入口。

### 7.7 调度去重与 prompt 指针的边界

- `error_alert.py` system＋Hermes 双执行窗 confirmed：system 四窗 `4,19,34,49`，Hermes 四窗 `*/15`。目标是一个业务执行器＋独立 receipt/freshness 兜底；必须做 Hermes outage 故障注入，不能删掉最后独立告警人。
- insider / 周六 scorecards 可先单执行，但须产物/推送逐时点对拍。
- Hermes prompt 只留 carrier、交付/静默约定与权威指针。盘后“11 月判分未建”过期；周日 prompt 有旧 OKR 但也有 2026-11-30 更正，应精确改指针，不得整段盲删。

### 7.8 更新后的优先级与下一批

| 优先级 | 批次 | 前置门 | 回滚 | 本轮边界 |
|---|---|---|---|---|
| 1 | **测量完整性**：DA canonical view 提前到 Gate 前，Gate/bridge/DB 共用 | 321 配对重放 decision/tier/conf/pos 零差；新增 fresh-path 顺序回归；消费方追踪确认无 live 影响 | revert view 顺序 | 不是交易 P0；不捆绑 prompt/挑战者减法 |
| 2 | **执行可靠性**：auto_adjudicate P0 | 走 DEB-20261210 既有修订门；旧 verdict＋rc≠0/timeout 反例；receipt/退出码 | revert 脚本 | 不新建证据平台 |
| 3 | **死/ stale 执行**：EOD producer/dead-read；review advisory 语义；W7/tripped stop 停 job | 六面证据＋用户裁；保留历史/其他守卫；review 假 success/resolve 反例 | 恢复 job/producer；revert review 语义 | 不清 tripped、不删 agent_bridge 活路径 |
| 4 | **调度去重/prompt 指针** | 产物/推送对拍＋Hermes outage 注入；过期 OKR 契约检查 | 恢复双执行窗/旧 prompt | 健康时不重复业务扫描，故障时独立告警仍在 |
| 5 | **治理分离** | handoff 归档 hash/行数一致；registry 三视图；config 死键六面＋validator/audit/defaults；skills 备份归档＋活体镜像 cmp | 恢复归档/键/备份 | 不做大回填、不新建 SSOT |
| 6 | **DA prompt/challenger/view 减法** | 测量修复完成后，输入压缩、挑战者条件化、视图去重各自预注册影子；schema 合格率/证据正确性/SKIP/方向/Gate 分布/下游执行/总 token 同看 | env/commit 回滚 | 一次一变量；方向不变≠质量未损 |

### 7.9 本轮验证、未验证与不做

**验证**：AST 隔离 Gate 双臂重放（日志 `/tmp/deb20261212_simplification_gate_replay.log`）；checkpoint/EOD/review/config/stop/Hermes 独立汇总（日志 `/tmp/deb20261212_simplification_evidence.log`）；EOD/W7/stop 六面 exact commands 与 rc（日志 `/tmp/deb20261212_simplification_six_surface.log`）；actionable raw RR 分箱独立重算 ≥2=53 / 1≤RR<2=144 / <1=0；服务未重启（MainPID 704270，21:55:42 CST 起）。纯 `.md` 复查，未跑 pytest。

**未验证**：完整历史外部 memory/claim-IC/regime 重放；静态消费面之外的 live 影响；RTH 自然窗；Hermes outage 注入；任何未来变更后的自然 tick；每个 config 死键/skill 备份的完整六面（本轮只覆盖上述退役候选）。

**不做**：不整体关闭 scan_loop、原始影子、遗留/手动仓退出；不把 KILLED 等同于可停采；不自动翻注册表；不让 LLM 自动改参；不新建第二套 SSOT/证据工厂/判分器/调度账本；不把本轮建议当作实施授权。

## 8. 首批落地实施记录（2026-12-12，用户「复查确认…直接落地，有些没必要影子的可以直接改造优化」）

### 8.1 DA canonical view 与 EOD/review（已部署）

- `pipeline.py` 将 `_ftseek` 四视图构造提前到 Signal Gate 前，且只构造一次；Gate/bridge/DB 共用 canonical view。新增 fresh-path 顺序与 RR/conditions 契约，未捆绑 prompt 压缩/挑战者条件化。
- `scheduler_triggers._trigger_eod_agent_review` 退役：不再收集全量数据、写 `generate_eod_review` 或启动 600s 死响应线程；`search_lessons` 死读移除。agent_bridge 其他活路径、queue DB、历史 requests/responses 保留。
- `review_loop` 通知建议改 advisory-only：通知不再 `success=True`、不写假 action log、不触发 `mark_resolved`；真实 ConfigWriter 成功才可 success，原人工门不动；建议通知走 PushHub。
- 22:58 CST 重启，MainPID **708684**，启动冒烟 **8/8**，AAPL LONG7 不变，journal 无 Traceback/ERROR/CRITICAL。

### 8.2 空转退役与调度（已生效）

- Hermes 停 3 个 job：W7 `8a989cf4501d`、tripped 硬止损 `0104bac6e9fd` / `582b61f0e1a4`；脚本/测试/state/jsonl 全保留，未清 tripped。备份 `/root/.hermes/cron/jobs.json.bak-20261212-simplification-retire`。
- system cron 注释 3 条重复执行：insider、周六 exit_scorecard、direction_hit_scorecard；Hermes receipt 均为 ok。备份 `/tmp/crontab_backup_simplification_20261212`。error_alert 尚未改，待独立故障注入。
- 3 个 enabled agent prompt 改为仓内 runbook 指针，保留原执行步骤，过期 OKR 文案改权威指针；新 prompt 分别 167/163/155 字符。备份 `/root/.hermes/cron/jobs.json.bak-20261212-runbook-pointers`，runbooks 在 `ops/hermes/runbooks/`。

### 8.3 治理/runner/Skills（已生效）

- `auto_adjudicate`：本次 SCRIPT_FAILED 优先于历史 verdict；execute 模式检查 artifact mtime，陈旧 verdict 单列；汇总 failed/ok/exit_code，失败 rc=1，报告原子写。只修 runner，未挂 cron/未自动翻注册表。
- `handoff.md`：455 个 2026-11-30 及以前日期段原样移到 `docs/archive/handoff-archive-2026-11.md`，文件从约 1.79MB 降至约 360KB；现役队列逐字不变，pre-Dec 标题零残留，旧流水 SHA-256=`5cbf74420db8a0d3bcb034b16565116d27e397cc93b8c6f05179e40c374d8c17`，备份 `/tmp/handoff.before_simplification_20261212.md`。
- `scripts/shadow_registry_views.py`：同一 REGISTRY 的裁决/采集/调度三视图与终态挂载候选 30 项；只读，不自动停采/翻状态。
- `risk.circuit_breaker.strategy.hourly_loss_threshold` 死键及 config_audit/default 声明删除；pause_duration、sandbox strength 兼容键和紧急 regex 未动。
- DA skill 119 个无活跃引用 `.bak*` 原样归档至 `/opt/ftseek/backups/da-skill-history-20261212/`，共 9,915,513 bytes；4 个测试基线与 `llm_synth.py.bak-20261212-llm-budget` 保留，MANIFEST 含逐文件 hash。有效 raw/analysis 未动。

### 8.4 验证与边界

- 核心/兼容回归 **157 passed**；最终相关回归+棘轮+生产隔离 **237 passed，零失败**；`check_undefined_names.py`、py_compile、diff-check通过。
- 既有 4 个 DA 字节对拍因近期研报年龄/跨日标注与旧备份不同而失败，非本批备份缺失/Gate 修改；未改其判据，未宣称全仓绿。
- 未验证：DA 下一批次 Gate 自然产物、EOD 下一复盘周期无新 request、单执行器下一 receipt、runner execute 自然失败、RTH 行为与全仓 12k 测试。
- 未实施：error_alert 条件兜底、auto_adjudicate cron 激活、DA 输入压缩/挑战者条件化、完整 skill 镜像、registry 包拆分、实时核心大重构；这些仍按 DEB 各自门执行。
- 本批未 commit/未 push。最后更新：2026-12-12。

## 9. 第二批：条件告警兜底与 replay 合并（2026-12-12，用户「继续」）

### 9.1 error_alert 条件式独立兜底（已部署）

- 新增 `scripts/error_alert_fallback.py`：健康时只读 `jobs.json` 与 `executions.db`，不执行日志扫描；completed/suppressed 也算健康。失鲜、失败、回执不可读时先经 PushHub HIGH 报告接管，再调用原 `error_alert.py`，阈值/冷却/`data/.alert_state` 不变。
- 主动暂停返回 `disabled` 并静默，退役任务不会被兜底复活。默认 fresh 上限 1200s。
- system 四行 cron 已按 job id 替换为 fallback，Hermes 四载体不动；正常业务扫描由 Hermes 68 次承担，system 不再重复 68 次全量扫描。
- 故障模拟：新鲜回执四窗全部静默；陈旧回执实际执行独立扫描。模拟均使用临时 DB + `--dry-run`，未向钉钉/飞书发送测试告警，未写告警状态。
- 契约 `tests/test_error_alert_fallback.py` **5 passed**（新鲜/陈旧/failed/主动暂停/缺 DB）；台账 `docs/CONTROL-LOOP-LEDGER.md` 已补 `crontab-error-alert-fallback`。
- 备份 `/tmp/crontab_backup_error_alert_fallback_20261212`。

### 9.2 cf_pullback replay 合并（已部署，下一自然 tick 待验）

- 多日窗口新增 `--with-latest`：复用窗口内最新一天的 rows/pairs/shadow，同时产原单日 v1 与多日 v2，不重复 `build_rows`；原单日、原多日入口保留。
- cron 已由两次执行合并为一次 `--from-date 2026-09-08 --with-latest`，原始影子采集和判据不变。
- 新契约 `tests/test_cf_pullback_replay_combined.py` 验证每日只 build 一次、双产物结构一致、关闭 flag 不写 v1；与既有 replay + fallback 合跑 **57 passed**。
- 备份 `/tmp/crontab_backup_cf_combined_20261212`。未人工重跑生产全历史，下一自然 tick 验收 v1/v2 行数/字段和日志 receipt。

### 9.3 回归与未实施边界

- 全套相关回归曾为 **293 passed / 1 failed**（新 fallback 未入控制环台账）；补台账后相关 **17 passed**，无未解决失败。`check_undefined_names.py`、py_compile 通过。
- 本批 scripts/cron 改动不需要重启 app；MainPID 708684 不变。
- **未实施**：`auto_adjudicate` cron 激活（NO_SPEC/COLLECTOR_ONLY 项仍需白名单/产物契约，不能全量执行）；DA 输入压缩/挑战者条件化、完整 skill 镜像、registry 包拆分、实时核心大重构。
- 本批未 commit/未 push。最后更新：2026-12-12。

## 10. 独立落地后复查与更新建议（2026-12-13，Codex）

> 轮次边界：本轮只写回本 DEB 与 `handoff.md` 两个 `.md`；不改实现/config/cron/DB，不重启、不推送。验证均为只读或 `/tmp` 隔离；§0–§9 历史原文保留，顶部状态已按落地事实更新。

### 10.1 总判定

**大体落地，部分闭环；不能宣称全仓绿，也不能把 auto_adjudicate / error_alert / DA canonical 视为全部 P0 完成。** 减法方向保留：死队列、假 advisory success、重复调度、历史混放与备份混放已有实质收敛；但本轮独立重跑发现若干“已部署≠已验收”的缺口。

已确认落地：

- 实现 commit **`7ce5de52c6a3f32b06d28aa34439374d35d152c3`**（23 files，+7629/−6199）已是当前 `main` HEAD **`1dc65e6662e3cd4d76685b9bb5cf8a3fb3979afe`** 的 ancestor，`origin/main` 同 HEAD。§8.4/§9.3 与 handoff 旧条“未 commit/未 push”为 stale。
- 服务 MainPID **708684**，active/running，自 2026-12-12 22:58:02 CST 起，NRestarts=0；独立启动冒烟 **8/8 exit=0**（23:46:16，日志 `/tmp/deb20261212_postimpl_startup_smoke.log`）。journal 自重启 `-p err..alert` 无条目，Traceback/CRITICAL/`] ERROR:` grep=0。
- 只读 SQL：`data/ftseek_us.db` 未平仓仅 **US.AAPL LONG 7 PLAYBOOK_SIM**；`data/exit_ledger.db` exit_intents=0、exit_legs=0、nonBOOKED=0、unsettled=0。
- 周一性能仪器未被本批改动：`git diff 04687451d HEAD -- app/data/kline_error_policy.py daily_kline_delta.py daily_kline_shared.py futu_lv3_provider.py` 为空；`.env.us` 无 `FUTU_DAILY_K_QUOTA_BREAKER`/`DAILY_KLINE_DELTA_SIDECAR`（缺省 ON）。quota/sidecar/B3 相关 **12P**（`/tmp/deb20261212_postimpl_quota_sidecar_b3.log`）。
- registry 只读三视图各 **133 items / 30 terminal_mounted_candidates**，automatic_action=none；W7 `8a989cf4501d`、hard-stop `0104bac6e9fd`/`582b61f0e1a4` enabled=False；`data/deb0815_stoploss_state.json` tripped=True 保留。
- EOD producer 已 stub：`scheduler_triggers._trigger_eod_agent_review` return None；`agent_bridge.py` 本批 diff=0。requests `eod_us_*.json`=170，最新 `eod_us_20261212_053435.json` mtime=2026-12-12T05:34:35+08:00；responses `eod_us_*.json`=68，最新 mtime=2026-06-13；queue DB `agent_requests`=349，`generate_eod_review`=257，max created_at=2026-12-12T05:34:35.361386（部署前）。**部署后暂无新 request，但下一 EOD 自然周期未验**。
- DA skill 归档 MANIFEST 前轮已验：119 files / 9,915,513 bytes，hashes+sizes match，5 kept backups，remaining `.bak` not kept=0；manifest sha `778705fa83652daf6e52103958191c659f62574a4bccae9d7e7f1eb2db706fbc`。

### 10.2 独立测试真实结果

| 范围 | 结果 | 日志 | 分类 |
|---|---:|---|---|
| 7 个新测试，repo-default `PYTHONPATH=.` | **1F/20P** | `/tmp/deb20261212_postimpl_new_tests.log` | F=`ModuleNotFoundError: strategy_memory`，测试 import 顺序/可移植性 |
| 同 7 个新测试，显式 skill path | **21P** | `/tmp/deb20261212_postimpl_new_tests_explicit_skill_path.log` | 上项非已证生产失败 |
| 相关回归束 | **325P/5F** | `/tmp/deb20261212_postimpl_related_bundle.log` | 4F=本批 prompt/cron 指针化后旧契约未同步；1F=census pre-existing |
| parent `508af609a` 隔离 census | **1F** | `/tmp/deb20261212_postimpl_parent_census.log` | 证明 census 3 violations 非本批引入 |
| DA contract 束（显式 skill path） | **305P/4F** | `/tmp/deb20261212_postimpl_da_contract_bundle.log` | 4F=真实 checkpoint 字节对拍，research-age/cross-day 标注 vs 旧备份 |
| 同 4F，`DA_RESEARCH_AGE_LABEL=0 DA_RESEARCH_CROSSDAY_MARK=0` | **4P** | `/tmp/deb20261212_postimpl_da_age_crossday_off.log` | 支持“pre-existing 标注差异，非本批 Gate/备份归档引入” |
| quota/sidecar/B3 | **12P** | `/tmp/deb20261212_postimpl_quota_sidecar_b3.log` | 周一仪器未受本批扰动 |
| error_alert timing/running/delivery 隔离 | 见 §10.4B | `/tmp/deb20261212_postimpl_fallback_timing_isolation.log` | 只调 `health()`，临时 DB/jobs，零推送 |
| cf replay append/empty-latest 隔离 | 见 §10.4E | `/tmp/deb20261212_postimpl_cf_replay_isolation.log` | 临时 DB＋临时 OUT，零生产写 |

关键复跑命令：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python -m pytest -p no:cacheprovider \
  tests/test_da_canonical_gate_order.py tests/test_review_advisory_semantics.py \
  tests/test_auto_adjudicate_p0.py tests/test_shadow_registry_views.py \
  tests/test_hermes_runbook_pointers.py tests/test_error_alert_fallback.py \
  tests/test_cf_pullback_replay_combined.py -q

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:/root/.hermes/skills/deep-stock-analysis/scripts \
  ./venv/bin/python -m pytest -p no:cacheprovider <同上 7 files> -q

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:/root/.hermes/skills/deep-stock-analysis/scripts \
  DA_RESEARCH_AGE_LABEL=0 DA_RESEARCH_CROSSDAY_MARK=0 \
  ./venv/bin/python -m pytest -p no:cacheprovider \
  tests/test_da_shortk_na.py::test_off_byte_identical_real_checkpoints \
  tests/test_da_srcstatus_full.py::test_off_byte_identical_real_checkpoints \
  tests/test_da_earnings_tristate.py::test_off_byte_identical_real_checkpoints \
  tests/test_da_earnings_tristate.py::test_on_has_next_byte_identical_real_checkpoints -q

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
  /tmp/deb20261212_postimpl_fallback_timing_isolation.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
  /tmp/deb20261212_postimpl_cf_replay_isolation.py
```

相关回归束 5F 明细：

- `test_config_key_census.py::test_gate_no_new_dead_keys`：3 violations=`default_method`、`simulated_mode_force_options`、`<self_check>:reasoning_effort`。parent 隔离同 F ⇒ pre-existing。线索：`scripts/da_model_ab_replay.py:295 body["reasoning_effort"]="high"` 翻活哨兵；另两键仅定义行。
- `test_hermes_job_prompts.py` 3F：enabled agent 短指针被旧 `len(prompt)>=200` 判空转；weekly Step5/两个 report `--no-push` 旧契约仍查 prompt 字面。backup jobs 对照：旧契约 backup 全过、current 全失败 ⇒ 本批指针化后旧契约未同步，非已证生产空转（runbook 保留步骤）。
- `test_error_alert.py::test_crontab_points_at_python_version`：旧契约要求所有 error_alert cron 直指 `error_alert.py`；current 4 行 fallback＋1 行其他，backup 5 行全 direct ⇒ 本批 fallback 替换后旧挂载契约未同步。

作者自述的 157P/237P/293P/1F/17P/57P 未在本轮全部独立重跑，不作为本轮“全绿”凭据。

### 10.3 状态与归档勘误

- **commit/push**：已合入 `main` 且 `origin/main` 同 HEAD；旧“未 commit/未 push”作废。
- **handoff 归档计数**：旧条“455 个 pre-Dec 日期段”错，实测 **456**（Oct 160＋Nov 296）。落地批后、本轮写回前快照：before/current/archive sections=582/128/456；bytes=1,803,375/363,677/1,443,118。
- **归档 hash scope**：claimed sha `5cbf74420db8a0d3bcb034b16565116d27e397cc93b8c6f05179e40c374d8c17` 命中＝archive 从首个 `## 2026-`（offset 172）到末尾的 substring（1,442,946 bytes），即 join(old pre-Dec sections)；**不是 whole archive file hash**。whole archive sha=`f4f2970ce7e248db502bfa3ff438ea5a58462d6306ace18f3f565b6a8719c748`。
- **落地批当时现役队列保留**：old prefix before first `## 2026-12-12` sha `782b2f7799eeb29e780f98d885f52ddeaf7519267283f6dab2bb0136bd28d319`＝当时 current 去掉插入归档指针后同 sha。本轮复查另新增 A 表 follow-up 行与 12-13 流水条，属本次 `.md` 更新，不改变该历史核验。
- 证据日志：`/tmp/deb20261212_postimpl_final_state.log`、`/tmp/deb20261212_postimpl_eod_hermes_state.log`、`/tmp/deb20261212_postimpl_error_alert_receipts.log`。

### 10.4 攻击点与更新建议

#### A. DA canonical 主张过宽：fresh `run_full` 已修，但入口覆盖不全

- fresh `run_full`：`_ftseek` 构造 ~1798 先于 Gate ~1822 ✅。
- 但 bridge 仍 `_vr_pre=_adapter.to_voting_result(a)` ~2248、`vr=_adapter.to_voting_result(a)` ~2255；`run_analyze_only` Gate ~2663 先于 `_ftseek` ~2698。新测试只查 exact `adapter.to_voting_result(analysis)` 首现/计数，漏 `_adapter` 与 analyze-only。
- adapter 文件是 `adapter.py`；`to_voting_result` 只读，但四视图不纯：`to_signal_score` uuid/time、`to_exit_meta` time、`to_ic_snapshot` time＋import `ic_writer`。前轮 321 重放 decision/tier/conf/pos 0 变化 ⇒ **测量完整性，非 live P0**。
- 仓外 pipeline 不在本 commit；归档有历史 `pipeline.bak`，但**无本批 pre-change 备份**（current `pipeline.py` mtime 22:28:39；MANIFEST 历史 bak 最新 20261130/20261117 等）⇒ rollback/diff 证据缺口。

**更新建议**：把“Gate/bridge/DB 共用 canonical view”钉到所有入口（`run_full`、bridge、`run_analyze_only`），每份 analysis 只构造一次；测试用 AST/入口级断言而非 exact string count。下一次仓外 DA 改动前先留版本化 pre-change 备份/diff。仍按测量完整性批次，不升级为交易 P0，除非后续消费方追踪证明 live decision/sizing/exit 受影响。

#### B. error_alert fallback 违反 15-min 目标，且健康语义偏窄

- `DEFAULT_MAX_AGE_SEC=1200`；Hermes `*/15`，system `:04/:19/:34/:49`。隔离模拟 last success :00：system :04 age4 healthy、:19 age19 healthy、:34 age34 degraded ⇒ **检出≈last success 后 34min / 首个 missed :15 后 19min**，不满足 §2.3 的 15-min 目标。
- `health()` 只查最新 **finished** receipt（`finished_at IS NOT NULL ORDER BY datetime(finished_at) DESC LIMIT 1`），忽略更新 running/hung；隔离中 newer running `finished_at NULL`＋fresh finished ⇒ healthy。
- 要求 `status=completed` 且无 error；`delivery_outcome` 不参与。隔离中 completed＋`delivery_outcome=failed` ⇒ healthy。历史四 job 570 条均 completed/suppressed（`/tmp/deb20261212_postimpl_error_alert_receipts.log`）。
- 现有 5 测试不覆盖 timing/hung/delivery。健康只读；degraded 先 PushHub HIGH sync 再 `error_alert.run`。

**更新建议**：在宣称“独立层 15min 内告警”前，预注册 max_age＋system 相位＋Hermes 周期的组合，并补 running/hung、delivery failure、receipt unreadable 的故障注入。区分“执行活性”和“交付成功”，不要把 completed/suppressed 一律等价于告警已交付。旧 `test_error_alert.py` 挂载契约须同步到 fallback，而不是假装绿。

#### C. auto_adjudicate 只修了部分 runner reliability，P0 未闭环

已修：rc≠0 优先、execute stale mtime→`STALE_VERDICT_ARTIFACT`、summary failed/ok＋rc=1、atomic `.tmp replace`。

仍缺：lock/并发（固定 `.tmp` race）、自身 receipt、hash/run-id 绑定（仅 mtime）；`NO_EVAL_SCRIPT`/`SCRIPT_MISSING`/`COLLECTOR_ONLY`/`NO_SPEC` 不计 failed；due-surface/whitelist/spec completeness 未解；未挂 cron。默认 read-only 仍写 `OUT_LATEST` 除非 `--dry`；**本轮勿跑生产**。

**更新建议**：继续归属 `DEB-20261210-evidence-factory-settlement-discipline.md` §13/§16 的修订门，不新建第二套结算器。激活前至少补并发锁、run-id/hash 绑定、自身活性 receipt、到期面/白名单/spec 完整性与 execute 自然失败反例。不得称 P0 complete。

#### D. Runbook stale-OKR 检查太窄，weekly 仍过期

- 新测试只拒 exact `11 月判分块尚未建设`/`当前阶段（2026-11）`。weekly runbook 仍含 `🎯 当前阶段 (OKR-2026-11) —— 全部原样抄 Step 2 的 11 月块`（line 81）＋旧 settlement/Kill-Pivot 语（line 34/83/84/99）；postmarket 已清成 handoff pointer。
- 正面证据：三份 runbook 与旧 prompt bash blocks/`###` headings 逐字保留（postmarket 12/12、premarket 6/6、weekly 5/5），diff logs `/tmp/deb20261212_runbook_diff_{postmarket-comprehensive-review.md,premarket-preflight.md,weekly-comprehensive-review.md}.log`。steps/timeouts 保留，但 weekly 过期 OKR 未真正路由。
- 旧 Hermes 契约 3F 需同步到 runbook 指针，而非恢复长 prompt。

**更新建议**：weekly 输出格式改为“按 handoff 顶部现役队列＋当前 OKR/届期状态渲染”，删除机械抄 11 月块/旧 Kill-Pivot 指令；stale 检查覆盖 runbook 正文与语义变体，不只 exact prompt 字符串。同步 `test_hermes_job_prompts.py` 到 runbook 载体。

#### E. cf combined 边界：空 latest、append 重复、非原子双写

- `--with-latest` 用 `max(per_day_raw)`（仅有 rows 日期）；最新 calendar/requested date 无 rows 会发上一日 v1，不同于旧单日默认 yesterday。隔离：requested latest 2026-12-11 无 rows，v1 summary date=2026-12-10。
- v1 `OUT_JSONL.open("a")` ⇒ rerun 重复历史行；隔离同日两次 1→2 行且 identical。v2 fresh overwrite；双产物写非原子。
- 测试只覆盖两有 rows 日期。下一自然 tick pending（cron `47 5 * * 2-6`，next≈Tue 12-15 05:47 CST）。

**更新建议**：先定义空 latest 语义（发空日 v1、跳过 v1、还是显式 no_rows receipt）与 v1 幂等/去重策略；双产物采用原子 publish 或至少失败可恢复。下一自然 tick 核 v1/v2 日期/行数/字段/receipt；若重复或空 latest 不可接受，回滚 cron 到旧双入口或修 writer，不静默改判据。

#### F. 测试可移植性

`test_da_canonical_gate_order.py` 在 `sys.path.insert(0, SKILL)` 前 import `strategy_memory`；repo-default 失败、显式 skill path 过。低优先测试卫生：先插 path 再 import，或显式 skip 外部依赖。

#### G. 治理分离已大体成立，但计数/hash 须勘误

registry 三视图、config 死键六面（仅 docs hits；cron/systemd/Hermes/hooks/dynamic/validator/audit/defaults 零）、skill 备份归档均已核。handoff 归档 count/hash scope 见 §10.3。不得把“455/whole-file hash”继续当事实。

### 10.5 更新后的优先级与下一批

| 优先级 | 批次 | 前置门 | 本轮边界 |
|---|---|---|---|
| 1 | **告警 SLO**：error_alert timing/hung/delivery | 预注册 max_age/相位；故障注入；旧挂载契约同步 | 不删最后独立告警人；健康不重复业务扫描 |
| 2 | **DA canonical 完整性**：全入口一次构造 | 入口级/AST 测试；仓外 pre-change 备份；消费方追踪 | 测量完整性，非已证交易 P0 |
| 3 | **runner 剩余 P0**：锁/receipt/run-id/到期面/白名单 | DEB-20261210 修订门；execute 自然失败反例 | 不新建证据平台；不自动翻注册表 |
| 4 | **runbook/旧契约同步**：weekly stale OKR＋Hermes/cron 测试 | runbook 正文语义检查；backup/current 对照 | 保留 steps/timeouts；不恢复长 prompt |
| 5 | **cf replay 语义**：空 latest/幂等/原子 | 下一自然 tick；隔离反例；判据不变 | 不静默改历史行口径 |
| 6 | **测试卫生/归档勘误** | import 顺序；count/hash scope 写回 | 低优先，不占行为变更名额 |

DA 输入压缩、挑战者条件化、完整 skill 镜像、registry 包拆分、实时核心大重构仍不在本轮；各自预注册影子＋一次一变量＋用户裁。

### 10.6 未验证与不做

**未验证**：下一 DA 批次 Gate 自然产物；下一 EOD 复盘周期无新 request；error_alert 下一自然健康/失鲜 tick；cf 下一自然 v1/v2；runner execute 自然失败；12-14 周一 RTH 性能验收；Hermes outage 真实注入；全仓 12k 测试；仓外 pipeline 本批 pre-change diff/rollback。

**不做**：不改实现/config/cron/DB；不重启、不推送；不整体关闭 `scan_loop`、原始影子、遗留/手动仓退出；不清 tripped；不自动翻注册表；不让 LLM 自动改参；不新建第二套 SSOT/证据工厂/判分器/调度账本；不把本轮建议当作实施授权。

## 11. 第三批：复查缺口最小修复（2026-12-13，用户「请根据问题确认无误存在执行优化修复」）

### 11.1 预注册（实施前写死，2026-12-13 00:4x CST）

**范围**：仅 `scripts/`、`tests/`、`docs/` ＋仓外 DA skill 两文件（`pipeline.py`/`adapter.py`）。不改 app/config/env/cron/交易门/四锁/注册表；不激活 auto_adjudicate/evidence factory；不整体 gate `scan_loop`；不真实推送；不跑生产 execute；scripts-only 不重启。§10 的 A–F 缺口已逐条对照源码再次确认成立后才实施。

**A. DA canonical 全入口（测量完整性，非交易 P0）**
- 判据：每份 analysis 的 `voting_result` 只构造一次；`run_full` 与 `run_analyze_only` 均在 `signal_gate.evaluate_signal` **之前**构造；Stage4 与 bridge 复用同一 canonical；bridge WARN confidence 覆盖只改局部 copy，不污染 canonical。
- 方法：pipeline 模块级 `_ensure_ftseek_views(analysis)`（已有 voting_result 整组复用，缺才补四视图）；adapter `to_signal_score`/`to_exit_meta`/`analysis_to_instruction` 增可选 `voting_result=None`（有则复用否则自算）；**`to_voting_result` 签名不动**（外部 `test_fresh_event_origin.py` 单参 monkeypatch 兼容）；`to_ic_snapshot` 不加 kw（不用 vr）。
- 不宣称：DB 全复用/full purity——`to_signal_score` uuid/time、`to_exit_meta` time、`to_ic_snapshot` time＋ic_writer 自算 decision_id/factors 仍在；cached 分支仍故意跳 Gate/IC/Obsidian，fallback 只补视图不重跑副作用。
- 测试：AST/入口级断言替换 exact string count；import 顺序修复（先插 skill path 再 import）。
- 备份：`/opt/ftseek/backups/da-skill-pre-20261213-canonical/`（pipeline＋adapter＋sha256 manifest），改前核 hash 未漂。

**B. error_alert fallback SLO（15-min 目标）**
- completed freshness **900s**；active（claimed/running）/hung 阈值 **180s**（=carrier timeout）。
- activity 时刻 = 可解析的 finished_at/progress_at/started_at/claimed_at/scheduled_instant 之最新。
- 健康 = 最新 completed ≤900s 且无 error 且 delivery 健康，**且**不存在更新的 active 超 180s；fresh running 不得掩盖已失鲜 completed。
- 相位验证：last success :00 → Hermes :15 missed → system :19 检出（首个 missed 后 4min，满足 §2.3 15-min 目标）。
- delivery 语义：`failed`→degraded；`suppressed`/`suppressed_acked`/`delivered`→健康；`queued`/`not_configured`→不算执行失败但披露 outcome（不冒充已交付）；**unknown/missing→degraded fail-closed**。
- disabled 静默；unreadable degraded；degraded 先 PushHub HIGH sync 再 `error_alert.run`（不变）。
- 旧 `test_error_alert.py` 挂载契约同步接受 fallback＋job-id（保留 log/coverage 断言）；`docs/CONTROL-LOOP-LEDGER.md` fallback 行同步新语义。

**C. auto_adjudicate reliability 子集（不激活）**
- `fcntl.flock` 非阻塞并发锁（锁文件在 OUT_LATEST.parent；busy→rc1，不执行不写 receipt，避免 clobber）。
- main 生成顶层 `run_id`（放 main 不动 evaluate 确定性）。
- execute 每项 artifact sha256/mtime（`artifact_evidence`）。
- 原子自身 receipt `data/review/auto_adjudicate_receipt.json`（run_id/report hash/exit code/started/finished/summary）。
- `gaps`（NO_EVAL_SCRIPT/SCRIPT_MISSING/COLLECTOR_ONLY/NO_SPEC）单列，`activation_ready=false`，不算 execution failure。
- 原子写改 tempfile 唯一 tmp＋`os.replace`（避免固定 `.tmp` race）。
- 仍缺（不宣称闭环）：due-surface/whitelist/spec completeness；DEB-20261210 D1–D9 未批、P1–P5 未启动；不挂 cron；不跑生产 execute；默认仍写 OUT_LATEST 除非 `--dry`。

**D. weekly runbook 路由**
- Step2 注释与输出格式改按 handoff 顶部现役队列＋ADJUDICATED＋当前/届期 OKR 状态渲染；删机械抄 11 月块/旧 Kill-Pivot/旧 settlement-runner 指令；**保留 5 个 bash steps/timeouts/no-push**。
- stale 检查扩到 runbook 正文语义变体；`test_hermes_job_prompts.py` 同步到 runbook 载体（enabled agent 有有效 repo runbook 指针即 runnable，不再 `len(prompt)>=200`；weekly Step5/`--no-push` 从 runbook 检查）。
- `scripts/okr_status.py` 自身仍标 2026-11 现行，本批不扩修脚本；runbook 按权威状态路由而非盲信标签。

**E. cf replay 语义**
- target date = `--to-date` 否则旧单日默认 yesterday（**非** max 有 rows 日期）；`--with-latest` 时 target 未 build 则 build once；空 target 也发 target-date 空 v1（显式空日语义）。
- v1 JSONL 按 row `date` 幂等：删同 date 旧行、保留其他日期、append 当前、temp+replace；latest/v2 temp+replace。
- 披露：双文件整体事务仍非原子（先 v1 后 latest；失败可恢复=重跑幂等）。
- 判据不变；下一自然 tick **12-15 05:47 CST** 待验。

**F. 测试卫生**：DA 测试 import 顺序；旧 Hermes/error_alert 契约同步；census 1F pre-existing 不在本批。

**验证计划**：隔离 pytest 束（repo-default＋显式 skill path）、相关回归束、DA contract 束＋外部 fresh-event、quota/sidecar/B3、`check_undefined_names.py`、changed py_compile、`git diff --check`；不跑生产 execute/不推送/不重启。

### 11.2 实施记录（2026-12-13，Codex）

**授权与边界**：用户「请根据问题确认无误存在执行优化修复」。§10 A–F 缺口逐条对照源码再次确认成立后，按 §11.1 预注册实施。仅 `scripts/ tests/ docs/ ops/hermes/runbooks/`＋仓外 DA `pipeline.py/adapter.py`；不改 app/config/env/cron/交易门/四锁/注册表；不激活 auto_adjudicate/evidence factory；不整体 gate `scan_loop`；不真实推送；不跑生产 execute；scripts-only **不重启**。服务 MainPID **708684** 不变（active since 2026-12-12 22:58:02 CST，NRestarts=0）。

**闭环状态**：A/B/D/E/F 已修；C 仅 reliability 子集，激活门仍 open。

| 项 | 已修 | 仍 open / 披露 |
|---|---|---|
| A DA canonical | 模块级 `_ensure_ftseek_views()`；`run_full`/`run_analyze_only` Gate 前构造；Stage4/bridge 复用；adapter 三函数可选 `voting_result=None`；bridge WARN 用 `dict(_canonical_vr)` 局部 copy；`to_voting_result` 单参签名不动 | cached 分支已有 voting_result 整组复用是预注册故意行为；不宣称 DB 全复用/full purity（uuid/time/ic_writer 副作用仍在） |
| B error_alert SLO | completed 900s；active/hung 180s；activity 取最新；扫描**全部** active（较新 fresh active 不得掩盖另一条 hung active）；delivery failed/unknown/missing degraded，queued/not_configured healthy＋note；15 tests | queued/not_configured 的 `delivery_note` 在 `health()` dict 披露；健康路径 main 仍静默 rc0，不新增推送 |
| C runner reliability | flock 非阻塞、run_id、artifact sha256/mtime/size、唯一 tmp＋os.replace、自身 receipt、gaps 并列 NO_SPEC、`activation_ready=False` | due-surface/whitelist/spec completeness 仍 open；DEB-20261210 D1–D9 未批；不挂 cron、不跑生产 execute |
| D weekly/旧契约 | weekly 只改注释/输出格式；5 bash blocks/6 headings 与改前逐字相等；stale 检查扩到 runbook 正文；`test_hermes_job_prompts`/`test_error_alert` 同步；回归额外暴露 `test_push_governance_20261018` 旧 literal 契约，同原则同步到 runbook 载体（test-only） | `scripts/okr_status.py` 自身仍标 2026-11 现行，本批不扩修脚本 |
| E cf replay | target=`--to-date` 否则 yesterday；空 target 发空 v1；v1 按 row.date 幂等；malformed/缺 date fail-closed；temp+replace | 单文件原子，但多产物整体非原子（v2 两文件→v1 两文件），重跑幂等恢复；下一自然 tick **12-15 05:47 CST** 待验 |
| F 测试隔离 | 删除 module-level `sys.path.insert`；adapter 用独立模块名 importlib 加载；Gate 行为改干净子进程（skill path 优先＋stub IO）；根因=仓内/DA 同名 `config` 模块缓存冲突 | census 1F pre-existing 不在本批修 |

**DA 备份 / hash / diff**：`/opt/ftseek/backups/da-skill-pre-20261213-canonical/`（pipeline＋adapter＋pre-change-sha256.txt）。改前 pipeline `b17b2d3654126a52a86821c68c6bc2f7051589e80846433add71235e35037e8a`、adapter `f11e4c0912a92f38cf039b9a451b11eda0017c0638d65fed2e1f1e223ca4ef30`；改后 pipeline `5ef5c5f0d73da624a5f0b6a99ca54856f8f8f088280d9b5b6e288477190cffb5`、adapter `fe3520797b24b6a7863726679c1db55b2bee4c156a08c3a941f58bacc2f3b67e`；`ic_writer.py` `d5a51da8b28245105829d053e775ed79061fe599a635e6a18ab900632160b178` 不变。diff 已逐行核过，与 §11.1 一致。仓外 DA git root=`/root` broadly dirty，**DA 不 commit**，只留 backup/hash/diff；回滚=恢复该备份两文件。

**真实测试 / 日志**：

| 范围 | 结果 | 日志 |
|---|---:|---|
| canonical 单文件（隔离修复后） | **6P** | `/tmp/deb20261213_da_test_isolation.log` |
| 主隔离束 11 files，repo-default | **117P** | `/tmp/deb20261213_main_bundle_repo_final.log` |
| 主隔离束 11 files，显式 skill path | **117P** | `/tmp/deb20261213_main_bundle_skillpath_final.log` |
| 相关回归束（显式 25 files，repo-default） | **309P/1F** | `/tmp/deb20261213_related_bundle_final.log` |
| 同束 push_governance 同步前 | 308P/2F（census＋旧 literal） | `/tmp/deb20261213_related_bundle_final_pre_pushfix.log` |
| push_governance 单文件同步后 | **16P** | `/tmp/deb20261213_push_governance_after_pointer_sync.log` |
| DA contract 束 `tests/test_da_*.py`（显式 skill path） | **835P/4F** | `/tmp/deb20261213_da_contract_bundle_final.log` |
| 同 4F 双关 research-age/crossday | **4P** | `/tmp/deb20261213_da_age_crossday_off.log` |
| 外部 fresh-event（单参 monkeypatch 兼容） | **1P** | `/tmp/deb20261213_external_fresh_event.log` |
| quota/sidecar/B3 | **12P** | `/tmp/deb20261213_quota_sidecar_b3_final.log` |
| `check_undefined_names.py` | rc=0 | `/tmp/deb20261213_undefined_names_final.log` |
| changed py_compile / `git diff --check` / weekly 结构 | OK / OK / 5 bash＋6 headings 逐字相等 | 本节命令可复跑 |

主隔离束 11 files：`test_da_canonical_gate_order.py test_review_advisory_semantics.py test_auto_adjudicate.py test_auto_adjudicate_p0.py test_rfc139_review_fixes.py test_shadow_registry_views.py test_hermes_runbook_pointers.py test_hermes_job_prompts.py test_error_alert.py test_error_alert_fallback.py test_cf_pullback_replay_combined.py`。

相关回归束显式 25 files（不精确复刻旧清单，以本列表为准）：上述 11 files＋`test_config_key_census.py test_config_container.py test_w456_log_hygiene_ratchet.py test_ops_scripts_sync.py test_cf_pullback_limit_replay_v2.py test_control_loop_ledger.py test_adjudicated_note_anchor.py test_production_data_write_isolation.py test_pipeline_size_ratchet.py test_quarantine_early_dead_empty_symbols.py test_criteria_registry_visibility.py test_config_key_reverse_census.py test_push_governance_20261018.py test_event_pipeline_p0.py`。

唯一相关 F=`test_config_key_census.py::test_gate_no_new_dead_keys`（3 violations：`default_method`/`simulated_mode_force_options`/`<self_check>:reasoning_effort`），parent 隔离同 F（`/tmp/deb20261212_postimpl_parent_census.log`）⇒ pre-existing，不在本批修。DA 4F=`test_da_earnings_tristate` off/on、`test_da_shortk_na` off、`test_da_srcstatus_full` off 的真实 checkpoint 字节对拍（research-age/crossday 标注 vs 旧备份），双关后 4P ⇒ pre-existing 标注差异，非本批 Gate/备份归档引入。**披露**：DA contract 束含已登记存量测试写主库豁免（`test_da_trace_preservation` ×5，capital_state 等），非本批新增，未改该写入点。

**未验证 / 不做**：下一 DA/EOD/error_alert/cf 自然 tick；runner execute 自然失败；**12-14 周一 RTH 性能验收**；Hermes outage 真实注入；全仓 12k。C 激活门仍 open；E 多产物整体非原子已披露；不激活/不重启/不推送/不跑生产 execute。回滚：仓内 git revert 本批；DA 恢复上述备份两文件（ic_writer 不变）。

## 12. 12-15 自然 tick 验收（cf / EOD / error_alert）

> 本节更新 §11「自然窗待验」状态；不激活 runner/auto_adjudicate，不改判据/四锁/REAL/cron/env。

- **cf replay（E）已自然落盘**：`data/shadow/pullback_limit_replay_latest.json` summary generated_at=**2026-12-15T05:47:18**、date=12-14、n_instructions_with_archetype=15、n_cf_entered=3、n_actually_executed=2、actual_net_sum=13.66、cf_net_sum=165.11；summary.v2 paired **n=2**、ruler_license.verdict_eligible=**false** ⇒ 仪器/幂等/单文件原子自然 tick 已验，但**经济裁决样本不足**。standalone v2_latest 顶层是历史聚合 n=412，不得冒充当日裁决。
- **EOD 已自然结算**：`data/shadow/eod_depth_gate_report_latest.json` generated_at=2026-12-15T06:30:02、newly_settled=3、verdict=**GATE_NOT_WORTH**；与既有 KILLED 路径一致，不复活硬闸。
- **error_alert 自然健康 tick**：`logs/error_alert.log` 20:01:09 carrier rc=0，19:46 窗 ERROR/CRITICAL 0 条 < 阈值 1；健康路径静默，无新增推送。
- **推送状态勘误**：§11 代码已 push，`1708ad116` 在 `origin/main`；「本批仍未激活/未推送」中「未推送」作废，**runner 激活门仍 open**（due-surface/whitelist/spec 完整性未批）。
- **现役进程**：MainPID **1024613**（12-15 19:58:04 CST，RFC-227/228 棘轮整改重启，冒烟 8/8）；G-02 历史注保留：当时 752511，12-13 09:09:18 自愈（非本批次动作）。

**凭据**：本节＋handoff 12-15 条目；cf/EOD/error_alert 产物路径如上。
**验证**：只读 JSON/log；`git rev-list --left-right --count HEAD...origin/main` 在 push 后复核；未跑生产 execute、未激活 runner。
**未验证**：runner execute 自然失败；Hermes outage 真实注入；全仓 12k；经济收益；DA prompt 压缩/挑战者条件化/核心重构仍另批。最后更新：2026-12-15。
