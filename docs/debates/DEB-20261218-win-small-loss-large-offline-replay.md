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
