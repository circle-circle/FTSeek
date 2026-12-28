# RFC-233 · 挑战者断言由代码核销（record-only，预注册草案）

## 状态

- [x] **已批准并落地 阶段 0**（2026-12-27，用户裁「确认先做B」）—— 只测不判，30 交易日 / ≥800 checks
- 实施：challenger `claim_checks` 字段 + `scripts/challenger_claim_checker.py`（只读）+ `tests/test_challenger_claim_checker.py`（16 passed）+ crontab `10 5 * * 2-6`（ET 16:10 等价）
- 类型: L1 观测层（**零交易行为变更**：不改 gate / 执行 / 分析师 prompt / yaml / DB schema）
- 上游：`docs/debates/DEB-20261226-ambition-review-chain.md`（hermes / claude-code / codex 三方收敛：只做 B，复用 `tripwire_checker`）
- 回滚：删 challenger prompt 新增字段 + 删新脚本 + 删 `data/shadow/challenger_claim_checks.jsonl`；样本按 `_debate.challenger_prompt_hash` 切分（字段已落，不需回填）
- 同批文件（批准后才改）：`/root/.hermes/skills/deep-stock-analysis/scripts/llm_synth.py`（仅 challenger JSON 契约 + 落盘透传）· `scripts/challenger_claim_checker.py`（新，只读）· `tests/test_challenger_claim_checker.py`（新）

## 一句话

给挑战者每条 `challenged_claims` 挂一个**机器可核断言**（`{metric, operator, value, deadline}`，复用
`invalidation_triggers` 的既有枚举），由代码在 deadline 判真假并只记账 —— 把「模型判模型」
变成「数据判模型」，**不改任何交易行为**。

## 1. 为什么（既有证据）

- 现状：challenger 输出 `challenged_claims`（散文）＋ `falsification_target` ＋ `flip_condition`，
  全为自然语言；**没有任何一条被代码核销过**，20 日 329 张卡 883 条 claims 全是文本
  （`data/opportunity_scan_2026-12-*.json` → `candidates[].debate.challenged_claims`）。
- 在册无同轴影子（`app/playbook/shadow_registry.py` 133 项，grep claim/断言/tripwire ⇒ 0）。
- 已有可复用的核销器：`scripts/tripwire_checker.py`（crontab 在跑、`enforce=false`），
  其 `evaluate_invalidation_triggers()` 已支持 收盘价 / 量比 / 5日涨跌 / 盘前涨跌幅 的
  `{metric, operator, value, deadline}` 判定与本币行情取值；**台账在写**
  （`data/tripwire_checker.jsonl`，6,214 行，最新 2026-12-24）⇒ 不是空设施。
- 为什么值得做：现有 challenger verdict 只进 gate 的 conf 折扣，其**语言结论从不被验证**；
  若 883 条 claims 中有一部分可结构化，则 30 个交易日即可得一个「challenger 说对了没有」的
  外部判分集，这是本项目第一次能测「证伪官本身准不准」。

## 2. 假设（可证伪）

- H1（可契约性）：challenger 能在 ≥50% 的 claim 上给出合法的 `{metric, operator, value, deadline}`。
- H2（可判性）：这些断言在 deadline 时 ≥80% 能取到行情并判出 true/false（不依赖新增数据源）。
- H3（有信息）：按「任一 check 命中」分组，组间结果（净额 / `fwd_return_t1_open`）差异
  日簇 t ≥ 2 且安慰剂 ≥95 分位 ⇒ 断言层比 verdict 文本更有判别力。
- **H3 不做承诺**：H3 为负（无判别力）也算本次运行完成，结论写「断言层无增量」，不追参数。

## 3. 变更内容（最小面）

| 层 | 改什么 | 不改什么 |
|---|---|---|
| challenger prompt | JSON 契约新增 `claim_checks` 一个字段 + 一句「无法给出可核条件时写 `null` 并在 `check_unavailable_reason` 写明」 | 既有 5 维验证 / verdict 判据 / 铁律 / event_contract 全不动 |
| 落盘 | `_debate` 透传 `claim_checks`（同 `challenged_claims` 现有写法） | 不改 `_debate` 其他键、不改 gate 消费 |
| 核销 | 新增只读脚本 `scripts/challenger_claim_checker.py`（单日/回填两用，输出 jsonl） | 不写 playbook、不下单、不挂 gate、不改 yaml |
| 消费 | **无**（record-only） | 不进任何判据、不进 IC、不进仓位 |

