# DEB-20261202 · 入场执行宿主阻塞与 cutoff 后无效取数根因修复

## 状态

- [x] 已实施（SIM 调度可靠性；策略/门参数不变）
- [ ] 自然交易窗验收
- [ ] 关闭

## 1. 范围与授权

用户要求复查“每日不合理阻塞成交和异常瓶颈”，并允许从根因/完整源头（含切换方案）执行落地。

本批只改执行宿主和无谓取数顺序；不改信号、准入阈值、entry-confirm 120s/grace、尺寸、SL/TP、退出规则或 LIVE 四锁。

## 2. 证据与排除项

### 2.1 入场仍寄宿 housekeeping 主循环

`scheduler_core._llm_strategy_loop` 的 TRADING 分支串行执行：auto_execute → catch-up generate → morning push → premarket invalidation → topup → normalize buckets → 再入场 → 影子采集。既有“执行优先”只保证每轮第一次执行靠前；重活结束后，下一次执行仍受同一宿主影响。

12-01 日志中全部 `自动执行完成` 的线程名为 `LLMStrategyLoop`，间隔约 193s；这是宿主耦合的直接证据。既有盘前/盘中审计还记录过定桶单步 31.4min、生成 30.5min 的长尾。

### 2.2 cutoff 后仍做重取数

`_check_intraday_trigger` 原顺序为 full context/quote → 14:00 cutoff → return。12-01 复查实测 cutoff 后 37/118 轮仍取数。该分支原本就提前 return，不产生后续 entry-shadow；`after_cutoff` 遥测当前价也恒为 None。因此 cutoff 前置是零门语义变化的去重活。

### 2.3 明确不修的保护行为

- 11-20 的 26 个 `execution_state=PENDING` 多数为确认后仍被 VWAP/slope/保护门拦住的候选，并非 26 笔已提交订单卡死；不因此放宽门。
- PANW `quote_stale_or_future` 在 00:40 安全拒单，00:43 成功；属于短暂保护性重试，不是持续阻断。
- 下单后 10s 成交等待已有 15s 实验证伪；不重新调窗。独立宿主只隔离 housekeeping，不改变确认状态机。

## 3. 根因修复设计

### 3.1 独立入场执行循环

新增 `scheduler.playbook_entry_execution_loop_enabled: true`：

- `PlaybookEntryExecutionLoop` 每秒驱动既有 `_maybe_auto_execute(..., _dedicated=True)`；
- 常规 180s interval、entry-confirm 提前派发、open-floor 边界、异常不更新 last_run 全部复用原函数；
- 开启时 housekeeping 主循环两个旧调用点立即让位，禁止双宿主下单；
- 配置 false+重启恢复旧主循环宿主，启动日志显式记录 rollback；
- watchdog 注册 `playbook_entry_loop`，持续卡死可见。

### 3.2 entry-confirm sweep 同宿主迁移

确认 sweep 抽成 `_sweep_entry_confirmations()`：只确认/弃单/过期并推进 ready generation，绝不下单。

- 正常生产：独立入场线程每 10s 调用，不再受退出监控长尾牵连；
- 回滚：退出快环继续承担原 10s sweep；
- 120s delay、mid-mid、grace、TTL 和 20% holdout 均不变。

### 3.3 C4 cutoff 前置

在任何 full/light/quote 取数前判断 ET cutoff；`after_cutoff` 遥测字面、频率和终端归因工作流保持不变。

## 4. 验证

- 独立宿主/回滚/间隔/ready generation/sweep/启动冒烟 + 原 entry-confirm/C2：**347 passed**。
- `py_compile` 与 `check_undefined_names.py` 通过。
- 棘轮：既有 except 901>897、pipeline 3793>3700 两红不变；本批无新增。
- 部署与自然窗读数见 handoff。

## 5. 自然验收判据

