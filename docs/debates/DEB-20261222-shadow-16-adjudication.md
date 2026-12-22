# DEB-20261222 · 影子待裁 16 项 实跑读数与登记 (值班简报 ②)

- 状态: 已执行 (2026-12-22, 用户「按建议优化执行」授权; 助手执行)
- 入口: 值班简报 (decision_gate · no_agent, 2026-12-22 早, ET 12-21) ② 段「影子待裁 16 件: 首次 4 / 重看到期 12」
- 范围: 只跑评估脚本取读数 + 改 `app/playbook/shadow_registry.py` 的 ADJUDICATED 治理字段 (read_at / recheck_after / needs_user / note) + 1 项 status→KILLED。
  **未改任何判据/阈值/策略/仓位/prompt; 未增删实验; 未改交易库。**

## 0. 结论速览

- **2 项翻面/达门 → 需要你拍板或建议退役**
  - `exit_disable_cf`: **DEAD_SIGNAL_EXIT 判据全过** (n=75≥50, saved 中位 0.2173%>0.15%, 持有更优率 78.7%≥65%) → 按预注册应开 **DEB 裁决「禁用/放宽」** (DEB-20260904 即该提案, 当时 n=27 建议攒样)。`needs_user=True`。
  - `be_half_at_arm_d`: 结论 **翻面 FAIL** (n 89→185, t 3.274→0.253, 剔top3 +$1.86→−$5.18) → 判据不过, 裁 **KILLED** (12-04 PASS 作废不继承; 12-18 设计复核前提失效)。
- 其余 14 项: 读数未翻面, 登记新 `recheck_after=2027-01-21`。
- 4 项首次待裁: 均已实跑取读数并**首次**写入 ADJUDICATED; 无一项达转正门。

## 1. 首次待裁 4 项 (此前无 ADJUDICATED 条目)

| 项 | 实跑读数 | 判定 |
|---|---|---|
| `winner_overnight` | 盈利臂 (B16 样本) **18 < 20 门**; 均值 Δ +0.165%/笔 (合计 +$262.21, 刚过 0.15% 费用线); 正收益 66.7%≥60% ✓; **SL_touch 12/18=66.7% > 40% 尾部门 ✗** | KEEP_SAMPLING。注: 注册表 current_n=20 含 2 条亏损对照臂 |
| `conf_tier_guard_shadow` | 12-18 跑 (近 20 交易日): **0.7 高档 tier n=0**; 0.5 档 n=27 t=1.56; 0.55 档 n=35 t=0.74; suggestion=null | 无高档样本, 判据不成立, 无旗 → 继续观察 |
| `exit_intent_reaper_shadow` | 检出 **2 个 distinct intent**: 12-14 US.MSFT 9 股 / US.ARM 23 股 停在 FILLED_UNBOOKED (195 行采样, 8.3h); 现两份均 **BOOKED**, 全库 606 intent 全 BOOKED, 非 BOOKED=0; 12-15 起零新检出 | 成因=外部对账竞态, 已由 RFC-227/228 (12-16 激活) 外部平仓 ACK 覆盖 → 不提案自动补 ack (须另批), 维持常设巡检 |
| `da_event_prompt_canary` | 18 个 ET 日 / **15 日有注入** / 注入样本 ~492 (≥30 pairs ∧ ≥10 ET 日 已过); valid_card_rate·research_complete_rate 各日 1.0; ungrounded=0; 无重复订单/绕门; 12-08/16/17 三日 `brief_date_mismatch` → 注入跳过 (设计内 fail-close); evidence_quality WARN 仅信息性; control 对照仅 11-13 首夜 (其余 control.enabled=false) | 质量门已过, **经济评估未做** → 不转常态, 继续观察 |

## 2. 重看到期 12 项 (2026-12-22 重跑)

