# DEB-20261209 · 全链路零新增成交与日K额度/取数瓶颈只读审计

> **状态**：只读核查完成；除一次历史日K只读探测外零外部写、零订单、零生产配置改动。
> **范围**：ET 2026-12-08 完整 DA→指令→触发/门→预算→订单→退出→回填链；RFC-225 首窗另见对应 DEB §8。
> **用户问题**：「基于昨日完整的全链路，从日志记录到的信息检查…依然没有成交…合理改善优化点」。

## 1. 先统一“没有成交”的口径

- 全链并非零成交：旧 GOOG #2000 正常平仓费后 +$9.12；EXT 盘前新 GOOG #2001 入场；RFC-225 对 GOOG/AMZN 各做一次减仓。
- **DA 主通道当日新增成交=0**。36 raw+36 final → 24 指令（BUY6/SELL_SHORT11/SKIP7），17 条非 SKIP 均未形成 DA 新仓。
- 不是预算耗尽或订单拒绝：资金预算正常，entry outbox 无积压；所有新候选在订单前被门拦截/到期。
- 指令5923 GOOG 的 `BOOKED` 是22:45 CST日志「broker已有持仓(playbook自成交)，回填entry=287.47，跳过重复下单」；对应实际交易#2001为EXT且 instruction_id=None。AMZN5924为SKIPPED_EXISTING_POSITION但executed=1。**这两个状态不能当DA新成交。**

## 2. 漏斗事实

### 2.1 上游候选

`data/shadow/candidate_funnel.jsonl` 当日批次62只：21 rejected_ineligible（20 low_atr、1 price_floor）、3 budget_cut、2 duplicate、36进入DA主分析。

### 2.2 指令与终态

- 7 SKIP中6条 `entry_confirm_reversed`，1条RIVN费用地板。
- 22条仍 `execution_state=PENDING`，14条末次为after_cutoff；实际不再可交易却不终态，影响看板与回填语义。
- 主拦截分布（`terminal_block_reasons`）：falsification_vwap_slope、vwap_gate、vol_gate、borrow_pool等；3条HOLDOUT是刻意对照，不应为了成交取消。
- 19条指令的 `reprice_audit.rounds` 合计648；这是每轮评估/审计计数，不是648次实际改价。after_cutoff遥测560行（14×约40），有降噪空间。

### 2.3 入场数据饥饿

`entry_data_fetch.py::_scheduler_state` 每个 scheduler 只有一个全局flight。`trigger_miss_telemetry.jsonl` 当日：

- `deferred_entry_data_unavailable=69`：busy60、timeout9；
- 09:45 ET单分钟21条、09:48十五条的集中爆发；09:51八条；12:08十条；
- 09:45日志显示OLLI慢调用/日K失败后，其他标的同轮busy。
- 这会造成开盘关键窗延迟，但后续仍有确认与多轮证伪门，不能把全天零成交全归因于它。

## 3. P0：日K历史额度耗尽与评价失明

### 3.1 实证

- `logs/refresh_daily_bars.log`：05:05扫描404只，05:13完成 **30成功/374失败**。
- `pangan_rebuild.log` 05:59再次显示30最新/374失败。
- 主服务05:00亦有多次 `FutuLV3 DailyK ret=-1,msg=None`，Router对部分票转TwelveData。
- 只读探测 `US.ORCL request_history_kline` 于10:47 CST返回原文：**「历史K线额度不足，请求失败（已用正股额度300/300，期权0/60）。额度会在7天后全部释放。」**

### 3.2 直接后果

- `playbook_instructions` 当日24条只有3条有 `fwd_return_intraday/open`，T1/T3=0。
- 既有 `verdict_outcomes` 虽正是为“含未成交/SKIP”的反事实评价而建，当日仍只覆盖7条instruction、7条DA checkpoint；分钟窗covered=0。
- 少量有方向覆盖的结果有正有负（GOOG/UBER为负、SNDK为正等），不支持统一放宽门。
- `data_freshness_watchdog` 以目录mtime判 `replay_bars_daily OK`，30只成功掩盖374只陈旧，是监控盲区。

### 3.3 推荐修法（独立变量，先数据后策略）

1. 在刷新入口识别 `HISTORY_KLINE_QUOTA_EXHAUSTED`，聚合成一次带原文的WARNING；配额错误不再逐票无效重试。
2. 日K刷新从“404全量”改为活跃cohort优先：当前持仓+当日DA/EXT候选+现役研究必要宇宙；预留新票容量，冷门票不每日占额度。
3. 复用现有Router/Futu→备用源能力，但须显式记录source与复权口径，不能静默混装QFQ与未复权序列。
4. 看门狗改看目标cohort逐票last_bar与覆盖率，而非目录mtime；配额故障当天标DEGRADED。
5. 修复后重跑 `verdict_outcomes_ledger.py --days 10 --report`，先补评价，不据此追单。

## 4. 推荐优先级

| 优先级 | 改进 | 是否改变交易行为 |
|---|---|---|
| P0 | 日K额度治理+逐票覆盖告警+反事实回填 | 否；恢复测量与数据可用性 |
| P1 | 入场数据同轮批量预取/缓存复用，保留SDK有界等待，减少全局busy | 不放宽门；只降延迟，需延迟/覆盖对照 |
| P2 | 到期指令标EXPIRED/NO_TRIGGER；同股去重与真实成交分态；reprice区分evaluation/actual change | 否；修状态与遥测 |
| P3 | 数据恢复后按门做费后反事实，决定是否有单一门值得前瞻放宽 | 另立预注册+用户裁；当前不建议 |

## 5. 明确不做

- 不因“零成交”直接放宽VWAP/斜率/追价帽/借券门或取消HOLDOUT；
- 不把已有EXT仓回填成DA成交；
- 不用目录mtime代替逐票新鲜度；
- 不在300/300时继续对374票做无意义重试；
- 不宣称以上工程修复必然提升收益。

## 6. 复现凭据

- `logs/ftseek_us.log-20261209:5097-5136`：24指令、预算正常、trigger busy/timeout、GOOG/AMZN同股去重。
- `logs/refresh_daily_bars.log:5-38`、`logs/pangan_rebuild.log:4`。
- `logs/verdict_outcomes.log`：既有反事实台账与长期面板。
- 数据表只读：candidate_funnel/playbook_instructions/trigger_miss_telemetry/verdict_outcomes/trade_records。
- 日K错误探测为只读quote context，无缓存写入、无交易调用。

## 7. 根治设计：从局部修补收敛为一条数据—决策—评价链

### 7.1 根因判断

当前问题不是单个脚本失败：日K有多个独立刷新/回填写入方；404全量刷新没有7日300标的容量控制；入场每个候选在全局单飞worker中串行构造full context；指令的“已成交/已跳过/已有仓”语义混用；已成交与未成交的结局覆盖不一致。只修日志、重试或单个门都会复发。

### 7.2 A. 统一日K数据面（第一落地批，零策略变更）

- **一个逻辑SSOT、一个写调度器**：合并 refresh_daily_bars / holdings_kline_refresh / backfill 的写入协调；现有缓存可保留作存储，不另造复杂平台。
- **需求宇宙注册**：current positions、当日DA/EXT候选、现役研究分别注册，优先级与容量明确；冷门票不每日刷新。
- **7日300容量是一等资源**：按标的租约/预计释放时间管理，不为每个新候选无控制占额；配额耗尽立即fail-fast，不做374次无效重试。
- **逐标的血缘**：source、复权口径、last_bar、fetched_at、完整性；备用源须同口径校验，禁止静默混装。
- **发布门**：按required cohort逐票新鲜度/覆盖率发布版本，不看目录mtime；缺数显式DEGRADED并列出标的。

验收：required cohort当日新鲜覆盖100%或明确降级；quota错误0重复重试；新旧源抽样价格/复权一致；所有读者只读同一版本。

### 7.3 B. 入场同轮共享快照（第二独立批）

- 每轮先生成 `EntryContextBatch`：批量报价、必要日K、regime、持仓/预算、source_asof与content hash；候选只读同一版本。
- SDK有界等待保留，但不把每个标的full context塞进同一个全局flight；优先批量预取/本地计算，不靠扩大并发解决。
- 缺某票数据只显式标该票，不让一只慢票使21票同轮busy；同样本重放必须证明新旧决策等价，只降低延迟/资源消耗。

验收：正常窗busy=0、输入超时有界、P95评估延迟<现有3s阈值、同轮输入hash一致、历史回放门决策不变。

### 7.4 C. 指令状态与计划版本收口（第三独立批）

- 状态只保留可审计语义：GENERATED/WAITING_TRIGGER/SUBMITTED/BOOKED/EXPIRED_NO_TRIGGER/BLOCKED_FINAL/SKIPPED_EXISTING_POSITION等；cutoff后不得仍PENDING。
- `executed=1` 只能由真实成交回执推出；已有EXT仓去重不得把DA指令写成DA BOOKED。记录actual_trade_id/order_id与owner_lane。
- reprice拆 `evaluation_count` 与 `actual_plan_change_count`；只有实际计划变化才产生新plan_version和审计写，重复after_cutoff不逐轮刷写。
- 入场逻辑最终收敛为三层：硬资格（费用/流动性/借券）、计划有效性（价格/结构/失效）、执行（预算/价格/订单）；不再叠加彼此不可测的相似门。

验收：到期PENDING=0；executed与真实fill一一对应；同股去重零误归属；重复评估不增加计划版本。

### 7.5 D. 全候选统一结局账本（反馈闭环）

- 每个生成候选，无论成交、SKIP、被拦、HOLDOUT，都进入同一固定窗口结局账本；结局可=NULL但必须显式censored及原因。
- 每条门决策关联candidate+plan_version+data_version；费用、滑点、方向、固定horizon与市场/宇宙对照同尺。
- 任何放宽只比较同候选同窗费后增量；不许从执行后赢家反推门，也不以单日/少量样本调参。

验收：应评候选覆盖100%或显式censored；没有“目录OK但374票陈旧”的替代指标；某门未过前瞻判据就不改生产。

### 7.6 实施边界与回滚

- 顺序严格=A数据面→B同轮快照→C状态/计划→D评价反馈；不四线并行。
- Playbook唯一执行、现有durable order/exit ledger、RFC-225风控和REAL隔离不重写。
- 每批保留旧读适配器与双读/回放对照；失败切回旧读路径，不改写历史账、不追加交易授权。
- 该方案目标是消除结构性失明和无效循环，不承诺直接制造alpha；只有D层产生费后正增量证据后才议策略放宽。

## 8. 复核补充（2026-12-09 第二轮，只读复核；原 §1–§7 提案不变，仍待用户裁）

> 按用户「分析是否有补充和优化完善点」对 §1–§7 做只读复核（代码/日志/数据锚点核验）。
> 结论：主体判断成立（P0 数据病灶、单飞瓶颈、状态语义混用、A→D 严格分批），但有
> **1 个关键事实缺口、2 处设计修正、若干治理接线缺口**。本轮零生产改动、零订单、未提交。

### 8.1 关键事实缺口：额度上限不是常量——1000→300 回归未解释（P0 前置核查）

- 本 DEB 把「7日300」当稳定容量设计租约。但仓内权威记录 **2026-09-30 实测同一 API 额度为
  「1000 只正股/7天、期权 200」**（DEB-20260930-earnings-direction-replay §5.3，错误原文
  「已用正股额度：1000/1000，期权额度：0/200」；ADJUDICATED-CRITERIA C10 配套事实至今仍写
  「1000 只/7天硬上限不可扩」）。12-09 探测原文为「300/300，期权 0/60」。
- **正股 1000→300、期权 200→60 两上限同时缩水**，更像账户行情档位/订阅或富途政策变化，
  而非单纯用量增长。P0 动工前应先核因（富途官方文档/OpenD 版本/账户行情档位，必要时向富途确认）；
  若属档位问题，恢复档位可能比在 300 容量上做精密准入控制更便宜、更根治。
- 核因结果写回本 DEB；C10「1000只/7天」配套事实须同步勘误（判据字典改动须落档）。
  核因前 §7.2 容量参数应写「以实测上限为准（当前 300，9-30 曾实测 1000）」，不写死。
  本轮 web 检索无结果，原因未验证。

### 8.2 容量数学：需求≫额度，准入控制是硬约束不是优化项（补 §7.2）

只读实测 `candidate_funnel.jsonl`（12-02 起 7 天）：

- 原始扫描 distinct=**888**；`selection_status='selected'`（进入分析）distinct=**386**；
  budget_cut 439 行、rejected_ineligible 2227 行。日K缓存 404 票中 **143 票近 7 天从未进入漏斗**（冷票）。
- 仅「进入分析」候选的 7 天 distinct（386）已超 300 槽，尚未计持仓、EXT 候选、研究宇宙、分钟K消费方。
- ⇒ §7.2「预留新票容量」须升级为**硬预算+优先级准入**（持仓>当日计划>高分候选>研究），
  并显式接受「部分候选拿不到日K」→ 走备用源或 D 层显式 censored，不静默缺数。
  建议 P0 第一步先落「7日 distinct 需求 vs 槽位」逐日遥测，用数据定 cohort 尺寸。
- 额度按 distinct 标的计、同票重复请求不新增槽位 ⇒ 稳定热池便宜、churn 昂贵；冷票每日全量刷新是纯浪费。

### 8.3 额度是日K+分钟K共享资源；分钟侧饥饿同根因（补 §3.2/§7.2）

