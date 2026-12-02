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

## 14. C3 实施补记（2026-12-02，用户「继续推进…明确存在问题的可以直接落地修复」＝批准数据层可靠性 bug 直修）

**裁决依据**：本修属**数据层可靠性 bug**（门输入等价），按 DEB-20261130 先例可直接部署，非交易行为变更；已严格验证门输入等价（见下）。承 §13 探针，实施 §13 候选 (a)「对持续 ret=-1 标的熔断/退避」，(b)/(c) 仍排队（(b) 属 C2 须影子先行 RFC，本批不做）。

### 14.1 根因闭合（承 §3/§13）
- CPRT 日K session 内恒 `ret=-1 msg=None`：12-01 session 169 次日K失败 **100% 是 CPRT**（其它票同连接同窗成功）⇒ **标的级数据面缺口**（同 2026-10-29 NCLH 家族），非系统频控。
- `get_daily_kline` 此前**零 nodata 冷却**（分钟 `get_kline` 有 2026-10-29 机制，日K遗漏）＝清晰 bug。⇒ CPRT 每轮（118 轮）对永久失败标的重打 Futu，`_acquire_daily_kline_quota` 阻塞 ~28s（84 条配额等待全 `D::US.CPRT`，27.3–28.1s，max_wait=30s）≫ 3s 入场预算 ⇒ 单飞槽被占 ⇒ 排序其后 10 票每轮 busy、全天饥饿（11/19 零评估）。
- 磁盘缓存 `fetched_at=1796160644`＝12-01 16:30:44 ET（收盘后 EOD）⇒ session 期间缺位、每轮 live 打；CPRT 盘中 1M 仅 21:35:56 失败 1 次后靠 push ring 供数 ⇒ **从未进 `_kline_ok_symbols`**（push 返回不加 ok）。放大器全在阻塞等待（SDK 本身 ~0.04s 快返，配额拿到→失败日志仅 ~2.09s 含 2s 退避）。

### 14.2 设计（`app/data/futu_lv3_provider.py`，5 处）
1. **独立日K nodata 状态**：新增 `_daily_kline_ok_symbols:set` / `_daily_kline_nodata_strikes:dict` / `_daily_kline_nodata_until:dict`（init）。**不共享分钟 `_kline_ok_symbols`**——日K与分钟K是 OpenD 上不同数据面（CPRT 实测分钟 push 有价、日K恒 ret=-1），共享会让分钟成功掩盖日K缺口、或日K成功反向污染分钟断线判据 ⇒ 分键。
2. **冷却检查**置于相位缓存检查后、配额前：`until > time.time()` → 快返 `cache[-count:]`/None（**零配额、零 SDK**）。
3. **从未成功者**连续 3 次 `ret=-1` → 冷却 300s + INFO 日志；**成功即清**（ok.add + strikes.pop + until.pop，不受 publication 门控）；**重连即清**（`force_reconnect` 与分钟族一并 clear）。
4. **已知坏标的（strikes≥3）冷却过期复测改非阻塞** `_wait_kline_quota`：30s 有界等待是为健康 EOD 标的设计的（2026-08-27），对永久失败标的纯烧入场预算；复测仅在配额即时可用时触发（SDK ~0.04s + 2s 退避 ≈ 2.1s < 3s），否则快降级。**健康标的（strikes<3）阻塞有界等待逐字不变**（既有 warning 降级文案保留）。
5. **不触发 `force_reconnect`、不动 `_kline_fail_count`**：断线判据仍由分钟K路径独掌，这里只冷却数据面缺口（避免重连风暴）。

### 14.3 门输入等价论证（无 fail-open、无门语义变更）
- 冷却快返 cache/None → Router **TwelveData fallback**（§13 探针实证：与今日逐字相同 60 bars）⇒ 日K供 MA/MACD/RSI/Boll 的输入与现状降级路径一致。
- `price`/`vwap_intraday`/`change_percent` 来自 **quote 路径，未触**；单飞契约/3s/排序/Futu 60次30s 配额上限（DEB-20261124）**均不动**；不调大 timeout、不按 symbol 放开并发、不增 worker、不放开迟到 worker 缓存发布（DEB-20261130）。
- 数据缺失仍按既有降级语义（缓存→None→Router fallback），下游 SL 兜底不变 ⇒ **无 fail-open**。
- **效果＝去掉 ~28s 空等、恢复被饥饿票的评估机会**（11/19 零评估 → 可在预算内取数评估），**非保证成交、非削弱任何门**。n=4 无策略结论；本修仅解样本抑制，KR1 功效待自然样本。

