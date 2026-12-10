# DEB-20261204 · 审计整改后续批次 1–4（逐批实现、逐批验收）

> **状态**：批次 1–4 已落地并生产激活（隔离验收过；2026-12-04 17:58 CST 用户授权 `systemctl restart ftseek-us`，冒烟 8/8；未 commit）。激活记录见 §5.1。
> **授权**：用户执行单「继续完成修复」⇒ 按执行单顺序 1→4 逐批实施。首批 A+B 见
> `DEB-20261204-ext-short-backfill-and-da-zero-bp-failclose.md`（含 17 项审计复查与后续批次计划 §4）。
> **边界（全程不变）**：只做本地代码＋隔离验证；不连生产券商/不写生产库/不下单/不补存量错账/
> 不自动平仓/不重启/不部署/不 commit/不 push；不改仓位阈值、交易频率、止损参数、SIM/LIVE 四锁、
> 现役实验窗口；不覆盖他人 WIP（obsidian_vault/*＋4 个未跟踪 probe）。
> **策略口径不变**：DA 继续 SIM 基线；EXT 未证明盈利；RFC-220 冻结样本/成本后 30bps/日聚类/
> 跨月与对照门槛不动；不因历史模拟收益或描述性 PASS 自动放大/续窗/转实盘。
> 起点 HEAD=`9b1ae9d599ffcffe646ac563cf3771f7094a4007`（审计基点 `677f90b80d3e`）。

## 1. 批次 1｜DA 暂缓后沿用旧股数（已落地）

### 1.1 根因

`app/playbook/pipeline_parts/auto_execute_flow.py` reprice 路径：

1. 第一轮 reprice 计算 entry/SL/TP/size 后 `db.update_instruction_tracking(inst["id"], _reprice_params)`
   把 `position_size` 写回 DB（:1342 附近）；若随后被入场确认门/单轮上限等**暂缓**（非终态），指令不下单。
2. 下一轮 `SELECT *` 回读到正 `position_size`；旧门 `if (_inst_ps <= 0 or _nt_exp_resizing) and _new_sl > 0:`
   中 `_nt_exp_resizing` 只覆盖 **NO_TRADE 实验轮＋SHORT**（RFC-218 §22 P1-C 的窄修复）。
3. ⇒ 普通轮（非实验）携带正股数的 BUY/SHORT 整块跳过 sizing SSOT：即使本轮风险变严
   （regime RISK_ON→RISK_OFF）、止损变宽（ATR 上升）、账户水位变化，仍沿用旧股数。
   审计夹具：60 股计划沿用，当轮规则应为 38 股，计划风险 $300 vs $190（高约 58%）。

### 1.2 修改（文件/关键行）

- `app/playbook/pipeline_parts/auto_execute_flow.py`（:1129–1160 附近，+17/−11）：
  - 门泛化为 `if (_inst_ps <= 0 or not _manual_size) and _new_sl > 0:` —— 携带的**自动**股数
    一律走**同一既有 SSOT 块**重算（`compute_position_size(risk_base, risk_pct, entry, sl, max_pos_pct,
    regime_mult=…, water_mult=…, conf_factor=…, fee_floor=…)`），从风险基数×当轮乘数出发，
    **不在旧股数上乘系数**（输入不变 ⇒ 幂等，RFC-218 12→12 契约保留）。
  - `_manual_size`：防御解析 `inst.metadata_json`（JSON 字符串或 dict）`size_source=="manual"`
    ⇒ 保留显式人工股数。**当前无任何生产写入路径设置该键**（grep 全仓核实）——这是满足
    「保留显式人工股数语义」的前瞻契约；metadata 损坏 ⇒ 按自动股数保守重算。
  - 携带日志从「NO_TRADE实验轮跨轮携带」泛化为通用「跨轮携带 → 同源重算」。
  - **不新增任何乘数/阈值**；主路径独有的 `market_state_overlay`（VIX 叠加）**不加入** reprice
    路径（加入=sizing 策略变更，越界）。执行单「市场状态」口径=本块既有 live regime/water SSOT。
  - MOM 显式股数路径结构隔离不受影响：`_mom_policy≠None ⇒ _dr=None ⇒ _ctx=None` 不进本块，
    走 `mom_reprice_params`（pilot_policy）独立路径；manual_order_service 不进 auto_execute。
- 契约测试更新（旧契约钉死「携带股数原样保留」，与执行单新契约冲突，**有意取代**）：
  - `tests/playbook/test_entry_data_bounded_fetch.py`：
    `test_carried_size_outside_experiment_round_unchanged` →
    `test_carried_auto_size_outside_experiment_recomputed`（断言重算输入=当轮报价 101/106.0、
    regime 当轮重评、结果 12 而非携带 40）；`run_auto` 夹具加 `overrides` 注入口（既有测试零影响）。
    RFC-218 两个实验契约测试（40→12＋cohort、12→12 不双重缩小）**原样保留且必须仍过**。
  - `tests/playbook/test_entry_revalidation.py::test_atr_units_and_field_priority_produce_identical_sl_tp`：
    `position_size 40→30`、`risk_amount 192/224→144/168`（entry=$200 ⇒ 6% 帽 $6000/200=30 股；
    本测试主旨=ATR 单位/字段优先级不改变 SL/TP/sizing，各变体仍一致）。
- 新增 `tests/playbook/test_da_deferred_size_recompute.py`（5 例，复用 hermetic env，
  sizing/vol_bucket 用**真实** instruction_generator 实现）：
  1. **60→38 必过验收**：第一轮 RISK_ON/ATR2.5 ⇒ SL97.5、int(500/2.5)=200→6%帽 60 股，
     entry-confirm「defer」⇒ executed=0、ps=60 写回；第二轮 RISK_OFF(×0.3)/ATR3.9 ⇒ SL96.1、
     int(150/3.9)=**38**，executed=1；计划风险 38×3.9=148.2 ≤ 当轮预算 150。
  2. 幂等：输入不变 ⇒ 仍 60（不是 60×系数）。
  3. 人工股数保留（metadata_json 字符串/dict 两态，size_source=manual ⇒ 25 股保留、sizing 不调用）。
  4. metadata 损坏 ⇒ 保守重算（25→60）。

### 1.3 修前反例 → 修后通过

- 修前（仅回退本批 hunk 的临时副本换入，跑完 sha256 还原）：
  `test_deferred_60_shares_recomputed_to_38_after_risk_tightens` **FAILED：`assert 60 == 38`**
  （携带 60 股原样沿用）；`test_corrupt_metadata_falls_back_to_recompute` FAILED（保留 25）；
  新契约测试 FAILED。
- 修后：新验收 5 例全过；RFC-218 两实验契约仍过。
- 备份：`/tmp/batch1_postfix_auto_execute.py`（修后）、`/tmp/batch1_prefix_auto_execute.py`（修前）。

### 1.4 验证命令与计数

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/playbook/test_da_deferred_size_recompute.py tests/playbook/test_entry_data_bounded_fetch.py \
  tests/playbook/test_no_trade_short_sim_experiment.py tests/playbook/test_entry_revalidation.py \
  tests/playbook/test_mom_etf_v1_flow.py tests/playbook/test_mom_instruction_isolation.py \
  tests/playbook/test_offline_full_chain.py tests/test_playbook_position_sizing.py \
  tests/test_risk_cap_sizing.py tests/test_fee_floor_sizing.py tests/test_auto_execute_open_floor.py \
  tests/test_entry_confirm_gate.py tests/playbook/test_zero_buying_power_fail_close.py -q
# 577 passed / 3 failed
```

3 红全部**存量基线红**（非本批引入）：
- `test_entry_data_bounded_fetch.py::test_c2_shadow_uses_one_pair_worker_and_full_remains_production_input`
  （KeyError 'trigger_context_equivalence'；干净 HEAD 版 auto_execute_flow 换入同失败，已验证）；
- `test_offline_full_chain.py` 两红（handoff 已登记 `trigger_context: query_failed` 离线夹具红）。

另观察到 1 例**负载敏感抖动**：`test_valid_broker_rows_preserve_signed_quantity_and_direction_aware_held_behavior[3_1-SELL_SHORT]`
在整面合跑时偶发失败（0.04s 超时夹具受负载影响），单文件跑 3 轮 20/20 全过、最终整面复跑亦过；
与本批改动无关（ broker 行数量/方向保持测试，不经过 sizing 门）。

### 1.5 生效、回滚与未验证

- **生效**：`app/` 由常驻服务 import ⇒ **本批未重启，生产尚未生效〔**12-04 17:58 已重启激活，见 §5.1**〕**（与首批 B 同批等待重启窗）。
- **回滚**：`git checkout -- app/playbook/pipeline_parts/auto_execute_flow.py` 会连同首批 B 的
  :1920 fail-close 一起回退 ⇒ 精确回滚用 `/tmp/batch1_prefix_auto_execute.py` 覆盖（保留 B），
  或反向应用本批 hunk；测试侧还原 2 处契约断言＋删新验收文件。无数据迁移、无 schema 变更。
- **未验证**：自然交易日暂缓→重评场景观察；全仓 pytest（验证债不变）；隔离验证≠生产验收。
  「显式人工股数」当前无生产写入路径，manual 契约为前瞻语义（若未来接入人工单，需按该键写入）。
- **尚需现场确认**：重启后首个自然暂缓→重评轮的日志应出现「跨轮携带 position_size=… → 同源重算」，
  且重算值与当轮 regime/water 一致（只读观察，不需授权改动）。

## 2. 批次 2｜DA 未发单崩溃锁户＋SUBMIT_FAILED 终态（已落地）

### 2.1 根因（两项独立缺陷，同批修）

**04 · 未发单崩溃锁死整户 SIM**：SIM 执行路径顺序为
`try_claim_execution`(state→UNKNOWN, executed=1) → `observe_execution_order`(order_id='') →
`begin_sim_submission`(**SDK 调用前** fsync durable marker) → `submit_order`。
在 claim 之后、marker fsync 之前崩溃 ⇒ 残留 **UNKNOWN + 空 order_id + 无 marker**。
恢复路径 `app/core/position_sync.py::_reconcile_playbook_execution_states` 只按 remark
`pb_{iid}_{env}_{attempt}` 查券商当日/历史单，**空查询或超时一律 break**，没有
「可证明尚未发出」的释放分支 ⇒ 一条残留被 `sim_entry_budget` 全账户预检判
`account_unresolved_entry`，**锁死整户无关标的**的 DA/EXT 新入场。
隔离复现（`/tmp/recheck_20261204/repro04_05_06_result.json`）：无关标的 US.TESTCO
预检 `account_unresolved_entry`；清理残留后放行。

**05 · SUBMIT_FAILED/TIMEOUT 未被当终态**：`app/risk/sim_entry_budget.py` 的
`_TERMINAL`/`_ZERO_TERMINAL` 缺 `SUBMIT_FAILED`/`TIMEOUT`（而 lifecycle
`TERMINAL_ORDER_STATUSES` 两者都有）。订单表是**全账户当日单、无 remark 过滤** ⇒
一条无关标的的失败/超时单被预检判 `account_nonterminal_broker_order`，拒绝后续新仓。
隔离复现：SUBMIT_FAILED/TIMEOUT ⇒ `account_nonterminal_broker_order`；FAILED/CANCELLED_ALL 对照放行。

### 2.2 修改（文件/关键行）

- `app/risk/sim_entry_budget.py`：
  - :23–28 `_TERMINAL`/`_ZERO_TERMINAL` 各 += `SUBMIT_FAILED`,`TIMEOUT`（修 05）。
  - :569 新增纯函数 `provably_not_sent(marker, instruction_id, env, attempt)`（修 04 的判据）：
    仅 SIM；marker 缺失 ⇒ begin 未 fsync ⇒ 可证明未发出 True；marker 引用本指令
    （instruction_id 相同，无论 attempt）或本 attempt remark ⇒ 可能已发出 False；
    引用其它指令 ⇒ True；LIVE/损坏/非 sim/缺 env/无身份 ⇒ 保守 False。**不触网/库**。
- `app/playbook/db.py`：
  - :1256 `observe_execution_order` terminal 集 += `SUBMIT_FAILED`；
    :1436 `unlock_execution_if_zero_fill_terminal` terminal 集 += `SUBMIT_FAILED`。
  - :1456 新增 CAS `unlock_execution_if_provably_not_sent(iid, attempt)`：独立核验
    `state='UNKNOWN' AND execution_attempt=? AND COALESCE(broker_order_id,'')=''`
    ⇒ 释放 PENDING/executed=0/留痕 `PROVABLY_NOT_SENT`；已 SUBMITTED/有单号/attempt 漂移/
    已释放 ⇒ 拒绝（幂等最后防线，即使调用方误判）。
- `app/core/position_sync.py`:1015–1041：在 `_halt_unresolved_live_entry`/查询循环**之前**
  插入释放分支：`env=='sim' and state=='UNKNOWN' and not order_id` ⇒ 非阻塞取
  `sim_entry_account_guard('sim')`；取到 ⇒ 读 marker ⇒ `provably_not_sent` 为真 ⇒ CAS 释放
  ⇒ `continue`（**完全不查券商**）。锁 busy / marker 读取异常 ⇒ 跳过释放，落回保守查询对账。
  **LIVE 绝不据此释放**（env 门 + 函数 env 门双保险）。
- 测试侧 `tests/playbook/test_m2_b1_execution_state.py`：新增 `_write_possibly_sent_marker`，
  给 5 个原「无 marker 合成 UNKNOWN」恢复测试补写 durable marker，使其成为生产可达的
  「可能已发出」态（保留其 remark 恢复/保留语义，不被新释放分支误释放）。

### 2.3 修前反例 → 修后通过

- 修前（`/tmp/batch2/prefix_*.py` 换入，sha256 对 `prefix_sha.txt` 核验）：
  新验收 `test_sim_crash_lock_release.py`＋`test_sim_crash_reconcile_wiring.py`
  **20 failed / 13 passed**（无释放分支 ⇒ UNKNOWN 残留不释放、SUBMIT_FAILED 拦整户、
  `provably_not_sent`/CAS 不存在 ⇒ AttributeError）。
- 修后：两新文件 **24＋9 全过**；SDK 边界断点注入（marker 前 SystemExit ⇒ 安全恢复再发；
  marker 后 SystemExit ⇒ 保留对账）通过。
- 备份：`/tmp/batch2/postfix_*.py`（修后，sha256 见 `postfix_sha.txt`）、`prefix_*.py`（修前）。

### 2.4 验证命令与计数

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/risk/test_sim_crash_lock_release.py tests/playbook/test_sim_crash_reconcile_wiring.py \
  tests/playbook/test_m2_b1_execution_state.py tests/playbook/test_exit_compensation.py \
  tests/risk/test_sim_entry_budget.py tests/risk/test_sim_entry_budget_wiring.py -q
# 222 passed
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/risk/test_account_circuit_breaker_sim_budget.py tests/test_position_sync_atr_proxy.py \
  tests/test_position_sync_backfill_clock.py tests/test_position_sync_backfill_regime.py \
  tests/test_position_sync_instruction_truth.py tests/test_position_sync_pending_status.py \
  tests/test_position_sync_queue_shadow.py tests/playbook/test_exit_recovery.py \
  tests/playbook/test_zero_buying_power_fail_close.py -q
# 141 passed
```

合计 **363 passed / 0 failed**（本批目标面，无新增基线红）。

### 2.5 生效、回滚与未验证

- **生效**：`app/` 由常驻服务 import ⇒ **本批未重启，生产尚未生效〔**12-04 17:58 已重启激活，见 §5.1**〕**（与首批 B/批次 1 同窗等待重启）。
- **回滚**：`/tmp/batch2/prefix_sim_entry_budget.py`/`prefix_db.py`/`prefix_position_sync.py`
  覆盖回（保留首批 B/批次 1 在各自文件，本批三文件与 B/1 无重叠 hunk）；测试侧还原
  `prefix_test_m2_b1.py`＋删两新验收文件。无 schema 迁移（复用既有列）。
- **未验证**：真实崩溃→重启→恢复的自然场景；全仓 pytest（验证债不变）；隔离验证≠生产验收。
- **尚需现场确认**：重启后若存在「无 marker 的 UNKNOWN 残留」，恢复日志应出现
  「可证明尚未发出 … 释放为 PENDING」，且无关标的预检不再 `account_unresolved_entry`；
  SUBMIT_FAILED 失败单不再拦整户（只读观察）。**不自动处理存量错账**——释放仅对
  「可证明未发出」态生效，有单号/可能已发出态仍走原对账，绝不凭空改旧账。

## 3. 批次 3｜退出报价龄、半截日 K、交易日历（已落地）

### 3.1 根因（四项独立缺陷，同批修；审计 #06/#07/#08/#09＋ET/UTC 相位）

**06 · 退出快环重复旧价当新价**：`app/playbook/pipeline.py::_pb_exit_price_cache_update`
（:3613 起）对任何带正价的回包一律覆盖缓存并把 `_PB_EXIT_PRICE_CACHE_TS` 刷成取价完成时刻。
同一市场时间戳（`source_asof`/`update_time`）的报价反复返回 ⇒ 缓存年龄被反复清零，
120s 超龄闸永不触发，止损/跟踪止盈/最大浮盈可能一直吃旧价。
隔离复现：`/tmp/recheck_20261204/repro07_10_16_calendar_quotes_fees.py`（reproduced）。

**07 · 半截日 K 跨日变昨收**：`app/data/futu_lv3_provider.py::_session_final_bar`（:62 起）
旧判据只比「bar 日期 < 评估日今天」⇒ D 日 15:00 盘中拉的半截 bar（close=当时价）
跨到 D+1 评估即被判「定稿」；`daily_cache_acceptable` 对 `last<today` 无定稿闸、
盘后 15min 宽限也不区分「当日 bar 未发布」与「当日半截 bar」。样例：现价 100、
正确昨收 106 应 −5.66%，却用半截缓存 100 算成 0% ⇒ 多头保护门未触发。

**08 · 日历刷新不能撤销已缓存开市日**：`app/utils/holiday_calendar.py::_refresh_cache`
（:300 附近）对已缓存 market 用 `cache.update(trading_set)` 只增不减 ⇒ 新回包把某日
改临时休市（不再列出该日）后旧缓存仍判开市。合成样例已复现；未证实实际临时休市日异常交易。

**09 · 平安夜冷缓存与半日市自相矛盾**：`US_HOLIDAYS` 把 2026-12-24 保守标整休，
而 `US_EARLY_CLOSE_DATES` 又列其 13:00 半日 ⇒ 冷缓存（离线规则）判 WEEKEND、
热缓存（Futu 回包）判交易日；冷缓存日退出快环跳过持仓检查而循环心跳仍更新。
**NYSE 官方历表核实**（nyse.com/markets/hours-calendars，2026-12-04 查证）：
2026-12-24（周四）13:00 提前收盘交易日；2026-12-25 整休；2027-12-24（周五，
圣诞落周六的观察日）整休。离线表按官方修正。

**09b · 同一市场时刻相位分歧（ET/UTC＋半日市）**：`app/shared/market_hours.py`
①`get_market_phase` 对 aware 输入直接用输入时区墙钟取 date/time ⇒ 同一瞬间传
UTC 18:01 与 ET 13:01 相位不同；②`_us_phase_from_time` 只有固定 16:00 收盘
（半日检查只接了 HK）⇒ 半日市 13:01 ET 订阅模块判 TRADING、主调度
`scheduler_triggers.get_market_phase` 判 AFTER_HOURS，可误拒非强制停止订阅。

### 3.2 修改（文件/关键行，+134/−29 含测试）

- `app/playbook/pipeline.py`（+28）：
  - `_pb_exit_price_cache_update`：写缓存前取 `prev`，新包不严格新于缓存 ⇒ `continue`
    （保留旧条目与旧取价时刻，年龄继续增长，超龄闸照常触发）。
  - 新增 `_pb_exit_quote_market_newer(incoming, cached, now_epoch)`：lazy-import 入场侧
    `candidate_eligibility._source_time` 同一解析器，在**同一 now_dt** 下比龄
    （`in_age < cached_age` 才算新）。任一侧时间缺失/不可解析/解析异常 ⇒ True
    （维持「有正价即接受」旧契约，不捏造时间戳、不误拒无时间戳正常回包）。
  - 只动兜底缓存写入；价格型退出主路径、强制退出与恢复路径未触碰。
- `app/data/futu_lv3_provider.py`（+29/−5）：
  - `_session_final_bar` 锚定 **bar 自身日期＋拉取时刻**：`fetched_et`（按 now_et 时区）
    晚于 bar 日期 ⇒ 定稿；同日且 ≥ 当日 16:15 ET ⇒ 定稿；拉取早于 bar 日期 ⇒ 保守不定稿；
    bar 日期在未来 ⇒ False。半截 bar 无论哪天评估都不定稿。
  - `daily_cache_acceptable`：10 天硬底后新增 `last<today and not _session_final_bar ⇒ False`
    （内存命中与磁盘装载/落盘共用同一判据）；盘后 15min 宽限只豁免 `last<today`
    （当日 bar 未发布），`last>=today` 但拉取早于收盘定稿 ⇒ False（半截 bar 必须重拉）。
- `app/utils/holiday_calendar.py`（+19/−5）：
  - `US_HOLIDAYS` 移除 `date(2026,12,24)`（保留 `US_EARLY_CLOSE_DATES` 13:00；
    2027-12-24 仍整休）；两处注释同步官方口径。
  - `_refresh_cache`：实际覆盖区间 `[_act_lo,_act_hi]` 内**先撤销旧交易日再并入新集合**
    （`kept | trading_set`）⇒ 日历修订可撤销旧开市日；区间外保留旧值（截断回包不误删，
    2026-08-26 勘误语义不变）；空回包仍按失败处理。
- `app/shared/market_hours.py`（+31/−4）：
  - `get_market_phase`：aware 输入 `now.astimezone(tz)` 后再取 date/time（naive localize 契约不变）。
  - `_phase_from_time` 把 `d` 传给 US 分支；`_us_phase_from_time(t, d)` 经
    `get_us_close_minutes_et(d)` 取当日收盘（异常 ⇒ warning 带栈 fail-open 16:00，
    与 HK 半日分支同约定）；`t>=close_t` ⇒ AFTER_HOURS（<20:00）/OVERNIGHT，
    与 scheduler_triggers（TRADING 570~close_mins）对齐。

### 3.3 测试契约更新（有意取代，非夹带）

- `tests/test_da_trading_day_guard.py`（52 例）：原「两层 12-24 分歧」契约测试
  **有意取代**为「两层一致＝13:00 提前收盘交易日」＋SSOT 断言（12-24 ∉ US_HOLIDAYS、
  ∈ EARLY_CLOSE、close=780；2027-12-24 ∈ US_HOLIDAYS、非半日）；
  `ssot - rule == set()` 全年份一致契约保留。
- `tests/test_futu_dailyk_quota.py`（44 例）：首轮回归 5 红**全部是夹具时间轴伪影**，
  非行为回归，逐一根因后修夹具：
  ① 2 个磁盘合并 mechanics 测试用 epoch≈100（1970）合成时间戳，新定稿闸必然拒 ⇒
    monkeypatch `_session_final_bar→True` 隔离定稿维度（与同文件既有
    producer_during_flush 测试同一隔离手法），合并语义断言逐字保留；
  ② `TestDailyCacheHolidayAware._acceptable` 原 fetched=1_000_000.0（1970）与 age_h
    完全脱钩 ⇒ 改为 `fetched = now_et − age_h`（naive now_et 补 ET 时区）；
  ③ 感恩节 age 41.7→40.5、周一 age 70→64.5：旧 age 对应 11-25 15:18 / 11-20 盘中拉取
    ＝半截 bar，**正是 #07 要拒的形态**；改为 16:30 收盘定稿后拉取。
    跳假日/信任窗/10 天硬底/盘后宽限断言语义逐字保留。

### 3.4 修前反例 → 修后通过

- 修前（`/tmp/batch3/prefix_*.py` 5 文件换入，sha256 对 `prefix_sha.txt` 核验）：
  4 个新验收文件 **36 failed / 35 passed**（重复时间戳续期、半截 bar 跨日定稿、
  日历只增不减、12-24 冷热分歧、UTC/ET 相位分歧、半日市 13:01 TRADING 全部复现）。
- 修后：4 新文件＋guard **123 passed / 0 failed**；还原后 sha256 对
  `postfix_sha.txt` 核验一致（含 quota 夹具，后补入清单）。
- 新验收文件（71 例）：
  - `tests/playbook/test_exit_price_market_ts_gate.py`（11）：重复/倒退/同 ts 异价不续期、
    新 ts 续期、epoch/ISO-Z 解析、缺 ts 兜底、非正价拒收；autouse 清 4 个 `_PB_EXIT_*` dict。
  - `tests/test_futu_dailyk_finality.py`（15）：半截 bar 次日拒/定稿收/当日盘中 partial 收/
    盘后宽限半截拒/未发布收/跳假日/10 天硬底/磁盘装载合并同闸。
  - `tests/test_calendar_revoke_and_dec24.py`（9）：撤销/重列/截断回包/空回包失败/
    冷热一致/调度对齐（FakeDT）。
  - `tests/test_market_hours_halfday_tz.py`（36）：半日市 12:59 TRADING、13:00+ AFTER_HOURS、
    20:00 OVERNIGHT；常规日不变；ET/UTC/CST 同刻同相位；naive 契约；UTC 日界按 ET 日期；
    兼容层 `is_us_trading_hours` False@13:01 而 `is_us_active` True（盘后保住订阅）；
    fail-open；与 scheduler `.value` 对齐。

### 3.5 验证命令与计数

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_futu_dailyk_quota.py -q
# 44 passed（夹具修复后单跑，首轮 5F 归零）
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/playbook/test_exit_price_bounded_fetch.py tests/test_futu_dailyk_quota.py \
  tests/test_holiday_calendar_horizon.py tests/test_ext_afterhours_halfday.py \
  tests/test_market_hours_tz.py tests/test_subscription_session_clock.py \
  tests/test_r8_timezone_contracts.py tests/test_rfc171_s9_market_hours_holiday.py \
  tests/test_trading_day_check_contract.py tests/test_ue_quote_freshness_shadow.py \
  tests/test_shadow_registry_dir_count.py tests/test_signal_snapshot_timezone.py \
  tests/test_naive_datetime_now_ratchet.py tests/test_postmarket_drawdown_caliber.py \
  tests/test_post_market_audit_exit_day.py tests/test_push_overnight_annotation.py \
  tests/test_market_regime.py tests/test_batch_f_contracts.py \
  tests/playbook/test_exit_price_market_ts_gate.py tests/test_futu_dailyk_finality.py \
  tests/test_calendar_revoke_and_dec24.py tests/test_market_hours_halfday_tz.py \
  tests/test_da_trading_day_guard.py -q
# 511 passed / 0 failed（18 回归文件＋4 新验收＋guard，23 文件）
```

中间态记录：18 文件回归面首轮 **383P/5F**（5 红全在 quota 夹具，§3.3 根因）；
修夹具后全表面 **511P/0F**，无新增基线红。py_compile 4 生产文件过。

### 3.6 生效、回滚与未验证

- **生效**：4 文件均在 `app/`（常驻 import）⇒ **本批未重启，生产尚未生效〔**12-04 17:58 已重启激活，见 §5.1**〕**
  （与首批 B/批次 1–2 同窗等待重启）。日历/相位修正对 12-24 的实际效果须在
  重启后的 12-24 当日观察。
- **回滚**：`/tmp/batch3/prefix_pipeline.py`/`prefix_futu_lv3_provider.py`/
  `prefix_holiday_calendar.py`/`prefix_market_hours.py` 覆盖回（四文件与 A/B/1/2
  无重叠 hunk，可独立回滚）；测试侧还原 `prefix_test_da_trading_day_guard.py`＋
  `prefix_test_futu_dailyk_quota.py`＋删 4 新验收文件。无 schema 迁移、无数据改写。
- **未验证**：真实临时休市日修订回包、12-24 自然日冷热启动、半日市自然 13:00 切换；
  全仓 pytest（验证债不变）；隔离验证≠生产验收，目标回归≠全仓通过。
- **尚需现场确认**：重启后 ①退出快环对重复 ts 回包日志应出现缓存年龄持续增长直至
  超龄跳过（只读观察）；②12-24 冷启动退出快环不再跳过持仓检查、13:00 后订阅模块
  与主调度同判 AFTER_HOURS；③日历修订回包后旧开市日被撤销（如有实际修订）。
  **不自动处理存量数据**——半截 bar 旧缓存只会在闸下被判不可用而重拉，不改写历史落盘。

## 4. 批次 4｜修判分不调策略（RFC-220 / RFC-209 / BE-half 方法学 / 多腿估费）（已落地）

### 4.1 根因（五项独立缺陷，同批修；审计 #12/#13/#15/#16/#17）

1. **#12 EXT 结算证据不足仍报通过**（`scripts/settle_ext_revival_forward.py`）：
   ① 死线（2027-02-28）后的成交被纳入判据 cohort；② `pnl_net` 与 `fees_est` 双缺行
   被当零费用算净额（毛额冒充净额）；③ 研究臂只有 2 个独立交易日、strict 臂无有效
   财报日期且亏损，仍输出 `DESCRIPTIVE_PASS_FOR_USER_ADJUDICATION`。隔离夹具
   （repro12）三案均 `bug_reproduced=True`。该结果不自动转正，但易被误读为可裁决通过。
2. **#13 EXT 滑点口径**：记录的是**提交限价→模拟成交价**，不是决策时中间价→成交价；
   瞬时盘口与借券费率无完整逐笔证据。历史 +32.72bps 不能据此认定可兑现净收益。
   **本批只加显式披露**（数据缺口无法靠代码修复，不虚构证据）。
3. **#15 保本减半 D 节事后筛选＋时间穿越**（`scripts/breakeven_shadow_settle.py`）：
   ① 只收最终 `exit_reason==SL_BREAKEVEN` 的仓，排除同样武装过、后来锁盈退出的仓
   （其 delta 可能为负）⇒ 系统性高估减半增益；② 武装扫描对全天 bars 无 `exit_dt`
   上界 ⇒ 10:05 已平仓用 10:10 报价算 +$37.5（repro15 `bug_reproduced=True`）。
4. **#16 多腿出场按一笔估费**（`app/playbook/pipeline_parts/close_flow.py`）：
   限价部分成交＋余量市价补齐 = 两张独立出场订单，各收一次最低佣金 $1.99；
   旧口径按总股数一次 `estimate_round_trip` 只收一次 ⇒ 毛利 $5 样例单口径净 +$0.93、
   逐单口径净 −$1.07（符号翻转；repro16）。加权成交价本身正确，错在费用腿数。
5. **#17 DA 降频结算选错当天最早成交**（`scripts/settle_da_frequency_cap_pivot.py`＋
   `scripts/pnl_expectancy_pivot_analysis.py`）：`_load` 在 SQL 层丢未平仓行 ⇒
   早单 A 未平、B/C 已平时 `trades[:cap]` 取 B/C 冒充 A/B；`days=len(by_day)` 把
   未结齐日期算作完整交易日 ⇒ 30 日门可被未结样本满足并报 `GRADUATION_CANDIDATE`
   （repro17 `bug_reproduced=True`）。

### 4.2 修改（文件/关键行）

**4a｜EXT 结算器** `scripts/settle_ext_revival_forward.py`：
- `_has_net(r)`（:88）：`pnl_net is not None or fees_est is not None` 才可算净额。
- main（:219–226）：`in_window = WINDOW_START<=trade_date<=WINDOW_DEADLINE`；
  死线后成交单列 `post_deadline_excluded{n,days}`；窗内缺费行单列
  `net_unknown_excluded{n,symbols}`；**两者均不入判据 cohort**。
- `evidence_sufficiency`（:250–260）：研究臂独立交易日 `k>=8`（沿用 RFC-188
  UNDERPOWERED 约定）∧ strict 臂有效财报日期 `>=1`；`evidence_ok` 两者全满足。
- verdict（:276–286）：样本门不过→`KEEP_SAMPLING`；C13 描述旗标全过但证据不足→
  **`DESCRIPTIVE_ONLY_INSUFFICIENT_EVIDENCE`**（新态，只扣 PASS 不放宽阈值）；
  证据足→`DESCRIPTIVE_PASS_FOR_USER_ADJUDICATION`；否则 `DESCRIPTIVE_FAIL`。
- disclosures 新增：滑点口径=提交限价→成交（#13，非决策中间价→成交）＋证据闸说明。
- **冻结不动**：WINDOW_START=2026-12-08、WINDOW_DEADLINE=2027-02-28、样本门
  research>=60 ∧ strict>=30 ∧ 合并>=120、C13 净>=30bps ∧ 日聚类|t|>=2 ∧ >=2 自然月同号、
  C10 PENDING_M1。`app/execution/cost_model.py` 点差已只扣一次（half×2），
  重复扣费病灶上游已修 ⇒ **不在本批范围，未触**。

**4b｜DA 降频结算** `scripts/pnl_expectancy_pivot_analysis.py`＋
`scripts/settle_da_frequency_cap_pivot.py`：
- `_load(conn,start,source,include_open=False)`（:44–56）：`include_open=True` 保留
  未平仓行；**默认 False 逐字保留旧 SQL**（其他消费方不受影响）。
- settler：`_is_settled(row)`（:67）；settle（:83–88）按日分组后**按 entry_time 排序**，
  有未平行的日期单列 `pending_days[day]={n_trades,n_open,open_symbols,open_entry_times}`，
  **不计入 days**；`days=len(by_day)` 只数已结齐日；cap 排名在完整日的全量有序行上取前 N。
- 输出（:151–156）：`n_pending_days`＋`pending_days`（排序）＋口径注记；main 用
  `include_open=True`（:164）。
- **冻结不动**：COHORT_START=2026-11-16、CAPS=(2,3)、MIN_DAYS=30、12-28 死线不挪。

**4c｜BE-half D 节方法学** `scripts/breakeven_shadow_settle.py`（:377–510）：
- 删除 `exit_reason==SL_BREAKEVEN` 事后挑仓 ⇒ 候选 = era（>=2026-08-18）内**全部**
  有效仓（entry/exit 时点齐 ∧ entry/qty/exit>0），无论最终退出原因。
- 武装扫描加持仓区间界：`bar_dt < entry_naive or bar_dt > exit_naive ⇒ skip`
  （不时间穿越；平仓后报价不得给已平仓算增益）。
- `n_candidates` 改为 era 内全部有效仓数；新增 `n_armed=len(d_pairs)`（武装覆盖率）；
  caveats 显式声明 2026-12-04 前读数带偏、不可比。
- **D 翻正判据冻结不动**（prospective n>=30 ∧ cons mean>0 ∧ day_t>2 ∧ excl_top3>0）；
  D 仍**设计-only**，不产生真实出场、不自动翻。

**4d｜多腿逐订单估费**（app 侧 3 文件）：
- `app/execution/fee_model.py:130` 新增 `estimate_multi_leg_exit(qty,entry,exit,
  direction,exit_fill_legs,…)`：入场单一次＋出场**逐腿各一次** `estimate_fee`；
  零成交撤单（qty<=0）不计一腿；任一有成交腿缺价 / Σ腿量≠总量（容差 1e-6）/
  legs 缺失 ⇒ **返回 None**（调用方回退单订单口径，不虚构）；返回同构
  entry/exit/total＋`legs` 逐腿明细（含 order_id/kind 审计追溯）＋`n_legs`。
- `app/playbook/pipeline_parts/close_flow.py:28` 新增 `exit_fill_legs=None` kwarg；
  费用块（:326–352）：有合法逐腿证据→`fee_breakdown.source="est_per_order"`；
  无/不足→原 `estimate_round_trip`＋`source="est"`。**原 try/except debug-only 保留**
  （估费失败绝不阻断平仓）；`fees_source` 列语义不变（'est'，消费方口径不受影响）。
- `app/playbook/pipeline.py`：wrapper（:2517/:2525）接转 kwarg；
  `_book_playbook_exit_result`（:3406–3431）读 `dual._exit_lifecycle().ledger.legs(intent_id)`
  各腿确认 `dealt_qty/dealt_amount`（每腿价=额/量），零成交腿过滤；读不到（旧桩/异常）
  →None→回退，**绝不阻断落账**。其他平仓调用方（live_stop_guard、position_sync
  external close）无逐腿证据 ⇒ 走原单订单口径，未触。
- 测试桩随动：`tests/test_patient_exit.py:236` `_fake_close` 接住新 kwarg
  （生产签名变更桩随动，先例 2026-10-04 acb 桩）。

### 4.3 修前反例 → 修后通过

| 反例（/tmp/recheck_20261204/） | 修前 | 修后 |
|---|---|---|
| repro12 EXT 结算（2 独立日＋strict 无 erd 亏损仍 PASS；死线后成交纳入；缺费填零） | 三案 bug_reproduced=True | 新测试 7P：死线后/缺费剔除单列、证据不足扣 PASS 为 DESCRIPTIVE_ONLY_INSUFFICIENT_EVIDENCE、证据足仍许描述性 PASS |
| repro17 DA 降频（A 未平被丢、B/C 冒充前 2；30 个未结齐日满足样本门报毕业候选） | bug_reproduced=True | 新测试 6P：未结齐日单列 pending_days 不计 30 日门；完整日按真实入场序取 A/B |
| repro15 BE-half D（10:05 已平用 10:10 报价 +$37.5；武装过的锁盈仓被排除） | bug_reproduced=True | 新测试 8P：trade1 无持仓内武装点→剔除；trade2 纳入 delta=−$5.0；合法 BE 案例 +$37.5 不受影响 |
| repro16 多腿估费（毛 $5：单口径净 +$0.93 vs 逐单净 −$1.07） | 符号翻转复现 | 新测试 16P：逐单 6.0724/净 −1.07；零成交撤单不计腿；量不齐回退；SHORT 对称；落账/收口集成 |

**批次级修前/修后对跑**（7 个生产文件整体换 prefix→跑 4 个新测试文件→还原 sha256 核验）：
修前 **16 failed / 5 passed / 1 collection-error**（5P 为不变量钉：era 前排除、持仓内
合法武装、冻结判据字符串等本就正确的行为；collection-error=fee_model 无新helper）；
修后 **37 passed**。prefix_pipeline.py = 批次3 已落地态（含 `_pb_exit_quote_market_newer`，
不含 exit_fill_legs），diff 核验仅差 4d 改动。

### 4.4 验证命令与计数

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_settle_ext_revival_forward_evidence.py tests/test_settle_da_frequency_pending_days.py \
  tests/test_breakeven_shadow_d_methodology.py tests/test_multileg_exit_fees.py -q
# 37 passed（7+6+8+16）

# 批次4 全回归面（30 文件：4 新＋26 既有消费方/回归）
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_settle_ext_revival_forward_evidence.py tests/test_settle_da_frequency_pending_days.py \
  tests/test_breakeven_shadow_d_methodology.py tests/test_multileg_exit_fees.py \
  tests/test_settle_ext_revival_forward.py tests/test_settle_da_frequency_cap_pivot.py \
  tests/test_pnl_expectancy_pivot_analysis.py tests/test_breakeven_ssot_contract.py \
  tests/test_be_grace_replay.py tests/test_hardcoded_utc4_ratchet.py \
  tests/test_playbook_pipeline.py tests/test_patient_exit.py \
  tests/test_external_close_book_reconciliation.py tests/test_fee_floor_sizing.py \
  tests/test_fee_bps_anomaly_guard.py tests/test_backfill_fee_net_duplicates.py \
  tests/test_exit_closekey_health.py tests/test_rfc195_close_fail_alert_reset.py \
  tests/test_release_stuck_exit_intent.py tests/test_rth_zero_fill_autorelease.py \
  tests/test_blocked_exit_opportunity_shadow.py tests/test_extended_hours_rth_handover.py \
  tests/test_admission_gate.py tests/test_admission_replay.py tests/test_cost_model_unification.py \
  tests/test_extended_hours_entry_executor.py tests/test_invalidation_replay.py \
  tests/test_replay_ext_entry_sources.py tests/test_ticket_size_breakeven.py \
  tests/test_ue_planned_executability.py -q
# 533 passed / 1 failed
```

唯一红 = `test_extended_hours_entry_executor.py::test_snapshot_candidates_attaches_batch_quote_without_extra_request`
——**存量基线红，非本批引入**：HEAD 生产代码已含 RFC-222 record-only `quote_ts` 键
（`git show HEAD:…` :1725 实证），HEAD 测试断言仍是 6 键旧契约；A+B DEB §1.4 已把该测试
列入 9 项干净 HEAD 同失败清单。本批不夹带修它（属 RFC-222 测试契约，另行处理）。
扣除该已知红，批次4 相关面 **533P/0F**。

### 4.5 生效、回滚与未验证

- **生效**：`scripts/` cron 每 tick 新进程 ⇒ EXT 复活结算器与 DA 降频结算器为
  eval_on_demand（不在 crontab），下次评估运行即生效；**breakeven_shadow_settle
  挂 cron 06:38 Tue-Sat ⇒ 下一 tick 即用修正方法学重算 D**。`app/` 侧（fee_model/
  close_flow/pipeline）**重启前不生效**（本批禁止重启）〔**12-04 17:58 已重启激活，见 §5.1**〕。
- **回滚**：`/tmp/batch4/prefix_*.py`（7 文件）＋`prefix_sha.txt`；pipeline 的 prefix
  为批次3 态（回滚 4d 不撤批次3）。postfix 备份＋sha 已存（`postfix_sha.txt`，还原核验 OK）。
- **未验证/需现场确认**：
  ① 生产结算运行未做（隔离夹具 only）；② **#13 决策时中间价→成交的逐笔滑点证据仍缺**
  （本批只披露，不虚构）；③ 队列⑤ be_half 旧读数「前瞻PASS(n89/t3.274/剔top3+$1.86)」
  系**带偏方法学**产物，修正后读数会不同 ⇒ 12-18 设计复审必须用修正后重算值，
  不自动覆盖既有裁决；④ DA 降频旧「毕业候选」读数同样须以 pending_days 修正后重算为准；
  ⑤ 4d 逐腿估费需重启后自然平仓观察 `fee_breakdown.source=est_per_order` 落库。
- **策略口径零变更**：全部冻结门槛（样本/30bps/日聚类/跨月/对照/30 日/12-28 死线/
  D 翻正判据）逐字未动；D 仍设计-only；无自动放大/续窗/转实盘。

## 5. 收尾复核（2026-12-04，全部批次落地后整体重跑）

工作区终态（HEAD 仍 `9b1ae9d5`，未 commit/未 push/未重启）下实跑：

| 面 | 结果 | 说明 |
|---|---|---|
| 13 个新验收文件合跑 | **181 passed / 0 failed** | A14+B21+批1 5+批2 33+批3 71+批4 37 |
| A 面（7 文件） | 161P / 9F | 9 红=§1.4 已登记干净 HEAD 基线红，逐字同 |
| B 面（10 文件）＋offline_full_chain | 386P / 2F ＋ 16P / 2F | 4 红=已登记基线红 |
| 批1 面（13 文件） | 576P / 4F | 3 红=已登记基线红；第 4 红 `test_real_auto_execute_bounds_broker_constructor_and_discards_late_execution[timeout]` 为**负载敏感抖动**（0.04s 超时夹具，整面合跑负载下偶发）：单测 3 轮全过、整文件单跑 149P/1F（唯一红=已登记 c2_shadow 基线红）；本批未改该测试（diff 仅 carried-size 契约＋run_auto overrides 签名）。与 §1.4 已登记的 SELL_SHORT 抖动同类，非回归 |
| 批2 面（6+9 文件） | 222P ＋ 141P = **363P / 0F** | 同 §2.4 |
| 批3 面（23 文件） | **511P / 0F** | 同 §3.5 |
| 批4 面（30 文件） | 533P / 1F | 唯一红=RFC-222 quote_ts 基线红（§4.4 已证） |

冻结门槛抽查：`WINDOW_START=2026-12-08`、`WINDOW_DEADLINE=2027-02-28`、
`COHORT_START=2026-11-16`、`CAPS=(2,3)`、`MIN_DAYS=30` 逐字未动（diff 仅新增边界执行，不改值）。
`git diff --check -- app/ scripts/ tests/` 干净。他 agent 在途 WIP（obsidian_vault/*、
4 个 untracked 探针、DEB-20261204-afterhours-long-concentration-postmortem.md）零触碰。
生产存量对账、自然 tick 观察、重启激活、全仓 pytest 仍未做（边界内，另行授权/另批）。

### 5.1 生产激活记录（2026-12-04 17:58 CST，用户「请执行落地修复并重启服务」）

- **授权**：用户明确指令重启激活，覆盖此前各批「本批禁重启」边界；其余边界不变（未下单、未写生产库、未补写存量错账、未 commit/push、策略口径零变更）。
- **重启前核**（AGENT.md 双核）：
  ① 在途出场 SQL（只读 `file:data/ftseek_us.db?mode=ro`）：`trade_records WHERE exit_time IS NULL` = 7 仓（BABA42/AMZN21/ASML1/ORCL46/QCOM29/AMD10/AVGO14，均 LONG）；`playbook_instructions` UNKNOWN/SUBMITTED=0；今日 executed=0。按 2026-09-18 用户裁「重启按需」，未平仓不阻塞，durable ledger 跨重启续管。
  ② `git status --porcelain -- app/ scripts/`：17 个跟踪改动全为本审计 A/B/1/2/3/4 修复；3 个未跟踪 probe（他 agent WIP）经 crontab/app//main.py/config  grep 零引用，重启不加载；obsidian_vault WIP 不在 app/scripts 检查面。
- **执行**：`systemctl restart ftseek-us`（17:58:10 CST，MainPID 985420→1023707）＋`PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` ⇒ **8/8 断言全过 exit=0**（ConfigValidator/漂移检测/热重载/SSOT 0 BLOCKING/双臂安全/退出快循环/入场独立循环/零 Traceback）。
- **重启后只读复核**：7 仓不变；UNKNOWN/SUBMITTED=0；今日零新增下单；journalctl 17:58 起零 error/critical。
- **生效面**：B/1/2/3/4d（app 侧）本次正式生效；A 早已 cron 生效；4c 下一 cron tick（06:38 Tue-Sat）；4a/4b eval_on_demand。
- **仍未验证**：全部自然场景观察（首个 EXT tick/暂缓重评轮/自然平仓 est_per_order/breakeven D 修正读数/12-24 日历相位）；生产存量 EXT 只读对账（另批授权）；全仓 pytest。**激活＋冒烟≠自然场景生产验收**。

## 6. 增补（2026-12-08 独立复核 F1–F3，用户「按建议执行」；全部零行为变更）

> 复核对批次 1/2 与 §4.4 登记的存量基线红提出三项发现，用户「按建议执行」后落地；
> A2-1（BE 结算器缺费不填零）另见当批执行条目，不在本节。

- **F1 存量红修复记录（A2-2）**：§4.4/§5 已登记的 RFC-222 基线红
  `tests/test_extended_hours_entry_executor.py::test_snapshot_candidates_attaches_batch_quote_without_extra_request`
  本批修复：`_quote_from_snapshot_row` 含 record-only `quote_ts` 键（快照缺 `update_time` ⇒ None），
  测试断言补 `"quote_ts": None`（:150–156）与生产键对齐。只动测试契约，生产代码零改动。
- **F2 非单调重算显式接受**：批次 1 同源重算**非单调（可缩可放）**——风险收紧 60→38（缩）、
  metadata 损坏 25→60（放）。复核指出「保守」措辞与可放大事实不符后，用户 2026-12-08
  「按建议执行」**显式接受该语义**：重算值＝从风险基数×当轮乘数出发的当轮规则值
  （`compute_position_size` SSOT），非保守单向缩、非旧股数×系数；RFC-218 12→12 幂等契约不变。
- **F3 措辞＋引用勘误（A2-2）**：
  ① `app/playbook/pipeline_parts/auto_execute_flow.py:1149` 注释「按自动股数重算 (保守)」→
  「按自动股数同源重算 (可缩可放)」；`tests/playbook/test_da_deferred_size_recompute.py:114`
  docstring 同步。
  ② `app/risk/sim_entry_budget.py:23` 集合引用「lifecycle TERMINAL_ORDER_STATUSES」勘误为
  「`scripts/extended_hours_order_lifecycle.py::TERMINAL_ORDER_STATUSES`」——「lifecycle」简称
  易与 `app/playbook/pipeline_parts/live_stop_guard.py` 的私有 `_TERMINAL_ORDER_STATUSES` 混淆，
  后者**不含** SUBMIT_FAILED/TIMEOUT；精确指向唯一公共终态集（两者都含，git grep 实证）。
- **验证**：`PYTHONPATH=. ./venv/bin/python -u -m pytest tests/test_extended_hours_entry_executor.py
  tests/playbook/test_da_deferred_size_recompute.py tests/risk/test_sim_crash_lock_release.py
  tests/playbook/test_sim_crash_reconcile_wiring.py -q -p no:cacheprovider` ⇒
  **91 passed / 0 failed**（§4.4 存量红归零）。

## 7. 全链复核（2026-12-08 晚，用户要求寻找可落地的盈利/降亏方案；只读审计与交付勘误）

### 7.1 真实损失结构，不把事后标签当准入规则
- 口径：`2026-11-16 <= trade_date <= 2026-12-07`、PLAYBOOK_SIM、现役 clean/real、已平仓且净额已知；A9首批四行不在此窗。104 行含3未平，经济汇总只计101已平、14 ET 日。
- 主会话只读 SQL 复算：毛额 `SUM(realized_pnl)=-1943.09`、费用425.53、净额 **−2368.62**；逐行 `net−gross+fees` 合计0。78赢/23亏，胜率77.2%，avgW +21.75、avgL −176.73，亏赢比约8.1。这里是描述性读数，未做日聚类功效裁决。
- OVERNIGHT_GAP_STOP族14笔净−3536.76，其他87笔合计+1168.14。**族名不等于真跳空，属退出后标签而非事前可用门**；不能据此禁买该族或宣称已识别正alpha。R1盘后停新与RFC-225隔夜预算已获批/已实施，后者首自然窗与经济增量未验，不再包装为本轮新方案。

### 7.2 两项已复现的工程漏损候选（尚未实施）
- **E1 财报请求放大**：`app/data/finnhub_provider.py:537-569` 仅非空市场日历进入6h缓存；`app/playbook/data_collector.py:660-673` 对每候选再次请求空市场日历再回退逐标。内存夹具5候选得到10次calendar调用＝5市场+5逐标，生产网络0；真实当天放大次数/盈亏影响未证。建议同批共享失败结果或短TTL负缓存、并发合并；保持逐标fallback及missing质量，不能把失败当无事件，不改财报交易门。
- **E2 API账本分裂/漏计**：`scripts/api_limit_monitor.py:56` 仍按archive位置上溯三级，现位scripts根层，实际写 `/opt/ftseek/data/api_limit_state.json`，而盘前检查读仓内data；只读快照仓内last_reset_date=2026-07-26/外层=2026-12-08。`:224-226` 在实例旧快照上加数再原子整份替换；临时双writer各增1只落1（预期2），原子文件不等于原子增量。建议统一SSOT路径，**保留当前已用配额安全迁移，不能切路径即清零**；跨进程锁内读最新/归日/累加/写回，保持现有额度与降级策略，不删除外层历史账本。此问题证明计量不可靠，未证明已发生确定交易损失。

### 7.3 自己的B1交付须返修，不能用伪证据推进策略
- kimi独立审查与主会话夹具双重确认：自然cron不加载.env开关，实际09:45已退仍得到09:51失效/09:52 B退出，planned SL未优先终止，09:40:01成交窗错归09:40；MAIN代替死组凑样、缺纯时间机制增量对照。现有12测试仍绿，说明覆盖不足而非缺陷不存在。
- 撤回「已在产运行」「五门逐字实现」；前瞻n=0尚无窗内污染，但修正重算/独立验收前原算法paired Δ不得用于策略裁决。详见 `DEB-20261205-thesis-invalidation-exit-preregistration.md` §9.5。修复数据时序/样本口径是恢复测量可信度，不是已经证明盈利。

### 7.4 验证与权限边界
- 入场锁户/退出补偿/预算六文件回归 **222 passed**，日志 `/tmp/qoder-cli-0/-opt-ftseek-FTSeek-US/qs_01m9abw5wkpkgxcmvwe32e6hh6/tasks/bab4vyo1e.output`；Finnhub额度10P；归档导入+持仓日K23P。绿色回归不覆盖E1/E2及B1新增反例，不据此宣称全链无缺陷。
- 本轮只读SQL、隔离夹具/测试、修改既有交付记录；未改源码/cron/env/交易参数，未重启、未下单、未推送、未提交，不动未归属probe。工程修复候选与交易策略另裁分开；四锁/SIM新仓/5%护栏/REAL归属/白名单暂缓不变。

### 7.5 执行链根因复核增补（qwen审查＋kimi反方核查＋主会话源代码/只读数据复核）
- **DEAD_SIGNAL/患者/EXT没有已批准意图失接线**：开关与实际出场均在现行RTH管线；盘后只有exit intent resume，不能擅自把RTH退出扩到EXT/REAL。未采纳跨窗混口径的族亏总数，也不把此轴当新P0。
- **E3 待确认→异步BOOKED的轮内预算快照滞后（候选，生产绑定未知）**：`auto_execute_flow.py:490-505` 每轮只装配一次预算，`:2182-2188` 只在同步success时累加，`:2387-2394` pending不累加。反方核查确认 `sim_entry_budget.py:469-492` 已按账户阻断任何仍在途单，故撤回「多个pending可同时齐射」解释；剩余可行交错为A先pending→回执异步BOOKED→B在同轮继续，账户已解冻但轮内日名义额/笔数/部署额快照未纳A。$100帽下A/B各$60可穿透本地帽，但独立组合风险门仍在，不冒称任意风险无限放行。建议修复现有额度的预占/回执收口或后续候选前重取账本并去重，保持三态与原帽不动；影响所有SIM入场放行，须一次一变量验收。现阶段仅代码交错证据，完整隔离回归/生产绑定未验，不宣称已造成损失。
- **E4 隔夜SHORT借券成本保真，低于执行保护优先级**：`close_flow.py:335-358` 只合并订单往返费用，无借券计提；`fee_model.py:189` 的能力目前未入此记账链。严格同窗49笔SHORT中8笔跨ET日期、fees_source均est，5笔持有不足24h；若直接传实际小时/24给现有int(hold_days)，这5笔会计0。不能编造费率或直接改变W_WEEK/净保本判定；建议先明确券商计息日规则、按来源并列费用估算/未知，再决定是否纳入净判据，不采纳「<$50/月」未经计算的估值。
- **E4的事前费率读取也有已复现缺陷**：`planned_executability.py:290-343` 宣称asof之前最近快照，却只用asof算age、未过滤未来date。临时文件只有12-09费率，asof=12-08仍返回该费率、age=-1/stale=False；历史测量不得直接调用此读取器冒称事前费率，同日还须核ts_et。本轮只记录，未改研究输入/报表/净额历史。
- **E5 盈利保护可达性缺口（本轮最直接的执行修复候选，生产绑定未知）**：`exit_monitor_flow.py:640-641` 用入场价±15%判断报价异常，直接continue；硬SL在前，但RFC-225减仓/患者/主规则与峰值追踪均在后。glm临时SQLite完整monitor夹具验证entry=100、price=116两仓（含stop=95与无stop）均未调用规则、metadata逐字节不变；price=110对照正常更新；随后回落108，规则收到的峰值仍110，未记录116。独立position_exit_monitor排除Playbook仓，cohort B的EOD持夜规则不补该段保护，不能宣称有统一兜底。
- **E5修复边界**：不能直接删除15%保护或用未经验证的脏报价刷新peak；建议以报价实际时间/一致性验证区分真实大涨与坏数据，真实有效价恢复既有退出链及峰值更新，坏数据继续隔离。不新增TP/不放宽SL/不更改既有隔夜裁决。行为可达性变更须影子核对后单变量SIM验收；影子用来比较已有规则可达性，不再包装为新alpha实验。
- **E5证据限制**：glm夹具在/tmp运行exit=0，随后已清理；本轮未将它写入仓库，修复批须补持久回归用例（+16%有/无SL、+10%对照、回落后的峰值、SHORT对称、脏/陈旧报价）。mfe采集点在跳过分支之后，历史最大mfe=8.30%不能证明从未出现>15%报价；无生产绑定与利润增量证据，不能将潜伏缺口说成已发生亏损。

### 7.6 本轮既有测试触库边界勘误（不隐瞒，不擅自恢复资金数据）
- 追加运行 `pytest tests/test_ue_planned_executability.py -k borrow -q -p no:cacheprovider` 得 **18 passed/114 deselected**，但守卫报告生产库5次写命中；本轮随即停止进一步pytest。命中从 `test_admission_ratio_parity_when_borrow_zero` 调用admission权益查询→资本安全初始化进入，不是借券纯函数自身写库。不得再将全轮描述为纯只读/零写库接触。
- `tests/conftest.py:172-177` 计数发生在SQL prepare/authorizer阶段，库级已知豁免放行，并非5条资金记录变更；`capital_safety.py:733-801` 初始化包含幂等CREATE及清理重复行DELETE。主会话以mode=ro+query_only读取资本表结构/现有行到/tmp，原方法AST隔离重放，复现相同5命中（sqlite_master INSERT×2、CREATE TABLE×2、capital_state DELETE×1），**临时副本实际DML行变更0、资本行不变**。
- 生产只读核查：capital_state仅1行SIM，唯一trade_env索引在；current_equity=95510.349/peak=99999.496，last_update及历史最新快照均2026-12-08T19:01:41.752106。未发现资金记录异常；没有完整前后快照，不冒称已证明生产历史零变化，未执行恢复/删账/回滚。
- 建议仅修测试依赖隔离（mock资本权益入口或临时DB路径）后再跑相关回归；不修改库级豁免/权限配置、不复活泛化架构重构。这是已知测试接线风险本轮重新暴露，不是盈利策略；18项绿测也不能证明未来费率截止反例已覆盖。

### 7.7 独立验收记录（loss-evidence-audit 车道，2026-12-08 19:36 CST，全程只读）
- **B1 勘误核心独立复现**：crontab 行 `56 6 * * 2-6`（B1 结算器）无任何 `.env.us` 注入；`scripts/settle_thesis_invalidation_forward.py:486` 仅 `os.getenv`（对照：其他 cron 影子经 `scripts/shadow_runtime.env_flag` 会回读 `.env.us`，B1 偏离既定模式）；`env -i` 模拟 cron 空环境实跑输出 `disabled`、rc=0、零 DB/文件写。产物核对：`latest.json` n_pairs=0、`coverage_audit.json` 130 闭仓/52 可判(40.0%)/no_bar 28/追价 50，与 §7.3/台账 §14 一致。勘误成立。
- **E1/E2/E4 代码主张按 HEAD 逐行复核成立**：E1 `finnhub_provider.get_earnings_calendar_index` 仅 `if idx: _set_cache`（空市场日历不缓存）＋`data_collector` 空 idx 回退逐标（HEAD :537-569/:655-680 结构吻合）；E2 HEAD `api_limit_monitor:56` `STATE_FILE=parent³`→`/opt/ftseek/data/api_limit_state.json`（实测 last_reset_date=2026-12-08、finnhub_calls=313、mtime 今日 18:30＝活体写入方）而 `premarket_data_check:61` 读仓内 `data/`（实测 last_reset_date=2026-07-26）——**双账本分裂为实测事实**；E4 `load_borrow_rates` 无 `day<=asof` 过滤、未来记录 age=-1/stale=False（HEAD 逐行核对）。
- **E5**：本车道本轮早前已用隔离完整 monitor 夹具独立复现（§7.5 所引 glm 夹具同源结论：+16% 双仓未进规则链、metadata 逐字节不变、回落 108 时规则收到峰值仍 110），不重跑。
- **服务生效边界（实测，明确「已生效/未验证」）**：ftseek-us MainPID 38540 起于 12-08 **15:45:15 CST**；commit b709efc65(16:55:03)/9ef834504(17:34:12) 均晚于重启——**其 app/ 侧 14 个改动文件（position_sync/futu_lv3/fee_model/db/pipeline/auto_execute/close/execution/exit_monitor/shadow_registry/capital_safety/sim_entry_budget/market_hours/holiday_calendar）对运行中进程的加载状态未验证**，需重启+启动冒烟另批才可称生效；cron 侧脚本为独立进程冷启动，提交版本即生效（B1 因 env 未注入实际 disabled，RFC-225 canary env=1 且 15:45 重启前代码入库，归入已生效待首自然窗 12-09 04:40 验收）。
- **未归属 WIP 快照**：19:20–19:35 工作区持续出现**未提交**修改批（finnhub_provider/exit_monitor_flow/planned_executability/pullback_failure/api_limit_monitor/B1 脚本＋三测试文件，api_limit_monitor mtime 19:35:31 仍在写）——疑似 E1/E2/E4/E5/B1 修正批。**本轮不提交、不部署、不评审其内容**；工作树中 `api_limit_monitor` 已见 STATE_FILE 改指仓内 data＋LEGACY 迁移（未提交状态，仅记录）。
- **回归凭据核对**：222 passed 日志实存（/tmp/qoder-cli-0/-opt-ftseek-FTSeek-US/qs_01m9abw5wkpkgxcmvwe32e6hh6/tasks/bab4vyo1e.output，18:45，`222 passed in 18.00s`）。**本轮不重跑 pytest**：修正批仍在写（结果不稳定）＋§7.6 已知触库风险；E5 夹具 exit=0 产物已清理。
- **资本表只读复核**：capital_state 单行 SIM、peak=99999.496 与 §7.6 一致；current_equity 95510.35→95534.48（19:30:22 活体更新，属持续记账漂移非异常）。

## 8. 明确工程缺口修正实施（2026-12-08，用户「如果明确无误 请执行优化落地」）

### 8.1 实施与授权边界
- 本批实际改动 **20文件：8源码＋8测试＋4既有文档**，未提交/推送/重启；§7的「尚未实施」均为审计时点历史，以本节为当前实施状态。未改cron/.env/YAML/交易阈值，未动四个未归属probe及自动vault产物。
- **E1已修正**：Finnhub市场财报空/异常结果缓存60s，非空保留6h；同实例lock覆盖请求与发布以合并并发。保留逐标fallback/missing语义，不把失败当无财报，不修改财报交易门；非跨实例全局请求合并。
- **E2已修正**：API账本统一仓内data路径；稳定sidecar flock内重读最新→归日→增量→状态→原子replace，告警锁外；同日旧/新各来源取max，保留降级与迁移标记，旧文件只读不删。进程真单例保留分钟窗口。额度700/800及原服务器日界不改。max不能重建历史lost increments或两份非重叠用量；**生产首次迁移未执行，切换前必须停止所有旧writer**，不能与旧代码并写。
- **E4已修正**：借券快照过滤未来ET日期/同日ts_et，按最新有效时刻选择；非法非空ts不得降date-only；无事前快照保持unknown。date-only仍只具日粒度。不把估算借券费强行计入现有pnl_net/净保本/W_WEEK；实际券商计息规则仍未核。admission测试权益/组合入口持久隔离，未改生产资本权限。
- **B1已修正**：env_flag按轮回读；秒/微秒成交窗ceil；actual exit/原SL/可执行失效事件先到者终止，分钟END−1m才open，部分分钟排除、同barSL优先；第五门/registry计FAILED distinct trade_id与重建known_at的ET日，WAIT不能凑样。实际arrival与纯时间对照未预注册，design=false阻断PASS，不编造时刻或补阈值救参。终审新增open混计反例已返修：open/closed先共同核PULLBACK关联与输入门，再分别分类，open缺净额不混入闭仓缺费桶。
- **E5已接入，实臂关闭**：>15%先记录结构化证据；仅PLAYBOOK_SIM＋`PLAYBOOK_LARGE_MOVE_EXIT_CANARY=1`＋真实来源报价≤既有30s龄/独立非proxy盘口同龄且包住last时恢复原RFC-225/规则/峰值链。盘口时间是receipt而非exchange时间；无盘口或坏/旧/未来/非有限价拒绝，硬SL优先不变。未增加报价API请求/新TP/放宽SL，默认仍保持旧continue，**不能称生产盈利保护已恢复**。
- **E3已接入，实臂关闭**：非success回执已BOOKED/三种在途或状态读/execute异常，TCA/RiskSize/审计收口后仅`async_budget_cycle_fence_enabled is True`才结束本轮，下一轮重读账本；BOOKED单列不计失败/不重复加本地预算。同步success累加与所有帽/账户在途guard不变。当前配置无该key，**旧轮内预算暴露未因代码交付自动封闭**；不得同时开启E3/E5污染RFC-225首个自然验收窗。

### 8.2 可复跑验收与反方结论
- 以下命令共用前缀 `PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. ./venv/bin/python -m pytest --noconftest -p no:cacheprovider -q`，不使用系统Python/根conftest；分组读数不冒充全仓测试。
- API/Finnhub：`tests/test_api_accounting_and_earnings_reuse.py tests/playbook/test_entry_quote_cache_boundary.py tests/test_no_archive_imports.py` ⇒ **79P**；日志 `/tmp/api-engineering-fix-regression-20261208.log`（代理）及主会话79P复跑。新40例包括并发增量/迁移/告警/缓存与HTTP计量；Kimi独立同组79P，非tmp库/网络0。
- 借券：`tests/test_ue_planned_executability.py` ⇒ **151P**，`-k borrow` ⇒ **37P/114deselected**；日志 `/tmp/borrow_cutoff_regression_20261208.log`、`/tmp/borrow_cutoff_focused_20261208.log`。Kimi前置audit独立37/151P，tmp库41、非tmp库/网络0。§7.6原触库事件不撤回，修后结果不抹去历史。
- B1：`tests/test_thesis_invalidation_forward.py tests/test_thesis_management_shadow.py tests/test_control_loop_ledger.py tests/test_shadow_runtime.py` ⇒ **81P**；日志 `/tmp/b1_final_isolated_20261208.log`，前置audit封非tmp库/网络/非tmp写，tmpSQLite78、生产0、网络0、越界写0。pytest日志用 `-o log_file=/tmp/b1-pytest-20261208.log`。open反例修前5≠2两红见 `/tmp/b1_open_count_before_20261208.log`，修后两绿；其余核心先经Kimi独立66P。终审返修已再经Kimi独立四文件**81P**，tmpSQLite78/生产0/网络0/越界写0，日志 `/tmp/b1_final_independent_81_20261208.log`；原open口径阻断解除，Kimi未访问生产库，不将最新覆盖数字说成其独立生产读数。
- E5＋退出恢复：`tests/playbook/test_exit_recovery.py tests/playbook/test_large_move_exit_reachability.py` ⇒ **63P**，日志 `/tmp/exit_reachability_recovery_final_20261208.log`；真实monitor接线23例，规则/外部券商用spy，验证SL先行、LONG/SHORT、有/无SL、116→108峰值、坏证据/REAL拒绝与默认off。旧恢复fixture补真实纯依赖并把DB/JSONL指tmp；合法preclose告警Mock，交易完成push仍验postcommit。Kimi独立63P，非tmp库/网络0。
- E3＋原入场重验证：`tests/playbook/test_async_budget_cycle_fence.py tests/playbook/test_entry_revalidation.py` ⇒ **197P**，日志 `/tmp/async_budget_entry_final_20261208.log`；新增16例完整入口A/B各$6000、$80000部署帽、已部署$70000，钉BOOKED交错/下轮fresh不双计/默认off/异常/同步success/收口。实际绑定为部署/BP帽，**不冒称已逐一实证所有日帽**；TCA/RiskSize为边界spy，不宣称真实券商reconcile已验。Kimi独立16P，非tmp库/网络0。

- **最终同进程合并验收**：以上12文件＋`tests/test_rfc169_reconcile_linkage.py`，主会话一次**580P/0失败**（74.86s）；日志 `/tmp/engineering_final_combined_20261208.log`，tmpSQLite7937/非tmp0/网络0/越界写0。SDK延迟导入默认向用户目录写日志的首次硬闸红已定位，第二次Crypto探测GMP的ldconfig对/dev/null读写又被误计；最终仅在测试进程HOME设/tmp、pytest日志设/tmp，并排除空设备（不放宽任何真实文件/DB/网络权限），仓内配置未改。16份Python AST语法过、相关diff --check过；源静态检查三文件无报错，pytest导入fixture的pyflakes F401/F811不等于测试或源码语法失败，不冒称全仓lint清零。

### 8.3 修正版首读与未验证
- 主会话正式首读为**交易DB只读＋限定影子产物写**，不是整个操作零文件写。`env -u THESIS_INVALIDATION_FORWARD PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python scripts/settle_thesis_invalidation_forward.py` 及同命令 `--coverage-audit --days 45`；正式执行外加audit仅准精确`mode=ro`交易库、禁网络，写仅/tmp与既有B1产物目录。
- 最新日志 `/tmp/b1_final_readout_20261208.log`：前瞻cohort/pairs/dead/deaddays=0，KEEP_SAMPLING，diagnostic=DESIGN_INCOMPLETE；45日窗闭仓**131**/MAIN**43（32.82%）**/no_bar17（14票）/chase59/terminal12/other0、PULLBACK未平仓**1**、净额未知0、白名单45。只读连接2/RW0/网络0/越界写0。活体数据仍变化，该快照不等于旧130闭仓固定样本重算；原130/52/28/50与旧§8经济推断不得继承。
- 产物 `data/shadow/thesis_invalidation_forward/{latest.json,per_trade.jsonl,coverage_audit.json}` 已刷新；自然cron tick尚未验、FORWARD_START仍12-09、白名单暂缓、独立前瞻120/20ET日与用户另裁门不变。
- 运行进程MainPID38540/15:45起，本批未重启，不声称新app源码已加载；独立cron冷启动也可能加载新provider与API计量脚本，不能用未重启保证cron侧不生效，须在任何首个新writer运行前协调停旧writer。最终只读API账本仍仓内07-26/finnhub8、外层12-08/finnhub313，未见迁移标记；API生产迁移/自然tick/真实成交与利润增量均未验。后续生产加载须先核旧writer与在途出场、归属WIP、完成独立交付门，再systemctl重启＋启动冒烟；E3/E5保持关闭直到RFC-225单变量首窗验收后另批。