1. 启动冒烟新增第 8 条通过，日志存在 `[PlaybookEntry] 独立执行循环已启动`。
2. TRADING 的 `自动执行完成` 线程名为 `PlaybookEntryExecutionLoop`，不再为 `LLMStrategyLoop`。
3. 普通执行间隔维持约 180s；确认 ready 后可在下一 1s tick 提前执行；无重复订单/孤儿仓。
4. housekeeping 长尾期间入场循环 watchdog 心跳仍更新。
5. ET≥14:00 后零 `trigger_context`/full/quote 调用，`after_cutoff` 仍逐轮留痕。
6. C2 full/light 对照继续采集，但本批不启用 light-only。

## 6. 回滚

`scheduler.playbook_entry_execution_loop_enabled=false` + `systemctl restart ftseek-us` + 冒烟。C4 可单独 revert `trigger_flow.py` 对应前置块；无数据库迁移。

## 7. 独立复核轮次 R1（2026-12-02 16:41 CST，第三模型只读复现）

**结论：方向合理、根因成立、仪器修复必要；部署健康（启动/目标回归/持仓 intact），但「启动健康 ≠ 自然窗有效」。本批不是已证明的最优/盈利方案；存在三处可复现的缺陷/口径缺口，须先修或显式披露，再谈自然窗验收。**

### 7.1 独立重跑（不引用作者数字）

- HEAD=`53ce4dbbe`=main=origin/main；服务 active/running，MainPID=715011（15:53:24 CST 起），NRestarts=0，`/run/ftseek-heartbeat` 新鲜。
- 目标回归 7 文件 **301 passed**（命令与日志见 handoff 本轮条目）。
- 冒烟无 `--wait` 复跑 **8/8 exit=0**（`/tmp/rfc188_independent_smoke_nowait_20261202.log`）；未重启时带 `--wait 90` 得 exit=2「启动段早于本次重启」属预期 stale 判定，非服务故障。
- 只读 DB：唯一未平仓 BABA `id=1952` 身份逐字不变；`exit_staging_shadow.jsonl` 末行 ts=04:58 CST（部署前）、无 `trade_id` ⇒ 新契约尚无自然行；settle 产物=`INSTRUMENT_RESET`，C2 报告=`KEEP_SHADOW` 0 对。

### 7.2 攻击点（均可复现）

1. **C2 非严格零行为影响（已复现）**：full=1.9s（<2.0 经验守卫，不 skip light）+ light=1.3s ⇒ pair 3.2s > 3s 单飞预算 ⇒ `trigger_context: timeout` ⇒ 本可成功的 full 被 record-only light 拖成 defer；超时后单飞槽仍被占至 worker 结束（busy 连带后续票）。守卫只看 full 耗时、不看剩余预算。复现：`/tmp/rfc188_review_repro_20261202.py` R1。建议：light 启动前按剩余预算硬截止（不足则 skip，或底层可中断）；修复前「零行为影响」声明不成立，必要时暂停 C2 采集。**不得切 light-only。**
2. **启动冒烟段界竞态（已复现）**：`BOOT_END_MARKER`=退出快循环启动日志；entry/exit 两线程日志顺序不确定（本次启动 entry 仅早 1ms）。若 exit 先落日志，`_extract_boot_segment` 截掉 entry 行 ⇒ 第 8 条假红。复现：同脚本 R2。建议：段界改更晚稳定标记或兼容两 marker 顺序（测试基建修复，不动交易）。
3. **非 TRADING 相位边界差异（代码实证，待自然窗披露）**：旧宿主两个调用点均在 TRADING 分支；新独立循环仅 WEEKEND 休眠（`sleep_if_market_closed`），OVERNIGHT/PRE_MARKET 由 open-floor 早退（日志每 180s「开盘禁入窗内不执行」，只读），但 **AFTER_HOURS 会过 open-floor** 进入 bridge/preflight/预算/broker 查询，逐票新触发被 C4 拦；已触发未执行指令在盘后的执行边界与旧宿主不同（C4 只拦新触发；`after_entry_cutoff` 仅 MOM 政策）。未见误下单证据；首个盘后自然窗=12-03 04:00–08:00 CST（16:00–20:00 ET），需核验或补显式 RTH 相位闸（行为变更须另批）。
4. **RFC-188 样本轴不一致（已复现）**：settle `sample_gate` 用全退出原因 `closed≥120`，注册表计数轴=`primary.paired_n`；合成 130 closed/10 主桶 ⇒ `READY_TO_ADJUDICATE`+`PASS` 而注册轴仅 10/120。详见 `DEB-20261202-staged-lock-measurement-integrity.md` §7。属预注册口径缺口，转正前须另裁对齐，禁静默改阈值。
5. **C2 等价面窄**：只比 band/VWAP/extreme-gap 三门；light 缺 full 其余消费字段；warm-cache p95 不代表冷启动上界。未来切换须补完整消费契约（现无 light-only 生产开关，正确）。

