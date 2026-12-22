# DEB-20261208 · SIM 小赢大亏结构性改进：隔夜跳空预算实臂

> **议题状态**：用户已批准 SIM 落地；实现、隔离验证、独立复核与自然窗证据按本文件追加，不改写历史轮次。
> **决策凭据**：用户「同意，不能只是继续观察，当前SIM模拟交易模式，可以分析和落地方案逻辑」。
> **正式方案**：`docs/decisions/RFC-225-sim-overnight-gap-budget-canary.md`。

## 1. 问题不是胜率，而是 payoff

现有简报 `data/shadow/sim_risk_briefing/latest.json`：滚动 14 ET 日 64 笔、净 −$1,493.24、胜率 78.12%；按 exit_reason 分组重算，平均净赢约 +$25.32、平均净亏约 −$197.07。静态盈亏平衡（假设胜率与平均盈利不变）要求平均亏损 ≤约 $90.5；因此首选压缩左尾，不继续追求更高胜率或先放宽 trailing。

近两周 `OVERNIGHT_GAP_STOP` 9 笔 −$2,427.31。该族含真跳空和盘中漂移，本方案只针对隔夜跳空尾部，不宣称治疗全部 SL 亏损。

## 2. 裁决：低风险臂提前进入 SIM-only canary

- 采用既有 B4 的 0.15% 权益 q99 预算低风险臂，不从 0.15/0.30 中事后换参。
- 这是用户知情批准的顺序调整：不再等原 record-only 样本门后才让 SIM 执行。
- 仅收盘前 20–10min 部分减仓；预算要求 0 股时不自动全平。
- 不改入场、方向、SL/BE/trailing、REAL 权限、手动仓、ACB 5% 线。
- 不次日自动回补；实臂与原 B4 回补型反事实分代，禁止混算。

## 3. 实现选择：补安全部分减仓，不走旁路

核查发现原 Playbook durable exit 只接受整仓 owner 数量；Dashboard/main pipeline 虽有部分平仓，但不符合 Playbook 唯一管线和 durable recovery 契约。因此没有旁路下单，而是：

1. `overnight_gap_budget.py` 持有共享 q99/预算纯函数、SIM owner、部分减仓簿记与最终合并规则；
2. `exit_lifecycle.py` 只允许指定 SIM reason 的 RTH partial scope，REAL/其他原因/ETH fail-closed；
3. `pipeline.py::_book_playbook_exit_result` 分流部分减仓回执；FILLED_UNBOOKED 可恢复，ACK 重试按 intent 幂等；
4. 原仓保持开放并同步 remaining，最终平仓合并减仓腿，不新增伪策略交易、不漏记费用；
5. 退出监控中 SL/MOM/异常价格优先，减仓或挂起后本轮停止，下一轮重新读 remaining。

## 4. 验证记录

### 4.1 首轮

- B4 + 原 exit lifecycle：**139 passed**。
- canary + B4 + exit lifecycle + exit recovery + 多腿费用：**204 passed**。
- 实臂无回补结算器：**6 passed**。
- 真实数据库+假券商 dry-run：AMZN 21→10（trim 11）、GOOG 13→7（trim 6）、ASML 1 不动；target_env 全 sim，零真实订单。
- 激活前实臂报告 events=0/pending=0。

### 4.2 边界补测与棘轮

- 增加 0 股不全平、ETH 拒绝、ACK 在后续全平后幂等恢复等用例。
- canary+多腿费用重点面：**27 passed**。
- `pipeline.py` 通过把逐腿证据读取移入新模块，行数降回本批开工记录的 **3842**；相对历史 3700 基线仍是既有红，本批零净增长。
- 全套棘轮首轮 **133 passed / 3 failed**：except 897→931、pipeline 3700→3863、position_sync W6 14→15。后两者/计数含其他 WIP；本批新增 except:pass=0，position_sync 未触碰。pipeline 已进一步拆至 3842，终轮复跑结果见部署记录。
- 全仓 `git diff --check` 另有 obsidian_vault 多个既有 trailing whitespace；本批目标文件 focused diff check 通过，不修改无关 vault 文件。

