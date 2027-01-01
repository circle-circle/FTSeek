---
title: 12-28 交易日的入场/出场/指令链合理性只读审计
status: draft
module: cross
related_code: app/playbook/exit_engine.py, app/risk/position_exit_monitor.py
related_deb: [DEB-20261122-trading-system-full-chain-and-survival-review, DEB-20261125-flat-all-empty-spin-and-deploy-ledger-reconciliation, DEB-20261212-uber-roundtrip-incident-and-execution-chain-fixes]
related_okr: OKR-2026-11
tags: [audit, entry, exit, instruction-chain, flat-all, shadow]
updated: 2026-12-29
---
# DEB-20261229 · 12-28 入场/出场/指令链合理性只读审计

> 状态：**分析建议 / 未预注册 / 非实施授权**。本文只落读到的事实与判据候选，不改 `app/`、config、db、cron。
> 时点：2026-12-29 CST（复核对象 = ET 2026-12-28 交易日会话，含 12-29 凌晨 ET 收盘后簿记）。
> 前序：`DEB-20261229-full-chain-and-records-review.md` §3/§6-7（MU FLAT_ALL 竞态、REAL 回灌）、
> `DEB-20261229-layered-architecture-review.md` §975/§991（组合 FLAT_ALL 层权威）、
> `DEB-20261228-sim-payoff-and-plan-drift.md` §2/§9（原卡价 ≠ 成交有效价）、
> `DEB-20261119-da-reasoning-chain-audit.md:525`（peak=99999.496 已由 broker 快照复核；11-21 07:26 CST
> 净值 96,889.835 ⇒ 账户级回撤 3.1097%，即越界边界当日已成立）、
> `DEB-20261212-uber-roundtrip-incident-and-execution-chain-fixes.md` §1/§2 C/D/F（UBER 31 秒往返事件、
> FLAT_ALL 无推送已补、入场闸不查组合回撤态 = D 设计缺口、F 竞态根因"留另批须影子+裁"）、
> `DEB-20261125-flat-all-empty-spin-and-deploy-ledger-reconciliation.md` §1A/§2（组合止损空转已降噪，
> 结构性问题**显式移交** `DEB-20261122-trading-system-full-chain-and-survival-review.md` F1 待裁）。
> 本文对 FLAT_ALL 的部分**不是新立案**（立案归 F1，事件归 DEB-20261212），补的是：触发窗口普查、
> 分层地图缺登记的核对、以及两处前序条目未记录的实测后果（陈旧行 / 刚成交新仓，见 §8）。

## 1. 结论

12-28 的**入场纪律成立**（不追价、门真拦、弃单是全日最好的一击），**出场机制按配置成立但配置把该日全部平仓送进零边际桶**（5/5 笔 `SL_BREAKEVEN`，捕获 0.046–0.055R vs 卡面 1.5R），而**指令链钱路径上最值钱的一条**是：组合级 FLAT_ALL 的账户级锚常态越界（12 月 20,000 条净值快照 **96.4% 处于越界侧**），保留日志窗口内 9 次触发全部打在当日新开的 Playbook 仓上 —— 该项已属 `DEB-20261122` F1 待裁 + `DEB-20261212` 事件立案，本文补的是量化普查与两处新实测后果（1 次真平 63 秒的刚成交仓、1 次下单失败仍占用 30 分钟保护窗）。

样本只有 6 张 DA 卡 / 4 笔成交，不足以做任何策略裁决；本文全部结论都限定在**机制与口径层**，不外推为 edge 判断。

## 2. 当日事实台账（可核）

成交（`trade_records`，source_type=PLAYBOOK_SIM）：

| id | 标的 | 方向 | 入场(ET) | 出场(ET) | 数量 | 净额 | 出场原因 | 归属 |
|---|---|---|---|---|---:|---:|---|---|
| 2110 | US.AVGO | LONG | 12-24 08:04 | 12-28 14:27 | 12 | −6.82 | SL_BREAKEVEN | extended_hours_entry |
| 2114 | US.MSFT | LONG | 12-28 08:39 | 12-28 09:33 | 10 | +7.45 | SL_BREAKEVEN | extended_hours_entry |
| 2116 | US.ORCL | SHORT | 12-28 09:47 | 12-28 11:26 | 49 | +10.05 | SL_BREAKEVEN | playbook_sim |
| 2117 | US.COIN | SHORT | 12-28 09:47 | — | 19 | — | 未平 | playbook_sim |
| 2118 | US.META | LONG | 12-28 09:52 | 12-28 10:03 | 7 | +8.29 | SL_BREAKEVEN | playbook_sim |
| 2119 | US.MU | SHORT | 12-28 10:01 | 12-28 10:50 | 7 | +10.15 | SL_BREAKEVEN | playbook_sim |

- 当日平仓 5 笔：净 +$29.12 / 毛 +$52.11 / 费 $22.99 → **费毛比 44.1%**（`data/reviews/REVIEW_2026-12-28.md`）。
- 加 COIN 跳空预算减仓 40 股 @98.10（净 −$37.91，见 §7）→ 日报口径**合计已实现可核 −$8.79**。
- DA 指令 6 张（COIN/ARM/MU/BWXT/META/ORCL），成交 4、`skipped` 1（ARM）、`missed` 1（BWXT）；EXT 盘前成交 2 笔（MSFT/AAPL）。
- 出场账本健康：12-28 共 6 条 exit_intent 全 BOOKED，全库 639/639 BOOKED、981/981 legs TERMINAL。

## 3. 入场侧：判定成立，两处标签错

**成立的部分（逐条有凭据）**

- 论点质量：4 张成交卡都带事件锚 + 具体价位 + 证伪条件（COIN 被盗 $80M 后首个交易日、ORCL OpenAI Q4 未达 + CDS 新高、MU NAND+出口管制、META beta 回调 + Muse 新闻簇）。
- 承接而非追价：成交价对计划价偏离 ≤0.08%（COIN +0.06% / MU +0.08% / ORCL 0.00% / META −0.02%），4 张成交卡全为 FADE_SHORT / PULLBACK 承接。
- `chase_cap` 是真门：US.MU 于 22:45:01 / 22:47:28 CST 两轮被拦（下单价 $733.53、$735.00 越过禁追线 $738.00，enforce=ON），第 3 轮价格弹回帽上才于 10:01:30 ET 成交 $741.398 → 拦的是"追空跌势"，不是空转。
- **ARM 弃单是全日最好的决策**：entry_confirm 于 10:58:32 ET 武装、11:00:57 ABANDONED（`abandon_cause=reversed`，2 票逆向，成本 −0.0655%）。用 1 分钟 K 复算弃单后路径：SHORT@183.22 最大不利 **−2.56%**（187.91），收盘 187.12 即 **−2.13%**，且卡面止损 193.30 全日未触及 —— 即"不是止损会救它，是门救了它"。

