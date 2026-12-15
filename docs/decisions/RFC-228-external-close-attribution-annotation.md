# RFC-228 · 外部对账竞态的出场机制标注（纯增量，不改 exit_reason）

## 状态

- [ ] 草稿
- [ ] 待用户批准激活
- [x] **已批准并激活（2026-12-15 11:30:37 CST，MainPID 984076）**
- [x] 已验证（W1/W3/W4/W5 通过；W2 窗口内未触发，见 §8 → **12-15 W2 自然触发 3 次，发现标注持久性缺陷，见 §10**）
- [ ] 已关闭（待 §10 修复部署后，下一次真实竞态复核标注持久化）

## 一句话

RFC-227 修的是「卡单能收口」。本批补它留下的**记录质量**问题：把引擎真实出场机制
写进 `metadata_json`，**不改 `exit_reason`**。纯增量，无任何既有消费方受影响。

## 1. 问题

`position_sync.upsert_external_close_trade_record`（`app/core/position_sync.py:581-590`）
把 `exit_reason` 写死成 `external_close`，而真实机制在 intent 的 `decision.reason` 里。
12-14 的两笔实证：

| trade | 记录原因 | 真实机制证据 |
|---|---|---|
| 2032 US.MSFT | `external_close` | `breakeven_triggered=true`，`_effective_sl_at_exit=438.9011` vs 实出 438.91 ⇒ 保本 |
| 2035 US.ARM | `external_close` | `_effective_sl_at_exit=160.0807` vs 实出 160.175 ⇒ 保本/锁利 |

⇒ 按 `exit_reason` 分桶的结算器把这两笔归进了一个**不是出场机制**的桶。

## 2. 为什么不直接改写 `exit_reason`（本方案的取舍）

改写会让记录「更正确」，但下列消费方按 `exit_reason='external_close'` 圈人群，
改写会**静默改变已裁决 cohort 的组成**：

- `app/playbook/pipeline.py` 的 `OPEN_SIM_SQL`（`:2645`）
- `scripts/playbook_event_risk_shadow.py:187`（在册影子的输入人群）
- `scripts/reconcile_extended_hours_exits.py:131`
- `app/web_dashboard/routes/chain.py:395`（展示映射）
- `scripts/deb20260923_rth_independent_replay.py:241`（排除项）

**结论：出场机制与落账路径本是两个维度，不应挤在同一列。**
本批把机制另记 metadata，由结算方显式选用；列保持原值 ⇒ 所有既有查询人群不变。

## 3. 改动

`_annotate_external_close_race(conn, owner, *, intent_id, reason, marked_at)`，
只在 RFC-227 的身份核验通过后被调用：

```jsonc
metadata_json += {
  "exit_intent_id": "<intent>",            // 供 close_flow 幂等重放 + repair_compensation 定位
  "external_close_race": {
    "booking_path": "position_sync.external_close",
    "engine_exit_reason": "<decision.reason>",   // 引擎真实出场机制
    "ack_marked_at": "<ISO>"
  }
}
```

- **不改** `exit_reason / exit_price / exit_time / realized_pnl / quantity / fees_est / pnl_net`。
- `pnl_net` 继续为空：该路径「外部没有完整费用证据，不伪造」的设计保留。
- 幂等：`metadata.exit_intent_id` 已等于本 intent ⇒ 不再写。
- fail-closed：`metadata_json` 不可解析 ⇒ 不写。

## 4. 预注册验证判据（激活前写死）

- [ ] **W1 无副作用**：重启后 1 个交易日内，`trade_records` 中
      `exit_reason='external_close'` 的行数**不因本批而减少**（本批不改该列）。
- [ ] **W2 标注生效**：若窗口内发生新的外部对账竞态，其 `metadata_json` 必含
      `external_close_race.engine_exit_reason`，且与 intent 的 `decision.reason` 一致；
      若窗口内无竞态，则记「未触发」，不得当作 FAIL。
