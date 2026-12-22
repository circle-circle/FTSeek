# DEB-20261222 · W7 昨收分母分叉 53 新键 实测拆解与处置

- 状态: 已执行 (2026-12-22, 用户「按建议优化执行」授权; 助手执行)
- 关联: `docs/debates/DEB-20260922-w7-chg-denominator-adjudication.md` (先修分母) · `docs/debates/DEB-20260911-*` (基线棘轮纪律) · `data/chg_denominator_baseline.json` · `data/loops/meta_audit/decisions.jsonl`
- 不改任何策略参数/阈值/仓位/交易代码。

## 1. 缘起

值班简报 (2026-12-22 早, ET 12-21) ① 段 P1 逾期 78 天:
`invariant:W7_chg_denominator_divergence ×53`。
读数 `data/invariant_check_latest.json` (checked_at 2026-12-21T16:05:04-05:00, window 2026-12-14, sample 66):
`divergent_n=143` / baseline `divergent=90` / 基线外新增 **53**。

简报给的三选一: 落 DEB 定口径 / 登记基线豁免 / 判退役 —— 不移动窗口。

## 2. 实测拆解: 53 = 38 (修法前) + 15 (修法后)

- **38 条 日期 09-11 ~ 09-21**: 全部早于 09-22「先修分母」落地 (DEB-20260922 §7 已写明遗留 38 键) → 修法前存量。
- **15 条 日期分布**: 10-28 1 · 10-29 1 · 12-02 1 · 12-11 1 · **12-14 8** · 12-15 1 · 12-18 2。

## 3. 15 条 post-fix 的根因 (由 ETS `features.change_percent` 反推隐含昨收, 对照日K)

| key | 真昨收 (日K) | ETS 隐含昨收 | PMI prev_close | 两样本时差 | Δchg | 分类 |
|---|---|---|---|---|---|---|
| 2026-10-28 US.STNG#4858 | 2026-10-27 84.56 | 85.33 | 85.33 | 9.6m | 2.71pp | 同分母·两路同陈旧 |
| 2026-10-29 US.ILPT#4935 | 2026-10-28 7.34 | 7.34 | 7.34 | 3.2m | 3.00pp | 同分母·时点差误报 |
| 2026-12-02 US.OKTA#5825 | 2026-12-01 206.28 | 206.28 | 206.28 | 9.9m | 3.15pp | 同分母·时点差误报 |
| 2026-12-11 US.NVDA#5968 | 2026-12-10 125.57 | **130.87 (12-07)** | 125.57 | 9.6m | 4.25pp | **分母分叉** |
| 2026-12-14 US.ARM#5992 | 2026-12-11 156.95 | **153.85 (12-07)** | 156.95 | 9.7m | 3.06pp | **分母分叉** |
| 2026-12-14 US.BA#5999 | 2026-12-11 159.87 | **164.99 (12-07)** | 159.87 | 9.7m | 2.65pp | **分母分叉** |
| 2026-12-14 US.CRM#5998 | 2026-12-11 164.09 | **180.21 (11-20)** | 164.55 | 9.8m | 7.90pp | **分母分叉** |
| 2026-12-14 US.MSFT#5993 | 2026-12-11 439.91 | **458.57 (12-07)** | 439.91 | 9.7m | 3.29pp | **分母分叉** |
| 2026-12-14 US.NVDA#5989 | 2026-12-11 127.53 | **130.87 (12-07)** | 127.53 | 9.6m | 2.69pp | **分母分叉** |
| 2026-12-14 US.PDD#5997 | 2026-12-11 91.52 | **86.68 (12-07)** | 91.52 | 9.7m | 5.49pp | **分母分叉** |
| 2026-12-14 US.TSM#5995 | 2026-12-11 330.97 | **340.80 (12-09)** | 330.97 | 9.7m | 2.40pp | **分母分叉** |
| 2026-12-14 US.UNH#6000 | 2026-12-11 341.69 | **358.60 (12-07)** | 341.69 | 9.8m | 4.59pp | **分母分叉** |
| 2026-12-15 US.NET#6019 | 2026-12-14 311.54 | 311.54 | 311.54 | 9.3m | 2.57pp | 同分母·时点差误报 |
| 2026-12-18 US.KMX#6056 | 2026-12-17 56.29 | 56.29 | 56.29 | 9.9m | 2.70pp | 同分母·时点差误报 |
| 2026-12-18 US.TSLA#6057 | 2026-12-17 376.03 | 376.03 | 376.03 | 10.0m | 2.28pp | 同分母·时点差误报 |