**标签/口径错的两处**

- **BWXT 死因归错**：指令记 `未触发 (no_trigger: 盘中价格未突破入场确认条件)`，但当日绑定拦截是**低 ATR 门**（`logs/ftseek_us.log-20261229:1860`，`atr=0.0298 < 0.03`，见 `app/playbook/pipeline_parts/trigger_flow.py:469`）；且 1 分钟 K 全日最低 139.76，从未触及计划 138.80。"被门拦"与"价未到"是两种漏斗死因，混写会让后续按 skip_reason 结算的口径失真（同族先例：`DEB-20261228-sim-payoff-and-plan-drift.md` 的 chase_cap 归因分流）。
- **EXT 臂不在指令台账内**：MSFT/AAPL 两笔（08:39/08:49 ET，`research_watchlist`）在 `playbook_instructions` 里**零卡片**（全库 `decision_id LIKE 'EXT-%'` = 0 行）。当日 6 笔成交有 2 笔无指令级几何可对，R0 coverage 0.75 / valid 3 of fills 4 与此同源；也与现役队列 P1-A（表现/assignment 不可干净分离）同一条线。

## 4. 指令卡几何：`risk_reward` 是桶常数，不是赔率主张

卡面几何**完全由波动率桶推导**，与论点结构位无关：TP = entry ± `tp_multiplier` × 止损距离（`config/playbook_horizon.yaml:427-459`，high 桶 1.5 / medium 桶 1.8），止损 = ATR×倍率 clamp[ceil] 再对空头加 `short_widen_pct`。

| 标的 | 桶 | 止损距离 | 卡面 rr | 桶 tp_multiplier | 论点原定 S/T |
|---|---|---:|---:|---:|---|
| COIN | high | 5.50% | 1.499 | 1.5 | 101.20 / 94.00 |
| ORCL | high | 5.50% | 1.500 | 1.5 | 121.60 / 113.40(MA10) |
| MU | high | 5.50% | 1.500 | 1.5 | 780 / 706 |
| META | medium | 4.50% | 1.800 | 1.8 | 708.0 / 744.0 |
| BWXT | medium | 2.45% | 1.93 | 1.8(取整) | 135.40 / 145.37 |

- 因此 `risk_reward` 列**零信息量**：它是 `vol_bucket` 的确定性函数。全库凭据 —— 11-01 起成交卡中 rr 恰=1.5 有 **175 张**、恰=1.8 有 **49 张**，止损距离直方图堆在 5.5/5.0/4.5% 三个尖峰。
- 计划赔率从未被执行：已结算 990 张卡中**仅 10 张触及卡面 TP**；`trade_records` 全库 `TAKE_PROFIT` 出场 **3 笔**；11-01 起出场结构为 `SL_BREAKEVEN` 160 / `SL_TRAIL_LOCK` 106。真实策略是"±0.35% 保本了结 + 5.5% 硬顶"，而不是卡上写的 1.5R 波段。
- 与 `reprice_audit` 的 `planned_risk_reward`（COIN 1.769 / ORCL 1.733 / MU 1.643 / META 1.25）合看：卡面 rr 与原始计划 rr 的差是**夹到桶常数**的产物，不能当边际证据。
- 一处值得裁决的反差：high 桶 `sl_ceil_pct=5.0` 的注释自陈依据是「>5% 胜率仅 14%」的研究上界（`config/playbook_horizon.yaml:413`），但空头加 `short_widen_pct=0.5` 后**实际止损恒为 5.5%**，落在该上界之外（COIN/ORCL/MU 三笔空头全部 5.50%）。这是"注释引用的判据被同段参数系统性越过"，属口径不一致而非已知亏损源。

## 5. 质量与风险层：DA 自己的置信度和证据强度没有进入钱路径

12-28 四张成交卡 confidence = 35 / 35 / 50 / 70，`evidence_tier=UNKNOWN`、`evidence_gaps 7–8`，但风险预算几乎相同：MU 35 分 → $285.18，ORCL 70 分 → $313.60（差 9%）。机制是显式设计而非疏漏：`app/playbook/instruction_generator.py:63` 写明「主路径 conf_factor=1.0」，公式 `risk_amount = risk_base × risk_pct × regime_mult × water_mult × conf_factor`（`:58`）。

⇒ 评分链在**方向与论点上被消费**（DA 决定做空/做多），但在**仓位上被装饰化**。若有意如此，应显式登记为设计决定（现无任何文档说明"DA 置信度不参与 sizing"），否则它是一处静默的"有信息不用"。

质量门本身退化（三条独立证据）：

- `ok_dimensions` 恒 =19：09-01 起 983 行全部 19；12-08→12-28 每日 `COUNT(DISTINCT ok_dimensions)=1`。违反 AGENT.md 军规「新增落库字段必带基数自检」。
- **单位错配（第五例候选）**：写入端 `app/playbook/pipeline_parts/instruction_builder.py:524` 是**计数**（`sum(v == "ok")` → 19），消费端 `scripts/da_forward_edge_scorecard.py:95-96` 按**位掩码 popcount** 解读 → 同一个 19 被读成"3 维通过"。同一列两套量纲，正是军规「单位混装」的形态。
- 真信号存在但无判分消费方：META `source_failed=["news"]` → `effective_ok=18`，而卡面仍 19/19 且照常下单；`effective_ok` 唯一读者是展示层 `app/core/obsidian_writer.py:579`。
- 守卫有覆盖洞：`scripts/shadow_field_cardinality.py` 的 DA 指令采集面只有 score / score_band / confidence_semantic，**不含 ok_dimensions**，且 `data/field_cardinality_baseline.json` 的 8 项 degen 豁免里也没有它 ⇒ 这类塌缩不会在当晚 W2 触发告警（不是"已知病灶静默"，而是"未在采集面"）。

## 6. 出场侧：机制按配置正确执行，配置把全日送进零边际桶

**机制读数（无异常）**

- 触发线 = 成本 ± (`breakeven_fee_cushion_pct` 0.15 + `breakeven_slip_cushion_pct` 0.20) = **0.35%**（`config/unified_config.yaml:1655-1662`；分类线同口径 `app/playbook/exit_engine.py:641-651`）。
- 捕获效率：MFE 0.40–0.78% → 实际捕获 0.24–0.28% → **realized_R +0.046 ~ +0.055**（vs 卡面 1.5R）；单笔净 $7.45–$10.15，单笔费 $4.14–$4.40。
- 出场执行链干净：MSFT/META/AVGO 走 `LIMIT CANCELLED_ALL → MARKET` 兜底腿（`breakeven_limit_timeout_s=3`），成交价反而优于保本线；MU/ORCL 限价直接成交。5 笔保本出场的日志全部 `src=futu_lv3_push` ⇒ **当日没有用兜底价做退出决策**（尽管全天有 150 次"取价降级"告警）。
- 一处口径不对称（观察项，非缺陷）：入场 reprice 侧对 30s 过龄报价拒单（`reprice_quote_age_max_ms: 30000`），出场评估侧容忍同龄报价。

