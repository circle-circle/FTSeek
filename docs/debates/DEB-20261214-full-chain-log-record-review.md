# 议题：全链路日志与记录只读复核（2026-12-14 周一 CST 午间 / ET 周日晚）——是否合理正常

## 状态

- [ ] 进行中
- [x] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

> 用户令：「请检查全链路的相关日志和记录，是否合理正常」。**本轮是只读复核**：未改 code/config/env/cron/DB/Hermes job，未重启、未推送、未下单、未 commit。
> 本文的「建议」不是实施授权；任何修复须另批（一次一变量＋影子先行＋用户裁）。

## §0 结论（一句话）

**在「ET 周日晚／CST 周一午间」这个时点口径下，全链路整体合理正常**：服务活、账实一致、退出链无在途、周末静默与调度日历相符、备份与告警载体有回执、周报诚实披露缺口。

但**「正常」不等于「无欠账」**。本轮把发现分成四类，不混算：

| 类别 | 数量 | 性质 |
|---|---|---|
| **新发现**（本轮首次实证/静态确认） | 6（N1–N6，2×P1 / 4×P2） | 观测与治理缺口为主，**未发现新的交易安全 P0** |
| **已知存量/待裁**（不是新故障） | 5（K1–K5） | 日K额度饥饿 F3/RFC-226、D1 停更、不变量 51 处、Hermes 2 条未 ACK、GC/内存 |
| **文档文本陈旧**（读数已变，文本未跟） | 5（S1–S5） | MainPID / 未 push / pipeline 行数 / 「每日」口径 / 备份注释 |
| **未到期**（不得写成失败） | 3（V1–V3） | 12-14 周一 RTH 性能验收窗、fee_gate 观察期今日到期、cf/EOD 下一自然 tick |

最需要用户知道的一条：**日K额度饥饿已经不只是「慢」，它开始吃掉证据供给**——财报全量路径影子连续 4 个 ET 日零记录（N2），而看板把它误报成「生产者停摆，查 cron」。

## §1 审查边界与时间口径

- 基线：`HEAD=1708ad116`，本地 `main` == `origin/main`（`git rev-list --left-right --count origin/main...main` → `0 0`）。
- 服务：`MainPID=752511`、`ActiveState=active/running`、`NRestarts=0`、`ExecMainStartTimestamp=Sun 2026-12-13 09:09:18 CST`、`MemoryCurrent≈87MB`、`TasksCurrent=30`。本轮未重启。
- **时间口径（关键）**：CST 2026-12-14 12:0x（周一）= **ET 2026-12-13 23:0x（周日晚）**。ET 最近一个 RTH 是 **12-11 周五**（CST 12-11 22:30→12-12 05:00）。因此：
  - 采样/结算类 cron 多为 `2-6`（CST 周二–周六 = ET 周一–周五），**12-13/12-14 无产物属正常**，不是失败；
  - handoff 现役队列的「**12-14 周一 RTH 性能验收窗**」= ET 周一 09:30 = **CST 22:30，尚未到达**。
- 日志轮转口径：每日约 03:28–03:49 CST 轮转，`logs/xxx.log-YYYYMMDD` 装**前一日**内容（部分 `.gz`）。当前 `.log` 为空多为周末未跑，**不是日志丢失**。
- 只读手法：`sqlite3.connect("file:data/xxx.db?mode=ro", uri=True)`；日志 `zcat -f`；未调用任何行情/券商 API（避免消耗额度或产生副作用），未跑生产 execute。
- 未验证面见 §9。本文所有「正常」判定都限定在**本机此刻可见的日志/产物/DB**，不外推为经济效果或全仓安全认证。

## §2 判定为合理正常的部分（逐项可核）

