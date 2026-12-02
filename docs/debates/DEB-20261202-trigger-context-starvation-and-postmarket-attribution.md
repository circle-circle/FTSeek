---
title: 12-01 全链路复查：trigger_context 单飞饥饿（11/19 全天零评估）与盘后追踪归因失真
status: 已复核（只读）；修复候选待裁；本批零代码/配置改动
module: playbook / market_data / observability
related_code: app/playbook/entry_data_fetch.py, app/playbook/pipeline_parts/trigger_flow.py, app/playbook/pipeline_parts/auto_execute_flow.py, app/playbook/shadow_tracker.py, app/playbook/feishu_push.py, app/playbook/exit_engine.py, app/playbook/overnight_decision.py
related_deb: DEB-20261124-entry-data-stale-cache-starvation, DEB-20261130-blackout-dailyk-gc-root-review
related_okr: OKR-2026-11 (KR1 DA-only 净 bps)
tags: [single-flight, starvation, attribution, postmarket-tracking, W_WEEK]
updated: 2026-12-02
---

# DEB-20261202 · 12-01 交易链路复查 + 盘后追踪优化分析

## 1. 范围与总结论

用户要求：①复查 2026-12-01 美股交易日整个交易链路是否合理有效；②盘后追踪是否有值得优化的策略/逻辑。本批为**只读复查**（DB mode=ro、日志、代码锚点），零代码/配置改动、未重启、未下单。

**总结论：已触发并成交的 4 笔，其执行/退出/结算/推送段干净、按裁运行；但链路整体不能判"有效"——19 条活跃指令中 11 条（58%）因取数级联全天零评估，且盘后报告把这 11 条误标为"未触发(价格未突破入场确认条件)"。主要矛盾是数据可用性缺陷 + 归因失真，不是策略参数。**

统计诚实：当日 n=4、净 +$38.25（≈+22.3bps，名义 Σ≈$17,146），相对 11 月结算 −31.18bps(n159) 是好转迹象，但 n=4 远低于 30 样本门槛，**不构成策略改善结论**。当日最大杠杆是修复样本抑制（让该评估的指令被评估），而非调退出/入场参数。

## 2. 干净段核验（按链路顺序）

| 段 | 读数 | 凭据 |
|---|---|---|
| DA→指令 | 22 条（19 活跃 + 3 SKIP），08:34 ET 盘前生成，decision_id DA-20261201211457… | playbook_instructions date=2026-12-01 |
| 早盘推送 | 22:01:53 CST（09:01 ET）22 条 ✓ | logs/ftseek_us.log-20261202 |
| 执行 | 4 笔全 PLAYBOOK_SIM，0 重复/0 孤儿：STX 7sh 566.005→568.04 SL_TRAIL_LOCK +10.13；SNDK 43sh 89.38→89.92 SL_TRAIL_LOCK +18.89；PANW 14sh SHORT 396.4→395.47 SL_BREAKEVEN +8.83；NTES 36sh 105.31→105.44 DEAD_SIGNAL_EXIT +0.40 | trade_records exit_time like '2026-12-01%'（4 行，无其他来源） |
| 费用 | ~$4.1–4.3/笔（≈10bps），与报告"费 $4"一致 | trade_records fees_est |
| 盘后追踪 | 05:00:26 CST（16:00 ET）运行，push sent=True；日复盘 05:31 CST 推送 ✓ | logs/ftseek_us.log |
| 遗留仓 | META/TSLA 已于 11-30 ET 12:16/12:25 DEAD_SIGNAL_EXIT 平（+$1.12/+$0.79，计入 11-30 结算）；12-01 仅 BABA（11-27 遗留）在仓，链路闭环 | trade_records / open_positions |
| SKIP 3 | IBKR/TSM entry_confirm_reversed；MARA admission:PRICE_BELOW_FEE_FLOOR(6.28<17.33) —— 均为保护性拒单，正常 | playbook_instructions skip_reason |

## 3. F1（主缺陷）：trigger_context 单飞饥饿 —— 11/19 全天零评估

### 3.1 现象与证据