## 5. 经济评价口径

`scripts/overnight_gap_budget_canary_report.py` 逐事件比较：

- 实际：减仓后 remaining 在触发参考价→次日日K open 的跳空 PnL；
- 对照：当晚 qty_before 不减少的同段 PnL；
- 成本：真实减仓退出腿费用 + 相对触发参考价的方向性滑点；
- 无次日回补、不把原入场费或后续最终平仓费重复计入；缺费用 ⇒ delta_net=NULL；
- 报 Σdelta_net、winner_miss、剔最大绝对贡献事件；最终原交易的合并净额另由 trade_records 验证。

最低观察框架 ≥30 position-nights ∧ ≥10 ET 日；正式结论还须日聚类/MDE和稳健性，不因单日少亏就宣称成功。

## 6. 独立复核与返修（先复核、后激活）

独立只读审查首轮发现 F1–F9，其中高优先级问题在激活前全部返修：

- **F1 同步竞态**：position_sync 可先写 open_positions.remaining。现接受 trade/open 两账本各自 current→remaining 的合法两态，校验不可变身份，CAS 失败仍拒绝；回归 `test_position_sync_may_advance_open_position_before_booking`。
- **F2 最终平仓 ACK 重放**：receipt replay 移到 current-quantity 校验之前；最终合并恢复 original_qty 后重放返回 False 并继续 ACK，不再永久 HELD。回归 `test_final_close_ack_replay_after_partial_combine`。
- **F3 身份归一化**：订单号两侧 `str(...or '')`，owner quantity 不再 int 截断；覆盖 NULL+10.5 股。
- **F4 原影子污染**：已有 canary events 的交易不记原 B4 新夜，标 `sim_canary_separate_ledger_rfc225`；report 不再给该仓生成双臂。历史夜照常结算。
- **F5 热循环成本**：27MB 日K与 lane median 按 path+mtime_ns+size 缓存，不逐仓逐轮重算。
- **F6 版本双写**：RULE_VERSION 收敛到 `exit_lifecycle.SIM_GAP_CANARY_RULE_VERSION` 单源。
- **F7 入场费重复**：completed_totals.fees 改为仅退出腿；最终按 original_qty 只估一次入场订单，再叠加各退出订单。单次与两次减仓均有数值钉。
- **F8/F9**：无 intent 的拒绝不跳过正常退出规则；开关关闭时不构造 dual broker；告警集合加上限。
- 外部平仓路径也合并此前减仓的 gross/quantity/加权 exit；费用证据未知则不伪造 net。

返修后 canary/report/B4：**47 passed**；上述项目+exit lifecycle+exit recovery+多腿费用+external close+控制环：**233 passed**。
棘轮终轮仍为既有 3 红（except 931>897、pipeline 3842>3700、position_sync W6 15>14）；本批新文件 W4 已修到消失、pipeline 本批零净增长、未改任何基线。

**剩余边界**：MARKET 终态短量仍沿用既有 lifecycle HELD/人工复核，不自动把部分成交量记成完整减仓；预算要求全平或单股仓不执行，这是明确的未覆盖人群，不宣称全部尾部风险已消除。

## 7. 部署与自然窗

