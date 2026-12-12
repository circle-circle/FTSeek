# DEB-20261211 · 架构批 A1/A2/A3 可实施设计（draft，待用户裁实施时点）

- 状态：**设计稿，零实施**。本批只新建本文件；零代码/config/cron/env/unit/注册表/Hermes job 改动，零重启，零推送，零 DB 写，零行情 API 调用。
- 上游：`docs/debates/DEB-20261210-netcap-speedup-and-fullchain-optimization-survey.md` §5.3（A1–A3 原始提案）、§10（T1/D1 已部署）、§11 排期；`scripts/deb20261210_net_reading_census.json`（A2 的 50 分叉点）；handoff 现役队列（GC P4＝仅非生产 dev 资源、D4 已实施、D2/D3 仪器默认关）。
- 方法：全部数字本机只读实测（sqlite `mode=ro`、`/usr/bin/time -v`、日志时间戳对齐 ET），非采信 DEB 原文；实测命令见各节与 §5。
- 治理约束（本设计自我约束）：不建议任何自动改交易门/阈值/仓位；LLM 不进判分层；新增推送走 `app/push` hub；一次一变量＋影子先行＋专项审批；删除/退役前先过六面零引用审计（`.agents/skills/six-surface-zero-ref/SKILL.md`）。

---

## 0. 前置勘误：四处普查前提与实测不符（先纠偏，再设计）

设计若建在错误前提上，实施后只会得到"看起来做了"的假修复。以下四条均有实测反证。

### 勘误 1（A1）：GC 长停顿的归因线程不是复盘线程

| 停顿 | 日志时刻(CST) | ET | 线程 | 出处 |
|---|---|---|---|---|
| 15132ms | 2026-12-09 21:03:18 | 08:03 | `MarketDataPrewarm` | `logs/ftseek_us.log-20261210` |
| 8946ms | 2026-12-10 05:01:03 | 16:01 | `LLMStrategyLoop` | `logs/ftseek_us.log:899` |
| **6005ms** | 2026-12-10 21:05:03 | **08:05** | **`MarketDataPrewarm`** | `logs/ftseek_us.log:4765` |
| 4938ms | 2026-12-10 23:11:24 | 10:11 | `PlaybookEntryExecutionLoop` | `logs/ftseek_us.log:6260` |
| 1593/1178/948ms | 22:49 / 21:02 / 06:30 | 09:49 / 08:02 / 17:30 | Entry / Prewarm / Prewarm | 同上 |

按线程汇总（≥800ms）：`logs/ftseek_us.log-20261210` → Prewarm n=3 sum=19051ms max=15132ms；当前 log → LLMStrategyLoop 8946ms、Prewarm sum=8131ms、EntryLoop sum=6531ms。
**复盘窗内 ≥800ms 停顿 = 0 次**（12-10 复盘 05:34:01→05:35:58 CST；12-09 05:33:29→05:35:45；`awk` 窗内 grep "停顿" 计数 0）。
⇒ DEB §5.3 A1 把"复盘+3 场辩论"与"GC 6005ms"并列，**因果不成立**：6005ms 属 Prewarm 线程、08:05 ET 盘前。复盘块的真实代价是另一组（见 A1 §1）。
⇒ 影响设计：A1 迁出复盘**不会消除**长停顿；停顿主源是 `market_data_router.py:1416 prewarm_runtime_context_once`（60s 环，日K+SPY+VIX 全上下文）与开盘洪峰，属 DEB §5.2 D2/D3 数据面（已在办：D2/D3 影子仪器已部署默认关）。**A1 与 D2/D3 是两条独立链，不得互相宣称收益。**

### 勘误 2（A1）：unit `MemoryLow=/MemoryHigh=` 在本机是装饰性配置

- `systemd 239`，`man systemd.resource-control` 第 55–56 行原文：*"MemoryLow= and MemoryHigh= are effective only on unified hierarchy."*
- 本机为 **cgroup v1 legacy**：`/sys/fs/cgroup/` 下是 `memory/cpu/blkio/...` 分控制器目录，根无 `cgroup.controllers`；`systemctl show ftseek-us -p MemoryLow -p MemoryHigh` → `0` / `infinity`（从未生效）。
- 但 Anolis/Alinux 内核在 v1 memory cgroup 里 **backport 了 `memory.high` / `memory.low` / `memory.min` 文件**（实测存在于 `/sys/fs/cgroup/memory/system.slice/ftseek-us.service/`，当前值 `max`）——systemd 239 不会写它们，需 `ExecStartPost` 直写（是否真被内核执行＝待验证 H-A1-1）。
⇒ 提案值必须换载体：直接往 unit 写 `MemoryHigh=` = 军规所禁的"装饰性配置"（留 flag 但零效果）。见 A1 §5。

### 勘误 3（A3）：`event_stream.db` 并非"无保留策略"，729MB 是**窗内**体积

- 保留策略已在册且生效：`scripts/event_stream_retention.py`（commit `3c5fc7144`/`ac1ae5b0c`）＋ crontab:370（`40 2 * * *` 清 >14d `raw_artifact` 置空串）＋ crontab:375（`50 2 * * 0 --vacuum`）；RFC-146 §B3 已修 `NOT NULL` 导致的静默失败。实测 `raw_events` 16102 行中 **13077 行正文已置空**，>14d 仅残 172 行/36.9MB。
- 体积真源＝**窗内**：14d 内 2853 行 / 636.4MB，其中 `GOOGLE_NEWS_RSS` 1124 行 / **565.5MB（均 503KB/行）**；日增 46–54MB（近 7 日逐日实测）。⇒ 稳态平台 ≈700MB（14d 窗 × 50MB/d），**不是"月增 ~350MB 无界增长"**。
- 写侧放大机制：`app/event_stream/sources/google_news_rss.py:110-138` 每次抓取把**全部 query 的整份 RSS 响应**拼成 `payload_text` 存一行 `raw_artifact`；每次抓取内容都不同（`distinct raw_artifact` = 行数），故 dedup 不省。
- 备份侧已治理：`scripts/db_backup.sh:30-38` 备份前 strip `raw_artifact`＋VACUUM（故日备份 175–184MB，非 729MB）。

### 勘误 4（A3）：`exit_staging` 的"每日全量重读 126MB 全行驻留"不成立，checkpoint 不该做

- 实测结算器（`/usr/bin/time -v`，DB/jsonl 用 `/tmp` 副本，产物写 `/tmp`）：**wall 4.10s、峰值 RSS 31.4MB**（`load_positions` 是流式读＋早拒，`scripts/exit_staging_shadow_settle.py:117-155`）。
- 文件 131.9MB / 354,390 行中 **346,684 行（129.1MB，97.9%）是死行**：`symbol == ""`，全部来自 2026-11-12 08:54 CST 一次微秒级连发（同秒 34.7 万行，`held_minutes` 递增＝对历史 bar 做了循环回放）；另有 5,816 行 legacy 无 `trade_id`，真正可用 1,893 行。
- 写侧根因**已修**：`app/playbook/exit_staging_shadow.py:121-123`（2026-12-02「空 symbol…直接拒写」）；修后日增 100–500 行（≈150KB/d）。
- 注册表已裁「**只留审计不删除**、不计 n」：`app/playbook/shadow_registry.py:4247-4250`。
⇒ 字节偏移 checkpoint 针对的成本（CPU/驻留）**实测不存在**；且它会引入"已平仓＝不可变"的假依赖——实测 **29 个脚本/模块 `UPDATE trade_records`**（`backfill_fee_net.py`、`repair_trade_exit_invariants.py`、`exit_fill_backfill.py`、`position_sync.py`、`pipeline_parts/compensation_repair.py` …），冻结态会静默漂移。详见 A3 §2（推荐 Option 0 不动）。

---

## 1. A1 · 复盘/辩论迁出交易进程

### 1.1 现状证据（传导链）

`app/pipeline/signal_pipeline.py:325-326`（scan_loop，`SCAN_INTERVAL_MINUTES=5`，`scheduler_core.py:287`）
→ `app/core/scheduler_core.py:2348-2361`（`_check_daily_review/_check_weekly_review/_check_monthly_review` 薄封装）
→ `app/core/scheduler_triggers.py:472 check_daily_review`（`hour>=16` ET 触发；幂等标记 `data/.last_daily_review` 文件级，:498-513）
→ `:514-516` `generate_daily_review` + `_push_review_text`（`:1096`，**已走 push hub**，dedup_key=`review:日报:<title>`）
→ `:522-546` `review_orchestrator.run_daily` → `MultiModelDebateRunner`（3 角色 × 2 轮 + Arbiter，每轮 3 个 daemon 线程，`app/review/review_orchestrator.py:768/891`）
→ `:548-600` `run_review_loop`（IssueDetector + **ActionExecutor**）＋ 教训验证。

实测代价（日志）：复盘块 wall **117s**（12-10：05:34:01.5→05:35:58.8 CST）／**136s**（12-09）；其中 Round1 41s、Round2 44s、Arbiter 32s。这期间 scan_loop 线程被独占 ⇒ 同线程的 housekeeping（月报 `signal_pipeline.py:207`、盘后巡检 `:317-323`、财报日历刷新、watchdog 心跳）全部顺延 2 分钟以上。

**必须一并披露的现存能力（不由本设计引入，也不得扩大）**：`app/core/review_loop.py:369-400,440-505` 的 `ActionExecutor` 可经 `ConfigWriter` 自动改 `MIN_CONFIDENCE` / `SIGNAL_MIN_SCORE` / **`MAX_POSITION_PER_SYMBOL`**（`SAFETY_BOUNDS` 白名单+幅度帽）。近两次实跑均 `0 问题, 0 修复`。迁出后这条写权限跟着搬到 worker 进程——**A1 不改其语义、不放宽其边界**；是否应收为"仅建议不自动执行"属独立议题，须用户另裁（不在本设计内提议）。

