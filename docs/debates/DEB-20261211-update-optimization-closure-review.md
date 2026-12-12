# DEB-20261211 · 更新与优化闭环复查

- 状态：**已复核，待整改**；本 DEB 只登记发现，不授权生产变更。
- 范围：`origin/main..HEAD` 四个本地提交、当前工作树未跟踪脚本/DEB、`handoff.md` 顶部现役队列、相关调度/运行凭据。
- 方法：两路独立只读复核 + 主会话定向复现；代码正确性、测量口径、调度闭环、SSOT/交付状态分开核对。
- 边界：未改生产代码/config/env/cron/注册表，未重启，未推送。除既有服务自身运行外，未执行生产交易写入。
- 总结：近期优化主体有测试与落档，但**不能认定为已全部闭环**。最重要的缺口是 RFC-220 实际无机械结算、09:09 自动重启无有效冒烟凭据、新 cron 未入台账；另有数个测量/研究工具会在空窗或错口径下产出貌似正常的读数。

## 1. 高优先级：结算与运行闭环

### 1.1 RFC-220 前瞻产物停滞，A 表 `n=0` 已失真

- `handoff.md:13` 写「12-08 cohort 起；当前 n=0 是窗前正常态」。
- `data/shadow/ext_revival_forward_latest.json:3-17` 的 `generated_at=2026-12-03T11:58:50+00:00`、`n_trades=0`，窗口开启后未更新。
- `app/playbook/shadow_registry.py` 对应项为 `eval_on_demand=True`；系统 crontab/Hermes 均无 `settle_ext_revival_forward` 或通用 `auto_adjudicate` 触发。
- 主会话按 `scripts/settle_ext_revival_forward.py:206-228` 同一 SQL、`split_signal_artifact`、EXT/premarket、窗口与净额门只读复算，已有 **3 笔**合格已平样本：
  - 2026-12-08 GOOG，pnl_net −164.59；
  - 2026-12-09 META，pnl_net +15.33；
  - 2026-12-09 NFLX，pnl_net +8.31。
- 另有未平样本不进入已平 cohort；3 笔远未过样本门，**只证明状态与机械结算缺失，不构成经济结论**。
- 整改：立即用既有结算器刷新一次产物；在「明确人工复核日期/负责人」与「record-only cron」之间选一，不能继续依赖无触发器的 `eval_on_demand`。排程变更须走台账与守卫。

### 1.2 09:09 G-02 自动重启未交接，当前进程无有效启动冒烟凭据

- `logs/deploy_freshness.log:23`：09:09:01 因 `app/event_stream/store.py` 新于进程 3302s，G-02 自动 `systemctl restart` 成功，并明确提示 trail_state/exit_cooldowns 内存态清零风险。
- systemd 实测：`MainPID=504019`、`ExecMainStartTimestamp=2026-12-11 09:09:06 CST`。
- `handoff.md:92-93` 的「交易进程零 import⇒零重启/零交易服务重启」只描述了 import 边界，没有覆盖 G-02 按 app 文件 mtime 自动重启的实际行为；`:100` 仍引用 08:02 PID 491003，`:33` 仍引用更旧 PID 339155。
- 主会话在 15:56 补跑 `startup_smoke_check.py --wait 90`：八项内容断言均显示通过，但最终 **exit 2**，原因是 `scripts/startup_smoke_check.py:304-315` 的新段新鲜度门拒绝数小时前的启动段。故只能记「事后内容断言未见异常」，**不能记「09:09 冒烟 8/8 通过」**。
- 独立复核未观察到两仓止损状态的实际损失，但这不等于重启事件已闭环。
- 整改：补记 G-02 事件、当前 PID、补跑真实结果和状态核对；今后凡写 app 文件均把 G-02 当作可能重启面，发布后主动核 `deploy_freshness.log` 并在新进程启动窗内跑标准冒烟。不要为了补凭据而无谓重启。

### 1.3 新夜间观测 cron 未入控制环台账，既有守卫已红

- 系统 crontab 已存在 `28 6 * * 2-6 ... scripts/night_slot_memory_observer.py`。
- `docs/CONTROL-LOOP-LEDGER.md` 与 `docs/references/crontab-loop-baseline.txt` 均无该脚本。
- 两路独立复核均复现 `tests/test_control_loop_ledger.py::test_crontab_loops_are_ledgered_or_baselined` 失败，`unaccounted=['night_slot_memory_observer.py']`。
- 整改：补台账 owner/角色/失败模式/回滚，再跑守卫；不得只把失败归为「其它套件不在本批范围」。

## 2. 测量与研究工具的正确性缺口

### 2.1 DA 研报年龄影子的队列命令会扫空窗