- `data/trigger_miss_telemetry.jsonl` date=2026-12-01：**AMZN/ARM/CAT/COIN/CPRT/CSCO/GOOG/META/MU/NVDA/RBRK 各 118 轮全部 `deferred_entry_data_unavailable`，无任何其他原因** ⇒ 这 11 条从未成功取数、从未进入价格/门判定。
- 日志（`logs/ftseek_us.log-20261202` + `logs/ftseek_us.log`）：`US.CPRT trigger_context: timeout` **117 轮**（另 1 轮 busy）；其后 10 票每轮 `trigger_context: busy`，全日 busy 合计 **1182**；"入场取数暂不可用"警告合计 **1300**（=118 CPRT + 1182 busy，逐条对账闭合）。
- 首条警告 22:45:55 CST = **09:45:55 ET**（黑窗结束、真实触发评估第一轮）即出现，此后每轮复现。09:30–09:45 黑窗影子段**零**取数警告。
- 评估轮次结构：118 轮 = 81 轮（09:45–14:00 ET 触发窗内）+ 37 轮（14:00 ET cutoff 后，取数仍发生在 cutoff 检查之前）。量能门 INFO 覆盖：ASX/MSFT/HUT 81、BE 80、PANW 38；**11 条饥饿票 = 0**。

### 3.2 根因链（代码级）

1. **CPRT 是 Futu 日 K"毒标的"**：每轮 `[FutuLV3·DailyK] US.CPRT 日K线获取失败: ret=-1 msg=None` → TwelveData fallback 60 bars（entry worker `DATA_CACHE_PUBLICATION_ALLOWED=False`，fallback 结果不发布缓存，下轮重来）。
2. 随后 K 线请求撞配额窗：`[K线配额] D::US.CPRT 等待 27.3–28.1s 才拿到窗口槽位 (60次/30s, max_wait=30s)`，每轮复现 ⇒ CPRT 完整上下文单次 ≈30s ≫ 3s 超时。
3. `entry_data_fetch.py::fetch_entry_data`：**每 scheduler 一个全局单飞槽**（`_scheduler_state`）。超时仅置 `flight.abandoned=True` 并抛 `EntryDataUnavailable(timeout)`，**不清 `state.flight`**；槽由 worker 的 `finally` 在挂起的 SDK 调用真正结束时才释放（L106-111）。这是 DEB-20261124 明文的刻意契约（"超时返回给调用方，SDK 工作线程保留至完成；在途时其他查询得到 busy"），既有测试禁止简单另起 worker/接纳迟到结果。
4. `auto_execute_flow.py` L511：指令按 (source_priority, confidence) DESC **稳定排序**、循环**串行**。conf70（ASX/MSFT/HUT）→ conf50（STX/PANW/SNDK/NTES）→ conf35（BE → **CPRT** → RBRK…META）。CPRT 之前的票每轮成功取数；CPRT 超时后槽被其未完成 worker 占住 ⇒ **排在 CPRT 之后的 10 票每轮 busy**。排序稳定 ⇒ 饥饿是确定性的，每天同一批票受害。
5. `trigger_flow.py` L274 注释明文："fallback: 正常无价响应仍用 quote；**超时/失败不再尝试另一条在途查询**" ⇒ 超时后无自救路径，整条指令 defer 到下轮，下轮同样排序、同样中毒。

### 3.3 与既有 DEB 的关系（同族第三次发作）

| 日期 | 实例 | 处置 |
|---|---|---|
| 11-24 | BABA 冷日 K + 磁盘缓存只启动加载一次 → 18 条零成交 | DEB-20261124：修 mtime 水合；**单飞契约/3s/排序刻意不动** |
| 11-30 | TSLA shadow 错取 full context → 14 票 busy | DEB-20261130 修复 A（shadow 改有界 quote）+B（日 K 共享）+C（SPY/VIX 预热），12-01 01:06 部署 |
| **12-01** | **CPRT trigger_context（真实触发路径，不在修复 A 范围）→ 11 票全天 busy** | **本 DEB** |

**DEB-20261130 自然窗验收（12-01 为其部署后首个自然交易日）部分结算**：shadow 段 PASS（09:30–09:45 零 timeout/busy 警告）；trigger_context 段仍病（修复 A 范围外）。日 K 共享/预热（B/C）对 CPRT 无效，因其 Futu 日 K 恒 ret=-1、从未进共享缓存。

### 3.4 触发路径对 full context 的真实消费（修复设计约束）

