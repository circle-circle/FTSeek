# RFC-225 · Playbook SIM 隔夜跳空风险预算 canary

> **状态**：**SIM 已激活**（2026-12-08 15:14 CST 首次激活、15:45 CST 最终代码重启，MainPID 38540，冒烟 8/8）；首个自然执行窗=2026-12-09 04:40–04:50 CST（ET 12-08 15:40–15:50），经济效果未验证。
> **用户凭据（2026-12-08）**：「同意，不能只是继续观察，当前SIM模拟交易模式，可以分析和落地方案逻辑」。
> **性质**：对 B4 record-only 原计划的**知情顺序调整**：低风险 0.15% 臂提前进入 SIM-only 风控 canary；不是收益保证、不是 REAL 授权、不修改原影子历史数据或判据常量。

## 1. 目标与唯一变量

当前滚动 14 ET 日 SIM 胜率约 78.1%，平均净盈利约 +$25.3、平均净亏损约 −$197.1。静态盈亏平衡要求平均亏损降至约 $90 以下（其他项不变的假设，不是预测）。本 RFC 只改变一个变量：

> **计划隔夜持有的 PLAYBOOK_SIM 仓位，在收盘前把个股 q99 跳空尾部风险压到 SIM 权益的 0.15% 内。**

不改变 DA/EXT 入场、方向、标的池、盘中尺寸、SL、BE、trailing、TIME_EXIT、PRE_CLOSE、REAL 权限或手动 REAL 仓。原 ACB SIM 5% 峰值回撤停新线不动。

## 2. 机械规则

- 人群：`source_type=PLAYBOOK_SIM`、有非空 `decision_id` 的开放交易；不含 PLAYBOOK_LIVE/MANUAL。
- 时点：官方 RTH 收盘前 **20–10 分钟**，复用 `get_us_close_minutes_et`，半日市同尺。
- 跳空：`abs(open_i / close_(i-1) - 1)`，最近至多 252 个观测，q99 线性插值，地板 2%；不足 60 个观测用合格标的 q99 中位数，仍不足用地板并标来源。
- 预算：`qty × current_price × gap_q99 ≤ 0.0015 × capital_state(trade_env=1).current_equity`。
- 超限时：`allowed_qty=floor(budget/(price×q99))`，减少 `qty-allowed_qty`。
- **只允许部分减仓**：若预算为 0 股或减仓数等于全仓，本 canary 不自动全平，拒绝执行并告警。
- **2026-12-09 用户收紧**：同一笔原交易**整个生命周期至多一次**，不是每日一次；已有 BOOKED/events 后跨日永久跳过。新开仓是另一笔交易，仍可最多一次。使用 RTH 市价腿和 durable exit ledger。已有未结算出场意图时，由 symbol busy/恢复流程串行化，不并发下单。

## 3. 执行与簿记契约

1. `ExitLedger.request` 仅对 `exit_scope=partial ∧ PLAYBOOK_SIM ∧ reason=OVERNIGHT_GAP_BUDGET_TRIM` 开放部分数量；REAL、compensation、其他原因均 fail-closed。
2. 部分 intent 的 `close_key=partial:<db>:<trade_id>:<entry_time>:sim-canary-20261208-v1:<ET日期>`；与原仓最终全平的 close_key 不同。
3. 成交确认量必须等于减仓量；否则保持 HELD/FILLED_UNBOOKED，不写假账。重启后由原 `_resume_playbook_exits` 恢复。
4. 部分减仓落账在同一事务内：
   - 原 `trade_records.quantity` 改为 remaining，保持开放；
   - `open_positions.size` 同步改为 remaining，并要求原方向/数量/入场价/入场时间身份匹配；
   - 原 `playbook_instructions` 不提前结清；
   - metadata 逐 intent 保存成交价、数量、毛盈亏、费用和计划输入。
5. ACK 丢失后的恢复先按 intent 去重，再校验 current quantity，禁止重复减仓。
6. 最终平仓时合并此前减仓腿：原始 quantity、加权 exit_price、总毛盈亏、总费用和净盈亏写回原交易；不新增一笔伪策略交易，不重复计数。

## 4. 与原 B4 影子的边界

原 B4 反事实假设「EOD 减仓 + 次日开盘回补」，计双腿成本；本 canary **不自动回补**，剩余仓位继续由原退出链管理。因此：

- 原 `prereg-20261208-v1` 数据、常量和历史结算不改写；已有实臂事件的仓位不再记录原 B4 新夜，标 `sim_canary_separate_ledger_rfc225`，旧夜仍照常结算；
- canary 后的实际净收益不能与旧 B4 `delta_net` 直接混算；
- 实臂评价单独按减仓事件重建「不减少」对照，只计真实减仓退出腿费用与方向性滑点，并同时报告后续原退出链的实际合并净盈亏；工具=`scripts/overnight_gap_budget_canary_report.py`（只读、无次日回补、缺费用则 delta_net=NULL）；
- 机械生效与经济有效分开验收。样本目标沿用 ≥30 position-nights ∧ ≥10 ET 日作为最低观察框架，正式结论还须日聚类/MDE、winner-miss 和剔最大贡献夜稳健性；不为求快降门。

## 5. 验收与停止条件

### 机械验收

