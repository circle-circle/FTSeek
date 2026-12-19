# DEB-20261211 · VIX 取数频率审计与日志降噪批(①②已部署 / ③record-only 观测中)

- 状态: ①②③代码已提交并**已重启部署**(用户裁「照重启,含他人WIP」);③降频切换另批
- 裁决入口: 用户 2026-12-11「按建议动手」(本会话);口径问题挂 RFC-190(见其 §14)
- 关联: RFC-190-vix-caliber-and-hard-block、DEB-20260914(VIX 单一真源)、2026-11-03 全链审计 P0-2(market_state 60s/30min 分档先例)

## 1. 问题与实证(2026-12-11 实测)

用户问:交易日志里 VIX 获取是否过频、有无必要。实测 `logs/ftseek_us.log-20261211`:

- VIX 相关行 **2183 / 12046 ≈ 18%** 全天日志。
- `MarketDataPrewarm` 60s 一腿,**745 行/日**;盘前段(17:00–22:30 CST ≈ 04:00–09:30 ET)
  富途快照 `last_price` 恒为昨收(vix_source.py 2026-11-07 更正已落档),当日 18:16–18:51
  连续 36 条 `VIXY=$22.01 → 18.71` 零信息;昨日 **363 行重复同一值 16.37**。
- `VIXMonitorLoop` 300s 一轮:`check_vix_level → _live_estimate` **无条件直打 FRED**,
  本机(中国服务器)FRED 不可达 ⇒ 每轮 2×10s 读超时 + WARNING 全栈;FRED VIXCLS 是
  日频序列,5min 重取无信息增量。
- 盘中 VIX **确有真实消费**(降频不得伤及):
  ① 开仓硬拒门 playbook_service.py:1342 `get_vix_cached()`(盘中 60s TTL)→ VIXGuard >28 拦/<25+保持期解锁;
  ② regime 仓位乘数 market_regime `vix_score` → instruction_generator.py:579 `risk_amount *= regime_multiplier`;
  ③ 止损距离 position_exit_monitor.py:2406 `ATR × max(1, VIX/20)`(cap 2.5,5min TTL);
  ④ 级别/跳变告警与看板。盘中 60s 新鲜度是 2026-06-21 修复(FRED 日频盘中不动致 regime 失效)要保的,**不动**。

## 2. 本批改动(一次一变量族:全部为观测面/取数频率,零口径零阈值变更)

| # | 文件 | 改动 |
|---|---|---|
| ① | app/data/market_data_router.py | `get_vix_or_none` 成功日志改 `_log_vix_fetch`:值未变→DEBUG,变化→INFO |
| ① | app/data/vix_source.py | `fetch_vixy_via_opend` 成功日志同型降噪(`_log_opend_vix_read`);**失败 WARNING 原样保留** |
| ① | app/risk/vix_monitor.py | FRED 失败首次带全栈,连续失败单行 WARNING(仍次次可见,不触 debug-swallow/失败可见性棘轮) |
| ① | app/core/scheduler_core.py | 监控循环"当前值"行:级别未变→DEBUG,级别变化必 INFO(不再按开闭市分档) |
| ② | app/risk/vix_monitor.py | `_live_estimate` 的 FRED T-1 锚改走 `_get_fred_anchor`:1h 槽位缓存 + 失败冷却 1h(照 market_state `VIX_DAILY_CACHE_TTL_S` 先例);过期/失败如实 None,**不拿陈旧值冒充、不兜底**;get_vix 主链与 get_term_structure 不走此槽位 |
| ③ | app/data/market_data_router.py | PRE_MARKET 恒等观测 record-only:n/distinct 计数,每 60 次(~1h)一条 INFO 汇总 + 窗结束汇总;**不改取数频率**,供降频另批取证 |

不变项:0.85 系数、`is_vixy_proxy_window` 窗口判据、各消费方缓存 TTL、VIXGuard 阈值、
fail-close 语义、`vix_data.json` 的 vix/source/as_of 字段、任何下单/仓位/止损逻辑。

