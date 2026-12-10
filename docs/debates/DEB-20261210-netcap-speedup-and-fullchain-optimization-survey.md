# DEB-20261210 · 组合净增量表脚本提速（已实施）＋全链路优化点只读普查（提案，待裁）

- 状态：§1–§4 **已实施已验证**（scripts/tests-only，零生产行为变更，零重启）；§5–§6 **只读普查提案，未实施，逐项另批**。
- 触发：用户令「把这个工具的处理速度尽可能提高一个数量级…同数据和环境重复测量给出前后结果…通过多agent多模型充分分析」，目标经确认＝`scripts/deb20261209_portfolio_net_capacity.py`；随后追问「整个项目全链路…是否还有可行优化提升的问题点」，再令「需要落档以及提交commit」。
- 方法：qwen-architect（方案评审/架构）＋Explore（测试契约/数据面）＋general-purpose（执行结算链）＋glm-verifier（实证复跑）＋kimi-reviewer（反幻觉审查，异厂商）五 agent 分工；所有数字本机实测，非采信。

## 1. 基线与热点（同数据同环境）

- 输入：`data/backups/2026-12-04/ftseek_us.db`（trade_records 1312 行，PLAYBOOK_SIM 已平仓 962，11 月窗内 210）＋`exit_ledger.db`＋`data/shadow/exec_gate_audit.jsonl`（6.6MB/12404 行，窗口∧CAP_ACTIONS∧DA- 命中仅 163 行=1.3%，全文件坏行=0）。
- 基线 3 次：wall 0.80s（冷）/0.41/0.39s（热）；分解＝裸启动 ~0.03s＋导入 ~0.07–0.10s（含 `app.playbook.shadow_tracker` 拉起 app.core 链 ~61ms）＋build_report 进程内 ~195–223ms。
- cProfile 热点：audit_capacity cum 0.170s（全量 json.loads 12404 行）＞load_trades cum 0.165s（962 行×55 列双份 dict 拷贝）≫summarize 0.006s。
- 基线输出确定性：3 次 JSON/stdout 逐字节一致，JSON md5=`3a6e5590968933cdf45740c37c3dba83`，stdout md5=`783434249524af2778bd5b06e385e3e2`。

## 2. 三项优化（方案③经用户 2026-12-10 明确批准语义收窄）

1. **load_trades 懒 dict**：直接迭代 sqlite3.Row，parse_et＋窗口过滤后仅入窗 ~210 行转一次 dict；excluded 各计数分支顺序/位置逐一保持（含 invalid_exit_time 在窗口过滤前计数）；ORDER BY id 不变；返回键集不变。
2. **AST 读 SSOT 日历**：`_market_holidays_2026()` ast.parse `app/playbook/shadow_tracker.py` 源码＋literal_eval 提取 `US_MARKET_HOLIDAYS_2026`，免 app.core 导入链；非字面量集合/AnnAssign/任何异常→回退真导入（fail-closed）；模块级缓存。实测提取值与真导入全等（10 项）。不复制常量、不碰 app/。
3. **audit 子串预过滤**：line 含任一 CAP_ACTIONS ∧ 含窗口内任一 ISO 日期才 json.loads。**已批准语义收窄**：`malformed_jsonl_n` 从全文件坏行收窄为候选行内坏行（当前真实数据坏行=0，输出零影响）。**kimi 审查发现假阴性缺陷并已修复**：unicode 转义 action（如 `"\u0073kipped_bp_cap"`）原预过滤漏计；修复＝含 `\u` 的行无条件绕过预过滤直接解析。完备性：CAP_ACTIONS/ISO 日期仅含字母数字下划线连字符，其唯一 JSON 转义途径是 \uXXXX（kimi 复审确认 `\/`/短转义/代理对均不构成漏途）。真实文件含 `\u` 行数=0，性能零回退。

## 3. 前后实测与独立验证

