# 议题：链路减法清理——重复执行、无效采集、存储膨胀与空转

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

## 背景

用户 2027-01-01 令：「是否还有其他链路功能和模块值得做减法清理 可以提升性能，避免冲突重复等问题的，请充分分析评估检查个优化」。

本 DEB 是只读评估与分批建议，**除 §六已注明的一处兜底修正外，未改任何生产代码、配置、调度或数据**。四路并行取证：代码模块（AST import 图，app 560 + scripts 820 个文件、8299 条 import 边、0 解析错误）、调度面（系统 cron 145 条 + Hermes 27 任务）、影子与存储、运行时性能。基线 HEAD `e964a1f9e`。

## 与既有审计的关系（避免重复立案）

`DEB-20261212-performance-waste-design-audit.md` 的 P0 项中，日 K 配额 breaker、delta 读侧、settler 流式化**已生效**：本轮五个 RTH 日（12/24、12/28–31）日 K 配额等待与入场报价过龄均为 0，Playbook 入场 599 轮耗时 p50/p90 = 0.142/0.31s。**仍未做**：P5 内存帽、日 K 写侧整份 JSON 读写（约 32.9MB）。

以下只列**新增或仍未解决**的项。`shadow_registry` 拆包、多角色复盘条件化、弱配置扫描（F23）、ExitLifecycle 复用（F24）已分别在 `DEB-20261212-simplification-redesign.md`、`DEB-20261213-ftseek-full-chain-capability-governance-audit.md` 立案，本 DEB 不重复展开。

## 一、结论先行

收益最高的不是删代码，而是四类**重复劳动**：

1. **同一件事被执行两次**：实盘对账每日双跑双写；周报两个载体；日 K 两个任务同分钟抢同一账户额度。
2. **已结案或无读者的采集仍在写**：注册表 134 项中 55 项 KILLED，其中至少 6 项文件仍在增长；`exit_staging_shadow.jsonl` 128MB 中约 125MB 是无 `trade_id` 的 11 月 legacy 行。
3. **先干活后查重**：周报每 5 分钟先生成再查回执；regime 每轮重复取数。
4. **无效日志与空转**：正常心跳与取价降级占 WARNING 大头，估计每天可少 600–900 行而不损失异常可见性。

## 二、调度重复与冲突（改动小、收益直接）

| 编号 | 发现 | 证据 | 建议 | 风险 |
|---|---|---|---|---|
| D1 | 实盘对账双执行、双写 | 系统 cron `10 5 * * 2-6 live_reconcile_check.py`（crontab:177）；盘后复盘 runbook:69 又执行同脚本；`data/audit/reconcile_live.jsonl:215-216` 同日 21:01、21:10 两行 | 保留 cron 单独执行，runbook 改为只读产物 | 券商重复查询、漂移双告警 |
| D2 | 周报双载体 | crontab:65 `0 17 * * 0 ic_weekly_report.py`（仅写日志）；weekly runbook:38 同脚本 `--no-push` 后随综合复盘推送。`symbol_performance_report`（cron:60 / runbook:43）同形 | 核产物消费者后撤独立 cron 行 | 低 |
| D3 | 日 K 同分钟撞车 | crontab:262 `35 5 archetype_bars_ensure.py` 与 :441 `35 5 holdings_kline_refresh.py`；`refresh_daily_bars.log:417` 已报 621/300 额度 | 共缓存、串行错峰 | 额度耗尽影响复盘与出场 |
| D4 | DA/UE 同时撞车 + DST 双挂 | Hermes `0 8 * * 1-5 DA main`（ET 08:00）与 cron:107-108 `00 20/21 llm_universe_scan.py scan --da-feed` 同为 ET 08:00；其余 7 组双季对 | ET 单挂、供料提前，双季对归并 | LLM/OpenD 竞争、供料竞态 |
| D5 | 推送旁路与无料也推 | cron:139、306 仍 curl webhook；285、296、306 hub 失败后直连 notifier；`dual_caliber_report.py:354-370` 无新增仍推日报 | 按 AGENT.md 收口 hub + 无料不推 | 外部平仓与故障兜底不可批量迁移 |

## 三、影子与存储（占空间，也占每轮扫描时间）

存储基线：`data/` 4.6G，其中 backups 1.9G、`data/shadow/` 160 个 JSONL 约 243MiB、`replay_bars_1m` 313M、`da_checkpoint` 282M、`event_stream.db` 186M；`/tmp` 下 42 个 ftseek 目录约 446M。

