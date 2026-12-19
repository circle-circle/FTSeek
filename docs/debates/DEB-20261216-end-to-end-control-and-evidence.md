# FTSeek-US 全链路审查：从控制指令到持仓事实、从成交证据到实验裁决

## 状态

- [x] 2026-12-16 首轮静态审查与隔离反例，基线 `ca1f169c`
- [x] 待用户裁决：仅方案，未实施。P0 指优先修复的控制缺口，不是已发生实盘事故或停机指令。
- [x] 2026-12-16 独立复核：核心发现确认，附重要现状/范围补记；可分批实施，不可原样整包上线（见 §6）
- [x] 2026-12-16 批次 1「控制回执真实性」实施与隔离验收，独立审查 SHIP；未激活（见 §7）
- [ ] 后续分批实施、生产验证、经济验证

**首要建议：先让“已暂停、已全平、可毕业”三个结论都能由独立事实证明，再考虑提频、扩仓或模型优化。** 当前最危险的缺口不在信号打分，而是跨模块传递时丢掉了范围、数量、来源或时间边界。下文 L=本地隔离反例，S=源码，H=仓内历史记录，不把任何一种冒充今天的运行遥测。

### 立案前检查与范围

- 查 `app/playbook/shadow_registry.py`：`s1_real_kill_shadow` 是 S1 真实臂停止条件测量，不是 Dashboard 紧急暂停/全平回执；未找到同轴的应急回执实验。`ext_revival_forward`、`staged_lock`、`entry_confirm_forward`、`da_frequency_cap_pivot_shadow`、`be_half_at_arm_d` 仍是原五槽。本审查不新开实验、不修改注册表。
- 依据 `AGENT.md`、`handoff.md` 现役队列、协作宪章、`docs/OKR-2026-11.md` §1/13、判据字典 C2/C4/C9/C12/C18、`DEB-20261204-active-queue-b-adjudication.md`。维持四锁、模拟采样、预注册、行为变更先影子再单变量另批。拒绝以本报告恢复 UE 直接打单、改变自动实盘授权或放宽实验门槛。未核生产环境锁值。
- 不重复立案：G-02/备份/配额跟随 `DEB-20261214-full-chain-log-record-review.md` N1/N5/§12；通知/测试隔离跟随 `DEB-20261213-ftseek-full-chain-capability-governance-audit.md` F04/F07。下文只增加可验证反例、跨边界影响和验收要求。

## 1. 实际链路与应该保留的设计

| 环节 | 代码事实与边界 | 下一步判断依据 |
|---|---|---|
| 启动与模式 | `main.py:175–275` 拦截不一致路由、旧全局翻转，LIVE-capable 退出策略校验失败拒启。`config/unified_config.yaml:1176` 为 `futu_simulate`。手动端 `app/web_dashboard/manual_order_service.py:105–111` 固定 REAL。 | 自动 SIM 不代表整套看板是模拟环境；展示动作必须标账户。 |
| 数据与信号 | `ops/hermes/da_main_carrier.py:330–365,478–491,629–729` 调仓外 DA 并分记 artifacts 与本批覆盖。`app/playbook/pipeline.py:1068–1114` 读 bridge，`pipeline_parts/bridge_adapters.py:123–187` 消费候选。 | 保留同日已有产物、本轮完成、合法空候选三者差异。外部生产者未在本工作区复跑。 |
| 常规入场 | `app/core/scheduler_core.py:3125–3161` 独立循环，1s 是调度 tick；`app/playbook/pipeline_parts/auto_execute_flow.py:412–444,482` 查新开仓、RTH 相位、前置风控。`instruction_generator.py:37–106` 确定性 sizing；`playbook_service.py:1742` 经 DualBroker。 | 保留预算、时段、滑点与止损约束。`app/pipeline/order_executor.py:3591` 实际只放行两个 Playbook 来源；`AGENT.md:22` 的 ORB 字样落后于实现，不应扩白名单。 |
| 延长时段 | `scripts/extended_hours_entry_executor.py:4420–4450,4531–4561` 有独立券商提交点、盘后暂停、SIM 账户锁、预算预检与持久 marker。 | 逻辑策略归属与物理提交点必须分开审计，不能从常规链推断这些门在 EXT 一定存在。 |
| 退出与恢复 | `scheduler_core.py:3163–3219` 退出快循环独立；`app/risk/sim_entry_budget.py:387–481,511–586` 复核原成交、已记账部分减仓与账户现状；`app/playbook/pipeline_parts/exit_external_close.py:14,60` 区分外部落账与引擎机制。 | 保留 durable intent、CAS、防重复提交及退出独立性，不把“停新仓”实现成暂停整个线程。不靠人工清 marker 恢复。 |
| 判分与运维 | 判分读 `trade_records`；活动退出账本是 `data/playbook_exits.db` 的 `state`，非同名旧库。`app/push/hub.py:122–160,289–333` 异步受理、同步结果和失败记录不同。 | 对有行动要求的事件，必须区分已生成、已受理、通道确认和人工处置，不把异步 True 当送达。 |

## 2. P0：先修控制结果的真实性

### A. 手动 REAL 紧急全平可以误报成功【L + S】

`app/web_dashboard/order/executor.py:560–648,707–725,870–874` 正确区分了零成交、部分成交、全部成交，部分成交只按实成处理并尝试重建余仓保护；但返回只以 `order.status == 'submitted'` 判成功。`app/web_dashboard/routes/risk.py:386–422` 用成功标的数和空错误列表推断 `fully_flat`，没有最终券商回读。