只读核对 `trigger_flow.py`：
- **活消费**：`price`（entry_band 触发带）；`vwap_intraday`/`vwap`（VWAP 门 RFC-178，缺失 fail-open）；`change_percent`（L616-617）；`_emit_entry_shadow` 遥测字段（vwap/slope_5m/rsi/atr 等，仅观测）。
- **死消费**：`day_high`/`day_low`（L266-267 取、L290-293 兜底后**无任何下游使用**）；ctx 来的 `vol_ratio`（L268）——量能门实际用 `_calc_intraday_vol_ratio` 内部独立 `get_quote()` 取当日累计量（L487-494 注释明文"不用 ctx['volume']"）。

⇒ **不能简单照搬修复 A 换成裸 quote**：那会让 VWAP 门/extreme_gap 门静默 fail-open，等于偷偷放宽闸门（违反一次一变量）。有界化设计必须保住 price + vwap_intraday + change_percent 三个门输入（候选：quote 快照 last/prev_close/avg_price 是否语义等价，须影子对比门判定后再裁）。

## 4. F2：盘后追踪归因失真（真相已在 DB，报告没读）

报告把三类不同人群压成两种误导标签：

| 人群 | 报告标签 | 事实 | DB 真相载体 |
|---|---|---|---|
| 11 条饥饿票 | "⏸ 未触发(价格未突破入场确认条件)" | **全天零评估**，价格从未被观测，谈不上"未突破" | `metadata_json.terminal_block_reason=deferred_entry_data_unavailable`，counts={…:118}（11/11 全部在库） |
| BE/HUT | 同上 | extreme_gap 80/78 轮 + runaway_up 3（HUT）——**保护性拒追**（跳空>8%），非"价格磨蹭没到带" | terminal_block_reason=extreme_gap |
| ASX/MSFT | "❌ 触发未执行 \| 错失 +$63/−$0" | **chase_cap_enforced 保护闸**（ASX reprice 34.78>cap 34.2；MSFT reprice 475.4<cap 482.0），系统按裁拒绝追价，不是执行失败 | skip_reason 已写明 chase_cap_enforced；报告未区分 |

机制：`shadow_tracker.py` L363 EOD 兜底——skip_reason 为空时盖"未触发 (no_trigger: 盘中价格未突破入场确认条件)"。transient 数据原因按设计**不进**终态 skip_reason（trigger_flow L255 注释），于是饥饿票全天 skip_reason 空白 → EOD 盖上"价格未到"断言（一个从未被验证过的断言）。2026-10-17 已建 `terminal_block_reason` 元数据补记机制（L375-395，不动 skip_reason 字面，因 6+ 消费方按字面解析）——**真相已落库**。但 `feishu_push.py::_format_evening_message`（L360-380）只读 skip_reason 字面，**全文 0 处引用 terminal_block_reason**。

量化影响："理论参考 +$1697"中 **$776 来自 11 条零评估票**（CPRT+146/RBRK−51/CSCO+120/COIN+106/CAT+84/NVDA+38/ARM−48/MU+188/GOOG+138/AMZN−61/META+116），$921 来自 BE/HUT（保护性拒追的反事实）。把这些与"真实错失"混排，会系统性高估策略机会成本、并把数据故障误读为入场条件过严。

## 5. F3：NTES 4.4h 持仓 = W_WEEK 豁免按裁运行（非延迟缺陷）

初判"dead_signal 60min 却持 4.4h = 延迟 bug"，**经日志追证后推翻**：
- 23:55:59 CST（held=60min）：`[规则3.3-死信号·W_WEEK豁免] US.NTES peak=0.05%<0.2% — SIM水下仓多日持有豁免`（cur=−0.59%，净水下）。
- `overnight_decision.py::w_week_loser_exempt` 条件 = 开关 + PLAYBOOK 双臂 + **净水下** + ≤5 交易日；**无"必须隔夜"条件**——这是 2026-08-15 用户裁 Q3"盈利落袋为安, 未盈利的继续保持隔夜"+ §34 W_WEEK 回放裁决（n15：W_WEEK +$629 > W_SL +$463）的既定语义，日内新仓同样适用。
- 14:20 ET cur 转 +0.1234%（水上）→ 豁免条件 3 失效 → 死信号规则立即触发（held 264≥60、peak 0.12%<0.2%）→ DEAD_SIGNAL_EXIT +$0.40。metadata `dead_signal_exit={check_minutes:264.1, mfe_at_trigger:0.1234}` 自证。
- 反事实：若无豁免，10:56 ET 已按 −0.59% 离场（≈−$26 净）。**豁免本笔挽回 ≈$26**。11-30 META（134.8min）/TSLA（142.4min）同型：水下豁免 → 转正即死信号离场，三笔一致，非偶发。

