---
title: 另一 Agent「保留 DA + 修三合同缺口 + MAT-ETF-SIM-V1」方案复查裁决与只读测量
status: 已落地（record-only；用户「认可」复查结论；合并 main 与 MAT 立项均未批）
module: playbook / da-chain / shadow-audit / research-proposition
related_deb: DEB-20261128-da-chain-fact-boundary-audit, DEB-20261128-livermore-firstprinciples-strategy-review, DEB-20261128-ext-premarket-revival-application
related_rfc: RFC-199, RFC-213, RFC-167
updated: 2026-11-29
---

# DEB-20261129 · 另一 Agent 方案复查：裁决记录 + 三项只读测量

## 0. 用户裁决与本批范围

- 用户呈入另一 agent 的完整方案（保留 DA、修三处合同缺口、新增 MAT-ETF-SIM-V1 四 ETF
  跨资产趋势+现金系统作为「首选替代」），要求复查并给出判断与取舍。
- 复查结论呈报后用户裁「**认可**」。本批兑现认可范围：
  ① 落档复查裁决（本 DEB）；② 三项只读测量（A3 历史 join / penetration 最新重读 /
  MAT 数据覆盖审计）；③ MAT 命题包落档为 **12-21 候选**（`docs/proposals/PROPOSAL-20261129-mat-etf-sim-v1.md`，
  draft/待裁，**非 RFC、未注册、不占 KR4 名额**）。
- **不在本批范围**：合并 fix 分支进 main（涉他人未跟踪 ADR 文件，须单独裁决）；
  实现 MAT；统一 A3 判据；改任何 BE/trailing 参数；注册影子；重启服务。
- 零行为变更：方向/阈值/仓位/live 权限/四锁/scan_loop/注册表/crontab 全未动；
  三脚本均 mode=ro、不 import app.*、只打印；无订单、无付费 LLM、无 OpenD、无拉数据。

## 1. 复查取舍（用户已认可）

**保留**：
- DA 保留；盈利希望不再押在「加门/改分数/增加思考量」（与 livermore DEB §18 毛≈0 结论一致）。
- 先修真实生命周期与判定合同问题（缺口一/二/三），不调阈值掩盖。
- 白盒、低换手、跨资产、允许现金的研究方向；数据合同、双对照（四 ETF 等权 + SPY）、
  冻结参数按时间分割、不扫描窗口选最优、保留失败记录。
- 「触发锁盈≠成交锁盈」的问题意识；用已有报价与退出账本对齐
  armed→triggered→submitted→filled→booked，先测再动。

**修改**：
- MAT 从「首选替代」降为 **12-21 §6 三选一的候选命题**（MOM 后继变体），不立即实施。
  理由：a) 用户 11-28 已裁路径② EXT 复活为当前方向，C1 至多一个新入场假设，MAT 排队；
  b) 数据 BLOCKED（§5）；c) 预算包络现实 ≈$1,668（§5）撑不起 $10,000 名义；
  d) 评估单元与现行 KR4/RFC-167 逐笔门错配（命题包 §4）。
- 「60 交易日 SIM 前向」改为 **信号-only 记录影子先行**：当前 regime 下权益槽大概率现金
  （SPY/QQQ 均不合格，§5），60 天≈0 成交，SIM 窗只会量到 plumbing 不是收益。
- 补 KR4 四要素（预期效应量/所需 n/MDE/决策日期）与 P0.5 撞车普查（含 vs MOM），
  见命题包 §4/§5；原方案缺这两件。
- 缺口一「补测试再合并」修正为「**独立审查 + 合并裁决**」：测试已存在且已跑
  （§2），剩余工作是审查与合并治理，不是重造测试。
- 预算条款引用全局包络现实；$1,000/10% 停止线是学习预算不是统计证伪门，且不放宽全局限制。