- **独立复核终轮**：F1/F2/F3 原复现全部通过；F4/F5/F7 修复确认。追加收敛=trade_records 不接受“remaining 但缺事件”的歧义态，只有 open_positions 接受同步两态；元数据丢失时 fail-closed，不重加 gross/fees。最终聚焦 **48 passed**，部署门总面 **234 passed**。
- **激活**：`.env.us OVERNIGHT_GAP_BUDGET_SIM_CANARY=1`；重启前 3 个 SIM 持仓 AMZN21/ASML1/GOOG13、playbook_exits 未结算 0。2026-12-08 15:14 CST `systemctl restart ftseek-us`，MainPID 25641→35189、NRestarts=0，启动冒烟 **8/8 PASS**。
- **激活后实证**：进程目标键=1；三仓数量逐字不变，trade_records=1331/max_id=2000，exit_intents 507 BOOKED/未结算 0；启动段 journal err=0、零 Traceback/CRITICAL。夜间非触发窗，零 canary 订单属预期。
- **最终提交码复验**：15:45 CST 再次重启加载向后兼容修正，MainPID=38540、NRestarts=0、目标键=1、未结算出场0，冒烟再次 8/8 PASS。
- **首个自然窗**：2026-12-09 04:40–04:50 CST（ET 12-08 15:40–15:50）。届时按实时价重算，不把激活前 AMZN11/GOOG6 dry-run 当实际成交；验收订单回执、remaining、下一 tick 幂等、原 SL/BE/trailing 继续。
- **未验证**：没有实际 canary 成交，没有经济改善证据；MARKET 终态短量等既有 lifecycle 残余仍走 HELD/人工复核。回滚=env置0+restart+冒烟，历史减仓不反向补仓。

## 8. 首个自然窗验收（2026-12-09 只读核查，ET 12-08 场）

- **实际两笔、各一次**：GOOG trade2001 17→7（trim10），AMZN trade1972 21→9（trim12）；ASML1未触。每仓 events 恰好1、各自单一 MARKET leg、FILLED_ALL、BOOKED+ACK；当前在途0。GOOG旧trade2000于07:06 ET以SL_BREAKEVEN费后+$9.12正常平仓，07:37新EXT仓2001才建立；旧仓平仓+新仓减仓不是同仓重复减。
- **成交**：GOOG ref281.64/fill281.675（有利约$0.35）；AMZN ref259.67/fill259.57（不利约$1.20）。计划后q99尾部=$127.35/$129.42，均≤预算$143.24。
- **活体竞态验证**：PositionSync先于簿记把GOOG17→7、AMZN21→9；F1修复接受open_positions合法remaining，随后正常簿记，未卡死、未重复发单。GOOG约36s、AMZN约66s完成证据回流，均<120s告警宽限。
- **券商直查**：SIM AMZN9/ASML1/GOOG7，与trade_records/open_positions一致；当前服务MainPID121239 active，01:07:58 CST后续重启以来journal err=0，健康检查连续OK。
- **结果边界**：ET12-08已平仓仅GOOG旧仓净+$9.12；两笔减仓gross=-$112.91、退出估费≈$4.19属于既有浮亏转已实现，保留在原仓最终合并，不把它与已平仓数混拼成“全天收益”。实臂报告pending=2，次日日K未出，**经济改善仍未知**。当前SIM equity≈$95,456.52、峰值回撤≈−4.543%，5%线未改。
- **报告缺口**：`sim_daily_risk_briefing`仍沿用“B4全record-only/生产另批”旧脚注，未展示RFC-225两实臂事件；属展示层滞后，不影响执行/账本，后续只读展示修正应单列，不改策略。
- **频率结论**：当前是每原交易×ET日一次决策+一个durable intent；跨日可重新评估，同一intent未来若限价回退可有多执行腿但经济决策仍一次。不建议一晚反复减仓；后续候选=实臂日报可见性、allowed0/单股超预算人群的入场前隔夜资格，以及组合相关跳空预算，均须独立变量另评。

## 9. 用户收紧为每仓生命周期一次（2026-12-09）

