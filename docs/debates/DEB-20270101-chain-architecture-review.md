# 议题：全链路交易流程、策略与架构的多智能体评审

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

## 背景与方法

用户 2027-01-01 令：基于最新模型的多智能体分析，检查全链路交易流程、策略与逻辑，早期设计未必最优，大胆创新但合理实施。

三路并行：**策略逻辑证伪（Kimi，独立模型）**、**架构根因（通用代理）**、**交易结果实证（通用代理，全部数字来自只读 SQL）**。本会话只能调度 Kimi 作为独立模型子代理——`glm-verifier` 与 `qwen-architect` 虽已在 `qodercli agents list` 注册成功，但未暴露为可调用类型，因此另外两路与主会话同模型，**不构成三方独立复核**，此限制如实记录。

本批落地仅限零行为变化的测量与口径修复（RFC-239）；涉及信号、门槛、出场的方向全部列入待裁决。

## 一、钱亏在哪一环（实证，2026-10-02～12-31）

PLAYBOOK_SIM 已平仓、剔除首跑批，529 笔（净额已知 520 笔）：

| 来源 | n | 毛 | 费 | 净 | 净bps | 胜率 | 死单率 | 日聚类 t / MDE80 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 全部 | 529 | -1075.25 | 2374.58 | **-3449.82** | -14.15 | 78.65% | 18.34% | -1.63 / 38.58 |
| DA | 388 | -881.95 | 1767.88 | **-2649.82** | -14.61 | 79.16% | 19.59% | -1.62 / 34.41 |
| EXT | 136 | +125.76 | 585.39 | -459.63 | -7.71 | 78.68% | 13.97% | -0.41 / 70.29 |

出场桶：`OVERNIGHT_GAP_STOP` **33 笔 -8601.14**，`SL_INITIAL` 26 笔 -2963.83；正贡献来自 TRAIL(156,+5963.61)、BE(239,+1190.87)、PRE_CLOSE(14,+669.63)。

对最大亏损桶可 join 的 21/33 笔分解：净亏 5453.38 = **持有路径 5020.26（92.06%）＋入场偏移 345.09（6.33%）＋费用 88.03（1.61%）**。

**两个反直觉结论**：

1. DA 计划价覆盖率 388/388，方向性不利偏移中位 +111.24bps、占 78.61%，但四个偏移桶净 bps 为 -36.18/+9.99/-21.36/-11.16，相关系数 r=+0.032、**非单调**。⇒ 「把入场价压回计划价」本身不是已证实的经济杠杆，与 12-22 的个案印象相反；入场质量改造必须先证明它能改变**持有路径**，不能只改成交几何。
2. 费用 9.74bps < MDE80 38.58bps，合批/抬名义额下限的改善当前**不可分辨**，只能作成本测算，不作收益承诺（<2k/3k/5k 分别影响 7/42/324 笔）。

复现：`PYTHONPATH=. venv/bin/python scripts/loss_decomposition_report.py --days 90 --out /tmp/loss.json`。

## 二、策略逻辑攻击点（Kimi，独立模型）

| 攻击点 | 证据 | 可行动作与授权 |
|---|---|---|
| RR 自我合理化：准入读原 `risk_reward`，reprice 按 `tp_mult` 重建 SL/TP，使 effective RR 约为构造常数 | `auto_execute_flow.py:1100-1188,1397-1412`、`portfolio_guardrails.py:107-114` | 原卡/再生/成交分账=纯工程；禁新增净 RR 门或复活原价忠实执行（C9/C16） |
| 反馈环因果倒置：仅因 direction 相同就称匹配未来 exit_reason 的赚钱 pattern，n≥2 即注入 prompt，缺 `pnl_net` 回退毛额却标「净额」 | 仓外 `signal_gate.py:169-196`、`strategy_memory.py:327-367,440-474` | 先离线修净额与标签；改 prompt 须冻结输入+前向 holdout+用户批准 |
| RFC-225「只减计划隔夜仓」不成立：实现只查 SIM/decision_id/时间/股数，先于隔夜资格判断 | `overnight_gap_budget.py:457-498`、`exit_monitor_flow.py:751-803` | 先补 `would_hold_overnight` 反事实；过滤实臂须修订预注册+用户裁，不得滑向 C14 |
| 4% 组合帽不是「最坏亏损」：缺止损按零、不含费用跳空、非剩余风险 | `portfolio_heat.py:59-124` | **本批已做口径披露**；改门须影子+裁决 |
| 费用事前按一进一出估，限价补单与 RFC-225 减仓会再触发最低佣金 | `admission.py:182-236`、`fee_model.py:114-186` | 先披露单腿/多腿差；不复活已 NO_GO 的风险冻结 |
| MFE/时间止损重复触发：**未证实**，规则由 `not exit_reason` 串联 | `exit_engine.py:1032-1206` | 不另建机制，按既有 canary 采样 |