- `verdict_outcomes` 分钟窗读 `data/replay_bars_1m`（45 票）+`_extra`；其刷新方
  `pangan_daily_rebuild.py` step1 自建 OpenQuoteContext 拉 K_1M，**与日K共用同一历史K线额度**。
  §3.2 的「分钟 covered=0」与 374 票日K失败是同一堵墙，原文未点明。
- §7.2 容量预算须同时覆盖 K_DAY 与 K_1M 消费方（pangan、fetch_minute_bars*、各 replay 脚本、盘中 trigger 取数）。
- 仓内已有**零历史额度路径**实测先例：`extended_hours_entry_executor.py::_live_prior_bars`（L717）
  用 subscribe(K_DAY)+get_cur_kline，注释明写「不消耗历史K线额度，实测 0.04s」。
  **活跃 cohort 尾部增量刷新（last→today，1–3 根 bar）可评估改走订阅式K线**，把历史槽留给新票/深历史/研究。
  前提须实测：订阅额度占用、get_cur_kline 根数上限、复权口径与 QFQ 一致性——未验前不接线。

### 8.4 数据面现状是「两套存储+多写方」，不只是多写方（修正 §7.1/§7.2）

- 存储A：`data/replay_bars_daily/*.json`（404 票，refresh_daily_bars cron 写；verdict_outcomes/market_profile/A2 读）。
- 存储B：`data/cache/daily_kline_v1.json`（provider 持有，**已有 flock 跨进程合并、per-symbol fetched_at 仲裁、
  半截当日 bar 不落盘、相位感知缓存**；holdings_kline_refresh/backfill_forward_returns 经 router 读）。
- `refresh_daily_bars` **仍自建 OpenQuoteContext 绕过 provider 60次/30s 限速门**（L170-171；2026-09-10 注释
  L36-38 已点名此病灶，当年只加执行门未改绕过）；`holdings_kline_refresh` 注释明写「刻意不学 refresh_daily_bars 自建」。
- 建议 §7.2 明确：统一写调度收敛到 provider/router 既有合并写临界区（不新造写盘路径）；replay_bars_daily
  降级为投影/读适配；先落**写方+存储+消费方清单**（crontab 377/378/194/436/441、主服务 Router、pangan、
  backfill 族、Hermes cron），再谈合并；旧写方退役须过六面零引用审计。
- 配额错误分类应落在 provider 单一 choke point（当前 provider 与脚本都不识别「额度不足」原文），全消费方受益。
  脚本侧已有 MAX_ATTEMPTS=3 有界重试（DEB-20260910），缺的是**错误分类**：quota→立即 fail-fast，
  transient→保留有界重试。§3.3(1) 应引用该既有机制而非从零设计。

### 8.5 GOOG 5923 BOOKED 的代码级根因：跨车道对账回填（使 §7.4 可落地）

- `auto_execute_flow.py` already_held 分支（L737–794）：broker 已有同向持仓时，按
  **(symbol, 当日, direction, source_type='PLAYBOOK_SIM')** 查 trade_records 回填 entry/outcome='holding'，
  **无 instruction_id/decision_id/车道关联**。EXT 写库同为 PLAYBOOK_SIM
  （`extended_hours_entry_executor.py:4384` 代码实证），#2001 instruction_id=None（§1 已实证）
  ⇒ 被 DA 指令 5923 认领 → executed=1 + price>0 + outcome='holding' → BOOKED。
- 这**不是** 11-03 已修的幻影行（那类 outcome='already_held' 且 price<=0，`is_phantom_execution()` 可剔除）；
  本例 price>0/outcome='holding'，**现有幻影谓词抓不到**。AMZN 5924 的 SKIPPED_EXISTING_POSITION+executed=1
  反而是 11-03 设计内行为（executed 是覆盖仲裁闩，非成交标志，db.py L60 注记）。
- ⇒ §7.4「executed=1 只能由真实成交回执推出」**按字面实施会破坏 save_instruction 覆盖仲裁闩**
  （8/7–8/24 结算抹除事故教训）。修正表述：保留 executed 闩语义；①对账回填加车道/指令关联
  （匹配 instruction_id，无关联则标 cross-lane skip 而非 BOOKED）；②读数面不变量
  「BOOKED ⇒ 有 broker_order_id 或关联真实 trade」；③落 actual_trade_id/owner_lane。
  存量错账沿用「只报冲突不自动纠错」先例，加标注/视图不改写历史。
- 九律#1（source_type 切分）在此须细化到**车道级**：同为 PLAYBOOK_SIM 的 DA 与 EXT 不可互相认领。

### 8.6 P2 降噪须尊重 C4 既有裁决；终态机制已有宿主（补 §7.4）

- `trigger_flow.py` L283 注记（C4, 12-02）：「after_cutoff 遥测仍原字面、原频率落盘」是**刻意保留的逐轮审计证据**。
  降噪（560 行/日）应改为「保留逐轮语义的聚合表示」（每票每日一条+rounds 计数+首末时间戳），
  并在 DEB 显式记录对 C4 该句的修订，不静默改频。
- 终态不必新造：ABANDONED/EXPIRED 终态旗标已存在（auto_execute_flow L703，跨重启有效）；
  22 条 PENDING 是**未走到标记**而非无机制。P2 应补「cutoff 后收口标记」触发点，复用既有终态。

### 8.7 治理接线缺口（原提案未写，实施前必须补）

1. **推送**：配额 DEGRADED/逐票覆盖告警属新增推送 → 必须走 `app/push/` hub、默认静默、状态变化才推、去重
   （军规 2026-10-03）；§3.3(1)「一次 WARNING」须区分日志聚合与推送两件事。
2. **新字段三件套**：source_asof/content_hash/plan_version/evaluation_count/actual_plan_change_count/owner_lane/
   actual_trade_id 等新落库字段 → 基数自检 + 单位/量纲契约断言 + 消费方登记（军规 07-27/09-02/09-06），
   并评估 W2 棘轮基线影响；无消费方字段不进契约。
3. **B 批影子先行**：EntryContextBatch 改数据时序=行为相邻变更。§7.3 同样本回放等价是必要非充分——
   须加**双读影子期**（同输入决策 diff=0、延迟分布对照）+ 预注册判据 + 一次一变量 + systemctl restart 冒烟；
   「正常窗 busy=0」建议改为可测有界指标（单慢票不得拖同轮他票、busy 率/P95 阈值），避免绝对化验收。
4. **D 层禁造平行账本**：全候选结局账本应**扩展 verdict_outcomes_ledger 既有 SSOT**（减法R2 禁平行层），
   复用 ROW_KIND_EXCLUDE_PLACEHOLDER_SQL 排除 supply_placeholder、is_phantom_execution 剔除幻影；
   若属影子须注册 shadow_registry。判据显式带九律：n≥30、按日聚类+MDE、entry/open 双基准、禁跨窗拼接。
5. **看门狗**：逐票覆盖须同时盯三套存储（replay_bars_daily / daily_kline_v1.json / replay_bars_1m——
   后者当前**完全无新鲜度监控**）；阈值用交易日历相位（半截日K/假日），复用审计 followup 批次既有日历逻辑，
   避免重蹈 U11 假日误报注记覆辙。
6. **探测纪律**：request_history_kline 对窗外新票**只读也耗额度**；本次 ORCL 探测在 300/300 下失败故未耗槽，
   但未来配额探测应固定用窗内 canary 票并记用量台账。「只读」≠「零额度消耗」写进操作注记。
7. **回填预期管理**：§3.3(5) 修复后重跑 --days 10，但 374 票×10 天历史缺口**不可能在 300 槽内补回**；
   重跑结果须显式 censored（接 D 层），不得把部分覆盖当全量；历史补库另有「已裁不做」先例（C10），不自动追补。
8. **备用源容量与口径**：TwelveData 8 credits/min（router 注记）⇒ 374 票日K≈47 分钟级，须排程与自身配额预算；
   QFQ vs TD adjusted 口径差须逐票重叠窗抽样校验+源钉扎，禁静默混装（§3.3(3) 已提，补容量数）。
9. **卫生项**：`app/data/daily_active_pool.json` 是 2026-04-19 遗留死副本（真身在 `data/daily_active_pool.json`，
   12-09 02:32 新鲜，45/50）；§7.2 需求宇宙注册应基于 `app/utils/daily_active_pool.py` 活池
   （POSITION 不限容+MANUAL 20 常驻），并防读错副本；遗留副本清理另走六面审计。

### 8.8 本轮凭据 / 验证 / 未验证

- **凭据**：代码锚点 refresh_daily_bars.py L36-38/L170-171/L222、futu_lv3_provider.py L1812-1826、
  holdings_kline_refresh.py L16-26、auto_execute_flow.py L737-794、db.py L50-80/L484-515、
  trigger_flow.py L283-301、data_freshness_watchdog.py L59-61、extended_hours_entry_executor.py L717-740/L4384、
  DEB-20260930 §5.3、ADJUDICATED-CRITERIA C10；candidate_funnel 7日 distinct 实测（raw 888 / selected 386 / 冷票 143）。
- **验证**：只读 python 解析 candidate_funnel.jsonl + 缓存目录计数；logs/refresh_daily_bars.log tail 核对 30/374；
  零缓存写/零订单/零生产改动/未提交。
- **未验证**：①1000→300 回归原因（web 检索本轮无结果，须富途文档/档位核因）；②#2001 DB 行未本轮复查
  （source_type 已代码实证，行级 instruction_id=None 沿用 §1 实证）；③get_cur_kline 用于尾部刷新的
  订阅额度/根数/复权口径未实测；④TD 备用源复权一致性未抽样；⑤selected 口径按 selection_status 计，
  与「进入 DA 主分析」口径可能有微差。

## 9. 独立复核第三轮（2026-12-09）：§8.2 时间窗数字勘误；其余核心修正保留

> 按用户「另外一个Agent已经完成了DEB更新，请复查」进行独立只读复核；不改写 §8 原文，追加本勘误。

### 9.1 重要：888/386 是全历史，不是7日

独立逐行读取 `data/shadow/candidate_funnel.jsonl`（79批、文件mtime=2026-12-08 21:09:22），按每个候选自身 `observed_at[:10]` 过滤：

| 窗口 | raw distinct | selection_status=selected distinct | 缓存中未入该窗漏斗 |
|---|---:|---:|---:|
| **2026-12-02～12-08（7个ET日）** | **170** | **80** | 312 |
| 全历史（不过滤日期） | **888** | **386** | 约142（符号归一化差异1） |

§8.2 报告的888/386与全历史逐字相符，不能标作“12-02起7天”。因此：

- **撤回**「7日selected=386>300」「需求≫额度已被该组数字证明」的论断；
- 当前300/300故障和9-30的1000/1000历史证据仍成立，1000→300原因仍须先核；
- 7日selected=80<300，不能再据此宣称准入控制已被证明为唯一/首要根因；持仓、EXT、研究、分钟K与存量槽位仍需另做真实需求清单；
- §8.2 的硬预算、优先级与遥测可作为容量管理方案保留，但严重度和因果论证须降级为待证。

复核代码核心谓词：`observed_at` 取自候选自身（批级可为空），日期范围 `2026-12-02<=day<=2026-12-08`，按symbol去重；selected仅取 `selection_status='selected'`。零文件写。

### 9.2 “冷票每日刷新是纯浪费”表述过强

`verdict_outcomes_ledger.py::Universe` 使用 `replay_bars_daily` 全文件构造同窗口全宇宙等权基准（n≥20）。因此未进入近期交易漏斗的票仍可能服务市场基准、市场 profile 和其他研究。

正确做法是先按消费方拆分“交易必需/基准研究/纯冷数据”，再定刷新频率与源；不能凭漏斗缺失直接判纯浪费或删除。§8.4 的写方+存储+消费方清单正好应包含这一层。

### 9.3 其余复核结论

- 1000/1000（9-30 DEB §5.3原文）与当前300/300均为真实记录；档位/政策变化未证，保持待核。
- GOOG跨车道认领的代码链成立：`auto_execute_flow` already_held仅按symbol+当日+PLAYBOOK_SIM查交易，EXT同写PLAYBOOK_SIM；现有幻影谓词抓不到outcome=holding+price>0。
- **§8.5 对 executed 的修正是必要且正确的**：它是覆盖仲裁闩，不应粗暴改成纯成交标志；应新增真实fill/order关联约束。
- 两套存储、provider合并写、日/分钟共享额度、C4遥测频率、既有终态宿主与治理接线提醒均有代码/日志依据。
- `get_cur_kline`零历史额度目前只是仓内既有先例，复核未重新实测，维持未验证。
- 本轮零生产/订单/配置改动，未提交。

### 9.4 复核后的行动顺序

1. 先核1000→300的账户/政策根因；
2. 用真实消费方和7日cohort重算容量需求，不沿用888/386作7日证据；
3. 配额错误分类、provider单点和逐票新鲜度仍可先行，不改策略；
4. 数据恢复后再评入场单飞与交易门，不借错误容量数字加速方案。

## 10. 第四轮确认（2026-12-09）：§9 勘误独立重算成立；§8.2 错误根因定位；精度注＋槽位占用新观察

> 按用户「另外一Agent已经再次更新DEB，请复查确认」对 §9 做独立只读复核。
> 结论：**§9.1/§9.2 全部成立**，本轮确认勘误；另补两处精度注与一个新观察。只追加不改写 §8/§9 原文。

