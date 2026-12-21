# DEB-20261218 · 赢小输大离线路径归因与 EXT 早期时钟 A/B

> 状态：**离线实施与独立复核完成；机制覆盖成立，经济证据不足；生产交易行为不变**
> 来源：用户 2026-12-18「请复查 DEB-20261111…合理真实的改进优化点可以落地」
> 边界：本 DEB 不替代也不改写 `DEB-20261111-win-small-loss-large-diagnosis.md` 的 11 月原文或工作树中的 12 月草案；该文件的归档分裂仍按 §14.0 待用户裁决。
> 授权解释：本轮只实施只读离线脚本、契约测试和报告。未授权生产策略接线、参数调整、新影子 cron、数据库写入、券商调用或 REAL/SIM 下单。

## 1. 本轮选择与明确排除

实施两项互相独立、可分别复跑的测量：

1. 历史大亏路径归因，并保留同窗、同来源/时段/方向的盈利对照；
2. EXT 当日盘前新仓 early-tight 管理时钟离线 A/B。

不实施：VWAP 新硬门、固定盈亏比门、止损/保本/追踪止盈参数调整、BE-half、取消全部隔夜、仓位缩放、新 Prompt、新模型投票、生产 early-tight 时钟切换。RFC-158/188/225/B4/B1 继续按各自预注册运行，本轮不混样、不改判据、不占其样本。

## 2. 数据与共同口径（读取结果前冻结）

- 默认研究窗为平仓日 `2026-12-01` 至 `2026-12-14`（含首尾），与原 12 月诊断一致；CLI 可显式指定其他闭窗，但不同窗结果不得拼接。
- 交易母体只含 `source_type='PLAYBOOK_SIM'`、`trade_mode='simulate'`、`data_quality IN ('clean','real')` 且已平仓的记录；净额未知单列，不填 0。
- 净额统一 `pnl_net` 优先，否则按既有 `resolve_net_pnl` 契约解析；若无法得到可核净额则为 `NULL`，不得毛净混算。
- 路径观察只允许使用该时点已经存在的行情/账本。后续报价不得反填入场盘口；台账「水深」不得当作可成交价。
- DA、EXT strict、EXT research 能识别时分列；不足身份字段时标 `UNKNOWN`，不得靠 symbol 猜测。
- 金额单位为 USD，收益率为百分比，R 为无量纲比值，时间统一 ET；JSON 明示单位、缺失计数与覆盖范围。

## 3. 大亏路径归因：冻结定义

### 3.1 样本与对照

- 大亏组：可核净额 `<= -50 USD`。该阈值只看绝对尾部风险，不据结果再调。
- 盈利对照：同窗可核净额 `> 0` 的全部交易；按来源、入场时段、方向分层并列，不删除赢家、不事后择优配对。
- 其余交易保留在总体覆盖率，但不进入大亏/赢家对照均值。
- 每组同时报 n、净额、均值、中位数；n<30 只作描述，不作稳定规律或生产门结论。

### 3.2 路径字段

在数据可得时计算，缺失保持 `NULL` 并计数：

- 入场时冻结的初始计划风险 `planned_risk_usd = abs(entry_price-initial_stop_price)*entry_quantity`；仅接受入场时已有的止损快照，不用退出时止损或现行配置倒推。
- `net_r = net_pnl_usd/planned_risk_usd`，计划风险非正或未知时为 `NULL`。
- MFE/MAE：从实际入场后到实际退出前，只使用同向有利/不利价格；LONG 与 SHORT 分别计算，不能把方向符号弄反。
- 首次有效浮盈时间、首次收盘前净位移、真实隔夜开盘缺口、次日开盘后继续不利位移。
- 路径标签互斥优先级：`execution_or_identity_gap` → `deep_loss_before_first_close` → `adverse_overnight_gap` → `post_open_continuation` → `never_effective_mfe` → `profit_then_reversal` → `other`。
- `never_effective_mfe` 的“有效浮盈”固定为毛 MFE `<0.4%`，只复用现行保本激活量级作描述分层，不提议改该参数；`profit_then_reversal` 固定为毛 MFE `>=0.4%` 且最终价格方向收益 `<=0`。
- `deep_loss_before_first_close` 固定为首次收盘相对入场不利 `>=2%`；`adverse_overnight_gap` 固定为相邻交易日开盘相对前收盘不利 `>=1%`；这些只用于路径分型，不是建议新增硬门。
- 盈利对照使用完全相同的函数和阈值，报告各标签在大亏组/盈利组的覆盖，避免只归因输家。

### 3.3 禁止推断

没有订单拒绝、成交延迟、退出阻塞的可核事件时，不得从净亏损反推执行故障。没有逐笔可成交报价时，不输出“提前退出可挽回金额”。路径标签是描述性归因，不证明因果或策略增量。