**拒绝**：
- 立即实现 MAT / 并行第二套 MOM / 原地改 MOM-ETF-V1 冻结参数。
- 未经影子量化 + 用户裁就统一 A3 判据（原 DEB 处置不变）。
- 以「独立策略」静默豁免 NO_TRADE/VIX 执行许可。
- 重置峰值继续试；把 5% 初始保护线当最大损失保证；把 bid/ask 分类直接当增利方案。

## 2. 缺口一：入场确认生命周期竞态 —— 现状核实（未合并 ≠ 未部署）

- 主线 `origin/main=9dac65aee` 已含 assignment 重复计量修复（`5b68635c1`）。
- `d10df98d`（终态 tombstone + 重建前 fresh read）与 `6b920835`（成交存在性查询 + 严格
  bool 校验）**不在 main**（本批 `git merge-base --is-ancestor` 双 NOT_IN_MAIN 复核），
  在 `fix/20261128-entry-confirm-integrity-race`（HEAD `6f1d6b510`，已推 origin 同名分支）。
- **但已部署**：服务 WorkingDirectory 即本 checkout，11-28 02:57 重启 + 冒烟 7/7；
  gate 84 绿/真 DB 17 绿/合跑 131 绿、settler 28 绿、4 组变异红→还原（handoff 11-28 条目）。
  工作树 `app/playbook/entry_confirm_gate.py` 含 tombstone/`_fresh_terminal_action`（本批 grep 7 处）。
- 另一 agent「尚未进入远程 main」表述**字面正确但易误读为未生效**；其「补交错线程/
  真实重启孤儿/未平成交/非法终态测试」建议中，测试大部分已存在（上述绿账）。
- **剩余工作**：独立审查两补丁 + 合并进 main 的治理裁决。合并涉他人未跟踪 ADR 文件
  （`docs/debates/DEB-20261128-us-adr-leg.md` 等）与双向分叉（main 有 ADR C 批、fix 分支
  缺），**须用户单独裁合并顺序**，本批不动。修的是重复生命周期与实验分母，不是赚钱证明。

## 3. 缺口二：A3 独立性分歧 —— 历史台账 join 已执行（新测量）

脚本：`scripts/deb20261129_a3_independence_history_join.py`（只读）；
日志 `/tmp/a3_independence_history_join.log`。兑现 DEB-20261128-da-chain-fact-boundary-audit
§2.1「历史发生数需台账 join，列后续」。

**读数（窗 2026-10-28 → 11-27，22 天，742 个含 `_debate` 的 checkpoint）**：
- challenger_tier 分布：primary 737 / fallback_independent 5 / self_debate 0 / nonthinking 0。
- **分歧人群（fb=T ∧ sd=F ∧ 同向 AGREE）：n=0**。5 笔 fallback 全部是挑战者 SKIP
  （弃权/明确反对未给反方向），无一构成同向 AGREE ⇒ 22 天窗内独立性判据分歧
  **历史发生数为 0**，合成 18/567 是枚举可能性不是历史频率。
- 反向人群（sd=T ∧ fb=F）：n=0（self_debate 蕴含 fallback=True，构造上不存在）。
- **第二分歧轴（本批新发现）**：merge 谓词 `(agreed ∨ verdict==AGREE)` 与 gate 谓词
  `(agreed ∨ "AGREE" in outcome)` 在 **184 行**上不一致，形态全部是
  `(verdict=AGREE, 最终方向=SKIP)` 的双 SKIP 一致行（outcome 文案「✅ 2模型一致(SKIP)」
  不含 AGREE 子串、agreed 归一化为 False）。**可执行方向（BUY/SELL_SHORT）上 n=0**
  ⇒ 对执行路径零影响，但合同文本不一致属实，归一化时应一并钉死。
- 复算 sanity：join 425 行，decision_conf 一致 379（89.2%）；46 行不一致全部集中在
  11-05/06/09 三天（17/17/12），与 checkpoint 当日末次覆盖写、多运行日指令来自早轮
  的解释一致（披露为 join 近似，非复算逻辑错误证据）。

