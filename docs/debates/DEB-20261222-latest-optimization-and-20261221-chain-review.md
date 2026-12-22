# DEB-20261222 · 最新优化与 2026-12-21 交易链独立复查

> 状态：**只读复查完成；交易执行/对账主链基本闭合，但日度经济口径不完整，部分未提交 WIP 不宜原样验收**
> 范围：截至 `a82f70098` 的最近提交、当前工作树优化、ET 2026-12-21 盘前/盘中/退出/盘后自然证据。
> 本轮动作：生产 DB 只读 SQL、日志/自然报告/代码 diff 交叉复核；零生产代码/config/env/cron/DB 改动，零重启/下单/推送。仅新增本 DEB 并同步 handoff。

## 1. 总结判定

1. **执行链总体合理**：13 个入场账本（EXT 8＋DA 5），12 个全平、COIN 余 19 股隔夜；606 条 exit intent 全 BOOKED、非终态腿 0。X1 两笔自然成交和 ET20:08 自然日结均发生，RFC-220 正确排除 X1。
2. **不能把 +$158.08 称为昨日全量收益**：它只是 12 笔全平中 11 笔净额可测子集，漏掉 COIN 已 BOOKED 的 43 股部分减仓净亏 -$147.7361，也不含剩余 19 股浮亏；META 净费用仍未知。
3. **最新优化分级**：X1 身份/判据隔离获得首个自然证据；prev_close 新鲜度守卫与 W7 残差判据方向合理但须等下一 ET 日自然验证；DEAD_SIGNAL 0.2→0.15 只能视为可回滚 SIM 实验，昨日 NUE 证明 bar/tick 阈值分类可分叉，不能称效果已证。
4. **当前 WIP 不宜整包提交**：admission 复盘仍可能同票同时 executed/missed，canary 报告与身份修复有边界缺陷，11-11 DEB 整体覆盖仍待用户按既有 §14.0 裁决。

## 2. 昨日经济结果重算（净额优先，未知不补 0）

| 分量 | 样本 | 金额（USD） | 口径 |
|---|---:|---:|---|
| EXT 基线已平 | 6 | +62.10 | `pnl_net` |
| EXT_X1 已平 | 2 | +37.86 | NVDA +4.99 / GOOG +32.87 |
| DA 全平中净额可测 | 3 | +58.12 | FTNT/BA/NUE；META 另列未知 |
| **全平已知净额** | **11** | **+158.08** | 与日报一致，但只是子集 |
| COIN 15:40 ET 部分减仓 | 43 股 | **-147.7361** | 毛 -143.405，入场/退出费分摊合计 4.3311；`events[0].net_pnl` |
| **含部分减仓的已实现可核净额** | — | **+10.3439** | 158.08 − 147.7361 |
| COIN 剩余仓 16:00 ET MTM | 19 股 | **-60.99（毛）** | SHORT 93.62→96.83；未扣剩余费用 |
| **16:00 可核经济桥** | — | **约 -50.6461** | 不含 META 未知费用、剩余仓未结费用；不是官方全量净额 |

- META #2088 毛 +37.28，但 `pnl_net/fees_est` 均缺，保持未知。`scripts/daily_alert_summary.py:381` 使用 `COALESCE(pnl_net,realized_pnl)`，故告警日报 +195.36＝158.08＋37.28，把 META 毛额当净额；它与 `app/review/net_basis.py:8-14` 的“未知绝不用毛额顶替”合同不一致。
- 昨日仍是“高胜率、单笔大亏主导”：已平可测胜率 81.8% 不能代表全仓经济结果。COIN 一笔已足以覆盖 DA 的其他浮盈；单日样本只作事实复盘，不新增入场过滤器。

## 3. 过程与链路复核

### 3.1 计划、入场与拒单