## 4. EXT 早期时钟 A/B：冻结单变量

### 4.1 对象

仅实际入场 ET 日期与评估日相同、入场时间 `<09:30 ET` 的 PLAYBOOK_SIM EXT 交易。RTH 入场、隔夜旧仓、非 EXT、身份不明均排除并分别计数。DA 不得混入。

### 4.2 两臂

| 条件 | A：当前 | B：候选 |
|---|---|---|
| early-tight 启用与最大持仓分钟 | 原值 | 原值 |
| `held_minutes` | `now-entry_time` | `max(0, now-当日09:30 ET)` |
| 09:30–09:45 开盘冷却 | 保留 | 保留 |
| 初始 SL、early-tight ATR/百分比距离 | 原值 | 原值 |
| 保本激活、peak/MFE 条件 | 原值 | 原值 |
| 其他退出、费用、价格与评估频率 | 原值 | 原值 |

B 只允许在开盘后、冷却结束的同一批评估点新增 early-tight 候选；不得盘前触发，不得把候选窗口延长到 10:00 之后，不得改变其他退出优先级。

### 4.3 回放与反事实成交

- 先输出**时间条件覆盖**：两臂满足 early-tight 时间窗的评估点数和交易数。覆盖不等于触发，更不等于盈利改善。
- 再输出**完整规则触发**：必须重放原始价格路径、ATR 快照、peak/MFE 和退出优先级；任一必要输入缺失则该笔为 `NOT_REPLAYABLE`，不得简化成“持有超过30分钟就平仓”。
- 经济对照只接受候选退出当时或此前最近的同刻可卖出/可买入报价（LONG 看 bid、SHORT 看 ask），并记录报价龄。禁止用未来价、下一根 bar 开盘价或不可成交的 VWAP 替代。
- 若仅有 OHLC，单独标为 `BAR_PROXY_NON_EXECUTABLE`，可以做敏感性参考但不得进入主经济结论；没有报价则 `ECONOMIC_UNMEASURABLE`。
- 候选净额须计入与原交易相同的费用模型和方向；若费用不可重算则净增量为 `NULL`，不能用毛价差冒充净改善。
- 原交易后续结果保持原账本，不用事后最优退出点；另报新增退出、误杀原赢家、避免原亏损、最差笔、合计净增量、剔除最大受益笔后的净增量。

### 4.4 判定语言

本离线批不直接给生产 PASS。输出只分：

- `MECHANISM_CONFIRMED`：B 确实恢复了原 A 没有的 09:45–10:00 时间窗；
- `ECONOMIC_POSITIVE_OFFLINE`：可核经济子集净增量>0，且剔最大受益笔后仍>0；
- `ECONOMIC_NOT_POSITIVE`：可核子集不满足上条；
- `INSUFFICIENT_EXECUTABLE_DATA`：无可核双边报价经济子集或必要回放输入不足。

即使离线为正，生产接线仍须独立前瞻预注册、一次一变量和用户另裁。发现误杀赢家时必须同时展示，不得只列大亏改善。

## 5. 工程与验收

- 新独立只读脚本，不改 `app/`、现有生产配置、调度或数据库；生产 DB 仅用 SQLite `mode=ro`。
- 输出到调用者显式指定的离线 JSON/Markdown 路径，原子写新报告；不覆盖交易账本。
- 契约测试覆盖：LONG/SHORT、盘前/RTH/隔夜身份、09:45/10:00 边界、DST 感知 ET、净额未知、R 缺失、未来数据禁用、报价缺失 fail-closed、赢家对照、原子报告结构。
- 必跑新测试、相关既有 early-tight/session/exit 回放测试、`py_compile`、`git diff --check` 与仓内棘轮守卫；若既存失败须与干净基线对照，不宣称全仓绿。
- 本轮不重启、不推送、不调用外部行情/模型/券商，不 commit/push（用户后续明确要求再做）。

## 6. 初版结果（已被 §7 独立复核修正；本节数字不得引用）

> **SUPERSEDED**：独立复核发现同日午后减仓被误作早晨已发生、09:30:xx 缺口漏计及盘后首收盘前视污染。§6 的 EXT 金额、路径标签/首收盘均值与最终产物版本全部作废，仅以 §7 修正版为准；保留本节是为诚实记录初版错误，不作为当前结论。

### 6.1 实际交付

- `scripts/deb20261218_offline_lib.py`：ET/时钟、R、路径分类与原子新报告纯函数。
- `scripts/deb20261218_large_loss_path_attribution.py`：大亏路径、全量盈利对照及确定性无放回匹配。
- `scripts/deb20261218_ext_early_tight_clock_replay.py`：EXT 单变量时钟回放，四组敏感性口径。
- 三个对应 `tests/test_deb20261218_*.py`，共 27 项新契约。
- 分钟末标签的保守实施细化：主口径第一根完整 post-cooldown bar 为 **09:46**；09:45 仅作歧义敏感性，10:00 含端点。盘前状态取**入场日**不晚于 09:29 的最后快照，禁止使用后续日或最终 MFE 反填。

