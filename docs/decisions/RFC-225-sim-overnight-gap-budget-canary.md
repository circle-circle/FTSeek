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
