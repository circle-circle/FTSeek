---
title: 盈亏与消耗审计后的测量收口和资本流去重修正
status: active
module: cross
related_code:
  - scripts/capital_flow_daily_aggregate.py
  - scripts/capital_flow_replay.py
  - scripts/overnight_gap_budget_canary_report.py
related_adr: RFC-225-sim-overnight-gap-budget-canary
tags: [profitability, measurement, replay, cost, sim]
updated: 2026-12-16
---

# DEB-20261216 · 盈亏、消耗与回放收口

## 1. 用户授权、范围和结论

用户先要求提升盈利、降低损失及无意义消耗，批准只读分析，继而明确「按建议执行，并将情况记录deb文件」。本轮承接三个候选，区分工程正确性与经济有效性：

| 候选 | 本轮实际落地 | 未做 / 未证明 |
|---|---|---|
| RFC-225 隔夜尾部风险 | 复核真实数量/费用；报告补齐每交易一次的已平仓合并毛/净额和次交易日日K质量诊断 | 不改减仓规则、仓位、退出门；不自动回补；不改原 B4 预注册；小样本不能证明降损 |
| DA 输出/推理消耗 | 复用现有成本账、离线抽查输出结构与消费者，明确预算风险 | 不改预算/提示词/字段，不停挑战者，不新开收费影子；未产生可确认节省 |
| capital_flow 重复回放 | 去重依据原始流指纹＋真实有效事件/回放源码指纹；失败或运行中变化不记录完成 | 不停任务，不做增量聚合大重构；可靠性修正不是盈利信号 |

**本轮仅5个工程文件（3脚本＋2既有测试）和治理记录。** 未改 app、config、env、cron、权限或交易经济列；未下单、调用业务模型/行情/券商API、回填、重启、提交或推送。原服务 MainPID1098258、active/running、NRestarts0；本轮脚本每次新进程加载，不需要服务重启。此前一次性重启/跳过扫描授权不继承。

关联权威：[RFC-225](../decisions/RFC-225-sim-overnight-gap-budget-canary.md) §4–§5；[实臂原DEB](DEB-20261208-sim-overnight-gap-budget-canary.md)；[减法重设计](DEB-20261212-simplification-redesign.md)。本文件记录本轮跨模块实施，不替代原预注册、交易授权或既有采样槽。

## 2. 可信收益账：为什么先做测量，而非再调策略

复用一次只读 SQLite 快照，ET12-01～12-15入场、A9/A10 current-era/clean/real口径，按真实 decision_id 分 DA/EXT。源：`/tmp/ftseek_profit_snapshot_20261216.json`，as-of ET2026-12-15T19:14:58.255634-05:00，SHA256=`edb4959b1d82cd06b054d02f6627300564515542e90964eabc0a0d48d35206c6`；分析=`/tmp/ftseek_profit_analysis_20261216.json`。未重取全库制造多套口径。

| 人群 | 闭仓 / 已知净额 / 未知 | 已知净额合计 | 单笔等权净bps |
|---|---:|---:|---:|
| 全部 | 80 / 74 / 6 | −$515.11 | −31.698 |
| DA | 58 / 52 / 6 | +$629.68 | +25.731 |
| EXT | 22 / 22 / 0 | −$1,144.79 | −167.439 |
| 12-08起 DA | 33 / 27 / 6 | +$578.10 | +56.235 |
| 12-08起 EXT | 9 / 9 / 0 | +$73.77 | −9.128 |

- 全部净额覆盖74/80=92.5%；同74笔毛额−$195.53、费用$319.58、净额−$515.11。**这不是完整窗口总净收益**；缺费/净额不补0。全部80笔毛额−$96.71也不能冒充净额。
- 已知子集胜率79.73%，平均赢$28.97、平均亏$148.28，payoff0.195、PF0.768。高胜率不等于正期望。
- 8笔 EXT `OVERNIGHT_GAP_STOP` 合计−$1,826.35，占已知亏损总额82.11%；其中6笔入场在12-08制度前。族名不保证真实夜跳空，不能把全部亏损归因新 canary，或直接取消所有隔夜。
- 12-08起 EXT 的资金加权净额是+19.639bps，单笔等权是−9.128bps；口径不同，不是计算bug。正式 RFC-220 settler 保持资金加权、strict0/research9/4日、KEEP_SAMPLING，不偷换判据。
- 全窗口按11个入场ET日等权：均值−39.098bps、Student-t95%区间[−130.399,+52.202]、近似80% power MDE125.802bps。DA10日区间[−16.931,+55.728]，EXT7日区间[−353.24,+87.46]，均不足证明稳定正/负期望。
- 已平部分减仓 AMZN1972/GOOG2001/MSFT2007/PDD2014 已合并原始数量、毛额、费、净额，**不能再加减仓事件收益**。META2038剩余2股、原6股；减仓事件净额−$107.4285不是最终整仓净额。手动REAL另账，不与SIM或跨币种相加。

