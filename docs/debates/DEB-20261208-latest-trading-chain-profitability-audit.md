# DEB-20261208 · 最新交易链路与盈利/降亏只读审计

> 用户诉求：「请检查最新的交易链路和过程，是否合理正常，哪些可以作为改进和优化完善落地的点，我需要增加盈利，需要盈利，降低亏损，你一定要做到」。
> 本报告只承诺可复核的工程与实验纪律，**不承诺必然盈利**。当前全系统 SIM-only，`ALLOW_REAL_TRADING=false`，SIM 结果不是实盘收益证明。
>
> **勘误（2026-12-08 09:06 CST，用户指出 MU 后直查券商）**：本报告先前「REAL 未平 0」只查询了 LIVE `trade_records`，遗漏手动 REAL 仓，表述错误。券商 REAL 实际返回 **US.MU LONG 10 股，成本 958.5、时价 675.96、浮亏 −$2,825.40（−29.48%）**；`live_position_snapshots` 12-07 亦同步为 10 股。LIVE `open_positions` 的 MU `size=0` 只是手动壳，不能当作空仓证据。详见本节末尾「MU 手动实盘仓勘误」。

## 1. 当前链路结论

截至 2026-12-08 08:50 CST：

- `ftseek-us` active，MainPID 2508，NRestarts=1；主库 integrity=ok，心跳新鲜，退出/入场独立循环在跑。
- 08:14 的 NRestarts=1 源自**有序整机 reboot 后的 OpenD 冷启动竞态**，非策略崩溃/OOM：08:12:46 开始 shutdown，08:13:33 开机；OpenD 30s readiness 失败，ftseek-us 首次 fail-fast，30s 后恢复。出场监控空窗约 2m43s，无 pending 订单、无账实漂移。
- 重启后由本次审计补跑启动冒烟：**8/8 PASS**。首次使用 `--wait 90` 在服务已启动十余分钟后产生“启动段早于本次重启”误报；去掉等待参数后实际八项全绿，不能把这口径问题写成服务故障。
- 当前 PLAYBOOK_SIM 未平 3 只：AMZN 21@264.15、ASML 1@1373.55、GOOG 13@285.61；REAL 未平 0。权威 `playbook_exits.db` 507 BOOKED、0 非 BOOKED；entry outbox 0 非 BOOKED；order tracking 无 pending。
- Playbook 当前 after_hours 相位正确，RTH 新入场被拦；EXT 退出 cron 每分钟正常，EXT 盘后新仓由 R1 配置性暂停。

## 2. 最新交易与 R1 验收

### 2.1 2026-12-07 ET 按出场日

| 臂 | 净额 |
|---|---:|
| DA（NEM +15.53 / UBER +27.43） | **+$42.96** |
| EXT（QCOM −296.29 / SNDK −268.71 / NET +49.33 / META +18.63 / MRNA +0.41） | **−$496.63** |
| 合计 | **−$453.67** |

当日新开且已平的部分净 **+$62.00**；GOOG 未平，不能与已平样本混算。QCOM/SNDK 都是 12-03/04 的 EXT 盘后旧仓，在 RTH 开盘跳空止损；SNDK 出场比 SL 低约 6.08%，QCOM 低约 1.02%。其余 trail/BE 平仓相对触发限价均为有利成交，执行链本身没有显示反向错单。

### 2.2 R1 自然窗（审计截止 19:35 ET）

- 盘后新仓=0；暂停审计 5 条（MSFT/PDD/BIDU/BABA/NFLX）。
- 盘前 META/MRNA 照常入场；既有持仓退出链照常；S0 次日有行。
- 截至 19:35 ET 的审计点符合设计；随后 09:05 CST（20:05 ET）S0 终态 cron 已成功，全窗新仓=0、5 条暂停来源完整，R1 自然窗验收通过。

## 3. 最新费后盈亏结构

口径：`source_type=PLAYBOOK_SIM`；净额=`COALESCE(pnl_net, realized_pnl-fees_est)`；剔除 4 笔 2026-09-17 first-run 测试行；近期按 `exit_time` 而非入场日。979/979 行 `pnl_net == realized_pnl-fees_est`，口径对账一致。

### 3.1 全期（975 笔已平）

- 净 **−$6,562.07**，毛 −$1,978.45，费 $4,583.55，胜率约 65.8%。
- **左尾 89 笔（9.1%）净 −$17,536**：`OVERNIGHT_GAP_STOP` 37 笔 −$10,404 + `SL_INITIAL` 52 笔 −$7,131。
- 其余 **890 笔净 +$10,325**，胜率 72.2%，净 PF 2.17。即不是“所有交易都无效”，而是少数左尾吞掉多数正常交易。
- 但全期日聚类 t≈−1.81、11–12 月毛已转负；不得把“剔掉左尾后为正”当成可直接实现的事前策略，因为 exit_reason 是事后标签，现有 ATR/VIX/方向/名义额等特征不可分。