| 编号 | 发现 | 证据 | 建议 |
|---|---|---|---|
| S1 | `exit_staging_shadow.jsonl` 357,732 行中 **352,500 行无 `trade_id`**（主会话已流式复验），11 月 legacy 段约 125MiB；12 月至今仅约 2.3MiB，现行五分钟去重正常 | 首行 2026-11-07、末行 2027-01-01 | legacy 段切出冻结 gzip，热文件只留有效身份段；**结算器全量读取，实验结案前不得截断**，先改读取侧支持分段 |
| S2 | 注册表实载 134 项：OBSERVING 73 / KILLED 55 / GRADUATED 2 / SUPERSEDED 4；KILLED 仍在写的有 eod_depth、universe_expansion、premarket_peer、portfolio_guardrail、pullback_limit、risk_size_tier | 注册表与文件写入时间对照 | 逐项裁停或改只读归档；universe/premarket 是 prompt 原料、pullback 有共享路由遥测，**不能一刀切停** |
| S3 | 活跃但无注册项：`candidate_funnel`、`sizing_delta`、`challenger_claim_checks`、`entry_portfolio_state` | 文件仍在写，注册表无对应项 | 补登记或停写；AGENT.md「在采影子未注册 = 禁止态」 |
| S4 | 同一入场事件被多个 jsonl 各写一份：ARM `inst_id=6128` 同时进 exec_gate、sltp、sizing_delta、risk_size、execution_tca，共有 symbol/direction/entry/size/ATR | 字段对照 | 长期合并为单一执行事件 + facets；短期只做读侧去重 |
| S5 | 数据库无保留策略：`event_stream` canonical 68,784 行无界增长（raw 仅 14 天清理，`scripts/event_stream_retention.py:53`）；`signal_snapshots` 6,955 行自 05-14 起、regime 540 行停于 07-29，decision_id 唯一索引与 `idx_snap_decision` 重复；`llm_audit` 16,685 行无清理 | `app/event_stream/store.py:175`、`app/analysis/signal_ic_tracker.py:225`、`app/llm/features/audit_db.py:85` | 先补保留窗口与索引去重，属低风险减法 |
| S6 | `da_blocked_cf_history` 92 份全量快照；`/tmp` 446M、根目录三份旧 DB 备份约 133M、event_intelligence 两套 smoke 38M | 目录统计 | 改 latest+增量；临时产物核验后归档，**审计证据不批量删** |

## 四、运行时重复与空转

| 编号 | 发现 | 量化 | 建议 |
|---|---|---|---|
| R1 | 周报先生成再查重：`app/core/scheduler_triggers.py:873-875` 生成与格式化在 :878-886 回执/哈希判断之前，主会话已读源码确认 | 每 5 分钟一轮，最高 288 次/日；主日志 25 次投递、6 次冷却 | 把回执+输入版本判断移到生成之前；**保留迟到成交触发的订正版** |
| R2 | regime 每轮双取数：同刻两轮 SPY/VIX，`publish_cache=False` 后主链重算 | 598 轮重复读取，中位 0.103s/轮，合计约 85.9s | 轮内透传 preflight context，删第二次 assess；用同一快照，不改门限 |
| R3 | 无效日志：五日 936 WARNING、0 ERROR；取价降级 588 行、VIX 心跳 187–363 行/日、retired 提示 60–84、无操作对账 129–199 | 状态化/十分钟汇总约少 600–900 行/日 | 正常心跳降 DEBUG；报价告警首发+恢复+周期计数，**不吞报价新鲜度与异常计数** |
| R4 | 内存与 GC：当前进程 RSS 约 51MB 但 Swap 209MB；近窗 GC ≥800ms 13 次、≥5s 6 次、最大 13.519s | P5 内存帽未做；日 K 写侧仍整份读写 | 沿用 12-12 P0 批次，不在本 DEB 重复立项 |
| R5 | 空转任务：health 50/50 通过、reaper 16 轮无异常、EXT 退出与夜盘 50/50 窗外、event-stream 16 次 cadence_skip | 近 50 行日志统计 | 保留交易安全窗；非交易时段降频/静默，DB 完整性改日检 |

## 五、代码层减法（维护收益为主，不要当性能收益）

