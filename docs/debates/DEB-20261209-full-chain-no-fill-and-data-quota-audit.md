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