| 面 | 实测 | 判读 |
|---|---|---|
| 服务存活 | MainPID 752511 / active / NRestarts=0 / 启动 12-13 09:09:18 CST | 正常；重启来源见 §4 N1 |
| 主日志周末静默 | `logs/ftseek_us.log` 自 12-13 09:09 起**非 `[GC]` 行 = 0**；对照上周末 `ftseek_us.log-20261207.gz` 非 GC 行同为 0 | 周末静默是常态，不是卡死 |
| journal 无条目 | unit 用 `StandardOutput/StandardError=append:logs/ftseek_us.log`；`journalctl -u ftseek-us` = No entries | **设计如此**，不是日志断链 |
| 启动冒烟（只读复跑） | `PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py` → 8 项内容断言全 ✓，rc=2 来自「最近启动段过旧」守卫 | 内容健康；rc=2 属设计（见 N1） |
| SIM 账实 | `data/ftseek_us.db` 唯一未平仓 **id=2003 US.AAPL LONG 7 @352.91**，entry `2026-12-09T08:17:23-05:00`，`PLAYBOOK_SIM/simulate`；`open_positions` 同标的 size=7、SL 335.26 | 与 handoff 一致 |
| LIVE 账实 | `data/ftseek_us_live.db` 未平仓 trade_records **0 行**；`open_positions` 仅 1 行 US.MU（size=0 僵尸，见 N4） | 自动臂无实盘仓 |
| 退出链 | `data/exit_ledger.db` 的 `exit_intents`/`exit_legs` **均 0 行**；`exit_intent_reaper.log` 每 5min「未检出账实不符」；`extended_hours_exit_cron.log` 每分钟 `ok:true … skip:outside_extended_hours` | 无在途出场、无孤儿意图 |
| 手动 REAL 仓（券商快照层） | `live_position_snapshots` 最新 `synced_at=2026-12-13T23:40:04Z`（≈CST 12-14 07:40，4.4h 新鲜）：HK.02513 500 股 −55.96%、HK.00100 200 −27.92%、HK.00700 200 −14.04%、**US.MU 10 股 −21.05%（−$2,017.5）** | 快照新鲜；决策权归用户 |
| 周报诚实度 | `live_weekly_review.log`（今日 07:40，cron `40 7 * * 1`）三态不伪装空；已知缺口逐条登记（MU 券商有仓台账无在仓行、2 笔 `exit_price=0` 孤儿=PERMANENT_GAP_NO_BACKFILL、HK 无决策级台账）；实测 live 台账 17 行、`exit_price=0` 恰 2 行（id=8 NVDA / id=12 AAPL） | **披露与实测逐条相符** |
| 周末仍在跑的采集 | `us_overnight_shadow` 写 `data/shadow/us_overnight/2026-12-13.jsonl`（`market_structure=exchange_overnight`，含只读持仓 AAPL,MU）；`playbook_event_risk/latest.json`（12-14 11:52）4/30 pairs∧2/10 ET 日 NO_CHANGE；`ext_event_risk/live/latest.json`（12:00）AAPL NO_CHANGE、`orders_placed=0` | record-only 边界未破 |
| 事件流采集/保留 | `event_stream_ingest` 三源 status=OK，非关键窗 `cadence_skip interval=20m`；`event_stream_retention` 12-14 02:40 nulled=187 行/14.06MB；周日 `--vacuum` 实测 768MB→150MB（freed 589.3MB） | 保留窗与还盘均按裁决执行 |
| 备份 | `db_backup` 12-14 03:00 完成 191M（逐库 ✅）；`git_backup` 03:30 分支＋运行态快照推送成功（`6c47bdf51`），含 Hermes cron 定义/DA skill/判据基线 | 异机容灾在跑（容量风险见 N5） |
| 告警载体 | Hermes 43 jobs/30 enabled；4 个 error_alert 窗 job 均 enabled、`last_status=ok`，`executions.db` 最新回执 completed 且 `delivery_outcome=suppressed`（健康集）；系统 crontab fallback `:04/:19/:34/:49` 与之对齐 | 新 fallback 静默 = 健康，不是没跑 |
| 推送通道 | `data/push_health_state.json` dingtalk `last_business_ok` ≈ 今日 07:40 CST；`push_failures.jsonl` 末条 2026-10-06；无 `critical_alerts.flag` 残留 | 通道近期有成功业务送达 |
| 其它守卫 | `healthcheck.log` 每 10min ✅；`liveness_probe` 非交易日 SKIP＋earnings_guard_feed OK；`skill_carrier_tests` 今日 11:02 **166 passed/1 skipped**；`shadow_registry_views.py` → **133 items / 30 candidates**（与 handoff 一致） | 一致 |
| 既存红已转绿 | `app/playbook/pipeline.py` **3676 ≤ 3700**；`pytest tests/test_pipeline_size_ratchet.py tests/test_daily_kline_quota_breaker.py tests/test_daily_kline_delta.py -q` → **14 passed** | handoff 的 3842>3700 已陈旧（S3） |

## §3 已知存量 / 待裁（**不是本轮新故障**，不得当新事故申报）

### K1 日K额度结构性饥饿（F3 / RFC-226 待裁）— 仍是最大欠账

末次自然 tick = ET 12-11 收盘后（CST 12-12 05:07–05:13）：

```
logs/refresh_daily_bars.log-20261213:
  完成: 刷新 30 | 已最新跳过 0 | 失败 374
  历史K线额度耗尽: 370 票被拦截 … 已用正股额度：300/300，期权额度：0/60
  非配额失败 4 票 (未知股票 NCSM/SKYT/WBD/WEAV)
logs/holdings_kline_refresh.log-20261213:
  status=PARTIAL fetched=7 stale_cache_fallback=13
  US.MU last_bar=2026-12-07（真实手动持仓，陈旧 4 个 ET 日）
  US.JD 11-25 / US.WMT 11-19 / US.NIO 12-01 / US.JPM 12-02 / US.QQQ last_bar=None
```

`data_freshness_watchdog` 末次（12-12 06:25）**D5 DEGRADED**：required stale 28 / replay 30/404 / quota 拦截 370。
**这是外部额度约束 + 已立案的取舍问题（RFC-226 r1 已修订待裁）**，不是链路坏了；但它现在有新的下游后果，见 N2。

### K2 D1 长期停更（cooldown 静默 ≠ 已告警）

`playbook_signal_context` created_at 停更 **32 天**（阈 21）、playbook 方向审计 STALE 775h；watchdog 明确打印 `[D5 cooldown] 状态与上次推送一致, 跳过` 与 `[cooldown] 告警内容与上次推送一致, 跳过`。
**口径提醒**：这是「状态未变 ⇒ 抑制重复推送」，**不能读成「今晚又告警了一次」**，也不能读成「已解决」。

### K3 不变量自检 51 处违反（末次 12-12 05:05）

`W7_chg_denominator_divergence×42`（已知存量，`chg_denominator_baseline.json` 登记）、`I4_mfe_recalc×4`、`W6_except_stack_grew×3`、`W1_kr2_cohort_broken×1`、`W1_oct_cohort_broken×1`。

- W6 三处增长：`app/pipeline/order_executor.py 56→57`、`app/risk/position_exit_monitor.py 24→25`、`app/risk/vix_monitor.py 3→4`（`data/invariant_check_latest.json`）。**已告警实证**：`logs/error_alert.log-20261213` 12-12 05:15:21 触发 `per_source={"invariant_check.log":1}` → 05:15:22「已推送」。故 W6 不是静默。
- W1 两项 BROKEN 属长期判据破（9 月 cohort），`w1_direct_push.suppressed_reason=「与上次已成功送达的 W1 键集相同」` ⇒ 持续态不每晚重推，属设计。

### K4 Hermes 2 条 `state=alerted` 未 ACK

`fcec2b6482b6`（`gap-rank-attribution-daily`，11-13 rc=1，该 job 现 `enabled=False`）与 `3584b6a5792b`（9-19 故意 carrier 失败探针）。属**历史挂账未清**，不影响现役 30 个 enabled job。

### K5 GC / 内存观测（P5 内存帽待裁）