## 三、架构问题与迁移顺序（架构代理）

链路：DA（仓外 pipeline）→ `playbook_instructions` → 入场线程（触发/门/reprice/确认）→ CAS/DualBroker 下单 → `trade_records`/`open_positions`（position_sync 补账）→ 出场 intent/legs（playbook_exits.db）→ 结算与复盘推送。EXT 是已批准例外：**不写指令表直接下单**。

| 问题 | 后果 | 目标形态 | 路径 |
|---|---|---|---|
| ① DA/EXT 双提交权威（`extended_hours_entry_executor.py:4615`） | 前置准入、恢复、指令漏斗分裂 | 共用 OrderIntent/提交回执，保留 EXT 时段与策略门 | 工程抽协议，EXT 切换须影子后裁决，**放最后** |
| ② 入场上帝函数 + 价格混态（`auto_execute_flow.py:385-2573`，reprice 覆盖 PI） | 门/仓位/影子耦合，计划价与执行价易混 | 纯阶段 + 不可变 planned/confirmed/effective/fill | 拆分+黄金回放；改锚另走影子 |
| ③ 退出恢复串行阻塞（`pipeline.py:3391`、`exit_lifecycle.py:943`） | 单点卡住延迟无关仓位 | 保留 durable ledger，评估/恢复/执行分 Worker | 工程抽状态机，有界并发须影子 |
| ④ 报价读模型分散（确认仅需报价却调 full-context，`entry_confirm_gate.py:1230`） | 无效计算、各环快照年龄不同 | 共享 QuoteSnapshot + 各消费者新鲜度策略 | 工程适配器；廉价确认走既有影子再裁决 |
| ⑤ 复盘重复采集（日报先生成，Orchestrator 再查） | 重复 SQL，推送与 LLM 输入可能不同版 | 单一版本化 ReviewSnapshot 供统计/LLM/渲染 | 输出不变可直接工程 |

**不可合并**：DA/EXT 策略门；确认与 reprice（现「冻结 arm 锚→确认后重定价」是正确分工）；tick 报价与日 K；日 K 已跨实例共享，无需重建。建议顺序 ⑤/④ → ② → ③ → ①。

## 四、本批已实施（RFC-239）

- `scripts/loss_decomposition_report.py`：上述损耗分解一键复跑，工程化后与原始实证结果逐项一致。
- `portfolio_heat.open_risk_detail()`：披露 `missing_stop_n` 与排除项，模块口径改为「计划毛风险」，拦截语义不变。
- 测试：`tests/test_loss_decomposition_report.py` + `tests/test_portfolio_heat.py` 追加，共 **12 passed**；空窗与身份不匹配反例已覆盖。
- 重启与冒烟结果见 handoff。

## 五、建议的后续方向（均需另行裁决）

1. **事前事件风险标记 × 隔夜资格（record-only）**：对应最大损失池 8601.14，n=33/19 个 ET 日，|日均|621bps > MDE 124bps，病灶可分辨但改善未测；与现役 `playbook_event_risk_shadow`、RFC-225 同轴，须先查注册表避免重复攒样。
2. **SL_INITIAL 早期路径失效与成交 TCA**：池 2963.83，n=26<30，只能续采+影子。
3. **复盘 ReviewSnapshot 与报价适配器（⑤/④）**：输出不变的纯工程，可作为下一批实施。
4. **反馈环净额口径离线修复**：先修标签与毛/净分列，prompt 侧变更另走冻结输入+holdout。

**不做**：不新增净 RR 门、不复活原价忠实执行（C9/C16）、不把费用合批当收益手段、不整删 UE/HK/ORB、不动 10s 退出快循环与报价新鲜度门。