最终产物（确定性复跑逐字节一致）：

- `/tmp/deb20261218_large_loss_20261201_20261214_v4.{json,md}`（与 v3 一致）
- `/tmp/deb20261218_ext_clock_20261201_20261214_v3.{json,md}`（与 v2 一致）

复跑（输出路径必须不存在，脚本原子新建且不覆盖旧证据）：

```bash
PYTHONPATH=. ./venv/bin/python scripts/deb20261218_large_loss_path_attribution.py \
  --output-json /tmp/deb20261218_large_loss_replay.json \
  --output-md /tmp/deb20261218_large_loss_replay.md
PYTHONPATH=. ./venv/bin/python scripts/deb20261218_ext_early_tight_clock_replay.py \
  --output-json /tmp/deb20261218_ext_clock_replay.json \
  --output-md /tmp/deb20261218_ext_clock_replay.md
```

### 6.2 大亏路径与盈利对照：真实结果

默认平仓日窗共 76 笔，2 笔净额未知；可核大亏 12 笔、盈利对照 58 笔。完整 RTH 路径 43 笔，部分 RTH 21 笔，不可测 12 笔。大亏组净 R 均值 **−1.1162**，盈利对照 **+0.1319**；大亏组仅 2 笔具有完整路径，故路径标签不作总体因果结论。

| 策略臂 | 大亏 n | 大亏净额 USD | 大亏净 R 均值 | 盈利对照 n | 盈利对照净额 USD |
|---|---:|---:|---:|---:|---:|
| DA | 3 | **−407.81** | −0.8187 | 46 | +857.04 |
| EXT research | 9 | **−1,954.98** | −1.2154 | 11 | +510.46 |
| EXT strict | 0 | N/A | N/A | 1 | +331.09 |

- DA 三笔正是原盘中诊断的 BABA/AMZN/NET −$407.81；全时段视角新增的大亏均落在 EXT research。该窗口 strict 仅 1 笔盈利对照，不能据此宣称 strict 优于 research。
- 路径标签：2 `adverse_overnight_gap`、1 `deep_loss_before_first_close`、1 `never_effective_mfe`、8 `other`。`other` 包含路径不完整，不能解释为“无原因”。
- 可核案例：GOOG#2001 首日收盘方向收益 **−2.5707%**，优先归为 `deep_loss_before_first_close`；AMZN#1972 最差相邻 close→open 缺口 **−1.6535%**；AVGO#1988 为 **−4.6661%**。这些是 RTH bar 测量，不是反事实可成交挽回额。
- 9/12 大亏获得同策略臂、时段、方向、cohort/config 层的无放回盈利匹配，3 笔无合格对照；全部 58 个赢家仍保留在总体对照，未被匹配步骤删除。
- AAPL#2003 缺入场日 RTH 缓存，BABA#1952 缺 3 个工作日缓存；均披露缺失，未插值。盘前/盘后段的全程 MFE 不可由 RTH 缓存代替。

### 6.3 EXT 时钟 A/B：真实结果

13 笔 EXT 盘前平仓中，主口径 12 笔可配对，AAPL#2003 因入场日 bar 缺失不可回放。新增触发只有 **MRNA#1974、GOOG#2001 两笔，均 EXT research**；A 时间条件 0 bar，B 为 5 bar，故 `MECHANISM_CONFIRMED`。两笔均 09:46 触发；观察到原赢家误杀 0，但仅两个事件，不能推广为“无误杀”。

| 变体 | 可配对 n | 新增触发 | A/B 时间窗 bars | Δnet 缺口代理 USD | Δnet 不利极值代理 USD |
|---|---:|---:|---:|---:|---:|
| 极值＋上一根 peak（主） | 12 | 2 | 0/5 | +138.7576 | +117.4475 |
| 极值＋同根 peak | 12 | 2 | 0/5 | +138.7576 | +117.4475 |
| 收盘＋上一根 peak | 12 | 2 | 0/18 | +138.7576 | +117.0705 |
| 纳入 09:45 歧义 bar | 12 | 2 | 0/6 | +134.8505 | +133.1612 |

主口径剔最大受益笔后缺口代理 +$58.43，不利极值代理 +$38.487；GOOG 部分减仓保留既有 10 股毛损/出场费，只对剩余 7 股构造候选，候选总费用不低于实际账本。上述价格全部是 `BAR_PROXY_NON_EXECUTABLE`，**没有历史 RTH 双边盘口，executable_quote_n=0**。