- **新裁决**：用户「是否可以先限制只减仓一次？避免多交易日反复减」⇒ 将原“每原交易×ET日一次”收紧为“每原交易生命周期一次”。AMZN1972/GOOG2001已有事件，后续日期不再减；未来同股新开仓是另一笔原交易，最多一次。
- **实现**：`request_trim` 在日期计算后、DB/日K/券商前检查持久化 state；`status=BOOKED` 或 `events` 非空即返回 None。不再以 `last_booked_date_et==当天` 作为唯一闸门。正常SL/BE/trailing/全平不受影响。
- **验证**：新增 `test_booked_position_never_trims_again_on_later_day`，跨日且价格变化仍零DB/日K/券商动作；canary+report+exit lifecycle+控制环 **151 passed**。本项为纯收紧，无新增出场类型。
- **部署**：10:32 CST重启，MainPID=167720、NRestarts=0，冒烟8/8；AMZN9/ASML1/GOOG7不变、在途出场0、journal err=0。账本按原交易生命周期判断，不是同股票账户级永久禁令；新仓另计一次。已提交版本f7a6ca9a8之后本次修改未提交。

## 10. 复核轮（2026-12-10 只读审计）：日内即平仓位被减仓＋报告反事实样本污染（待裁，零生产改动）

> 用户「分析最近美股交易链路…核查所有修复和优化是否合理正常生效」。本轮只读复核 RFC-225 实臂，发现一个**设计边界缺口**：canary 会对「当日即平、永不隔夜」的仓位减仓，且报告把这类仓位错当隔夜反事实结算。纯 .md 落档，不改 code/config/cron/env；修复须影子/另批＋用户裁。

### 10.1 活体证据（MSFT trade 2007，SHORT，日内 FOMC 单）

- thesis 逐字：「…12:00ET前未触发即作废、**不留过14:00 FOMC**」＝日内单，主观上永不隔夜。
- 时间线（ET 12-09）：entry 10:01:03 @465.62 ×8 → **canary trim 15:40** 1股@455.47（intent `cda130e6f3ac4150b456f55816049553`、order `8453074`、qty_before 8→remaining 7、exit_fee 1.993）→ **PRE_CLOSE_EXIT 15:52:38**（order `8453086`，余 7股@457.05，`broker_qty_before=7→after=0`）。
- 终态合并是**设计内**（§8）：trade_records.quantity 恢复原 8、exit_price 混合 VWAP `(1×455.47+7×457.05)/8=456.8525`、realized_pnl `(465.62−456.8525)×8=70.14` 逐字相符。**非数量 bug**（AMZN1972 同形态：broker 9→0、混合 259.0814、pnl −106.44 相符）。
- 报告 `pending=[{2007,12-09},{2014,12-09}]`：MSFT2007 当日 15:52 已全平、**从未隔夜**，却仍待「次日日K」结算。

### 10.2 缺口 A（执行侧）：对永不隔夜的仓位减仓＝冗余成本＋烧掉生命周期闸门

- `request_trim`（`app/playbook/overnight_gap_budget.py` L397–440）闸门＝enabled/source_type/decision_id/`minutes_to_close∈[10,20]`/lifecycle-once/qty≥2/equity/kline/gap 预算；**无「已排定当日 pre-close 退出 / 日内 thesis / 永不隔夜」过滤**。调用方 `app/playbook/pipeline_parts/exit_monitor_flow.py` L693–710 注释「SL/MOM 硬退出已在上方优先」，但 PRE_CLOSE_EXIT 是 15:52 的**排定**退出，15:40 减仓窗在其之前 ⇒ 先减 1 股、12 分钟后其余 7 股仍被 pre-close 全平。
- 本例冗余净成本≈**−$0.4**：提前 12 分钟回补 1 股的有利漂移 `(457.05−455.47)×1=+1.58` 被减仓腿费 `1.993` 抵消（滑点 +0.13 有利）。金额小，但**系统性**：每个日内即平仓位都会多一条退出腿，且把「每仓生命周期一次」闸门烧在一个本不隔夜的对象上。

### 10.3 缺口 B（测量侧）：报告把日内仓位错记成隔夜跳空反事实 ⇒ 污染 RFC-225 经济样本