`[GC]` 每 10min：gen0=66 次恒定（周末 idle 可解释，阈值已调 20000）、进程启动以来最长停顿 90ms；**RSS 106MB→83MB 而 VmSwap 126MB→147MB**（12-14 11:49→11:59）。合计量级 ~230MB，与 P5 待裁相关，**当前无 OOM/停顿异常**。

## §4 新发现（本轮首次落档，分级）

### N1【P1·观测/治理】G-02 自愈重启**不跑启动冒烟**，且**不落送达回执**

事实链：

```
logs/deploy_freshness.log-20261214 末行:
[20261213_090901] 🚨 部署断层自愈: 代码比进程新 3000s (最新 app/data/market_data_router.py)
                  → systemctl restart 成功 | ⚠️ 重启代价: trail_state/exit_cooldowns 内存态清零 (H-12) | G-02
此前每 10min: skip: stale_drift=3000s_outside_safe_window
```

- 机制本身**合规**：`scripts/deploy_freshness_check.py` 是 2026-09-05 审计 G-02 立案的守卫，安全窗 `SAFE_WINDOW_MIN=(9*60,12*60)` CST（**含周末**）、drift>120s、冷却 6h、用 `systemctl restart`。12-13 09:09 落在窗内 ⇒ **属设计动作，不是越权重启**。
- **缺口 1**：全文 `grep -n smoke scripts/deploy_freshness_check.py` **零命中** ⇒ 自愈重启后**没有跑启动冒烟**，与 AGENT.md 军规「重启必跑启动冒烟」不一致。本轮只读复跑冒烟：8 项内容断言 ✓，但脚本整体 rc=2（「最近启动段过旧」守卫）⇒ **重启当时的健康是事后补测的，不是当时验的**。
- **缺口 2**：`alert()` 调 `send_critical_sync(...)` 但**忽略返回值**，成功/失败都不落回执；`data/critical_alerts.flag` 不存在、`push_failures.jsonl` 末条 10-06 ⇒ **推断已送达，非实证**。
- **本次实际代价核过 = 0**：重启时刻无在途出场（exit_ledger 两表 0 行）、AAPL `trailing_stop_price=None` ⇒ H-12 的内存态清零当次无损失。**这是运气好，不是机制保证**。

### N2【P1·证据供给】财报全量路径影子连续 4 个 ET 日零记录，看板误归因为「生产者停摆」

```
logs/earnings_direction_path.log-2026121{0,1,2,3}:
  2026-12-08 事件 0 … 略过 36
  2026-12-09 事件 0 … 略过 50
  2026-12-10 事件 0 … 略过 46
  2026-12-11 事件 0 … 略过 26      ← 全部 "无日K"
data/earnings_direction_path_shadow.jsonl 最新写入 = Dec 8 04:20
logs/shadow_board.log-20261213（12-12 06:15 运行）:
  注册[eth_earnings_direction_path] READY_TO_EVALUATE n=2168/30
  ⚠️ 生产者停摆 … 4.1 天前 (>4d 阈) ⇒ 查对应 cron/写方
  [push-gate] 看板守卫告警: 生产者停摆 → [ok] 飞书已推送
```

- cron **活着**：`20 4 * * 2-6`（CST 04:20 = ET 15:20）未注释，12-12 04:20 有完整运行日志（26s、连接建立/关闭正常）。
- 零记录的原因是**每一只财报票都取不到日K**（略过原因逐条 `无日K`，如 IMPP/JOUT/LAKE/LEE/RH/SFIX/UEC/VRA…）。四日合计 158 条略过（当日+前一日双日窗，可能重复计同一事件，**不当独立事件数用**）。
- **根因高度疑似 K1 额度饥饿**：同一 ET 日 16:07 的 refresh 日志实证 `300/300` 额度耗尽；该影子的取数路径 `scripts/earnings_direction_path_shadow.py → rth_fade_shadow.day_bars → replay_ext_entry_sources._kline_cached → _kline` 走的正是 `request_history_kline`（消耗额度）。
- **为什么无法证实到票**：`scripts/replay_ext_entry_sources.py:253-255`
  ```python
  ret, kl, msg = ctx.request_history_kline(...)
  if ret != RET_OK or kl is None or len(kl) == 0:
      return []          # msg 被丢弃：额度耗尽 / 真无数据 / 未知股票 三者不可分
  ```
  ⇒ 「无日K」是**哑读数**。本轮**未调 API 逐票验证**（会消耗额度、且属副作用）。
- 影响：一个 `READY_TO_EVALUATE`（n=2168/30）的证据车道**事实上停止攒样**，而看板给出的处置指向「查 cron」＝**把值班人引向错误方向**；同时 n 停在旧值不会提示「样本已停长」。

### N3【P2·看板口径】已退役车道被报成「记录器停摆」，并保留「已达样本门待裁」叙事

`shadow_board` RTH fade 段：`⚠️ 记录器停摆: 最新入账 2026-10-21 (51 天前) — cron 的 scripts/rth_fade_shadow.py 未跑`，同段还写「已达样本门槛，待…三项裁决」。
但 crontab 第 328–329 行明确：**2026-10-23 用户裁 FAIL 退役、采集停、数据保留、重开=新预注册**，cron 已注释；注册面同步为 `KILLED n=0/30 ·已停采`。
⇒ 这是**假停摆告警 + 与 SSOT 冲突的陈旧叙事**（同看板①③车道已正确标 `⛔已退役`，说明是漏改一段）。

### N4【P2·棘轮基线陈旧】cutover 预检基线冻结在 10-04，P4 跃迁已 41 天且每日被 cooldown 吃掉

```
data/cutover/preflight_baseline.json: frozen_at=2026-10-04T00:27:52+08:00, P4="ok"
逐日产物扫描: P4 自 2026-11-03 起 warn，此后每日 warn（12-10…12-14 counts 恒 block=1 warn=5 ok=4）
logs/cutover_preflight.log（今日 06:38）: ⛔ 升级 P4: ok→warn … → 推送结果: cooldown_suppressed
```