只有 2 次触发、6 个配对日，且后半窗净增量为 0；样本门 `trigger_n>=30 ∧ days>=10` 明确未过。因此经济结论为 **`INSUFFICIENT_EXECUTABLE_DATA`＋`EXPLORATORY_INSUFFICIENT_SAMPLE`**，不是 `ECONOMIC_POSITIVE_OFFLINE`，更不是生产 PASS。日聚类 CI 仅随机器产物保留，不在此小样本上作显著性宣称。

### 6.4 验证与失败披露

- 新 27 项＋相邻 early-tight/退出回放/净额/离线隔离/时区契约：**666 passed**，日志 `/tmp/deb20261218_offline_replay_tests.log`。
- 棘轮家族：**41 passed / 3 failed**，日志 `/tmp/deb20261218_offline_replay_ratchets.log`。失败为既存 `tests/test_ext_entry_deb20261217_hardening.py:134` UTC−5 两项和 `except:pass 930→932` 一项，与本轮开始前 handoff 登记一致；本批新文件未出现在违例点，不修改/抬高基线。
- 两脚本 `py_compile`、`scripts/check_undefined_names.py`、scoped `git diff --check` 均 exit 0。
- 两份最终 JSON/Markdown 各自复跑 `cmp` 逐字节一致；SQLite 使用 `mode=ro`＋`query_only=ON`。
- 零 `app/`、config/env/cron/DB 改动，零券商/网络/模型调用，零推送/重启/下单/commit/push。

### 6.5 仍未验证与下一机械点

- 未验证 12-14 之后交易、真实 09:45–10:00 bid/ask、成交顺序/滑点、候选生产效果；未验证原 DEB 的 VWAP 双侧对照。
- 若继续，只能另起 record-only 前瞻采集，冻结相同时钟单变量并保存真实盘口、费用与结局覆盖；不得把本次 OHLC 代理正值直接转成生产参数。
- 原 `DEB-20261111-win-small-loss-large-diagnosis.md` §14.0 的 11 月原文/12 月草案归档分裂仍需用户选择 A/B，本轮新 DEB 不擅自恢复或改写该历史文件。

---

## 7. 独立复核与修正版（当前唯一有效结果）

### 7.1 证伪式复核发现与处置

第三角色只读复核未停留在确认数字，发现 2 个高优先级前视/边界错误及 6 个覆盖问题；全部已修复并增加反例：

1. **同日午后 canary 前视**：初版把 15:40–15:50 的 10 股减仓当作 09:46 已发生。现 `date_et>=candidate_day` 全部排除，GOOG 候选数量恢复为当时完整 **17 股**，`prior_partial_gross=0`；同日事件不得降低股数，实际较高费用仍保留。
2. **09:30:xx 退出漏缺口**：09:31 bar 的 open 时间其实是 09:30，可用于开盘缺口；high/low/close 仍须遵守退出时间。AMD/ORCL/SNDK 因此从 `other/UNMEASURABLE` 恢复为可核 `adverse_overnight_gap`。
3. **盘后首收盘前视**：首收盘现必须满足 `entry<close<=exit` 且为 RTH 13:00/16:00 完整收盘；盘后入场不再借用入场前 16:00 收盘。
4. 两臂同时间窗触发现在计入零增量配对分母；A 臂 30 分钟到期落在 bar 内时标为双臂潜在可用，不冒充新增触发。
5. 非数值/非正初始止损的 R 保持 NULL；未知 owner 不再默认猜成 DA。
6. 路径覆盖按全部状态闭合；09:45 变体在 JSON 与 Markdown 均标 **非准入**，只作冷却边界敏感性。

独立复审逐项核验上述修复后结论：**No blockers**。新契约由初版 27 项增至 **32 项**。

### 7.2 修正版最终产物

- 大亏：`/tmp/deb20261218_large_loss_20261201_20261214_v6.{json,md}`（与 v5 逐字节一致）
- EXT：`/tmp/deb20261218_ext_clock_20261201_20261214_v7.{json,md}`（JSON 与 v5 逐字节一致，Markdown 增加非准入标注）

修正后大亏的账本分组不变：76 笔平仓、2 笔净额未知、12 笔大亏 −$2,362.79、58 笔盈利对照 +$1,698.59；DA 3 笔 −$407.81，EXT research 9 笔 −$1,954.98，EXT strict 0 笔大亏/1 笔盈利对照。路径覆盖闭合为 **43 OK＋18 PARTIAL＋15 UNMEASURABLE＝76**。

路径标签修正为：