- `handoff.md:38` 指示 12-24 运行 `scripts/deb20261210_da_research_age_shadow.py --from 2026-12-10`。
- `scripts/deb20261210_da_research_age_shadow.py:59-61` 使用半开区间 `start <= day < end`，而 `:138` 的 `--to` 固定默认 `2026-12-10`；按队列执行即 `[12-10,12-10)`，为 **0 天**。
- `:122-129` 用 `max(1,n)` 将空窗展示成 0/0.0%，没有 fail-loud，容易误读为「旧闻问题消失」。
- 整改：`--to` 改为运行时 ET 日期或必填；明确开/闭区间；`days==0` 或 `analyses==0` 返回非零并禁止产出 verdict；同步修正 handoff 命令与补契约测试。

### 2.2 ATR 双源影子落盘路径与 DEB 不一致，等价窗判据不完整

- `app/risk/position_exit_monitor.py:96` 的 `BASE_DIR` 是仓内 `app/`；`:2633-2634` 因而实际写 `app/data/shadow/exit_monitor_atr_source_shadow.jsonl`。
- `docs/debates/DEB-20261210-netcap-speedup-and-fullchain-optimization-survey.md:188` 写的是根目录 `data/shadow/...`。实测根目录文件不存在，app 下文件已有 8 行；`tests/test_atr_source_shadow.py` 全部写测试都传 `_out_path`，未钉默认路径。
- 当前 8 行均为 MU，`atr_sdk=4.0`、`atr_shared=68.367971`、`diff_bps=160919.929`、`n_sdk=40/n_shared=275`、`last_bar_shared=2026-12-07`。这些样本**不能作为源等价证据**；record-only 主判定未因此改变。
- DEB `:190` 只有「≥5 交易日」时间门，未预注册数值容差、双源 as-of/最后 bar 对齐、新鲜度、覆盖标的数与异常率门；记录里也缺 `last_bar_sdk`，难以区分陈旧、复权与窗口差异。
- 已激活的 ATR 与 D2 quote-path 影子在 `app/playbook/shadow_registry.py` 未检索到对应条目，与 `AGENT.md`「在采影子未注册=禁止态」冲突。
- 整改：先修默认路径并补默认路径契约测试；补注册、owner、回滚与结算器；冻结等价判据后再计有效窗。任何数据源切换仍须另批，本复查不授权切换。

### 2.3 未跟踪 post-exit 路径尺有隔夜扫描缺陷与范围不实现

- `scripts/deb20261211_post_exit_path_ruler.py:25-26` 声称 L2 覆盖「同日与次一交易日」，但 `:277-316` 只接收并扫描出场当日 bars。
- `:341` 用 `(b[0] > start) or day != r['date']` 过滤 C2；隔夜仓的 `r['date']` 是入场日，导致实际出场日整天绕过 `start` 过滤，可能纳入真实出场前 K 线。
- 合成反例已复现：10:00 实际出场，09:30 的 SL 被错误当成出场后结果。
- 当前默认 cohort 143 笔，14 笔隔夜，3 笔为 RTH 隔夜退出；对这 3 笔用修正过滤重算，C2 结果恰好不变。因此这是**已确认的潜伏缺陷**，但不据此宣称现有汇总数已改变。
- `:579-581` 的 V3 else 文案在「均值>0 但 top3/t 不过」时仍会写「均值≤门」，应改为逐项列失败原因。
- 整改：补隔夜 RTH 合成回归、实现次一交易日 L2 或收窄文档；修复后重跑再引用。该文件当前未跟踪，按 WIP 处理，不得进入生产判据。

### 2.4 夜间内存观测器会把采集失败写成貌似正常的空结果

- `scripts/night_slot_memory_observer.py:34-63,80-85` 多处静默吞异常；`/proc` 失败与「没有重型进程」都可得到 `heavy=[]`。
- `HEAVY`（`:21-23`）含窗外 `event_stream_retention` 和未发现的 `run_daily_review`，却未覆盖独立复核列出的窗内 settler（如 `settle_extended_hours`、`settle_eod_depth_gate_shadow`、`exit_calibration_refresh`、`settle_winner_overnight_shadow`）。
- 写盘全失败时 main 仍可返回 0；空样本与成功采集未通过 receipt/退出码强区分。
- 整改：按实际 crontab 窗生成/核对名单；记录结构化错误与 `heavy_empty` 哨兵；0 样本/关键采集失败非零退出，再接入台账活性检查。

## 3. 防回归守卫与交付缺口

### 3.1 except-pass 棘轮已超基线，且「基线不得虚高」断言恒真

- 同正则同扫描面计数：`origin/main=932`、`HEAD=938`、当前工作树 **944**，基线仍是 932。
- 四个本地提交净增 6 处：`app/event_stream/store.py:37` 1、`app/risk/position_exit_monitor.py:2641` 1、`scripts/night_slot_memory_observer.py` 4。
- 未跟踪脚本再增 6 处：`da_chain_improvement_probe.py` 1、`da_forward_edge_scorecard.py` 2、`deb20261211_post_exit_path_ruler.py` 1、`validation_ruler_probe.py` 2。
- `tests/test_except_pass_ratchet.py:154` 的 `current >= BASELINE*0.95 or current <= BASELINE` 对任何非负 current 恒真，不能实现 `:152` 所述「防基线被悄悄放宽」。
- 整改：新增点逐处留痕/计数或显式处理预期异常；修复 tightness 断言并加合成单测；**不得通过抬高 BASELINE 消红**。