## 3. RFC-225：补齐实臂测量，不改变执行

### 3.1 已确认与实现

`settle_event` 数量恒等、多空方向、真实减仓退出腿费用和滑点的原数学正确。本轮未改该函数、原 aggregate、原 F1-b 当日即平/次日盘前退出排除逻辑。

原 report SELECT 了 `realized_pnl/pnl_net` 却没有输出，无法在同一报告核 RFC-225 §4要求的「后续原退出链实际合并净盈亏」。现增 `trade_outcomes`：

- 每 trade_id 仅列一次，不随事件数重复；只读原账本已平仓毛额/净额。
- 真正0净额保留0；缺失为NULL；未平仓最终经济额为NULL，即使存在中途减仓值也不冒充终值。
- 保留 `exit_time/exit_reason/partial_reductions_combined` 供核血缘；日内 excluded 交易仍可查真实整仓结果，不混入隔夜反事实。
- 不补历史列，不重算费用，不把单夜反事实、整仓净额或减仓事件净额相加。

潜伏质量风险：原 `_next_bar` 选减仓日后的首个可用日K，缓存有洞时可能跨多夜。本轮**不静默改变原样本/聚合**，仅增加 `expected_next_session/next_session_match`；用日历 SSOT 的只读缓存/离线假日判定，不调用会冷缓存拉API的 `next_trading_day`。不匹配/历表年份不覆盖为不合格/未知质量，不能当可信次日证据。周末、圣诞假期和缺日K反例均有测试。

`measurement_coverage` 单列去重 position-nights、ET日数、已知delta数及匹配/不匹配/未知数量；不新增自动毕业裁决。原≥30 position-nights∧≥10 ET日、日聚类/MDE、winner-miss、剔最大贡献夜要求不变。

### 3.2 现役实臂的经济边界

本轮修正前只读复核：4个可结算事件、3个ET日，pending0、MSFT2007当日即平排除1。事件delta_net分别：AMZN1972 −3.3002、GOOG2001 +14.2620、PDD2014 −0.8928、META2038 −55.7865 USD；合计−45.7175，剔最大绝对事件+10.0690，winner-miss3/4=75%。

旧+10.9618是AMZN/GOOG两个事件的旧快照；PDD结算后+10.0688，META单夜结算后−45.7175，属于时点变化，非历史账错误。**不足最低样本门，不裁PASS/FAIL、不换参数追正收益。** 单夜反事实不是全持有路径的因果证明；真实减仓腿退出费的全额计入沿用原保守口径，不事后改成更有利净额。

最终修正版的独立实测与日聚类数值见§7。

## 4. capital_flow：完整消费输入去重与失败关闭

原去重只比较分钟原始流 `source_sha256`。原始流不变但 `signal_snapshots.close_t1` 后续成熟/订正，或日级流被修正时，可能跳过应更新的回放。

### 4.1 新契约

1. `capital_flow_replay.input_fingerprint()`＝SHA256（回放脚本自身字节＋`load_events()` 的有效事件JSON）；实际消费面包括日级流方向和匹配后close_t0/close_t1收益，源码覆盖参数/回放代码修订。
2. 不重复SQL或收益定义，不用rowcount/MAX(rowid)/mtime替代内容；非消费的 `aggregated_at` 变化不自失效。
3. 指纹入口要求日级流与快照DB文件存在；不存在/缺表/读取失败不能把原 `load_events()` 的软空事件处理当已验证。合法存在但无成熟事件仍是合法空事件。
4. aggregate 去重同时要求 raw source、replay_inputs_sha256、成功rc以及 verdict存在。旧source-only state不能跳，下一自然轮重放后写新键，无手工迁移。
5. 子进程成功后再读指纹；变化或读取失败返回1，不记录完成。失败子进程不记状态；坏JSON state重跑；无参手工入口仍每次运行。
6. 原始流聚合/历史合并、TARGET_DAYS、四关门/效应量、解释器继承、cron和任务状态不改。

### 4.2 消耗边界

去重发生在全量分钟流读取和聚合**之后**，不能宣传省掉前面的约9秒聚合；旧回放约1.7秒，指纹也有读取/首次numpy/scipy导入成本。输入成熟时正确修正反而会多跑一次，收益在可信证据而非确定降费。本轮未跑生产aggregate/replay CLI，不改生产state/verdict；自然cron验收仍待下一原定tick。

