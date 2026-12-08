# DEB-20261205 · 论点失效退出前瞻预注册（盈亏同源下降低亏损合理退出 · 复用 RFC-213 · 待裁）

> **性质**：record-only 前瞻测量预注册草案。**不直接改生产、不下单、不接实盘、不放宽 SL、不新造管线**；复用 RFC-213 + invalidation_contract 现有资产。
> **缘起**：用户「DA 主链路要保持、多空不偏向；核心盈亏同源，如何降低亏损合理退出」+「如何看论点、如何保持论点合理性」。
> **关联**：RFC-213（论点驱动 TradePlan/状态机）、DEB-20261204-thesis-driven-position-and-fixed-horizon-diagnosis（另一 agent，H120 INCONCLUSIVE/盈亏同源 §2.3）、DEB-20261118（失效位/分层退出）、ADJUDICATED-CRITERIA C11/C12/C16。

## 1. 核心命题（盈亏同源-aware）

**要降亏损又不伤赢家，退出触发器必须瞄准「亏损源」本身 = 论点失效，而非任意价格/时间。**
- 任意价格/时间早退（30min 低 MFE −$777、固定 TP 全负）会误杀暂时回撤的赢家 ⇒ **已封**。
- **论点失效**天然与亏损同源（论点死的单大概率亏）、与赢家无关（论点活的单才赢）⇒ 在论点失效时小亏退出（先于硬 SL），压 avgL（−$116）而不碰赢家。
- **改变分布形状 ≠ 创造毛优势**（H120 INCONCLUSIVE）；本方案不创造毛 edge，只让退出更瞄准亏损源、改善偏斜。

## 2. 论点定义与合理性六道闸（复用现有资产）

论点四件：**机制 / 成立条件 / 失效条件 / 兑现尺度+期限**（`thesis_template`+`da_thesis`+`entry_archetype`+`invalidation_contract`）。

合理性六闸：①事前预注册非事后合理化（模板填充禁自由文本）②失效条件客观可观测（compile_structured_rules）③多级别一致（Elder 三屏 60m→15m→5m→1m，不让 1m 噪声推翻高阶论点）④无论点漂移（失效线入场固定，禁「等回本」挪线）⑤可证伪+机制接地⑥用 R 衡量非胜率自欺。

## 3. 测量设计（预注册冻结 · 复用 RFC-213 框架）

### 3.1 人群与论点切片
- 复用 RFC-213 首切片 **PULLBACK_LIMIT**（BREAKOUT 仅 2/7 笔无法攒样，R5.1 已证）；FADE_SHORT 另列。
- 每笔实际 DA 成交，按 `entry_archetype` + `invalidation_contract` 失效条件，record-only 标记「论点失效时刻 known_at」（第二根实际到达才算，无未来函数）。

### 3.2 配对反事实（同入场、论点失效退 vs 实际退）
- **A=实际臂**：实际 entry/exit/qty/direction，落库 gross/net 锚。
- **B=论点失效退臂**：同一实际入场，论点失效条件成立 → 下一可成交价退出（+3bps 不利滑点）；未失效则持到原始终灾 SL 或实际退出（不截断 B 路径）。
- **Δ = model(B) − model(A)**；正=论点失效退更好（降亏损）。
- 费用同尺（fee_model 同版本），parity 门 >$0.02 即 FIDELITY_FAIL。

### 3.3 预注册证据门（读数前写死，全过才提请上线）
1. **降亏损**：B 的 avgL / 左尾（<−$100 笔数 / worst5）较 A 下降；
2. **不伤赢家**：B 的右尾（>+$50 笔数 / top5）/ 原赢家保留率 ≥ A 的 90%（误杀赢家 ≤10%）；
3. **净增量**：ΣΔ_net > 0 ∧ 日聚类 CI80 下界 > 0 ∧ |mean| > MDE80；
4. **稳健**：剔最大单笔/最大日、0/3bps、前后半窗均同向；
5. **样本**：n ≥ 30 独立仓 ∧ ≥ 10 ET 日（RFC-213 机制门）。
任一不过 ⇒ INCONCLUSIVE/NOT_WORTH，留档反证，不上线、不换阈值救参。

### 3.4 与纯价格早退的机制区别（防偷渡封闭轴）
- 纯价格/时间早退（C 已封）：触发器=任意价格/时间，误杀赢家。
- 论点失效退：触发器=**入场论点的具体失效结构**（如 PULLBACK 跌破支撑双 5m 确认），须证明相对纯价格/时间有**机制增量**（同样本下论点失效退 vs 纯时间退的 paired Δ）。

## 4. 封闭边界（不碰）
- 不放宽 SL/摊平（C11）；不按形态做准入/配额（C16）；不用分析字段选股（C12）；不纯价格/时间早退（已封）；不取消隔夜（C17）；LLM 不直接下单/不改风险预算（RFC-213）。
- 灾难止损、组合风险、价格合法性、仓位上限始终由确定性代码控制。

