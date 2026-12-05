# DEB-20261204 · 审计整改首批 A+B：EXT 空头补录方向 ＋ DA 零购买力 fail-close

> **状态**：2026-12-04 用户执行单批准（「复查确认无误，按照优先级执行优化调整」）。首批 A/B **已分开实施、分开隔离验收**；后续批次 1–4 仅复核＋计划，未夹带实施。〔后续批次 1–4 已于同日落地；**12-04 17:58 CST 用户授权重启，B（app 侧）正式生效**，冒烟 8/8，见 DEB-20261204-audit-followup-batches §5.1〕
> **边界**：只改本地代码＋隔离验证（桩回执＋临时 SQLite / DI 桩）。未连生产券商、未写生产库、未下单、未补写存量错账、未自动平仓、未重启/部署、未 commit/push。仓位阈值/交易频率/止损参数（STOP_PCT=-5 等）/SIM-LIVE 四锁/现役实验窗口全部未动。他人 WIP（obsidian_vault/* ＋ 4 个未跟踪 probe）未触碰。
> **基点**：审计基点 `677f90b80d3e`；实施起点 HEAD `9b1ae9d5`。两项病灶在 HEAD 仍复现（修前反例见 §1.3/§2.3），非已修复重复改。
> **出处勘误**：执行单引用的 `DEB-20261204-trading-calendar-and-state-followup.md` **在本仓不存在**；`DEB-20261203-profitability-reexamination.md` 只有 §1–10（无 §11）。审计反例以用户执行单内联文本为准，隔离复现产物在 `/tmp/recheck_20261204/`。本 DEB 即首批 A+B 的落档载体。

## 0. 审计复查结论（17 项汇总）

另一 agent 的排查汇总经逐项隔离复查：**除一项边界已过时外全部确认**（代码路径＋隔离复现，不等于生产事故；无证据确认线上频率/异常成交数/资金损失）。

- 持仓/下单/风控 6 项：EXT 空头补录写多头（本批 A 已修）、DA 零购买力回填（本批 B 已修）、DA 重试沿用旧股数（后续批次 1）、未发单崩溃锁户（批次 2）、SUBMIT_FAILED 被当在途（批次 2 一并）、退出快环旧价续期（批次 3）。
- 行情/日历 4 项：半截日 K 变昨收、日历不能撤销开市日、12-24 冷缓存冲突、ET/UTC 相位不一致（均批次 3；repro07_10_16 全 reproduced）。
- 收益/结算 7 项：DA 11 月毛收益已负（口径事实，非 bug）、EXT 结算证据不足仍 PASS＋截止日后成交＋缺费当零（repro12）、EXT 滑点字段口径不足（代码核确认）、财报标签/对照不完整（代码核确认）、保本减半事后筛选＋时间穿越（repro15）、多腿估费合并（repro07_10_16 #16）、DA 降频选错最早成交＋未结齐日计满 30 日（repro17）（均批次 4）。
- 两项已知边界复核：①「普通 SIM 入场盘后复评路径仍存在」**已过时**——HEAD 上 RFC-224 RTH 相位闸已实施（`run_playbook_auto_execute` 最外层仅 TRADING 放行，handoff 2026-12-04 有部署凭据）；②「账户回撤/受管持仓回撤/停新/全平未统一」**属实未修**——RFC-223 Phase 0 已裁方向、生产未实施，不算新发现也不算已修复。

## 1. 首批 A｜EXT 空头成交补录方向（潜在 P0）

### 1.1 根因

`scripts/extended_hours_entry_executor.py` 补录口 `_reconcile_broker_entry_orders` 调 `_write_open_position` 时**不传方向**，后者默认 `side="LONG"` ⇒ SELL 开空成交被写成多头；既有记录只查 `id` 不比对方向 ⇒ 重放跳过、不纠错也不报冲突。`extended_hours_order_lifecycle.py:110` 早已保留券商方向（`trd_side`），补录口没有消费。

### 1.2 修改（单文件 + 1 夹具）

`scripts/extended_hours_entry_executor.py`（+70 行）：

| 位置 | 变更 |
|---|---|
| :2979 `_normalize_reconcile_entry_side`（新） | BUY→LONG；SELL/SELL_SHORT→SHORT；BUY_BACK→冲突 `reconcile_side_not_entry:BUY_BACK`（平空回执非开仓）；未知/空→冲突 `reconcile_side_unknown:{s\|empty}`。**绝不默认 LONG** |
| :3073 补录循环 | 零成交检查之后归一方向；冲突→attempt 置 `reconcile_conflict`＋conflicts 留痕＋continue（不写库、不调交易口） |
| :3089/:3101 既有记录检查 | `SELECT id, direction`；方向不符→`reconcile_direction_mismatch:record=X,receipt=Y` 冲突，**不自动改旧账**、不重复入账 |
| :3131 | 新写显式 `side=side`；新写成功补落 attempt `opened`＋fill 审计态（与既有分支/正常路径同口径） |
| :4297 `_write_open_position` | 写库前校验 side ∈ {LONG, SHORT}，否则 `ValueError invalid_entry_side`（第二层防线） |

**身份核验不变（上游已有）**：remark=`ext_entry` 过滤＋账户维度查询＋当日过滤 ⇒ 此处 SELL 只可能是 EXT 开空委托（下单口开空=SELL，DEB-20260923 §4.3），不是把任意 SELL 当开空。只按确认成交量（`dealt_qty`）入账。STOP_PCT=-5 未动：@101 LONG SL 95.95（下方）/ SHORT SL 106.05（上方）。

夹具修正：`tests/test_extended_hours_order_execution.py` legacy 全扫描桩回执补 `trd_side:"BUY"`（真实券商回执必带方向；缺方向现在正确地判冲突）。

### 1.3 反例：修前复现 → 修后通过

- 修前：`/tmp/recheck_20261204/repro01_ext_short_backfill.py` — 卖空 7 股成交 3 股 @101 撤余量（CANCELLED_PART, trd_side=SELL）→ 两表写 LONG、SL 95.95，`bug_reproduced=true`。
- 修后：`/tmp/recheck_20261204/repro01_postfix_verify.py` → **ALL_PASS=true**（6 例：空头部分成交 3 股 SHORT/SL 106.05 两表＋meta、多头对照 95.95、零成交不建仓、重放幂等、未知方向冲突、既有错向冲突不改写）。

### 1.4 回归测试与实跑计数

新增 `tests/test_ext_entry_reconcile_direction.py`（**14 例**，桩回执＋临时 SQLite，自包含夹具）：空头部分成交 SL 上方 / 多头 SL 下方 / SELL_SHORT 归一 / 零成交 / 重放幂等 / 未知方向×2 冲突 / BUY_BACK 冲突 / 既有错向不改写 / 既有同向 SHORT 幂等跳过 / 非法 side×3 拒写 / legacy 无 today 路径传方向。

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_ext_entry_reconcile_direction.py tests/test_extended_hours_order_execution.py \
  tests/test_ext_entry_short_arm.py tests/test_ext_entry_research_arm.py \
  tests/test_rfc194_prior_move_audit.py tests/risk/test_sim_entry_budget_wiring.py \
  tests/test_extended_hours_entry_executor.py -q
```

**161 passed / 9 failed**。9 红全部为**存量基线红**（干净 HEAD 经 `git stash push/pop` 逐字同失败，非本批引入）：

- order_execution：`test_entry_full_fill_writes_position_and_trade_record` / `test_entry_grade_controls_certainty_lock_metadata` / `test_entry_partial_fill_writes_actual_filled_quantity`
- short_arm：`test_default_long_path_still_buy` / `test_short_reuses_same_chain_with_sell` / `test_long_initial_sl_below_entry`
- research_arm：`test_execute_tags_audit_and_db_metadata` / `test_execute_strict_default_gate_mode`
- entry_executor：`test_snapshot_candidates_attaches_batch_quote_without_extra_request`

### 1.5 生效与未验证

- **生效**：`scripts/` 由 cron 每 tick 新进程加载 ⇒ **下一 EXT tick 即生效，无需重启**。
- **未验证**：生产存量订单对账（订单 ID/账户/方向/数量/止损）须**另行生产只读授权**，只输出差异不自动处理；自然 tick 观察未做；未发现生产反手下单证据，本批也未证明生产曾发生错账。

## 2. 首批 B｜DA 零购买力 fail-close（潜在 P0）

### 2.1 根因（两层，缺一修不干净）

1. `app/risk/capital_safety.py` #187 后已正确区分「已刷新零购买力→0」，但**只返回 float**；`execution_flow.load_budget_and_guardrails` 见 `budget_limit<=0` 一律按权益×80% 回填 ⇒ **已确认耗尽被改写成 $80k 正预算**（$100k 权益/零 bp，$6k 候选过本地预检）。
2. `auto_execute_flow.py` 下游闸 `_bp_limit > 0 and (...) > _bp_limit` ⇒ **零预算静默跳过比较**。只删回填不修此条件，零值仍直接放行。

### 2.2 修改（3 文件，复用现有账户预算与风控入口，不另造闸）

| 文件:位置 | 变更 |
|---|---|
| `app/risk/capital_safety.py:555/:572` | 本体迁 `get_auto_budget_status()`（结构化 SSOT）：`{status: ok\|exhausted\|bootstrap\|unknown, budget, buying_power(原始), refreshed}`。**exhausted**=已刷新且 bp≤0（真实耗尽）；**bootstrap**=从未刷新＋equity>0（#187 既有估算契约不变）；**unknown**=从未刷新无权益/计算异常。float 版=薄包装取 budget 字段，逻辑/日志等价，legacy 消费方（`order_executor.py:3763`）契约不变 |
| `app/playbook/pipeline_parts/execution_flow.py:39–70` | 优先读结构化状态；**exhausted→本轮早退** `reason="broker_buying_power_exhausted"`（executed=0，detail 带 bp/refreshed），**不用权益回填**；unknown 保持既有 equity×80% fallback 契约；bootstrap/ok 不回填。兼容旧 float-only 桩（0→unknown） |
| `app/playbook/pipeline_parts/auto_execute_flow.py:1920` | 第二层防线：`_bp_limit <= 0 or (...) > _bp_limit` **fail-close**（原 `>0 and`）；`skipped_bp_cap` 审计口径不变；:490 接线在候选循环前消费早退 |

**刻意不改（设计注记）**：`sim_entry_preflight`（`sim_entry_budget.py:465`）仍 BP-blind——快照 `power` 缺失时默认 0.0（`futu_accounting._direct_account:71`），该层无法区分真零与缺数据，强改会误杀；它位于上述两道闸**下游**（DA auto 调用点 `playbook_service.py:2119` 已被本轮早退覆盖；EXT executor:4521 另有自己的闸；web_dashboard 手动路径不在本批范围）。`mom_budget_reject_reason`（`pilot_policy.py:467`）的零跳过同理被 :1920 continue 保护。**不伪造券商购买力**；退出/撤单/对账链路零触碰。

### 2.3 反例：修前复现 → 修后通过

`/tmp/recheck_20261204/repro02_da_zero_bp.py`：修前 Part B `bug_reproduced=true`（$100k 权益/零 bp→$80k 预算）；修后 **false**，早退 `{"executed":0, "reason":"broker_buying_power_exhausted", "detail":"buying_power=0.0, refreshed=True, status=exhausted"}`。Part C preflight BP-blind 维持（预期，见设计注记）；Part D 旧 `_bp_limit>0` 守卫行已消失。

### 2.4 回归测试与实跑计数

新增 `tests/playbook/test_zero_buying_power_fail_close.py`（21 例）：A 状态单元（exhausted/负 bp/bootstrap/unknown/ok/异常/帽 fallback 不变/float 契约 parity×4）；B 装配层（exhausted 早退不回填/unknown 保持 fallback/bootstrap 估算/正 bp 通过/legacy float 桩/异常不崩×2）；C **ast 抽取生产守卫表达式**真值表（零/负 fail-close）；D 行为级——真实 `run_playbook_auto_execute` DI 注入耗尽资金 ⇒ **execute_instruction 调用次数=0**。

```bash
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/playbook/test_zero_buying_power_fail_close.py tests/playbook/test_daily_guardrail_db_contract.py \
  tests/playbook/test_entry_revalidation.py tests/test_auto_execute_open_floor.py \
  tests/test_entry_confirm_gate.py tests/risk/test_capital_safety_state_contracts.py \
  tests/risk/test_r1_r5_entry_gate_contracts.py tests/risk/test_x2_equity_failclose_contracts.py \
  tests/test_position_sizer_default_parity.py tests/playbook/test_risk_scale_wiring.py -q
# 386 passed / 2 failed（= 新 21 全绿 + 回归面 365P/2F）
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python -m pytest tests/playbook/test_offline_full_chain.py -q
# 16 passed / 2 failed
```

4 红全部**存量基线红**（stash 验证干净 HEAD 同失败）：`r1_r5::TestR1SymbolLock::test_same_symbol_concurrent_only_one_passes`、`risk_scale_wiring::test_drawdown_alone_can_reach_liquidate`；offline_full_chain 两红为 handoff 已登记的 `trigger_context: query_failed` 离线夹具红（`test_eligible_rows_reach_sim_broker` / `test_execute_gate_consumes_screening_snapshot`）。

### 2.5 生效与未验证

- **生效**：`app/` 由常驻服务 import ⇒ **本批未重启，B 在生产尚未生效**。生效须另批走 `systemctl restart ftseek-us`＋启动冒烟＋重启前核（在途出场 SQL＋git status）。→ **12-04 17:58 已按此流程重启激活**（前核双过＋冒烟 8/8；followup DEB §5.1）。
- **未验证**：自然交易日观察；真实券商零购买力场景（隔离样例不代表券商接受/成交行为）；全仓 pytest（现役队列登记的全仓验证债，本批未跑）。

## 3. 回滚

- 无数据迁移、无 config/env/cron/注册表改动。回滚 = `git checkout -- scripts/extended_hours_entry_executor.py app/risk/capital_safety.py app/playbook/pipeline_parts/execution_flow.py app/playbook/pipeline_parts/auto_execute_flow.py tests/test_extended_hours_order_execution.py` ＋ 删除 2 个新测试文件。
- A 回滚后下一 EXT tick 即回旧行为；B 本批未生效，回滚无生产影响。改动前差异备份：`/tmp/batchA_tracked_backup.patch`、`/tmp/batchB_tracked_backup.patch`（可 `git apply` 重放）。
- 两批可**独立回滚**（A 只碰 scripts/＋其测试；B 只碰 app/ 三文件＋其测试）。

## 4. 后续批次（仅复核＋计划，未实施，须逐批另批）

| 顺序 | 项目 | 锚点与验收（执行单原文口径） |
|---|---|---|
| 1 | DA 暂缓后沿用旧股数 | `auto_execute_flow.py:1104/:1294` 附近暂缓重试路径按最终价格/止损/账户水位/市场状态统一重算，不在旧股数上重复乘系数；夹具 60→38 股；保留显式人工股数语义 |
| 2 | DA 未发单崩溃锁户＋SUBMIT_FAILED 终态 | `playbook_service.py:2127`、`position_sync.py:1026`；区分「可证明未发出」vs「可能已发出」持久状态，SDK 调用边界断点注入；不因超时/空查询解锁；SUBMIT_FAILED 纳入终态集合 |
| 3 | 退出报价/日 K/日历 | `pipeline.py:3610` 重复/倒退时间戳不续期（先对照价格型退出，不影响强制退出与恢复）；`futu_lv3_provider.py:62` 半截日 K 不跨日变昨收；`holiday_calendar.py:293`＋`market_hours.py:230` 日历修订撤销旧开市日、截断回包不误删、12-24 冷启动、半日市 12:59/13:00、ET/UTC 同刻一致 |
| 4 | 修判分不调策略 | RFC-220：样本日期边界锁定、缺费不填零、独立交易日/财报对照门、决策时盘口重建成本、点差只扣一次；RFC-209：真实入场顺序排名、未平早单日期单列待结、12-28 死线不动；保本减半仅设计（不事后挑仓/不读平仓后报价）；多腿按实际成交订单分别估费 |

**策略口径不变**：DA 继续 SIM 基线；自然 11 月连毛收益都负，不靠费用/降频/改止损宣称转正；EXT 是唯一优先验证的新收益来源，未证明盈利；RFC-220 冻结样本/成本后 30bps/日聚类/跨月/对照门槛不动；不因历史模拟收益或描述性 PASS 放大/续窗/转实盘。

## 5. 凭据

- 起点 HEAD `9b1ae9d5`（审计基点 `677f90b80d3e`）；改动面 = 4 生产文件＋1 夹具修正＋2 新测试文件＋本 DEB＋handoff 条；`git diff --check -- app/ scripts/ tests/` 净；py_compile 7 文件过。
- 实跑：A 目标面 **161P/9F**（9 存量红）；B 新测试＋回归面 **386P/2F**（2 存量红）；offline_full_chain **16P/2F**（2 存量红）；修后反例 repro01 ALL_PASS=true / repro02 Part B false。
- 隔离产物：`/tmp/recheck_20261204/repro01*.py`、`repro02*.py/json`、`repro04_05_06*`、`repro07_10_16*`、`repro12*`、`repro15*`、`repro17*`（后五组为后续批次取证，本批未据此改码）。
- **未 commit/push、未重启、未下单、未写生产库**；隔离验证≠生产验收，目标回归≠全仓通过。

**最后更新：2026-12-04。**
