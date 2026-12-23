# DEB-20261223 · 「赢小亏大」尾因诊断与"合理价格入场"再设计（提案待裁）

- 状态: **提案待裁**（2026-12-23，Hermes 起草；全程只读分析，零代码/零配置/零重启）
- 数据时点: 2026-12-22 ET 收盘后（`trade_records` 已平仓 & `pnl_net` 非空 & `quantity>0`，
  纪年口径 `trade_date >= '2026-07-01'`，n=1068；last trade 12-22）
- 关联:
  - `DEB-20261007-entry-pricing-reprice-mfe-capture.md`（"定价轴无剩余空间" + C9 红线 + 自曝#16）
  - `ADR-035` / `app/playbook/entry_routing.py`（archetype 限价路由，默认关）
  - `DEB-20260806-limit-entry-anchor.md`（锚限价影子；`limit_entry` 已 KILLED）
  - `DEB-20260901` Phase C / `pullback_limit_shadow`（9-21 KILLED，**重启须新预注册**）
  - `DEB-20261222-overnight-gap-stop-3to5.md`（同日：隔夜深亏快平 3→5 已直落）
  - `RFC-225`（隔夜跳空预算减仓 canary）、`RFC-118`（θ 门模拟臂 G1–G6）
- 一句话结论: **"赢小亏大"不是入场价问题**——亏损尾部集中在过夜（184 笔净 −$8,980）
  与入场即逆向的快速止损（`SL_INITIAL` 53 笔、持仓中位 18 分钟、净 −$7,232）；
  「追价」平均成本 $41/笔（276 笔理论 $11.4k）但**与净盈亏相关 r=−0.02**。
  若要沿"合理价格入场"做，唯一合规路径是 PULLBACK_LIMIT-only 计划价限价 + 可达门
  的**新预注册影子**（只读攒样，先不接线）；其余入场定价改造不建议重启。

---

## 1. 缘起

用户 2026-12-23 之问（原话）: "目前盈利小亏损大的问题 充分考虑设计如何从合理价格入场来提升呢"。
上一问已确认: `TradeAnalyzer` 复盘误判已修（`024b4ba8e`）、12-21/12-22 链路正常。
本 DEB 只讨论**策略设计**（入场价格纪律），不涉及任何当日执行/告警修复。

## 2. 数据与实证（只读，可复跑）

### 2.1 问题量化: "赢小亏大" = 少数尾部

| 切片 | n | 净额 | 胜率 | 均盈 | 均亏 | 盈亏比 |
|---|---:|---:|---:|---:|---:|---:|
| 全量（7-01→12-22） | 1068 | **−$5,020** | 67.4% | $27.5 | −$71.4 | 0.39 |
| 剔除 `OVERNIGHT_GAP_STOP` + `SL_INITIAL` | 975 | **+$12,988** | 73.8% | $27.5 | −$26.8 | 1.03 |
| 过夜仓（≥6h 或跨日） | 184 | **−$8,980** | 56.0% | $48.3 | −$172.3 | — |
| 日内平仓 | 884 | **+$3,960** | 69.8% | $24.1 | −$40.8 | — |

- 亏损尾部: 最差 1%（10 笔）占毛利亏损的 16.2%；最差 5%（53 笔）占 56.8%；最差 10%（106 笔）占 81.4%。
- 大亏（净 ≤ −$100）87 笔，合计 −$18,536（playbook_sim 71 / EXT 16；LONG 66 / SHORT 21）：
  `OVERNIGHT_GAP_STOP` 39 笔、`SL_INITIAL` 35 笔；**62.1% 过夜、持仓中位 6.2h**。
- `OVERNIGHT_GAP_STOP`（40 笔，净 −$10,777，均 −$269，0% 胜，92.5% LONG，avg −5.9%）；
  `SL_INITIAL`（53 笔，净 −$7,232，均 −$136，0% 胜，**持仓中位 0.3h≈18 分钟**，89% 日内）。
- 出口结构: 最大正贡献 `SL_TRAIL_LOCK`（291 笔 +$12,413，均 +$42.7）+ `PRE_CLOSE_EXIT`（59 笔 +$1,750）
  + `SL_BREAKEVEN`（425 笔 +$1,671，均 +$3.9）；`DEAD_SIGNAL_EXIT` 81 笔 −$297（均 −$3.7）。
