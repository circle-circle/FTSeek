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