| 标签 | 笔数 | 可核案例 |
|---|---:|---|
| `adverse_overnight_gap` | **5** | AMD −5.1465%、ORCL −5.7712%、AVGO −4.6661%、SNDK −8.4862%、AMZN −1.6535% |
| `deep_loss_before_first_close` | 1 | GOOG 首日收盘方向收益 −2.5707% |
| `never_effective_mfe` | 1 | NET；完整 RTH 路径 |
| `other` | 5 | 含路径不足，不作“无原因”解释 |

EXT 修正版主口径仍为 MRNA/GOOG 两笔新增触发，A/B 时间窗 0/5 bar，机制判定不变：

| 变体 | 新增触发 | Δnet 缺口代理 USD | Δnet 不利极值代理 USD | 准入性 |
|---|---:|---:|---:|---|
| 极值＋上一根 peak（主） | 2 | **+167.9606** | **+144.6975** | 准入的 bar 代理 |
| 极值＋同根 peak | 2 | +167.9606 | +144.6975 | 准入的 bar 代理 |
| 收盘＋上一根 peak | 2 | +167.9606 | +141.7205 | 准入的 bar 代理 |
| 09:45 边界 | 2 | +162.4005 | +158.5122 | **非准入，仅敏感性** |

MRNA 缺口/不利极值代理增量为 +$58.43/+$38.487；GOOG 为 +$109.5306/+$106.2105。主口径剔最大受益笔后为 +$58.43/+$38.487。所有数值仍是 OHLC 代理：真实 RTH bid/ask 覆盖 0、仅 2 次触发、6 个配对日、后半窗 0，最终仍为 **`MECHANISM_CONFIRMED`＋`INSUFFICIENT_EXECUTABLE_DATA`＋`EXPLORATORY_INSUFFICIENT_SAMPLE`**，不得生产接线。

### 7.3 修正版验证

- 新 32 项＋相邻回归：**671 passed**，日志 `/tmp/deb20261218_offline_replay_tests_ship.log`。
- 棘轮：**41 passed / 3 failed**，日志 `/tmp/deb20261218_offline_replay_ratchets_final.log`；仍为其他批次 UTC−5 两项与 `except:pass 930→932` 一项，本批未新增违例点、未改基线。
- 修正版报告 v5→v6/v7 确定性 `cmp` 通过；`py_compile`、undefined-names、scoped diff-check 均 exit 0。
- 独立复审明确无剩余阻断；零生产代码/config/env/cron/DB 改动，零重启/推送/下单/commit/push。

### 7.4 当前决策

可落地的合理改进已完成的是**可信离线测量与证伪工具**，不是交易参数。保留 EXT 时钟作为待前瞻验证假设；大亏分析同时覆盖真实隔夜缺口、收盘前累积亏损与盈利对照。没有真实盘口前不宣称可挽回金额，也不启动 VWAP 硬门、BE/SL 调参或隔夜一刀切。

---

## 8. 最新交易复查与可执行方案（数据至 2026-12-18 ET）

> 性质：用户询问「基于最近交易情况，如何真正改善赢多赢小但输大」。本轮只读复算并提出分阶段方案，未改代码/config/env/cron/DB/交易行为。

### 8.1 最新窗口：DA 与 EXT 必须分开处理

12-15～12-18 共 40 笔平仓，5 笔外部平仓净额未知；35 笔可核。DA 18 笔可核，15 盈 3 亏，净 **−$75.39**，平均盈利 **$10.62**、平均亏损 **$78.22**，胜率 83.33%、盈亏平衡胜率约 88.05%、每笔净期望 **−$4.19**。EXT research 17 笔，16 盈 1 亏，净 **+$419.17**。不能用 EXT 的盈利掩盖 DA 负期望，也不能全系统统一调参。

DA 在当前均值下的持平条件：平均亏损须从 $78.22 降至约 **$53.09**（胜率与平均盈利不变），或平均盈利升至约 **$15.64**（胜率与平均亏损不变）。这只是目标分解，不是直接把 SL 改成 $53 或 TP 改成 $15.64 的依据。

最新三笔大亏病理不同：

- **SNDK#2058（SHORT，−$100.09）**：开盘缺口约 +5.96% 后做空，约 9 分钟快速逆向；MFE 仅 0.2568%、MAE −2.58%，early-tight 已在 91.0077 生效，实际净 R −0.432。属于入场方向/时机与追价确认问题，不是再放宽或统一收紧止损。
- **META#2038（LONG，−$103.25）**：首日 RTH 收盘方向收益已 −4.0637%，MFE 0.4527% 刚越过 BE 后回落，后续经 W_WEEK 隔夜。属于入场论点/首日失效与隔夜重新决策问题，不是 BE 标签字面所示的“保本”。
- **TSLA#2045（EXT LONG，−$57.88）**：首日 −2.1997%，但次日出现有利缺口；候选早退代理反而多亏 $25.0775。它是反对“首日亏损一律早退/收盘全平”的反例。