### 8.4 提交与生产加载验收（12-08 20:42 CST，用户「请重启服务」＋「提交本批后继续」）
- **凭据**：主会话仅提交本批20文件，commit `e0965a781`（2290+/206-）；未归属4probe与vault流不入库。提交首次因缺RFC引用被治理钩子拒绝，补既有RFC-225/RFC-169引用后创建新commit，未绕钩子/改配置/amend。用户批准的交付安全审查未发现安全问题；未推送。以下生产加载记录覆盖§8.1/§8.3原「未提交/未重启/未迁移」时点，不改写历史。
- **重启前**：20:41:51精确`mode=ro`核查AMZN21/ASML1/GOOG17三笔PLAYBOOK_SIM，exit_intents非BOOKED=0；app/scripts只有三个静态未跟踪probe、已跟踪源码无WIP。dashboard80330起20:27，晚于API新源码mtime19:39；其watchlist惰性TwelveData引用属于潜在新writer，未重启/停止该独立服务。20:36 EXT cron走独立Finnhub SDK，不经本monitor；不凭lsof空句柄断言无writer。
- **启动验证**：主会话执行`systemctl restart ftseek-us`，旧38540已退出，新MainPID**84291**起20:42:47；随后`PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`，20:43:12 **8/8、exit0**，日志`/tmp/ftseek_restart_smoke_20261208_2042.log`。启动段20:42:52；配置校验/漂移/热重载/SSOT/双臂安全/入场及退出循环均过。运行日志20:42:58三仓注入与broker对账一致，20:43:52三仓数量不变、未结算出场0；20:45:16 active且启动后无ERROR/CRITICAL/Traceback，已跟踪源码无漂移。
- **API迁移验证**：启动后尚未自然调用monitor；旧main停止后，20:44:40主会话调用`get_monitor().get_status()`受限状态读取触发首次迁移。前置audit禁网络/所有SQLite连接，写仅仓内API账本、sidecar与原子临时名；**未发起API请求/未增调用数/未写交易库**，但确实写迁移账本，不称全操作只读。新账本last_reset/legacy_migration_date均12-08，Finnhub**313**/TwelveData**2**/Alpha0，当前source=twelvedata；日志`/tmp/ftseek_api_migration_verify_20261208.log`。外层旧账本SHA256始终`d036237789a6254bfe7ca276b6be535f5a977c9523abdfdf9ede33434a8036ff`，20:45:16再读未变，不删除旧账本；这不是10分钟长窗双写证明。
- **边界/未验证**：新进程AUTO_TRADE_ACCOUNT=sim、ALLOW_REAL_TRADING=false，YAML execute_mode=futu_simulate；E5旗标缺失、E3配置键缺失，均仍关闭，RFC-225既有canary=1保留，cron/env/YAML/阈值未改。服务下一次真实API记账、B1自然tick、RFC-225首窗与E3/E5真实成交/经济增量仍未验。不得把重启/配额迁移称为盈利已改善；本次补录三份既有文档未另行提交。

