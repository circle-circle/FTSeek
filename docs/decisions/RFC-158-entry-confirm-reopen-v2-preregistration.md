# RFC-158: entry_confirm 门重开（v2 形态）· 新预注册判据

> **状态**: 已批准 · 实施中（用户 2026-11-05 裁「重开 entry_confirm v2 形态」）
> **现行验收**: 以 §10「减少大亏损」目标为唯一 PASS/FAIL 主轴；§3 的 M/E 指标仅保留诊断。
> **日期**: 2026-11-05
> **作者**: Qoder (Bot)
> **审批人**: 用户（2026-11-05）
> **关联**: RFC-141（原始预注册，判据已被 10-31 INSUFFICIENT 裁决消耗）、DEB-20261104 §N4/§N5、判据字典 C9/C16、影子注册表 `entry_confirm_forward`
> **回滚**: `entry_confirm_enabled: false` + `systemctl restart ftseek-us`（孤儿自愈零卡单）；对照臂与产物留档

---

## 摘要

重开入场延迟确认门（形态 = v2：mid-vs-mid 同尺 + grace 2-of-3，delay 120s），并**配套重写裁决判据**。
理由：① 上一段（10-16~10-30，v2 代）判决 FAIL **不是机制证伪** —— 全体净均 −$0.80 → **+$3.78**、
净和 −$352.67 → **+$332.85**、SL_INITIAL 族 −$162.34 → **−$127.08**、非族 +$9.74 → **+$15.09**、
避免率 42.9%、opp_cost 中位 0.208%；判决卡在**族净均绝对严线 −$40**（族样本 n=7 时该目标统计上不可达）
与 opp_cost 均值 0.313 vs 上限 0.3（差 4bps）。② 用户 2026-11-05 主动提出重开（本周损失过大，
本周亏损 100% 是"速死族"，正是门瞄准的族）。③ **新判据必须能在样本量下可达**，否则三周后必然再 FAIL 一次，
且 FAIL 原因将是统计而非机制。

---

## 1. 执行内容（与用户指令的偏差必须显式说明）

| 项 | 值 | 依据 |
|---|---|---|
| `entry_confirm_enabled` | **true** | 用户 2026-11-05 裁「重开 entry_confirm v2 形态」 |
| 形态 | v2 不变：`ruler=mid` / `grace_sweeps=3` / `grace_votes=2` / `delay_sec=120` | `delay_sec=120` 是影子**唯一裁过的腿**（RFC-141 §4 明令不得升 5min/180s = 未预注册变体） |
| `entry_confirm_holdout_pct` | 0 → **20** | **偏差项**：10-31 关门裁决写明「复活须带 20% 对照臂（无对照臂永远不可归因）」。10-10 的「全量走门」裁决已被 10-31 的关门裁决推翻 ⇒ 取更新的更高优先级裁决。代价：约 20% 触发不走门（≈2 笔/日），按上一段门净贡献 $53/日折算少拿 ≈$6/日，换来同期对照臂 |
| `entry_confirm_fade_short_chase_cap_enabled` | true → **false** | **偏差项（一次一变量）**：该键**只在 `entry_confirm_gate` 模块内被读** ⇒ 门一开它就一起回来 = 第二个行为变更；且其判据从未被裁决（词典记「读数方向偏正但不显著 ⇒ 不构成开门依据」）⇒ 本次只重开主门，追价帽另立 RFC 预注册后再单独开 |

---

## 2. cohort 纪律（宪章第 2 律）

- **新 cohort 起点 = 2026-11-05**（开门日）。10-16~10-30 那段（v2 代，开门期）与 2026-08-01~10-10 基线段**均不得与新段混算**。
- 结算器已把基线冻结在开门前（`BASELINE_UNTIL=2026-10-10`）；**须追加"代际分块"**：新段单列，不与 10-16~10-30 合并。
- 门开着会改变每笔假设（交易数、通过率、名义额、费用、组合在险、死单率）⇒ 所有 per-trade 读数按新 cohort 切。

---

## 3. 新预注册判据（读数前写死，窗内禁改）

### 3.1 样本门

- 走门臂：开门后 SIM 真实成交 **n ≥ 60 ∨ ≥ 10 交易日**（沿用 RFC-141 §4）
- **对照臂：n ≥ 20**（新增，20% holdout 必须够；不达 ⇒ 只出描述性读数，不裁决）

### 3.2 机制量（强证据，不随市况漂 —— RFC-141 §5.4）

