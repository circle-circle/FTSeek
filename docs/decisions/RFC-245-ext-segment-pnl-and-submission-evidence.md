---
title: RFC-245 EXT 分段结算与执行正确性留痕
status: implemented
approved_by: 用户
approved_at: 2027-01-02
related_deb: DEB-20270102-ext-instruction-and-strategy-review
related_rfc: RFC-244
updated: 2027-01-02
---

# RFC-245：EXT 分段结算与执行正确性留痕

## 授权与范围

用户同意 EXT 评审建议的第 1–3 项：分段结算、工程修正、决策留痕。**不改 EXT 方向、门槛、价量、下单/撤单与退出逻辑。**

## 内容

1. `scripts/ext_segment_pnl_report.py`：EXT 每笔拆为盘前（入场→09:30 ET）、RTH（09:30→16:00）、隔夜及以后三段；仅用同基准原始 1m K，缺价 UNKNOWN；费用并列「按段独立计」与「全计入入场段」两口径；报覆盖率、净额、bps、日聚类 t/MDE80。
2. 执行器修正：研究臂 held 读取异常逐票跳过并 warning（故障时零送单）；黑名单 fail-open 不变、仅增风险 warning；隔夜标签改为「EOD 净盈利平仓、净水下 W_WEEK 豁免≤5 交易日」；150 日与 2% 参数因 legacy/影子/replay 仍引用而保留标注。
3. 决策留痕：复用 RFC-244 钩子，在 `raw_instruction_json.submission_decision` 记录决策价、bid/ask、中点 bps、报价龄秒、VWAP、缺口%；缺值 null，无新增取数或门，订单 kwargs 不变，记录失败不影响下单。

## 验证与读数

- 主会话复跑 EXT 执行器+配额身份+分段共 **69 passed**；实现方相关 117 passed。
- 136 笔中 132 笔完整对账：盘前段 +$753.57（+18.80bps，t=0.60，80%CI 跨零）、RTH 段 +$482.06、隔夜及以后 **−$1841.98**。⇒ 亏损集中在隔夜段；盘前段点估计为正但 edge 未确认。
- 部署 MainPID 3043603，启动冒烟 8/8，四个未平仓一致。

## 不做

不新增滑点门（80 笔中位 0、P90 +6.02bps）；不因 strict=0 放宽财报门；不做空扩张或低价/缺口筛选；不加强制 EOD 平仓或全局紧止损；不切换 EXT 下单路径。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；分段报告为新增只读脚本，删除即可。