**判断**：A3 是**合同正确性问题，不是已量到的盈利杠杆**。22 天历史发生 0 ⇒ 修复的
预期拦截分布≈0，影子量化大概率量到「无分歧可拦」。处置不变：归一化（含第二谓词轴）
属行为变更，须先影子量化 + 用户单独裁；四类真值表（正常/备用/自辩/缺字段）先行。
正式 skill 本体在仓外（`/root/.hermes/skills/deep-stock-analysis/scripts/`），本批只读引用未改。

## 4. 缺口三：BE「触发≠成交」—— penetration_shadow 确定性重读（新测量）

脚本：`scripts/deb20261129_penetration_readout.py`（只读，**不调 LLM 出题**，只对已有
假设重判卷）；日志 `/tmp/penetration_readout_1129.log`。注册表项 `penetration_shadow`
（OBSERVING，判据 B17），上次正式结算 10-24。

**读数**：
- B17 cohort n=329（9/3→11/25；active 305 / passive 24），全部已回填 labeled；
  early_tight 独立 cohort n=9 分切不判（n<30 不得提 SIM A/B）。
- 总体 v_rate_5m=0.9514，未 V 回=16。
- 已有最佳假设 passive∧SL_BREAKEVEN 重判卷：**matched=21（10-24: 18）/ v_rate=0.7143 /
  nonv=6（10-24: 5）< GRAD_MINORITY=8 ⇒ 唯一未达项仍是少数类臂，数学上仍不可裁**。
  10-24 后增量 121 事件（active 117 / passive 4）只贡献 +1 少数类 ⇒ 按近期速率攒到
  nonv≥8 仍需数月，维持攒样是正确状态，不是「数据够了没裁」。
- 描述性（非收益证据）：active 侧触发瞬间 depth_bps **305/305 全 <0**（中位 −19.0bps，
  即 last 触发时 bid 已穿保护线）；passive 侧 24/24 depth≥0（中位 +20.4bps）。
  这与「last 分类的 active 触发≠能按保护价成交」的机制担忧**方向一致**，但 95% V 回
  基率意味着穿透多数被市场修复；是否值得改执行动作仍须 B17 少数类臂达标 + 用户裁。
- passive pad_bps 全 15.0（议题二 marketable 生效后 post-fix cohort）；修复前 passive
  重建（13 事件）属注册表 notes 另案（reconstructed=true 分段判分），本批未做。

**判断**：另一 agent「先测再动、不改 BE/trailing 参数」的建议**正确且已被现有仪器覆盖**；
本批重读确认仪器活着、样本在涨、判据未达。不新增影子、不注册、不写 verdict；
正式结算仍走 `scripts/penetration_llm_analysis.py` 管线（含 LLM 环，本批避碰）。

## 5. MAT-ETF-SIM-V1：数据覆盖审计 + 预算现实（新测量）→ 候选命题落档

脚本：`scripts/deb20261129_mat_etf_data_coverage.py`（只读）；日志 `/tmp/mat_etf_data_coverage.log`。

**数据裁决：BLOCKED**：
- EFA/TLT/GLD 本地日线**全缺**（replay_bars_daily 及其他本地源零命中）；
- SPY n=228（2026-01-02→11-27），MA200 热身后仅 29 个可评估日（首日 10-19）；
  QQQ（参照）n=1359；
- 当前 regime：SPY 收 728.32 < MA200 732.32 ∧ 126 日收益 −3.47% ⇒ 不合格；
  QQQ 650.99 < 682.74 ∧ −11.64% ⇒ 不合格 ⇒ **权益槽当前应现金**，非权益槽无数据不可判。