- 隔离复现：初始 10 股，请求全平，模拟券商 `FILLED_PART/dealt_qty=3`、余单撤销成功。底层重建保护的数量参数是 7；同一次接口却返回 `closed=1, errors=[], skipped_playbook=[], fully_flat=true`。零成交另有失败分支，不能泛化成“所有挂单都报成功”。
- `data_service.py:359–420` 在超时/断连时允许 DB 降级；传入无权威的 `[]`，`routes/risk.py:337–340` 也返回成功消息“无持仓需要平仓”。这一路未返回 `fully_flat` 字段。另有 `pipeline.py:2661–2705` 按默认交易库、只用 symbol 识别 Playbook；若 `TRADE_ENV=1`，同名 SIM 仓可能误遮蔽手动 REAL 仓（`app/core/paths.py:84–108`，条件性静态风险）。
- 该 API 有认证、确认及二次令牌要求；主页面的 `riskCmdEmergencyClose()` 实为暂停按钮，**不调用**该 API（`static/js/dashboard.js:1787–1792`）。未确认生产有调用，未触发任何真实操作。
- **验收**：结果带目标账户、请求量/累计实成/剩余量、残单状态、保护重建结果与核验时刻；批次结束绕缓存按同账户查最新券商仓位和相关未终态订单，只有确认目标范围无残仓/未决腿才允许 `fully_flat=true`。部分、未知、拒绝、跳过分列；不可盲目自动重发。覆盖 0/10、3/10、10/10、撤余单未确认、查询超时、同票跨账户及两次请求交错。`tests/test_r9_r13_contracts.py:215–240` 只查源码字样，须补跨层行为断言。

### B. 两种“暂停”并不等价，失败也可能报成功【L + S】

1. **系统页开关**：`templates/system.html:92–114,220–249,314` 显示“自动交易/已停止”；`routes/trade.py:719–755,774–777` 只写 `feature_flags.auto_trading_enabled` 与本进程内存。`config/unified_config.yaml:315–321,1095–1124` 明确该键不管 Playbook 新仓。若核心进程读到 OFF，`signal_pipeline.py:185–207,325–337` 心跳照发，却提前 continue，跳过月报、日周复盘及财报刷新；并非必然跨进程即时同步。旧持仓快照调用在 :328 已注释，不计作本次损失。
2. **紧急制动**：`routes/risk.py:280–306,365–378` 忽略 `activate/deactivate_kill_switch` 的布尔返回。两函数均模拟返回 False 时，暂停、恢复均 `ok=true`。前端 `static/js/dashboard.js:1779–1792` 未检查 HTTP 结果。`app/utils/atomic_write.py:36–53` 将文件不存在、读失败、mtime 冲突都映射成 None；`app/us_pipeline/emergency_interceptor.py:93–147` 将 None 当未激活。模拟文件存在但读取拒绝，结果 False；正常已激活为 True。到期删除失败也返回 False。`risk_gates.py:259–271` 能拦抛异常，拦不到已被吞成 False 的异常。默认超时 60 分钟且可配置，与全平路径“手动恢复”日志不一致。
3. **范围**：常规入场在轮次前置检查急停；EXT 盘前脚本及共享 `sim_entry_preflight` 未见同一急停检查。将急停依赖设为 True、模拟其他门通过，从 `_execute` 起测，盘后正确返回 `afterhours_new_entry_paused`；盘前到达假券商边界一次，急停调用零次。只证明该提交层未自行消费，不断言仓外调度未拦、真实成交或绕过实盘授权。

**验收**：先把旧控制改为准确描述的只读状态，对外显示“请求、持久化、每个执行端确认、有效期、仍受保护的退出”；写/删失败不许报成功，严格校验布尔值。再单独评审既有急停读契约的 `ACTIVE / CLEAR / UNKNOWN` 及 RTH、EXT 最终提交前检查，读不确定拒新不拒退，过期清理不得误删新一代暂停。手动 REAL 权限单列，不增设平行熔断层、不把旧开关静默改成全局写控制；模拟开关关闭时复盘/心跳/财报按原日历运行。每项行为变更单独影子、审批、验证和回滚。

### C. SIM 已减仓交易遇到外部先记账：正确账可能卡 ACK，错误账可能过核验【L + S，建议首批纳入】

`app/execution/exit_lifecycle.py:367–384,919–935` 对同一退出意图汇总全部成交腿，带最后委托号。`app/core/position_sync.py:1734–1748,2800–2838,2871–2888` 的一条外部平仓路径则按标的只取最新委托。`upsert_external_close_trade_record`（:519–598）把它当剩余全部成交，再与历史减仓合并。事务/CAS 保护并发写，却不能证明交给它的数量完整。

在 SQLite `:memory:` 提取上述 upsert、`overnight_gap_budget.py:185–233` 的原合并函数、`close_flow.py:99–127` 的 `_close_trade_record`、`exit_external_close.py:14–57` 的 ACK 谓词和 `sim_entry_budget.py:379–478` 的 `_reconcile_marker` 进行顺序回放。原 LONG 10 股 @100，已有 BOOKED 减仓 4 股 @102（事件 remaining=6，累计价款 408、毛 +8），owner=6，模拟原入场 FILLED_ALL、指令 BOOKED、原 marker 尚在。外部先写，后到引擎带最终意图全部成交的均价及最后单号。结果：

| 最终意图实际成交 | 外部记账数量 / 均价 / 毛额 | 引擎校验 | marker |
|---|---|---|---|
| 6 @101 | 10 / 101.4 / +14，正确 | owner 6 与闭仓 10 不符，先抛 immutable identity mismatch，未进入 `pipeline.py:3271–3278` 的补 ACK 分支 | 清除 |
| 4 @102 + 2 @99 | 6 / 101 / +6，正确应为 10 / 101.4 / +14 | 恰与 owner 数量 6、意图均价 101、末单号吻合，进入补 ACK 分支的身份谓词为 True | 闭仓 6 被当 remaining，再加 4 后清除 |
| 3 @102 + 3 @99 | 7 / 100.7143 / +5，漏首腿 | 身份不符，谓词 False | `booked_receipt_conflict`，保留 |

