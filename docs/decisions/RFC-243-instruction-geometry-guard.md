---
title: RFC-243 入场几何最终校验与候选/方向规则评审
status: implemented
approved_by: 用户
approved_at: 2027-01-02
related_deb: DEB-20270102-candidate-and-direction-rules
related_rfc: RFC-242
updated: 2027-01-02
---

# RFC-243：入场几何最终校验（附候选/方向评审与口径影子）

## 授权与范围

用户 2027-01-02 同意实时口径先影子验证并要求检查候选与方向规则。本批**生产改动仅为非法几何拦截**，正常数据零拦截；其余为只读影子与评审记录。

## 内容

1. `app/playbook/instruction_geometry.py`：共享纯函数，三价齐备且可解析时，多头须 `sl<entry<tp`、空头须 `tp<entry<sl`，几何 RR 为有限正数；缺字段/不可解析返回 NOT_EVALUABLE 不拦截。
2. 接入 `app/playbook/db.py` 写库（非法转既有 SKIP）与 `playbook_service.py` 最终下单（按 custom 覆盖后价格拒单），均 warning + skip_reason；EXT 车道不接线。
3. `scripts/price_basis_decision_shadow.py`：QFQ/NONE 的 prev_close、ATR、飞刀门、分桶、SL/TP 判定差异只读影子；NONE 失败记 UNKNOWN，双口径分缓存，默认≤8票，dry-run 零取数零写盘，**未装 cron、未切换实时口径**。

## 验证

- 几何定向 335 passed（主会话相关选择器 143 passed）；近 30 天只读回放 267 行：199 VALID、68 NOT_EVALUABLE、**0 拦截**。
- 口径影子 13 项测试通过（主会话复跑 5 项核心用例），生产 dry-run 可行，4 个开放仓、0 个当日候选、零产物。
- 部署 MainPID 3017642，启动冒烟 8/8，四个未平仓一致。

## 不做

不改 CONFLICT/UNAVAILABLE 的方向与 confidence 语义（22 个 DA 日 648 票回放：方向变化 0、仅 22 票置信与 20 票 gate 变化，7 笔成交均 PASS→WARN，无本可避免的成交）；不统一 gate/adapter confidence；不改候选阈值、财报口径、报价龄/借券门；不装影子 cron。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；影子脚本删除即可。
