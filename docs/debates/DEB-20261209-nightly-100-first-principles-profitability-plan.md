---
title: 每晚100元目标的第一性原理收益极限与验证方案
status: draft
module: cross
related_okr: OKR-2026-11
related_code: scripts/okr_2026_11_scoring.py
tags: [profitability, net-pnl, execution, live-readiness]
updated: 2026-12-09
---

# DEB-20261209 · 每晚100元目标：收益极限、减法与验证方案

> **性质**：只读审计 + 待裁方案；不是盈利承诺，不是实盘授权，不修改交易行为。
> **数据时点**：交易 DB 最新已平仓 `trade_date=2026-12-08`；风险简报生成于 2026-12-09 08:30 CST。
> **目标解释**：主目标按 **100 元人民币/美股交易日**；同时列 100 美元，避免币种歧义。汇率仅用声明性假设 **1 USD=7.20 CNY**，不是实时汇率。
> **硬边界**：现有四锁、风险门、SIM 新仓继续、一次一变量、影子先行均不变；不通过放大负期望、放松风控或增加硬件/数据/模型配额追目标。

## 1. 结论先行

1. **字面意义“每晚至少100元”不可保证。** 非交易日和零成交日收益为0；承担跳空风险的策略也不存在每日固定收益下限。可验证目标必须改成：**跨完整窗口的每交易日全成本净收益均值 ≥100元，同时披露亏损日、左尾和置信区间**。
2. **当前没有可合规上线、证据支持的100元盈利方案。** 当前仍是 SIM；11月官方 DA `NOT_MET`，当前 qwen4 post 窗也仍为负且未达 n≥120 样本门。若“赚到”指真实现金收益，在四锁不解除时自动策略实盘收入恒为0；解除锁本身不是盈利证据。
3. **瓶颈不是服务器算力，而是毛 edge 不稳定为正。** 费用、成交率和数据新鲜度可优化，但它们不能把负毛 edge 变成正毛 edge。
4. **100元人民币的日均目标在容量算术上不离谱，在证据上尚未成立。** 按11月 DA 当前库日均名义约 $34.7k，只需约 +4.0 净 bps；问题是当前实测为负，而非名义额不够。
5. **100美元/交易日是另一个量级。** 同一换手下需要约 +28.9 净 bps；现有完整月份与存活实验均不支持这个分布改变，不能靠仓位放大补。
6. **推荐路径不是重写系统，而是收敛生产面**：保留 Playbook 唯一执行链、退出账本、对账和安全门；数据面去重；研究只跑现有决策槽；EXT 盘前是当前唯一已立项的新毛 edge 假设，但必须过 RFC-220，不是已证明的盈利引擎。

## 2. 收益方程与目标口径

真正的每日目标是：

```text
D_daily = Σ已实现方向性价差
          − 实收佣金/监管费 − 实际买卖价差与滑点
          − 借券/融资/公司行动等持仓成本
          − 可归属模型与数据费用 − 汇兑及其他账户费用
```

当前 `trade_records.pnl_net` 主要扣 `fees_est`；官方结算明确披露借券、资金、数据、模型成本未统一计入。因此：

- SIM `pnl_net` 是策略研究口径，**不是可提取现金，也不是全成本实盘利润**。
- CPU/RSS/日志下降是工程收益；只有实际少付外部费用，才可计入100元目标。
- 零成交日、未平仓浮盈浮亏和周末必须单列；不能用“有平仓日均价”冒充“每交易日收益”。

## 3. 真实数据基线

### 3.1 官方11月结算与当前库漂移

| 口径 | n | 名义额 | 毛 | 费 | 净 | 净bps | 判定 |
|---|---:|---:|---:|---:|---:|---:|---|
| **官方冻结 DA 11月** | 159 | $689,431.18 | −$1,477.65 / −21.4329bps | $671.73 / 9.7432bps | **−$2,149.38 / −31.1761bps** | −31.1761 | **NOT_MET** |
| 当前库 DA 11月（含延迟结算 id1952） | 160 | $693,219.00 | −$1,666.86 | $676.05 | **−$2,342.91** | **−33.80** | 仍负；不覆盖官方冻结 |

官方日聚类：19个有平仓日、t=−1.596、MDE80=81.0106bps、CI80=[−83.2089,−9.0918]。日聚类区间是日等权口径，不是名义加权点估计的严格置信区间。

当前库与官方差异全部对应 id1952（BABA，trade_date=11-27，净 −$193.53）。官方仍是11月唯一权威结算；当前库只用于后续诊断，禁止滚动重跑覆盖历史。

### 3.2 当前模型 post 窗与12月

| 窗口/人群 | n | 净 | 净bps | 日聚类/功效 | 可说结论 |
|---|---:|---:|---:|---|---|
| qwen4 post，11-17→12-08 | 77 | **−$851.17** | **−28.1892** | 13个有平仓日；t=−1.4043；MDE80=125.457；CI80=[−120.2771,−5.4958] | 点估计为负；**n<120样本门未达，不归因模型优劣** |
| DA，12-01→12-08 | 24 | +$164.25 | +16.57 | t=0.0516；MDE80=82.05；CI80含0 | **不可分辨，不称转正** |
| EXT全部，12-01→12-08 | 12 | **−$1,138.28** | −235.51 | 小样本且盘后集中 | 已发生亏损事实；不作稳定参数 |
| 全部，12-01→12-08 | 36 | **−$974.03** | −66.07 | 仅6个交易日 | 当前目标未达 |

2026-12-09 风险简报的描述性累计口径：982笔 SIM 已平仓，毛 −$2,047.18、费 $5,154.53、净 **−$7,201.81**；累计窗混合多个配置代际，只说明历史账，不用于估计现役 edge。

### 3.3 出血结构不是胜率不足

11月 DA 当前库：WR 75.6%，avgW +$18.83，avgL −$118.49，PF 0.493。盈亏平衡 avgL 约 −$58.4，实际约为其2.03倍。

- `OVERNIGHT_GAP_STOP` 14笔 **−$3,098.75**；`SL_INITIAL` 14笔 **−$1,503.35**。
- 两个事后退出族合计 −$4,602.10，其余132笔 +$2,259.19。
- **exit_reason 是事后标签**，不能把“剔掉尾部后为正”当成可执行策略；现有 ATR/VIX/方向/名义额等未证明能事前分离。
- 财报夜门也不是解药：已核5笔 event_gap 中 **0/5** 是该票自身财报驱动。