**但按宽窗看，该臂净贡献≈0，钱来自另一臂**（`PLAYBOOK_SIM`，12-01 起已平仓，含估费）：

| 出场臂 | n | 净额 | 均值 | 负笔 |
|---|---:|---:|---:|---:|
| SL_BREAKEVEN | 69 | +82.59 | +1.20 | 10 |
| SL_TRAIL_LOCK | 49 | +2,043.74 | +41.71 | 2 |
| DEAD_SIGNAL_EXIT | 11 | −68.84 | −6.26 | 2 |
| OVERNIGHT_GAP_STOP | 9 | −2,019.88 | −224.43 | 9 |
| SL_INITIAL | 3 | −330.33 | −110.11 | 3 |
| PRE_CLOSE_EXIT | 3 | +76.03 | +25.34 | 0 |
| PORTFOLIO_DRAWDOWN_HARD_STOP | 1 | −8.30 | −8.30 | 1 |

12-28 五笔全落在均值 +$1.20 的那一臂，而当日合计已实现为 **−$8.79**（减仓腿吃掉全部毛利）。这正是 `unified_config.yaml:1891` 段自陈的 RFC-188 靶点（MFE∈[0.4,0.8) 人群 85.8% 死于保本、均 +0.074% < 往返费 11.9bps）。

**诚实的反面（防止把本文读成"保本出场错了"）**：用 1 分钟 K 复算，12-28 当日保本出场事后是**对的** —— 若持到收盘 MU −0.66%、ORCL −1.16%、MSFT −0.06%、COIN 余仓 −0.84%，只有 META 少赚 +0.42%。单日不构成改判据的证据。

**该轴已有前向仪器，且当前不许动参数**：`config/unified_config.yaml:1899-1906` + cron `39 6 * * 2-6`，产物 `data/shadow/exit_staging_shadow_settle.json`（12-28 17:39 ET 结算）：primary 目标桶 55 仓 / paired 仅 10 / **45 全右删失**，Δ +15.39bps、日聚类 t=1.97、CI80[+5.36, +25.41]，`verdict=INSTRUMENT_INCOMPLETE`。

**但仪器自身有一个治理问题需登记**：`sample_gate=true` 走的是**时间分支**（`elapsed_calendar_days=26 ≥ 14`），而 `instrument_complete=false` 使 `mechanical_result=null` ⇒ 该影子处于"样本门按日历日已过、判据仍不可结、无死线"的悬空态，且主桶 55/55 被删失这一事实本身未被列为需归因的仪器缺陷。按宪章「影子/证伪事项到期必须当日结算入注册表」，建议补一条 censoring 根因 + 死线（属尺子治理，不是交易行为变更）。

## 7. 台账与净额口径（同日两个"可核"数）

- `data/reviews/REVIEW_2026-12-28.md` 记 +$29.12（不含减仓腿），`data/reports/daily_alert_summary_2026-12-28.md` 记 −$8.79（含 −$37.91）。分账设计本身正确（`app/review/daily_review.py:1190` "禁止双算"），但**两处都自称"可核"**，读者会得出相反结论；建议日报侧在"合计已实现可核"旁显式标注口径差。
- 部分减仓后原仓行的表示**不统一**：COIN(2117) 直接把 `quantity` 改为 19、减仓腿另记 −$37.91 于 `metadata_json.overnight_gap_budget_canary.events`；AVGO(2110) 走 RFC-225 合并路径，把 `quantity` 复原为 12 并加权出场价（`app/playbook/pipeline_parts/close_flow.py:362` + `app/playbook/overnight_gap_budget.py:197`，实测合并加权出场价 399.765 = (398.32×6 + 401.21×6)/12，fees 6.1608）。数学各自自洽，但同一张表的 `quantity/pnl_net` 有两种语义，R0/净额切片按 quantity 聚合会串味（与 P1-A 净额口径未闭同源）。
- 指令级 MTM 与已落账净额并列易误读：COIN 卡 `outcome=holding, pnl=-48.38`（盯市）与已 BOOKED 的 −$37.91 不是同一口径 —— R0 回执"早期 2/2 口径不引用"的约束应同样适用于报表。
- 日报"3 错误"读数**不是干净的 ERROR 普查**：`scripts/daily_alert_summary.py:207` 把行内含「异常」子串也算 ERROR，故 12-28 的 3 中仅 2 条是 CRITICAL（FLAT_ALL 与方向校验失败），第 3 条来自 INFO 行文本命中。属测量口径项，与交易无关，但会污染"错误数"趋势。

## 8. 组合级 FLAT_ALL：常亮触发条件（本文最高优先级发现）

**现象**：`app/risk/position_exit_monitor.py:646` 用 `(peak_equity − equity) / peak_equity` 作账户级回撤，`:659` 与 `risk.portfolio.stop_drawdown_pct=0.03`（`config/unified_config.yaml:2381`）比较即触发 FLAT_ALL；而 `app/risk/capital_safety.py:212` 的 peak **只升不降**（06-23 已删除运行时重置后门）。

**锚点是真的，不是脏数据**：peak=99,999.496 对应 10-27 的 broker 净值，已由 `DEB-20261119-da-reasoning-chain-audit.md:525` 用九个快照复核，并算出「净值须严格高于 96,999.51112 才越过 3% 边界」；同一行记 **11-21 07:26 CST 净值 96,889.835 ⇒ 账户级回撤 3.1097%**，即越界边界当时已成立。`capital_state_history`（仅 SIM，12-01～12-29 共 20,000 条快照）equity 95,395.1–97,100.9，其中 **19,282 条（96.4%）≤ 96,999.51112**；12-28 当日 296 条全部在越界侧（96,658.5–96,867.7）⇒ **3% 组合熔断常态成立**。

**越界起点日本文无法判定**（不写成结论）：保留日志里 11-26～11-29 该层几乎无输出（PositionMonitorLoop 行数 1708/144/235/72，`组合止损` 零行；11-26 休市、11-27 半日市），且 11-25 `0fc72268f` 部署后**空集不再打 trigger 行**（`position_exit_monitor.py:668` 起条件加了 `not (FLAT_ALL and not positions)`）。可锚的只有：11-21 已越界、11-23～11-25 连续空转、12 月 96.4% 快照越界。

**执行历史（日志实测，非推断）**：`组合止损·trigger] action=FLAT_ALL` 共 **9 次**（普查窗 = 归档档 `ftseek_us.log-202612*`，首笔 11-30 23:46 CST = 10:46 ET；逐笔对象已核），其中 **7 次是在 `total_pnl` 为正**时打出"全平所有持仓"：