### 7.3 处置建议（不替代用户裁决）

- 保留：独立宿主 + C4 cutoff 前置 + RFC-188 record-only 仪器修复（方向正确，根因证据成立）。
- 先修/披露：C2 剩余预算硬截止（或暂停 C2）；冒烟段界；RFC-188 样本轴预注册对齐；盘后相位边界披露/核验。
- 自然窗验收（今晚 22:30 CST RTH 起）按 §5 判据执行；休市段不构成成交率/收益改善证据。
- 经济预期诚实口径：RFC-188 §10 已撤回乐观估计，现预期 ≈ −5~−20bps/笔，角色=证伪/测量，不是已证明盈利。
- 治理注记：同批多事项（宿主/C4/C2/RFC188/RFC155 收口）虽经用户批准，仍增加归因难度；11 月 OKR 已到期、12 月 OKR 未立，KR4≤5 超编为存量问题，均不构成本批阻断，但需排期。

## 8. 修复实施轮 R2（2026-12-02 17:07 CST，用户「按照建议做修复优化」批准）

§7.2 三处缺陷中两处代码修复已落地并重启验证；第三处（样本轴）见 measurement DEB §8 / RFC-188 §13。

### 8.1 Fix 1 — C2 剩余预算守卫（§7.2-1）

`app/data/market_data_router.py::get_full_and_entry_trigger_context`：light 启动前改按
**剩余预算**准入——`remaining = DEFAULT_ENTRY_DATA_TIMEOUT_S(3.0) − full_seconds − 0.2(安全垫)`，
`remaining < 1.5(light 保守预留)` ⇒ skip（`light_error="skipped_full_budget_guard"`）。
旧经验守卫 `full_seconds >= 2.0` 在 full=1.9s 时放行 light=1.3s ⇒ pair 3.2s 超时拖死本可成功的 full；
新守卫在 full≳1.3s 即跳过 light。**诚实边界**：light 底层 SDK 调用不可中断，这是保守准入
而非可中断硬截止——预留充足时 light 仍可能拖尾（概率被 1.5s 预留压低，非绝对零）。
full 生产结果不受 light 故障影响的契约不变；未切 light-only、无生产开关。

- 验证：真实 `MarketDataRouter` 复现（mock SDK sleep，走 `fetch_entry_data` 有界 worker）——
  Case A full=1.9+light=1.3 ⇒ **SUCCESS 1.901s**、light skip（旧版同场景 timeout 3.003s）；
  Case B full=0.5+light=1.3 ⇒ SUCCESS 1.806s、light 正常采集（守卫不过度跳过）。
  `/tmp/rfc188_c2_real_router_repro_20261202.{py,log}`。注意：旧 R1 复现脚本用手写 FakeRouter
  绕过真实守卫，其输出不变属预期，不作修复判据。
- 测试：`tests/test_trigger_context_equivalence.py` +2（full=1.9 skip / full=0.5 放行），
  既有 full=2.1 skip 测试保持绿。

### 8.2 Fix 2 — 冒烟段界竞态（§7.2-2）

`scripts/startup_smoke_check.py::_extract_boot_segment`：段界由单一 `BOOT_END_MARKER`
（退出快循环）改为**取所有启动结束标记中更晚者**（exit / entry 独立循环 / entry rollback 三标记），
entry/exit 两线程日志顺序不再影响第 8 条断言；无标记时整段回退原文不变；两标记之间的
Traceback 仍被扫描（段界放宽不削弱崩栈守卫）。

