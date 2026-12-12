# DEB-20261210 · 组合净增量表脚本提速（已实施）＋全链路优化点只读普查（提案，待裁）

- 状态：§1–§4 **已实施已验证**（scripts/tests-only，零生产行为变更，零重启）；§5–§6 普查提案中 **S1 已实施已验证（§8）**、**S3 清单已交付（§9）**、S2 本批不动（§9.3）；其余（D1–D4/A1–A3/T1）**未实施，逐项另批**。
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

> **2026-12-11 勘误回写**：本节 A1/A3 的四处前提已被 qwen 设计批实测推翻——①GC 6005ms 属 MarketDataPrewarm（08:05 ET）非复盘线程，复盘窗内 ≥800ms 停顿 0 次；②本机 cgroup v1＋systemd 239，unit MemoryLow/High 为装饰性配置；③event_stream 保留策略已在册生效，729MB 为窗内稳态（89% 是 GOOGLE RSS 写侧放大）非无界增长；④exit_staging 结算实测 4.1s/31MB，97.9% 为 11-11 一次性死行且写侧已修，checkpoint 提案撤回。**以 `DEB-20261211-arch-batch-a1-a2-a3-design.md` §0 实测为准**，本节原文仅留作普查过程记录。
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

## 8. S1 be_half 结算器提速 · 已实施已验证（2026-12-10 用户「如果确实无误执行优化落地」）

批准范围沿用 P0 先例：仅 scripts/tests-only 子集（S1/S3＋S2 评估）；D3/D4/D5（app/ 运行时）不覆盖，仍须影子先行＋重启审批。

### 8.1 根因独立验证与改动
- 慢因亲核成立：`load_bars` 每次调用整读+解析全史文件（D 节 era 内逐笔调用，45 票全史 295MB）；`match_trade` 每条影子记录线扫 1342 笔；D/A/W 逐 bar 日过滤 O(全史)。
- 改动（`scripts/breakeven_shadow_settle.py`）：①`_FULL_CACHE`/`_DAY_FILE_CACHE` 解析缓存，**BAD_BARS 哨兵逐次调用重放**（计数语义不变）；②`_day_index(bars)` 按日切片（bars 恒为缓存持有列表，main 入口清三缓存防跨夹具/id 复用污染）；③`match_trade` (symbol,direction) 分组索引（保 id 序、严格< tie-break 不变）＋不可哈希键 TypeError 守卫→None；④W 节 `trades_by_id` dict 替代 next() 线扫。`load_bars` 签名/返回语义不变（`scripts/be_grace_replay.py:202` 外部复用兼容）。
- **kimi 首轮审查 REFUTED 两处，已修复**：①非字符串 ts∧day=None 原版短路返回全史，缓存版误走兜底→days 构建与 out 解析分离，day=None 不触切片；深层反例：原 `any()` 短路语义（匹配日在坏 ts 之前→返回全史不记哨兵）→days_err 路径逐调用重放原 any() 扫描；④list symbol 分组键 TypeError→守卫返回 None（原线扫全不命中等价）。

### 8.2 前后实测（同冻结输入快照 /tmp/be_half_bench/data，523MB）
| 指标 | 原版 | 优化版 |
|---|---|---|
| wall（低载） | 447.3 / 568.3s | 56.9 / 63.5s（**~8x**） |
| wall（高载 load 13–22，glm 独立轮） | 912s | 62.3s（14.6x） |
| 峰值 RSS | 126MB（124MB glm 轮） | 702MB（685MB glm 轮） |
| stdout | 3 轮确定 | **逐字节一致**（含 glm 独立轮） |
| artifact | 3 轮除时间戳全等 | **除 meta.generated* 全等**；parse_failures 0/0 |
- 测试：21 契约（D 方法学 11＋grace replay＋UTC−4 棘轮＋SSOT）＋**6 双版对拍**（`tests/test_breakeven_settle_cache_parity.py`，importlib 同载钉死 SHA `e33965aad` 原版＋工作区版，同夹具逐次调用比返回值+BAD_BARS；kimi 复审要求钉死防提交后退化自对拍）＝**27 passed**。
- 验证链：kimi 首轮 REFUTED①④→修复＋6 对拍→复审修复 CONFIRMED＋钉死要求→已钉死；glm-verifier 独立 A/B＋4 场景哨兵夹具（各 9 条逐字一致）＋21 测试＝4 项声明全 PASS。