| # | 判据 | 阈值 | 上一段读数（参考，不作裁决） |
|---|---|---|---|
| **M1** | 避免率 | ≥ 30% | 42.9% ✅ |
| **M2** | CONFIRMED opp_cost **均值** | ≤ **0.35%** | 0.313%（中位 0.208% 仅作披露） |
| **M3** | **分方向放弃率差** \|SHORT−LONG\| | ≤ 15pp | 57.9% vs 44% = 13.9pp（勉强） |
| **M4** | **净经济价值** = (避免的亏损额 + 被放弃笔省下的往返费) / 确认笔的机会成本 | ≥ **1.2** | 上一段算式**漏了"省下的往返费"**（81 笔 × $5.13 ≈ $415）⇒ 本条为新增 |

**M2 口径写死说明**：上一版判据③ 只写 `opp_cost<0.3%`，未写均值/中位 ⇒ 实测均值 0.313（✗）/ 中位 0.208（✓）。
本 RFC **主判据取均值**（更严、更能反映尾部），阈值 **0.35%**（上一段实测 0.313% 留 12% 余量）。
**已知的事后性**：该阈值由上一段实测推出 ⇒ 如实披露；若未来认为中位才是正确口径，**须另立 RFC 改，不得在本窗内改**。

**M3 为何新增**：上一段空头通过率 42.1% vs 多头 56% ⇒ 门系统性砍空头，而空头是 10 月唯一赚钱侧。
本条把"不能砍掉唯一赚钱侧"从披露升级为判据。

**M4 为何新增**：上一段关门依据①"净经济价值 ≈ 0"只算了两栏（弃单躲 $1.6–2.3k vs 等待成本 $1.69k），
**漏了"被放弃笔省下的往返费"** ⇒ 净经济价值被低估。本条补齐三栏。
「避免的亏损额」用 `entry_confirm_post` 补记行（弃单后 +5m/+10m 的价格变动）做**短窗估计**，
**如实标注不是全程结局**（保守方向）。

### 3.3 经济量（弱证据，受市况混淆；仅在 M 全过时作辅助）

| # | 判据 | 阈值 | 上一段读数 |
|---|---|---|---|
| **E1** | 病灶族收敛：SL_INITIAL 族净均 **≥ 基线 −$162.34 的 50%（= −$81.17）** **且 族 n ≥ 10** | 两条同时 | −$127.08 / n=7 ⇒ ✗（**这次 FAIL 是有信息量的**，而非统计不可达） |
| **E2** | 不伤赢家：非 SL_INITIAL 族净均 ≥ 基线 +$9.74 的 80%（≥ +$7.79）；剔费口径 ≥ +$8.79 | 同 RFC-141 | +$15.09 ✅ |
| **E3** | 开盘窗子集（09:35–09:45）净均 vs 基线 −$2.2632 | **仅披露 + 预警**，不做自动停用 | 上一段 **−$13.92（变差）** ⇒ 预警项 |

**E1 为何改**：绝对严线 −$40 意为"几乎消灭该族"，在族样本 n 小时不可达 ⇒ 换成**相对基线的改善幅度 + 族样本门**。
改判据 ≠ 挪门柱（放宽后仍要求 50% 收敛且 n≥10，比原线更贴机制）。

**E3 为何只预警不自动停**：上一次"自动关门"就出在"INSUFFICIENT 被当作 FAIL 执行"，
这次不做任何自动改配置的动作（避免重演）。

### 3.4 裁决三态

- **PASS** = M1∧M2∧M3∧M4 **且** E1∧E2 全过
- **OBSERVE** = M 全过但 E 有不过（机制成立、经济读数未到或受混淆）⇒ 继续攒样
- **FAIL** = M 有不过（机制本身不成立）⇒ 提请裁关门

### 3.5 安全停（新增，必须有；20% 对照臂的第一用途）

| 触发 | 动作 |
|---|---|
| **对照臂的 SL_INITIAL 族净均 优于走门臂** | **立即停门**（`entry_confirm_enabled: false` + restart）—— 对照臂是熔断器，不只是统计对照 |
| 门放弃率 > 65%（上一段 51%） | 提请裁（不自动停） |
| 开盘窗子集连续 5 个 ET 日劣于基线 | 提请裁"开盘窗停用"（另立 RFC） |
| PASS 后连续 10 个 ET 日 | 提请讨论转正（REAL 另须用户签字，不自动） |

---

## 4. 三块必须持续披露的已知副作用