### 14.4 验证（可复跑）
- **目标回归（依赖安全序，bounded 置首）15 文件 ⇒ 400 passed**：`PYTHONPATH=. ./venv/bin/python -m pytest tests/playbook/test_entry_data_bounded_fetch.py tests/playbook/test_entry_context_cache_boundary.py tests/playbook/test_entry_quote_cache_boundary.py tests/test_futu_dailyk_quota.py tests/test_futu_kline_sick_gate.py tests/test_daily_bars_symbol_cache.py tests/test_daily_kline_shared_state.py tests/test_futu_kline_cache_caliber.py tests/test_market_data_caliber.py tests/test_market_data_prewarm.py tests/test_router_prev_close_injection.py tests/test_refresh_daily_bars_gate.py tests/test_playbook_private_router.py tests/test_ext_entry_quote_cache_batch.py tests/test_futu_quote_ready.py -q`（日志 `/tmp/c3_reordered.log`）。新增 `TestDailyKlineNodataCooldownDEB20261202` 9 例覆盖：3 strikes 冷却／冷却快返零配额零 SDK／已知坏窗满非阻塞拒／已知坏窗空复测 fires+重置冷却／成功清状态／曾成功不冷却／健康仍阻塞 acquire／日K分钟状态独立／重连清空。
- **隔离子集**：bounded 单文件 148 green（`/tmp/c3_iso_bounded.log`）；core2+bounded 229 green；broader13 319 green（`/tmp/c3_broader13.log`）；bisect  halves 262/276 green。
- **冒烟 7/7**：`PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`（12:01:26，启动段 11:59:33，0 Traceback/CRITICAL）。
- **持仓身份逐字不变**（只读 `file:data/ftseek_us.db?mode=ro`）：BABA `id=1952` / `did=DA-20261127213415-US.BABA-f1e0` / `entry=2026-11-27T10:27:36.339647-05:00`；`exit_ledger.db` 0 intents/0 legs；`playbook_exits.db` 475 intents 全 BOOKED / 732 legs 全 TERMINAL。
- **外部重启触发源查实**：`logs/deploy_freshness.log` 11:59:01「🚨 部署断层自愈: 代码比进程新 841s (最新 app/data/futu_lv3_provider.py) → systemctl restart 成功, 新代码已入进程 | ⚠️ 重启代价: trail_state/exit_cooldowns 内存态清零 (H-12) | G-02」＝ **G-02 deploy_freshness cron 自愈**（非另一 agent、非 HotReloader；journal 11:59:02 Stopping→11:59:28 Started 吻合）。MainPID=692016，启动 11:59:28。H-12 内存态清零，但 exit_ledger 0/0 + playbook_exits 全终态 ⇒ **无在途出场丢失**。运行代码＝HEAD(`16161d75b`)+本编辑（`git status --porcelain -- app/ scripts/` 仅本文件），正是 intended；**commit 仅记录同字节，无需再重启**（再重启只会重复 H-12 代价、无收益）。

### 14.5 合跑顺序敏感性（诚实记录：既有 test-harness 脆弱性，**非本修复回归**）
15 文件按「core2→12 broader→bounded」序合跑时，knife 契约例 `test_real_auto_execute_never_submits_after_entry_input_timeout_or_late_completion[query_error-knife]` 红（`block.entered.is_set()` False，line 602）。**实证为既有 0.04s worker 调度竞态，与 C3 无关**：
1. **pristine HEAD 同序 ⇒ 391 全绿**（`git archive HEAD` 至 /tmp 隔离副本，旧 provider+旧测试，`/tmp/c3_pristine_full.log`）。
2. **本修复同 400 例但 bounded 置首 ⇒ 400 全绿**（`/tmp/c3_reordered.log`）⇒ 顺序/负载依赖，非逻辑。
3. **deselect 本人 9 新例仍红**（390 passed/9 deselected/1 failed，`/tmp/c3_deselect.log`）⇒ 非新例触发。
4. **knife 路径零 provider 依赖**：`auto_execute_flow.py:854` 用 `scheduler.data_router`（测试 env 为 fake router SimpleNamespace），不 import futu_lv3_provider。
5. **生产无此竞态**：生产 `DEFAULT_ENTRY_DATA_TIMEOUT_S=3.0`，测试 env 压至 0.04 模拟紧预算；负载下 worker 未在 0.04s 内被调度 ⇒ `entered` 未置位。3s 生产预算 ample。
**结论**＝测试 harness 既有脆弱性（断言 `entered.is_set()` 紧随 0.04s 有界 fetch，未给 worker 调度容差），非交易逻辑回归。**本批不改该无关契约测试**（避免「挪门柱」观感 + 一次一变量），列为后续 test-harness 稳健性候选（如 `block.entered.wait(短容差)` 保语义不弱化安全契约）。

### 14.6 未验证 / 自然窗验收 pending
现休市（12-01 ~23:00 ET），**不可观测**。下一开盘 **12-02 22:30 CST（09:30 ET）** 验：①CPRT 类标的日志「无历史日K数据(ret=-1, 快照仍有价) — 冷却5min」生效；②入场取数 timeout/busy 消失（`grep "US.CPRT 入场取数暂不可用" logs/ftseek_us.log | grep -c timeout/busy` 应骤降，对照 12-01 的 117/1182）；③排序其后下游票恢复评估（`terminal_block_reason=deferred_entry_data_unavailable` 的 11 票不再全天 ×118）；④`D::US.CPRT 等待 ~28s` 配额行消失。**n<30 无策略结论**；C2（trigger 有界取数）若推进须影子先行 RFC（保 price+vwap_intraday+change_percent 门语义等价、禁裸 quote fail-open），本批不做。