### 字段契约（复用既有枚举，不新造指标体系）

```json
"claim_checks": [
  {"claim_index": 0, "metric": "收盘价", "operator": "<", "value": 13.03, "deadline": "2026-12-29"}
]
```

- `metric` ∈ {收盘价, 量比, 5日涨跌, 盘前涨跌幅}（与 `invalidation_triggers` 同一枚举，核销器同一实现）
- `operator` ∈ {<, >}；`value` 纯数字；`deadline` 为 `YYYY-MM-DD`（可为空=次日收盘）
- `claim_index` 指向 `challenged_claims` 的下标（每条 claim 至多 1 条 check，可缺省=不可核）
- 不可核时 `claim_checks` 该条不出现且 `check_unavailable_reason` 非空（**禁止静默省略**，防 floor 效应）

## 4. 核销口径（代码判定，唯一实现）

> ⚠️ 落地时的口径修正（2026-12-27，原稿写"直接复用 evaluate_invalidation_triggers"，**做不到**）：
> 该函数的 deadline 语义是"过期跳过 (stale)"、收盘价带 ET≥15:50 门、价格阈值还要相对 entry_price
> 守卫（`_price_threshold_guard`）—— 这三条都是"失效条件"专用；对"判定日"语义会把本该判的样本判成 stale。
> 故：**metric 词表与取值公式逐字同源**（收盘价 / 5日涨跌 / 量比 / 盘前涨跌幅），判定时点独立实现
> （`scripts/challenger_claim_checker.py`），不在 tripwire 函数上套壳。

- 判定日 = deadline 当日；该日无 bar（假日/缺数据）顺延到下一个有 bar 的交易日；deadline 留空 = 卡片次日。
- 行情还没走到判定日 → `pending`（不写账、不锁幂等键）；有后续 bar 但判定日缺 bar → `unevaluable`。
- 核销时点：`deadline` 当日收盘后（或次日开盘前）一次性判定，写一行
  `{ts, card_date, symbol, verdict, tier, claim_index, metric, operator, value, deadline,
  eval_date, observed, state, note}`，`state ∈ {hit, miss, unevaluable}`（pending 不写账）。
- `state ∈ {hit, miss, unevaluable}`；`observed` 为实际取值；`pending` 仅用于运行日志，不写台账。
- 行情源：日线（与 tripwire 同路径）；取不到 ⇒ `unevaluable`（不猜）。
- **不核**「模型自述类」断言（如「我认为会涨」），只核可观测数值条件。

## 5. 预注册指标（写死，读数前不改）

| 指标 | 定义 | 基线（20 日，2026-11-25~12-24）|
|---|---|---|
| M1 可契约率 | 带合法 `claim_checks` 的 claim / 全部 claims | 0%（当前无字段）|
| M2 可判率 | state∈{hit,miss} 的 check / 全部 checks | — |
| M3 命中率 | hit / (hit+miss)；按 verdict 分层报告 | — |
| M4 判别力 | 卡级「任一 check 命中」vs「全部未命中」的结果差（净额、`fwd_return_t1_open`），**日簇配对 + t + MDE80** | — |
| M5 一致性 | check hit 与 verdict∈{DISAGREE,PARTIAL} 的同向率 | — |
| M6 漂移 | 与基线 verdict 分布（AGREE 22.8% / PARTIAL 74.8% / DISAGREE 1.8%，n=329）的偏离 | 基线本身 |

基线量级（20 日）：329 张卡 / 883 条 claims = **2.68 条/卡，≈44 条/交易日** ⇒ 30 个交易日约
1,300 条 claims。判据 MDE 参考（保守）：日净额 σ≈$279（A10 122 日）⇒ 30 日的 MDE80 ≈ $143/日，
**配对差的 MDE 在 阶段 0 样本上算一次并冻结**，之后不得改。

## 6. 判据与决策规则（预注册，先定死再读数）

阶段 0（**批准后即开，只测不判，30 交易日**）：
- 只产出 M1–M6 读数与该交易日的 jsonl；**不做任何结论、不设门**。
- 结束条件：满 30 个交易日 **或** 可核 checks ≥800（先到者）。

