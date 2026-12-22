# DEB-20261221 · X1 共享预算、RFC-220 隔离与架构建议复核

> 状态：**只读复核完成；2 个首单前必修缺口成立；未修改生产代码/配置/cron/DB，未重启/提交/发布**
> 对象：用户粘贴的另一 Agent 架构与策略建议，以及当前 `2605518a1` 实现。

## 1. 总体判断

架构方向大体合理：保留 Playbook/DualBroker/持久退出/对账，区分实时内核、策略决策与离线研究；不关闭 scan_loop、不恢复旧信号下单、不全局收紧止损、不直接上线 EXT 早退时钟、按经济净期望而非胜率评价。以上与当前证据一致。

但不能把报告中的全部 P0/P1 当作已完成。当前有两项必须在首笔 X1 成交前修复的隔离缺口。DA/EXT 基线不应因本次复核停开；需要约束的是 X1 增量臂。

## 2. P0-A：DA 与 X1 共享预算竞争属实

- `app/playbook/pipeline_parts/execution_flow.py:106-118` 的 DA 当日名义额、开仓数与未平仓数按 `source_type IN ('PLAYBOOK_SIM','PLAYBOOK_LIVE')` 全量统计，未排除 X1。X1 真实成交后 `trade_records.source_type='PLAYBOOK_SIM'`，会被 DA 日帽/80%名义帽计入。
- `app/risk/sim_entry_budget.py:204-230` 的本地真值同样读取全部未平仓、positions、booked 和未决指令；`sim_entry_account_guard` 还是 DA/EXT 共用的非阻塞账户锁。X1 在途订单既可能影响 DA 配额，也可能使 DA 得到 account_busy。
- 因此“X1 只增加独立机会、绝不挤占 DA”目前不成立。此前验证的是**EXT 基线**不被 X1 挤占，并没有证明 DA 不被挤占。

修复验收必须分开两种口径：

1. DA 基线分配：X1 不得使 DA 的既有日开仓数/名义额度减少，基线优先于 X1；
2. 全局账户安全：X1 仍须计入总敞口/全局风险，不得借“排除 X1”绕过总风险帽或账户锁。

需要合成反例证明：DA 已达原额度时 X1 不挤占，X1 超额时被拒；全局安全额度不足时 X1 同样被拒；账户锁冲突时基线优先。未通过前，不应让 X1 自然成交。

## 3. P0-B：RFC-220 原判据尚未排除 X1

`scripts/settle_ext_revival_forward.py:208-228` 按 EXT 前缀、premarket 和 gate_mode 归臂，未读取 `experiment_arm`。X1 与原 research_momentum 共用 gate_mode，因此首笔 X1 成交后会进入原 research cohort、combined_n 和净 bps，污染 RFC-220 预注册判据。

当前 X1 成交/在仓均为 0，故这是**尚未触发的缺口**，不是已发生的数据污染。`sim_expansion_report.py` 的独立 X1 侧车并不能阻止原结算器混入。

必修验收：用同一笔 research baseline 与一笔 X1 合成交易复跑，原 RFC-220 的 n/净 bps 必须逐字不变，X1 只进入独立侧车；再验证 strict/research/X1/未成交候选分栏。

## 4. 已覆盖与未覆盖的 X1 身份问题

- 已覆盖：基线 EXT 日配额与在仓排除 X1、X1 独立日增 2/额外在仓 2、原始订单快照恢复 arm、attempt 去重、基线有界锁、非 SIM fail-close。独立复审无剩余阻断。
- 未覆盖：上述 DA 共享预算与 RFC-220 判据过滤。不得用前一轮“X1 全部隔离完成”的表述概括这些面。

## 5. RFC-158：目前没有假 PASS，但经济判分必须先修

当前 `data/shadow/entry_confirm_forward_latest.json`（generated 2026-12-19T06:37+08）：

- verdict=`INSUFFICIENT`，coverage_ok=false；
- treatment assigned/resolved=274/242，coverage=0.8832；
- holdout=80/67，coverage=0.8375；
- paired days=25，resolved 样本数已够，但双覆盖均低于 95%。

所以报告的“判分口径风险”成立，但当前不是错误 PASS。treatment 每 resolved assignment 净额 −$7.4694，holdout +$0.1388，净增 −$7.6082；在覆盖率未修复前不得升级为 PASS 或据此改生产门。毛/净混用历史问题须继续保持未知不补 0。

