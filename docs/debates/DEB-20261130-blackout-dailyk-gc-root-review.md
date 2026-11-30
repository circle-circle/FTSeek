---
title: 开盘 blackout-shadow timeout/busy 与日 K 水合 GC 停顿根因复核
status: 已复核，修复方案待裁；未实施
module: playbook / market_data / observability
related_code: app/playbook/pipeline_parts/auto_execute_flow.py, app/playbook/entry_data_fetch.py, app/data/market_data_router.py, app/data/futu_lv3_provider.py, app/observability/gc_guard.py
related_okr: OKR-2026-11
tags: [blackout-shadow, single-flight, daily-kline, gc, performance]
updated: 2026-11-30
---

# DEB-20261130 · 开盘影子取数与 GC 停顿根因复核

## 1. 用户记录核验结论

用户所列 2026-11-30 22:31 CST（09:31 ET）异常记录基本属实：

- TSLA 首个 `blackout_context` 3 秒 timeout，后续 COIN/CAT/GS/NVDA/ARM/MU/MSFT/AMZN/META/TSM/AMD/NTES/FLGT 共 14 只 busy；`entry_data_fetch.py` 单飞槽在旧 worker 退出前持续占用，符合既有契约。
- 该轮 `now<09:45` 后在外层 auto-execute 直接 return，未进入正常 preflight/trigger/reprice/order；后续 09:45 auto_execute 正常读取 14 条指令，ARM/AMD/NTES 等确认门正常推进，支持“本次交易面零阻断”。
- 22:31:18.839 报 gen1 停顿 6401ms、collected=0；同轮 RSS 193→327MB，22:31:19.079 完成 743 只日 K 热加载。22:47 健康检查通过，错误扫描无 ERROR/CRITICAL。

**证据边界**：timeout 后旧 worker 继续运行并可能更新共享 provider/cache；没有迟到价格回流到交易决策，但不能称为“完全无副作用的纯只读事务”。busy 是 helper 级共享槽，若 worker 活过 09:45，也可能阻塞真实 preflight；本事件未发生这种延伸。

## 2. ①的根因：shadow 只要价格，却调用完整上下文

`auto_execute_flow.py:242-247` 对每标的先调用 `get_full_market_context`，随后只消费 `price`。完整上下文在 `market_data_router.py` 连带取 800 根 1m K、日 K、ATR/VWAP、VIX/SPY、ticker/orderbook，日 K 最终进入 `futu_lv3_provider.py:_daily_disk_load` 整份水合。

**最小根因修复**：blackout shadow 直接经现有 `fetch_entry_data(..., get_quote, symbol)` 取一次价；保留 3 秒、单飞、timeout/busy 后不补发、迟到价格隔离，quote_source 如实改名。不得调大 timeout、按 symbol 放开并发或增加 worker 数。首条失败后中止本轮余下候选可作为额外日志降噪，但不是取数根因修复。

**上线边界**：只改 quote 会把日 K 首次水合推迟到 09:45 真实入场的风险必须单独验收；需确认普通上下文已提前加载，或配套受控盘前预热，不能把重活简单移入真实入场窗。

## 3. ②的根因：整份日 K JSON 在 mtime 变化后重新水合

只读实测 `data/cache/daily_kline_v1.json`：mtime=22:13:13、25,620,177 bytes、743 symbols、192,851 个 bar dict。21:35 同 MainPID 已加载 741 只，22:31 因文件更新再次加载 743 只；本次更像是**同一 provider 的 mtime 重载**，不是当刻新建 provider 的直接证据。

- `futu_lv3_provider.py:456-465` 日 K 缓存为每实例持有；模块级只有路径/节流常量。
- `:1563-1622` 每次 mtime 改变都整文件 `json.load` 并遍历全部 symbols。
- `:1624-1674` 自己保存后未同步当前实例 `_daily_disk_mtime_ns`，还可能造成自写后重读。
- JSON 对象图大量存活且基本无环，`collected=0` 只表示循环 GC 未回收环，不代表未扫描。约 19.3 万 bar dict 及关联容器/标量形成分配洪峰；swap/缺页可能放大，但本次无 major-fault 明细，不能全归因 swap。
- 启动时 `gc.freeze` 只覆盖启动对象；21:35/22:31 新对象不在其中。提高阈值、运行中反复 freeze、只换后台线程都不是根治。

## 4. 相邻问题：SPY/VIX 重复计算

22:34、22:37、22:40、22:43 各轮对 14 只重复打印 SPY MA200 计算。`entry_data_fetch` worker 将 `DATA_CACHE_PUBLICATION_ALLOWED=False`，SPY 30 分钟缓存算出后不能发布，导致每个标的重算。VIX/SPY 不是 22:31 首次 6.4 秒停顿的起点（VIX 报价在其后出现），但属于独立重复工作。

不得直接放开 worker 缓存发布，以免重新引入迟到结果竞态。应由普通上下文在批前计算一次并注入，或做受控批级复用。