### 3.2 未跟踪 WIP 还引入 DB 连接 chokepoint 守卫红

- 独立复核复现 `tests/test_db_connection_chokepoint.py::test_no_new_literal_db_connections`：`scripts/validation_ruler_probe.py:252` 的新 literal-path `sqlite3.connect(...mode=ro)` 进入新违反集。
- 整改：走既有 DB path/connection SSOT；该脚本入库前必须跑完整棘轮家族，而非只跑自身功能测试。

### 3.3 唯一执行入口和证据未形成可复现交付

- `handoff.md` 当前另有 81 行未提交新增；其 A/B 条目依赖的 3 份 DEB 与多个脚本仍未跟踪。
- 12-24 机械点依赖的 `deb20261210_da_research_age_shadow.py` 本身未跟踪；干净 HEAD/origin 检出无法执行队列。
- `origin/main=8fc34934a`；真正只在本机 main 的提交是 `400dc2d90`、`41065b11d`、`5ec734be8`、`6aa987e7d`。
- 相反，`handoff.md:33-36` 所称 `6bb6aafe9/39a9b6140/2a65b9336` 未 push/待 push 已过时，三者均已是 `origin/main` 祖先。
- 整改：按 owner 拆分「正式交付」与「parked WIP」，提交 handoff+DEB+脚本+测试；真实本地四提交明确标未 push。是否 push 由用户另行授权。

## 4. 现役队列需要滚动清理

- B 区仍滞留 `handoff.md:70-82` 的已裁/已实施/历史项；12-11 的 A1 方向、A2 批1/2、P5 等实际待裁项只在流水，没有进入 B。
- A 表 `:35,:37` 空行截断 Markdown 表格；完成即移出的规则与 RFC-223 Phase 0、RFC-224 等滞留项不一致。
- 已到期或读数变化但状态未滚动：
  - RFC-188 `paired_n` 已由 0 变为 1（仍未过样本门）；
  - AMZN 12-02 已于 12-09 平仓，da_frequency 的 pending 日应重跑而非继续沿用 12-07 产物；
  - F2-② regime 的 12-10 22:01 CST 自然行已落库，A 表仍写「今晚待验」；
  - event-risk 已 4 pairs/2 ET 日，B4 已 5 夜/4 ET 日，be_half 最新 n=140/t=0.45/剔 top3 −4.4，FAIL 不变。
- C 区历史「RFC-220 待签/待实施」与 A 区当前前瞻标题并存，需写明关闭的是哪一阶段，避免被读成整个 RFC-220 已关闭。
- 整改：重建 A/B/C 的边界，所有 `eval_on_demand` 项写明确的下一人工机械点；进度数字滚动不改变原判据。

## 5. 本轮真实验证结果

| 验证面 | 结果 |
|---|---|
| 近期压缩/retention/净标签/perf_where/ATR/DA scorecard 定向回归 | **96 passed** |
| 五域生产库写入密封 | **748 passed** |
| `tests/risk/` | **415 passed** |
| 棘轮+根锚点+生产隔离组合 | **98 passed / 3 failed** |
| 三个失败 | except-pass 932→944；pipeline 3842>3700（既存已披露）；early_dead 1758 行历史污染（既存已披露） |
| 控制环台账、DB chokepoint | 独立复核分别复现新 cron 与未跟踪 WIP 导致的守卫失败 |
| 09:09 事后启动冒烟 | 八项内容断言显示通过，但 freshness gate **exit 2**，不算有效重启后冒烟 |
| 全量套件 | **本轮未重跑**；不声称全量通过，沿用前批披露的 117F/12E 仅作历史凭据 |

可复跑核心命令：

```bash
PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_event_stream_compress.py tests/test_event_stream_retention.py \
  tests/test_event_stream_phase1.py tests/test_first_night_net_label.py \
  tests/test_performance_trend_perf_where.py tests/test_atr_source_shadow.py \
  tests/test_da_forward_edge_scorecard.py -q

PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/coordinator/ tests/execution/ tests/web_dashboard/ \
  tests/playbook/test_compensation_entry_repair.py tests/test_batch_f_contracts.py -q

PYTHONPATH=. ./venv/bin/python -m pytest tests/risk/ -q

PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_except_pass_ratchet.py tests/test_hardcoded_utc4_ratchet.py \
  tests/test_naive_datetime_now_ratchet.py tests/test_pipeline_size_ratchet.py \
  tests/test_w2_field_cardinality_ratchet.py tests/test_w456_log_hygiene_ratchet.py \
  tests/test_adjudicated_note_anchor.py tests/test_chase_cap_anchor_headroom.py \
  tests/test_entry_anchor_dual_shadow.py tests/scripts/test_entry_anchor_dual_eval.py \
  tests/test_production_data_write_isolation.py -q
```

