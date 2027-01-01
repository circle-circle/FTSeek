# RFC-235 · 周报重复订正版根因修复：资金曲线改收盘快照 + 订正版限流（2027-01-01）

## 状态

- [x] **已实施**（2027-01-01，用户裁「请从根源和合理角度进行修复」）
- 类型: 报告取数正确性 + 推送节流（**零交易行为变更**：不改入场/退出/仓位/风控/DB schema；
  不改 `report_content_sha256` 的排除时间逻辑，不拆版本/去重机制）
- 回滚: `git revert` 本提交即可（无配置开关、无 DB 变更）；回滚后周报会恢复每 tick 一条订正版（旧行为）
- 证人: `tests/test_weekly_review_capital_curve.py`、`tests/test_weekly_review_schedule.py`

## 一句话

周报刷屏的根因不是去重/重试，而是**周报正文取了一个每 tick 被覆盖的实时净值**
（`capital_state` 是当前态单行 UPSERT）：期初=期末=最新净值（变动恒 $0.00 假数），
内容 hash 每 tick 变 → 每次都被判「内容更正」→ 每 5 分钟推一条【订正版】。
修法是**把取数改到 `capital_state_history` 的「每个 ET 交易日收盘快照」**（真值 + 收盘后冻结），
再加一道**订正版限流**（同周最多 3 次、间隔 ≥30 分钟）兜底。

## 1. 病灶与证据（2027-01-01 只读取证）

| 项 | 实测 |
|---|---|
| 刷屏规模 | `[周报] 复盘已确认投递：2026-12-28 至 2027-01-01 / <sha>` 05:35→08:03 CST 共 **21 次**，14 个不同 sha，间隔 ≈5 分钟（= 调度 tick） |
| 变动字段 | 多版正文只差「💰 账户快照」的期初/期末（96,7xx → 97,0xx 循环），sha 随 `round(equity,0)` 在几个值间来回跳 |
| 源表语义 | `capital_state` **只有 1 行**（`INSERT OR REPLACE`，trade_env 唯一索引）；`capital_state_history` 才是时间序列（~1000 行/日，15 分钟 44 个不同净值） |
| 旧 SQL | `WHERE date(last_update) BETWEEN week_start AND week_end ORDER BY last_update DESC` → 恒 1 行 → `start_equity == end_equity == 最新净值` ⇒ `weekly_pnl` 恒 0，且随每 tick 覆盖而变 |
| 日界错位 | `last_update` 是 CST naive，`date()` 按 CST 切日，与 ET 交易日相差 13h（冬令时） |
| 上周同类 | 12-21~25 周也推了 4 次（12-25 首推 + 12-29/12-30/12-31 三条订正，属下一周数据回填带来的真实/伪混合变更） |

为什么「去重失效」是误判：`_weekly_review_already_sent(week_end, sha)` 只比 sha，**不等 = 主动订正**；
`_push_review_text` 的 `dedup_key` 带 `content_sha[:16]` ⇒ 每个新版本都是新 key，60s 去重本来就不该拦版本变化。
机制是对的，坏的是正文里的实时值。

## 2. 变更内容

| # | 文件 | 改什么 | 不改什么 |
|---|---|---|---|
| A | `app/review/weekly_review.py` | `_get_weekly_capital_curve` 改读 `capital_state_history`；新增 `_weekly_close_snapshots`：按 **ET 交易日历**（剔除周末/假日，半日市取 13:00 ET 收盘）逐日取「收盘时刻」快照（收盘 + 2 分钟容差内的最后一条），组成 `daily_points`；`max_drawdown_pct` 由 `max()` 改 `min()`（`drawdown_pct` 为负值，原实现标「最大回撤」实取最浅回撤） | 返回结构/字段名不变（`start_equity/end_equity/weekly_pnl/weekly_return_pct/max_drawdown_pct/daily_points`）；`_format_weekly_review` 不动；无历史数据仍回落 `{'note': ...}` |
| B | `app/core/scheduler_triggers.py` | 回执新增 `correction_count`（仅内容变化时 +1，`_weekly_review_mark_sent` 自增）；新增 `_weekly_review_correction_block_reason`：同 `week_end` 订正 ≥3 次永久只告警不推（`cap`），距上次推送 <30 分钟暂缓并下一 tick 重试（`cooldown`）；首次投递不受限 | `report_content_sha256` 排除生成时间的逻辑不动；`_weekly_review_already_sent` 对照/legacy 回执采用语义不动；版本化标题/【订正版】文案不动；PushHub dedup 不动 |
| C | 测试 | 新增 `tests/test_weekly_review_capital_curve.py`（ET 日界/盘后漂移忽略/半日市/假日/容差边界/无数据回落）；`tests/test_weekly_review_schedule.py` 追加限流与回执计数用例 | 既有周报调度测试原样通过 |

