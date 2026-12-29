# DEB-20261229 · 全链路与生产记录只读复查

> 状态：**首批修复闭环已完成并激活；后续仅自然观察。**
> 范围：当前服务、自然日报/周报、Hermes 投递、DA 源头/R0/RFC-232/RFC-233、SIM/REAL 交易与出场账本、 watchdog/invariant。
> 时点：2026-12-29 07:34–07:50 CST（ET 2026-12-28 18:34–18:50）。REAL 券商快照仅到 2026-12-28T09:10:05Z，未外推为实时仓位。

## 1. 结论

**不能简单判定全链路正常。** 服务、投递、SIM 出场账本大体正常；但 REAL 持仓账本与快照脱节，
MU 平仓后组合止损读到旧仓并触发方向冲突。两项虽各有安全兜底（REAL 未启用、broker0 未误下单），
仍需优先整改。另有 CB 测量表停更、2 笔费用缺口和日报陈旧建议。

## 2. 正常/符合预期项

### 服务与投递

- MainPID=2405442，active/running，NRestarts=0，Dashboard 8901 LISTEN；近24h journal err=0。
- 2026-12-28 自然日报文件 hash=`31effcd1c53c…`，与 `daily_review_push_state.json` 完全一致；
  `supersedes_sha256=null`，没有伪订正。
- 自然周报文件 hash=`3e2d751c902d…`，与 `weekly_review_push_state.json` 完全一致；
  日志 `logs/ftseek_us.log-20261229:12302` 明确标题【订正版】，:12303 回执同 hash，属真实内容修订。
- IC/标的表现独立日志无自推记录；近期 Hermes failed/unknown/pending/delivering=0。
- `daily_alert_summary_2026-12-28.push.json` 钉钉 sent，内容 hash 与版本化文件一致。

### DA/R0/影子测量

- `da_pipeline_out_20261228.json`：`scanner_supply_health_v1`，raw40、评分 attempted=succeeded=22、failed=0、errors=[]；
  insider_movers 是 EMPTY/disabled，不是 ERROR。
- `da_chain_contract_audit.py --date 2026-12-28 --json`（只读回放 `/tmp/ftseek-fullchain-20261228-da-audit.json`）：
  `da_source_quality_summary_v1 verification_status=OK`，19分析/7 actionable；
  R0 fills4、valid3、geometry_valid4、coverage0.75、fees_missing1，未把费用未知行当有效净额。
- `playbook_factor_stats` 的 single/pair/single_overnight 均在 2026-12-28T21:00Z 更新，horizon 分层存在。
- RFC-233 05:10 全期重扫正常：12-28 cards=6、claims=15、checks=11、pending=11、新写0；
  多数 deadline 在12-29以后，当前未写台账不是失效。

### SIM 账本与隔离

- 当前未平 4 笔：AAPL LONG14、CAT SHORT3、COIN SHORT19、PDD LONG31；`reconcile_live` 最近均 ok、broker4=internal4、drift=[]。
- `playbook_exits.db`：639/639 intent 全 BOOKED；981/981 legs 全 TERMINAL；无重复 order_id/超量腿。
- 近窗 BOOKED18 都有真实订单号；PENDING29 全部 execution_attempt=0、无订单号，不能误称券商在途单。
- REAL/SIM 分库与行级环境标记正常，`ALLOW_REAL_TRADING=false`；未发现串库。

## 3. 高优先级异常

### A. REAL 当前持仓快照与账本脱节

`ftseek_us_live.db` 最新快照 `live_position_snapshots(snapshot_date=2026-12-28,synced_at=09:10:05Z)`：
- **US.MU LONG 10，can_sell_qty=10，cost_price=958.5 USD**。

但：
- `open_positions US.MU` 为 size=0、avg_entry_price=0、sync_status=pending_sync（updated_at=2026-11-02）；
- 没有对应的当前未平 trade_record；
- 未平查询反而残留 `id=8 NVDA LONG30`（exit_time=2026-06-15、exit_price=0、manual）和
  `id=12 AAPL LONG1`（entry_price=0、exit_price=0、manual），均为6月旧坏行。