## 6. 建议整改顺序与不变边界

1. **先恢复证据链**：RFC-220 刷新与机械点、09:09 重启交接、控制环台账。
2. **再修尺子**：DA 空窗 fail-loud、ATR 路径/注册/等价判据、observer 失败可见性。
3. **再恢复守卫**：except-pass 与 tightness、DB chokepoint；所有改动跑完整棘轮家族。
4. **最后清理交付与队列**：post-exit 隔夜回归、WIP/正式交付分组、push 状态和 A/B/C 滚动。

全程不改交易门、阈值、仓位、REAL 授权，不自动切换数据源，不激活证据工厂或 RFC-226。本文是复查记录，不构成上述待裁方案的执行批准。

---

## 7. 整改实施记录（2026-12-11，用户「如你确定无误，按照建议执行补充优化完善」）

### 7.1 已实施

1. **RFC-220 结算闭环**：原结算器实跑刷新为 n=3（research 3/strict 0，2 ET 日），全样本净 −117.7141bps，样本门全 False，verdict=KEEP_SAMPLING。新增系统 cron `3 7 * * 2-6`（flock+timeout 300），注册表改 `eval_on_demand=False/stale_expected=False`；判据与 2027-02-28 死线不动。
2. **控制环台账**：夜间 observer、RFC-220、双源等价日结均登记 `CONTROL-LOOP-LEDGER.md §16`。新增 `5 7 * * 2-6` 双源只读日结；crontab 改前备份 `/tmp/ftseek_crontab_before_review_fix_20261211`。
3. **DA 空窗**：`--to` 默认当前 ET 日+1，仍明确为排他端点；目录缺失/零日/零分析带栈记录并 exit2，不写报告。新增 4 契约。
4. **ATR/D2 仪器**：ATR 默认路径改 `get_data_dir()/shadow`，OK/ERROR 均落行，补 `last_bar_sdk/same_last_bar/same_bar_count`；D2 同样补 status/错误行与带偏移时间。注册 `exit_monitor_atr_source_equivalence`、`entry_confirm_quote_path_equivalence`，真实停采开关与回滚写明。
5. **双源等价结算器**：新增 `scripts/settle_data_source_equivalence.py`。ATR=5 ET 日/30 有效/覆盖95%/日期与窗口对齐/p95≤5bps；D2=3 ET 日/90 有效/覆盖95%/报价时差≤30s/p95≤5bps。NO_DATA 不是 PASS；ELIGIBLE 仅呈裁。ET 起点修正为 2026-12-10（CST 12-11 08:02 激活的 ET 对应日）。首报 ATR 9行/有效0/KEEP_SAMPLING，D2 NO_DATA。
6. **ATR 旧证据迁移**：app/data/shadow 旧9行备份 `/tmp/exit_monitor_atr_source_shadow_pre_migration_20261211_172736.jsonl`，与根目录原子合并去重；重启后确认无迟到追加，旧路径文件移 `/tmp/exit_monitor_atr_source_shadow_migrated_20261211.jsonl`，未丢行。
7. **observer**：HEAVY 对齐实际 06:25–06:44 settler；所有采集错误结构化落行，`heavy_empty` 单列，host/服务关键字段缺失 `sample_ok=false`，零样本或关键失败 rc1。手动冒烟 1 样本、critical_failures=0；补注册 `night_slot_memory_observer`（PERMANENT_MEASURE），缺失/超龄进入既有注册表检查。
8. **post-exit WIP**：L2 补齐次一完整交易日，缺次日单列不入 L2；C2 按 exit_day 而非 entry date 过滤实际出场前 bars；V3 复合门失败文案不再谎称均值≤门。新增隔夜反例与次日路径测试。重跑覆盖 103/143=72%，V1 0.0803 ATR 中位，C1/C2 配对差均 −6.9493/−14.3457；V2 仅描述性提示，不自动立 RFC/改出场。日志 `/tmp/post_exit_path_ruler_fixed_20261211.log`。
9. **棘轮与 DB 守卫**：本批 12 个新增 except-pass 全修，另清 D2 旧2处，实测 944→930，BASELINE 只降至930；tightness 改纯函数并加「94/100 必须红」反例。DB chokepoint 修 `args.db` 属性假阳性，真实字面路径正例仍命中；`validation_ruler_probe` 改 SIM 显式路径 SSOT。
10. **handoff 队列**：RFC-220 n3、RFC-188 paired_n1、DA 降频15日＋PDD pending、be_half n140、event 4pairs/2日、B4 5夜/4日、regime 自然行均滚动；A 表断行修复；B 已裁项移出，当前未实施架构/nightly 项补登；C 区明确 RFC-220 仅关闭待签/实施阶段，fee_gate 当前为 12-14 观察期。旧 push 标纠正，真实本地-only 四提交保持未 push。

### 7.2 重启与对账