- 验证：R2 合成逆序文本 `entry_marker_in_segment=True entry_assertion_passes=True`
  （`/tmp/rfc188_review_repro_after_fix_20261202.log`）；重启后真实冒烟 **8/8 exit=0**
  （启动段 17:07:19，`/tmp/rfc188_fix_round_smoke_20261202.log`）。
- 测试：`tests/test_startup_smoke_check.py` +3（逆序 entry / 逆序 rollback / 标记间 Traceback 仍红）。

### 8.3 重启与运行时凭据

- 重启前核：`exit_ledger.db` exit_intents 0 / exit_legs 0；BABA id=1952 逐字 intact；
  `git status --porcelain -- app/ scripts/` 仅本轮 5 文件（无他人 WIP 混入）。
- `systemctl restart ftseek-us`（17:06:58 CST）⇒ MainPID 715011→**727866**，NRestarts=0，
  active/running；心跳 17:07:42 新鲜；冒烟 8/8；启动段零 Traceback/CRITICAL。
- 重启后核：BABA id=1952 逐字不变（LONG 42 @90.18 PLAYBOOK_SIM entry_time 逐字）；
  trade_records max entry_time=2026-12-01T11:43 ET，12-02 04:00 ET 后新单 **0**；exit_ledger 仍 0/0。
- 回归：目标 7 文件 **311 passed**（基线 301+新增 10）；注册表相关 15 文件 **122 passed**；
  广域 shadow 引用面 443 passed / 3 failed（3 红均 HEAD 既有，甄别见 measurement DEB §8）。

### 8.4 未验证 / 仍 pending

- **自然窗全部 pending**：今晚 22:30 CST RTH 起按 §5 判据验收宿主解耦/C4/C2；休市段不构成成交率/收益证据。
- **§7.2-3 盘后相位边界**：本轮未改（补 RTH 相位闸=行为变更须另批）；首个盘后自然窗
  12-03 04:00–08:00 CST（16:00–20:00 ET）核验 AFTER_HOURS 过 open-floor 后的执行边界。
- C2 守卫的自然 full/light 样本、冒烟逆序竞态的自然触发（本次启动 entry 先于 exit，未自然复现逆序）待观察。
- 经济预期诚实口径不变：RFC-188 §10 ≈ −5~−20bps/笔，本批是测量/证伪基建，不构成盈利证据。

### 8.5 R3 完整性复核轮（2026-12-02 18:48 CST，用户「你觉得分析完整了吗」→ 只读收口＋纯文档落档）

把 R2 遗留的 4 个可低成本收口的缺口全部核完。零代码/配置改动、未重启、未下单；服务仍
MainPID=727866 / NRestarts=0 / active。

**A. C2 守卫的预算假设（核毕；披露潜在耦合，非当前缺陷）**：
`get_full_and_entry_trigger_context` 唯一生产调用点 `trigger_flow.py:310-312`（C2 分支）
不传 `timeout_s=` 覆盖，scheduler_core 亦无 ⇒ 守卫按 DEFAULT_ENTRY_DATA_TIMEOUT_S=3.0
算剩余预算的假设**当前成立**。潜在耦合：守卫硬编码默认预算而非接收有效预算——未来若出现
`timeout_s=2.0` 的调用方，会按 3.0 过度放行 light。0.2/1.5 两常数为工程判断，
待自然 full/light 样本校准（R2 已披露，不变）。

**B. 冒烟段界会否被运行期日志污染（核毕；假红风险排除）**：三个段界标记均进程内一次性——
entry 标记只在 `_playbook_entry_execution_loop` 顶部（scheduler_core.py:3110）、rollback 只在
启动配置分支（:2077）、exit 只在快循环顶部（:3149）；线程仅启动时拉起一次（:2069-2075）；
watchdog 只 register/ping，**无线程重生/heal 重打标记路径**；watchdog `_self_heal` =
`systemctl restart ftseek-us` 整服重启（watchdog.py:147-148，盘中抑制）⇒ 新进程新
`[StartupMode]` 段，`rfind` 天然隔离。Fix 2 取更晚标记的逻辑不存在「段界被后续标记拉长
→ 纳入运行期 Traceback → 假红」路径。