```
2026-11-30 23:46:55 drawdown=+3.38% total_pnl=$+108 positions=[US.COIN@107.41×35]
2026-12-01 22:52:36 drawdown=+3.21% total_pnl=$+18  positions=[US.STX@566.00×7]
2026-12-03 22:51:13 drawdown=+3.10% total_pnl=$-18  positions=[US.NVDA@148.13×39]
2026-12-07 22:53:42 drawdown=+4.56% total_pnl=$+22  positions=[US.NEM@113.42×33]
2026-12-10 23:12:56 drawdown=+4.26% total_pnl=$+42  positions=[US.AMD@437.30×9]
2026-12-10 23:29:52 drawdown=+4.34% total_pnl=$+7   positions=[US.TSLA@355.95×11]
2026-12-11 22:54:37 drawdown=+4.29% total_pnl=$-7   positions=[US.UBER@60.52×64]
2026-12-14 23:04:09 drawdown=+3.92% total_pnl=$+15  positions=[US.GOOG@270.49×14]
2026-12-28 23:50:24 drawdown=+3.22% total_pnl=$+14  positions=[US.MU@741.40×7]
```

**动作分层（9 次 trigger ≠ 9 次动手）**：9 次里只有 **8 次**打出 `CRITICAL: 触发 FLAT_ALL, 全平所有持仓` —— 12-10 23:29:52 那次被 30 分钟锁存降级为 `[组合止损·锁存] ... 已在 1015s 前触发, 剩余 784s`（`app/risk/position_exit_monitor.py:838-846`），TSLA 当日从未进入该层平仓。钉钉「🚨 组合止损 FLAT_ALL 触发」全月仅 **2 条**（12-14 23:04:10 / 12-28 23:50:24），推送链是 `DEB-20261212-...md` §2C 补的（`f4c9ac103`）⇒ 多数触发**只有 CRITICAL 无推送**，值班者不可见。

**对象 9/9 全是当日新开的 Playbook 仓**（开仓→触发 ≤52 分钟），其中 **7 笔在触发前约 ±1 分钟内已被 Playbook 管线自己平掉**（COIN/STX/NEM/AMD/TSLA/GOOG/MU）⇒ 该层读到的是**已平但内存行陈旧**的仓；当时生效的 R-7c 剔除（`position_exit_monitor.py:818` → `load_playbook_open_symbols()` 只认 `trade_records` 未平行）在平仓后立即失效，这正是 12-28 MU 的入口。

**空转侧确实已被 11-25 降噪（本文核实，不是重复立案）**：`FLAT_ALL 触发但 managed 持仓为空` 自 12-01 起共 **19 条、全为 WARNING、零 CRITICAL**（每状态段一条，散在 14 个日志档），对照 `0fc72268f` 部署前 11-23～11-25 的 **2,584 行** trigger 空转（11-24 单日 1,238 行；`DEB-20261125-...md` §1A 记 11-24 为 1,231 轮 × 2 条 CRITICAL）。⇒ 噪声那一半已修；剩下的是**低频但会动手**，且动手对象 9/9 是 Playbook 仓 —— 比纯噪声更值得裁。

**新后果 A（前序条目未记录）：刚成交的新仓也会被这一层平掉，且台账晚 1 秒**。两笔触发发生在 broker 成交被 position_sync 接管后约 30 秒：

- 12-11 US.UBER SHORT 64：09:54:06 成交 → 09:54:07 `[US Sync·P3] 标记为 playbook_sim` → 09:54:37 触发（31 秒）→ LIMIT 8459447@61.73 8s 未确认 → 降级 MARKET 8459448 → 09:55:09 成交 @60.58，`holding_hours=0.0175`（63 秒），净 **−$8.2967**，全库唯一一笔 `PORTFOLIO_DRAWDOWN_HARD_STOP`（事件时间线/账务修复归 `DEB-20261212-...md` §1/§3，本文只补普查与空窗机制）。
- 12-03 US.NVDA SHORT 39：09:50:19 下单 → 09:50:43 sync 接管 → 09:51:13 触发（约 30 秒）→ 富途拒单 → `[平仓] US.NVDA SHORT 下单失败 (1/5)，保留本地持仓状态`；`trade_record` 1976 反而在触发**之后** 1 秒（22:51:14 CST）才补录，最终由 Playbook 于 10:16:13 ET 平 @148.02，净 −$3.56。
- 空窗机制（HEAD 代码实测）：归属判定两条腿都依赖台账/内存落标 —— `load_playbook_open_symbols()` 查 `trade_records` 未平行、`_is_playbook_owned_position()` 查内存 `owner_strategy`/`metadata.source_type`；"成交已发生、未平行尚未落"的 30–60 秒内，仓位对 Playbook 归属层不可见、对 legacy FLAT_ALL 可见。即 `DEB-20261212` §2F 所说"补录晚 1 秒 ⇒ 护栏空窗"，**该根因当时留作另批，至今未修**。

**12-28 的链条**（`logs/ftseek_us.log-20261229:4214-4236`，10:50:18 ET Playbook 已平 MU，10:50:24 该层仍读到该仓）：

1. `CRITICAL: 触发 FLAT_ALL, 全平所有持仓`（账面 total_pnl=**+$14**）；
2. `CRITICAL: [平仓·方向校验失败·P0] US.MU 内存=SHORT vs Broker=LONG → 修正内存方向后继续平仓!`；
3. `[平仓·broker0持仓] US.MU broker 端已无持仓, 内存标记已平仓` + `TruthSource 仓位写入 US.MU v2 src=broker_zero_cleanup`；
4. 幽灵日志 `[退出执行] US.MU | PORTFOLIO_DRAWDOWN_HARD_STOP | PnL=0.3%`（无对应 trade_record）。

**新后果 B（前序条目未记录）：下单失败仍占用 30 分钟账户级保护窗**。`FLAT_ALL_COOLDOWN_SECONDS=1800`（`position_exit_monitor.py:228`），锁存按代码应在"全部平成功"后才写入（`:889-891`，`if managed_positions and _flat_fail == 0 and len(closed) == len(managed_positions)`）。实测却相反：12-03 NVDA 下单被拒（1/5）之后仍连打 **87 条** `组合止损·锁存`（22:51:29～23:17:07 CST，覆盖 1,553s），12-28 MU 连打 **119 条**（23:50:39～00:20:15 CST，覆盖 1,791s），且这两段里 `不锁存冷却` 分支**一次都没打出**（该分支全库仅存在于 11-23～11-25 空转期）。返回链可解释该观测：`_execute_close`（`app/pipeline/position_monitor.py:900-948`）只在 `metadata._close_blocked` 为真时返回 False，而该标记要连拒 5 次才置位（`app/pipeline/order_executor.py:117`，`_CLOSE_BLOCK_THRESHOLD = 5`）—— 首次被拒的单子在这一层被当成**成功**，于是"什么都没平掉"的触发照样锁上冷却；若真实回撤在此后 30 分钟内继续恶化，该层不会再次动手。此处只断言观测行为 + 返回链自洽，未做故障注入复现（见 §11）。

