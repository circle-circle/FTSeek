# DEB-20261202 · 开盘入退出逻辑、时机与表现复核

## 状态

- [x] 09:21–10:08 ET 自然窗只读复核
- [x] 日志 / 指令 / 成交 / 持仓 / MFE-MAE / 费用交叉核对
- [ ] 全天、14:00 cutoff、盘后边界与完整 post-exit path
- [ ] 任何交易参数变更（本轮未实施）

## 1. 总结论

首段执行链和时机正常，确认后 3–5 秒下单；120 秒确认实际 123–128 秒，弃单 144–153 秒含 grace，符合 RFC-141。开盘禁入、early-tight、fee-aware 保本/锁利、迟成交回灌均有真实生产记录。截止 10:08 ET，3 笔已平仓全部净盈利，合计 +$31.01；ARM/TSM 未平，不构成全天收益结论。

优化不能从“今天三笔全赢”或单笔事后最高点直接推出。优先顺序：**修尺子与安全语义 → 缩短迟成交裸奔窗 → 空侧尾部风险/尺寸 → 继续既有退出对照**。不建议放松确认门、单纯拉长 10 秒等待、或因 NTAP 一笔就改 trailing。

## 2. 入场逻辑与时机

| 标的 | 入场方式 | 实际时机/价格 | 复核 |
|---|---|---|---|
| MRVL | HOLDOUT＋VWAP A/B 放行臂 | 09:45:15，SHORT 38@151.28 | 无 120s 等待是实验设计；不是普通门样本 |
| ARM | HOLDOUT | 09:45:30，SHORT 32@176.031 | 迟成交回灌；不是重复单 |
| NTAP | CONFIRMED | 09:47:36，LONG 16@172.76 | delay=128s；确认后约 5s 下单；P1 深跳空 33→16 |
| TSM | CONFIRMED | 09:49:39，LONG 15@373.76 | delay=123s；确认后约 3s 下单；仍在仓 |
| NTES | CONFIRMED | 09:51:57，SHORT 55@104.87 | delay=123s；mid 104.84→104.805 为有利，虽 last-price opp=-0.0669%，mid-mid 同尺判定符合 v2 |

其余：SNDK/COHR/COIN/META/GOOG 经 grace 持续反转后 ABANDONED；GTLB thesis 漂移 6.3%>5% 永久作废；BABA 因已有 LONG 42 股而拦截今日 SHORT。09:45–09:49 无 trigger timeout/busy，22 候选均有解释。

**BABA 语义债**：上游方向感知注释允许反向再入，最终服务按“任意已有仓”拦截；实际结果安全，但指令保持 PENDING 并重复 WARNING（09:45/09:57/10:00）。应明确“只禁新开”还是“先平再反”；前者宜落显式 `position_conflict`/当日终态，后者须另案影子，不可直接自动反手。

## 3. 已平仓表现（净额优先 `pnl_net`）

| 标的 | 出场 | 毛 / 费 / 净 | tick MFE | 毛收益 / tick 捕获 | 评价 |
|---|---|---:|---:|---:|---|
| MRVL | 10:05 SL_TRAIL_LOCK | +25.08 / 4.34 / **+20.74** | 1.5539% | 0.4363% / **28.1%** | 初段 MAE 2.38% 后恢复；紧 1% 影子会亏，ATR 2.5% 在线版本避免误杀 |
| NTAP | 09:55 SL_TRAIL_LOCK | +8.40 / 4.14 / **+4.26** | 0.9580% | 0.3039% / **31.7%** | 触发 173.34→成交 173.285，约 3.2bps；费占毛 49.3% |
| NTES | 10:07 SL_BREAKEVEN | +10.45 / 4.44 / **+6.01** | 0.4577% | 0.1812% / **39.6%** | fee-aware 保本线避免白跑；费占毛 42.5% |

三笔合计毛 +$43.93、费 $12.92（29.4%）、净 +$31.01。费用重要，但近窗更大的出血口是空侧尾部，见 §5。

### 3.1 退出时序并非裸奔

