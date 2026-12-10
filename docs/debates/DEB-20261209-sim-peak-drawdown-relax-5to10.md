# DEB-20261209 — SIM 峰值回撤停新线 5% → 10%（用户裁决·知情放宽）

- **状态**: 已裁决 → 已实施（config 热载，无重启）
- **日期**: 2026-12-09
- **裁决人**: 用户（本会话明确「要放宽到10%」）
- **变量**: `risk.account.sim.max_peak_drawdown` 0.05 → 0.10（**唯一变量**）
- **关联**: DEB-20261031-budget-design（可用额度四层帽）／DEB-20261208-rfc223-phase0（12-08「放宽须另批」）／DEB-20261209-full-chain-no-fill-and-data-quota-audit

## 0. 裁决

用户 2026-12-09 在「确保今晚正常交易 + SIM 可用额能否再提升」评估后，明确选择把 SIM 峰值回撤停新线由 **5% 放宽到 10%**。
本条即 12-08 RFC-223 Phase 0 所要求的「放宽须另批」之**另行批准**。峰值 `peak_equity` **不重置**（11-2x「不重置峰值」裁决继续有效）；仅放宽阈值。

## 1. 数学（实施前实测，capital_state + 券商直查一致）

| 项 | 值 |
|---|---|
| equity | $95,478.64 |
| peak_equity | $99,999.50（不重置） |
| 券商购买力 / 现金 | $185,332.42 / $89,853.78（券商侧资金非约束） |
| 当前持仓在险（收盘口径，未含出场费） | ≈$162（AMZN 81.8 / ASML 27.4 / GOOG 52.6） |

包络公式 `remaining = equity − (1 − threshold) × peak`（`app/risk/sim_entry_budget.py::evaluate_budget`）：

| threshold | 剩余包络 | 停新/LIQUIDATE 线（equity ≤） | 距当前权益 |
|---|---|---|---|
| 0.05（旧） | **$479.12** | $94,999.52 | +$479.12 |
| **0.10（新）** | **$5,479.09** | **$89,999.55** | **+$5,479.09** |

放宽后新仓可用风险额度 ≈ $5,479 − $162 ≈ **$5,317**（RTH 以实时买/卖价 + 费用重算）。

## 2. 消费面（只此两处 live + 一处只读分析）

1. `app/risk/sim_entry_budget.py:514` — 入场预算包络 `threshold=get_peak_drawdown_threshold("sim")`。
2. `app/risk/account_circuit_breaker.py:131` — ACB `check()` 的 LIQUIDATE/停新线 `current_equity ≤ peak×(1−threshold)`。
3. `scripts/deb20261129_mat_etf_data_coverage.py:19` — 只读分析引用（无交易行为）。

两处 live 均每次现读 `get_config().get_dotted("risk.account.sim.max_peak_drawdown")`，无导入期缓存 ⇒ 热载即生效。
日亏三档（reduce 1% / halt 2% / liquidate 3%）**不变**；`risk.account.max_daily_drawdown=0.03`、capital_safety 水位、四锁、退出参数、白名单**全未动**。

## 3. 风险与知情放宽（不得在后续引用中省略）

1. **停新线同步下移**：本键同时驱动包络与 ACB 停新线。放宽到 10% 意味着允许权益从峰值回撤到 **−10%（$89,999.55）** 才停新，而非 −5%。这是**保护性阈值的真实放宽**，不是单纯“抬可用额”。
2. **今晚为 FOMC 夜**（14:00 ET = CST 12-10 03:00；sim_daily_risk_briefing 已警示尾随窗 q99 系统性低估该窗尾部）。在已知宏观事件夜放宽停新线，尾部敞口增大。用户已在评估中被告知该权衡并仍选择 10% ⇒ 记录为**知情放宽**。
3. **不创造 alpha**：放宽只是把“允许亏到更深才停新”的边界外移；毛利/费用结构不变，坏连串绝对金额可更大。不得据此宣称盈利改善。
4. **不保证成交**：昨晚零成交主因是入场门 + 日K数据饥饿（300/300，7天窗），非预算。抬包络不解决数据/门；今晚成交仍由信号与门自然决定。

## 4. 范围与一次一变量

- 仅改 `config/unified_config.yaml` 一个键值（0.05→0.10）＋注释留痕。**零 `.py` / 零 cron / 零 `.env` / 零其他 yaml 键 / 零阈值旁改**。
- 热载生效，**无重启**（HotReloader cooldown 60s + 2s 写防抖 → `ConfigContainer.reload()` 全量重载，失败保留 last-known-good）。
- `app/` `scripts/` tracked 干净（HEAD `18fad802c`）；3 个未归属未跟踪 probe（da_chain_improvement_probe / da_forward_edge_scorecard / validation_ruler_probe）**不触碰**。全树另有他方 WIP（CONTROL-LOOP-LEDGER ＋ DEB-20261204/DEB-20261205 追加段）及运行中服务自动写入的 obsidian_vault 笔记，本批均未触碰、不夹带。
- 与 RFC-225 首窗、B4/B1 影子、E3/E5 默认关闭等现役变量**互不叠加**（本批仅风控阈值，无信号/退出行为变更）。

## 5. 回滚

`risk.account.sim.max_peak_drawdown: 0.10 → 0.05`（热载，无需重启）；或整段还原本次注释。回滚后包络/停新线回到 $479.12 / $94,999.52。

## 6. 验证 / 未验证

- **验证**（2026-12-09 15:36–15:38 CST 实测）：HotReloader **15:36:07–08 重载成功**（`logs/ftseek_us.log:3253–3260`：ConfigContainer 63 节同步、PlaybookConfig 单例重置、FeatureFlags/WatchlistManager 重载、进程内快照失效）；journalctl err since edit=**0**；`get_peak_drawdown_threshold("sim")==0.10`；包络重算 **$5,479.09**、停新线 **$89,999.55**（复跑：`PYTHONPATH=. ./venv/bin/python -c "from app.risk.account_circuit_breaker import get_peak_drawdown_threshold; print(get_peak_drawdown_threshold('sim'))"`）；服务 active / MainPID **185097** / NRestarts=**0**（无重启）；`data/exit_ledger.db` intents/legs **0/0**；`data/ftseek_us.db` open_positions **AMZN 9 / ASML 1 / GOOG 7** 全 synced；`risk.account.max_daily_drawdown=0.03` 不变。
- **未验证**：今晚自然入场/成交、经济效果、FOMC 夜真实尾部；ACB 在 −5%~−10% 区间的自然行为（需自然样本）。

## 7. 治理注（为何不影子先行）

本项是**用户裁决的保护性限额放宽**（config 阈值），非信号源/退出参数变更，沿用 DEB-20261031 P2/P3「需签字」config 变更先例：用户签字 + 一行回滚 + 落档 + 自然窗观察。
不与任何预注册经济判据冲突（本键是风控限额，非毕业门判据）；与 12-08「放宽须另批」一致——本条即该另批。峰值不重置、四锁不触。