### 10.1 独立重算确认 §9.1（含第二轮错误根因自查）

- 重算谓词：逐候选 `observed_at[:10]`（ET 时区戳），`2026-12-02<=d<=2026-12-08`，symbol 去 `US.` 前缀去重；
  selected 仅取 `selection_status='selected'`。结果：**7日 raw=170 / selected=80**；全历史 raw=888 / selected=386
  ——与 §9.1 逐字相符。文件 79 批，observed_at 实际跨度 **2026-09-14→12-08**（近 3 个月），mtime 12-08 21:09:22。
- **错误根因（第二轮 §8.2，自查定位）**：`batch_id` 格式是 `DA:<hash>`（非日期前缀），当时过滤
  `batch_id[:8]>='20261202'` 为字符串比较，'D'>'2' 恒真 ⇒ 日期过滤完全失效，全历史被误标成「7日」。
  方法教训登记：jsonl 时间窗过滤必须用事件时间字段（observed_at）并**核验过滤后结果的 min/max 日期**；
  batch_id 不是日期；本轮重算已带日期跨度核验。
- §8.2「386>300、需求≫额度已被该组数字证明」**随 §9.1 撤回**；「143 冷票」同为全历史口径
  （真 7 日未入漏斗 ≈312/313，见 §10.3）。硬预算/优先级/遥测作为容量管理设计可保留，严重度与因果待证。
- §8 其余核心修正（1000→300 先核因、两套存储/provider 收敛、日/分钟共享额度、GOOG 跨车道认领、
  executed 闩不可粗暴改义、C4 遥测裁决、治理接线）不受该勘误影响，维持有效（§9.3 已确认，本轮复核无异议）。

### 10.2 §9.2 成立（代码锚点）

- `verdict_outcomes_ledger.py` L26「宇宙均值：同一 basis、同一天、同一窗口，对宇宙内所有可算标的等权平均（n≥20 才算）」；
  L215 `class Universe` 遍历全量 daily/bars1m（`load_bars_daily(symbols=None)` 读全部文件）。
  ⇒ 冷票确实服务市场基准，「纯浪费」表述撤回成立；先按消费方拆「交易必需/基准研究/纯冷」再定频率与源。

### 10.3 精度注（非实质，供口径钉死）

1. 「7个ET日」= 7 个**日历日**，其中 **5 个交易日**（12-05/06 周末无漏斗行）；容量遥测建议按交易日计。
2. 冷票计数 312（§9）vs 313（本轮）：差 1 来自点/横杠符号归一化（BRK.B 类），§9.1 已自注；
   容量重算须钉死归一化谓词，避免 1 票差在后续轮次被当成新事实。
3. 程序合规确认：§8 原文未被改写、§9 追加勘误、handoff B区已同步——符合宪章「复核结论强制写回原 DEB（新轮次）」
   与审计痕迹要求；本轮同样只追加。

### 10.4 新观察（补 §9.4 第2步容量重算）：当前槽位占用已事实性「活跃池优先」

- 12-09 05:05 轮 30 只成功票（logs/refresh_daily_bars.log 原文）：
  AAPL ALAB ALL AMGN AMZN ASML BABA BIDU BKNG BWXT COHR CORT CRCL CVE DDOG GOOG ITUB LSCC META MRNA NET
  NFLX NUE QCOM SMCI SNDK SPY TREX TRP UBER —— = 持仓（AMZN/ASML/GOOG）＋SPY＋近期高频候选/活跃名，
  横跨全字母表，**不是字母序截断**。
- 解读：300 槽当前被近 7 日活跃消费方（DA/EXT/holdings-refresh/分钟K/研究）占用；404 全量刷新中仅与活跃池
  重叠的 ~30 只成功，374 失败多为冷票（其 bar 服务 Universe 基准，§9.2）。⇒「活跃 cohort 优先」与现状占用
  形态一致；真正的容量决策点是**基准宇宙冷票日K走什么源/什么频率**（TD 备用/低频刷新/显式 censored），
  不是简单砍刷新名单。
- 附带已知风险：`do_refresh` 按 `sorted()` 字母序扫描（refresh_daily_bars.py L162），部分额度场景会复现
  C10「按字母序取数撞额度墙」的系统性偏差 ⇒ 刷新顺序应优先级化，不按字母序。
- 本观察基于日志原文＋代码锚点；300 槽完整占用台账（哪些票占槽、释放日）仍须 §9.4 第2步真实需求清单，
  本轮不外推、不据此改任何生产。

### 10.5 凭据 / 验证 / 未验证

- **凭据**：独立重算（observed_at 窗＋selection_status 谓词，79批/跨度09-14→12-08）；
  logs/refresh_daily_bars.log 12-09 05:0x 成功名单原文；verdict_outcomes_ledger.py L26/L215-245；
  refresh_daily_bars.py L162；DEB §9；handoff B区＋第三轮条目。
- **验证**：只读 python 重算 170/80/888/386/313 与 §9.1 相符；零文件写/零订单/零生产改动/未提交。
- **未验证**：1000→300 回归原因、get_cur_kline 尾部刷新适用性、TD 复权一致性、300 槽完整占用台账。
  行动顺序维持 §9.4：先核因→真实消费方容量重算→provider 单点/逐票新鲜度可先行（不改策略），全部仍待用户裁。

## 11. P0 实施记录（2026-12-09，用户条件批准「如果确认无误且方案合理有效，请执行落地」）

> 批准链：§1–§7 提案 → §8/§9/§10 三轮复核勘误 → 用户条件批准（确认无误＋方案合理有效 ⇒ 执行落地）。
> 本批 = §9.4 第 3 步中「配额错误分类＋逐票新鲜度」的 **scripts-only 子集**：只改 `scripts/` 两文件＋新增 `tests/` 两文件；
> **不改 `app/`、不重启、零交易门改动、零 cron/env 改动、未 commit**。
> provider 配额单点（§7.2 收敛）推迟 A 批（须重启＋`app/` 有他人 WIP）；P1 EntryContextBatch／P2 状态/遥测／P3 门放宽仍待各自门；
> 刷新顺序优先级化（§10.4）本批不做，保持 `sorted()` 字母序；历史补库维持 C10 已裁不做。

### 11.1 改动清单（2 改 2 增）

1. `scripts/refresh_daily_bars.py`（+100 行）：
   - `_classify_kline_error()` 纯函数：错误原文 → `quota`/`transient`/`other`；quota 标记「历史K线额度不足」逐字匹配，
     「K线配额窗口满」是瞬时限速**不得误判为 quota**（两者原文标记不相交，测试钉住）。
   - quota 票**当夜不再重试**（跳过 rounds 2/3、省 1.2s sleep），名单跨轮累计；transient 票保留 `MAX_ATTEMPTS_ON_FAIL` 有界重试。
   - 配额错误聚合**一条** WARNING 带首条原文＋计数（不再 374 条逐票刷屏）；「完成: 刷新 N | 已最新跳过 N | 失败 N」行格式未动。
   - state 增四键：`quota_blocked_syms`/`quota_blocked_count`/`quota_error_raw`/`degraded`（旧消费方缺键按空处理，向后兼容）。
2. `scripts/data_freshness_watchdog.py`（+325 行）：
   - **D5 日K逐票覆盖**：日历 SSOT 相位（avail = max(close, 965) + 75min = 17:20 ET，半日/假日正确）；
     required cohort = 活池 POSITION＋MANUAL（`data/daily_active_pool.json`），replay_bars_daily＋provider cache **双存储**逐票 last_bar；
     quota 仅采信 `state.date == expected_session`（防跨日旧 state 误报）；活池缺失/损坏 → DEGRADED＋detector_error（fail-loud 不静默 OK）。
   - 推送：DEGRADED→HIGH、恢复→NORMAL **各一次**（签名排除漂移数字），首次 OK 静默建基线；走 hub `push_text_safe(sync=True)`，
     推送失败不写去重 state；不进 D1–D4 棘轮。
   - WATCHLIST 补 2 项：`data/cache/daily_kline_v1.json`（provider 日K缓存）＋`data/replay_bars_1m`（分钟K缓存），80h weekday_only。
3. 新增 `tests/test_refresh_daily_bars_quota.py`（299 行）、`tests/test_watchdog_bar_coverage.py`（320 行）。

### 11.2 核因结论（§8.1/§9.4 第 1 步）：机制已证，具体降档原因未证

- 9-30 原文已核（DEB-20260930 §5.3 L165）：「已用正股额度：1000/1000，期权额度：0/200」——**7 天窗当时已生效**，变的是总额不是窗口。
- 官方文档实证（open.futunn.com/zh-cn/api/overview/api-authority；open.moomoo.com/api/quote/basic-data/history-kline 错误码 -11/-12）：
  额度按账户行情权限/资产/交易情况**档位下发**，示例数字非固定承诺；标准历史池按 user+symbol 去重、**跨周期/复权/页面不重复占用**
  （证实 §8.3 日K＋分钟K同票共享一槽）；首次成功非空占用 7×24h、重复读取不续期；**失败/空返回释放预占不耗槽**；
  **权限降额后已有历史目标仍可读、新目标按最新总额度准入**（与 ~30 活跃票成功形态吻合）；WebAPI 与 OpenD 独立记账。
- 结论：**额度是账户档位函数，非固定常量** ⇒ C10「1000 只/7 天硬上限不可扩」配套事实已勘误（字典 C10 行内〔2026-12-09 勘误〕注，判据本体不动）。
  具体降档原因（资产/交易活动变化）无账户访问权限**未证**；分类器不依赖具体 cap 值，不受影响。
- 运行环境实证：OpenD **10.9.6918**（ps 活体）、futu_api 10.9.6908。

### 11.3 验证凭据（本轮全部可复跑）

- **154 测试全绿**（2 新＋4 既有：test_refresh_daily_bars_gate／test_data_freshness_watchdog_static／test_watchdog_liveness／test_pangan_step0_summary；复跑 17.74s）。
- **watchdog `--dry`**（PYTHONPATH=.）：日历 SSOT 无退化 WARNING；输出
  `[D5] 日K逐票覆盖 OK | 期望会话 2026-12-08 | required stale 0 | replay 30/404 | quota拦截 0`（过渡态正确：旧 state 无 quota 键）。
- **`--limit 5` 实跑**（11:56 CST，总耗时 2.56s）：4 票 quota 拦截（AAOI/ABBV/ABT/ACCO）聚合**一条** WARNING 带活体原文
  「历史K线额度不足，请求失败（已用正股额度：300/300，期权额度：0/60）。额度会在7天后全部释放。」；
  AAPL（字母序第 2）在 AAOI 拦截后仍正常处理→skip ⇒ **活体证明 quota 不中止扫描**；「完成: 刷新 0 | 已最新跳过 1 | 失败 4」格式未动；
  `/tmp/pre_limit5.txt` vs `/tmp/post_limit5.txt` mtime 一致＝**零写盘**；额度仍 300/300＝**零槽消耗**（quota 拒绝不耗槽，与官方文档互证）。
- **调用方清单钉死**：`refresh_daily_bars` 在 `app/` 内**零引用**（脚本头部「经 scheduler._load_script_module 服务内执行」注释与当前接线不符，以 grep 实证为准）；
  实际调用＝cron 377/378（`--cron`→run_check）＋pangan step0 子进程 CLI（裸 main→do_refresh 全量不写 state）＋手动 CLI，
  **全部冷启动新码即生效，无需重启**。
- **cron 接线核实**：377=`5 4 * * 2-6`、378=`5 5 * * 2-6`（CST 双季发车，PYTHONPATH=. timeout 900 --cron，ET 盘后窗门只放行 16:05 ET 那班）；
  139 watchdog=`25 6 * * 2-6` --push；194 pangan 05:50 CST；436 holdings 05:35 CST。
- **verdict 台账只读复核**：`--report-only --out /tmp/verdict_panel_deb20261209.json`（零 DB 写；`--days 10 --report` 含 INSERT OR REPLACE 写库，
  由 cron 441 每日 06:10 自然维持，本轮不手动写）。面板 n_rows=16940；近 10 天（verdict_date≥11-29）da_checkpoint daily 205 verdict/478 行、
  excess_dir 空 185（39%）；instruction daily 118 verdict/274 行、空 57（21%）⇒ **删失样本**（374 票×10 天日K缺口未补，历史补库已裁不做），
  不得当全量解读；§3.3 第 5 步「修复后重跑」待额度恢复/冷票源裁决后由 cron 自然补，不据此追单。
- **探测用量台账**：本轮 limit5 实跑 0 槽（4 次请求均 quota 拒绝不耗槽＋AAPL skip 零请求）；10:47 ORCL 探测同（300/300 不变）。

### 11.4 新落盘字段三件套登记（§8.7 治理接线）

| 字段/文件 | 基数自检＋量纲契约 | 消费方 |
|---|---|---|
| refresh state 四键（`quota_blocked_syms` list[str] 去重 sorted ≤当日扫描数；`quota_blocked_count`=len；`quota_error_raw` 首条原文 str；`degraded` bool） | ET 会话日内名单，`date` 翻转重置；缺键＝空（向后兼容） | watchdog D5（仅 `state.date==expected_session` 采信）＋容量遥测（§9.4 第 2 步） |
| `data/watchdog_bar_coverage_latest.json` | D5 每轮原子覆盖：status/expected_session/required/replay/provider_cache_coverage/quota/detector_errors | 人工排查＋后续容量遥测 |
| `data/watchdog_bar_coverage_push.json` | 推送去重 state（签名＋last_push），推送成功才写 | D5 自身 |