## 5. 诚实边界
- **未证明**：RFC-213 FAILED_RECLAIM 现仅 3 独立仓/2 日，样本不足；旧 A1 单价格腿为负。本草案须先攒覆盖 + paired Δ。
- **不创造毛 edge**：只改善偏斜（降 avgL 保赢家），毛期望仍须入场源（EXT）解决。
- **回顾性诊断 ≠ 独立前瞻**：历史配对通过后仍须独立前瞻确认（n≥120/≥20ET日）才上线。
- 1m 缓存非 tick 真值；组合容量/并发/借券费未验。

## 6. 待用户裁
1. 是否批准 record-only 论点失效退出前瞻测量（复用 RFC-213，PULLBACK_LIMIT 首切片）？
2. 是否先做覆盖审计（论点失效条件落库覆盖率 + known_at 可得性）再攒 paired Δ？
3. 上线门：历史配对过门 + 独立前瞻确认 + 用户另裁，不自动部署。

## 7. 凭据 / 回滚
- **凭据**：本 DEB（纯 .md 草案）；复用 RFC-213/invalidation_contract/invalidation_shadow.py 现有资产；共识源 DEB-20261204-thesis-driven...。
- **回滚**：纯 .md，`git revert` 即可，无服务/数据回滚。

---

## 8. 执行结果（2026-12-05 · 两轮只读测量 · 用户「需要」批准）

### 8.1 第一轮：论点死活判别力 + 修复率（`/tmp/thesis_dead_alive_1205/`）

PULLBACK_LIMIT 可判定子集（覆盖仅 33.9%：45 票白名单外 95 仓无 1m + 89 仓追价 fill>pivot>1% ABSTAIN）：

| 指标 | 论点死 FAILED_RECLAIM | 论点活 WAIT |
|---|---|---|
| n / 独立日 | 21 / 14 | 82 / 39 |
| 笔均 | −$85.41 | −$2.86 |
| **修复率** | **42.86%** | **82.93%** |
| avgW / avgL | +$11 / −$158 | +$19 / −$111 |

- **未观察到「杀修复」形态**：论点死组修复率 42.86%<50%（死仓大多回不来，活组 82.93% 才是修复主力）⇒ 失效退出不杀修复。
- **判别力方向正**：论点死组笔均显著更差（−85 vs −3），Fisher p=0.0004（笔级）。
- 但死组仅 21 仓/14 日、同日配对 t=−1.36 不显著、修复率 95%CI [22%,65%] 无法排除 ≥50% ⇒ **UNDERPOWERED**。

### 8.2 第二轮：paired Δ 配对反事实（`/tmp/thesis_invalidation_paired_1205/`）

死组 FAILED_RECLAIM 成立后下一根 1m bar 开盘+3bps 早退 vs 实际退出。paired n=103，fee parity 通过（≤$0.0096<$0.02）。

| 口径 | ΣΔ_net |
|---|---|
| 全样本 | **+$840.20**（A 净 −2028 → B 净 −1188） |
| 剔最大单笔(ORCL) | +$466.27 |
| 死组 21 笔早退 | **+$1069.86（笔均 +$50.95）** |

**预注册五门**：
| 门 | 实测 | 判定 |
|---|---|---|
| ①降亏损 | avgL **−132.89→−66.82（腰斩）**、左尾 14→8、worst5 −1652→−1173 | ✅ PASS |
| ②不伤赢家 | **误杀 14.29%（>10%）、保留率 85.71%（<90%）** | ❌ |
| ③净增量 | ΣΔ+840 但 **CI80 含 0、mean 8.16<MDE80 23.36** | ❌ |
| ④稳健 | 剔极值同向，但**前半窗 −4.47 / 后半窗 +20.55 异向** | ❌ |
| ⑤样本 | 死组 n=21（<30） | ❌ |

- **误杀**：11 笔误杀中 9 笔为「早退杀小额赢家（$1–42）」——盈亏同源代价，未逃过。
- **负贡献来源**：6 笔 plan 终灾 SL 臂 −229.66（实际管线未执行 plan 原始 SL，COIN/SNDK 扛过 SL 反以 +20/21 离场，独立观察项）。
- 追价 cohort（NOT_PULLBACK_ABSTAIN，仅诊断）：diag-死 6 笔 mean −44.25 vs 活 100 笔 −4.65，方向一致但 n=6 不可判。

### 8.3 判定：INCONCLUSIVE（方向利好，功效不足）

**死组早退增量方向强（笔均 +$50.95、avgL 腰斩），核心假设方向被证实（论点失效退出能降 avgL）。但误杀 14.29%（盈亏同源代价）、增益集中（ORCL/CRM 大灾）+ 半窗异向（regime 依赖）+ 死组 n=21 UNDERPOWERED ⇒ 未过证据门。**

**处置：不上线、不毙掉，继续攒样挂账。** 攒样路径：仅新增交易（07-01 前 PULLBACK 已平仓为 0，历史无可扩），或扩 1m 白名单覆盖（95 笔 NO_BAR 未测）。历史配对过门后仍须独立前瞻确认才上线，不自动部署。