- 交错 A/B（抗负载漂移，本机 load 3.5→11 波动）：本会话 6 轮＋修复后 3 轮＋glm-verifier 独立 10 轮，**全部 JSON/stdout 逐字节一致**，md5 锚点命中。
- 速度：CPU 中位 原版 0.42s（低载）/0.60s（高载）→ 优化版 0.245s/0.34s，**~1.7x**（glm 独立测 1.76x）；wall 低载 0.43→0.255s；内存峰值 ~42MB→~33MB（−21%）。
- 测试：`tests/test_portfolio_net_capacity.py` 6→**7 passed**（新增 `test_capacity_prefilter_has_no_false_negative_on_unicode_escaped_action` 钉死转义反例＋候选坏行计数）。
- 验证链：qwen 方案评审（否决了「SQL 侧窗口预过滤」错误根因——invalid_exit_time 语义要求先解析后滤窗；否决裁列 SELECT——改返回键集）→ Explore 契约核查（tests 未钉 malformed、无 orjson/ujson、build_report 无外部调用方、DEB-20261209-nightly100 §15 钉 identity_sha256=`e9d72806…` 与全表数值，逐字节门已覆盖）→ glm 实证 4 项声明全 PASS＋攻击性坏行夹具（malformed 3→1 方向与批准一致）→ kimi 首轮 REFUTED③通用无假阴性声明 → 修复＋回归 → kimi 复审 CONFIRMED **可提交**。

## 4. 10x 判定与剩余瓶颈（诚实声明）

**10x 物理不可达**：地板＝裸启动 ~30ms＋stdlib 导入 ~70ms＋SQL 全列 fetch ~25ms＋210 行 metadata 解析 ~30ms＋预过滤扫描 ~10ms ≈0.2s。再快须裁列 SELECT（改输出键集契约）或引第三方 JSON 库（venv 未装，不引新依赖），均超出「输出不变」边界。实际达成 ~1.7x。

复跑命令：
```bash
cd /opt/ftseek/FTSeek-US
PYTHONPATH=. ./venv/bin/python scripts/deb20261209_portfolio_net_capacity.py --out /tmp/opt.json
git show HEAD~1:scripts/deb20261209_portfolio_net_capacity.py > /tmp/orig.py  # 提交后取原版；提交前用 HEAD:
PYTHONPATH=. ./venv/bin/python /tmp/orig.py \
  --db "$PWD/data/backups/2026-12-04/ftseek_us.db" \
  --ledger "$PWD/data/backups/2026-12-04/exit_ledger.db" \
  --audit "$PWD/data/shadow/exec_gate_audit.jsonl" --out /tmp/orig.json
cmp /tmp/orig.json /tmp/opt.json  # 无输出=逐字节一致
PYTHONPATH=. ./venv/bin/python -m pytest tests/test_portfolio_net_capacity.py -q  # 7 passed
```
回滚＝`git checkout` 两文件（scripts/tests-only，零重启）。

## 5. 全链路只读普查（三 agent 分面，提案未实施；已剔除队列在办与已裁冻结项）

分级与治理门如下。**落档≠批准；每项实施另批，app/ 项影子先行＋一次一变量＋重启审批。**

### 5.1 scripts/tests-only（无重启无行为变更，可直接另批做）
- **S1 be_half 结算器 463s 慢因**：全史 bar 文件逐笔重复解析（US_AAPL 7.7MB/91860 根，单次 0.30s×717 笔≈215s）＋O(N×M) 线扫配对。证据 `scripts/breakeven_shadow_settle.py:84-93,206-218,407`（A:314/W:557 再重复读）。修法：symbol 级解析缓存＋按日预索引＋(symbol,direction) 交易索引；产物零 diff 验证。预期 5–10x（与本 DEB §2 同模式）。
- **S2 测试 import 开销**：12488 tests/636 文件 collect-only 即 78s，conftest.py:15 自述全量 141s。修法：重模块懒加载/分组并行。tests-only。
- **S3 净额口径 50 聚合点分类清单**：全仓 708 处 `FROM trade_records` 仅 2 处走 A9/A10 SSOT 谓词（`scripts/entry_window_cohort.py`、`scripts/post_market_audit.py`）；口径分叉已实证可翻符号（`app/core/db_utils.py:38-56` 自述）。先出 scripts-only 清单，逐点按 `docs/ADJUDICATED-CRITERIA.md:21-22` 判豁免；为 A2 读模型前置。