1. **通过率约 51%** ⇒ 门砍掉约一半触发 ⇒ 交易量、费用、组合在险、per-trade 全部漂移。
2. **空头被砍更狠**（上一段放弃率 57.9% vs 多头 44%）⇒ M3 判据监控它。
3. **"误杀 0"是幸存者偏差**：早期影子用事后 `exit_reason` 族标签人群 ⇒ live 前瞻里被掐的 **22 个空头方向偏正**
   （bridge 桶 n=25 均 +1.256%、全人群 n=47 均 +0.990%、WR 57.4%，均 p>0.1 不显著但方向偏正）。

---

## 5. 读数与"直接查看结果"

- **不需要另建面板**：settler 已挂 cron `37 6 * * 2-6`（ET 18:37 盘后）⇒ 每日出
  `data/shadow/entry_confirm_forward_latest.json`（含 M1~M4 / E1~E3 的自动判定）。
- **看什么**（不要看总 P&L —— 被放弃的单永不进 `trade_records`，普通账本里看不见收益）：
  ① 族净均 vs 基线；② 避免率 + opp_cost 均值/中位；③ 分方向放弃率与分方向净均；
  ④ **对照臂 vs 走门臂**（同期归因的唯一来源）；⑤ 放弃率与放弃笔的机会成本。
- 本批新增：settler 须输出 **M3/M4 两项新判据**与**代际分块**（新段单列）⇒ 改动随本 RFC 一并实施。

---

## 6. 验证项

| # | 验证 | 判据 |
|---|---|---|
| V1 | 配置生效 | `get_dotted` 读出 enabled=true / holdout=20 / ruler=mid / grace 3+2 / delay=120 / chase_cap=false |
| V2 | 冒烟 | `systemctl restart ftseek-us` + `startup_smoke_check.py --wait 90` **7/7** |
| V3 | 门真在拦 | 开门后首个交易日 forward jsonl 出现新行且 `type` 为 treatment；弃单率非 0 |
| V4 | 对照臂真在走 | holdout 行数 > 0（20% 命中）⇒ 否则对照臂是死的，读数不可归因 |
| V5 | 零行为外溢 | chase cap 键为 false ⇒ 该轴未被复活（一次一变量） |
| V6 | 无 YAML 重复键 | `entry_confirm_holdout_pct` 在 yaml 中只出现一次 |
| V7 | 回归 | 与基线逐条 diff 零新增失败 |

---

## 7. 审批记录

- [x] 用户 2026-11-05 裁「重开 entry_confirm v2 形态」（直接查看结果；本周损失过大）
- [x] 偏差项向用户显式申报：holdout 0→20（10-31 复活血路）、FADE_SHORT 追价帽显式关（一次一变量）
- [x] 判据重写（RFC-158）—— 因 RFC-141 §4 判据已被 10-31 INSUFFICIENT 裁决消耗，且族绝对严线在 n 小时不可达

---

## 8. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-11-05 | 初版 | 用户裁重开；配套新预注册判据（含 M3 分方向公平性、M4 净经济价值三栏、E1 相对收敛线、安全停对照臂熔断） |
| 2026-11-12 | 新增附录 B（只读分层口径「早·跳空」+ 现值读数） | 外部方法论调研发现该格是历史窗唯一明显负的格子，且亏损集中在速死族/隔夜跳空族（本 RFC 观测对象）。**仅增计量与 record-only 读数，不改 §3 判据、§10 目标、holdout 分配，不占 C1** |

---

## 9. 2026-11-05 观测口径修订（当前 cohort 仍为 n=0）

> 仅修计量与增加 record-only 观测；不改本章任何阈值、现役交易判定或 holdout 分配。

- **机制状态澄清**：现役组合仍是 UNPROVEN；历史 v2 归档 112 个 treatment 决策中，
  `ruler_used=mid` 61、`legacy` 51，不能整体称为纯 mid/grace 已验证。
- **grace 语义澄清**：实际为「120s 首逆启动 grace（不计票）→ 后续两逆放弃 / 任一回正确认」，
  不是 60/90/120 秒严格 2-of-3。归档 52 条 grace 均在最多两次后续观察内结束，无第三票或
  `unpersisted` 决策样本。
- **M4 尺子修复**：旧结算把 arm→post 的变动混入弃单价值，且对已经方向归一的 SHORT
  `mid_move_pct` 再按原始方向取号。新行改用 `mid/last_from_confirm_pct`（弃单→+5m/+10m、
  方向归一百分比），LONG/SHORT 统一 `max(0,-move_pct*100)`；缺新字段的旧行不得进入新 M4。