numpy/scipy环境版本、未锁定双输入瞬时快照、并发运行及verdict内容完整性仍是残余边界；本轮前后指纹不是跨进程事务或绝对TOCTOU证明，不顺带大重构。

## 5. DA 输出预算：离线论证完成，预算不激活

源：`/tmp/ftseek_da_cost_analysis_20261216.json`；ET12-01～15、11个DA日、378唯一symbol/date完成产物，主价格按本轮配置重估，**不是供应商账单，也不是全链费用**。

| 分项 | 记录tokens / 估算USD |
|---|---:|
| 主输入（cached已含在prompt） | 8,768,846 / $9.8247 |
| 主输出（reasoning已含在completion） | 8,315,430 / $37.1450 |
| 主模型合计 | $46.9697 |
| 挑战者记录用量合计 | $3.1749 |
| DA记录估算合计 | $50.1446 |

主输出占主模型估算79.08%、DA总估算74.08%；reasoning6,024,641约占主completion72.45%。推导非reasoning差额2,290,789不是原始落盘正文的精确token向量，不把约$10.233等同可实现节省。近7日总费下降22.03%，每份仅下降0.72%，主要是分析数量减少，不能归因工程提效。

离线抽查12-15 META/NVDA/GIS完成产物：completion/reasoning分别27718/20773、27330/20434、12959/6117。checkpoint是解析和程序增补后的JSON，隐藏推理正文未存；pretty→compact只少约1.2KB，**生成后压缩不返还已产生tokens**。三份不是全量分布，P50未知。完成/finish=stop也不保证契约有效。

消费者核对与保留边界：

| 字段/结构 | 已定位消费者 / 作用 |
|---|---|
| direction、score、rating、_debate | 仓外adapter.py:191–254、signal_gate.py；分档/置信，不能以方向没变就停挑战者 |
| execution_plan、key_levels、价格/风险/失效条件 | 仓外adapter.py:257起、Skill执行计划/Tripwire消费者；影响执行与退出保护 |
| bull/bear thesis、evidence、claim_type、strength | adapter.py:59起、ic_writer.py、signal_gate.py、llm_synth.py；条件、IC与质量，不是无读者叙事 |
| causal_chain、risks、executive_summary | app/core/obsidian_writer.py:478起、桥接/挑战者；展示和风险契约 |
| evidence_gaps、data_quality_note、事件身份/时效 | llm_synth.py、quality_shadow.py、app/event_stream/instructions.py；质量、证据与事件约束 |

仓外 `/root/.hermes/skills/deep-stock-analysis/scripts/config.py:242–274` 保留11-17用户「不要限制模型自身能力」裁决：thinking默认开启，budget默认0、无帽max_tokens默认131072。`llm_synth.py:2705–2758` 在正budget时总max_tokens=budget+8000，推理和正文共享completion上限；机械降总cap可能先截推理/无正文。源码接线已核，不声称历史每次网关都执行了某个thinking_budget。

**本轮不删价格/单位/证据数字来源/时效/否决缺口/失效条件，不改提示、budget或挑战者条件化。** 145份SKIP挑战者约$0.866（DA估算1.73%），收益小且置信/风险有消费者，不能据此停用。若将来另批预算或正文压缩，须先预注册完成率、契约/失效条件覆盖、输入输出分开归因和交易质量对照；不能以平均tokens或一次短输出过门。

未知：主重试/覆盖重跑、早期失败挑战者、外部Agent会话成本、供应商实际付款和精确P50；不为补未知新增收费调用。

## 6. 结构选择与新字段登记

- 保留Playbook唯一下单/持仓管理路径、冻结主管线新仓但保留scan_loop、独立退出快循环、Push Hub默认无料不推。慢报告不与退出强行合并，也不新增共享线程池。
- `FULL_CONTEXT_REUSE_SHADOW`仍默认关闭；current error_alert保留receipt-only系统兜底，不因历史双扫故事再停告警。
- 两核RTH CPU忙均值41.31%、load1峰值6.66表明有争用，不证明持续满载；GC实际直接5201ms记录1条，不把摘要重复计42次。本轮未扩容/杀进程/迁Hermes或加资源帽。
- 新state字段：`replay_inputs_sha256`，写方/读方均为 `capital_flow_daily_aggregate.trigger_replay`；旧键保留，缺新键仅重算，不影响交易。
- 新report字段：`trade_outcomes`、`events.expected_next_session/next_session_match`、`measurement_coverage`；写方为只读report组装，消费者为本轮人工审计/定向测试。已有registry只引用工具路径；未新增执行消费或阈值。仓内搜索与18项相邻消费者测试不是所有仓外动态消费者的零引用证明；新增字段保留原schema v1及旧字段语义。