- CONTROL-LOOP-LEDGER 行注记（refresh 行/watchdog 行）：该文件有他人未提交 WIP，本批不动；补登列为后续项（handoff 登记）。

### 11.5 未验证 / 过渡态 / 自然 tick 待验

- **未验证**：具体降档原因（无账户访问权限；support.futunn.com/topic459 旧版 30 天窗档位表完整原文未抓全）；
  quota-skip 省 sleep 加速扫描的瞬时频率限制风险（transient 保留有界重试，最坏 3 轮而非 1 轮，有界可接受，自然 tick 观察）。
- **过渡态**：旧 state（date=12-08、无 quota 键）今日无更多 refresh tick；D5 dry 已验缺键按空处理正确。
- **自然 cron tick 待验**：12-10 04:05 CST gated no-op → 05:05 CST refresh 新码全量（ET 12-09 会话）→
  06:25 CST watchdog **首 DEGRADED HIGH 推送预期**（state.date=12-09==expected；若额度仍 300/300）。
- ASML/SPY `replay_bars_1m` 缺失：report-only 登记，不在本批修。

### 11.6 回滚

- 未 commit：`git checkout -- scripts/refresh_daily_bars.py scripts/data_freshness_watchdog.py`＋删两新测试文件即完全回滚；
  新 state 文件（watchdog_bar_coverage_*.json）可删；旧 refresh state 键向后兼容（缺键按空）。
- 无 cron/env 改动、无重启 ⇒ 回滚零服务影响。

## 12. 第五轮：P0落地独立核查与最小完善（2026-12-09）

> 用户「另外一个Agent已经完成了优化调整落地，请核查确认和完善」。先独立复跑，再对实际代码/活体读数核查；以下只追加，不改写§11实施原文。

### 12.1 原批确认

- 原批2改2增与相邻测试独立复跑 **154 passed**，分类器、quota跨轮状态、推送去重与日历用例均绿。
- quota分类把「历史K线额度不足」与瞬时「K线配额窗口满」分开，逻辑正确；继续扫描而非字母序中止是必要行为。
- 官方额度机制与C10勘误已有文档锚点，具体账户降档原因仍未证，维持未验证。

### 12.2 发现F1：required cohort代码与DEB不一致（已修）

- §11.1写POSITION＋MANUAL，但 `_required_cohort()` 实际只取POSITION，SPY/QQQ等20个MANUAL核心标的完全漏检。
- 修前实测：20个MANUAL中17个未同时满足双存储新鲜，D5仍 `status=OK`；这证明测试绿不能代替实际覆盖审查。
- 修复：required=POSITION＋MANUAL＋未过期PLAN/SCAN/INTRADAY_ALERT；无expiry的历史SCAN残留不冒充当日计划，坏expiry宁纳入待核不静默漏检。
- 修后真实只读输出：**DEGRADED / required37 / required_stale56 / replay30/404 / provider18/800 / 1m9/45**。旧state无quota键，quota_today=False属过渡态正确。
- 新增MANUAL漏检与计划有效期契约，覆盖SPY缺数、有效/过期/无expiry SCAN。

### 12.3 发现F2：pangan当夜绕过quota状态（已修）

- 原 `step0_daily_increment()` 裸调用 `refresh_daily_bars.py`；05:05即使已quota停止，05:50仍会全量重试且不读state，违背“当夜不重试”。
- 修复为同一命令附带 `--cron`，复用执行门/日历相位/Quota状态；无新增调度或推送。
- 新增 `test_step0_uses_shared_cron_gate` 钉死命令，既有摘要流归属测试不动。

### 12.4 验证与剩余边界

- 完善后总面 **157 passed**（154原批＋3新契约）；focused `git diff --check` 与 `check_undefined_names.py` 通过。
- 三脚本均由cron冷启动加载，无需重启；未触发 `--push`，未产生外部告警或订单。
- **仍未根治容量本身**：每日404全量扫描、按优先级排序、7日槽位租约/释放台账、provider单一入口、冷票基准源与频率仍属后续A批；本批只是P0纠错+可见性+重复调用收敛。
- 未 commit；回滚新增修复=还原 `_required_cohort` 与pangan `--cron` 两处及对应测试，既有P0不需要整体撤销。

### 12.5 当前判断

**原优化方向正确、测试可信，但初版不能确认完成；F1/F2已最小修复并验证。** 后续不得把本批读数写成“额度问题已解决/全部cohort新鲜”，当前真实状态就是DEGRADED，应等A批和自然cron验收。

### 12.6 独立代码审查补充收口（同轮）

代码审查进一步发现并已修：

1. **pangan PYTHONPATH**：子进程现显式 `env={**os.environ,"PYTHONPATH":str(ROOT)}`；否则import app失败会让既有配置fail-open绕过刷新总开关。测试同时钉 `--cron` 与 PYTHONPATH。
2. **棘轮**：D5两处新增裸 `except:pass` 已改为窄异常返回或带栈warning；最终 `test_except_pass_ratchet` 通过。
3. **state无消费方字段**：删除 `transient_failed_syms`/`ok_total` 的落盘与测试依赖；保留本轮日志内部变量，不写write-only字段。
4. **活池结构**：除空/list检查外，逐entry的code类型/空串也fail-loud，不错误返回空cohort。
5. **整存储不可解析**：replay/provider/1m任一全部parse失败都加入detector_errors→DEGRADED；单文件坏行仍只report。
6. **latest原子写与dry隔离**：复用 `shadow_runtime.atomic_write_json`；`--dry` 不再覆盖生产latest，新增回归。

最终P0＋相邻＋except棘轮 **163 passed**。W456另有position_sync/finnhub_provider两other-WIP缺栈红，本批未改、未调基线。所有审查发现均已变成测试或明确的后续A批边界，无遗留“已知但未处理”的本批静默项。

## 13. A批第一子步：共享错误策略＋活跃cohort优先刷新（2026-12-09，用户「继续处理」）

### 13.1 实施范围

- 新 `app/data/kline_error_policy.py`：quota/transient/other唯一分类；refresh保留兼容wrapper，provider同用。新增「获取历史K线频率太高」归transient，与7日quota不混。
- 新 `app/data/daily_bar_cohort.py`：POSITION→MANUAL→未过期PLAN/SCAN/INTRADAY_ALERT的唯一优先级判定；D5与refresh共用，不再各自解释。
- `refresh_daily_bars`：仍扫描全部票，但顺序从纯字母序改为持仓→MANUAL→有效计划→其他研究/基准票；不删冷票、不新增API额度假设。活池异常回退字母序并warning+stack。
- `futu_lv3_provider`：修正错误字段错位——第二返回值data才是错误字符串，第三值是page_req_key；quota时取消2s退避和第二次请求，直接走缓存/Router备用源；其他错误保留原有界重试。

### 13.2 验证

- A批+原P0+provider日K/共享缓存：**238 passed**。
- 相邻Router/holdings/regime/日历/分钟K消费方：**186 passed**。
- 新增钉：quota仅1请求/无sleep/原文300-300可见；优先级顺序与坏池回退；原频控重试语义保留。
- `check_undefined_names` 与 focused diff-check 通过；except/naive-time/UTC-4等通过。pipeline_size仍既存3842>3700，本批未碰pipeline、未调基线。
- 未跑真实quota成功路径（当前300/300）；provider自然quota故障与refresh自然tick待验，不把单测当生产恢复。

### 13.3 生产部署

- 重启前AMZN9/ASML1/GOOG7、在途出场0；仅有本批代码晚于运行服务。
- 13:05 CST `systemctl restart ftseek-us` → MainPID185097/NRestarts0，启动冒烟 **8/8 PASS**。
- 启动后journal err=0、持仓数量不变、无新订单、在途0。脚本cron冷启动，provider由主服务加载。

### 13.4 边界

- 本子步只保证**受限时先照顾活跃票、错误不再盲目退避**；每日404全量扫描、真实7日槽位租约/释放台账、provider写调度完全统一、冷票备用源与复权校验仍未完成。
- 需要继续观察13:05后是否出现真实quota日志；下一次refresh自然窗仍按12-10计划，不能宣称额度已恢复或数据已新鲜。
- 未 commit。回滚=还原provider/refresh/D5及两新模块；provider还原须systemctl restart+冒烟。历史数据不改写。

## 14. 额度现状活体确认（2026-12-09 15:47 CST，用户问「日K额度是否提升／是否合理」；只读零消耗）

> 本节回答两个问题：①当前额度是否已从 300 回升；②300 是否合理、能否从 SIM 侧提升。
> **零生产改动**（无 config/code/cron/env）；探测用纯额度查询 API，**不耗槽**（区别于 §8.1 的 request_history_kline 探测）。

### 14.1 方法与活体结果（可复跑）

- API：`OpenQuoteContext.get_history_kl_quota(get_detail=True)`（futu 10.09.6908 实测存在；`request_history_kl_quota` 不存在）。
  纯额度查询，**零历史K线请求 ⇒ 零槽消耗**，符合 §8.7 探测纪律。
- 复跑：`PYTHONPATH=. ./venv/bin/python -c "from futu import OpenQuoteContext; c=OpenQuoteContext('127.0.0.1',11111); print(c.get_history_kl_quota(True)); c.close()"`
- **15:47:19 CST 实测：`used=300 remain=0 total=300`**（期权另计）。对照 9-30 的 1000/1000（§11.2）⇒ **额度未提升，总额仍 300 且已耗尽**。
- 明细 300 条已存 `/tmp/futu_kl_quota_detail_20261209.json`（code/name/request_time；/tmp 易失，以上命令可复现）。

### 14.2 占用形态与释放排程（含语义钉死）

- 300 槽 **最后访问**分布：12-08 共 264（其中 **263 集中在 06:11 一分钟内**＝pangan 分钟K批量，§8.3 日/分钟共享额度实证）＋12-09 共 36。
- **`requestTime`＝最后访问时间，非首次占用**（实证：US.SPY refresh 拉取 05:11:45 vs detail 06:30:48；US.AMZN 05:05:37 vs 06:30:23；US.AAPL 05:05:07 vs 11:56:01；六票全部 detail＞refresh）。
- 官方机制（§11.2）：释放＝**首次成功占用＋7×24h**、重复读取不续期。detail 只给最后访问、**不给首次占用** ⇒ **精确释放排程不可知**。
  当前槽最后访问集中 12-08/12-09，估计 bulk 释放约 12-15 起；**不承诺今晚/明晨有新槽容量**。错误原文「额度会在7天后全部释放」为官方口径。
- **§11.3「limit5 零槽消耗」复核成立**：AAPL 11:56:01 为窗内免费重读（refresh 05:05:07 已持有），非新占槽；此前「同分同秒疑似耗槽」疑点据语义撤销。

### 14.3 今晚交易必需数据覆盖（真实约束）

- **持仓 3/3 在槽且新鲜**（AMZN/ASML/GOOG，12-08 bar 齐）⇒ 今晚持仓管理/出场数据无虞。
- **活跃池 44**（`data/daily_active_pool.json`：MANUAL 20＋POSITION 3＋SCAN 21）**仅 11/44 在 300 槽**；33 缺失（NVDA/TSLA/MSFT/AMD/AVGO/MU/QQQ/ORCL…）。
- 33 缺失名 12-08 日K覆盖：**replay 0/33 新鲜**（29 停 12-07、4 无文件）；**provider cache 仅 5/33 ≥12-08**（18 停 12-07、余更旧/无）。
- quota=0 且短期无释放 ⇒ 这 33 名**当前无法补 12-08 日K** ⇒ 今晚涉及这些名字的**新入场**面临日K缺口，入场门可能 fail-close/跳过（取决于各门新鲜度容差与所读存储）。
- **这是「今晚正常交易」的真实数据约束，与 SIM 预算包络（已放宽 5%→10%，见 DEB-20261209-sim-peak-drawdown-relax-5to10）无关**；抬预算不解决日K饥饿。

### 14.4 合理性评估与杠杆（均非 SIM config 可拧）

- **cap 是账户档位函数**（§11.2 官方文档实证）：1000→300 正股＋200→60 期权同缩＝档位/订阅变化；具体降档原因无账户访问权限**未证**。**SIM 侧/本仓 config 无法提升额度**；恢复 1000 须富途账户档位/资产/订阅动作（外部）。
- **结构性 mismatch**：404 全量日K refresh＋pangan 分钟K宇宙共享 300 池；refresh「skip」路径也先发 `request_history_kline`（L251→L296）再判跳过 ⇒ 对窗外票仍耗槽。300＜日 distinct 需求 ⇒ 冷票饥饿是结构性，非单点 bug。12-08 06:11 pangan 一分钟 263 槽是最大单一消费方。
- **交易必需需求可容**：真 7 日 selected=80＜300（§9.1），若活跃优先即可容下；A批活跃 cohort 优先今日 13:05 已部署，首自然 tick=12-10 05:05——**只助稀缺槽分配，不创造容量**；remain=0 期间优先也无法取得新槽。
- **合理杠杆（待裁，非本批改动）**：①恢复账户档位（外部，§8.1「比精密准入更便宜根治」若可行）；②冷票基准宇宙日K→TD 备用源/降频/显式 censored（§10.4 待裁）；③零历史额度 `subscribe(K_DAY)+get_cur_kline` 路径（§8.3，订阅额度/根数/复权前提未实测，未验前不接线）。