- **R1 路径影子**：同笔最终 forward 行新增 60/90/120 秒路径与 `r1_would_confirm`，规则为
  三个有效 mid 观察中至少 2 个同侧；非 mid、缺点或时点误差 >20s 只标 unevaluable，
  不消耗票数、不改变现役判定。至少 30 个可评估样本且覆盖 10 日后才做经济比较。
- **holdout 不改分配**：SHA1 分流保持不变；报告新增 direction/session/archetype 分层，
  防止总体 20% 掩盖关键子群失衡。

详档：`docs/debates/DEB-20261105-entry-confirm-v2-mechanism-hardening.md`。

---

## 10. 2026-11-05 首样本前目标澄清：减大亏优先，接受量少和小胜率下降

### 10.1 用户裁决与修订合法性

- 用户明确：120 秒确认门是其原始设想；此前取消的一项原因是指令量、真实成交量下降。本周 DA 每日指令量已提高，
  重开的目的是**真正降低大亏损**，可以接受更少的小盈利和更低的盈利胜率。
- 本修订写入时活跃 `entry_confirm_forward.jsonl` 为 **0 行**，RFC-158 新 cohort 的 SIM / treatment / holdout
  均为 **n=0**；不存在看过新样本后按结果挪阈值。空文件 SHA1 为
  `da39a3ee5e6b4b0d3255bfef95601890afd80709`。
- 现役交易参数不变：`enabled=true / delay=120s / holdout=20% / ruler=mid / grace=3+2`，
  FADE_SHORT 追价帽仍为 `false`。本节只替换验收目标，不改变任何入场、仓位或退出行为。

### 10.2 同期分配口径

每个 arm 以 **resolved assignment** 为单位，而不是只比较成交后的幸存者：

1. treatment `ABANDONED`：实际未开仓，实际净额记 0；它同时减少费用和左尾暴露。
2. treatment `CONFIRMED` 与 holdout：必须按 `decision_id` 联接已平仓的 `PLAYBOOK_SIM` 交易，使用扣费净额。
3. 未平仓、缺交易联接或结局未知的行列为 `unresolved`，**不得补 0**，也不进入 resolved 分母。
4. 两臂各自结局覆盖率必须 ≥95%；未达时只能 `INSUFFICIENT`，防止把数据缺失伪装成减亏。

指标：

- `SL负担 = Σ max(0, -net_i) × 1[exit_reason=SL_INITIAL] / N_resolved`。
- `总净额/分配 = Σ net_i / N_resolved`。
- 同时披露 `SL_INITIAL事件/100分配`、最差 10% 分配的平均净额、最差单笔净额和两臂覆盖率。
- 日聚类使用同一 ET 日两臂 resolved assignment 的均值差；只有两臂当日均有结局才进入 paired-day 统计。

### 10.3 样本门与三态

样本门必须全部满足：

- treatment resolved **n≥60**；holdout resolved **n≥20**；
- 同期配对覆盖 **≥10 个 ET 日**；两臂结局覆盖率均 **≥95%**。

| 裁决 | 条件 | 动作 |
|---|---|---|
| **PASS** | `SL负担_holdout − SL负担_treatment > 0`，其日聚类 80%CI 下界 >0，且 `总净额/分配_treatment − 总净额/分配_holdout ≥ 0` | 证明减大亏且未牺牲总净额；REAL 仍须另行签字 |
| **OBSERVE** | 样本足够但方向、显著性或总净额护栏尚未同时满足，且未达到 FAIL | 保持 SIM 实验，不调参、不追求交易数 |
| **FAIL** | SL 负担或总净额恶化，且对应日聚类 80%CI 整体低于 0 | 只提请用户复核，不自动关门 |
| **INSUFFICIENT** | 样本、配对日或覆盖率未达门 | 不作 PASS/FAIL |

### 10.4 旧指标的新角色

- M1 避免率、M2 机会成本、M3 分方向放弃差、M4 短窗经济价值、E1/E2 及盈利胜率继续输出，
  但均为**诊断项，不再单独触发 FAIL 或自动关门**。
- 特别是“非 SL_INITIAL 小赢家减少”“成交数下降”“胜率下降”本身不再是失败；只有总净额护栏恶化才构成经济反证。
- §3.5 的“对照臂第一次 SL_INITIAL 净均更好就立即停门”由本节取代：小样本单侧波动不能自动关门。
- `TOO_EARLY / INSUFFICIENT / OBSERVE` 均表示尚未证明优势，不表示已经减亏；现役开门是用户批准的 SIM 实验。

---

## 附录 A — mid 尺子按天静默降级的根因修复 (2026-11-06, 缺陷修复 L1)

