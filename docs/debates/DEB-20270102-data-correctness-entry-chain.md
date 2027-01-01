# 议题：信息输入→选股→入场指令的数据正确性专项

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

## 背景

用户 2027-01-02 令：从交易源头改善选股、方向与策略正确性，深入检查信息输入、选股到入场的全链路，确保数据与推理合理、无数据缺陷与异常错误，按效率/可靠性/准确性/合理性优化落地。

三路只读核查：价格基准一致性（通用代理）、DA 信息输入与选股链（通用代理）、入场指令数据证伪（Kimi，独立模型）。本 DEB 只实施**数据正确性与度量修复**，不改方向、门槛、候选规则。

## 一、核查结论

### 1. 价格基准：确认是生产缺陷

- 日 K 取数未传 `autype`，SDK 默认前复权；缓存只存 `bars/fetched_at`，无口径与公司行动版本（`app/data/futu_lv3_provider.py:2300-2306`）。
- 对拍：SNDK 2026-09-08 原始 1737.99 vs 复权 217.24875（约 1/8）；GS 11/30 830.53→825.63889；MRK 12/4 144.56→143.644734。
- `market_data_router.py:713-726,755-775,1148-1157` 将复权 ATR/prev_close 与原始报价混算；`ic_tracker.py:389-445` 已落 SNDK 11/19 假收益 +88.54%/+90.38%。
- 边界：q99、close-to-close 收益、广度、新鲜度属同基比率/元数据可保留；绝对量（ATR/prev_close、IC 入场锚、MFE/MTM/美元 PnL）属跨基，必须防护。**实时决策路径的改法会影响策略行为，另走影子与裁决**。

### 2. DA 输入与选股链：近期修复后大体健康，度量有四处失真

- 五日漏斗 390 候选→138 评分→103 分析→29 指令→16 成交；身份错配 0；102 份有价卡日 K 均为上一交易日；current 与 snapshot 价格偏差 0；31 个方向计划与 16 笔成交的几何非法、RR≤0 均为 0；SKIP 残留数值价最终为 0；3801 条新闻/研报无晚于分析开始者。
- GNVR 双缺失入 LLM、PTEN 昨收错误属历史卡，仓外 `_maybe_skip_analysis` 与 `prev_close_reconcile` 已修。
- 度量缺陷：`reported_task_ok`≠有效覆盖（23/103）；疑似跨日重发中 22 条仍计入 72h fresh；`source_asof` 缺失致筛选 103/103 UNKNOWN、102 份快照 update_time 无时区；挑战者 fallback SKIP 有 7 例被写成「合法弃权」。

### 3. 入场指令：无现行错单，三处数据问题

- 近 30 天 216 条可交易指令：非正价格、方向几何错误、RR 偏差>0.01、数量取整错误、chase_cap 倒挂、成交越帽均为 **0**（Kimi 只读 SQL）。
- 历史幻影：指令 5923 GOOG `BOOKED@287.47` 数量 NULL，对应交易 2001 实属 EXT；现行代码已排除 EXT，属历史台账订正事项。
- 时区日界：`execution_flow.py:110` 用 `substr(entry_time,1,10)` 算当日额度，历史混存 naive/+08:00/-04:00/-05:00。
- 9 笔 `external_close` 费用 NULL，净额只能 UNKNOWN；SNDK 绝对 SL/TP 与原始报价一致，**不存在现行错价触发**。

## 二、本批实施

（实施记录见 §三）

- 价格基准：缓存显式记录 `autype/source/as_of/fetched_at`，预留 NONE 分离命名空间；离线绝对量计算在跨基或口径未知时输出 UNKNOWN 并计数，不再产生假收益。
- DA 度量：任务成功与有效覆盖拆分、重发不计 fresh 的新字段、带时区 as_of 留痕、fallback 与有效弃权分记；均不改 prompt 已展示数值与方向。
- ET 日界：`execution_flow` 改为逐行换算 ET 日，naive 按仓内约定视为北京时区，无法解析的行保守计入当日；`tests/playbook/test_execution_flow_entry_date.py` 4 例通过，预算相关选择器 4 例通过。

## 三、实施与验证记录

- **价格基准**：新增 `app/data/daily_bar_basis.py`，日 K 条目显式记录 `autype/source/as_of(ET日)/fetched_at(Unix秒)`，旧条目与 TwelveData 降级标 UNKNOWN；NONE 使用独立键/文件，**不主动拉取**，SDK 默认 QFQ 与请求数不变。Playbook IC、Shadow PnL/MFE/MAE、复盘 MTM 及多个离线报告在跨基或口径未知时输出 UNKNOWN 并保留计数，同序列 close-to-close 比率保留。SNDK 夹具由修复前 +87.5% 假收益变为 UNKNOWN。
- **DA 度量**（仓外）：`_quality` 并列 `task_execution` 与 `effective_information_coverage`；新增 `fresh_excluding_repost`、`fresh_suspected_repost_count`；`source_asof_audit` 留带时区 ET/UTC 时间；fallback SKIP 标 `UNAVAILABLE` 并单列计数。仓外全量 **212 passed / 1 skipped**（主会话复跑）。
- **ET 日界**：`execution_flow` 逐行换算 ET 日，4 例新契约 + 预算选择器 4 例通过。
- **主会话复跑**：价格基准及相关 10 个测试文件 **91 passed**；ic/shadow/bundle/provider 选择器 **106 passed / 1 failed**，唯一失败为 `test_daily_kline_quota_breaker` 的固定日期夹具随真实日期超过 10 天新鲜度门（时间炸弹，非本批回归），已改动态日期后 **9 passed**。
- **部署**：MainPID **2988363**，启动冒烟 **8/8**，AAPL14/ASML1/TSM6/NET2 四个未平仓一致，无在途出场。
- **未验证**：实时决策路径的取数口径未改，跨基混算的实时影响需另批影子评估；UNKNOWN 化后离线报告覆盖率下降属预期，不是数据丢失；未跑全仓 pytest。未提交 commit。

## 四、不做与待裁决

- 不改实时 ATR/prev_close/SL-TP 的取数口径（会改变入场行为，须影子+预注册）。
- 不对历史账本做写库订正（指令 5923、9 笔 external_close 费用），只在报告与复盘中标注。
- 不改候选筛选、方向规则、挑战者裁决语义与 confidence 数值。