### 1.2 职责重叠审计（迁移前必须裁，否则会造出第 5 个载体）

盘后复盘当前有 **4 条载体**并存：

| 载体 | 时刻(CST/ET) | 形态 | 产出 |
|---|---|---|---|
| Hermes `7a40dd7c9e94`「FTSeek-US 盘后综合复盘」 | 05:00 / 16:00 | agent(no_agent=False) | 盘后审计+归因辩论+告警汇总+OKR+方向分析 → feishu |
| Hermes `3a6c83bbd84c`「deep-analysis 盘后复盘+记忆更新」 | 05:00 / 16:00 | no_agent 载体 `deep_analysis_review_carrier.py` | DA 复盘+记忆更新 |
| **进程内 `check_daily_review`** | ~05:33 / ~16:33 | scan_loop 线程 | 日报推送、lessons 写库、`data/memory/us.json`、llm_issues 注入、ActionExecutor |
| Hermes `e86cd69ed2be` 复盘判决书 | 06:35 / 17:35 | no_agent 载体 `ops/hermes/review_bundle_carrier.py` | bundle + vault 页（默认不推送） |

⇒ A1 的**根因层次判定**：问题不只是"重活在交易进程里"，而是"同一盘后复盘职责分散在 4 个载体、其中一个住在交易进程"。若不先做职责归并，迁出＝新增第 5 个载体（治症状）。
⇒ **P0 阶段产出＝逐产出去重表**（日报文本/lessons/us.json/llm_issues/ActionExecutor 五项，各标"独有 or 与 Hermes 重复"），由用户裁"迁出"还是"退役并入 Hermes 既有 job"。本设计只对"迁出"给出可实施步；若裁"并入"，A1 收缩为拆进程内块＋Hermes prompt 补步骤（更小半径）。

### 1.3 目标架构

- 载体：新增 `ops/hermes/daily_review_carrier.py`（**照抄 `review_bundle_carrier.py` 的 stdout/rc 契约**：rc0 且无输出＝静默；rc≠0 先打一行载体级异常再透传子进程输出；超时 rc2、子脚本缺失 rc3、零产物 rc4；子进程输出追加 `logs/daily_review_carrier.log`），挂 Hermes no_agent job。
- 子脚本：新增 `scripts/run_daily_review.py`（把 `check_daily_review` 的 :514-600 主体原样搬出，**逻辑逐字不改**），入口 `--date <ET当日>`（载体按 `America/New_York` 取当日，同 `review_bundle_carrier._report_date()` 先例）。
- 交易进程内只留：`check_daily_review` 变为**幂等哨兵**——只读 `data/.last_daily_review`，若当日 worker 未跑成功则（可选，默认关）本地兜底跑一次；不再默认执行复盘主体。开关 `playbook…`→ 建议新键 `review.daily_review_host: worker|inprocess`（默认 `inprocess`＝当前行为，切 `worker` 才生效，热重载可回退）。
- scan_loop 保留（军规：不得整体 gate）：月报/盘后巡检/财报刷新/心跳不动。
- 推送：worker 内一律 `app/push` hub（`_push_review_text` 已是 hub 路径，原样搬迁）；**跨进程 dedup 不共享**（PushHub 60s 去重表是进程内，先例：crontab 9/22 双推事故 TOCTOU）⇒ 幂等只认文件标记 `data/.last_daily_review`（已是文件级，:498-513）。

### 1.4 跨进程契约三件（等价性的真风险点）

1. **`data/memory/us.json` 单例会变陈**：`app/core/memory_manager.py:39 self.memory=self._load_memory()` ＋ `:278-282 get_memory_manager()` 进程级单例，**只在首次构造时读盘，永不重载**。唯一写方＝`review_orchestrator.py:1761-1772 update_from_attribution`；唯一读方＝`app/pipeline/llm_pipeline.py:1060-1062 get_context_for_prompt()`（盘前计划记忆上下文，LLMStrategyLoop 活路径）。今天同进程 ⇒ 单例对象被复盘直接改写，盘前计划读到的是新值；迁出后 ⇒ 交易进程持旧副本，**最长陈旧到下次重启**，且若将来任何路径调 `save()` 会**覆盖 worker 的写入（丢更新）**。
   ⇒ 设计必带：`MemoryManager` 增 `_reload_if_changed()`（mtime 比对，`get_context_for_prompt()` 入口调用，异常 fail-open 用旧值＋一行 WARNING）。这是 A1 的**前置项**，不是可选优化。
2. **lessons 表并发写**：`lesson_injector.py:331/445/474`＋`review_orchestrator.py:1915` 写 `lessons`；交易侧 `pre_trade_check.py:525 generate_trade_constraints` 读。DB 为 `journal_mode=wal`、`busy_timeout=5000`（实测 pragma）⇒ 双进程可行（1 写多读，写写串行等 5s）。设计约束：worker 写事务必须短、失败 rc≠0 fail-loud（载体透传→Hermes 记 failed），**禁止 `except: pass`**。
3. **`~/.hermes/ftseek/memory/us.json`（另一个 us.json）**：`review_orchestrator.py:44` / `memory_injector.py:31` 走 `FTSEEK_MEMORY_FILE`，读侧每次现读（`memory_injector.py:252-262`）⇒ 跨进程安全。设计文档须写明"两个 us.json"以免实施时改错文件。

### 1.5 分阶段实施步（每步独立可回滚）

| 步 | 内容 | 改动面 | 回滚 |
|---|---|---|---|
| **P0** | 职责重叠去重表（§1.2）＋停顿归因表（§0 勘误1）＋H-A1-1/2 实测；**零代码** | 本文档追加 §6 | 删追加段 |
| **P1** | `MemoryManager._reload_if_changed()` ＋契约测试（mtime 变→重载；不可读→旧值+WARNING） | `app/core/memory_manager.py`＋tests | git checkout＋重启＋冒烟 |
| **P2** | 新建 `scripts/run_daily_review.py`＋`ops/hermes/daily_review_carrier.py`，**影子双跑**：worker 照跑但 `--no-push`，产物落 `data/shadow/daily_review_worker_<date>.json`；新增对照器 diff 进程内产物 vs worker 产物的**确定性腿** | scripts/ops/tests-only（进程内块不动） | 删 Hermes job＋两文件（零重启） |
| **P3** | 切换：`review.daily_review_host=worker`，进程内块降级为哨兵；worker 开推送 | config 1 键＋`scheduler_triggers.py` | 键改回 `inprocess`（热重载，无需重启） |
| **P4** | 同型迁 weekly（`scheduler_triggers.py:730`）/monthly（`:897`）/推荐准确率（`:292`）——**各自独立一批，一次一变量** | 同上 | 同上 |
| **P5** | 夜间 cron 并发闸（§1.7）＋worker 内存帽（§1.6） | crontab/unit drop-in | 删闸/删 drop-in |

### 1.6 内存提案值（换载体后的可执行形态）

现状实测：交易进程 `VmHWM 539MB / VmRSS 178MB / VmSwap 101MB`（PID 439220），cgroup `MemoryCurrent 242MB`；宿主 `total 3563MB / available 1708MB / swap used 291MB`。

- **交易进程 `ftseek-us.service`：不设硬帽**（`MemoryMax/MemoryLimit` → OOM-kill 交易守护＝不可接受）。仅在下述验证通过后设软保护：
  - 提案值（v1 backport 直写，`ExecStartPost=/bin/sh -c 'echo 64M > …/memory.low; echo 600M > …/memory.high'`）：`memory.low=64M`（≈常驻 RSS 的 1/3，只作最佳努力保护，防被 cron 挤掉冷页——11-02 冻结机制正是"服务冷页被换出 239MB→全堆 GC 缺页"）；`memory.high=600M`（＞VmHWM 539MB 留 11% 余量，触发即节流而非杀）。
  - **前置验证 H-A1-1**（未过则本项整体作废，只留"迁出重活"）：见 §5。
- **新 worker：设硬帽可接受**（非交易进程，被杀只丢一次复盘）：`MemoryLimit=512M`（v1 生效，systemd 239 支持）＋ `TimeoutSec`（载体已有 `CARRIER_TIMEOUT_S`）＋ cron `timeout 900`（复盘实测 136s，留 6.6x 余量）。
- 与 **GC P4 不冲突**：P4 边界是"仅低峰评估**非生产 dev** 资源上限/迁出/扩容"（handoff 现役队列），本节只动生产 unit 的 v1 backport 文件与新建 worker unit，不碰 dev 资源、不杀 Hermes。

### 1.7 夜间 cron 并发闸

- 证据：06:30–06:44 CST 窗内 ~10 个 job（crontab:180/181/280/313/429 @06:30、:383 @06:37、:306+:362 @06:38、:364 @06:39、:199 @06:44）；S1 后 `breakeven_shadow_settle` 峰值 RSS **702MB**（DEB §8.2），DEB §8.3 明列"06:38 与 06:37/06:39 并发窗内存观测待验"。11-02 冻结根因即"同秒 12–13 个 cron、各 67–100MB import ⇒ 1.1GB 砸向 1453MB 可用"（crontab 头部注释）。
- 设计：新增 `scripts/night_slot_gate.py`（**闸不是跳过**）：`flock` 排队＋令牌（同时最多 N=2 个重型 settler）＋等待上限（超时则本次不跑并 rc≠0 fail-loud）。重型判定按声明式清单（`be_half` / `exit_staging` / `settle_entry_confirm_forward` / `cutover_preflight` / 新 worker），其余不纳管。
- 先例：单 job `flock -n` 已在用（crontab:429）；跨进程注入闸先例 `scripts/llm_universe_scan.py:4007 injection_lock`、`scripts/fee_gate_shadow_report.py:31 LOCK_PATH`。
- **不杀 Hermes**：闸只作用于 crontab 侧重型 job；Hermes 载体若需纳管，由载体自己调闸（`review_bundle_carrier` 型包装），不改 Hermes 调度器。