### A.1 现象

重开首日 (11-05) 4 笔 arm 全部 `mid_arm=None / ruler_used=legacy`，与"v2 = mid-vs-mid 同尺"
不符。历史窗口内并非如此：10-16~10-30 的 170 条 treatment 里 `mid` 61 / `legacy` 55，
且呈**按天聚簇**（10-22/10-29 全 legacy，10-30 全 mid）。

### A.2 根因（两层订阅台账都只记 symbol、不记 type）

1. `futu_lv3_provider.subscribe()`：`new_symbols = [s for s in syms if s not in _subscribed_symbols]`，
   而 `retry_symbols` 只覆盖"**曾失败**的类型"。一个先用精简集 (QUOTE+K_1M) 订过的 symbol，
   后来请求 ORDER_BOOK/TICKER 时 —— 从未申请过该类型 ⇒ 既不在 new 也不在 retry ⇒ 整只跳过。
   `subscription_manager.ensure_subscribed()` 的 `_subscribed_codes` 同病。
2. 生产时序（11-05 复现）：重启后 `PositionMonitorLoop` 先用精简集订 44 只扫描池（含
   GOOG/CRM/BA/LMT），240ms 后活跃集才带 ORDER_BOOK 订基准 4 只；等到活跃集 17 只来补时，
   11 只已被判"已订阅"⇒ 全天无盘口推送。
3. 无盘口 ⇒ `market_data_router` 以 `last_price` 顶 bid/ask (`book_is_proxy=True`) ⇒
   `entry_confirm_gate._current_quotes()` 判 mid 无效 ⇒ 该笔回落 legacy 混尺（留痕 `ruler_used`）。
   实测 TCA 台账：11-05 CRM/BA `bid==ask==成交价, mid=null, book_is_proxy=true`。

### A.3 影响量化（修复前实测）

- 61 条两端都有真盘口的 treatment 行：legacy 判 pass 28、mid 判 pass 34 ⇒ **6 条 (9.8%) 结论相反**；
  opp_cost 均值 legacy +0.066% vs mid −0.032%（混尺系统性高估机会成本）。
- 即"mid 未生效"不是显示问题，它按天改写了 1/10 的入场判定。

### A.4 修法（类型权威只留 provider 一处）

- provider 新增 `_sub_types_by_symbol`：按 per-symbol 已成功类型算 `missing_types`，只补缺失类型
  （不重订已有类型）；失败仍落 `_failed_sub_types` 供下轮重试；四类清场点（disconnect /
  force_reconnect / close / unsubscribe_all）同步清空。
- manager 侧**删掉符号级短路**（原 `if not new_codes: return`）：请求一律转发给 gateway，
  由 provider 判类型差集。类型全齐时 provider 是零 SDK 调用的空操作 ⇒ 也不引入并行台账。
  这一层原有 `+N` 日志在实测中是虚报（manager 打 `+14`，provider 实际只新订 3 只）。
- 不动的部分：`data_sources.futu_lv3.stock_sub_types` 仍为精简集（ADR-013 的 CPU 取舍不变）；
  只有**进入活跃集**的标的才会新增 ORDER_BOOK/TICKER，订阅失败按类型留 warning。

### A.5 行为含义与回滚

- 本修复使 mid 尺子**真的生效** ⇒ 同一样本上入场判定约 9.8% 翻转（方向：更少弃单）。
  属恢复 §5.10 设计语义，但效果仍是"门放开一点"，与本 RFC 的 treatment/holdout 读数一并观察。
- 回滚：`git revert <提交>` + `systemctl restart ftseek-us`；无需改配置。
- 验收：重启后日志出现 `[FutuLV3] 补订缺失订阅类型 …`，且原 44 池标的的 ORDER_BOOK 订阅
  出现在 `✅ 已订阅 N 只美股 ORDER_BOOK` 列表内；次日 RTH 的 `ruler_used` 应恢复 mid 占比。

---

## 附录 B — 只读分层口径：早·跳空 (2026-11-12)

> **性质声明（先读）**：本节只增加一个**记录型分层口径**与一次现值读数。
> **不进入 §3 判据、不进入 §10 目标、不改 holdout 分配、不占 C1 名额、不构成任何门。**
> 若将来要把本口径升级为判据，须用户另裁 + 重新预注册（宪章第 2/4 律）。

### B.1 为什么要这个口径