边界：实验验证的是这组输入下的写库与核验，不是实盘竞态复现，也未执行真实 ACK。需要外部先写且读取到最后单，第二种额外需要价格和数量巧合；marker 的影响还要求它尚未被核销。漏腿是既存路径，`ca1f169c` 新增的是不区分未平/已平就尝试回放减仓事件。正常引擎先记账时已有 intent 去重。未结算 intent 可能冻结同臂同标的的后续退出（`exit_monitor_flow.py:296–317`，已有 `blocked_exit_opportunity` 观测，不另开轴）。

**验收**：明确原始成交、当前余量、历史减仓、最终意图累计实成四个量；已闭仓不能当作余仓反推。复用 durable legs，以账户、交易、intent、订单匹配逐腿数量和价款，合并结果作为 ACK 的核验对象，不削弱身份比较。缺证据时待对账，禁止猜价、清 marker、重复发单。引擎先写/外部先写/重启重放 × 单腿/多腿/错单号 × LONG/SHORT，应只记一笔且金额守恒；核验成功才补 ACK。先在隔离环境以这三组做行为回归，再另批只读查历史影响，不自动改历史账。

## 3. P1：证据能否支撑决策

| 发现 | 证据及影响 | 最小改进与验收 |
|---|---|---|
| DA 降频截至 12-28 最多 29 日，代码没有上界【L】 | `scripts/settle_da_frequency_cap_pivot.py:38–43,76–97,129–164`；`scripts/pnl_expectancy_pivot_analysis.py:44–59` 只限起点。`app/utils/holiday_calendar.py:69–77,104–105`：11-16 至 12-28 含首尾，31 个工作日减 11-26、12-25；半日市已算入。合成 29 日 `TOO_EARLY`，加 12-29 变 30 日 `GRADUATION_CANDIDATE`，不代表自动实装。 | `shadow_registry.py:4872–4877` 近似日期与 12-04 裁决第 31 行“死线不变”须明示冲突。按固定日截入组，窗内未结另列，窗外追加不改变冻结样本。12-28 证据不足按原处置流程呈裁，不延、不降、不自动改注册表。 |
| entry-confirm 以毛代净可翻转判分【L】 | `scripts/settle_entry_confirm_forward.py:387–392,515–525,638–675`：`COALESCE(pnl_net,realized_pnl)` 未扣费。合成 10 个配对日，一笔已平、净额与费用均缺、毛 +10 的成交，使 treatment resolved 从 60/64=93.75% 变为 61/64≈95.31%，`INSUFFICIENT → PASS`。这不是现网 PASS。 | `pnl_net` 有效优先，否则仅毛额和费用均有效时相减；缺证据保留成交存在性，以 `net_unknown` 单列，不当弃单、不填零。对照降频 `_is_settled` 及 `_net` 缺费当 0 的同类路径。只并行对读，不改 95% 门或覆盖旧结果。 |
| 日 K 暂缺可固化为整日 ADV 豁免【L】 | `intraday_indicators.py:625–666` 按标的/日缓存 None，`trigger_flow.py:750–759` 只消费拦截。首次空、第二次已可恢复，连续两次 `no_adv_data_failopen` 仅取数一次；清合成缓存后同输入 1% > 0.5% 被拦。只是流动性子门，不代表实际开仓。 | 先计量来源、末根有效交易日、失败原因和负缓存年龄；另批有界重试，防额度风暴。`extended_hours_entry_executor.py:1971–2005,2030–2039` 将分钟线失败和有效 bar 不足折叠为结构缺失，保留原判定并单列原因。日 K 的 RFC-226 待裁，不直接套分钟线。 |
| DA 非有限置信度会成为最高值【L】 | `pipeline.py:1077–1095` 使用默认 JSON 解析；`bridge_adapters.py:151–162,194–206` 只验身份，NaN、+Inf 均变 0.95，对照 0.56 不变。未证实外部生产者曾输出此值。 | 在桥接边界对数值做有限性、类型、单位校验；并行报告非法、合法零候选、上批残留。缺失不提升为强证据。隔离异常行或拒整批须比较 fallback 行为后另裁。 |
| G-02 重启失败仍报“新代码已入进程”【L + S】 | `scripts/deploy_freshness_check.py:158–163,220–236` 未看 restart 返回码；模拟 rc=1、旧服务仍 active，函数返回 True；失败路径也写冷却，主函数返回 0。该脚本本身未执行工作区/在途核查及启动冒烟。 | 部署漂移自愈复用已有 `restart_ftseek_us_guarded.py:56–114` 适用检查，加批准版本、工作区、持仓/在途、前后进程身份和 `startup_smoke_check.py` 回执；区分尝试冷却和成功状态，不无限重启。不要把计划部署限制机械套到失活救援。 |

## 4. 经济与工程的投入顺序

