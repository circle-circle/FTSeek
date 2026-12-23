# DEB-20261223 · 「赢小亏大」尾因诊断与"合理价格入场"再设计（提案待裁）

- 状态: **P0_EXECUTED / P1–P2 待裁（独立复核 NEEDS_REVISION 已复核回执，见 §14）**（2026-12-23，Hermes 起草。**原第0轮为提案待裁；现以 §12 独立复核、§13 P0 实施回执、§14 复查回执为准**）
- 数据时点: 2026-12-22 ET 收盘后（`trade_records` 已平仓 & `pnl_net` 非空 & `quantity>0`，
  纪年口径 `trade_date >= '2026-07-01'`，n=1068；last trade 12-22）
- 关联:
  - `DEB-20261007-entry-pricing-reprice-mfe-capture.md`（"定价轴无剩余空间" + C9 红线 + 自曝#16）
  - `ADR-035` / `app/playbook/entry_routing.py`（archetype 限价路由，默认关）
  - `DEB-20260806-limit-entry-anchor.md`（锚限价影子；`limit_entry` 已 KILLED）
  - `DEB-20260901` Phase C / `pullback_limit_shadow`（9-21 KILLED，**重启须新预注册**）
  - `DEB-20261222-overnight-gap-stop-3to5.md`（同日：隔夜深亏快平 3→5 已直落）
  - `RFC-225`（隔夜跳空预算减仓 canary）、`RFC-118`（θ 门模拟臂 G1–G6）
- 一句话结论: **"赢小亏大"不是入场价问题**（§12 已收窄为"横截面不解释排序，未证因果为零"）——亏损尾部集中在过夜（184 笔并集净 −$8,980；§12 拆分: 真跨日 144 笔 −$10,009.75，同日≥6h 40 笔 +$1,029.62）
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

## 12. 独立复核（2026-12-23，Claude Code；只读，结论 `NEEDS_REVISION`）

> 本节为追加复核，不改写第 0 轮历史。数据截至 ET 2026-12-22 盘后；独立使用 `sqlite3 -readonly`、只读 Python/JSON 和当前生产报告交叉核对。未改生产代码、配置、数据库、调度，未重启或下单。

### 12.1 总裁决

第 0 轮的“高胜率但少数大亏主导”描述可以保留；**“入场价不是主因”以及方案 A 为推荐主线不能保留为裁决结论**。当前只建议修尺子、闭合现役实验和做离线覆盖审计，不建议批准 A/B/C/D 任何交易行为变更或新增实验槽。

### 12.2 核心数字复现与必须更正项

- 原 §2.1 谓词可复现：n=1068、净 −$5,020.15、胜率 67.4%、均盈 +$27.5、均亏 −$71.4；剔除 `OVERNIGHT_GAP_STOP + SL_INITIAL` 后 n=975、净 +$12,988.50。后者只是**算术归因**，不是可通过删掉两类交易实现的收益。
- **真跨日与长日内被混分**：原“过夜”并集 184 笔 −$8,980.13 中，真跨日为 **144 笔 −$10,009.75**，同日持有≥6h 为 **40 笔 +$1,029.62**。方案 D 必须改用真跨日，不得混称。
- **现有早紧规则已占 SL_INITIAL 近半**：53 笔中 **26 笔** `_tight_sl_killed=true`，合计净 −$2,993.22；生产早已启用 30min/MFE0.3/1%或0.5ATR 早紧（`config/unified_config.yaml:1337-1350`、`app/playbook/exit_engine.py:552-629`）。方案 C ②不是新机制；用实际退出时的全程 `mfe_pct<0.3` 决定 15min 离场还含有未来路径前视。
- **计划锚覆盖被低估**：`raw_instruction_json.planned_entry` 实际覆盖 741 笔，276 仅是 `quality_shadow.planned_entry` 子集（自 10-22 起）。原“大亏63% vs 全体13%”的 13% 实为非大亏组 34/246=13.8%；276 全体为 53/276=19.2%。横截面相关接近零只能说明不解释赢亏排序，不能证明改变入场路径的因果效应为零。
- **v2 的 12-22 单日字段误用**：权威 `summary.per_day.2026-12-22.cf_net_sum=+$10.95`，不是旧 v1 口径 −$13.44。全窗 v2 虽有 Σ paired Δ=+$2,483.09、t=2.28，但中位 **−$5.78**、仅 158/456 笔改善、符号检验 p=1.0，且保真度门注明 ADR 判据不作数；不得选择性引用 C1/C2 通过来支持接线。
- **RFC-118 不是只欠 miskill 一门**：θ=0.25 forward 的 G4 t=1.53、G5 miskill=0.655、G6 forgone_same_ruler=+$464.16，均未过；6.3bp/笔也须对照动态费用缺口。既有 v2 行的事后探索切片中，PULLBACK_LIMIT θ≤0.25 的 expired 误杀为 **31/35=88.6%**、forgone actual +$465.30；该切片只用于否定“已证主线”，不得反向改选 FADE 追参。
- §2.1 未按 A9/A10、source_type、退出 config hash 分层，且多腿合并行的 `exit_reason` 是末腿标签；这些全窗数字只作账户级描述，不作当前 SIM 参数反事实。§2.4 粗回放没有随文可复跑命令，本次不作为证据。