阶段 0 后裁决表（写死，不得事后改）：
- 若 M1 < 20% **或** M2 < 50% ⇒ 判「契约不可执行」，B 线关闭，不再改 prompt 重试。
- 若 M4 日簇 t ≥ 2 **且** 安慰剂（随机重排 check-卡配对 1,000 次）≥95 分位 ⇒ 才谈是否把断言层
  接进 gate（另立 RFC，不在本 RFC 内）。
- 其余 ⇒ 判「无增量」，结论落档并关闭，不得追参数或改口径重跑。
- 附：M6 偏离超 ±15pp 时先停跑查是否 challenger 输出被格式要求挤变形（看 `challenger_finish_reason`）。

## 7. 成本 / 风险

- 成本：**无新增 LLM 调用**（同一次 challenger 调用加字段，预计 +50~100 output tokens/卡 × ~16 卡/日）；
  核销脚本纯本地、无网络批量请求（日线复用既有 router 缓存路径）。
- 风险 1（floor 效应）：为凑格式编造可核但无关断言 ⇒ 由 M3（命中率异常低/高）与 M5（与 verdict 不一致率）
  暴露，不设门、只记录。
- 风险 2（样本偏差）：`challenger_tier != primary`（20 日 329 张里 17 张）与 `self_debate=true` 的卡
  按既有纪律单列、不计入 M4 主口径。
- 风险 3（行情覆盖）：`盘前涨跌幅` 覆盖率历史仅 26%（RFC-192 §10.2）⇒ M2 会分层报告
  四 metric 各自的可判率，不并成一个数。

## 8. 验证（批准后必做，代码级）

- [ ] `pytest tests/test_challenger_claim_checker.py`（枚举/边界/deadline/unevaluable 四类合成台账）
- [ ] 合成台账实跑：造重复键与缺列各 1 例，核对取首/末条与哨兵（`unevaluable` 不写成 `miss`）
- [ ] 生产 prompt 改动落 `_challenger_prompt_hash` 变化（新旧样本可切分），并核 `_debate` 里新字段确实落盘 1 行
- [ ] 核销脚本对 2026-12-24 历史罐回填 1 天，打印 1 行台账人工核对（只读）

## 9. 待裁（需你签）

1. 是否批 阶段 0（只测不判、30 交易日 / ≥800 checks）。
2. 是否接受「不改交易路径」为前提（本 RFC 不碰 gate/execution）。
3. 以上判据数字（M1≥20%、M2≥50%、M4 t≥2 + 安慰剂95%）是否照原样冻结。

## 10. 实施记录（2026-12-27）

| 项 | 落地 |
|---|---|
| challenger 契约 | `llm_synth.py::_run_challenger` 的 `challenger_system_v2` 新增 `claim_checks` + `check_unavailable_reason` 两键与 4 行说明；`_debate` 透传同两键 |
| 核销器 | `scripts/challenger_claim_checker.py`（只读；`--date / --backfill / --summary / --dry / --offline-bars`）|
| 测试 | `tests/test_challenger_claim_checker.py`：**12 passed**（四 metric 取值/边界/缺 bar 顺延/pending/幂等）|
| 现有契约回归 | `tests/test_da_challenger_fact_consistency.py`：45 passed |
| prompt 指纹切分 | 旧版 `_challenger_prompt_hash` = `40e9681c9661`（2026-12-24 四张卡）；改后按同函数算 = `83d020cb1889`（tag t0）⇒ 新旧样本可切 |
| 调度 | crontab `10 5 * * 2-6`（= ET 16:10 冬令时；夏令时右移 1h 成 ET 17:10，仍盘后）→ `logs/challenger_claim_checker.log`；无参默认**重扫最近 30 期**（不是只看最新一期）|
| 首跑 | `--date 2026-12-24`：cards=4 claims=6 **checks=0**（历史卡无该字段，符合预期）；首条 checks 将在改后首张卡出现 |

**已知限制**：`盘前涨跌幅` 依赖 `da_checkpoint` 快照（历史覆盖 26%），缺则 `unevaluable`；tier≠primary 的卡单列不混入 M4 主口径。

## 11. Claude Code 独立复查（2026-12-27）与修复

原文：`docs/debates/patches/raw-20261227-refc233-claude-code.log`（kimi-k3.1-pro via Claude Code CLI）。

