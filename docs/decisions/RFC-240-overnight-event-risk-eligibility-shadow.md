---
title: RFC-240 隔夜事件风险与隔夜资格的只读对照（草案，留痕补丁已批准）
status: draft
related_deb: DEB-20270101-chain-architecture-review
related_rfc: RFC-225
updated: 2027-01-01
---

# RFC-240：隔夜事件风险 × 隔夜资格——只读对照（草案）

> **经济比较仍未激活**。本 RFC 只固定研究问题、口径与判据，不改任何生产行为；任何生产接线需用户单独裁决。2027-01-01 用户已单独批准 §9 下一机械点的 **record-only 留痕补证**，实施与边界见 §10；这不等于隔夜资格门或经济实验激活。

## 1. 为什么是这个方向

2026-10-02～12-31 的 529 笔 PLAYBOOK_SIM 已平仓中，`OVERNIGHT_GAP_STOP` 33 笔净 **-8601.14**，是最大亏损桶；可 join 的 21 笔里 **92.06%** 的亏损来自持有路径，入场偏移仅 6.33%。同时 Kimi 复核指出 RFC-225 实臂并未校验「原计划是否真会隔夜」。所以要回答的不是「入场价再准一点」，而是：**哪些仓本不该隔夜，事前能否识别**。

## 2. 研究问题

在**决策当时可得**的信息里，是否存在能区分「隔夜后跳空止损」与「隔夜后正常修复」的标记；若有，隔夜资格（允许/不允许持仓过夜）的反事实净影响是多少。

## 3. 既有资产复用（不新增平行采集）

- `playbook_event_risk_shadow`（现役 cron，催化剂→SIM 出场/隔夜侧）：提供事件标记与 OPEN_SIM 持仓口径。
- RFC-225 隔夜跳空预算 canary 的 trim 记录与 q99。
- `trade_records` 的 `exit_reason`、MFE/MAE、`pnl_net`；`scripts/loss_decomposition_report.py` 的分桶与日聚类。
- `premarket_exit_shadow` / `afterhours_exit_shadow` 的延长时段路径。

**缺口先补测量**：`would_hold_overnight` 反事实——按当时退出规则与 EOD 豁免判定，该仓在原计划下是否真会持有过夜；判不出记 UNKNOWN，不补 0。

## 4. 口径与人群

- 人群：`source_type='PLAYBOOK_SIM'`、已平仓、`exclusion_reason` 为空、且确曾跨越至少一个 ET 收盘（当日平仓不进隔夜池，单独列出）。
- 分桶：是否 `OVERNIGHT_GAP_STOP`、跳空幅度、方向、入场距收盘时间、事件标记有无与类型。
- 净额一律用 `pnl_net`，缺净额行只计数不进金额（沿用 RFC-239 的披露口径）。
- 事件标记必须在决策时刻之前可得；事后才公开的新闻不得作为事前特征。

## 5. 反事实计算

对「不隔夜」臂：以 EOD 决策点的可成交价（反向滑点+费用，含多腿最低佣金）平仓，之后不再产生隔夜损益；与原路径净额比较。对「仍隔夜但减仓」臂只做参考，不与 C14 已裁决的机械 EOD 减仓混同——本 RFC 的动作是**资格判定**，不是固定比例减仓。

## 6. 判据（读数前冻结，激活时不得再改）

1. 覆盖：隔夜池的事件标记与 `would_hold_overnight` 可判定率 ≥95%，不足则 `INSUFFICIENT`。
2. 样本：隔夜池 ≥120 笔且 ≥40 个 ET 日；不足只报实际 n 与 MDE80，不下结论。
3. 判读：按 ET 日聚类的净增量 bps/笔、80% CI、MDE80、剔除最优一日后的净值；同时报误杀（被拦但原路径盈利）与漏放（放行但仍跳空止损）。
4. 任何生产接线（隔夜资格门、减仓实臂）都需另立 RFC + 用户裁，本对照不产生交易授权。

## 7. 不做

不重开 C14（机械 EOD 减仓）、C11（放宽止损/补仓）、C9（按未触发集错失收益改入场）；不为攒样提高交易频率；除 §10 已获单独批准的只读补证外，不新增 cron、推送或采集进程。

## 8. 激活前检查清单

- [ ] 注册表同轴项枚举与编额确认
- [ ] 事件标记的可得时点审计（防止前视）
- [ ] `would_hold_overnight` 判定器与现行退出规则逐条对拍
- [ ] 报告只读、输出到指定目录、不写交易库

## 9. 首轮只读读数（2027-01-01，`scripts/overnight_event_eligibility_report.py`）

复跑：`PYTHONPATH=. venv/bin/python scripts/overnight_event_eligibility_report.py --days 120 --out /tmp/overnight_eligibility.json`（实跑 `/tmp/overnight_eligibility_20270101.json`；测试 `tests/test_overnight_event_eligibility_report.py` 9 passed）。

