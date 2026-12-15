# DEB-20261212 · 全链路性能、空耗与不合理设计只读检查

> 状态：检查建议，未实施；不自动进入现役执行队列，任何生产变更另按一次一变量、影子先行与用户裁决执行。
> 范围：行情/缓存、Playbook 入出场、调度与内存、配置和核心代码结构。
> 边界：未改代码/config/env/cron/DB，未重启服务，未跑全量测试；最新进程处于周六休市，不能代替 RTH 自然窗验证。

## 0. 结论先行

当前最高收益不是微调 Python 语句，也不是继续缩短/延长订单确认窗，而是三项结构性放大：

1. **账户级历史 K 额度被多个 provider 实例分别限流**，同一批标的可各等约 30s 后收到同一个额度耗尽错误；实测一轮 `auto_execute=400.1s`。
2. **日 K 共享缓存以整份 JSON 读—改—写和热加载**，少量 symbol 更新也解析约 28MB 全量对象；生产日志出现同线程同时刻 3.014s/12.681s GC 停顿。
3. **夜间重型任务单进程内存过高且可能叠加**，`settle_extended_hours` 实测峰值约 1.10GB，宿主 available 一度 507MB，交易进程同期被换出约 64MB。

建议按“额度治理 → 日 K 增量存储/加载与 settler 内存 → 复测 full-context/订单确认 → 核心函数与配置收敛”分批，不在同一窗叠加交易行为变化。

## 1. P0：统一账户级历史 K 配额治理，删除每标的一次的 30s 空等

### 证据

- `logs/ftseek_us.log-20261212:11172-11596`：09:45 ET 开始的 auto_execute 轮次中，NVDA/TSM/GME/COIN/TSLA/CAT/ARM/MU/MSFT/AMD/PDD/CRM/UNH 各等待约 30s，随后均报“历史 K 线额度不足，已用正股额度 300/300”；轮次总计 **400.1s**。
- 两份近期日志中 17 次有计时的 K 配额等待合计 **469.1s**，其中上述 13 次构成主要长尾。
- `app/data/futu_lv3_provider.py:1592-1620` 的 60 次/30s 窗口与 symbol 冷却是 provider 实例内状态；`2123-2133` 每个健康 symbol 仍可走最长 30s 等待；`2155-2164` 已识别账户额度耗尽，但只记录日志，未形成账户级跨 symbol/跨实例冷却。
- 现有 `2254-2265` 是**单 symbol、累计三次失败后**的 5min 冷却，不能挡住每个新 symbol 的首次等待；`playbook-entry-data` 与 `PlaybookEntryExecutionLoop` 同日还存在重复探测。

### 建议

1. 在现有 provider 健康/冷却机制内增加**正股历史 K 账户级共享配额状态**，不要再造一层交易熔断：所有 router/provider 实例共用限流窗口、额度错误状态和恢复探测锁。
2. 收到明确的 `quota` 错误后，冷却期内其他 symbol 直接走当前“缓存 → Router/TwelveData fallback”路径，**跳过本地 30s 等待和重复 SDK 请求**。
3. 冷却结束只允许 single-flight 一个探测请求；其余调用继续原 fallback，成功才集体恢复。初值可沿用 5min 做短窗测量，不要根据“7 天释放”文本盲设 7 天硬缓存。
4. 分钟 K、期权历史 K、实时 quote 不受正股日 K 冷却误伤；跨进程写者仍由在办 provider 写调度/容量租约收敛。
5. 遥测记录 `quota_breaker_open`、single-flight 结果、实际 fallback source 与 freshness；不得把 fallback 陈旧数据伪装成新鲜 Futu 数据。

### 验收

冻结同一批 provider 响应做契约对拍：决策、skip reason、fallback source、freshness 与旧路径一致，仅等待减少；额度耗尽场景最多一个等待/探测，其余 symbol 即时降级。RTH 复测同类轮次，目标是不再出现 `N×30s` 串行放大。

## 2. P0：日 K 共享缓存从整份 JSON 改为分片/增量读写

### 证据

- 当前 `data/cache/daily_kline_v1.json` 为 **28,063,163 bytes**，启动水合约 **805 symbols**。
- `app/data/futu_lv3_provider.py:1705-1707` 每次 mtime 变化都 `json.load` 整份文件；`1753-1785` 写侧也整份读入、合并、整份重写后 atomic replace。
- `app/data/market_data_router.py:1471` 的预热线程调用同一热加载。
- `logs/ftseek_us.log-20261212:10873-10876`：`MarketDataPrewarm` 先发生 **12.681s GC 停顿**，随后日志仅称“热加载 4 只”；`logs/ftseek_us.log:797-798` 同型 **3.014s**。
- 隔离只读基准：当前文件 `read+json.loads` 总 wall 约 **0.773s**，峰值 RSS **184,264kB**（无 swap 环境）。这证明每次更新会产生大额临时对象；生产长停顿还受 swap/GC 放大，不能把 0.773s 直接当生产停顿预测。
- 近期两份日志记录 22 次有新增 symbol 的整快照加载，对应约 617MB JSON 读取；mtime 变化但最终 `loaded=0` 的读取不在此计数内。

### 建议

1. 建 v2 side-by-side 存储，优先评估**每 symbol 原子分片 + manifest（symbol/fetched_at/hash）**，或等价 SQLite WAL 单表方案；读者只解析变更 symbol，写者只重写变更分片。
2. 保留 v1 只读回退和双写比对窗，不直接替换生产源。v2 必须延续 `_merge_daily_disk_entries` 的 newest-wins、final-bar、fetched_at 和半截 bar 拒绝语义。
3. 启动只水合活跃 cohort，其余按需加载；若必须全量预热，也应从索引/分片读取，避免为少数更新重复构造全宇宙对象。
4. 与在办“provider 写调度统一/容量租约”共用单写方设计，避免再引入一个并行写缓存机制。
5. 不优先靠 `gc.freeze()`、关 GC 或换 JSON 库掩盖问题；这些可做后续基准，但不消除整文件读写放大。

### 验收

全 symbol 逐条 bar/fetched_at 等值、finality/顺序/公司行动口径一致；并发写、崩溃中写、旧快照回写、坏分片均有契约例。记录每次实际解析 bytes/RSS/GC pause，目标是在相同 4-symbol 更新下只读对应分片而非 28MB 全量，RTH 不再出现同类秒级停顿。

## 3. P0/P1：夜间任务先做内存预算，再做简单并发闸

### 证据

- `data/shadow/night_slot_memory_observer.jsonl:10`：06:30:32 宿主 available **507MB**；`settle_extended_hours` RSS **1,123,436kB**；交易服务 VmSwap 从前一样本 252,236kB 增至 316,860kB。
- 同文件 `:26`：`breakeven_shadow_settle` RSS **571,092kB**；既有基准还记录过优化后约 702MB。
- 当前主机总内存约 3.5GB。最新未见 OOM 不等于安全；并发闸本身也不能解决单个 settler 超过 1GB。

### 建议

1. 先给 `settle_extended_hours` 做对象/输入级内存归因，优先流式分批、按日索引和有界缓存；对 `breakeven_shadow_settle` 的全史缓存增加明确内存预算或 LRU/两遍扫描对拍，不能只以 8x wall 提速判定完成。
2. 复用在办 `night_slot_gate` 思路，但按实测 RSS 分级：XL（>512MB）独占，中型任务限量，轻任务不被无差别串行；`flock` 是排队而非静默跳过，等待超时 rc≠0 fail-loud。
3. 不给交易主服务设硬 OOM 帽。既有 v1 `memory.high` 探针出现极端节流，600M 提案不得未经自然窗验证直接上线。
4. 继续至少 3 个自然日观测，但单进程 >1GB 已是独立整改理由，不必等待并发事故才处理。

## 4. P1：full-context 复用必须先量后改，订单确认异步化排后

### 证据与判断

- `app/data/market_data_router.py:556-577` 没有轮级结果 memo；日 K/1m/技术指标由 `get_full_market_context` 组合生成。Playbook 的 data collector、instruction builder、intraday indicators、entry confirm 等均有独立调用点。
- 已有 D2 轻报价影子当前 `valid=32/p95=9.424bps`，尚未过既定 `≤5bps` 等价门；D3 full-context reuse 仪器仍待裁激活。因此**不能直接切廉价 quote，也不能宣称重复计算节省量已实测**。
- `app/playbook/playbook_service.py:2290-2301,2937-2977` 的成交确认仍是同步轮询；但本轮 400.1s 长尾的主因已明确是 13×30s 配额等待，不是 10s 确认窗。