### 1.8 等价/影子验证法

- **确定性腿逐字段 diff**（P2 门）：`daily_review` 的 summary/scores/trades、lessons 提取输入、`review_loop` 的 issues_detected 计数——进程内产物 vs worker 产物同日期比对，要求**逐字段相等**（时间戳类字段白名单排除，先例：DEB §8.2 "除 meta.generated* 全等"）。
- **辩论腿只做结构 parity**（不得宣称文本等价——LLM 非确定，且 `review_orchestrator.py:626-628` 已诚实标注"三模型辩论实为单模型分饰三角"）：比对 `analysis_mode`/`rounds`/`3-of-3 success`/收敛度字段是否产出、`llm_issues` 条数分布，不比文本。
- **双跑窗**：判据 A5（`docs/ADJUDICATED-CRITERIA.md:19`）行为变更类影子双跑 **≥5 交易日**；P2 至少覆盖 5 个 ET 交易日＋1 个周报触发日（P4 前）。
- **切换后自然窗核**：`data/.last_daily_review` 当日更新、日报推送 1 条（不双推）、`lessons` 行数增量与切换前同量级、`us.json` mtime 当日更新、journal 0 Traceback、启动冒烟 8/8。

### 1.9 爆炸半径与影响面分级

| 面 | 谁在读/写 | 分级 |
|---|---|---|
| scan_loop 线程占用 | 月报/盘后巡检/财报刷新/心跳同线程 | **L2**（迁出后这些 housekeeping 提前 ~2min，属改善但仍是时序变更） |
| `data/memory/us.json` | 写：orchestrator；读：`llm_pipeline.py:1061`（盘前计划 prompt 上下文） | **L2→L3**（不加 P1 重载即静默陈旧；prompt 内容变化＝LLM 输入变化） |
| `lessons` 表 | 写：lesson_injector/orchestrator；读：`pre_trade_check.py:525`（**交易门**） | **L3**（并发写＋门读；WAL+busy_timeout 已具备，须 fail-loud） |
| 推送面 | push hub dedup 进程内 | **L2**（双推风险，靠文件幂等标记） |
| `ActionExecutor` 配置写 | `ConfigWriter` 白名单（含 `MAX_POSITION_PER_SYMBOL`） | **L3**（搬迁不改语义；本设计不提议放宽或启用新自动改参） |
| 宿主内存/cron 窗 | 全部夜间 settler | **L2**（新 worker +~100MB import；须与 P5 闸同批或错开时刻） |

时刻选择：worker 建议 **ET 16:40（冬令 CST 05:40 / 夏令 CST 04:40）**，避开 05:00 CST 两个 Hermes 复盘 job 与 06:30+ settler 簇；**DST 处置须用户裁二选一**：(a) crontab 双行（冬/夏各一行，先例：error_alert 四行窗）；(b) systemd timer `OnCalendar=… America/New_York`（新 unit 类型，需 daemon-reload，无重启宿主）。

### 1.10 回滚

P1：`git checkout app/core/memory_manager.py`＋重启＋冒烟。P2：删 Hermes job＋删两文件（零重启）。P3：`review.daily_review_host` 改回 `inprocess`（热重载 ≤60s，无需重启）。P5：删 drop-in/闸行＋`daemon-reload`（unit 变更不需重启交易服务，但 `ExecStartPost` 变更须下次重启才生效 ⇒ **生效前后行为不等价，须在重启审批内一并说明**）。

---

## 2. A2 · 读数层收敛

### 2.1 现状证据

- 规模：729 处 `FROM trade_records`，244 处盈亏聚合 / 134 文件；分类＝SSOT 已对齐 13 / 豁免 16 / **口径分叉 50** / 非表现口径 10（`scripts/deb20261210_net_reading_census.json` summary）。
- SSOT 已在：`app/core/db_utils.py:38-56`（`A9_CLEAN_PERFORMANCE_WHERE`＋`a9_clean_where(conn)`）、`:59-125`（`CURRENT_ERA_START`/`ERA_CLEAN_PERFORMANCE_WHERE`＋`era_clean_where(conn)`），两者**按连接探测列、缺列 fail-open 返回空串**（刻意设计，防异构载体/fixture 崩报表）。已消费 24 个文件（含 tests）。
- **半成品读模型层已存在，禁造平行层**：`app/review/net_basis.py`（RFC-218 净额合同：`pnl_net` 缺失且无法回算 ⇒ `None`＝NOT_MEASURABLE，"绝不用毛额顶替"）、`app/review/metric_caliber.py`（BE 构成校正）、`app/review/verdict_era.py`（era 指纹标注）。
- 分叉三形态（census notes）：①全史无 era；②毛额冒净/旧列；③部分对齐缺腿。
- **实测量化（本机 `mode=ro`）**：全史无谓词 `SUM(COALESCE(pnl_net,realized_pnl))=+8065.39`(n=1351) vs ERA+A9 `−5266.90`(n=989) ⇒ **符号翻转**；era 内毛额 `−637.72` vs 净额 `−5266.90`（fees 4629.12）⇒ **毛/净差 7.3x**；30 日窗（okr_status 同条件）加不加谓词 **逐值相同**（n=169, net=−4135.23, wins=124）。
- **SQL 惯用语与 net_basis 合同冲突**：13 个"已对齐"点用 `COALESCE(pnl_net, realized_pnl)`，该式在 `pnl_net IS NULL ∧ realized_pnl NOT NULL` 时会**用毛额冒充净额**（违反 net_basis 规则 3）。实测当前 era 内此类行 **0**（era 993 行，`pnl_net IS NULL` 3 行且 `realized_pnl` 亦 NULL；era 已平仓行 0）⇒ 今日零差，但结构上是定时炸弹。

### 2.2 目标架构（放哪：`app/core/db_utils.py`，不建视图）

在既有 SSOT 旁**新增三件**（不新建模块、不新建 DB 对象）：

1. `NET_PNL_SQL`＋`net_pnl_expr(conn)`：净额表达式 SSOT，语义**照 net_basis 合同**（可测则 `pnl_net`；否则仅当毛+费均已知才 `realized_pnl - COALESCE(fees_est,0)`；否则 NULL），缺列 fail-open 退回 `COALESCE(pnl_net,realized_pnl)` 并注记。
2. `PERF_WHERE(conn)`＝`era_clean_where(conn) + a9_clean_where(conn)` 的**唯一组合入口**（现有 24 个消费方逐步改调它，两处分别调的写法保留兼容）。
3. `dual_caliber(conn, sql_body)`：一次返回 `clean` 与 `incl_polluted` 两口径＋`delta`，供 A9 判据"必须并列含/不含两口径"（`ADJUDICATED-CRITERIA.md:21`）落地为代码而非注释。

**显式否决"持久化 SQL VIEW"**（三条理由）：①视图是 DB 内 schema 对象，不入 git ⇒ 与"谓词 SSOT 在代码里＋`tests/test_era_caliber.py:46` 钉边界"的既有治理相悖，会造出第二真源；②view 无法表达"缺列 fail-open"（旧库/备份/fixture 会直接 `no such column`，而 `a9_clean_where`/`era_clean_where` 的 fail-open 是 2026-09-26 实测踩坑后的刻意取舍）；③view 定义漂移不可回滚（回滚代码≠回滚 DB）。可选折中：连接期 `CREATE TEMP VIEW`（每连接、零迁移），仅在批 2 之后按需评估。

### 2.3 迁移分批策略

| 批 | 范围 | 门 | 数值影响 |
|---|---|---|---|
| **批 0（零差先行）** | 近窗报表/复盘/prompt 历史块中，加谓词后**当前窗逐值不变**的点 | 双跑对拍逐字节/逐字段相等 | 0（只关结构性暴露面） |
| **批 1（有差·报表/复盘）** | 全史或跨 7/1 边界的报表、dashboard、周月报 | 双口径并列输出＋`ADJUDICATED-CRITERIA` 同步＋**用户裁** | 数字会变（可能翻符号）⇒ 必须并列展示旧口径 |
| **批 2（有差·prompt 历史块）** | `memory_injector.py:310`、`thesis_inferer.py:207`、`deep_target_analysis.py:50`、`agent_bridge.py:856` | **影子先行**（LLM 输入变化＝行为相邻；LLM 不进判分层，故只影响 prompt 上下文，不改门） | prompt 文本变⇒须双跑窗 ≥5 ET 日（A5） |
| **豁免不动** | census 16 点（风控当日盈亏/资金对账 11＋费用标定 5，含 `absolute_circuit_breaker.py:191/197/203`、`dashboard.py:882`、`post_market_audit.py:112`） | 仅补"豁免注释留痕"（A10 要求），**不改谓词** | 0 |
| **门禁层不动** | `pre_entry_gate.py:104`（入场前门）、`performance_decay.py:28`（喂信号权重）、`signal_validator.py:303` | 本批不迁；如需迁＝行为变更，独立 DEB＋影子＋用户裁 | — |
| **冻结副本不动** | tests 钉住的逐字谓词副本（`tail_attribution`、`s1_arm` B23 等，census §9.1 勘误） | 保持逐字，不改为 import | 0 |

### 2.4 首批候选（3–5 个最安全，从 census 50 点挑）