- 重启前：app/ 仅本批四文件，AAPL/PDD 两仓，exit_intents 全 BOOKED，无活动在途腿。
- 执行：`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`。
- 结果：MainPID **542547**，启动段 17:42:28 CST，**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261211_review_fix.log`。
- 重启后：AAPL/PDD 不变，exit_states={`BOOKED`:532}；journal 自 17:42 起无 Traceback/CRITICAL/ERROR。
- 09:09 旧进程的事后 exit2 仍按历史保留；本次新重启不篡改该记录。
- observer 补注册后做最终部署重启：18:00:06 CST MainPID **544320**，启动段 18:00:14，**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261211_review_fix_final.log`。重启前后均 AAPL/PDD、nonBOOKED=0；journal 无 Traceback/CRITICAL/ERROR。注册/守卫追加回归 **60 passed**。

### 7.3 真实测试与剩余失败

| 套件 | 结果 |
|---|---|
| 整改定向批（新工具/仪器/棘轮/registry/entry） | **161 passed** |
| risk＋entry＋registry＋event 合跑 | **561 passed** |
| 五域生产库写入密封 | **748 passed** |
| 完整棘轮＋根锚点＋生产隔离＋控制环＋DB chokepoint | **113 passed / 2 failed** |
| 剩余失败 | `pipeline.py` 3842>3700、early_dead 1758 行历史测试污染；均既存且未在本批扩大 |
| 全量套件 | 本批仍未重跑，不声称全量绿 |

### 7.4 独立终审反例修复

- **D2 ET naive**：终审实证 `legacy_ts` 来自 `now_et().replace(tzinfo=None)`，原结算按宿主 CST 会制造13小时假错位。`_quote_ts` 改为 naive 明确 `replace(tzinfo=ET)`，epoch 仍按 UTC；补「10:00 ET == 15:00Z」回归。
- **ATR partial-bar 可达性**：SDK 盘中可含当日 partial，router 缓存只用已收盘 bar。不剔盘中差异、不放宽 same-last/bar-count 门；结算改由 `observed_days + 原始总量`决定窗是否到期，到期后即使 valid_n=0 也明确 `FAIL_EQUIVALENCE`，避免永久 KEEP_SAMPLING。D2 同理。新增全无效到期反例。
- 终审修复回归 **48 passed**，并重跑 `data_source_equivalence_latest.json`；当前 ATR/D2 读数不变（有效0/NO_DATA），无生产行为变更、无需新增重启。
- 终审残角亦收口：undated 行计入总量，全部时间戳不可解析时 `FAIL_EQUIVALENCE` 而非 NO_DATA；最终定向回归 **35 passed**（与48P有重叠，不累加）。独立复核确认前两项修复闭环，未发现新引入的高置信问题。

### 7.5 未闭环与回滚

- 下一自然机械点：12-12 06:28 CST observer；07:03 RFC-220；07:05 双源等价。部署/手动首跑不冒充自然 tick。
- ATR/D2 尚无有效等价样本；任何数据源切换仍须用户另裁。
- 证据工厂 D9=暂不执行，RFC-226、A1/A2/P5/D3/nightly P1–P4 均未被本批激活。
- **本批未 commit、未 push**。回滚=删两条新 cron，按上述文件清单还原代码，ATR/D2 env 置0后重启＋冒烟；报告和历史影子数据留档。

---

## 8. 首个完整美股收盘后的自然窗复核（2026-12-12，用户「昨日美股已经收盘，请复查过程和所有修复项是否合理正常」）

### 8.1 已验证正常的闭环

