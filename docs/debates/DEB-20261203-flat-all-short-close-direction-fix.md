# DEB-20261203 · FLAT_ALL/冲突平仓 SHORT 方向 bug 修复（BUY_BACK→BUY）

> **性质**：明确存在的生产 bug 修复（用户裁「修复明确存在的异常」）。限界=平仓方向正确性；**不改** FLAT_ALL 组合止损口径/阈值（语义冲突另列，见 §4）。
> **触发实证**：2026-12-03 09:51 ET，组合止损 FLAT_ALL 在账户回撤 3.10% 触发全平，NVDA SHORT 平仓被富途拒「下单方向仅支持 BUY 和 SELL」。

## 1. 根因

平空（SHORT）路径 `trd_side="BUY_BACK"` → `broker_adapter` 映射 `TrdSide.BUY_BACK`，而**富途下单只接受 BUY/SELL**（DEB-20260923 §4.3：开空=SELL、平空=BUY；SELL_SHORT/BUY_BACK 只在查询/回报侧出现）。正常工作路径 `broker_adapter.py:738` 平空用 `TrdSide.BUY`，本批 4 处 legacy/conflict 平仓路径误用 BUY_BACK。

**注意**：`_close_position` 本就有 playbook 护栏（`is_playbook_open_position`，:4684，R-7b/R-7c 纵深防御），playbook 仓由 `dual_broker` 自管不经此 legacy 路径——本修复**不移除/不削弱**该护栏。

## 2. 修复（4 处平空路径 `BUY_BACK`→`BUY`）

- `app/pipeline/order_executor.py:1065`（`_close_short_for_long` 平空转多）
- `app/pipeline/order_executor.py:4895 / :5138`（通用平仓 `SELL if LONG else BUY`）
- `app/pipeline/position_monitor.py:216`（position monitor 平仓）

对齐 `broker_adapter` 正常工作路径。SELL_SHORT 那 3 处是 legacy 入场侧（正常入场走 DualBroker 用 SELL），不在本次平仓 bug 范围，未动。

## 3. 验证

- 新契约测试 `tests/test_flat_all_short_close_side.py` **4 passed**（平空路径无 BUY_BACK／平多 SELL 平空 BUY／broker_adapter BUY/SELL 映射／playbook 护栏仍在）。
- 平仓回归面 114 passed / 9 failed——**9 红全存量夹具债**（先前干净基线已证：deferred:True / did 静态源文本断言，与本改动无关）。
- `py_compile` OK。受控重启（exit_ledger 在途 0、持仓 intact、git status app 仅本批 2 文件）→ MainPID 845914→**914712**，冒烟 **8/8 exit=0**。
- 重启后**无 FLAT_ALL 误触发、无平仓失败**；持仓由 playbook 引擎正常管理，今日已平多笔均走正常出场规则（SNOW/COIN/ARM 锁盈、NVDA/META/HOOD 保本、MRNA 初始止损），非 FLAT_ALL 误平。

## 4. 明确不改 / 待裁（一次一变量 + 既有挂账）

- **FLAT_ALL 语义冲突**（3% 阈值 vs AccountCircuitBreaker 5%、账户级 vs managed 回撤口径、playbook 仓是否纳入）：handoff 12-02 已挂「须先统一口径，不可直接接 Playbook 全平」。**本批不改该口径**——它是设计裁决不是明确 bug，须另立 DEB + 你裁。
- **NVDA 新仓识别时序边缘**：NVDA 平仓请求曾到达 broker 说明 `is_playbook_open_position` 对刚入场新仓可能存在识别时序边缘（position_sync pending 窗口）。护栏本体存在，此边缘属独立观察项，本批未改。
- 全仓 585 pytest 未跑（本批平仓面+新测试已跑）。未 commit/push 待授权。

## 5. 回滚

`git revert` 本 commit → 4 处恢复 BUY_BACK（但那是 bug，回滚=恢复 bug）+ 重启冒烟。护栏未动、无数据迁移。
