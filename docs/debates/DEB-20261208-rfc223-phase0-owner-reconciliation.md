# DEB-20261208 · RFC-223 Phase 0 一次性对账与 owner 契约

> **状态**：Phase 0 已执行完毕（RFC-223 §3 明示「本 RFC 允许的下一步」）；**零生产变更**（未改 .py/config/crontab/阈值，未重启，未下单）。Phase 1 生产实施仍须另批。
> **授权链**：RFC-223（2026-12-04 设计方向批准）＋现役队列 RFC-223 行（下一机械点=一次性对账+owner契约）＋DEB-20261208-latest-trading-chain-profitability-audit §5 P0（「下一步只能按 RFC-223 做 owner-aware Phase 0/契约」）。
> **方法**：一次性只读回放既有 DB/日志/代码，不新增常驻 cron、不新增脚本消费方。

## 1. 现行风险语义账本（同一 SIM 账户，多把尺子）

| 尺子 | 阈值（现产配置） | 量纲 | 计量集合 | 触发动作 | 停新仓？ |
|---|---|---|---|---|---|
| 组合 FLAT_ALL（`risk.portfolio.stop_drawdown_pct`，unified_config.yaml:2348） | **3%** | 峰值回撤 | `max(managed, broker)`；managed=legacy 非 Playbook 仓（R-7c 源头剔除），broker=capital_safety equity/peak | 平 managed 仓＋CRITICAL；managed 空时每状态段告警一次 | **否**（全仓无入场消费方，仅 heartbeat 计数） |
| 组合 REDUCE_50 / WARN（:2346-2347） | 2.5% / 2% | 峰值回撤 | **仅 managed**（Playbook 盲区） | 减半/告警 | 否 |
| ACB SIM（`risk.account.sim.max_peak_drawdown`，:2220） | **5%** | 峰值回撤 | equity（含 Playbook 市值） | HALT/LIQUIDATE **仅拒新仓**（2026-08-28 声明纠偏，从未接线强平） | **是**（SIM 入场路径唯一停新权威） |
| ACB 日亏档（`risk.account.max_daily_drawdown`，:2218） | 3%（另 1%/2% 档） | **日已实现** | 日盈亏 | 拒新仓 | 是 |
| ACB REAL（live_threshold 默认） | 3% | 峰值回撤 | REAL equity | 拒新仓 | 仅在 LIVE 执行尝试时评估（playbook_service.py:1228）；LIVE 自动交易当前关闭 ⇒ **无周期性 REAL 风险计量** |
| capital_safety 水位 | equity/peak 比值 | 峰值 | 账户净值 | 风险系数/预算乘数 | 间接 |
| drawdown_state.db（legacy 日回撤表） | 3% 日 | 日 | baseline=100000 | block_reason | **陈旧**：最后更新 2026-09-09，只报不删（六面规矩） |

**结论**：回撤 4.5% 时，FLAT_ALL=触发、ACB=账户正常、Playbook 继续开新仓——三把尺子三个答案，且各自都「按自己的规则正确」。这是语义分裂，不是任何一侧的 bug。

## 2. 活体事件回放（12-04 → 12-08，持续中）

SIM 峰值 equity=$99,999；12-04 周五半导体大跌后 equity 跌至 ~$95.4k，峰值回撤 4.5%±，**持续高于 FLAT_ALL 3% 线、低于 ACB SIM 5% 线**。

| 时刻（CST） | 事件 | 凭据 |
|---|---|---|
| 12-04 23:37:43 | 首次「FLAT_ALL 触发但 managed 持仓为空」状态段告警 | logs/ftseek_us.log-20261205.gz |
| 12-07 22:47:16 | ACB「账户正常: 回撤=4.54%」equity=95462/peak=99999 | logs/ftseek_us.log-20261208:1132 |
| 12-07 22:48:26 | FLAT_ALL 空 managed 告警（NEM 为 Playbook 仓，R-7c 剔除） | 同上:1268 |
| 12-07 22:52:52 | Playbook exit_engine NEM SL_BREAKEVEN 净保本限价平仓 @113.5493 | 同上:1498 |
| 12-07 22:53:30-31 | NEM 成交入账 毛+$19.80/费$4.27/净+$15.53，推送 | 同上:1510-1514 |
| 12-07 22:53:42 | **FLAT_ALL 触发 drawdown=4.56%，目标=[US.NEM@113.42×33]**——NEM 已被 Playbook 平仓 ~50s，但 PositionStore 内存墓碑未清；Playbook 未平 SSOT 已除名 ⇒ R-7c 不再剔除 ⇒ 进入 managed 集 | 同上:1515-1516 |
| 12-07 22:53:43 | **broker-zero 防重兜底**：「broker 端已无持仓…跳过下单」，无重复卖单；但留下 `PORTFOLIO_DRAWDOWN_HARD_STOP` 退出执行遥测行（日志双归因） | 同上:1519-1525 |
| 12-07 22:53:55 | Sync「Ghost position: NEM (DB only, closing)」→ Futu:2/主线内存:0/playbook自管:2 一致性✓ | 同上:1529-1530 |
| 12-07 23:12:50 | **GOOG 新开仓 13 股**，同秒 ACB「账户正常: 回撤=4.50%」——FLAT_ALL 状态段内 Playbook 照常开新仓 | 同上:2337-2348 |
| 12-08 08:15 | 重启后资本状态加载：净值 $95,477/peak $99,999/回撤 −4.5%，状态段持续 | logs/ftseek_us.log |