| # | 位点 | 为什么最安全 | 验证 |
|---|---|---|---|
| 1 | `scripts/okr_status.py:103`（含 :128/:145/:174/:563） | 净口径已对齐，仅缺谓词；30 日滚动窗**实测加谓词逐值相同**（n=169/net −4135.23/wins 124）；scripts-only 零重启 | 同窗双跑 JSON 逐字节 |
| 2 | `scripts/exit_scorecard.py:241` | 同型（docstring 自述与 okr_status 对齐）；周判分报表，非门；`--since/--days` 参数化窗 | 同窗双跑；额外跑 `--since 2026-06-01` 验有差路径的并列输出 |
| 3 | `app/review/review_orchestrator.py:548`（14 日趋势，出场日归集） | 近窗 era 恒真、净口径已对齐；**但属 app/ ⇒ 须重启**，排在 1/2 之后单独一批 | 同日期双跑比对 `daily` 数组逐字段 |
| 4 | `app/plan/llm_validator.py:516` | 代码注释已声明"只供 prompt 输入，n<30 永不硬拦入场"（七律⑤），净口径已对齐、仅缺谓词 | 同标的同窗双跑；确认无门读它 |
| 5 | `scripts/first_night_gate_report.py:51` | **标签说谎型**：毛额 `realized_pnl` 被输出为"净PnL"；单日窗 era 恒真 ⇒ 修的是字段不是窗；scripts-only | 修前/修后同日输出对照，差额须等于当日 `fees_est` 合计 |

排序理由：1/2/5 是 scripts-only（零重启、零交易进程影响）；3/4 属 app/（各自独立批＋重启审批）。**一次一变量 ⇒ 每批只动一处。**

### 2.5 口径变更的裁决接线

改谓词/改边界＝重新裁决（A9/A10 原文）。接线：①任何批 1/批 2 迁移，PR 内必须同时给出 `docs/ADJUDICATED-CRITERIA.md:21-22` 的**变更行草案**（或不需变更的论证）；②`tests/test_era_caliber.py:46`（`CURRENT_ERA_START == "2026-07-01"`）是钉子，改边界必先改判据再改钉子；③新增落库/输出字段带基数自检＋单位声明（军规 2026-07-27 / 2026-09-02）——`dual_caliber` 的 `delta` 字段须有 distinct 体检，防"双口径塌缩成同一数"假绿；④批 1 输出必须**并列旧口径**（不静默换尺子），先例：`app/review/metric_caliber.py` 的三口径并列。

### 2.6 爆炸半径与验证

- 分级：报表/复盘 **L1**（读数变化，无交易路径）；prompt 历史块 **L2**（LLM 输入）；门禁/信号权重 **L3**（本批不动）；`unified_trade_metrics.py:106`（自谓"单一真相源"却读毛额，下游含复盘/OKR/Dashboard）**L2 且高扇出** ⇒ 单独一批，必须先枚举其调用方再动。
- 验证法：每点"迁移前/迁移后同参数双跑"，零差批要求逐字节（`cmp`），有差批要求①旧口径仍并列可见②`delta` 与手工 SQL 复算一致③契约测试钉住"缺列 fail-open"与"NULL 净额不得当 0"。
- 回滚：每点独立 `git checkout <file>`；scripts 批零重启；app 批须重启＋启动冒烟 8/8。

---

## 3. A3 · 存储生命周期

### 3.1 A3-1 `event_stream.db`（729MB）：先收窗，再压写侧，不删行

零消费者证据（迁移安全性的核心）：`raw_artifact` 的**读取方＝0**——仓内只有写方（`app/event_stream/sources/*.py`、`store.py:131-150 append_raw_event`）、保留脚本（`scripts/event_stream_retention.py:51-62`）、计数（`store.py:282`、`scripts/event_stream_report.py:39`）、测试（`tests/test_event_stream_retention.py:39/56`）。行本身是 `raw_id` 幂等 dedup 基座（RFC-146 B3 明确"行全保留"）⇒ **只动正文，不动行**。

| 阶段 | 做法 | 预期 | 半径/回滚 |
|---|---|---|---|
| **E1 窗内分源收窗** | retention 增 per-source body 窗：`GOOGLE_NEWS_RSS` 3d，其余维持 14d；行保留、只置空正文 | 立即回收 ~450MB（in-14d GOOGLE 565.5MB × 11/14） | scripts-only，零重启；回滚＝改回单一 14d 参数 |
| **E2 写侧无损压缩** | `raw_artifact` 存 `z64:` 前缀＋base64(zlib)；读侧（retention/report/tests）按前缀解码，**无前缀 fail-open 当纯文本**；一次性回填再压缩存量窗内行 | 实测比：zlib **21.1%**、lzma 18.9%、zlib+base64（TEXT 安全，不改列类型）**28.1%** ⇒ 673MB→~190MB | app/ 改（写方 `sources/*.py` 4 文件＋`store.py`）＋回填脚本；**零交易服务重启**——实测 `app/event_stream` 的包外消费方全是 cron 脚本（`scripts/event_stream_ingest.py` crontab:381、`scripts/da_event_context_shadow.py` crontab:429、`scripts/llm_universe_scan.py:1758`、`scripts/event_stream_ue_check.py:14`），交易进程不 import；解码路径须与写侧**同批**落地（否则旧行不可读）；回滚＝写方去压缩＋回填解压（无损可逆，逐行 `payload_hash` 校验） |
| **E3 尺寸护栏** | retention 增"窗内正文总量 > 阈值 ⇒ 走 push hub 告警"（无料不推） | 平台漂移可见 | scripts-only；回滚删阈值行 |
| **E4（可选·须裁）** | 只存 per-item 片段而非整份响应 | ~50–100x | **改变取证语义**（丢整份响应可复核性）⇒ 须用户裁，本设计不推荐先做 |

不做：`VACUUM` 已在周日 cron:375；`auto_vacuum` 不改（改需重建 1.3G 表）；备份侧已 strip（`db_backup.sh:30-38`），不动。

### 3.2 A3-2 `exit_staging_shadow.jsonl`：**推荐 Option 0（不动）**，checkpoint 撤回

- Option 0（推荐）：本项**关闭**，把实测（4.10s / 31.4MB / 97.9% 死行 / 写侧已修 / 修后 ~150KB/d）落档为本节，作为"不做"的证据。理由：收益≈0（省 4s、省 0MB），而 checkpoint 引入"已平仓＝不可变"假依赖（29 个 `UPDATE trade_records` 位点）⇒ 负期望。
- Option 1（若用户仍要收 129MB）：**死行隔离而非删除**——把 `symbol==""` 的 346,684 行原样 gzip 到 `data/shadow/quarantine/exit_staging_shadow_2026-11-11_symbol_empty.jsonl.gz`（129MB→预计 ~8MB），主文件重写为剩余 7,706 行；**尊重注册表"只留审计不删除"**（行被保留，只换载体）。
  - 计数连续性：`intake.rows_total/rows_invalid` 会随之变（当前产物 `rows_total=354292, rows_invalid=346684`，`data/shadow/exit_staging_shadow_settle.json`）⇒ 必须同时落 sidecar `intake_baseline.json` 记录被隔离量，结算器输出 `intake` 时**加回基线**，保证产物字段与 RFC-188 预注册口径连续（否则＝偷偷改判据分母）。
  - 门：`primary.paired_n` 等判据字段必须**逐字节不变**（隔离行 100% 被拒，不参与任何配对）；双跑对拍隔离前/后产物，允许差异仅在 `intake.*` 且差额恰等于 sidecar 基线。
  - 回滚：`cat quarantine.gz | gunzip >> 主文件` 复原（顺序无关，因结算器按 trade_id 分组）；或 git 无关（数据文件），故须先做全文件 sha256 快照。

### 3.3 A3-3 `disk_cleanup.sh` FTSeek 段迁仓内版本化

- 现状：`/opt/ftseek/scripts/disk_cleanup.sh`（277 行，仓外非 git，crontab:第 1 段 `0 4 * * *`）。FTSeek-US 相关段：§4 日志轮转（:64-88，含 `/opt/ftseek/FTSeek-US/logs/*.log` 7 天/20MB）、§5 WAL checkpoint（:89-110）、§6 备份保留（:111-132，`data/backups` 日期目录留 7 天＋散落 .db 留 5）、§7.5 OpenD 日志（:141-164）；§7.6 Qoder 日志（:165-200）属工具面。
- 设计：新增 `ops/disk_cleanup_ftseek_us.sh`（**只含 FTSeek-US 段**，逐字搬迁＋默认 `--dry-run`＋`safe_rm` 语义保留＋每段带"删的是什么/为什么安全/回滚"注释），仓外原脚本改为薄壳 `bash /opt/ftseek/FTSeek-US/ops/disk_cleanup_ftseek_us.sh --execute`（系统段 §1–§3/§7/§7.6 留在仓外）。
- 收益：删除逻辑入 git（可 review/可回滚/可 blame）；与 `scripts/data_retention.py`（仓内、04:20 cron）形成一致的"仓内版本化保留策略"面。
- 门：**任何删除面变更须先过六面审计**（§4）；本阶段只搬迁不改判据（保留天数/大小阈值逐字不变），改阈值另批。
- 回滚：仓外脚本还原为原 277 行（搬迁前先 `cp` 全量备份到 `/opt/ftseek/backups/`，与 crontab 备份同律）。

### 3.4 六面零引用审计清单（本设计**只列清单，不执行删除**）

对每个待退役/待清理目标（E1/E2 的旧正文、Option 1 的死行、§3.3 的仓外脚本段），实施前必须逐面留证（`.agents/skills/six-surface-zero-ref/SKILL.md` 证据合同：六行表 + 精确命令 + 命中分类；不可读＝未解决，不得声称零）：

| # | 面 | 命令（示例，按目标替换字面量） | 停止条件 |
|---|---|---|---|
| 1 | 仓内引用 | `grep -rn "raw_artifact\|FROM raw_events" --include=*.py app/ scripts/ tests/`；目标名/模块路径/文件 stem/键名各查一遍，含 `archive/` | 命中活跃消费方 |
| 2 | crontab | `crontab -l`、`/etc/crontab`、`/etc/cron.d/*`、`docs/references/` 台账基线 | 命中 |
| 3 | systemd | `systemctl cat ftseek-us`、`grep -rn <literal> /etc/systemd/system` | 命中 |
| 4 | Hermes prompt | `grep -c <literal> /root/.hermes/cron/jobs.json`（含 `script`/`prompt` 两字段；本机 43 job） | 命中 |
| 5 | git hooks | `grep -rn <literal> .git/hooks`（非 sample） | 命中（先例：`check_undefined_names.py` 被 pre-commit §5.5 引用却被当零引用归档，门禁静默失效 ~40 天） |
| 6 | 调度器/动态字符串面 | 追 `_load_script_module`/`importlib`/`import_module`/`getattr` 派发点；YAML 键另查 `app/config_mgmt/validator.py REQUIRED_KEYS`、`app/core/config_audit.py _AUDIT_ITEMS`、`app/core/config_defaults.py CRITICAL_KEYS` | 命中或不可判 |