1. **保留采样，不把吞吐当收益。** `docs/OKR-2026-11.md:13,342` 冻结 11 月 DA 159 笔净 −31.1761 bps，KR1 未达、KR2 达标。另一个口径：`DEB-20261210-nightly-1000-performance-frontier.md:11–17` 7 月至 12-09 的 PLAYBOOK_SIM 混合窗 986 笔，毛 −1.41 bps、费 11.14、净 −12.55。两窗不可作前后对比或外推到今日。暂不扩大名义额、不靠加深 prompt 或放宽入场追样。保留 EXT strict/research 分臂；同账户容量约束、未成交、成本未知和实际净额分别报告。按 ET 日聚类、MDE、去极端贡献和样本外窗口评价；任何新研究轴另裁。
2. **优先把数据缺失变成可归因事件。** 12-14 ET RTH 历史终验：auto_execute 9 轮最大 34.7s，额度恢复 9 次但 breaker 开 43 次、fallback 55 次；过龄 7 次全在同一票，另有 GC 10.038s。不能证明当前时延、因果或盈利。应先看持仓/有效计划逐票新鲜率、独立受影响票数、用于执行的报价龄、退出成功检查间隔和未决意图年龄；再决定额度分流和资源隔离。以现有 owner 为准，先测再限额。
3. **优先测试不变量，不再以迁行充当解耦。** 2,319 个 Git 跟踪 Python 文件 AST 可解析，`app` 555 文件 223,243 物理行，按 AST 起止含嵌套定义统计 17 个函数超过 500 行。`pipeline.py` 3,698 行过棘轮，但 `auto_execute_flow.py:365` 单函数 2,179 行，`exit_monitor_flow.py:38` 1,262 行。用真实入口+假券商的输入输出契约保护，再逐步分离纯判定、提交、确认与记账；不要一次重写。`.github/workflows/ci.yml:33–52` 全测之后才跑改动静态检查；多提交 push 仅比较 HEAD~1，删除文件还会进编译。建议独立静态 job，按事件基点和现存文件筛选，保留隔离全测。首批优先应急与判分反例，非增加字符串断言。
4. **验证能恢复而不是只看备份成功。** 12-14 旧记录单文件约 85 MB，备份剥离 `raw_artifact`；核当前大小再迁移。优先隔离恢复演练：持仓、成交、退出意图、在途 marker 的切点能否一致，能否证明回放不会二次提交；记录恢复耗时、可接受数据损失和明确缺项。备份失败、需要处置的状态变化经现有 Hub 发送并记录通道结果，日常正常保持静默。

## 5. 复现与局限

- 文件与语法：`git rev-parse --short HEAD`；`git ls-files '*.py' | wc -l`；`python3 -I -B -c 'import ast,pathlib,subprocess; [ast.parse(pathlib.Path(p).read_bytes()) for p in subprocess.check_output(["git","ls-files","*.py"]).decode().splitlines()]'`。本地 Python 3.12.3；`shadow_registry.py:996` 非法转义 SyntaxWarning，非语法失败。CI 目标 3.11。
- 隔离复现方法：`python3 -I -B` 仅从上述文件 AST 提取具名函数、去路由装饰器，内存替身替换模块、券商、时间等待和所有写方，不 import 项目。A 用假持仓 10、成交 3、平均价 11、成本 10、撤余单 True，检查重建参数与接口结果；B 用写删返回 False、存在文件读抛 PermissionError、EXT 预算通过且发送桩直接中断。ADV 连续给空列表与 3 根 volume=1000 的历史 bar，价 10、计划 10 股；G-02 模拟非零返回码与 `active`。
- 判分复现：提取 `settle`、原人群拆分和 `_net/_bps`，每天依时间顺序三笔名义各 1000，净额 `[2,2,-4-(交易日序号%2)]`，从 1 编号。entry-confirm 用 SQLite `:memory:` 执行原 `load_trade_by_decision` 查询，再调原 `tail_objective`；10 日轮转，treatment 前 60 条净 +1、余 4 条无可证净额，其中第 61 条有毛 +10；holdout 20 条 `SL_INITIAL` 净 `-1-i%3`（i 从 0 起）。对照保持成交存在集合不变，只移除缺费用的净额映射。输出见 §3，均为故意构造的边界样例，不是实测收益。
- **未验证**：未运行全仓 pytest、真实应用/HTTP 中间件、生产日志和数据库、券商、生产 DA、仓外调度、部署与恢复演练。当前工作区没有冻结的 11 月原始 JSON，未用滚动重算替代；历史数字来自已标注文档。无真实下单、推送、代码/配置/环境/调度改动。此报告和 handoff 为唯一文档改动，未提交。最后更新：2026-12-16。

## 6. 独立复核（Kimi，2026-12-16）

### 6.1 结论与复核基点

**结论：`CONFIRMED_WITH_MATERIAL_ADDENDA`。核心代码病灶和隔离反例可信，但当前可达性、影响范围及实施顺序须按本节补记；可以进入分批实施设计，不能把原报告当成一次整包上线授权。**

- 复核基点为当前 `HEAD=aeae03195` 及现有工作区，不是停留在原基线 `ca1f169ca`。A/B 涉及文件自原基线未变；C 之间的 `c171993af` 只改变 ACK 标注提交分支，没有改变三行数量/ACK/marker 反例；备份现状已有后续修复。
- 三路只读复核分别覆盖 A/B、C、P1；主控另核 §4/CI/后续提交，并以 `mode=ro/query_only` 复核真实净额缺列记录和现有裁决产物。没有真实下单、紧急 API 调用、券商调用、重启或生产写。
- 下文“真实记录”只证明尺子已被污染，不证明已发生错误毕业、错误实盘全平或真实资金事故。

### 6.2 A/B：成立，但优先级和语义须修正