⇒ 报告"入场即套牢"旗标对 NTES 入场质量的观察成立（MFE $5 < 手续费线 $6），但 4.4h 不是故障。可优化点在**呈现与测量**：报告应把"豁免→修复→转正→死信号"路径讲清楚，而不是暗示单纯入场时机差；该路径的经济性（修复到水上即被死信号收走、毛利被费吃光）值得单独打标测量，机制本身已毕业（exit_shadow dead_signal_60m_mfe0.2 PASS，N=465），**不重开阈值裁决**。

## 6. F4：捕获率偏低部分是结构性的（不提案调参）

STX MFE 0.79%→毛捕获 45%、SNDK MFE 1.05%→57%：adaptive_trailing 回撤 = clamp(0.4×MFE, **0.4%**, 1.2%)，低 MFE 单撞 0.4% 地板 ⇒ 45–60% 捕获是设计内数学，不是退出失灵。PANW 24% 因 SL_BREAKEVEN 先于 trail lock 触发（保本腿按裁工作）。NTES 毛 100%/净 9% 是费地板问题（峰值 $5 < 费线 $6）。
治理约束：退出参数"每周调参=过拟合机器"在案；RFC-160 eod_mfe_gate KILLED（11-10），同轴新 MFE 门/强平不得再提。**本 DEB 不提案任何退出参数变更**；若未来要评捕获率，先按 MFE 分桶攒 n≥30 的测量（报告层），再走 RFC。

## 7. 候选方向（全部待用户裁决；行为变更影子先行 + 一次一变量）

- **C1（P0·报告/测量层，修尺子白名单，零交易行为变更）**：盘后报告读 `metadata_json.terminal_block_reason(+counts)`，把四类人群分开呈现：①数据不可用·全天零评估（11 票，附评估覆盖 0/118）②保护性拒追（extreme_gap/runaway/chase_cap，与"执行失败"分列）③真实触发未执行（资金/时段/执行故障）④评估过且价格未到带。"理论参考"对零评估票标注"不可归因(未评估)"。skip_reason 字面不动（6+ 消费方）。EOD 兜底标签对"全天仅 transient 原因"的行改盖"未评估(数据不可用)"属可选第二步（动 skip_reason 字面，需先普查消费方，单独一变量）。
- **C2（P0·链路修复 RFC，DEB-20261124/20261130 同族可靠性修复，非新策略假设）**：trigger_context 有界化——在**不触碰**单飞契约/3s/排序的前提下，把飞行内工作缩到 3s 内可完成；必须保住 price+vwap_intraday+change_percent 门输入语义（§3.4），先影子并行对比门判定，再一次性切换。**明确排除**（既有裁决/契约禁止）：调大 timeout、按 symbol 放开并发/另起 worker、超时即释放槽、接纳迟到结果。
- **C3（P0·数据层，与 C2 独立）**：CPRT Futu 日 K 恒 ret=-1 根因（订阅/权限/标的状态？）；K 线配额窗在 CPRT 轮次被谁耗尽（scan_loop/LLMStrategyLoop 并发消费？未追）。实例修复；即使修好，结构放大器仍在（下一个慢票会复现级联），故 C2 才是耐久修复。
- **C4（P2·可选 cheap，单独一变量）**：cutoff 检查前置于取数（现 37/118 轮在 14:00 ET 后仍全量取数 + CPRT 继续投毒）。注意：会丢 cutoff 后 `_emit_entry_shadow` 样本，须先核注册影子消费方。
- **不提案**：退出参数调优、新 MFE 门/强平（RFC-160 KILLED）、UE/盘中侧信道复活（已闭合）、"第 95 个影子"、任何 n=4 基础上的策略结论。

## 8. 立案前强制检查（P0.5）

- **同轴既有影子枚举**（grep `app/playbook/shadow_registry.py`，非凭记忆）：本题非新入场假设。相关在册项：`p1_1_vwap_slope`（trigger_miss telemetry falsification 行，本 DEB 只读不改）、`vwap_gate_ab`（RFC-178 双臂，C2 不得动其门语义）、`volume_gate_vwap_relative`（**生产量能门**，C2 须保其独立 quote 路径）、`dead_signal_60m_mfe0.2`（已毕业 PASS N=465，F3 不重开）。C1 为报告层修尺子；C2/C3 为数据可用性/可靠性修复（DEB-20261124/20261130 家族），均不新增入场假设、不攒新影子。
- **既有裁决撞车普查**：单飞契约（DEB-20261124 §2/§3 刻意不改清单）、修复 A 边界（DEB-20261130 §2"不得调大 timeout/按 symbol 放开并发/增加 worker"）、W_WEEK 豁免（2026-08-15 用户裁 + RFC-130 双臂）、水深闸复活禁令（overnight_decision.py 内 2026-08-21 注释）、RFC-160 KILLED、退出调参过拟合教训——均已核对，本 DEB 候选不与之撞车。