### 3.4 手动 REAL 与 SIM 必须隔离

2026-12-09 08:30 风险简报所用券商快照显示手动 REAL 持仓浮亏合计约 **−$44,587.26**，其中智谱约 −$36,212.82；这是快照浮亏，不是 Playbook 自动策略已实现亏损，也不应混入 SIM 策略统计。其规模说明账户级100元目标与手动仓风险不可混为一谈；手动仓处置仍归用户，本方案不触碰。

## 4. 目标数学：性能极限由什么约束

以 2026-12-09 17:20 CST 的 SIM 权益 **$95,415.69** 仅作尺度换算（不是实盘权益证明）：

| 目标 | 每日权益收益 | 252交易日简单年化算术 |
|---|---:|---:|
| 100 CNY≈$13.89/交易日 | **1.455bps/日** | **3.67%** |
| $100/交易日 | **10.475bps/日** | **26.40%** |

这不是收益预测。按实际换手计算所需交易 edge：

| 历史换手基准 | 每交易日名义（含零成交日） | 100CNY需净bps | 对应毛bps* | $100需净bps | 对应毛bps* |
|---|---:|---:|---:|---:|---:|
| 11月 DA 当前库，20交易日 | $34,660.95 | **4.01** | 13.76 | **28.85** | 38.60 |
| 11月全部当前库，20交易日 | $45,232.00 | **3.07** | 12.84 | **22.11** | 31.88 |
| 12月全部，12-01→08共6交易日 | $24,571.50 | **5.65** | 15.97 | **40.70** | 51.02 |

\* “对应毛bps”只加当期交易费估算，不含模型/数据等运营成本；实际全成本门槛更高。

**风险尺度**：现有 `max_daily_drawdown=3%` 对 $95.4k 约 $2,862，相当于约206天的100元目标。只设每日盈利、不设回撤约束会诱导错误的风险扩张；现有风险限制不得为追目标而继续放宽。

## 5. 已测出的“优化上限”与不可行捷径

| 杠杆 | 实测/反事实 | 上限判断 |
|---|---|---|
| **保持R1盘后停新（已生效）** | EXT盘后11月27笔 −$893.55；12月至8日8笔 −$1,359.78；合计35笔 **−$2,253.33 / −148.97bps** | 是最明确的历史避损边界；不是未来利润预测，盘后扫描/台账仍保留 |
| **费用全部归零（不可能的理想上界）** | 官方11月 DA 费 $671.73 / 9.7432bps | 去掉全部费用后仍只剩毛 **−$1,477.65 / −21.4329bps**，不能扭亏 |
| **完美改善真跳空执行** | 累计真跳空15笔执行滑点约 $170.19；整个 OGS 族累计 −$10,404.30 | 即便全拿回也只约族亏1.6%，不是主杠杆 |
| **频率帽** | cap2 Δ−37.11bps；cap3 Δ−23.18bps，CI均含0 | 当前不支持；无差别降频不创造选择能力 |
| **EOD减半/取消隔夜/放宽SL** | C14/C17/C11 已终局证伪 | 不重提，不通过换动作复活同轴 |
| **更深LLM分析建门** | C12 多分析字段无足够区分度 | 不继续叠prompt/模型当作盈利保证 |
| **entry-confirm** | 最新前瞻 `INSUFFICIENT`，覆盖率未达95%；两臂总净均负 | 继续测量，不上线 |
| **BE-half D** | 修正后前瞻 FAIL，剔top3为负 | 不作为收益来源 |
| **放大仓位/提高单名帽** | 负净bps在等比例缩放下仍负 | 直接排除；不是“免费性能” |

费用模型确有 $1.99/腿地板：平均名义约 $4.3k 时约9.75bps，$8k 情景约5.5bps。但达到后者需要更大单名风险或减少交易数；前者突破现有6%单名帽，后者需要未证明的选择能力且现有 cap 影子为负。因此它是**费用结构事实，不是当前可实施的节省方案**。

## 6. 唯一在研的新毛 edge：EXT 盘前的条件性容量情景

RFC-220 已冻结：新 cohort 从 2026-12-08 起，合并 n≥120、research n≥60、strict n≥30，两臂分报、至少两个自然月同号，并有 C10/C13、重叠增量和 M3 实盘保真门。死线2027-02-28；不自动转正/放大/接实盘。

仅作容量算术：

- RFC规划流率约2.3笔/日、票面 $5,000 ⇒ 日名义约 **$11,500**。
- 达到100CNY需 **12.08净bps**；达到$100需 **86.96净bps**。
- 历史 EXT 盘前参考 +32.717bps 是 **SIM乐观上界**，对应约 $37.62/日≈270.9CNY/日。
- 若按 M2 的入出场各不利10bps情景扣20bps，只剩约12.717bps，对应约 $14.62/日≈105.3CNY/日，**尚未扣模型/数据成本，几乎没有余量**。
- 当前12月 EXT 盘前仅4笔 +$221.50，不构成绩效证据；11月 EXT 盘前20笔 +$289.24，也仍需按新制度前瞻验证。

因此 EXT 值得完成既有前瞻实验，但不能把上述情景写成预期收益。`data/shadow/ext_revival_forward_latest.json` 是12-03生成的 `eval_on_demand/stale_expected` 产物；裁决时必须现跑结算器，不得把旧 `n=0` 当当前读数。

## 7. 推荐架构：保留必要复杂度，删除无消费者工作

### 7.1 不重写的部分

- **Playbook 继续作为唯一下单/持仓管理管线**；不另建第二执行链。
- durable exit ledger、启动冒烟、券商对账、四锁、风险预算和异常告警是正确性/安全功能，不为省资源删除。
- `scan_loop` 寄宿复盘、快照、心跳、财报日历等 housekeeping，不整体 gate。
- UE 直接打单已关闭；其 scan/供料/前瞻评分若仍有 DA 或裁决消费方，不因“无直接订单”误删。

### 7.2 数据与执行面：只做行为等价优化