1. **A 的部分成交误报链路成立，但当前 API 是硬禁用状态。** `order/executor.py:560–648,707–725,870–874` 的确把 `submitted` 当 `success`，部分成交仍有 `success=True`；`routes/risk.py:398–421` 因而可把 3/10 计成 `closed=1`。但当前 `.env.us` 未配置 `EMERGENCY_CONFIRM_TOKEN`，`routes/risk.py:321–335` 对每次调用都在持仓查询前返回 503。因此这是**启用令牌前必须修的潜伏 P0**，不是今天可被该端点触发的假全平回执；不得为了验收而擅自配置令牌。
2. **`fully_flat` 的实际机制比原文更宽。** `routes/risk.py:421` 是 `(not skipped_playbook and not errors)`，并不使用 `closed` 或券商最终仓位；零数量标的被跳过也可能为 true。既有 R-9 安全契约必须保留：**只要请求范围内有 skipped / partial / unknown / error / 未决腿，`fully_flat` 就不能为 true**，不能只核验本次实际提交的子集。
3. **不能简单翻转既有 `success` 布尔值。** `tests/web_dashboard/test_close_position_p1_contracts.py:138–145` 已把部分成交时 `success=True` 固化为“券商已受理”契约。最小兼容修法是增加结构化 `accepted/filled_qty/residual_qty/cancel_status/flat_verified` 等结果，路由按实成与独立回读判 `fully_flat`；另改布尔语义须单独契约评审。撤余单失败后仍重建保护的路径也必须进跨层反例，防止余单与新保护单并存。
4. **跨账户问题成立但不宜全局改 symbol guard。** 当前 `TRADE_ENV=1` 下，同名 SIM 行可遮蔽手动 REAL；反向的 `PLAYBOOK_LIVE` 行也不在该 SIM 库内。该 symbol-only guard 被 position_sync/monitor/scheduler/order_executor 多处共享，首批只在紧急接口本地钉住目标账户与结果，不做全局账户重构。
5. **B1 应改为“运行时跨进程不生效”，不是“未必即时”。** core 与 dashboard 是独立 systemd 进程；`mode_switch_service.py:383–411,433–464,493–496` 仅启动时读 YAML、之后只读本进程内存，热重载也未同步该 singleton。Dashboard 显示“已停止”时，运行中的 core 不会因这次 toggle 停扫描；重启 core 后才按 YAML 重新读取。若 core 读到 OFF，`signal_pipeline.py:182–209,325–357` 确实会在心跳后继续跳过月报、日周复盘和财报刷新，不能用整体 gate 修控制语义。
6. **Kill Switch 布尔忽略、读失败折叠、EXT 盘前缺口均成立。** 外层 cron 直接调用 EXT 脚本，没有报告未排除的另一道拦截；RTH 也只在轮次 preflight 检查，并非最终提交前再查。实施前需把返回改成结构化结果：`activate` 可能文件已写成功但通知失败后返回 False，单布尔无法区分“持久化失败”和“通知失败”。`ACTIVE/CLEAR/UNKNOWN`、过期代际防误删、RTH/EXT 最终提交前检查均属执行行为变更，须各自影子/审批，退出链保持不受阻。

### 6.3 C：三行反例在当前 HEAD 全部复现，另发现 ACK 标注持久化缺口

- 使用真实生产函数、内存/临时 SQLite 顺序回放，三行结果仍逐字成立：①正确合并为 10 股的账被 owner=6 的身份比较拒绝，ACK 不成立而 marker 清除；②外部只记末腿造成闭仓 6 股/均价 101 时，可巧合通过 ACK 谓词并清 marker，但正确账应为 10 股/101.4；③漏首腿的 7 股账身份不符并保留 `booked_receipt_conflict`。
- 根因锚点不变：`position_sync.py:1734–1746,2801–2833` 按 symbol 只留最新委托；`overnight_gap_budget.py:197–233` 再把这个“剩余量”与历史减仓合并；`close_flow.py:99–127` 与 `exit_external_close.py:14–57` 混淆原始数量和剩余数量；`sim_entry_budget.py:387–478` 未区分未平仓与已平仓就重建入场量。
- **新增 C4：ACK 前标注在生产共享连接形态下仍不持久。** `pipeline.py:3280–3283` 只有 `owned_connection=True` 才 commit；生产 `exit_monitor_flow.py:530,667,1271` 传入共享 `conn`。`_close_trade_record` 的异常路径先 rollback，随后标注 UPDATE 留在调用方事务里；`tests/test_exit_external_close_ack.py:267–280` 甚至明确钉住“调用方 rollback 后标注消失”。因此不能把 `c171993af` 概括为生产路径已完成 ACK 前持久化。不能草率给共享连接补 commit 而误提交无关事务，须在同一批设计清晰的事务归属。
- 最小安全不变量：外部事件必须覆盖最终意图创建时的全部余量并保留所有成交腿/订单号；已闭仓身份比较使用 `row.quantity − booked_partial_qty` 与 owner 余量同尺；ACK 以 durable legs 的数量、价款、订单集合核验；marker 只对未平仓行做 `remaining + partials` 重建，已闭仓行必须已经恢复原始入场量。缺证据停留对账，不猜价、不 ACK、不清 marker、不自动改历史账。
- 现有测试没有“部分减仓＋外部先写＋多腿最终意图”的跨层用例。独立复跑：外部平仓/ACK **28P**、SIM marker **97P**、canary **26P**，全绿但不覆盖上述反例。

### 6.4 P1：全部成立，其中净额污染已是真实输入而非纯合成风险

