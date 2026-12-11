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