承接现役 DEB-20261209 P0/P1/P2，不另起平行项目。12-08 实测：DA 36个raw/final候选生成24条指令但零DA新仓，outbox无积压；**24条的直接结局均为门判定/既有仓等订单前终态，不是券商拒单或预算耗尽**。同日16/24的replay日K末根为12-07或缺失，但仍产生门判定，所以日K饥饿影响测量与新票可用性，不能冒充当日直接门因。404只日K刷新仅30只成功，活跃池44只中33只缺有效槽位；12-09入场全局单飞记录60次busy、9次timeout，47条集中在开盘30分钟。这些是工程优化目标，不是放宽门的理由。

1. **P0先完成自然tick验收**：配额错误分类、活跃cohort优先、逐票新鲜度和告警。当前300/300额度与DEGRADED不能包装成已恢复。05:05与05:50曾对同一批374失败票重复全量扫描，第二次约8–9分钟/夜；新pangan `--cron`门须等12-10自然tick确认短路，不能提前记收益。
2. **先缩字段再共享快照**：`entry_confirm_gate.py:1219-1230`的`_current_quotes`只消费last/bid/ask等报价字段，却调用全量`get_full_market_context`；`auto_execute_flow.py:880-885`刀口门只消费price/prev_close，reprice也只消费报价与ATR等少数字段。先建立字段需求矩阵和轻量只读入口，再做P1同轮共享EntryContextBatch，消除全局单飞等待和重复预取；不得改变任何门、价格时点或指令内容。
3. **P1同轮共享 EntryContextBatch**：同批候选复用同一生意/报价快照；预注册同一快照token下旧/新双读，要求决策diff=0、单慢票不拖同轮他票、busy/timeout与P95下降。P1目前未实施，不得记为已验证。
4. **P2收敛指令状态/全候选结局**：区分无信号、门拦截、数据缺失、预算拒绝、券商拒绝和真实成交，避免把“没成交”都当执行故障。遥测聚合须保留逐轮rounds/首末时间戳，并显式处理C4原频率裁决，不静默降采样。
5. **写放大单独清理**：`exit_staging_shadow.jsonl`为131,579,027 bytes/353,776行，结算intake仅1,276行identified、346,684行invalid。先在副本归档legacy/无身份行并要求结算输出除计数外逐字段一致，再改writer；不直接删原始审计数据。
6. **RFC-226不进入关键路径**：当前 NEEDS_REVISION；在复权、覆盖、cron相位和容量数学修正前，不宣称 TD 分流或周更能根治额度。

工程收益只承诺为：更少无效请求、更低等待、更完整可观测性。**直接PnL收益估计为未证明的0，不以提高成交数作为成功指标。** 在负 edge 信号上，零成交可能优于成交。

### 7.3 研究与报表面：合并信息，不丢功能

- 12月只保留既有五个决策槽及其已批准记录侧仪器；不再新增影子/日报/cron来“寻找感觉”。代码实载注册表为130项、70项OBSERVING，说明“五槽”尚未等于实际采集面，但也不能据此批量停采。
- 已 KILLED/到期项目按六面零引用逐项停采；永久安全/数据质量测量与有实际审计消费者的报表不粗暴删除。反例：`premarket_peer_shadow`仍供UE clue，`early_dead_signal_shadow`仍有退出回归消费，KILLED≠零引用。
- **可优先验证的零行为变化减法**：①两个盘前综合预检job（20:45/21:45 CST）合并为一个显式ET时区锚定job，保留DST功能；usage_audit近30天实测旧EDT副本22次、480,699 tokens、22/22全静默。②`event_stream_ingest`保留原抓取时刻，只把既有cadence空跑判断前移为轻量gate；当前日志123次skip/47次fetch，约72%进程启动为空跑。③内部人日报和周六记分牌的crontab/Hermes双宿主在产物逐字段一致后只留一个执行宿主，另一个读既有产物，消除重复写入。
- **存储只设边界，不删除审计能力**：`da_checkpoint`有741个`.raw.json.bak`共178,617,054 bytes，上游原子写注释称随日期目录过期清理但当前未找到清理环。先核所有历史回看窗，再实施有界保留/压缩；约170MB只是磁盘收益，不是现金收入。不得为省空间取消异机备份、告警冗余或交易账本。
- `futu_ofi_baseline`已有5,704样本且app侧仅注册/评估消费，可在正式裁决和六面审计后停OFI半边；同进程的`futu_capital_flow`仍是生产门输入，不能连带停。
- 重复报表优先合并展示到现有 `sim_daily_risk_briefing` / `shadow_board`，保留原始数据和审计链接，不丢信息。
- LLM 只保留有注册消费方的输出字段；任何缩短prompt、换模型或截断输入都属信号源变更，须用冻结输入离线对照和前瞻窗，不能当纯性能优化。近30天Hermes综合agent约9.08M tokens，其中盘后综合复盘5.08M为最大项，但日更改周更会改变人工复盘功能，本方案不把它列为无损优化。
- **DA成本归集已有入口，但qwen4缺价**：`daily_llm_token_report.py::_query_da_direct`会读checkpoint `_usage`与challenger usage；复算11-09→12-08共741次分析师、737次挑战者，但11-17起qwen4-max不在价目表，原代码把分析师成本算成$0。本批已修为显式`unpriced_models/calls/tokens`与“已知成本下限”，不猜价格。

## 8. 分阶段实施、收益评估与验证