1. **DA 降频**：日历上限 29 日、12-29 才到第 30 个潜在交易日的算术正确；但真实 cohort 另有 11-20 无 PLAYBOOK_SIM、12-08 仅 EXT，按 12-15 实载人群，即使之后每个交易日都有有效行，12-28 也最多 **27** 日、12-29 最多 **28** 日。注册表“到期自动 KILLED”也没有运行时状态迁移实现，不能依赖脚本自动处置。固定截止/cohort 是冻结判据变更，当前只允许增加“可达天数/到期不可达”只读提示，不得自行加 `_load` 上界或顺延死线。
2. **entry-confirm**：`COALESCE(pnl_net,realized_pnl)` 的假 PASS 机制成立，且真实库已有 **6 条** `PLAYBOOK_SIM + external_close + sync_recovery_backfill` 已平仓行同时缺 `pnl_net/fees_est`、只有毛额，合计毛 **+$98.82**。当前 artifact 仍为 `INSUFFICIENT`，treatment 覆盖率 **221/252=87.7%**；去掉这 6 条为 **215/252=85.3%**，均未过 95%，所以是活跃污染但**不是现网假 PASS**。
3. 修复面不能只改 `:387–392`：同文件 `:258,261` 的主判分 loader 和 `:360` 的 fills loader 也有同口径。安全落地是全部读数并行新增 `net_known/net_unknown` 与修正净额，保留原正式字段、原 95% 门和历史产物，另裁何时切换裁决源；DA settler 的缺费当 0 同类路径同步对读。
4. **ADV 负缓存与 EXT 原因折叠成立。** 首批只加来源、最后有效交易日、失败原因、负缓存年龄等 record-only 计量；有界重试改变额度行为，仍待 RFC-226 与独立批次。EXT 拆分 ledger 原因须同步既有测试和口径说明。
5. **DA NaN/+Inf→0.95 成立，且当前样本未发现非有限值。** 非法行置中性、跳过或拒整批会改变候选/fallback，须影子比较后另裁；边界校验还不能只查 confidence，入场价、SL/TP、position_suggestion 同样缺类型/有限性校验。
6. **G-02 成立且失败会写 6h 冷却、主流程 rc0。** rc、前后 MainPID、启动冒烟、失败非零退出、尝试/成功冷却分离可直接做隔离修复；但不能原样复制 guarded 脚本的 `app/ scripts/` 工作树范围，因为 deploy 扫描面是 `app/+main.py`，当前无关 scripts WIP 会造成误阻断且 `main.py` 反而漏查。“批准版本”的 SSOT 和持仓时是否允许失活救援仍是策略决定，不自造限制。

### 6.5 §4 当前状态与推荐实施顺序

- CI 三项问题由 `.github/workflows/ci.yml:33–52` 直接确认：全测后才静态检查、push 固定 `HEAD~1`、删除文件未过滤。当前 AST 复算 2,321 个跟踪 Python 文件均可解析；`app` 内 >500 行函数仍为 17 个；`pipeline.py` 已因后续 +2 行到 **3700/3700**，后续修复不得继续向它堆行。
- 备份项已部分过时：`c171993af` 已落 gzip/CRC/原件一致/100MB 失败关闭，且临时恢复 SHA256、SQLite integrity_check 已验；本轮独立复跑 `tests/test_backup_compression.py` **10P**。剩余是异机拉取后的整链恢复与防二次提交演练，不重复实施本地压缩修复。

| 批次 | 可做什么 | 明确不做什么 |
|---|---|---|
| 1 · 控制回执真实性 | A 增加实成/剩余/残单/账户/未知态与假券商跨层测试；B 持久化结果结构化，False/异常不假成功 | 不启用 emergency token；不翻转已受理布尔契约；不做全局 guard 重构；不调用真实全平 |
| 2 · C 独立账务批 | 全腿证据、同尺身份、ACK 前持久化、开/闭仓 marker 三反例＋LONG/SHORT/重启回放 | 不自动改历史；不降低身份门；不与 A/B 或策略变更混合上线 |
| 3 · 尺子并行对读 | entry-confirm 三个 loader 全修并行读数；DA 可达天数提示；ADV/EXT 计量 | 不覆盖正式 verdict；不改 95%/30 日/12-28；不直接重试或拒候选 |
| 4 · 运维/CI | G-02 失败语义＋隔离故障注入；独立静态 job；正确事件基点和现存文件过滤 | 不在测试里真实 restart；不机械引入持仓阻断或新批准版本源 |
| 另批影子/裁决 | Kill Switch 三态及最终提交接线、系统开关跨进程语义、NaN 处置、ADV 重试、正式尺子切换 | 不借“P0 已确认”绕过 C4 影子、一次一变量、四锁和用户裁决 |

### 6.6 本轮凭据与未验证

- 可复跑（顺序执行，不与全仓 pytest 并行）：
  - `PYTHONPATH=. ./venv/bin/python -m pytest tests/test_external_close_book_reconciliation.py tests/test_exit_external_close_ack.py -q`（28P）
  - `PYTHONPATH=. ./venv/bin/python -m pytest tests/risk/test_sim_entry_budget.py -q`（97P）
  - `PYTHONPATH=. ./venv/bin/python -m pytest tests/playbook/test_overnight_gap_budget_canary.py -q`（26P）
  - `PYTHONPATH=. ./venv/bin/python -m pytest tests/test_backup_compression.py -q`（10P）
- 主控真实只读核验：6 条 gross-only 行 id=`2032/2035/2039/2040/2041/2043`；`data/shadow/entry_confirm_forward_latest.json` generated_at=`2026-12-16T06:37:02.943105+08:00`、verdict=`INSUFFICIENT`、treatment=`0.877`、holdout=`0.84`。未改写数据库或 artifact。
- 未运行全仓 pytest、真实 HTTP/券商/紧急端点、真实 restart、异机恢复；未改任何 `.py/.yaml/.env/cron/DB`，未提交。当前结论支持**分批修工程与尺子**，不支持提频、扩仓、切 REAL 或宣称经济改善。

## 7. 批次 1 实施：控制回执真实性（用户「按照建议执行」，2026-12-16）

### 7.1 范围与未做事项

