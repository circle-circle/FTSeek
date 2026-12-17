# 盘前 EXT：入场执行与跨时段归因复核（2026-12-17）

- [x] 基线 `ca1f169c`：仓内源码、12-14 交易归档、隔离反例。
- [ ] 生产有效参数、触发频率、逐笔账及独立复核待确认。仅建议，非授权。不改现有 RFC-220 判据、实验槽、R1、四锁和交易行为。

## 1. 先把盘前拆清

常规 DA 可以盘前分析，常规新开仓限 RTH。盘前可直接送单的是 `scripts/extended_hours_entry_executor.py`（下文 E），不是提前执行同一张 DA 计划。E:4284–4401 写 `open_positions` 和 `trade_records`，不写 DA 指令；同为 `PLAYBOOK_SIM`，须按 `owner_strategy=extended_hours_entry`、`decision_id=EXT-…-premarket`、`entry_session` 和 `metadata_json.gate_mode` 交叉核，身份不齐单列。盘前平旧仓、新开 EXT、盘中 DA 再入不能按 symbol 合并。

- **两条选择路径**（E:431–475,609–638,800–858,3965–4063,4172–4190）：严格臂先跑，做多要求涨幅/量和正向财报惊喜；做空在开关允许且上跳达标时走反向，需财报事件、不要求业绩差，另查券源。旧 `calendar_missing` 研究池和新增 beat/watchlist 研究来源分别受开关与期限控制，后者有独立涨幅带，不是所有拒单自动转研究。研究臂只做多、只用剩余额度，启用后可实际送 SIM 单，不是纯纸面信号。**同轮优先不等于跨轮预留。**
- **执行**（E:908–929,1150–1167,1916–2048,2318–2386,4065–4137）：ET 04:00–09:29 是盘前范围，A 07:30–09:15，B 08:15–09:15 是入场检查窗，非连续执行保证。按市值、量价金额分级；代码默认 A $5,000、B $2,500，检查可成交买卖价、对手盘深度、点差、漂移、往返费。默认 07:00 起以 5 分钟收盘价×量估 VWAP，至少四根有效 bar，报价在 VWAP 上方且偏离不超过默认 0.8%，最近量相对前三根均值至少默认 0.5。严格空侧也走同一个结构条件，不能描述为「跌破 VWAP 做空」。环境可覆盖的参数不是现网读数。
- **提交**（E:3884–3948,4420–4647）：状态锁及当日委托对账、持仓和尝试去重、EXT 日配额和在仓约束、共享 SIM 账户锁及预算、持久提交标记、ETH DAY 限价、撤余与终态确认。按成交均价和实成股数记账，初始止损距离 5%，不是券商保证成交价；主链 admission 在成交后只留痕。盘后暂停新开仓不暂停退出。12-16 DEB §2B 已有急停范围问题，此处不重复立案。

### 退出与开盘交接

调度依据 `docs/CONTROL-LOOP-LEDGER.md:112,123–125`，EXT 盘前每五分钟扫描，DA 主轮 08:00 ET；未核线上调度。`scripts/extended_hours_profit_exit_rules.py:134–175` 与 `scripts/premarket_exit_shadow.py:404–465` 显示盘前会真正执行利润保护，但未激活保本时，击穿初始止损仍是 `hold_no_stop`（延至常规时段），不能把写入 5% 当作盘前损失上限。09:30 起 RTH 读同一笔持仓和峰值，不是等 DA 重新批准；开盘冷却取较宽初始止损，尾盘亏损仓可依既有规则跨夜。见 `app/playbook/pipeline_parts/exit_monitor_flow.py:100,296–317,560–570,746` 及 `app/playbook/overnight_decision.py:85`。优先在现有退出观测按交易 ID 复盘未保本穿线、可成交报价、开盘首个可执行检查、最终净额及恢复盈利，另看 ETH 部分成交未决是否挡住 RTH 退出，不直接强平或推迟保护。

`app/playbook/pipeline_parts/auto_execute_flow.py:749–799`：同向已有仓会跳过下单，但查询当日同票同向 `PLAYBOOK_SIM` 回填价格时未排除 EXT，可能把占仓表现成 DA 执行。`handoff.md` 12-08 GOOG 已有记录；这不代表重复成交。建议以决策和订单身份核对，另列已有 EXT 仓、DA 实际新成交和已平再入。12-05 DA thesis DEB §14 E10 的历史 43 笔盘前中仅 4 笔入场前有 DA 指令，不建议硬门。

## 2. 两个可复现的执行边界（不是线上事故）