| 编号 | 发现 | 证据 | 建议 |
|---|---|---|---|
| C1 | 周报投递失败分支 return 之后的不可达块，约 99 行，含 review_loop、Orchestrator 与退役 Task30 | `app/core/scheduler_triggers.py:912` return，`:915-1013` 静态不可达（主会话已读源码确认） | 先确认不是缩进事故；若原意仍需周度增强，先裁功能再删 |
| C2 | 8 个生产零 import 模块共 1,585 行，仅测试引用，无 cron/systemd/Hermes/动态加载引用 | `app/catalyst/postmarket_review.py`(331)、`app/recommendations/price_calibrator.py`(349)、`app/news_v2/processor/llm_classifier.py`(269)、`app/risk/exit_reason_registry.py`(197)、`app/news_v2/processor/event_signal_generator.py`(159)、`app/news_v2/quality/embedding_matcher.py`(158)、`app/utils/symbol_lock_registry.py`(96)、`app/execution/options_selector.py`(26) | 归档并迁移对应测试；price_calibrator 有配置锚需先处理 |
| C3 | 只读 SQLite 样板：活跃代码中 834 个 `sqlite3.connect(`、549 个 `mode=ro`；ET/交易日历与报价龄解析多处重复（如 `trade_guard.py:49-72` 与 `pdt_guard.py:114-128`） | AST 与文本统计 | 只合并离线脚本与工具函数，**不动读写连接与风控语义** |
| C4 | notifier 直连约 20 处待核；`broker_adapter.py:874-901` 在 quote_ctx 缺失时恒返 0 | AST 统计 | 按既有 DEB 逐点处理，保留关键告警兜底 |

**明确不动**：`scan_loop` 整体；`order_executor`/`position_monitor` 的退出、对账与紧急平仓；Playbook 与遗留止损（`atr_stop_engine` / `exit_engine` / `instruction_generator` 是不同职责，不是重复）；UE、HK、ORB 整删（UE 仍供 DA、HK 仍注册手动路由、ORB 按 AGENT.md 保留）；10s 退出快循环与报价新鲜度门；批量迁移通知旁路。

## 六、本批已执行的一处修正

上午合并 ERROR 告警任务后，系统 crontab 四条兜底中三条仍指向已删除的 job ID，按 `job_missing_or_config_unreadable` 每窗多做一次独立全量扫描（`logs/error_alert.log` 20:04 同刻双扫，每次 298 文件）。已将四条 `error_alert_fallback.py` 统一指向存活的 `9a97c815cf6a`，**时间窗不变**；台账 `docs/CONTROL-LOOP-LEDGER.md` 与载体注释同步，线上副本一致，`tests/test_ops_scripts_sync.py` 3 passed。备份 `/tmp/crontab.bak-20270101-error-alert-merge`。下一自然窗需复核无双扫。

## 七、建议批次与验证

| 批次 | 内容 | 前置与验证 |
|---|---|---|
| B1 调度去重（D1–D4） | 每项一次一变量 | 改前 `crontab -l` 备份；改后核对产物行数由 2→1、日 K 额度占用下降、供料时序不晚于 DA |
| B2 存储（S1、S5、S6） | 只动读取侧与保留策略，不删在采数据 | 分段读取后结算结果与改前逐字一致；保留窗口写入 DEB 后再执行 |
| B3 采集裁停（S2、S3） | 逐项过六面零引用 + 注册表状态 | 裁停项须有结案 DEB；prompt 原料与共享遥测除外 |
| B4 运行时（R1、R3） | 纯性能与日志，不改门限 | 周报内容哈希不变、订正版仍能发；告警异常计数不下降 |
| B5 生产代码（R2、C1、C2） | 一次一变量 + 定向测试 + 重启冒烟 | regime 用同一快照前后判读一致；C1 须先裁功能 |

**不做**：不为省行数删历史注释；不把多个止损/风控层强并（`docs/circuit-breaker-map.md` 已裁定 6 层正交，「当日亏损六套权威并存」的合并属人工风险裁决）。

## 八、未验证与证据边界

- 四路数据由子审计产出；主会话亲自复验了：S1 的行数与 `trade_id` 缺失占比、D1/D3 的 crontab 原文、R1 与 C1 的源码、§六的双扫日志。其余数字（性能分布、GC 次数、文件大小、import 图）为子审计结果，未逐项重跑。
- 运行时采样为五个 RTH 日，出场慢轮只有 49 条记录，分布不全；子审计期间服务有重启，GC 与 Swap 的因果关系未证。
- D4 的 7 组 DST 双季对、D5 各推送行的实际投递效果未逐条核。
- 本 DEB 不构成任何生产变更授权；B1–B5 须逐项裁决后执行。