### 3.2 来源/时段

| 人群 | n | 净额 | 等权净 bps | 解释边界 |
|---|---:|---:|---:|---|
| DA | 793 | −$4,362 | −12.9 | 未形成稳定正 edge |
| EXT 盘后 | 43 | **−$1,795** | −109.6 | R1 已切断新增供给 |
| EXT 盘前 | 41 | **+$756** | +35.2 | 历史支持性证据，新制度仍须 RFC-220 前瞻 |

费用主要是 $1.99/腿佣金地板；但 11–12 月毛已经为负，单纯降费或放大名义额不能扭亏。近期首要问题是左尾，不是成交末端的少量滑点。

## 4. DA / 夜盘数据链

- ET 12-07 DA 主批 `complete`：56 候选、40 raw/40 final、20 bridge/20 DB/20 executable，无 missing/unreadable checkpoint。
- 40/40 prompt 实际含 `overnight_change_rate`，但最终分析/bridge snapshot 均丢该字段，属审计血缘缺口；BKV/MRK 的 `+0.00%` 不能区分真平盘与未采集（代码缺数转 0）。**修正 prompt 会改变模型输入，须影子；先补最终产物血缘可作记录侧修复。**
- 夜盘首夜派生摘要：FINAL、84/84 tick、坏行 0、134 symbol、eligible 20；与当日 DA 分析仅重叠 6 只、与发布指令仅重叠 3 只。当前覆盖率不支持“全 DA 池都有整夜趋势”，不得直接接生产。
- `overnight_to_premarket_change_pct` 全部 PENDING，尚未计算或进入 DA；先累计 ≥10 ET 日质量证据，再裁影子对照。
- EXT 盘前新 cohort 从 12-08 起，尚未经过自然窗；不得把历史 +35.2bps 当新制度盈利证明。

## 5. 风险与工程异常（按优先级）

### P0 · 账户风险语义分裂（RFC-223 已批设计、生产未实施）

- 旧 FLAT_ALL 使用账户峰值回撤 3%；SIM AccountCircuitBreaker 峰值线为 5%，因此同一账户 4.56% 时同时出现“FLAT_ALL”与“账户正常”。
- 12-07 09:53 ET 的 FLAT_ALL 目标 NEM 已在 12 秒前由 Playbook 正常平仓；broker-zero 防重保证没有重复卖单。Playbook 仓被旧组合层源头排除，未误平。
- 这不是 alpha 问题。下一步只能按 RFC-223 做 owner-aware Phase 0/契约，再另批“3% 峰值停新仓”；**不授予自动全平**。

### P1 · 重启/告警盲区

- OpenD 冷启动 >30s + `start.sh` 立即失败造成约 2–3 分钟监控空窗。
- `start.sh` 的 `❌ [ERROR]` 不匹配 error_alert 的 `] ERROR:` 契约；常规 health_check 不检查 boot/NRestarts/交易心跳。
- 可落地：有界等待 OpenD、标准化失败日志、外部重启/心跳探测、自动恢复后冒烟。属于可靠性，不宣称提升 alpha。

### P1 · 预算与记账遥测

- GOOG 曾 `query_failed`，随后多次 `remaining_budget_insufficient` 才成交；UBER 也因预算不足延迟。预算不足本身是风险门，**不能为提速绕过**；先补 remaining/open/candidate risk 结构化遥测和短暂 query failure 的有界重试评估。
- NEM/UBER 由 sync recovery backfill 收口，缺正常 execution/slippage 遥测；应补订单级血缘，避免 TCA 样本失真。

## 6. 本轮实际落地（仅记录侧）

S0 两处证据缺陷已修：

1. 同票合并 `sources` 和 `paused_execution`，保留最早决策时点；summary 新增 `n_paused_execution`。
2. 新增 `window_quality.partial_dates`；cron 从 17:45 ET 移到 **20:05 ET**，避免把盘中途快照当盘后终态。
3. cron 备份 `/tmp/crontab_backup_20261208_s0final.txt`，总行数 466 不变；无新 cron、无服务重启、无订单/交易 DB 改动。
4. `tests/test_afterhours_da_lane_shadow.py + tests/test_control_loop_ledger.py`：**26 passed**；`--no-write` 实测 n_paused_execution=5，历史实际盈亏读数不变。
5. **09:05 CST 自然 cron 回执**：成功生成终态，`all_complete=True`、`partial_dates=[]`、`n_paused_execution=5`，5 行均含双来源；MU 勘误修复与夜盘/R1/S0 合并回归 **52 passed**。