- **高（已修）**：无参只处理最新一期 scan ⇒ 「12-24 出卡、deadline 12-29」这类样本永远不会被评测
  （pending 不写账 ⇒ 无再读路径）。修：新增 `select_targets()`，无参默认**重扫最近 30 期**
  （`--window`，已写账的由幂等键跳过；`--date/--backfill` 行为不变）。新增测试 1 条（13 passed）。
- **中（已确认无问题）**：JSON 示例括号合法、与既有 `invalidation_triggers` 写法同风格。
- **口径（已自查确认一致）**：`量比`= 判定日前 20 个交易日平均量（不含判定日）；`5日涨跌`= 判定日 vs
  5 个交易日前收盘 —— 与 `tripwire_checker._daily_reference_values` 的 `volumes[-20:]` /
  `closes[-5]` 同口径。
- 复查建议保留（未做）：无参窗口 30 期是否覆盖「deadline 更远」的断言 —— 目前契约示例写"可留空=次日"，
  若出现长 deadline 需把 `--window` 调大或改成"扫所有仍有未入账 checks 的期"。

## 12. 活体探针（2026-12-27，端到端，只读）

脚本：`/root/.hermes/cache/scratch/preflight_claim_checks.py`（`FTSEEK_SHADOW_RUN=1`，不写库）
样本：`opportunity_scan_2026-11-09.json` 的 `US.APP` 实时卡（复刻 `_run_challenger(analysis, data_text)`）+ 同一输出的 `process_day(dry=True)`。

| 探针 | 结果 |
|---|---|
| `_run_challenger` 返回键是否含 `claim_checks` / `check_unavailable_reason` | **有**（tier=primary，verdict=PARTIAL_AGREE） |
| 断言条数 → 可核条数 | 第 1 次：7 → **3**（收盘价 >386.38 / <345 / <293.36，deadline 11-09/空/11-30）；第 2 次：4 → **2**（收盘价 >360 / >345，deadline 11-10）|
| 不可核是否给原因 | 给了（逐条写明：指标不在 metric 词表 / 原始数据缺该字段），**未编造** |
| 核销器 dry 评估 | `claims=4 checks=2 hit=2 miss=0 unevaluable=0 pending=0`，`new_rows=2` |

**结论**：契约字段→落盘→核销 → 全链路通；M1 可契约率目前 **2/4 ~ 3/7（≈43–50%）**，
受限于 metric 词表（收盘价/量比/5日涨跌/盘前涨跌幅）与原始数据字段覆盖 —— 这是 M1 的实测基线，
后续 `--summary` 三率以此对照。`prior` 无字段的历史卡仍为 0（已预期）。

## 13. 核销器第二轮缺陷修复（2026-12-28）

- §11 遗留的固定30期窗口已取消：生产无参调用改为全期重扫，已写账行仍按幂等键跳过，
  远期 deadline 不会因出卡日跌出窗口而永久 pending。`--window N` 仅保留为人工限定窗口。
- `盘前涨跌幅` 原误读出卡日 checkpoint；现按 `eval_date` 读取判定日快照。新增出卡日+100、
  判定日−5的反例，最终必须记 `miss/-5`，不得记出卡日 `hit/+100`。
- `claim_checks` 拒绝 NaN/Inf、非整数 claim_index、无对应 claim 及非空非法 deadline；
  行情 close/volume 非有限值只记 `unevaluable`，不得因比较恒 false 被误记 `miss`。
- deadline 早于可用历史时不再把数月后的首根 bar 当作顺延交易日；该样本显式 `unevaluable`。
- 判定日当天允许等待日线落地；次日仍无数据则记 `unevaluable/no_bar_after_eval_day`，
  不再永久 pending 使 M2 分母漏掉不可判样本。
- 按文件头直接运行 CLI 的 `app` import 已修复；`except:pass/continue` 改为显式留痕/状态赋值，
  本脚本不再新增 except 棘轮命中。
- 验证：`tests/test_challenger_claim_checker.py` → **16 passed**；
  `./venv/bin/python scripts/challenger_claim_checker.py --date 1970-01-01 --dry` 实际退出0、零写入。
- M1–M6、30交易日/800 checks、阶段0后裁决表和交易行为均未改；未运行生产回填，未写新台账。
