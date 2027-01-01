# 复审简报：SMC / killzone 是否可借鉴（Claude Code + Codex 各自独立）

仓库 `/opt/ftseek/FTSeek-US`，主文档 `docs/debates/DEB-20261227-smc-killzone-review.md`（先读它）。

## 要做的事（限 4 条命令）

1. 复算：`PYTHONPATH=. venv/bin/python scripts/smc_killzone_audit.py` —— 对比主文档 A/B/C 三张表是否一致（数字/符号）。
2. 撞车：`grep -n "C11\|C17\|B23" docs/ADJUDICATED-CRITERIA.md | cut -c1-200`，确认主文档引用的已闭轴没有夸大（特别是「放宽 SL」是否真的被 C11 覆盖到 SL_INITIAL 人群，还是只覆盖隔夜跳空族）。
3. 产物：`ls -la data/loss_exit_recovery_2026-09-28.json scripts/loss_exit_recovery_check.py`，确认主文档说的「已有回翻产物」存在、且口径（多日窗 vs 当日 1m）确实不同。
4. 数据边界：`ls data/replay_bars_1m | wc -l`（主文档称 45 只票）。

## 你的判断（要明确的结论，不要复述）

- P1（复盘加「时段×回翻」一列，只读）→ 成立 / 需修正 / 否决，并说理由。
- P2（sweep/reclaim 只做特征筛查，AUC≥0.65 门槛）→ 成立 / 需修正 / 否决；门槛合理吗？
- P3（不做清单）→ 有没有漏项或误封。
- 主文档有没有**最大遗漏**（≤2 条，按重要性）。
- 若只保留一条，保留哪条。

## 输出

中文，≤350 字，5 节编号：(1) 我复算的数字 (2) 被推翻/需修正的前提 (3) P1/P2/P3 判定+排序
(4) 最大遗漏 (5) 只保留一条。

纪律：只读，不改任何文件/DB/配置；结论必须基于你跑出的输出。
