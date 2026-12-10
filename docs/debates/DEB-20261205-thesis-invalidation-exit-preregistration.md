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

### 9.5 独立复核勘误（2026-12-08 晚；交付未验收，不作策略依据）
- **状态撤回**：§9.1「每轮现读 env」及「五门逐字实现」、交接「已激活/已在产运行」不成立。脚本仅读 `os.getenv`，自然 cron 未注入开关，`.env.us=1` 不会自动加载；空环境亲跑输出 disabled 且 rc=0。首个自然 tick 尚未发生，现有 n=0 是手动首读，不能冒充自然结算验收。
- **时序反例**：临时夹具实际 09:45 已退，仍使用后续 bars 得 FAILED_RECLAIM（known_at=09:51），B 退出 09:52；planned SL 在 bar1 已触碰也未优先终止。`judge`/`arm_B` 必须共同遵守实际退出、原始终灾 SL 与失效事件的时间顺序；缓存推算 `bar2_end+1min` 不是实际数据到达凭据，未有到达证据前只能称事后重建。
- **边界反例**：共享 `_entry_window_end` 将 09:40:01 向下归入 09:40，未排除成交所属 09:41–09:45 窗；修正该共享函数前须核全部调用者与 record-only 边界，不顺带改变真实退出。
- **判据偏移**：第五门当前以 MAIN=WAIT+FAILED_RECLAIM 凑 n≥30，与 §8.2 死组 n<30 不过门、§9.4 死事件攒样的口径不一致；registry 同用 n_pairs。另缺 §3.4 同样本纯时间对照的机制增量，不得只凭五门绿灯宣称完整设计通过；对照规格须事前冻结，不读数后补阈值。
- **验证**：kimi 独立重跑现有 12 测试全部通过，但这些反例未覆盖；主会话再用临时 SQLite/bar 夹具独立复现自然开关、退出后判定及秒边界；另以30个WAIT/10个ET工作日、0个FAILED_RECLAIM验证第五门仍pass=True（整体verdict=INCONCLUSIVE，不冒称全门通过）。零生产数据写/零网络/零订单。原算法覆盖 130/52/28/50 可复算，仅证明旧算法首读一致，不代表修正后有效覆盖。
- **处置**：本轮仅落档勘误，未改源码/cron/env、未重跑生产结算；前瞻 n=0 尚无窗内经济样本。B1 交付须修正批后重新验收，现有算法 paired Δ 不得用于策略裁决；§8 历史数保留为原算法诊断，修正重算前不继承其经济证据。用户原 record-only 授权、白名单暂缓与生产上线另裁边界不变。

### 9.6 修正实施与手动首读验收（2026-12-08，用户「如果明确无误 请执行优化落地」）
- **凭据**：修正B1脚本、共享pullback纯函数、registry及两份测试；原cron/env不改，未提交/重启。共享秒/微秒ceil只触record-only调用者，不改变真实出场。env_flag每轮回读；实际退出/原SL先到终止，分钟END−1m为open，部分分钟排除，同barSL优先；known_at显式事后重建而非实际arrival。死组门/registry改计FAILED distinct trade_id与重建known_at ET日，WAIT不凑样。
- **设计门**：actual_arrival_evidence=false、pure_time_control_preregistered=false、DESIGN_INCOMPLETE阻断PASS；FORWARD_START=12-09、SLIP=3bps、parity=$0.02、死组30/10ET日均不变，不事后补纯时间阈值救参；上线仍需独立前瞻120/20ET日＋用户另裁。
- **终审返修**：原open COUNT混入非PULLBACK关联；新增NULL/空exit混合样本两反例修前5≠2，修后统一open/closed输入门与PULLBACK关联，先open再缺净额分类。closed经济口径不变，open缺净额不混入闭仓缺费桶。
- **验证**：B1两文件先经Kimi独立66P；终审返修后主会话四文件（B1两文件＋control_loop_ledger＋shadow_runtime）**81P**，日志 `/tmp/b1_final_isolated_20261208.log`，前置硬audit：tmpSQLite78、生产连接0、网络0、越界写0；反例修前日志 `/tmp/b1_open_count_before_20261208.log`。可复跑 `PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. ./venv/bin/python -m pytest --noconftest -p no:cacheprovider -o log_file=/tmp/b1-pytest-20261208.log -q tests/test_thesis_invalidation_forward.py tests/test_thesis_management_shadow.py tests/test_control_loop_ledger.py tests/test_shadow_runtime.py`，上述零越界计数来自额外前置audit而非裸命令。
- **正式手动首读**：空process env回读.env.us=1，默认结算＋`--coverage-audit --days 45`已刷新既有三产物，日志 `/tmp/b1_final_readout_20261208.log`。前瞻n/pairs/dead/deaddays=0、KEEP_SAMPLING、design=false；最新45日窗**131闭仓/MAIN43（32.82%）/no_bar17（14票）/chase59/terminal12/other0/PULLBACK未平仓1/净额未知0**。交易库2次mode=ro/query_only、RW0/网络0、写仅限定影子产物与tmp，不能称整个操作零文件写。活体数据变化，不把旧130固定样本与最新131混称同次重算。
- **独立终验**：open返修后Kimi按四文件命令再跑**81P/0失败**，前置audit为tmpSQLite78/非tmp0/网络0/越界写0；日志 `/tmp/b1_final_independent_81_20261208.log`。未访问生产库，最新覆盖数字只属主会话只读首读；open口径阻断已解除，不等于授权提交/上线。
- **未验证**：自然cron tick尚未验、实际arrival与纯时间机制对照仍缺、经济改善未证；§8旧算法经济读数不继承。白名单45不扩，选样偏差披露；不接交易、不动SIM新仓/四锁/5%/REAL归属。本项仅恢复测量可信度，不能包装为已证盈利优化。