| 阶段 | 动作 | 收益评估 | 通过条件 | 回滚 |
|---|---|---|---|---|
| **S0 当前** | 冻结基线；保留R1；四锁不动 | 避免把负edge接入REAL；无新增收入声称 | 官方/当前库分窗可复现，全成本缺口显式 | 无生产变更 |
| **S1 工程等价** | 完成P0自然验收；单独评P1；再评P2 | 资源/等待下降可量化；**PnL不预估** | 冻结输入下指令/门结果完全一致；覆盖不下降；API distinct槽不增加；p50/p95延迟、timeout、重复单改善 | 每批独立开关/脚本回滚；app变更重启+8/8冒烟 |
| **S2 现有实验** | EXT RFC-220、entry-confirm、staged_lock、DA cap、BE-half按原死线结算 | 只有过门臂才可估前瞻收益；FAIL即停对应生产路径 | 预注册n/日数、日聚类CI+MDE、剔尾部、逐月、费用和覆盖全部合格 | record-only零交易回滚 |
| **S3 全成本门** | 对候选臂补实际佣金、arrival滑点、瞬时spread、借券/资金与模型数据成本 | 得到可用于100元目标的净额，而非SIM毛上界 | 成本覆盖≥95%，缺失不填0；SIM与可成交价格基准一致 | 不接live即无风险变化 |
| **S4 实盘试点（另批）** | 仅在S2/S3过门后，复用现有 L1 1股→后续梯子 | 先测SIM→REAL折损，不预设利润 | 用户另签；现有门径含 median滑点≤15bps、拒单<2%、连续5日对账零漂移；实时全成本净值 | 立即回SIM/停新，保留退出与对账 |
| **S5 目标验收** | 以账户逐日净值增量评估 | 验证100CNY均值；不承诺单日下限 | 至少60交易日且MDE足够；日均全成本≥100CNY；日聚类CI下界>0只证明正edge，**下界≥100CNY才可声称统计上达到目标**；逐月不依赖单尾，最大回撤/拒单/对账不回归 | 不达标不放大，回到研究态 |

“至少60交易日”只是最低窗，不保证功效足够；若 MDE 大于目标效应，只能继续判“不可分辨”，不得靠加频追样。

## 9. 机器可验的目标报表定义

未来验收报表无需新调度，可在现有日结中增加以下字段：

- `calendar_trading_days`：包含零成交日；周末/休市单列。
- `realized_net_after_broker_costs`、`unrealized_delta`、`operating_cost_allocated`、`all_in_account_delta`。
- `sim_vs_real_slippage_bps`、`borrow_cost`、`data_model_cost`、`fee_reconciled_ratio`。
- `daily_mean`、`day_cluster_ci80`、`mde80`、`loss_day_ratio`、`worst_day`、`top1/top3_contribution`。
- `config_hash/model_hash/window_start/window_end`：显式上界，避免把 rolling 当自然月。
- `target_pass` 只有真实全成本数据和样本/功效门同时满足才可为真；SIM 永远只能显示 `research_pass`。

## 10. 明确不做清单

- 不承诺今晚或任何固定日期开始每晚100元。
- 不通过增加仓位、提高单名帽、放宽回撤、加杠杆或增加交易频率追目标。
- 不重开 C8–C18 已封闭轴，不用事后剔尾、最佳月份、4笔盘前或5天DA转正作证。
- 不用 SIM `pnl_net` 冒充实盘全成本收益；不把手动 REAL 浮盈浮亏混入策略成绩。
- 不为“架构现代化”重写执行链、数据库或语言栈；当前证据不支持这类爆炸半径。
- 不新增无消费方字段、影子、推送、报表或定时任务。

## 11. 复现凭据

### 11.1 官方11月 DA 独立复算

```bash
sqlite3 -header -column "file:/opt/ftseek/FTSeek-US/data/ftseek_us.db?mode=ro" "
SELECT COUNT(*) n, ROUND(SUM(entry_price*quantity),2) notional,
 ROUND(SUM(realized_pnl),2) gross, ROUND(SUM(fees_est),2) fees,
 ROUND(SUM(COALESCE(pnl_net,realized_pnl-fees_est)),2) net,
 ROUND(1e4*SUM(COALESCE(pnl_net,realized_pnl-fees_est))/SUM(entry_price*quantity),4) net_bps
FROM trade_records
WHERE source_type='PLAYBOOK_SIM' AND trade_date BETWEEN '2026-11-01' AND '2026-11-30'
 AND id<>1952 AND exit_price>0 AND COALESCE(pnl_net,realized_pnl) IS NOT NULL
 AND COALESCE(json_extract(metadata_json,'\$.exclusion_reason'),'')=''
 AND COALESCE(data_quality,'') IN ('clean','real') AND decision_id LIKE 'DA-%';"
# 159 | 689431.18 | -1477.65 | 671.73 | -2149.38 | -31.1761
```

当前 post 使用同一谓词、`trade_date BETWEEN '2026-11-17' AND '2026-12-08'`，复得 n77 / 净−851.17 / −28.1892bps；日聚类由 `scripts/okr_2026_11_scoring.py::window_stats` 纯函数复算。

### 11.2 关键证据入口

- `data/reports/okr_2026_11_settlement_1130_official.json:38-106`
- `scripts/okr_2026_11_scoring.py:176-251`（净bps、日聚类、CI/MDE）
- `app/execution/fee_model.py:1-16,81-127`（费用模型及估算边界）
- `app/playbook/entry_confirm_gate.py:1219-1230`（报价读取却取全量上下文）
- `app/playbook/pipeline_parts/auto_execute_flow.py:880-885,962-1029`（knife/reprice实际字段消费）
- `data/shadow/exit_staging_shadow_settle.json:15-27`（353,776行仅1,276 identified）
- `/root/.hermes/cron/jobs.json` + `/root/.hermes/cron/usage_audit.jsonl`（盘前双job与30天token/静默复核）
- `data/shadow/sim_risk_briefing/latest.json`（2026-12-09 08:30快照）
- `data/shadow/entry_confirm_forward_latest.json`（2026-12-09 06:37，INSUFFICIENT）
- `data/shadow/da_frequency_cap_pivot_latest.json`（cap2/cap3双负）
- `docs/decisions/RFC-220-ext-premarket-revival-forward-window-preregistration.md`
- `docs/debates/DEB-20261203-profitability-reexamination.md`
- `docs/debates/DEB-20261209-full-chain-no-fill-and-data-quota-audit.md`

### 11.3 本轮实际验证与未验证

已做：SQLite `mode=ro` 独立SQL复算；官方冻结与当前库分离；`window_stats`纯函数重跑；EXT `metadata_json.session` 分臂核对；现有配置/代码/日志只读检查；注册表实载130/70状态复核；Hermes近30天token按`total_tokens`重算；quota本地响应`release_at`字段与checkpoint文件字节数复核。未改代码、配置、cron、env、注册表，未重启、未下单、未调用外部行情/券商API。