## 六、未验证

- 架构与策略攻击点为静态核查，未逐条复跑测试；实证数字由子审计 SQL 产出，主会话复跑了工程化报告并确认整体/分源/分桶结果一致，未逐条重跑原始 SQL。
- OVERNIGHT_GAP_STOP 桶只有 21/33 笔可 join 计划价，分解结论对未覆盖的 12 笔不外推。
- 多智能体限制见「背景与方法」：仅一路为独立模型。

## 七、ReviewSnapshot 实施记录（2027-01-01，用户批准问题⑤）

### 实际数据流与重复面

- 原调度器 `check_daily_review`：`DailyReviewGenerator.generate()` 先按「开仓日=复盘日 OR 出场日=复盘日」查 `trade_records`，再单独查全部未平仓；汇总/六维分析后 `_save_report` 写日报 JSON 与 Obsidian，`_format_daily_review` 渲染并由 PushHub 投递。
- 推送后同一调度器调用 `ReviewOrchestrator.run_daily(push_report=False)`；`ReviewDataCollector.collect_daily()` 又以相同日期、来源与幽灵行谓词查询 `trade_records`，JOIN `playbook_instructions` 补 MFE/MAE/thesis 等 LLM 上下文，另查 `capital_state` 与当日指令数，再交 Analyst/RichContext、Renderer 和 IssueExtractor。
- 因此实际重复面是**当日交易行采集**，不是全部复盘 SQL：日报的全量未平仓查询、Orchestrator 的当前资金与指令数查询各有独立语义；日报资金段读收盘历史快照，不能与 Orchestrator 的当前 `capital_state` 合并。RichContext 另有 30 日交易、教训、日志、记忆等查询，本批不强行收口。

### 实现

- 新增 `app/review/review_snapshot.py`：同一 ET 日、同一主库路径以主库及 WAL/journal 的存在性、dev/inode、大小、mtime/ctime 为版本；进程内同版只构建一次，指纹变化或不可用时不复用旧版。两份交易投影在同一个 SQLite 读事务产生：日报保留原 `tr.*` 字段，LLM 保留原 JOIN 增补字段；已平仓、全量未平仓、费用/净额、exit_reason 与来源统计均从该版派生。
- `DailyReviewGenerator` 消费日报投影并把同一对象留在 `review_snapshot`；调度器推送后将其显式传给 `run_daily`，Orchestrator 消费 LLM 投影，不再重查当日交易行。快照构建异常时两侧均保留原查询回退。
- 周报查重与快照共用 `fingerprint_paths()`，周报生成、门限、投递开关和正文不变。无数据库 schema、交易、门限或仓外 Hermes 改动。

### 验证与边界

- `tests/test_review_snapshot.py` 4 例：同指纹仅构建一次且日报/LLM 行集、费用、净额、exit_reason、来源统计一致；迟到成交改变指纹并生成含该笔的新版；强制旧查询回退与快照路径的完整日报 JSON（Obsidian 输入）逐键一致、推送正文逐字一致；周报正文黄金文本及旧指纹算法一致。
- 联合既有复盘/渲染/Obsidian/投递测试：**818 passed, 1 skipped**；相关模块 `py_compile` 通过。
- 本批不改「已存日报只补发、不重新生成」策略，因此迟到成交不会借本批新增自动重跑 LLM/教训副作用；下一次请求快照时才按新指纹换版。日报其他诊断查询与 RichContext 非当日交易输入未纳入同一事务，避免无法证明零差时硬改。
- 未重启、未部署、未 commit/push；由主会话统一部署。

## 八、复盘检查与第二轮实施（2027-01-01，主会话 + Kimi 独立复核）

**Kimi 对第一批测量/口径改动的复核**：12 项测试通过属实；但发现两个正确性缺陷，已修复并补反例：