- [ ] **W3 幂等**：同一 intent 重复 ACK 不重复写、不叠加键。
- [ ] **W4 零回归**：启动冒烟 8/8；`tests/playbook/` 失败清单与激活前差集为空。
- [ ] **W5 不影响收口**：`exit_intents` 非 BOOKED 计数保持 0。

## 5. 不在本批

- 历史两行（2032/2035）的**回填**：属数据修复，须六面审计另批，不随本批执行。
- `pnl_net` 空值的读侧 fallback（报表用 `COALESCE(pnl_net, realized_pnl)`）：
  属分析口径约定，不改库。
- Option C（position_sync 短窗让位给 pipeline 落账，可带完整费用）：
  需在 `upsert_external_close_trade_record` 引入跨库时序让位，风险高于本批，暂不做。

## 6. 测试

`tests/test_exit_external_close_ack.py` 新增 5 用例（合计 **21/21 通过**）：
增量标注且价格/数量/单号不动、既有 metadata 键保留、幂等、坏 metadata 拒绝、行缺失拒绝；
另有控制流用例验证 ACK 路径确实写入真实机制。

## 7. 回滚

`git checkout -- app/playbook/pipeline.py`（会同时回滚 RFC-227，故若只需回滚本批，
按 hunk 摘除 `_annotate_external_close_race` 及其调用）+ 重启 + 冒烟。
本批只写 metadata 新增键，无状态机变更。

## 8. 激活与验证实录（2026-12-15 11:30 CST）

**前置核对**：在途出场非 BOOKED = 0；`app/` 仅本批改动；在持仅 META LONG 2 股；
基线 `exit_reason='external_close'` **7 行**、含 `external_close_race` 标注 **0 行**。

**激活**：11:30:37 CST `systemctl restart ftseek-us` ⇒ MainPID 984076，NRestarts=0；
冒烟 **8/8 全绿**。

| 判据 | 结果 |
|---|---|
| W1 无副作用 | **PASS** — `external_close` 行数仍 **7**（本批不改该列，未被减少） |
| W2 标注生效 | **窗口内未触发**（盘后无新外部平仓竞态，已标注行数 0）。按预注册记「未触发」，**不算 FAIL**；待下一次真实竞态出现时复核 `engine_exit_reason` 与 intent 的 `decision.reason` 一致性 |
| W3 幂等 | **PASS** — 单测覆盖重复 ACK 不重复写、不叠加键 |
| W4 零回归 | **PASS（零新增失败）** — `tests/playbook/` + 新测试文件：**40 failed / 1735 passed**；
  与激活前基线（45F/1709P）做失败清单 diff：**无任何新增失败**。
  另有 5 个原失败用例转绿（`test_entry_data_bounded_fetch.py` 的入场取数超时/迟到系列），
  与本批改动（出场 ACK 路径）无因果关系，判为**时序/环境敏感**，不据此刻意记功 |
| W5 不影响收口 | **PASS** — `exit_intents` 非 BOOKED 保持 **0** |

重启后 `ERROR/CRITICAL` 新增 **0 条**；VIX/FRED 的读超时为既有瞬态（有兜底，VIX 18.56 正常读回）。

**未做**：历史两行（2032/2035）未回填（数据修复须六面审计另批）；无 git commit/push；
`handoff.md` 未触碰。

**最后更新：2026-12-15（激活后）。**

## §9 行数棘轮整改注（2026-12-15 晚）

本批 `_annotate_external_close_race` 与 RFC-227 的 `_exit_already_booked_elsewhere`
原直接加进 `pipeline.py`，致行数棘轮红（3771>3700，DEB-20261008 §9.5）。
已逐字迁移至 `app/playbook/pipeline_parts/exit_external_close.py`，`pipeline.py` re-export，
**3698≤3700**；迁移前后 A/B 失败清单逐字相同（40F/1735P）、35P、
重启冒烟 8/8（MainPID **1024613**，19:58:04 CST）。详见 RFC-227 §12。
W2「窗口内未触发」不因迁移改变，仍待下一次真实竞态复核。