### 5.2 app/ 数据面（影子先行＋重启审批；额度饥饿直接相关）
- **D1 ExitMonitor 同参双拉日K×320 直连 SDK 绕过共享缓存/配额门**（每持仓每 5min 烧 2 槽）＋旁路 1m×390＋每刷开 sqlite 连接/CREATE TABLE。证据 `app/risk/position_exit_monitor.py:2536,2552,2601,2620-2624`。修：复用首次 data 算 median TR、取数走 router、连接复用/建表移初始化。
- **D2 10s 快循环为取报价跑全量上下文**（日K+800根1m+pandas+SPY/VIX），注释自称近零成本。证据 `app/playbook/entry_confirm_gate.py:1230`，调用点 :548/:584/:877/:974/:1181。修：get_quote/push 快照。
- **D3 full context 同轮≥3 次重算**（router 仅缓存原料 60s TTL）：`data_collector.py:351`、`instruction_builder.py:60`（pipeline.py:1438）、`intraday_indicators.py:127`；**ATR 三重计算**：`lv3_technical_calculator.py:78` vs `market_data_router.py:626-639,869-883`；**ATR SSOT 外第二落库**：`position_exit_monitor.py:2613-2619` 另写 `data/atr_cache.db`，被 `position_sync.py:3461`、`web_dashboard/routes/dashboard.py:954` 直读，`pivotal_detector.py:166` 第三算法（量纲分叉风险，军规有 ATR 百分比落绝对槽先例）。修：轮内 ctx 透传/5-10s 结果 memo；atr_cache.db 降为 provider 持久层＋口径契约测试。
- **D4 旁路重复取数/全量扫**：`position_sync.py:3475` 每次 new TwelveDataProvider（新 session+限流器）、:3493 与 `atr_provider.py:265` 为 price/ATR 跑 full context；`late_fill_evidence.py:58-64,189` 每笔补录全扫 6.8MB audit（deque(handle) 仍逐行迭代）；`eth_held_exit_shadow.py:199`/`conflict_shadow.py:190`/`true_reverse_shadow.py:166` append 前 O(全文) 去重；`app/storage/db_pool.py:3` 自述 199 处散连接仅 ~8 模块接入（热路径 `exit_monitor_flow.py:113` 每 20s 双臂各开新连接）。