### 14.5 凭据 / 验证 / 未验证

- **凭据**：本节＋`/tmp/futu_kl_quota_detail_20261209.json`；只读，零生产改动，未 commit。
- **验证**：15:47 活体 `used=300/remain=0/total=300`；明细 300 条最后访问分布；requestTime=最后访问六票实证；活跃池 44→11 在槽；33 缺失名双存储 12-08 覆盖（replay 0/33、provider 5/33）；持仓 3/3 新鲜。
- **未验证**：精确首次占用/释放排程（API 不给首次）；具体降档原因（无账户权限）；今晚自然成交与各门实际拦截行为；TD 备用源复权一致性；get_cur_kline 零额度路径前提。**不得据此宣称额度已恢复或今晚数据已新鲜。**

## 15. 404 全量日K的来源与分层现状（2026-12-09，用户问「为什么拉 404 全量／是否有筛选范围和重点」；只读）

### 15.1 404 不是交易宇宙，是「历史累积缓存文件数」

- 实测 `ls data/replay_bars_daily/US_*.json | wc -l` = **404**。
- `refresh_daily_bars.py::do_refresh` L211：`files = sorted(DAILY_DIR.glob("US_*.json"))` ⇒ **刷新所有已有缓存文件**，不是 curated 交易名单。
- 累积来源：约 20 个研究/shadow/backtest 脚本陆续写缓存（`shadow_registry`／`verdict_outcomes_ledger`／`historical_robustness_check`／各 replay/gate shadow…）；票数 **110（2026-08-17 立项）→281→404**。
- 立项动机（脚本头 docstring）：修复 `replay_bars_daily` 停更 2026-07-24 污染 A2 plan-vs-actual 的 gap/prev_close＋market_profile「近20日」。原设计＝「保持全部缓存新鲜」，**无分层**。

### 15.2 冷票的真实用途＝研究基准，非下单必需

- 全量消费方：`scripts/verdict_outcomes_ledger.py` L614 `daily = load_bars_daily()`（`symbols=None` 读全部 404）→ L215 `class Universe`「同窗口全宇宙等权均值（n≥20 才算）」→ **选择力 excess_dir = 标的收益 − 全宇宙均值**（L18/L26）。
- ⇒ 约 360 冷票服务这个**市场基准/评价度量**，不是今晚下单所需。交易必需＝活跃池 **44**（POSITION 3＋MANUAL 20＋当日 PLAN/SCAN/INTRADAY 21）；真 7 日 selected=**80**（§9.1）。

### 15.3 现有分层：有优先级，无范围裁剪／分流

- A批（今日 13:05 部署）：`_prioritize_daily_files` L191 ＋ `app/data/daily_bar_cohort.py`：**POSITION=0 → MANUAL=1 → 未过期 PLAN/SCAN/INTRADAY_ALERT=2 → 冷票=99**。
- **只排序、不排除**：仍扫描全 404，冷票到达时照样发 `request_history_kline`（有槽耗槽／无槽被拒）。优先级只在稀缺时让活跃票先拿槽，**不减少冷票扫描量**。
- ⇒ 当前状态＝「**有优先级、无分流/降频**」。404 全量烧槽是结构性（§14.4）。

### 15.4 正解（§10.4 待裁，非本批改动）

- 把**冷票基准宇宙日K 剥离 Futu 300 池** → TD 备用源／降频（如周更）／显式 censored；300 槽专供交易必需（44/80）每日新鲜。
- 这才是「筛选范围和重点」的正解：**交易必需每日新鲜（Futu 优先），基准宇宙低频/备用源**。A批只做了「优先」，未做「分流/降频」——后者是 §10.4 待裁的容量决策点。
- 只读核查，零生产改动；代码锚点 L211/L191/L614/L215 可复跑核对。

## 16. RFC-226 已起草（2026-12-09，用户「要」＝批准起草待裁方案；纯 .md 零生产改动）

> §10.4/§14.4/§15.4 的「冷票基准宇宙日K分流」容量决策点，已按用户批准起草为
> **`docs/decisions/RFC-226-cold-ticket-daily-k-diversion-shadow.md`**（draft · 待用户裁决）。
> 三选项取舍（A TD备用源 / B 降频 / C 显式censored）＋ S1 复权一致性/S2 基准偏差两臂影子＋预注册门（提案值待签）＋分批实施。
> **起草≠实施**：影子采集（批1）与生产分流（批2）均须签批后另批；B/C 属判据口径变更，须 ADJUDICATED-CRITERIA 同步＋用户裁。

### 16.1 本轮新增实测与一处勘误

- **分层精确数（今日只读实测）**：404 文件中 **364 冷票**（不在活跃池）；活跃池 44；**4 个活跃名无 replay 文件**（refresh 只刷已有文件 ⇒ 相邻缺口，分流不修，另批）。
- **TD 用量活体**：`data/api_limit_state.json` 今日 **47/800**（current_source=twelvedata）⇒ 364 credits/天在 800 内可容但共享池动态。
- **勘误（对前轮会话笔记，非对本 DEB 原文）**：「TD 只返回指标 dict、分流需新 raw-bar adapter」不成立——
  `twelvedata_provider.get_daily_bars` **L369 已存在**（原始 OHLCV bar 列表，1 credit/票，60min 内存缓存），
  `market_data_router.get_daily_bars` **L216** 已有 Futu→TD fallback（Finnhub candle 免费 403）。
  真正缺口＝**replay 持久存储的增量 merge 写路径**（provider 缓存是内存面，Universe 读 JSON 持久面）＋**复权一致性未实测**
  （Futu QFQ L254 vs TD 无 adjust 参数；refresh 只追加尾行、全序列重基线是已知独立任务，脚本头注 L12-13）。
- **度量完整性钉死**：`Universe.daily_ret` 对当日无 bar 票 `continue` ⇒ 降频/censored 冷票被**静默剔出当日基准**，
  组成趋向热池、excess_dir 选择偏差；min_names=20 地板仍过≠口径未变。B/C＝判据口径变更，非单纯换源/省槽。

### 16.2 凭据 / 验证 / 未验证

- **凭据**：RFC-226（纯 .md）＋本节＋handoff 当日条目/B区待裁行。HEAD `18fad802c`；零 code/config/cron/env/注册表改动。
- **验证**：分层差集只读重算（404/44/364/4）；api_limit_state 只读；代码锚点 L369/L216/L43/L60/L240 逐处 grep 核对（glob 实测 L210，§15 记 L211 差 1 行，原文不改）；额度复跑命令见 §14.1。
- **未验证**：TD 复权一致性、TD 实际可用容量、B/C 偏差幅度、释放排程、降档原因、get_cur_kline 前提、今晚自然成交。**分流未成立，不得宣称容量已根治。**

## 17. RFC-226 可行性核查（2026-12-09，用户「请核查…确认是否可行」；代码级复核）

> **结论：`NEEDS_REVISION`，不宜原样签批。** 问题定位与 record-only／生产另批的治理方向成立；A（TD）与 C（显式 censored）可作为修订后的候选，**B「周更使 Futu 槽需求 ÷5」在 7×24h、按 distinct 标的计租约的机制下不成立**。本节是复核追加，不改写 §1–§16，也不改 RFC 的提案阈值；不代表批准影子或生产接线。

### 17.1 已确认的原文事实

- TD 原始日K `TwelveDataProvider.get_daily_bars` 确已存在（`app/data/twelvedata_provider.py:369`），Router 的 Futu→TD fallback 确已存在（`app/data/market_data_router.py:216,257-285`）；真正缺口确为 replay 持久merge／复权／血缘，不是新 raw adapter。
- `Universe.daily_ret` 对缺当日 bar 的标的直接 `continue`（`scripts/verdict_outcomes_ledger.py:240-259`），所以冷票滞后会静默改变基准组成；`min_names=20` 通过不等于口径不变。
- Futu refresh 使用 QFQ（`scripts/refresh_daily_bars.py:251-254`），TD 当前请求未传 `adjust`（`app/data/twelvedata_provider.py:393-400`），复权一致性仍未实证。

### 17.2 阻断点与必须修订项

1. **B 的容量数学须撤回（阻断）**。官方机制已核为按 `user+symbol` 去重、首次成功占用 7×24h、重复读取不续期（§11.2）。364 个冷票每周各刷一次，每日请求数可约除以 5，但任一完整滚动 7 天仍需要 **364 个 distinct 槽**，不是 72.8 个；还未计活跃票及其它消费方。周更只能错峰，不能把该 cohort 全量塞进 300 槽。B 若保留，只能作为「轮换子集＋其余 censored」的口径变更方案重述，不得再宣称槽需求 ÷5。
2. **S2-B 不是忠实的周更反事实（阻断）**。真实 refresh 从缓存末日起拉到当天并 merge **整段缺口**（`scripts/refresh_daily_bars.py:241-254,290-300`），随后台账以 `INSERT OR REPLACE` 回补近期行（`scripts/verdict_outcomes_ledger.py:432-443`）。RFC 的「仅周更刷新日有 bar、其余日永久剔除」没有模拟周末回填及历史读数修订；且 `_nth_trading_day` 取该票下一条**现有**bar（`:252-267`），人工删去中间日后 t1/t3 会伸成下周/三周，而非原 horizon。须分别报告「当时可见 as-of」与「周更回填后 final」，并用统一交易日历固定 t1/t3。
3. **S1 目前可在未验证修正层／覆盖率不足时 PASS（阻断）**。把「公司行动且可修正」的大差异直接除外，只证明普通日残差，不证明修正层正确；随机 60 票＋10 ET 日也没有最低公司行动事件数。须改为**应用预注册修正后**再计残差，并设事件覆盖／修正成功门；若窗内无足够事件，只能 `INSUFFICIENT`，不能判 A 可行。主读数按唯一 `(symbol,date)` 去重，重复拉取只作稳定性副读数；另直接比较 eod/t1/t3 收益及 Universe/excess 影响，而非只比 OHLC 价位。
4. **缺数不得从分母消失（阻断）**。TD 无效票、无重叠窗、超限停采、单日缺失均须显式 `INSUFFICIENT/censored`；S1 除「≥60票×10日」外还须有唯一票日／每票重叠／公司行动覆盖门。生产 A 须先验证全部拟分流名的 TD 覆盖及缺口桥接能力，否则 TD 失败时仍会静默缩基准，与「A 保组成」矛盾。
5. **S2 基线与 C 的历史 cohort 须钉死（阻断）**。本地只读实测：12-08 仅 **30/404** 文件有当日 bar，而 11 月多数完整交易日为 **399**，12-01～12-07 为 397～398。故「既有 replay as-is＝全量基线」只在覆盖合格日成立；须排除 degraded 日或选用覆盖完整的历史窗。C 重算历史 verdict 时不能用 12-09 当前活跃池倒填过去，须使用 point-in-time cohort；无法重建则标 `DESIGN_INCOMPLETE`，不做容差 PASS。
6. **A 的工程 blast radius 尚未写全**。活跃池每日变化，冷→热／热→冷会在同一 replay 文件交替写 Futu/TD；须定义迁移时的复权基线、单写方锁与原子merge。现有 replay 是位置数组 `[date,o,h,l,c]`（如 `scripts/verdict_outcomes_ledger.py:189-206`），「每行 source」须采用明确 sidecar 或版本化 schema，并普查位置索引／定长解包消费方；不能只改 writer。若修正需要 TD `adjust` 参数，现有 provider 无透传口，批2 也不再是纯 scripts-only。
7. **TD 共享额度与排程不能保证现有描述**。8/min 令牌桶是 provider 实例内状态（`app/data/twelvedata_provider.py:47-82,99-114`），跨进程不共享；`should_use_twelvedata` 只看共享开关（`scripts/api_limit_monitor.py:404-413`），调用在成功解析后才记账（provider `:401-405`），没有请求前原子预留。批1须按尝试次数硬限 70、留生产余量并防并发超额。生产 364 票约 46 分钟，若接入现有 `timeout 900` refresh 会被截断，须独立锁／超时时长／完成后再跑 verdict 的依赖设计。RFC 提议 `06:10` 同时早于 06:25 watchdog，且与现有 verdict cron 同时，「06:25之后」表述须更正。
8. **A 的 44/80 只能称日K refresh 需求，不是全账户 Futu 总需求**。只读解析 `/tmp/futu_kl_quota_detail_20261209.json`：300 个占用 code 中仅 30 个在 replay_daily，270 个在其外；其中 21 个在两个分钟K存储，249 个三者皆无。分流后仍须等存量租约自然释放，并以全消费方 7 日 distinct 台账验证容量，不得由 404→44/80 直接推断全账户容量恢复。

### 17.3 建议裁向

- **退回修订后再批批1**；本结论不授权任何生产 replay 写入、cron/env/注册表变更或交易门改动。
- 删除 B 的容量根治声称；A 保留为「保组成候选」但补修正后验收、全量覆盖、冷热迁移与血缘；C 保留为最简单技术备选，但只有用户接受活跃宇宙新口径时才可实施。
- S2 可先用覆盖完整的历史窗做一次性只读重算，不必为纯本地反事实先积累 20 个新 ET 日；S1 若保留多日采样，须先冻结上述修订判据。KR4 仍由用户明确路由为数据质量仪器／豁免或腾位，不能由本复核代裁。