1. `portfolio_heat` 读取失败时只清明细、保留旧缓存，会出现「旧 total + 缺止损 0 笔」的错位。现失败路径同时作废旧缓存与明细，`open_risk_detail` 在失败时返回 `status=UNKNOWN`、`missing_stop_n=None`，`reset_cache` 同步清明细。新增回归用例复现原缺陷。
2. `loss_decomposition_report` 的名义额分桶在零名义额时除零，已加保护。
3. 口径增强：bps/胜率是净额已知的条件样本，新增 `net_unknown_gross_sum` / `net_unknown_notional` 披露被排除行的方向；实测 9 行未知净额的毛额为 **+161.98**，与复核者一致。`gross_at_plan` 符号经多空反例验证正确；Pearson 相关在实窗 382 行逐一删除后 r=0.013～0.051，未被极值主导，维持原结论。

**复盘快照（架构项⑤）已实施**：`app/review/review_snapshot.py` 以同一 SQLite 读事务产出日报与 LLM 两种投影，交易库/WAL/journal 指纹变化即换版，异常回退旧查询；未强并语义不同的资金、指令数与 RichContext 查询。旧路径与快照路径的完整日报 JSON 逐键、推送正文逐字一致，周报黄金文本一致。

**主会话验证**：`test_review_snapshot.py` + 损耗/风险/周报共 **32 passed**；daily_review/orchestrator/review_bundle 选择器 **8 passed**（子审计报告的周边 818 passed 未全量复跑）。

**部署**：MainPID **2962408**，启动冒烟 **8/8**，AAPL14/ASML1/TSM6/NET2 四个未平仓一致，无在途出场。未提交 commit。

**仍未做**：架构项①–④（DA/EXT 提交权威、入场函数拆分、退出恢复并发、报价适配器）与全部策略方向；它们需要各自的影子/裁决流程，不因本轮工程进展顺利而提前。

## 九、QuoteSnapshot 实施记录（2027-01-01，用户批准问题④）

### 实际取数路径对照

| 路径 | 字段与时间/报价龄 | 降级与异常 |
|---|---|---|
| 确认 `_current_quotes` | 仍直调 `get_full_market_context`（Futu 主路取 800 根 1m＋60 根日 K）；`last=price`，盘口优先 `lv3_bid/ask`，有效双边才算六位小数 mid；`ts=ctx.timestamp` 为 full-context 完成时 ET naive 串，本身无新鲜度门 | full-context 内 Futu→TwelveData；确认侧无价/异常返回 None，proxy/缺失/交叉/非法盘口保留 last、mid=None 并标 `book_status` |
| 既有确认双源影子 | 仅开关开启且每标的 30s 节流时调用一次 `router.get_quote`；原记录 `cheap_price=price`、`cheap_ts=timestamp`，不参与确认判定 | router 异常/无效价只落 ERROR；主 full-context 结果不变 |
| `MarketDataRouter.get_quote` | Futu：`price/bid/ask/update_time/timestamp(Unix 收取秒)/quote_age_ms`；Finnhub：`price/timestamp(上游成交 Unix 秒)`，无盘口；TwelveData：`price/timestamp(本地 naive ISO)`，无盘口 | Futu→Finnhub→TwelveData，期权仅 Futu；非 US/OTC 短路，全失败 None |
| 入场 reprice/MOM | 复用 trigger full-context 或有界取 full-context；价格 `price`，盘口 `lv3_*→bid/ask→price`；龄优先 `lv3_quote_age_ms→quote_age_ms`，复用 ctx 加墙钟 elapsed | 既有 30s 严格 `>` 门，缺龄/判定异常 fail-open；本批未接 |
| 退出监控 | 批量报价→逐仓 `get_quote`→最近成功缓存；价 `last→price`，缓存按收取时刻 120s 可用，30s 仅降级日志；large-move 另用 `source_asof/update_time` 与 L1 book 龄 | 批量/单取均有界；缓存超龄按无价，普通退出不加新鲜度门；本批未接 |

### 适配器与接线边界