- **样本门已过**：隔夜池 **121 笔 / 59 个 ET 日**（要求 ≥120 / ≥40），当日平仓 579 笔另计；池净额 **-9270.25**，日聚类 t **-5.01**，MDE80 **91.40bps**。
- **标签名实核对**：`OVERNIGHT_GAP_STOP` 39 笔全部确认跨夜，名实不符 0；该桶净 **-10390.31**。
- **但两项覆盖率均为 0**：事件事前覆盖 **0/121**（6 笔可关联的事件标记都晚于 EOD 决策点，不能当事前特征）；`would_hold_overnight` 可判定率 **0/121**（历史判定缺可复现输入）。历史 EOD 价 98/121 可得，但因反事实资格不可判定，合格配对为 0。
- **结论：`INSUFFICIENT`**，原因为 `event_coverage_below_95pct`、`would_hold_overnight_coverage_below_95pct`，**无经济结论**，不得据此设隔夜资格门。

### 下一机械点（需另行裁决）

1. 让事件标记在 **EOD 决策点之前**落盘（现役事件影子的标记时点晚于决策点），否则该轴永远无法判读；这属于新增/前移采集，须先核注册表编额与同轴项。
2. 为 `would_hold_overnight` 记录当时判定输入（EOD 豁免的资格条件与价格），或在离线侧实现可与现行规则逐条对拍的判定器。
3. 在上述覆盖率达到 95% 前，本 RFC 不进入经济比较，也不产生任何隔夜减仓/资格门的实施授权。

## 10. EOD 决策前留痕补证（2027-01-01 用户批准，scripts-only）

### 10.1 根因订正

首轮 121 笔中 **107 笔入场早于 2026-12-08 事件影子启用**，历史缺口是主因；但其余 14 笔也没有事前 pair，不能全归咎于启用日期。现役系统 cron `7-59/15 * * * 1-5`（`CRON_TZ=Asia/Shanghai`）在冬令时 **04:37=ET14:37、04:52=ET15:52**，并非结构性只有 EOD 后才评估。真正的持续缺口是 `playbook_event_risk_shadow.py` 只对非 `NO_CHANGE` 写 `pairs.jsonl`，因此事前评估过但无事件的仓仍被报告判为 UNKNOWN。故不新增平行事件规则，而是在决策前快照中保存**含 NO_CHANGE 的全量 verdict**。

EOD `would_hold_overnight` 所需输入核定为：仓身份/方向/数量、入场时价、当时 last/bid/ask 与源时戳/报价龄、毛浮盈与费用垫后的净浮盈、cohort/horizon/SL/TP/peak、隔夜总开关、W_WEEK 开关/水深/最大持有日、reentry 首夜开关与指令匹配、patient-exit 状态，以及 RFC-225 使用的 gap q95/q99、观测数/来源。历史行没有共同落盘这些点态输入，不能用最终 `metadata.overnight_arm` 反推。

### 10.2 实施与边界

- 新增 `scripts/overnight_event_eligibility_snapshot.py`：仅在 ET 交易日 **15:40–15:50** 对 `OPEN_SIM_SQL` 同口径开放仓写 `data/shadow/overnight_event_eligibility/snapshots.jsonl`，每仓每 EOD 幂等一行；空仓不写行，`--dry-run` 零文件写入。价格 USD/股、金额 USD、百分比 percent、报价龄 seconds，所有快照/决策时间带数值偏移。
- 事件复用 `evaluate + classify_position`，保存 `NO_CHANGE/REVIEW/CONFLICT/SHADOW_EXIT_CANDIDATE` 与 hits；EOD 豁免复用 `overnight_eod_decision`，PRE_CLOSE 投影只组合 `cohort_b_skip_eligible`、总开关与权威豁免结果，不重写豁免规则。patient-exit、缺/陈价或权威器异常时仅留输入，`decision_reproducible=false`、值为 UNKNOWN。
- 交易/事件/新闻库全部 `mode=ro + query_only`；Futu 仅 `get_market_snapshot`，零订单、零交易库写、零推送。无 `app/` 运行逻辑改动；唯一 app 文件变化是 `shadow_registry.py` 新登记 `overnight_event_eligibility_snapshot`（PERMANENT_MEASURE，无毕业门）。
- `scripts/overnight_event_eligibility_report.py` 优先 join 同仓同 EOD 且 `snapshot_ts/event_as_of<=decision_ts` 的快照，过滤晚到 hits；无快照的历史行保持原 UNKNOWN。可复现快照才给布尔 `would_hold_overnight`，其当时价用于未来 EOD 反事实；历史价格与结论不回填。

### 10.3 验证与部署

定向契约覆盖字段/单位/偏移、晚到事件过滤、空仓零行、patient 不可复现、交易库字节不变与 dry-run 零写。复跑：
`PYTHONPATH=. ./venv/bin/python -m pytest -q tests/test_playbook_event_risk_shadow.py tests/test_overnight_event_eligibility_snapshot.py tests/test_overnight_event_eligibility_report.py tests/test_shadow_registry_views.py tests/test_shadow_registry_compound_distinct.py tests/test_shadow_registry_dir_count.py tests/test_shadow_registry_criteria_provenance.py tests/test_rfc207_shadow_registry.py tests/test_ext_entry_risk_shadow_registry.py tests/playbook/test_overnight_decision_contract.py` → **92 passed**。
历史复跑 `/tmp/overnight_eligibility_rfc240_after.json` 仍为 121/59、双覆盖 0、INSUFFICIENT。2027-01-01 非 ET 采集窗，真实 `--dry-run` 返回 `OUTSIDE_ET_CAPTURE_WINDOW_OR_NON_TRADING_DAY`，首行由夹具演示，未伪造自然样本。