## 6. 容量收益数字复核

独立调用当前 `fee_model.estimate_round_trip(33,150,150,'LONG')`：单往返 $4.2902，16 笔 $68.6432；名义 $79,200。目标净收益对应毛 bps 全部吻合：

| 目标 | 复算 bps |
|---|---:|
| 持平 | 8.6671 |
| $50 | 14.9802 |
| $100 | 21.2933 |
| $200 | 33.9196 |
| $500 | 71.7984 |
| $1,000 | 134.9297 |

DA 当前 `max_position_pct=0.06`、日名义 80%、最多 16、单轮 3 的配置存在，示例算术正确。但该例每笔 $4,950 未用满 6% 单票帽，且未计冲击/借券/模型费用/供给不足，不能作为真实容量证明。

“历史整体毛收益 −1.41bps”在粘贴报告中没有 cohort、时间窗、费用与来源定义，不能当作当前策略结论；发布前必须补原始产物或删除该句。

## 7. 工程与策略建议的证据分级

- **已独立验证**：`2605518a1` 为当前 HEAD/origin/main；2,349 个 tracked Python 文件逐个内存编译 0 失败、2 条 SyntaxWarning（`shadow_registry.py` 的 invalid escape、`tests/review/test_bundle_cli.py` 的 literal is）。
- **方向合理但仍需 A/B**：三工作面拆分、统一快照、UE 边际收益、无 LLM 简单策略对照、主分析师 SKIP 免挑战者、研究支路退役、历史额度调度。它们是候选项，不是已证明收益。
- **与最新证据一致**：不上线 EXT 早退时钟；不全局调紧止损；DA 先入场质量；保留 trail 右尾；不更换语言/整体微服务化/自动实盘。
- **报告环境限制**：另一 Agent 明示无完整生产 DB/日志/pytest，因此其“反例验证”不能替代本仓当前生产数据库与自然 tick 证据。

## 8. KBase 发布建议

**不建议按原文直接发布。**先在仓内完成 P0-A/P0-B 并复测，再发布修订版：标清已验证事实/历史回放/待验证建议，附 commit、复现命令、产物哈希、覆盖与未验证边界，剔除或补证 −1.41bps，不包含任何密钥、券商账号、内部地址或生产敏感数据。未经用户另行明确批准，不向外部 KBase 发布任何内容。

## 9. 本轮动作

只读代码/SQL/配置/产物复核与独立容量/编译复算；未修改生产代码、配置、cron、数据库、判据，未重启、下单、commit 或发布。下一机械点应是 P0-A/P0-B 的实现与隔离测试，而非直接推进更多策略实验。

---

## 10. P0 修复实施与验证（用户「按照建议执行合理有效优化」）

### 10.1 实施内容

- **DA 基线分配隔离**：`execution_flow.py` 的当日开仓数、名义额和未平仓数排除 `experiment_arm='EXT_X1'`；`max_deploy` 与 `sim_entry_budget` 的全局账户风险仍包含 X1，未绕过总风险帽。
- **共享锁优先级**：`sim_entry_account_guard` 新增可选 `wait_sec`，默认 0 保持原立即 defer；DA `playbook_service` 使用有界 240s 等待，X1 仍立即让位。路径配置异常恢复为 `account_lock_unavailable`，不再外抛。
- **RFC-220 判据隔离**：`settle_ext_revival_forward.py` 将 X1 从原 research/combined cohort 排除，单列 `x1_excluded` 和独立侧车路径，原冻结判据不变。

### 10.2 合成反例

- DA 基线只计 5 笔/$25k/3 个未平仓，X1 的 2 笔/$10k 被排除；全局 `max_deploy` 仍计 4 个未平仓/$20k（含 X1）。
- X1 持锁时立即 defer；基线等待锁释放后获得；锁超时仍有界；路径配置失败不抛异常且释放线程锁。
- 加入高收益 X1 后，RFC-220 `cohort/three_rows/arms/sample_gate` 与基线逐字一致，`x1_excluded.n=1`。

### 10.3 验证结果