外部方法论调研（`docs/analysis/2026-11-12-umar-method-borrowing.md` §9–§11）在历史窗（2026-07-01→11-11，n=822）测出一件事：
**常规时段入场 <10:00 且当日 `|开盘跳空| ≥ 1%` 的成交是唯一明显负的格子**（n=298，笔均 −$10.71，净 −$3,192），
而同一人群的亏损**并非入场质量更差**（MFE 中位 0.58% vs 晚段 0.53%），而是集中在：

| exit_reason | n | 净$ |
|---|---:|---:|
| `SL_INITIAL`（速死族） | 28 | −4,638 |
| `OVERNIGHT_GAP_STOP`（隔夜跳空族） | 8 | −2,384 |

剔最差 8 笔后该格为 −$2.37/笔（≈0）。⇒ **它是"速死族是否集中在这一格"的人群刻画**，
正好落在本 RFC 的观测对象上，因此适合并入本 RFC 的只读读数，**而不是另立一个新门/新实验**。

### B.2 口径定义（写死，供后续复现）

| 项 | 定义 |
|---|---|
| 人群 | 带 `metadata_json.entry_confirm` 状态的 `PLAYBOOK` 已平仓成交（join `playbook_instructions.metadata_json.entry_confirm`） |
| arm | `status` ∈ {`CONFIRMED`(treatment), `HOLDOUT`(control), `ABANDONED`(弃单，不产生成交)} |
| 早 | `entry_time[11:16] < "10:00"`（ET，与本 RFC §9 的时点解析同源） |
| 跳空 | `open / prev_close − 1`，`|·| ≥ 1%`；日K 取 `data/replay_bars_daily/US_*.json`（QFQ），**按日期序取前一交易日收盘**（防前视：2026-11-12 实测该口径曾误用当日收盘，使读数符号翻转） |
| 无日K | 单列，不并入任何一格 |
| 读数 | n / 净$ / 笔均$ / 死单率（`mfe_pct<0.3`，A11 口径） |

复现：`/tmp/umar_probe/rfc158_appendix.py`（sqlite `mode=ro`，零网络、零写入；如转正应落 `scripts/` 并按 REPLAY-SCRIPT-LEDGER 公约登记）。

### B.3 现值读数（cohort 起 2026-11-05，截至 2026-11-11）

- 指令 277 条，带 `entry_confirm` 状态 **62** 条：`CONFIRMED` 28 / `ABANDONED` 16 / `HOLDOUT` 18；
  `ruler_used`：`mid` 40 / `legacy` 4 / 缺 18。
- 已平仓且带状态的成交 **n=38**（treatment 23 / control 15；日簇 5 / 4）。
- **距离 §3.1 样本门仍远**（treatment 需 n≥60 或 ≥10 交易日；control 需 n≥20）⇒ 本读数**不裁决任何事**。

| 格 | n | 净$ | 笔均$ | 死单率 |
|---|---:|---:|---:|---:|
| 早·跳空 | 15 | +112.92 | +7.53 | 0.0% |
| 早·平开 | 9 | −13.97 | −1.55 | 22.2% |
| 早·无日K | 6 | −22.09 | −3.68 | 33.3% |
| 晚·平开 | 7 | −20.35 | −2.91 | 28.6% |
| 晚·跳空 | 1 | +64.90 | +64.90 | 0.0% |

### B.4 必须同时记住的三件事（防误读）

1. **方向尚未复现**：历史窗该格 −$10.71/笔，新 cohort 同格 +$7.53/笔（n=15）。两边都不可裁；
   这说明**历史窗的分层结论不能当前瞻预期**，更不能据此提前设门。
2. **该口径与 §3.1 判据正交**：即使将来该格持续为正/为负，也不能替代 treatment/control 的主读数。
3. **不得用于 holdout 再分配**：SHA1 分流保持不变（§9 同款约束）。

## 11. 2026-12-04 unresolved 覆盖率归因补丁（判据不变）

- 当前 treatment/holdout 覆盖率仍分别为 **89.44%/89.09%**，所以 verdict 继续 `INSUFFICIENT`，95% 门不降低。
- 全量逐 assignment 只读归因：treatment 17 个 `confirmed_no_trade` + 2 个真实 `open_trade`；holdout 6 个 `confirmed_no_trade`；**identity_conflict=0**。11-20 已知零执行日贡献了集中的一批无成交记录。
- `confirmed_no_trade` 表示确认/对照后没有任何 PLAYBOOK_SIM 成交记录，无法区分未成交与链路漏记；不得事后补成净 0。真实未平仓也不得提前记 0。
- 结算器新增顶层 `unresolved_reasons`（treatment/holdout/total），只补原因分类，不改变 assigned/resolved 分母、净值、阈值或交易行为；既有 assignment_integrity 数值结构保持不变。
- 契约：85 例 entry-confirm 文件绿；最终执行面 443 passed/3 存量红。生产最新产物已刷新，verdict 仍 INSUFFICIENT。
- 后续真正需要减少的是新产生的 `confirmed_no_trade` 未知态；旧样本不洗白，不为提高覆盖率而改判据。