## 7. 验证凭据

主审此前定向束：`tests/test_capital_flow_replay_gate.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`＋`tests/test_shadow_artifact_consumers.py`，63P，日志 `/tmp/profit_cost_closure_regression_20261216.log`；当时资本流14项，随后补文件缺失×空/非空事件4个反例及position-night去重断言。最终独立验收另列本节追加记录，不把旧63P冒充最终版。

资本流首轮故障注入曾1F/13P：直接覆盖SQLite主文件未保证SQL读取失败，改为临时DB改表名形成确定性缺表；断言未放宽，随后14P（`/tmp/capital_flow_inputs_regression_20261216.log`）。缺文件4个反例再验证合法空事件不能冒充不可读输入。所有合成DB/state/verdict均在临时目录，生产输出不写。

五工程文件py_compile、未定义名称与限定diff-check最终rc0，静态日志 `/tmp/profit_cost_closure_static_20261216.log`。

### 7.1 最终独立验收：67P，主审核日志与产物

非实现者 `profit-closure-verifier` 核读最终五文件，三文件测试 **67P、exit0、13.81s**：资本流18＋canary报告31＋相邻消费者18。日志 `/tmp/profit_cost_independent_20261216.log`，主审已核 collected67及最终67P；不把主审早期63P与独立67P相加冒充130个不同测试。既有pytest_asyncio默认scope弃用警告保留，未为此改配置。

```bash
PYTHONPATH=. ./venv/bin/python -m pytest tests/test_capital_flow_replay_gate.py tests/playbook/test_overnight_gap_budget_canary_report.py tests/test_shadow_artifact_consumers.py -q
./venv/bin/python -m py_compile scripts/capital_flow_daily_aggregate.py scripts/capital_flow_replay.py scripts/overnight_gap_budget_canary_report.py tests/test_capital_flow_replay_gate.py tests/playbook/test_overnight_gap_budget_canary_report.py
./venv/bin/python scripts/check_undefined_names.py scripts/capital_flow_daily_aggregate.py scripts/capital_flow_replay.py scripts/overnight_gap_budget_canary_report.py tests/test_capital_flow_replay_gate.py tests/playbook/test_overnight_gap_budget_canary_report.py
```

### 7.2 最终真实只读报告与独立复算

最终报告 `/tmp/profit_cost_canary_verified_20261216.json`，generated_at UTC2026-12-16T01:10:29.166752（CST09:10:29），只读 `report.run(DB,KLINE)`、rc0。主审已核完整JSON：4事件/4去重仓位夜/3ET日、4个净额已知、次交易日匹配4/4、缺口0、未知0、excluded MSFT1、pending0。旧数学结果逐项不变：sum_delta_net=−45.7175、ex-max=+10.0690、winner-miss75%。

| 原交易 | 已平仓合并毛额USD | 已平仓合并净额USD | 血缘 |
|---|---:|---:|---|
| AMZN1972 | −106.44 | −112.67 | partial_reductions_combined=true |
| GOOG2001 | −158.40 | −164.59 | 同上 |
| MSFT2007 | +70.14 | +64.04 | 同上；日内excluded，不是隔夜事件 |
| PDD2014 | −5.35 | −11.67 | 同上 |
| META2038 | NULL | NULL | 未平仓最终未知 |

四笔已平整仓已知净额合计−$224.89（包括日内MSFT），是描述性交易结果，不是canary因果增量；不与−$45.7175单夜反事实或META中途减仓净额相加。

5/5数量恒等（原始−remaining=trim），四笔已平原数量21/17/8/42已合并；META仍剩2、原6在plan。真实减仓腿退出费各约$1.99～$2.10；合并交易费用 entry＋partial_exit＋final_exit 与四条账本一致。4个隔夜delta/滑点/退出费/日K开盘价独立逐项复算一致；未补经济列、未重复入场费。现役无次日盘前退出案例，该边界只由临时库反例验收，不能写成自然样本。

按减仓date_et日聚类：日均delta_net为+5.4809、−0.8928、−55.7865，n=3；等权日均−$17.0661，SE19.4474、Student-t95%区间[−100.7416,+66.6093] USD/日，近似80% power MDE100.0428 USD/日（`(t_0.975,df2+0.841621)*SE`）。主审复算一致。区间跨0且样本远未达标，只作探索性不确定性描述，不能用小样本t或MDE宣称有效/证伪。

