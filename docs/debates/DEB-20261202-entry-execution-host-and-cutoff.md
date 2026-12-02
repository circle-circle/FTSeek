# DEB-20261202 · 入场执行宿主阻塞与 cutoff 后无效取数根因修复

## 状态

- [x] 已实施（SIM 调度可靠性；策略/门参数不变）
- [ ] 自然交易窗验收
- [ ] 关闭

## 1. 范围与授权

用户要求复查“每日不合理阻塞成交和异常瓶颈”，并允许从根因/完整源头（含切换方案）执行落地。

本批只改执行宿主和无谓取数顺序；不改信号、准入阈值、entry-confirm 120s/grace、尺寸、SL/TP、退出规则或 LIVE 四锁。

## 2. 证据与排除项

### 2.1 入场仍寄宿 housekeeping 主循环

`scheduler_core._llm_strategy_loop` 的 TRADING 分支串行执行：auto_execute → catch-up generate → morning push → premarket invalidation → topup → normalize buckets → 再入场 → 影子采集。既有“执行优先”只保证每轮第一次执行靠前；重活结束后，下一次执行仍受同一宿主影响。

12-01 日志中全部 `自动执行完成` 的线程名为 `LLMStrategyLoop`，间隔约 193s；这是宿主耦合的直接证据。既有盘前/盘中审计还记录过定桶单步 31.4min、生成 30.5min 的长尾。

### 2.2 cutoff 后仍做重取数

`_check_intraday_trigger` 原顺序为 full context/quote → 14:00 cutoff → return。12-01 复查实测 cutoff 后 37/118 轮仍取数。该分支原本就提前 return，不产生后续 entry-shadow；`after_cutoff` 遥测当前价也恒为 None。因此 cutoff 前置是零门语义变化的去重活。

### 2.3 明确不修的保护行为

- 11-20 的 26 个 `execution_state=PENDING` 多数为确认后仍被 VWAP/slope/保护门拦住的候选，并非 26 笔已提交订单卡死；不因此放宽门。
- PANW `quote_stale_or_future` 在 00:40 安全拒单，00:43 成功；属于短暂保护性重试，不是持续阻断。
- 下单后 10s 成交等待已有 15s 实验证伪；不重新调窗。独立宿主只隔离 housekeeping，不改变确认状态机。

## 3. 根因修复设计

### 3.1 独立入场执行循环

新增 `scheduler.playbook_entry_execution_loop_enabled: true`：

- `PlaybookEntryExecutionLoop` 每秒驱动既有 `_maybe_auto_execute(..., _dedicated=True)`；
- 常规 180s interval、entry-confirm 提前派发、open-floor 边界、异常不更新 last_run 全部复用原函数；
- 开启时 housekeeping 主循环两个旧调用点立即让位，禁止双宿主下单；
- 配置 false+重启恢复旧主循环宿主，启动日志显式记录 rollback；
- watchdog 注册 `playbook_entry_loop`，持续卡死可见。

### 3.2 entry-confirm sweep 同宿主迁移

确认 sweep 抽成 `_sweep_entry_confirmations()`：只确认/弃单/过期并推进 ready generation，绝不下单。

- 正常生产：独立入场线程每 10s 调用，不再受退出监控长尾牵连；
- 回滚：退出快环继续承担原 10s sweep；
- 120s delay、mid-mid、grace、TTL 和 20% holdout 均不变。

### 3.3 C4 cutoff 前置

在任何 full/light/quote 取数前判断 ET cutoff；`after_cutoff` 遥测字面、频率和终端归因工作流保持不变。

## 4. 验证

- 独立宿主/回滚/间隔/ready generation/sweep/启动冒烟 + 原 entry-confirm/C2：**347 passed**。
- `py_compile` 与 `check_undefined_names.py` 通过。
- 棘轮：既有 except 901>897、pipeline 3793>3700 两红不变；本批无新增。
- 部署与自然窗读数见 handoff。

## 5. 自然验收判据

1. 启动冒烟新增第 8 条通过，日志存在 `[PlaybookEntry] 独立执行循环已启动`。
2. TRADING 的 `自动执行完成` 线程名为 `PlaybookEntryExecutionLoop`，不再为 `LLMStrategyLoop`。
3. 普通执行间隔维持约 180s；确认 ready 后可在下一 1s tick 提前执行；无重复订单/孤儿仓。
4. housekeeping 长尾期间入场循环 watchdog 心跳仍更新。
5. ET≥14:00 后零 `trigger_context`/full/quote 调用，`after_cutoff` 仍逐轮留痕。
6. C2 full/light 对照继续采集，但本批不启用 light-only。

## 6. 回滚

`scheduler.playbook_entry_execution_loop_enabled=false` + `systemctl restart ftseek-us` + 冒烟。C4 可单独 revert `trigger_flow.py` 对应前置块；无数据库迁移。