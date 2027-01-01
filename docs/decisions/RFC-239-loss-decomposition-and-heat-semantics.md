---
title: RFC-239 损耗分解报告与组合风险口径披露
status: implemented
approved_by: 用户
approved_at: 2027-01-01
related_deb: DEB-20270101-chain-architecture-review
updated: 2027-01-01
---

# RFC-239：损耗分解报告与组合风险口径披露

## 授权与范围

用户 2027-01-01 要求基于多智能体分析做代码与架构优化并合理实施。本批为**测量与口径契约**，不改任何交易门限、信号、出场规则、下单与仓位行为。

## 内容

1. `scripts/loss_decomposition_report.py`：只读损耗分解报告（DA/EXT 分源、exit_reason 分桶、最大亏损桶的入场偏移/持有路径/费用分解、计划价 join 覆盖率、费用与名义额侵蚀、日聚类 t 与 MDE80）。复现口径见脚本头注。
2. `app/playbook/portfolio_heat.py`：模块口径澄清为「计划毛风险 = |入场−有效止损|×股数」，新增 `open_risk_detail()` 供报表披露 `missing_stop_n` 与排除项（费用、滑点、隔夜跳空、缺止损仓位）。`heat_reason` 拦截语义、缓存与 fail-open 行为不变。

## 验证

- 工程化报告在 2026-10-02～12-31 的 529 笔样本上与原始实证脚本结果逐项一致（overall/by_source/by_exit 全等）。
- 新增契约测试：`tests/test_loss_decomposition_report.py`（分源、剔除首跑批、身份不匹配不入几何、空窗）与 `tests/test_portfolio_heat.py` 追加 3 例，合计 12 passed。
- 重启后启动冒烟 8/8。

## 不做

不新增净 RR 门、不复活原价忠实执行（C9/C16）；不改组合帽阈值；不把缺止损仓位当成零风险以外的任何值；不据本报告直接调整名义额下限（费用 9.74bps < MDE80 38.58bps，当前不可分辨）。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；报告脚本为新增只读文件，删除即可。
