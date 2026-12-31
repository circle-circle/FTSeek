# RFC-234 · 美股 OTC 上市过滤 + "无行情源" 语义（2026-12-31）

## 状态

- [x] **已实施**（2026-12-31，用户裁「执行优化修复」= 按建议执行 1–3，并顺手补 4）
- 类型: 输入源过滤 + 数据层语义修正（**零交易行为变更**：不改入场/退出/仓位/风控/DB schema；
  不改 playbook、gate、prompt 文本；仅删 OTC 噪声输入 + 把"能力边界"从 ERROR 降为 WARNING）
- 回滚: `universe_expansion.clue_exchange_filter: false`（只关 clue 层过滤）；
  彻底回滚 = revert 本次提交（无 DB/无 schema）
- 证人: `tests/test_otc_listing_exchange_rfc234.py`（13 passed）

## 一句话

SEC 8-K/13DG clue 里混入大量 **OTC 场外标的**（Futu 永久无行情），在 clue 源头按
SEC 官方 `company_tickers_exchange.json` 的 `exchange == "OTC"` 删掉；同时把 Futu/Router
对 OTC 的"所有数据源均失败"从 **ERROR（触发 error_alert）** 改为 **永久不支持 = WARNING + 不请求**。

## 1. 病灶（12-31 21:00 CST 告警复盘，日志实证）

| 时刻 | 事件 |
|---|---|
| 21:00:28 | `[FutuLV3·DailyK] US.GNVR 日K线获取失败: ret=-1 msg=暂不提供美股 OTC 市场行情 GNVR` |
| 21:00:31 | `US.NWSLL` 同日K失败 → `[TwelveData] NWSLL 符号无效 (404)` → `[Router] get_daily_bars US.NWSLL: 所有数据源均失败` |
| 21:00:38 | `[FutuLV3] 批量快照失败: ret=-1`（**OTC 毒死整批**）→ 逐只降级 → `[Finnhub] US.NWSLL 价格为 0` → **ERROR** `[FutuLV3] ❌ US.NWSLL 所有数据源均失败` |
| 21:00:49 | **ERROR** `[Router] 以下股票获取报价失败：['US.NWSLL']` → error_alert 推送 |
| 21:01:00 | `[FutuLV3][K线配额] D::US.NWSLL 等待 10.6s 才拿到窗口槽位`（白等） |

根因链（三处，缺一不可）：
1. **clue 层无"交易所"维度过滤**：EDGAR 覆盖全部 SEC 注册公司（实测 `edgar_8k_recent.json`
   100 条里 15 条 OTC；当轮 corroboration 74 只里 14 只 OTC），现有噪声过滤只看权证/ETF/商品信托。
2. **UNKNOWN 仍可被 LLM surfaced**：GNVR（OTC，$0.13）预筛 `UNKNOWN` 仍被 LONG conf=0.50 提名。
3. **能力边界被当故障**：Futu 对 OTC 是永久不支持（非 outage），终态仍 `logger.error`；
   `error_alert` 只扫 ERROR ⇒ 每天 1–6 条同类告警、近 2 周每日复发。

只读实测（近 486 条 `llm_universe_scan.jsonl`，2026-07-14~12-31）：
OTC 具名 172 次（`unknown` 169 / `context_only` 3 / **`tradeable` 0**），`surfaced` 9 次
（全是 prescreen 上线前旧样本，或 prescreen 上线后的 `UNKNOWN/SKIP`）
⇒ **OTC 从未通过资格门**，在源头删掉不误伤任何真实候选（根因删除 > 下游补门）。

## 2. 变更内容（最小面）

| # | 层 | 改什么 | 不改什么 |
|---|---|---|---|
| A | 新模块 `app/data/listing_exchange.py` | SEC `company_tickers_exchange.json`（10k+ ticker→exchange）本地缓存 7 天 TTL + 读路径零网络 + fail-open；`is_otc_ticker` / `is_otc_error_message` / `otc_error_ticker` / `is_otc_unsupported` / `note_otc_unsupported`（跨进程 json 负缓存 90 天） | 不写 DB、不碰交易路径；查不到 exchange ⇒ False（绝不把"查不到"当"不可交易"） |
| B | clue 层 `scripts/llm_universe_scan.py` | 8-K / 13DG 噪声过滤后新增 `_filter_otc_unlisted`（`clue_exchange_filter` 门控，默认 true）；初筛 `_prescreen_input_symbols` 对 SEC OTC 直接判 `REJECT(context_only)` + reason `otc_unlisted` | 材料不删（context_only 仍可做产业链推导）；不动 max_symbols/排序/其他源 |
| C | 取价层 `futu_lv3_provider.py` | `get_quote`/`get_batch_quote`/`get_daily_kline` 对 OTC 短路（不打快照/不落降级源/不占 K 线配额）；批量快照前剔除 OTC（防毒整批）；兜底 ERROR → OTC 时降 WARNING；从 Futu 报错文本解析 ticker 记负缓存 | 非 OTC 标的路径逐字不变；期权代码不受影响（跳过该判定） |
| D | `market_data_router.py` | `get_quote`/`get_batch_quotes`/`get_daily_bars` 对 OTC 短路；`failed` 里 OTC 只记 WARNING | 非 OTC 的 ERROR 归因/文本不变 |
| E | `twelvedata_provider.py` | 单票 `get_quote` 补 `price <= 0` 门（与批量路径对齐，DEB-20261202 遗留项） | 正价路径不变 |
| F | 配置 `config/unified_config.yaml` | 新增 `universe_expansion.clue_exchange_filter: true` | 其他键不动 |
| G | `app/data/sec_8k_provider.py` | 8-K 的 10min 缓存刷新时顺带 `refresh_if_stale()`（交易所表 7 天 TTL） | 8-K 主链逻辑不变 |
| H | `tests/conftest.py` | 交易所表/负缓存登记为生产数据缝（沙箱隔离）+ 测试默认禁网络刷新 | 其他缝不动 |

## 3. 验证

- 新增 `tests/test_otc_listing_exchange_rfc234.py`：13 passed（解析/fail-open/报错解析/跨进程负缓存/
  clue 过滤/初筛 context_only/Futu 短路/批量剔除/Router 不记 ERROR/12TD 价格门）。
- 回归：`tests/test_ue*.py` 全绿；futu/router/twelvedata 相关套件仅剩 1 条**改前既有**
  日期依赖失败（`test_router_daily_atr_reuse.py::…[initial1]`，HEAD worktree 同样红）。
- 离线实弹（真实 cached EDGAR 8-K，24h）：73 条 → OTC 过滤剔除 14 条（含 12-31 告警的
  GNVR / NWSLL）；剩余 59 条主板/NYSE/Nasdaq 不受影响。
- 生产生效：`systemctl restart ftseek-us`（下一次 scan 起 clue 不再进 OTC）。

## 4. 已知边界（未做）

- 只对 8-K / 13DG 源做 OTC 删除；其他 clue 源（新闻/event_stream/盘前榜）里的 OTC 由
  B（初筛 context_only）+ C/D（取价短路）兜底，不从材料里删（保守，避免误杀）。
- `exchange == null`（SEC 表 152 家）与非 SEC 注册 OTC ADR（TCEHY 系）查表查不到：
  前者 fail-open 保留；后者靠运行时 Futu 报错文本登记进 90 天负缓存。
- 不改 error_alert 阈值（它如实报了），1–3 落地后该类噪声自然归零。
