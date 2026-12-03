---
title: 12-02 21:04 ERROR 突增核查：AITX 无效报价 / ABT 瞬时超时 / 相邻 gen1 GC 停顿
status: 已复核（只读）；处置候选待裁；本批零代码/配置改动
module: data / observability / playbook
related_code: scripts/error_alert.py, app/data/futu_lv3_provider.py, app/data/finnhub_provider.py, app/data/twelvedata_provider.py, scripts/llm_universe_scan.py, app/observability/gc_guard.py
related_deb: DEB-20261117-gc-guard-completion-swap-pause, DEB-20261130-blackout-dailyk-gc-root-review
related_okr: OKR-2026-11
tags: [error-alert, quote, finnhub, twelvedata, futu, gc, universe-expansion]
updated: 2026-12-02
---

# DEB-20261202 · 21:04 ERROR 突增核查（AITX / ABT / 相邻 GC 停顿）

## 1. 范围与总结论

用户告警窗口：**2026-12-02 20:49→21:04 CST**；`ERROR/CRITICAL=4`，阈值 `≥1`，近 7 日同时段中位数 `M=0`，来源 `rsshub_us.log=4`。本批为只读核查；DA 于 21:39 CST 前完成后，21:40:32 CST 复算交易面。

**结论分层：**

1. **告警链按裁工作，不是监控误报**：`MIN_THRESHOLD=1`、`THRESHOLD_MULT=0`，M 只作诊断；4 条 ERROR 经 PushHub 钉钉成功送达，同小时同指纹压制正常。
2. **ABT 是单次 Finnhub ReadTimeout，约 1.04s 后后续调用恢复**；不是持续 outage，未进入今日指令/成交。
3. **AITX 是重复无效/零价报价噪声，与 ABT 不同源**：Finnhub 明确拒绝 `price<=0`；TwelveData 单票路径缺同等非正价门（批量路径有），日志 `$0.00` 是两位小数格式化，原始值未留存。AITX 初筛 UNKNOWN，未进入今日指令/成交。
4. **批量快照失败已有逐只降级，未证实整批 outage**；多只其他标的随后成功。
5. **相邻 gen1 GC 停顿 40.852s 是 WARNING，不属于这 4 条 ERROR**；连接/订阅已恢复，后续窗口零新长停顿。缺页/宿主内存竞争仍是候选根因，**未证实**。
6. **最终交易面**：AITX/ABT 今日在 sim/live 的指令、成交、信号、生命周期、信号快照均 0；BABA id=1952 持仓逐字 intact；`exit_intents/exit_legs=0/0`。不据此声称 GC 对其他循环零延迟影响。

## 2. 告警链核验

| 时刻 CST | 事实 | 载体 |
|---|---|---|
| 21:04:05 | count=4 / threshold=1 / median=0 / files=269 / groups=3 / `rsshub_us.log=4` | `logs/error_alert.log` |
| 21:04:11 | PushHub 路由后钉钉 `send_text 成功`；冷却键登记 | 同上 |
| 21:15:14 | 同 3 类本小时已告警 → 压制 | 同上 |
| 21:19 / 21:30 / 21:34 | 后续窗口 count=0 | 同上 |

代码锚点：`scripts/error_alert.py:80-82`（`BASELINE_DAYS=7 / MIN_THRESHOLD=1 / THRESHOLD_MULT=0`）、`:341-356`（M 诊断、阈值恒 1）、`:528-558`（按指纹冷却、推送成功才写冷却）。

4 条 ERROR 的构成：AITX `所有数据源均失败` ×2（21:01:31、21:02:17）；Finnhub quote `ReadTimeout` ×1（21:02:59）；ABT `所有数据源均失败` ×1（21:02:59）。21:03:00 AITX 第三条是 WARNING，不计入。

## 3. 报价错误分型

### 3.1 ABT：瞬时超时，后续调用恢复

`logs/rsshub_us.log:239-244`：

- 21:02:59.758 `[Finnhub] 请求失败 quote: ReadTimeout`
- 21:02:59.759 `[FutuLV3] ❌ US.ABT 所有数据源均失败`
- 21:03:00.803 `[Finnhub] US.ABT $104.85 (-1.30%)`

代码：`app/data/finnhub_provider.py:158` 请求 `timeout=30`；`_get` 捕获 `RequestException` 返回 None，**函数内无重试**。恢复来自约 1.04s 后的另一次调用，不能表述为“原请求重试成功”。