- 近 30 日（≥11-20）: n=159，均盈 $24.1 vs 均亏 −$134.8（`SL_INITIAL`/gap 尾部抬高了均亏）。

### 2.2 入场价差到底值多少（DA `playbook_sim`，有 `planned_entry` 的 276 笔）

数据来源: `trade_records.metadata_json.playbook_instruction_id` → `playbook_instructions.metadata_json.quality_shadow.planned_entry`；
`adverse% = (fill − planned)/planned × (LONG:+1 / SHORT:−1)`（>0 = 追价，对己不利）。

| 指标 | 数值 |
|---|---:|
| 追价成交（adverse>0）占比 | **76.8%** |
| 中位 / 均值 adverse | 1.07% / 0.95% |
| 均不利成本 | **$41.3/笔**；合计 $11,405（名义 $1,235,331 的 0.92%） |
| 分 arch 成本 | PULLBACK_LIMIT $45.1/笔（$6,637）；FADE_SHORT $38.6（$4,788）；BREAKOUT −$4.1 |
| pearson(adverse, 净盈亏) | **−0.020** |
| 大亏 vs 其余: 中位 adverse | 1.02% vs 1.07%（无差异） |
| 大亏中 `mfe<0.3%` 占比 | **63%** vs 全体 13% |
| 入场价在当日区间分位 → 净盈亏相关（n=927） | 0.012 |
| EXT 相对 `decision_px` 偏离（n=129） | 中位 −0.062%（无价格问题） |

分桶（adverse%）: ≤−2% n=8 +$2.1 / −2~−0.5 n=27 +$47.2 / ±0.5 n=62 −$611.5 /
0.5–1 n=34 −$807.6 / 1–2 n=83 −$820.9 / 2–4 n=61 −$532.7 / >4 n=1 +$93.5（非单调）。
入场时点在当日区间分位: <0.25 n=160 −$145；0.25–0.5 n=265 −$2,288；0.5–0.75 n=258 −$1,216；
>0.75 n=200 −$1,008（无梯度）。

### 2.3 既有影子/回放的权威读数（`data/shadow/pullback_limit_replay_v2_latest.json`，12-23 生成）

- 窗 2026-09-08→12-22，`n_paired=456`（≥40 可裁）：`cf_net_sum=+$455.75` vs
  `act_replay_net_sum=−$2,027.34`；配对差 Σ **+$2,483.09**（均 +$5.45，中位 −$5.78），
  日聚类 **t=2.28，p=0.0255**（n_days=73，MDE ±$6.33/笔）。
- **ADR-035 四判据: 2/4** — C1 n≥20 ✓（456）；C2 期望改善 ≥30% ✓（1.2248）；
  **C3 fill≥50% ✗（0.345）**；**C4 mfe0_share 下降 ✗（0.044 vs 0.007，反向）** →
  `adr035_verdict: wire_routing=false`（`blocked_by=fidelity_gate`）。
- 保真度门: `NOT_EVALUABLE_FIDELITY`（同日 `reason_match` 0.653 < 0.8；弱桶 SL_TRAIL_LOCK 等）。
- D 支路误杀: expired_unfilled 477 笔中 212 笔（44.4% > 0.40）本可盈利，**放弃实盘净利 $1,999.17**。
- RFC-118 θ 门模拟臂（未接线）: θ=0.25 forward n=369 每笔 +$3.02（t=1.53, p=0.13），
  门内 fill 0.729、miskill 0.655；θ=0.5 每笔 +$4.58（t=1.71, p=0.094），门内 fill 0.528、miskill 0.598。
- 12-22 单日重放: `n_instructions_with_archetype=9 / cf_entered=1 / expired=7 / actual_executed=5`，
  actual_net +$44.81 vs cf_net −$13.44（n=5 <30，仅披露不结论）。

### 2.4 本次快速重算（粗口径，仅作方向校验）

271 笔（有 1m bars 且有 plan）: 计划价限价 TTL=5min → fill 32.5%，净额 −$3,305 vs 实际 −$2,709（Δ**−$596**，
日聚类 t=−0.46）；挂到收盘 → fill 59.4%，Δ**+$677**（t=0.84，不显著）；分 arch: PULLBACK_LIMIT **+$1,073**、
FADE_SHORT **−$314**。与既有 v2 影子方向一致：只有 PULLBACK_LIMIT 有正信号、不显著、fill/miskill 有代价。
**局限见 §8**（未建模排队/部分成交；换入场价后 SL/TP 触发路径未重放；与 v2 的 456 对样本不同源，v2 为准绳）。

