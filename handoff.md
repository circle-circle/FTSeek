# FTSeek-US · HANDOFF

> **写入约定（2026-11-11 起）**：每条交接必须带三件可核凭据 —— `**凭据**`（commit sha / 改动文件数，`git show --stat` 可核）、`**验证**`（可复跑命令 + 日志路径，不写“已通过”）、`**未验证**`（显式列出没验的部分，无则写“无”）。自述≠事实，这三行是给下一个人核的。

## 现役队列（唯一执行入口）

> 本表只保留当前行动、采样和真实待裁项；下方日期条目是历史证据，旧「待裁/pending/下一步」不得脱离后续凭据自动续做。每行只留下一机械点与证据链接，完整读数、验证和部署回执写入对应 DEB/RFC；完成即移出。流水只保留近 7 天，更早内容原样迁入 `docs/archive/`，不删除历史。

### A. 当前执行 / 验收

| 事项 | 下一机械点 | 证据 |
|---|---|---|
| EXT 工程修正（held fail-close／留痕／标签） | 主会话统一部署；下一 EXT 自然 tick 核故障不重复送单及 `raw_instruction_json.submission_decision` 字段/null，不新增门 | `docs/debates/DEB-20270102-ext-instruction-and-strategy-review.md` §4.3；核心69P＋黑名单48P，未重启/未提交 |
| R0 净风险/净 RR | 12-31自然审计已验`da_net_risk_summary_v1`：fills3/valid3/geometry3/coverage1.0/provisional0，费用与几何缺失均0、realized_R<−1=0；后续自然审计持续核 | `docs/debates/DEB-20261225-stop-loss-and-net-rr-design.md` §11 |
| D0 首日有限修复真实 SIM canary | 下一自然 D0-eligible tick 验证 50/50 分配、patient 状态与旧实验隔离；2027-09-30 死线 | `docs/decisions/RFC-20261228-sim.md` §18–19 |
| DA/EXT 源头质量与供给可观测性 | 根因修复已实施并回放：PTEN prev_close 11.22→11.03；GNVR双缺失改ANALYSIS_UNAVAILABLE不再调LLM；下一自然运行验证；degraded/RR差异/来源缺口继续治理 | `docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §10 |
| 推送内容版本与回执一致性 | 下一自然报告验证跨日订正、未知费用与 backfill 修复 | `docs/debates/DEB-20261223-push-versioned-delivery.md` |
| 周报重复订正版根因修复（RFC-235） | 已改收盘快照+订正版限流；下一 scheduler tick 应只推 1 条订正版随后静默（`logs/ftseek_us.log` 不再每 5 分钟一条 `[周报]…订正版`） | `docs/decisions/RFC-235-weekly-review-capital-close-snapshot.md` |
| 全量推送盘点与第一批清理 | 下一自然投递窗验收；Hermes delivered 对账、REAL deal_id 实证另批 | `docs/debates/DEB-20261228-push-inventory-and-delivery-cleanup.md` |
| RFC-233 挑战者断言核销阶段 0 | 下一 cron 自然 tick 验收；record-only，不做生产回填 | `docs/decisions/RFC-233-challenger-claim-checks.md` |
| P0 测量/对账 | 只看自然结算；entry-confirm 当前 INSUFFICIENT（coverage_ok=false），不启动价格经济实验、不扩量/取消 holdout | `data/shadow/entry_confirm_forward_latest.json`、`docs/debates/DEB-20261229-layered-architecture-review.md` §16.5 |
| I4-4R kill fail-close 收敛批 2 | 已激活 MainPID2512116/冒烟8/8；重启后仓位与639/981账本不变、启动err0；下一自然/隔离故障窗复核，真实券商验收未闭 | `docs/debates/DEB-20261229-layered-architecture-review.md` §17.8 |
| FLAT_ALL 全平结果真实性 | 已激活 MainPID2526072/冒烟8/8；首次拒单/留仓不锁存、确认移除才成功；重启后四仓与639/981不变；真实券商拒单自然事件未闭 | `docs/debates/DEB-20261229-entry-exit-instruction-logic-audit.md` §13 |
| P1-A 净额口径收敛：报告证据子项已修 | rejected/counterfactual-only 改为 N/A，daily latest/archive alias 已拒；冻结 snapshot 覆盖4/6=0.666667、净额+$35.94不变；scripts-only 待下一自然 tick，其余 V12/V13 不自动推进 | `docs/debates/DEB-20261229-layered-architecture-review.md` §17.3、§17.5 |
| 批次 1 控制回执真实性 | 启用紧急令牌前，须真实券商历史单与最终回读验收 | `docs/debates/DEB-20261216-end-to-end-control-and-evidence.md` |
| 全链优化实施批 | scripts-only 项待自然 tick；REAL 端到端另批 | `docs/debates/DEB-20261218-fulltrace-optimization-implementation.md` |
| RFC-240 EOD 事件×资格只读留痕 | 快照/报告/注册表已实现，主会话安装建议 cron 并核下一 ET15:45 自然样本；覆盖率未达95%前仍 INSUFFICIENT，无资格门 | `docs/decisions/RFC-240-overnight-event-risk-eligibility-shadow.md` §10 |
| `da_frequency_cap_pivot_shadow` | 原 12-28 死线结算；不追样、不改阈值 | `docs/debates/DEB-20261204-edge-gated-frequency-no-theory-trade-less.md` |
| E3/E5 实臂 | 保留 RFC-225 首窗单变量验收；缺省关闭，不自动启用 | `docs/debates/DEB-20261204-audit-followup-batches.md` |
| RFC-224 Playbook RTH 边界 | 下一 AFTER_HOURS 自然窗复核 | `docs/decisions/RFC-224-playbook-entry-rth-phase-boundary.md` |
| 审计整改 A+B／批次 1–4 | 下一 EXT tick 与 4a/4b 评估；旧错账只报冲突，不自动纠错 | `docs/debates/DEB-20261204-audit-followup-batches.md` |
| 日 K 额度/逐票新鲜度 P0 | 后续自然 tick 观察；P1/P2/P3 各自过门另批 | `docs/debates/DEB-20261209-full-chain-no-fill-and-data-quota-audit.md` |
| 全链安全与数据新鲜度修复批 | 观察日 K quota/bootstrap/pacing、外部平仓交错与报价超龄自然事件 | `docs/debates/DEB-20261210-trading-chain-review-fixes.md` |
| 12-12 离场授权后观察 | D2 继续至原样本门；ATR、VIX 与 post-exit 只看自然事件 | `docs/debates/DEB-20261211-update-optimization-closure-review.md` |
| 全链性能修复批 | RTH 已验；下一 GC/内存自然窗，额度结构治理走 RFC-226 | `docs/debates/DEB-20261212-performance-waste-design-audit.md` |
| RFC-227/228 外部平仓 ACK/标注 | 下一新自然竞态验持久化与机制一致性；历史行不回填 | `docs/decisions/RFC-227-exit-intent-external-close-ack.md`、`docs/decisions/RFC-228-external-close-attribution-annotation.md` |
| 12-16 盘中工程修复 | 日报 main/W2 待自然样本；异机压缩与日 K 合并已验 | `docs/debates/DEB-20261214-full-chain-log-record-review.md` |
| capital_flow 完整输入去重 | 核最新自然 tick 凭据；不补跑生产 aggregate/replay | `docs/debates/DEB-20261216-profit-loss-cost-and-replay-closure.md` |
| EXT 盘前执行边界 A/B/C | A/B 核下一自然 tick；C 以最新激活凭据为准，不顺带上线他人 WIP | `docs/debates/DEB-20261217-ext-premarket-flow-and-sim-review.md` |
| 复盘通知准确性与投递可靠性核心批 | 下一盘后自然窗验审计、判决书摘要与失败补发 | `docs/debates/DEB-20261217-review-notification-clarity-and-delivery.md` |
| DA 增量优化两开关 | 下一自然 DA 窗验收；SIM 经济效果未证，REAL 不变 | `docs/debates/DEB-20261217-da-instruction-prompt.md` |

### B. 采样 / 永久观察（不自动扩量或接生产）

| 事项 | 样本门 / 当前边界 | 证据 |
|---|---|---|
| DA/EXT SIM 扩样与证据链 | 继续原配额与原 cohort；单日不能证明零挤占或经济有效 | `docs/debates/DEB-20261218-win-small-loss-large-offline-replay.md`、`docs/debates/DEB-20261221-x1-shared-budget-and-architecture-review.md` |
| ① EXT RFC-220 前瞻＋M3/C10＋RFC-222 | 2027-02-28 或原样本门；只采证，不自动复活/放大/接实盘 | `docs/decisions/RFC-220-ext-premarket-revival-forward-window-preregistration.md` |
| ② RFC-188 staged_lock | n≥120 或预注册时间分支；经济证据未过 | `docs/decisions/RFC-188-staged-lock-shadow.md` |
| ③ entry-confirm forward | 当前 INSUFFICIENT（coverage_ok=false）；继续自然采证与 CI/MDE，不扩量、不取消 holdout、不改 95% 门、不作 PASS/FAIL | `data/shadow/entry_confirm_forward_latest.json`、`docs/debates/DEB-20261229-layered-architecture-review.md` §16.5 |
| 盘后 R1 停新开仓 | R1 持续保持；S0 覆盖车道已验收，不再单列执行项 | `docs/debates/DEB-20261205-da-thesis-afterhours-trading-plan.md` |
| RFC-221 夜盘新制度 | ≥30 行且 ≥10 ET 日；永久测量，不产生夜盘交易授权 | `docs/decisions/RFC-221-overnight-shadow-cron-preregistration.md` |
| 夜盘→DA 离线影子输入包 | 累计 ≥10 ET 日；生产 DA prompt/评分/门禁不变 | `docs/debates/DEB-20261207-overnight-da-input-shadow.md` |
| playbook_event_risk_shadow | ≥30 pairs ∧ ≥10 ET 日，或 2027-01-31；生产接线另裁 | `docs/debates/DEB-20261208-catalyst-to-decision-feasibility-and-playbook-event-shadow.md` |
| overnight_gap_budget_shadow | ≥30 夜 ∧ ≥10 ET 日，或 2027-01-31；不得复活已证伪名义额轴 | `docs/debates/DEB-20261208-sim-acceleration-risk-briefing-and-gap-budget-shadow.md` |
| RFC-225 隔夜跳空预算 canary | ≥30 position-nights ∧ ≥10 ET 日；经济改善未证，不换参数追正 | `docs/decisions/RFC-225-sim-overnight-gap-budget-canary.md` |
| B1 论点失效退出前瞻 | 当前 DESIGN_INCOMPLETE 禁止 PASS；后续独立前瞻 n≥120/≥20 ET 日 | `docs/debates/DEB-20261205-thesis-invalidation-exit-preregistration.md` |
| SIM 每日风险简报 | PERMANENT_MEASURE，无毕业门、无推送；手动 REAL 决策权归用户 | `docs/debates/DEB-20261208-sim-acceleration-risk-briefing-and-gap-budget-shadow.md` |
| 同预算组合账＋日 K 复用 | 下一自然 trigger 只看异常/门结果；无直接调用遥测，不宣称 p99 已验 | `docs/debates/DEB-20261209-full-chain-no-fill-and-data-quota-audit.md` |
| FCX/RIVN 修复后观察 | 生产修复已完成；只看后续真实全平与经济效果，不重复修复 | `docs/debates/DEB-20261218-fcx-partial-booking-and-admission-review.md` |

### C. 待用户一次性裁决 / 另批（agent 不自动执行）

| 事项 | 待裁边界 | 证据 |
|---|---|---|
| 2027-01-02 EXT分段结算与执行留痕（RFC-245） | **已落地**：`ext_segment_pnl_report.py`三段拆分（原始1m同基准、费用两口径）；研究臂held异常逐票跳过零送单、隔夜标签纠偏、死参保留标注；`submission_decision`留决策价/bid/ask/点差bps/报价龄秒/VWAP缺口，订单kwargs不变。主会话69P。MainPID3043603冒烟8/8，4个未平仓一致。**读数**：盘前段+$753.57(t=0.60、CI跨零)、RTH+$482.06、隔夜−$1841.98 ⇒ 亏损集中隔夜段，盘前edge未确认。**不做**：滑点门、放宽财报门、做空扩张、强制EOD平仓。未提交commit | `docs/debates/DEB-20270102-ext-instruction-and-strategy-review.md` §四、`docs/decisions/RFC-245-ext-segment-pnl-and-submission-evidence.md`；产物 `/tmp/ext_segment_pnl_20270102.json` |
| 2027-01-02 EXT复用指令表记录意图（RFC-244，只记录不切下单） | EXT在意图/接单/成交/撤单/建仓/恢复各点写 playbook_instructions，真实成交且建仓成功才executed=1；DA候选与PlaybookService均排除EXT，复盘审计不混算；记录故障不影响下单、订单kwargs一致、同did幂等。主会话59P、实现方20P；4个旧配额失败为12-18账本重建测试桩未隔离已修并补反例。MainPID3033391冒烟8/8，4个未平仓一致。**下一步**：自然窗逐笔对齐后再议统一提交/恢复（须影子）。另告警合并窗已更正为双job恢复周六凌晨覆盖。未提交commit | `docs/decisions/RFC-244-ext-instruction-intent-recording.md`、`docs/CONTROL-LOOP-LEDGER.md` 2027-01-02合并窗更正 |
| 2027-01-02 候选与方向规则评审+几何硬校验（RFC-243） | **已落地**：共享几何校验接入写库与最终下单，缺字段不拦、EXT不接线，近30天267行回放0拦截，335P/143P；价格口径影子脚本就绪（dry-run零取数零写盘，未装cron未切实时）。MainPID3017642冒烟8/8，4个未平仓一致。**规则审计**：多数候选规则有效，失真在scanner拒绝未分因、DA报价龄/借券门结构性失效、财报Prompt 3日vs硬门24h、gate与adapter置信14处分叉。**回放**：22 DA日648票修正方向语义后方向变化0、仅22票置信与20票gate变化，7笔成交均PASS→WARN无本可避免成交 ⇒ 低优先语义项，不改方向。**待裁**：confidence SSOT、财报口径、报价龄/借券门修或退、实时口径切换。未提交commit | `docs/debates/DEB-20270102-candidate-and-direction-rules.md` §一–§六、`docs/decisions/RFC-243-instruction-geometry-guard.md` |
| 2027-01-02 数据正确性专项（价格基准/DA度量/ET日界） | **已落地**：日K显式 autype/source/as_of/fetched_at，旧条目与降级标UNKNOWN，NONE分离命名空间不主动拉取；IC/Shadow PnL/复盘MTM及多报告跨基输出UNKNOWN（SNDK假收益+87.5%已消除），实时ATR/prev_close/SL-TP未改；仓外DA度量拆分任务成功与有效覆盖、重发不计fresh、as_of带时区、fallback标UNAVAILABLE（212P/1S）；execution_flow按ET日逐行换算。主会话91P+106P，配额探测固定日期夹具超时已改动态9P。MainPID2988363冒烟8/8，4个未平仓一致。**未做**：实时取数口径另批影子、历史账本写库订正、候选/方向规则。未提交commit | `docs/debates/DEB-20270102-data-correctness-entry-chain.md` §一–§四 |
| 2027-01-01 全链路策略与架构评审（多智能体） | **三轮已落地**：①损耗分解报告+组合风险口径（RFC-239）②Kimi复核发现的两个缺陷已修（缓存/明细错位、零名义额除零）并补净额未知行毛额披露(+161.98) ③复盘 ReviewSnapshot 同事务双投影，日报JSON逐键与正文逐字一致 ④报价 QuoteSnapshot 适配器仅接既有双源影子，确认/reprice/退出路径未改。主会话复跑16+193等测试通过，MainPID2965528冒烟8/8，4个未平仓一致。**待裁**：RFC-240 隔夜事件风险×隔夜资格（草案未激活）、SL_INITIAL TCA、反馈环毛净标签；架构项①–③须各自影子流程。**反直觉结论**：DA入场偏移与净bps非单调(r=0.032)，压回计划价不是已证实杠杆；费用9.74bps<MDE38.58。未提交commit | `docs/debates/DEB-20270101-chain-architecture-review.md` §七–§十、RFC-239、RFC-240草案；仅Kimi为独立模型，另两路与主会话同模型 |
| 2027-01-01 链路减法评估（调度重复/影子存储/运行时空转/代码冗余） | **B1/B2/B4/C1/C2 已落地**：对账双跑合一、周报双载体合一、日K错峰（ensure 05:25 保住 replay 依赖）、da-feed 提前至 ET07:30；exit_staging 热文件 131MB→2.34MB 且结算逐字节一致；周报生成前查重、日志状态化、101 行不可达块删除；**C2 七模块归档** `archive/retired_modules_20270101/`（options_selector 因 commit-msg hook 引用跳过），遗产测试已设 collect_ignore 避免污染全仓。MainPID2970992 冒烟8/8，活跃相关68P+配置1P+ops3P，4个未平仓一致。**RFC-240 已结读数**：隔夜池121笔/59日净−9270.25；规则实为「盈利当日落袋、水下才豁免隔夜」，不需新增常驻任务（未装cron）。首个EOD平仓反事实 Δ=−168.09、t=0.06、误杀48.3%；标的/缺口/价格/名义额与净额无稳定关系，事前可识别子集未确认 ⇒ 不改筛选、不改W_WEEK，停止在当前样本挖子集（C14/C17）。**其余未做**：B3 裁停采集、R2 regime、D5 推送旁路、canonical 实际 DELETE 与 DROP INDEX。未提交commit | `docs/debates/DEB-20270101-subtraction-and-duplication-audit.md` §9–§11、`docs/decisions/RFC-240-overnight-event-risk-eligibility-shadow.md` §9；备份 `/tmp/crontab.bak-20270101-subtraction-b1`、`/tmp/exit_staging_shadow.jsonl.bak-20270101-pre-split`；报告 `/tmp/overnight_eligibility_20270101.json` |
| 2027-01-01 智能体框架盘点与清理（已落地） | 用户裁「请执行落地并反馈」后已执行：13 个关闭任务删除（27/27 启用）、ERROR 告警四任务合并为 `*/15 0-8,16-23 * * 1-5`、5 个漂移脚本定向同步（对账测试 3 passed）、18 个无调用方脚本双侧归档（4 个因有测试依赖保留）、两个智能体模型名修复后注册零错误、失效 MCP 与过期定时任务移除、5 个技能失效引用修复＋`playbook-project` 归档、入口文档三处订正＋新建技能索引。**遗留待裁**：Qoder 729 篇自动记忆整体处置、是否立新 OKR、`financial-data-query` 与 `.bashrc` 明文密钥、两组重叠技能合并。未提交、未重启、未改交易链 | `docs/debates/DEB-20270101-agent-framework-inventory-and-cleanup.md` §六执行记录（含回滚方式）、`docs/references/agent-skills-index.md`；备份 `jobs.json.bak-20270101-framework-cleanup` 及各脚本同名备份；合并后 ERROR 告警自然触发窗尚未观察。**当日补修**：合并后系统 crontab 三条兜底仍指旧 job ID 导致同刻双扫，四条 `error_alert_fallback.py` 已统一指向 `9a97c815cf6a`（时间窗不变），台账与线上副本同步，对账测试 3 passed，备份 `/tmp/crontab.bak-20270101-error-alert-merge`，下一自然窗待复核 |
| I4-4R 历史影子/预注册治理 | 实现反例已修并隔离验证，activation 见 A 区；原批是否补记影子/预注册知情破例仍待裁，不伪造事后影子 | `docs/debates/DEB-20261229-layered-architecture-review.md` §16.8、§17 |
| L1/L7 执行权威例外矩阵 | 待裁自动/EXT/manual/HK/reduce-only/probe 的权威与共享不变量；queued-trim 已随 MainPID2512116 激活，不顺手迁移或合并 | `docs/debates/DEB-20261229-layered-architecture-review.md` §16.4、§17.8 |
| D0 治理裁决 | 五槽归属、record-only→真实 canary、死线与授权 framing 仍未裁；自然采样不等于追认，不自动停采/扩样 | `docs/debates/DEB-20261229-layered-architecture-review.md` §7.3、§16.9 |
| V4-R2 capital/drawdown UNKNOWN | 是否 mandatory 新仓 fail-close 另裁；不与 I4-4R kill 修复捆绑，不改闸 | `docs/debates/DEB-20261229-layered-architecture-review.md` §10.7、§16.9 |
| DEB-20261216 后续批次 | 批次 2 多腿账务、真实券商端到端及其余正式尺子切换另批 | `docs/debates/DEB-20261216-end-to-end-control-and-evidence.md` |
| 全链能力/治理审查 A–E | 报告内建议未获整包授权；不继承其他生产任务授权 | `docs/debates/DEB-20261213-ftseek-full-chain-capability-governance-audit.md` |
| 工作环境审查建议 | 权限/Hook、模型目录、Agent/Skills/MCP/记忆/调度/升级改动另裁 | `docs/debates/DEB-20261213-codex-work-environment-capability-audit.md` |
| DEB-20261211 余项 | A1 载体、A2 两批、D3 影子、nightly-1000 P1–P4 均未获实施授权 | `docs/debates/DEB-20261211-update-optimization-closure-review.md` |
| 自动证据工厂批 1a | D1–D9 与 R0–R6 仍待签；D9 暂不执行，不自动改参/转正/结案 | `docs/debates/DEB-20261210-evidence-factory-settlement-discipline.md` |
| RFC-226 冷票日 K 分流 | A/C 取舍、影子阈值、KR4 编额及批 1/批 2 均另裁；不解决当前额度外部约束 | `docs/decisions/RFC-226-cold-ticket-daily-k-diversion-shadow.md` |
| be_half_at_arm_d | 修正后 FAIL 不变；仅复核部分平仓可行性设计，真实出场另裁 | `docs/debates/DEB-20261204-audit-followup-batches.md` |
| RFC-223 Phase 1 候选 | 仅项 3 计量/执行分离、项 4 墓碑宽限、项 5 REAL 新鲜度另批 | `docs/decisions/RFC-223-account-risk-semantics-owner-aware-flat-all.md` |
| GC P4 资源治理 | 仅低峰评估非生产 dev 资源上限/迁出/扩容；不擅杀生产进程 | `docs/archive/handoff-archive-2026-12.md` |
| 减法重设计 runner | C 仅 reliability 子集，due-surface/whitelist/spec 完整性与激活门另批 | `docs/debates/DEB-20261212-simplification-redesign.md` |

### D. 已关闭，不再作为待办继承

- 11 月及 12 月初已关闭项、12-11/12-12 队列清理结果，原文见归档；旧条目不得自动续做。
- RTH fade 已 FAIL 停采，fee_gate_shadow 已 KILLED；数据与历史核算代码留档，生产 fee_gate 不动。
- RFC-232 已实施激活；DA 研报年龄/跨日标注已完成首轮报告。后续如有新行为变更须另批，不占当前执行队列。
- 全链路异常首批闭环：REAL MU 回灌、Playbook FLAT_ALL 持久归属过滤、CB 活性、DA brief、日报净额建议及 REAL 周报开仓判据已修复；实现 244P、REAL 周报25P、棘轮106P，MainPID2480483 冒烟8/8；实现`4ab9c26fa`已进`origin/main`。后续仅自然观察，证据见 `docs/debates/DEB-20261229-full-chain-and-records-review.md`。
- FCX 部分减仓与 RIVN 生产修复已完成，仅保留 B 区自然经济观察。
- 原指令风险冻结实施前预筛为 NO_GO：12-01～24 成交90/可算88，58不变、11合法缩量、19无费用交集需拒单；严格B净增量−$219.9656不优于同规模C−$217.8219，合法缩量11笔亦−$4.9017。不接SIM、不改生产sizing；复跑与边界见 `docs/decisions/RFC-20261228-sim.md` §20。

## 历史归档指针

- 2026-12-24 及以前流水、2026-12-28 精简前现役队列原文：`docs/archive/handoff-archive-2026-12.md`。
- 2026-11-30 及以前流水：`docs/archive/handoff-archive-2026-11.md`；更早见同目录既有归档。

## 2027-01-01 · 【用户批准 RFC-240 下一机械点】EOD 事件×资格只读留痕

- **实施**：新增 ET15:40–15:50 开放 SIM 仓快照，含全量事件 verdict（含 NO_CHANGE）、报价/龄、毛净浮盈、gap q99、EOD 输入与权威豁免器结果；不可复现如实 UNKNOWN。报告优先读取事前快照并过滤晚到标记，历史无快照仍 UNKNOWN。根因订正：121 笔中 107 笔早于事件影子启用；现役 cron 有 ET14:37 事前槽，持续缺口是 NO_CHANGE 不落 pairs，不是单纯调度晚。
- **凭据**：`scripts/overnight_event_eligibility_snapshot.py`、`scripts/overnight_event_eligibility_report.py`、`app/playbook/shadow_registry.py`、对应 2 测试文件、RFC-240 §10；未改交易逻辑/config/DB/cron，未提交。
- **验证**：事件/快照/报告/注册表/EOD 契约定向 **92 passed**；历史报告 `/tmp/overnight_eligibility_rfc240_after.json` 仍 121/59、双覆盖0、INSUFFICIENT；真实 `--dry-run` 非采集窗零写，夹具首行 `/tmp/rfc240_eod_snapshot_fixture.jsonl`。
- **未验证/部署**：未跑全仓 pytest，未安装 cron、未重启、无自然窗样本。建议 cron 见 RFC §10；主会话安装后核下一 ET15:45 行，注册表常驻页面更新可随统一部署重启。

## 2027-01-01 · 【用户批准 C2】7 个零生产消费模块归档

- **实施**：7 个模块以 `git mv` 迁入 `archive/retired_modules_20270101/`，16 个专属用例随档；退役配置锚同步解除。`options_selector` 因活跃 `.git/hooks/commit-msg` 引用跳过，未改 hook。
- **凭据**：归档 README、DEB §11、7 个原测试文件及 `config/unified_config.yaml`；六面审计命令与命中分类见 DEB §11。
- **验证**：归档后定向/配置 14 文件 **142 passed, 1 warning**，日志 `/tmp/ftseek-c2-archive-tests-20270101.log`；`tests/test_ops_scripts_sync.py` 单跑 **3 passed**；25 个 Python 文件 py_compile、旧路径 import 复核与 diff-check 通过。复跑命令见 DEB §11.1。
- **未验证/未做**：未跑全仓 pytest，未重启、未提交，主会话统一部署；其他 agent 的 RFC-240/隔夜事件资格 WIP 未触碰。

## 2027-01-01 · 【用户批准架构问题④】共享 QuoteSnapshot 零决策变更实施

- **实施**：新增纯字典适配器，统一价格、源时戳/收取时戳、秒级报价龄、来源、调用方阈值 stale 与降级原因描述；无 router 持有、取数或新门。仅将既有 entry-confirm 双源影子的 cheap `price/timestamp` 改从快照读取，原 `get_quote`、30s 节流和 ERROR 隔离不变；确认仍走 full-context，auto-execute/exit 未接。
- **凭据**：`app/data/quote_snapshot.py`、`app/playbook/entry_confirm_gate.py`、`tests/test_quote_snapshot.py`；路径对照、字段单位与边界见 `docs/debates/DEB-20270101-chain-architecture-review.md` §九。未改 config/DB/cron/prompt/env。
- **验证**：确认门/影子/reprice/执行循环 **194P**；router/退出缓存 **27P**；6 组影子 JSON 全键黄金对拍及 `_current_quotes` 返回字典一致；py_compile/scoped diff-check 通过。复跑命令见 DEB §九；日志 `/tmp/ftseek-quote-snapshot-entry.log`、`/tmp/ftseek-quote-snapshot-router-exit.log`。首轮 `price=0` 类型边界已由测试抓获并修复。
- **未验证/未做**：未跑全仓 pytest、未重启/部署/commit/push。扩跑未修改的 `test_entry_data_bounded_fetch.py` 单跑 **155P/5F**，`test_large_move_exit_reachability.py` 单跑 **3P/20F**，未顺带修复；无自然窗遥测验证。

## 2027-01-01 · 【用户批准架构问题⑤】复盘 ReviewSnapshot 零输出差实施

- **实施**：当日交易行与全量未平仓改为同一 SQLite 读事务的进程内版本化快照；日报使用原 `tr.*` 投影，Orchestrator 使用原 Playbook JOIN 投影，调度器在日报推送后把同一对象传给 LLM 侧。主库/WAL/journal 指纹与周报查重共用；指纹变化必换版，异常保留原查询回退。
- **凭据**：`app/review/review_snapshot.py`、`daily_review.py`、`review_orchestrator.py`、`app/core/scheduler_triggers.py`、`tests/test_review_snapshot.py`；数据流与边界见 `docs/debates/DEB-20270101-chain-architecture-review.md` §七。未改交易、门限、推送开关、DB schema 或仓外 Hermes。
- **验证**：新契约 4P；联合复盘/渲染/Obsidian/投递回归 **818P/1S**；日报旧路径与快照路径完整 JSON 逐键、正文逐字一致，周报黄金文本/旧指纹一致；`py_compile` 通过。
- **未验证/未做**：未跑全仓 pytest、未重启/部署/自然窗验证、未 commit/push；不改已存日报只补发策略，其他诊断与 RichContext 非当日输入未强行并入快照。

## 2027-01-01 · 【用户「按建议执行落地」】B2 存储减法读取侧与保留能力

- **实施**：canonical 复用既有 retention 入口增加 400 天时间窗（无引用登记可证，NULL 时间保留）；signal_snapshots 新库不再建重复 decision 索引并留显式迁移注释；exit_staging 结算器支持 202611 legacy 归档＋热段，写侧不变。
- **凭据**：`scripts/event_stream_retention.py`、`scripts/exit_staging_shadow_settle.py`、`app/analysis/signal_ic_tracker.py` 及对应 3 个测试文件；设计与边界回写 `docs/debates/DEB-20270101-subtraction-and-duplication-audit.md`「B2 读取侧与保留能力实施记录」。
- **验证**：定向 **26 passed**、指定 `test_ops_scripts_sync.py` **3 passed**、scoped diff-check 通过；分段测试证明拆前后行序列、解析/intake 与完整结算报告逐键一致。
- **未验证/未做**：未部署或重启，未跑全仓 pytest，未执行生产清理/VACUUM/DROP INDEX，未切分/压缩生产 JSONL，未触碰既有 `/tmp` 凭据，未 commit/push；生产操作由主会话另裁执行。

## 2027-01-01 · 【用户「是否可以从根源做合理完善和优化」】prev_close与双缺失根因修复

- **PTEN**：`prev_close_reconcile.py`新增零涨跌幅特例，仅盘前价与最新完成日K一致才采用日K纠偏，价格不同/缺价/旧bar继续conflict；真实回放11.22→11.03、effective_chg_pct−1.69→0.00，原始prev_close_raw保留。
- **GNVR**：新增`_maybe_skip_analysis`，快照与K线双缺失时`ANALYSIS_UNAVAILABLE`并禁止LLM方向/计划，单边可用仍降级；真实回放返回SKIP/UNKNOWN/0，不再无价格锚调LLM。
- **凭据**：`docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §10；仓外`prev_close_reconcile.py`、`pipeline.py`及`test_prev_close_reconcile.py`、`test_analysis_availability.py`。
- **验证**：prev_close/prompt/pipeline/availability联合 **69P**，含零涨跌一致、不同价格冲突、双缺失阻断和单边降级反例；未跑全仓pytest。
- **部署/未验证**：仅仓外DA Skill由cron新进程加载，未改候选阈值/方向/仓位/REAL/实验判据，未重启/下单/提交或推送；下一自然运行绑定实际行为，未回填历史卡。