### 11.1 2026-12-04 独立复核注（reviewer，只读）
- 自行重算（jsonl＋DB mode=ro，不调结算器函数）与生产 `data/shadow/entry_confirm_forward_latest.json`（mtime 13:29，未被复核覆盖）逐字一致：treatment assigned=180/resolved=161/cov=0.8944、holdout 55/49/0.8909；`unresolved_reasons`=treatment{confirmed_no_trade:17,open_trade:2}/holdout{confirmed_no_trade:6}/total{23,2}；identity_conflict=0；verdict=INSUFFICIENT（cov<95%、paired_days=16≥10、n 门满足）。
- 补丁仅在 `current_cohort.tail_objective` 下新增 `unresolved_reasons`，assigned/resolved 分母/净值/阈值/交易行为不变 ⇒ **合理有效**。`tests/test_entry_confirm_gate.py` 85 passed。
- 次要：L337「443 passed/3 存量红」与 RFC-224 §5 同缺可复跑命令/文件清单，无法按字面独立复现（两离线夹具红已证存量）。详见 RFC-224 §6.4。

## 12. 2026-12-23 终态未成交证据化记 0（计量附录；判据不变）

### 12.1 授权、范围与对 §11 的说明

- 2026-12-23 用户明确「按照建议执行」，授权本次 **P0 测量修复**：把**证据可机检证成的终态未成交**按本附录记实际净额 0，以提升 `confirmed_no_trade` 的结局覆盖率。
- 本附录只修 **resolution 契约与计量实现**，不改变：
  - §10.2/§10.3 的样本门（treatment n≥60、holdout n≥20、配对日≥10、两臂覆盖率≥95%）与 PASS/OBSERVE/FAIL 判别式；
  - `RFC158_TAIL_MIN_COVERAGE=0.95` 等既有常量；
  - 20% holdout 分流（SHA1 不变）、生产入场/下单/仓位/退出行为、`entry_confirm_gate` 与配置；
  - 现有 `ABANDONED` 的处理（treatment 全 ABANDONED 仍记 abandoned 净 0，不混入本附录）。
- **对 §11 的追溯说明（必须一并披露）**：§11 曾写「旧样本不洗白，不为提高覆盖率而改判据」。本次追溯应用于旧 45 条 `confirmed_no_trade` **已获本次用户『按照建议执行』的明确授权**，且证据规则先于实现/重算写入本附录、按机制定义而非按结果挑 tier；不属于事后放宽阈值。旧 45 条中只有 **29 条**（T1 1 条 + T2a 28 条）满足本附录证据规则，**T2b 11-20 的 14 条与 T2c 12-02/03 的 2 条保持 unresolved**，不为凑覆盖率纳入。
- 本附录规则对 treatment 与 holdout **对称适用**；不得只给 treatment 记 0。

### 12.2 证据等级与时间边界（预注册，先于实现）

一条 `treatment CONFIRMED` 或 `holdout` 的 assignment（`still_triggers is True`、无 closed/open trade 联接），只有满足以下全部条件才可按 **net=0** resolved 为 `terminal_no_trade`：