## 7. 盈利/降亏的推荐顺序

### 立即保持，不另加变量

1. **R1 盘后停新开仓继续保持**：它正对 EXT 盘后历史出血口；盘前不得误伤。
2. **RFC-220 EXT 盘前自然采样**：这是当前已批准、可能改变毛 edge 来源的主路径；不放大、不转实盘。
3. **entry-confirm forward 继续攒样**：历史延迟确认对 SL_INITIAL 有描述性价值，但前瞻仍 INSUFFICIENT；不得拿回放直接转正。

### 可另裁的下一实验（只选一个）

- 若必须新增机制，优先 RFC-213 的**无 LLM、无未来函数结构 trailing 配对影子**：只比较“最后确认 15m swing anchor”与现行退出，生产不变；≥30 独立仓且 ≥10 ET 日，扣费/滑点、日聚类、误杀赢家一起验收。不得同时改 DA prompt、夜盘输入、止损或尺寸。

### 明确不做

- 不一刀切取消隔夜、不 EOD 减半、不放宽 SL、不摊平。
- 不复活 MFE/EOD 门、固定 TP/右尾参数网格、方向/信心/VIX/开盘窗/最小名义额硬门。
- 不把夜盘涨跌直接变成 DA 买卖信号，不把 SIM 结果当实盘盈利。

## 8. 未验证与边界

- 12 月样本仍小；所有分层是历史描述，不是收益承诺。
- 本次没有直接连接券商重新查询，账实以 position_sync/reconcile/reaper 落盘证据交叉核验。
- 本轮未跑全仓 pytest；仅运行 S0/控制台账及启动冒烟。既有 invariant/ratchet 红项不因本报告消失。
- 任何生产风险阈值、DA prompt、真实退出、EXT 放大或 LIVE 权限仍需明确用户裁决。

## 9. MU 手动实盘仓勘误与夜盘覆盖修复（2026-12-08 09:06 CST）

### 9.1 券商真值

用户指出实仓有手动 US.MU 后，使用 `OpenSecTradeContext.position_list_query(trd_env=REAL, refresh_cache=True)` 只读直查：

- `US.MU / LONG / qty=10 / cost_price=958.5 / nominal_price=675.96`
- `market_val=6759.6 / pl_val=-2825.4 / pl_ratio=-29.48%`
- 本 REAL 查询返回的美股持仓仅 MU 1 只；未执行 unlock、下单、撤单或平仓。

旁证：LIVE `live_position_snapshots` 12-07 为 MU LONG 10、cost 958.5、cur 704.5；`live_deal_records` 保留 11-25 的卖出 10@590 与买入 5@558 等手动流水。券商当前快照优先于旧元数据中的 quantity=5。

### 9.2 先前误判根因

- 先前只查 `ftseek_us_live.db.trade_records WHERE exit_time IS NULL`，得到 0 后误写成「LIVE 未平 0」；手动仓并不保证在该表存在未平行。
- LIVE `open_positions` 有 `US.MU/LONG/MANUAL`，但 `size=0`；其元数据仍残留 11-25 手动计划 quantity=5。它既不是数量真值，也不应被看板的 `size>0` 过滤反向解释为券商空仓。
- `live_reconcile_check.py` 当前按 AUTO_TRADE_ACCOUNT 查询 SIM，并非 REAL 手动仓对账，不能用其 SIM `ok` 反证 REAL 为空。

### 9.3 已落地的记录侧修复

`us_overnight_shadow.load_open_us_symbols()` 原先只读 PLAYBOOK_SIM/LIVE trade_records，因此首夜也漏掉 MU。现对 LIVE 库补充读取**最新 snapshot_date 的 `live_position_snapshots` 非零 US 仓**；不读取 `open_positions size=0` 壳作数量证据。

- 实际解析结果：`['US.AMZN','US.ASML','US.GOOG','US.MU']`。
- `pytest tests/test_us_overnight_shadow.py tests/test_us_overnight_da_input.py -q` → **23 passed**。
- 首个 12-06 夜盘原始文件不回填、不伪造 MU；下一次自然夜盘开始覆盖。
- MU 继续保持 MANUAL 隔离；本次未把它纳入自动退出、未改 LIVE 权限、未重启。

### 9.4 后续边界

- 任何账户总风险/夜盘持仓报告必须区分 `PLAYBOOK_SIM`、`PLAYBOOK_LIVE`、`MANUAL_REAL`，禁止只查 trade_records 后声称「实仓为空」。
- LIVE 看板对手动仓的展示/数量同步属于另一项工程修复；需先定义快照冲突、滞后和手动平仓后的墓碑语义，本批不自动补数量或改墓碑。
- 手动 MU 是否止损/继续持有由用户手动决策；本报告不提供自动平仓动作。