### 8.3 剩余风险与边界
- **内存代价 126→702MB**（全 45 票全史缓存，宇宙有界非无界增长）：本机 3.5GB/available ~1.7GB 内无争抢事故（glm 实测）；**06:38 与 06:37/06:39 settler 并发的自然窗内存观测待验**；如构成压力，回滚或加 LRU 另批。
- cron timeout 1800 不动（现 ~60s 裕度更大）；判据/阈值/翻正门逐字未动；产物 SSOT 语义零变更。
- 未验证：下一 06:38 自然 cron 窗；并发内存观测。回滚＝git checkout 脚本＋删对拍测试（零重启，cron 下次自然用旧版）。

## 9. S3 口径清单已交付＋S2 本批不动

### 9.1 S3 产物
`scripts/deb20261210_net_reading_census.json`（仅新建此一文件，静态只读普查）：729 处 `FROM trade_records`（大写 708+小写 21），盈亏聚合 244 处/134 文件全覆盖＝85 详列点（141 位点）＋4 归并条目（66 文件 103 位点）。分类：SSOT 已对齐 13／豁免 16（风险当日盈亏/对账 11＋费用标定 5）／**口径分叉风险 50**／非表现口径 10。
**勘误**：§5.1 S3 原引"仅 2 处走 SSOT"已过时——import SSOT 消费方 ≥15 个，另有测试钉住的逐字副本（tail_attribution、s1_arm B23 冻结谓词等）。分叉三形态：全史无 era（A10 符号翻转暴露面）／毛额冒净或旧 pnl 列（unified_trade_metrics 自谓 SSOT 却读毛额、first_night_gate_report 毛额标"净PnL"）／部分对齐缺腿（仅日期窗无 dq/source、A9 内联缺 json_valid 守卫）；build_symbol_trading_cards 用 6/27 边界≠A10 的 7/1。清单为描述性证据，**修复须另批**（A2 读模型前置）。

### 9.2 S2 处置
测试 import 提速（78s collect/141s 全量）**本批不动**：`tests/conftest.py` 承载 futu 线程 daemon 修复与生产库写闸的精密顺序约束（"必须早于任何 app 模块 import"，db_utils import 期捕获 connect 引用），懒加载重构破坏顺序契约的风险大于收益；如立项须独立设计＋全量套件对照，另批。

### 9.3 本批改动面
`scripts/breakeven_shadow_settle.py`＋`tests/test_breakeven_settle_cache_parity.py`（新）＋`scripts/deb20261210_net_reading_census.json`（新）＋本 DEB §8/§9＋handoff 条目。零 app/、零 config/cron/env、零重启、零推送、零交易 DB 写、零行情 API。他人 WIP 未碰。

## 10. T1＋D1 生产批 · 已实施（2026-12-11 用户「除了S2，其他的我授权执行」）

批准范围：除 S2 外全部普查项授权；执行仍按治理分批（等价性直落/影子先行/设计另批），一次一变量。本节为第一批 app/ 改动（T1 record-only 测量侧＋D1 零行为变更去重），其余项见 §11 排期。

### 10.1 T1 交易日历年界收口（app/playbook/shadow_tracker.py）
- `is_trading_day` 委托 SSOT `holiday_calendar.is_us_holiday`（周末→热缓存只读→硬编码 2026–2028，**不发网络**）；年界外 raise ValueError fail-closed（不得猜测）。**2027-01-01 误判交易日缺陷消除**。
- `US_MARKET_HOLIDAYS_2026` 常量原样保留（pilot_policy/影子脚本/netcap AST 既定入口，消费方零改动）。
- 范围核查：symbol_daily_loss_guard/pdt_guard 已走 SSOT（weekday 兜底仅 SSOT 整体不可用极态）；pilot_policy 已有 2027/2028 续编＋覆盖外 None 兜底——**真缺口仅 shadow_tracker 一处**。
- 验证：tests/test_shadow_tracker_calendar_ssot.py 7 例（**冷缓存降级层** 2026 全年 365 日逐日与旧逻辑全等/2027 元旦/勘误日/2028/fail-closed/常量保留/周末）＋既有 test_shadow_tracker.py＋netcap 7 例合跑 **63 passed**；活体：pilot_policy 本地日历 {2026:10,2027:10,2028:9} 不变、netcap 输出 md5 锚点不变。
- 语义注记（kimi 审查修正措辞）：**不得宣称全年无条件等价**——SSOT 热缓存含临时休市/修订时判定与旧 2026 死表分叉（旧=True 新=False），属**更权威的行为变更**（SSOT 既定语义，用户授权方向）；冷缓存降级层全等已逐日钉死。2029+ 抛错为死线设计（届时须续编，调用方 feishu_push/daily_tracking 无吞错包装，错误可见）。