入场后前 5 分钟仅跳过普通退出检查，保留 4% 灾难兜底（`exit_monitor_flow.py:503-528`）；原始 SL 硬兜底仍在（:530 起）。09:45 后新仓已过开盘冷却，early-tight 在首个约 5 分钟检查点生效；今日 MRVL/ARM/TSM/NTES 均由 5–5.8% reprice SL 收到 ATR 上限 2.5%，日志明确，非暗改。

### 3.2 trailing 有优化信号，但不足改参

近 11-20→12-02 的 10 笔 SL_TRAIL_LOCK，tick 捕获均值 55.7%、中位 55.5%，8/10 低于 60%；今日 MRVL/NTAP 为 28.1%/31.7%。MRVL 自然 `_exit_shadow` 中若干更松变体理论 profit_pct 0.77–1.26%，高于实际 0.436%；但影子价非保证成交、n=1，且既有右尾退出调整已有多次否定证据。**只纳入现有 RFC-188/exit-shadow 结算，不新造门、不直接放宽。**

### 3.3 归因尺子需先修

`trade_attribution.py:290-307` 用 `lock_ratio=pnl/max_profit`，却把 `lock_ratio` 印成“利润回吐/严重回吐百分比”。NTAP 的 32% 实为保留率，真实回吐约 68%；MRVL 同理 28% 是保留率。`mfe_pct`（bar）与 `mfe_tick_pct` 亦不同（NTAP 1.5137 vs 0.958），评价 adaptive trigger 应用 tick/触发轴并并列披露。事后最优价产生“入场过晚/出场偏早”只能作描述，不能直接当可调参证据。

## 4. 执行层优化：异步迟成交回灌优先于延长等待

ARM 实际 entry=09:45:30、LateFill 回灌=09:46:04（约 34s）；NTES 实际 entry=09:51:57、回灌=09:52:44（约 47s）。这段券商已成交而本地证据未闭合的窗口值得压缩。既有配置记录 15s 等待曾使 UNCONFIRMED 恶化且未改善回读，故 **保持 10s，走异步 deal/order event＋PositionSync 加速**，并持续量测 broker deal→local booking→exit-monitor-visible 三段延迟。

## 5. 表现层面的主问题：SHORT 尾部而非高胜率

2026-11-20→12-02，DA-only、PLAYBOOK_SIM 已平仓 32 笔：28 笔净盈利，但总净 **-$273.37**（毛 -$138.37、费 $135.00）。4 笔净亏损全部 SHORT，合计 **-$881.66**：

- BABA OVERNIGHT_GAP_STOP -$383.64；
- GS OVERNIGHT_GAP_STOP -$215.50；
- BA OVERNIGHT_GAP_STOP -$181.07；
- AMD SL_INITIAL -$101.45。

三笔隔夜跳空合计 -$780.21。描述性结论是“胜率被少数尾部亏损压倒”，不是证明所有隔夜单都差；既有裁决已否定简单取消隔夜。**优先预注册 SHORT×隔夜×事件/gap 风险分层与尺寸/资格研究，不一刀切 EOD 平仓，也不靠再加一个普通入场门解决。**

MRVL 另有语义漂移研究点：planned 147.6→fill 151.28（约 +2.49%），文本失效价 153.67 在持有 5.3min 被穿，但之后恢复并净赚；说明 LLM 文本 invalidation 不能未经影子直接硬化。应按 FADE_SHORT archetype 检查 reprice 后 thesis/失效契约是否仍成立，而非全局收紧 5% 漂移门。

## 6. 确认门不得凭今日小样本放松

`entry_confirm_forward_latest.json`（本日前结算）仍 `INSUFFICIENT`：treatment resolved coverage=89.38%、holdout=90%，低于 95%；net/resolved assignment 点估计 treatment -$13.11 vs holdout -$7.72，日配对 CI 跨 0。今日确认臂已平仓 NTAP/NTES 均净赚、HOLDOUT MRVL 也净赚，不能替代前瞻配对。保留 20% holdout 与现有尺子，待结局覆盖达标再裁。

## 7. 组合风险层语义不一致（安全项，不等于立即全平）