- `scripts/overnight_gap_budget_canary_report.py::run`（L92–115）SQL **SELECT 了 exit_reason 却从未使用**；`settle_event`（L25–56）对任何有 event 的仓一律用 `next_open` 算 `move=(next_open−reference)×sign`、`delta=move×(remaining−qty_before)`。
- MSFT2007 一旦 12-10 bar 落库即被结算：actual=move×7、baseline=move×8，把「1 股 12 分钟日内漂移」错记成「1 股隔夜跳空暴露」。若 12-10 MSFT 低开（空头有利）→ 记 fake `winner_miss`；高开 → 记 fake 节省。**两臂都不隔夜**（无 trim 时 pre-close 也会 15:52 全平 8 股），正确反事实应是 ~12 分钟日内漂移＋腿费差，而非隔夜 gap。⇒ 经济评估样本被污染。

### 10.4 PDD2014 是合法隔夜事件，但结算被额度阻塞（与 full-chain DEB §19 交互）

- PDD2014 LONG 42→29 @88.77（trim 13、fee 2.0628），仍持仓、真隔夜 ⇒ pending 正常，需 12-10 bar。
- 但 PDD 日K replay/provider 均停 **12-07**（quota 300/300，full-chain §19.3）⇒ 12-10 bar 短期无法落库 ⇒ **PDD canary 结算停滞**至额度释放（~12-15）或备用源。这是 F3 额度问题对 RFC-225 测量的直接反噬。

### 10.5 复核确认正常项（不改）

- lifecycle-once ✓：MSFT/PDD 各恰 1 event，跨日不重减（§9 收紧生效）。
- 首窗 AMZN1972/GOOG2001 结算 ✓：`aggregate Δnet +10.96 (n=2)`、ex-max −3.30、winner_miss 1/2；GOOG Δnet +14.262、AMZN −3.30。**单夜反事实非因果证明，n=2<30 不下结论**（报告 interpretation_guard 同此）。

### 10.6 修复方向（均待影子/DEB＋用户裁，本轮不实施）

- **(b) 测量侧先行（修尺子，scripts-only，不改执行，更便宜安全）**：report `run()` 对 `exit_time` 与 event `date_et` 同 ET 日且收盘前退出（或 `exit_reason==PRE_CLOSE_EXIT`）的事件**排除/单列** `intraday_exit_excluded` 计数，不再当隔夜反事实结算。先止住样本污染。
- **(a) 执行侧另议**：`request_trim`/调用方跳过「已排定当日 pre-close 退出/日内 thesis」仓位。难点＝机械判定「日内单」（thesis 文本解析脆弱；耦合 pre-close 退出谓词有侵入性）。属行为变更，须影子先行＋一次一变量。
- 推荐顺序：先 b（修尺子）后 a（行为），各自独立变量。**本轮零生产改动。**

### 10.7 凭据 / 验证 / 未验证

- **凭据**：本节（追加，不改写 §1–§9）；HEAD `18fad802c`＋既有 canary WIP；零 code/config/cron/env 改动。
- **验证（可复跑）**：`sqlite3 "file:data/ftseek_us.db?mode=ro" "SELECT id,direction,quantity,exit_price,realized_pnl,exit_reason,metadata_json FROM trade_records WHERE id IN (2007,2014,1972)"`；`PYTHONPATH=. ./venv/bin/python scripts/overnight_gap_budget_canary_report.py`（pending=[2007,2014]、aggregate +10.9618/ex-max −3.3002）；代码锚点 overnight_gap_budget.py L397–440、exit_monitor_flow.py L693–710、canary_report.py L25–56/L92–115 逐处核对；MSFT 混合价/PnL 算术逐字相符。
- **未验证**：12-10 MSFT/PDD 日K（quota 阻塞）；缺口 a/b 的任何修复效果；RFC-225 经济改善（n=2 单夜反事实，不得宣称）。**复核确认缺口存在 ≠ 已修复；不得宣称 canary 经济有效或样本已洁净。**

### 10.8 F1-b 已实施（2026-12-10 用户「按建议执行合理根源优化方案」；scripts-only 修尺子，无重启）