- 新 P0＋RFC-220 契约 **12P**。
- 相邻预算/Playbook/X1/报告回归 **178P/8F**；8F 已在干净 HEAD 逐条复现，新增失败 0。
- 完整证据套件 **753P**（`/tmp/sim_x1_p0_evidence_tests.log`）。
- 棘轮 **74P/3F**（`/tmp/sim_x1_p0_ratchets.log`）：他批 UTC−5 两项与 except:pass 930→933 一项，未新增命中/抬基线。
- 生产 RFC-220 复算：修复前后 `n_trades=26`、research_n=26、all_net_bps=42.6513、excl_top1=17.2605 逐字不变，`x1_excluded.n=0`。
- `py_compile`、undefined-names、scoped diff-check 通过。

### 10.4 未验证

主服务重启冒烟与首个自然 X1 tick 尚待执行；DA 不被挤占与全局安全同时成立目前只有合成反例，尚未形成自然成交证据。未 commit/push，未升 X1 配额或改策略参数。

---

## 11. 阻断修复与重启激活回执（2026-12-21 17:13 CST）

- 独立审查发现 guard 旧桩签名与第二条裸 `json_extract` 两个阻断，均已修复并复审 **all blockers resolved**。
- DA 现在经 `sim_entry_account_guard_with_baseline_priority` 调用：真实函数有 `wait_sec` 时有界等待，旧签名包装器回退原调用，不再挂死工作线程。
- 两条 DA 查询均有 `NOT json_valid(...) OR experiment_arm<>'EXT_X1'` 守卫；非 JSON 和空字符串行不再导致全周期停开。
- 原挂死 `TestR1SymbolLock::test_same_symbol_concurrent_only_one_passes` 已通过；完整证据 **754P**（`/tmp/sim_x1_p0_evidence_tests_ship.log`），相邻 **204P/8F**（8F 为 HEAD 既存），棘轮 **74P/3F**（他批既存）。
- 主服务 MainPID **1629597**，active/running、NRestarts=0；`systemctl restart ftseek-us` 后启动冒烟 **8/8**，启动后 error 日志为 0，Dashboard socket active/listening（127.0.0.1:8901）。
- 重启前后无未平仓、593 出场意图全 BOOKED、X1 成交/在仓均为 0。生产 RFC-220 原 n=26/research=26、all 42.6513bps/excl 17.2605bps 不变，`x1_excluded.n=0`。
- 当前未 commit/push，未改变 X1 日增 2/额外在仓 2 配额，未改变 REAL 授权。下一机械点仍是首个自然 X1 tick 的身份、配额、DA 零挤占和日结覆盖验证。

---

## 12. 日志与链路过程核查（只读）

- 主服务 MainPID 1629597，active/running、NRestarts=0；启动后 `journalctl -p err` 无条目，Dashboard socket active/listening。原重启冒烟 8/8；本次 `run_once()` 返回 code=0、failed=[]。
- EXT 基线和 X1 均按约 5 分钟持续扫描。最近日志均为 `requested=52 succeeded=52 dropped=0`，候选经原有价格/量/事件/流动性门拒绝，`ordered=0`、`research_ordered=0`、`no_signal_passed_all_gates`。这是硬门正常工作，不是 X1 无响应。
- 当前无未平仓、593 出场意图全 BOOKED、无 reserved attempt、X1 成交=0、X1 attempt=0，未见重复订单或意外仓位。
- `extended_hours_exit_cron` 每分钟 `ok=true`、`no_blocked_intent`、closekey deadlocks=[]、rth_zero_fill errors=[]、`open_positions_n=0`，退出链正常。
- 主日志显示入场/退出独立循环、LV3 订阅和心跳正常；Playbook 在非 RTH 阶段不执行新入场。PositionSync 空持仓列表 warning 与零持仓一致，未见异常订单。
- RFC-220 当前 n=26/research=26、all 42.6513bps/excl 17.2605bps，`x1_excluded.n=0`，未见样本污染。
- `sim_expansion_latest` 当前为手工生成的 v2（2026-12-21T01:53 ET），DA=0/EXT_X1=0；ET20:08 自然日结尚未到点，不能把手工产物冒充自然 tick。
- 注意：重复执行 CLI `startup_smoke_check.py --wait 90` 因没有新启动段返回 exit=2；这是等待语义，不是功能断言失败。单次 `run_once()` 通过，服务仍 active。
- 本轮只读核查，未修改代码/config/cron/DB，未重启、下单或提交。