补充（本仓特有第七面，建议纳入）：**判据/注册表面**——`app/playbook/shadow_registry.py`（data_path/eval_script/count_mode）、`docs/ADJUDICATED-CRITERIA.md`、预注册 RFC 的分母字段。A3-2 的 `intake.*` 即属此面（§3.2 已给连续性方案）。

---

## 4. 与在办项的冲突核（实施排序前提）

- **不冲突**：T1/D1 已部署（`b7a08b06b`，MainPID 439220，冒烟 8/8）；D4 影子IO 已实施（late_fill 整文件严格 decode＋三影子账本 sha256 去重）；D2/D3 record-only 仪器已部署**默认关**（`ENTRY_CONFIRM_QUOTE_PATH_SHADOW` / `FULL_CONTEXT_REUSE_SHADOW`）；GC P4 边界＝仅非生产 dev 资源；S2 明确不动。
- **有依赖，须排序**：①A1 的收益不得与 D2/D3 混算（勘误 1：停顿主源在 Prewarm/full-context，属 D2/D3 链）；②A1-P5 并发闸与 S1 遗留的"06:38 并发窗内存观测待验"（DEB §8.3）是同一件事，建议合并为一次观测批；③A2 批 2（prompt 历史块）与 D2/D3 仪器激活窗重叠时，**一次一变量 ⇒ 不得同窗**；④A3-E2 写侧压缩与 `event_stream_ingest.py` cron（`4-59/5`）同链，改前须确认 ingest 无他人 WIP。
- **本设计不触**：交易门/阈值/仓位/REAL、判分层（LLM 不进）、S2、任何注册表判据分母（A3-2 明确保连续）。

## 5. 待验证假设与验证方法（各自可判真伪，实施方去跑）

| 编号 | 假设 | 验证方法（只读/低风险） | 若为假 |
|---|---|---|---|
| **H-A1-1** | v1 memory cgroup 的 `memory.high`/`memory.low` backport **真被内核执行**（不只是文件存在） | 建临时 cgroup `/sys/fs/cgroup/memory/ftseek_probe_$$`，写 `memory.high=64M`，在其内跑 `python -c` 分配 256MB，观察 `memory.stat` 的 throttle 计数/`nr_throttled` 与 RSS 曲线；**探完即删**（不碰 ftseek-us.service） | A1 §1.6 软保护整段作废，只保留"迁出重活＋worker 硬帽（`MemoryLimit`，v1 原生生效）" |
| **H-A1-2** | H1（停顿＝开盘洪峰）与 H2（user.slice 挤占）二者谁是主因 | H1：把 ≥800ms 停顿时刻换算 ET 后与 09:30 开盘对齐（本文档已做：主簇在 08:0x/09:49-10:11/16:01-17:30 ET，**不在 09:30 那一分钟**）；H2：05:00–06:30 CST 每 5min 采 `systemctl show user.slice -p MemoryCurrent` ＋ `free -m` ＋交易进程 `VmSwap`，看 cron 簇起时 VmSwap 是否阶跃 | 若 H2 成立 ⇒ A1-P5 并发闸优先级升到 P2 之前；若都不成立 ⇒ 停顿主源在 full-context 重算（D2/D3），A1 只按"scan_loop 占用"论证 |
| **H-A1-3** | 迁出后 `MemoryManager` 陈旧是唯一跨进程状态断裂点 | `grep -rn "get_memory_manager\|memory_file" --include=*.py app/ scripts/`＋对 `data/memory/us.json`、`~/.hermes/ftseek/memory/us.json` 各列读写方；再核 `LessonInjector` 是否缓存（`app/review/lesson_injector.py:101 load_active_lessons` 是否每次现查） | 发现其它进程内缓存 ⇒ P1 前置项扩面，未扩面前不得进 P3 |
| **H-A2-1** | 批 0 各点"加谓词零差"在当前窗成立 | 每点迁移前用同参数双跑（本文档已对 `okr_status` 30d 窗实测零差）；`exit_scorecard`/`review_orchestrator:548`/`llm_validator:516` 各自跑一遍并列 SQL | 有差 ⇒ 该点降级到批 1（双口径并列＋用户裁） |
| **H-A2-2** | `unified_trade_metrics.py:106` 的扇出可枚举且不含交易门 | `grep -rn "unified_trade_metrics\|TradeStats" --include=*.py app/ scripts/ web*` 逐命中分类（活跃消费方/定义/文档） | 命中门/风控 ⇒ 本项冻结，另立 DEB |
| **H-A3-1** | `raw_artifact` 零消费方（E1/E2 安全前提） | §3.4 六面＋第七面全跑一遍（字面量：`raw_artifact`、`raw_events`、`event_stream.db`） | 任一命中 ⇒ E2 回填压缩暂停，只做 E1 收窗 |
| **H-A3-2** | Option 1 隔离后判据字段逐字节不变 | 隔离前 `sha256sum` 主文件＋产物；隔离后双跑结算器，`cmp` 产物，差异只允许出现在 `intake.*` 且等于 sidecar 基线 | 有其它字段差 ⇒ 立即复原（gunzip 回灌），关闭 Option 1 |
| **H-A3-3** | 06:30–06:44 CST 并发窗确实构成内存压力（A1-P5 的必要性） | 连续 3 个自然日在 06:28–06:46 每 30s 采 `free -m`、`systemctl show ftseek-us -p MemoryCurrent`、交易进程 `VmSwap`、各 settler `/usr/bin/time -v` 峰值（可临时在 cron 行加 `-v` 重定向，属观测不改逻辑） | 无压力 ⇒ P5 降为"可选加固"，不占审批额度 |

## 6. 本批边界与凭据

- 改动面：**仅新建本文件**（`docs/debates/DEB-20261211-arch-batch-a1-a2-a3-design.md`）。零 app//scripts//config/cron/env/unit/Hermes job/注册表变更，零重启，零推送，零交易 DB 写（全部 sqlite 连接为 `mode=ro`），零行情 API 调用。
- 实测留痕：结算器基线产物写在 `/tmp/a3bench/out.json`、`/tmp/a3bench/out2.json`（仓外临时目录）；DB 副本 `/tmp/a3bench/ftseek_us.db`。**生产 `data/shadow/exit_staging_shadow_settle.json` 未被本批改写**（结算器以 `--out /tmp/...` 运行）。
- 未验证：§5 全部 H 项；A1 P0 的职责去重表尚未逐 job 展开（仅给出 4 载体清单与时刻）；E2 压缩比为 60 行样本外推，未按源分层全量复算；Option 1 的 gzip 后体积（~8MB）为估算未实跑。
- 裁决请求（用户）：①A1 是否先做 P0 去重裁（迁出 vs 并入 Hermes）；②A1 §1.6 内存载体形态（v1 直写 vs 迁 unified cgroup＝需宿主重启 vs 只做 worker 硬帽）；③A2 批 0 五点是否按 1→2→5→3→4 顺序逐点批；④A3-2 采 Option 0（不动）还是 Option 1（隔离）；⑤A3-1 E1/E2 是否同批（建议分开，E1 先行）。

## 7. 实施记录（滚动追加）

### 7.1 A2 批0 点1 okr_status（2026-12-11 已实施，用户「除了S2其他授权执行」）
- 改动：`app/core/db_utils.py` 仅新增 `perf_where(conn, alias="")`（era+A9 唯一组合入口，alias 供 JOIN 限定）；`scripts/okr_status.py` 5 查询 WHERE 内插谓词（q5 signal_attribution 用 `tr` 限定版），_NET/输出键零改动。
- 零差门：冻结窗 SQL 级 5 查询加谓词前后逐值零差（q2/q5 GROUP BY 正确 placement；**勘误：验证脚本曾把谓词误拼到 GROUP BY 之后致假差异，已纠正**）；全脚本原版/新版双跑 JSON 除时间戳全等（rc 均 0）；生产 okr_latest.json/okr_history.jsonl 双跑后复原备份，零留痕。
- 测试：tests/test_perf_where.py 4 例（组合/fail-open/alias 限定/合成零差+排除生效）＋test_era_caliber.py 4 例＝8 绿。
- 生效方式：db_utils 新增函数运行中服务不调用⇒零行为变更无需重启；okr_status 独立进程下次运行即生效。回滚＝git checkout 两文件。
- 未做：点 2/5（exit_scorecard/first_night_gate_report）与点 3/4（app/ 须重启批）按 §2.4 排序另批；批1/批2 有差迁移须双口径并列＋用户裁。

### 7.2 A2 批0 点2 exit_scorecard · 核验后降级批1（2026-12-11，未实施）
- 实测（mode=ro，谓词正确 placement 于 ORDER BY 前）：默认 30 天窗 189→189 行**逐值零差**；但 `--since 2026-06-01` 1025→987、`2026-07-01` 993→987、`2026-07-11` 954→948（era 前 6 行＋A9 测试批被剔）。
- 按 H-A2-1 门「有差⇒降级批1」：**不静默迁移**；批1 实施须双口径并列输出＋ADJUDICATED-CRITERIA 同步＋用户裁。exit_scorecard.py 零改动。
- 验证过程勘误：首轮对拍曾把谓词误拼到 ORDER BY 之后（SQLite 解析为布尔排序表达式）致 170 行假序差，multiset 相等暴露后纠正——与点1 的 GROUP BY 假差异同型，**对拍拼接必须谓词在 WHERE 内**。