本批只实施 §6.5 的批次 1：A 的实成/余量/残单/账户/未知态和最终券商核验，B 的暂停/恢复持久化回执及前端结果检查。**未配置 `EMERGENCY_CONFIRM_TOKEN`，未调用真实 HTTP/券商/紧急全平，未改 Kill Switch 读取三态、系统开关跨进程语义、RTH/EXT 最终提交门，未改 config/env/cron/DB/策略阈值，未重启、未提交、未推送。**

改动为 6 个生产文件＋2 个测试文件：`emergency_interceptor.py`、`data_service.py`、`manual_order_service.py`、`order/executor.py`、`routes/risk.py`、`dashboard.js`，以及 `test_close_position_p1_contracts.py`、新 `test_emergency_control_receipts.py`。现有资本流/canary/Obsidian WIP 未卷入。

### 7.2 实际实现

- **兼容旧契约**：平仓 `success` 仍表示券商已受理，旧 `activate_kill_switch()/deactivate_kill_switch()` 布尔接口保留；新增 `execution` 与 `activate/deactivate_kill_switch_result` 供控制面使用，不把部分成交或通知请求误写成全平/送达。
- **逐标的证据**：`order/executor.py` 带出 `accepted/outcome/requested_qty/filled_qty/unfilled_qty/remaining_qty/order_status/residual_order_status/protection_rebuild_status`。撤单只写 `cancel_accepted`，保护重建无可靠回执时写 `attempted_unverified`；提交后审计异常保留 accepted 或标 unknown，不改写成确定拒单。
- **权威初始输入**：`data_service.py:376–448` 使用请求内独立的 REAL 券商快照，不读其他请求共享的权威闩，不用 DB fallback 执行盲平；`RET_OK+None` 不是权威空持仓。初始持仓非权威时 503，零成交/部分成交/查询未知均不自动重发。
- **最终独立核验**：`routes/risk.py:61–158` 要求所有实际处理标的均为 closed、同账户最新券商无剩余持仓、相关订单均终态、无 skipped 才允许 `fully_flat=true`。拒单不能被外部平仓事实“洗成成功”；数量不可解析保持 unknown。最终查询失败仍返回已发生操作的结构化结果，但 `fully_flat=false/verification_status=unknown`。
- **历史活跃腿**：`order/executor.py:940` 合并今日 `order_list_query` 与近 90 日活跃 `history_order_list_query`，任一查询失败即不可判全平；响应明示 `history_window_days=90` 和 `coverage=today_all_orders_plus_active_history_last_90d`。**更早 GTC 未覆盖，是启用令牌前真实券商验收的剩余边界。**
- **暂停/恢复**：`emergency_interceptor.py:122–196` 分离 `persisted/persistence_status/notification_status/error`；写后回读、删后确认不存在。通知只标 `requested_async`，不冒充送达。包含 Playbook 仓时若 Kill Switch 未持久化则 502 且不下平仓单；通知失败单列 warning。前端 `riskCmdPost` 同时检查 HTTP 与业务 `ok`，失败不再静默。

### 7.3 独立审查与反例收口

非实现者第一轮判 NO-SHIP，指出 F1 拒单可被外部平仓洗成 fully_flat、F2 不可解析数量被标 closed、F3 历史 GTC 盲区、F4 提交后异常被误标 rejected、F5 撤单确认措辞过强、F6 错用 `update_time`。主控逐项修复并补反例；F3 第二轮又纠正为 SDK 正确的 `history_order_list_query`。最终同一独立审查方结论 **SHIP（仅本批代码与隔离验收）**，并核对安装版 Futu SDK 的函数签名、日期窗和活跃状态枚举。

覆盖反例包括：0/10、3/10、10/10、撤余单未确认、最终持仓/订单查询超时、同票 Playbook/REAL、暂停写删失败、通知失败、交错请求、拒单后外部已平、最终数量不可解析、提交后审计异常、历史 GTC、非权威空列表及前端业务错误。全部使用内存替身；前端另在 Node VM 以 fake fetch 执行业务错误反例，非仅源码字符串断言。

### 7.4 验证与未验证

- 最终回归：`PYTHONPATH=. ./venv/bin/python -m pytest tests/web_dashboard tests/execution/test_kill_switch_failclose.py tests/test_critical_alert_async_durability.py tests/test_critical_alert_single_path.py tests/test_w456_log_hygiene_ratchet.py -q` → **250 passed**（含 W456 日志卫生棘轮）。
- 其余棘轮/配置/仓锚：**64 passed / 2 failed**。两个失败为既存 `except:pass 930→931` 与配置普查 3 死键；干净 `aeae03195` 隔离 worktree 也复现 `except:pass 930→931`，本批净增 0，未抬基线、未改配置。
- `git diff --check`、`scripts/check_undefined_names.py`（本批 Python 文件）、`node --check dashboard.js` 均 rc0。
- **未验证**：全仓 pytest、真实 HTTP 中间件、真实券商订单/持仓及历史 GTC 能力、90 日以前活跃单、生产服务激活、激活后启动冒烟、真实紧急 API 调用和经济效果。当前 `EMERGENCY_CONFIRM_TOKEN` 仍未配置，端点保持 503；生产重启/激活须另批，不得把独立审查 SHIP 解释为已上线或已证明真实账户可全平。

## 8. 12-16 复核后执行：批次1入库/部署 + G-02失败语义 + 净额并行证据（用户「确认后执行修复」）

### 8.1 复核结论（修正此前口头补充的两处口径）