### 10.2 D1 ExitMonitor 同参双拉去重（app/risk/position_exit_monitor.py）
- `_calc_atr_from_kline` 第二次同参 `request_history_kline(K_DAY,320)` 只为 median TR 底限 → 复用首次原始帧 `data_raw`，**API 2→1**（每持仓每轮省 1 历史额度槽；额度 300/300 已尽背景下直接止血）。median 计算代码逐字未动。
- **不切换数据源**：旁路走 router 共享缓存的切换须复权等价验证（QFQ vs 原始价），另批影子，本批只去重。
- 语义注记（kimi 审查修正措辞）：**不得宣称绝对零行为变更**——同参同窗下逐值等价成立，但原"第二次请求独立失败→跳过 floor"路径随请求本身消除（该失败模式不复存在，floor 在首次成功时必算）；方向＝更稳定，已声明。
- 验证：tests/test_exit_monitor_atr_dedup.py 5 例（call_count=1、与独立参考实现逐值相等、floor 生效、rows<15/ret!=0/无 ctx 失败路径）＋exit 相关 4 文件 55 例回归绿；kimi 复跑 tests/risk 411P/3F，**三败均既存非本 diff 引入**（待归因另报）。
- 附带收益：消除两次请求间半截 bar 时点漂移（原第二帧可能更新）。

### 10.3 部署与边界
- 重启前核：open_positions 3 笔 SIM（AAPL7/PDD29/MPC10）、order_tracking 无在途出场单（仅 6 月 stale 行）；app/ 无他人未提交 WIP（并行 hotfix ac05dfc32/1f918e9ed 仅 scripts/settle_extended_hours.py，不重叠）。
- **已部署**：2026-12-11 00:30 CST（ET 11:30 盘中）`systemctl restart ftseek-us`→MainPID **439220**、启动冒烟 **8/8**（startup_smoke_check.py --wait 90）、journal 0 Traceback/CRITICAL、3 笔 SIM 持仓重启后不变；kimi 提交前审查 verdict＝可重启上线（措辞修正已采纳见 §10.1/10.2）。
- 回滚＝git checkout 两 app 文件＋重启＋冒烟（T1/D1 各自独立可回滚）。
- 未验证：重启后自然窗（ExitMonitor 5min 轮 ATR 取值与额度消耗、feishu 推送照常）；D1 省槽量遥测待自然 tick；kimi 报 tests/risk 3 既存失败归因另报。

## 11. D4 影子IO工程项＋D2/D3 影子仪器 · 已实施（2026-12-11 同授权批）

### 11.1 D4（等价门，kimi 首轮两处 REFUTED 已修复）
- **late_fill_evidence._tail_rows**：原 deque 全文件 Python 逐行迭代 → 整文件 read_bytes＋严格 decode＋split 取尾（C 层）。**kimi 反例修复**：字节窗截断方案被否（跨 64KB 多字节字符/窗前坏 UTF-8 语义分叉），改整文件读保严格全等（坏字节任何位置→同原降级 []）。真实 6.8MB audit：320→220ms（1.45x，json 解析占大头）。deque import 删除。
- **三影子账本去重缓存**（eth_held_exit_shadow/conflict_shadow/true_reverse_shadow）：原每次 append 全文 read_text＋逐行 json.loads 去重 → `_DEDUP_CACHE[path]=(size, sha256_digest, hash_state, ids, bad_lines)`。**kimi 反例修复**：尺寸算术校验可被等长重写绕过 → 升级内容哈希双校验，自身追加经 hashlib.copy() 增量期望哈希比对，任何内容变更必失效。实测 5000 行账本 34.7→7.9ms/append（4.4x，随文件增长扩大）。
- **声明性差异**：坏行告警现全量计数（原早退路径可能少报）——仅日志遥测，去重判定与落盘字节不变（对拍钉死）。
- **未做（另批）**：db_pool 热路径接入（exit_monitor_flow 每 20s 新连接）与 position_sync TwelveDataProvider 单例——连接生命周期/限流器共享语义须专项设计，非简单等价替换。
- 验证：tests/test_d4_shadow_io_parity.py 19 例双版对拍（钉死 SHA b7a08b06b；含 kimi 三类反例回归，竞态用例先热缓存、64KB 夹具精确压界——kimi 复审修正）＋late_fill 既有 30＋三影子既有 44＝93 绿。