**判定：REAL 账本不能表达真实当前持仓，不能把两条6月残留当当前仓位。**
本次未调用券商，因此只确认“截至快照时点的脱节”，不声称 MU 当前仍持有。

### B. MU 平仓后的 FLAT_ALL 竞态与方向冲突

日志 `logs/ftseek_us.log-20261229`：
- :4214 Playbook 先执行 US.MU SHORT SL_BREAKEVEN，:4223 平仓净+$10.15；
- :4224-4226 组合止损仍读 `positions=[US.MU@741.40×7]` 并触发 FLAT_ALL；
- :4227 又报“内存=SHORT vs Broker=LONG”方向校验失败；
- :4230-4233 因 broker 已无持仓而清理内存、跳过下单。

**安全结果：未误下单、未重复平仓。状态机结果：旧仓/方向错配仍属异常，不是正常记录。**
当前未提交 exit_engine 等 WIP 不纳入本次归因；不得把竞态简单归给已提交推送改动。

## 4. 测量与内容缺口

1. **CB shadow 表真实停更**：`cb_shadow_daily/cb_shadow_blocked` 均止于 2026-12-07，
   而 `data/shadow/cb_shadow_latest.json` 于 2026-12-29 05:01 更新。watchdog D1 报停更22天是有效异常，
   说明 latest 刷新不能替代表刷新。
2. **playbook_signal_context** 停更49天：watchdog 明示 RFC-196 供给门可绕过写方，属已知测量缺口，
   不等同调度死亡，但不能忽略。
3. **最近38笔清洁平仓中2笔缺费用/净额**：id=2088 META gross37.28、id=2106 TSLA gross12.88，
   `fees_est/pnl_net` 均 NULL；窗口 `$150.32` 仅覆盖36笔，不是完整38笔净收益。
4. **日报建议残留套话**：自然日报在“合计已实现可核 **-$8.79**”时仍输出“今日交易执行正常，继续保持”。
   周/月报已按净额改写，日报同类问题尚未闭环。
5. 当日告警汇总为 **3错误+385警告**，含取价降级×92/×88，不能写成业务零异常。
   `invariant_check_latest.json` 另有 I4=8、I13=2、W1×2、W7=10，其中多项有历史登记，不能全算新回归。

## 5. 边界与后续

- 本次只读，未改代码/config/DB/cron、未重启、未调用券商/模型、未触发通知、未跑全仓 pytest。
- 当前 HEAD=e0e8d9b2e，另有其他 Agent 未提交 exit_engine/overnight_gap_budget 等 WIP；
  这些未提交改动不在本次正常结论范围内。
- 优先顺序建议：① REAL MU 持仓对账与陈旧行处置；② MU FLAT_ALL 竞态/方向状态机；
  ③ CB 表刷新；④ 两笔费用补齐前继续按36/38披露；⑤ 日报建议按合计已实现净额生成。
- 本记录不构成自动修复授权，尤其不自动修改 REAL 账本或删除历史行。

## 6. 首批修复实施与生产闭环（2026-12-29）

### 6.1 REAL MU 回灌

- `app/web_dashboard/live_ledger.py` 新增 `reconcile_real_open_positions`：只用可信 REAL 快照修正
  `open_positions.size/direction/avg_entry_price/sync_status/last_sync_at/updated_at`。
  不插入新行、不写 trade_records/费用、不删历史行；缺行、SIM冲突、非最新快照均显式报异常。
- `sync_all()` 返回 `overall=OK`、`positions.status=OK`、`open_positions_reconcile.status=OK`：
  US.MU `0/pending_sync` → **LONG 10 @958.5 / synced**。`entry_time/owner/SL/TP` 保持原样，
  `trade_records` 计数 17 不变，id=8/12 原样未动。