补充精度：本地保存的quota响应确有`release_at`，300槽中264标2026-12-15、36标2026-12-16；这与早前“精确释放排程不可知”的表述不同，但实际自然释放尚未验证，只能写成响应字段读数。

未做：全仓pytest（无代码改动）；实际券商费用/成交单对账；EXT新cohort经济结论；模型/数据每日外部成本全量归集；任何实盘验证。方案中的容量情景不是收益承诺。

---

## 12. 实施回执（2026-12-09 用户「按照可实施优化建议方案执行」）

> 范围仅为无损工程/测量/运维项；未改策略门、仓位、退出参数、REAL权限或实验判据。未commit/push。

### 12.1 已落地

1. **同轮full-context复用（生产已重启生效）**
   - `trigger_flow.py` 在每次触发调用开始清除旧轮内存键，仅当本轮取得有效full时发布 `_entry_trigger_full_context`；quote fallback不冒充full。
   - `auto_execute_flow.py` 的knife与reprice优先复用该对象；无full时仍走原`fetch_entry_data`有界入口；TCA继续消费reprice `_ctx`，因此自动同源。
   - 新增3契约：真实trigger→knife/reprice/TCA只取一次full且TCA收到同对象；无共享full保持原重取；早退清除旧轮上下文。
   - 验证：新增3测试全过；整文件 **147 passed / 6 failed**，干净HEAD worktree同文件为 **144 passed / 6 failed**，6红完全同集合（既有UTC/after-cutoff相位问题），本批无新增红。相邻入场/reprice/entry-confirm **322 passed**。棘轮 **59 passed / 2 failed**，两红为既有W6 position_sync/finnhub与pipeline 3842>3700，本批未触。
   - 部署：重启前exit intents/legs在途0、app仅本批两文件；23:32 CST重启后 **MainPID266318、启动冒烟8/8、journal err=0**。自然trigger复用次数/节省延迟尚无足够样本，不宣称busy/timeout已下降。
   - 回滚：还原两app文件+测试，重启+冒烟。

2. **盘前综合预检双季job→ET单载体**
   - 两job的prompt/script/skills/model/provider/deliver/workdir/no_agent/toolsets/context_from JSON哈希逐项相同；旧EDT副本近30天22次、480,699 tokens、22/22 `response_silent`。
   - `99009068d9eb` 改 `45 8 * * 1-5` + `timezone=America/New_York`，`2d69370d5c91` paused；保留原job便于回滚。`next_run_at=2026-12-10T08:45:00-05:00`，Hermes doctor **33 active jobs / no issues**。控制环台账两job行已更新。
   - 备份 `/tmp/hermes_jobs_pre_nightly100_20261209.json` sha256=`7d9d205ff5557a826c0b41bdae9a9a30a73bd9a37e483f93e994cec63d8a2f47`。
   - 回滚：恢复备份对应两job字段；或旧副本resume、ET载体恢复原21:45 CST/去timezone，按季节只留一条。

3. **事件抓取cadence空跑懒加载（下一cron冷启动生效）**
   - `event_stream_ingest.py` 把`IngestService/EventStore`导入移到cadence通过之后；cron表达式、5/15/20分钟阈值、状态文件和成功写点全不变。
   - 新增测试证明skip路径不加载两抓取模块；文件 **7 passed**。未重启主服务（脚本由cron独立冷启动）。自然skip/fetch计数待下一窗口对照。

4. **DA缺价模型不再冒充$0（下一日报冷启动生效）**
   - `_query_da_direct`新增`unpriced_models/unpriced_calls/unpriced_tokens`，分析师和挑战者缺价均覆盖；已知成本仍照算。
   - 缺价时日报标“已知成本下限”，禁止正常环比，预算区显式提示不得据此判正常；不猜qwen4价格。
   - `test_daily_llm_token_report_da_direct.py`新增qwen4缺价契约；与UE预算相邻面 **22 passed**。

5. **DA原子写滚动副本7天有界保留（已执行＋接入既有cron）**
   - `data_retention.py`新增显式`--da-checkpoint-backups`，只匹配`**/*.raw.json.bak`，默认7天；原始raw/analysis JSON不动。默认dry-run，缺失目录空集、负数拒绝、并发消失计数。
   - retention测试 **9 passed**；控制环+retention合并 **19 passed**。生产dry-run与apply集合一致：**588文件/141,076,467 bytes已删除**，近期副本保留。既有04:20 cron仅增加该flag；控制环新增`crontab-data-retention`行。
   - crontab备份 `/tmp/ftseek_crontab_pre_nightly100_20261209.txt` sha256=`fd887d75a9d10f249a1e66eddc00dd0a9ff9387012b6ee4a030d77bf137f3715`；回滚=cron去flag。删除的是超龄滚动副本，不承诺可从.bak恢复超龄旧版本。

### 12.2 明确未上线/阻断

- **C2 light-only不切生产**：既有4,457个可评估对中31次门判定不一致，一致率99.30%，且有light缺VWAP；full仍唯一交易输入。
- 内部人日报/周六记分牌双跑是刻意失效备份；未改成“新鲜产物复用+失败补跑”前不删任一侧，本批零改动。
- P2遥测降频涉及C4原频率裁决，未改；`exit_staging_shadow`历史131MB文件未在线压缩，避免append/replace竞态。
- RFC-226、REAL、仓位/回撤、EXT放大均不在本次授权执行面。
- P0日K自然tick仍按既有12-10机械点复核；本批不宣称额度恢复。

### 12.3 最终改动面与验证边界

代码/测试改动仅：`trigger_flow.py`、`auto_execute_flow.py`、`event_stream_ingest.py`、`daily_llm_token_report.py`、`data_retention.py`及对应测试；运维改动为上述Hermes两job与retention一行cron；文档为本DEB、handoff、CONTROL-LOOP-LEDGER。既有config回撤10%与他人未跟踪probe未触碰。

未跑全仓pytest；已跑上述真实执行链/相邻回归与棘轮家族。工程收益以自然日志复核为准，所有PnL收益仍未证明为0以外的值。

## 13. 复核轮（2026-12-10 只读审计）：五项优化自然tick/活体验证 ＋ F4 复用可观测性缺口 ＋ F5 UNPRICED 自然数据已验