### 12.3 最新交易日与执行链（ET 2026-12-22）

- 12-22 新开仓 12 笔，11 笔已平、AAPL #2092 LONG 14 股未平；新开仓已平净 **+$59.63**（毛 +$107.07、估算费 $47.44），10 胜 1 负。按出场日生命周期结算，另有 12-21 COIN #2086 合并净 −$142.65，故当日 12 笔已平合计 **−$83.02**（毛 −$29.11、估算费 $53.91）。两种口径不得混用，AAPL 未实现盈亏不得并入已知净额。
- 来源：DA 5/5 平、净 +$44.81；EXT baseline 5 入/4 平/AAPL 未平、已平净 +$30.55；EXT_X1 2/2 平、净 −$15.73。单日不授权扩量或调参。
- DA 12 指令→10 触发→5 成交→5 退出，成交与账本一一对应；退出 `exit_intents` **618/618 BOOKED**、腿全 TERMINAL，入口 outbox 全 BOOKED，无重复成交。7 条被拒/未触发指令仍显示 PENDING，但不是券商挂单或持仓。
- 费用均为 `fees_source=est`，未直连券商复核；日报权益桥残差 **+$182.17** 尚未闭合，且前收快照的 equity 与 cash+MV 内部不一致，先查快照/桥口径，不得当作交易损益。
- 隔夜 3%→5% 已切新哈希，但 12-22 没有 `OVERNIGHT_GAP_STOP`，COIN 又是规则2不适用的 cohort A SHORT，故 **12-22 不是新参数经济样本**；观察窗仍从 12-23 起，新旧纪年不混算。

### 12.4 现役实验不能被新方案绕开

- `entry_confirm_forward_latest.json`：treatment/holdout 结局覆盖率 **88.97%/84.52%**，均低于 95%；45 个 `confirmed_no_trade` 未解决。SL 负担点估计减少 37.3%，但总净额/分配差 **−$5.1284**，日配对均值 −$1.6253、80%CI [−11.449,+8.1983]。只能 `INSUFFICIENT`，不能把 PULLBACK 的 20% holdout 取消后称为“扩量优化”。
- RFC-225 最新只读报告 `/tmp/ftseek-rfc225-review-20261223/report.json`：**6 position-nights/5 ET 日、ΣΔnet=−$138.5158、winner-miss=5/6、pending=0、matched6/6**；剔最大绝对事件后 −$74.7116。远低于 ≥30夜/≥10日，且实际跳空未接近各自 q99 尾部，不能提前判 FAIL，也不能加首夜/DA/趋势过滤。§8 的 5夜/4日、−$109.5217 是 12-22 历史快照，不再作为当前值。
- 首夜取消/延后 2 候选的 $4.2211 只是已发生减仓腿费用+滑点，不是可避免收益；无 15:40 ET 同时点信号和全路径反事实，不能生成执行过滤。

### 12.5 调整方案（按顺序，一次一变量）

