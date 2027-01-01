# RFC-236 · 巡检整改批：capital_state_history 统一收盘快照 + 订正限流推广 + 默认值对齐 + 配置清理（2027-01-01）

## 状态

- [x] **已实施**（用户裁「按建议执行优化」，对应 2027-01-01 巡检报告建议 1–4；建议 5 orphan 键清理不在本批）
- 类型: 报告取数正确性 + 推送节流 + 降级默认值对齐 + 配置清理。
  **零交易阈值/SL/TP/仓位/风控规则变更**；`daily_review` 输出数字口径改变（当日资金快照由
  「生成时刻实时值」改为「ET 收盘快照」，与周报同口径）。
- 回滚: `git revert` 本提交即可（无 DB schema、无开关）；回滚后日报历史日重新生成会回到
  `unavailable`、复盘资金轨迹回到 0/1 点、月报/日报无订正限流、3 处默认值回到 fail-open。
- 前置: RFC-235（周报收盘快照 + 订正限流）已于 2027-01-01 落地并完成实弹验收。

## 1. 变更清单

| # | 文件 | 改动 |
|---|---|---|
| A | **新增** `app/review/capital_snapshots.py` | 共享 SSOT：`close_snapshots(query, start, end)`（每个 ET 交易日 `[00:00 ET, 收盘+2min]` 最后一条 `capital_state_history`，含假日/半日市日历）、`latest_close_snapshot_on_or_before(query, date, lookback_days=21)`（as-of）。`weekly_review._weekly_close_snapshots` 改为委托此模块（行为不变） |
| B | `app/review/daily_review.py::_get_capital_state` | 原读 `capital_state`（单行）`LIMIT 10` 当序列用：当日取生成时刻实时值、历史日 as-of 回退永不命中。改走 `latest_close_snapshot_on_or_before`（收盘快照 / as-of 回溯） |
| C | `app/review/review_orchestrator.py::_build_capital_trajectory` | 原「最近 14 次记录」查单行表 → 当日 1 点、历史日 0 点。改走 `close_snapshots` 最近 14 个 ET 交易日收盘快照（30 自然日窗截尾） |
| D | `app/core/scheduler_triggers.py` | 周报限流逻辑抽为通用 `_review_correction_block_reason(receipt, max_corrections, cooldown)`（默认 `_REVIEW_MAX_CORRECTIONS=3`、`_REVIEW_CORRECTION_COOLDOWN=30min`，周报旧常量名保留兼容）；**月报/日报**接入同一限流（`cap` 只告警不推 + 内存置当前 sha；`cooldown` 暂缓下轮重试）；`_daily_review_mark_sent`/`_monthly_review_mark_sent` 回执新增 `correction_count`（仅内容 sha 变化时 +1） |
| E | 默认值对齐 yaml（降级路径，零现行行为变更） | ①`app/playbook/entry_routing.py::chase_cap_enforce_enabled` 默认 False→True（yaml `playbook.chase_cap_enforce_enabled: true`，原 fail-open 会静默丢保护门）②`app/risk/position_exit_monitor.py` `strict_owner_validation` 默认 False→True（yaml true）③`app/core/scheduler_core.py` `news_v2.enabled` 默认 True→False 且读取异常保持 retired=True（yaml false，DEB-20260731 C2 已退役） |
| F | `config/unified_config.yaml` 清理 | ①删除 YAML 重复键 `futu_channels.iv_collect_enabled` 第二处（:3825，两处同为 false；YAML 后写静默覆盖先写）②删除死键 `COST_MODEL.commission_per_share: 0.0`（`app/decision/cost_model.py:61` 已注 A2 删除；真实费模读 `broker.futu_us.commission_per_share: 0.01`） |
| G | 测试 | 新增 `tests/test_capital_close_snapshots.py`、`tests/test_review_correction_guards.py`；`tests/test_chase_cap_enforce.py` 源级默认断言与说明随 yaml 对齐更新；`tests/test_push_report_versioning.py` 两处既有日程用例把冷却置 0（限流另有用例），保持原「内容变才订正」时序断言 |

## 2. 实测证据（修复前后，真 DB `data/ftseek_us.db`）