## 2027-01-01 · 【用户「请核查确认」】年末自然运行与最新异常复核

- **连续通过**：12-29/30/31方向卡100%含source_quality、claim/fresh不变量无违规、事件简报100%注入。12-31 scanner raw98→kept33/scoring33/0 fail/degraded1、channels_error=[]；仓内165P、仓外52P、完整棘轮/锚点135P/5 warnings。
- **R0**：fills3/valid3/geometry3/coverage1.0/provisional0，净RR中位1.4696、realized_R+0.1131、风险$914.071、realized_R<−1=0，费用/几何缺失均0，不使用早期2/2或$435.7995旧口径。
- **残余异常**：PTEN快照prev_close11.22 vs日K11.03偏差1.7226%且pre_change_rate=0；GNVR多源失败/snapshot empty，二者均SKIP/no_instruction无实际坏单。来源重复39、财报渲染20、来源状态18、事件NEEDS_REVIEW6、计划/成交RR差异2仍在。
- **凭据**：`docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §9、`DEB-20261225-stop-loss-and-net-rr-design.md` §11；只读审计`/tmp/ftseek-confirm-20261231.json`及最新服务MainPID2926809。
- **未验证**：全仓pytest未跑；本轮未改代码/config/env/DB、未重启/下单/提交或推送。

## 2027-01-01 · 【用户「检查所有Agent调整优化合理性，commit以及push，合并main主线」】集成审查与隔离验证

- **结论/整改**：对当前分支与工作树统一审查，覆盖 D0 SIM canary、FLAT_ALL 结果真实性、queued trim owner、HK/US kill fail-close、entry-confirm/净额报告、OTC/资金快照、事件影子非交易日降频及治理文档。修复分支既有 4 处 `except:pass/continue` 与 `listing_exchange` 3 处 debug 吞错（仅 warning+exc_info 留痕，控制流不变），补 RFC-233 cron 台账；隔离复跑另发现并修复 3 个 entry-confirm main 测试直读生产库的问题，新增 2 个 D0 排除契约；独立源码审查确认并推动修复 D0 报告 `sqlite3.Row.get` 崩溃，新增真实 SQLite eligible 行契约，限定范围内无其他阻断发现。14 个 `US_TEST` 交易笔记作为测试污染排除，未混入提交。
- **凭据**：暂存集成补丁共 **183 文件**（源码/测试、DEB/RFC、版本化 Obsidian 研究笔记），提交以本交接所在 commit 的 `git show --stat` 可核；未改 `.env`/生产 DB/券商配置，secrets 扫描 0 命中。D0 隔离细节见 `docs/decisions/RFC-20261228-sim.md` §21。
- **验证**：主工作区受影响面 **577P**（`/tmp/ftseek-all-agent-integration-20270101.log`）；HEAD `f35eb298b` 干净 worktree 仅应用暂存补丁后受影响面 **580P**（`/tmp/ftseek-all-agent-isolated-integration-20270101.log`）＋完整棘轮 **51P**（`/tmp/ftseek-all-agent-isolated-ratchet-20270101.log`）＋锚点/归档契约 **40P**（`/tmp/ftseek-all-agent-isolated-anchor-contracts-20270101.log`）。首轮隔离 3F 已修复后复跑至全绿。`py_compile`、undefined-names、stale-index、staged diff-check 全通过；测试框架报告既有豁免的生产 `earnings_calendar` 写入 2 次，未隐瞒。
- **未验证**：未跑全仓 pytest、未做真实券商/REAL 验收，D0 自然分配与经济效果仍待原预注册窗口；未重启主服务，日志卫生改动须下次按需重启后生效。commit/push/main fast-forward 回执以最终命令输出为准。

## 2026-12-29 · 【用户「按照建议执行」】FLAT_ALL 全平结果真实性修复激活

- **已落地并激活**：全平必须同时满足未blocked与position_store已移除；首次拒单、待确认、查询异常或仓位仍在返回False，不设置信号冷却/退出屏障、不让FLAT_ALL锁存。部分平仓路径不变。MainPID **2526072**、17:41:01 CST、NRestarts=0、冒烟8/8、8901 LISTEN；重启后SIM四仓/REAL0与639 BOOKED/981 TERMINAL不变，启动段错误0。
- **凭据**：实现 `app/pipeline/position_monitor.py` + 新 `tests/test_position_close_result_truth.py`；记录 `docs/debates/DEB-20261229-entry-exit-instruction-logic-audit.md` §13、handoff A区与本条。未改peak/3%/owner/SL/TP/confidence/REAL，未commit/push。
- **验证**：工作树邻近78P；HEAD `fbaa61af0`+补丁隔离80P `/tmp/ftseek-flat-all-close-truth-head-targeted.log`、隔离棘轮51P/4 warnings `/tmp/ftseek-flat-all-close-truth-head-ratchet.log`；WIP棘轮 `/tmp/ftseek-flat-all-close-truth-wip-ratchet.log`；py_compile/undefined-names/diff-check `/tmp/ftseek-flat-all-close-truth-final-diffcheck.log`；重启冒烟 `/tmp/ftseek-flat-all-close-truth-restart-smoke.log`。
- **未验证**：真实券商首次拒单自然事件未发生；未跑全仓pytest、未做REAL订单。既有pdt_guard测试写生产库豁免触发2次已披露；Q1权限/peak与Q3–Q10均另批，不自动推进。

## 2026-12-29 · 【用户「请复查…给出你的建议」】入出场/指令链审计独立复核

- **结论**：FLAT_ALL保留最高安全优先级，但原文多处需纠偏。首次拒单→position_monitor忽略返回→假True→1800s锁存为最直接工程修复候选；owner对陈旧行与成交→补录空窗的静态覆盖均可确认，待自然事件。peak/3%不先重置，先裁活动状态与新开仓/owner权限并补circuit map。
- **主要纠偏**：推送为修复前0/7、修复后2/2，不是当前2/9；R0 fills=2116–2119，coverage.75因COIN费用未知而非EXT缺卡；confidence中性有明确设计/C12，关闭Q5；ok_dimensions需版本化count/bitmask契约，effective_ok不得接门；BWXT低ATR与no_trigger可同时为真；RR触达不能由exit_price越过TP推断。
- **凭据**：`docs/debates/DEB-20261229-entry-exit-instruction-logic-audit.md` §12 与本交接，共2文档；R0复跑 `/tmp/ftseek-entry-exit-audit-r0-20261228.json`。未改代码/config/DB/cron/prompt/env，未重启/下单/推送/commit/push。
- **验证**：R0复跑命令见DEB §12.3；完整棘轮/治理束日志 `/tmp/ftseek-entry-exit-independent-review-ratchet.log`，文档diff-check `/tmp/ftseek-entry-exit-independent-review-diffcheck.log`。
- **未验证**：未做FLAT_ALL故障注入、未跑全仓pytest、未复核10-27 peak原始九快照或逐笔9/9归属；重启后无自然FLAT_ALL样本。建议不构成实施授权。

## 2026-12-29 · 【用户「同意执行」】原指令风险冻结预筛否决 / 未接生产

- **结论**：第一批仅核风险冻结，严格执行前预筛为 **NO_GO / NOT_PROMOTE**。88笔可算中58不变、11合法缩量、19无费用交集需拒单；B净增量−$219.9656，不优于同规模C−$217.8219；11笔合法缩量亦−$4.9017。未改生产sizing、未开SIM canary、未新增指标或实验，不同时动选股/退出/止盈止损/REAL。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §20、`handoff.md` D区与本条，共2文档；复跑脚本 `/tmp/ftseek_risk_freeze_preflight_20261229.py`、输出 `/tmp/ftseek-risk-freeze-preflight-20261229.json`。SQLite mode=ro钉住 `data/ftseek_us.db`，未改代码/config/DB/cron/prompt/env，未重启/下单/推送/commit/push。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -I /tmp/ftseek_risk_freeze_preflight_20261229.py` → fills90/evaluable88/unchanged58/feasible11/no_intersection19、B<0、合法缩量<0、B≤C机器断言全过；完整棘轮/治理束日志 `/tmp/ftseek-risk-freeze-nogo-ratchet.log`，文档diff-check `/tmp/ftseek-risk-freeze-nogo-diffcheck.log`。
- **未验证**：未做连续L1、队列/部分成交或数量变化后的退出路径回放；未跑全仓pytest、真实SIM或REAL。历史代理足以否决本候选，不外推所有未来费用制度。