1. **P0 先修尺子和对账，零交易行为变更**：DEB 更正上述口径；表现统计接入 A9/A10、source_type 与退出纪年；真跨日/长日内分列；SL_INITIAL 拆 early-tight/base/overnight-fallback；多腿合并单列；日报并列新开仓 cohort、出场日生命周期、部分已实现和未平 MTM。优先查明 +$182.17 权益桥残差，不把它写成 alpha。
2. **P0 闭合现有数据结局**：复用现有 planned/effective/fill 与 TCA，不另造复杂账本；把计划漂移、确认后排队、到达价到成交滑点分开。给 45 个 `confirmed_no_trade` 补可机检终态原因，只有证明终态未成交才可按预注册记零，未知不补零。RFC-225 报告在正式裁决前直接输出日聚类 CI/MDE 与功效，不靠临时外算。
3. **P1 现役参数保持不动**：entry-confirm 保留 20% holdout 至两臂覆盖≥95%并按 RFC-158 三态结算；RFC-225 保持 q99/0.15%/生命周期一次；3%→5% 按原 20 ET 日或 n≥20 观察及回滚条件，合并看 OVERNIGHT_GAP_STOP+SL_INITIAL 且 SIM/REAL 分列。此阶段不新增追价帽、快退、隔夜过滤或委托路由。
4. **P2 价格研究最多保留离线 P0，不自动立项**：若仍研究“合理价格”，沿用 `DEB-20261222.md §16` 的“原确认位到价→首个完整分钟反应”路径覆盖矩阵；冻结原 L/S/T/cap/TTL，不扫 5min/EOD 网格，不把原 RR/net RR 变成入场硬门。只有覆盖、成本、退出复刻均合格，才讨论 A=现行通用门、B=额外价格顺序的单假设离线配对；主读数为费用后净额/合格机会，未知不补零，报日聚类 CI/MDE、误杀赢家和剔最大贡献日。最低 n≥120/≥20 ET 日也只是框架，正式样本量由激活前功效计算决定。
5. **任何后续按 archetype 分治或收紧追价帽，必须先回应 C9/C16 复活条件**：不得以未触发集纸面错失收益立案，须证明事前路径的新数据、逐月一致性及不侵蚀原追价利润组；否则只可做覆盖审计，不进入交易行为实验。

### 12.6 对第 0 轮 Q1–Q5 的建议答复

- Q1：**部分接受**尾部集中，不接受“入场价已证非主因”的强句。
- Q2：**不批准方案 A 新影子/接线**；先修 v2/RFC-118 证据解释与功效。
- Q3：**不新增价位带闸门回放臂**；现有 early-risk/RFC-170/C16 已覆盖同轴，先闭合旧证据。
- Q4：**不并行另立 C/D**；C 与早紧/entry-confirm 重叠，D 继续 RFC-225 单变量。
- Q5：**需要且已完成本轮独立只读复核**；上述更正落档后再由用户裁决。

### 12.7 复现与未验证

- 核心 SQL 谓词同 §10；真跨日拆分为 `substr(entry_time,1,10)<>substr(exit_time,1,10)`，同日≥6h 单列；早紧读 `metadata_json.$._tight_sl_killed`。
- 最新日 SQL：`trade_date='2026-12-22'`（新开仓 cohort）与 `substr(exit_time,1,10)='2026-12-22' AND exit_price>0`（出场日生命周期）分别汇总 `pnl_net/realized_pnl/fees_est`。
- v2：`data/shadow/pullback_limit_replay_v2_latest.json` 的 `summary.per_day`、`summary.readout_card`、`summary.rfc118_gate_sim`；entry-confirm：`data/shadow/entry_confirm_forward_latest.json`。
- 未直连券商、未跑全仓 pytest（无代码改动）；PULLBACK/FADE 子切片为事后探索，不是新预注册结论；§2.2 当日区间分位与 §2.4 粗回放未独立复跑，不纳入本复核依据。

## 13. P0 实施回执（2026-12-23，用户「按照建议执行」）

> 本批只修测量、只读报告和权益对账，未改入场/退出/尺寸/REAL/20% holdout/隔夜参数，未启动价格经济实验。

### 13.1 口径与可复跑工具