- **授权与边界**：用户批准按建议执行根源优化。F1-b 属「修尺子（度量/校准修复）」白名单——只改报告分类口径，**不改任何下单/退出行为、无服务重启**（脚本经 cron/手动调用即生效），不触碰他人 app/ WIP、不触发重启高压线。F1-a（执行侧过滤）仍属退出行为变更，须影子先行＋另批，**本轮未做**。
- **改动**：`scripts/overnight_gap_budget_canary_report.py::run` ① SELECT 增 `exit_time`；② 机械判定 `exit_day = str(exit_time)[:10]`，若 `exit_day == event.date_et`（当日即平 ⇒ 从未持有到次日开盘 ⇒ 隔夜反事实无效）则该事件**单列** `intraday_exit_excluded`（带 trade_id/symbol/date_et/exit_reason/reason=`same_day_exit_no_overnight_exposure`），**不静默丢弃**、不入 events/aggregate；③ interpretation_guard 增排除口径说明。仍持仓（exit_time 空）/次日退出者照常结算或 pending。schema 保持 v1（纯增字段，无程序消费方解析，shadow_registry 仅文本注）。
- **验证**：新增 6 测试（当日即平排除/次日退出仍结算/持仓无bar=pending/持仓有bar结算/混合cohort仅计隔夜/非SIM忽略）；`pytest tests/playbook/test_overnight_gap_budget_canary_report.py tests/playbook/test_overnight_gap_budget_canary.py` **31 passed**＋`tests/test_overnight_gap_budget_shadow.py` **24 passed**；`git diff --check` 净。
- **自然数据复跑**（`PYTHONPATH=. ./venv/bin/python scripts/overnight_gap_budget_canary_report.py`）：events＝AMZN1972 −3.3002 / GOOG2001 +14.262（**不变**）；pending＝**仅 PDD2014**（合法隔夜，待 12-10 bar）；`intraday_exit_excluded`＝**MSFT2007 PRE_CLOSE_EXIT**；aggregate events 2 / settled 2 / +10.9618 / ex-max −3.3002（**合法隔夜样本完整保留**）。⇒ 污染样本（MSFT2007）已剔出且透明可查，合法事件零误伤。
- **凭据**：`scripts/overnight_gap_budget_canary_report.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`（未 commit）；零 code(app)/config/cron/env 改动、零重启。回滚＝`git checkout` 两文件（脚本无服务影响）。
- **未验证/仍待**：F1-a 执行侧过滤（退出行为变更，影子＋另批）；PDD2014 结算仍待 12-10 bar（quota 阻塞，full-chain §19.3）；RFC-225 经济改善（n=2 单夜反事实，不得宣称）。**F1-b 修尺子已生效 ≠ canary 经济有效；冗余减仓腿（执行侧）仍会发生，须 F1-a 另批根治。**

### 10.9 F1-a 前置测量已实施＋影子设计发现（2026-12-10 用户「授权执行落地」；scripts-only，无重启）

