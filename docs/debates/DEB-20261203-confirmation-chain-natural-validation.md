# DEB-20261203 · 确认链自然窗复核与 C2 共享原料修复

## 状态

- [x] 全日只读复核完成（2026-12-02 ET 自然窗）
- [x] 两个测量层缺陷已修复并部署
- [ ] C2 共享原料版达到预注册样本门
- [ ] 盘后 SIM 边界处置（另案待裁）

## 1. 范围

用户要求继续核查确认链路。覆盖 entry-confirm sweep → 独立执行线程 → 下单 → 成交确认/迟成交回灌 → 退出/持仓对账；同时复核 C2/C3、cutoff、盘后边界。

后台观察器在上次会话结束时被 killed，未生成报告；本 DEB 使用原始日志、生产 SQLite mode=ro 与现有结算器重新计算，不依赖该观察器。

## 2. 确认与订单身份

2026-12-02 共 22 条指令：7 个 BOOKED、15 个 PENDING；PENDING 中 6 个为明确 `entry_confirm_reversed` 弃单，其余为保护门/未触发等待，并非卡死订单。

7 笔真实成交：

| 标的 | 确认形态 | broker order id | 最终状态 |
|---|---|---:|---|
| MRVL | HOLDOUT | 8434776 | 已平 |
| ARM | HOLDOUT | 8434781 | 已平（迟成交回灌） |
| NTAP | CONFIRMED | 8434797 | 已平 |
| TSM | CONFIRMED | 8434808 | 已平 |
| NTES | CONFIRMED | 8434817 | 已平（迟成交回灌） |
| AMZN | CONFIRMED | 8434950 | 在仓 |
| AMD | CONFIRMED | 8435218 | 已平 |

7 个 decision_id、7 个 broker id 均唯一，指令/成交一一对应；无重复订单或孤儿仓。当前 BABA 与 AMZN 在仓身份保持不变。

确认通过→`执行来源`日志耗时：NTAP 3.61s、TSM 1.34s、NTES 2.41s、AMZN 1.35s、AMD 1.37s，证明 1s event tick + 完整执行链正常工作。

ARM/NTES/AMZN 的 10s 确认等待曾返回 `UNCONFIRMED`，随后 LateFill 证据回灌为 BOOKED；无丢单，不据此延长等待窗。

## 3. 全日调度、C3 与 cutoff

RTH（12-02 22:30→12-03 04:00 CST）：

- 107 次 `自动执行完成` 全部来自 `PlaybookEntryExecutionLoop`；
- 7 次下单受理，4 次直接成交确认 + 3 次 LateFill；
- ERROR/CRITICAL/Traceback=0；
- CPRT 配额长等待=0；`trigger_context timeout=1 / busy=7`，对比 12-01 的 117/1182 已消除持续性级联。

残余 1 轮集中在 11:08 ET：PositionMonitor K_1M 批量订阅部分失败，相邻入场 full context 超时，其后 7 票 busy；仅单轮，未形成全日饥饿，不归因于 C3 失效。

14:01 ET 起只出现各票一次 cutoff 提示，之后没有逐票 full/light/量能/触发工作；C4 达到预期。盘后 auto_execute 仍有 80 轮空调用但零新订单；SIM 是否应恢复 RTH-only 仍是既有待裁边界，不在本批擅自修改。

## 4. C2 真实读数与两个测量缺陷

### 4.1 CLI 双 yield 修复

`trigger_context_equivalence_report.py` 的 reader 曾在 `try: yield` 后又 `else: yield`，所有 CLI 计数翻倍。现改为解析到局部 row 后仅 else yield 一次，并新增 CLI 级回归。

修正前 1224 对/28 VWAP 分歧；修正后真实为 **612 对/14 分歧**。百分比不变。

### 4.2 首日真实 C2 结果

- 612 evaluable、21 标的、1 ET 日；light error=0；
- band 与 extreme-gap 分歧=0；
- VWAP 分歧=14，全部 transition 为 full 有值、light=`missing`；
- light VWAP 缺失率 2.288%，full=0；
- light p95≈24.5ms、max≈107.8ms；
- 仍是 `KEEP_SHADOW`，未达 10 ET 日且不满足零分歧/缺失率门，禁止切 light-only。

### 4.3 根因与修复

bounded worker 禁止发布数据缓存；full 取得的 K_1M 不会留给紧随其后的 light 第二次 SDK 调用，两轮中因此出现 light VWAP 缺失。不是 VWAP 公式分歧。

现 `get_full_market_context(..., _entry_parts=...)` 仅内部导出同轮 quote/K_1M，`get_entry_trigger_context(shared_full_inputs=...)` 直接复用；不再进行第二次 SDK 读取。共享原料时只做本地 VWAP 计算，不需要独立 light 网络预算。full 默认调用与生产门输入不变。

## 5. 验证与部署

- C2/router/cache/entry-data/entry-confirm/entry-loop/startup：**347 passed**；
- py_compile、scoped undefined-name 检查通过；
- 重启后启动冒烟 **8/8**；MainPID=845914；
- BABA/AMZN 在仓 intact；exit_ledger 0/0，playbook_exits 481 BOOKED/741 TERMINAL；
- 六笔自然日已平净额合计 **+$91.16**（3 trail +70.01、2 BE +17.25、1 dead-signal +3.90），仅描述当日，不构成优化有效证据。

## 6. 未验证/后续

1. 共享原料版需重新积累自然样本；timing 中 `shared_full_inputs=true` 是新旧仪器分界，禁止混算延迟。
2. entry-confirm 最新覆盖 treatment=89.47%、holdout=88.68%，仍 <95%， verdict=`INSUFFICIENT`；不作 PASS/FAIL。
3. RFC-188 06:39 自然日结已产生 8 仓/2 closed/4 censored，`KEEP_SAMPLING`；不毕业。
4. 盘后 SIM 空调用虽零成交，RTH-only/telemetry 标签方案仍需另裁。
5. 本批未提交/未推送；未跑全仓 pytest。