- 新增 `scripts/deb20261223_tail_caliber_audit.py`：同一 DB 并列原 DEB 与 A9/A10，按 source/owner/exit_reason/exit config、真跨日/长日内、early-tight、多腿和 planned 覆盖分切；缺清洁谓词直接报错。生产产物 `/tmp/ftseek-tail-caliber.OkIhki/report.json`：原口径 **1068/−$5,020.1467**，A9/A10 **1062/−$4,355.5367**；2 条 POSITION_SYNC + 4 条 A9/数据质量排除不混表现。
- `scripts/da_chain_contract_audit.py --intent-only` 新增 TCA 阶段分解与 `da_plan_path_coverage/v1`。六 ET 日（12-15～12-22）产物 `/tmp/ftseek-da-p0-multiday.LO86TH/`：99 个方向、93 个结构完整、120 条 TCA 匹配（100 条有效离散盘口），但连续可执行路径/完整分钟反应/经济配对均 **0**，故 P2 不启动。
- 新增/修改的测量脚本均为只读 DB 访问；可选报告仅写 `/tmp` 或显式 output，无 cron、无生产下单消费方。

### 13.2 权益桥

- `scripts/daily_alert_summary.py::_daily_equity_gross` 对跨日全平扣 carry-in：历史减仓毛额 + 昨收剩余仓浮动毛额；prev_close 只取 `metadata.exit_gap.prev_close`，缺值/非法值/数量恒等失败整日 `not_judgeable`。日报 `realized_net` 保持生命周期口径，桥分子改标“权益归属毛额”。
- 生产 12-22 在相同 U=−$41.30 下复核：G=+$175.28、carry-in=−$204.395、残差 **−$22.22**（旧 +$182.17），净额仍 −$83.02；残差余量与模拟盘实际费用约 $24.18 + 报价时点差约 $1.96 相符。
- 前收 COIN 空头 `market_value=-$1,839.77` 为合法负债，`equity-(cash+mv)=$2,943.632=1.6×|mv|` 是隐含冻结/保证金占用字段缺口，不是数值损坏。本批不扩做 schema 迁移，留作独立计量项。

### 13.3 RFC-158 终态未成交

- RFC-158 新增 §12 计量附录，严格只收 T1+T2a 共 29 条；T2b 14 条、T2c 2 条继续未知。独立代码复核另修 `(inst,date)` 绑定、非法日期与 TIMEOUT 非终态边界。
- 生产 `data/shadow/entry_confirm_forward_latest.json` 已备份旧件至 `/tmp/entry-confirm-pre-p0.NNmjG9.json` 后正式重算：treatment/holdout 覆盖 **95.52%/96.43%**、T1=1/T2a=28、paired_days=28、verdict **OBSERVE**；总净差 −$4.8562、SL 负担下降 0.1339，CI 均跨 0，非 PASS。旧件备份 / 官方日志 `/tmp/entry-confirm-p0-official.log`。

### 13.4 RFC-225 报告增强

- `scripts/overnight_gap_budget_canary_report.py` 新增完整日聚类 CI80/CI95/MDE80、剔 top2、trim 费用/滑点和全事件首夜分布；旧 events 与旧 aggregate 字段不变。
- 当前报告 `/tmp/ftseek-rfc225-p0.48slWJ/report.json`：6夜/5日、ΣΔnet−$138.5158、日均−$27.7032、95%CI[−68.4489,+13.0425]、MDE80=$41.1149/日、effect<MDE；成本 $16.9058（费 $12.5208 + 滑点 $4.3850）。不自动生成经济 verdict，不改 canary 执行。

### 13.5 验证与未做

- 联合功能束 **358 passed**（entry-confirm/权益桥/DA/尾部/RFC-225）；RFC-225 单独 71P、DA 43P、权益 78P、尾部 2P 均包含在联合束中。W456 棘轮 **16 passed**。
- 完整棘轮其余：except:pass 934>930（干净 HEAD 同 934）、UTC−4 两项 21>20（干净 HEAD 同值），均为工作区既存问题，本批净新增 0、未抬基线；本批新增 W6 已修复并转绿。未跑全仓 pytest。
- 未改 `entry_confirm_gate.py`、交易配置、订单、仓位、REAL 权限、RFC-225 实臂或 3%→5% 参数；未启动新影子。实现提交 **82e37296a**（16 文件，+2273/−37）已推送 `origin/fix/20261222-chain-review-optimization`，回执见 handoff。
- **部署回执**：首次重启被自动模式 Stage 2 错误拦截；用户随后明确「允许」后重试成功。**MainPID 1872503、启动冒烟 8/8、NRestarts=0**；AAPL 14 股与 618/618 BOOKED 不变，entry-confirm 仍 OBSERVE，Dashboard 8901 LISTEN，启动错误日志 0。app registry 文案已加载。