归纳:

- **9 条真分叉** (12-11 NVDA + 12-14 ×8): ctx 隐含昨收 = 12-07 (或 11-20 CRM) 收盘, 即 **一周前** 的日K收盘。
  根因定位: `app/data/market_data_router.py:699-713` (RFC-068 prev_close 注入) 取「最后一条 < today 的日K close」`_prior_pc[-1]`, **无「必须是上一交易日」的新鲜度校验**; 日K缓存陈旧时 (D5 降级 / quota 拦截) 取到多日前收盘; 09-22「用 prev_close 重算 change_percent」的方案把错的分母固化进 ctx。
- **5 条同分母·时点差误报** (ILPT / OKTA / NET / KMX / TSLA): 两路分母**相同且正确**, 分差来自 09:35:xx 的 PMI 快照与 09:45:xx 的 ETS 行之间 ~9.3–10.0 分钟的价格漂移 (2.3–3.1pp)。W7 判据把「±10min 窗内最小 |Δchg| > 2pp」当分母分叉, 未约束两样本时差足够小。
- **1 条同分母·两路同陈旧** (STNG 10-28): PMI 与 ETS 都用 85.33, 真昨收 84.56; 分差 2.71pp 来自时点差, 但两路昨收本身陈旧。

## 4. 裁决 (三选一 → 选「落 DEB 定口径」, 并执行可逆的那一步)