### 7.3 A2 批0 点5 first_night_gate_report · 已实施（2026-12-11）
- 改动：仅显示层——"净PnL" header 从毛额改 net_basis 合同口径（pnl_net 优先/毛+费均已知才回算/双缺不冒净＋"另N笔净额不可算未计入"注记）；SELECT 增 pnl_net/fees_est。**判据1 水下容差、判据4 TIME_EXIT 桶（>-100 门）的 realized_pnl 用法冻结未动**。
- 验证：6 交易日双跑 header 差额==当日 fees_est 合计（±0.15 舍入内全 match）；非 header 输出逐字相同；tests/test_first_night_net_label.py 3 例（净口径/双缺不冒净/门冻结/差额=费用）绿。
- 生效：独立脚本下次运行即生效，零重启。回滚＝git checkout 该文件。

---

## 8. P0 职责去重表（2026-12-11 亲核实测；§1.2 前置项，用户已授权按建议执行）

- 边界：本节仅只读核查（jobs.json/代码/日志/产物文件，sqlite 未连接写）＋追加本节。**零代码/config/cron/Hermes job 改动，零重启，零 DB 写，零推送，零行情 API**。方向建议只建议不实施（§8.4）。
- 方法：逐 job 读 `/root/.hermes/cron/jobs.json` 的 prompt/script 字段 → 追 carrier 与子脚本实际调用链 → 对产物/推送/写库逐一定位 file:line；进程内链按 §1.1 逐行复核；当日实跑凭据取 `logs/ftseek_us.log`（12-11 05:30:17→05:32:25 CST 复盘窗）。

### 8.0 两条新勘误（推翻 §1.2/§1.4 的两个前提，先纠偏再去重）

**勘误 5：`data/memory/us.json` 不存在——全仓只有一个 us.json。**
- 实测 `ls /opt/ftseek/FTSeek-US/data/memory` → No such file or directory；真实文件＝`/root/.hermes/ftseek/memory/us.json`（33,666B，mtime 2026-12-11 05:32，与当日复盘窗吻合）。
- `app/core/memory_manager.py:30-35`：`memory_dir` 缺省＝`~/.hermes/ftseek/memory`；全仓 grep `MemoryManager(`/`get_memory_manager(` **零调用方传自定义 memory_dir**（唯一构造点 :281 透传 None）。
- ⇒ §1.2 表第 3 行的「`data/memory/us.json`」与 §1.4 第 3 条的「另一个 us.json」**是同一个文件**；「两个 us.json 以免改错」的前提不成立。`FTSEEK_MEMORY_FILE`（review_orchestrator.py:44 / memory_injector.py:31）与 MemoryManager 缺省路径指向同一文件。本节去重表按真实路径书写。

**勘误 6：us.json「唯一写方＝orchestrator update_from_attribution」不成立——agent_bridge 是同文件的第二写方族。**
- `app/llm/agent_bridge.py:300-301`：构造时 `self._memory = self._load_memory()` 读同一 us.json，**同样是永不重载的进程级快照**（单例 :1388 `get_agent_bridge`）。
- 写路径三条（均经 `_save_memory` :347-355 整份覆写）：
  1. `add_tagged_lesson`（:898-933）← `app/risk/position_exit_monitor.py:2176`（`_execute_exit` :2083 内，每次平仓调用）——**结构活、实测 dormant**：近 4 日日志「标签记忆已存储」=0、「Close confirmed」=0（当前出场主路径不走 `ExitMonitor._execute_exit`，根因未逐路径核，见 §8.5）。
  2. `_update_memory`（:771-820）← Hermes 响应 `memory_updates`：EOD 响应消费 `scheduler_triggers.py:454/:440-463`、盘前计划响应 :1079、EOD 响应 :1346——**实测 dormant**：requests 每日堆积（最新 `eod_us_20261211_053225.json`），responses 停在 **2026-06-13**；jobs.json 全量扫描无任何消费 `ftseek/requests` 的 job，`cron/external-workers/` 为空。
  3. `update_performance`（:1372-1381）——全仓 grep **零外部调用方**。
- 另有手工写方：`scripts/migrate_us_memory_current_era.py`（一次性时代迁移，原子写＋备份，非常驻）。
- ⇒ 迁出后若任一路径复活，agent_bridge 持旧快照整份覆写 ⇒ **与 MemoryManager 同型的丢更新风险**；P1 前置项必须扩面（§8.3 结论）。

### 8.1 四载体实际调用链与产出（jobs.json 字段亲核）

| 载体 | jobs.json 关键字段 | 实际调用链 | 实际写盘/写库 | 推送面 |
|---|---|---|---|---|
| `7a40dd7c9e94` 盘后综合复盘 | `no_agent=false`, model=qwen3.7-max, cron `0 5 * * 2-6`, deliver=`feishu:oc_a093…`, toolsets=[terminal,file,delegation], last_status=ok(12-11) | prompt Step1-12 逐脚本：post_market_audit / daily_direction_attribution / daily_alert_summary(--no-feishu) / okr_status＋ShadowTracker / signal_ic / live_reconcile_check / factor_neg_edge_shadow / entry_window_cohort / **daily_violation_scan**＋intraday_loss_breaker_shadow / **review_bundle --print-push** | `okr_latest.json`＋`okr_history.jsonl`（okr_status.py:653/675-676）；`reconcile_live.jsonl`(:165/177)；neg_edge jsonl(:127)；violation 心跳 log；**lessons 表＋lesson_gates**（daily_violation_scan.py:337 INSERT / :366,:383 UPDATE / :402 RETIRED，`source_type='violation_scan'` :28）；`bundle_<date>.json`（Step12 --print-push 也走 run() 落盘，review_bundle.py:139-145/208，16:07 ET 快照） | **整份报告推 feishu**（agent 最终回复）＋Step12 原样转贴判决书白话（prompt 明示「判决书唯一推送面」） |
| `3a6c83bbd84c` DA 复盘+记忆 | `no_agent=true`, script=`deep_analysis_review_carrier.py`, cron `0 5 * * 2-6`, last_status=ok(12-11) | carrier（ops/hermes/deep_analysis_review_carrier.py:51-56）→ skill scripts：feedback_loop.py → **strategy_memory.db**（`data/strategy_memory.db`，strategy_memory.py:28；pattern/symbol 全量重建 :198-284＋lesson_log append :488）；deadfetus_collector / dc_calibration_collector / deadfetus_adjudicator（jsonl/json 记账） | strategy_memory.db 三表；deadfetus/dc_calibration 样本 jsonl。**不写 lessons 表、不写 us.json、不写 config**（`_write_exit_param_override` 2026-07-11 已退役，feedback_loop.py:398/489） | 成功 **[SILENT]**（2026-07-28 推送去重裁决）；仅失败/裁决触发时输出 |
| **进程内 check_daily_review** | —（scheduler_triggers.py:472，hour≥16 ET，文件幂等 :498-513） | :514-516 generate_daily_review＋_push_review_text → :530 orchestrator.run_daily(push_report=False)（辩论 3×2＋Arbiter；:1753 _extract_lessons→:1915 INSERT；:1772 update_from_attribution→us.json；:1780 issue_extractor）→ :534-537 llm_issues 注入 review → :577 run_review_loop（IssueDetector＋ActionExecutor＋ExperienceAccumulator :1116-1117→:363 INSERT）→ :614 validate_lessons（:331 UPDATE） | `daily_review_<date>.json`＋Obsidian 双写（daily_review.py:1734-1790）；**lessons 表**（orchestrator/experience/auto 行＋验证更新）；**us.json**（memory_manager.py:83-92 save）；config（ActionExecutor→ConfigWriter，当日未触发） | 日报（hub，dedup_key=`review:日报:<title>`，:1096-1117）；**次日提示 :596 与教训验证 :622 走 notifier.send_text 直连**（存量路径，非 hub；当日实测经钉钉通道发出） |
| `e86cd69ed2be` 复盘判决书 | `no_agent=true`, script=`review_bundle_carrier.py`, cron `35 6 * * 2-6`, last_status=ok(12-10) | carrier（ops/hermes/review_bundle_carrier.py:70）→ review_bundle.py --date ET当日 --vault；DB 只读（`mode=ro` :199-201） | `bundle_<date>.json`/`bundle_latest.json`/meta＋vault `REVIEW_<date>.md`（review_bundle.py:139-159）；零产物 rc4 护栏（carrier:97-101） | **默认不推**（REVIEW_BUNDLE_PUSH 关；2026-09-22 用户令）；rc0 严格静默 |

当日进程内实跑凭据（logs/ftseek_us.log）：05:30:17 开始→05:32:24 结束（**127s**，与 §1.1 的 117/136s 同量级）；「教训提取: 7 候选, 7 写入」「ExperienceAcc 提取=1 持久化=1」「改进闭环完成: **0 问题, 0 修复**」「教训验证: 有效=7, 更新=7」；us.json last_updated=05:32:24.700。

### 8.2 五项逐产出去重表（P0 核心产出）