- 默认关、未知值关；REAL 在 broker I/O 前硬拒绝；
- LONG/SHORT 均只提交 trim_qty，部分成交/恢复不多发订单；
- 减仓后 trade_records/open_positions remaining 一致，原止损监控继续；
- 最终平仓后总毛/费/净与逐腿重算一致，instruction 不漏记减仓损益；
- 首个自然窗核对实际 allowed/trim、成交回执、remaining、下一 tick 无重复单。

### 立即停止并回滚

- 任何 REAL 订单或手动仓被触碰；
- 重复减仓、账实数量不一致、最终合并净额不等；
- 减仓意图滞留导致正常退出保护未恢复；
- 经济数据按预注册判据失败则结案，不换参数重试。

## 6. 回滚

```bash
# .env.us 设置 OVERNIGHT_GAP_BUDGET_SIM_CANARY=0
systemctl restart ftseek-us
PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90
```

已成交减仓不反向补仓、不改写历史账本；关闭后只停止新的减仓。原 B4 record-only cron 与 `OVERNIGHT_GAP_BUDGET_SHADOW=1` 独立，不随本 canary 回滚。

## 7. 验证凭据

- 核心实现：`app/playbook/overnight_gap_budget.py`、`app/execution/exit_lifecycle.py`、`app/playbook/pipeline.py`、`app/playbook/pipeline_parts/{exit_monitor_flow,close_flow}.py`。
- 共享数学：`scripts/overnight_gap_budget_shadow.py` 复用上述模块纯函数，原预注册常量测试不动。
- 契约：`tests/playbook/test_overnight_gap_budget_canary.py`；相邻回归含 B4、exit lifecycle、exit recovery、多腿费用。
- 实臂结算：`scripts/overnight_gap_budget_canary_report.py` + `tests/playbook/test_overnight_gap_budget_canary_report.py`；无回补/费用缺失/多空方向/数量恒等/稳健性聚合均有契约。
- 激活前真实敞口只读快照：`/tmp/rfc225_b4_preactivation_report.json`（21 AMZN→10、13 GOOG→7、1 ASML 不变；以实际收盘前报价重算，不把该快照当成交数）。

## 8. 首夜取消/延后机械对照（2026-12-22，用户「按建议下一步」）

**范围**：复用现有只读 canary 报告，汇总既有两类时间证据：减仓当日已退出的 `REVIEW_CANCEL`，以及次日开盘前已退出的 `REVIEW_DEFER_TO_PREMARKET`。分别列出事件数、已知/未知成本数、实际减仓腿费用、方向性滑点和二者合计；缺值不补零，成本可为正或负。候选不等于节省，未重算取消减仓后的仓位、退出路径和最终净额，`economic_verdict_eligible=false`。

**验收**：原 `events/aggregate/trade_outcomes/measurement_coverage` 不变；多空方向、未知费用及混合候选有契约测试。只改报告、测试和本文档/handoff，不改实臂、生产 app、配置、cron、数据库或通知，无需重启。DA/技术趋势过滤本批不实施：目前没有冻结的减仓同时点证据与预注册阈值，不能用事后结果反推规则；后续如需 HOLD/TRIM/EXIT 信号，另在本 RFC 内预注册，不新增平行实验槽。

**首夜标记**：按带时区的 `entry_time` ET 日期与减仓 `date_et` 是否相同区分首夜、后续夜和未知；后续夜不冒充首夜，naive/缺时刻保持未知。汇总只统计上述两类原因，不把其他排除原因混入候选。

**首轮只读结果**：8 次事件中有 **2 个首夜候选**：MSFT #2007 当日退出，减仓腿费用+滑点 **$1.8630**；FCX #2065 次日盘前退出，对应 **$2.3581**，合计 **$4.2211**。这只是已经发生的减仓腿成本，不是可避免收益。原 5 个可结算隔夜样本的 `ΣΔnet=-109.5217`、winner-miss=4/5 及所有旧报告字段（除时间戳和解释文本）逐字段不变。基线 `/tmp/ftseek-rfc225-baseline.iXwuzo.json`，最终 `/tmp/ftseek-rfc225-defer-final.q9Bcz6.json`。最终 canary/report/net-basis 束 **582 通过**，日志 `/tmp/ftseek-rfc225-defer-final-tests.NcnO3p`；未跑全仓测试、未修改实臂或调度、未提交或推送。

## 9. 日聚类/功效只读增强（2026-12-23，用户「按照建议执行」）

仅增强 `scripts/overnight_gap_budget_canary_report.py` 与契约测试：新增按减仓 ET 日等权的 `delta_net` 日合计、Student-t CI80/CI95、MDE80（仓内 2.8016×SE 口径）、不完整日排除、剔最大两个绝对贡献夜、减仓费用/滑点合计及全事件首夜/后续夜/未知分布。旧 `events` 与旧 `aggregate` 字段原义不变，不自动生成 PASS/FAIL，不改实臂、cron、数据库或配置。

当前 `/tmp/ftseek-rfc225-p0.48slWJ/report.json`：6 position-nights / 5 ET 日、ΣΔnet=−$138.5158、winner-miss=5/6、pending=0；日均 −$27.7032、95%CI [−$68.4489,+$13.0425]、MDE80=$41.1149/日、effect_abs_gt_mde80=false；剔 top2 后 −$18.9251。实际费用 $12.5208 + 滑点 $4.3850 = $16.9058。样本仍不足且未遇 q99 目标尾部，不能判失败或加过滤。

验证：RFC-225 canary+report **71 passed**；旧聚合关键字段与 events 逐项比对不变。