## 3. 验证

- 新增 `tests/test_vix_log_dedup_and_fred_anchor.py` 10 例(降噪/失败可见性/锚 TTL/失败冷却/无陈旧兜底/盘前计数)。
- 复跑:VIX 十文件 **120 passed**;router/regime/prewarm 七文件 **117 passed**;四改动模块 import ok。
- `tests/test_playbook_service.py` 8 failed 为**既存红**:干净 HEAD worktree 复跑同 8 例失败(TestDirectionGateC,与本批无 import 交集),非本批引入。
- **部署凭据(2026-12-11 19:15 CST)**:用户明确裁决含他人 WIP 重启(entry_confirm_gate/position_exit_monitor/shadow_registry/event_stream store 四文件未提交 WIP 随批加载,其自然窗未验)。`systemctl restart ftseek-us` → MainPID **554492**,启动冒烟 **8/8 exit0**,journal 重启段 error/traceback **0**,持仓 AAPL/PDD 与重启前一致、在途出场 0(exit_ledger 空)。
- **降噪自然窗初验(19:15–19:18)**:VIX INFO 行恒为 8 条(初始化+首取+首级别),19:16–19:18 两个 prewarm 周期**零重复 INFO**;重启段 FRED 超时 WARNING **0**。
- **20:31 复查(重启后 76min)**:重启段切片 321 行,**0 Traceback / 0 ERROR / 0 WARNING / 0 FRED 失败**(此前粗报 273 条 Traceback 系 awk 字典序过滤缺陷混入重启前旧行,已用 sed 时点切片纠正归因)。`vix_data.json` 20:30:56 新鲜(source=finnhub_vixy_proxy, as_of=12-10);持仓 AAPL/PDD 不变、在途 0、对账循环正常。
- **首条盘前恒等汇总已按期产出**:20:14:34 `n=60 distinct=1 last=18.71` —— 完整一小时盘前取数读数恒等,降频取证条件开始满足(完整窗结束汇总待 22:30 CST)。
- **未验证**:完整盘前窗结束汇总;他人 WIP 四文件的自然窗行为;降噪后全天日志占比复测。

## 4. 部署与回滚

- 部署:**已部署**(19:15 CST,MainPID 554492,冒烟 8/8;用户裁含他人 WIP,见 §3 凭据)。
- 回滚:还原四文件本批 hunk + 删新测试文件;②回滚后 FRED 恢复每 5min 直打(行为回到修前)。

## 5. 后续批(未授权,不得自动续做)

1. **盘前 VIX 预热腿降频(60s→5–15min)**:取证条件 = 恒等观测汇总行覆盖 ≥1 个完整盘前窗
   且 `distinct=1`(或变化仅发生在 TRADING 段);届时另批切换,SPY 腿与盘中 60s 不动。
   改读 `pre_price` 拿真盘前价属**口径行为变更**,仍须 RFC-190 裁决,与降频是两件事。
2. **观察项更新(20:31)**:重启后 FRED 恢复可达(网络时变,非本批因果),锚首取成功
   (prev_truth=20.73 @ **12-09,T-2 滞后**)⇒ 第六轮跳变告警**今日首次真实触发**
   (jump_state date=12-11 est=26.65;当前估计 26.05/+25.66%,VIXY 盘前 +12.8%)。
   估计非成交真值、每日一次去重,语义逐字未动。原"本机结构性从未触发"表述作废;
   锚 T-2 滞后与盘前 last_price(22.01) vs 快照 prev_close(19.26) 的口径差异属
   RFC-190 既有议题,本批不修、留观。
3. handoff 现役队列登记与 CONTROL-LOOP-LEDGER 行注记:待他人 WIP 落定后补(避免把他人
   handoff/台账在途改动顺带提交)。③为既有生产者内的日志观测(非新采样管线),不占
   shadow_registry 项;若后续批把降频做成可开关实验,届时按注册表规矩登记。

