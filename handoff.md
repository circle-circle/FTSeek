# FTSeek-US · HANDOFF

> **写入约定（2026-11-11 起）**：每条交接必须带三件可核凭据 —— `**凭据**`（commit sha / 改动文件数，`git show --stat` 可核）、`**验证**`（可复跑命令 + 日志路径，不写“已通过”）、`**未验证**`（显式列出没验的部分，无则写“无”）。自述≠事实，这三行是给下一个人核的。

## 现役队列（唯一执行入口）

> 本表只保留当前行动、采样和真实待裁项；下方日期条目是历史证据，旧「待裁/pending/下一步」不得脱离后续凭据自动续做。每行只留下一机械点与证据链接，完整读数、验证和部署回执写入对应 DEB/RFC；完成即移出。流水只保留近 7 天，更早内容原样迁入 `docs/archive/`，不删除历史。

### A. 当前执行 / 验收

| 事项 | 下一机械点 | 证据 |
|---|---|---|
| R0 净风险/净 RR | 下一自然审计持续验 `da_net_risk_summary_v1`；缺失数量与未知费用分类不变 | `docs/debates/DEB-20261225-stop-loss-and-net-rr-design.md` |
| DA/EXT 源头质量与供给可观测性 | 12-28 自然交易日按 §7.3 五项断言验收 | `docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` |
| 推送内容版本与回执一致性 | 下一自然报告验证跨日订正、未知费用与 backfill 修复 | `docs/debates/DEB-20261223-push-versioned-delivery.md` |
| 全量推送盘点与第一批清理 | 下一自然投递窗验收；Hermes delivered 对账、REAL deal_id 实证另批 | `docs/debates/DEB-20261228-push-inventory-and-delivery-cleanup.md` |
| RFC-233 挑战者断言核销阶段 0 | 下一 cron 自然 tick 验收；record-only，不做生产回填 | `docs/decisions/RFC-233-challenger-claim-checks.md` |
| P0 测量/对账 | 只看自然结算；entry-confirm 维持 OBSERVE，不启动价格经济实验 | `docs/debates/DEB-20261223-entry-price-and-tail-design.md` |
| 批次 1 控制回执真实性 | 启用紧急令牌前，须真实券商历史单与最终回读验收 | `docs/debates/DEB-20261216-end-to-end-control-and-evidence.md` |
| 全链优化实施批 | scripts-only 项待自然 tick；REAL 端到端另批 | `docs/debates/DEB-20261218-fulltrace-optimization-implementation.md` |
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
| ③ entry-confirm forward | 已达样本门并 OBSERVE；继续 CI/MDE，不扩量、不取消 holdout | `docs/decisions/RFC-158-entry-confirm-reopen-v2-preregistration.md` |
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
- FCX 部分减仓与 RIVN 生产修复已完成，仅保留 B 区自然经济观察。
- 全链路异常首批闭环：REAL MU 回灌、Playbook FLAT_ALL 持久归属过滤、CB 活性、DA brief、日报净额建议及 REAL 周报开仓判据已修复；实现 244P、REAL 周报25P、棘轮106P，MainPID2480483 冒烟8/8；实现`4ab9c26fa`已进`origin/main`。后续仅自然观察，证据见 `docs/debates/DEB-20261229-full-chain-and-records-review.md`。

## 历史归档指针

- 2026-12-24 及以前流水、2026-12-28 精简前现役队列原文：`docs/archive/handoff-archive-2026-12.md`。
- 2026-11-30 及以前流水：`docs/archive/handoff-archive-2026-11.md`；更早见同目录既有归档。

## 2026-12-29 · 【用户「完成修复闭环」】全链异常首批修复与激活