09:46 `PositionMonitor` 报 `FLAT_ALL 触发但 managed 持仓为空`，因为累计 peak→equity 回撤约 3.2% 超过通用 3% 线，而 Playbook 仓被该层结构性排除；同时 `AccountCircuitBreaker` 报“账户正常”、capital water=green，新仓仍按独立规则执行。Playbook 自有 portfolio backstop 当前是检测/告警设计，不能虚构为已自动强平。

**不能直接把这个 FLAT_ALL 接到 Playbook 全平**：累计回撤长期高于 3% 会导致每日误清。先统一累计/日回撤口径、层职责和 entry/exit 一致性，验证 portfolio backstop 告警与故障演练；若接强平，必须复用逐仓 close+簿记路径并另行裁决。

## 8. 可执行优化清单（本轮仅建议）

1. **修尺子（低交易风险）**：回吐%改 `(1-lock_ratio)`，并列保留%；报告同时给 tick/bar MFE、实际 qty 与 `execution_risk.risk_amount_at_fill`。
2. **缩短成交不可见窗（工程/安全）**：异步成交回报与同步加速；不延长阻塞等待。
3. **消除 BABA 类重复 WARNING（状态语义）**：明确反向冲突政策与终态/skip_reason；不直接允许自动反手。
4. **空侧尾部专项（收益主轴）**：SHORT 隔夜事件/gap 分层、尺寸与失效契约，预注册净额/尾部双目标；禁止一刀切隔夜。
5. **trailing 继续现有对照（观察）**：重点看 tick 捕获、净额、post-exit path；今日低捕获仅入样，不调参。
6. **组合风险治理（安全）**：先统一 FLAT_ALL/AccountCircuitBreaker/portfolio-backstop 语义，再讨论任何自动处置。

## 9. 边界与操作记录

审计截止约 10:08 ET；ARM/TSM 未平，未做完整 post-exit 和全日统计。全程 SQLite `mode=ro`+`query_only`、日志/现有影子只读；零代码/config/DB 写入、未重启、未人工下单、未推送。仅新增本 DEB 并更新 handoff，未提交。

## 10. 优化落地策略复核（后续用户「继续分析检查优化落地策略」）

### 10.1 新证据与纠偏

- **方向偏斜不得复活**：C15 已 KILLED。10-08→10-29 的硬拦反事实剔最大单笔后净额近零，confidence 排序无预测力；AMD/BA 的 `would-skip` 只能入既有台账，不能据此恢复硬闸。
- **W_WEEK 的真实问题在经济性，不在修复率**：现报 n=110、repair=65.5% 符合旧 B15 维持线，但净 -$6,492.42。按当前 `exit-ca4487172a6f` 退出版本切分，n=72/28 日净 -$4,806.26；日聚类均值 -$73.95、CI80[-110.07,-37.83]、MDE80=59.63，效应>MDE。LONG n=58/23 日净 -$4,583.33，均值 -$88.04、CI80[-127.59,-48.48]、MDE80=65.24；SHORT n=14/9 日点估计略正且不足 MDE。因此裁审靶点是 **W_WEEK LONG 水下多日豁免**，不能写成 SHORT-only。
- **但 EOD 强平未证明更好**：用本地日 K 首次收盘价做独立反事实，72 笔仅 49 笔通过 EOD 水下标记校验（20 笔 mismatch、3 缺 bar）。配对内 EOD-close 比实际 W_WEEK 总净额再少 $1,117.15；LONG 仅 +$39.86 且由 NVDA 单笔 +$671 主导，SHORT 多数也是持夜较优。覆盖不足且有集中度，故 **不停用、不改 `loser_overnight_*`**；剩余研究杠杆是入场质量/尺寸/风险预算。
- **TCA 原料新鲜、生产报表陈旧**：`execution_tca.jsonl` 持续至今日，但 `execution_tca_latest.json` 停在 11-19 且无每日 cron。临时输出 `/tmp/execution_tca_review_20261202.json` 实测 143 笔/28 日，已既有样本门；planned→exec 平均不利漂移 97.62bps，exec→fill -4.39bps，planned→fill 93.23bps。主要问题在计划锚与 reprice，而非最后成交几跳。
- **漂移不可直接做门**：drift 桶中位净 bps 多为正、日聚类效应均低于 MDE、无单调性；FADE_SHORT/PULLBACK_LIMIT 都有约 90–110bps 漂移。RFC-163 已 rejected，不能用本分析变相重开。

