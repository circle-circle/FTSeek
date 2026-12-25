# RFC-231 · 紧急全平的启用路径 (SIM/REAL) + DualBroker 交易连接自愈

## 状态

- [ ] 提案 — 未实现，未配置任何令牌，未改交易逻辑
- [ ] 待用户裁决 (§5)
- 回滚: 若实现，`git revert <本提交>`（无 DB 迁移，无配置变更；如配了 token 需同步删）

## 一句话

2026-12-25 复核确认两处**风控通道缺口**：Dashboard 紧急全平端点当前**恒 503**
（未配 `EMERGENCY_CONFIRM_TOKEN` + 目标环境硬编码 `REAL`，SIM 部署下即使配令牌也过不了），
以及 `DualBrokerAdapter` 交易连接**一次性建连、断线不自愈**（行情侧有 watchdog，交易侧没有）。
本 RFC 只定义启用/修复方案与验收门，**不含实现**；不碰任何方向、门槛、仓位、退出判据。

## 1. 病灶 1：紧急全平恒 503

| 项 | 实测（2026-12-25 只读核查） |
|---|---|
| 令牌 | `.env.us` 中 `EMERGENCY_CONFIRM_TOKEN` 出现 0 次 → `app/web_dashboard/routes/risk.py:493-497` 每次返回 `CONFIG_ERROR 503` |
| 目标环境 | `risk.py:18` `_EMERGENCY_TARGET_ENV = "REAL"`；`risk.py:495-505` 要求持仓快照 `authoritative ∧ trd_env == "REAL"` |
| 当前部署 | `ALLOW_REAL_TRADING=false` → `data_service.py:242` 快照 `trd_env = TrdEnv.SIMULATE` → 即使配了令牌仍 503 `POSITIONS_NOT_AUTHORITATIVE` |
| 已知前置缺陷 | `DEB-20261216 §A`：`order/executor.py:560–648,707–725,870–874` 把 `submitted` 当 `success`，部分成交可误报 `closed=1`；原文明确「启用令牌前必须修」「不得为了验收而擅自配置令牌」 |

结论：端点当前是**硬禁用**状态，不是可用的紧急出口。

## 2. 病灶 2：DualBroker 断线不自愈

| 项 | 实测 |
|---|---|
| 建连 | `app/execution/dual_broker.py:60-113` `connect()` 由 `get_dual_broker()` 单例懒构造时调用一次；成功后 `self._connected = True`（:110） |
| 重连 | 全文件无 re-connect / watchdog / 失败后 `_connected=False` 的调用路径（仅 `disconnect()` :800-810 置 False） |
| 健康检查 | `is_healthy()`（:787-799）存在，但调用方只有 `app/pipeline/signal_pipeline.py:245`（且非 DualBroker 交易 ctx） |
| 行情侧对照 | `app/data/futu_lv3_provider.py:659-686` 有 30s watchdog + `force_reconnect()`，交易侧无对应机制 |
| 断线后果 | 交易 ctx 失效后 `_ctx_and_acc()` 抛错 → `submit_order` fail-close（`:372-373`）返回失败；只能等进程重启（systemd Restart=always）恢复，盘中无人值守时有窗口期 |

## 3. 提议（最小改动，待批准）

### R1 紧急全平启用路径

1. 目标环境参数化：`_EMERGENCY_TARGET_ENV` 由配置/`is_live` 派生（或请求体显式 `target_env`，仅允许当前部署所在 env，缺省保持 REAL）；
   SIM 部署下允许 `trd_env == "SIMULATE"` 的权威快照。
2. **前置**：先修 `DEB-20261216 §A` 的「部分成交误报 closed」链路，并补对应单测。
3. 令牌：仅在用户书面批准后，在 `.env.us` 配置 `EMERGENCY_CONFIRM_TOKEN=<随机串>` 并重启生效；
   验收时调用 1 次真实 HTTP，核对回执 `verification_status` / `remaining_positions`。
4. 不改：`confirm=CONFIRM` 二次确认、Kill Switch 先落的 R-9 语义、Playbook 仓默认跳过。

### R2 DualBroker 交易连接自愈

1. `DualBrokerAdapter` 增加健康 watchdog（30s 周期，调 `is_healthy`）→ 不健康则 `disconnect()+connect()`，指数退避（2→60s），状态变化写日志/审计。
2. `submit_order` / `close_position` 遇到 ctx 异常时，**最多重试 1 次**（先重建连接）；重试仍失败则 fail-close 返回失败，不做盲目重复下单（依赖现有 `client_order_id` 幂等）。
3. 全失败时：拒新仓（已有 fail-close 语义），平仓/止损路径记录 CRITICAL 并尝试行情侧兜底。
4. 验收：在测试环境关闭 OpenD 端口/杀 OpenD 进程 → 观察 60s 内自动重连并成功健康查询；随后重启 OpenD 并验证一笔 SIM 下单成功；单测覆盖「ctx 失效→重连→重试 1 次」与「重连失败→fail-close 不重复下单」。

## 4. 验证（若实现）

- 单测：紧急全平 SIM/REAL 分支、非权威快照 503、部分成交误报修复；DualBroker watchdog/重试/fail-close。
- 回归：`tests/execution/test_broker_boundary_safety.py`、`tests/risk/test_sim_entry_budget.py`、`tests/test_startup_smoke_check.py`、相关 dashboard 路由测试。
- 实机：SIM 账户真实调用紧急全平 1 次（需用户在场/批准），核对回执与券商持仓；交易连接断线演练 1 次。
- 不验证/不做承诺：真实 REAL 账户全平（需另行验收）；不改变收费/滑点/门槛/仓位。

## 5. 待用户裁决

1. 是否修 `DEB-20261216 §A` 部分成交误报链路？（R1 前置）
2. 是否为当前 SIM 部署配置 `EMERGENCY_CONFIRM_TOKEN` 并开放 Dashboard 紧急全平？（DEB-20261216 明文禁止擅自配置）
3. 是否接受 DualBroker 自动重连 + 失败重试 1 次的语义？（“重试”可能重复下单，依赖幂等 ID）