产物：`/tmp/deb20261218_large_loss_20261215_20261218_latest.{json,md}`。

### 8.2 EXT 时钟新证据：由“值得观察”降为“不得接线，继续证伪”

12-15～12-18 的 EXT 候选新增 TSLA/ASML 两次触发，代理净 Δ **−$71.8095**、不利极值 **−$79.4914**，原赢家误杀 1：ASML 实际 +$0.47，候选约 −$46.262；TSLA 早退也比实际更差。

合并 12-01～12-18 全窗 30 笔 EXT：4 次触发，缺口代理总 Δ **+$96.1511**，但**剔最大受益笔 −$13.3795**、不利极值剔最大受益 **−$41.0044**，后半窗 **−$71.8095**，日聚类 CI 跨 0，真实盘口仍为 0。早期 +$167.96 不能继承为稳定收益；当前决策是 **NO_PRODUCTION_DEPLOY**，只保留 record-only 假设。产物：`/tmp/deb20261218_ext_clock_20261201_20261218_full.{json,md}`。

### 8.3 真正可落地的分层方案

1. **先修 DA 入场质量，复用现有 RFC-158，不造第二个确认门。**主判据改为全部 assignment 扣费净额、初始/隔夜尾损、最差 10%、放弃赢家成本；保持 resolved treatment≥60、holdout≥20、≥10 ET 日、双覆盖≥95%。SNDK 只作为“强 gap-up 后无 rejection 就追空”的研究切片，不能用单笔制定新阈值。
2. **首日失效与隔夜继续持有分开验证，复用 B1/B4/RFC-225。**亏损不是自动隔夜理由；但 META/TSLA 的相反后续说明不能新增“首日 −2% 全平”硬门。必须比较从收盘时刻往后的持有价值、真实缺口、 winner-miss 与费用。
3. **保住右尾，不动当前盈利引擎。**最近 SL_TRAIL_LOCK 15 笔净 +$468.39；不直接抬 BE 0.4、不固定 TP、不 BE-half、不统一 1% SL。SNDK 说明现有 early-tight 已能限制部分左尾，EXT 新时钟则尚未通过稳健性。
4. **若目标是立即减少美元回撤，而不是证明 alpha**：可由用户单独裁决 DA 停新或降低新仓风险，EXT 与退出链不动。减半尺寸会同比例减半盈亏，不能保证净期望转正；这是止血/降低数据价值换取风险下降，不是策略改善，也不新增组合熔断层。

### 8.4 任何 SIM 生产候选的统一毕业门

- 全 assignment/全交易扣费净 Δ>0，未知结局不补 0，覆盖率≥95%；
- 平均亏损和最差 10%改善，且放弃赢家成本小于避免亏损；
- 剔最大受益笔/日后仍为正，前后半窗不反号，日聚类 CI+MDE 可分辨；不足只能 `INCONCLUSIVE`；
- DA、EXT strict、EXT research 分开，一次一变量、独立开关、可一键回滚；先 SIM 前瞻，REAL 不在本轮授权内。

**当前首选：完成 DA 入场确认与首日论点失效证据链；不批准任何新的全局退出参数。**

---

## 9. 用户裁决：DA/EXT SIM 不停新，扩大交易机会与证据链（2026-12-21）

> 用户明确：DA/EXT 目前均为模拟交易，不涉及真实资金损失；不要暂停新开仓，需要持续加大交易机会，在过程中优化收益并扩大证据链。**§8.3 第 4 项“DA 停新”建议撤回，不再作为候选。**REAL 授权不变。

### 9.1 总原则：扩实验流量，不降安全/数据质量门

- 现有 DA/EXT SIM **基线不停新、不改参数**，作为同期对照。
- 增量机会必须用独立 `experiment_arm`/owner 标记、逐 assignment 结算，不能混入基线净收益。
- 报价龄、双边盘口、深度、点差、漂移、费用地板、零购买力、RTH 边界及身份一致性 fail-close 门不放宽；不得为凑成交数绕过。
- 共享 SIM 容量中基线优先；扩展臂有独立并发/日增额，不允许挤占基线后把拒单当成策略效果。
- 失败时可退役单个扩展假设，**不停止 DA/EXT 基线新开仓**。

### 9.2 建议的首批扩样车道（实施前冻结预注册）

**不新增第六个平行实验槽**：DA-X1 复用现役④ `da_frequency_cap_pivot_shadow`，EXT-X1 复用① `EXT RFC-220`，拒绝候选对照复用③ `entry-confirm forward`；只扩展采集/执行臂，原预注册判据不改。