---

## 14. 复查回执（Hermes，2026-12-23 15:00 CST，只读复核）

对 §12 独立复核与 §13 P0 实施（commit `82e37296a`、`0d3142e97`）逐条复算，结论：**通过**。

### 14.1 §12 更正项复算（均为只读查询 / 自带脚本复跑）

| §12 更正 | 复算结果 | 判定 |
|---|---|---|
| 真跨日 vs 同日≥6h 拆分 | 真跨日 144 / −$10,009.75；同日≥6h 40 / +$1,029.62；并集 184 / −$8,980.13 | 属实 |
| `SL_INITIAL` 中早紧规则占比 | 53 笔 −$7,231.57；`_tight_sl_killed=true` 26 笔 −$2,993.22 | 属实 |
| planned 锚覆盖 | tail audit: joined 932 / raw 741 / quality_shadow 276 | 属实 |
| 大亏 `mfe<0.3%` 基准 | 非大亏 13.4%、全体 17.3%（metadata 口径）、大亏 63~68%（276 子集 19.2% 近似） | 方向属实，原"全体 13%"错误 |
| v2 12-22 单日 cf_net_sum | `summary.per_day.2026-12-22.cf_net_sum=+10.95`（v1 为 −13.44 = 原引用错件）；全窗 median −5.78 / 158/456 / sign p=1.0 | 属实 |
| RFC-118 θ=0.25 门 | G4 t=1.53 p=0.13；G5 miskill 0.655；G6 forgone_same_ruler **464.16**；6.3bp/笔 | 属实（非"只欠一门"） |
| "入场价非主因"措辞 | 接受收窄：横截面 r≈0 不解释盈亏排序，不等于改路径的因果效应为 0 | 接受 |

### 14.2 P0 实施复算

- **变更面**：16 files +2273/−37；唯一 `app/` 改动 `shadow_registry.py` 4 行 `graduation_criteria` 文案（无行为）；`config/`、`entry_confirm_gate.py`、退出/订单/仓位**零改动**；新脚本 `mode=ro` 只读。
- **尾部审计脚本自跑**：1068 / −$5,020.15；A9+A10 1062 / −$4,355.54；overnight/`sl_initial`/planned 覆盖全对上。
- **权益桥实调**（`get_us_equity_reconciliation("2026-12-22", session_date="2026-12-22", broker_fetch=(-41.30,…))`）：gross **175.28**、carry-in **−204.395**、residual **−22.22**、within_tolerance=True（旧 +182.17）。
- **RFC-158 生产件**（10:27 重算）：coverage **95.52%/96.43%**、T1=1 + T2a=28=29、paired_days=28、sample gate ok、verdict **OBSERVE**、总净差 −4.8562、SL 负担降 0.1339、CI 均跨 0 → 未把 INSUFFICIENT 改写为 PASS。
- **RFC-225 报告自跑**：6 夜/5 日、ΣΔnet −138.5158、95%CI [−68.45, +13.04]、MDE80 41.11、成本 16.9058；未达 ≥30 夜/≥10 日门。
- **DA 路径覆盖自跑 12-22**：13 指令 / 12 结构完整 / 连续路径 0 / 分钟反应 0 / 经济配对 0。
- **测试**：6 个改动测试文件 **260 passed**；`tests/test_w456_log_hygiene_ratchet.py` **16 passed**。§13.5 的"联合 358"未整包重跑（既非全仓），未发现失败。
- **运行态**：systemd active、MainPID **1872503**、NRestarts=0、ActiveEnter **11:11:00 CST**（journal 见 10:09、11:11 两次启动）；12-23 当前日志 ERROR **0**；`open_positions` 仅 `US.AAPL LONG 14 @344.49 / SL 327.27`；`exit_intents 618/618 BOOKED`、`exit_legs 952/952 TERMINAL`。

### 14.3 遗留（未改，待后续）

- `data/reports/daily_alert_summary_2026-12-22.md` 仍为旧权益桥文本 `残差 +$182.17`（未回填；12-23 16:00 ET 起的新报告才走新算法）。**不手动改历史生成物**；是否回填由用户另裁。
- 其余：无新增错误；本回执不构成对 P1–P2（方案 A/B 卡等）的批准，仍需用户裁决。