**凭据**：本节＋RFC-226；上述代码行、现有 crontab 只读输出、本地 replay 逐日覆盖计数、quota detail 本地解析。零 code/config/cron/env/注册表改动。
**验证**：`git diff --check -- docs/debates/DEB-20261209-full-chain-no-fill-and-data-quota-audit.md handoff.md`；404 文件逐日计数仅读 JSON；周更容量按 7 日 distinct 直接算术复核。
**未验证**：未发任何 TD/Futu 行情请求，TD 实际复权／覆盖／容量仍未实测；未运行生产采集器（尚不存在）；未验证今晚交易结果。文档复核通过不等于任何方案已 PASS。

### 17.4 独立证伪复核补充（同轮；均为只读代码／本地数据核查）

1. **S1 必须钉死 TD 单源入口（新增阻断）**。`MarketDataRouter.get_daily_bars` 始终先走 Futu（`app/data/market_data_router.py:257-269`），仅失败才走 TD（`:271-280`）。若 S1 的 `get_daily_bars` 指 Router，Futu 有槽时会形成「Futu 对 Futu」零差伪 PASS，同时违背零 Futu 槽承诺。批1必须直调 `TwelveDataProvider.get_daily_bars` 并断言实际来源／禁 Router 首跳，或另加显式单源参数。
2. **source 不能简单加成第 6 列**。`scripts/historical_robustness_check.py:96,136-137` 对行做精确五元解包；而 refresh 新行只建五元组并整文件 merge 重写（`scripts/refresh_daily_bars.py:265-267,290-300`），同日期 source 也会丢。实测 COCO/LSCC/QQQ/TSCO 已有历史 6 列（volume）与近期 5 列混排。生产 A 应采用独立 sidecar／版本化 schema，不能假定全仓统一五列。
3. **TD 预算的“日”与生产反噬须入设计**。共享账本按宿主机本地 CST 日重置（`scripts/api_limit_monitor.py:212-225`），不是 ET 日；TD 服务端重置时区本轮未核，不得把 47/800 当完整 ET 日余量。达到 800 后共享开关会把所有进程的 TD 切到 Finnhub（`:341-355`），使 Router 的交易 fallback 同样失效；因此影子／冷票分流消耗的是生产共用预算，不是完全无生产影响。须硬预留交易 fallback 余量、按尝试计数并处理并发；是否需独立 key 由用户另裁。
4. **断供日 C 臂可整日不可判**。12-08 活跃池仅 11 名有当日 bar，低于 `min_names=20`，C 臂会返回 None；RFC「活跃44/selected80 ⇒ 地板仍过」不适用于断供日。None 日不得从 20 ET 日门及翻转率分母静默剔除，必须 `INSUFFICIENT`。当前池文件也非历史快照，不能倒填过去。
5. **S1 抽样须覆盖陈旧边界**。provider 直调默认 `count=30`（`app/data/twelvedata_provider.py:369,393-400`），Router 才有 60 根地板；RFC 的「默认约60」须改成显式 count。末日分布含 07-30、08-31、10-05 等旧文件，30/60 根可能零重叠；这些票须单列不可桥接／censored，不得让新鲜票独自满足 60 票门。
6. **统计门须补最小配对 n、排除率上限与 MDE／等价判据**。公司行动排除后残差 n 可趋零；p99 对低价 tick 敏感；20 日点估计过 2bps 不等于统计上可证明等价。签批前须写死唯一票日 n、每票重叠 n、事件数、排除率上限、符号翻转分母及 MDE 如何进门；否则 PASS/FAIL 均可能误判。
7. **实施健壮性**：生产成员路由不可沿用活池坏 JSON 时「回退字母序」的排序逻辑；池当前直接截断重写（`app/utils/daily_active_pool.py:199-211`），路由读坏必须 fail-close/重试，不能瞬间全走 TD 或全走 Futu。S1 还应断言 `API_LIMIT_MONITOR_ENABLED=True`，避免导入失败后无门无记账；S2 每个 arm 新建 `Universe`，防 `_cache_daily` 跨臂污染（`scripts/verdict_outcomes_ledger.py:240-243`）。

**独立复核边界**：TD `adjust` 默认值、服务端日重置时区、精确 Futu 首次占用／释放、公司行动修正因子语义均未实测；上述新增项是设计阻断，不是对 TD 数据质量的预先否定。

## 18. 独立复查确认（2026-12-09，用户「另外Agent做了优化和更新，请再复查确认」）：§17 阻断点全部成立；一处算术勘误 249→268

> 对 §17/§17.4 的 NEEDS_REVISION 结论做独立只读复核（不取自述，逐项重算/代码核对）。
> **结论：NEEDS_REVISION 成立，RFC-226 不宜原样签批。** 全部 8+7 项阻断/设计点独立验证成立；
> 发现 §17.2.8 一处算术勘误（「249 三者皆无」应为 **268**，重叠 19 被双扣），不影响其阻断结论。
> RFC-226 原文确未被该轮改动（grep NEEDS_REVISION/§17 = 0 命中，L210/L240 修正仍在）。本轮同样零生产改动。

### 18.1 逐项独立验证（主张 → 本轮证据 → 判定）

| §17 主张 | 独立证据（本轮只读重算/核对） | 判定 |
|---|---|---|
| 17.2.1 B 周更槽需求÷5 不成立 | 机制＝按 user+symbol distinct、首次占用 7×24h、重读不续期（§11.2）⇒ 364 冷票周更在任一滚动 7 天窗仍需 **364 distinct 槽**；÷5 只适用于每日请求吞吐，不适用于槽占用 | **成立**（RFC 该格头条声称须撤回） |
| 17.2.2 S2-B 非忠实周更反事实 | refresh `start=last` 拉到 today 按日期 merge 整段（L241-254/290-300 实测）；persist `INSERT OR REPLACE`（L432-443）；`_nth_trading_day` 取该票**自身现有** bar 的第 n 个后续日（L262-267）⇒ 删中间日会把 t1/t3 拉成长窗 | **成立**（须 as-of/final 双读数＋统一交易日历） |
| 17.2.3 S1 可伪 PASS | RFC 原门文本确为「公司行动且可修正的大差异**除外**后计残差＋修正层另批」⇒ 只证普通日一致，不证修正层正确；无最低事件数门 | **成立**（须修正后验收＋事件覆盖门＋不足则 INSUFFICIENT） |
| 17.2.4 缺数不得从分母消失 | 设计核查：TD 无效票/零重叠/停采日原草案无显式 INSUFFICIENT 处置 | **成立** |
| 17.2.5 基线覆盖与 C 历史 cohort | 独立重算：**12-08=30/404**；12-01~07=398/398/397/397/0/0/397（周末 0 正确）；**11 月全部 20 个交易日=399**；pool `save()` 截断重写无历史快照（app/utils/daily_active_pool.py L199-211）⇒ 当前池不可倒填过去 | **成立**（数字逐字相符） |
| 17.2.6 A 工程 blast radius | `historical_robustness_check.py` L96/L136-137 精确五元解包；refresh 新行五元组（L265-267）整文件 merge；**实测混宽恰 4 文件：COCO/LSCC/QQQ/TSCO [5,6]**；provider 两处请求均无 adjust 透传 | **成立** |
| 17.2.7 TD 限速/排程 | `_RateLimiter` 为 provider 实例内状态（L47-60/99-114，threading.Lock+monotonic）跨进程不共享；`should_use_twelvedata` 只读共享开关（L404-413）；记账在返回有效后（provider ~L404）无请求前预留；refresh cron `5 4`/`5 5` **timeout 900**；**verdict cron 恰为 `10 6` timeout 900** ⇒ RFC 提议 06:10 与之撞车，且早于 watchdog `25 6`（06:25）——RFC「06:25 之后」表述自相矛盾 | **成立** |
| 17.2.8 44/80≠全账户需求 | quota detail 独立解析：300 codes，**in replay_daily=30 ✓、replay 外=270 ✓**；但「249 三者皆无」**误**：replay∩1m 重叠=**19**，正确分区 replay_only=11 / 1m_only=2 / both=19 / **neither=268**（300−30−21=249 双扣重叠） | **结论成立，数字勘误 249→268** |
| 17.4.1 S1 须 TD 单源直调 | Router L257-269 恒先 Futu、失败才 TD（L271-280）⇒ 经 Router 的对照在 Futu 有槽时同源零差伪 PASS 且耗槽 | **成立** |
| 17.4.2 source 不能加第 6 列 | 五元解包消费方＋混宽 4 文件实测（见 17.2.6 行）；同日重拉会以五元组覆盖旧行丢 source | **成立** |
| 17.4.3 TD 预算日界与生产反噬 | `_create_fresh_state` 用 `datetime.now()`＝宿主机 CST 日（L212-225）；800 触发 `_switch_to_finnhub` 共享开关全进程生效（L341-355）；Finnhub 日线 candle 免费 403 ⇒ Router 日线 fallback 实质失效 | **成立**（TD 服务端重置时区仍未核） |
| 17.4.4 断供日 C 臂整日 None | 独立重算 12-08 活跃池有当日 bar=**11**（AAPL/AMZN/ASML/BABA/BIDU/BWXT/CVE/GOOG/META/SPY/UBER）< min_names=20 ⇒ C 臂 None；「44/80⇒地板仍过」不适用断供日 | **成立** |
| 17.4.5 S1 陈旧边界 | provider `get_daily_bars` 默认 **count=30**（L369，outputsize=max(count,30)）；60 根地板只在 Router；RFC「默认约60」对 raw 路径**错误**（60 是 get_time_series 的 outputsize）；实测最旧末日 SKYT 07-30 / CRNX+NCSM 08-31 / WBD 10-05 ⇒ 30 根可零重叠 | **成立** |
| 17.4.6 统计门补 n/排除率/MDE | 方法学核查（宪章九律#9）：排除后残差 n 可趋零、p99 对低价 tick 敏感、点估计过阈≠统计等价 | **成立** |
| 17.4.7 实施健壮性 | pool `save()`＝`open('w')`+json.dump 截断重写（非原子）⇒ 路由读坏须 fail-close，不得沿用 refresh 排序的「回退字母序」；`Universe._cache_daily` 实例级 ⇒ S2 每臂须新建实例 | **成立** |

### 18.2 勘误与精度注

1. **249→268**（§17.2.8）：「三者皆无」正确值 **268**；30/21 为原始交集口径各自正确，但须伴报重叠 19。方法教训同 §10.1：集合分区须报重叠，禁直接连减。
2. §17 其余数字（30/404、399、397~398、11<20、混宽 4 文件、最旧末日）本轮独立重算**逐字相符**。
3. §17.3「S2 可先用覆盖完整历史窗（如 11 月 399）一次性只读重算，不必先攒 20 新 ET 日」——**成立且采纳为修订方向**（纯本地反事实无前瞻采样必要；as-of/final 双读数仍须）。

### 18.3 处置与下一步（仍待用户裁，agent 不自动续做）

- **NEEDS_REVISION 成立** ⇒ RFC-226 退回修订后再议批1；本轮用户指令仅「复查确认」，**未授权修订/实施**，RFC 原文保持不动。
- 修订清单＝§17.2/§17.4 全部成立项：撤 B 容量÷5 声称（B 仅可重述为「轮换子集＋其余 censored」口径变更方案）；S2 as-of/final 双读数＋统一交易日历＋覆盖合格基线窗＋point-in-time cohort；S1 直调 TD 单源＋修正后验收＋事件覆盖/排除率/唯一票日/残差 n/MDE 门＋显式 count＋陈旧边界单列；缺数显式 INSUFFICIENT；A 补 sidecar 血缘/冷热迁移/单写方锁/原子 merge/TD 预算硬限＋生产 fallback 余量/独立锁与超时/排程避开 verdict `10 6` 与 watchdog `25 6`；44/80 口径限定为日K refresh 需求。
- KR4 编额路由、三选项取舍、阈值签批、批1/批2 授权**全部仍待用户裁**；生产 replay 写入/交易门/四锁零改动。

### 18.4 凭据 / 验证 / 未验证

- **凭据**：本节（追加，不改写 §17 原文）＋handoff 当日条目/B区状态注。HEAD `18fad802c`；零 code/config/cron/env/注册表改动；RFC-226 原文未动。
- **验证**：404 文件逐日覆盖/活跃 12-08 bar/混宽/最旧末日/quota detail 分区均本轮独立只读重算（命令见会话，可复跑）；代码锚点 refresh L241-300、verdict L262-267/L432-443、historical_robustness_check L96/L136-137、provider L47-60/L99-114/L369/L404、router L257-280、api_limit_monitor L212-225/L341-355/L404-413、daily_active_pool L199-211 逐处核对；crontab 只读（refresh `5 4`/`5 5` timeout 900、verdict `10 6`、watchdog `25 6`）；服务 active/MainPID 185097/NRestarts=0（无重启）；`git diff --check` 过。
- **未验证**：TD 复权/覆盖/服务端日重置时区、精确释放排程、降档原因、今晚自然成交——与 §17 同，均未实测。**复核通过≠任一方案 PASS；不得宣称分流成立或容量已根治。**

## 19. 复核轮（2026-12-10 只读审计）：P0/A批自然tick验收 ✓ ＋ D1 watchdog 假阳性根因（RFC-196）＋ PDD 日K饥饿结构性

> 用户「分析最近美股交易链路…核查所有修复和优化是否合理正常生效」。本轮只读复核 P0/A批首个自然 tick（12-10 晨）＋watchdog 告警真实性。纯 .md，零生产改动。

