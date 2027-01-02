# 议题：候选筛选与方向规则的作用、矛盾与修正路径

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

## 背景

用户 2027-01-02 同意实时口径先影子验证，并要求检查候选与方向规则。三路核查：规则作用审计（通用代理）、方向语义证伪（Kimi）、方向语义修正的离线回放（通用代理）。本 DEB 只实施**零行为变化的安全校验与遥测**，任何改变信号/成交的规则修正单列待裁。

## 一、候选链：多数规则有效，三处失真

近 10 个 DA 日（12-17～12-31）：

- 榜单与 scanner 过滤 884→381；scanner 分桶与主池预算 381→92→51；四源共用 $5/TR14 ATR≥3%/身份/去重，选 241、拒 364（ATR 293、杠杆 61、价格 10）、重复 12；UE 有效日 58→38→19；盘前 62→8。
- 执行端费率价地板 $17.33 拒 6；近 90 天费用硬拦与财报门触发 0。
- **失真**：①448 条 scanner 拒绝未分因，盘前源头淘汰数未留痕（补遥测即可）；②DA 报价龄/点差/shortable 门因 `source_asof` 565/565 缺失且开关关闭而**结构性失效**；③财报口径 Prompt 写「3 日」而硬门为 24h，属文档/口径矛盾。

## 二、方向链：三处正确性问题（Kimi）

1. **CONFLICT 会改向**：`llm_synth.py:3397-3409,3472-3553` 只记录状态但分支仍读原始字段；`HOLD+DISAGREE` 与非法 verdict 被判 CONFLICT 却把 BUY 改 SKIP，`SKIP+空 verdict` 反被标合法弃权。
2. **fallback 仍抬置信**：`signal_gate.py:397-422` 未排除 fallback/UNAVAILABLE；归档可见 fallback SKIP→conf 0.6/PASS。规则审计另见 gate 与 adapter confidence **14 处分叉**、fallback-SKIP 17 例按弃权、11 例升 PASS。
3. **几何无最终硬校验**：违约只记录，缺 Gate 默认 PASS，下单前不验几何（本批实施只拦非法几何的校验）。

## 三、描述性结果（不作因果）

近 90 天 384 笔成交：LONG 216 笔 **−$3,361.98**、SHORT 167 笔 **+$804.10**；HIGH 181 笔 −$2,036.91、MEDIUM 202 笔 −$520.97；挑战者 AGREE 65 笔 **+$522.97**、PARTIAL 240 笔 **−$2,935.39**、ABSTAIN 78 笔 −$145.46。样本与混杂因素不足以支持「按挑战者结果过滤」或「砍多头」的结论，须预注册验证。

## 四、实施与待裁

- 本批实施：入场几何的共享 fail-close 校验（缺字段不拦，正常数据零拦截）；候选拒绝分因与盘前淘汰遥测（如实施见 §五）。
- 待裁：CONFLICT/UNAVAILABLE 的方向与置信语义（回放证据见 §五）；gate/adapter confidence SSOT；DA 报价龄/借券门的修复或退役；财报 3 日 vs 24h 口径统一；实时价格口径切换（影子脚本 `scripts/price_basis_decision_shadow.py` 已就绪，dry-run 零取数零写盘）。

## 五、方向语义回放证据（2027-01-02，只读）

回放 22 个 DA 日（12-01—31，归档仅 22 日）共 648 票；当前逻辑复现与归档的方向、confidence、gate 零差异。

- **方向：当前→修正完全不变**（BUY152/SELL_SHORT200/SKIP296），转向或反向 0 票。
- **decision_conf 22 票变化**（0.8→0.50 3 票、0.6→0.50 16 票、0.35→0.50 3 票，另 LLM 档位 2 票）；**gate 20 票变化**（PASS→WARN 18、BLOCK→WARN 2）。
- 严格按 decision_id 关联到 **7 笔成交（n<30）**，均只是 PASS→WARN，而 WARN 仍会执行 ⇒ 「本不会发生的成交」**0 笔、净额 $0**；受影响成交历史净额合计 +$48.71，仅测算。
- **结论**：影响不足以支持紧急修改，CONFLICT/UNAVAILABLE 与 confidence 语义修正列为**低优先正确性项**，须连同 gate/adapter confidence SSOT 一并预注册，不在本批改。
- 未重放 sizing、报价、组合帽与订单链，实际缩量/成交差异不确定。凭据 `/tmp/da_semantics_replay.{py,json}`。

## 六、几何校验实施与部署（2027-01-02，RFC-243）

- 共享纯函数 `app/playbook/instruction_geometry.py`；`db.py` 写库非法转既有 SKIP、`playbook_service.py` 最终下单按 custom 覆盖后价格拒单，均 warning + skip_reason；缺字段/不可解析不拦，EXT 不接线。
- 定向 **335 passed**（主会话相关选择器 **143 passed**）；近 30 天只读回放 267 行：199 VALID、68 NOT_EVALUABLE、**0 拦截**。
- 部署 MainPID **3017642**，启动冒烟 **8/8**，四个未平仓一致。
- 口径影子 `scripts/price_basis_decision_shadow.py` 13 项测试通过、生产 dry-run 零取数零写盘；未装 cron、未切实时口径。
- 未提交 commit；方向语义、confidence SSOT、候选阈值与财报口径维持待裁。