## 3. 立案前强制检查（P0.5）

### 3.1 同轴既有影子枚举（`app/playbook/shadow_registry.py` grep 实值）

| id | 状态 | 与本 DEB 的关系 |
|---|---|---|
| `limit_entry`（锚限价影子） | **KILLED**（2026-08-29 用户裁） | 同轴（触发时锚限价 vs 市价）→ 本 DEB 不再重启，只引用其遗产判据 |
| `entry_anchor_dual`（RFC-123 生成锚 vs 执行锚） | **KILLED** | 同源（`entry_price` 被 reprice 覆盖）→ 本 DEB 沿用其"生成锚≠执行锚"事实 |
| `pullback_limit_shadow`（确认位限价入场） | **KILLED**（2026-09-21 撤回接线；v2 判 2/4） | 本 DEB 方案 A 与其同轴；**按 9-21 verdict 要求"重启须新预注册"，本 DEB 即新预注册提案** |
| `entry_band_widen`（RFC-065） | OBSERVING（10-04 n=34 未建立） | 入场带放宽，非收紧；本 DEB 不启用 |
| `premarket_reprice_shadow` | KILLED（10-03 无可复现改善） | 盘前重定价；不重启 |
| `entry_delay_confirm` / `entry_confirm_forward` | 在册（已落地的 2min 确认门） | 方案 C 复用/扩量对象 |
| `overnight_gap_slcap_shadow` / `overnight_hold` / `winner_overnight` | 在册 | 方案 D 的隔夜轴（另案，本 DEB 仅引证） |

### 3.2 既有裁决/判据撞车普查

- **DEB-20261007**: "盘前定价 / reprice 范围这一轴已无剩余空间"；C9 红线 "改 entry 定价使其可成交一律不予受理"；
  自曝 #16（"省下的入场价差 + 该腿结局"不可当两个独立正项相加）。
- **ADR-035** 四条接线判据: C1 n≥20 / C2 期望改善≥30% / C3 fill≥50% / C4 mfe0 占比下降，四条全过才谈接线。
- **RFC-118** G1–G6（θ 门模拟）: 门内 fill、bp/笔≥费用缺口、日聚类检验、误杀≤0.40、forgone≤0。
- **DEB-20261222-overnight-gap-stop-3to5**: 隔夜深亏快平 3→5 已直落（观察窗 12-23 起 20 交易日）；
  本条在册读数中 `OVERNIGHT_GAP_STOP` n=40 是**旧 3% 纪年**的基线，**本 DEB 不重开该参数、不引用其新纪年数**。

## 4. "合理价格"的可判据定义（提案）

把"合理"拆成四个可测量维度，避免只盯"成交价更低"：

1. **相对 DA 计划价**: `adverse%`（本 DEB §2.2）；锚必须用 `planned_entry`（生成锚），
   **不得用被 reprice 覆盖后的 `entry_price`**（DEB-20261007 自曝#11）。
2. **相对结构确认位**: `raw_instruction_json.confirmation.price_level`（`entry_routing.py::resolve_route`）。
3. **相对风险**: entry→SL 距离对应 `min_tp_rr ≥ 1.5`（已有 `_tp_rr_gate`）+ 费用线（admission）。
4. **相对入场后首段表现**: `mfe<0.3%` 占比、入场后 N 分钟是否触及 SL（`SL_INITIAL` 中位 18 分钟）。

硬约束: 任何"让计划价可成交"的改造，必须同时过 C1–C4 + 保真度 + D 误杀四门，并新预注册；窗内不得改阈值。

## 5. 可选方案

### 方案 A（推荐主线，record-only 先行）: PULLBACK_LIMIT-only 计划价/确认位限价 + 可达门新影子

- 核心思路: 只对 `PULLBACK_LIMIT`；`dist(计划价/确认位, 现价) ≤ θ×ATR`（θ=0.25，沿用 RFC-118 可达桶界）
  时按计划价挂限价单，到期未成交=放弃，**绝不降级市价**；`FADE_SHORT`/`BREAKOUT` 不动（数据反向）。