### 19.1 P0/A批自然 tick 验收 ✓（修复正常生效）

- **04:05 CST** refresh gated no-op（非窗内不动）✓；**05:05 CST** 新码全量 refresh **28 ok / 376 fail**，quota WARNING **聚合**、quota-no-retry（错误不再盲目退避）✓；**05:50 CST** round2 pangan `--cron` 门 attempts=2（ok2/fail97）✓；**06:25 CST** watchdog **D5 DEGRADED HIGH 推送 hub=True** ✓（走 app/push hub，非直连）。
- `data/watchdog_bar_coverage_latest.json`（06:25:23）：expected_session 12-09、quota `blocked_count=349`、`error_raw=…300/300…7天后全部释放`、required_cohort **43**（POSITION+MANUAL+有效计划）、**9 fresh / 34 stale**（required_stale 按 symbol×store 对＝**70**，较 37→56→70 恶化）、status **DEGRADED**。
- ⇒ 错误分类/聚合/不重试/活跃 cohort 优先/推送去重均按设计生效。**但 DEGRADED 是真实状态，不得包装成已恢复**（容量未根治）。

### 19.2 F2：D1 watchdog 对 regime_log/signal_context 假阳性——根因＝RFC-196 供给门刻意跳过（非生产者死亡）

- `data/watchdog_liveness_latest.json`（06:25:12）：alarms＝`D1:playbook_regime_log:stalled`＋`D1:playbook_signal_context:stalled`（created_at 停更 30天 > 阈值 21）；silenced_known 13 / baseline_keys 15。
- **根因确认**：RFC-196 供给门（`app/playbook/pipeline_parts/generation_flow.py` L118–139）「DA供给已完整落库 ⇒ 视作生成完成, 跳过全量生成」⇒ `run_generate` 不跑 ⇒ 其内 `db.save_regime_log`（**L221**）与 `save_signal_context`（`app/playbook/pipeline_parts/signal_context_store.py` L184 `db.save_signal_context(ctx)`）**不被调用**。
- 活体日志（`logs/ftseek_us.log-20261209.gz`）：`2026-12-08 22:01:04 [playbook] 2026-12-08 DA供给已完整落库 24/24 候选 ⇒ 视作生成完成, 跳过全量生成 (RFC-196)`。
- DB 实证：`playbook_regime_log` 63 行 max created **2026-11-09**T14:01；`playbook_signal_context` 4526 行 max **2026-11-09**T15:40 —— 恰停在 RFC-196 部署（代码注 2026-11-10）前。⇒ **停更是刻意跳过，不是静默死亡**；D1 告警是假阳性。
- **但真实代价＝regime 历史测量丢失**：11-09 起无每日 regime log / signal_context 新行，「当日市场环境/信号上下文」不可回溯（与 signal_context_store L144 注「llm_reasoning 曾 100% 空」同类的留痕缺口）。
- 处置方向（待裁；**基线/判据变更须 ADR/DEB＋用户**，本轮不实施）：①watchdog 基线对这两表静默并注 RFC-196 引用（承认刻意停更，修尺子但掩盖测量缺口）；或 ②把 regime_log/signal_context 落库与 run_generate **解耦**（供给门跳过时仍写每日 regime 快照），恢复测量价值。推荐②，但属行为变更须影子/另批。

### 19.3 F3：PDD 持仓日K停 12-07（2日陈旧）——额度结构性饥饿，优先排序救不了

- PDD replay_daily/provider_cache 均 **12-07**（`required_detail` US.PDD replay_ok=False）；quota 300/300、blocked_count 349。
- 05:05 的 **28「成功」＝已在 7 日租约内的票免费重读**（§14.2 requestTime=最后访问、窗内重读不耗槽）；**PDD 是新持仓、不在租约 ⇒ quota-blocked**；`holdings_kline_refresh` 05:30 PDD 失败。
- 活跃 cohort 优先（A批 `_prioritize_daily_files`）**只排序不排除**：租约被冷票占满时，优先也无法为新票取得新槽（§14.4/§15.3 结构性 mismatch）。required stale 对 37→56→70 持续恶化。
- 根治仍待 **RFC-226 修订**（§17/§18 NEEDS_REVISION）＋用户裁；额度恢复估计 ~12-15（外部档位约束，§14.4）。**SIM config 不可拧。**
- **与 RFC-225 交互**：PDD2014 canary 结算需 12-10 bar，quota 阻塞 ⇒ 结算停滞（见 canary DEB §10.4）。额度问题直接反噬隔夜预算测量。

### 19.4 凭据 / 验证 / 未验证

- **凭据**：本节（追加，不改写 §1–§18）；HEAD `18fad802c`＋既有 P0/A批 WIP；零 code/config/cron/env 改动。
- **验证（可复跑）**：`cat data/watchdog_bar_coverage_latest.json data/watchdog_liveness_latest.json`；`zgrep -aE "DA供给已完整落库|跳过全量生成" logs/ftseek_us.log-20261209.gz`；`sqlite3 "file:data/ftseek_us.db?mode=ro" "SELECT COUNT(*),MAX(created_at) FROM playbook_regime_log"`（signal_context 同）；代码锚点 generation_flow.py L118–139/L221、signal_context_store.py L184；`journalctl -u ftseek-us --since "2026-12-09 23:32:23" -p err`＝No entries。
- **未验证**：12-10 05:05/06:25 之外后续 tick；regime 解耦/基线静默任何修复效果；PDD 12-08/12-09/12-10 bar；额度精确释放排程；今晚自然成交。**自然 tick 验收通过 ≠ 容量已根治；D1 假阳性确认 ≠ 测量缺口已补。**

### 19.5 F3 执行：RFC-226 r1 修订已落档（2026-12-10 用户「按建议执行合理根源优化方案」；纯 .md，生产仍待裁）

- **授权与边界**：用户批准按建议执行根源优化。F3 的生产分流仍属 RFC-226 `NEEDS_REVISION`＋取舍/阈值/KR4 待裁 ⇒ **本轮不实施任何生产分流**。可执行步＝按 §18.3 修订清单**修订 RFC-226 .md**（复核报告建议 F3「走 RFC-226 修订」）。纯 .md、零 code/config/cron/env/注册表改动、未重启、未 commit。
- **修订内容（r1，逐项映射见 RFC §8）**：①B「周更÷5」容量声称**撤回**，重述为「轮换子集＋其余 censored」（K 须实测、当前可能≈0，治理同 C 口径变更）；②S2 改**一次性只读重算**（覆盖合格历史窗如 11 月 399，排除 degraded 日）＋**as-of/final 双读数**＋**统一交易日历**固定 t1/t3＋**point-in-time cohort**（不可重建⇒DESIGN_INCOMPLETE）＋断供日 None⇒INSUFFICIENT 计入分母＋每臂新建 Universe；③S1 **直调 TD 单源**（禁 Router 首跳＋来源断言＋API_LIMIT_MONITOR_ENABLED 断言）＋**修正后验收**（事件≥5/修正成功率100%/排除率≤10%/残差唯一票日 n≥600）＋唯一(symbol,date)去重＋eod/t1/t3 与 Universe/excess 副读数＋显式 count=60＋陈旧边界单列 non_bridgeable＋日聚类 CI 等价判据；④缺数显式 INSUFFICIENT/censored；⑤A 补 **sidecar 血缘**（不得加第6列，混宽4文件）/冷热迁移复权基线/单写方锁/原子 merge/全量覆盖验证/路由读坏 fail-close（禁字母序回退）/独立锁与超时/**排程避 verdict `10 6`＋watchdog `25 6`**（cron 提案改 `30 6`）；TD 预算按尝试计数硬限≤70＋生产 fallback 余量<200 停采＋CST 日界/服务端时区未核/800→Finnhub 全进程反噬；⑥44/80 限定为**日K refresh 需求**（非全账户），quota 分区勘误 249→**268**（伴报重叠19）；⑦adjust 透传若需则批2 涉 app/ 非纯 scripts-only。
- **仍待裁（修订≠签批）**：三选项取舍、全部阈值（仍提案值）、KR4 编额路由、批1影子采集、批2生产分流、独立 TD key、外部档位恢复（用户动作）。**r1 落档≠任一选项成立；不得宣称额度已恢复/分流已批准/PDD 饥饿已解。**
- **凭据**：`docs/decisions/RFC-226-cold-ticket-daily-k-diversion-shadow.md`（untracked，r1）＋本节；HEAD `18fad802c`；`git diff --check` 净。
- **验证**：`grep -n '^#' docs/decisions/RFC-226-*.md`（§8 修订记录在）；`grep -nE '÷5|默认窗 ~60|10 6 \* \* 2-6' …`（残留仅撤回语境）；crontab 只读核 verdict `10 6`/watchdog `25 6`/RFC-188 `39 6`/thesis `56 6`（06:30 提案窗成立）。
- **未验证**：TD 复权/覆盖/服务端日重置时区、B/C 偏差幅度、K 可测剩余容量、point-in-time cohort 可重建性、精确释放排程——均待批1/批2 实测，本轮纯设计修订。

### 19.6 执行轮 gating：F1-a / F2-② / F4 须 app/ 改动＋重启 ⇒ 本轮被他人 WIP 高压线阻断（不强行重启）

- **高压线**：AGENT.md「重启前核在途出场 SQL＋`git status --porcelain -- app/ scripts/`，不许顺带上线别的 agent 的在途 WIP」。当前 app/ 有他人/前批未 commit WIP（`trigger_flow.py`/`auto_execute_flow.py`）＋config 10% 回撤＋scripts 三脚本＋4 测试。任何 app/ 行为变更须重启生效 ⇒ **本轮不重启、不改 app/**，避免顺带上线他人 WIP。
- **F1-b（已执行，见 canary DEB §10.8）**：scripts-only 修尺子，无重启即生效，不触高压线 ⇒ 本轮已落地＋验证。
- **F1-a（canary 执行侧过滤，gated）**：改 `overnight_gap_budget.py::request_trim`/`exit_monitor_flow.py` 出场行为 ⇒ 退出行为变更，须**影子先行＋另批＋用户裁**，且重启 gated。本轮仅设计方向：当日即平（无隔夜暴露）仓位跳过隔夜预算减仓腿；须先量化「冗余减仓腿」自然频率再裁。
- **F2-②（regime_log/signal_context 落库解耦，推荐，gated）**：设计草案＝把 `db.save_regime_log`（generation_flow L221）与 `save_signal_context`（signal_context_store L184）从 `run_generate` 内**解耦**，使 RFC-196 供给门跳过全量生成时**仍写每日 regime 快照/信号上下文**（恢复 11-09 起丢失的测量），不改生成/下单行为。属 app/ 行为变更 ⇒ 影子/另批＋重启 gated。备选 F2-①（watchdog 基线对两表静默＋注 RFC-196）＝修尺子但掩盖测量缺口，不推荐。**两者均待用户裁；本轮不实施。**
- **F4（trigger 复用埋点，gated）**：`trigger_flow.py` 在他人 WIP 内，补 debug 计数/日志虽行为中性仍属代码变更＋重启 gated ⇒ 另批（nightly-100 §13.5）。
- **凭据**：`git status --porcelain -- app/ scripts/`（WIP 清单）；`systemctl show ftseek-us -p MainPID`＝266318（未重启）；本节纯 .md。
- **未验证**：F1-a/F2-②/F4 任何修复效果（未实施）；他人 WIP 落定时间。**gated ≠ 已修复；设计草案 ≠ 授权实施。**

## 20. 执行轮（2026-12-10 用户「授权执行落地」）：F2-② regime_log 解耦已部署＋重启冒烟 8/8；F1-a 前置测量已实施；F3/F4 仍 gated

### 20.1 授权与可执行子集裁定

- 用户「授权执行落地」承接 §19.6 待裁映射。治理白名单内**本轮可执行**＝①**F2-② regime_log-only 解耦**（修尺子/测量恢复，不改信号分布/退出行为）＋②**F1-a 冗余腿代价前置测量**（canary §10.9，scripts-only）。
- **仍 gated（generic 授权不足）**：F3 生产分流（RFC-226 A/B/C 取舍＋阈值签批＋KR4 路由未裁，§19.5）；F4 trigger 复用埋点（`trigger_flow.py` 在他人**已 live** WIP 内，改它＝权属纠缠＋一次一变量，不并入本轮重启）；F1-a 执行侧过滤本体（退出行为变更，须影子＋另批）；F2-② 的 signal_context 解耦（依赖候选、更复杂，另批）。

### 20.2 重启高压线合规裁定（Turn 3 核心未决点 → 已核可重启）

- **L14① 在途出场**：`trade_records WHERE exit_time IS NULL`＝GOOG2001/AAPL2003/PDD2014（均 PLAYBOOK_SIM）；`exit_ledger.db` exit_intents/legs＝**0/0** ⇒ 无在途出场腿，durable ledger 跨重启续上（设计内，AGENT.md 09-18 实证）。
- **L14② app/ WIP 是否「自己要上线的」**：`trigger_flow.py`/`auto_execute_flow.py` mtime＝**23:18:57/23:19:00 < 23:32:23 重启** ⇒ 两文件内容**已在线**（nightly-100 §12.1 授权批，MainPID266318/冒烟8/8/journal err0）。本轮重启**重载的是同一份已 live 内容**，唯一**新部署**代码＝`generation_flow.py`（+38 行，本轮我所改）。scripts/ WIP（daily_llm_token_report/data_retention/event_stream_ingest）经 cron 运行、非服务加载，重启不影响。⇒ **无未审 WIP 被新上线**，L14 实质满足（字面「自己要上线的」张力以「已 live＝非新上线」化解，留此凭据供下一个人核）。
- 结论：重启合规，执行。

### 20.3 F2-② 实施（regime_log-only，测量恢复）

- **改动**：`generation_flow.py` 供给门跳过分支（原 L135–143，现 L135–181）在 `mark_generate_done(source="da_supply")/return None` **前**补每日 regime 快照：
  - `MarketRegimeGate().assess(publish_cache=False)` —— **不发布进程级缓存**（`entry_data_fetch.py` L98 先例），auto_execute/sizing/risk_gates 兜底读到的 `_assess_cache` 不受影响 ⇒ 零行为副作用；
  - `db.save_regime_log(...)` —— **UPSERT by date 幂等**（db.py L1821），与正常生成路径 L221 同 schema；notes 末尾追加 `source=da_supply_skip` 来源标记（F5 影子 `pre=/score'=/regime'=` 文本格式保留，消费方按文本读不受影响）；
  - **独立 try/except**：快照失败只 `logger.warning`，**绝不改变跳过决策**（防异常落入外层「按未完成处理, 继续生成」而白跑 300–400s 长步）——契约测试钉死；
  - 触发频率＝每 ET 日一次（da_supply complete 跳过分支；标记写入后后续轮次走幂等短路）。assess 缓存未命中时＝只读 SPY context/quote/VIX（与正常生成路径同一调用），TTL 120s 通常已热。
- **范围**：仅 regime_log；signal_context 解耦另批（一次一变量）。属修尺子，不改信号/退出 ⇒ 不违反一次一变量；无行为变更 ⇒ 影子先行不适用（publish_cache=False 保证缓存零副作用）。
- **测试**：`tests/test_generate_supply_gate.py` **19 passed**（13 既有＋6 新：快照写入/publish_cache=False 断言/assess 失败仍跳过/save 失败仍跳过/标记已在不重复快照/组合闸走正常生成不快照/partial 不快照；假 MarketRegimeGate 经 _run 注入所有用例，守「不联网/不跑真 gate」纪律）。相邻 `test_morning_push_generation_gate/test_playbook_supply_conf_gate/test_premarket_overrun_cancel/test_topup_fallback_adapter/test_market_regime_f5_shadow` **41 passed**；regime 核心＋canary 三件 **131 passed**。`py_compile` OK；`git diff --check` 净。
- **部署**：`systemctl restart ftseek-us`（08:45:31 CST）→ **MainPID 318649**（原 266318）、NRestarts=0、`startup_smoke_check.py --wait 90` **8/8**、`journalctl -p err --since 08:45:35`＝**No entries**、3 笔 SIM 持仓对账一致、exit_intents/legs 0/0。
- **自然 tick 待验**：跳过分支下次触发＝**ET 12-10 09:00+（CST 今晚 22:00+）**；届时 `playbook_regime_log` 应出现 date=2026-12-10、notes 含 `source=da_supply_skip` 行，D1 `playbook_regime_log:stalled` 假阳性随新鲜行恢复而消解。**部署生效 ≠ 自然 tick 已验**（当前 regime_log 仍 63 行/max 11-09，预期）。

### 20.4 F1-a / F4 / F3 状态

- **F1-a**：冗余腿代价前置测量已实施（canary §10.9：excluded 行增 trim_qty/trim_price/trim_fee_est，MSFT2007＝1.0/455.47/1.993，aggregate 不变）。**影子设计发现**：`pre_close.py` 盘末退出是 P&L-ATR 路径依赖，减仓时点无确定性「当日即平意图」信号 ⇒ 前瞻影子须检验启发式信号精确率，信号定义＋预注册待用户签；**执行侧过滤本体未做**。
- **F4**：仍 gated（trigger_flow.py 他人已 live WIP，权属＋一次一变量，不并入本轮重启；nightly-100 §13.5）。
- **F3**：仍 gated（RFC-226 r1 已落档但取舍/阈值/KR4 未签，§19.5；额度外部约束，PDD 饥饿未解）。

### 20.5 凭据 / 验证 / 未验证 / 回滚

- **凭据**：`app/playbook/pipeline_parts/generation_flow.py`（+38）＋`tests/test_generate_supply_gate.py`（+6 用例＋假 gate）＋`scripts/overnight_gap_budget_canary_report.py`（trim_* 三字段）＋`tests/playbook/test_overnight_gap_budget_canary_report.py`（断言）＋本节＋canary §10.9＋handoff 同步。HEAD `18fad802c`，**未 commit**；既有 app/scripts WIP 与 3 个未跟踪 probe 未触碰；四锁/预注册/一次一变量未动。
- **验证（可复跑）**：`pytest tests/test_generate_supply_gate.py`（19P）；`pytest tests/playbook/test_overnight_gap_budget_canary_report.py tests/playbook/test_overnight_gap_budget_canary.py tests/test_overnight_gap_budget_shadow.py`（55P）；`systemctl show ftseek-us -p MainPID -p ActiveEnterTimestamp`（318649/08:45:31）；`journalctl -u ftseek-us --since "2026-12-10 08:45:35" -p err`（No entries）；`sqlite3 "file:data/ftseek_us.db?mode=ro" "SELECT id,symbol FROM trade_records WHERE exit_time IS NULL"`（2001/2003/2014）；`stat -c '%y %n' app/playbook/pipeline_parts/{trigger_flow,auto_execute_flow}.py`（23:18/23:19 < 重启）；`PYTHONPATH=. ./venv/bin/python scripts/overnight_gap_budget_canary_report.py`（MSFT excluded trim_*/aggregate +10.9618）。
- **未验证**：F2-② 自然 tick（今晚 CST 22:00+ 首行）；D1 假阳性实际消解；signal_context 仍停更（另批）；F1-a 前瞻影子/执行侧过滤；F4 埋点；F3 分流/额度恢复/PDD 12-10 bar；RFC-225 经济改善（n=2）。**部署＋冒烟通过 ≠ 自然 tick 已验；修尺子 ≠ 经济有效；gated ≠ 已修复。**
- **回滚**：F2-②＝`git checkout app/playbook/pipeline_parts/generation_flow.py tests/test_generate_supply_gate.py`＋重启＋冒烟（快照行 UPSERT 留痕无害）；F1-a 测量＝`git checkout` canary 两文件（无服务影响）。

