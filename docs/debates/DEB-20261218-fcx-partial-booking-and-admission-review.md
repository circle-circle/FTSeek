# DEB-20261218 · FCX 部分减仓身份恢复与 RIVN 准入拒绝复盘修复

> **状态**：代码与离线/真实副本验证完成；**生产重启被权限系统拒绝，待用户直接执行重启**。未手工改生产 DB、未下单、未提交。
> **范围**：`app/playbook/overnight_gap_budget.py`（原子恢复）＋`app/review/daily_review.py`、`app/review/bundle_builder.py`、`app/core/obsidian_writer.py`、`scripts/post_market_audit.py`（展示）及对应测试。

## 1. FCX P0 根因与修复

### 证据

- intent `7843be3e3a4e45f689a802db255da44e`：`FILLED_UNBOOKED`；order `8475305` 已成交 46 股 @50.46，剩余 34。
- trade #2065 原始身份：order `8474418`、80 股 @49.67、entry_time `2026-12-17T09:50:21-05:00`。
- `open_positions`：size=34，但 entry_time=`2026-12-17T22:50:39.054627`、avg_entry_price=48.601、entry_broker_order_id=NULL、owner_strategy=`auto_main`。
- 原代码要求 `open_positions.entry_time == trade_records.entry_time`，导致每次恢复都在 `overnight_gap_budget.py:409` 回滚。

### 修复（不放宽为近似时间匹配）

只接受三类身份：

1. `entry_broker_order_id` 非空且与 owner/trade 入场订单完全一致；
2. 旧式 `entry_time` 完全一致；
3. PositionSync 采用记录同时满足：position 缺订单号、owner 有订单号、时间不一致、`adopted=true`、`adopt_origin=position_sync`、metadata 与 owner 的 instruction_id 一致、`owner_strategy=auto_main`、方向与数量一致。

非空冲突订单、错误 instruction 链、无证明的 legacy 时间不一致、方向/数量冲突仍 fail-closed。

原子 CAS 同时恢复：size=remaining、`is_partially_reduced=1`、updated_at、entry_time、avg_entry_price、entry_broker_order_id；WHERE 使用原始 stale entry_time 和订单号防冲突条件。**owner/strategy 标签不改。**

## 2. RIVN 复盘漏报修复

#6047 最终 direction=SKIP，但持久化 admission 含 `original_direction=SELL_SHORT` 和 `PRICE_BELOW_FEE_FLOOR(12.12<17.33)`。旧复盘查询只选 BUY/SELL_SHORT/entry_confirm_reversed，导致 15 条指令只显示 14 条。

- 两处计划查询和 bundle/postmarket 计划单元纳入 `skip_reason LIKE 'admission:%'`；普通 SKIP 仍排除。
- 原始方向优先读 `raw_instruction.admission.original_direction`，再回退 entry-confirm/UNKNOWN，不重跑 admission。
- `direction_provenance.admission_rejections` 增加 symbol/original_direction/gate_reason/decision_id，并在 Obsidian 显示完整拒绝原因。
- 不改 admission 执行逻辑、方向或历史指令。

## 3. 验证

### FCX 合同测试

`tests/playbook/test_overnight_gap_budget_canary.py` **32P**，日志 `/tmp/fcx_identity_repair_tests_20261218.log`：

- PositionSync 采用身份原子恢复；
- 订单号一致允许旧投影修复；
- 冲突订单/无证明 legacy/错误 instruction 链全部回滚；
- 修复后最终全平清理 open_positions；
- ACK 重放幂等、费用/事件不重复。

### RIVN 合同测试

`test_direction_provenance_review.py`、`test_bundle_builder.py`、通知/费用地板/准入回归 **55P**，日志 `/tmp/rivn_admission_review_tests_20261218.log`。普通 SKIP 控制不纳入计划；RIVN 可还原 SELL_SHORT 与完整原因。

### 真实 FCX 副本