| 项 | 12-22 读数 | 处置 |
|---|---|---|
| `futu_channel_ofi_baseline` | 97,994 行: capital_flow rank_ic −0.1174 (t−1.43), 相对 OFI 增量 −0.0951; **OFI 自身 IC 仍未单测** | 无 KILL 依据 → 观察 |
| `entry_band_widen` | 已结算 109 (缺bars 4); mean −5.592; 日聚类 t=−1.187; CI95[−17.18,+5.75]; 时间窗 first −20.0(t−1.92) / second +8.57(t1.92) | NOT_ESTABLISHED_KEEP_SAMPLING; ⚠️ RFC-138 参数时代漂移提示仍在 |
| `vwap_gate_ab` | 被拦 654 去重事件; 放行假想 +0.121%/笔 (n=580; BUY +0.132% / SHORT +0.103%); 前读已证按日聚类 MDE±0.39 > 效应 | 不可分辨, 不改门 |
| `gap_chase_gate` | n=42 / 笔均 −12.1 / 单侧符号 p=0.996 | 3 项过 2 → KEEP_SAMPLING |
| `gap_alignment` | 18 格 n=3..179 (多格<30) | 格内 n 门未达; 与 extreme_gap_ban 同文件, 不独立转正 |
| `da_blocked_cf` | n=390; **T+1 mean +0.283%** (旧 −0.051%) 已越 +0.15% 线但 p_over=0.48 不显著; T+3 −0.119% / T+5 −1.236% | 仍 KEEP_SAMPLING, 方向跟踪 |
| `penetration_shadow` | n_labeled=406≥20; 基线 v_rate_5m=95.8%; **hypotheses_scored 仍空** | 不判 (B17 门未触发) |
| `exit_disable_cf` | **DEAD_SIGNAL_EXIT n=75≥50 / saved 中位 0.2173%>0.15% / 持有更优率 78.7%≥65% ⇒ 判据全过**; MFE_STALL_EXIT n=31 已 EXHAUSTED_FINAL_READOUT | 🔴 **needs_user=True** — 开 DEB 裁决禁用/放宽 (DEB-20260904) |
| `extreme_gap_ban_shadow` | 腿 −3.0 n=100 净 −1900.13 误杀率 64%; 腿 −3.5 n=89 净 −1753.91 误杀率 64% | 误杀率>40% → 未过, 纯观测 |
| `entry_delay_confirm` | forward: ALL n=523 避免率 47.0% / 成本 0.277% 过单门但净价值 −$1,747, 日聚类 t=0.10 MDE80=11.92; 分流后 B_only n=110 成本 0.796%>0.3% | 不可分辨 → 不呈裁 |
| `short_funnel_shadow` | 判据门 85/10 已过; 看空→指令转化 71.5% | 10-31 用户裁「不立门」不变 |
| `be_half_at_arm_d` | D.prospective n=185 / 均值 +$5.843 / 日聚类 **t=0.253** / 剔 top3 **−$5.18** | **FAIL → KILLED** (见 §3) |

## 3. `be_half_at_arm_d` 退役记录

- 12-04 读数: n=89, 保守 +$2.789/笔, t=3.274, 剔top3 +$1.86 → PASS_DESIGN_ONLY (用户裁「保留第 5 槽做部分平仓可行性设计, 不自动上线」), recheck 2026-12-18。
- 12-22 读数: n=185, 保守 **+$5.843/笔**, 日聚类 **t=0.253**, 剔top3 **−$5.18** → `D.flip_verdict = FAIL`。
- 预注册 flip_criteria: `prospective n≥30 AND conservative mean_delta>0 AND 日聚类 t>2 AND 剔 top3 后均值>0`; **t 与剔top3 两项不过**。
- 处置: `ShadowStatus.OBSERVING → KILLED`, last_evaluated=2026-12-22, verdict_history 追加 12-22 条 (含「旧 PASS 作废不得继承」)。
  采集位置为共享 breakeven 埋点 (`breakeven_shadow_settle.py` D 节), **未停采**。
- 注: 12-18 设计复核前提失效, 不再需要「部分平仓可行性设计」。

## 4. 未做 / 待裁

1. `exit_disable_cf` 的「禁用 DEAD_SIGNAL_EXIT / 放宽参数」本身是**出场行为变更** → 须另立 DEB 预注册 + 用户裁; 本次只登记 `needs_user=True` 与读数。
2. `be_half_at_arm_d` 的 KILLED 是**负结果留档**; 若未来有人重提「BE 武装点减半」变体, 须按新预注册走, 不得引用 12-04 PASS。
3. `futu_channel_ofi_baseline` 的「OFI 自身 IC 单测」仍是欠的测量任务 (列 2027-01 前)。
4. `da_event_prompt_canary` 的**经济评估** (valid/research 段相对 control 的盈亏) 未做; control 臂仅在 11-13 开过。