| # | 产出 | 判定 | 证据与「是否同物」 |
|---|---|---|---|
| 1 | **日报文本推送** | **职责重叠，非同一物**（与 `7a40dd7c9e94`） | 进程内＝DailyReviewGenerator 评分/6维日报（scheduler_triggers.py:514-516，hub 路径）＋次日提示(:589-596)/教训验证(:621-626)两条 notifier 直连小推；Hermes 7a40＝审计脚本＋LLM 综合报告（05:00 CST）＋Step12 判决书白话转贴。**数据源/生成方式/内容均不同，不是同物重复**，但同一盘后注意力面每日收 ≥2 份长报告＝事实上的双日报。3a6c 成功静默、e86c 默认不推 ⇒ 无第三份。Step12 与 e86c 的 bundle 是**同物两时刻**（16:07 快照 vs 18:35 复算，prompt 已明示以 18:35 为准） |
| 2 | **lessons 表写入** | **非独有——今日已是双写方**（与 `7a40dd7c9e94` Step11 同表不同行） | 进程内写：review_orchestrator.py:1915（source_type=review_orchestrator）＋experience_accumulator.py:363＋lesson_injector.py:445 INSERT/:331 验证 UPDATE/:474 归档；Hermes 写：daily_violation_scan.py:337/366/383/402（source_type='violation_scan' 生命周期行＋lesson_gates）。**同表互补行，语义不重复**；时刻错峰（05:00 vs 05:30 CST）但无锁，WAL+busy_timeout 已具备（§1.4）。注意：3a6c 的 lesson_log 在 **strategy_memory.db**（另一 DB 另一表，喂 DA signal_gate.get_strategy_hint :106），与 lessons 表**不同物** |
| 3 | **us.json 更新**（真实路径 `~/.hermes/ftseek/memory/us.json`，勘误 5） | **独有（仅进程内）**，但进程内写方不唯一（勘误 6） | 活写方＝orchestrator:1772→memory_manager.save（当日实测）；dormant 写方＝agent_bridge 三路径（position_exit_monitor:2176 / EOD 响应消费 / update_performance 零调用）。**四个 Hermes 载体均不写此文件**（feedback_loop 写 strategy_memory.db，不同物；7a40 九脚本 grep 零 us.json 写） |
| 4 | **llm_issues 注入** | **独有（仅进程内）** | orchestrator.py:1780 issue_extractor.extract → scheduler_triggers.py:534-537 注入 review dict → review_loop IssueDetector/ActionExecutor 消费。Hermes 7a40 报告的「行动项≤3条 P0/P1/P2」只是**给人看的文本建议**，无注入、无执行、不落 llm_issues 结构 ⇒ 不同物 |
| 5 | **ActionExecutor 配置写** | **独有（仅进程内）** | review_loop.py:369-505（SAFETY_BOUNDS :379-382 含 MAX_POSITION_PER_SYMBOL；ConfigWriter.update_param :487）。7a40 全部九脚本＋3a6c 四脚本 grep **零 unified_config 写**（violation_scan 只写 lessons/lesson_gates；neg_edge/breaker 均 record-only）。风险提示：7a40 是 **agent 模式带 file/terminal 工具**，「不自动改参」仅靠 prompt 纪律约束，非结构隔离 |

### 8.3 H-A1-3 核查：迁出后陈旧点是否唯一

**get_memory_manager/memory_file 全部消费方（grep 全仓 *.py）**：
- `get_memory_manager`：review_orchestrator.py:1761（写入口）＋llm_pipeline.py:1060-1062（读，盘前计划 prompt，LLMStrategyLoop 活路径）＋tests/test_push_governance_20261018.py:98（monkeypatch）。scripts/ops 零消费。
- `memory_file`/`FTSEEK_MEMORY_FILE`：memory_manager.py:35、memory_injector.py:31/39/254-257、review_orchestrator.py:44/463/2465、agent_bridge.py:300（MEMORY_DIR 拼接，同路径）。

**us.json 读写方清单（单文件，勘误 5）**：

| 方 | 位点 | 读/写 | 新鲜度 |
|---|---|---|---|
| MemoryManager 单例 | memory_manager.py:39 构造读盘；:83 save 整份覆写 | 写（orchestrator:1772 触发）＋读（get_context_for_prompt） | **永不重载**（:278-282 单例）⇒ 迁出后陈旧至重启 |
| llm_pipeline 盘前计划 | llm_pipeline.py:1060-1062 | 读（经上行单例） | 同上，**活路径 L3** |
| MemoryInjector（辩论） | memory_injector.py:252-262 现读；**但 inject() 有 300s TTL 缓存**（:37-42 cache_ttl=300，:59-62 命中即返） | 读（debate_planner.py:109-110 消费） | 陈旧 **≤5min 有界**——§1.4 第 3 条「读侧每次现读」只在 _load_us_memory 函数层成立，inject 层有缓存，须落档 |
| orchestrator 自身 | :463 _build_memory_context / :2465 _verify_memory_evidence | 读 | 每次现 open，跨进程安全 |
| agent_bridge 单例 | :301 构造快照；_format_memory_for_prompt :822 / search_lessons :935 读快照；_save_memory :347 整份覆写 | 读＋写（三路径，§8.0 勘误 6） | **永不重载**；scheduler_triggers.py:431 的 search_lessons 返回值被丢弃（battle_plan={} 注释「断线」）＝死读 |
| 迁移脚本 | scripts/migrate_us_memory_current_era.py | 写（手工一次性） | 原子写＋备份 |

**LessonInjector 缓存核查**：`load_active_lessons`（lesson_injector.py:101-131）**每次现查 SQL，无进程内缓存**；generate_trade_constraints(:190)/battle_plan 注入(:140)/get_next_day_hints(:505) 均经它；signal_pipeline.py:284 每轮扫描刷新 `_lesson_constraints`；pre_trade_check.py:525（交易门）每次现查 ⇒ **lessons 面跨进程安全**（WAL 前提已在 §1.4）。

**结论：H-A1-3 按原陈述为假——陈旧点不唯一。** ①MemoryManager 单例（设计已识别）；②**agent_bridge 单例快照（同文件第二写方族，设计未识别）**——今日 dormant 但结构活，出场路径或 EOD 消费一旦复活即持旧覆写；③MemoryInjector 300s TTL（有界，可接受但须写明）。**P1 前置项须扩面**：`_reload_if_changed()` 同时覆盖 MemoryManager 与 agent_bridge（或先经六面审计＋用户裁退役 agent_bridge 三写路径），未扩面前不得进 P3。另：§1.4 第 3 条「两个 us.json」表述按勘误 5 更正为单文件。

### 8.4 方向建议（只建议不实施，供用户裁「迁出 vs 并入」）

**建议＝迁出独立 worker（§1.3 方案 A），且 P1 扩面至 agent_bridge。** 理由：
1. **五项产出中三项独有且构成闭环**（llm_issues 注入→ActionExecutor→教训验证回写 lessons）：并入 Hermes 须把该闭环改写为 prompt 步骤＝逻辑变更，违反 §1.3「逻辑逐字不改」与 P2 影子等价门；迁出可原样搬迁、确定性腿可逐字段 diff。
2. **安全半径**：并入对象 7a40 是 agent 模式（file/terminal 工具），把配置自动写权放进 LLM agent＝半径扩大；no_agent worker 跑冻结代码＋SAFETY_BOUNDS 不变，半径更小（§1.9 分级维持）。
3. **并入不减载体只增 prompt 复杂度**：Hermes 侧已有自己的独有产出（strategy_memory.db 喂 DA、violation 生命周期、bundle 证据面），与进程内闭环不同物；「退役并入」实际只能并掉日报推送一项，其余三项仍须新载体承载 ⇒ 第 5 载体问题换个形态存在。
4. **lessons 双写今日已存在**（§8.2#2），迁出不新增写面，只把进程内写方挪进 worker，WAL+busy_timeout 前提不变。

**方案 B（退役并入）的成立条件**（若用户仍倾向小半径）：须先另裁退役 ActionExecutor 自动写（§1.1 明确排除在本设计外）＋接受日报评分产物消失或脚本化并入 7a40 报告——行为变更面反而更大，不建议作为 A1 首选。**双日报治理可独立拆出**：如把日报评分段脚本化并入 7a40 报告（推送面归一），worker 只留闭环——属独立推送治理议题，不与 A1 同批（一次一变量）。

### 8.5 未验证项（本节未闭环，实施方须补）

1. push hub feishu webhook（`FEISHU_WEBHOOK_URL_US`）与 Hermes deliver `oc_a093…` 是否同群未核（未读 env）⇒「双日报落在同一注意力面」按配置面推断，未实弹验证。
2. `add_tagged_lesson` 近 4 日零触发的根因：推断出场走 playbook exit_engine 而非 `ExitMonitor._execute_exit`（「Close confirmed」=0 佐证），未逐路径核出场计数；**不得据此直接判该写路径死代码**（退役须六面审计）。
3. EOD requests 消费机制是否完全退役：jobs.json 无消费 job＋responses 停 6/13＋external-workers 空，但 Hermes 主 agent 是否有其它消费面未查。
4. us.json `known_issues` 字段（orchestrator:463 读）未见写方，疑 legacy，未追。
5. ActionExecutor 历史触发率仅核当日（0 问题 0 修复）与 §1.1 近两次；未逐日回扫 config 变更审计表。
6. 7a40 Step12（16:07 ET）与 e86c（18:35 ET）同日落两份 bundle 的覆盖顺序未实跑验证（prompt 已声明以 18:35 为准，属已知设计）。

## 9. A3-E1 实施凭据＋H-A1-1 探针结果＋A3-2 关闭（2026-12-11，用户「按建议检查合理性执行优化落地」）

### 9.1 六面＋第七面零引用审计（raw_artifact 正文收窗前置，skill six-surface-zero-ref）

字面量：`raw_artifact` / `raw_events` / `event_stream.db`（含路径形）。