1. **38 条 pre-fix** → 写进 `data/chg_denominator_baseline.json`: `divergent` 90 → **128**; `refs` 追加 4 条诊断样本 (MSFT#5993 / ARM#5992 / CRM#5998 / NVDA#5968, 写裁决出处 `DEB-20261222`); `note` 追加一句出处。
   - 复核: 重跑 `_check_chg_denominator` → `silenced_known=128`, **`new=15`** (原 53), `healed=0`。
2. **15 条 post-fix** → **不豁免** (真实缺陷 9 条 + 测量误报 6 条), 留在 W7 里继续被守卫报出。
3. **meta_audit finding** `invariant:W7_chg_denominator_divergence` → `decisions.jsonl` 追加 **FIX_NOW** (action_due_by 2026-12-31, review_by 2027-01-15, pnl_path=measurement_validity, severity=P1)。

## 5. 下一批修复建议 (未执行, 待裁)

- (a) **prev_close 新鲜度守卫**: 注入前校验日K最后 bar 的日期 == 上一交易日 (美东, 含节假日历); 不满足则不注入/不重算, 并标 `change_percent_source='stale_daily_k'` 让下游可识别。落在 `market_data_router.py` prev_close 注入处。
- (b) **W7 配对收紧**: 两样本时差要求 ≤2min (或改取同一分钟样本), 否则记 unpaired 而不是 divergent —— 否则 6/15 的读数是价格漂移。
- (c) 阈值 2.0pp / 窗 10min / 窗口起点 都不动。

## 6. 局限

- 隐含昨收由 `current_price / (1 + change_percent/100)` 反推, `current_price` 可能是 mid/bid 口径;
  但匹配日K收盘的误差多为 0.00% (最大 0.13%), 定性可靠。
- 日K缓存 `data/cache/daily_kline_v1.json` 本身也可能陈旧; 本文只用它取「候选历史收盘日」做匹配, 未用它判定真昨收以外的结论。
- 38 条 pre-fix 只按日期界线 (≤09-21) 切分, 未逐条复验其根因 (DEB-20260922 §7 已记 38 键为该次读数)。

## 7. 实施记录 (2026-12-22, 用户「按建议执行」; 修复A + 修复B 已落地)

### 7.1 修复B 为何没按原案「时差 ≤2min 才判」落地 — 先证伪再改法

落地前先在两条影子档上测了原案的可达性: **≤2min 配对在 12 月 = 0/87** (12 月时差 549–600s,
10 月 92/286、11 月 33/176、08-09 月占多数)。PMI 09:35 快照 vs ETS 09:45 行是当前采样节奏的常态,
硬上 2min 门 ⇒ 哨兵在**现行采样形态下永久 paired=0、永不告警 = 守卫失明** (恰好与目的相反)。
且 12-14 那批真分叉本身的时差就是 9.7min — 加了 2min 门会把真目标一起丢进 unpaired。

改法 (同目的、更直接): 判定量从 `|Δchg|` 换成 **扣掉时点价格漂移后的残差**
`_w7_residual_pp`: `|chg_ets − (px_ets − pc_pmi)/pc_pmi×100|`。
- 同分母时两样本 chg 差 **完全等于** 价格从 p0 走到 p1 的幅度 (9.7min 漂移 2.3–3.1pp) ⇒ 残差 ≈0;
- 分母真分叉时, 残差 ≈ `|pc_ctx − pc_pmi|/pc_pmi` (与两样本时点无关) ⇒ 不随时间窗消失。
- **2pp 阈值 / ±10min 窗 / 窗口起止一字不动**; 缺 `current_price` 或 `prev_close` 的旧行退回原 `|Δchg|` (不失明)。
- 全量 895 对实测: 阈值 2pp 下 143 键 → 133 键; 未入基线的新键 15 → **11** (6 条漂移误报消失,
  9 条真分叉全保留 + **多抓到 1 条真分叉 12-14 US.AMD#5996** (残差 2.01pp, 旧 |Δchg| 仅 1.28pp 被漏报) +
  1 条 09-22 前存量 08-28 US.META#1860 (残差 2.40pp, 旧判据因漂移反向抵消仅 1.92pp 未报))。
- 基线 (`data/chg_denominator_baseline.json`) 同步: 移除 6 个漂移误报键 (08-19 ORCL#1267 / 08-21 AVGO#1438 /
  09-01 BWXT#2034 / 09-15 META#2699 / 09-15 ORCL#2702 / 09-18 TSLA#2916), 追加 08-28 META#1860 (存量豁免),
  refs/note 写本 DEB 出处; 128 → **123**, 实跑 `healed=[]`。
- 测试: `tests/test_w7_chg_denominator_sentinel.py` +3 (漂移误报不告警 / 9.7min 真分叉仍告警 / 缺价回退旧语义);
  变异验证 (pre-change worktree): 3 例中 2 红 (第 3 例是前提保持型, 修前修后都绿, 已注明)。
- 实施后实跑 `_check_chg_denominator`: `paired=895 / divergent_n=133 / silenced_known=123 / new=10`
  (10 = 12-11 NVDA + 12-14 八只 + 12-14 AMD)。

### 7.2 修复A: prev_close 新鲜度守卫 (已落地, `app/data/market_data_router.py`)

- 注入前校验日K末根 bar 日期 == 上一交易日 (`_prev_us_trading_day_str`, 用 `holiday_calendar.is_us_holiday`
  **只读缓存**, 热路径零网络); 不等 = 缓存陈旧/额度耗尽 ⇒ 不注入 `prev_close`、不重算 `change_percent`、
  写 `prev_close_source="stale_daily_k"` + `change_percent_source="stale_daily_k"`, WARNING 每标的每日一次;
  下游按缺数据 fail-open (B门/评分器语义)。日K完全不可得仍走原 `quote.prev_close` 回落 (标 `quote_fallback_no_daily_k`),
  回落值重算 chg 时标 `router_recomputed_fallback_prev_close` (不再伪装成 daily_close); TD `previous_close` 同标 `td_previous_close_fallback`。
- 代价 (如实披露): 日K额度耗尽期间 `prev_close` 缺 → B门 (飞刀) 按 fail-open 不触发; 这是「宁可缺数据」的已知取舍,
  影子档 W7 仍能盯 PMI vs ctx 分叉。
- 测试: `tests/test_router_prev_close_injection.py` +3 (陈旧日K不注入 / 新鲜标记 daily_k / quote 回落不标记成日K口径)
  + 夹具锚到真上一交易日 (否则周末/假日跑测试会假红); 变异验证: 新 3 例在 pre-change worktree 全红。
- 回归: `test_trigger_context_equivalence / test_market_regime / test_entry_confirm_gate / test_router_prev_close_injection /
  test_w7_chg_denominator_sentinel / test_invariant_d4_settled_fields / test_invariant_i10_exit_time` 全绿
  (唯一红 = `tests/test_entry_archetype_routing.py` 4 例, 在 HEAD worktree 同样红 = 并行 agent 的 sim_entry_budget WIP, 与本案无关)。
- 生效: 代码路径随 `systemctl restart ftseek-us` 加载; 活体证据 = 下个 ET 交易日 (12-22) 日志出现
  `[Router] prev_close 新鲜度守卫` WARNING (若仍陈旧) 或 W7 new 不再新增。