## 2026-12-29 · 【用户「这个我觉得只是增加了一个评测维度，现有项目中是否有类似的评测和对比内容？」】AMR 优先级纠偏

- **结论**：质疑成立；现有全DA固定窗、成交scorecard、方向反事实、量能/订单流与横截面选择研究均与AMR预筛重叠，AMR公式及配对框架也已在12-28 DEB/RFC。撤回“AMR-only唯一优先机械点”，降级为B3可选补实验，不单独开发新评测维度。只有未来成为预注册换序规则并证明相对B0可执行净增量才是策略候选，当前无此证据。
- **凭据**：`docs/debates/DEB-20261229-ftseek-alpha-enhancement-v1.md` §16.6、本交接；仅2文档累积改动，无代码/config/DB/cron/prompt/env或交易行为变化。
- **验证**：沿用本轮完整棘轮/治理 **51P/4 warnings** `/tmp/ftseek-alpha-v1-independent-review-ratchet.log`；文档diff-check `/tmp/ftseek-alpha-v1-independent-review-diffcheck.log`。
- **未验证**：无新AMR回放或收益结论；未跑全仓pytest、HEAD隔离或生产实验，未重启/下单/推送/commit/push。

## 2026-12-29 · 【用户「请分析文档…确认有哪些值得优化落地和调整」】Alpha V1 独立复核