## 6. 第十二轮复核(2026-12-16):FRED 主链持续超时,仅报告/方案待裁

用户报 `VIXMonitorLoop` 持续出现 `FRED VIX 获取失败 ... Read timed out (read timeout=10)`。
本轮只读核查 + 公共源连通性探测,**未改 code/config/env/cron/DB,未重启/推送/下单**。

### 6.1 事实与根因

- 05:49:25 CST 重启后至 09:01 的日志切片有 **8 条首警全栈 + 3 条连续失败 INFO**;
  同期 `VIX 数据源不可用=0`、全源失败退避 `VIX 获取连续=0`。服务 active/running、
  MainPID 1098258、NRestarts=0。当前缓存年龄 <60s,`vix=18.97`、
  `source=finnhub_vixy_proxy`、`as_of=2026-12-15`;故 Traceback 是 WARNING 的
  `exc_info=True`,**不是线程崩溃,也不是 VIX 全源失效**。
- `scheduler_core.py:3046-3104` 每 300s 调 `check_vix_level`;盘后 `get_vix` 走
  FRED-first。主链 FRED 失败但 Finnhub 等备用源成功后会 `_mark_success`,总退避不 armed,
  下一 5min 周期又打 FRED。`_get_fred_anchor` 的 1h 失败冷却只覆盖 `_live_estimate`,
  **不覆盖 get_vix 主链**(本文件 §2 当初明确保留的边界)。
- 同一轮可打两次 FRED:07:54:01.597 主链超时,07:54:12.123 锚再次超时,间隔 10.526s。
  间歇成功还会把 `_fred_fail_streak` 归零,使后续失败再次成为"首警全栈"。
- 公共源实测:FRED 一次 HTTP 200 但耗时 **9.07s**(贴近 10s 阈值),随后独立请求
  **30s 仍超时**;CBOE `VIX_History.csv` HTTP 200 / **0.24s**;Yahoo ^VIX HTTP **429**。
  CBOE 最新有效收盘 `2026-12-14=24.61`,与当前缓存的 FRED `prev_truth/as_of` 一致。
- 既有 `data/market_env_daily.jsonl` 最新仅 12-11,且 `market_env_ledger.py` 明示无 cron;
  不得把这个陈旧账本直接冒充新鲜生产源。历史重叠全量一致性未核验(第二次 FRED 30s
  超时),当前只确认最新一点一致,不宣称历史完全等价。

### 6.2 可选方案(未实施)

**A. 推荐先做,零口径变化的最小工程修复**:让 `get_vix` 的 FRED 腿与 `_live_estimate`
共用现有 1h 成功槽位/失败冷却(一次取数、同源同 as_of);冷却中直接走既有备用源,过期锚
仍不得冒充新值。全栈另按时间窗限频(如每源每小时首次),不能只在连续失败计数上限频。
保持 FRED 源、代理窗口、源优先级、阈值、fail-close 与盘中 60s 消费链不变。预期 FRED 断供时
由"每 5min、单轮最多两次"降为"每小时最多一次",不是把错误隐藏或宣称外源已恢复。
契约至少覆盖:同轮主链+估计仅一次请求;失败后 5min 不重打;1h 后重试;成功值/as_of 复用;
过期/失败无陈旧兜底;备用源胜出语义不变;全栈限频且失败仍可见。

**B. 根治候选,CBOE 官方日线替代 FRED,须另批换源**:新增 `cboe_daily` 的
value/source/as_of 明确契约与 1h 缓存/失败冷却,盘前/盘中 VIXY-first 不动;盘后先影子比较
CBOE 与 FRED,再决定是否把 CBOE 插为日频首选、FRED 留备用。须登记
`market_env_truth` 词表,并预注册历史重叠同值、as_of 不更旧、失败降级与告警不额外抖动判据。
按 RFC-190 §7「换源=改门」边界,**不得借日志修复名义直接上线**。