### 关键口径（.data 实证）

- 收盘回写时间：快照 tick 在 **16:00:10~16:00:26 ET** 才落盘（收盘后数秒），下一 tick 约 5 分钟后且价格已转盘后漂移
  （12-29 16:00:25 = 96,798.655 → 16:05:31 = 96,797.365）。故容差取 2 分钟：覆盖收盘回写，不吃盘后价。
- 本周期初/期末（修后真值）：12-28 收盘 96,799 → 12-31 收盘 97,021，`weekly_pnl +222.82 (+0.23%)`，
  最大回撤 `-3.20%`（原 `max()` 取到 -2.98%）。
- `capital_state_history` 保留上限 `CAPITAL_STATE_HISTORY_RETENTION = 20_000`（≈28 天），周报窗口（当周/上一周）内足够；
  更早的历史周重生成会回落 `note`（既有行为）。

## 3. 验证

- `pytest tests/test_weekly_review_capital_curve.py tests/test_weekly_review_schedule.py tests/test_push_report_versioning.py tests/test_push_noise_reduction.py -q` → **38 passed**
- `pytest tests/test_push_governance_20261018.py tests/test_push_content_cleanup_20261228.py tests/test_rfc078_live_weekly_review.py tests/test_rfc080_weekly_arms.py tests/review/test_weekly_net_basis.py tests/review/test_dead_review_patterns.py -q` → **75 passed**
- `pytest tests/test_daily_review.py tests/test_review_notification_deb20261217.py tests/review -q` → **711 passed, 1 skipped**
- 实弹只读复算（真 DB）：`generate_weekly_review('2026-12-28','2027-01-01')` → 期初 96,799 / 期末 97,021 / +222.82；
  连续两次采样（间隔 200s）内容 sha 恒为 `1162ecf364ea…`，同时段 `capital_state.current_equity` 从 97,025.304 →
  97,022.82（实时值仍在动）⇒ **hash 稳定性已实证**。
- 部署后下一 scheduler tick 会自动推 **1 条**订正版（旧版快照是 $0.00 假值，属真实订正），随后应长期静默。

## 4. 未做 / 边界

- 不改日报 `daily_review._get_capital_state`（仍读 `capital_state` 当前态；日报一天只生成一次、落盘后再推，当前无刷屏路径）。
- 不改月报/其他报告面；不新增 DB 字段或表；不改任何交易阈值/配置。
- 订正版上限后的内容变更不再推送（只 `WARNING` 日志），需人工看日志处理——这是为了给刷屏设硬上界。

## 5. 部署回执（2027-01-01 09:06 CST）

- **提交**: `3a996d83f`（分支 `fix/20261225-source-quality-observability`，已 push origin）。
- **重启前置核验**: `open_positions=4 / trade_records=1467`；工作区其余未提交文件 mtime 全部早于上次启动
  2026-12-31 21:48:06（= 已载入当前进程的同一份 WIP），本次重启**未新增载入他人 WIP**（相对上一进程仅本次 2 个 app 文件变化）。
- **重启**: `systemctl restart ftseek-us`，MainPID `2805601 → 2862279`，08:29:32 CST `active`；
  启动日志无 Traceback/ERROR；`open_positions=4 / trade_records=1467` 不变。
- **首个 tick**（08:29:48）: 新码生效，算出新内容 `1162ecf364ea`（与只读复算一致），距上次推送 1.6 分钟 → 命中 `cooldown` 暂缓。
- **冷却到期后的第一个 tick**（08:59:52）: 推送 **1 条**【订正版】`1162ecf364ea`（钉钉 `send_text 成功`）；
  回执 `{"content_sha256":"1162ecf364ea…","supersedes_sha256":"6a32ddea0b0f…","correction_count":1}`。
- **随后静默**: 09:04:52 tick 起同内容直接 `already_sent` 跳过，至 09:06 无新 `[周报] 复盘已确认投递`。

## 6. 共享 skill 编辑台账

- 修改 `~/.hermes/skills/devops/ftseek-push-governance/SKILL.md`：把「修复形状」改写为「已落地修复 (RFC-235)」，
  记录收盘+2min 容差依据、`to_cst` 换算与上界 `.999999` 写法、`correction_count` 回执字段、
  冷却分支**不得**更新内存 sha 缓存（否则到期不重试）、history 2 万行保留上限。
  依据本 RFC；不接受把取数改回 `capital_state` 或去掉收盘冻结的改法。