- **结论**：采纳全候选、固定60m、同批对照、净成本与严格 OOS 尺子，不整包重复实施。下一唯一推荐离线点为 AMR-only 的真实 DA budget-cut 配对预筛，先过 map_version、行业ETF同步bar与报价覆盖门；MRA/PIE/CSP/EV 模型不并行。D0 已是真实 SIM canary，四阶段/RFC-188/固定TP不重复开发；风险冻结仓位留作另一独立离线变量。
- **关键边界**：DA 1h 全宇宙等权超额代理 n789/52日/+2.46bps/日簇t0.26，仅支持 UNPROVEN；18批/37 cut 是 DA 深析名额竞争，不等于资金竞争。历史缺连续双边报价与行业ETF同步分钟数据，OHLC 只能标代理，不能给可成交或生产 PASS。未新增现役执行项或 SIM/REAL 授权。
- **凭据**：`docs/debates/DEB-20261229-ftseek-alpha-enhancement-v1.md` §16 与本交接，共2文档；B0/B2只读复算、`data/selection_ic_latest.json`、D0与entry-confirm自然产物、RFC-20261228 §13.5。未改代码/config/DB/cron/prompt/env，未重启/下单/推送/commit/push。
- **验证**：完整棘轮/治理束 **51 passed / 4 warnings**，日志 `/tmp/ftseek-alpha-v1-independent-review-ratchet.log`；scoped `git diff --check` 与新DEB no-index whitespace检查 `/tmp/ftseek-alpha-v1-independent-review-diffcheck.log`。
- **未验证**：未跑全仓pytest、HEAD隔离或新AMR经济回放；未逐笔重建AMZN/META/AVGO订单链，未核外部实时行情、行业ETF历史可补性和当前券商可借；没有任何候选收益改善已获证。

## 2026-12-29 · 【用户「允许」】安全收敛实施批 2 激活回执

- **已激活**：执行项目规定重启命令成功，MainPID **2512116**、15:35:42 CST、NRestarts=0；启动冒烟 **8/8 exit=0**。重启后 SIM 4仓/REAL 0、639 BOOKED/981 TERMINAL、exit_ledger 两表0均不变，8901 LISTEN，启动时段错误匹配0。
- **凭据**：`docs/debates/DEB-20261229-layered-architecture-review.md` §17.8、`handoff.md` 顶部；本回执仅改上述2文档，未 commit/push，未改其他代码/config/cron/DB/prompt/env。
- **验证**：`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` → `/tmp/ftseek-i4-4r-optimization-restart-smoke.log`；重启后 systemctl/SQLite mode=ro/ss/启动日志只读复核；最终文档 diff-check `/tmp/ftseek-i4-4r-optimization-final-diffcheck.log`。
- **未验证**：真实券商、自然/故障注入窗、全仓 pytest、HEAD 隔离复跑与经济验收未做；V8-1/V8-5 仅部署验收闭合，自然/真实券商验收 OPEN。scripts-only 报告下一自然 tick 待验。

## 2026-12-29 · 【用户「请合理优化落地」】安全收敛实施批 2 / 激活阻断

- **已落地**：US/HK 最终提交前以刷新后的 broker 持仓证明纯减仓，flat/超平/翻向不再借标签绕过 kill；正数 SHORT 可正常回补。position_sync queued+periodic trims 在下单前重核 Playbook/MANUAL/明确 legacy，unknown/config 失败全取消。sim_expansion rejected 改为 N/A，daily 四路径 alias 拒绝。AGENT 冒烟/旁路硬编码计数去漂移。
- **边界**：不改信号、阈值、仓位、退出参数、实验分配或正式 verdict；未改 config/cron/DB/prompt/env，未 REAL 自动交易、commit/push。首轮4项测试失败与独立复审4项边界问题均修复后复验，未跳过。
- **凭据**：`docs/debates/DEB-20261229-layered-architecture-review.md` §17；本批 6 个实现文件 + 5 个测试文件 + AGENT/DEB/handoff 共 14 文件。冻结 snapshot 隔离产物 `/tmp/ftseek-sim-expansion-optimized-20261228.{json,md}`：coverage4/6=0.666667、rejected null、净额+$35.94不变。未 commit/push。
- **验证**：`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/web_dashboard/test_i4_4r_kill_failclose.py tests/web_dashboard/test_i4_4r_final_submit.py tests/web_dashboard/test_write_path_gates.py tests/web_dashboard/test_trade_ui_gates_contract.py tests/web_dashboard/test_manual_order_p0_contracts.py tests/test_position_sync_trim_ownership.py tests/test_sim_expansion_report.py tests/execution/test_kill_switch_state.py tests/execution/test_kill_switch_failclose.py tests/execution/test_auto_gate_failclose.py` → **97P**（`/tmp/ftseek-i4-4r-optimization-targeted.log`）；邻近 **170P**（`/tmp/ftseek-i4-4r-optimization-neighbors.log`）；完整棘轮/根目录 **51P/4 warnings**（`/tmp/ftseek-i4-4r-optimization-ratchet.log`）；py_compile、undefined-names、最终 diff-check（`/tmp/ftseek-i4-4r-optimization-final-diffcheck.log`）。
- **激活阻断**：重启前 SIM 4仓/REAL 0、639 BOOKED/981 TERMINAL、exit_ledger 0，其他 playbook WIP 已在 MainPID2496157 内。`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` 被 Auto Mode classifier 拦截，**未执行重启或冒烟，未换方式绕过**。app 修复待激活；scripts-only 待下一自然 tick。
- **未验证**：全仓 pytest、HEAD 隔离复跑、真实券商、主服务激活/自然 tick/经济验收未做；V8-1/V8-5 部署与自然验收 OPEN。L1/L7、D0、V4-R2 继续待裁。

## 2026-12-29 · 【用户「请复查codex对系统进行的核查分析」】分层评审独立复核

- **结论**：Codex 的证据分层与 V13-1 因 S3 不可分离而停止降级成立，但 I4-4R 实现被静态反证：HK UNKNOWN 误拦 SELL、US manual 通用路由可用 action+direction 标签绕过 kill；position_sync queued trims 最终执行前无 owner 复核。V8-1 回到 IMPLEMENTATION_OPEN；L1/L7 唯一执行权威与已证实 direct-broker 路径须重裁。entry-confirm 正式产物为 INSUFFICIENT（coverage_ok=false），顶部 OBSERVE 已纠偏；D0/V4-R2 补入 C 区。
- **边界**：只读源码/测试/自然产物/冻结审计 JSON/治理文档；仅改 DEB 与 handoff，未改生产代码/config/cron/DB/prompt/env，未重启/交易/推送/退役/commit/push。P1 的 S4 收窄为精确字段缺口；新增 daily alias 与 rejected N/A 混零，不自动实施。
- **凭据**：`docs/debates/DEB-20261229-layered-architecture-review.md` §16、`handoff.md` 顶部 A/B/C；本批文档 2 文件，复核前 DEB sha256 `f3199975c7b4f8e6beeaf3442fc7cdfe1a780263313808a92d54b2d8a0fe6056`。未 commit/push。
- **验证**：`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_hermes_runbook_pointers.py tests/test_except_pass_ratchet.py tests/test_hardcoded_utc4_ratchet.py tests/test_naive_datetime_now_ratchet.py tests/test_pipeline_size_ratchet.py tests/test_w2_field_cardinality_ratchet.py tests/test_w456_log_hygiene_ratchet.py` → 日志 `/tmp/ftseek-layered-independent-review-ratchet.log`；`git diff --check -- handoff.md` 与 DEB no-index 空白检查 → `/tmp/ftseek-layered-independent-review-diffcheck.log`。
- **未验证**：未跑全仓 pytest、生产 CLI、运行时/自然/故障注入或真实券商验收；position_sync/probe 仅静态可达，不宣称真实误单；HEAD 隔离复跑未做。V8-1/V8-5/V8-9/V12/V13 与整体实证不关闭，生产修复与激活待用户裁决。

## 2026-12-29 · 【用户「继续」】P1-A1 V13-1 源码语义确认 / 首选零差微批降级