- 与 12-13 逐探针比对：**状态无变化**（counts 完全相同）⇒ 今天的「升级」是**相对 10-04 老基线**，不是新劣化。
- P4 warn 的根因是 `live.open_positions` 的 **US.MU 僵尸行**：`size=0.0 / avg_entry_price=0.0 / updated_at=2026-11-02T21:18 / sync_status=pending_sync / last_sync_at=None`，而 `metadata_json` 里写的是 `qty=5 @558`，券商真值是 **10 股**。与周报披露的「MU 券商有仓、台账无在仓行」同源。
- `block=1` 是 **P1 毕业门 `ic_positive` 未过**（`ic_t3=-0.0055 n_t3=214`）⇒ **C2 红线：不得切换**，属设计红线不是故障。
- 治理缺口：**跃迁告警事实上不再送达**（每日 cooldown_suppressed），基线 71 天未人工重冻。要么人工 `--accept-baseline` 承认新常态，要么修僵尸行——**两者都须另批**（前者=改判据基线，后者=碰 REAL 台账）。

### N5【P2·容灾容量】异机 DB 快照逼近 GitHub 100MB 硬拒线，脚本注释已陈旧

```
logs/git_backup.log（12-14 03:30）:
  remote: warning: File data/backups/2026-12-14/event_stream.db is 84.98 MB (> 50.00 MB 建议上限)
  remote: warning: File data/backups/2026-12-14/ftseek_us.db   is 65.14 MB
实测备份体积: 12-04 72.7MB → 12-14 85.0MB（10 日 +12.3MB ≈ 1.23MB/日）
.git = 2.8G（size-pack 1.54GiB + loose 1.24GiB）；磁盘 41G/100G（43%）
scripts/git_backup_push.sh:49 注释仍写「单文件 18MB < GitHub 100MB 限制」
```

- 按当前增速**线性外推 ≈ 12-26 前后触 100MB**（**估计值，非承诺**；周日 vacuum、保留窗、事件量变化都会改变斜率）。触线后 push 被拒 ⇒ 异机 DB 备份断供。
- **不会静默**：`git_backup_push.sh` 对分支/快照推送失败都有 `notify_fail` 钉钉告警＋`exit 1`（直连 webhook 属存量旁路，非本轮新增）。所以是**可观测的未来断供**，不是隐性失效。
- 另一条口径事实：`db_backup.sh:35-38` 对备份副本**按设计剥掉 `raw_artifact` 再 VACUUM** ⇒ 异机恢复**不含事件原文**（这也是 161MB 活库 → 85MB 备份的原因）。恢复演练时须知道这一点。

### N6【P2·口径登记，非故障】日内回撤持久化自 9-10 无新行；文档分层描述与代码不一致

- `data/drawdown_state.db` 最新 `trade_date=2026-09-09`（末写 09-10 10:05），但 `-shm/-wal` 今日 12:10 仍在动 ⇒ **库在被读，只是没有新行**。
- 唯一写方：`app/pipeline/order_executor.py:5652 → record_trade_pnl(pnl, source="main")`，即**已冻结新仓的主管线**；Playbook（唯一下单管线）不喂它。
- Playbook 的日亏闸另有闩：`data/daily_loss_baseline.json` = `{"date":"2026-12-11","equity":95719.797,"latched":false,"ts":"2026-12-11T09:45:00-05:00"}`（= 最近一个 ET RTH，**不是停更**）；`_real.json` 不存在 = REAL 臂未武装，与 `ALLOW_REAL_TRADING=false` 一致。
- ⇒ 「人工下单闸读到的日内亏损恒 0」是**口径事实**（主管线无成交），应登记而不是当故障修。
- 文档级不一致：`docs/circuit-breaker-map.md:19` 把 `risk/drawdown_control.py` 标为「L4 仓位级 / 单仓回撤控制」，而代码头注与实现是**日内（账户级）回撤**。属地图描述漂移，建议随下次地图更新一并勘误。

## §5 文档文本陈旧（读数已变，文本未跟；本轮只在 handoff 同步，不改历史条目）

| # | 陈旧文本 | 实测 |
|---|---|---|
| S1 | handoff 多处「MainPID 708684 不变，未重启」 | **752511**，12-13 09:09:18 CST 由 G-02 自愈重启（非人为批次的重启） |
| S2 | 「cf6701c30＋04687451d 实存未 push」 | 本地 `main` == `origin/main` = **1708ad116**，`0 0` ⇒ 已 push |
| S3 | 「pipeline 3842>3700 既存红」 | **3676 ≤ 3700**，棘轮＋quota/sidecar **14 passed** |
| S4 | 队列文字「每日 06:39/08:30…」 | 实载 cron 多为 `2-6`（ET 工作日）⇒ 周末无产物属正常，**不是漏跑** |
| S5 | `git_backup_push.sh:49`「单文件 18MB」 | 实测 85.0MB / 65.1MB（N5） |

## §6 未到期 / 待观察（**不得写成失败**）

- **V1 12-14 周一 RTH 性能验收窗**（DEB-20261212-performance §13.5/§16.2）：ET 09:30 = **CST 22:30 才开始**。须同录 `quota_breaker_open/fallback/probe` ＋ `auto_execute` 长尾 ＋ 报价过龄数 ＋ 入场尝试/成交增量（不得只报等待减少），delta 跨进程写入后**先跑 §16.4 逐值核对**。前置已核：`.env.us` 无 `FUTU_DAILY_K_QUOTA_BREAKER`/`DAILY_KLINE_DELTA_SIDECAR`（缺省 ON），`data/cache/daily_kline_v1.json.delta/` 存在（mtime 12-12 21:09）。
- **V2 fee_gate 层 2 观察期今日（12-14）到期**：队列写的是「**观察期满再议代码退役**」⇒ 到期只产生「再议」动作，**不自动退役、不自动改注册表**。
- **V3 下一自然 tick**：error_alert fallback 下一健康/失鲜窗、EOD 下一复盘周期、cf ≈ **12-15 05:47 CST**。