**账本对账**：NEM 仅 1 行出场记录（ftseek_us.db trade_records id=1998，PLAYBOOK_SIM，SL_BREAKEVEN，+19.80，exit 09:53:30 ET）——Playbook 归因未被 legacy 遥测覆写，无重复订单。当前 Sync：Futu:3/主线内存:0/playbook自管:3 一致性✓（12-08 08:15:14）。

## 3. Owner 判定矩阵

**判定 SSOT**（与 `load_playbook_open_symbols` 逐字同口径）：`trade_records.source_type ∈ {PLAYBOOK_SIM, PLAYBOOK_LIVE}` ∧ `decision_id` 非空 ∧ 未平 ∧ closed-twin 排除。**`owner_strategy` 字符串不是权威**——反例：ASML `owner_strategy='extended_hours_entry'` 但 SSOT 属 Playbook（decision_id=EXT-2026-12-03-US.ASML-afterhours）。

### 3.1 当前持仓逐仓

| 持仓 | 账本/owner | managed 风险视图 | 账户风险视图 | 退出宿主 | 备注 |
|---|---|---|---|---|---|
| AMZN SIM LONG 21 @264.15 | PLAYBOOK_SIM（DA-20261202…），owner_strategy=playbook_sim | ✗（R-7c） | ✓（broker equity 含其市值） | Playbook exit_engine | SL 250.86 |
| ASML SIM LONG 1 @1373.55 | PLAYBOOK_SIM（EXT-…-afterhours），owner_strategy=extended_hours_entry（标签分歧） | ✗ | ✓ | Playbook | SL 1304.87 |
| GOOG SIM LONG 13 @285.61 | PLAYBOOK_SIM（DA-20261207…） | ✗ | ✓ | Playbook | FLAT_ALL 状态段内开出（§2） |
| **MU REAL LONG 10 @958.5（手动）** | live_position_snapshots 12-07（cur 704.5 已滞后）；LIVE open_positions size=0 壳 | ✗ | **✗ 无主动计量**：LIVE capital_state 最后更新 **2026-10-12**（−8.91% yellow）；REAL ACB 仅在 LIVE 执行尝试时评估 | **用户手动** | 系统不接管；夜盘观察池已覆盖（12-08 修复） |
| HK.00100 MINIMAX-W REAL 300股（手动，同 REAL 账户） | live_position_snapshots 12-07：cost 283.253/cur 173.8/pl −32,836 HKD（−38.64%） | ✗ | ✗（同上陈旧） | 用户手动 | 港股/HKD，US 风控计量范围外；owner-aware 账户视图不得静默丢弃，列此备查 |

### 3.2 五类 owner 判定规则（契约）

| 类 | 判定 | 风险计量 | 平仓路由 |
|---|---|---|---|
| 已同步 Playbook | SSOT 命中（§3 口径） | **应计入**账户/组合计量（现状：仅 broker equity 间接计入，managed 视图剔除） | 仅 Playbook exit_engine；legacy 全路径零调用（R-7a/b/c/d 护栏，18 测试绿） |
| 新入场 pending | 委托已受理未成交（SUBMITTED/UNCONFIRMED），PositionSync 未入库 | 不得当作 legacy managed | 不得误路由（NVDA 12-03 时序边缘类；护栏本体在，仅复发触发） |
| 补录孤儿 | PositionSync 补录（如 NEM id=1998 先补录后接管） | 补录即归 Playbook（当日委托匹配） | Playbook |
| 手动仓（REAL/MANUAL） | 券商直查/快照非零 ∧ 无当日委托匹配 | 账户级应可见（现状 REAL 侧陈旧）；**不自动动作** | 用户手动；系统只报新鲜度 |
| legacy 仓 | is_strategy_managed ∧ ¬is_protected ∧ 非 Playbook | managed 视图 | legacy 退出链 |
| **刚平墓碑（新增类）** | Playbook 已平 ∧ PositionStore 内存未清（NEM ~50s 窗） | 不应重新进入 managed 集 | broker-zero 兜底已防重复单；**契约需补内存层 closed-twin 宽限**，遥测不得双归因 |

## 4. 缺口清单（Phase 1 输入，本批全部不实施）