**最后更新：2026-12-15（棘轮整改后）。**

## §10 W2 新自然样本暴露未提交缺口（2026-12-16 CST）

- §8/§9 的“窗口内未触发”仅描述当时窗口，不能继承为本日状态。ET 12-15 新竞态样本 2039/2041/2043 已出现，但机制标注未持久化，**新窗口 W2 未通过**，不是无样本，也不能因 ACK=BOOKED 判标注成功。
- 根因与修复见 RFC-227 §13：自建连接 UPDATE 未提交、关闭回滚；仅连接所有方在标注成功后提交，提交先于成功日志与 ACK。helper 不自行提交调用方事务。
- 磁盘 fixture 的独立读连接已验证 durable-before-ACK，重放幂等、exit_reason/旧 metadata 保留，提交失败不 ACK/不报成功；ACK＋棘轮 **26P**，日志 `/tmp/exit_annotation_after_fix_20261216.log`。
- **新修复未激活**：生产重启被权限拦截，未绕过；旧进程 MainPID1052304 仍运行。W1/W3/W4/W5 原历史实录不改，新 W2 必须在获准部署后按原判据等待新自然样本，不能以隔离测试替代自然验收。
- 本批不回填历史，不改 exit_reason、费用/净额列或已裁 cohort。§5 中毛额 fallback 的旧建议仅作历史，当前读侧缺失语义改为已知净子集＋覆盖率，不将毛额冒充净额。


## §11 W2 首次自然触发：标注持久性缺陷与修复（2026-12-16 盘中）

**自然样本（ET 12-15，3/3 标注丢失）**：

| trade | external_close 落账 | 标注日志（logs/ftseek_us.log 行号） | 现库 metadata |
|---|---|---|---|
| 2041 US.NET | 10:33:51.319 | 10:34:09.254（58242-58243） | 无 exit_intent_id/external_close_race |
| 2043 US.PDD | 10:54:30.749 | 10:54:45.455（58835-58836） | 同上 |
| 2039 US.MSFT | 11:10:55.745 | 11:10:57.300（59170-59171） | 标注后 ~2 分钟只读复查仍无 |

全库 `exit_reason='external_close'` 共 **10** 行，含 `external_close_race` 标注 **0** 行。

**根因（代码级定位，只读实证）**：`_annotate_external_close_race`（`exit_external_close.py:86-88`）
只返回 UPDATE rowcount==1、**不 commit**；调用方 `_book_playbook_exit_result` 的 owned-connection
分支（`pipeline.py:3196-3200` sqlite3 默认隔离级建连；`3388` 为唯一调用点、不传 conn）在该分支
先由 `_close_trade_record` 抛 ValueError（零写入零提交），annotate 的 UPDATE 进入隐式事务，
`return` 后 `finally: conn.close()`（`3307-3308`）**回滚**。「已标注」日志打在 rowcount 之后、
durable 之前 ⇒ 自述≠事实。对照排查：其余 9 处整包 metadata 写点（close_flow.py:603、
compensation_repair.py:114/210、thesis_manager_shadow.py:193、exit_monitor_flow.py:500/1086、
overnight_cleanup.py:319、playbook_service.py:501、web executor.py:840、position_monitor.py:872）
均 UPDATE 后即 commit；本缺陷是此次已检查写点中确认的未提交实例，不作全仓唯一性保证。
2039 两分钟窗内未观察到其他写方触已平仓行；未提交本身已足以解释标注丢失，
不依赖“后续整包 metadata 覆盖”，也不绝对排除其他时间窗的并发覆盖风险。

**§8「W2 窗口内未触发」结论自此作废**：W2 已自然触发 3 次。其中 ACK 收口面（RFC-227）3/3 有效：
unsettled-leg 守卫先阻释放并推送送达（log:58232/58825，钉钉 ok=True），随后
`_exit_already_booked_elsewhere` 命中 → 仅补 ACK → intents BOOKED，无 FILLED_UNBOOKED 滞留、
无 exit_symbol_busy 冻结、非 BOOKED=0。**缺陷仅限本 RFC 标注原语的持久性**；2032/2035 为激活前
ACK 补收（12-15 07:49:55/56，log:51906/51908，无「已标注」日志），属功能未部署，与本缺陷不同类。