**建议 cron（尚未安装）**，利用脚本内部 ET 时窗同时覆盖冬/夏令时：

```cron
45 3,4 * * 1-5 cd /opt/ftseek/FTSeek-US && PYTHONPATH=. flock -n /tmp/overnight_event_eligibility_snapshot.lock timeout 180 venv/bin/python scripts/overnight_event_eligibility_snapshot.py >> logs/overnight_event_eligibility_snapshot.log 2>&1
```

主会话只需安装该 cron 并核下一自然 ET15:45 样本；脚本本身无需主服务重启。注册表新条目若要在常驻服务页面立即显示，按需统一重启并跑启动冒烟。本批未安装 cron、未重启、未提交。

## 10. 不新增常驻任务 + 价格基准风险（2027-01-02）

- **用户问「是否需要单独常驻任务」**：经核实不需要。隔夜规则是确定性的（`overnight_decision.py:58-116`：EOD 盈利仓落袋、水下仓才豁免，≤5 交易日、SL 兜底；`loser_overnight_enabled=true`，水深上限 99% 实质禁用），EOD 价与判定输入可离线复算。`overnight_event_eligibility_snapshot.py` 仅作手动工具保留，**未安装 cron**；事前覆盖为 0 的主因是 107/121 笔早于 12-08 影子启用，以及 `NO_CHANGE` 不落盘，不是调度时点晚。
- **规则口径纠偏（重要）**：隔夜持有的不是「当天盈利的仓」，而是**当天水下的仓**；盈利仓当日已落袋。因此「减少隔夜机会」等价于修改 W_WEEK 的水下豁免，属策略变更，不是工程清理。
- **Kimi 复核发现价格基准风险**：SNDK 2026-09-08 入场 1752.665、原始分钟收盘 1737.99，而日 K 缓存收盘 217.24875（复权/拆分口径不同）。凡用日 K 缓存价乘股数算反事实美元损益一律不可用；必须改用与成交同基准的原始分钟 K（15:52 附近），并做逐笔合理性校验，不合格记 UNKNOWN。
- **纪律边界**：C14 禁止机械 EOD 减仓，C17 禁止一刀切取消隔夜；C17 脚本重跑全期 Δ 为 +1604.77，说明结论窗口敏感。本 RFC 只保留「事前可识别子集」的研究空间，不产生任何隔夜规则变更授权。

## 11. 源头分桶与反事实结论（2027-01-02，只读）

复跑：`PYTHONPATH=. venv/bin/python scripts/overnight_source_counterfactual_report.py`（只用同基准原始 1m 的 15:52 价，价格校验审计 `status=PASS`，含双腿最低佣金、无滑点偏乐观）。

**分桶**（121 笔，净 -9270.25）：DA 73 笔 -5694.81（t=-3.89）；LONG 99 笔 -9081.58（t=-5.37），SHORT 22 笔仅 -188.67 且 n<30；1 夜 74 笔 -2968.94，2 夜 24 笔 -3277.56，≥3 夜 23 笔 -3023.75；首夜非水下 0 笔。最差标的（SNDK 6、CRM 5、ORCL 2、NVDA 2 等）**全部 n<30 不可判**。

**反事实（首个 EOD 平仓）**：89 笔可算、32 笔 UNKNOWN（22 笔出场前无决策点、10 笔缺价）。实际 -6581.85 → EOD -6749.94，**Δ=-168.09（-3.89bps），t=0.06，MDE80=97.22**；误杀 43/89=48.3%，原盈利 $1553.79，被放弃的后续净额 $4933.53。即**首个 EOD 提前平仓并不能改善结果**。

**源头筛选**：DA 持续亏损标的（LMT 15 指令→4 成交→-603.29；AMZN 27→6→-425.01；PDD 13→5→-333.81）合计仅 15 笔，盘前特征可算样本各 1 笔；全 DA 的缺口/价格/名义额与净额 Spearman 分别 -0.057/-0.208/0.022，**无稳定关系证据**。

**事前可识别子集：未确认。** 最强候选「DA 且 LONG」n=51、Δ+$1045.93，但 t=0.39、MDE80=130.56，且 9/12 月为负、10/11 月为正，符号随窗口翻转。

### 处置

1. **不改标的筛选、不改方向与指令生成、不改 W_WEEK 隔夜规则**：数据不支持，且机械 EOD 平仓/取消隔夜受 C14/C17 约束。
2. **不新增常驻采集任务**；留痕脚本仅作手动工具。
3. 停止在当前样本上继续挖子集（防过拟合）。若未来要重开，须先具备**事前可得的新特征**（例如 EOD 前落盘的事件标记）并重新预注册。