1. **observer 首个自然窗**：06:28–06:45 共 **36 样本，critical_failures=0**，`logs/night_slot_memory_observer.log` 正常结束。捕获真实资源尖峰：06:30:32 宿主 available **507MB**，`settle_extended_hours` PID629269 RSS **1,123,436kB**；06:38 `breakeven_shadow_settle` RSS **571,092kB**。随后 available 恢复至约1.2–1.7GB，当前约1513MB；内核日志未见 OOM。观测器发挥预期作用，但 P5 内存治理不能据此视为完成。
2. **RFC-220 07:03 自然日结**：n=4（research 4/strict 0）、3 ET 日，新增 12-11 META 净 +$65.34；合计净 −$75.61、全样本 −45.5264bps。样本门全 false、UNDERPowerED、verdict=KEEP_SAMPLING；无自动复活/放大/REAL。
3. **D2 时区与等价门**：真实采集32行、8标的，全部 status=OK、时间对齐有效，未再出现13小时假错位。p95 |diff|=**9.424bps**，超过5bps门；仅1 ET 日且32<90，故 KEEP_SAMPLING 正确。最大三行 GME −10.984 / MU −9.424 / MU −8.37bps，实际双报价时差仅约0.01–0.04s，属于价格/源差异，不是时区误判。**D2 工程修复正常，但数值等价未通过。**
4. **ATR 无新增样本的归因**：文件仍为迁移后的9行、有效0。09:29 启动对账为「主线内存0 / Playbook自管AAPL 1」；`_get_atr` 位于主线 `ExitMonitor.scan_positions`，当前没有合格主线仓位触发该路径。进程 env 已确认 ATR=1，且日志无 ATR 影子异常。因此这是**采集对象缺失/覆盖饥饿**，不是服务故障，也不能宣称等价窗在正常积累。后续状态应显式标 `NO_ELIGIBLE_POSITION`，避免只有 KEEP_SAMPLING 造成误解。
5. **post-exit 尺**：以 `--to 2026-12-12` 重跑，cohort=145、L2覆盖103=71%、overnight=15；C1均值 −6.9493、C2 −13.635，仍不支持延长持有；V1中位0.0802 ATR。日志 `/tmp/post_exit_path_ruler_review_20261212.log`。V2仍仅描述性提示，未自动立RFC/改出场。
6. **事件压缩**：raw_events=16427，其中 z64=2106、非空前文明文=0；最近20行解压+payload_hash全部通过。canonical=52858，行数自然增长，未见数据丢失。
7. **账实/交易**：PDD 于09:34:03 ET以 SL_BREAKEVEN 正常平仓，净−$11.67；当前仅 AAPL 一仓，exit_intents=535且全 BOOKED、无活动在途腿。09:29启动券商/本地对账一致。UBER trade2023净−$8.2967与修复记录一致，但同类自然事件未复发，不能把部署等同于实战根治。
8. **其它读数滚动**：RFC-188 `paired_n=2`、instrument_complete=false；DA降频重跑 days=17、pending_days=0，cap2 Δ−21.8681bps / cap3 Δ−11.808bps，仍 TOO_EARLY。均无阈值/死线改动。

### 8.2 后续重启与启动健康

- 18:00之后另有三次部署：12-11 19:15 MainPID554492、12-12 07:56 MainPID637662、09:29 MainPID646275；均有对应 commit/DEB凭据，非不明进程漂移。
- 当前 **MainPID=646275 / active / NRestarts=0**，09:29 G-02 因 vix_monitor.py 新于进程自愈重启；`DEB-20261212-vix-alert-flap-dedup.md` 记录8/8冒烟。启动段 ConfigValidator/热重载/SSOT/双臂/退出与入场循环均见正常证据，启动对账 AAPL一致。
- 当前 handoff A表仍写旧 PID544320、RFC220 n3、DA pending PDD，属于SSOT滚动滞后，本复核已同步更新。

### 8.3 新发现，不能判为全部正常

#### A. UBER D 仪器的 REAL 账户路由仍错误（重要）

- `app/playbook/playbook_service.py:62-68` 虽按 target_env 选择 `trade_env=0/1`，但数据库路径固定为 `data_dir / 'ftseek_us.db'`。
- REAL 分支应读隔离 REAL 库；当前 REAL 会在 SIM 库查 trade_env=0，得到 None/错误态，与 DEB「D REAL读已修」表述冲突。SIM 当前不受影响，REAL 也未获下单授权，但 REAL 影子证据不可依赖。
- 应改走 `get_trade_records_db_for_arm(target_env)` 等既有账户路径 SSOT，并加 REAL 路径断言；本复核只登记，未改代码。

#### B. 后续并行批使三条守卫重新变红

当前复跑 **52 passed / 3 failed**（数据等价、ATR/D2、observer、控制环、except、W6、DB）：

1. `except-pass` 930→932：`app/pipeline/order_executor.py:5178-5179` 与 `app/playbook/playbook_service.py:81-82`。前者 MARKET 成交后 `tracker.update_order_state` 失败静默，可能让 UBER 修复的追踪链再次失真；后者 D 仪器整段异常静默。
2. W6 异常栈：`order_executor.py:5161`、UBER C 推送 `position_exit_monitor.py:722-723`、`vix_monitor.py:259-260` 连续失败单行 warning 均缺 exc_info。VIX 单行重复是刻意降噪，但当前实现与 W6「告警必须带栈」契约冲突，须明确统一契约，不能只称既存红。
3. DB chokepoint：`playbook_service.py:64` 字面 REAL/SIM 共用路径，既是路由正确性问题也是 SSOT 违反。

这些点来自后续 UBER/VIX 并行提交，不回溯否定昨日整改；在修复前，不能再宣称全守卫绿。

#### C. 资源与外部源仍是开放风险

- observer 已证 settler 单进程可超过1.1GB、宿主 available 可短时降至507MB。未见 OOM不等于资源安全，A1-P5 内存帽/并发闸仍须评审。
- FRED 仍有间歇10s超时；防抖自然窗已证 WARNING→NORMAL→WARNING 推送0，但日志降级/外部源恢复不是同一回事，跨日24h重推与D口径行仍未自然验证。

### 8.4 独立代码审查追加发现（均已定向复现）

#### D. ATR 旧格式行污染覆盖率分母（重要）