### 9.7 独立逻辑复查补注（2026-12-08 21:12 CST）：terminal-before-observation 经济配对与覆盖审计口径差异（非阻断）

- **范围与结论**：对 commit `e0965a781` 的 B1 修正做证伪式复查（工程全批独立复跑见审计 followup §8.5）。可复现一处**经济配对分母与覆盖审计分母不一致**的方法学口径差异；当前不足以判定 record-only 交付存在阻断性错误，**不改代码/测试/预注册常量**。
- **攻击点（代码锚点为当前 HEAD）**：`scripts/settle_thesis_invalidation_forward.py` judge 在 :200-226 将观察前实际退出/原 SL 先到标为 `TERMINAL_BEFORE_OBSERVATION`；settle :362/:385 把 `MAIN + TERMINAL_BEFORE_OBSERVATION` 一并纳入 g1–g4 经济配对，而 g5 :394-397 只计 `FAILED_RECLAIM` distinct trade_id＋重建 known_at ET 日；`coverage_audit.judgeable_main:520` **排除** terminal。故 `summary.n_pairs` 与 `judgeable_main` 可不等。terminal baseline 的「原 SL vs 晚实际退出」Δ 不是论点失效机制增量，纳入 g1–g4 可稀释/混淆机制归因。注意 §3.2 本就允许未失效臂持到原 SL/实际退出，因此这不是简单的实现违约，而是**机制 cohort、基线 cohort 与覆盖分母须显式区分**的预注册口径问题。
- **测试已钉死该行为**：`tests/test_thesis_invalidation_forward.py::test_planned_sl_before_observation_keeps_baseline_not_dead:279-290`、`test_exit_before_observation_never_generates_dead_event:267-276`。不得把测试绿解释为口径无差异。
- **独立 tmp 最小反例**：脚本 `/tmp/ftseek_logic_review_b1_terminal_probe_20261208.py`，日志 `/tmp/ftseek_logic_review_b1_terminal_probe_20261208.log`（首次 harness 缺 `sys.path` 假红保留于 `..._harness_false_red_20261208.log`）。1 条 terminal 记录 → `n_pairs=1, n_dead=0, n_terminal_baseline=1, cohort_tags={TERMINAL_BEFORE_OBSERVATION:1}, decision=ABSTAIN, reason=terminal_before_observation, terminal_event=PLANNED_SL, path=WAIT_SL_TOUCHED, known_at=null, exit_time_B=2026-12-09 09:41:00, exit_px_B=99.17024, net_A=-304.7999, net_B=-87.7804, delta_net=+217.0195, verdict=KEEP_SAMPLING, design_completeness.pass=false`；同一 trade 的 coverage → `n_pullback_closed=1, judgeable_main=0, terminal_before_observation=1`。audit：`tmp_sqlite=2, network=0, out_of_tmp_write=0`，`PROBE_RC=0`，tmp `/tmp/ftseek-b1-terminal-review-rqxkq78j`。
- **裁决：非阻断方法学注**。理由：`design_completeness` hard-false 禁止 PASS；record-only 不触真实出场；`FORWARD_START=2026-12-09` 窗前尚无前瞻样本；当前无数值危害。只落档口径差异，**不静默改代码/测试/预注册**。未来若修复，须先预注册修订（例如拆分机制 cohort 与 terminal baseline，或重命名经济分母并同步覆盖口径）＋刻意更新测试/DEB＋用户另裁；不得读数后补阈值救参。
- **其他非阻断边界**：`known_at=RECONSTRUCTED_BAR_END_PLUS_1M` 是事后重建非实际 arrival；同 bar SL 优先为保守排序；部分分钟排除会损失边界样本；`_planned_sl_event` 每次调用重置 `sl_partial_intervals_excluded`，遥测只反映最后一次调用；:259-260 重复 `sl=float(rec["psl"])` 无害；`_atomic` 固定 `.tmp` 名在现有 cron flock＋timeout 下自然触发碰撞未见，手动并发仍属理论风险。
- **凭据/验证/未验证**：凭据＝本节＋审计 followup §8.5＋handoff 复查条目；验证＝13 文件独立合并 **580 passed**（§8.5）＋上述 tmp 反例；未验证＝B1 自然 cron tick（`56 6`，FORWARD_START 12-09）、实际 arrival、纯时间机制对照、经济改善/盈利增量。不得把工程修复或口径落档称为盈利已改善。