- 复权状态未验证（raw 缓存）；09:50 执行匹配未做（SPY 盘中源仅 39 个非连续日文件）。
- 按命题包数据合同：缺关键数据该次选择暂缓，**不得降格成剩余票池跑另一套策略**；
  补齐须另批数据回补（日 K 配额墙见复活 DEB §10），本批不拉数据。

**预算现实**：capital_state（trade_env=1，11-28 18:01）equity 96,667.80 / peak 99,999.50 /
dd −3.33%；SIM 包络 remaining = equity − 0.95×peak = **$1,668.28**
（threshold=0.05，config:2212 / sim_entry_budget.py:368）。$10,000 独立本金诉求与包络
差一个数量级；DA 在仓风险先占；独立账本≠新增现金≠账户隔离。

**核心冲突（预注册问题，不是静默豁免）**：`auto_execute_flow.py:628-639` round-level
NO_TRADE preflight 拦全部 LONG（含 TLT/GLD），sizing 非 SHORT 乘数 0.0；MOM 生产推迟
先例 DEB-20261125 §11.4。跨资产 risk-off 轮动恰在 NO_TRADE 高发窗最需要建仓 ⇒
「许可替换」必须作为单独变量预注册 + 用户裁，首轮保留限制并记录被挡机会。

**落档**：命题包 `docs/proposals/PROPOSAL-20261129-mat-etf-sim-v1.md`（draft/待裁）：
冻结初版规则、退出合同、KR4 四要素（含评估单元错配的诚实披露）、P0.5 撞车普查
（C8–C18 逐轴 + MOM + RFC-213 + EXT）、双对照、停止条件、接线清单、验证路径
（信号-only 影子先行 → 数据补齐后历史研究 → 获批后有限 SIM）。**12-21 §6 三选一
（或 12 月开跑会取先到者）呈裁**；与 EXT 复活竞争 C1/KR4 名额，不并行抢资源。

## 6. 治理对账

- OKR-2026-11 §6：停止加新门已生效（11-28 触发）；本批零新门、零新影子注册、零调参。
- C1：MAT 未立项，不占「至多一个新入场假设」；EXT 复活为用户已选方向，MAT 排队。
- KR4：命题包未注册不占名额；注册须 ≤5 腾位/豁免 + 四要素 + 独立 RFC + 用户批。
- P0.5：撞车普查已做（命题包 §5），含 vs MOM-ETF-V1（RFC-199 只判 plumbing，
  不可继承其批准）与 vs C8–C18 逐轴。
- 军规：无重启（无 app/ 改动）；三脚本只读、stdlib-only、不 import app.*；
  他人 WIP（obsidian_vault 38 项 + us_adr_context_collector + DEB-20261128-us-adr-leg）
  未触碰未提交。

## 7. 未验证 / 下一步

- **未验证**：MAT 无任何历史收益/夏普/胜率可报（数据 BLOCKED）；A3 join 为末次覆盖写
  近似（89.2% 一致率已披露）；penetration 重读非正式结算；5% 保护线/126d/200MA 参数
  均未回测；$1,668 包络为 11-28 快照，周一开盘后须重读。
- **下一步**：① 用户裁 fix 分支合并 main 的顺序（涉他人 ADR 文件）；② A3 归一化
  （含第二谓词轴）是否立影子量化，须用户裁；③ penetration 维持攒样，nonv≥8 再正式结算；
  ④ 12-21 §6 三选一：MAT 命题包与 EXT 复活申请同场呈裁，先裁 C1/KR4 名额归属；
  ⑤ 若 MAT 获准进入候选队列：先批数据回补（EFA/TLT/GLD 日线 + SPY 延长 + 复权合同），
  再谈信号-only 影子注册；⑥ 11-30 KR1 结算按原日期；12-02 RFC-213 首切片复核；
  12-15 MOM 再平衡（本批未动其冻结参数）。

## 8. 回滚

本批纯 .md + 三只只读脚本，`git revert` 对应 commit 即回滚；无服务回滚、无配置项、
无数据迁移、无注册表变更。