- `settle_data_source_equivalence.py` 将缺 status/last_bar_sdk 的旧9行计入 total，却不计入 valid，与注册表「旧行不计有效等价窗」语义冲突。
- 定向反例：30个新有效行（5 ET 日、diff=0）＋旧9行 ⇒ total=39、valid=30、coverage=**0.7692**、verdict=FAIL_EQUIVALENCE。即使新仪器完全等价，也会因旧行失败；当前设计需约171个新有效行才能达到95%。
- 应在扫描时排除 legacy-schema 行（单列 legacy_excluded_n），或把有效 schema cutoff 固定到修复部署后；不得靠抬阈值解决。

#### E. post-exit 次日发现遗漏逐日K文件（重要）

- `deb20261211_post_exit_path_ruler.py` 只从 `full_days()`（全史1m快照）发现后续 session，没有从 `data/replay_bars/` 的逐日文件发现下一交易日。
- 当前数据实证：25个缺次一 session 的样本中，**10个**在逐日目录已有后续文件，例如 ACN 11-03→`US_ACN_2026-11-04.json`、AMD 11-10→`US_AMD_2026-11-11.json`。现有71%覆盖因此带全史文件可得性选择偏差，V2也不能视为全cohort无偏读数。
- 应合并全史与逐日候选日期，逐个经既有 `day_bars()` 质量门验证，再重跑；本复核未把现有71%当成最终真值。

#### F. 其它非阻断但应修的工程点

1. 注册表 ATR/D2 以原始 JSONL lines 计数，当前可出现9/30但 valid_n=0；应改读日结报告 valid_n，observer也应按自然采集日而非tick行数计进度。
2. 全坏行文件会保持 KEEP_SAMPLING：`summarize([], bad_lines=12, 'd2')` 实测 total=12/valid=0/KEEP_SAMPLING。应 FAIL_EQUIVALENCE/CORRUPT，不得让截断写盘伪装采样。
3. observer HEAVY 仍漏06:25的 `ssr_shadow_daily`、`exit_disable_cf_shadow` 与06:44的 `short_supply_funnel_report`；首自然窗只归到5类进程，须补名单或收窄为 selected settlers。
4. post-exit `post_fav_pct/post_adv_pct` 在整段未向该方向延伸时可为负，与“最大延伸幅度”语义不符；应将延伸幅度钳到0，或明确另存signed/magnitude字段后重跑。
5. `store.py` 在 kill-switch 检查之前先 probe z64 并 warning+exc_info；EVENT_STREAM_COMPRESS=0且明文以z64开头时会产生预期内全栈日志。应先判开关，并将该兼容分支改为有节流的非堆栈记录。

### 8.5 结论与建议顺序

**昨日整改的核心机制与自然日结总体合理，交易账实一致，无自动切源/改门/REAL行为；但不能给出“全部正常、全部闭环”的结论。** 建议顺序：①修 REAL 路径与 UBER tracker 静默失败；②修 ATR legacy 分母与 post-exit 次日发现两个重要测量偏差；③清三条守卫并统一 VIX/W6契约；④把 ATR 标为合格仓位缺失、注册表改有效样本计数；⑤P5评审1.1GB settler尖峰；⑥继续D2数值等价与VIX跨日自然窗。

本复核未改生产代码/config/env/cron/注册表，未重启、未提交、未推送；仅刷新既有只读结算/研究报告并回写文档。

---

## 9. 用户离场授权后的完成批（2026-12-12，用户「我要离开了，请继续修复，授权你完成」）

### 9.1 已全部实施的登记修复

1. **REAL 路由与 D 仪器**：`playbook_service._entry_portfolio_state_shadow` 改走 `get_trade_records_db_for_arm(target_env)`，记录实际 `db_path`，OK/ERROR 均落行且异常带栈。测试钉 REAL 必须连接 `ftseek_us_live.db`，不再只测返回字段。
2. **UBER 执行链**：`order_executor` MARKET 注册失败与 FILLED tracker 同步失败均 warning+exc_info，删除两处 except:pass 中的一处；FLAT_ALL 推送失败也补 exc_info。测试复用 `prod_db_seal`，该用例不再写真实 trail_state.db。
3. **VIX/W6 统一契约**：首次失败 WARNING 带栈；连续重复改 INFO+streak，明确首警已带栈。既不重复全栈，也不绕过 W6。契约测试同步重写。
4. **ATR 有效窗**：legacy-schema（缺 status/last_bar_sdk）退出 total/valid 分母并列 `legacy_excluded_n`；仅旧9行时 verdict=`NO_ELIGIBLE_POSITION`。30新有效+旧9的反向用例现为 coverage=1.0/ELIGIBLE。全坏行也 FAIL_EQUIVALENCE，不再 KEEP_SAMPLING。
5. **注册表计数**：ATR/D2 改读 `data_source_equivalence_latest.json` 的 `atr.valid_n/quote_path.valid_n`；observer 新增 latest 报告，按 `observation_days` 计数、min_n=3，不再把 tick 行当自然日。实际报告 ATR=NO_ELIGIBLE_POSITION、D2 valid=32、observer=1个有效自然日（后续§9.5修正计数口径）。
6. **post-exit**：`future_session_days` 合并全史1m与逐日K候选，再由 `day_bars` 质量门筛选；fav/adv 延伸幅度钳0。真实重跑覆盖 **103/145=71% → 113/145=77.9%**，`l2_next_day_missing 28→18`、`c2_horizon_truncated 26→21`，V2 judgeable 34→41；C1/C2 仍为负，未改变策略结论。
7. **observer**：HEAVY 补 `ssr_shadow_daily`、`exit_disable_cf_shadow`、`short_supply_funnel_report`；latest 原子报告包含自然日/样本/关键失败/坏行。
8. **event_stream**：先检查 EVENT_STREAM_COMPRESS，再做 z64 probe；kill-switch 下不 probe/不告警。预期明文兼容警告限进程一次，兼顾 W6 与热路径日志成本。