### 8.5 独立逻辑复查（2026-12-08 21:10 CST，用户「另外Agent做了新的优化和补充调整，请复查逻辑」）

- **范围与边界**：复查 commit `e0965a781`（20文件，2290+/206−）＋未提交文档补录（`docs/CONTROL-LOOP-LEDGER.md`、本 DEB §8.4、`handoff.md`）。本轮只读源码/只读生产状态＋隔离复跑＋tmp 最小反例；**不改源码/cron/.env/YAML/阈值，不重启、不提交、不推送**，不动 4 个未归属 probe 与 vault 流。E3/E5 不启用，RFC-225 首自然窗 12-09 04:40–04:50 CST 单变量保护不变。
- **独立合并复跑（不引用作者数字）**：§8.2 的 12 文件＋`tests/test_rfc169_reconcile_linkage.py` 共 13 文件，一次 **580 passed / 0 failed**（301.79s），`PYTEST_RC=0`；日志 `/tmp/ftseek_logic_review_rerun_20261208.log`，harness `/tmp/ftseek_logic_review_audit_rerun_20261208.py`。前置硬 audit：`non_tmp_sqlite=0, network=0, out_of_bounds_write=0, tmp_sqlite=7928, memory_sqlite=9, dev_null_allowed=2, existing_dir_mkdir_allowed=664, local_ipc_allowed=0`；`REVIEW_TMP=/tmp/ftseek-logic-review-rerun-04vad61c`。
- **诚实 false-red 历史（均为 harness 缺陷，非产品回归）**：首轮合并 48F/532P（`/tmp/ftseek_logic_review_combined_20261208.log`）；随后 4 次假红依次为 tempfile 缓存 /tmp、pytest pyc 写、只读继承 pipe fd、`sqlite3.connect(PosixPath)`（36F/275P/269E），日志 `/tmp/ftseek_logic_review_rerun_harness_false_red_{,2_,3_,4_}20261208.log`。修复仅 tmp/HOME/fd/sqlite 路径处理，**未放宽任何真实生产库/网络/越界写守卫**；最终 580P 与作者 `/tmp/engineering_final_combined_20261208.log` 580P 一致，但本轮为独立重跑。
- **逐项逻辑结论（代码锚点为当前 HEAD）**：
  - **E1 财报日历**（`app/data/finnhub_provider.py:540-583`）：同实例 lock 覆盖检查/请求/发布，成功 6h、空/失败 60s 负缓存；非法行丢弃整份索引，保留逐标 fallback。保守合理。**非跨实例全局合并**，多进程仍可能各自拉一次（非阻断注）。
  - **E2 API 账本**（`scripts/api_limit_monitor.py:56-59,154-206,227-276,477-495`）：仓内 `data/api_limit_state.json` SSOT；稳定 `.lock` sidecar flock＋RLock，锁内重读→归日→增量→原子 replace，告警锁外；同日旧/新逐来源取 **max** 而非求和，保留迁移标记；`get_monitor()` 进程单例保留分钟窗。局限：max 不能重建历史 lost increments 或两份非重叠用量；旧 writer 必须先停（dashboard 80330 为潜在新 writer，未重启/停止）。
  - **E3 异步预算轮次围栏**（`app/playbook/pipeline_parts/auto_execute_flow.py:2174,2383-2416,2451-2458`）：`_exec_state=""` 初始化；BOOKED/SUBMITTED/FILLED_UNBOOKED/UNKNOWN＋状态读/execute 异常置围栏；TCA/RiskSize/审计收口后仅 `pb_cfg.get("async_budget_cycle_fence_enabled", False) is True` 才 `break`；BOOKED 单列 `async_booked`，不重复加本地预算。默认关闭，原帽/账户在途 guard 不变。
  - **E4 借券事前截止**（`app/playbook/planned_executability.py:290-372`）：`_localize(asof, ET)`（naive 刻意按 ET）；过滤未来 date/ts，同日最新有效 ts 优先于 date-only，非空非法 ts 不降级。写方 `scripts/borrow_rate_snapshot.py:77-91` 的 date/ts 同源 `now_et()`，当前写方下 date↔ts 不一致攻击不成立；读取器不做跨字段一致性校验（非阻断注）。
  - **E5 大波动可达性**（`app/playbook/pipeline_parts/exit_monitor_flow.py:11-35,670-690`）：>15% 默认 `continue`；仅 PLAYBOOK_SIM＋env=1＋证据 MATCH 放行。证据用 `_source_time`、book receipt age `now_et.timestamp()-book["timestamp"]`、有限 0..30s、非 proxy、`0<bid<=last<=ask`。硬 SL 在门前，RFC-225/规则/峰值在门后。严格 fail-closed 可接受（非阻断注：book 时间为 receipt 而非 exchange）。
  - **B1 前瞻结算**：见 §9.7 与本节攻击点；`pullback_failure._entry_window_end:64-68` 已用 `divmod` 真 ceil，调用者仅 record-only 影子/结算，不触真实出场。