`python3 -I -B` 用 `ast.parse` 从 E 只提取 `collect / _open_exposure_gate / _research_pass_real / _entry_window_reason / _entry_structure_gate / _grade_from_quote / _entry_grade / _research_downstream_gates_live / _pretrade_gate / _rounded_order_price`，不导入项目。时间固定 08:50 ET，状态为空，报价和候选内存提供，订单对账返回空，账户 SIM，`_execute` 仅追加到列表并返回 ok，持久化、审计和推送全空桩；源级筛选通过，财报惊喜 10%，`estimate_round_trip` 返回 total=4，VWAP 99.8，量比 1，bid/ask=99.98/100，深度各 1000，市值 100 亿。

1. **EXT 专属在仓帽**（E:2922–2939,3943,3965,4132,4168,2458）。设日帽、盘前帽各 10，在仓帽 5、金额帽 $25,000；`_extended_open_exposure` 返回 `n=4+模拟提交成功次数`、金额 `n×5000`。两只不同候选各 $100、30 万股、涨 2%，分别投给严格臂和研究臂重置重跑 `collect('premarket')`。严格臂检查时持仓数 `[4]`，模拟提交 2 次推至 6；研究臂 `[4,4,5]` 只提交 1 次止于 5。仅证明调用顺序，不证明真实账户能成交；`app/risk/sim_entry_budget.py:511–569` 另校验账户风险预算，不代替 EXT 专属数量帽。建议复用现有 `_open_exposure_gate` 在共享提交边界按单复核；不要顺便改 B 档按 A 档预留的保守策略。
2. **深度所用股数与拟提交股数不同**（E:2349–2386,4086–4125）。同上仅将初价改为 100.20、卖一深度 98。A 档初算 49 股，2 倍深度恰够，按实际限价 100 重算变 50 股；`_research_downstream_gates_live` 返回 50，拿同一报价和 50 股重跑 `_pretrade_gate` 返回 `insufficient_ask_depth`。严格臂同样先验后重算。建议以最终限价、最终数量重验深度、费用及预算；覆盖 A/B、多空、减量、零股、取整边界。

先用已有订单和候选快照并行对读会改变哪些决策；缺深度或时戳不补猜。两个修正分别评审、只记录先行，不能借修复放宽门槛。未跑真实模型、券商、生产服务或全仓测试。

## 3. 直接可见的改善：按入场批次和结算日分别展示

`obsidian_vault/daily/review/2026-12-14_review.md:19,35–38,100,105–110` 盘前分组 5 笔，全为多头，研究来源 `research_watchlist` 5；`obsidian_vault/daily/postmarket/2026-12-14_us_postmarket.md:23–27` 对应 AAPL #2003 −127.91、AMZN #2024 +2.26、META #2025 −31.36、ASML #2026 +4.45、SNDK #2027 +301.94 美元。3 盈 2 亏，中位 +2.26，合计 +149.38，剔最大单后 −152.56。AAPL 在 12-09 同目录盘后归档第 38 行已于 08:17 ET 入场；其余四笔合计 +277.29，剔 SNDK 后 −24.65。仅逐笔对账，不是新策略收益。`obsidian_vault/symbols/US_SNDK.md:5502` 同日 DA 是有条件的 SELL_SHORT，不能当作 EXT 入场时可用指令，亦不能算作 DA 空单实际亏损。复跑：

```bash
rg '台账 #(2003|202[4-7]) ' obsidian_vault/daily/postmarket/2026-12-*.md
rg '盘前 \||研究来源|计划外交易' obsidian_vault/daily/review/2026-12-14_review.md
```

优先复用现有复盘与 `scripts/settle_ext_revival_forward.py`。按入场日、来源、方向、是否跨开盘/隔夜列成交及费用，按平仓日另列现金结果；单独报盘前已平、开盘仍持有及开盘后增量，未平按同一时点标记，不混入已实现。DA 只比较在 EXT 送单前已经可见的版本，另列开盘时同票占用与预算影响，不以事后 DA 方向替代 EXT 决策。E:1747–1802,2219–2266,2309–2315,2500–2507,4132–4139,4626–4647：RFC-222 统计首轮快照年龄，实际限价依赖第二轮报价缓存；共享预算另有报价校验。`decision_price/pretrade` 在 `_execute` 返回后追加，不能假定内部 `_audit` 成功行已有这些字段。建议核对首次快照、第二次报价、送单和成交各自时间、限价和成交流程，未证实前不套用盘中报价龄硬阈值。