资本流生产现有数据指纹只读调用两次相同，并与源码bytes＋load_events JSON手工公式相符；有效事件1345。没有运行生产aggregate/replay、没有改state/verdict，也没有证明下一自然cron已经采用新键。

```bash
PYTHONPATH=. ./venv/bin/python scripts/overnight_gap_budget_canary_report.py
PYTHONPATH=. ./venv/bin/python -c 'from scripts.capital_flow_replay import input_fingerprint; print(input_fingerprint())'
```

以上report命令无 `--output`，仅打印；如未来需存生产产物另循现有作业合同，不把此次 `/tmp` 凭据冒充自然定时产物。

## 8. 自然验收与回滚

- 本轮无重启需求，不创建新cron：capital_flow等待原07:00 CST工作日tick；验日志是否旧state重算/新指纹落盘、成熟输入是否刷新、失败stderr/rc是否可见。未完成自然tick，不能写「生产去重已验收」。
- canary继续原实臂/报告链，累计≥30 position-nights∧≥10 ET日后再按原门评价；日K质量缺口不能计作可信次日证据。F1-a启发式信号/前瞻影子与执行过滤仍另裁，不因本轮补报告获授权。
- RFC-228 W2仍等新的自然竞态，不制造交易、不主动轮询、不回填历史。资本流、输出成本与W2不是同一个验收门。
- 回滚本轮测量改动：在保留当前工作区并核对归属后，逐文件逆向撤销本轮5文件差异；不覆盖其他Agent/Obsidian在途产物。无需删除生产state/verdict；缺新键/不同指纹会按需重跑。不要使用广域checkout/reset/clean。
- 如仅回滚本轮代码，不等于关闭已批准的RFC-225实臂；关闭实臂须按原RFC另批env变更＋授权重启＋启动冒烟，已成交减仓不反向补仓，历史账本不改。

**收口标准：工程测量修正和离线论证完成≠自然cron已验≠经济盈利已证。**

## 9. 独立复核（2026-12-16）：资本流方向成立，canary 有一项新增边界回归

非实现者只读复核当前 5 个工程文件，未改实现/config/env/cron/DB，未运行生产 aggregate/replay，
未重启或提交。

### 9.1 新发现与既存边界

1. **新增：异常/缺失 `date_et` 会中止整份报告。** `_next_session_date(day)` 直接
   `date.fromisoformat(day)`；当 `date_et=''` 时 `_next_bar` 会先取首个历史 bar，随后解析空日期。
   隔离临时库复现 `ValueError: Invalid isoformat string: ''`，因此一个坏事件会让所有正常交易的
   JSON/trade_outcomes 都产不出来。当前真实 4 事件日期合法，现网读数不受影响；建议提交前将非法日期
   路由到显式 pending/unknown，并补整份报告仍可用的反例。
2. **既存经济口径未被新标记根治：** `next_session_match=False/None` 的行仍进入 headline
   `aggregate.sum_delta_net/winner_miss`，`measurement_coverage.position_nights/known_delta_net`
   也仍计数；现有测试还明确钉住 mismatch 行贡献 34.0。保留 legacy aggregate 可以是单变量选择，
   但与「False/未知不能当合格次日证据」并列时，必须另有 matched-only 读数/合格样本计数，不能把新诊断
   字段当作质量门。当前真实报告 matched4/4、mismatch0、unknown0，所以现值未受此边界扭曲。
3. **既存重复事件边界：** 同一事件重复时经济 aggregate 双算，而 position_nights 去重；新增测试
   反而以双事件 sum68/position_nights1 固定了该不一致。它不是本批引入，但后续结算应去重或显式拒绝，
   不能拿两个字段互相验证。

资本流 actual `_replay_input_fingerprint()` 加载器已绕开测试 autouse 替换独立只读调用两次，
SHA256=`7d072b8fdae0f83edb568068aa2b78d908c7a6c3548e651a5585a3474723cb6a`、结果确定；
完整消费输入指纹、失败关闭和运行中变化不记完成的设计合理。自动测试未直接覆盖 production loader
的事实由本次真实只读调用补足证据，但下一 07:00 自然 tick 仍未验。

### 9.2 验证

- 跨批独立定向束 **362P/0F**，其中本文件 3 个测试文件 **67P/0F**；真实只读 canary 复跑仍为
  4夜/3ET日、ΣΔnet−45.7175、winner-miss75%、pending0、excluded1、matched4/4。
- 全量守卫 **70P/2F**（既存 except/config census，非本 diff 引入），不宣称全仓绿。
- 本轮结论：资本流可等自然 tick；canary 第1项建议提交前修，第2/3项至少须保留显式口径边界，
  不据此提前判经济 PASS/FAIL。