- **授权与边界**：用户「授权执行落地」覆盖 F1-a「进入影子」方向。本轮可执行子集＝**修尺子**（冗余腿频率/代价量化，§10.6/§19.6 所述前置）；**执行侧过滤本体仍未做**（退出行为变更，须影子＋另批）。
- **改动（测量增强）**：`overnight_gap_budget_canary_report.py::run` 的 `intraday_exit_excluded` 行增 `trim_qty`/`trim_price`/`trim_fee_est` 三描述字段。费用口径与 `settle_event` 同源（`fee_breakdown.exit.total`）；**该减仓腿滑点未单独落库 ⇒ 不猜补**（仅费用，非全成本）。schema 仍 v1（纯增字段，无程序消费方解析）。
- **自然数据复跑**：MSFT2007 excluded 行＝`trim_qty=1.0 / trim_price=455.47 / trim_fee_est=1.993`；events/pending/aggregate **全不变**（AMZN1972 −3.3002 / GOOG2001 +14.262 / pending 仅 PDD2014 / +10.9618 / ex-max −3.3002）。⇒ 冗余腿代价透明可查，合法隔夜样本零误伤。
- **验证**：`pytest tests/playbook/test_overnight_gap_budget_canary_report.py tests/playbook/test_overnight_gap_budget_canary.py tests/test_overnight_gap_budget_shadow.py` **55 passed**（含新增 trim_* 断言）；`git diff --check` 净。
- **F1-a 影子设计发现（关键，本轮调查）**：盘末退出规则 `app/risk/exit_rules/pre_close.py` 是 **P&L-ATR 路径依赖**——收盘前 15min 窗内按 `profit_atr_signed` 分层（亏损 loss_flat 全平 / 0.5ATR 减半 / 1ATR 减四分之一 / ≥hold_threshold 持夜），cohort B 盈利跳过、时间加权阈值。**减仓时点（15:40 ET）不存在确定性的「当日即平意图」信号**：15:40 亏损的仓位 15:52 是否仍亏损取决于价格路径，不可事前确定。⇒ 生产「跳过当日即平仓位」过滤**无法用确定性意图旗标**；前瞻影子须检验**启发式信号**（如「亏损＋已进入盘末窗」）对同日退出结局的精确率/召回，且须预注册＋注册表登记。**信号定义＋阈值待用户签；本轮不实施影子本体、不改执行侧。**  retrospective 频率/代价已由 F1-b＋本节量化（首夜 1/3 减仓腿冗余，MSFT 费用 $1.993）。
- **凭据**：`scripts/overnight_gap_budget_canary_report.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`（未 commit）；零 app/config/cron/env 改动、零重启（本项）。回滚＝`git checkout` 两文件。
- **未验证/仍待**：F1-a 前瞻影子（信号定义＋预注册待签）与执行侧过滤（另批）；PDD2014 结算待 12-10 bar；冗余腿全成本（含滑点）未单独落库；RFC-225 经济改善（n=2，不得宣称）。**测量增强 ≠ 执行侧已修复；设计发现 ≠ 影子已采。**

### 10.10 F1-a 冗余腿 FULL 代价测量补完（2026-12-10 用户「执行授权」；scripts-only 修尺子，无重启）

- **授权与边界**：用户「执行授权」承接 §10.9。本轮可执行子集仍＝**修尺子**（冗余腿代价量化补完）；**执行侧过滤本体＋前瞻影子本体仍未做**（退出行为变更／信号定义＋预注册待用户签）。**未定义任何过滤信号、未设阈值、未改出场行为、未注册新影子。**
- **§10.9 遗留项处置**：§10.9 记「冗余腿全成本（含滑点）未单独落库 ⇒ 不猜补」。本轮核实：**方向性滑点可由既录 `plan.reference_price` vs `filled_price` 按方向计算**（与 `settle_event` 隔夜结算腿完全同一口径），非外部单独落库字段、非猜补 ⇒ 遂补完（§10.9 该「未验证」项就此关闭）。
- **改动**：`overnight_gap_budget_canary_report.py` 抽出纯函数 `_trim_slippage_usd(reference,fill,trim,direction)`，`settle_event` 与 `intraday_exit_excluded` **共用**（保证隔夜腿／冗余腿滑点口径一致，防双口径漂移）；excluded 行增 `trim_slippage_usd`＋`trim_total_cost_usd`（=滑点+费用，与 settle_event cost 同口径）。输入非正／缺费用 ⇒ None（fail-soft，描述测量不崩溃）。schema 仍 v1（纯增字段，无程序消费方解析）。
- **自然数据复跑**：MSFT2007 excluded＝`trim_qty=1.0 / trim_price=455.47 / trim_fee_est=1.993 / trim_slippage_usd=−0.13 / trim_total_cost_usd=1.863`（SHORT 回补 fill455.47<ref455.6 ⇒ 滑点 −0.13 有利；全成本 1.863）。**events/pending/aggregate 逐字不变**（AMZN1972 −3.3002 / GOOG2001 +14.262 / pending 仅 PDD2014 / +10.9618 / ex-max −3.3002）⇒ 隔夜经济样本零扰动。
- **验证**：`pytest tests/playbook/test_overnight_gap_budget_canary_report.py` **19 passed**（+6 新：LONG/SHORT excluded 滑点+总成本、缺价 fail-soft None、缺费 total None、helper↔settle_event 四组方向不变量）；相邻 `test_overnight_gap_budget_canary.py`＋`test_overnight_gap_budget_shadow.py` 合 **62 passed**；`py_compile` OK；`git diff --check` 本两文件净（obsidian_vault 133 .md 系他人 WIP，未触碰）。
- **凭据**：`scripts/overnight_gap_budget_canary_report.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`（未 commit）；零 app/config/cron/env 改动、零重启。回滚＝`git checkout` 两文件。
- **未验证/仍待**：F1-a 前瞻影子（**启发式信号定义＋预注册阈值待用户签**；trim 时点 `profit_atr_signed` 可由既录 `atr`/`cohort`/`horizon`/`entry_price`/`plan.reference_price` 算得，签批后测量影子可 scripts-only 实现）与执行侧过滤（另批，退出行为变更）；PDD2014 结算待 12-10 bar（quota 阻塞）；RFC-225 经济改善（n=2，不得宣称）。**全成本测量补完 ≠ 执行侧已修复；代价透明 ≠ 冗余腿已消除。**