- **主攻击点（B1 terminal-baseline 口径，非阻断方法学注）**：`scripts/settle_thesis_invalidation_forward.py` judge 在 :200-226 把观察前已退/原 SL 先到标为 `TERMINAL_BEFORE_OBSERVATION`；settle :362/:385 把 `MAIN + TERMINAL_BEFORE_OBSERVATION` 一并纳入 g1–g4 经济配对，而 g5 :394-397 只计 FAILED_RECLAIM distinct trade_id＋重建 known_at ET 日；`coverage_audit.judgeable_main:520` **排除** terminal。故 `summary.n_pairs ≠ judgeable_main`，terminal baseline 可稀释/混淆 g1–g4（SL-vs-晚实际退的 Δ ≠ 论点失效机制增量）。测试已钉死该行为（`test_planned_sl_before_observation_keeps_baseline_not_dead:279-290`、`test_exit_before_observation_never_generates_dead_event:267-276`）。独立 tmp 反例见 B1 DEB §9.7：1 条 terminal → `n_pairs=1, n_dead=0, n_terminal_baseline=1, decision=ABSTAIN, path=WAIT_SL_TOUCHED, delta_net=+217.0195, verdict=KEEP_SAMPLING`，coverage `judgeable_main=0`。**裁决非阻断**：`design_completeness` hard-false 禁 PASS、record-only、FORWARD_START=12-09 尚无前瞻样本、当前无数值危害。只落档口径差异，**不静默改代码/测试/预注册**；未来修复须预注册修订＋刻意测试/DEB 更新＋用户另裁。
- **当前只读状态（21:10 CST）**：服务 `MainPID=84291` active/running、`NRestarts=0`、起 20:42:47；重启后 journal 无 ERROR/CRITICAL/Traceback。未平仓 AMZN21/ASML1/GOOG17 均 PLAYBOOK_SIM；`exit_ledger.db` intents/legs 0 行；`playbook_exits.db` intents BOOKED508/legs TERMINAL781（历史终态，非在途）。E3 YAML 键缺失、E5 env 缺失＝仍关闭；RFC-225 canary=1、THESIS_INVALIDATION_FORWARD=1 保留。仓内 API 账本 finnhub=315/twelvedata=10/alphavantage=0、current_source=twelvedata、legacy_migration_date=12-08；外层旧账本 hash 仍 `d036237789a6254bfe7ca276b6be535f5a977c9523abdfdf9ede33434a8036ff`。**313→315/2→10 的增量写方归属未验证**，不称服务自然记账已证。
- **凭据**：本轮仅追加本 §8.5、B1 DEB §9.7、handoff 新条目＋现役表两行引用；零 `.py`/config/cron/.env 改动。反例脚本 `/tmp/ftseek_logic_review_b1_terminal_probe_20261208.py`、日志 `/tmp/ftseek_logic_review_b1_terminal_probe_20261208.log`（首次 harness 缺 `sys.path` 假红保留于 `..._harness_false_red_20261208.log`）。
- **验证**：580P 隔离复跑＋B1 tmp 反例 `PROBE_RC=0`（tmp_sqlite=2/network=0/out_of_tmp_write=0）；`git diff --check` 文档干净；服务/持仓/出场账本只读核查如上。
- **未验证**：B1 自然 cron tick（`56 6`，FORWARD_START 12-09）、RFC-225 首自然窗 12-09 04:40–04:50 CST、服务真实 API 记账写方归属、E3/E5 真实成交、经济改善/盈利增量。不得把工程修复/重启/配额迁移称为盈利已改善。