- DA 18 条指令：5 成交、8 `entry_confirm_reversed`、其余 5＝2 chase cap＋1 falsification slope＋2 admission fee floor；分账相加 18，未见方向错配或重复订单。
- EXT 8 笔＝原基线 6＋X1 2。X1 日志 `logs/ext_entry_x1.log:942-976` 显示两个订单分别 9s/6s `FILLED_ALL`，且 `experiment_arm=EXT_X1`。
- `data/shadow/sim_expansion_latest.md` 是 **ET20:08:02 自然日结**，不再是早间手工 v2：X1 2 resolved、净额覆盖 1.0、净 +37.86；DA 5 executed＝4 resolved＋1 pending。
- `data/shadow/ext_revival_forward_latest.json`：原 RFC-220 cohort 从 26 增至 **32**（只加 6 笔基线），`x1_excluded.n=2`，未见样本污染。日聚类 t=0.0641，仍 `KEEP_SAMPLING`，X1 单日盈利不作经济转正证据。
- DA 当日 5 笔远低于日帽，未观察到容量拒单；因此“自然窗未见 X1 挤占”成立，但“已证明任何情况下零挤占”不成立。

### 3.2 出场与对账

- MSFT 在 09:28–09:33 ET 持续等待成交证据，09:33:04/09:33:14 两条 ERROR 后，09:33:39 BOOKED、净 +36.85。是**已自动恢复的真实延迟**，不能写成全天零异常；当前无残留 intent。
- META 是系统 `SL_TRAIL_LOCK` 触发后，PositionSync 外部对账先落账，随后 intent 补 ACK 并标注真实机制；不是人工随意平仓。`exit_reason=external_close` 是竞态落账形态，费用未知须保留。
- COIN 原 SHORT 62 @93.62，15:40 ET RFC-225 canary 减 43 @96.955，余 19；部分 intent BOOKED。早期紧 SL 配置含 `MFE<0.3%` 条件，后续 MFE 超过门槛后回初始 SL 98.93 属现有设计；日内高 98.499 未触初始线，不应误判漏平或临时改止损。
- 截止复核时仅 COIN 19 股在仓；606 intent 全 BOOKED、非终态腿 0，退出 cron `no_blocked_intent/deadlocks=[]/rth_zero_fill.errors=[]`。09:33 CST 重启后 journal error 0。

## 4. 最新优化逐项判断

### 4.1 X1 与共享预算/RFC-220 隔离：**自然身份验收通过，经济与锁边界未结**

- 首单前两项 P0 缺口已在工作树修复，且自然证据证明 X1 没进入原 RFC-220 cohort；DA 仍形成 5 笔成交。
- 本批 P0 代码仍未 commit/push；不能用 `a82f70098` 的提交状态代表这些改动已入库。
- `app/risk/sim_entry_budget.py:108-147` 在持有进程内 `_THREAD_LOCK` 时最长等待跨进程 flock 240s；其他同进程入场仍立即 `account_busy`，多条指令还可能累计等待。昨日未触发，但这是后续工程边界，不应宣称所有竞争场景已验收。

### 4.2 prev_close 新鲜度守卫＋W7 漂移残差：**合理，待下一 ET 自然窗**

- 陈旧日K不再冒充上一交易日昨收；W7 改扣时点价格漂移后的残差，保留 2pp/±10min 门，避免原≤2min方案在 12 月 0/87 配对导致失明。实跑 new 15→10，方向合理。
- 09:33 CST 重启后尚无下一 ET 交易日 PMI/ETS 自然配对，不能把代码回读当活体愈合证明。

### 4.3 DEAD_SIGNAL MFE 0.2→0.15：**允许观察，不称已验证有效**

- 原影子预注册三条全过，且改动单变量、可回滚、有 20 交易日观察/回滚判据；当前回读 0.15、minutes=60、hash `exit-f33bc8c924aa`。
- 但昨日 NUE #2090 是在线 `mfe_gate_pct=0.1285%` 触发，报表/bar `mfe_pct=0.1549%`。离线 bar 回放会把它判为“新 0.15 门不触发”，在线新规则却仍会因 0.1285<0.15 触发。故 DEB-20261222-exit §3「两变体相对比较不受影响」表述过强，至少边界样本的触发分类会受影响。
- NUE 的全禁反事实 saved +$19.03 不能转嫁成 0.15 变体的在线收益证据。建议观察期逐笔并列 `mfe_gate_pct/mfe_pct` 与变体触发差，不因单笔 NUE 立即回调参数，也不继续放宽。