### 5.3 架构/运维（专项审批）
- **A1 进程边界**：16:00+ET 复盘＋3 场 LLM 辩论在交易进程 scan_loop 线程内跑（`app/core/scheduler_triggers.py:514-600`），与 10s 入场环/20s 退出环（`scheduler_core.py:3102-3195`）同 GIL；unit 无 Memory* 保护，VmSwap≈200MB，今日 GC 最长停顿 6005ms，11-02 进程级僵死 3 分钟先例（`app/observability/gc_guard.py:5-19`）。修：复盘/辩论/报表迁 cron/独立 worker＋MemoryLow/High＋夜间 cron 并发闸（不杀 Hermes）。与 GC P4 相邻但 P4 只裁非生产 dev 资源。待验证：H1 停顿是否开盘洪峰（读 log 时间戳对齐 09:30ET）、H2 user.slice 挤占（05:00–06:30 每 5min 采 memory.usage 对比）。
- **A2 读数层收敛**：S3 清单后建只读视图/统一读数函数（视图内拼 ERA+A9），报表/复盘/prompt 历史块只读视图；口径变更须同步 ADJUDICATED-CRITERIA＋用户裁。另实例：`app/metrics/unified_trade_metrics.py:102-106` 用毛额无 A9/A10。
- **A3 存储生命周期**：`event_stream.db` 728MB 无保留策略（raw_artifact 41KB×16071 行≈666M，月增 ~350M，`app/event_stream/` 无 DELETE/vacuum，`scripts/data_retention.py` 不覆盖）；`scripts/exit_staging_shadow_settle.py:117-150` 每日全量重读 126MB jsonl 全行驻留（触 RFC-188 现役结算路径，修＝字节偏移增量 checkpoint，须审批）；6 点档 settler 并发重叠（06:38 be_half 463s×06:39 exit_staging×06:56 thesis 900s）＋14 settler 各读同一原料（共享分钟 bar 日缓存候选，复用 P2 模式）；保留策略脚本 `/opt/ftseek/scripts/disk_cleanup.sh:115` 在仓外非 git 目录（迁仓内版本化候选）。**删除/清理须六面零引用审计另批，不删现役证据。**

### 5.4 硬死线风险
- **T1 交易日历年界**：`app/playbook/shadow_tracker.py:113-134` 仅 2026 常量，**2027-01-01（周五）将判为交易日**；SSOT `app/utils/holiday_calendar.py:69` 已覆盖 2026–2028；weekday-only fail-open 兜底另见 `app/risk/symbol_daily_loss_guard.py:57-65`、`pdt_guard.py:114`；market-open 判定并行实现另见 `position_exit_monitor.py:204`、`scheduler_core.py:2277`、`scheduler_triggers.py:156`、`utils/timezone.py:139`、`shared/market_hours.py:316`。修：读者转调 SSOT＋年界外 fail-closed。shadow_tracker 属 record-only 半径小，但 **2027-01-01 前必须收**。待验证 H4：grep 全部消费方确认影响面。

### 5.5 已在队列/已裁，不重复提案
P1 EntryContextBatch／P2 指令状态遥测／RFC-226 冷票分流／provider 写调度统一·容量租约（DEB-20261209 §7.2 A批）／证据工厂编排器 D9 暂不执行／推送 Hub/outbox 修订待裁／watchdog D2/D3 在提案内／SIM 停新已否决／DA 降频 TOO_EARLY 不追样。持仓对账侧已优化（`position_sync.py:1318,1461,1778` 连接复用+时段闸），全量持仓查询系 Futu API 固有；backups 1.3G 在 7 天保留策略内。

## 6. 待裁点（用户）

- D1：S1（be_half 提速，scripts-only）是否批准实施？
- D2：S2/S3 是否批准（tests-only/scripts-only）？
- D3：D1–D4 数据面各项的影子先行排序与批准（建议 D1 额度止血优先，一次一变量）。
- D4：A1–A3 架构/运维专项是否立项（各自独立 DEB/审批）？
- D5：T1 年界收口（2027-01-01 死线）排期。
- 本 DEB 不产生任何交易授权、不改任何门/阈值/仓位/REAL；§5 全部为提案。

## 7. 凭据与边界

- 改动面：`scripts/deb20261209_portfolio_net_capacity.py`＋`tests/test_portfolio_net_capacity.py`（本 DEB §1–§4）；本 DEB＋handoff 条目（落档）。他人 WIP（handoff 既有 81 行未提交插入、obsidian .md、未跟踪 scripts/tests/DEB）未碰、未顺带提交。
- 零 app/ 改动、零 config/cron/env/注册表变更、零重启、零推送、零交易 DB 写、零行情 API 调用。
- 未验证：§5 各 agent 论点未逐条独立重跑（file:line 为证可核，S1 的 463s/215s 为 general-purpose agent 实测）；H1–H4 假设未验；§5 全部未实施。