方向冲突的来源可从 §2/§7 的 REAL 侧读到（live 库 MU LONG 10），即**该层跨臂读到了同标的的另一套仓位语义**；`[平仓·方向校验失败·P0]` 全月共 **3 次**（12-10 AMD / 12-14 GOOG / 12-28 MU）。幽灵记账侧：`[退出执行] … | PORTFOLIO_DRAWDOWN_HARD_STOP | …` 全月 **8 条**（每次动手各一条），其中只有 12-11 UBER 一笔真有 `trade_record` ⇒ 其余 **7 条是账面不存在的"已平"记录**，属"尺子说谎"同族。

**登记状态核对（本文不是新立案）**：这个问题**已有归属链**，不需要平行条目——`DEB-20261125-...md` §1A 已记 11-24 空转（账户级 3.23%>3% 持续 tripped、`positions=[]`、1,231 轮 × 2 条 CRITICAL），§2 只修了**空集告警降噪**，并把结构性问题**显式移交** `DEB-20261122-...md` F1（"账户级熔断看不到唯一活跃管线的仓位"，待用户裁预算/期限/动作，见其 §11 表 P0/F1 行、§12 尾"仍待裁"）；`DEB-20261111-2335-exit-sync-log-interval-audit.md:16` 解释了该 INFO 语义，`DEB-20261119-...md:525` 复核了峰值，`DEB-20261212-...md` §2 则把 UBER 事件拆成 A–F 并把 F（FLAT_ALL 平 playbook 仓的竞态根因）**明确留作另批**。本文对 FLAT_ALL 的增量只有三样：9 次触发的**全量普查 + 96.4% 越界快照**、**新后果 A/B**（上面两段）、以及下面这条**分层地图缺登记**——`docs/circuit-breaker-map.md` 主表 6 行（L0/L1/L1.5/L2/L3/L4）+ 10-15 补收录 5 行（vix_guard、risk_gates 日亏闸、pre_trade_gate、symbol_day_loss、symbol_daily_loss_guard）里，`position_exit_monitor` 的**组合级 FLAT_ALL 层完全没有一行**（全文 `FLAT_ALL|组合止损` 命中 0）。AGENT.md 军规要求新增熔断/regime 机制前先查分层地图，而"查不到"正是它被反复当作普通日志误读的原因。

**缓解现状（须诚实分层）**：`_is_playbook_owned_position()`（`position_exit_monitor.py:726-732`，按内存 `owner_strategy` 前缀 `playbook`/`extended_hours_` 或 `metadata.source_type ∈ {PLAYBOOK_SIM, PLAYBOOK_LIVE, ORB_ENGINE}` 排除）来自提交 `4ab9c26fa`（12-29 09:42 入库、已进 `origin/main`，`handoff.md:107` 记 15:35:42 CST 重启激活 + 冒烟 8/8）。它**确定覆盖 12-28 这类"已平但内存行陈旧"**；**是否覆盖新后果 A 的成交→补录 1 秒空窗未经验证**（12-11 sync 在触发前 30 秒已打 `标记为 playbook_sim`，推测会生效，需自然窗确认）；对**常亮的触发锚**与**新后果 B 的失败仍锁冷却**两者**都无缓解**——12-29 15:35 重启后至今 `组合止损` 零行，故三项都还没有前向证据。

**为什么必须优先**：锚语义（对全时峰值 vs 对当日/滚动窗口）在文档里没有裁决记录，导致 (1) 越界常态化后，值班者看到的 CRITICAL 与本日真实风险无关，而真该动手的推送只在 2/9 次出现；(2) managed 集非空时会在**账面浮盈状态**下动手（7/9 次 `total_pnl>0`），且对象全是别的管线正在自管的仓；(3) 失败触发照样占走 30 分钟账户级保护窗（新后果 B），即"这层最该保护的时候恰好不工作"；(4) 与 SIM ACB 5%、L1 水位 −5% 语义并存分裂（`DEB-20261229-layered-architecture-review.md:975` 已承认分裂，未承认锚点已饱和）。

## 9. 待裁问题清单（每项都给"建议机械点 + 明确不做的事"）

| # | 级别 | 现象 | 证据锚 | 建议下一机械点 | 本批不做 |
|---|---|---|---|---|---|
| Q1 | P0 | FLAT_ALL 账户级锚为全时峰值（只升不降）且越界常态化：12 月 20,000 条净值快照 96.4% 越界，9 次触发对象全为当日新开 Playbook 仓 | `position_exit_monitor.py:646/659`、`capital_safety.py:212`、§8 普查 | **并入既有条目**（不另立案，避免平行层）：`DEB-20261122-...md` F1 待裁 + `DEB-20261212-...md` §2 F 竞态根因；本批只补量化证据。下一机械点=**只读裁决锚语义**（全时峰值 / 日内 / 滚动 N 日）并把该层补进 `docs/circuit-breaker-map.md` 一行 | 不重置 peak、不调 3% 阈值、不接入场消费方、不做 owner-aware 自动全平 |
| Q2 | P0 | 该层对**已平陈旧行**与**刚成交 30 秒内的新仓**都会动手，且**下单失败仍锁 30 分钟冷却**（新后果 A/B） | 本文 §8 新后果 A/B；`DEB-20261212-...md` §1/§2 F | 先做**只读自然窗复核**（现役队列已列）：12-29 15:35 重启后 `组合止损` 零行，无样本；须等下一次越界触发验归属排除是否覆盖成交→补录空窗，并同时记录 `_flat_fail` 与 `不锁存冷却` 是否出现 | 不回填历史行、不改 REAL 仓位、不在无凭据时断言已修 |
| Q3 | P1 | `risk_reward` 为桶常数，TP 从未被执行（990 卡 10 触达 / 全库 TAKE_PROFIT 3 笔） | 本文 §4 | 在报表/R0 侧把卡面 rr 标注为「桶几何常数」而非赔率，避免被当边际证据引用 | 不改 tp_multiplier、不改 `min_tp_rr`（改=改判据，须先落档） |
| Q4 | P1 | high 桶空头止损经 widen 后 5.5%，越过注释自陈的 5% 研究上界 | `config/playbook_horizon.yaml:413/449-451` | 登记为口径不一致待裁：是上界表述过期，还是 `short_widen_pct` 不该越过 ceil | 不缩窄止损（一次一变量） |
| Q5 | P1 | DA 置信度/`evidence_tier` 不进 sizing | `instruction_generator.py:63` | 要么显式登记「设计如此」，要么另立一次一变量影子（35 vs 70 分同预算是可测的反差） | 不在本批接 conf_factor |
| Q6 | P1 | `ok_dimensions` 恒 19 + 计数 vs popcount 单位错配；`effective_ok` 无判分消费方；W2 采集面不含该列 | 本文 §5 四处锚 | 单位裁决（建议改消费端按计数读，并给 `effective_ok` 接门）+ 把该列纳入 W2 采集面（改基线=改判据，先落档） | 不动质量门阈值本身 |
| Q7 | P2 | BWXT 漏斗死因标签（门拦 vs 价未到）混写 | `logs/...:1860` + 卡 `skip_reason` | 按 chase_cap 先例分流具名 skip_reason | 不改低 ATR 门阈值 0.03 |
| Q8 | P2 | 同日"可核"两口径并存（+29.12 / −8.79）；partial 减仓两种表示 | 本文 §7 | 并入现役 P1-A 净额口径收敛批，不单开 | 不改历史行 |
| Q9 | P2 | RFC-188 保本影子悬空（时间分支已过、仪器不完整、主桶 55/55 删失） | `data/shadow/exit_staging_shadow_settle.json` | 给尺子补 censoring 根因 + 死线（治理项，非交易项） | 不因"看起来更优"提前转正 S2 |
| Q10 | P2 | 日报"3 错误"含 INFO 行「异常」子串命中 | `scripts/daily_alert_summary.py:207` | 错误普查改为按 level 字段判定（保留"尺子坏了 fail-open"语义） | 不新增推送 |