| 面 | 命令 | 命中 | 分类 |
|---|---|---|---|
| 1 仓内 | `grep -rn "raw_artifact" app/ scripts/ tests/ ops/ --include=*.py --include=*.sh`；非 py 面 yaml/json/sh/md | 写方5源(sec_provider:166/federal_register:141/finnhub_news:98/google_news_rss:138/sec_edgar_atom:77)＋定义(models:32/store:39,145)＋清理(retention:51-62)＋备份strip(db_backup.sh:35)＋计数(store:282/report:39)＋tests | **正文活跃消费方=0**；唯一 SELECT raw_artifact 是 retention 自身 LENGTH 计数；ue_clue_adapter 走 get_recent_canonical_events（只读 canonical，lookback 24h<3d 窗） |
| 2 crontab | `crontab -l`＋/etc/crontab＋/etc/cron.d/* | :370 retention/:375 vacuum/:381 ingest | 清理方/写方，非正文读方 |
| 3 systemd | `systemctl cat ftseek-us`＋grep /etc/systemd/system | 0 | 零 |
| 4 Hermes | jobs.json 43 job 全量 JSON 扫描 | 0 | 零（文件可读，144772B） |
| 5 git hooks | grep .git/hooks 非 sample | 0 | 零 |
| 6 动态字符串 | `_load_script_module/import_module` 派发点追＋config yaml event_stream 键 | clue 配置(:2677-2681) | canonical 读方配置，非正文 |
| 7 判据/注册表 | shadow_registry＋ADJUDICATED-CRITERIA grep | 0 | 零（raw_events 行非任何判据分母） |

结论：七面零活跃正文消费方；行是 raw_id dedup 基座全保留。审计通过后才实施。

### 9.2 E1 实施与实跑凭据
- 改动：`scripts/event_stream_retention.py` 增 `SOURCE_RETENTION_DAYS={"GOOGLE_NEWS_RSS":3}`；clean() 双窗 WHERE（非 GOOGLE 原 14d∧GOOGLE 3d，--days 更短取短）；输出增 google_rss_cutoff/days 两键（消费面仅日志）。tests 增 3 例（分源窗/短 override/dry-run），全套 6 绿。
- 实跑（2026-12-11 06:34 CST）：dry-run 887 行/436,272,572B → 实跑 **888 行/436,302,574B**（间隔 1 行新摄取）；**raw_events 16155 行全保留、canonical_events 51862 不动、GOOGLE 3d 窗内 269 行正文保留**；rc=0。文件 733MB 页进 freelist，周日 02:50 VACUUM 还盘（既有 cron 不动）。
- 回滚＝改回单一 14d（删 SOURCE_RETENTION_DAYS 特例）；**已清正文不可恢复**（审计证零消费方＋备份侧本就 strip，用户授权下执行）。

### 9.3 H-A1-1 探针＝TRUE（glm-verifier 实证）
- v1 确认（无 cgroup.controllers）；临时 cgroup ftseek_probe_476241 memory.high=64M，256MB 分配进程迁入：**oom_kill=0（节流非杀）**、Anolis backport 计数 memory.direct_reclaim_memcg_latency 总停滞 764,016ms（≥1s 事件 441 次）、RSS 封顶 ~76MB vs 无帽 280MB、无帽 1.11s vs 带帽 801s 仅完成 74MB。
- 判定：backport 真执行 ⇒ §1.6 v1 直写载体可行；**但节流极端剧烈**——交易 service 设 memory.high=600M 须留足余量并观测（P5 审批时连同 H-A1-2/H-A3-3 并发窗观测一并裁）。
- 清理确认：探针 cgroup/进程/临时文件全清，MainPID 444050 前后不变，service active，生产零触碰。

### 9.4 A3-2 关闭（Option 0）
按设计推荐与用户授权采 **Option 0 不动**：exit_staging 结算实测 4.1s/31.4MB，checkpoint 收益≈0 且引入"已平仓不可变"假依赖（29 个 UPDATE trade_records 位点）；97.9% 死行写侧已修、注册表裁「只留审计不删除」。本节即关闭凭据，Option 1 不再排期（如将来要收 129MB 另立批）。

### 9.5 A1-P0 结论引用
§8（general-purpose agent 落档）：H-A1-3 为假——陈旧点非唯一（MemoryManager＋agent_bridge 双单例＋memory_injector 300s TTL）；data/memory/us.json 不存在（仅 ~/.hermes 一份）；lessons 非进程内独有。**A1 迁出实施前 P1 须扩面 agent_bridge，且方向（迁出 vs 并入）仍待用户裁**——本轮不实施 A1 代码。

### 7.4 A2 批0 点3 review_orchestrator._build_performance_trend · 已实施（2026-12-11）
- 改动：14 日出场日趋势查询加 `perf_where(conn)`（probe 连接取谓词即关，fail-open except→""）；谓词在 GROUP BY 前；SELECT/参数序/输出键零改动。
- 零差门（生产参数＝当日）：SQL 级 **120 个复盘日**核验，2026-10-02 起逐值全等；差异仅 09-16..10-01（A9 测试批期，例 09-17 19笔/−659.49→12笔/−10.63）。功能双跑（importlib 原版/新版同 db_path）5 当前窗日期全等、09-20 历史差如预期（16→14 笔 pnl 不变＝测试批 pnl 0）。
- **历史重跑注记**：09-16..10-01 的复盘重跑读数会变（A9 预期口径修正）；如需该期双口径并列属批1 另裁。
- 测试：tests/test_performance_trend_perf_where.py 3 例（含 kimi 低危修复钉死：perf_where 异常时 probe 连接 finally 关闭＋fail-open）＋test_daily_review.py＋tests/review/＝676 passed 1 skipped。
- 部署：**已重启 2026-12-11 06:50 CST，MainPID 481805，冒烟 8/8，journal 0 Traceback/CRITICAL，持仓 AAPL7/PDD29 不变**（MPC10 已于重启前正常平仓）；重启前核在途出场 0、app/ 仅本文件。kimi 审查 verdict＝可重启上线（低危已修）。回滚＝git checkout 该文件＋重启＋冒烟。

### 7.5 A2 批0 点4 llm_validator · 核验后降级批2（2026-12-11，未实施）
- 实测：最近 5 笔查询全量 **220 symbol** 核验，**25 个旧票有差**（AEHL/BIDU/CTNT/DIA/IWM 等 era 前整段被剔，如 AEHL 2→0）；活跃 12 票零差。
- 按 H-A2-1 门「有差⇒降级」：prompt 输入属批2（LLM 输入变化＝行为相邻），须影子双跑 ≥5 ET 日（A5）＋用户裁。llm_validator.py 零改动。

## 10. A3-E2 写侧压缩＋夜间观测器 · 已实施（2026-12-11，用户「继续优化可落地方案」）

### 10.1 E2 实施凭据
- 改动：`app/event_stream/store.py` 中央压缩（唯一写入点 append_raw_event，覆盖全部 5 源）——`encode_artifact`（z64:base64(zlib-6)，空串/已压缩幂等，`EVENT_STREAM_COMPRESS=0` 停压开关）＋`decode_artifact`（无前缀 fail-open 原样，legacy 兼容）；**payload_hash/raw_id 源侧先算不受影响（dedup 基座不动）**。交易进程零 import event_stream（grep 复核）⇒零交易服务重启。
- 回填：`scripts/event_stream_compress_backfill.py`——keyset 分页（修死循环 bug：跳过行仍匹配 WHERE）、逐行 roundtrip＋payload_hash startswith 校验（兼容 [:20] 截断）才 UPDATE、--decompress 无损回滚、--dry-run/--limit、busy_timeout 30s。
- 实跑（2026-12-11 08:42 CST）：dry-run 首批 18.2→5.4MB（29.8%）→全量 **2025/2025 转换零跳过、213.7→63.5MB（29.7%）、15.8s**；行 16176/canonical 全保留；三源（GOOGLE/FINNHUB/SEC）抽样 roundtrip+hash OK。
- **写侧自然 tick 已验**：00:39 UTC 摄取行（早于回填）已 z64: 压缩＝ingest cron 新代码自然写入。文件 733MB 页进 freelist，周日 02:50 VACUUM 还盘（既有 cron）。
- 测试：tests/test_event_stream_compress.py 11 例＋retention 6＋phase1 54＝71 绿。
- **kimi 审查三处修复**：a) 明文恰以 z64: 开头误判已压缩→encode 先试 decode 验证才幂等；b) 非 UTF-8 源哈希误跳→_hash_ok 补 latin-1 回退（requests ISO-8859-1 语义）；c) limit 按批不精确＋kill-switch no-op 误计 converted→fetch_n 精确到行＋skipped_noop 单列不 UPDATE。各配回归测试。生产已回填 2025 行不受影响（修复只影响未来运行）。
- 回滚：写侧＝EVENT_STREAM_COMPRESS=0（cron ingest 下次运行生效，无重启）；存量＝--decompress（逐行校验无损还原）。

### 10.2 夜间并发窗内存观测器（H-A3-3 证据采集）
- `scripts/night_slot_memory_observer.py`＋cron `28 6 * * 2-6`（timeout 1200）：06:28–06:46 每 30s 采样宿主可用内存/服务 MemoryCurrent/VmRSS/VmSwap/重型 settler 进程 RSS → `data/shadow/night_slot_memory_observer.jsonl`；record-only 零推送零交易写；冒烟 3 样本全字段 OK。
- 用途：连续 ≥3 自然日证据供 A1-P5 并发闸与内存帽决策（H-A1-1 已证 v1 backport 真节流且剧烈，帽值须留余量）。回滚＝删 cron 行（crontab 备份 /tmp/crontab_backup_*）。

### 10.3 闭环复查整改追加（2026-12-11）
- **勘误**：「交易进程零 import⇒零交易服务重启」不覆盖 G-02 按 app 文件 mtime 自愈。`logs/deploy_freshness.log:23` 实测 09:09 因 store.py 自动重启至 PID504019；该历史冒烟缺失不得回填成通过。后续 app 改动一律把 G-02 纳入发布检查。
- 本轮 store.py 的明文 z64 解码失败分支已补 warning+exc_info；observer 补真实 settler 名单、结构化 errors/sample_ok、关键失败 rc1，并注册 `night_slot_memory_observer`＋入 CONTROL-LOOP-LEDGER §16。
- 最终整改部署为 18:00:06 CST MainPID **544320**，启动冒烟 **8/8 exit0**（`/tmp/ftseek_restart_smoke_20261211_review_fix_final.log`），AAPL/PDD 不变、nonBOOKED=0。完整整改凭据见 `DEB-20261211-update-optimization-closure-review.md §7`。