### 建议

1. 先激活/完成现有 D3 计量（另走用户裁决），再按真实重复次数选择**轮内 EntryContext 透传或 5–10s 有界 memo**，禁止用进程级长 TTL 缓存入场报价。
2. D2 未过等价门前保留现路径；若切换，报价 age、spread、mid、昨收和 fallback source 必须逐项对齐。
3. 额度治理完成并重新测量后，若仍有 `N×10s` 显著尾延，再把成交确认改持久化状态机/后台 reconcile；保留 order id 先持久化、未知态锁定、部分成交撤余和迟成交回灌语义。
4. 非 RTH 相位闸已在 DB/预算之前返回（`auto_execute_flow.py:421-444`；日志未见后续预算调用），此项不是空耗，不重复改。

## 5. P1：异常重试与日志应按状态变化，不按 10s 心跳复制

- `logs/ftseek_us.log-20261212` 中同一 `exit_position_ownership_conflict` 曾重复 **1,392 次**，中位间隔约 **10.069s**，持续近 4 小时并带堆栈；同期 `unsettled exits states={'HELD':1}` 为 1,394 行。
- UBER/REAL 路由修复已部署；16:13 后最新休市进程未见同类错误，但这不构成 RTH 自然窗根治证明。

建议保留首发生、状态变化、周期汇总和恢复日志，完整堆栈首条保留；对确定相同的 intent+reason 做有界退避/抑制，同时累计失败计数供 watchdog，不能静默吞错或降低正常退出监控频率。下一段 RTH 先验证现有修复，再加通用防日志风暴契约。

## 6. P2：核心函数需要按职责解耦，不再只做行数搬迁

静态 AST 实测：

- `app/playbook/pipeline_parts/auto_execute_flow.py:365` `run_playbook_auto_execute`：约 **2,179 行、363 个分支结构、14 个 return**。
- `app/playbook/pipeline_parts/exit_monitor_flow.py:38` `monitor_playbook_exits`：约 **1,262 行、221 个分支结构**。
- `app/pipeline/order_executor.py:4674` `_close_position`：约 **1,203 行**。
- `app/playbook/playbook_service.py:1742` `_execute_via_dual_broker_inner`：约 **1,090 行、31 个 return**。

建议以现有 phase 为边界逐步提取纯函数：preflight、轮级上下文装配、候选过滤、 sizing、submit、confirm/book、reconcile；用显式 typed context 传轮级 quote/position/regime/DB 连接，减少隐式全局单例和重复取数。每次只抽一个阶段，冻结输入做返回/skip/DB 副作用对拍；不要为行数棘轮继续跨文件搬函数而保留同一个巨型流程。

## 7. P2：配置与运维噪声做 SSOT 收敛

- `config/unified_config.yaml:2461` `scheduler.min_signal_strength=60` 与 `:2840` `strategies.defaults.min_strength=60`，实际生效键为 `risk.pre_trade.min_effective_strength_floor=50`；`app/core/scheduler_core.py:1424-1438` 每次启动都告警旧键分歧。
- 配置共 3,829 行，其中约 1,278 行为注释，大量历史裁决与当前键混放。
- `FUTU_TRADE_ENV` 已明确废弃但仍出现在环境/示例，启动重复告警；Hermes Worker 预检失败也有每次启动的固定降级路径。

建议先区分“生产死键”与“sandbox override 仍读取的兼容键”，不要直接一把删除；把生产调参入口收敛到生效键，历史说明移回对应 DEB/RFC，废弃 env 从示例和活跃环境清理（六面/隐性 config 消费面核查后）。目标不是减少 YAML 解析耗时，而是防止操作员改错旋钮并降低重启噪声。

## 8. 调度、LLM 与存储的附加实证发现

### 8.1 settler 的 GB 级内存有明确全量驻留来源

`scripts/settle_extended_hours.py:75-90` 整读两份输入影子并返回全部 dict，`:119-130` 再整读已结算键，`:578-599` 第三次整读结算文件并保留全部历史聚合对象。当前输入分别 88.39MB/51,913 行、55.67MB/40,892 行，结算文件 44.60MB/91,147 行：按代码路径单轮至少约 **233.3MB 文本读取、275,099 次 JSON 解析**（结算文件被读两次），还不含同对象的多份派生聚合。最新报告 `newly_settled=1117/total_settled=91100`，说明大量历史对象不是本轮新增工作。

建议改为流式单次读取、持久化已结算键和增量聚合；历史明细需要保留在 JSONL，但不需要为日报全部驻留内存。同一冻结输入副本比较 wall/RSS 和产物逐字段一致，目标先消除 GB 级峰值，再讨论并发数。

### 8.2 system cron 与 Hermes 的“并行期”仍是双执行器

- `error_alert.py`：system cron 与 Hermes 各有 4 个时间窗，合计 **136 次/交易日**，而单侧实际需要 68 次。两侧都扫描活跃日志和轮转档；按当前扫描面估算，重复侧每天多读数百 MB 并多启动 68 个解释器。
- `insider_signal_monitor.py`：system cron 与 Hermes `内部人信号日报` 都在工作日 21:00 调同一脚本。
- 周六 `exit_scorecard.py`/`direction_hit_scorecard.py`：system cron 06:20/06:22 后，Hermes `weekly_scorecard_carrier` 06:25 再跑。

建议以 Hermes execution receipt 验证覆盖后退役 system 侧重复执行，但保留**独立轻量活性检查**，不能让 Hermes 全挂时自检同死。产物/推送逐时点对拍，不做“靠 PushHub 去重就允许双跑”；并行期结束必须查仓内 import、cron、systemd、Hermes prompt、git hooks、动态派发与注册表消费面。

### 8.3 LLM 预算报告频率与成本归因不完整

- `scripts/daily_llm_token_report.py:85-93` 已把 DA 直连 checkpoint 纳入成本，`:412-421` 也实现 70%/100% 阈值；但 crontab 只有**周六 06:20** `--push`，注释所称“异常由预算报警兜底”无法当日成立。
- `data/llm_token_daily_2026-12-11.json`：DA 分析师 $3.399、挑战者 $0.228、网关 $0.136，合计约 **$3.763**，超过 $5 上限的 70% 预警线 $3.5；文件实际在 **12-12 06:20** 才生成。金额为仓内单价估算，不是供应商账单。
- 同日分析师输出 603,416 tokens，其中 reasoning 439,602（约 72.8%）；输出费是主成本，继续做 prompt-cache 的收益上限小于减少无效生成/重试。
- 仓外 DA `llm_synth.py:3158-3169` 的挑战者链为 16k-thinking primary → 16k-thinking 独立 fallback → 2k nonthinking；`:3179-3183` 只保留原发 error/finish/raw_tail，未保留 `:149-155` 已带回的失败 `_usage`，因此失败尝试的已付 token 没进 checkpoint，预算仍会低报。

建议先保存**所有失败尝试 usage**并纳入日报，再在每次 DA 批次完成后跑阈值检查，低于 70% 静默、越线经 PushHub 推送；不自动硬停、不静默降思考。JSONDecodeError/length 是否直接走 nonthinking 修复档，须用真实失败现场比较 JSON 合格率、方向一致率和总 token 后另裁。

低优先级：`penetration` 周频 LLM 连续三次空假设（每次约 $0.0049），可保留确定性采集，仅对同输入空结果做跳过；金额小，不占前列。

### 8.4 已结案 replay 与 pretty JSON 日志仍在每日消耗

- `scripts/capital_flow_daily_aggregate.py:45-60` 每日顺序解析 `data/futu_capital_flow.jsonl`（当前 **116.79MB/529,213 行**），`:81-96` 全量读改日聚合；`:117-123` 因已有 87 天而每天触发 replay。最新 `capital_flow_replay_verdict.json` 为 `all_gates_pass=false`，注册表判据已 KILLED，`intraday_reentry.enabled=false`。
- **原始资金流采集不能停**（另有活跃消费方）；可停的是无现役交易消费的每日重复 replay，改显式评估日/输入变化触发，日聚合改尾部增量+原子更新。
- `cf_pullback_limit_replay` 每个工作日连续跑两次，完整 pretty summary 打 stdout，近期单档约 5 万行；建议完整报告写 JSON，日志只留 receipt/异常。

### 8.5 SQLite 是空间高水位与索引不匹配，不是无界泄漏

`event_stream.db` 当前 768,180,224 bytes，`freelist/page_count≈78.5%`，主要是清理后待复用页；备份 strip+VACUUM 后约 87MB，不能据此宣称持续泄漏。