> 用户「分析最近美股交易链路…核查所有修复和优化是否合理正常生效」。本轮只读复核 §12 五项优化的自然 tick/活体行为。纯 .md，零生产改动（F5 手动 --dry 仅生成脚本设计内的日报快照）。

### 13.1 自然 tick / 活体验证 ✓

- **③event_stream cadence lazy-import**：自然日志见 cadence_skip＋到期 fetch（5/15/20m 不变）✓。
- **⑤retention `--da-checkpoint-backups`**：04:20 CST tick 0 stale（前日已删 588 文件/141,076,467 bytes）✓；原始 raw/analysis 不动。
- **②Hermes 单载体**：`data/ops/hermes_jobs.json` 新 job `99009068d9eb`「盘前综合预检 (ET)」**timezone=America/New_York**、expr `45 8 * * 1-5`、state scheduled、`next_run_at=2026-12-10T08:45:00-05:00`（＝21:45 CST）；旧 `2d69370d5c91` **state=paused**（paused_at 12-09 23:36 CST）✓。**首个合并后自然 tick＝今晚 21:45 CST，待验**。注：新 job prompt 内仍留「姊妹 job 锚 CST 20:45/21:45」旧描述（相位闸 ET 0840–0855 本身正确），属文案滞后，非功能 bug；prompt 改动须另批。
- **①trigger 同轮复用 / ④DA成本 UNPRICED**：见 §13.2/§13.3。
- **spot-check pytest 43 passed**（retention/cadence/DA-cost/canary）✓；服务 23:32 CST 重启 MainPID 266318、journal `-p err`＝No entries ✓。

### 13.2 F5：DA成本 UNPRICED 已在自然数据上验证（⏳→✓）

- 手动只读 `PYTHONPATH=. ./venv/bin/python scripts/daily_llm_token_report.py --date 2026-12-09 --dry`（FOMC 日真实数据）输出：
  - 「🔴 成本口径不完整: 缺价模型 **qwen4-max**；缺价调用 **39 次 / 1.72Mtok**。金额仅为已知成本下限，预算/环比不得据此判正常。」
  - 「总计(已知成本下限): 9 次调用 | 77.5k tok | $0.443 (环比不可比: 存在缺价模型) (含 DA 直连 39 次 $0.334)」。
- ⇒ 「缺价≠免费」修复（`_query_da_direct` 新增 unpriced_models/calls/tokens，只对已知价目累计成本）在真实数据上**正确生效**：旧逻辑会把 39 次 qwen4-max 算 $0 并伪装总额正常。
- 周推送 cron `20 6 * * 6` 下次自然 tick＝**12-12 06:20 CST**。注：手动 --dry 生成 `data/llm_token_daily_2026-12-09.json`（脚本设计产物，无 DB/config/cron/推送改动，幂等可重算）。

### 13.3 F4：trigger 同轮复用零可观测性（minor 缺口）

- `trigger_flow.py` 新增 `inst["_entry_trigger_full_context"]=ctx`（P1 同轮复用于 knife/reprice/TCA）＋早退 `inst.pop(...)` 防旧轮快照复用；契约测试过。
- **但新增代码无 logger/counter/metric**（grep reuse/复用 仅见赋值与注释，无埋点）⇒ 自然复用次数、busy/timeout 改善**不可从日志验证**（§12.2/§12.3 已承认「尚无足够样本/未验」）。
- 建议：补 debug 计数/日志（行为中性仪器，仍属代码变更须纪律＋另批），使「同轮复用减少重复取数」可量化。本轮不实施。

### 13.4 凭据 / 验证 / 未验证

- **凭据**：本节（追加，不改写 §1–§12）；HEAD `18fad802c`＋§12 五代码/四测试 WIP；零 code/config/cron/env 改动。
- **验证（可复跑）**：`./venv/bin/python -c "import json;[print({k:v for k,v in j.items() if k!='prompt'}) for j in json.load(open('data/ops/hermes_jobs.json')) if str(j.get('id','')).startswith(('99009068','2d69370d'))]"`；`PYTHONPATH=. ./venv/bin/python scripts/daily_llm_token_report.py --date 2026-12-09 --dry`；`git diff -- app/playbook/pipeline_parts/trigger_flow.py`（无埋点）；`journalctl -u ftseek-us --since "2026-12-09 23:32:23" -p err`。
- **未验证**：Hermes 合并后首个自然 tick（今晚 21:45 CST）；trigger 自然复用次数/busy/timeout 改善（无埋点不可测）；qwen4-max 真实单价（未猜补）；12-12 周推送自然 tick；任何 PnL 改善（工程节省≠PnL）。**部署＋测试绿 ≠ 自然收益已证。**

### 13.5 执行轮 gating（2026-12-10 用户「按建议执行合理根源优化方案」）

- **F4（trigger 复用埋点）本轮未实施**：`trigger_flow.py` 属他人/前批未 commit WIP，补 logger/counter 虽行为中性仍属代码变更，须重启生效 ⇒ 触 AGENT.md「不许顺带上线他人 app/ WIP」高压线，**另批**（待 WIP 落定＋用户裁）。设计方向：同轮复用命中/早退 pop 各加 debug 计数，使「减少重复取数」可量化（行为中性仪器）。
- **F1-b（canary 报告测量侧）已执行**：scripts-only 修尺子、无重启即生效，见 canary DEB §10.8（MSFT2007 日内即平剔出隔夜反事实、合法样本零误伤、31+24 测试绿）。F1-a 执行侧仍 gated。
- **F5** 已于 §13.2 自然数据验证 ✓（本轮无新增改动）。
- **凭据**：本节纯 .md；HEAD `18fad802c`＋既有 WIP；零 code/config/cron/env 改动、未重启。**gated ≠ 已修复。**

## 14. qwen4-max 官方价格补录（2026-12-10 用户提供）