- 新增 `app/data/quote_snapshot.py`：不可变 `QuoteSnapshot(symbol,bid,ask,last,mid,quote_ts,received_ts,age_seconds,source,is_stale,degraded_reason)`。价格单位 USD/股，为零差遥测保留源 JSON 数值类型；`quote_ts` 保留源 `timestamp/ts`，`received_ts` 为 Unix 秒，`age_seconds` 为秒。龄优先复用 `lv3_quote_age_ms/quote_age_ms` 除以 1000，否则由 `source_asof/update_time`（naive 按 ET）或带明确时区的 `timestamp` 计算；未知为 None，不猜时区、不把负龄钳零。
- `is_stale` 仅按调用方阈值做严格 `>` 描述，无阈值或无龄为 None；`degraded_reason` 完全由调用方传入。适配器不持有 router、不取数、不新增网络/券商调用，也不判 proxy、交叉盘口或降级源。
- **只接入 `entry_confirm_quote_path_shadow` 的 cheap 侧**：复用原 `get_quote` 返回对象和原节流时钟，`cheap_price/cheap_ts` 改从快照读取。确认主路径仍取 full-context；auto-execute 与 exit 决策路径未接，因为盘口回退、缓存收取龄与交易所龄口径不同，硬接无法证明同字段/同顺序/同异常行为。

### 验证与未做

- `tests/test_quote_snapshot.py`：注入时钟、毫秒→秒、ET/UTC 时间、未知/非法龄、调用方阈值与降级原因、无盘口新门；6 组 cheap 输入对接线前算法做完整 JSON 逐键黄金对拍（含数字字符串、0、bid/ask 异常），另钉 `_current_quotes` 返回字典不变。首轮黄金测试发现 `price=0` 被真值回退改为 None，已修为保留 0 后复跑通过。
- 确认门/双源影子/reprice/执行循环定向 **194 passed**（命令：`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_quote_snapshot.py tests/test_d2_d3_shadow_instruments.py tests/test_entry_confirm_gate.py tests/test_entry_confirm_live_wiring.py tests/test_entry_confirm_observability.py tests/test_entry_confirm_direction_persistence.py tests/test_entry_confirm_fast_dispatch.py tests/test_entry_delay_confirm_shadow.py tests/test_entry_confirm_chase_cap_evidence.py tests/test_entry_confirm_net_evidence.py tests/test_rfc170_chase_shadow.py tests/test_reprice_quote_age_gate.py tests/test_entry_execution_loop.py`；日志 `/tmp/ftseek-quote-snapshot-entry.log`）；未改的 router/退出缓存邻近测试 **27 passed**（命令：`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_market_data_caliber.py tests/test_market_data_prewarm.py tests/playbook/test_exit_price_bounded_fetch.py`；日志 `/tmp/ftseek-quote-snapshot-router-exit.log`）；`py_compile` 与 scoped `git diff --check` 通过。
- 扩跑 `test_entry_data_bounded_fetch.py` 为 **155 passed / 5 failed**，单文件复跑同 5F（trigger/trigger_quote 边界未达与 empty-positions 调用期待）；额外非接入面 `test_large_move_exit_reachability.py` 单跑 **3 passed / 20 failed**。这些文件及对应决策链未被本批修改，未顺带修复，也未据此宣称全仓绿。
- 未跑全仓 pytest；未切换廉价确认取数、未改触发/通过结果或任何新鲜度阈值，未删除影子，未重启/部署/commit/push，由主会话统一部署。

## 十、部署回执与 RFC-240 草案（2027-01-01，主会话）

- **第三轮实施（架构项④）**：`app/data/quote_snapshot.py` 统一报价读模型（USD/股，received_ts 与 age_seconds 为秒，stale 严格大于调用方阈值，未知为 None），只接入既有 cheap 双源影子；reprice 与退出路径**未接入**，因为盘口回退顺序与缓存龄/交易所龄口径不同，无法证明纯重构。确认主路径的取数、门限与结果不变。
- **主会话复跑**：`test_quote_snapshot.py` **16 passed**；entry_confirm/quote_path 选择器 **193 passed**；上一段快照与复盘测试见 §八。
- **部署**：MainPID **2965528**，启动冒烟 **8/8**，四个未平仓一致，无在途出场。
- **RFC-240（隔夜事件风险×隔夜资格）已写草案**：`docs/decisions/RFC-240-overnight-event-risk-eligibility-shadow.md`，复用现役事件影子与 RFC-225 资产、先补 `would_hold_overnight` 反事实、判据预注册。**未激活**，不新增采集/cron，需用户单独裁决并先核注册表编额。
- **剩余**：架构项①②③（DA/EXT 提交权威、入场函数拆分、退出恢复并发）与反馈环毛净标签；均未实施。全部改动未提交 commit。