- **G1** Playbook 仓缺席 managed 计量：REDUCE_50/WARN 对 Playbook 全盲；FLAT_ALL 仅靠 broker override 间接覆盖（RFC 目标语义 #2 未满足）。
- **G2** FLAT_ALL 触发不停新仓：无入场消费方；GOOG 活体反例（RFC 目标 #3「停所有新仓」未满足）。
- **G3** SIM ACB 5% vs FLAT_ALL 3% 分裂持续 3 天（12-04 起）；SIM 5%→3% 是 RFC 目标 #1，属独立配置变量（RFC 目标 #5：峰值 3% 与日亏 3% 不得合并字段）。
- **G4** REAL 手动仓无主动风险视图：LIVE capital_state 陈旧近 2 月；REAL ACB 无周期性评估。MU/HK.00100 浮亏仅快照可见。契约=新鲜度告警＋用户自决，**不授予自动动作**。
- **G5** 墓碑滞后窗：刚平 Playbook 仓短暂重入 managed 集（NEM 50s）；broker-zero 防住订单，但遥测双归因＋若 broker 状态滞后存在误路由理论窗。
- **G6** drawdown_state.db legacy 日回撤表陈旧（9-09 起）：日/峰值量纲分列的活教材；只报不删（六面零引用审计前不动）。

## 5. 契约测试矩阵（RFC §3 四案）

| 案 | 现状覆盖 | 状态 |
|---|---|---|
| T1 3% 账户峰值触发 → 停**所有**新仓（含 Playbook） | 无（G2） | Phase 1 新增；目标语义未实施，**不预写红测试**（红基线纪律） |
| T2 Playbook 计入风险 ∧ legacy 全平路径零 Playbook 平仓调用 | **保护半已绿**：tests/risk/test_r7_playbook_exclusivity.py（R-7a/b/c/d＋ledger 不变量）＋tests/test_flat_all_short_close_side.py | 计量半（G1）Phase 1 新增 |
| T3 owner 未知 fail-close | TestR7aGuardFailClose / TestR7bCloseGuardFailClose（含 fail_mode=open 回滚案） | **已覆盖** |
| T4 NVDA 新仓 pending 窗不误路由 | 部分（R-7c 剔除＋broker-zero）；墓碑宽限契约（G5）Phase 1 新增 | 部分覆盖 |

复跑凭据：`PYTHONPATH=. ./venv/bin/python -u -m pytest tests/risk/test_r7_playbook_exclusivity.py tests/test_flat_all_short_close_side.py -q -p no:cacheprovider` → **18 passed**（2026-12-08 11:1x CST）。

## 6. Phase 1 建议（另批；一次一变量；影子先行）

1. **停新仓接线**（G2，最小行为变量）：账户峰值 ≥3% → 停所有新仓含 Playbook entry loop（复用 ACB 拒新接线，不新增全平权限）。
2. **SIM 5%→3%**（G3，独立配置变量，与 1 分开批）：`risk.account.sim.max_peak_drawdown` 0.05→0.03；回滚=改回 0.05＋重启冒烟。
3. **计量/执行分离**（G1）：Playbook 计入组合回撤计量，但执行仍 R-7c 剔除（计量≠平仓权）。
4. **墓碑宽限**（G5）：内存层 closed-twin 宽限＋遥测单归因。
5. **REAL 手动新鲜度契约**（G4）：快照/capital_state 超龄告警，用户自决，不自动动作。

每项独立批准＋预注册＋回滚；**自动全平权限不在 RFC-223 批准内，不得类推**；重启只走 `systemctl restart ftseek-us`＋冒烟＋重启前核。

> **2026-12-08 范围修订（用户裁决）**：项1（停新仓接线）与项2（SIM 5%→3%）**对 SIM 不批**——用户明示「不想停止 Playbook SIM 新仓，数据还是需要积累」。现状即新仓继续（FLAT_ALL 无入场消费方＋ACB SIM 5% 未触发），执行该决策零代码变更。项3/4/5（计量/保护面，不停新仓）仍属另批候选。既有 ACB SIM 5% 护栏不动（当前 dd≈4.5%，破 5% 仍按现行规则停新；放宽须另批）。见 `DEB-20261208-catalyst-to-decision-feasibility-and-playbook-event-shadow.md` §1 与 handoff 当日条目。

## 7. 凭据 / 验证 / 未验证

- **凭据**：本 DEB＋handoff 当日条目＋队列 RFC-223 行同步。只读面：config/unified_config.yaml:2192-2351、app/risk/position_exit_monitor.py:599-893、app/risk/account_circuit_breaker.py、app/pipeline/order_executor.py:4674-4710、app/playbook/pipeline.py:2652-2697、app/playbook/playbook_service.py:395-412/1223-1230、logs/ftseek_us.log-20261205.gz/-20261208/ftseek_us.log、data/ftseek_us.db（trade_records/open_positions）、data/ftseek_us_live.db（capital_state/live_position_snapshots/open_positions）、data/drawdown_state.db。
- **验证**：§2 时间线逐行行号可复核；NEM 单行 id=1998 可复跑；18 passed 见 §5；当前 Sync 一致性✓（12-08 08:15:14）。
- **未验证**：PositionStore 内存态未直接探针（以 Sync 日志「主线内存:0」为间接凭据）；墓碑窗精确时长未测（NEM 样本 ~50s 为日志推算）；REAL 账户当前真实 equity 未券商直查（本批不做 REAL 查询，快照 12-07 为最新凭据）；HK.00100 仅快照备查未深查。**零 .py/config/crontab 改动、未重启、未下单、未触碰任何持仓。**

**最后更新：2026-12-08。**