1. **DA-X1 增量 SIM**：只释放“其他硬门均通过、仅受频率/容量限制”的候选；原 DA 判据、入场确认和出场不变。它用于增加独立样本，不预设此前 cap 读数会转正。
2. **EXT-X1 增量 SIM**：在既有 A/B 入场时间窗内扩大研究宇宙/观察池供给，使用同一 EXT 入场与退出规则；不延长交易时段、不降低盘口/流动性标准。
3. **拒绝候选 record-only 对照**：entry-confirm 放弃、超窗、EXT VWAP/深度拒绝等只记录反事实，不挤占 SIM 账户。它回答“被过滤的赢家成本”，不能与真实 SIM 成交混称。

建议采用渐进增量而非一次放开：首批每臂每日最多 **2 笔增量 SIM**，至少 10 ET 日；只有报价/身份/结局覆盖≥95%、基线零挤占、结算无断链时，才增至每臂每日最多 **4 笔**。扩容依据是数据质量和独立样本价值，不因短期盈利自动加倍。具体数值须随实现预注册冻结，不能看结果后改。

### 9.3 扩样证据链最小契约

每个 assignment（含未成交）必须保留：`assignment_id`、基线/增量臂、指令与成交时间、同刻 bid/ask/quote_age、拒绝/未成交原因、方向与数量、入场冻结 SL 和 planned_R、费用与净额口径、MFE/MAE、实际/反事实退出、退出后漂移、resolved/pending/unknown 状态。未知不补 0，后续价不反填入场盘口。

新增字段须带单位契约与基数自检；DA、EXT strict、EXT research、各 X 臂分别统计。日报同时展示：qualified assignments/day、独立 ET 日、distinct symbols、成交/拒绝/待结局数、全 assignment 净期望、avgW/avgL、盈亏平衡胜率、最差 10%、winner-miss、日聚类 CI+MDE。只增加同一交易日相关信号不算有效独立扩样。

### 9.4 两级判据

- **扩样筛查（≥60 个增量 assignment 且 ≥10 ET 日）**：判断数据链是否完整、增量是否值得继续；不作生产毕业。
- **SIM 策略毕业（≥120 且 ≥20 ET 日，或原实验更严格门）**：全 assignment 扣费净 Δ>0；剔最大受益笔/日后仍正；前后半窗不反号；避免亏损>误杀赢家成本；日聚类 CI+MDE 可分辨；一次一变量、独立开关、可回滚。不足只能 `INCONCLUSIVE`，不得通过扩容把负期望累积成正证据。

### 9.5 当前执行优先级

先落扩样仪器与 DA-X1/EXT-X1 预注册，再开增量 SIM；同期继续 RFC-158、B1/B4/RFC-225 和拒绝候选对照。EXT 时钟仍不上线，trail/BE/全局 SL 不动。优化目标是**更多可结算的独立机会、更快证伪、保留真实正增量**，而不是单纯增加订单数量。

---

## 10. 实施预注册（2026-12-21，激活前冻结）

> 用户「继续，并完成重启，commit和push」授权本批 SIM 实施、重启、提交与推送。以下为激活前冻结契约；不产生结果后不得按盈亏改配额或判据。

### 10.1 EXT-X1 实际 SIM 扩容

- 载体：复用 `scripts/extended_hours_entry_executor.py`，新增独立进程环境 `EXT_ENTRY_EXECUTION_ARM=EXT_X1`；默认 `BASELINE`，非法值 fail-closed。
- 基线原帽逐字保留：日新开 10、盘前 9、EXT 在仓 5、在仓名义帽沿用现值。基线账本重建与在仓帽均排除 `experiment_arm='EXT_X1'`，因此 X1 不得回头挤占基线。
- X1 仅跑研究臂，严格臂不提交；复用同一研究池、全部下游门、attempt 去重与状态锁。X1 日新开增量上限 **2**、额外在仓上限 **2**，即 X1 进程总日帽 12、总在仓帽 7、总名义帽为基线值 + $10,000；另以独立 X1 日计数确保即使基线未开满也不能超过 2 笔 X1。
- 新增 cron 只在基线对应 tick 后约 2 分钟运行，锁冲突时 X1 让位。未放宽报价龄、深度、点差、漂移、费用、财报相位、黑名单、Kill Switch、sim_entry_budget 或 REAL 授权。
- `experiment_arm='EXT_X1'` 写入 attempts/audit/open_positions/trade_records metadata， gate_mode 仍为 `research_momentum`。单位=枚举；消费方=`sim_expansion_report.py` 与 X1 配额过滤；n≥10 时若 arm 应有多态却 distinct<2 则 WARNING。基线不回填、不新增常量字段。

### 10.2 DA-X1 供给事实约束与证据扩展

12-15～12-18 `daily_open_count_cap` 为零，现役日帽 16 并未限制供给。因此本批**不伪造 DA 增量订单、不降 chase/VWAP/报价/入场确认门**。DA-X1 本批落地为全 assignment 证据扩展：实际成交归 `DA_BASELINE`，未成交/拒绝归 `DA_REJECTED_SHADOW`，由 `sim_expansion_report.py` 每日分臂输出。反事实结局仍归 RFC-158，不在新报告中虚构净额。