## 9. 证据与可复跑命令

```bash
# 饥饿票遥测（11×118 仅 deferred）
./venv/bin/python - <<'EOF'
import json, collections
agg = collections.defaultdict(collections.Counter)
for line in open('data/trigger_miss_telemetry.jsonl'):
    r = json.loads(line)
    if r.get('date') == '2026-12-01': agg[r['symbol']][r['reason']] += 1
for s in sorted(agg): print(s, dict(agg[s]))
EOF
# CPRT 超时/配额/日K失败
grep -h "US.CPRT 入场取数暂不可用" logs/ftseek_us.log-20261202 logs/ftseek_us.log | grep -c timeout   # 117
grep -h "trigger_context: busy" logs/ftseek_us.log-20261202 logs/ftseek_us.log | wc -l                # 1182
grep "D::US.CPRT 等待" logs/ftseek_us.log-20261202 | head                                            # 27.3–28.1s 配额等待
# DB 真相载体（mode=ro）
./venv/bin/python - <<'EOF'
import sqlite3, json
db = sqlite3.connect('file:data/ftseek_us.db?mode=ro', uri=True)
for sym in ('US.CPRT','US.MU','US.BE','US.ASX'):
    md = json.loads(db.execute("select metadata_json from playbook_instructions where date='2026-12-01' and symbol=?", (sym,)).fetchone()[0] or '{}')
    print(sym, md.get('terminal_block_reason'), md.get('terminal_block_reasons'))
EOF
# NTES 豁免→转正→死信号
grep "US.NTES" logs/ftseek_us.log-20261202 | grep "W_WEEK豁免" | head -2
grep "US.NTES" logs/ftseek_us.log | grep "规则3.3-死信号" | head -1
```

代码锚点：`entry_data_fetch.py` L77-131（单飞/超时不清槽）；`auto_execute_flow.py` L511（稳定排序）；`trigger_flow.py` L262-283（full context + 超时不 fallback）、L255（transient 不进终态）、L266-268/L290-293（day_high/low、vol_ratio 死消费）、L487-494（量能门独立 quote）、L799-859（VWAP 门）；`shadow_tracker.py` L363（EOD 兜底标签）、L375-395（terminal_block_reason 补记）；`feishu_push.py` L360-380（只读 skip_reason）；`exit_engine.py` L1017-1080（规则3.3+豁免）；`overnight_decision.py` L58-110（w_week_loser_exempt 无隔夜条件）。

## 10. 未验证清单

1. CPRT 日 K ret=-1 的底层原因（订阅/权限/标的状态）未查；配额窗耗尽的来源（谁在 CPRT 轮次吃满 60次/30s）未追。
2. C2 的 quote 快照字段（avg_price 等）与 vwap_intraday/change_percent 的语义等价性未验证——RFC 设计项，须影子对比。
3. 11 条饥饿票"若被评估会否触发/成交"不可知——$776 理论参考是未观测反事实，不得读作真实错失。
4. n=4 当日读数不构成任何策略结论；KR1 功效恢复依赖 C2/C3 落地后的自然样本。
5. 未跑全仓 pytest（本批零代码改动，无需）；未重启；未 push。
6. STX trade_records.mode='normal' 而其余 3 笔 'futu_simulate'（source_type 均 PLAYBOOK_SIM）——元数据口径小差异，未追因，不影响结算。

## 11. 下一步（需用户裁决）

1. C1 报告层归因修复（修尺子白名单）：批准后单独一批实施 + 目标测试，零交易行为变更。~~不重启（推送脚本路径）~~ **【2026-12-02 更正：需重启】** `feishu_push.py` 是服务侧模块（盘后追踪推送在进程内 05:00 CST 跑），HotReloader 只热 reload `config/unified_config.yaml` 配置值、不重载 `playbook.*` 代码 ⇒ .py 改动必须 `systemctl restart` 才生效。原"推送脚本路径/不重启"判断错误，已在 §12 实施批重启并冒烟 7/7。
2. C2/C3 是否立项 RFC：C2 影子先行设计（门输入等价性对比），C3 数据层只读排查先行。两者独立、一次一变量。
3. 本 DEB + handoff 已落档；任何行为变更未经批准不实施。

