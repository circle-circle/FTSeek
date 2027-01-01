# DEB-20261225 · 止损、净RR与小亏拖大：离线证伪及下一步设计

> 状态：**离线证伪完成；不接新交易规则。SIM/B0及现役退出实验不变。**
> 复现：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -I scripts/deb20261225_realized_r_audit.py`（SQLite `mode=ro`）。
> 口径：A10 n=1,074；可计算执行净RR者935笔。净风险=`|entry−SL|×qty+fees`；净收益空间=`|TP−entry|−fees`；净RR=净收益空间/净风险；`realized_R=pnl_net/净风险`。

## 1. 先给结论

1. **“净RR<1不开仓”不是有效改进。** 全期只有27笔，合计−$357；12-05后为0笔。即使历史全拦，也只触及总亏损的一小部分，而且RR 1.5–2组比1–1.5组更差，不能单调使用。
2. **当前止损不是完全失效。** `SL_INITIAL`中位已实现损失约−0.50R，early-tight确实把很多错误仓限制在较小R内。
3. **隔夜风险不能用更紧SL解决。** `OVERNIGHT_GAP_STOP`中位约−1.02R；价格可以跳过SL，止损价不等于实际成交价。
4. **真正的不对称在兑现端。** `SL_TRAIL_LOCK`中位赢家只有+0.13R，而典型止损为−0.5R到−1R。问题不是单纯“亏得太多”，而是计划RR与实际兑现R不一致。
5. 因此，下一步不应再凭感觉调SL百分比，而应建立**统一R账本 + 风险预算 + 失效契约**，一次只验证一个变量。

## 2. 离线证据

| 人群 | n | 净额 | 中位已实现R | 日聚类t | 解释 |
|---|---:|---:|---:|---:|---|
| 净RR<1 | 27 | −$357 | −0.01 | −1.31 | 样本少且当前已无此类交易，硬门无修复价值 |
| 净RR 1–1.5 | 484 | −$1,031 | +0.03 | −0.53 | 不是越高越差/越好简单关系 |
| 净RR 1.5–2 | 411 | −$2,554 | +0.02 | −1.68 | 比1–1.5更差，不能拿阈值筛选 |
| SL_INITIAL | 51 | −$7,027 | **−0.50** | −8.17 | 快止损确实限制损失，但频繁出现 |
| OVERNIGHT_GAP_STOP | 28 | −$7,629 | **−1.02** | −11.21 | 跳空/隔夜敞口，SL价格不能兜底 |
| SL_BREAKEVEN | 371 | +$1,673 | +0.03 | +4.66 | 大量交易接近费用线出局 |
| SL_TRAIL_LOCK | 244 | +$10,013 | **+0.13** | +9.35 | 赢家有正贡献，但兑现R很小 |

净RR≥1的反事实子集全期仍亏−$3,575.7，不能证明过滤有效。净RR分层是探索性分析，不是新预注册判据，也不是收益承诺。

## 3. 正确的三层设计

### A. 硬止损合同：防止“亏损失控”

1. 初始SL只许向有利方向移动，禁止为“再等等”而放宽；不补仓摊低。
2. early-tight、BE、trailing继续走现有`exit_engine`，不另造平行止损层。
3. 隔夜gap与盘中止损必须分开记账：`stop_distance`、`slippage`、`fees`、`gap_loss`不得混为一个“止损失败”。
4. `realized_R<-1`必须区分：止损线被穿越、跳空、费用/滑点放大、价格/公司行动口径错误；不能用调SL掩盖执行问题。

### B. 统一R账本：同时看计划与实际

每笔指令和成交需要能复核四个量：

- `planned_net_risk_usd = |entry−SL|×qty + all_in_fees`
- `planned_net_reward_usd = |TP−entry| − all_in_fees`
- `planned_net_rr = reward/risk`
- `realized_r = pnl_net / planned_net_risk_usd`

日报与切片必须同时展示`planned_net_rr`、`realized_r`、`winner_capture_R`和费用/滑点，而不是只展示胜率或静态RR。净RR只作诊断，不直接作硬门。

### C. 失效契约：不猜“震荡还是趋势”

- 不用一个 regime 标签预测未来；使用入场时已经定义的失效条件。
- `EVENT`：事件被否认、延期、价格未按预期确认，或精确证据失效。
- `TECHNICAL`：原结构位被有效破坏，或现有early-tight/DEAD_SIGNAL条件成立。
- 失效信息与`source_quality`连接，但`EVENT_UNLINKED_OR_STALE`先记`NEEDS_REVIEW`，不得未经经济验证直接变成交易门。
- 未定义失效条件的方向卡只能标`UNKNOWN`，不得让LLM在持仓中临时编一个新故事延长持有。

## 4. 当前不应做的事

- 不把净RR<1直接变成硬门；
- 不再收紧早紧SL，避免把正常噪声扫成更多−0.5R损失；
- 不放宽隔夜SL，不用“趋势可能回来”掩盖跳空；
- 不重复BE-half、MFE门、深度门、EOD减仓、整体取消隔夜等已否轴；
- 不用“高胜率”证明RR健康，因为大量+0.03R保本单和+0.13R赢家会被−0.5R/−1R亏损吞掉；
- 不新增平行regime/熔断层。

## 5. 下一步执行顺序（一次一变量）

1. **R0 测量落地（record-only）**：把上述四项R指标接入现有指令/成交metadata与日结；缺TP/SL保持UNKNOWN，不填0。先核覆盖率和单位，禁止常量退化。
2. **亏损分解**：按`stop_distance/slippage/fees/gap_loss`和`setup_type/source/current cohort`输出，禁止ex-tail当策略收益。
3. **现役退出实验先结算**：RFC-225、entry-confirm及3%→5%新纪年按原判据完成，不叠加新止损变量。
4. **只有数据指出唯一剩余杠杆后才立候选**：若问题是gap敞口，走现有隔夜预算/q99尺寸轴；若问题是失效迟滞，走B1失效契约；若问题是兑现R不足，先复核既有退出参数证据，不能再拍脑袋收紧或放宽。
5. 新候选必须有同期B0对照、全费用净额、日聚类CI/MDE、当前cohort、独立复现和回滚；未过离线门不接SIM实臂，更不接REAL。

## 6. 未验证与下一步凭据

- 当前是历史离线反事实，不证明任何新规则前向有效；净RR不含“目标TP一定可达”的保证。
- 费用为`fees_est`，未逐笔券商对账；部分交易缺SL/TP，故只有935/1,074可算，缺失不补零。
- 本DEB未改生产代码/config/env/DB，未重启、未下单、未提交或推送。
- 下一机械点：先完成R0覆盖率与单位验收，再决定唯一候选；当前不启动新止损实验。

---

## 7. R0实施回执：复用现有price_ledger，不建平行R账本（2026-12-25）

### 7.1 全面性与去重复核

| 现有能力 | 本次处理 | 是否重复/矛盾 |
|---|---|---|
| `price_ledger.py` planned/effective/fill三视图、`calculate_risk_reward/amount` | 只在其上新增`calculate_net_risk_metrics`，并把共同几何判断收敛到`_directional_legs`；原三视图与返回值不变 | 无新账本、无第二套价格口径 |
| `da_chain_contract_audit.py`已有计划RR/成交RR对照 | 新增`da_net_risk_summary_v1`，只增加费用后净风险、净收益空间、净RR与realized_R汇总 | 无新止损实验、无新regime |
| `deb20261225_realized_r_audit.py`离线反事实 | 改为调用同一个`calculate_net_risk_metrics`，935笔及所有分桶读数与实施前一致 | 无公式漂移 |
| `exit_engine`、early-tight、BE、trailing | 未修改 | 无新止损层 |
| RFC-225、entry-confirm、B1失效退出、3%→5%纪年 | 未修改、未新增并行轴 | 无实验叠加 |
| 六层熔断地图、ACB/日亏/单标的风控 | 未修改 | 无新熔断层 |

**未实施**：净RR硬门、SL/TP阈值修改、尺寸变化、EOD减仓、取消隔夜、任何下单逻辑变化、任何新落库字段。新增内容均由现有指令/成交数据在审计时计算，旧数据缺失保持`INVALID_GEOMETRY/FEES_MISSING_ASSUMED_ZERO`，不伪造。

### 7.2 实际落地

- `app/playbook/price_ledger.py`新增：
  - `planned_net_risk_usd = |entry−SL|×qty + fees`
  - `planned_net_reward_usd = |TP−entry|×qty − fees`
  - `planned_net_rr`、`realized_r`
  - 费用缺失显式`FEES_MISSING_ASSUMED_ZERO`，几何非法显式`INVALID_GEOMETRY`，负费用显式`INVALID_FEES`，单位声明USD/无量纲。
- `scripts/da_chain_contract_audit.py`新增逐成交`risk_metrics`与`da_net_risk_summary_v1`：覆盖率、planned_net_rr中位数、realized_R中位数、winner_capture_R、realized_R<−1计数、费用/几何缺失计数。
- 原`price_ledger.calculate_risk_reward`的公开行为不变；没有新增数据库字段或下单消费方。

### 7.3 验证

- `tests/test_playbook_price_ledger.py`、`test_da_chain_contract_audit.py`、`test_da_chain_source_quality.py` → **52 passed**。
- `scripts/deb20261225_realized_r_audit.py`复跑：935/1,074及全部分桶数字与R0设计稿一致；净RR≥1子集仍−$3,575.7，未把探索过滤器写成规则。
- 12-24真实审计：
  - `fills=2 / valid_n=2 / coverage=1.0`
  - `planned_net_rr_median=1.6377`
  - `realized_r_median=+0.0278`
  - `winner_capture_r_median=+0.0278`
  - `realized_r_lt_minus_1_n=0`
  - `planned_net_risk_usd_sum=435.7995`
  - `geometry_invalid_n=0`、`fees_missing_n=1`（明确披露，不补成有效净额）。
- 未改生产交易行为、未重启、未提交或推送；未跑全仓pytest。

### 7.4 下一步边界

本轮只完成R0测量。后续任何“尺寸/失效/退出”候选必须另立预注册，先指出唯一剩余杠杆，且不得与RFC-225、B1或既有退出参数重叠。12-28自然审计还需确认新卡持续产生`da_net_risk_summary_v1`，不能只靠一次性历史回放宣称闭环。

## 8. 缺失分类与 provisional 汇总修正（2026-12-28）

- `calculate_net_risk_metrics` 在几何合法但数量缺失/非正时，现返回独立的 `INVALID_QUANTITY`，
  不再误报 `INVALID_FEES`；非法返回也保留 USD/无量纲单位声明。非数字/NaN/Inf 费用与负费用
  均归 `INVALID_FEES`，只有真正缺失才允许 provisional，不能借“缺数”假设坏值为0。
- `FEES_MISSING_ASSUMED_ZERO` 的逐笔 provisional 数字仍保留用于定位缺数，但不再进入
  `valid_n`、`coverage`、净RR/realized_R中位数、winner capture或风险总额。汇总另报
  `geometry_valid_n`、`quantity_invalid_n` 与 `invalid_fees_n`，防止把假设零费用当真实净额。
- 12-24只读复跑（`/tmp/ftseek-r0-review-20261228-1224.json`）纠正 §7.3 的汇总口径：
  `fills=2 / valid_n=1 / geometry_valid_n=2 / coverage=0.5 / fees_missing_n=1`；
  费用已知子集 `planned_net_rr_median=1.4661`、`realized_r_median=+0.0278`、
  `planned_net_risk_usd_sum=$309.7845`。§7.3 的覆盖1.0、净RR 1.6377及风险$435.7995
  是包含一笔费用未知 provisional 行的旧读数，不再作为当前有效汇总引用。
- 离线审计的 naive `entry_time` 已按仓内约定由 CST 转 ET 归日，不再直接当 ET。复跑后
  935/1,074、各桶净额/R中位数及四位小数日簇t不变；仅累计交易日计数纠正：
  全期 RR≥2 为10→11天、净RR≥1为119→120天，不能继续引用旧天数。
- 验证：`tests/test_playbook_price_ledger.py tests/test_da_chain_contract_audit.py
  tests/test_da_chain_source_quality.py` → **52 passed**。本修正只改只读测量与分类，
  未改交易、SL/TP、尺寸、REAL、数据库字段或任何实验判据。

## 9. 逐成交与 outcome 净额同源（2026-12-28）

- `stage_audit` 新增统一 `net_basis` 解析：`strict_intent` 下逐成交 fill 与 outcome 共用
  `resolve_net_pnl`；未合并 canary 部分减仓标为 `net_basis_status=PROVISIONAL`，不得出现
  outcome 已排除、净 R 却纳入的矛盾。resolved 行才可进入净 R 统计。
- `da_net_risk_summary_v1` 新增 `provisional_n`；`geometry_valid_n` 只表达价格/数量几何有效，
  可包含 `INVALID_FEES`，而 `valid_n/coverage` 仍只计费用已知且 resolved 的净额样本。
- **验证**：`tests/test_da_chain_contract_audit.py tests/test_da_chain_source_quality.py`
  → **52 passed**；主仓联合束 **159 passed**、棘轮/治理 **51 passed / 4 warnings**。
  12-24 只读回放保持 `valid_n=1 / geometry_valid_n=2 / coverage=0.5`，
  `planned_net_risk_usd_sum=$309.7845`，与 §8 纠正后的有效读数一致。
  默认路径现与 strict 路径一致，将 PDD #2112 的费用缺失且未合并 canary 行标为
  `PROVISIONAL`，故 `provisional_n=1`；该分类不改变有效净额样本与风险总额。
- **边界**：仅修只读测量，未改交易、SL/TP、尺寸、REAL、数据库字段或实验判据；
  未跑主仓全量 pytest，未重启、下单、推送、提交或生产回填。

---

## 10. R0独立复核（2026-12-29，Claude Code，只读）

- 12-28自然审计：`fills=4 / valid_n=3 / geometry_valid_n=4 / coverage=0.75 / provisional_n=1`；`planned_net_rr_median=1.5006`、`realized_r_median=+0.0356`、`winner_capture_r_median=+0.0356`、`realized_r_lt_minus_1_n=0`、`planned_net_risk_usd_sum=$834.669`。
- 分类保持诚实：`geometry_invalid_n=0`、`quantity_invalid_n=0`、`invalid_fees_n=0`、`fees_missing_n=1`。一笔费用未知被单列，未进入valid_n、净RR/realized_R中位数或风险总额。
- 与§8/§9修正后的口径一致：`valid_n`只计费用已知且resolved净额样本；`geometry_valid_n`只表达价格/数量几何有效；`provisional_n`单列。早期§7.3的2/2与$435.7995不再作为当前有效汇总引用。
- 验证：仓内功能165P、仓外52P、完整棘轮/锚点135P/5 warnings；未跑全仓pytest。未改生产/config/env/DB、未重启/下单/提交或推送。

---

## 11. 年末自然运行复核（2027-01-01，Claude Code，只读）

- 12-31 `fills=3 / valid_n=3 / geometry_valid_n=3 / coverage=1.0 / provisional_n=0`；`planned_net_rr_median=1.4696`、`realized_r_median=+0.1131`、`winner_capture_r_median=+0.1131`、`realized_r_lt_minus_1_n=0`、`planned_net_risk_usd_sum=$914.071`。
- `geometry_invalid_n=0`、`quantity_invalid_n=0`、`invalid_fees_n=0`、`fees_missing_n=0`，无费用未知或provisional样本混入。
- 该读数延续§8/§9的resolved净额口径，未使用早期2/2或$435.7995旧值。
- 验证：仓内165P、仓外52P、完整棘轮/锚点135P/5 warnings；未跑全仓pytest。只读审计`/tmp/ftseek-confirm-20261231.json`，未改生产/config/env/DB、未重启/下单/提交或推送。

---

## 12. 提交前复核（2027-01-01，Qoder，只读）

- §11 的 12-31 读数逐项与 `/tmp/ftseek-confirm-20261231.json` 一致：`stages.net_risk` 的 `fills=3 / valid_n=3 / geometry_valid_n=3 / coverage=1.0 / provisional_n=0`、`planned_net_rr_median=1.4696`、`realized_r_median=0.1131`、`winner_capture_r_median=0.1131`、`realized_r_lt_minus_1_n=0`、`planned_net_risk_usd_sum=914.071`，`geometry_invalid_n / quantity_invalid_n / invalid_fees_n / fees_missing_n` 均为 0。
- 复核命令：`python3 -I` 读取该 JSON 并逐项比对；未重跑仓内 165P、仓外 52P、棘轮 135P，这些计数沿用原作者记录，本次未独立验证。
- 本次仅追加复核记录并提交文档，未改生产代码、配置或数据，未重启。