- 依据: v2 θ=0.25 forward 每笔 +$3.02（t=1.53）；门内 fill 0.729；但 miskill 0.655 不过 G5 → 先解决/纳入判据。
- 优点: 与 ADR-035/RFC-118 判据同构；record-only 零交易行为变更；可回滚（影子停采）。
- 缺点: 期望金额小（几美元/笔量级）；fill 率与误杀有硬 trade-off；需 ≥40 配对/几十交易日才可裁。
- 启用条件: 影子覆盖 "PULLBACK_LIMIT ∧ 可达 ∧ 有限价位" 的全部指令，跑满预注册门后另案呈裁。

### 方案 B（低成本回放候选，零新工具）: 价位带闸门（市价单不变，只加 adverse 上限）

- 核心思路: 不改委托方式（仍市价），只在 `adverse% > X` 时本轮跳过（锚=`planned_entry`）。X 候选 0.5/1.0；
  现有 `chase_cap` 每轮随 reprice 重锚，本方案锚定生成锚。
- 数据: adverse≤0.5% 组笔均 −$5.8 vs 追价组 −$11.6（观察差，r=−0.02）；可能误杀（追价组胜率 77%）。
- 优缺点: 无需改委托/排队模型；但预期收益小、容易变成"减交易量"；需回放 + 新预注册。
- 建议: 只作回放对照臂，**不与 A 并案**（避免一次两变量）。

### 方案 C（对症 `mfe<0.3%` / `SL_INITIAL`）: 入场确认与逆向快速处置

- 核心思路: ①`entry_confirm` 2 分钟反向确认门从 20% holdout 扩到 PULLBACK_LIMIT 全量（当前仅 3/5 或 2 笔进确认门）；
  ②入场后 N 分钟（如 15 分钟）内若未进 mfe≥0.3% 且逆向超过费用线 → 提前退出（对标 `SL_INITIAL` 18 分钟的快止损形态）。
- 依据: 大亏中 63% `mfe<0.3%`（全体 13%）；`SL_INITIAL` 53 笔 0% 胜、中位 18 分钟。
- 缺点: 属于 timing/确认，不是"价格"；需 1m 回放验证误杀率与费用线；`entry_confirm` 已有 20% 臂设计不可挪。

### 方案 D（金额杠杆最大，另案）: 过夜准入而非入场价

- 事实: 过夜 184 笔净 −$8,980、日内 884 笔 +$3,960；大亏 62% 过夜。入场价差与过夜 gap **无关**
  （gap 跳过止损价成交，DEB-20261222 已证宽度管不住跳空，只有仓位能管）。
- 可选（已部分在案）: RFC-225 隔夜预算减仓扩样（canary 5 nights/4 days 未达门）；隔夜准入条件
  （如只允许 BE 已武装/低 gap 风险标的）；隔夜仓位 size 折减。
- 建议: **不并入本 DEB 的入场方案**；单独立项，与本 DEB 是互补而非替代。

### 方案 E（否决，不重启）

- 全局 `entry_archetype_routing_enabled=true`（会把 `FADE_SHORT` 一起路由，实测反向）。
- 改 entry 定价使计划价可成交（`DEB-20261007` C9 红线 + 自曝#16）。
- 复采 `limit_entry` 锚限价影子（8-29 已 KILL，重启须全新预注册）。
- 用"追价→亏损"当既有结论（本 DEB §2.2 与 §2.3 均不支持该因果）。

## 6. 推荐排序与预期

1. **先采纳本 DEB 的诊断结论**: 入场价不是"赢小亏大"的主因；不建议为它动任何交易行为。
2. 若要试"合理价格入场": 走 **方案 A**（PULLBACK_LIMIT-only + θ=0.25ATR 可达门）的新影子，
   record-only，先跑 20–30 交易日或 n≥40 配对；预注册判据见 §7，未过不接线。
3. 并行单独立项: **方案 D（隔夜准入/仓位）**与 **方案 C（入场确认扩量/快速逆向处置）**——
   按金额杠杆（$8,980 / $7,232）远大于入场价差的理论上限。

## 7. 预注册（方案 A 若获批先立，写死不得挪）

- 写入内容: 只对 `PULLBACK_LIMIT`；路由条件 `dist_planned ≤ 0.25×ATR ∧ 计划价在现价正确侧`；
  限价单 TTL=当日有效或 5min（两臂**并行**或新预注册二选一，不得窗内选边）；过期放弃不降级市价；
  `FADE_SHORT`/`BREAKOUT` 保持市价。