1. **时间边界（ET 日）**：`instruction.date < 结算 ET 日`（严格早于结算当日 ET 日期；结算日以 `America/New_York` 日期计算，不使用宿主时区/naive now）。同日或未来日期的指令不适用。结构依据：`auto_execute` 仅按 `get_instructions_by_date(today)` 选取当日指令，跨日后旧日期不再被正常执行路径选中。
2. **无成交/无记账冲突**：`trade_records` 中不存在该 `decision_id` 的任意行（含任意 `source_type`、含未平仓）；`entry_booking_outbox` 无该 instruction 行；指令 `execution_price/time`、`exit_price/time/reason` 为空且 `outcome` 不在 `win/loss/holding`。若后续出现任何成交记录，closed/open trade 检查优先于本分支，ground truth 自动覆盖。
3. **`execution_attempt` 证据等级（只接受 T1 或 T2a）**：
   - **T1 券商零成交终态**：`execution_state='PENDING'`、`executed=0`、`execution_attempt>=1`、`broker_order_id` 为空、`broker_order_status` 归一化后属于零成交终态集合（`DEFINITIVE_REJECT/FAILED/CANCELLED_ALL/CANCELLED/DELETED/DISABLED/REJECTED/EXPIRED/SUBMIT_FAILED`），且 `metadata_json.entry_fill.observed_qty=0`（若 `dealt_qty` 非空也必须为 0）。
   - **T2a 从未认领/从未到达券商 + 同日正常盘后截止佐证**：`execution_state='PENDING'`、`executed=0`、`execution_attempt=0`、`broker_order_id/broker_env/broker_order_status` 全空；并且 `trigger_miss_telemetry.jsonl` 存在该 `inst_id`、同一 `date` 的 `after_cutoff` 行，且该 `(inst_id, date)` 的所有 `after_cutoff` 时间戳（按 ET 解析）都落在同日 `[14:00, 20:00)` ET（正常盘后截止窗）。缺 `after_cutoff` 或存在 `>=20:00` ET 的 `after_cutoff` 行（包括 11-20 日级早停与 12-02/03 日级延后收尾）均不满足 T2a。
   - **T2b（11-20）与 T2c（12-02/03）**：分别因日级无 `after_cutoff` / 存在 23:5x ET `after_cutoff` 保持 unresolved，本次不纳入；即使其 `execution_attempt=0`、无成交，也不为凑 95% 门而放宽时间边界。
4. **禁止作证项**：`skip_reason`、`outcome='missed'`、`metadata_json.terminal_block_reason*`、`updated_at`、`pnl` 等事后标签/回填字段不得单独作为终态未成交证据；`skip_reason` 在 `executed=0` 时会被生成回写覆盖，`updated_at` 滞后交易日 6~31 天并被反复 touch。它们只可作诊断展示，且与状态机/账本冲突时以账本为准。
5. **未知仍不补 0**：不满足 T1/T2a 的任何 `confirmed_no_trade` 保持 unresolved（`unresolved_reasons.confirmed_no_trade`），不进入 resolved 分母。

### 12.3 对旧 45 条的预期应用与披露

- 按上述最严 T1+T2a 规则，旧 45 条（treatment 32 / holdout 13）中 **29 条证成**（T1 1 条：inst 5661；T2a 28 条），其余 16 条保持 unresolved（T2b 14 条均 11-20；T2c 2 条：inst 5840 / 5850）。
- 只读模拟该 29 条记 0 后：treatment/holdout 覆盖率约 **95.52%/96.43%**（达到 ≥95% 门），配对日约 28，总净额/分配差约 −4.86、SL 负担下降约 +0.13，日聚类 80%CI 仍跨 0；verdict 只能为 **`OBSERVE`**，不会成为 `PASS`。即使未来放宽到全部 45 条，判决也仍为 `OBSERVE`。不得以「覆盖率过门」宣称门有效或改参数。
- 生产 `data/shadow/entry_confirm_forward_latest.json` 的重算/覆盖须在实现并验证后由用户发起的正式结算执行；本批实现/测试只在临时目录产出报告，不覆盖生产产物。

### 12.4 实现、独立复核与正式结算回执（2026-12-23）

- 实现仅限 `scripts/settle_entry_confirm_forward.py`、测试和 registry 说明；`entry_confirm_gate.py`、生产配置、holdout 分配与交易行为未改。默认不传 proof 时 `tail_objective` 保持旧语义。
- 独立复核补三处边界：after_cutoff 证明绑定 `(inst_id,date)` 而非只绑定 inst_id；非 ISO 日期不得进入证明；`TIMEOUT` 从确定零成交终态集合移除。closed/open trade 始终优先，T2b/T2c 不补 0。
- 临时复算 `/tmp/ftseek-entry-confirm-p0.5IwODb/latest.json` 后，正式运行 `scripts/settle_entry_confirm_forward.py` 刷新生产 latest；旧件备份 `/tmp/entry-confirm-pre-p0.NNmjG9.json`，官方日志 `/tmp/entry-confirm-p0-official.log`。
- 正式结果：treatment resolved 277/290、coverage 0.9552；holdout resolved 81/84、coverage 0.9643；T1=1、T2a=28，T2b/T2c=16 未补 0；paired_days=28，sample_gate.ok=true，verdict=**OBSERVE**。总净差 −4.8562，SL 负担下降 0.1339，日聚类 CI 均跨 0，非 PASS。
- 验证：本批联合功能束 358 passed；entry-confirm 相邻束 195 passed、naive-now 11 passed；W456 16 passed。except:pass 与 UTC−4 存量红未抬基线；未跑全仓 pytest。
