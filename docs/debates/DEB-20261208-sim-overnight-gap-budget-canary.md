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