### 4.4 复盘/通知修复：**昨日展示改善，但当前 WIP 仍有反例**

- 昨日 18 计划、5 执行、8 确认放弃、5 其他闸门与 admission 原始方向已能展示，EXT 不再被恒判不合理。
- `app/review/daily_review.py:861-940` 虽把 admission 纳入计划，却在 `_planned_pairs/_executed_pairs` 仍读 `direction=SKIP`，未像 bundle_builder 一样读 `admission.original_direction`。同标的同向若一轮成交、另一轮 admission 拒绝，会同时进入 executed 与 missed。昨日 BXDC/XE 无同票成交，未触发该反例。
- `app/analysis/plan_effectiveness.py:245-275` 未纳入 admission，日志执行率可与复盘分母不同。

### 4.5 当前 canary/治理 WIP：**提交前需修**

1. `app/playbook/overnight_gap_budget.py:412-418`：adopted_recovery 的 instruction 两侧来自同一 metadata，且 `''==''` 可过；空链接不构成身份证据。
2. 同文件 `:430-440`：普通 entry_time 匹配路径也无条件重写 `avg_entry_price`，可能覆盖券商多腿加权成本。
3. `scripts/overnight_gap_budget_canary_report.py:160-168`：外部平仓竞态下 gross 可已合并而 `pnl_net` 仅覆盖剩余腿；`partial_reductions_combined` 非 True 时净额应标未知，不能当整笔净额。
4. 同文件 `:228-233`：缺/坏 `date_et` 会在 `_next_session_date` 抛 ValueError 中止全报告，须隔离为该行未知。
5. `docs/debates/DEB-20261111-win-small-loss-large-diagnosis.md` 工作树 +1021/−128，HEAD 175 行原文被整体替换；既有 §14.0 已记录治理违规，须用户选 A/B，不得随整包提交掩埋。

## 5. 建议顺序（本 DEB 仅建议，未实施）

1. **先修结果尺子**：日报/告警分列 `closed_known_net / partial_realized_net / open_gross_mtm / net_unknown`；全平合并后避免重复加部分事件；告警移除毛额冒净额。
2. **再收当前 WIP**：修 admission 方向对、canary 空身份/成本覆盖/竞态净额/坏日期，DEB-20261111 按用户既有 A/B 裁决后再提交；不建议当前整包 commit/push。
3. **策略行为保持单变量**：DEAD_SIGNAL 进入既定观察，不新增 COIN 单日过滤器、不再放宽退出；X1 继续原配额攒样。
4. **下一自然点**：ET12-22 验 prev_close/W7；X1 看后续独立样本和真实 DA 容量事件；COIN 最终全平后核合并净额，不能与部分事件重复相加。

## 6. 可复跑凭据与未验证

- 交易账：`sqlite3 -readonly data/ftseek_us.db "SELECT id,symbol,direction,entry_time,exit_time,quantity,realized_pnl,pnl_net,fees_est,exit_reason,mfe_pct,mfe_gate_pct,metadata_json FROM trade_records WHERE trade_date='2026-12-21' ORDER BY id"`
- COIN 部分净额：`json_extract(metadata_json,'$.overnight_gap_budget_canary.events[0].net_pnl')`＝-147.7361；fill 96.955、qty43、remaining19。
- X1：`logs/ext_entry_x1.log`、`data/shadow/sim_expansion_latest.{json,md}`、`data/shadow/ext_revival_forward_latest.json`。
- MSFT/META：`logs/ftseek_us.log-20261222:1183-1287`、`:1925-1957`；COIN：同文件 `:1331-1453`、`:1672-1673`。
- 代码审查：当前工作树 diff＋上述行锚；scoped `git diff --check -- app scripts tests config ...` rc0。全仓 `git diff --check` 的既有 Obsidian trailing whitespace 不属本复查新增。
- **未验证**：未跑全仓 pytest；未做真实券商/REAL 端到端；prev_close 下一 ET 自然窗、X1 长窗经济效果、DEAD_SIGNAL 新参数自然样本、COIN 最终合并结局均待形成证据。