**不建议**:单纯把 timeout 调到 30s(实测仍超时且拉长监控循环);只删 Traceback/压日志;
把 VIXY×0.85 当现货真值(代理口径偏差是 RFC-190 既有问题);Yahoo 升主源(实测 429);
直查 Futu US.VIX(既有实测不支持指数快照)。

复跑凭据:`rg -n -C 5 'FRED VIX 获取失败|\[VIX\] 当前值|VIX 数据不可用|VIX 获取连续' logs/ftseek_us.log`;
`curl --connect-timeout 3 --max-time 15` 分别探 FRED/CBOE/Yahoo;缓存读
`data/vix_cache/vix_data.json`;服务读 `systemctl show ftseek-us -p ActiveState -p MainPID -p NRestarts`。

## 7. 第十三轮实施(2026-12-16):A+B 已部署,CBOE 日频真值首选

用户裁「按照建议执行,并落地根治方案」,明确覆盖 §6 的 A 共享缓存/冷却与 B CBOE 换源。
本批 **4 个 app 文件 + 5 个测试文件**,未卷入资本流/隔夜报告等他批 WIP;提交 SHA 以本分支
`git log -1` 为准,未 push。

### 7.1 实现与回滚

- `app/data/cboe_series.py`(新):CBOE 官方 `VIX_History.csv` 纯解析,返回最新有效
  `(as_of, close)`;坏行 WARNING 带栈,单位 VIX 指数点,缺失不编值。
- `app/risk/vix_monitor.py`:盘前/盘中仍 VIXY-first;日频段改 **CBOE→FRED**。
  `get_vix` 主链与 `_live_estimate` 共用 `DAILY_TRUTH_TTL_S=3600` 成功槽位和
  `DAILY_TRUTH_RETRY_S=3600` 失败冷却;缓存写实际 `source=cboe_daily|fred`、as_of 和
  `source_chain=daily_truth_first`。失败全栈每源每小时最多一次,成功不再重新武装全栈。
- `app/data/market_env_truth.py`:登记 `cboe_daily=CBOE 官方 VIX 现货收盘`(非代理)。
- `app/data/vix_estimator.py`:可选 `prev_source` 透传;`estimate` 新增
  `prev_truth_source`,估计文本带 `[cboe_daily]`,既有数值/跳变判据不变。
- 阈值、VIXY 窗口与 0.85 系数、盘中 60s 消费链、fail-close、下单/仓位/止损均未改。
- **一行回滚**:`.env.us` 写 `VIX_CBOE_DAILY_ENABLED=0`,执行
  `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`;
  日频链恢复仅 FRED,共享缓存/冷却仍保留。完整代码回滚=revert 本批 4 app 文件并删新解析器。

### 7.2 验证与激活凭据

- 新增/更新契约覆盖:CBOE 成功零 FRED 请求、主链+估计同轮单请求、FRED 备用实际 source/as_of、
  双侧失败 5min 不重打/1h 重试、过期锚不兜底、env=0 回滚、间歇成功后全栈仍按小时限频、
  CBOE 坏行/负值/NaN 解析、估计来源透传。
- 最终 VIX/消费方/启动冒烟契约:**218 passed**,日志 `/tmp/vix_cboe_final_regression_20261216.log`。
  新增核心子集 48P:`/tmp/vix_cboe_new_contracts_20261216.log`。
- 全棘轮:**43 passed / 1 failed**,日志 `/tmp/vix_cboe_final_ratchets_20261216.log`。
  唯一红=`except:pass 930→931`;干净 HEAD worktree `c171993af` 同函数实测也是 **931**,
  本批净增 0(实施中自增的 1 处 CBOE `except→continue` 已改 WARNING 带栈并复证),未抬基线。
  其余 W2/W4/W5/W6/UTC4/pipeline/naive-now 全过。全仓 `git diff --check` 另有 3 处
  Obsidian 既存尾空格;本批 scoped diff-check、`scripts/check_undefined_names.py`、py_compile 全过。