**C. 消费方测试面补扫（核毕；18 红全存量，与热修/R2 均无关）**：R2 只跑 26 文件 shadow
引用面；本轮把引用 `market_data_router / trigger_flow / fetch_entry_data / exit_staging_shadow /
DEFAULT_ENTRY_DATA_TIMEOUT_S` 的**全部 37 个测试文件**一次合跑：**1149 passed / 18 failed**
（82.7s，venv pytest）。甄别：
- 17 红（low_atr_screening_basis 10 / entry_archetype_routing 4 / capital_flow_shadow 2 /
  pullback_telemetry 1）隔离跑仍红（排除合跑顺序污染）；在 **99be3a4e2（热修前）/
  53ce4dbbe（热修）/ 325b6b366（R2）三层基线失败清单逐字节相同**
  （`/tmp/r3_fails_head.txt` vs `/tmp/r3_fails_prehotfix.txt`，diff 空，各 17 行）。
  失败性质 = 测试夹具漂移 vs 演进后的生产契约：`trigger_context: busy`（旧 MagicMock
  不适配有界取数单飞）、`account_lock_not_held`（sim_entry_budget 锁夹具未持有）——
  **存量测试基建债，非生产 bug**；归属各自批次（顺手改夹具可能动守卫语义，本轮禁改）。
- 1 红（test_phase1_signal_quality 量曲线单调性）R2 已甄别为数据基座既有红。
- 全仓 pytest（tests/ 585 文件）仍未跑；本轮 37 文件 = 改动 import 面的完整消费方集合，
  其余为无关模块。此结论不覆盖「全仓无红」。

**D. §7.2-3 盘后边界由「未知」收敛为「已定性定量」（核毕；SIM-only；处置待用户裁）**：
- **LIVE 臂无边界差异**：`live_arm_gate.py:266` 硬闸 `market_phase != TRADING ⇒
  LIVE_MARKET_PHASE_REJECTED` ⇒ 真钱单盘后不可能下，与宿主无关。
- **SIM 臂差异真实存在且有历史载荷**：新循环在 AFTER_HOURS（16:00-20:00 ET）过 open-floor
  后，RTH 遗留 `triggered=1 ∧ executed=0` 非 MOM 指令每 180s 复评；执行链无时段上界闸
  （`after_entry_cutoff`/`in_entry_window` 仅 MOM 政策），C4 cutoff（config 未覆盖 ⇒ 默认
  enabled/1400）只拦新触发。盘后美股仍交易 ⇒ 报价新鲜 ⇒ RFC-185 30s 陈旧门放行；
  OVERNIGHT 20:00-24:00 报价冻结 ⇒ 陈旧门拦（age 不可得则 fail-open）；00:00-09:45 被
  open-floor 下界拦。旧宿主 16:00 即停止复评（TRADING 分支 :2440→:2446）。
  **历史载荷**（ftseek_us.db 只读）：11-25 遗留 6（vwap_gate_blocked，可复评）、11-30 遗留 3、
  12-01 遗留 2（chase_cap_enforced，可复评）——若盘后价格运动使 chase cap/VWAP 门解除，
  新宿主会在盘后价位成交，旧宿主则当日过期不成交。当前暴露 = 0（12-02 ET 盘前，今日指令 0 条）。
- **测量完整性含义**：盘后 SIM 成交的微观结构（流动性/点差）与 RTH 不同，可能污染
  RFC-188/TCA 滑点基线——恰是本批要测的量。处置选项（**行为变更须另批，本轮未改**）：
  (a) 独立循环补显式 RTH 相位闸 = 恢复旧宿主语义（影子先行＋DEB＋用户裁）；
  (b) 保持现状但给盘后成交打 telemetry 标签、基线统计剔除。
  首个自然核验窗 12-03 04:00-08:00 CST（16:00-20:00 ET）。