### 9.2 真实验证

| 验证面 | 结果 |
|---|---|
| 全部新修契约＋except/W6/DB/控制环 | **94 passed** |
| risk＋VIX＋registry＋event | **597 passed** |
| 五域生产库写入密封 | **748 passed** |
| 完整棘轮/根锚点/生产隔离/控制环/DB | **113 passed / 2 failed** |
| 剩余失败 | 仅原已声明 pipeline 3842>3700、early_dead 1758 行历史污染 |
| 语法/undefined-names/diff-check | 通过 |

### 9.3 部署

- 重启前：AAPL一仓，exit_intents 535全BOOKED、nonBOOKED=0；app/改动均属本批及已批并行WIP。
- 执行标准 SOP 后：MainPID **660557**，启动段 12:17:24 CST，**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261212_complete_repairs.log`。
- 重启后：AAPL不变、nonBOOKED=0，journal无 Traceback/CRITICAL/ERROR。

### 9.4 边界与未验证

- 本批除修复 UBER 已有错误处理外均为 record-only/测量/日志/注册表；未改交易门、阈值、仓位、REAL授权或数据源。
- pipeline 拆分与 early_dead 生产历史数据隔离未借本授权贸然实施，仍是独立高风险事项。
- D2仍需≥3 ET日/90有效行且p95≤5bps；ATR需合格主线仓位恢复；VIX跨日24h重推、D口径行及UBER同类自然事件仍待观察。
- **未 commit、未 push**。回滚=按本 DEB 文件清单还原，重启+冒烟；报告与历史影子数据留档。

### 9.5 独立复核的三项收尾与最终部署

- **observer 计数**：仅窗口内 `sample_ok=true` 样本计自然日，旧schema/窗外手动冒烟不计；零样本或关键失败运行不刷新 latest。实际 `observation_days=1`，不再以2天虚高进度冒充3天门。
- **原始采集新鲜度**：`ShadowItem` 新增 `raw_data_path`，ATR/D2/observer 均同时检查原始JSONL缺失与超龄；每日刷新日结 latest 不再掩盖采集断流。新增原始超龄行为级反例。
- **post-exit 完整日**：`_first_complete_session` 遇半日市继续找下一完整交易日。真实覆盖再由113/145升至 **116/145=80%**，`l2_next_day_missing=15`、V2 judgeable=44；C1/C2仍负。
- 三项定向 **71 passed**；含 raw freshness 的完整守卫 **134 passed / 2 failed**（仍仅原既存两项）。
- 最终重启 MainPID **662072**（12:36:55 CST），启动段12:37:05、**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261212_final_all_repairs.log`。AAPL不变、nonBOOKED=0，journal无 Traceback/CRITICAL/ERROR。

### 9.6 最后三项语义收口

- ATR raw 新鲜度检查消费日结 `NO_ELIGIBLE_POSITION`：预期无合格仓位不再被周检误报为断流；报告不可读时不豁免。raw 检查移到 `.db` 主路径早退之前，避免字段失效。
- post-exit 改 `_sessions_through_first_complete`：保留半日市真实 bars，`path_days` 按实际日期数，不再使用非连续价格窗。实跑覆盖116/145与V2 judgeable=44不变，C1/C2仍负。
- 语义回归 **34 passed**；最终完整守卫 **136 passed / 2 failed**（仍仅原既存两项）。
- 最终部署 MainPID **663694**（12:57:35 CST），启动段12:57:39、**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261212_atr_failure_instrument.log`。AAPL不变、nonBOOKED=0，journal无 Traceback/CRITICAL/ERROR。

### 9.7 ATR 失败路径覆盖收口

- `_calc_atr_from_kline` 在 quote_ctx 未就绪、ret/行数不合格、请求异常时也调用 `_atr_source_shadow(0.0, n)`；失败不再是 NO_ELIGIBLE_POSITION 的伪装来源，而会留下无效/ERROR证据。主返回值与止损行为不变。
- 新增失败接线回归，ATR/风险可见性/棘轮/DB合跑 **65 passed**。独立复核此前所有登记项均已确认闭环。