- 来源：用户给出 `https://help.aliyun.com/zh/model-studio/qwen4-max`，输入 **10 元/百万 Token**、**缓存命中输入 0.5 元/百万 Token**、输出 **30 元/百万 Token**。
- 本仓 `llm.models.*.cost_in/cost_cached/cost_out` 单位为 **USD/千 Token**；沿用价目区既有声明性汇率 USD/CNY=6.7156：输入 `0.001489`、缓存命中 `0.00007445`、输出 `0.004467`。
- 新增独立 `qwen4-max` 实体，`model_name=qwen4-max`；不改共享 `qwen(qwen3.7-max)` 实体，不改任何 feature 路由。
- 效果边界：12-09 的 qwen4-max 分析师成本不再落入 UNPRICED；其他真正未知模型仍必须显式 UNPRICED，不填零。实际账单与缓存/阶梯价格仍以供应商为准。
- 实跑（未含缓存价的第一版）：分析师约 **$5.00**、挑战者 $0.334、全链 **$5.44/$5.00=109%**。
- 用户随后补充缓存命中价后，`daily_llm_token_report` 与 `app/llm/model_call` 均按 `(prompt-cached)×cost_in + cached×cost_cached + output×cost_out` 计费；未配置缓存价的模型保持原语义，cached>prompt 钳制。
- 缓存口径实跑：12-09 分析师 **$4.66**、全链 **$5.11/$5.00=102%**，仍正确触发超预算。缓存相关聚焦测试 **45 passed**；12:12 CST 重启 MainPID **339155**、冒烟 8/8、journal err0、持仓不变。

---

## 15. 同预算组合净增量表 + 日 K 复用执行批（2026-12-10）

> 承接用户转贴的另一模型建议。转贴链接 `docs/debates/DEB-20261209-profit-capacity-and-resource-frontier.md` 在仓内不存在；本轮没有直接继承其数字，而是对归档库、结构化执行审计和干净 HEAD worktree 独立复算。范围仍只有 A/B 两项；不停 SIM、不加资源、不改信号/仓位/风控/退出参数、不接 REAL。

### 15.1 先纠正口径与证据边界

1. 本节按转贴建议的 **100 USD/交易日**；§1–§14 的 100 CNY 主口径不因此被替换，两目标不得混算。
2. 11 月全组合采用 **ET 平仓日**，与 §3.1 官方 DA-only 的 `trade_date` 入场月冻结口径不同。本轮复得全组合 **210 笔 / 20 个本地交易日 / 净 −$3,461.18**，不覆盖官方 DA 159 笔结算。
3. 默认源为 `data/backups/2026-12-04/ftseek_us.db`；与 12-08 归档交叉复核，210 笔身份 SHA256 均为 `e9d72806…b62`，实际组合逐日结果逐字一致。210 个 entry/exit order id 均非空且各自唯一；方向性毛盈亏最大重建误差 $0.005，净额恒等式最大浮点误差 <$0.000001。
4. **逐腿证据缺口**：12-04、12-08、12-09、12-10 的 `exit_ledger.db` 均 `exit_intents=0 / exit_legs=0`。因此本轮是单订单落库回退对账，不是券商逐腿费用已核；`fees_est`、滑点、借券/资金/模型/数据成本仍非完整全成本。
5. `DA-only` 和 `DA+EXT` 是实际成交子集账，不是删除 EXT 后重跑 DA 的反事实；winners-only 只删除既有亏损成交，不增加仓位，是同约束下事后可行参考，**不是可事前实现的策略，也不是新信号/新退出路径的全系统上界**。

可复跑：

```bash
PYTHONPATH=. ./venv/bin/python scripts/deb20261209_portfolio_net_capacity.py \
  --out data/reports/deb20261209_portfolio_net_capacity.json
```

### 15.2 A：同资金与风控预算的组合净增量表

以下均含零成交日；`maxDD` 只是按平仓日累计实现净额的最大回撤，不含日内/未平仓 MTM。MDE80=`(1.2816+0.8416)×日SD/√20`。

| 场景 | n | 净 USD | 日均净 USD | ≥$100 日 | 最差日 USD | maxDD USD | 日 SD | MDE80 USD/日 | 剔最大单笔后日均 | 剔最佳日后日均 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 实际组合（DA+EXT+OTHER） | 210 | **−3,461.18** | **−173.0590** | 6/20 | −1,002.59 | 3,631.84 | 371.68 | 176.46 | −179.2345 | −198.6174 |
| 同成交费用全免（不可能上界） | 210 | −2,573.39 | −128.6695 | 6/20 | −916.16 | 3,199.61 | 370.35 | 175.83 | −135.0540 | −156.1168 |
| DA 实际成交子集（非 DA-only 反事实） | 161 | −2,851.73 | −142.5865 | 2/20 | −692.24 | 2,965.80 | 259.14 | 123.03 | −148.7380 | −161.4068 |
| DA+EXT 实际成交 | 208 | −3,456.04 | −172.8020 | 6/20 | −1,002.59 | 3,626.70 | 371.84 | 176.53 | −178.9775 | −198.3468 |
| EXT 盘前实际成交 | 20 | +289.24 | +14.4620 | 1/20 | −5.76 | 5.76 | 40.58 | 19.27 | +10.9830 | +5.7895 |
| EXT 盘后实际成交 | 27 | −893.55 | −44.6775 | 1/20 | −593.23 | 1,230.07 | 171.31 | 81.33 | −50.8530 | −60.0837 |
| DA 子集事后只留赢家 | 121 | +2,278.01 | +113.9005 | 10/20 | 0.00 | 0.00 | 77.18 | 36.64 | +107.7490 | +106.2716 |
| 全组合事后只留赢家 | 161 | **+3,160.70** | **+158.0350** | **13/20** | 0.00 | 0.00 | 102.72 | 48.77 | +151.8595 | +147.5084 |

结论：

- 实际组合到平均 +$100 还需 **+$273.059/日**；按实际日均名义 $45,629.36 为 **59.8428 净 bps**。免掉全部估算费用仍 −$128.67/日，费用不是转正路径。
- 11 月 EXT 的直接实现增量为 **−$604.31**（盘前 +$289.24、盘后 −$893.55）；不能把 RFC-220 历史窗 +32.717bps 外推为当期组合增量。盘后 R1 已生效，不重改。
- **逐晚目标**：即便事后只保留原有赢家也只有 13/20 晚达标，不能用修平均盈亏比承诺“每晚至少 $100”。
- **均值目标**：事后参考的均值、剔最大单笔、剔最佳日都 >$100，说明既有成交内存在“完美选择”的算术空间；但它使用结局标签，不能证明任何事前规则可达。真实证据仍不足，不宣布 $100 可达，也不因几晚高收益转正。
- 前瞻验收继续分报 `净USD/日、≥$100天数、最差夜、实现账maxDD、日SD/CI/MDE、剔最大单笔、剔最佳日`；无成交日计零，缺数据不计零，RFC-220 新 cohort ≥12-08 不与旧制度混算。当前只有历史实现账，**独立前瞻验收未完成**。