- **结论**：V13-1 `CONFIRMED_NOT_SEPARABLE / DOWNGRADE_TO_P1_A2`；G13-2 `FAIL/DOWNGRADE`；`P1-A1-SIM-EXPANSION-PERF-ONLY` 停止。`sim_expansion_report.v1` 的 `summarize()` 混合 assignment/coverage/经济表现，`known_net_coverage` 分母含 rejected/pending；era/A9 进 trade load SQL 会改 linkage/scope，只过滤经济子集会破坏 coverage/reconcile。自然产物缺显式 `closed_n/unknown_net_assignment_count/fee_basis`，新增披露=输出变更⇒P1-A2。
- **边界**：只读源码/测试合同/自然产物/冻结 snapshot/crontab；未 import 候选、未运行候选 CLI、未改 app/scripts/config/cron/生产 DB/prompt/env；未重启/测试/交易/推送/退役/commit/push。既有 app/scripts WIP 精确 14 行保留。历史参数可达 pre-era/A9，但历史业务差 `NOT_MEASURED`，不标全局零差。实施准入 **NOT_GRANTED**。
- **凭据**：DEB §15；`data/audits/p1_v13_1_20261229/{source_confirmation,parameter_surface,disclosure_gap,artifact_integrity}.json`；生成脚本 `/tmp/ftseek_p1_v13_1_source_confirmation.py`，复核脚本 `/tmp/ftseek-p1-v13-1-verify.py`。候选 hash `8a73e71fbd04…`；12-28 JSON `f6ca72d936db…`，latest 与 dated hash 相同；SIM snapshot `81a8bc7c6907…`。未 commit/push。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek_p1_v13_1_source_confirmation.py` → `/tmp/ftseek-p1-v13-1-selection.log`：`P1_V13_1_SELECTION_OK`、WIP 14、candidate/natural hash OK。`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek-p1-v13-1-verify.py` → `/tmp/ftseek-p1-v13-1-verify.log`：JSON 4、artifact integrity、WIP exact 14、candidate/snapshot/natural hash、disclosure scan、frozen parameter counts、DEB/handoff anchors、handoff diff-check、DEB no-index whitespace rc=1 空输出均 OK，末尾 `P1_V13_1_VERIFY_OK`。
- **未验证**：G13-3…G13-10 `NOT_EXECUTED`；G12-2…G12-7 `NOT_EXECUTED`；未跑测试/服务/自然窗/经济验收；历史业务差未测量；68 个未映射候选与部分正式 artifact 身份缺口未闭；V13、V12、V8-3 与整体实证 **NOT_CLOSED**。待用户确认 V13-1 降级，并选择下一机械点：A=V13-2 只读确认 fallback `post_market_audit.py`；B=P1-A2 设计处理 `sim_expansion_report` 混合分母/披露缺口。不自动第二点。

## 2026-12-29 · 【用户「继续」】P1-A1 零差候选选择 / parity 门设计落档

- **已落档**：DEB §13.8 记录用户确认 P1-A0；§14 落 P1-A1 设计：scripts-only 条件候选排序、G13-1–G13-10 parity 门、未来窗口陷阱、生产披露既有性规则、混合分母 rule、合成/参数矩阵、单文件回滚与停层纪律。首选 `sim_expansion_report.py` 表现分离条件点；fallback `post_market_audit.py` performance views；`entry_window_cohort.py` 后置；`weekly_trade_summary.py` 因 gross fallback 非简单零差。
- **边界**：仅设计＋隔离审计产物；未打开实现源码语义；未改 `app/`/`scripts/`/config/cron/生产 DB/prompt/env；未重启/测试/交易/推送/退役/commit/push。既有 `app/`+`scripts/` WIP 精确 14 行保留，不提交不上线。实施准入 **NOT_GRANTED**。
- **凭据**：DEB §14；`data/audits/p1_a1_20261229/{selection_manifest,candidate_shortlist,parity_gate_design,artifact_integrity}.json`；生成脚本 `/tmp/ftseek_p1_a1_design_selection.py`，复核脚本 `/tmp/ftseek-p1-a1-design-verify.py`。候选 hash：sim_expansion `8a73e71fbd04…`、post_market `d173db5d12d9…`、entry_window `6e64151dc140…`、weekly `f3f16fcd8601…`；sim_expansion 12-28 JSON `f6ca72d936db…`，latest 与 dated hash 相同。未 commit/push。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek_p1_a1_design_selection.py` → `/tmp/ftseek-p1-a1-design-selection.log`：`P1_A1_SELECTION_OK`、WIP 14、candidate hash 4、sim artifact hash OK，rc=0。`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek-p1-a1-design-verify.py` → `/tmp/ftseek-p1-a1-design-verify.log`：JSON 4、artifact integrity 3、WIP exact 14、candidate hash 4、snapshot hash 2、sim hash、DB descriptive、design status、doc anchors、handoff diff-check、DEB no-index whitespace rc=1 空输出均 OK。A0 身份复核 `/tmp/ftseek-p1-a0-identity-recheck-20261229.log` 末尾 `P1_A0_VERIFY_OK`。工具性修正：设计脚本读取 A0 键 `a10_closed_excl_a9`，不改生产。
- **未验证**：V13-1–V13-6 `OPEN`；G13-2–G13-10 `NOT_EXECUTED`；G12-2–G12-7 `NOT_EXECUTED`；未跑测试/服务/自然窗/经济验收；68 个未映射候选与部分正式 artifact 身份缺口未闭；V12、V8-3 与整体实证 **NOT_CLOSED**。下一步须用户确认 P1-A1 设计，并另行授权 V13 只读源码确认与首个 scripts-only 零差微批；任一门失败停/降级，不自动第二点。

## 2026-12-29 · 【用户「继续」】P1-A0 只读 golden baseline / 分类台账

- **已执行**：按 §12.10 确认点进入 P1-A0；冻结 SIM/LIVE 只读 snapshot、canonical/db_utils/旧 census hash、自然与正式源 artifact 身份；刷新静态 census 与 18 簇分类台账。SIM A10 剔 A9 closed1084/known1075/unknown9/coverage99.17%/known net −$4280.2767；unknown 9 行 external_close gross +$161.98。LIVE closed17/known4/unknown13，unknown gross +$384.07。entry-confirm 仍 INSUFFICIENT，da-frequency TOO_EARLY，exit_scorecard 身份冻结；不改 verdict。
- **边界**：只读取证 + 隔离落档；未改 app/scripts/config/cron/生产 DB/prompt/env，未重启/测试/交易/推送/退役；未执行 parity/diff 迁移。既有 app/scripts WIP 保留，不提交不上线。
- **凭据**：DEB §13；`data/audits/p1_a0_20261229/{manifest,census_refresh,db_baseline,classification_ledger,artifact_integrity,formal_artifact_identity}.json` 与 SIM/LIVE snapshot；生成脚本 `/tmp/ftseek_p1_a0_readonly_baseline.py`，复核脚本 `/tmp/ftseek-p1-a0-verify.py`。未 commit/push。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 python3 /tmp/ftseek-p1-a0-verify.py` → `/tmp/ftseek-p1-a0-verify.log`：JSON 6/6、WIP exact 14、candidate hash 119、snapshot/formal hash、DB baseline 内部一致、artifact integrity 11、scoped diff-check 均 OK；初次日志的路径拼接/porcelain 前导空格工具性失败已修正并落 DEB §13.7。
- **未验证**：未跑测试/服务/自然窗/经济验收；未做 G12-2–G12-7 回放；68 个未映射候选与部分正式 artifact 身份缺口未闭；V12-1–V12-10、V8-3 与整体实证 **NOT_CLOSED**；P1-A1 实施未授权。

## 2026-12-29 · 【用户「是」】P1-A 净额残余消费方分类 / golden replay 设计落档

- **已落档**：P1-A 设计评审写入 DEB §12；唯一净额语义权威仍为 `app/review/net_basis.resolve_net_pnl`；否决 A2 缺列毛额回退与费用补零；落档七类消费方 taxonomy、golden baseline/parity/diff/formal-shadow/risk/frozen 回放门与 P1-A0–A3 微批。
- **边界**：仅设计，不重复创建 net_basis；不改代码/config/cron/DB/prompt/env，不重启/交易/推送/退役/发布；不切正式 verdict 源、不改阈值/四锁/仓位/退出参数/实验分配、不改风险闸、不重写冻结历史。P1-B push 旁路与 P1-C test DB 隔离保持排队。
- **凭据**：`docs/debates/DEB-20261229-layered-architecture-review.md` §12 + 本交接；本轮仅文档改动，DEB 当前为未跟踪新文件，handoff 保留前批既有回执；未 commit/push。
- **验证**：治理文档锚点核对；`git diff --check -- handoff.md` 无输出；`git diff --no-index --check /dev/null docs/debates/DEB-20261229-layered-architecture-review.md` 无 whitespace 输出（no-index rc=1 仅表示有差异）；锚点 DEB §12 L2201、handoff L21/L86。
- **未验证**：未打开实现源码、未跑测试、未查运行 DB、未触服务/自然窗/经济验收；V12-1–V12-10、V8-3 与整体实证 **NOT_CLOSED**；不自动实施。

## 2026-12-29 · 【用户「授权」】I4-4R SIM-first 收敛批 1 激活回执

- **已激活**：manual/HK 新仓 kill ACTIVE/UNKNOWN/读异常 fail-close；退出/减仓不因 kill 读不确定被阻；HK kill 检查先于普通 `HK_PLACE` env 闸。F03 pre-commit 假绿/自动 stage WIP 修复；AGENT 白名单摘要纠偏；新增 7 例隔离契约测试。
- **边界**：SIM-first 安全收敛；不改阈值/四锁/仓位/退出参数/实验分配，不 REAL 自动交易、不推送、不退役、不合并六日亏、不 owner-aware 自动全平、不追认 D0/证据工厂。其他 agent WIP 重启前已在进程内，本次保留 worktree，不声称本批新激活它们。
- **凭据**：`docs/debates/DEB-20261229-layered-architecture-review.md` §11；本批 2 个 app 文件 + 1 个新测试 + AGENT/handoff/DEB；`.git/hooks/pre-commit` 本地 hook（sha256 `aa25381f68da40a13d8b56377fb9cf0eee03ad6de55c9992a557c80a2a120448`）。未 commit/push。
- **验证**：定向 **56 passed**（`/tmp/ftseek-i4-4r-20261229-verify.log`），治理指针 **7 passed**；`systemctl restart ftseek-us` rc=0，MainPID **2496157**、12:31:04 CST、NRestarts=0；启动冒烟 **8/8 exit=0**（`/tmp/ftseek-i4-4r-20261229-restart-smoke.log`）。重启后只读：SIM 4 未平 CAT/PDD/AAPL/COIN、REAL 0；playbook_exits 639 BOOKED/981 TERMINAL 无在途；exit_ledger 空；8901 LISTEN；启动段后 248 行零 Traceback/ImportError/ModuleNotFoundError/CRITICAL/ERROR（`/tmp/ftseek-i4-4r-20261229-postrestart-verify.log`）。
- **未验证**：全仓 pytest、自然/故障注入窗、真实券商 E2E、手动 REAL 实证、经济验收未验；V8-1 与整体实证 **NOT_CLOSED**。下一 P1 净额口径/push 旁路/test 隔离另批，不自动实施。

## 2026-12-29 · 【用户「请核查」】12-28自然产物独立验收与残余异常

- **通过**：仓内165P、仓外52P、完整棘轮/锚点135P/5 warnings。12-28 scanner health raw40→kept22/scoring22/0 fail，channels_error=[]、degraded7单列；19/19 source_quality且计数不变量通过；19/19事件简报注入且latest=12-28；FDA文件无普通获批；审计summary=OK，可执行7张、半导体3/7=42.86%。
- **R0**：fills4/valid3/geometry4/coverage.75/provisional1，净RR中位1.5006、realized_R+0.0356、风险$834.669、realized_R<−1=0，费用未知1单列，早期2/2口径不引用。
- **残余异常**：7可执行分析→6指令，但NVDA为`_signal_gate=BLOCK`不是漏单；degraded7、计划/成交RR差异4、source duplicate21、earnings render gap19、source status gap19、事件NEEDS_REVIEW4仍在。12-28文件后仍有evidence/audit修复，下一自然运行须绑定当前文件身份。
- **凭据**：`docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §8、`DEB-20261225-stop-loss-and-net-rr-design.md` §10；只读审计`/tmp/ftseek-independent-check-20261228.json`、12-28 pipeline/checkpoint/DB及当前服务MainPID2480483。
- **未验证**：下一自然运行与全仓pytest未验；本轮未改代码/config/env/DB、未重启/下单/提交或推送。

## 2026-12-29 · 【用户「完成修复闭环」】全链异常首批修复与激活

- **已闭环**：REAL MU 按可信快照回灌为 LONG10@958.5/synced；旧组合止损按持久归属排除已平 Playbook 仓；CB 表以 triggered/computed_at 表达活性且经济汇总不变；DA 供给跳过分支恢复6条真实 brief；日报负收益改为先查亏损；REAL 周报不再把有 exit_time 的坏行算未平仓。两笔费用未知继续36/38披露，历史坏行不删改。
- **凭据**：实现`app/risk/position_exit_monitor.py`、`app/web_dashboard/live_ledger.py`、`app/playbook/pipeline_parts/{generation_flow,signal_context_store}.py`、`app/core/scheduler_triggers.py`、`scripts/{intraday_loss_breaker_shadow,data_freshness_watchdog,live_weekly_review}.py`及专属测试；备份`/tmp/ftseek_us_live.pre_reconcile_20261229.db`、`/tmp/ftseek_us.pre_cb_reconcile_20261229.db`；主记录`docs/debates/DEB-20261229-full-chain-and-records-review.md` §6–7。
- **验证**：联合244P、REAL周报25P、完整棘轮106P，py_compile/bash-n/undefined-names/diff-check通过。MainPID**2480483**、启动冒烟**8/8**、Dashboard 8901 LISTEN、启动err0；四笔SIM未平与639/981出场账本不变，CB findings空，`flat_all_close_calls=[]`。
- **部署/未验证**：其他Agent WIP临时stash后已恢复；实现`4ab9c26fa`已push并fast-forward合入`origin/main`，本回执文档另行提交；未真推/下单、未跑全仓pytest。第二次REAL幂等写复跑被Auto Mode拦截，未重试，随后只读核验。下一自然DA/周报/退出事件继续观察，不伪造经济PASS。

## 2026-12-29 · 【用户「请复查全链路和记录是否符合预期，是否正常」】全链只读复核补充