### 8.4 凭据 / 回滚
- 产物：`/tmp/thesis_dead_alive_1205/`、`/tmp/thesis_invalidation_paired_1205/`（per_trade 明细 + result.json + measure 脚本）。生产判定 import `app/playbook/pullback_failure.py`（R10/R11），fee parity 通过。
- 回滚：纯只读 + .md，`git revert` 本 DEB 即可，无服务/数据回滚。
---

## 9. 执行记录（2026-12-08 · 用户「同意」保守组合：record-only 前瞻攒样＋覆盖审计先行，白名单扩张暂缓）

### 9.1 裁决与实施
- 用户对本 DEB 待裁项批**保守组合**：①批准 record-only 前瞻攒样；②覆盖审计先行（只读）；③白名单扩张**暂缓**，等审计结果另裁；上线门不放宽（五门读前写死＋独立前瞻 n≥120/≥20 ET 日＋用户另裁）。
- 新 `scripts/settle_thesis_invalidation_forward.py`：cohort=PULLBACK_LIMIT ∧ **trade_date>=2026-12-09（FORWARD_START 预注册冻结）** ∧ clean ∧ 已平 ∧ pnl_net 已知（缺费不填零，剔出单列）；判定=生产纯函数 `pullback_failure.evaluate_pullback`（R10/R11），known_at=fill 后第二根完整 5m end+1min（不时间穿越）；A=实际 vs B=FAILED_RECLAIM 下一根 1m 开盘+3bps 不利滑点 / WAIT 持到 planned SL 触碰或实际退出先到者；费用同尺 `estimate_round_trip`，parity $0.02；五门/verdict 逐字实现 §3.3（KEEP_SAMPLING/FIDELITY_FAIL/PASS_FOR_USER_ADJUDICATION/NOT_WORTH/INCONCLUSIVE）。**12-05 历史配对（§8 INCONCLUSIVE）只作假设生成，与前瞻窗不混算**（同 RFC-220 era 分段先例）。
- 接线：registry `thesis_invalidation_forward`（与 thesis_management_shadow 分工＝机制/覆盖率 vs 退出经济 paired Δ，复用 RFC-213 轴不新增实验槽）＋cron `56 6 * * 2-6`（flock+timeout 900，备份 /tmp/crontab-20261208-pre-b1-thesis-forward.txt）＋`.env.us THESIS_INVALIDATION_FORWARD=1`＋台账 §14。零下单/零交易DB写/零推送/零模型券商调用，mode=ro+query_only；独立 cron 每轮现读 env，**未重启**。

### 9.2 覆盖审计首读（45 日窗 2026-10-24 起，只读实测）
- 130 闭仓（另 3 未平不计）：**judgeable MAIN 52（40.0%）**；NO_BAR 28（24 票在 45 文件白名单外：ABNB/AMD/AMT/APH/APP/DPC/DYN/EL/ELV/FLGT/FTNT/GFL/HOOD/MPWR/NEM/NTES/NXPI/PANW/RCL/SKHY/STX/TJX/TTEK/WING）；追价 plan_gap>1% ABSTAIN 50（**结构性排除**，非覆盖问题，白名单扩张救不了）；EXCLUDE_OTHER 0；net_unknown 0。
- 解读：目标人群（非追价）内覆盖 52/80=65%；§8 的 33.9% 是含追价分母口径。白名单扩 24 票可把 no_bar 段纳入，但**选择偏差风险**（白名单票 vs 全体）与 API 配额成本须权衡 ⇒ 扩张与否留用户另批，本批不动白名单。
- 产物 `data/shadow/thesis_invalidation_forward/coverage_audit.json`。

### 9.3 前瞻首读与验证
- 首读 n=0/days=0 ⇒ **KEEP_SAMPLING**（窗 >=12-09，今日 12-08 无窗内样本＝预期正常态，同 B4/RFC-220 窗前先例）；预注册常量测试锁死（`test_prereg_constants_frozen`）。
- `pytest tests/test_thesis_invalidation_forward.py` **12 passed**（era 分段/缺费剔除/不时间穿越/早退滑点/WAIT 两路径/parity/覆盖分类/幂等/判据冻结）；守卫合并（台账 10＋判据出处＋可见性＋compound distinct＋intent 唯一 16）**43+16 passed**。
- 回滚=注释 cron 行＋`.env.us THESIS_INVALIDATION_FORWARD=0`（无需重启），产物留档。

### 9.4 未验证 / 下一步
- 自然样本积累（首个窗内交易日 12-09；死论点事件稀少，n≥30∧≥10 ET 日须数周）；经济结论未证（§8 方向利好但误杀 14.29% 门未过，攒样正是看它能否收敛）；1m 收盘近似非 tick 真值；组合容量/并发/借券费未验。
- 下一机械点：每日 06:56 CST cron 自动结算；白名单扩张裁决等用户（输入=§9.2 审计）；五门过后再立独立前瞻确认批（n≥120/≥20 ET 日）＋用户另裁才谈上线。