### 11.2 D2/D3 影子先行仪器（record-only，默认关＝零行为变更）
- **D2**：`entry_confirm_gate._quote_path_shadow`——`ENTRY_CONFIRM_QUOTE_PATH_SHADOW=1` 时对照廉价 router.get_quote 与现行 full-context 报价，落 `data/shadow/entry_confirm_quote_path_shadow.jsonl`（diff_bps/book_status/ts）；每标的 30s 节流；全异常隔离；**主判定仍走原路径**。切换须等价窗结算后另批＋用户裁。
- **D3**：`market_data_router._ctx_reuse_shadow`——`FULL_CONTEXT_REUSE_SHADOW=1` 时记录同标的 15s 窗内重复 full-context 调用（量化"同轮≥3次重算"），落 `data/shadow/full_context_reuse_shadow.jsonl`；默认关。memo/轮内透传方案待测量数据后设计另批。
- 验证：tests/test_d2_d3_shadow_instruments.py 7 例（默认关零副作用/开时 record-only 主判定不变/节流/异常隔离/接线断言）＋entry_confirm/router 既有 116 例绿。仪器测试一律 tmp 路径不触生产 shadow。
- **激活门**：两 env 开关默认 0；激活=运维操作另批（建议 D2 先开，10s 环报价对照样本积累 ≥3 ET 日结算等价窗）。

### 11.3 部署与边界
- 改动面：app/playbook/{late_fill_evidence,eth_held_exit_shadow,conflict_shadow,true_reverse_shadow,entry_confirm_gate}.py＋app/data/market_data_router.py＋2 新测试文件。零交易门/阈值/仓位改动；仪器默认关。
- **已部署**：2026-12-11 00:57 CST `systemctl restart ftseek-us`→MainPID **444050**、冒烟 **8/8**、journal 0 Traceback/CRITICAL、3 笔 SIM 持仓不变；重启前核在途出场 0、app/ 仅本批 6 文件；kimi 复审 verdict＝代码可过重启门（测试夹具修正已采纳：竞态先热缓存/64KB 精确压界/计数 19）。
- 回滚＝git checkout 六文件＋重启＋冒烟；仪器单独回滚＝env 置 0（无需重启）。
- 未验证：D4 自然窗（late-fill 补录/影子 append 事件）；D2/D3 仪器激活后的等价窗样本（激活另批）。
## 12. 测试完整性批＋D1 后半仪器激活（2026-12-11，用户「从顶级工程架构及项目真正受益角度继续优化修复」）

### 12.1 既存 3 失败归因修复（tests-only，414 全绿）
- `tests/risk/test_pre_trade_check.py` 两测试随真实市况红绿：P1 SPY/VIX 门读 live SPY MA200（当前 SPY<MA200 → LONG 被拦），与既有 PDT stub 同型病灶（测试未密封活状态）。修＝autouse stub MarketStateChecker（多头友好市况），只测信号层逻辑。
- `tests/risk/test_r1_r5_entry_gate_contracts.py::TestR1SymbolLock` 并发测试写于账户级 sim_entry_account_guard（审计批次2）之前，第二笔被 account_busy 先拒、SymbolLock 层测不到。修＝类级 autouse stub 外层 guard 为已持有，保住 R-1 per-symbol 互斥原始意图；账户级串行化另有 sim_entry_budget 测试面。
- 修后 tests/risk **415 passed**（原 411P/3F，kimi 两轮标记的既存失败清零；含新增 P1_SPY_BEAR 负向门测试）。