- **结论**：不能简单判全链路正常。服务、投递与 SIM 出场账本大体正常；REAL 持仓快照与账本脱节、CB 表停更、日报残留套话需整改。MU FLAT_ALL 竞态与上一条全链复查一致，broker0 阻止重复卖出，但状态异常存在。
- **正常面**：自然日报/周报文件 hash 与回执一致，周报真实【订正版】；IC/标的表现无独立自推，Hermes failed/unknown/pending=0；DA scanner attempted=succeeded=22、source_quality OK；R0 valid3/4、费用未知1；factor 三 horizon 层已更新；639/639 BOOKED、981/981 TERMINAL，SIM 四仓与 reconcile ok。
- **异常面**：REAL 最新快照 US.MU LONG10 vs open_positions size=0/pending_sync，另有两条6月 NVDA/AAPL 坏行；CB 两表止12-07而 latest12-29刷新；38笔中2笔费用未知仅36可核；自然日报合计已实现-$8.79仍写“执行正常”。当日3错误+385警告，I4=8/I13=2/W1×2/W7=10多项有历史登记。
- **凭据**：新增`docs/debates/DEB-20261229-full-chain-and-records-review.md`；DA只读回放`/tmp/ftseek-fullchain-20261228-da-audit.json`；日志`logs/ftseek_us.log-20261229:4214-4233`、`:12302-12303`，REAL `live_position_snapshots/open_positions/trade_records`只读SQL。
- **未验证**：未调用券商/模型、未改代码/config/DB/cron、未重启/真推/下单、未跑全仓pytest。REAL MU仅为12-28 09:10Z快照，不外推当前实时仓位；其他Agent未提交exit WIP不在本次结论范围，本记录不授权自动修REAL或删历史行。

## 2026-12-29 · 【用户「美股已经完成交易，请复查确认链路是否合理正常」】全链复查

- **结论**：真实订单、平仓、恢复对账均闭合，D0 在线但 0 命中，无 REAL 自动交易。服务 active/running、NRestarts=0，Dashboard 8901 LISTEN，D0 配置 true/50/patient=true，哈希 exit-edda2b325231。新记录至 #2119，已平 4 笔净 +$35.94；outbox 未结 0、exit_intents 639 BOOKED、exit_legs 981 TERMINAL、未结算 0。
- **D0 正常未触发**：ORCL 60m MFE 0.5672%、COIN 0.3393% 均高于 0.15%，META/MU 提前保本退出；最新 D0 报告 eligible=0/INSUFFICIENT，未强行造样。
- **唯一异常面**：MU 已被 Playbook 平仓后，旧 PositionMonitor 以账户 drawdown 3.22% 触发 FLAT_ALL，并读到内存 SHORT vs Broker LONG；broker 零持仓检查阻止重复卖出，Ghost 清理后一致。属共享退出层陈旧状态竞态，不是实际方向错单，但仍需治理告警时序，未宣称零异常。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §18.6、`data/shadow/d0_first_day_recovery_latest.json`、`/tmp/d0-first-day-recovery-20261229-review.json`、日志 `logs/ftseek_us.log-20261229:4224-4246`。当前 SIM 未平 CAT/PDD/AAPL/COIN，另有既有 MANUAL NVDA/AAPL。
- **验证**：最终部署回归 **313 passed / 5 warnings**；本次复查只读 DB/日志/配置/systemd，D0 报告自然刷新；未跑新一轮全仓 pytest。
- **下一机械点**：继续等自然 D0-eligible tick，验分配/patient/旧实验排除；观察 FLAT_ALL 陈旧状态告警是否重现。无新增经济 PASS，未改代码、配置、DB、cron，未重启、下单或推送。

## 2026-12-28 · 【用户「按照顺序执行修复」】来源质量与事件契约分层修复

- **已落地**：真实 collector 故障不再冒充 EMPTY；评分输入故障单列 degraded；EVENT/TECHNICAL 与零 claim 分类纠正；审计坏卡不崩溃、版本/重跑身份显式 UNVERIFIED；主分析畸形 fail-closed、挑战者异常降级；retry-invalid 支持损坏/hash 异常 artifact；FDA 行业词误判收窄；R0 fill/outcome 净额同源。未改候选阈值、方向、仓位、REAL、退出参数或实验分配。
- **凭据**：本批触及主仓5实现文件、5测试文件、2份DEB及本交接；仓外 Skill 4实现文件、4测试文件，均保留同文件既有WIP。主记录 `docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §7.7、R0记录 `DEB-20261225-stop-loss-and-net-rr-design.md` §9；文件身份 `/tmp/ftseek-repair-sha256.txt`；未提交、未push。
- **验证**：主仓联合束 **159 passed**；仓外完整套件 **198 passed / 1 skipped**；完整棘轮/根目录治理 **51 passed / 4 warnings**；py_compile、undefined-name、scoped diff-check通过。12-24旧checkpoint只读回放 `artifact=OK / UNAVAILABLE=24`，R0 `valid_n=1 / coverage=0.5 / provisional_n=1 / risk=$309.7845`；产物 `/tmp/ftseek-repair-audit-20261224.json`、日志 `/tmp/ftseek-repair-audit-20261224.log`；12-28复核产物 `/tmp/ftseek-repair-audit-20261228.json`。
- **部署回执**：主仓实现 `f91ad20fa`；其余 app/scripts/config WIP 临时 stash 后，22:18:11 CST 重启，MainPID **2405442**、NRestarts=0，启动冒烟 **8/8通过**，8901 LISTEN、启动日志零Traceback/CRITICAL/ERROR。重启前核 CAT/AVGO/PDD/MSFT/AAPL 五笔未平及633 BOOKED/972 TERMINAL，重启后不变；其他WIP已恢复。仓外cron激活另验。
- **未执行/未验证**：未跑主仓全量pytest。12-28自然产物21:26 CST落盘后，最终审计器复核 `artifact=OK`、19卡无新契约错误，scanner `degraded=7`；但生成进程结束后仍有evidence/audit修复，不据此宣称全部修复已激活，待下一自然运行绑定文件身份。未重跑生产DA、下单、推送或生产回填。

## 2026-12-28 · 【用户「claude code已更新优化落地，请复查」】D0 真实 SIM canary 独立复查

- **结论**：D0 实施代码/隔离/部署**复核通过**；0 样本 INSUFFICIENT 属预期（盘前未开盘）；entry-confirm 跨实验影响实证为零。治理缺口 A 回执/B 五槽/D 设计转向/E 授权 framing 已 surface 待用户裁，不阻塞自然采样。
- **复核命中**：资格门+确定性 50/50+幂等+无订单调用；治疗→patient arm/对照→W_WEEK；RFC-225 硬跳过；settle/audit/基数/registry 隔离缝。D0+patient **58 passed** 复跑、邻近 8 文件束 **278 passed**。部署 PID **2378983**（18:30:42 CST，NRestarts=0），冒烟 8 实质 ✓（唯一 [!]=新鲜度守卫对既有重启，非缺陷），0 Traceback，3 仓均多日非首日。
- **跨实验零影响实证**：entry-confirm 新旧输出递归 diff 仅 3 叶（generated_at+两处 D0=0 纯遥测），verdict=OBSERVE、样本门、两臂经济逐叶一致；EXT_X1 新排除冗余（窗内 6 笔均 gate_mode=research_momentum 既有排除，EXT-* decision_id 不 join DA 队列）。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §19、`docs/debates/DEB-20261228-sim-payoff-and-plan-drift.md` §11；`/tmp/d0-report-review2.json`、`/tmp/d0-review-smoke.log`、`/tmp/entry-confirm-forward-d0-filter-check.json` vs `data/shadow/entry_confirm_forward_latest.json`。
- **验证**：58 passed 复跑（19:31）；递归逐叶 diff；EXT_X1 6 笔 metadata 直查（mode=ro）；systemctl PID/时间戳；重启后日志 0 Traceback/0 ERROR；D0 报告复跑 0 assignment INSUFFICIENT。
- **未执行/未验证**：自然 D0 分配与经济结果（0 样本，待今晚 22:30 CST 开盘后自然 tick）；全仓 pytest；实现者 §18.5 正式部署回执仍欠；五槽归属/设计转向确认未裁。复查未重启/下单/推送/commit，未改生产代码/config/db/cron。

## 2026-12-28 · 【用户「继续执行」】B2 离线四阶段价值审计

- **已落地**：新增 `scripts/deb20261228_opportunity_value_audit.py` 与 4 个契约测试，按 ANALYSIS/TRIGGER/CONFIRMED/FILL 输出原卡与代码再生几何、空间消耗、风险扩张和净风险；无新增采样、无生产模块导入，SQLite `mode=ro`。
- **核心读数**：原卡毛 RR 中位 ANALYSIS 1.80531→TRIGGER 0.666421→CONFIRMED 0.955208→FILL 0.990621（阶段人群不同）；fill 原卡净 RR 0.961228(n79)、再生毛 RR 1.519745(n90)。79 笔费用可核成交原止损净风险中位 $180.055、有效止损 $213.810，逐笔扩张中位 +$63.080。只支持离线风险冻结候选，不生成 RR 门或直接缩仓。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §17、`docs/debates/DEB-20261228-sim-payoff-and-plan-drift.md` §9；输出 `/tmp/rfc-20261228-opportunity-value-b2.json`。
- **验证**：B2 定向 **4 passed**；B0+B2+完整棘轮/根目录治理束 **59 passed / 4 warnings**；undefined-name、阶段分母/身份/费用/解析错误机器断言与 scoped `git diff --check` 通过。
- **未执行/未验证**：B1 前向影子、confirm 新 L1、B3 映射/方向采样、真实 SIM treatment 与 REAL 未执行；未跑全仓 pytest；审计结果不是拒单/缩仓反事实收益。

## 2026-12-28 · 【用户「复查 Agent 更新，如果无误直接落地执行」】RFC-20261228 B0 只读实施

- **已落地**：原独立复核脚本新增 readiness 与半日市/假日 AST 口径；ANALYSIS 307/307 checkpoint 时点及 plan 唯一匹配，三源 268/176/109、成交 90，容量 18 批/37 cut，行业 10/37。新增 4 个 B0 契约测试。仅 scripts/tests/docs，无 `app/`、配置、DB、cron 改动，未重启、下单或推送。
- **关键修正**：§15 把 paired days 误读为命中日，已更正；命中预测改为同窗 6/90（1 unknown），死线期望 22.235/21.0、已平敏感性 17.697，仍不足 30，旧 24.7/23.3 混窗读数不再使用。12-24 截止 12:50。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §16、`docs/debates/DEB-20261228-sim-payoff-and-plan-drift.md` §8、`scripts/deb20261228_sim_payoff_independent_review.py`、`tests/test_deb20261228_sim_b0_readiness.py`；输出 `/tmp/rfc-20261228-sim-b0-readiness.json`。
- **验证**：B0 定向 **4 passed**，undefined-name 与机器断言通过；旧 D0 54/9/4、ANALYSIS 307/307、容量 37 cut、投影 21.0 均复核。B0 + 完整棘轮/根目录治理束 **55 passed / 4 warnings**；scoped `git diff --check` 通过。
- **未执行/未验证**：B1 死线/样本门仍需三选一，B2/B3 报价、映射与五槽未解决，B4/REAL 未授权；sector clobber 未修。未跑全仓 pytest；B0 仅测量，不产生收益结论。

## 2026-12-28 · 【用户「读取 RFC-20261228-sim 给出复查分析建议并更新」】SIM 配对挑战独立复查

- **结论**：三条主轴机制成立、数字可复现，但**实施未就绪**；当前仅 B0 只读，B1–B3 需用户裁 + 五槽归属/授权，B1 不自动优先。RFC 追加 §15（不改 §§1–14 历史），DEB 追加 §7 指针。
- **关键修正**：① D0 前向功效与死线矛盾——90 笔/17 入场日=5.294/日（18 日历交易日=5.0/日）、命中率 4/54=7.41%，到 2027-03-31 约 63 交易日期望 ≈24.7（交易日口径 23.3）命中 < n≥30（需 ≈76.5 日），到期大概率 INSUFFICIENT；② W_WEEK 日志去重键 `symbol:date.today()`（server 日期/进程内存集）非 trade_id，PDD #2014 单日 4 条重记，前向须自产 arm 事件；③ 影子禁写 A 的 `meta["patient_exit"]` 等生产消费键（arm 写仅 `exit_monitor_flow.py:875`，`pipeline.py:3234` 是平仓后回写）；④ `experiment_arm` 只标 EXT_X1（写点仅 `extended_hours_entry_executor.py`，`execution_flow.py:113/123` 是排除读取），空≠无 overlay（confirm 139 treatment/37 holdout、RFC-225 腿在 AMZN/PDD），record-only 不得按它排除 overlay；⑤ 三遥测源交集仅 109/307=35.5%（ANALYSIS raw plan 307/307 但时点未联结），须逐阶段报分母；⑥ 行业映射不可冻结，`sector_limits.py:85` merge clobber，DA 覆盖 10/37=27%（BABA/PDD 双 sector；另模块缺陷本批不修）。正向：容量竞争确实存在（18 批/37 budget_cut/9 批有 cut）。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §15、`docs/debates/DEB-20261228-sim-payoff-and-plan-drift.md` §7；只读补证脚本 `/tmp/rfc20261228_sim_rereview_supplement{,2}.py`，SQLite `mode=ro` 钉住 `data/ftseek_us.db`。未改 `app/`、config、db、cron，未重启/下单/推送。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 python3 -I scripts/deb20261228_sim_payoff_independent_review.py` 复跑命中 D0 54/9/4、TP 26/0、L1 61+5+1、RR 244/36；补证脚本输出 90/17 入场日(18 交易日)、experiment_arm 全空、三遥测源 268/176/109（ANALYSIS 307/307）、confirm 决策行无 bid/ask、行业 10/37、容量 18/37、死线期望命中 ≈24.7/23.3；归档 `/tmp/rfc-20261228-sim-rereview-{existing,supplement,supplement2}.json`；scoped `git diff --check` 通过。
- **未验证**：无连续盘口可成交回放，D0 仅乐观预筛；63 交易日为 weekday-减假日近似；四阶段缺口未逐指令归因；sector_limits clobber 未修；经济增量/五槽归属/任何 SIM·REAL 行为变更未验收；未跑全仓 pytest（无生产代码改动）。