## 11. 12-16 测量收口与最新实臂读数（用户「按建议执行，并将情况记录deb文件」）

本轮实施/成本论证与完整凭据见 [DEB-20261216-profit-loss-cost-and-replay-closure](DEB-20261216-profit-loss-cost-and-replay-closure.md) §3/§7；本节是原实臂议题续记，不改原RFC、B4预注册或历史结算。

- **修正**：原数量/滑点/退出腿费用数学正确；报告此前读取却未展示整仓合并毛/净额。现补 `trade_outcomes` 每交易一次原账本已平合并值（缺失/未平NULL、不重复加减仓事件净额），另增离线 `expected_next_session/next_session_match` 和覆盖计数。日K缺口诊断不静默删改原事件/aggregate，缺口/未知不得当可信次日证据。零执行/参数/历史经济列改动。
- **凭据**：本议题仅 `scripts/overnight_gap_budget_canary_report.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`，3其他工程文件属资本流去重；本节、交接与新跨模块DEB为治理记录。未重启、提交、推送或调用模型/行情/券商API。
- **验证**：独立最终定向束67P（资本流18＋canary31＋相邻消费者18），`/tmp/profit_cost_independent_20261216.log`。真实只读 `report.run(DB,KLINE)` rc0、UTC12-16 01:10:29，完整产物 `/tmp/profit_cost_canary_verified_20261216.json`；主审已核JSON与日志。4夜/3ET日、次日日K匹配4/4、pending0、excluded仅MSFT2007。AMZN−3.3002/GOOG+14.262/PDD−0.8928/META−55.7865，ΣΔnet−45.7175、剔最大+10.069、winner-miss3/4。PDD已随12-10日K结算，META仍未平但12-14单夜已结算；§10的pending/n2属旧时点，不继承为当前状态。
- **整仓分列**：1972/2001/2007/2014已平合并毛/净为−106.44/−112.67、−158.40/−164.59、+70.14/+64.04、−5.35/−11.67 USD，combined均true；META2038最终未知。四闭仓已知净合计−224.89含日内MSFT，不能与隔夜反事实相加，不能归因canary效果。
- **不确定性**：按减仓ET日聚类n3，日均Δnet−17.0661 USD，95%CI[−100.7416,+66.6093]，近似80% power MDE100.0428 USD/日。远未达≥30夜∧≥10ET日最低框架，**不判经济PASS/FAIL，不换参数追正，不自动回补**。
- **未验证**：次日盘前退出无新自然案例；完整因果效果与经济毕业未验；F1-a启发式信号/前瞻影子/执行过滤仍另裁。原服务MainPID1098258不动，scripts-only无重启；测量增强不等于执行冗余已消除。