---

## 7. 按建议实施与激活回执（2026-12-22）

### 7.1 已落地

1. **收益尺子**：`net_basis` 新增未平仓 canary 事件按 `date_et` 汇总；全平交易跳过事件防双算。日报保留 `total_pnl`＝全平已知净额，新增 `partial_realized_net / realized_known_net / partial_net_unknown_count`，Obsidian 与推送同步展示。告警日报移除毛额冒净额。
2. **权益桥去双算**：实证券商 `today_pl_val` 已含原仓当日变动，桥接 G 只计全平毛额；部分减仓只进日报净额分账。12-21 残差保持 -25.87，未采用会制造 +117.54 假超差的错误加法。
3. **admission**：daily_review 计划/成交/错过统一读 `admission.original_direction`；PlanEffectiveness 同步纳入分母并标 `rejected_admission`。
4. **canary**：空 instruction 链接 fail-closed；普通减仓不再覆盖券商加权成本；未确认 combined 的最终净额标未知；坏 `date_et` 仅该日历诊断未知，不中止全报告。
5. **共享锁**：DA 重试间隙释放进程内 `_THREAD_LOCK`，每条指令 240s 上限不变，X1/position_sync 立即让位不变；未改任何配额或交易门。
6. **治理**：按原 §14.0 推荐 A，12 月分析完整迁到 `DEB-20261218-win-small-loss-large-december-review.md`，11-11 原 DEB 恢复 HEAD 原文；DEAD_SIGNAL 增补 NUE bar/tick 边界，不再使用“相对不受影响”的绝对表述。

### 7.2 生产实证

- 重建 12-21 复盘：`total_pnl=158.08 / partial=-147.74 / realized_known=10.34 / partial_n=1 / closed_unknown=1`；Obsidian frontmatter 与正文一致。
- 告警 `get_us_trade_summary` 同值；`--no-push` 重建报告成功，未向钉钉/飞书推送。该 CLI 在无推送模式返回 False→shell rc1，属既有返回语义，文件已落盘。
- canary 生产只读报告：aggregate 仍 `events=5 / sum_delta_net=-109.5217 / ex_max=-45.7175`，next_session 5/5 matched；COIN 最终净额保持 `open_final_unknown`。
- 重启前仅 COIN SHORT 19、非 BOOKED=0；`systemctl restart ftseek-us` 后 MainPID **1727448**、NRestarts=0、启动冒烟 **8/8 exit=0**、journal error 0、Dashboard socket active；COIN 19 与 606 BOOKED 不变。

### 7.3 验证与剩余边界

- 定向回归首轮 659P/1S/4F 后修夹具，最终 **663P/1S**；相邻复盘/告警/canary/X1 套件 **891P/1S**。
- 两项既存旧净额测试已在干净 HEAD 复现，随后按现行合同校正：毛/费双已知回算毛−费；生产未知净/费仅限 8 笔 `external_close`，未改生产数据。
- 棘轮 **41P/3F**：except:pass 930→934、UTC−5 两项；干净 HEAD 同 3F（933＋同 UTC 两项），本批未新增命中、未抬基线。全仓 pytest 仍未跑。
- 静态 `py_compile / undefined-names / scoped diff-check` 全过。未 commit、未 push；REAL 授权、DEAD_SIGNAL 数值、X1 配额、入场门均未改。
- 下一自然窗继续验 X1 长窗经济、prev_close/W7、DEAD_SIGNAL bar/tick 分类差和 COIN 最终合并净额。