## §7 建议（**全部待裁，本轮零实施**）

按「先可靠性、后成本；一次一变量」排序，每条都注明授权边界：

1. **N2 观测修复（最小、无行为变更）**：`_kline` 在 `ret != RET_OK` 时打印 `code/窗口/msg` 并分类计数（quota / unknown_symbol / empty），让「无日K」不再是哑读数。**属 scripts 观测改动，但仍须另批**；不改取数频率、不改判据、不动 cron。
2. **N3 看板口径**：RTH fade 段按注册面 `KILLED/已停采` 打退役标（与①③同格式），撤「已达样本门待裁」叙事。**纯展示，须另批**。
3. **N1 军规补齐**：G-02 自愈重启后串跑启动冒烟并把结果写进同一日志＋告警文本；`alert()` 记录 `send_critical_sync` 返回值。**改的是自愈路径，须另批＋隔离测试**（不建议在 RTH 验收窗当天动）。
4. **N4 二选一**：(a) 人工 `--accept-baseline` 承认 P4 新常态（=改判据基线，须 DEB 落档＋用户裁）；(b) 修 live `US.MU` 僵尸行（碰 REAL 台账，须 `live_ledger_sync` 拉券商真值，**另批且不可与 (a) 同批**）。
5. **N5 容量**：在触线前决定 LFS / 拆分 / 只备份关键库 / 异地对象存储；同时勘误脚本注释。**须另批**，不在本轮改备份链。
6. **N6 登记**：把「drawdown_control 只由主管线喂、Playbook 另有 latch」写进分层地图并勘误 L4 描述。**纯文档，可随下次地图更新**。
7. **K1 仍是根因**：RFC-226 r1 的三选项取舍/阈值签批/KR4 编额路由**仍待用户裁**；N2 只是它的一个下游症状，**不要用「修影子」代替「裁额度」**。

## §8 可复跑命令（只读）

```bash
cd /opt/ftseek/FTSeek-US
systemctl show ftseek-us -p MainPID -p ActiveState -p NRestarts -p ExecMainStartTimestamp -p MemoryCurrent
grep -vc "\[GC\]" logs/ftseek_us.log                      # 周末非 GC 行数 = 0
tail -3 logs/exit_intent_reaper.log; tail -1 logs/extended_hours_exit_cron.log
tail -6 logs/deploy_freshness.log-20261214                # G-02 自愈重启
grep -n "smoke" scripts/deploy_freshness_check.py         # 零命中 = N1
zcat -f logs/refresh_daily_bars.log-20261213 | tail -6    # 370 拦截 / 300/300
zcat -f logs/holdings_kline_refresh.log-20261213 | tail -1 | python -m json.tool | head -40
for f in logs/earnings_direction_path.log-2026121{0,1,2,3}; do zcat -f "$f" | grep '^\[ern_dir\]'; done
sed -n '244,258p' scripts/replay_ext_entry_sources.py     # msg 被丢弃
grep -n "停摆\|push-gate\|KILLED" logs/shadow_board.log-20261213
crontab -l | sed -n '328,332p'                            # rth_fade 已注释 / ern_dir 活着
python - <<'PY'
import json,glob,os
b=json.load(open("data/cutover/preflight_baseline.json")); print(b["frozen_at"], b["keys"]["P4"])
for f in sorted(glob.glob("data/cutover/preflight_2026*.json"))[-5:]:
    d=json.load(open(f)); print(os.path.basename(f), d["counts"])
PY
tail -8 logs/git_backup.log; du -sh .git; ls -l data/backups/2026-12-*/event_stream.db
wc -l app/playbook/pipeline.py; git rev-list --left-right --count origin/main...main
PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py   # 8 项 ✓ / rc=2 属设计
```

DB 只读：`sqlite3.connect("file:data/ftseek_us.db?mode=ro", uri=True)`（`trade_records` **无 net_pnl 列**；`exit_ledger` 两表**无 status 列**；Hermes `executions.id` 是 TEXT，排序用 `finished_at`）。

## §9 凭据 / 验证 / 未验证

- **凭据**：本轮新增 1 个文件 `docs/debates/DEB-20261214-full-chain-log-record-review.md` ＋ `handoff.md`（顶部队列同步 S1/S2/S3＋B 区一条＋日期流水一条）。基线 `HEAD=1708ad116`，**未 commit**；原有未提交的 3 份 12-13 DEB 与 8 张 obsidian 测试卡属他人 WIP，未卷入。零 code/config/env/cron/DB/Hermes 改动，零重启/推送/下单。
- **验证**：§8 全部命令本轮真实执行（只读）；服务快照 752511 / 12-13 09:09:18 CST / NRestarts=0；`pytest tests/test_pipeline_size_ratchet.py tests/test_daily_kline_quota_breaker.py tests/test_daily_kline_delta.py -q` → 14 passed；启动冒烟只读复跑 8 项内容断言 ✓（日志 `/tmp/full_chain_smoke_20261214.log`，rc=2 来自启动段过旧守卫）；SQL 一律 `mode=ro`。
- **未验证**：12-14 周一 RTH 自然窗（V1，尚未到达）；N2 的逐票额度归因（**未调 API**，只有同窗 300/300 的旁证）；12-13 自愈重启告警的**真实送达**（无回执，仅无失败留痕的推断）；N5 的 100MB 触线日期（线性外推）；全仓回归/经济效果/异机恢复演练；Hermes 全挂时的兜底活性。**「整体正常」限定在本机此刻可见证据，不等于全仓无缺陷或经济有效。**

**最后更新：2026-12-14。**

## §10 同日复核补充（22:20 CST，独立二次运行态检查）

### 结论：当前全链路合理运行，但验收仍未全部完成

