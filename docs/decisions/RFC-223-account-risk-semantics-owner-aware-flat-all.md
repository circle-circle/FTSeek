# RFC-223 · 账户级组合风控语义与 owner-aware FLAT_ALL

> **状态**：设计方向已于 2026-12-04 获用户批准（现役队列 B「两项按推荐」）；**本 RFC 只钉设计和验收契约，不授权直接改生产**。
> **范围**：FLAT_ALL / AccountCircuitBreaker / Playbook 持仓归属。非策略 alpha 实验，不接实盘、不放大仓位。
> **出处**：`DEB-20261203-flat-all-short-close-direction-fix` §4；`DEB-20261204-overnight-active-hedge-and-risk-layer` Part B。

## 1. 已核实现状

- `risk.portfolio.stop_drawdown_pct=0.03`：FLAT_ALL 使用 `max(managed_drawdown, broker_account_peak_drawdown)`；账户级峰值回撤到 3% 即触发。
- `risk.account.sim.max_peak_drawdown=0.05`：SIM ACB 峰值线为 5%；LIVE 默认 3%。ACB 另有日已实现亏损 1%/2%/3% 档。
- ACB 的 `LIQUIDATE` 历史实际只拒新仓，并未接线强制全平；FLAT_ALL 才是旧全平动作源。
- Playbook 仓原则上由 `dual_broker` 自管；legacy `_close_position` 有 owner 护栏，但 12-03 NVDA 事件提示新仓识别存在时序边缘。
- 因而「3% vs 5%」还混有峰值回撤与日亏损两种量纲；不能只做数字替换。

## 2. 已批准的目标语义

1. **账户级、峰值回撤、SIM/LIVE 同为 3%**：SIM 5%→3% 是未来实施目标，用于 sim/live 一致；本 RFC 当前不改配置。
2. **Playbook 仓纳入账户风险计量与停新仓**：不得因其自管退出而从账户风险视图消失。
3. **3% 触发后的确定动作**：停所有新仓 + 高优告警 + 保留持仓/口径快照。
4. **legacy FLAT_ALL 不得直接全平 Playbook 仓**：自动全平若未来需要，必须经过 owner-aware 路由到各持仓的合法退出宿主；该权限不在本次批准内。
5. managed 2.5% `REDUCE_50` 与 ACB 日已实现 1%/2%/3% 档暂保留为独立语义；不得把峰值 3% 与日亏 3% 合并成一个字段。

## 3. 实施分期

### Phase 0 · 一次性对账与契约（本 RFC 允许的下一步）

- 用既有 DB/日志做一次性回放，不新增常驻 cron：同一事件同时列 account/managed、daily/peak、Playbook/manual/legacy 持仓归属和实际动作。
- 形成 owner 判定矩阵：已同步 Playbook、新入场 pending、补录孤儿、手动仓、legacy 仓。
- 契约测试先覆盖：3% 账户峰值触发停新仓；Playbook 仓计入风险但不进 legacy 全平；owner 未知 fail-close；NVDA 新仓 pending 窗不误路由。

### Phase 1 · 生产实施另批

- 提交精确代码/配置 diff、测试与回滚后才可改 `risk.account.sim.max_peak_drawdown` 或执行路由。
- 任何自动全平能力须另一次明确用户授权，不能从本 RFC 的「停新仓」类推。
- 重启只走 `systemctl restart ftseek-us` + 启动冒烟；重启前核在途出场和 app/scripts WIP。

## 4. 验收与回滚

- 四锁不变；`ALLOW_REAL_TRADING=false` 不变。
- 测试必须证明：停新仓覆盖 Playbook；legacy 路径零 Playbook 平仓调用；owner 未知不猜测接管；账户/管理口径与日/峰值口径均分列。
- 回滚目标=恢复改动前阈值/路由 + 重启冒烟；不得恢复 12-03 已修的 SHORT 平空 BUY 方向 bug。

## 5. 当前状态

仅设计方向批准。尚未改阈值、配置、执行代码或持仓；未重启。下一步是 Phase 0 一次性对账和测试契约，不宣称组合风控已统一。

## 6. 2026-12-08 范围修订（用户裁决）

- Phase 0 已完成：对账＋owner 矩阵＋契约矩阵落档 `docs/debates/DEB-20261208-rfc223-phase0-owner-reconciliation.md`（18 passed；语义分裂活体确证）。
- **用户 12-08 裁：SIM 新仓不停，数据积累优先** ⇒ Phase 1 菜单项1（停新仓接线）与项2（SIM 5%→3%）**对 SIM 不批**；§4 验收中「停新仓覆盖 Playbook」不再构成 SIM 侧目标（LIVE 侧若未来实施仍须另批）。项3（计量/执行分离）/项4（墓碑宽限）/项5（REAL 新鲜度）仍候选。
- 既有 `risk.account.sim.max_peak_drawdown=0.05` 不动；抬高/删除＝风险放宽须另行显式批准。自动全平仍不授权。
- 详见 `docs/debates/DEB-20261208-catalyst-to-decision-feasibility-and-playbook-event-shadow.md` §1。