- 外部平仓行缺 `fees_est/pnl_net` **是 RFC-225 故意设计**（`position_sync.upsert_external_close_trade_record`：「外部路径没有完整费用证据，fees/net 不伪造」），非遗漏 bug。真正可修的是尺子侧：`settle_entry_confirm_forward.load_sim_pnl` 的 `COALESCE(pnl_net, realized_pnl)` 把 6 条仅毛额行当已知净额（真实库 190 行中 6 条、毛额合计 +$98.82，`net_used=-1346.41` vs `net_known=-1445.23`）。本批只加并行披露，不改 formal verdict/95% 门。
- Kill Switch 忽略布尔返回一项**已在批次1未提交代码中修复**（`routes/risk.py` 改用 `activate/deactivate_kill_switch_result` 并检查 `persisted`），本批提交后已随重启进入生产进程；系统开关跨进程不生效、EXT 最终提交前不查 kill switch 仍属行为变更，未做，仍待影子＋裁决。
- 日K配额：`test_refresh_daily_bars_quota.py` 明确契约「quota 命中不得中止扫描（窗内票重复请求免费）」；配额口径为 **7日窗按 distinct 标的计**，300 槽被 29 active cohort＋字母序前 271 冷票长期占满 ⇒ 尾部 197 冷票停在 12-07 属结构性分配问题（RFC-226 待裁），不是可单方面改排序修掉的 bug。本批不动刷新策略。

### 8.2 实际改动与验证

- **提交批次1** `9033c1a74`（6 生产文件＋2 测试＋本 DEB）：`git status` 原 6 个 app 文件自 12:19–12:53 未提交，G-02 安全窗（次日 09:00–12:00）将自动重启把未入库代码带进生产；按需重启前已核在仓仅 META LONG 2、`playbook_exits` 556 BOOKED/858 TERMINAL。复跑 `tests/web_dashboard + kill_switch_failclose + critical_alert* + W456` **250 passed**；清 `__pycache__` 后 `systemctl restart ftseek-us`（MainPID 1123897→**1163433**）＋ `startup_smoke_check.py --wait 90` **8/8 exit=0**；重启后 META 逐字在仓、零 Traceback/CRITICAL；未配置 token、未调真实券商。
- **G-02 失败语义**（`scripts/deploy_freshness_check.py`）：`do_restart` 检查 `systemctl restart` 返回码（rc≠0 一律 False）；`main` 另核 restart 后 MainPID 必须变化，失败文案分「restart 未成功/MainPID 未变化」并 **返回 1**（旧实现失败也 rc0）；失败仍写 6h 冷却防重启风暴。新增 3 例：rc=1+旧服务 active ⇒ False；rc=0+active ⇒ True；MainPID 未变 ⇒ 非零退出。`tests/test_deploy_freshness_check.py` **17 passed**。
- **entry-confirm 净额并行证据**（`scripts/settle_entry_confirm_forward.py`）：`load_sim_pnl` SELECT 加带 `pnl_net, realized_pnl` 原始列（`net` 仍 COALESCE）；新增 `net_evidence()` 与产物 `net_evidence` 键（`n_net_from_pnl_net/n_net_recomputed_from_gross_minus_fees/n_net_unknown_gross_only/net_used_by_verdict_sum/net_known_parallel_sum/net_unknown_gross_sum`，unknown 不补 0）。真实只读 dry-run（OUT 指向 /tmp）verdict 仍 INSUFFICIENT、treatment coverage 0.877 不变、net_evidence 报 190 行/6 条仅毛额/+$98.82。新增 `tests/test_entry_confirm_net_evidence.py` 4 例；与 deploy/settle 相关回归 **49 passed**。
- **未做/未验**：日K额度分配策略（需 RFC-226 裁决）；系统开关跨进程、EXT/RTH 最终提交前急停、RESTART 后启动冒烟整合（行为变更须影子）；90 日前 GTC、真实券商/HTTP 未验；全仓 pytest 未跑；未 push；未改历史 6 条账（仍按「不伪造费用」保留 NULL，由并行读数显式披露）。

## 9. 2026-12-18 当前态独立核查：批次1确认有效；全仓守卫仍有后续 EXT 时区回归

- **入库/部署状态勘误**：批次1已提交 `9033c1a74`，当前在 `origin/main`，6 个生产文件、2 个测试文件与本 DEB 自该提交后无相关未提交漂移。§8 已记录 12-16 主服务激活；本节取代 handoff 残留的“未提交/未激活”现状描述，不改写 §7/§8 当时状态。
- **当前运行态**：主服务 MainPID **1399375**（2026-12-18 11:00:16 CST），active/running、NRestarts=0；现场 `scripts/startup_smoke_check.py`（不带 `--wait`）**8/8、exit=0**。Dashboard service 空闲退出属 socket 设计，`ftseek-dashboard.socket` 为 active/listening（127.0.0.1:8901、enabled），不是故障。`EMERGENCY_CONFIRM_TOKEN` 仅核键存在性仍 False，未调用真实紧急 API。
- **当前复跑**：控制回执＋G-02＋净额证据定向 **92 passed / 1 skipped**；批次1完整回归 `tests/web_dashboard + kill_switch + critical_alert + W456` **250 passed**。本批 `diff-check/undefined-names/node --check` 均 rc0。
- **不能称全仓绿**：其余守卫 **62 passed / 4 failed**。`except:pass 930→931` 与配置 3 死键为既存项；新增两条 UTC−4 棘轮来自后续 EXT 提交 `5942fc2de` 的 `tests/test_ext_entry_deb20261217_hardening.py:134`（`timezone(timedelta(hours=-5))`），与批次1文件无关，须由该后续批次单独修正，不得在本确认轮混入代码改动或抬基线。
- **最终边界**：可确认批次1代码有效、已入库、已部署、当前服务健康；仍未证明真实券商紧急全平端到端结果，90 日以前 GTC 仍不覆盖，真实 HTTP/券商/紧急 API 未调用。生产启用紧急令牌前仍须独立真实能力验收。