## 2026-12-28 · 【用户「方案是否有遗漏：选股/竞争/方向/入出场/止损止盈」】完整性复核

- **结论**：三主线路径不变，但原实施清单需补全候选容量竞争、S1/S2/S3 分策略定义、快速失败/跳空/结构失效分治、仓位与组合相关性、盈利右尾和委托执行等独立病因。RFC 追加 §14 全生命周期研究地图；补全不等于并行上线，仍一次一变量。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §14；P0 三主轴不变，P1 依次验证竞争、方向策略与风险冻结，P2 再考虑委托和盈利延续，明确不重启统一阈值/RR 硬门/原价忠实执行。未改生产代码、配置或实验分配。
- **验证**：RFC scoped `git diff --check` 通过；完整棘轮/根目录治理束 **51 passed / 4 warnings**。
- **未验证**：未跑全仓 pytest；新增研究地图尚未实施或产生经济结果，未授权真实 SIM treatment 或 REAL。

## 2026-12-28 · 【用户「围绕错误成本/正确收益…三方向如何判断落地」】SIM 配对挑战实施设计

- **结论**：真实 D0 与现役退出实验不能在不污染对照的前提下直接叠加，第一阶段采用同机会/同入场/同行情的 record-only 配对影子。RFC 追加 §13：D0 前向有限修复、分析→触发→确认→成交四阶段价值审计、原方向/同票反向/行业ETF/备选/固定60分钟对照；真实 SIM treatment 只能在单轴经济通过后另批干净 cohort。方向轴前向可采，历史仅能做 bar-close 代理，缺连续 L1/ETF/逐时借券，不能冒充决策级可成交回放。
- **关键边界**：G=$3 仅原例不是判据；历史 D0 4 个命中中 AMZN/PDD 均叠 RFC-225，B 已退出不得复制未来减仓，B 在仓须复用同规则。四阶段审计不复活 RFC-215 已封闭的原价忠实执行轴，不设 RR 硬门。D0 建议 n≥30/≥20 ET 日/覆盖≥95%、最迟 2027-03-31，胜率仅披露。
- **凭据**：`docs/decisions/RFC-20261228-sim.md` §13（B0–B4 文件、状态机、判据与完成定义）；handoff C 区新增待裁行。仅改 RFC/交接及仓外用户偏好记忆，未改 `app/`、配置、数据库、cron，未重启、下单或推送。
- **验证**：`git diff --check -- docs/decisions/RFC-20261228-sim.md handoff.md`；完整棘轮/根目录治理束 **51 passed / 4 warnings**。
- **未验证**：未跑全仓 pytest；B0–B3 尚未实施，D0 配对影子、四阶段覆盖和方向固定窗经济结果均未产生，未授权真实 SIM treatment 或 REAL。

## 2026-12-28 · 【用户「Agent优化分析…核查合理性以及哪些可以落地提升」】SIM payoff/plan drift 独立复核

- **结论**：原 DEB §1–2 复算一致，首日 W_WEEK 先于 patient exit 的机制成立，但无交易行为变更获证。12-01～12-14 按入场 ET 日仅 4/54 笔满足 D0，乐观净回本改善 $2.2141/DA 入场、去最佳 AMZN 后总改善仅 $6.89；沿用 G=$3 则不进入完整回放。26 笔 TP 吞单零触达；61 笔非合并 L1 锁利/保本退出 last→fill 均值 +1.159bps，不支持另造执行机制。计划→提交 RR 中位 1.8→1.5 是真实漂移但非缺陷证明。
- **凭据**：原 DEB 追加 §6 独立复核与落地顺序；新增只读 `scripts/deb20261228_sim_payoff_independent_review.py`，SQLite `mode=ro` 且钉住实际 `data/ftseek_us.db`。未改 `app/`、配置、数据库、cron，未重启、下单或推送。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 python3 -I scripts/deb20261228_sim_payoff_independent_review.py` → D0 54/9/4、unknown 0、TP 26/0、执行 61+5 partial excluded+1 missing、RR 244 paired/36 fills，输出 `/tmp/deb20261228-sim-payoff-independent-review.json` 并机器断言；`scripts/check_undefined_names.py` 与 scoped `git diff --check` 通过；完整棘轮/根目录治理束 `tests/test_hermes_runbook_pointers.py tests/test_except_pass_ratchet.py tests/test_hardcoded_utc4_ratchet.py tests/test_naive_datetime_now_ratchet.py tests/test_pipeline_size_ratchet.py tests/test_w2_field_cardinality_ratchet.py tests/test_w456_log_hygiene_ratchet.py` → **51 passed / 4 warnings**。
- **未验证**：未跑全仓 pytest；D0 只是乐观预筛，不是连续盘口可成交回放；方向/行业与冻结原风险预算未做经济验收。下一项仅建议把 plan-drift/TP/L1 汇总接入现有 DA 审计及补费用地板前后测量，未实施生产行为变更。

## 2026-12-28 · 【用户「按照建议执行」】上下文与自动记忆瘦身

- **已落地**：现役队列压缩为执行/采样/待裁短行；12-01～12-24 流水及精简前队列原样归档，12-25/12-28 近期流水保留原文。Claude 自动记忆仅保留长期工程陷阱与用户偏好，事件型记忆移出自动加载目录。
- **凭据**：源 `handoff.md` SHA256 `8fdf6ba949d04a35ee7d94d30e7af4012a6841fc1c2d4da1d84c00ae648d6355`；仓内归档 `docs/archive/handoff-archive-2026-12.md`；记忆归档 `/root/.claude/projects/-opt-ftseek-FTSeek-US/memory-archive/2026-12-28/`。本批只改上述文档与记忆；仓外记忆归档不进入 Git 提交。
- **验证**：归档原文包含断言、近期流水逐字保留断言、43 个现役证据路径与 14 个记忆链接存在检查；`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_hermes_runbook_pointers.py tests/test_except_pass_ratchet.py tests/test_hardcoded_utc4_ratchet.py tests/test_naive_datetime_now_ratchet.py tests/test_pipeline_size_ratchet.py tests/test_w2_field_cardinality_ratchet.py tests/test_w456_log_hygiene_ratchet.py` → **51 passed / 4 warnings**；`git diff --check -- handoff.md docs/archive/handoff-archive-2026-12.md`。
- **未验证**：纯文档与记忆治理，未跑全仓 pytest；未改代码、数据库、交易配置、cron，未重启、下单或真实推送。历史内容保留，但精简后的短行不替代对应 DEB/RFC 的完整口径。

## 2026-12-28 · 【用户「再核查当前所有推送事项并调整优化」】全量推送盘点与第一批清理

- **已落地**：修DA bridge/DA供给/Playbook/REAL/VIX/健康检查/数据新鲜度等回执假成功；Hub显式多目标须全达；IC与标的表现默认只归档、综合周报唯一交付；RTH fade/fee_gate退出活跃推送；weekly_scorecard与内部人零信号静默；日周月报未知净额N/A、净均值分母纠正、旧胜率套话清理；周/月报增加内容版本回执。详细JSON/Obsidian证据不删除，未改交易/REAL/实验判据。
- **凭据**：实现提交`3e56ae457`已push至`origin/fix/20261225-source-quality-observability`，涉及30个实现文件、15个测试文件、4个治理/runbook/交接文件；主记录`docs/debates/DEB-20261228-push-inventory-and-delivery-cleanup.md`，扩展回执`DEB-20261223-push-versioned-delivery.md` §10，新增`tests/test_push_content_cleanup_20261228.py`。新增回执路径已双登记conftest与offline_chain_driver；本回执文档另行提交。
- **验证**：定向150P/1S + 邻近514P（合计664P/1S）；完整棘轮/治理106P全绿；py_compile、bash -n、undefined-names、scoped diff-check通过。真实归档dry-run日报217字符/周报593字符，退役段与旧胜率建议机器断言不存在；未触发真实通知。
- **部署回执**：用户令「请重启服务观察」后，先核3笔未平（CAT SHORT3/AVGO LONG6/PDD LONG31）、633 BOOKED/972 TERMINAL及app/scripts零未提交改动；`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` **8/8通过**。MainPID**2356505**、NRestarts=0、Dashboard 8901 LISTEN、启动err0，三仓与633/972账本不变；日志见PushHub路由与入出场快循环，SIM且ALLOW_REAL_TRADING=False。未手工触发推送，下一自然投递窗待验。
- **未验证/未闭环**：未跑全仓pytest或改crontab/Hermes jobs；主服务已重启并冒烟8/8，下一自然投递窗未验；实现`3e56ae457`已push，本回执文档另行提交。Hermes预写签名需统一pending→delivered对账；REAL多生产面需先按deal_id实证；其余存量紧急旁路与哈希尾换行迁移另批，未宣称全量推送架构闭环。

## 2026-12-28 · 【用户「核查最新优化调整，如有缺陷执行补充和修复」】第二轮代码复核与修复

- **已落地**：修复日报跨日伪订正、全未知毛额/费用/费毛比补0及backfill None崩溃；RFC-232双查询双LIMIT改为同一快照分层；R0数量缺失独立分类、费用未知provisional退出净汇总；RFC-233默认全期重扫、判定日盘前快照、非法输入/历史缺口/永久pending治理及CLI import；SMC只读连接、时区/空样本/半日市与净额口径；DA注入测试和EXT固定UTC夹具稳定化。未改交易阈值、SL/TP、尺寸、REAL、实验判据或数据库字段。
- **关键纠正**：12-24 R0费用已知汇总改为`valid_n=1 / geometry_valid_n=2 / coverage=0.5 / planned_net_rr=1.4661 / realized_R=+0.0278 / risk=$309.7845`，费用未知1笔只留逐笔provisional；SMC killzone净额未知9笔单列，修正后n=1070且各格仍`|t|<2`。离线R审计935/1074及经济读数不变，仅两处累计日数纠正。P2未借修尺子重跑，仍关闭。
- **凭据**：实现`3e56ae457`已push，追加修复涉及11个实现文件、9个测试文件、7个治理/交接文件；`docs/debates/DEB-20261223-push-versioned-delivery.md` §9、`DEB-20261225-stop-loss-and-net-rr-design.md` §8、`DEB-20261227-smc-killzone-review.md`第二轮、`docs/decisions/RFC-232...md` §5、`RFC-233...md` §13及对应源码/测试；12-24 R0只读回放`/tmp/ftseek-r0-review-20261228-1224.json`。本回执文档另行提交。
- **验证**：联合功能束`tests/test_push_report_versioning.py tests/test_review_notification_deb20261217.py tests/review/ tests/test_stage_stats.py tests/coordinator/test_push_hub.py tests/test_loss_exit_recovery_session.py tests/test_factor_analyzer.py tests/test_factor_weight_reconcile.py tests/test_factor_stats_denominator.py tests/test_playbook_db.py tests/test_playbook_price_ledger.py tests/test_da_chain_contract_audit.py tests/test_da_chain_source_quality.py tests/test_da_prompt_injection.py tests/test_challenger_claim_checker.py tests/test_smc_killzone_instruments.py tests/test_ext_entry_deb20261217_hardening.py -q` → **968 passed / 1 skipped**；完整棘轮/治理束 → **105 passed / 1 failed**（仅存量`except:pass 934>930`，UTC棘轮已绿）；py_compile、undefined-names、scoped diff-check通过。challenger CLI dry、SMC实跑、R0真实日与935笔离线审计均复跑。
- **未验证**：未跑全仓pytest；下一自然日报/cron/审计产物未验。未主动重启，核查期间其他进程的重启不视作本最终补丁激活回执；未做生产回填或真实推送，未下单。`test_playbook_db.py`仍报告5次已登记capital_state生产库写入，非本批新增。

## 2026-12-25 · 【用户「下一步执行…复查全面合理、不要重复矛盾」】R0净风险测量实施与去重复核

- **已落地**：`price_ledger.py`新增费用后`calculate_net_risk_metrics`；DA审计新增`da_net_risk_summary_v1`与逐成交risk_metrics；离线R审计改调同一函数。未建第二套R账本，未改exit_engine、RFC-225、B1、熔断地图、SL/TP/尺寸/REAL，未新增DB字段或净RR硬门。
- **验证**：`tests/test_playbook_price_ledger.py + test_da_chain_contract_audit.py + test_da_chain_source_quality.py` **52P**；离线935笔及分桶读数与R0设计稿一致。12-24真实审计fills2/valid2/coverage1.0、planned_net_rr中位1.6377、realized_R+0.0278、planned_net_risk=$435.7995、geometry_invalid0、fees_missing1明示。
- **凭据**：`docs/debates/DEB-20261225-stop-loss-and-net-rr-design.md` §7；`app/playbook/price_ledger.py`、`scripts/da_chain_contract_audit.py`、`scripts/deb20261225_realized_r_audit.py`及对应测试。
- **部署/下一机械点**：本轮为只读测量，未改生产行为、未重启、未提交或推送；12-28自然审计持续验新块，候选尺寸/失效/退出须另立预注册且不叠加现役实验。
- **未验证**：自然生产窗与全仓pytest未跑；费用为估算，缺SL/TP不补零，未下单。

## 2026-12-25 · 【用户「下一步做好止损、看重盈亏比…SIM可接受错误」】净RR离线证伪与止损设计

- **结论**：净RR<1硬门无效：全期仅27笔/−$357、12-05后0笔；RR 1.5–2组比1–1.5组更差，禁止单调阈值筛选。SL_INITIAL中位−0.50R说明early-tight已限亏；OVERNIGHT_GAP_STOP中位−1.02R是跳空敞口；SL_TRAIL_LOCK中位赢家仅+0.13R，核心矛盾是计划RR与兑现R不一致，不是再收紧SL。
- **设计**：新增 `docs/debates/DEB-20261225-stop-loss-and-net-rr-design.md` 与只读 `scripts/deb20261225_realized_r_audit.py`。下一步R0先统一planned_net_risk/reward/net_rr/realized_r并接现有metadata/日结，按stop_distance/slippage/fees/gap_loss与setup/current cohort分解；失效契约按EVENT/TECHNICAL，未定义则UNKNOWN。现役RFC-225/entry-confirm/3→5先结算，一次一变量，未过离线门不接SIM实臂。
- **凭据**：A10 n1074，可算执行净RR n935；净风险=|entry−SL|×qty+fees，realized_R=pnl_net/净风险；SQLite mode=ro。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -I scripts/deb20261225_realized_r_audit.py` 已复跑；净RR≥1子集全期仍−$3,575.7，不支持过滤。
- **未验证**：费用为估算、缺SL/TP不补零；无新规则前向证据，未改生产/config/env/DB、未重启/下单/提交或推送。