## 10. 复算凭据

```bash
cd /opt/ftseek/FTSeek-US
# 当日成交与卡
sqlite3 -header -column file:data/ftseek_us.db?mode=ro "SELECT id,symbol,direction,entry_time,exit_time,quantity,pnl_net,exit_reason,owner_strategy FROM trade_records WHERE trade_date>='2026-12-28' ORDER BY id"
sqlite3 -header -column file:data/ftseek_us.db?mode=ro "SELECT symbol,direction,confidence,risk_reward,position_size,risk_amount,vol_bucket,ok_dimensions FROM playbook_instructions WHERE date='2026-12-28'"
# rr=桶常数 / TP 从未执行
sqlite3 -header -column file:data/ftseek_us.db?mode=ro "SELECT ROUND(risk_reward,1) rr,COUNT(*) FROM playbook_instructions WHERE executed=1 AND date>='2026-11-01' GROUP BY rr ORDER BY 2 DESC"
sqlite3 file:data/ftseek_us.db?mode=ro "SELECT COUNT(*),SUM(direction='BUY' AND exit_price>=take_profit OR direction='SELL_SHORT' AND exit_price<=take_profit) FROM playbook_instructions WHERE exit_price IS NOT NULL"
# 出场臂经济性
sqlite3 -header -column file:data/ftseek_us.db?mode=ro "SELECT exit_reason,COUNT(*),ROUND(SUM(pnl_net),2),SUM(pnl_net<0) FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND pnl_net IS NOT NULL AND substr(exit_time,1,10)>='2026-12-01' GROUP BY exit_reason ORDER BY 2 DESC"
# FLAT_ALL 普查（本文 §8 全部数字来自这几条）
for f in logs/ftseek_us.log-202612*; do zcat -f "$f" | grep -cE "组合止损·trigger"; done | paste -sd+ | bc   # 9
for f in logs/ftseek_us.log-202612*; do zcat -f "$f" | grep -c "触发 FLAT_ALL, 全平所有持仓"; done | paste -sd+ | bc   # 8
for f in logs/ftseek_us.log-202612*; do zcat -f "$f" | grep -c "组合止损 FLAT_ALL 触发"; done | paste -sd+ | bc   # 2 (钉钉)
for f in logs/ftseek_us.log-20261125 logs/ftseek_us.log-202612*; do zcat -f "$f"|grep -c "FLAT_ALL 触发但 managed 持仓为空"; done | paste -sd+ | bc   # 19, 全 WARNING
# 越界常态化 + 每次触发的锁存条数 + 唯一 HARD_STOP 成交
sqlite3 file:data/ftseek_us.db?mode=ro "SELECT COUNT(*),SUM(current_equity<=96999.51112),ROUND(100.0*SUM(current_equity<=96999.51112)/COUNT(*),1),MIN(trade_env) FROM capital_state_history"
zcat -f logs/ftseek_us.log-20261204.gz | grep -c "组合止损·锁存"   # 87 (12-03 NVDA 拒单后)
grep -c "组合止损·锁存" logs/ftseek_us.log-20261229              # 119 (12-28 MU 已平后)
sqlite3 file:data/ftseek_us.db?mode=ro "SELECT id,symbol,exit_time,pnl_net,holding_hours FROM trade_records WHERE exit_reason='PORTFOLIO_DRAWDOWN_HARD_STOP'"   # 仅 2023 UBER
rg -n "FLAT_ALL|组合止损" docs/circuit-breaker-map.md            # 0 命中 = 分层地图缺登记
# 反事实（保本/弃单/missed）用 1 分钟 K
python3 -c "import json;b=[x for x in json.load(open('data/replay_bars_1m/US_ARM.json')) if str(x[0]).startswith('2026-12-28')];print(max(x[2] for x in b),min(x[3] for x in b),b[-1][4])"
```

## 11. 未验证 / 边界（不可从本文推出的事）