### 10.3 报告与验收

- 新 `sim_expansion_report.py` 只读 SQLite `mode=ro`＋`query_only=ON`，输出 assignment、resolved/pending/rejected/unknown、planned_R、实际净额、MFE/MAE、拒绝原因、独立 ET 日、distinct symbols 和覆盖；未知不补 0，record-only 与真实 SIM 净额不混算。
- 测试至少覆盖：基线配额排除 X1、X1 增量 2 笔硬帽、额外在仓/名义帽、非法 arm fail-close、严格臂零 X1 提交、attempt 去重、元数据持久化、LONG/SHORT planned_R、净额未知、身份 fanout、报告不覆盖旧证据。
- 扩容首档固定 2 笔/日。至少 10 ET 日且 assignment/报价/身份/结局覆盖≥95%、基线零挤占后才可另裁升至 4；本批不自动升档。
- 回滚：注释 X1 两条 cron 即停止新增 X1；已有 X1 仓继续由原退出链管理。代码回滚不影响基线；无需改 REAL 开关。

---

## 11. 实施与独立复核回执（重启前）

### 11.1 已实施

- EXT-X1 两条 cron 已错峰安装（`timeout 240`），日结 cron 为 **ET 20:08**；控制环已登记。基线等待锁有界重试，X1 非阻塞让位。
- 基线配额/在仓排除 X1；X1 独立日增 2、额外在仓 2 和名义帽。严格臂禁提交、非法 arm/非 SIM fail-close、旧 schema 下 X1 缺隔离列 fail-close。
- `experiment_arm` 随原订单 `decision_snapshot` 恢复，避免崩溃后由恢复进程错标；attempts/audit/open_positions/trade_records 均已接线。`ext_revival_forward` 注册备注已挂证据侧车且不混原判据。
- `sim_expansion_report.py` 支持每日不可变 `_vN` 归档＋原子 latest，同日补全不改旧版。已生成 `2026-12-21.json` 与 `_v2.json`，当前 DA=0/EXT_X1=0，未人为下单。
- cron 备份：`data/crontab.backup.20261221_sim_x1_pre.txt`。

### 11.2 独立复核与修正

初轮复核发现：恢复标签跨臂错写、非阻塞锁不对称、日报同日不可补全；修复后第二轮发现阻塞 `flock` 可致同进程死锁，最终改为全程 `LOCK_NB`＋基线有界轮询。并发检测、快照恢复、配额错误、attempt 去重和版本化日报均有反例。最终独立复审：**No remaining blockers**。

### 11.3 验证

- X1/日报新契约 **26P**；锁与相邻联合反例 **27P**。
- EXT 相邻 **155P/9F**；9F 已在干净 HEAD 逐条复现。
- 同名完整 `test_extended_hours_entry_executor.py` **49P/4F**；HEAD **45P/8F**，当前 4F 均在 HEAD 失败集合内，新增失败 0。
- 合并证据 **741P**（`/tmp/sim_x1_expansion_evidence_tests_commit.log`）。
- 棘轮 **74P/3F**（`/tmp/sim_x1_expansion_ratchets_ship.log`）：他批 UTC−5 两项及 `except:pass 930→933` 一项，本批未新增命中、未抬基线。
- `py_compile`、undefined-names、scoped diff-check 通过；真实日报生成成功，X1 成交/在仓均为 0。

### 11.4 未验证

主服务重启/启动冒烟和首个自然 EXT tick 尚未完成；X1 实际成交、净收益和基线零挤占的自然证据尚未产生。下一批只核这些机械点，不自动升 4 笔或改策略参数。

---

## 12. 重启激活回执（2026-12-21 15:15 CST）

- 实现提交：`55b10a3c28a30efeefe49a4f6b05ae6b921db789`（15 文件）。
- 激活提交：`3a9336187`；两批已推送 `origin/main`（同批远端还包含此前本地 scripts-only `54145746e`）。
- 重启前：无未平仓，593 条出场意图全 BOOKED；其他 Agent app/scripts WIP 未纳入本提交。
- `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` exit=0：**8/8**。MainPID **1622463**，active/running、NRestarts=0。
- 启动后 `journalctl -p err` 无条目；`ftseek-dashboard.socket` active/listening（127.0.0.1:8901）。重启后无未平仓，X1 成交/在仓均为 0，未人为下单。
- 两条 X1 cron 与 ET20:08 日结均在役。下一机械点：首个自然 EXT tick 核 X1 身份/配额、基线零挤占及日结结局覆盖；尚未产生 X1 实际收益或升档证据。