**修复（工作区，未 commit，工程清单已明确，部署待用户授权）**：`pipeline.py` annotate 成功处 +2 行
`if owned_connection: conn.commit()`，「已标注」日志移至 commit 之后；commit 失败上抛
（不打成功日志、不 ACK，intent 留待下轮，fail-closed）；外部传入连接时不代调用方提交。
`tests/test_exit_external_close_ack.py` +84：磁盘恢复 fixture＋3 用例（独立只读连接在
acknowledge_close 时点可读标注 / 不碰调用方事务 / commit-失败不 ACK 不打成功日志）。
凭据：before `/tmp/exit_annotation_before_fix_20261216.log`（2F/22P，两 F 即新用例，
故障注入复现回滚）→ after `/tmp/exit_annotation_after_fix_20261216.log`（**26P**）；
perf-audit 独立复核同束 26P、py_compile/check_undefined_names rc=0、pipeline.py 3700 行=棘轮上限。
**部署未执行：systemctl restart 被权限系统拦截（委派授权不足生产重启门槛），待用户显式授权；
00:36 CST 仍 MainPID 1052304@23:20:48，生效前标注继续丢失。**

**边界与未做**：本修复只让标注真实落盘，**不回填** external_close 行的经济列
（pnl_net/fees_source/列 mfe_pct 仍 NULL/0——落账路径设计上不计费、annotate 只增不改）；
报表侧混口径防护同批修 `scripts/exit_scorecard.py`（COALESCE(pnl_net, realized_pnl−fees_est)、
NULL费用≠0、未知净额只计覆盖率不入净统计、MDD重建fail-close）；`live_readiness_report.py`
的G1-1/G1-4在覆盖不足或旧产物未披露覆盖时不PASS，冻结阈值不改。
**最终源码**主审真实库只读compute与独立复核：79闭仓/74已知净/5未知，覆盖93.7%，
已知净子集−$515.11（非完整总净收益），G4=`UNKNOWN_FAIL_CLOSE`；未重写现产报表。
历史5行（2032/2035/2039/2041/2043）标注与经济列回填**未批准未做**。本轮12工程文件
归属已明确（含watchdog/备份/日K/毕业展示及测试），不是他人无归属混编；主审三束
**514P（230＋115＋169）**，独立核心束**230P/0F**及静态通过，详DEB-20261214 §13。
生产重启权限拦截仍有效，未重试/绕过；下一自然竞态标注持久化仍为W2真正收口点，
不以代码修复或隔离测试宣称生产已生效。

## §12 持久性修复授权激活（2026-12-16 05:49 CST）

用户「授权重启生效」并选择仅本次跳过L3扫描继续；此前权限拒绝未被绕过。本次重核
精确7源码/MD5及零非BOOKED、在持仅META LONG2后，以`systemctl restart ftseek-us`激活。
**MainPID1098258**（05:49:25 CST），active/running、NRestarts=0，启动冒烟**8/8 exit0**，
日志`/tmp/full_chain_fix_restart_smoke_20261216.log`；556 intents全BOOKED/858 legs全TERMINAL，
META LONG2账实一致，新启动窗零ERROR/CRITICAL/Traceback，SIM/ALLOW_REAL_TRADING=False不变。

**修复已加载，W2自然验收未完成**：重启后external_close仍11行/标注0，没有新竞态样本，
记「未触发」，不以冒烟代W2、不回填历史。下一新自然竞态须核独立连接可读标注、真实机制
与intent一致及幂等；scripts-only待原cron自然tick，不提交/推送/改配置，不宣称经济改善。

**最后更新：2026-12-16（授权激活＋冒烟通过，W2待自然样本）。**
