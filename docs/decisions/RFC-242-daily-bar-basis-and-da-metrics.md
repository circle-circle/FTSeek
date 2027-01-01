---
title: RFC-242 数据正确性——日 K 复权口径、DA 度量与 ET 日界
status: implemented
approved_by: 用户
approved_at: 2027-01-02
related_deb: DEB-20270102-data-correctness-entry-chain
updated: 2027-01-02
---

# RFC-242：日 K 复权口径、DA 度量与 ET 日界

## 授权与范围

用户 2027-01-02 要求检查「信息输入→选股→入场」全链路数据与推理并落地优化。本批为**数据正确性与度量修复**，不改候选、方向、门槛、评分、下单与出场行为；实时取数口径不变。

## 内容

1. **日 K 复权口径**：`app/data/daily_bar_basis.py` 定义口径枚举与校验；缓存条目记录 `autype`、`source`、`as_of`（ET 日）、`fetched_at`（Unix 秒），OHLC 单位仍为 USD/股；旧条目与 TwelveData 降级标 UNKNOWN；NONE（不复权）使用独立键/文件，本批不主动拉取；SDK 默认 QFQ 与请求数不变。
2. **绝对量跨基防护**：Playbook IC、Shadow PnL/MFE/MAE、复盘 MTM，以及 blocked、event-risk、afterhours、p2b、RFC-240 等离线报告，在跨基或口径未知时输出 UNKNOWN 并保留样本计数；同序列 close-to-close 比率保留并注明依据。SNDK 类拆分夹具由 +87.5% 假收益变为 UNKNOWN。
3. **DA 度量（仓外技能）**：任务执行成功与有效信息覆盖拆分；疑似跨日重发单列且不计入 fresh 的新字段；`source_asof_audit` 留带时区 ET/UTC 时间；挑战者 fallback SKIP 标 UNAVAILABLE 并单列计数。prompt 已展示数值、方向与 confidence 不变。
4. **ET 日界**：`execution_flow` 当日开仓额度改为逐行换算 ET 日，naive 按仓内约定视为北京时区，无法解析的行保守计入当日。

## 验证

- 仓外 DA 技能全量 212 passed / 1 skipped。
- 主会话：价格基准相关 10 个测试文件 91 passed；ic/shadow/bundle/provider 选择器 106 passed；`test_daily_kline_quota_breaker` 固定日期夹具随真实日期超时（时间炸弹，非本批回归），改动态日期后 9 passed；ET 日界新契约 4 passed。
- 部署 MainPID 2988363，启动冒烟 8/8，四个未平仓一致，无在途出场。

## 不做

不改实时 ATR/prev_close/SL-TP 取数口径（须影子+预注册）；不对历史账本写库订正（指令 5923 幻影、9 笔 external_close 费用未知，仅报告标注）；不改候选筛选与方向规则。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；仓外技能按 `.bak-20270102-data-correctness` 备份恢复。