只读 EXPLAIN 证实：`scripts/event_stream_retention.py:56-75` 按 `raw_events.fetched_at` 清理但无对应索引，走 SCAN；`app/event_stream/store.py:251-256` 按 `canonical_events.first_seen_at` 过滤却 `ORDER BY rowid DESC`，也走 SCAN，改成与现有 `idx_canonical_events_first_seen` 一致的排序可走 SEARCH。建议先记录实际查询时延，再为 retention 建 `raw_events(fetched_at)`；canonical 查询若要改排序，须明确 first_seen 与 rowid tie-break 的输出契约。VACUUM 保持低峰按 freelist 阈值，不做盘中紧急收缩。

## 9. 明确不建议做的事

1. 不整体 gate `scan_loop`，不删除遗留/手动仓退出与对账设施；主线扫描本体已静默，RTH 早退已有效。
2. 不通过拉长退出间隔、放松报价新鲜度、吞异常或降低数据质量门来换性能。
3. 不在 D2/D3 未过等价门前切换 quote/full-context 来源，不与额度治理同窗叠加。
4. 不给交易主进程设置可能 OOM-kill 的硬内存帽，不把 VmSize 当 RSS 泄漏，不优先调 GC 参数。
5. 不先重写异步下单；先消灭已证实的 400s 配额串行放大，再重新测量。
6. 不把 facade 行数下降当作核心流程已经解耦。

## 10. 推荐实施批次与总验收

| 批次 | 内容 | 核心验收 |
|---|---|---|
| A | 账户级历史 K 配额共享状态 + single-flight 恢复 | 同响应决策/fallback 等价；不再 N×30s；数据 freshness 不撒谎 |
| B | settler 内存归因与有界化，XL 任务排队 | 06:28–06:46 宿主 available/服务 swap 改善；产物逐字段一致 |
| C | 日 K v2 分片/索引 side-by-side | 全量 bar 等价、并发/崩溃契约、增量解析 bytes 与 GC pause 下降 |
| D | D3 复用测量后再做轮级 ctx；必要时订单确认状态机 | 报价与 skip/成交簿记等价；RTH 尾延改善 |
| E | 核心阶段提取与配置 SSOT 清理 | 副作用对拍、全棘轮/根锚点/生产隔离、启动冒烟 8/8 |
| F | cron 单执行器、LLM 失败 usage 全记账与每日阈值检查、已结案 replay 停重复跑 | 产物/推送不多不少；成本覆盖失败尝试；原始采集与活跃消费不断料 |

所有 app 变更独立开关、独立回滚、重启后启动冒烟；影子/前瞻只改测量与工程性能，不借本审计修改交易门、阈值、仓位或 REAL 授权。

## 11. 本轮验证与未验证

- 已做：代码静态核对、近期日志事件/间隔/耗时统计、只读资源与 systemd 检查、当前日 K 文件隔离解析基准。
- 未做：全量 pytest、RTH 压测、生产脚本重跑、任何 DB/API 写操作。
- 最新服务在 16:13 后休市日志未见 ERROR/CRITICAL/ownership conflict，但不能据此宣称交易时段全部正常。

## 12. 第二轮独立复核（Codex，2026-12-12，只读证伪式）

> 角色：辩论方（宪章 §一.2，禁止确认式复核）。下列数字全部独立重跑，不引用作者读数；复核写回本 DEB，不改写 §0–§11 原文。
> 边界：零 code/config/env/cron/DB 改动、零重启、零行情/交易 API 写；仅新增本节与 handoff 一条。未跑全量 pytest、未做 RTH 自然窗。

### 12.1 独立重跑：核心证据成立

| 审计断言 | 独立重跑结果 | 锚点/命令 |
|---|---|---|
| auto_execute 400.1s、13×~30s 配额等待 | **命中**。`logs/ftseek_us.log-20261212:11596` 400.1s；17 次计时等待合计 469.1s（7×30.1+4×30.0+2×29.7+28+26+17+8），其中 13 次 ≥26s | `grep "才拿到窗口槽位" …` |
| 账户级额度耗尽无跨 symbol/跨实例冷却 | **命中**。`_wait_kline_quota`(:1592) 60/30s 与 symbol 冷却均为实例内状态；quota 错误(:2159-2164)仅 WARNING+降级；`_daily_kline_nodata_*` 是单 symbol strikes≥3→5min，挡不住新 symbol 首次等待。共享模块 `app/data/kline_error_policy.py` 只做文本分类、**无状态** | 代码核对 |
| entry-data 与执行循环重复探测 | **命中**。NVDA：`playbook-entry-data` 22:45:01 已报 quota；`PlaybookEntryExecutionLoop` 22:45:31 再等 29.7s 后重报同错 | log:11178/11184-11186 |
| 日 K 28MB 整份读改写 + 热加载 | **命中**。文件 28,063,163B；`_daily_disk_load`(:1681) mtime 变即整份 `json.load`；`_daily_disk_save`(:1729) flock 内整份读—合并—重写；router 预热(:1471)同路径。两份日志 22 次 loaded>0 热加载（12+10）≈617MB | 代码+`grep -c 热加载` |
| GC 12.681s / 3.014s | **命中**。log-20261212:10875 gen1 collected=0 RSS286MB VmSwap131MB，随后"热加载4只"；当前 log:797 同型 3014ms | grep |
| 隔离解析基准 | **同量级**。本轮 read+json.load wall **0.722s**、进程峰值 RSS **159,984kB**、symbols=**806**（作者 0.773s/184MB/805；文件 07:57 又增 1 symbol） | `/usr/bin/time -v … json.load` |
| settler 1.10GB / available 507MB / swap +64MB | **命中**。observer:10 06:30:32 available 507MB、settle_extended_hours RSS 1,123,436kB、服务 VmSwap 252,236→316,860；:26 breakeven 571,092kB；宿主 3563MB | jsonl 逐行 |
| settler 三整读 ≈233.3MB / 275,099 次解析 | **命中**。`_load_rows`(:75) read_text 两源 + `_already_settled`(:119) 整读 + main(:578-599) 再整读聚合；输入 88.39MB/51,913 + 55.67MB/40,892 + 44.60MB/91,147（结算文件读两次） | 代码+`wc -l` |
| D2 valid=32 / p95=9.424bps、D3 未激活 | **命中**。shadow jsonl 32 行全 OK，p95(|diff_bps|)=9.424；`.env.us` 无 `FULL_CONTEXT_REUSE_SHADOW` | 重算 |
| 订单确认 10s 窗、非 RTH 相位闸在 DB/预算前 | **命中**。config:1330 `entry_confirm_max_wait_s: 10`；auto_execute_flow:421-444 相位闸先返回 | 代码 |
| ownership conflict 日志风暴 | **基本命中，计数勘误**。WARNING 实为 **1,389** 行（作者 1,392），中位间隔 **10.069s**、持续 **3.89h**、同一 intent；`unsettled exits` 1,394 行 | 重算 |
| 巨型函数 AST | **命中**。2,179 / 1,262 / 1,203 / 1,090 行；return 14 / 31。分支数差异仅统计口径（本轮含 BoolOp/IfExp/With），非实质 | ast 重跑 |
| 配置死键分歧 | **命中**。yaml:2461=60、:2840=60、生效 :2381 floor=50；scheduler_core:1424-1438 启动告警 | grep |
| cron/Hermes 双执行器 | **命中**。error_alert system 4 窗×4/h=68/交易日 + Hermes 4 个 */15 窗=68 ⇒136；insider 21:00 双侧；周六 scorecard 06:20/06:22 + Hermes 06:25 | crontab+jobs.json |
| LLM 预算仅周六、$3.763 越 70% 线次日才出报 | **命中**。crontab:135 仅周六 06:20 --push；报告 12-12 06:20 生成；cost 3.399+0.228+0.136=**3.763**>3.5；cap5.0/warn0.7。app 内仅 feature_flags 读 per-feature 帽，**无每日预算告警路径** | 重算 |
| reasoning 439,602/603,416≈72.8% | **命中，但出处须注明**。数字来自 26 份 checkpoint `_usage`，**日报 JSON 本身不含 reasoning 拆分**（遥测缺口） | checkpoint 重算 |
| 挑战者失败 usage 漏记 | **命中且更重**。`_call_llm` 失败信封带回 `_usage`(:149-155)，但回落成功只留 error/finish/raw(:3179-3183)、**全失败 `return None` 连 `_first_err._usage` 也丢**。另：链实为 **4 档**（含 self_debate 2k），作者漏第 4 档 | llm_synth 核对 |
| capital_flow 每日 replay / KILLED / 采集不可停 | **命中，阈值勘误**。116.79MB/529,213；`verdict.all_gates_pass=False`；`intraday_reentry.enabled=false`(yaml:2059)；原料有活跃消费方(yaml:3796/注册表注)。触发阈值 **TARGET_DAYS=30**（87 是当前累计天数，非阈值） | 代码+json |
| cf_pullback 双跑 / pretty 5 万行 | **命中**。crontab:247 同日两跑；log 51,054 行/1.875MB | wc |
| SQLite 高水位+索引不匹配 | **命中**。768,180,224B、freelist **78.3%**（作者≈78.5%，文件略增）；retention 按 fetched_at 无索引→SCAN；canonical `ORDER BY rowid DESC` 弃用 idx_first_seen→SCAN | 只读 PRAGMA/EXPLAIN |