共享日 K 缓存 `data/cache/daily_kline_v1.json` 的 `symbols.US.ABT` 有 275 bars，末 bar `2026-12-01 close=104.85`。今日 UE 初筛仍记 ABT UNKNOWN：缺 `price/screening_atr_ratio/source_asof`，`atr_reason=ok`；不在 `tradeable`/`surfaced`。后续报价恢复不回写已完成的初筛快照。

### 3.2 AITX：重复无效报价 + 单票路径门不对称

`logs/rsshub_us.log:139-149,195-196,242`：

- 21:01:30 DailyK `ret=-1` → TwelveData fallback 60 bars。
- 21:01:30.606 批量快照 `ret=-1` → 逐只降级。
- 21:01:31.081 Finnhub `US.AITX 价格为 0` → FutuLV3 `所有数据源均失败` ERROR。
- 21:01:31.777 TwelveData `US.AITX $0.00 (-50.00%)`。
- 21:02:17.501 第二次同类 ERROR；21:03:00.499 第三次 Finnhub WARNING。

代码事实：

- `finnhub_provider.py:225-226` 明确 `price<=0` 拒绝。
- `twelvedata_provider.py:335-363` 单票 `get_quote` 无同等 `price<=0` 门；`:479-480` 批量路径有。
- `$0.00` 来自 `:.2f` 格式化；**不能仅凭日志断言原始值恰为 0**，也可能是亚分价格。Finnhub 的“价格为 0”则是显式非正价拒绝。
- `futu_lv3_provider.py:1417` 的“所有数据源均失败”是该 provider 自身 Futu + fallback 路径的终态日志，不等同于全市场所有供应商 outage。

共享日 K 缓存无 `US.AITX`；TwelveData fallback 未进入 Futu 共享日 K 缓存。今日 UE 初筛 AITX UNKNOWN：缺 `price/screening_atr_ratio/source_asof`，`atr_reason=split_discontinuity`；不在 `tradeable`/`surfaced`。

**处置边界**：单票/批量非正价门不对称是行为邻近缺口；补门、负缓存、上游过滤或降噪都须影子先行 + DEB/RFC + 用户裁 + 一次一变量。本批不 ad hoc 加门，不放宽价格/数据闸。

### 3.3 批量失败不是整批 outage

`futu_lv3_provider.py:1452-1570`：批内任一不支持标的可致 snapshot `ret=-1`；既有修复已落入逐只 `get_quote` 降级（注释引 2026-08-25 OTC 毒批根因）。本窗口 CODQL/MEVOW/TSLA/GSK 等多只随后成功，支持“单票毒批已隔离”，不支持“整批行情中断”。

## 4. 材料来源与初筛边界

批次：`UE:f1b455f23cc0703c92dc1557`，`data/shadow/llm_universe_scan.jsonl:386`，`scanned_at=2026-12-02T08:04:56.926163-05:00`，window=`da_feed`。`input_prescreen`：named=60 / checked=60；surfaced 8 = CXM/SIG/MRVL/NVDA/M/CBRL/CRM/MDB。AITX/ABT 均不在 tradeable/surfaced。

只读 EventStream 复现（`/tmp/ue_event_clue_repro_20261202.py`， cutoffs 13:00:05Z / 13:01:30Z / 13:02:59Z）：relevant=40 / dedup=35 / selected=20 稳定。

- **ABT 来源已钉住**：canonical `8141f0f0bc3cf5489a0d`，GOOGLE_NEWS_RSS / T2 / materiality 0.25，rank **18**，relevance symbols `['ABT']`，reason `headline-ticker:ABT`；headline “Is Abbott Laboratories (ABT) Cheap After Its New FDA Approval? - Yahoo Finance”。
- **AITX 不能归因为 EventStream top-20**：SEC canonical `f9d5e0865dc87abc076f`（CIK 1498148 → AITX）在三个 cutoff 均未入选，`event_meta.entities.symbols=[]`。
- `data/ue_corro_syms_2026-12-02.json` 含 AITX，但 corro 是交叉命中集，**不是 prescreen 具名集合来源**；具名集合来自材料索引 `_BRIEF_EVIDENCE`（`llm_universe_scan.py:2675-2722`）。
- 已排除/受限：`data/rsshub_us/news_us.db` 无 AITX/ABT/公司名命中；今日 `event_symbols`/`premarket_rank_candidates` 无两者；`universe_expansion_shadow.jsonl` 末条（12-01）无 AITX；`edgar_8k_recent.json` 21:28:26 已被后续轮覆盖，无法重建当时 top-15；Finnhub market-news 缓存仅内存态。