## 5. 分批修复方案（待用户裁决）

1. **A：shadow quote 专用化**（仅影子行为）：直接 get_quote＋契约测试；上线时同时证明日 K 重活不会移入 09:45 真实路径。
2. **B：日 K 磁盘快照共享＋受控预热**（独立基础设施批）：模块级 `(mtime_ns, snapshot)` single-flight，进程内每个文件版本最多一次 json.load；一次归一化后禁止原地改 bars，保留逐 symbol fetched_at 防旧快照回写；自写成功后同步 mtime；文件更新后/开盘前提前水合。后台线程只移动 GIL 停顿，不能冒充消除停顿。
3. **C：SPY/VIX 批级复用**（独立批）：普通上下文预热/每轮一次计算后注入，保持 no-publication worker 边界。
4. 若 B 后仍不可接受，再评估 v2 每 symbol 文件/列式数组/mmap；不能只截短现 JSON，需兼容离线回放与审计。

## 6. 本批验证与未实施

- 证据：`logs/ftseek_us.log:358-479`（异常与 GC）、`:480-643`（SPY 重复）、`:648` 起（09:45 后正常执行）；相关代码锚点见上。
- 双路只读复核：shadow/单飞路径与日 K/GC 路径分别审查；未改 app/config/skill、未重启、未重跑 DA、未调用生产下单。
- 未做生产性能实验，未声称修复已生效或带来收益；A/B/C 均未实施。后续每批需独立契约、重启冒烟及自然窗验证。

## 实施与部署补记（2026-12-01 01:08 CST，用户「如有把握不反复出现的问题，请执行修复」＋「继续」）

- **A 已实施**：blackout shadow 每票仅一次有界 `get_quote`，不再调用 full context 或二次 fallback；保留 3 秒、单飞、timeout/busy 后不补发和迟到价格丢弃。`quote_source=router_quote`。
- **B 已实施**：新增 `app/data/daily_kline_shared.py`，按绝对文件路径共享日 K 状态与 RLock；同 mtime 跨 provider 仅一次整读/水合，保留 fetched_at 与 session-final 新旧保护；router 对返回条目浅复制后再归一化 time，不原地改共享 bars。自写后在 flock 内同步 mtime 并 merge 外部条目，避免 own-write 重读。非法顶层/symbols/entry/bars 均显式跳过；损坏既有文件时终止写入，不再以空 merged 覆盖。日 K 陈旧检查改用 ET 当前日。
- **C 已实施**：主 router 单实例 daemon 预热维护日 K/SPY/VIX；启动时同步本地日 K→freeze→启动预热→run_forever。仅 PRE_MARKET/TRADING 取 SPY/VIX，且通过 `resolve_market_phase()`＋`is_vixy_proxy_window(phase)` 保持单一窗口真源；原始 phase 异常时不打额外行情。SPY 历史 K 使用非阻塞 `max_wait=0` 日 K 配额，连接检查先于预占；无即时槽位返回实时价，不占 entry worker 30 秒。close 逐项检查 closed/stop，预热线程 finally 幂等完成延迟 provider 释放，避免关闭后重连。
- **审查闭环**：独立代码审查先后指出非阻塞配额、包装器兼容、顶层非法 JSON、延迟释放、阶段单一真源和测试自比较等问题，均修复并补契约。无关 decision_gate 发现未混入本批。
- **验证**：最终相关回归 **569 passed**（含 blackout/bounded-entry、provider、router、shared daily-K、prewarm、startup、market caliber、VIX 单源和候选筛选）；原固定日期边界套件已修为动态 ET 日期并 **57/57** 通过。全棘轮 **39 passed / 2 failed**，仍仅既有 except 897→901 与 pipeline 3700→3793，未抬基线。生产文件 compile 与 scoped diff-check 通过。未跑全仓全量 pytest。
- **部署**：00:47 首次重启冒烟 7/7；最终复核修正后 01:06 再重启，01:06:52 冒烟 **7/7 PASS**。最终 MainPID=531353。重启前后 BABA/META/TSLA 持仓 symbol/decision_id/entry_time 逐字不变。日志证实 743 只日 K `shared=True`＋真实 mtime、预热线程启动、SPY MA200 一次计算并缓存、启动段零 Traceback/CRITICAL。
- **未验证/回滚**：下一自然 09:30 黑窗尚未发生，需核 `quote_source=router_quote`、无 full-context 引发的 timeout/busy、同 mtime 热加载不重复、SPY/VIX 无逐票风暴。纯 quote 自身网络故障仍可能触发既有 timeout，不能宣称绝对零异常。回滚＝恢复本批修改的 app/main 文件并移除新增 daily_kline_shared.py，再 `systemctl restart ftseek-us`＋启动冒烟；不得动其他 WIP。
- **提交状态**：本实施批由本提交入库，`git show --stat HEAD` 可核；未 push；既有 Obsidian 工作区未触碰。