- **服务/账实**：MainPID **752511**，自 12-13 09:09:18 CST 连续运行，主日志 0 ERROR/CRITICAL。当前 **5 笔 PLAYBOOK_SIM 持仓**（AAPL/AMZN/META/ASML/SNDK），`open_positions=5` 且 PositionSync 逐票 synced；REAL 自动臂 0 仓，未见新交易安全 P0。
- **DA 自然验收**：今日 checkpoint 已见 `strategy_hint.risk_reward`（例 META=1.97、LEGN=2.31、CRMD=1.96）及“盈亏比”reasons；`da_gate_decisions.jsonl` 顶层**本就不含 strategy_hint 字段**，不能用该处 null 判 RR 缺失。今日 AMZN/META/ASML/SNDK 均为 SIM，ET 12-14 是**周一**而非周末，EXT 盘前单不属于周末交易。
- **新机制实证**：quota_breaker_open 于 21:33 真实触发并进入 fallback；LLM 预算 $4.049/$5=81% `warn`，Hermes output 证实 `PushHub delivered=True`；error_alert 当前窗 completed/suppressed，未重复扫描。settler 12-13/14 未跑是 cron `2-6` 的周末语义，不是失败。
- **开放项**：G-02 自愈仍只有 restart 记录，未见启动冒烟/送达回执（N1）；日 K 额度/新鲜度饥饿仍在，sidecar 仍 generation=1、0 delta shard，**parent 快进尚无真实样本**；12-14 RTH 22:30 CST 才到验收窗，不能提前通过；VmSwap 上升与一次 1142ms GC 窗口需观察（P5 未裁）；FRED 多次超时，当前 VIXY 代理可用且 fresh-source 明确，未形成推送风暴。
- **验证**：重点回归 **128P**（含 canonical/review/runner/runbook/registry/fallback/replay/quota/delta）；settler 相关 **45P**（少量流式用例重叠）；RR 直接调用当前 signal_gate 与 checkpoint 复核；服务/journal/cron/hermes/SQLite mode=ro。未跑全仓 12k 测试、RTH、自然 delta 写入、异机恢复。
- **边界**：本轮只追加文档与 handoff，不改 code/config/env/cron/DB/Hermes，未重启、未下单、未推送。最后更新：2026-12-14。

## §11 首个 RTH 自然窗初验（22:30–22:56 CST）

- **执行尾延显著下降但未终验**：首 7 次 `auto_execute` 分别 13.4/6.9/13.9/18.9/13.2/5.6s（后续另见 13.2s 等），**没有 400.1s 同类长尾，也未检出报价过龄 >30s**。`quota_breaker_open/fallback/probe` 均按设计出现；`total_open=3,total_probe=2`，**额度恢复探测未成功，不能把 fallback 当成额度恢复**。
- **成交与迟确认**：COIN/UBER/AMD/TSM 直接成交；BA/GOOG/MSFT 起初 UNCONFIRMED，随后均由 LateFill 回灌 audit+TCA，持仓账实一致。当前 AAPL + 7 笔新 SHORT 共 **8 笔 SIM 持仓**；此前 AMZN/META/ASML/SNDK 四个 LONG 仓均已退出且 pending 在 120s 内收口，未见 ownership_conflict。
- **delta/GC**：sidecar 仍 generation=1、0 个变化分片，**parent 快进仍无自然验收样本**。RTH 出现一次 1139ms gen0 停顿，不能宣称零停顿或把 12.681s 历史问题全部归因已消除；当前未再出现 12.681s 同类事件。
- **判定**：首 26 分钟支持「quota 等待放大已受控、执行链可运行」；不支持「额度已恢复、delta 已验收、经济收益已改善」。需要完整 RTH 继续观察 auto_execute 分布、报价龄、真实 parent 写入和 GC。
- **验证方式**：只读日志与 SQL，未重启、未下单、未改 code/config/cron/DB。最后更新：2026-12-14。

## §12 完整 RTH 终验（2026-12-15，supersede §11 初验）

> 验收窗＝CST 2026-12-14 22:30:00 → 2026-12-15 05:00:00（ET 12-14 完整 RTH）。本节只追加勘误与终验读数，不改写 §10/§11 历史初验；N1–N6/K 项仍按各自状态开放。

### §12.1 两处必须勘误

1. **活动出场账本路径/列名**：活动 ledger 是 `data/playbook_exits.db`（`app.core.paths.get_exit_ledger_db`），状态列为 **`state`**，不是 `status`。实测 `exit_intents` 551 行全 **BOOKED**、非 BOOKED=0。`data/exit_ledger.db` 是 legacy 空库，不得用作「无在途」证据。
2. **额度恢复探测**：§11 初验「额度恢复探测未成功」仅覆盖首 26 分钟；完整 RTH 窗内中文成功 token「恢复探测成功」=**9**、显式「恢复探测失败」=**0**。正确表述＝9 次成功解除冷却，但同窗仍 quota_breaker_open/fallback/probe=**43/55/43**，额度结构性饥饿未根治，不能写成额度已恢复。`outcome="quota"` 会重开 breaker 并记 `quota_breaker_open`，不记「恢复探测失败」。

### §12.2 完整 RTH 读数

- **执行尾延**：auto_execute n=9，[13.4, 6.9, 13.9, 18.9, 13.2, 5.6, 13.5, 34.7, 13.4]；min 5.6 / p50 13.4 / max 34.7s；**≥400s=0**。前窗 12-11 独立复测 n=3、max 400.1s；长尾消除支持，但非受控 A/B。
- **报价过龄**：**7** 次，全 US.HWM，均「本轮不起价（下轮重试）」；前窗 12-11 独立复测 **6**。**未下降**，不得宣称预注册「报价过龄数下降」分支成立。
- **入场**：PLAYBOOK_SIM 12-09=13 / 12-10=6 / 12-11=3 / **12-14=15**；跨日差值非受控增量，经济收益未证。
- **GC**：2 次 WARNING——22:45:06 1139ms gen0；23:01:21 **10038ms gen1**。P5 内存帽未裁；不得把 10s 直接归因 sidecar 或宣称历史 GC 问题已消除。
- **sidecar/delta**：§16.4 parity 复跑 **PARITY_OK** symbols=812 gen=7 shards=60 bytes=2297970 diff=0 missing=0；完整性前提成立，无需隔离。自然 delta 样本：06:26 gen4 bytes=36274、06:32 gen5 bytes=42275；19:58:22 启动水合 811 只。属盘后/启动证据，不得过度宣称 RTH parent 快进时延或长期 GC。
- **cf/EOD/error_alert**：cf 05:47:18 自然产物 paired n=2、verdict_eligible=false（经济未证）；EOD 06:30:02 newly_settled=3、GATE_NOT_WORTH；error_alert 20:01:09 healthy（ERROR/CRITICAL 0）。
- **账实**：在持仅 `id=2038 US.META LONG 2@687.06`；`open_positions.size=2.0`、`trailing_stop_price=None`；活动 exit_intents 全 BOOKED。重启后主日志/journal ERROR/CRITICAL/Traceback=0（时间戳锚定，避免 traceback 续行误计）。