**结论：三项 P0 结构性放大的核心证据无法证伪，予以确认。** 以下为本轮攻击点与修正。

### 12.2 攻击点与修正

**A1（主要）P0-1 不是纯性能修复——它改变入场行为，且 §1 验收门自相矛盾。**
同一 400.1s 轮次里，~30s 配额等待直接把报价拖过 30s 新鲜度门，产生 **6 笔 `报价过龄(age>30000ms)→本轮不起价`**（NVDA/COIN/TSLA/CAT/MSFT/UNH，log:11188/11226/11517/11526/11554/11594）。即等待不仅烧时间，还**压制了本应入场的信号**。因此：
- 消除等待后，这些报价将保持新鲜 → 入场尝试数上升 → **信号分布改变**。§1「决策/skip reason 与旧路径一致，仅等待减少」在**活体 RTH 不可能成立**；冻结响应对拍必须**同时冻结时钟**（或固定 quote age）才能谈等价。
- 该项须按**行为变更**走影子先行＋一次一变量＋用户裁决，不能以"性能优化"名义夹带。RTH 复测除"不再 N×30s"外，必须**显式测量并申报入场尝试/成交增量**。
- 设计教训：数据层等待受入场报价龄预算（30s）硬约束；任何 ≥30s 的取数等待都会把"性能问题"转成"交易行为变更"。可复用先例：router SPY 日 K 已用 `_acquire_daily_kline_quota(..., max_wait=0.0)`（market_data_router:1294，"入场链绝不等待30s窗口"）。账户级 breaker 仍是更优结构解（同时止住对已耗尽额度的徒劳 SDK 请求），但入场链非阻塞化是更小的止血选项，二者都改变时序/数据源混合，均非行为中性。

**A2（边界）P0-1 须点名与在办项的正交关系，避免双机制竞态。**
审计只提"provider 写调度/容量租约"，未点名：①**RFC-226 r1**（冷票日 K 分流影子，DEB-20261209 §19.5，仍待裁）解决的是**结构性额度饥饿的分配**；本项解决的是**额度已耗尽后的徒劳等待**——正交互补，不可捆绑同窗，也不可用本项替代 RFC-226。②已部署的 **A 批首子步**（共享错误策略+活跃 cohort 优先，scripts 侧）与本项（provider 侧账户级状态）分层不同，实施须扩展 `kline_error_policy.py` 共享模块而非另造平行层（宪章/熔断分层地图）。③账户额度跨进程共享（港仓/其它 OpenD 客户端），进程内 breaker 只能消本进程 N×30s，冷却后 single-flight 探测仍可能撞外部耗尽——审计已含此意，此处显式化。

**A3（P0-2 归因与安全含义）GC 12.7s 是 swap 放大，且属安全相邻问题。**
gen1 collected=0 + VmSwap=131MB 表明 12.7s 主要是**换页放大的 GC 遍历**，非纯解析（隔离仅 0.72s）；审计已注明，确认。但须升级一点：该停顿**独占 GIL 12.7s，期间退出监控/心跳全静默**——这是安全相邻风险，不只是吞吐。另补两点：①冷启动全量水合（805/806 symbols）在**每次重启**都发生（今日 5 次重启各整读一遍），v2 须同时约束冷启动成本，不能只优化热加载；②更便宜的中间选项：写侧在既有 flock 内原子发布 **delta sidecar**（写者本就知道本轮更新了哪些 symbol），读者两次全量水合之间只解析 delta，崩溃/多写者一致性仍靠 manifest/hash 契约——比完整 v2 分片爆炸半径小，可作 side-by-side 的第一子步，但 end-state 仍是审计的分片/索引方案。

**A4（小勘误集合，均不影响主结论）**：ownership conflict WARNING=1,389（非 1,392）；capital_flow 触发阈值 TARGET_DAYS=30（87 为累计）；挑战者链 4 档（漏 self_debate）；全失败路径连 `_first_err._usage` 也丢（比描述更重）；日报缺 reasoning 拆分（72.8% 须挖 checkpoint，建议补进日报）；当前 symbols=806、freelist=78.3%（文件较审计时略增）。

**A5（cron 去重的治理约束）**：error_alert 的 system 侧是 **Hermes 全挂时的最后告警人**，退役它必须保留**真正独立于 Hermes 的轻量告警/活性路径**（审计已提，此处升为硬约束）；且本项与 **A1 方向（迁出 vs 并入 Hermes，B 区待裁）**重叠，不得借本审计自动执行。任何退役须过 **six-surface-zero-ref**（仓内 import/crontab/systemd/Hermes prompt/.git/hooks/动态派发）＋Hermes execution receipt 逐时点对拍。error_alert 扫描面=活跃 *.log（尾 2MB）+**当日**轮转档（非全历史），"数百 MB/日"为与该面一致的估算，确认非全量历史重读。

### 12.3 建议（排序与边界）

1. **同意 A→B→C 大序**，但 A 须按 A1 重新定性为行为变更、修订验收门（冻结时钟对拍＋RTH 入场增量显式申报），并与 RFC-226 正交分窗。
2. **B（settler 流式化/有界化）可先行**：scripts-only、低风险、不依赖 C 的 v2 设计；先消除单进程 >1GB，再谈并发闸。P5 内存帽/并发闸仍属 B 区待裁，不自动上线（v1 memory.high 极端节流先例在档）。
3. **C 同意 side-by-side v2**，补 delta-sidecar 中间子步与冷启动成本约束；与 provider 写调度统一/容量租约共用单写方。
4. **D2/D3、P5、A1、RFC-226 全部映射回 B 区待裁**，本审计不构成激活授权；D2 未过 ≤5bps 等价门前不切廉价 quote（当前 p95=9.424 确认未过）。
5. **日志风暴**：下一 RTH 先验 UBER/REAL 修复自然窗，再加通用防风暴契约（首条+状态变化+周期汇总+恢复，完整堆栈首条保留，失败计数供 watchdog）。
6. **LLM**：失败尝试 usage 全记账（含全失败路径）＋每日批次后阈值检查（PushHub、无料不推、不硬停/不静默降思考）＋日报补 reasoning 占比；JSONDecodeError/length 是否走 nonthinking 修复档须真实失败现场另裁。
7. **同意 §9 明确不做清单**，尤其不整体 gate scan_loop、不放松新鲜度/吞异常换性能、不以 facade 行数下降冒充解耦。

### 12.4 本轮验证与未验证

- 已做：上表全部独立重跑（日志统计/代码核对/只读 PRAGMA+EXPLAIN/隔离解析基准/checkpoint 与 shadow 重算/crontab+Hermes jobs.json 核对）。
- 未做：全量 pytest、RTH 自然窗、任何生产脚本重跑、任何 DB/API/config/cron/env 写、重启。
- 裁决建议：审计主体**确认成立**；P0-1 验收门与行为变更定性**须修订后方可进入实施裁决**；其余为边界/勘误级修正。实施仍另批、一次一变量、影子先行。

## 13. 首批落地实施记录（2026-12-12，用户「核查确认无误后执行落地修复」）

### 13.1 实施边界

按 §12.3 执行：settler、LLM 成本链、replay/日志和 retention 索引先落地；账户级日 K 冷却按 A1 行为变更单独部署并重启。未动 cron/Hermes 退役、D2/D3、P5、A1 载体迁移、RFC-226、异步下单、核心巨型函数重构；日 K delta-sidecar/v2 不与本批额度时序变更同窗激活。

### 13.2 settler 流式化（已生效，scripts-only）