### 12.2 生产库写入密封（尺子完整性）
- 病灶：测试经生产解析缝直写 ftseek_us.db（capital_state/capital_state_history/earnings_calendar）与 trail_state.db（trail_state/trail_state_snapshot）——**污染实盘资金安全状态与移动止损状态**；conftest 库级豁免只计数不拦截（2026-10-26 登记为架构性待办）。
- 诊断升级：conftest 命中记录补 nodeid（三元组），报告按肇事节点展示（可复跑归因）。
- 归因（tests/risk 15 次命中）：P16PrevScanPriceUpdated×2（trail_state）、TestPreCloseExit::test_within_window_low_profit_half_exit（capital_state）。
- 修法：新共享夹具 `tests/helpers/prod_db_seal.py`——sqlite backup API 一致性副本＋重定向全部已知写入解析缝（get_main_db/get_trade_records_db(db_utils+paths)/get_trade_records_db_for_arm/trail_state_store._DB_PATH＋__init__.__defaults__＋_store_instance/earnings_guard.DEFAULT_DB_PATH）；**读见真实数据（语义不变）、写落副本（生产零污染）**。
- **kimi 审查修复两轮**：①单例双向密封——setup 重置 eg._singleton/pg._guard/cs._capital_instance/_capital_real_instance/tss._store_instance（预热生产单例绕封＋密封期新建单例 undo 后泄漏 tmp 指向两个方向都堵），undo 还原原值；②for_arm 整体替换曾打断「sim 分支动态委托 paths.get_trade_records_db」历史契约（ACB 11 测试实证红）→ 改动态委托。
- **密封域**：`tests/risk/conftest.py` 模块级 autouse 全域（单例是进程级全局，定点密封随创建顺序漂移归因＝打地鼠；模块级而非会话级防补丁泄漏域外）。三肇事模块 pytestmark 保留作文档。
- 验证：tests/risk **415 passed**（含新 P1_SPY_BEAR 负向门测试——kimi 指出全仓原无该门用例）＋test_production_data_write_isolation 合跑 424 passed、**生产写入命中归零**（原 15 次）、无跨域干扰。唯一失败 test_early_dead_shadow_has_no_fixture_rows＝**既存生产数据污染**（early_dead 表 1758 行历史测试伪造，守卫如实报红；数据修复须六面审计另批，非本批）。
- 全量套件归因（12,488 tests，18m49s）：117 failed/12 errors 均既存——pipeline_size_ratchet 3842>3700 为 handoff 在档既存红（并行 hotfix 批引入）；其余簇在本批未触碰文件；本批相关面（risk/仪器/守卫）全绿。豁免清单暂保留（其余测试域命中按同模式逐域推广密封后移除——棘轮纪律）。
- **逐域推广（2026-12-11 第二轮全量归因 27 次命中→0）**：coordinator/execution/web_dashboard 三域 conftest 全域密封＋playbook/test_compensation_entry_repair 与 test_batch_f_contracts 模块级定点（pdt_state/pdt_trades/idempotency_keys/trail_state 写入点全堵）。附带修复 1 个未密封测试（coordinator drawdown_with_profit 读真实锁存 FLAT_ALL 态随污染顺序红绿→补兄弟同款 capital stub）。验证：五域合跑 **748 passed 零写入命中**。conftest 豁免清单待第三轮全量复核确认后移除（棘轮）。

### 12.3 D1 后半 ATR 双源影子仪器（已部署已激活）
- `position_exit_monitor._atr_source_shadow`：env `EXIT_MONITOR_ATR_SOURCE_SHADOW=1` 时对照 router.get_daily_bars(320) 同式 ATR+floor vs SDK 直连值，落 `data/shadow/exit_monitor_atr_source_shadow.jsonl`（diff_bps/n/last_bar），300s 节流，全异常隔离，主 ATR 路径零改动。
- **激活**：.env.us（本地未跟踪）置 `ENTRY_CONFIRM_QUOTE_PATH_SHADOW=1`＋`EXIT_MONITOR_ATR_SOURCE_SHADOW=1`；重启 2026-12-11 08:02 CST MainPID **491003** 冒烟 **8/8**、AAPL7/PDD29 不变、在途出场 0。D3 仪器保持关（一次一变量，D2/ATR 同属额度链对照）。
- 等价窗：≥3 ET 日（D2）/≥5 交易日（ATR，行为相邻 A5）结算后，数据源切换另批＋用户裁。回滚＝两键置 0＋重启。
- 测试：tests/test_atr_source_shadow.py 5 例＋D1 dedup 5＋D2/D3 仪器 7＝17 绿。
- 注：ATR 仪器在 router 缓存 miss 时会经 provider 消耗历史额度槽（度量代价，窗口有限）；额度耗尽期拒绝请求不耗槽（hotfix ac05dfc32 已证）。
- **12-11 闭环整改追加**：ATR 实际默认路径曾落到 `app/data/shadow`，已改统一 `get_data_dir()/shadow` 并迁移旧9行；ATR/D2 均补 OK/ERROR、注册表与只读日结。ATR 等价门补为 5 ET 日/30 有效/覆盖95%/双源 last-bar+bar-count 对齐/p95≤5bps，D2 补 3 ET 日/90 有效/覆盖95%/报价时差≤30s/p95≤5bps；旧行不计有效。详见 `DEB-20261211-update-optimization-closure-review.md §7`。最终 MainPID544320 冒烟8/8；仍零自动切源。