## B2 读取侧与保留能力实施记录（2027-01-01）

> 用户裁「按建议执行落地」后实施；仅代码、测试与本记录，主会话另行决定部署及生产数据操作。

- **S5 canonical**：复用 `scripts/event_stream_retention.py::clean` 与既有 cron 入口，新增默认 **400 天**保留及 `--canonical-days`。400 天覆盖完整年度和跨季审计，且当前最老 canonical 仅始于 2026-10-09，代码激活后也不会立即命中生产行。`UNVERIFIED` 是正常来源置信状态而非待处理状态；库内没有外键或引用登记表，无法证明无未决引用，因此按批准的降级方案只按 `first_seen_at` 删除，NULL 时间戳保留，不伪造状态过滤。raw 14 天、Google 3 天及 dry-run 零写入语义保留。
- **S5 signal_snapshots**：SQLite mode=ro 实测 6,955 行、6,955 个不同非空 `decision_id`，`idx_snap_decision` 与 UNIQUE 自动索引重复，查询计划可只走自动索引。新库建表不再创建冗余索引；既有库迁移仅以注释给出 `DROP INDEX IF EXISTS idx_snap_decision`，未自动执行。
- **S1 exit_staging**：结算器按文件名顺序读取 `archive/exit_staging_shadow_legacy-202611*.jsonl`，再读热文件，保持原 legacy→hot 行序；写侧不变。契约测试对拆分前后原始行序列、跨段同仓解析、intake 与完整结算报告逐键相等。
- **S6**：未触碰既有 `/tmp` 审计凭据或其他历史产物，本批未创建需另行归档的临时产物。
- **验证**：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m pytest tests/test_event_stream_retention.py tests/test_exit_staging_shadow_settle.py tests/test_signal_ic_tracker.py -q -p no:cacheprovider` → **26 passed**；`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m pytest tests/test_ops_scripts_sync.py -q -p no:cacheprovider` → **3 passed**；scoped `git diff --check` 通过。
- **未做**：未重启、未 commit，未运行生产 retention/VACUUM，未 DELETE/UPDATE/DROP 任何生产库对象，未切分、压缩或改写生产 JSONL；既有库冗余索引仍待主会话显式迁移。

## 九、2027-01-01 用户批准批：R1/R3/C1 实施记录

用户 2027-01-01 裁「按建议执行落地」，授权范围仅 §四 R1/R3 与 §五 C1；R2、C2、交易门限、风控判断、报价新鲜度与推送内容语义均不在本批。代码由主会话另批统一部署，本批不重启、不提交。

### 9.1 C1 删除前六面零引用审计

目标仅为 `check_weekly_review` 投递失败 `else` 中无条件 `return` 后的静态不可达语句，不是删除 `review_loop`、`review_orchestrator` 或 `SystemicIssueAnalyzer` 模块。检索字面量：`scheduler_triggers`、`check_weekly_review`、`run_review_loop(report`、`orchestrator.run_weekly`、`SystemicIssueAnalyzer`、`_TASK30_SYSTEMIC_ANALYZER_ENABLED`。

| 调用面 | 实际检查 | 命中与分类 |
|---|---|---|
| 仓内引用 | 全仓 Grep 上述字面量（含 `archive/`、测试、文档、字符串） | 目标定义与其不可达调用；月报可达 `run_review_loop`、Orchestrator 自测及其他模块定义均为非目标；`test_attribution_watch_retirement.py`、`test_push_governance_20261018.py` 是随删除迁移的历史源码头钉子，无其他运行时消费者 |
| crontab | `crontab -l`、`/etc/crontab`、`/etc/cron.d/*`、`docs/references/crontab-loop-baseline.txt` | 上述字面量均 0 命中 |
| systemd | `systemctl cat ftseek-us`、`/etc/systemd/system` | 服务工作目录与 `start.sh` 为宿主信息；目标字面量 0 命中 |
| Hermes prompt | `/root/.hermes/cron/jobs.json` | 目标字面量 0 命中 |
| Git hooks | `.git/hooks` 活跃文件（含非 sample） | 目标字面量 0 命中 |
| 调度/动态字符串 | 全 `app/` 检索 `_load_script_module`、`importlib`、`import_module`、`getattr` 及目标字符串 | `_check_weekly_review` 仅有 `scheduler_core.py` 静态薄封装与 `signal_pipeline.py` 正常入口；动态加载清单无目标块。提前 `return` 后无控制流或字符串分派可达 |

语义核对：该块位于 `_push_review_text` 失败 `else` 内，`return` 后不可达；即使删掉 `return`，原缩进也只会在失败时运行，成功路径同样不会运行。因此无法据此断言原意是“失败也跑”还是“成功应跑”；本批按批准范围只删死代码，不恢复任何周度增强功能。

### 9.2 R1/R3 实现与验证

- **R1**：生成前计算交易主库、WAL/journal 与周内日报文件的存在性/inode/大小/mtime/ctime 指纹。仅进程内已处理同版本，或跨重启成功回执同时含正文哈希与同 `input_version`，才跳过生成；指纹在生成前冻结，生成中发生输入变化会在下轮触发重算。同内容重算只推进输入版本，不刷新 `pushed_at` 或订正计数；冷却、3 次上限、失败重试不变。局限：无关 DB 写入会造成多余重算；指纹异常一律回退旧流程；未来新增非上述输入必须扩展指纹，否则不得启用跳过。
- **C1**：删除失败 `return` 后 101 行不可达块，保留原失败返回；周度 review_loop/Orchestrator/Task30 功能不恢复，语义分歧见 §9.1。
- **R3**：`position_monitor` 相同纯跳过对账仅状态变化打 INFO，实际纳管/清理始终留痕；`market_data_router._log_vix_fetch` 与 `market_regime` 正常 Router VIX 心跳降 DEBUG，失败告警和盘前观测汇总不变；`exit_monitor_flow` 取价降级首发 WARNING、持续每 600 秒 WARNING 汇总、恢复 INFO，本阶段/累计轮数与峰值报价龄保留在函数属性和日志中。报价龄门槛及退出控制流未改。
- **验证**：上述 R1/R3/C1、周报资本曲线/版本推送、退役墓碑、VIX/regime 邻近 16 个测试文件 → **233 passed**；`test_pipeline_size_ratchet.py`、`test_w456_log_hygiene_ratchet.py`、`test_except_pass_ratchet.py` → **21 passed, 1 个既有 DeprecationWarning**；11 个本批 Python 文件 `python3 -m py_compile` 通过；scoped `git diff --check` 通过。
- **额外发现（非本批回归）**：额外运行未纳入本批改动的 `tests/playbook/test_large_move_exit_reachability.py` 时 20 failed/3 passed；夹具顶层异常为 `app.playbook.overnight_gap_budget` 桩缺 `release_optional_partial_on_preclose`，在规则链前返回。已撤销对该测试文件的临时诊断改动，未为追求绿灯修改交易逻辑或桩。
- **边界**：未重启、未提交，未做 R2/C2，未改交易门限、风控判断、报价新鲜度或推送正文。

## 10. 部署回执（主会话，2027-01-01 21:06 CST）

- **B1 调度去重已生效**：D1 盘后 runbook 改为只读 `reconcile_live.jsonl` 末行，cron 单独执行；D2 两条独立周报 cron 行注释保留作回滚，由周日综合复盘统一执行；D4 `--da-feed` 有效行提前至 CST 20:30（ET 07:30），夏令时行未动。备份 `/tmp/crontab.bak-20270101-subtraction-b1`。
- **D3 主会话修正**：执行代理原先把 `archetype_bars_ensure` 挪到 05:50，会破坏「collector 05:15 → ensure → replay 05:47」的依赖；已改为 **05:25**，与 `holdings_kline_refresh` 05:35 错峰 10 分钟，且 holdings→B4 隔夜影子 05:40 的供数链不变。
- **S1 legacy 段已切分**：确认无 `trade_id` 的 352,500 行恰好是文件前缀、其后零缺失后，按行切成 `data/shadow/archive/exit_staging_shadow_legacy-202611.jsonl`（131,015,384 字节）与热文件（2,341,433 字节）；两段拼接的 SHA256 与切前整文件一致，原件备份 `/tmp/exit_staging_shadow.jsonl.bak-20270101-pre-split`。切分前后各跑一次结算，报告**除 `generated_at` 外逐字节一致**（`/tmp/exit_staging_pre_split.json` / `/tmp/exit_staging_post_split.json`）。legacy 段目前未压缩，因为读取侧只支持 `.jsonl`；要再省约 110MiB 需先给读取侧加 gzip 支持。
- **统一部署**：`app/` 六个文件（周报查重、日志状态化、不可达块删除、索引建表去重）与两个脚本随一次重启生效，MainPID **2952622**，启动冒烟 **8/8**，journal 近 3 分钟 error/traceback 计数 0，四个未平仓（AAPL14/ASML1/TSM6/NET2）重启前后一致，无在途出场。
- **测试**：主会话合并复跑本批 10 个测试文件 **97 passed**；`tests/test_ops_scripts_sync.py` 3 passed。子代理报告的 large-move 套件 20F 为既有夹具缺桩，非本批回归，未代改。
- **本批未做**：B3 裁停 KILLED/无注册采集（须逐项裁决，部分喂 prompt 或共享遥测）；R2 regime 双取数（`publish_cache=False` 是刻意的新鲜度语义，需单独取证）；C2 归档 8 个零 import 模块（需迁移测试与配置锚）；D5 推送旁路收口；canonical 400 天保留的**实际 DELETE** 与既有库 `DROP INDEX`（代码已具备能力，生产未执行，且现有数据最早已 2026-10-09，400 天窗内本就不会删）；R4 内存帽沿用 12-12 批次。
- **下一自然窗验证点**：合并 ERROR 告警与四条兜底不再双扫；05:25 ensure→05:47 replay 的 no_bars 不增；周日综合复盘能单独产出两份周报；周报在输入未变时不再每 5 分钟重建，且迟到成交仍能触发订正版。

## 11. C2 归档前六面零引用审计（2027-01-01）

用户明确批准继续执行 C2，归档而非删除，不重启、不提交。检索字面量覆盖 8 个文件的模块路径、文件 stem、公开类/函数名及 `price_calibration` 配置键；目标定义、历史文档和基线快照不计生产消费者。

| 调用面 | 实际检查 | 命中与分类 / 访问结果 |
|---|---|---|
| 仓内引用 | 全仓 Grep 上述字面量，另对 `app/`、`scripts/` 做精确静态 import 检索，并核 `ops/`、`tests/`、`config/`、`app/core/config*`、`archive/` | 7 个候选无生产 import；命中为自身 docstring、仅目标测试、`post_market_audit.py` 的历史注释、`data/{except_stack,debug_swallow}_baseline.json` 历史基线及 DEB/历史文档。`price_calibrator` 另有 `recommendations.price_calibration` 空配置锚和 `test_provider_singleton.py` 源码契约，归档时同步解除。`options_selector` 另有活跃 hook 命中，见下。 |
| crontab | `crontab -l`；Grep `/etc/crontab`、`/etc/cron.d/*`、`docs/references/crontab-loop-baseline.txt` | 全部可读；8 个目标字面量均 0 命中。 |
| systemd | `systemctl cat ftseek-us`；Grep `/etc/systemd/system` | 全部可读；服务仅经工作目录与 `start.sh` 启动，目标字面量 0 命中。 |
| Hermes prompt | Grep `/root/.hermes/cron/jobs.json` | 文件可读；目标字面量 0 命中。 |
| Git hooks | 枚举并 Grep `.git/hooks` 全部活跃文件（非仅 sample） | `options_selector` 命中 `.git/hooks/commit-msg:20` 的 `HIGH_RISK_PATTERNS`，属活跃治理引用，故该模块停止归档；其余 7 个 0 命中。 |
| 调度/动态字符串 | 全仓检索 `_load_script_module`、`importlib`、`import_module`、`spec_from_file_location`、`__import__`、`getattr` 及目标字符串；逐核 `scheduler_core.py:2390` 的 `scripts/<name>.py` 加载清单 | `_load_script_module` 实载清单无目标；动态 import/getattr 与按路径加载均无目标命中。除上述 hook 外，7 个候选六面均无生产消费者。 |

归档测试策略：只测退役实现的用例随源码存入 `archive/retired_modules_20270101/tests/`，不纳入活跃 pytest 收集；同文件中的现役模块测试原样保留。`price_calibration` 空节随 `price_calibrator` 解除，`options_selector` 及其测试、hook 均不动。

### 11.1 执行与验证

- **已归档 7 个**：`postmarket_review`、`price_calibrator`、`llm_classifier`、`exit_reason_registry`、`event_signal_generator`、`embedding_matcher`、`symbol_lock_registry`，均以 `git mv` 保留原目录形态迁入 `archive/retired_modules_20270101/app/`；归档 README 记录原路径、消费者、原因、测试来源与恢复方法。
- **跳过 1 个**：`options_selector` 因 `.git/hooks/commit-msg:20` 活跃治理引用而停止，不删除绕过，不改 hook。
- **测试迁移**：从 7 个混合测试文件抽出 16 个仅测退役实现的用例，保存为归档下 6 个测试文件；现役测试继续覆盖同文件其余模块。`test_provider_singleton.py` 仅移除已归档源码的契约目标。
- **配置锚**：解除 `recommendations.price_calibration`。首轮配置普查另抓出归档后新增的 4 个孤儿叶，故同步移除仅属本批模块的 `catalyst.postmarket`、`llm.features.news_classifier`、`llm_features.news_classifier/news_multilang/news_signal_gen`、`news_relevance.embedding`；现役 `news_relevance.entities/smart_engine` 保留。
- **零引用复核**：`app/`、`scripts/`、`ops/`、`tests/` 无指向 7 个旧模块的 import；全仓 import 字面量仅剩归档测试和归档模块自身 docstring。历史 DEB、分析结果与 `data/*baseline.json` 为历史记录，不改写。
- **验证**：归档前同口径定向/配置基线 **158 passed**；归档后最终定向 14 文件 **142 passed, 1 warning**（减少的 16 个用例已全部归档），`tests/test_ops_scripts_sync.py` 单独 **3 passed**。首轮组合测试曾 **1 failed/141 passed**，失败为上述配置孤儿叶，修复后复跑全绿。25 个本批/归档 Python 文件 `python3 -m py_compile` 通过，`git diff --check` 通过。最终日志 `/tmp/ftseek-c2-archive-tests-20270101.log`；复跑：

  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python -m pytest -q -p no:cacheprovider \
    tests/test_review_exit_day_date_fn.py tests/test_recommendations.py \
    tests/test_provider_singleton.py tests/coordinator/test_llm_features.py \
    tests/coordinator/test_llm_chain_fixes.py tests/regression/test_trade_storage.py \
    tests/coordinator/test_smart_relevance.py tests/coordinator/test_p0_p1_p2_fixes.py \
    tests/test_ops_scripts_sync.py tests/test_config_validate_quick.py \
    tests/test_config_key_census.py tests/test_config_key_reverse_census.py \
    tests/test_config_container.py tests/regression/test_config_governance.py
  ```
- **边界**：未重启、未提交、未跑全仓 pytest；主会话统一部署。工作树中其他 agent 的 RFC-240/隔夜事件资格文件不属于本批，未触碰。

## 11. C2 归档执行与隔夜资格首轮读数（2027-01-01）

- **C2 已归档 7 个模块**（`archive/retired_modules_20270101/`）：postmarket_review、price_calibrator、llm_classifier、exit_reason_registry、event_signal_generator、embedding_matcher、symbol_lock_registry；配置锚 `catalyst.postmarket.*` 与 `llm.news_classifier` 同步移除。`options_selector` **跳过**——活跃 `.git/hooks/commit-msg` 仍引用。16 个专属用例迁入归档，活跃面旧路径 import=0。
- **主会话修正**：归档遗产测试仍按旧路径 import，直接收集会产生 16 个 ModuleNotFoundError；已在 `archive/retired_modules_20270101/tests/conftest.py` 设 `collect_ignore_glob`，默认不收集、保留作复原凭据。活跃相关测试 **68 passed**、配置校验选择器 **1 passed**、ops-sync **3 passed**。
- **部署**：MainPID **2970992**，启动冒烟 **8/8**（含 ConfigValidator），四个未平仓一致，无在途出场。
- **RFC-240 首轮只读分析**：新增 `scripts/overnight_event_eligibility_report.py` 与 9 项契约测试；隔夜池 121 笔/59 ET 日、净 -9270.25、t=-5.01、MDE80 91.40bps，`OVERNIGHT_GAP_STOP` 39 笔全部确认跨夜、净 -10390.31；但事件事前覆盖与 `would_hold_overnight` 可判定率均 **0/121**，判 **INSUFFICIENT**，无经济结论。详见 RFC-240 §9 与下一机械点。
- 未提交 commit。