- `scripts/settle_extended_hours.py`：输入影子、已结算键和结算台账改流式迭代；行级/持仓级聚合同一轮更新，不再保留全部历史 dict 与逐指标列表。旧 `_load_rows` 保留兼容，主流程不再使用。
- 冻结真实输入基线：91,100 条有效结算，ledger、ledger_by_position、total_settled、B21/B22 全部逐值一致。
- 性能：聚合基线 **13.68s / RSS 1,104,744kB** → 流式 **4.24s / RSS 53,916kB**（约 −95%）；完整 `main --dry` 不触网不写文件，RSS **117,044kB**。
- 新增 `tests/test_settle_extended_hours_streaming.py`，相关 **45 passed**。下一次 cron 自然使用新代码，无交易进程重启需求。

### 13.3 LLM 全成本与 DA 收尾预算检查（已部署，下一 DA 自然窗验证）

- 活体 `llm_synth.py`：挑战者每次真实调用记录 tier/model/success/finish_reason/usage/error；成功档写入 `_debate.challenger_attempts`，全失败也在原分析对象保留 `_challenger_attempts`，不再只记最终成功一侧。模型顺序、prompt、思考预算不变。
- `daily_llm_token_report.py`：兼容新 attempts 与旧 challenger_usage，不重复计费；补分析师/挑战者 reasoning tokens、失败尝试数；新增 `--alert-only`，70%/100% 阈值和缺价才经 PushHub，低于阈值静默，同日同状态去重，不硬停。
- `ops/hermes/da_main_carrier.py`：DA 成功/失败/timeout finalize 的统一收尾后执行预算检查，失败不改变原返回码；仓内与 `/root/.hermes/scripts/da_main_carrier.py` 已 cmp 一致。
- 真实 12-11 checkpoint 重放：分析师成本 3.39899986、挑战者 0.227910068 不变；reasoning=439,602，合计 $3.763165092 → `warn`；dry 未推送、未写告警状态。
- 相关 **136 passed**。回滚备份：`llm_synth.py.bak-20261212-llm-budget`、`da_main_carrier.py.bak-20261212-llm-budget`。

### 13.4 replay、日志和 retention 索引（已生效）

- `capital_flow_daily_aggregate.py`：在既有逐行读取时同步计算原始输入 SHA-256；同内容且上次 rc=0 才跳过 replay，输入变化重跑，失败不写完成态，显式无参手工调用保持原行为。首次自然 tick 尚无状态，会正式重跑一次，之后按内容去重。原始采集与日聚合未停。
- `cf_pullback_limit_replay.py`：默认只输出一行 receipt，完整 summary/逐行明细由 `--verbose` 保留；JSON 产物与回放逻辑不变。
- `event_stream_retention.py`：仅非 dry-run 创建 `idx_raw_events_fetched_at`；生产库已创建同索引，EXPLAIN 从 SCAN 变为 SEARCH。canonical 查询排序未改。
- 相关 **60 passed**。

### 13.5 账户级日 K 冷却（已部署；RTH 行为增量待验）

- `app/data/kline_error_policy.py`：新增按 host+port 共享的日 K 冷却状态，默认 300s，明确 quota 后跨 symbol/provider 直接走原缓存/Router fallback；到期 single-flight 探测，其他调用继续 fallback；非 quota 探测失败短退避 30s，不全体放行；代际防旧请求晚成功误清冷却；`FUTU_DAILY_K_QUOTA_BREAKER=0` 可回滚。
- 接入 `futu_lv3_provider.get_daily_kline` 与 Router SPY 历史 K 路径；分钟 K、实时报价、旧 fake provider 兼容路径不变。未声称解决跨进程外部 OpenD 消费，RFC-226 与 provider 容量租约仍独立。
- 测试覆盖跨实例、16 线程到期仅一个 probe、旧代际、失败退避、kill-switch 和真实 provider 调用；日 K/路由相关分别 **84 passed / 135 passed**。
- 部署：20:18 CST 重启，MainPID **698167**，启动冒烟 **8/8**，AAPL LONG 7 股不变，journal 无 Traceback/ERROR/CRITICAL。休市部署不证明 RTH 效果；下一交易日须同时记录 `quota_breaker_open/fallback/probe`、auto_execute 长尾、报价过龄数、入场尝试与成交增量，不得只报等待减少。

### 13.6 汇总验证与未完成项

- 相关回归、risk、棘轮和生产隔离合跑：**994 passed / 1 failed**。唯一失败为 `test_sim_entry_budget` 的报价 `time.time()-120` 在 225.59s 长套件中自然过期；同用例单独复跑 **1 passed**，未改阈值或测试。
- 语法编译与 `check_undefined_names.py` 通过；最终相关测试和文档 diff-check 见 handoff。
- **未验证**：settler 下一次 cron 自然产物、DA 下一批次预算推送/去重、replay 首次状态落盘、RTH 冷却与入场增量、周六后的自然内存窗；未跑全仓 12k 测试。
- **未实施**：日 K delta-sidecar/v2、P5 并发闸/内存帽、cron/Hermes 退役、D2/D3、A1、RFC-226、异步下单、核心函数重构。
- 本批未 commit/未 push。最后更新：2026-12-12。

## 14. 日 K delta-sidecar 独立批（2026-12-12，用户「如果值得有价值，可以直接优化落地」）

### 14.1 最终设计与兼容边界

新增 `app/data/daily_kline_delta.py` 与 `DailyDiskState` 的 delta lineage 状态：

- **v1 每次仍是完整、最新的权威快照**，仓内直接读 v1 的脚本零兼容变化；本批不宣称写侧全量 I/O 已消除。
- 每次 v1 写后，发布变化 symbol 的原子分片和 parent→child manifest。分片先落盘、manifest 最后发布；崩溃或 legacy 全量写导致 base 不一致时自动回退 v1。
- 跟随 parent 的进程只读变化分片；重启、错过代际、legacy 写或 hash 不符时读完整 v1。冷启动仍需全量水合，未把热加载收益夸大为冷启动收益。
- `DAILY_KLINE_DELTA_SIDECAR=0` 可回到纯 v1 读写，sidecar 文件不参与判定。

### 14.2 契约与真实 806-symbol 对拍

- `tests/test_daily_kline_delta.py`：parent 快进、重启/错过代际全量回退、坏分片不推进 hash 且恢复后重试；既有 v1 多实例合并/并发写/防旧回写继续覆盖。
- 日 K + quota + prewarm 相关：**88 passed**。
- 生产文件 `/tmp` 副本模拟 4 个标的更新：parent 快进只读 **136,320 bytes / 6.9ms**，未整读 28,063,163-byte v1；冷启动与快进全部 bars/fetched_at 完全一致，其他 802 个未变条目逐值一致。
- 棘轮/隔离合跑 **183 passed / 1 failed**：唯一失败为新增 warning 缺 `exc_info=True`（W6）；补齐后该文件与 delta 合跑 **19 passed**，未登记新基线。

### 14.3 生产迁移与部署

- 生产 bootstrap 前后 v1 对象语义相等且字节 hash 同为 `4b258a144c65d0fb899ac77158ee17c3b2c8ec0f2f945c2682d59404ece1abd9`；旧备份 `/tmp/daily_kline_v1.before_delta_20261212.json`。
- 当前 manifest generation=1、56,048 bytes、806 个基线元数据，`current_manifest=True`。启动水合 805 只有效标的，缺 `US.QMCO` 是既有陈旧缓存被 final-bar 拒绝，非 delta 丢数据。
- 最终 MainPID **700996**，启动冒烟 **8/8**，AAPL LONG7 不变，journal 无 Traceback/ERROR/CRITICAL。
- **未验证**：下一次真实跨进程 v1 写入后的 parent 快进、RTH GC/停顿与内存自然窗；未跑全仓 12k 测试。本批未 commit/未 push。最后更新：2026-12-12。

## 15. 第三轮独立复核（Codex，2026-12-12 晚，只读证伪式 · 对 §13–14 落地）

> 角色：辩论方（宪章 §一.2）。用户令「claude code 已经执行了落地，请核查确认是否正常合理完整」。下列数字全部独立重跑/重读，不引用 §13–14 自述；写回本节，不改写 §0–§14 原文。
> 边界：零 code/config/env/cron/DB 写、零重启、零行情/交易 API 写；仅新增本节＋handoff 一条＋现役队列一行（纯 .md）。唯一副作用披露：`daily_llm_token_report.py --date 2026-12-11 --alert-only --dry` 按该脚本**既有**语义重写了当日报告存档 `data/llm_token_daily_2026-12-11.json`（旧代码 --dry 本就落存档，非本批新增行为）；告警状态文件未写（复核后仍不存在）。

### 15.1 总体判决