## 21. 执行轮（2026-12-10 用户「执行授权」）：全链修复生效复核 ✓ ＋ F1-a 冗余腿 FULL 代价测量补完；F1-a 影子本体/F3/F4/signal_context 仍 gated（附待签决策清单）

### 21.1 全链修复「合理正常生效」复核（只读，本轮首要交付）

承接用户「核查所有的修复和优化项目是否合理正常生效」。逐项只读复核（09:09–09:16 CST，ET 12-09 20:09 盘后）：

| 修复项 | 复核手段 | 结论 |
|---|---|---|
| P0 日K额度治理（HEAD `18fad802c` 已 commit） | `data_freshness_watchdog.py --dry` | ✓ 生效：D5 DEGRADED required stale 57 / replay 30/404 / quota 拦截 349（结构性饥饿如实 surface，非误报）；quota 聚合 WARNING/不重试在线 |
| F2-② regime_log 解耦（Turn 3 部署，MainPID318649） | `pytest test_generate_supply_gate.py` 19P；journal err No entries；regime_log 63 行/max 11-09 | ✓ 代码在线+测试绿；**自然 tick 今晚 CST 22:00+ 才到点**（max 11-09 是预期非失败）；D1 regime_log 假阳性届时消解 |
| F1-b 当日即平排除 + F1-a 代价测量 | canary report 自然复跑 | ✓ MSFT2007 单列 excluded（trim 1.0/455.47/1.993），aggregate +10.9618/ex-max −3.3002 逐字不变，pending 仅 PDD2014 |
| RFC-225 实臂持仓对账 | open_positions vs trade_records vs exit_ledger | ✓ AAPL7/GOOG7/PDD29 = 2003/2001/2014；GOOG/PDD is_partially_reduced=1；exit_intents/legs 0/0；在途出场 3 笔 SIM |
| 服务健康 | systemctl + journal | ✓ MainPID318649/NRestarts=0/active since 08:45:31；err 0 |

**D1 假阳性现状（如实，未掩盖）**：watchdog 仍报 `playbook_regime_log`＋`playbook_signal_context`「生产者静默死亡」——根因＝RFC-196 供给门刻意跳过（§19.2），非真死亡。regime_log 臂将随今晚 F2-② 自然 tick 消解；**signal_context 臂仍停更（4526 行/max 真实日 11-09），其解耦另批**（依赖候选、app/ 改动＋重启）。watchdog 分类文案修正属判据变更待裁（§19.2 F2-① 不推荐），本轮未动。

### 21.2 F1-a 冗余腿 FULL 代价测量补完（scripts-only 修尺子，详见 canary §10.10）

- §10.9 遗留「全成本含滑点未落库」本轮关闭：方向性滑点由既录 reference_price vs filled_price 按方向算（与 settle_event 同口径，共用 `_trim_slippage_usd`），excluded 行增 `trim_slippage_usd`/`trim_total_cost_usd`。MSFT2007＝−0.13/1.863。aggregate 逐字不变。19P（+6）/相邻 62P/py_compile OK/git diff --check 本两文件净。**未定义信号/未设阈值/未改出场/未注册影子/零重启。**

### 21.3 仍 gated 项 ＋ 待用户具体签批清单（generic「执行授权」不足以解锁）

> 宪章：信号/阈值 genuinely 需具体决策 ⇒ 落档设计＋诚实说明仍需签批，不强行半 baked 实施。以下各项均**非 generic 授权可覆盖**，须用户就具体值签批：

1. **F1-a 前瞻影子本体**（退出行为变更前置）：trim 时点状态（`profit_atr_signed`/`cohort`/`horizon`/`atr`）**均已录于 trade metadata**（本轮核实，MSFT2007 atr=22.36 proxy/cohort/horizon 在档）⇒ 签批后测量影子可 **scripts-only** 实现（无需 app/ 改动）。**待签**：①启发式信号定义（如「亏损＋盘末窗」对同日退出结局的精确率/召回）；②预注册阈值＋样本门（n≥30/≥10 ET 日）＋死线。**关键设计约束**：pre_close 是 P&L-ATR 路径依赖，trim（15:40ET，mtc∈[10,20]）早于 pre_close 窗（≤15min，15:45+）⇒ trim 时点盈利态≠pre_close 决策态，启发式须验精确率非确定性旗标。**执行侧过滤本体另批**（退出行为变更）。
2. **F3 / RFC-226 批1**（结构性额度饥饿，PDD 停 12-07）：**待签**①A/B/C 取舍（B/C 改基准组成＝判据口径变更须 ADJUDICATED-CRITERIA 同步）；②S1/S2 预注册阈值（提案值：S1 残差 p99≤5bps∧>50bps≤0.5%∧n≥600；S2 |Δ基准|≤2bps∧符号翻转≤1%）；③KR4 编额路由（S1 TD≤70 credits/天，独立 key）；④批1影子/批2生产另批。**S2 虽纯本地零 API，但属批1，须阈值签批后跑**（prereg「先写判据再看数据/签批即冻结」——generic 授权下先跑会破坏预注册完整性，本轮未跑）。额度释放估~12-15 外部档位恢复（用户动作）。
3. **signal_context 解耦**（F2 另臂）：app/ 改动＋重启，依赖候选更复杂，另批（一次一变量）。
4. **F4 trigger 复用埋点**：`trigger_flow.py` 在他人**已 live** WIP 内，权属纠缠＋一次一变量，另批（nightly-100 §13.5）。

### 21.4 凭据 / 验证 / 未验证 / 回滚

- **凭据**：`scripts/overnight_gap_budget_canary_report.py`＋`tests/playbook/test_overnight_gap_budget_canary_report.py`（F1-a 全成本，未 commit）＋本节＋canary §10.10＋handoff 同步。HEAD `18fad802c`；既有 app/scripts WIP（trigger_flow/auto_execute_flow/generation_flow＋3 scripts）与 3 未跟踪 probe＋obsidian_vault 133 .md 均**未触碰**；四锁/预注册/一次一变量未动；**本轮零重启**（F2-② 仍 Turn 3 的 MainPID318649）。
- **验证（可复跑）**：`pytest tests/playbook/test_overnight_gap_budget_canary_report.py`（19P）；相邻 canary+shadow（62P）；`pytest tests/test_generate_supply_gate.py`（19P）；`scripts/data_freshness_watchdog.py --dry`（D1×2/D5 DEGRADED）；canary report 自然复跑（aggregate +10.9618 不变）；open_positions↔trade_records↔exit_ledger 对账；journal err 0。
- **未验证**：F2-② 自然 tick（今晚 CST 22:00+）＋D1 regime_log 实际消解；signal_context 解耦；F1-a 影子/执行侧过滤；F3 分流/额度恢复/PDD 12-10 bar；F4 埋点；RFC-225 经济改善（n=2）。**复核生效 ≠ 收益已证；全成本测量 ≠ 冗余腿已消除；gated ≠ 已修复；generic 授权 ≠ A/B/C 已选/阈值已签。**
- **回滚**：F1-a 全成本＝`git checkout` canary 两文件（无服务影响）；本节＋canary §10.10 纯 .md 删除/`git revert`。