### §12.3 开放项与边界

- **N1–N6/K 项不随本节关闭**：G-02 自愈缺冒烟/送达回执、财报影子哑读数、退役车道误报、cutover 基线陈旧、异机快照逼近 100MB、drawdown_state 口径事实、额度饥饿/RFC-226、D1 停更、不变量、Hermes 未 ACK、GC/内存等仍按各自门另批。
- **无新交易安全 P0**：完整 RTH 未见 exit_symbol_busy 冻结、ownership_conflict 或重复落账；但「整体正常」限定在本机可见证据，不等于全仓无缺陷或经济有效。

### §12.4 凭据 / 验证 / 未验证

- **凭据**：本节＋handoff 12-15 条目；证据日志 `/tmp/full_rth_acceptance_20261215.log`、`/tmp/final_review_evidence_20261215.log`；parity `/tmp/daily_kline_parity_continuation_20261215.log`；代码棘轮整改 `031334fbc`，MainPID1024613 冒烟 8/8。
- **验证**：只读日志/JSON/SQL（`mode=ro`）；可复跑 SQL：`SELECT state,count(*) FROM exit_intents GROUP BY state;`（`data/playbook_exits.db`）、`SELECT id,symbol,direction,quantity,entry_price FROM trade_records WHERE exit_time IS NULL;`（`data/ftseek_us.db`）。RTH 统计按时间戳锚定，不用朴素字符串比较。
- **未验证**：N2 逐票额度归因（未调 API）；G-02 告警真实送达；N5 触线日期（线性外推）；全仓 12k；经济效果；异机恢复演练；Hermes 全挂兜底；长期 GC/内存。最后更新：2026-12-15。

## §13 盘中工程修复与隔离验收（2026-12-16 CST，ET12-15）

用户「按照建议完成优化修复落地」后实施本节工程批；此前只读结论不改写。本节区分代码修复、隔离验证、生产激活与自然验收，未涉及交易参数或经济有效性裁决。

### §13.1 范围与实现

工程清单 **12 文件＝7 源码＋5 测试**，主审已核实际 diff 与委托归属；另更新本 DEB、RFC-227/228 和 handoff，合计16文件。原 Obsidian WIP/测试交易卡不卷入，未 commit/push。

| 项目 | 实现与边界 | 源码/测试 |
|---|---|---|
| 退出标注持久化 | owned连接标注成功后commit，先于成功日志和ACK；失败不ACK，不代caller提交。identity/exit_reason/经济列不动，pipeline恰3700行 | `app/playbook/pipeline.py`；`tests/test_exit_external_close_ack.py` |
| 净额与覆盖率 | `COALESCE(pnl_net, realized_pnl-fees_est)`；缺费用不补0、权威净额含真实0保留。已知净子集与完整窗口分列；任一未知净额使回撤/连亏不可测 | `scripts/exit_scorecard.py`；`tests/test_ruler_bps_and_g4_reconstruction.py` |
| 毕业展示门 | G1-1/G1-4须闭仓>0且known_net_n=closed_n，部分/空/旧产物未披露覆盖不PASS；原>=0和R:R>=1.29阈值不变 | `scripts/live_readiness_report.py`；同上测试 |
| 原生日K订正 | 同日/旧日OHLC变化也落盘；旁锁内重读、日期合并、唯一同目录临时文件fsync+原子替换，保全历史。并发保护限采用同一旁锁的writer | `scripts/refresh_daily_bars.py`；`tests/test_refresh_daily_bars_quota.py` |
| 备份压缩与失败关闭 | 一致性副本gzip后CRC验证、原子替换；raw和旧gzip遇失败保留。异机快照仅纳入CRC/逐字节一致/小于100000000字节的gzip；缺副本/stat失败等退出不假成功 | `scripts/db_backup.sh`、`scripts/git_backup_push.sh`；新`tests/test_backup_compression.py` |
| 停更叙事 | signal_context的stalled事实/key/阈值/基线不变，仅说明RFC-196供给门造成测量缺口，不直接判调度死亡；其他表不变 | `scripts/data_freshness_watchdog.py`；`tests/test_watchdog_liveness.py` |

### §13.2 验证凭据