证据边界：11 月 EXT 按平仓日盘前 +$289.24、盘后 −$893.55（12-09 nightly-100 §15），不能合并评估新制度；`handoff.md:13` 12-12 日结 4 笔研究、0 笔严格、3 ET 日、−$75.61，KEEP_SAMPLING，非今日读数。12-08 起维持 RFC-220 原窗与分臂判据，不拿 12-14 单日拼接，不开启追涨、恢复盘后、扩仓或实盘。最后更新：2026-12-17。

## 4. 独立复核轮（2026-12-17，Codex 证伪式重跑）

按宪章不引用作者数字，全部独立重跑；基线 HEAD `52b06a498`。

- **§2 反例 4/4 命中**。复跑脚本从 `git show HEAD:scripts/extended_hours_entry_executor.py` 提取源码（不受工作树修复影响）：`./venv/bin/python -I -B /tmp/repro_deb20261217_ext_head.py`。反例1：严格臂检查时持仓 `[4]`、同轮模拟提交 2 次推至 6>帽5 = True；研究臂读数序列 `[4,4,5]` 每单前置复查止于 5 = True。反例2：初价 100.20/卖一深度 98，研究臂初算 49 股过 2 倍深度闸、限价 100.00 重算 50 股，以 50 股重跑 `_pretrade_gate` → `insufficient_ask_depth` = True；严格臂同样先验 49 后提交 50 = True。
- **§1 身份与污染路径核实**（生产库只读 `data/ftseek_us.db`）：`trade_records` 中 EXT 行 106/106 满足 `owner_strategy=strategy_id='extended_hours_entry'`；非 EXT 的 `PLAYBOOK_SIM` 937 行全为 `playbook_sim/playbook_sim`。⇒ 当日同票同向仅有 EXT 成交时，`auto_execute_flow.py` 回填 `ORDER BY id DESC LIMIT 1` 必取 EXT 行，把占仓表冒充 DA 执行成立；排除 EXT 后无 DA 记录则落既有幻影标记分支（`mark_instruction_existing_position`，`is_phantom_execution()` 读数面剔除）。
- **§3 逐笔复核**：#2003 AAPL −127.91 / #2024 AMZN +2.26 / #2025 META −31.36 / #2026 ASML +4.45 / #2027 SNDK +301.94，合计 +149.38、中位 +2.26、剔最大 −152.56，与作者逐字一致；其余四笔 +277.29、剔 SNDK −24.65 同。
- **调度核实**：crontab 盘前 `2-59/5 16-22 * * 1-5`、盘后 `2-59/5 4-8 * * 2-6`（CST），与 LEDGER 每五分钟描述一致；每 tick 新起进程读工作树源码。
- **攻击点/边界**：①反例仅证明调用顺序与闸门算术，不证明真实券商可成交（作者已声明，重跑确认此边界）；②既有 EXT 测试束在 HEAD 即有 9 个失败——8 例经真实 `sim_entry_preflight` 打到 tmp 最小 schema 缺 `capital_state` 表（hermeticity 缺口，疑随 12-16 SIM 预算批显性化）＋1 例 `test_real_guard_reads_ssot_not_legacy_env_key` 断言 REAL guard 字符串在 `_execute` 源码而实际位于 `_execute_account_locked`；均非本议题引入，不在本批修；③修复不得顺带改 B 档按 A 档预留（`PREMARKET_RESERVE_CONDITIONAL`）保守策略——实施轮确认未动。
- **结论**：§2 两个执行边界真实、可复现；§1 归因缺口真实。建议按「只收紧不放宽」落地；生产有效参数已核（.env.us：MAX_PER_DAY=10、PREMARKET_MAX_PER_DAY=9、MAX_OPEN=5、POSITION_B_USD=2500、MAX_OPEN_NOTIONAL_USD=25000、MAX_ROUND_TRIP_FEE_PCT=0.5）。

## 5. 实施轮（2026-12-17，用户裁「执行落地优化」，Codex 实施）

**授权**：用户令「请复查确认，如真实且有效，执行落地优化」⇒ 覆盖作者「两个修正分别评审、只记录先行」。本批为既有已上线判据（在仓/金额帽、深度闸、费闸）的执行边界修复：零新参数、零新策略轴、零放宽；作者建议的「已有订单/候选快照并行对读」影子未跑，属用户裁决直接落地，在此显式记录。RFC-220 判据、实验槽、R1、四锁逐字未动。