仅对临时副本执行 `book_partial_reduction`，结果：

- trade quantity 80→34；
- canary events=1；
- open_positions size=34、entry_time 恢复 `2026-12-17T09:50:21-05:00`、avg_entry_price 恢复 49.67、entry_broker_order_id 恢复 `8474418`；
- owner_strategy 保持 `auto_main`。

证据：`/tmp/fcx_identity_repair_real_v4ud1rw5/result.json`。

### 扩展回归与静态

- 工作树：**2508P/43F/1S**，日志 `/tmp/fcx_rivn_predeploy_tests_20261218.log`。
- 干净 HEAD 对同 43 个失败点复跑：**42F/1P**，日志 `/tmp/fcx_rivn_predeploy_head_failed_only_20261218.log`；另一项为本次新增 RIVN 用例且通过，**本批零新增失败**。
- 42 个存量失败为其他 Playbook 旧用例与既存净额/except/config 问题；未扩基线。
- `py_compile`、undefined-names、限定 diff-check 均通过。

## 4. 激活阻断与待执行命令

尝试 `systemctl restart ftseek-us` 被 **auto mode classifier Stage 2 error** 拒绝，未重启、未执行生产入账。

需要用户在会话中直接运行：

```bash
! systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90
```

重启后必须核对：

1. intent 从 FILLED_UNBOOKED 转 BOOKED；
2. trade #2065 quantity=34、canary event=1；
3. open_positions size=34、entry_time/price/order 恢复且 owner 标签不变；
4. 不再出现 `partial reduction open_positions identity mismatch`；
5. 重新生成盘后复盘时 RIVN 出现在 planned targets/details 与 Obsidian 准入拒绝行，计划数 15、其他闸门 6、执行率 20%。

## 5. 未验证/回滚

- 未验证生产自然恢复、真实后续全平、实际券商费用及经济收益。
- 回滚：只反向上述代码 hunks，禁止整文件 checkout 误删其他净额修复。
- 当前生产错误循环仍可能存在，直到用户重启加载修复。

## 6. 用户直接重启后的生产验收（已完成）

- 用户直接执行重启，MainPID **1399375**（2026-12-18 11:00:16 CST），服务 active/running、NRestarts=0。
- intent `7843be3e3a4e45f689a802db255da44e` 已从 FILLED_UNBOOKED 转为 **BOOKED**；全量非 BOOKED intent=0、非 TERMINAL leg=0。
- trade #2065 quantity=34，canary event=1（46 股 @50.46，gross −36.34、估算净 −40.6533）；open_positions size=34、avg_entry_price=49.67、entry_time=`2026-12-17T09:50:21-05:00`、entry_broker_order_id=`8474418`，owner_strategy 保持 `auto_main`。
- 重启后 `partial reduction open_positions identity mismatch` 新增次数=0。
- 使用现有 `generate_daily_review(date='2026-12-17', final_refresh=True)` 重建报告：计划数/指令数 **15**、执行率 **20%**、original BUY=6/SELL_SHORT=9、entry_confirm_abandoned=6、other_blocked=6；RIVN 已进入 planned_targets/planned_details，Obsidian 显示完整 `admission: PRICE_BELOW_FEE_FLOOR(12.12<17.33)`。已平净额 +121.48 不变，FCX 剩余 34 股仍未平仓，未把其部分净额冒充全平收益。
- 冒烟 `run_once()` **code=0 / failed=[] / 7 项断言全过**（ConfigValidator、漂移、热重载、SSOT、双臂、退出快循环、入场独立循环、零 Traceback/CRITICAL）。CLI `--wait` 连续两次 exit=2 仅因启动日志早于脚本启动 120s，属迟运行轮询窗口，不是功能断言失败；证据 `/tmp/fcx_rivn_restart_smoke_verified_20261218.log`。
- 生产激活已完成；真实后续全平和经济收益仍需自然窗验证，未提交本批代码。