## 9. 自然窗首段验收（2026-12-02 09:21–09:50 ET；只读观察＋DB 对账）

**结论：开盘→禁入→正式触发→确认/弃单→下单→成交→入库首段链路正常；09:45–09:49 未复现昨日 timeout/busy/CPRT 长等待。此结论只覆盖首段，不覆盖全天、14:00 cutoff、盘后边界或收益。**

1. **盘前与禁入段**：DA 38 只分析→23 个可执行方向→22 条指令（CAT 在 `da_pipeline_stderr.log:465` 明确 Gate BLOCKED，非静默丢失）；08:39 ET 24 只订阅成功，09:00 推送 22 条。09:30 正常进入 TRADING（`logs/ftseek_us.log:5211`），独立线程约 180s 心跳，09:43 仍正确禁入（:5244）。09:35 失效影子 22 行/命中 OKTA `B_long_knife` 1 条（:5221；record-only，不直接改指令）。
2. **正式执行段**：09:45 起 `auto_execute` 全部在 `PlaybookEntryExecutionLoop`；首轮 34.6s、第二轮 12.4s。09:45–09:49 主日志 `trigger_context: timeout=0 / busy=0`、`D::US.CPRT 等待=0`，且无 ERROR/CRITICAL/Traceback；自然 GC 汇总最长 35ms，非盘前 40.852s 重演。
3. **候选覆盖**：`entry_timing_shadow.jsonl` 首段有 21 个 symbol；GTLB 另因 thesis 漂移 6.3%>5% 明确永久作废（`logs/ftseek_us.log:5365`），故 22/22 均有解释，无静默漏评估。C2 截止 09:49:42 共 50 对，evaluable=50、band/VWAP/extreme-gap 全一致=50；仅为早期自然样本，未达到 ≥10 ET 日/≥300 对，不得据此切换 light-only。
4. **四笔成交均账实一致**（`trade_records` ↔ `open_positions` ↔ instruction `decision_id`；无重复 decision_id）：
   - MRVL SHORT 38 @151.28，order=8434776，trade=1967，HOLDOUT 对照臂；
   - ARM SHORT 32 @176.031，order=8434781，trade=1968，HOLDOUT；10s 未确认后由 PositionSync 迟成交回灌（09:46:04，audit/TCA=True），持仓 qty/price 一致；
   - NTAP LONG 16 @172.76，order=8434797，trade=1969；确认 delay=128s，随后下一轮立即执行；P1 深跳空降仓 33→16，`execution_risk.risk_amount_at_fill=134.72`。顶层 instruction 的 33/285.45 是降仓前 reprice 值，报告不得误当实际成交尺寸/风险；
   - TSM LONG 15 @373.76，order=8434808，trade=1970；确认 delay=123s 后成交。
5. **保护行为有明确留痕**：SNDK/COHR/COIN/META/GOOG 经 grace 持续反转后 ABANDONED，未下单；BABA 今日 SHORT 因既有 LONG 42 股被重复开仓保护拦截；GTLB thesis 漂移作废；其余 chase-cap/VWAP/slope 拦截均为现役门。截止 09:50 NTES 仍 PENDING_CONFIRM，非终态。当前 5 个未平仓=BABA+MRVL+ARM+NTAP+TSM，playbook_exits 今日新增 intent/leg=0/0，无在途出场。
6. **附带报告层发现（未改）**：DA 桥接摘要对 MU 显示 Finnhub `c=731.58`（昨收），检查点盘前有效价其实为 712.80；摘要 regime 仍读 11-09 旧表，而运行时今日为 cautious。两者均未进入实际下单价/实时 regime 决策，属摘要新鲜度/口径问题。
7. **边界**：本段无策略收益结论；14:00 后零取数、全日重复/孤儿扫描、退出表现、12-03 盘后 SIM 相位边界仍待验。全过程零代码/config 变更、未重启、未人工下单；仅追加本文档与 handoff。