**正常、合理、基本完整（在 §13–14 自declared 边界内）。** 代码质量经得起逐行攻击；核心凭据独立重跑全部命中；回滚路径齐备；未夹带他人 WIP；生产 DB 仅新增已披露索引。**但完整性有四个缺口须补**：B1 影子先行豁免未获显式裁决、B2 同窗承诺被 §14 打破、B3 fallback 计数在 INFO 级不可测（直接架空 §13.5 的 RTH 验收测量）、B4 RTH 复核未入现役队列（本轮已补接线）。另有 B5–B8 勘误/边界注。

### 15.2 独立重跑：落地凭据核对

| §13–14 断言 | 独立复核结果 | 锚点/命令 |
|---|---|---|
| commit 存在、22 文件 +1697/−221 | **命中**。`cf6701c30`（21:19:21 CST，Co-Authored-By Claude），**未 push**（origin/main..HEAD 仅此一条）；`git status -- app/ scripts/ ops/ tests/` 全净，obsidian_vault 他人 WIP 未被卷入 | git show --stat / status |
| 最终 MainPID 700996、冒烟 8/8 | **命中**。service active since 21:14:43 CST、MainPID=700996；**本轮独立复跑冒烟 8/8 exit=0**（`--wait 0`；`--wait 90` 会因「启动段早于脚本前 120s」新鲜度守卫 exit=2，属防假阳性设计非故障）；journal 自重启 0 Traceback/ERROR/CRITICAL | systemctl / startup_smoke_check.py |
| AAPL LONG7、在途出场 0 | **命中**。trade_records exit_time IS NULL 仅 US.AAPL LONG quantity=7；exit_ledger.db intents=0/legs=0 | 只读 SQL |
| v1 bootstrap hash 不变 | **逐字命中**。28,063,163B、sha256=`4b258a14…ece1abd9`；manifest gen=1、806 元数据、base mtime/sha 双匹配、shard=0 | hashlib/manifest |
| retention 索引 SCAN→SEARCH | **命中（库名勘误见 B8）**。索引在 **event_stream.db**（非 ftseek_us.db）：`idx_raw_events_fetched_at` 实存，EXPLAIN=`SEARCH … USING INDEX` | PRAGMA/EXPLAIN |
| llm_synth 全尝试记账、carrier cmp 一致 | **命中**。活体 vs `.bak-20261212-llm-budget` diff 仅 4 处：`_attempts` 逐档 append（tier/model/success/finish/usage/error）、成功档 `result["_challenger_attempts"]`、**全失败 `initial_analysis["_challenger_attempts"]`**（修 §12 A4「连 _usage 也丢」）、`_debate.challenger_attempts`；4 档含 self_debate；仓内/线上 carrier cmp 逐字节相等；两备份实存 | diff/cmp/ls |
| 12-11 重放 $3.763→warn | **命中**。独立 `--alert-only --dry`：**$3.76/$5.00 (75%)→warn**；告警状态文件未写（复核后仍不存在） | 重跑 |
| 测试 994P/1F、solo 1P | **1F 独立复现**。8 个改动测试文件 **132P**；日K/quota/delta/prewarm/router/settler/LLM/replay/retention/棘轮/隔离大束 **427P/0F**(147s)；risk 束 **414P/1F**(112s)，唯一 F=`test_sim_entry_budget.py::…fail_closed[change3]`；该文件 solo **80P**。**归因勘误见 B6** | pytest 复跑 |
| delta 快进 136,320B/6.9ms | **机制与量级命中**。/tmp 真实 806 副本：bootstrap gen1/changed=0；4 标的更新后快进 **156,878B/4.10ms**（vs 28,063,163B 全量），4 标的 bars/fetched_at 全等、其余条目不动。字节数与作者不同系所选 4 标的不同（shard 大小随 bar 数），非矛盾 | /tmp 副本基准 |
| capital_flow 首 tick 重跑一次、失败不写完成态 | **命中**。`data/capital_flow_replay_state.json` 不存在（首 tick 必重跑）；datetime 已 import；无参手工调用 source_sha256=None 恒跑；rc≠0 不写状态；状态落盘失败→rc=1 显式可见 | 代码+ls |
| 语法/undefined-names | **命中**。check_undefined_names RC=0；10 个改动 .py py_compile 全过 | 重跑 |
| conftest +5 行 | **合理**。autouse fixture 增 `_reset_daily_kline_quota_guards_for_tests()` 前后隔离，与既有 daily-state 隔离同型；**未削弱生产写封** | diff |

### 15.3 代码级攻击（逐行）结果

- **quota guard 状态机**：single-flight（probe_inflight 锁内互斥，16 线程 barrier 测试实存）、代际防旧成功误清（record_quota 递增 generation＋作废旧 probe）、非 quota 探测失败 30s 短退避不全体放行、kill-switch 逐调用读 env——**逻辑成立，未找到可证伪的反例路径**。
- **token 回写覆盖**：`get_daily_kline` 取 token 后所有路径（strikes≥3 等待失败／acquire 失败／请求后含退避重试／except／ret=0 空 data／final-bar 拒绝）均经 `_daily_quota_after` 或 except 回写；Router SPY 同样全覆盖。**正常/Exception 路径无 probe 泄漏**（BaseException 极端例外见 B7）。
- **Router int-ret 疑点排除**：Router 把 `ret`(int) 传 `_daily_quota_after`，provider  wrapper 先翻译 `0→"success"/quota→"quota"/else→"transient"` 再入共享策略，**不存在「0≠success 致成功误判失败」bug**。
- **settler 流式语义**：累加顺序与旧 `sum(list)` 逐位一致（Py3.11 左结合）；B22 桶覆盖全部源行（含窗外/截止日前，与旧 main 末尾扫 rows 同口径）；B21/pos_n 去重键、positive_share、historical_out_of_window、dry 不写 REPORT 均逐字等价；`_load_rows`/`_aggregate` 兼容壳保留。契约测试断言 report 全键。**未找到语义漂移**。
- **delta 崩溃一致性**：shard 先原子落、manifest 最后原子发布；manifest 有效性绑 v1 base mtime——v1 替换后/manifest 发布前崩溃→读者全量 v1；shard 半写→旧 manifest base 失配→全量 v1；并发写者 flock 串行；读者持旧 manifest 遇 shard 被新代覆盖→sha 不符→跳过下轮重试（无脏读）；path traversal 有 `Path(filename).name` 守卫。**设计成立**。
- **LLM 计费不重复**：attempts 列表优先（含成功档），旧 challenger_usage 仅在无 attempts 时回落；失败无 usage 计次不计 token；缺价→incomplete 永远披露成本下限；状态读失败 fail-open 可推、写失败可见不伪报去重；carrier finally 非阻塞不改返回码。**成立**。

### 15.4 攻击点与修正（本轮新增）

**B1（治理·主）影子先行豁免未获显式裁决。** §12 A1 已把 P0-1 定性为行为变更（同轮 6 笔报价过龄系 30s 等待压制入场），要求影子先行＋用户裁。§13.5 以 kill-switch 默认 ON **直接活体部署，无影子窗**。用户「核查确认无误后执行落地修复」是通用落地授权，**不等于对「行为变更豁免影子先行」的显式裁决**。缓解：周六部署（今日零 RTH 影响）、kill-switch＋回滚在档、RTH 入场增量测量已承诺。**建议：请用户显式追认（以首个 RTH 窗为验收窗＋B3 观测补齐），或裁前 `FUTU_DAILY_K_QUOTA_BREAKER=0`＋重启回退。** 本轮不擅自回退。

**B2（治理）§13.1 同窗承诺被 §14 打破。** §13.1 明文「日 K delta-sidecar/v2 不与本批额度时序变更同窗激活」；§14 约 1h 后同日部署 sidecar（用户另批）。**下一 RTH（12-14 周一）两者首次同窗活体**。sidecar 内容对拍等价（hash 双匹配）故严格说非信号分布变量，但一旦 RTH 入场增量异常，breaker（预期行为变更）与 sidecar（潜在数据 bug）归因混淆。**建议二选一：① 预注册归因方案＋活体核对 delta 水合与 v1 逐值一致；② 周一先 `DAILY_KLINE_DELTA_SIDECAR=0` 隔离 breaker 单变量，周二再启。** 归用户裁。

**B3（观测·须 RTH 前补）fallback 计数在 INFO 级不可测。** §13.5 承诺下一交易日记录 `quota_breaker_open/fallback/probe`。但：guard fallback 分支**无日志**（仅内存计数）；provider/Router fallback 日志均 **DEBUG**；`daily_kline_quota_snapshot` **零生产消费方**（仅测试引用）。生产 INFO 级下，账户冷却后除 open 一条 WARNING 外**全程静默**——fallback 笔数无法从日志测得，**A1 验收测量（入场尝试/成交增量须对照 fallback 规模）缺一条腿**。**建议周一 RTH 前补：每轮聚合摘要 INFO（或状态变化＋周期汇总），或把 snapshot 接进既有健康/报表面。** app 侧改动须重启＋冒烟。

