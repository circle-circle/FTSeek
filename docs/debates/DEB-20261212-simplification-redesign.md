# DEB-20261212 · 历史规则、复杂工作流、Prompt 与 Skills 减法重设计

> 状态：重设计提案，未实施。依据全文静态普查、关键文件阅读、生产日志/产物、crontab/Hermes jobs 与仓外 DA skill 核查。
> 边界：本批不改代码/config/cron/prompt/DB，不重启；不把“旧”直接等同于“可删”，不新增平行 SSOT/证据平台。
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