## 12. C1 实施补记（2026-12-02，用户「继续下一步」＝批准 C1）

**范围**：仅报告/展示层修尺子（白名单先例：11-30 02:40 周日复盘 8 项修正批）。`app/playbook/feishu_push.py::_format_evening_message` 读 `metadata_json.terminal_block_reason(+counts)`（shadow_tracker 2026-10-17 已落库的真相），把未执行指令分列六桶；**不动 `skip_reason` 字面**（6+ 消费方按字面 SQL LIKE 解析：`no_trigger_counterfactual_replay` / `trigger_gate_report` / `deb20261007_funnel_breakdown` 等，已逐一核实它们读 DB 列而非推送文本）、不动 shadow_tracker、不动任何交易/闸门/单飞/3s/排序代码。零交易行为变更。

**六桶口径**（per-row 标签 + 总结分列）：
- 未触发四桶：①`starved` 数据饥饿（primary=`deferred_entry_data_unavailable`）→ `⚠️ 全天未评估(入场取数不可用×N) | 理论(参考·不可归因)`；②`protect` 保护性拒追（primary∈{extreme_gap,runaway_up,runaway_down}）→ `🛡 保护性拒追(...)`；③`gate` 评估后拦截（其他 primary≠after_cutoff）→ `🛡 评估后拦截(...)`，省略 EOD 通用兜底字面；④`no_trigger`（primary=after_cutoff 或无遥测）→ **保留旧 `⏸ 未触发(未满足触发条件)` 标签**（诚实"到截止都没触发"）。
- 触发后两桶：⑤`trigger_gate` 保护闸（skip_reason startswith 保护前缀清单）→ `🛡 触发后保护闸拦截 | {skip_reason} | 反事实`；⑥`trigger_missed` 真实错失（资金/时段/执行失败/**未知原因保守归此**，fail-safe 不掩盖真实执行失败）→ `❌ 触发未执行 | 错失`。
- 总结：`错失(触发未执行)` 只计⑥；新增 `保护闸拦截(反事实)` 计⑤；`理论参考(未触发)` 计①+②+③+④，其中①非零时追加 `[其中 $X 来自未评估票·不可归因]`；新增 `归因: ...` 计数行（仅非零桶）。**新桶为零时总结字面与旧版逐字一致**（向后兼容）。
- 口径小修正：幻影行（outcome=already_held & execution_price≤0）从错失/理论求和中排除（旧版按 `not executed` 求和，幻影 executed=1 本已排除；仅 executed=0 的幻影边缘行新版正确剔除）。

**12-01 真实数据只读渲染验证**（`file:data/ftseek_us.db?mode=ro`）：11 票零评估全部标 `⚠️ 全天未评估(×118)·不可归因`；BE/HUT → `🛡 保护性拒追(extreme_gap×80/78)`；ASX/MSFT → `🛡 触发后保护闸拦截 | chase_cap_enforced(...)`。总结：**真实错失由旧版 +$63 修正为 +$0**（ASX+63/MSFT-0 均为保护闸），`保护闸拦截(反事实): +$63`，`理论参考: +$1697 [其中 +$776 来自未评估票·不可归因]`，`归因: 未评估(数据) 11 | 保护性拒追 2 | 触发后保护闸 2`。$776(饥饿)+$921(BE517+HUT404)=$1697 逐条闭合，与 §4/§9 实证一致。

- **凭据**：改动 = `app/playbook/feishu_push.py`（+import json、3 模块常量、3 helper、六桶分支、总结分列）＋ `tests/test_playbook_feishu_push.py`（+12 例 `TestEveningAttributionDEB20261202`）＋本 DEB §12＋handoff。起点 HEAD `818f08556`（只读复查批）。重启前 MainPID=575802（12-01 11:14 起，运行 857d22156 app 代码）→ 重启后 **MainPID=689386**；BABA 在仓身份逐字不变（id=1952 / did=`DA-20261127213415-US.BABA-f1e0` / entry=`2026-11-27T10:27:36.339647-05:00`）。他人 WIP（obsidian_vault 42 项＋DEB-20261129）未触碰、未 add。由本提交入库，`git show --stat HEAD` 可核；未 push。
- **验证**：`PYTHONPATH=. ./venv/bin/python -m pytest tests/test_playbook_feishu_push.py tests/playbook/test_evening_push_dedup.py -q` ⇒ **34 passed**（22 既有＋12 新）；`... tests/test_terminal_block_reason.py tests/test_morning_push_generation_gate.py tests/playbook/test_be_pad_geometry_contract.py -q` ⇒ **27 passed**。重启前置核：`git status --porcelain -- app/ scripts/` 仅 feishu_push.py；`git log 857d22156..HEAD -- app/` 空；exit_ledger 0 intents/0 legs；playbook_exits 475 intents 全 BOOKED / 732 legs 全 TERMINAL；仅 BABA 在仓。`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` ⇒ **7/7**（启动段 11:36:42，0 Traceback/CRITICAL）。真实数据渲染命令见上（只读）。
- **未验证/下一步**：①未跑全仓 pytest（只跑目标子集 61）；②新格式要到**下一自然盘后推送（12-03 05:00 CST）**才在生产推送里可见，本批仅只读渲染验证；③C2（trigger 路径有界取数，须保 price+vwap_intraday+change_percent 门语义等价、影子先行）/C3（CPRT 日 K ret=-1 底层＋配额耗尽来源）仍待用户裁决，本批不实施；④单飞契约/3s/排序、退出参数、W_WEEK 阈值、RFC-160 已杀门均不动。
- **回滚**：`git revert` 本批 feishu_push.py 改动（或 checkout 818f08556 -- app/playbook/feishu_push.py）＋ `systemctl restart ftseek-us` ＋冒烟。已写 metadata_json 注记是纯只读消费，回滚报告层即恢复旧标签，无数据迁移。

## 13. C3 有界只读探针补记（2026-12-02，证据-only，**未实施任何修复**）

为给用户裁决 C3 提供实证，做了一轮只读探针（无 live SDK 调用、无代码/配置改动）。结论细化 §10.1：

1. **CPRT 共享日K缓存不陈旧**：`data/cache/daily_kline_v1.json`（752 票）含 `US.CPRT`，275 bars，末根 `2026-12-01`（与 US.STX/US.NVDA 逐字同），`fetched_at=1796160644`（≈12-02）。⇒ "缓存陈旧导致重取"假设**被否**。
2. **trigger 路径不读该共享缓存**：`app/data/market_data_router.py::get_daily_bars` 走 live Futu LV3（主）→ TwelveData（降级），自带 `cache_ttl_seconds=900` 内部缓存；grep 该文件**零** `daily_kline_v1`/`daily_kline_shared` 引用 ⇒ DEB-20261130 修复 B 的共享日K缓存按路径消费，**trigger/entry full-context 路径不在其消费面**，每轮仍 live 打 Futu。
3. **CPRT Futu 日K 恒 `ret=-1 msg=None`**（`LLMStrategyLoop` 与 `playbook-entry-data` 两线程同症），Router 每轮 TwelveData fallback 成功（60 bars）；但入场 worker `DATA_CACHE_PUBLICATION_ALLOWED=False`（`entry_data_fetch.py:87`）⇒ fallback 结果**不发布进缓存** ⇒ 每轮重取（F1"not cached"实证）。
4. **配额等待全是 CPRT 自身重试风暴**：12-01 session `K线配额…等待` 行 84 条**全部 `D::US.CPRT`**，等待 27.3–28.1s（60次/30s 窗，max_wait=30s）。⇒ 不是别的票挤占 CPRT，而是 CPRT 每轮（118 轮）对永久失败标的重复打 Futu，自陷配额窗。

**C3 候选方向（仅供 RFC 裁决，本批不实施、不攒影子）**：(a) 对持续 `ret=-1` 标的做熔断/退避，停止每轮重打 Futu；(b) 让 trigger 路径消费共享日K缓存（新鲜 CPRT 已在）——**属 C2  territory，须保 price+vwap_intraday+change_percent 门语义等价、影子先行，禁裸 quote 致门 fail-open**；(c) 追 CPRT Futu `ret=-1 msg=None` 底层（订阅/权限/标的状态，msg=None 无细节，需 OpenD 侧只读诊断）。**单飞契约/3s/排序不动**（DEB-20261124/20261130 刻意不改清单）。