### 10.2 推荐分批实施（每批独立提交/回滚）

**批次 A：纯测量与展示先行（不修改交易决策）**
1. `trade_attribution.py:290-307`：保留率与回吐率分开打印；新增 LONG/SHORT、>70%/40–70%/<40% 契约例。服务模块改动须重启＋启动冒烟，虽无交易行为也不绕过。
2. 报告读取实际 `entry_fill.requested_qty` / `execution_risk.risk_amount_at_fill`，不要把 NTAP 降仓前 33/$285.45 当实际 16/$134.72；planned→reprice→fill 三锚并列。
3. 既有 `execution_tca_report.py` 增加每日只读报表载体，登记日志/cron 台账；先恢复新鲜报表，再评估新增字段。

**批次 B：SIM 迟成交可见性（工程时序，独立开关）**
1. 现有链：SIM deal 已到 `live_deal_push._handle_push` 后被丢弃；`PositionSync.request_immediate_sync()` 已存在（5s debounce），Playbook 入场侧未调用。
2. 第一步只加探针，实测 SIM 推送覆盖；第二步在 `app/web_dashboard/live_deal_push.py` SIM 分支按 order/deal 去重后调用既有 `request_immediate_sync()`。**推送线程不簿记、不查 broker、不写 Playbook 表**；不复用下单 ctx 挂 handler，不把 SIM 写入 live_deal_records。
3. 可选兜底是 `_confirm_order_filled` 超时后 nudge，但不能替代成交时刻推送；先量测 `_sync_loop` 清请求竞态和空持仓早退，不顺手改顺序。
4. 基线 `exec_gate_audit.jsonl` late-fill n=20，p50≈35s/p90≈50s，另有 136354s 跨日异常须单列，不用均值。拟议验收：推送覆盖≥95%、p50/p90 至少减半、exit-visible≤booking+15s、零重复 booking/孤儿仓；样本门与判据在启用前写成正式预注册。
5. 回滚=独立 nudge 开关置 0＋重启＋冒烟；不得用 `FTSEEK_LIVE_DEAL_PUSH=0`（会连 REAL 推送一起停），不得延长 10s 等待。

**批次 C：BABA 冲突只做语义整理**
- 最终拦截在 `playbook_service.py:1840-1878` 的方向不敏感 duplicate guard；上游 `auto_execute_flow.py:694-704` 是方向感知，两者语义不一致。
- 第一档只返回 `position_conflict_kind=same_direction|reverse` 并按指令去重告警，不写 DB；第二档可写非终态 metadata。
- **不写 skip_reason、不新造 execution_state、不终态化反向、不直接方向感知放行**。反手若要做，必须另立先平后开两腿 RFC/影子。

**批次 D：组合风险只分阶段，不直连全平**
- 当前 3% 通用 FLAT_ALL / SIM ACB 5% / capital green 5% 并现；3–5% 区间的“FLAT_ALL＋NORMAL＋GREEN”是口径冲突。
- 阶段 0 只记 would_flatten；阶段 1 用 Playbook per-arm backstop 独立归因；阶段 2 dry-run intent；阶段 3 经裁决后才在 SIM 复用逐仓 close+book 路径；REAL 永远默认关闭且须用户签字。
- 不得在生产调低阈值做演练，不得用 legacy `execute_close_fn` 平 Playbook 仓。

### 10.3 推荐实际下一批范围

若进入实施，**第一批仅做批次 A＋批次 B 的只读 SIM 推送探针**，不同时改 W_WEEK、trailing、entry-confirm、方向偏斜或任何价格门。B 的 nudge 正式开启、C 的 DB 状态化、D 的任何 dry-run/执行都应分别另批。

### 10.4 当前边界

本轮新增分析均为只读；TCA 仅写 `/tmp/execution_tca_review_20261202.json`。生产 `app/ scripts/ config/` 未改，未重启、未下单。今日后续又有 ARM +$45.01 平仓，截止约 10:26 ET 已平 4 笔净 +$76.02、TSM/AMZN 未平；这不改变上述小样本纪律。