### 15.3 A 的挤占证据：存在，但经济反事实不可识别

`data/shadow/exec_gate_audit.jsonl` 中 11 月有 **6 个不同 DA 决策**被容量门拒绝（重复轮次已按 decision_id 去重）：

- 11-02 UNH：单日 notional 上限，13 次事件，当日前无 EXT 成交，不属 EXT 挤占证据。
- 11-09 ABNB/AMZN/TSLA/COIN/BABA：单日 16 笔上限，共 150 次事件；每个首次拒单前均已有 **8 笔 EXT 盘前成交**。这证明 EXT 可能影响 DA 可得容量，不能证明这些 DA 若成交会赚钱。

现有 `shadow_portfolio_outcomes.jsonl` 对这 5 笔使用更早 `falsification_vwap_slope` 的入场锚，且 BABA 数量口径也与容量时点不同，**不得借来补容量反事实**。因此报告的 `crowdout_adjusted_net_usd=None`，不填零，也不拿事后开盘价/最高价造收益。完整身份与事件数见上述 JSON 的 `capacity_attribution`。后续只能承接已立项 P2 的全候选结局账本补可成交、同刻、同退出规则的证据；本批不新起影子/cron，不预记利润。

### 15.4 B：日 K 复用实现与完整上下文对拍

代码锚：`app/data/market_data_router.py` 主日 K `count=60` 与两处 ATR `count=30`。`get_daily_bars` 的取数地板本来就是 60：

- 普通缓存发布开启时，第二次 `count=30` 已命中 5 分钟缓存，**旧代码本就不会再调 SDK**；本次只少一次 router 包装/切片。
- 入场有界 worker 的 `DATA_CACHE_PUBLICATION_ALLOWED=False` 时，旧代码会第二次进入 provider；provider 自身的相位缓存命中时不打 SDK，miss 时才再到 SDK。本次仅在同一 `get_full_market_context` 调用内、首次日 K 非空且 `len>=30` 时复用其末 30 根，因此消除的是确定的第二次 provider 调用及潜在 SDK 请求，**不宣称真实 SDK 已减半**。
- 首次为空、少于 30 根、Futu/TD 异常、quote-only 回退均保留原重试与降级；prev_close、实时价、VWAP、knife gate、TCA 和订单意图代码未改。两处 ATR 都使用同一局部快照，不引入跨轮缓存或新状态。

干净 HEAD=`9363efb15` worktree 与修改树运行同一 `tests/test_router_daily_atr_reuse.py::recorded_contexts`，剔除墙钟 `timestamp` 后，**7/7 完整上下文字典逐字段相等**；摘要与 context SHA256 在 `data/reports/deb20261209_daily_atr_reuse_diff.json`。

| 录制场景 | 基线 provider 日 K 调用 | 修改后 | 完整上下文 |
|---|---:|---:|---|
| 成功，禁缓存发布 | Futu 2 | **Futu 1** | 相同 |
| 成功，允许缓存发布 | Futu 1 | Futu 1（router 2→1） | 相同 |
| Futu 故障→TD 成功，禁发布 | Futu 2 + TD 2 | **Futu 1 + TD 1** | 相同 |
| 首次空→第二次恢复 | Futu 3 | Futu 3 | 相同 |
| 首次 20 根→第二次恢复 | Futu 2 | Futu 2 | 相同 |
| 日 K 空且无 1m（quote-only） | Futu 2 | Futu 2 | 相同 |
| Futu/TD 持续故障 | Futu 3 + TD 3 | Futu 3 + TD 3 | 相同 |

验证：

```bash
PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_portfolio_net_capacity.py tests/test_router_daily_atr_reuse.py -q  # 13P
PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_daily_bars_symbol_cache.py tests/test_router_prev_close_injection.py \
  tests/test_daily_kline_shared_state.py tests/test_market_data_prewarm.py \
  tests/test_trigger_context_equivalence.py \
  tests/playbook/test_entry_context_cache_boundary.py \
  tests/playbook/test_entry_quote_cache_boundary.py -q  # 136P
PYTHONPATH=. ./venv/bin/python -m pytest tests/playbook/test_entry_data_bounded_fetch.py -q  # 155P
PYTHONPATH=. ./venv/bin/python scripts/check_undefined_names.py  # exit 0
```

完整棘轮 **42P/1F**，唯一 F 为既存 `pipeline.py 3842>3700`；`test_playbook_pipeline.py + test_market_regime.py` **127P/1F**，唯一 F 为既存 `test_reused_trade_id_cannot_redeem_old_receipt`。两红均在干净 HEAD worktree 逐字复现，本批净增 0；未跑全仓 pytest。

收益边界：录制输入下 provider 调用减少已证；**自然 trigger 次数、生产同负载 p99、busy/timeout 与 PnL 改善均未证**。不为提速改交易语义，不把工程收益记为利润。生产回滚=还原 `app/data/market_data_router.py` 后重启+启动冒烟；脚本/测试/报告无运行时消费方。

### 15.5 部署回执

- 重启前仅 `app/data/market_data_router.py` 为本批生产改动；在途 exit intents/legs=0/0。2026-12-10 14:00 CST 执行规定入口 `systemctl restart ftseek-us`。
- 重启后 MainPID **351472**、ActiveEnterTimestamp **14:00:22 CST**、NRestarts=0，`startup_smoke_check.py --wait 90` **8/8 PASS**，journal err=0。
- GOOG 7（2001）、AAPL 7（2003）、PDD 29（2014）逐字不变，max trade id=2014，exit ledger 0/0；无新订单。
- **部署≠自然窗已验≠经济收益已证**。下一自然 trigger 只观察异常与门结果；本批没有直接 provider-call/p99 遥测，不把离线调用数外推成生产延迟。不为埋点另起常驻任务，不据本批调整任何交易门。