- **未跑**全仓 pytest、未做故障注入、未调用券商或 LLM、未重启服务、未下单/推送、未 commit（工作区另有其他 agent 未提交 WIP：`app/playbook/exit_engine.py`、`app/playbook/config.py`、`app/playbook/pipeline_parts/exit_monitor_flow.py` 等 16 改 4 新；本文引用行号取自**当前工作树**，落码前须复核。**例外**：`app/risk/position_exit_monitor.py` 对 HEAD 干净（`git diff --quiet HEAD` 通过），故 §8 引用的 `:228/:646/:659/:668/:726-733/:818/:838-846/:889-891` 即 HEAD 行号）。
- 样本 n=6 卡 / 4 成交 / 5 平仓，**不构成任何统计裁决**；§6 宽窗表是描述性汇总（含配置变化窗口、非配对、日聚类未做）。
- 1 分钟 K 复算只作"事后路径"描述，不是可成交回放（无连续盘口、未扣冲击成本）；不得据此声称"另一种退出一定更好"。
- 取价降级 150 次未与任一出场时点重合（5 笔保本出场均为 `src=futu_lv3_push`），但**不能外推**为"该告警永不影响出场判定"。
- §8 新后果 B 的因果链是**观测 + 返回链自洽推演**（`_execute_close` 返回 True 而 `_close_blocked` 需 5 次连拒），未做故障注入复现，也未在 12-29 15:35 重启后取得任何前向样本（重启至今 `组合止损` 零行）⇒ 只可写成"待裁疑点"，不可写成"已证机制"。
- §8 关于 `4ab9c26fa` 归属排除的判断分三层：陈旧行（12-28 型）**确定覆盖**（读码即得）；成交→补录空窗（12-03/12-11 型）**未验证**（12-11 sync 早于触发 30 秒打了 `标记为 playbook_sim`，推测生效）；触发锚与失败仍锁冷却**无缓解**。不得据本文推断线上已修。
- 越界**起点日**不可判定（11-26～11-29 日志该层近乎无输出，且 11-25 起空集不再打 trigger 行）；本文只锚"11-21 已越界 / 11-23～11-25 连续空转 / 12 月 96.4% 快照越界"三点，不使用"自 X 日起常态"表述。
- 12-28 scanner 读数（raw40→kept22→scoring22、7 可执行→6 指令、NVDA `_signal_gate=BLOCK`、degraded7）引自 `handoff.md` 12-29 条与 `/tmp/ftseek-independent-check-20261228.json`，本文未独立重放。

---

## 12. 独立复核与落地优先级建议（2026-12-29）

> 本节为追加证伪复核，不改写 §1–11 历史。实际核了相关源码、配置、归档日志、自然产物及 12-28 R0 复跑；未改交易代码/config/DB/cron，未做故障注入、重启、下单或推送。总体判断：**FLAT_ALL 是最高安全优先级，但本文有数处归因过强或已过时；没有任何一项支持据单日样本直接调整选股、保本线、SL/TP 或置信度仓位。**

### 12.1 Q1/Q2：保留安全主线，修正四点口径

1. **全时 peak + 3% 常态越界成立，但不是先重置 peak 的理由。** 当前保留的 20,000 行 SIM 快照中 19,282 行越界（96.4%），12-28 为 296/296；表有每 env 20,000 行上限，故只能称“保留快照窗占比”，不能外推为完整 12 月墙钟时间。真正矛盾是：锚若有效，新开仓/其他 owner 仓为什么仍可进入该层；锚若无效，为什么还保留自动平仓权。应先并入 F1/L4/L7 裁决**权限与活动状态**，不是先改 3% 或抹掉真实历史峰值。
2. **陈旧行与成交→补录空窗的静态覆盖均已可确认。** `position_exit_monitor.py:726-733,814-819` 先按持久归属排除，再查未平集；`position_sync.py:2635-2664,2708-2731` 在 `position_store.add` 前先赋 `strategy_id/owner_strategy`，所以 add→trade backfill 期间 owner 已存在。原文“只能推测会生效”过保守，应改为“代码路径覆盖已确认，端到端自然事件仍待复核”。
3. **首次拒单→假成功→错误锁存是本文最明确、最值得直接修的代码缺陷。** NVDA `(1/5)` 后确有 87 条锁存；精确链路为 `position_monitor.py:900-945` 忽略 `_close_position` 返回值，只看需连续五次才置位的 `_close_blocked`，首次失败后返回 True，`position_exit_monitor.py:873-894` 据此写 1800s。12-28 MU 的 119 条锁存是 broker-zero 清理路径，不能当作同一拒单因果证据。最小修复应保持既有 1/5→5/5 重试阶梯，在全平分支以仓位是否仍存在于 position_store/券商事实判定结果；首次拒单、8s 未确认、确认查询异常且仓位仍在，均不得锁存。
4. **推送 2/9 不能当作修复后到达率。** 推送代码 12-12 才上线，应写成修复前 0/7、修复后 2/2（若按实际 CRITICAL 动作则修复前 0/6、修复后 2/2）。当前没有证据支持“上线后仍多数不可见”。`docs/circuit-breaker-map.md` 缺 FLAT_ALL 条目仍成立，应补登记而非新建平行熔断层。

**建议第一批工程修复只钉以下反例**：首次 submit 抛错且仓位仍在→False/不锁存；终态拒单、8s 未确认、查询异常且仓位仍在→不锁存；确认成交或 broker-zero 已移除→允许成功/锁存；部分平仓→不得按全平锁存。组合层已有显式 False 测试，缺的是执行适配器与首次拒单反例。

### 12.2 Q3–Q10：逐项收窄与处置

| 项 | 复核结论 | 建议 |
|---|---|---|
| Q3 `risk_reward` / TP | **方向成立，措辞过强。** RR 是 vol bucket 的派生几何，不是独立论点赔率；但“零信息量”应改为“对同桶交易无独立区分度”。§10 SQL 用最终 exit_price 是否越过 TP，不能证明盘中从未触达；TAKE_PROFIT 出场少也不等于计划 TP 从未被价格触及。 | 报表标为“桶几何/名义目标”，不拿它当实际兑现赔率；若要统计触达，必须用出场前价格路径。不得据此改 tp_multiplier/min_tp_rr。 |
| Q4 空头 5.5% 越过 5% 注释 | **口径不一致成立，非自动缺陷。** `sl_ceil_pct` 与 `short_widen_pct` 在同段并存，可能是基础帽后再做空侧调整，现有材料不足以判哪一侧错。 | 只澄清注释与研究上界适用域；不缩窄当前止损。 |
| Q5 confidence 不进 sizing | **原“无文档说明”错误。** `auto_execute_flow.py:1305-1311` 明确写未校准/反向、校准前中性；`docs/specs/da-execution-contract-20261023.md:56,113` 与判据 C12 也禁止把分析质量/置信度新建为仓位或入场门。 | **关闭该项，不接 conf_factor。** 当前同风险预算是刻意设计，不是静默信息浪费。 |
| Q6 `ok_dimensions` | **生产者/消费者语义冲突成立，但不能简单把消费端全改成计数。** 当前 `instruction_builder.py:523-525` 是 count，`da_forward_edge_scorecard.py:95-101` 与既有测试按 bitmask；历史资料也把旧行当 bitmask，直接换读法会改写历史含义。W2 采集面确实未覆盖该列。`effective_ok` 不能直接接门。 | 先冻结版本化契约：区分 raw count、bitmask 历史行和 effective count，保留旧行原义，再改消费者/测试并加单位与基数自检。只做测量/展示语义，不新增质量门。 |
| Q7 BWXT 死因 | **需补结构化归因，不宜判“归错”。** 低 ATR 门确实拦截，同时价格也确实未到确认位，`no_trigger` 与 gate 拦截可同时为真；问题是最终指令只保留一个通用文案。 | 记录多原因及最终阻断者，不改变低 ATR 门或 no_trigger 状态机。 |
| Q8 EXT / R0 / 净额 | **EXT 无 DA 卡是全链几何覆盖缺口，但不是本次 R0 coverage=0.75 的原因。** 本轮实际复跑 `/tmp/ftseek-entry-exit-audit-r0-20261228.json`：fills 为 2116 ORCL、2117 COIN、2118 META、2119 MU；4/4 几何有效，COIN 费用未知/provisional 才使 valid=3。EXT MSFT/AAPL 未进入这 4 笔。日报当前已显式拆“全平+$29.12 / 减仓−$37.91 / 合计−$8.79”。 | 修正本文归因；R0 保持 DA 身份边界，EXT 几何另按其 owner 载体补，不强行塞 DA 卡。净额披露继续并入现役 P1-A，不另开。 |
| Q9 RFC-188 悬空 | **仪器不完整属实，但时间分支不是偷偷 PASS。** 现有判据已明确 `instrument_complete=false ⇒ mechanical_result=null`，且要求主桶零 censored/身份冲突；45/55 删失使任何正 delta 都不可用于转正。新增死线会改变既有预注册，不是纯技术修补。 | 先按删失原因分解“未触达/数据缺失/已平仓后无路径/仍在仓”，再由用户决定继续、终止或设死线；不得改保本参数。 |
| Q10 日报错误计数 | **成立。** `daily_alert_summary.py:206-212` 把任意“异常”子串升为 ERROR。 | 按结构化 level 统计，关键词另列；属报告修复，不新增推送。 |