## 11. 实施落地轮（2026-12-03 00:08 CST；用户明确授权）

### 11.1 已落地范围

1. `app/analysis/trade_attribution.py`：`lock_ratio` 改为正确显示“回吐% / 保留%”，不再把保留率误标成回吐率。
2. `app/playbook/feishu_push.py`：
   - 毛盈亏/费用/套牢名义额优先用 `execution_risk.fill_quantity`、`entry_fill.observed/dealt/requested_qty`，旧记录回退 position_size；
   - 实际风险优先 `execution_risk.risk_amount_at_fill`，旧记录回退 risk_amount；
   - 已成交单显示 planned→reprice→fill 三锚；
   - 指令无 tick MFE 字段，故盘后 MFE/捕获率明确标 **bar MFE**，不伪造 tick 双轴。
3. `app/web_dashboard/live_deal_push.py`：SIMULATE deal 增加 `SIM_PROBE` INFO 日志，保留 symbol/order/deal/create_time/ctx；不写 REAL 库、不通知、不调用 PositionSync、不下单。nudge 未实现/未启用。
4. 新鲜 TCA：系统 cron `14 6 * * 2-6` 调既有 `execution_tca_report.py`，正式 `data/shadow/execution_tca_latest.json` 已刷新；台账 CONTROL-LOOP-LEDGER §10、注册表当前 eval_on_demand=False，历史 verdict 不改写。PERMANENT_MEASURE/无毕业门不变。
5. crontab 改前备份 `/tmp/crontab.backup.20261202T155328Z_before_execution_tca`；回滚=删该 cron 行，应用代码 revert＋重启＋冒烟。

### 11.2 验证结果

- 核心测试 `test_trade_attribution_efficiency.py / test_playbook_feishu_push.py / test_rfc078e_live_deal_push.py / test_execution_tca_shadow.py`：**59 passed**。
- 控制环/注册表/迟成交/推送等消费方面：**257 passed**；随后一次扩大合跑出 1F+5E（exit-recovery 外部调用与时区夹具），未掩盖：核心失败是新增测试最初未给 MFE 夹具，修正后 59 绿；`test_playbook_pipeline.py` 隔离 **74 passed**、`test_exit_recovery.py` 隔离 **40 passed**，符合既有顺序/夹具污染，不修改无关测试。
- 全棘轮家族：**31 passed / 2 failed**，仍仅既有 `except=901>897`、`pipeline=3793>3700`。本轮一度新增 3 个 except 分支，已重构成显式默认返回并回落至 901，未抬基线。
- `py_compile` 与 `check_undefined_names.py` 通过；scoped `git diff --check` 通过。全树 diff-check 仍会撞他人 Obsidian WIP 的 trailing whitespace，本批未触碰。
- 真实 NTAP 只读渲染：16 股毛 $8.40/费 $4.14/净 $4.26；三锚 $171.20→$172.99→$172.76；bar MFE 标签可见；未发送推送。
- `systemctl restart ftseek-us`＋`startup_smoke_check.py --wait 90`：**8/8 PASS**（Config/漂移/热载/SSOT/双臂/退出快环/独立入场/零 Traceback-CRITICAL）；MainPID 727866→778369，NRestarts=0。
- 重启后 BABA1952/TSM1970/AMZN1972 的 id/direction/qty/entry/entry_time/decision_id 逐项不变，今日交易数未因重启增加；无在途退出。服务 active。

### 11.3 未验证与后续

- 重启后尚无自然 SIM deal，`SIM_PROBE` 自然覆盖/双 ctx 去重/券商 create_time 质量待下一笔真实成交；单测不替代生产证据。
- 首次自然 TCA cron=2026-12-03 06:14 CST，待核 `logs/execution_tca_report.log` 与 generated_at。
- 未跑全仓 pytest；本批是报告/日志/时序测量，不构成收益提升证据。
- nudge 正式开启、BABA 状态整理、FLAT_ALL 影子/dry-run、W_WEEK/退出参数变更均不在本次实施范围。
- 未提交/未推送；他人 WIP 未触碰。