| 探针 | 修复前 | 修复后 |
|---|---|---|
| `DailyReviewGenerator()._get_capital_state('2026-12-30')` | `{'note':'No capital state as-of 2026-12-30','data_available':False,'unavailable':True}` | `current_equity=97003.0`（12-30 ET 收盘快照 97003.239） |
| `_get_capital_state('2026-12-31')` | 97,024.0（生成时刻实时值；收盘快照 97021.48） | 97021.0 |
| `_get_capital_state('2026-12-24')` | `unavailable` | 96869.0（12-24 半日市收盘 13:00 快照） |
| `RichContextBuilder()._build_capital_trajectory('2026-12-30')` | `n=0` | `n=14`，末三点 12-28 96798.655 / 12-29 96867.525 / 12-30 97003.239 |
| `_build_capital_trajectory('2026-12-31')` | `n=1`（实时值 97023.682） | `n=14`，末点 12-31 收盘 97021.48 |
| 周报内容 hash (`2026-12-28~2027-01-01`) | 1162ecf364ea（已推回执） | 1162ecf364ea（**不变** → 重启后无新订正版） |
| `chase_cap_enforce_enabled()` | yaml=true 但默认/异常分支 False | 默认/异常分支 True；探针 `fn True` |
| `unified_config.yaml` 重复键扫描 | 1 处 `iv_collect_enabled` | 0 处 |

## 3. 验证

- `pytest tests/test_capital_close_snapshots.py tests/test_review_correction_guards.py tests/test_weekly_review_capital_curve.py tests/test_weekly_review_schedule.py tests/test_chase_cap_enforce.py tests/test_push_report_versioning.py tests/test_push_noise_reduction.py -q` → **70 passed**
- `pytest tests/test_daily_review.py tests/review tests/test_review_notification_deb20261217.py tests/test_push_governance_20261018.py tests/test_push_content_cleanup_20261228.py tests/test_rfc078_live_weekly_review.py tests/test_rfc080_weekly_arms.py tests/test_config_container.py -q` → **804 passed, 1 skipped**
- `pytest tests/test_exit_monitor_atr_dedup.py -q` → **5 passed**
- `pyflakes`（改动文件）无新增告警（其余为既有 f-string/未用变量类）。

## 4. 未做 / 边界

- 61 个 orphan 配置键（`data/config_key_census_latest.json` 12-27）清理不在本批 — 需按普查逐条核对仓外 Hermes 消费者后再动。
- 其余 22 处代码默认值 vs yaml 布尔不一致（方向多为 fail-closed，如 `playbook.enabled` 默认 False/yaml True）未动 — 仅降级路径差异，留档登记。
- 日报已存 JSON 不回改（历史报告保持当时快照）；新生成的日报起使用收盘口径。
- 历史日 as-of 回溯窗口 21 天（`capital_state_history` 保留 20,000 行 ≈28 天）；更早日期仍返回 `unavailable`（旧行为一致）。

## 5. 部署回执

- 提交: `d047c2598`（分支 `fix/20261225-source-quality-observability`，已推送 origin）。共享脏树文件 `config/unified_config.yaml` 仅以 `git hash-object` + `update-index --cacheinfo` 提交本 RFC 的两处清理 hunk（工作区并行未提交的 D0 canary hunk 未被卷入）。
- 上线: 服务进程于 **2027-01-01 10:29:18 CST** 启动（MainPID 2874093）；本 RFC 代码文件 mtime 10:24:55–10:27:15 均早于该启动时刻，`git diff HEAD` 对 14 个文件为 0（yaml 剩并行 D0 hunk）⇒ 运行中进程加载的代码与本提交一致。该次重启由并行 D0 canary 批触发，未再额外重启以免打断。
- 重启前核对: `data/ftseek_us.db` `open_positions=4`、`trade_records=1467`；`data/weekly_review_push_state.json` mtime 仍为 08:59:52（无新增推送）。
- 启动后: 日志 0 ERROR / 0 Traceback；`[周报]` 无新投递（内容 sha 仍 = 回执 1162ecf364ea）；运行探针 `DailyReviewGenerator()._get_capital_state('2026-12-30')` → 97003.0、`_build_capital_trajectory('2026-12-31')` → 14 点。

## 6. 共享 skill 台账

- 2027-01-01 更新 `~/.hermes/skills/devops/ftseek-push-governance/SKILL.md`：新增「同族已修复 (RFC-236)」节（共享 SSOT、限流通用化、默认值对齐、配置清理与实测），并把原「已知同族未修」缩为剩余 orphan 键与 fail-closed 差异。