## 2026-12-25 · 【用户「按照建议执行调整优化…不要反复出现同类缺失」】源头质量与可观测性实施回执

- **已落地**：DA scanner逐渠道OK/EMPTY/ERROR+评分成功失败计数并持久化；方向卡新增`da_source_quality_v1`（setup_type与evidence_mode分离、72h、缺时间显式UNKNOWN）；`da_chain_contract_audit.py`新增来源质量与行业集中消费端；累计记忆误报改迁移诊断并输出真实30日窗；挑战者调用失败语义与测试统一；普通获批不再冒充FDA（保留医药语境）；三处测试时间炸弹改稳定未来时刻。未改候选阈值/方向/仓位/REAL/退出参数。
- **验证**：仓内事件89P、DA扫描/证据44P、催化9P、DA审计45P（合计187P）；真实12-23/24回放BWXT fresh link、PDD技术卡、未链接事件卡正确分类；12-24审计24/24价格OK、旧卡UNAVAILABLE=24、真实窗n168与prompt一致。棘轮132P/3F（except934与UTC两项均既存），`git diff --check`通过；未跑全仓pytest。
- **凭据**：`docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §7；仓外`market_scanner.py/pipeline.py/recommendation_evidence.py`及测试，仓内`app/{catalyst,event_stream}`、`scripts/da_chain_contract_audit.py`与对应测试。保留其他Agent在途WIP。
- **提交/部署/下一机械点**：主仓`b2096d47d`（fix/20261225-source-quality-observability）与仓外`afceb6f`本地提交，其他WIP未纳入。`systemctl restart ftseek-us`完成，**MainPID2118579、启动冒烟8/8、NRestarts=0、Dashboard 8901 LISTEN**；CAT/AVGO/PDD三仓与633 BOOKED/972 TERMINAL不变、启动err0。12-28按DEB §7.3五项机器断言验收。主仓push首次被Auto Mode Stage 2拦截，用户明确「允许」后重试成功；b2096d47d与f773bb130已进入origin，随后60c817e05已fast-forward合入origin/main；仓外无remote无法push。
- **未验证**：12-28自然产物、外部新闻全文与历史raw channel完整组成未验；仓外DA Skill无remote无法push，未跑全仓pytest，未下单。

## 2026-12-25 · 【用户「连续多日交易标的减少…第一步核查源头质量/时效」】DA/EXT全链独立核查

- **结论**：执行链未见漏单/错单，减少发生在扫描母体与DA主动SKIP。12-22/23/24扫描50/43/27、DA分析30/22/24、方向卡12/7/4；DA成交5/2/2、EXT成交7/3/4。12-24 actionable4→instruction4→成交2，另RIVN费用地板/BWXT未触发；EXT NVDA/TSLA/INTC+AVGO X1正常成交。12-24 DA主池9→6、watchlist44→17、异动5→1，拒绝均为既有low_atr/price_floor/leveraged_etf，bars_asof=12-23；价格检查22/22与24/24全OK。
- **质量边界**：上游`pipeline.py:1611-1615`丢弃scanner data_quality/raw channel/scoring失败，无法严格分解50→43→27原因，首要补测量而非调参。方向卡多数claim精确链接=0但部分确有新鲜事件；PDD旧新闻只作背景、其卡明确为技术趋势非新事件。12-23/24事件简报全因date_mismatch未注入，RFC-229待12-28自然验收；event_symbols“获批→FDA+多半导体映射”是UE侧车噪声，当前DA主载体不消费该symbols_arg。历史记忆审计高危为误报：生产真实30日窗口与prompt逐字一致。
- **凭据**：新增 `docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md`；candidate_funnel、opportunity_scan、da_checkpoint、生产DB只读SQL、EXT日志/成交metadata、当前MainPID2100437与ALLOW_REAL_TRADING=false。
- **验证**：`da_chain_contract_audit.py --date 2026-12-24/2026-12-23 --json`；`deb20261210_da_research_age_shadow.py --from 2026-12-10 --to 2026-12-25`（11日/302张、noncurrent_only=0、prev_day_repeat=0）；EXT成交额$18.21M–$142.12M、滑点0至−4.25bps；研报年龄默认报告已更新`data/reports/da_research_age_shadow_baseline.json`。
- **未验证**：历史raw channel完整组成与外部新闻全文事实未核；RFC-229生产恢复未验；P0 record-only字段与EVENT/TECHNICAL证据契约待裁。未改生产/config/env/DB、未重启/下单/提交或推送。

## 2026-12-25 · 【用户「SIM不要直接停止…复用当前链路和架构」】持续SIM基线 + 复用架构修正

- **用户约束取代前议**：SIM持续运行，不停止旧链，不另造交易系统；§12的“旧SIM停新/90天关闭研发”由同DEB §13明确撤回，90天仅作研究复核点。REAL权限不动。现有SIM/LIVE隔离、Playbook入出场、gate_mode/experiment_arm、确定性holdout、退出哈希、注册/日结/replay全部复用；若新候选进入SIM，只做最小准入与metadata接线+独立开关/回滚/测试。
- **L0离线结果**：全历史LONG亏损不能外推当前。入场cohort≥11-12 LONG n135净−$3,268.4；但≥12-05 LONG n60净+$672.0、SHORT n46净+$505.5；≥12-08 EXT LONG n47净+$645.3/+31bps，DA LONG n9净−$16.9不足设门。已平子集且窗口重叠，不宣称稳定盈利；**全局停多提案撤回，L0不接生产、不占新SIM实臂**。
- **执行架构**：B0=当前SIM全链继续，保护12-05后新cohort；EXT RFC-220/EXT_X1和其他现役实验原判据继续，不另起管线。新假设先离线单变量，过门后才注册一个候选臂；毕业须自身净正+相对同期B0增量>0+日聚类MDE+时间块/集中度/可执行性+独立复现。
- **凭据**：原DEB §13；独立复现脚本新增当前入场cohort毛/费/净输出；本条。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -I scripts/deb20261225_bleed_structure_independent_review.py`；复用载体核至`app/playbook/db.py:2186`、`auto_execute_flow.py:385`、`entry_confirm_gate.py:355`、`config.py:160`、`shadow_registry.py:4941`。
- **未验证**：当前12-05/12-08仅为已平早期cohort，未平仓未计且两窗重叠；未跑全仓pytest（无生产代码改动），未改交易/config/env/DB、未重启/下单/提交或推送。

## 2026-12-25 · 【用户「有什么有效和真实的方案…还是我的问题？」】项目级止血与极简重建提案

- **结论**：当前复合链未达到持续稳定净收益目标，责任在策略/研究方法未证 edge，不归咎用户或市场。A10 n1074 毛+$610.6/费$5,568.7/净−$4,958.3、7–12月全样本6/6净负。LONG n803 毛−$2,016/净−$6,266.9且6/6月负；SHORT净+$1,308.7但day_t1.01且4正2负，不可直接一键只做空。
- **提案**：原 DEB 追加 §12（DRAFT）。止血与赚钱分开：唯一确定止血方式是停新开仓；旧复合Playbook若停新须用户显式撤销12-08「SIM停新不批」前裁，REAL保持关闭。重建只允许一个可解释信号/宇宙/尺寸/退出，RTH无reentry无隔夜无LLM热路径作为简化基准（非盈利主张）；真实成本+按日聚类MDE+未污染前向+独立复现，失败不挪门。第一项研究=L0当前制度LONG准入复审，非立即停多；90天无候选过预注册经济门则项目止损。
- **凭据**：`docs/debates/DEB-20261225-bleed-structure-and-entry-side-evidence.md` §12；独立复现脚本新增方向逐月毛/费/净输出；本条。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -I scripts/deb20261225_bleed_structure_independent_review.py`；全样本与逐月方向读数均不去尾，source/config/cohort混用限制已披露。
- **未验证**：无候选策略已获前向经济证据；停旧SIM、新基准、L0门及90天项目门均为待裁提案，未改生产/config/env/DB、未重启/下单/提交或推送。

## 2026-12-25 · 【用户「给出检查和分析…需要真正有效」】出血结构 DEB 独立证伪复查

- **结论**：`DEB-20261225-bleed-structure-and-entry-side-evidence` 追加 §11，建议 **NEEDS_REVISION / §7不可原样上线**。原始算术均复现，但 C17 全期翻号含25笔“盘后入场、却用入场前同日收盘价平仓”的不可执行反事实（Δ+$2,123.78）；仅16:00前入场 n118 变为 Δ−$544.96，12-05盘后停新后 n11 为−$210.08。peak<0.1 headline +$1,104.62 中59.5%来自15:52时60min检查点尚不存在的5笔；及时20笔仅+$447.01/day_t0.64，且 C17 指定修复腿 Δ−$540.50，独立条件失败。§5“前3笔”实为全部既往；真滚动3笔 r−0.0123，仍不支持标的筛选。
- **行动边界**：建议否决原 peak 生产接线而非等到n30自动复活；保留 EXT 盘后停新，不把停前历史亏损当停后已节省；后续 C17/C14 复活必须用可执行时点、同笔价格、当前制度、修复腿与NULL人群分列的 ruler。现役交易/config/env/REAL/实验判据均未改，不启用 entry-delay，不把其 `forward_ALL_pass` 当经济毕业。
- **凭据**：新增 `scripts/deb20261225_bleed_structure_independent_review.py`；原 DEB §11 与本条。原 DB md5 `7b96fb760d131d4ee5b26340dd8326c0` 与作者快照一致。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -I scripts/deb20261225_bleed_structure_independent_review.py`；原两脚本及 canary 复跑命中原数（canary 9夜/6日/ΣΔnet−$154.0023/effect<MDE80）；当前五个开关与注册表/C11/C14/C17/B15/B19 逐行核对。
- **未验证**：反事实仍沿用原 fees_est，未新增滑点/队列/借券费；通用半日市可执行时点仍须日历SSOT；未跑全仓pytest（无生产代码改动），未重启/下单/提交或推送。