- **Fix A（§2.1，E）**：`_OPEN_EXPOSURE_SKIPS` 常量（E:2960–2967）；`_execute_account_locked` 探针块后按单复核 `_open_exposure_gate()`（E:4574–4589）——读库异常 fail-closed skip `ext_open_exposure_read_failed`（error 截 200），帽命中 skip 原 gate 键，两臂全覆盖（研究臂 rec 自带 gate_mode）；严格臂 collect 在 exposure skip 后 `break` 收口（E:4236–4239，与研究臂同语义，省券商订单查询额度，RFC-191 限频）。
- **Fix B（§2.2，E）**：最终股数 `_pretrade_gate` 复核三处——研究臂 `_research_downstream_gates_live`（E:2386–2403，side=LONG）、严格臂 dry（E:3852–3871）、严格臂 live（E:4171–4192），`side=_direction` 使 SHORT 查 bid 深度。decision_price 仍用原决策价 ⇒ 点差/漂移判据逐字不变，仅深度/费用随最终股数收紧；复核 gate 覆盖初判 gate（费用估计反映最终股数）；拒单落 `stage:"final_qty_recheck"`（研究臂另带 gate_mode/source）。复核只拦不放：初判拒单不因复核复活。
- **Fix C（§1，app 侧）**：`auto_execute_flow.py:803–809` 当日回填 SQL 增 `COALESCE(owner_strategy,'')!='extended_hours_entry' AND COALESCE(strategy_id,'')!='extended_hours_entry'`；EXT-only 情形落既有幻影标记，不再冒充 executed。仅归因口径，不改「同向已有仓跳过下单」行为。
- **测试**：新 `tests/test_ext_entry_deb20261217_hardening.py` 12 例（A1 按单帽 skip 两臂参数化、A2 读库 fail-closed、A3 集成 4 持仓+3 候选→1 成交/1 skip/1 break/DB=5、B5 研究深度 49→50 拦、B6 研究费 0.50 非 0.49、B7 严格 live 拦且无 attempt 残留、B8 严格 dry 拦、B9 SHORT bid 深度、B10 费闸随减量复核、B11 sub-dollar 取整、B12 live gate 费用口径）；`tests/playbook/test_entry_data_bounded_fetch.py` +96 行 5 例（EXT-only 幻影标记 BUY/SHORT 参数化、DA 回填不回归绿对照、DA 旧行优先于更新 EXT 行）。3 个既有 fixture 显式放行在仓帽（`test_ext_entry_short_arm._stub`、`test_ext_entry_research_arm` 打标用例、`test_sim_entry_budget_wiring.ext_setup`）——其 DB 桩为最小/不存在 schema，复核会 fail-closed，这些用例不测在仓帽。
- **红→绿凭据**：HEAD worktree（/tmp/deb20261217_red，已删）hardening 12 全红、C 5 例 4 红 1 绿（绿=playbook_sim 对照，证明非全量误伤）；修复树 hardening 12P、bounded-fetch 单文件 160P（155 既有+5 新）。
- **回归**：10 文件 EXT 束修复树 9F/176P vs HEAD 9F/164P，FAILED 集合逐字一致（`/tmp/fixed_bundleA.txt`、`/tmp/head_bundleA.txt`）⇒ 零新增失败；9F 全既存（根因见 §4 攻击点②）。bounded-fetch 的 40ms 余量 timing 用例在 HEAD 亦负载敏感，整束混跑会 flake，单跑稳定。
- **激活边界**：A/B scripts-only，cron 每 tick 新进程读工作树 ⇒ 下一 tick（当日 16:02 CST 起）自动生效，无需重启；C 在 app 侧需 `systemctl restart ftseek-us`＋启动冒烟，当前被其他 agent 在途 WIP（`obsidian_writer.py`/`daily_review.py` 等）阻塞未重启，**激活 pending**。
- **commit 补记（2026-12-17，用户令「请commit」）**：代码/测试已提交 `5942fc2de`（仅本批 7 文件：2 生产＋4 既有测试修正＋1 新测试；工作树他人 WIP 未纳入，handoff 仅剥离本批两处插入随 docs 提交）；未 push/未重启。
- **§3 展示增强未实施**：`daily_review.py`/`obsidian_writer.py` 为其他 agent 12-17 净额展示批 WIP，避让写冲突；数字已核（§4），展示落地待该批收口后另批。
- **回滚**：`git revert 5942fc2de`（六文件恢复 `52b06a498` 形态＋删新测试；本 DEB 与 handoff 落档在后续 docs 提交，不随代码 revert 消失）。A/B 回滚下一 tick 即生效；C 回滚需重启。
- **未验证**：EXT 自然 cron 窗、C 重启激活、真实券商成交、并行对读影子、全仓测试束。

最后更新：2026-12-17（§4 复核轮＋§5 实施轮）。