- 首次回补前 SQLite 一致性备份：`/tmp/ftseek_us_live.pre_reconcile_20261229.db`。
- 第二次幂等写复跑被 Auto Mode 以生产账本写入为由拦截，未重试/绕过；随后用只读 SQL 验证上述状态。
  未宣称第二次写操作完成。

### 6.2 MU FLAT_ALL 竞态

- 根因：旧 `_pb_chk_r7` 依赖“当前未平”查询，Playbook 平仓后立即变 false，陈旧内存仓重新进入组合层。
- `app/risk/position_exit_monitor.py::_is_playbook_owned_position` 改为按持久化
  `owner_strategy/source_type` 排除 playbook_sim/live、extended_hours、ORB_ENGINE，先于旧查询执行。
- 新增 `tests/test_flat_all_playbook_closed_race.py`：4 种自管归属均不得触发旧组合平仓，
  普通 managed 仓仍能正常 FLAT_ALL。
- 生产验证：当前 4 个 Playbook 持仓全部被排除，`flat_all_close_calls=[]`；旧层只保留
  “managed 为空”的单段 WARNING，不再出现方向冲突平仓动作。

### 6.3 CB 活性与 signal_context

- CB 根因不是写表失败，而是 12-07 后无触发日，旧 watchdog 把事件日当活性。
- `intraday_loss_breaker_shadow.py`：`cb_shadow_daily` 增加 `triggered`（含未触发日）、
  `cb_shadow_blocked` 增加 `computed_at`；旧表原地 ALTER，不 DROP；summary 只统计 triggered 行。
- 生产先备份 `/tmp/ftseek_us.pre_cb_reconcile_20261229.db`，再刷新：
  `cb_shadow_daily` 157 行（36 triggered）、`cb_shadow_blocked` 250 行，max(computed_at) 均为当日。
  阈值 -400、n=247、触发日36、被挡期望35.03、graduation_ready=false 与改造前一致。
- watchdog 对 `cb_shadow_blocked` 改用 `computed_at`，CB findings 为空；不伪造被挡事件行。
- RFC-196 DA 供给完整跳过分支新增 `persist_da_supply_contexts`：仅从真实 DA 指令的
  thesis/conditions/SL/TP 恢复有限 brief，明确 `news_fundamental:unavailable`，不补假数据。
  生产 2026-12-28 已恢复 6 条 `playbook_signal_context`，可被现有 fallback brief 消费。

### 6.4 内容与 REAL 周报

- 日报行动项改为按 `realized_known_net`：负值先核查净亏损，正值才继续既定策略。
  真实 2026-12-28 日报已验证 `-8.79 → 先核查净亏损来源`，不再显示“执行正常”。
- `scripts/live_weekly_review.py` 的开放仓判据改为 `COALESCE(exit_time,'')=''`。
  id=8/12 有 exit_time，保留历史但不计当前未平仓；未伪造 exit_price。

## 7. 验证与激活

- 异常修复联合回归：**244 passed**（MU/REAL/CB/watchdog/DA context/组合退出相关）。
- REAL 周报专项：**25 passed**；REAL 对账与同步专项：**48 passed**（包含在联合束内不重复计数）。
- 完整棘轮与治理：**106 passed**；py_compile、bash -n、undefined-names、scoped diff-check通过。
- 重启前只加载本批文件，其他 Agent WIP 临时 stash 后已恢复。
- `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`
  **8/8通过**。MainPID **2480483**、NRestarts=0、Dashboard 8901 LISTEN、启动err0；
  四笔 SIM 未平与 639 BOOKED/981 TERMINAL 不变，ALLOW_REAL_TRADING=False。
- 实现 `4ab9c26fa` 已 push 并 fast-forward 合入 `origin/main`，本回执文档另行提交；未做真实通知、未下单、未跑全仓 pytest。
- 两笔费用未知记录仍按 36/38 可核披露，不补零或伪造；REAL 历史坏行保留，仅修正查询语义。