**诚实边界：AITX 进入当时材料索引的精确来源未钉住；不得写成“SEC top-20 带入”。**

## 5. 最终交易面复核（DA 完成后）

DA PID 749622 于 21:39 CST 前退出；`logs/da_pipeline_stderr.log` 显示 38 个 Instruction 生成、22 candidates/22 instructions 写 DB。21:40:32 CST 只读 SQL（`mode=ro` + `PRAGMA query_only=ON`，输出 `/tmp/error_alert_final_impact_20261202.log`）：

| 面 | AITX/ABT 今日 | 备注 |
|---|---:|---|
| `ftseek_us.db` playbook_instructions / trade_records / signals / signal_lifecycle | 0 / 0 / 0 / 0 | 今日 22 条指令不含两者 |
| `ftseek_us_live.db` 同上 | 0 / 0 / 0 / 0 | live 今日指令 0 |
| `signal_snapshots.db` signal_snapshots | 0 | 今日总 38 |
| open_positions（sim/live） | 0 | 无 AITX/ABT 仓 |
| `exit_ledger.db` exit_intents / exit_legs | 0 / 0 | state GROUP BY 为空 |

BABA intact：`trade_records.id=1952` LONG，entry_time `2026-11-27T10:27:36.339647-05:00`，entry_price=90.18，qty=42，PLAYBOOK_SIM / futu_simulate，decision_id `DA-20261127213415-US.BABA-f1e0`，exit_time/exit_price=None；`open_positions` 同标的同价同量。历史 ABT 指令 id=643（2026-07-17）`no_trigger/executed=0`，非今日。

## 6. 相邻 GC 停顿（不属于 4 条 ERROR）

`logs/ftseek_us.log:4955-4982,5000,5016`：

- 21:04:33.050 GC WARNING：`40852ms gen=1 collected=170 RSS=201MB VmSwap=131MB`，线程 MarketDataPrewarm。
- 21:04:33.273 StallProbe：间隔 43s vs 5s，进程停摆约 38s；在途 gen1 已 41085ms，P1 在途归因文案生效。
- 21:04:35-38 Futu watchdog 重连，恢复 SPY/QQQ/BABA QUOTE/K_1M/ORDER_BOOK/TICKER。
- 21:05:32 / 21:05:38 健康恢复，中断 55.8s / 60.9s。
- 21:17 / 21:27 / 21:37 汇总：本窗口停顿 0 次；无 OOM。21:40 宿主 swap used≈899MB、swappiness=0；主进程 VmSwap≈196MB。

时间上 ABT 21:03:00 已恢复，GC WARNING 21:04:33 才出现；**不得把 Finnhub ReadTimeout 归因于该 GC**。停顿发生在盘前（约 08:04 ET），当时无在途出场、BABA intact；但 GIL 独占对其它循环的延迟风险真实存在，不声称“完全无副作用”。

根因边界：缺页/宿主内存竞争与 `DEB-20261117` / `DEB-20261130` 同族，但本次精确 page-fault 根因未证。不重启、不调 GC、不改缓存、不执行 P3 trim / P4 迁移。

## 7. 处置与待裁

- **P0（本批已落）**：本 DEB + GC DEB 复发补记 + handoff；纯 .md，零重启、零交易语义变更。
- **P1（待裁，影子先行）**：AITX 类无效报价的上游过滤/单票非正价门对齐/负缓存冷却。先影子统计重复无效调用、UNKNOWN/ERROR 计数与门判定差异；不得放宽价格/数据闸，不得直接降 ERROR 级别绕开 P0 告警。
- **P2（沿用既有待裁）**：GC/宿主内存处置仍按 `DEB-20261117` P3/P4 与 `DEB-20261130` 队列；本批不新增调参。
- **不做**：紧急重启、整体 gate `scan_loop`、直连 notifier、新推送、下单、commit/push。

## 8. 验证与未验证

可复跑：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python /tmp/ue_event_clue_repro_20261202.py
sed -n '130,152p;190,199p;235,247p' logs/rsshub_us.log
sed -n '4955,4982p;4996,5018p' logs/ftseek_us.log
cat /tmp/error_alert_final_impact_20261202.log
systemctl show ftseek-us -p ActiveState -p SubState -p MainPID -p NRestarts
git status --porcelain -- app/ scripts/ config/
```

未验证：AITX 当时材料索引精确来源；TwelveData AITX 原始报价值；Finnhub ReadTimeout 的网络侧根因；GC 精确缺页根因；RTH 盘中自然 GC 样本；全仓 pytest（本批纯 .md 未跑）。本批不构成收益/策略改善证据。