- **已闭环**：REAL MU 按可信快照回灌为 LONG10@958.5/synced；旧组合止损按持久归属排除已平 Playbook 仓；CB 表以 triggered/computed_at 表达活性且经济汇总不变；DA 供给跳过分支恢复6条真实 brief；日报负收益改为先查亏损；REAL 周报不再把有 exit_time 的坏行算未平仓。两笔费用未知继续36/38披露，历史坏行不删改。
- **凭据**：实现`app/risk/position_exit_monitor.py`、`app/web_dashboard/live_ledger.py`、`app/playbook/pipeline_parts/{generation_flow,signal_context_store}.py`、`app/core/scheduler_triggers.py`、`scripts/{intraday_loss_breaker_shadow,data_freshness_watchdog,live_weekly_review}.py`及专属测试；备份`/tmp/ftseek_us_live.pre_reconcile_20261229.db`、`/tmp/ftseek_us.pre_cb_reconcile_20261229.db`；主记录`docs/debates/DEB-20261229-full-chain-and-records-review.md` §6–7。
- **验证**：联合244P、REAL周报25P、完整棘轮106P，py_compile/bash-n/undefined-names/diff-check通过。MainPID**2480483**、启动冒烟**8/8**、Dashboard 8901 LISTEN、启动err0；四笔SIM未平与639/981出场账本不变，CB findings空，`flat_all_close_calls=[]`。
- **部署/未验证**：其他Agent WIP临时stash后已恢复；实现`4ab9c26fa`已push并fast-forward合入`origin/main`，本回执文档另行提交；未真推/下单、未跑全仓pytest。第二次REAL幂等写复跑被Auto Mode拦截，未重试，随后只读核验。下一自然DA/周报/退出事件继续观察，不伪造经济PASS。

## 2026-12-28 · 【用户「按照顺序执行修复」】来源质量与事件契约分层修复

- **已落地**：真实 collector 故障不再冒充 EMPTY；评分输入故障单列 degraded；EVENT/TECHNICAL 与零 claim 分类纠正；审计坏卡不崩溃、版本/重跑身份显式 UNVERIFIED；主分析畸形 fail-closed、挑战者异常降级；retry-invalid 支持损坏/hash 异常 artifact；FDA 行业词误判收窄；R0 fill/outcome 净额同源。未改候选阈值、方向、仓位、REAL、退出参数或实验分配。
- **凭据**：本批触及主仓5实现文件、5测试文件、2份DEB及本交接；仓外 Skill 4实现文件、4测试文件，均保留同文件既有WIP。主记录 `docs/debates/DEB-20261225-symbol-supply-and-source-validity-audit.md` §7.7、R0记录 `DEB-20261225-stop-loss-and-net-rr-design.md` §9；文件身份 `/tmp/ftseek-repair-sha256.txt`；未提交、未push。
- **验证**：主仓联合束 **159 passed**；仓外完整套件 **198 passed / 1 skipped**；完整棘轮/根目录治理 **51 passed / 4 warnings**；py_compile、undefined-name、scoped diff-check通过。12-24旧checkpoint只读回放 `artifact=OK / UNAVAILABLE=24`，R0 `valid_n=1 / coverage=0.5 / provisional_n=1 / risk=$309.7845`；产物 `/tmp/ftseek-repair-audit-20261224.json`、日志 `/tmp/ftseek-repair-audit-20261224.log`；12-28复核产物 `/tmp/ftseek-repair-audit-20261228.json`。
- **部署回执**：主仓实现 `f91ad20fa`；其余 app/scripts/config WIP 临时 stash 后，22:18:11 CST 重启，MainPID **2405442**、NRestarts=0，启动冒烟 **8/8通过**，8901 LISTEN、启动日志零Traceback/CRITICAL/ERROR。重启前核 CAT/AVGO/PDD/MSFT/AAPL 五笔未平及633 BOOKED/972 TERMINAL，重启后不变；其他WIP已恢复。仓外cron激活另验。
- **未执行/未验证**：未跑主仓全量pytest。12-28自然产物21:26 CST落盘后，最终审计器复核 `artifact=OK`、19卡无新契约错误，scanner `degraded=7`；但生成进程结束后仍有evidence/audit修复，不据此宣称全部修复已激活，待下一自然运行绑定文件身份。未重跑生产DA、重启、下单、推送或生产回填；主仓常驻进程激活另凭部署回执。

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