**B4（流程·本轮已补）RTH 复核未入现役队列。** §13.5/§14.3 的「下一 RTH 测量」「下一跨进程写入 parent 快进」只在日期流水＋DEB，**未列 handoff 顶部现役队列**——按 handoff 自身规矩「未列入本表不得自动续做」，有被丢弃风险。本轮已在 A 表补一行（纯 .md）。

**B5（文档陈旧）「未 commit」与 cf6701c30 矛盾。** §13.6/§14.3＋handoff 写「本批未 commit/未 push」，但 commit cf6701c30（21:19:21）实存且**包含这些文本**——commit 晚于落档、文本未回写。「未 push」准确。本轮注明 sha；后续批次 commit 后须回写该行。

**B6（勘误）1F 参数归因错误。** §13.6 称失败报价为 `time.time()-120`。实测失败参数是 **change3=`time.time()+100`**（未来报价）：parametrize 在**收集时**求值，套件延迟 >100s 后该「未来」时间戳老化为新鲜→evaluate 不抛→pytest.raises 失败。−120 案（change2）随延迟更陈旧恒抛恒过。结论不变（收集期参数化时间炸弹、solo 绿、未动生产阈值），但机制描述须更正。**建议后续批把时间戳构造移入测试体/fixture**，消除任何 >100s 套件的潜在红。

**B7（健壮性脚注）probe_inflight 无租约。** 探测线程若遭 BaseException（`except Exception` 不接）或 SDK 无限挂起，probe_inflight 永真→永久 fallback（冷却期内无 API 调用故无 quota 错误可重置），须重启才解。概率低（SDK 有超时）；建议后续批加 probe 租约/到期自动作废。另 guard 键为 (str(host),int(port))，`localhost` vs `127.0.0.1` 会分裂守卫（现配置单一 host，脚注）。

**B8（边界注·均已披露或属勘误级）**：
- **库名勘误**：retention 索引在 `event_stream.db`，§13.4「生产库」未点名，易误读为 ftseek_us.db（本轮初次查错库即因此）。
- capital_flow 去重指纹**仅覆盖 FLOW_IN**；replay 另读 SNAP_DB(signal_snapshots)。FLOW_IN 不变而快照补录时 verdict 可能被陈旧跳过（窄；流量每交易日增长）。RFC-226/资本门消费方须知。
- delta publish() **每次写侧仍整读 28MB v1 字节**算 base sha（写侧 I/O 未消除，§14.1 已披露）；孤儿 shard 缓慢累积（上界~标的数），无 GC，housekeeping 脚注。
- 等 fetched_at 内容变更不发布 shard 的理论盲区，经核**正常写者不可达**（ts 逐标的单调，内容变必带新 ts），与 v1 合并语义一致。
- breaker 覆盖面=provider get_daily_kline＋Router SPY；settler 等裸 OpenQuoteContext 脚本与分钟 K **不在内**（已披露）；跨进程外部 OpenD 消费未解（RFC-226 正交，已披露）。健康标的本地 60/30s 窗 30s 等待**保留**（breaker 仅在账户 quota 错误后跳过）——符合审计范围，入场链 max_wait=0 非阻塞化是未选的替代项。

### 15.5 本轮验证与未验证

- **已做**：上表全部独立重跑（冒烟 8/8 exit=0、132P＋427P/0F＋414P/1F＋solo 80P、v1/manifest hash、event_stream.db PRAGMA/EXPLAIN、llm_synth diff＋carrier cmp、12-11 成本 dry 重放、/tmp 806 副本 delta 基准、check_undefined_names RC=0、py_compile、在途/持仓只读 SQL、journal 扫描、conftest/全 22 文件 diff 逐行）。
- **未做**：全仓 12k pytest；settler 91,100 行**真实输入**对拍重跑（须冻结生产副本＋dry，可能触 OpenD 配额，本轮以逐行语义核对＋合成契约测试替代，作者真实对拍凭据在档）；RTH 自然窗（breaker 入场增量、delta 跨进程 parent 快进、GC/内存）；任何生产写/重启/API 写。
- **裁决建议**：落地**确认正常合理**；B1/B2 须用户显式裁决（追认或回退），B3 须周一 RTH 前补观测，B4 已补接线，B5/B6 为文档/勘误级。其余边界均已披露。实施质量不构成回滚理由；治理缺口须裁。

### 15.6 用户裁决追记：B1 显式追认（2026-12-12 晚，纯 .md）

> 用户令「确认B1」＝对 §15.4 B1 的**显式追认**：quota breaker（P0-1）**豁免影子先行、保持默认 ON 活体**，不置 `FUTU_DAILY_K_QUOTA_BREAKER=0` 回退。「通用落地授权 ≠ 行为变更豁免裁」的治理缺口就此闭环。本追记为追加，不改写 §0–§15.5。

- **追认范围仅 B1**。附带条件按 B1 建议原案：①首个 RTH（**12-14 周一**）为验收窗，§13.5 测量口径不变（quota_breaker_open/fallback/probe＋auto_execute 长尾＋报价过龄数＋入场尝试/成交增量，不得只报等待减少）；②**B3 观测须 RTH 前补齐**（fallback 聚合 INFO 或 snapshot 接健康面；app 改动另批＋重启＋冒烟）。
- **不被本追认覆盖**：B2 同窗归因仍待裁（①预注册归因＋活体逐值核对 / ②周一 sidecar=0 隔离，二选一未决）；B3 的实施授权；B5–B8 勘误/脚注。A1 风险申报不变：入场压制解除→入场尝试/成交可能增量，以周一首窗实测为准，异常须申报另裁。
- **追认时现状（只读回读）**：MainPID **700996**、active since 21:14:43 CST；`.env.us` 无 `FUTU_DAILY_K_QUOTA_BREAKER`/`DAILY_KLINE_DELTA_SIDECAR` 两键（缺省＝均 ON）。零 code/config/env/cron/DB 写、零重启、零 API 写。
- **回滚路径不变**：`FUTU_DAILY_K_QUOTA_BREAKER=0`＋`systemctl restart ftseek-us`＋启动冒烟。最后更新：2026-12-12。

## 16. B2① 预注册归因 ＋ B3 观测补齐落地（2026-12-12 晚，用户「按照建议执行」）

> 授权：用户「按照建议执行」＝采纳 §15.6 后两项建议——**B2 选①**（预注册归因＋活体逐值核对，免额外重启）、**B3 现在补**（观测补齐＋重启＋冒烟）。B1 追认（§15.6）不变。本节追加，不改写 §0–§15.6。代码 commit **04687451d**（未 push）。

### 16.1 B3 观测补齐（纯增量，零交易逻辑改动）

- 改动仅 `app/data/kline_error_policy.py`：①guard 增 `episode_fallback_count`/`last_fallback_log_at`（单位＝调用次数，非标的数）；②fallback 分支 episode 首笔立即 INFO、其后 60s 节流聚合（token `quota_breaker_fallback`，带 generation/remaining/episode 与累计 open/fallback/probe）；③probe 起始 INFO 加 token `quota_breaker_probe`；④探测成功 INFO/失败 WARNING 附 episode_fallback 与累计总量；⑤snapshot 增 `episode_fallback_count` 键。open WARNING 既有 token `quota_breaker_open` 不变。
- 边界：零阈值/门/交易逻辑改动；kill-switch 语义不变（=0 时 before 直接 allow、零遥测日志）；provider/Router 逐调用 DEBUG 不变（聚合 INFO 已使 fallback 账户级可测，避免 806 标的刷屏）。日志串零外部消费方（grep 核空），加 token 安全。
- 测试：`tests/test_daily_kline_quota_breaker.py` +3 契约（聚合节流＋episode 总量／新 quota 重置 episode 且首笔不受上轮节流／kill-switch 零遥测）。

### 16.2 B2① 预注册归因方案（读前写死，周一 RTH 数据未产生）