### 12.3 推荐顺序

1. **P0 直接工程修复候选**：首次拒单/未知结果不得返回全平成功、不得错误锁存；用隔离故障注入与契约测试验收，不等罕见自然事故。
2. **P0 待用户裁权限，不自动改阈**：FLAT_ALL 的活动状态由谁消费、是否阻止同域新开仓、允许管理哪些 owner，以及全时 peak 是否仍适合作为自动平仓依据；补 circuit map 一行。当前 owner 静态修复保留并等自然事件复核。
3. **P1 只修语义**：`ok_dimensions` 版本化单位契约、R0 归因更正、BWXT 多原因、RR 名义几何标签、日报 level。
4. **P2 仪器治理**：RFC-188 删失原因和终止政策另裁；净额继续走 P1-A。
5. **明确不做**：不接 confidence/effective_ok 门，不改 3%/peak、SL/TP、保本线、tp_multiplier、min_tp_rr，不用单日 ARM/五笔 BE 反事实推导新策略。

- **复跑**：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python scripts/da_chain_contract_audit.py --date 2026-12-28 --json > /tmp/ftseek-entry-exit-audit-r0-20261228.json`。
- **未验证**：未做 FLAT_ALL 故障注入、未跑全仓 pytest、未复核 10-27 peak 的原始九快照、未逐笔重做 9/9 归属普查；当前重启后无自然 FLAT_ALL 样本。以上优先级是代码/证据复核建议，不是实施授权。

---

## 13. 第一批实施：全平结果真实性与错误锁存修复（2026-12-29）

> 用户令「按照建议执行」。本批只实施 §12.3 第1项，不重置 peak、不改3%、owner权限、SL/TP、confidence、选股或报表口径。首次拒单/待确认/查询异常导致仓位仍在时，不再允许设置信号冷却、退出屏障或 FLAT_ALL 锁存。

### 13.1 实现

- `app/pipeline/position_monitor.py` 新增 `_close_position_and_verify`：调用既有 `_close_position` 后同时要求①未 `_close_blocked`；②`position_store.get(symbol) is None`。仓位仍在或读取失败均返回 False。
- `_check_positions` 只在**全平分支**调用该核验；`_partial_close_position`/REDUCE_50 路径不改。返回 False 会在信号冷却、退出屏障、日亏损计数之前提前退出，组合层既有“显式 False→失败/不锁存”逻辑继续生效。
- 保留既有 1/5→5/5 重试阶梯，不在首次失败时直接置 blocked；确认成交移除与 broker-zero/ghost-converged 移除均可构成成功事实。
- 新增 `tests/test_position_close_result_truth.py`：首次拒单、待确认、blocked、position_store 读失败均不得成功；确认移除/broker-zero 可成功；全平核验先于冷却且部分平仓路径不变；组合级首次失败不锁存、确认全平可锁存。

### 13.2 隔离与工作树验证

- 工作树邻近 11 文件束 **78 passed**；扩大后 HEAD+本补丁隔离束 **80 passed**（`/tmp/ftseek-flat-all-close-truth-head-targeted.log`）。
- HEAD `fbaa61af0` + 唯一 `position_monitor.py` 补丁 + 新测试，在 `/tmp/ftseek-flat-all-close-truth-head` 隔离执行；完整棘轮/治理束 **51 passed / 4 warnings**（`/tmp/ftseek-flat-all-close-truth-head-ratchet.log`）。
- 工作树完整棘轮/治理束 `/tmp/ftseek-flat-all-close-truth-wip-ratchet.log`；`py_compile`、`check_undefined_names`、scoped diff-check `/tmp/ftseek-flat-all-close-truth-final-diffcheck.log`。
- 测试遥测显示既有 `pdt_guard` 生产库写入豁免被触发2次（`earnings_calendar/sqlite_master`），不是本修复新增写入路径；未隐瞒为“测试零写库”。

### 13.3 激活与重启后核对

- 重启前：SIM 未平 CAT#2107 SHORT3、PDD#2112 LONG31、AAPL#2115 LONG14、COIN#2117 SHORT19；REAL 未平0；`data/playbook_exits.db` 639 BOOKED/981 TERMINAL。
- 其他 app/scripts WIP 的 mtime 全部早于当时运行进程 15:35:42 CST 的启动时间，本次只有 `position_monitor.py` 为新增代码改动，未顺带激活其他新修改。
- 按军规执行 `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`：**8/8 exit=0**，日志 `/tmp/ftseek-flat-all-close-truth-restart-smoke.log`。
- 激活：MainPID **2526072**、17:41:01 CST、NRestarts=0、Dashboard 8901 LISTEN；重启后四仓与639/981账本不变，17:41:09起 Traceback/ImportError/ModuleNotFoundError/CRITICAL/ERROR 均为0，`组合止损` 0行。

### 13.4 未验证与后续边界

- 未发生真实券商首次拒单→恢复的自然事件；当前验收由隔离故障注入、组合级锁存测试和启动冒烟组成，不能宣称真实券商闭环。
- 未跑全仓 pytest、未做 REAL 订单、未改变 peak/3%/owner 权威。后续自然事件须核“仓位仍在→不锁存/下轮重试”和“确认移除→允许锁存”；Q1 权限/锚语义、Q3–Q10 语义修复均为另批，不随本批自动推进。