- 判据（继承 ADR-035 C1–C4 + RFC-118 G）：① paired n≥40；② 期望改善 ≥30%；
  ③ 门内 C3 fill ≥50%；④ mfe0_share 不升高；⑤ 误杀（expired 中最终盈利）≤0.40；
  ⑥ 日聚类 df 校正 t≥2（双侧 p≤0.05）+ MDE 80% 同屏；⑦ forgone_same_ruler ≤ 0；
  ⑧ 保真度门：同日 `reason_match≥0.8` 且无 n≥5 弱桶（否则不得作裁决依据）。
- 停止/回滚: 任一判据显著劣化 → 停止影子并留档（不重开、不窗口内改 θ）。
- 实施前置: 新改任何 `app/` 代码须另案预注册 + 用户批准；本 DEB 只批准"分析/影子"不批准"接线"。

## 8. 局限与自曝

1. §2.4 的快速重算 **粗口径**: 限价成交假设"触价即按计划价成交"（未建模排队/部分成交/滑点）；
   换入场价后 SL/TP 的触发路径未重放（用实际 exit_price 直算，偏向乐观）；与 v2 的 456 对不同源，
   **一切裁决数应以 `pullback_limit_replay_v2_latest.json` 为准**。
2. 只有 276/937 笔 playbook_sim 有 `planned_entry`（`quality_shadow` 只覆盖约 9 月起；11 月前缺）。
3. 区间位置（entry percentile）用的是当日 before-entry bars 的极值，含少量 look-ahead 边界；
   仅作辅助证据，不作判据。
4. `mfe<0.3%` 与 `SL_INITIAL` 的因果方向未定（是"入场价差"还是"时机/波动"），需方案 C 的 1m 回放证伪。
5. 本 DEB 数据仅 `pnl_net` 非空者；`pnl_net=None`（如 META external_close 路径）不入统计。
6. 所有数字为我（Hermes）只读查询产物，未跑独立复核方（按宪章应由第二 agent 复核后再进裁决）。

## 9. 待用户裁决（问题清单）

- Q1: 接受本 DEB 的诊断结论（入场价非主因；尾因=过夜 + 快速止损）吗？
- Q2: 方案 A（PULLBACK_LIMIT-only 计划价限价 + 可达门）是否立新影子（record-only，零行为变更）？
  若立，选 TTL=当日有效 还是 5min？（两者不得共用一臂）
- Q3: 方案 B（价位带闸门 adverse≤X%）要不要做只读回放对照（仅数据，不改行为）？
- Q4: 方案 D（过夜准入/仓位）与方案 C（确认门扩量 / 快速逆向处置）是否另立 DEB 推进？
- Q5: 本 DEB 是否需要第二 agent 独立复核 §2 的所有数字后，再进入裁决？

## 10. 复现口径（只读）

```sql
-- 2.1 尾部
SELECT COUNT(*) n, SUM(pnl_net) net FROM trade_records
 WHERE trade_date >= '2026-07-01' AND exit_time IS NOT NULL
   AND pnl_net IS NOT NULL AND quantity > 0;
-- 分组: GROUP BY exit_reason / strategy_id / direction / (过夜=holding_hours>=6 或 exit_time 日期!=entry_time 日期)
-- 2.2 planned_entry: trade_records.metadata_json->'playbook_instruction_id' join playbook_instructions.metadata_json->'quality_shadow.planned_entry'
```
产物文件: `data/shadow/pullback_limit_replay_v2_latest.json`（v2 权威读数）；`data/shadow/entry_anchor_dual_eval_latest.json`；
`app/playbook/shadow_registry.py`（同轴影子状态）；`app/playbook/entry_routing.py`、`config/unified_config.yaml:1839-1851`
（routing/reanchor/TTL/chase_cap 实值：`entry_archetype_routing_enabled: false`、`entry_archetype_reanchor_enabled: true`、
`entry_archetype_ttl_seconds: 300`、`chase_cap_enforce_enabled: true`）。

## 11. 讨论记录

- 第 0 轮（草案）: Hermes 2026-12-23 只读取数 + 本提案；待用户裁 §9，待独立复核 §2 数字。