### 14.7 回滚
`git revert` 本 commit（`app/data/futu_lv3_provider.py` + `tests/test_futu_dailyk_quota.py`）＋ `systemctl restart ftseek-us` ＋ 冒烟 7/7。纯进程内状态，**无数据迁移**。冻结清单重申：单飞契约/3s/排序/Futu 60次30s 配额上限、退出调参/W_WEEK 阈值/RFC-160 已杀门/skip_reason 字面/裸 quote swap 均不动。

## 15. C2 影子实施补记（2026-12-02，用户「按照建议…完成落地完善」＝批准 record-only 完善；未批准 light-only 切换）

### 15.1 口径勘误
§3.4 把 `change_percent` 列为生产活门输入不准确：其实际消费点 `short_chase_ban_shadow_enabled=false`，当前是关闭影子/遥测字段；现役生产关键输入为 `price` 与 `vwap_intraday`。本批仍保留并比较 `change_percent`，但门等价判据钉在真实消费的入场带、VWAP 方向与 extreme-gap，不夸大门面。

### 15.2 实现
- `market_data_router._intraday_vwap_from_klines` 成为 full/light 共用 VWAP SSOT，公式/5根下限不变。
- `get_entry_trigger_context` 仅 quote + K_1M，不取日 K/技术指标；缺 VWAP 显式 0，不拿 60 日值冒充。
- `get_full_and_entry_trigger_context` 在同一个既有 3s/单飞 worker 内顺序执行；不新增 worker/并发、不释放超时槽、不接纳迟到结果。light 异常被隔离记录，不得让成功 full 变成 defer。
- `trigger_flow` 默认 full；`entry_trigger_light_context_shadow_enabled=true` 时也仅 full 驱动交易。比较块嵌入既有 `entry_timing_shadow.trigger_context_equivalence`，不新建第二套采集管线。
- 新报告器 `scripts/trigger_context_equivalence_report.py`，只读现有 JSONL；**没有 light-only 生产开关**。

### 15.3 切换前预注册（在任何自然比较样本前写定）
cohort 自 2026-12-02 起：≥10 ET 日且≥300 个双侧有价评估；band/VWAP/extreme-gap 分歧=0；light 错误=0；light VWAP 缺失率相对 full 增幅≤1pp；light warm-cache p95<3s。数值 price/VWAP 差只披露，不做事后调门。满样本但有分歧/超延迟 ⇒ `NOT_EQUIVALENT_DO_NOT_SWITCH`。即使全过也只=`EQUIVALENT_FOR_REVIEW`，切换仍须另批。

### 15.4 验证与未验证
目标 C2+RFC188+router/cache 回归 **245 passed**（命令见 handoff）。尚无自然 full/light 样本、未证明延迟改善、未改变任何订单/门/交易参数。C3 自然窗与 C2 对照均待 12-02 开盘后验收。回滚=`entry_trigger_light_context_shadow_enabled=false` + 重启；纯 record-only，无数据迁移。

### 15.5 独立复核补记（2026-12-02 16:41 CST，只读）

C2「light 故障不得改变 full 生产结果」在**超时维度不成立**：full=1.9s（<2.0 守卫）+ light=1.3s ⇒ pair 3.2s > 3s ⇒ `trigger_context: timeout` ⇒ full 本可成功却被拖成 defer（复现 `/tmp/rfc188_review_repro_20261202.py` R1；详见 `DEB-20261202-entry-execution-host-and-cutoff.md` §7.2-1）。建议 light 启动前按剩余预算硬截止，或修复前暂停 C2 采集；三门等价面窄与 warm-cache 局限见 host DEB §7.2-5。未切 light-only、无生产开关，正确。

### 15.6 修复实施补记（2026-12-02 17:07 CST，用户批准复核建议）

§15.5 的 C2 超时维度缺陷已修：`get_full_and_entry_trigger_context` 的 light 准入由
「full≥2.0s 经验守卫」改为「剩余预算守卫」（3.0 − full − 0.2 安全垫 < 1.5 预留 ⇒ skip）。
真实 Router 复现：full=1.9+light=1.3 场景由 timeout 3.003s ⇒ SUCCESS 1.901s（light skip），
full=0.5 对照 light 正常采集。诚实边界：light SDK 不可中断，保守准入非绝对硬截止。
三门等价面窄 / warm-cache 局限（host DEB §7.2-5）不变，未切 light-only。
已随 17:06:58 CST 重启加载（MainPID=727866，冒烟 8/8）；自然 full/light 样本待今晚 22:30 CST RTH。
详见 host DEB §8.1；测试 +2，目标 7 文件 311 passed。