- **预注册时点**：2026-12-12 21:56 CST（首个 RTH＝12-14 周一前）。
- **前提（已活体核）**：sidecar 内容等价——`LIVE_PARITY symbols=806 manifest_symbols=806 gen=1 shards=0 base_sha_match=True value_diff=0 missing=0 → PARITY_OK`。sidecar 属数据读路径不改信号分布；breaker 属入场时序（A1 行为变更已申报）。
- **指标归属**：breaker 专属＝quota_breaker_open/fallback/probe（新 INFO token）＋报价过龄数＋auto_execute 长尾＋入场尝试/成交增量；sidecar 专属＝delta 快进字节/耗时＋parent 水合逐值一致性＋GC/内存。
- **判定树（预注册，周一按此归因，不事后挪门柱）**：
  1. 周一首次跨进程 v1 写入后先跑 §16.4 活体逐值核对。若 value_diff>0 ∨ missing>0 ∨ base sha 失配 ∨ shard hash 失配 → sidecar 完整性破前提 → 立即 `DAILY_KLINE_DELTA_SIDECAR=0`＋重启＋冒烟隔离，breaker 单变量复测。
  2. 逐值一致 ∧ 报价过龄数下降 ∧ 入场尝试/成交增量 → 归因 breaker（预期行为变更），须申报增量幅度，不得只报等待减少。
  3. 入场增量异常 ∧ 报价过龄数不降（机制不符）→ 不预归因，冻结结论另查第三变量。
  4. GC/内存恶化 ∧ delta 快进字节异常 → sidecar 嫌疑，按 1 隔离。
- **验收测量清单（§13.5 口径不变）**：quota_breaker_open/fallback/probe 计数＋auto_execute 长尾＋报价过龄数＋入场尝试/成交增量；delta 跨进程 parent 快进＋GC/内存自然窗。

### 16.3 部署与验证

- **重启前双核**：在途仅 US.AAPL LONG 7、exit_ledger intents/legs 0/0；`git status -- app/ scripts/ ops/` 仅本次 kline_error_policy.py（无他人 WIP）。
- **验证**：quota breaker **9P**（6 旧＋3 新）；相关 15 文件大束 **238P/0F**(23.45s)；check_undefined_names RC=0；py_compile OK。
- **部署**：`systemctl restart ftseek-us` → MainPID **704270**（21:55:42 CST）→ 启动冒烟 **8/8 exit=0**（启动段 21:55:47）→ journal 自重启 **0 Traceback/CRITICAL/ERROR** → AAPL LONG 7 不变。
- **未验证**：周一 RTH 自然窗本体（breaker 入场增量/delta 跨进程快进/GC 内存）；全仓 12k pytest。

### 16.4 活体逐值核对命令（只读，周一跨进程写入后复跑）

```
PYTHONPATH=. ./venv/bin/python - <<'PY'
import json, hashlib
from app.data import daily_kline_delta as d
p = "data/cache/daily_kline_v1.json"
raw = open(p,"rb").read(); v1 = json.loads(raw).get("symbols") or {}
m = d.current_manifest(p); assert m, "manifest invalid/base mismatch"
assert m["base"]["sha256"] == hashlib.sha256(raw).hexdigest(), "base sha mismatch"
entries,_,nbytes = d.read_changed(p, m, {})
merged = dict(v1); merged.update(entries)
diff = [s for s in merged if merged[s] != v1.get(s)]
missing = [s for s in v1 if s not in merged]
print(f"symbols={len(v1)} gen={m['generation']} shards={len(entries)} bytes={nbytes} diff={len(diff)} missing={len(missing)}")
print("PARITY_OK" if not diff and not missing else "PARITY_FAIL")
PY
```

- **回滚**：B3 观测＝git revert 04687451d＋重启（纯日志无行为）；breaker＝`FUTU_DAILY_K_QUOTA_BREAKER=0`＋重启＋冒烟；sidecar＝`DAILY_KLINE_DELTA_SIDECAR=0`＋重启＋冒烟。
- **B5 注**：本批代码 commit **04687451d**（未 push）；cf6701c30 仍未 push。最后更新：2026-12-12。

## 17. 12-15 完整 RTH 终验（勘误＋预注册判定树读数）

> 本节更新 §16.3「周一 RTH 自然窗未验证」状态；**不改写 §16.2 预注册判据**。验收窗＝CST 2026-12-14 22:30:00 → 2026-12-15 05:00:00（ET 12-14 完整 RTH）。证据日志：`/tmp/full_rth_acceptance_20261215.log`、`/tmp/final_review_evidence_20261215.log`。

### 17.1 实测读数

| 指标 | 读数 | 边界 |
|---|---:|---|
| quota_breaker_open / fallback / probe | **43 / 55 / 43** | 结构性饥饿仍在，不能写成额度已恢复 |
| 恢复探测成功 / 显式恢复探测失败 | **9 / 0** | 9 次成功解除冷却；但同窗仍 43 open/55 fallback。`outcome="quota"` 会重开 breaker 并记 `quota_breaker_open`，不记「恢复探测失败」，故显式失败 0 ≠ 所有探测均成功 |
| auto_execute | n=9，[13.4, 6.9, 13.9, 18.9, 13.2, 5.6, 13.5, 34.7, 13.4]；min 5.6 / p50 13.4 / max 34.7s；**≥400s=0** | 前窗 12-11 独立复测 n=3、max 400.1s；长尾消除支持，但非受控 A/B |
| 报价过龄 | **7**，全 US.HWM，均 skip-retry | 前窗 12-11 独立复测 **6**；**未下降**，不得宣称预注册「报价过龄数下降」分支成立 |
| PLAYBOOK_SIM 入场 | 12-09=13 / 12-10=6 / 12-11=3 / **12-14=15** | 跨日差值非受控增量；15 相对 12-09 的 13 不构成异常增量证据 |
| GC WARNING | **2**：22:45:06 1139ms gen0；23:01:21 **10038ms gen1** | P5 内存帽未裁；不得把 10s 直接归因 sidecar 或宣称历史 GC 问题已消除 |
| sidecar parity | **PARITY_OK** symbols=812 gen=7 shards=60 bytes=2297970 diff=0 missing=0 | 完整性前提成立，无需隔离 |
| delta 自然样本 | 06:26 gen4 bytes=36274；06:32 gen5 bytes=42275；19:58:22 启动水合 811 只 | 盘后/启动证据；不得过度宣称 RTH parent 快进时延或长期 GC |

### 17.2 预注册判定树适用

- **分支①（完整性破前提→隔离）不触发**：§16.4 活体逐值核对 PARITY_OK，base sha/diff/missing 均通过。
- **分支②（逐值一致 ∧ 报价过龄下降 ∧ 入场增量→归因 breaker）不成立**：报价过龄 7 vs 前窗 6，未下降；不能把跨日入场差值全部归因 breaker。
- **分支③（入场增量异常 ∧ 过龄不降→冻结另查）不轻率触发**：15 笔相对 12-09 的 13 笔不构成异常增量证据；跨日市场/供给差异未控制，结论＝归因不干净、继续观察，而非已证机制不符。
- **分支④（GC/内存恶化 ∧ delta 快进字节异常→sidecar 嫌疑）不成立**：delta 快进字节 36–42KB 属小量，GC 10.038s 不能直接归因 sidecar；P5 内存帽/并发闸仍另裁。

### 17.3 勘误与状态同步

- **B5 陈旧文本作废**：`cf6701c30` / `04687451d` 已在 `origin/main`（12-14 复核 main==origin/main=1708ad116，0/0）；§16.4 末尾「未 push」是历史读数，不再继承。
- **额度探测勘误**：DEB-20261214 §11 初验「额度恢复探测未成功」仅覆盖首 26 分钟；完整 RTH 窗内「恢复探测成功」=9、显式「恢复探测失败」=0。正确表述＝9 次成功解除冷却，但结构性饥饿未根治，不能写成额度已恢复。
- **经济收益未证**：cf 12-14 paired n=2、verdict_eligible=false；EOD GATE_NOT_WORTH；不得以执行尾延下降替代经济裁决。

### 17.4 凭据 / 验证 / 未验证

- **凭据**：本节＋handoff 12-15 条目；代码棘轮整改 `031334fbc`（pipeline 3698≤3700）；当前 MainPID **1024613**（12-15 19:58:04 CST，冒烟 8/8）。
- **验证**：`PYTHONPATH=. ./venv/bin/python -m pytest tests/test_exit_external_close_ack.py tests/test_pipeline_size_ratchet.py tests/test_daily_kline_quota_breaker.py tests/test_daily_kline_delta.py -q` → 35P；§16.4 parity 命令复跑 → PARITY_OK；RTH 日志按时间戳锚定统计（避免 traceback 续行误计）；SQL 一律 `mode=ro`。
- **未验证**：全仓 12k；长期 GC/内存趋势；P5 内存帽；额度结构性饥饿/RFC-226；经济收益；受控 breaker 单变量 A/B。最后更新：2026-12-15。