- 真实 CBOE 隔离探针(禁 FRED、禁生产写):`24.61 / cboe_daily / 2026-12-14 / 0.14s`。
- 09:36:40 CST `systemctl restart ftseek-us`,MainPID **1123897**;启动冒烟 **8/8 exit0**,
  日志 `/tmp/vix_cboe_restart_smoke_20261216.log`。重启段 FRED/CBOE 失败、Traceback、CRITICAL
  均 0;`vix_data.json` 实盘写 `24.61/cboe_daily/daily_truth_first/as_of=2026-12-14`,
  `estimate.prev_truth_source=cboe_daily`。US.META LONG2 simulate 不变,556 intents 全 BOOKED。
  **09:41:58 下一自然刷新**仍为 CBOE/CBOE 锚,重启段 ERROR/FRED/CBOE 失败/Traceback/CRITICAL 全 0。

### 7.3 未验证边界

- FRED 历史全量 vs CBOE parity 未完成(FRED 独立请求 30s 超时);已证最新一点同值,不宣称
  全历史逐日等价。CBOE 真实断供后的 FRED 自然降级尚未发生,已由故障注入契约覆盖。
- 长期自然窗、多次日更、全仓 12k 与经济收益未验;本批是数据源可靠性/口径修复,不声称策略改善。

## 8. 第十四轮独立复核(2026-12-16):当前运行正常,两项潜伏缺口未修

本轮由非实现者只读复核 `aeae03195`,未改实现/config/env/cron/DB,未重启或提交。

### 8.1 新发现

1. **CBOE 陈旧成功会压住更新的 FRED,§6.2 的 `as_of 不更旧` 尚未由代码实现。**
   `_fetch_vix_cboe` 只校验日期可解析和收盘为正;`_get_daily_truth_anchor` 对首个非 None 值立即返回,
   没有观测日新鲜度门,也不与 FRED 比较 as_of。隔离反例令 CBOE 返回
   `2020-01-02/9.99`、FRED 返回 `2026-12-15/20.0`,实际结果为
   `value=9.99/as_of=2020-01-02/source=cboe_daily/calls=['cboe']`。因此 CBOE 断更但 HTTP 200
   时,FRED 备用源不会接管。当前生产不是该状态:缓存已自然更新为
   `25.40/cboe_daily/as_of=2026-12-15`,10:36 级别随新真值由 NORMAL 变 WARNING;
   这是潜伏可靠性缺口,不是当前错值证据。建议另批增加 as_of 新鲜度/回退契约及反例。
2. **共享日频槽不是通用 single-flight。** `_daily_truth_anchor/_daily_truth_retry_at`
   及 `_last_as_of/_last_daily_truth_source` 没有独立互斥;两个线程同时冷启动调用
   `_get_daily_truth_anchor`,隔离 Barrier 反例实测 CBOE 被调用 **2 次**。当前
   `VIXMonitorLoop` 内 `get_vix→_live_estimate` 是顺序调用,故未据此宣称现网重复请求事故;
   但注释中的「单飞复用」仅对顺序调用成立,并发调用仍可能重复取数并竞争来源/观测日。

### 8.2 验证与边界

- 独立复跑今早两组提交及未提交测量批的 13 个测试文件,合计 **362P/0F**;其中本议题
  5 个变更测试文件为 **65P**。真实生产只读缓存、09:36:40 后日志与 MainPID1123897 已核,
  active/running、NRestarts0;重启后未见新 FRED/CBOE 失败、ERROR、CRITICAL 或 Traceback。
- 全量守卫复跑 **70P/2F**:既存 `except:pass 930→931` 与 config census 3 个未登记死键;
  两失败输入均不在今早两提交/当前测量批 diff 中,不归因本批,但不得宣称全仓守卫绿。
- §7.3 的历史全量 parity、真实断供自然降级、长期日更仍未完成;本复核不把这些边界关闭,
  不建议用单日最新一点一致替代 §6.2 原定的影子/as_of 验收。