- **主审实际定向回归514P/0F**：230P核心束（`/tmp/full_chain_fix_regression_20261216.log`，10.02s）＋115P日K周边（`/tmp/full_chain_data_guards_20261216.log`，9.97s）＋169P多腿费用/恢复/partial/SIM预算（`/tmp/full_chain_exit_guards_20261216.log`，61.31s）。三束模块不重叠，非全仓12k验收；pytest-asyncio旧配置警告未改。
- **独立实跑核心230P/0F**：ACK 24、ruler（G1/G4）57、refresh quota 41、watchdog 86、backup 10、pipeline棘轮2、refresh gate 10；覆盖独立读连接durable-before-ACK、caller rollback/commit失败、真实子进程flock双写及备份失败反例。不是仅接受代理自述，主审已核实际源码diff与三束日志。
- **静态**：定向diff-check、py_compile、check_undefined_names、两个shell脚本`bash -n`通过。全仓diff-check仍有他人Obsidian的3处旧尾空格，未擅改，不能称全仓绿。
- **真实备份恢复**：12-15 `event_stream.db` raw **90447872字节**。主审Python gzip级别9为**18091901字节**；独立按生产脚本`gzip -n -c`级别6为**18402312字节**（约90.45→18.40MB），两者均低于大小闸且往返SHA256一致、SQLite integrity_check=ok。全部在临时目录，原件未改、无远端上传；不是异机拉取恢复。旧副本不含raw_artifact的合同不变。
- **最终源码真实库只读compute**：12-01起闭79/已知净74/未知5，净覆盖93.7%；毛合计−$117.46、**已知净子集**−$515.11、滑点后期望−$18.88/笔；G4=`UNKNOWN_FAIL_CLOSE`。不把子集合计当全窗总净收益，不证明修复提升收益。未运行report main或重写现产latest；旧产物未披露覆盖率时展示门亦不得PASS。

### §13.3 生产状态与未完成项

- 现场旧MainPID **1052304**（12-15 23:20:48 CST起，NRestarts=0）；活动账本555 intents全BOOKED/856 legs全TERMINAL，在持META LONG2/BA SHORT25。该状态不是本批激活凭据。
- **生产重启未执行**：权限系统拒绝后未重试/绕过/委托其他会话代执行。获明确授权后仍须重核在途出场与全量`app/scripts`改动归属，只用`systemctl restart ftseek-us`，随后启动冒烟；下一新自然竞态验RFC-228 W2持久化，不能用隔离测试替代。
- scripts-only留待原cron自然tick；未真实运行备份/推送/行情刷新CLI。N5的大blob风险有工程缓解，但异机推送与自然恢复链未验；日K配额结构性饥饿、provider/replay覆盖缺口未根治，不引入数据桥或切源。
- **经济列补齐不在本批**：external_close路径缺费用/净额/MFE是独立记录合同问题，不与未commit标注混为一因。前向补齐须先处理partial迟到重算、original数量一致性、broker/reconciled权威费用标签与数值保护，以及MFE共享SSOT；本批保持未知、不放松数量身份锚，不回填2032/2035/2039/2041/2043。
- 四锁/仓位/SL/交易阈值/REAL/手动仓/共享资源配置均不动；N1/G-02、额度、Hermes与长期GC/内存等开放项不随本节关闭。结论：**工程修复与定向验收完成，生产激活及自然验收仍未完成**。

### §13.4 用户明确授权后的激活实录（05:49 CST）

- **授权与前置**：用户「授权重启生效」，随后选择仅本次跳过L3扫描继续（不提交、不推送）。重启前精确核7源码路径及MD5与已验批一致，活动ledger非BOOKED=0、在持仅META LONG2；556 intents全BOOKED/858 legs全TERMINAL。此前权限拦截未被绕过，本次是在新明确授权后执行。
- **激活与验证**：`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`实际成功，**MainPID1098258**，启动05:49:25 CST，active/running、NRestarts=0；05:49:46冒烟**8/8、exit0**，日志`/tmp/full_chain_fix_restart_smoke_20261216.log`。重启后trade2038 META LONG2@687.06与open_positions META LONG2一致，556/858账本不变、零非BOOKED；startup双臂sim/sim、ALLOW_REAL_TRADING=False，入场独立循环/退出快循环均启动。05:49:25起journal err无记录，当前日志无新ERROR/CRITICAL/Traceback，旧Traceback不混入新窗。
- **未验证**：external_close仍11行/标注0，重启后未出现新竞态，W2记「未触发」，不当PASS。下一自然样本验持久化与真实机制一致性，不制造交易、不回填历史。scripts-only仍待原cron新tick；本次重启不证明报表/日K/异机推送自然验收或经济改善。无commit/push/config/cron变更。

**最后更新：2026-12-16（授权激活＋冒烟通过，W2自然验收待样本）。**

## §14 12-16 独立复核：工程方向成立，自然验收边界不变

非实现者复核提交 `c171993af` 的 7 个源码文件及 5 个测试文件，未发现新的下单/持仓安全 P0：

- owned 连接在 ACK 前提交标注、caller-owned 事务不代提交及 commit 失败不 ACK 的控制流一致；
- 净额 `COALESCE(pnl_net,realized_pnl-fees_est)` 保留真实 0、缺费为 NULL，G1/G4 覆盖不足不 PASS；
- 日K在同目录临时文件 fsync＋原子替换、同一 `.lock` 写方内重读合并；未参与该旁锁的 writer 仍不在保护承诺内，与 §13.1 明示边界一致；
- gzip 临时文件/CRC/原件逐字节一致/100000000 字节闸均失败关闭，raw 与旧 gzip 在压缩失败时保留。

**验证**：独立复跑本批 5 个测试文件 **230P/0F**（包含在跨批 362P 同一命令中，20.61s）；
两次启动冒烟日志各 8/8 已核，当前 MainPID1123897 active/running、NRestarts0。
全量守卫 **70P/2F** 为既存 except/config census，所涉输入不在本批 diff，不归因本批。
本轮未手动运行生产备份推送、日K刷新或报表 main，未重启/提交/改 DB。补核原定自然 cron：
03:30 `git_backup_push` 已校验并推送快照 `b7a969519cd47ff63dd44dd852c02bc857c31c4a`，远端 ref 逐字一致，
快照在 `data/backups/2026-12-16` 下仅含 **21 个 `.db.gz`、无 raw `.db`**；event_stream 压缩文件
18,758,928 字节。05:05 日K新合并路径自然执行，结果为 **刷新210／跳过2／失败195**
（191 为既存正股额度300/300，4 为非配额失败），证明新写路径已跑通，但不证明额度/新鲜度根治。
W2 新自然竞态、报表 main、异机拉取恢复、经济收益与全仓 12k 仍未验，§13 的其余开放项不因此关闭。
