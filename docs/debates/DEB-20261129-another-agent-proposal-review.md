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

## 9. 缺口一补丁独立审查 + 合并就绪审计（2026-11-29 续批，只读，未合并）

> 用户「继续」→ 兑现 §2/§7 留下的「独立审查已有补丁，再决定合并」。本节是**审查裁决**，
> 不是合并动作：`d10df98da`/`6b9208355` 仍 NOT_IN_MAIN，合并须用户裁（§9.6）。
> 方法：逐行读两笔 diff + 当前本体生命周期 + 测试增量；今日重跑测试；只读 A/B 重算
> （新脚本 `scripts/deb20261129_entry_confirm_patch_review.py`，importlib 加载 settler
> 模块——纯 stdlib、`__main__` 守卫、import 无副作用；OUT 重定向 /tmp，生产产物不动；
> 模块内全部 sqlite `mode=ro`）。**未改 app/、未重做变异测试、未重启、未合并。**

### 9.1 `d10df98da`（gate tombstone + fresh read）——机制核实 PASS

- **顺序正确**：`_judge_one` 终态路径 = `_remember_terminal` → `_PENDING.pop` →
  `_write_state`（EXPIRED 行 942–944；CONFIRMED/ABANDONED 行 1030→1048/1095）。
  tombstone 先于 pop ⇒ 覆盖 pop→DB write 窄窗；fresh DB read 覆盖重启/TTL/驱逐。
- **行为等价**：正常 `ST_CONFIRMED` 分支（行 512）= 裸 `return "execute"`，无副作用
  ⇒ tombstone 早退 execute 不跳过任何副作用；ABANDONED/EXPIRED defer 与
  `defer_pending`（行 776）语义一致；HOLDOUT/HEALED → execute 正确（无确认窗）。
- **fail-open 保留**：fresh read 失败/无记录/PENDING/未知态 → None → 既有真孤儿恢复；
  `gate_at_execute` 外层异常 fail-open 双层防御未动。
- **拓扑匹配**：sweep 挂 scheduler 10s 快循环（`scheduler_core.py:3108`，单线程），
  auto_execute 在主线程（RFC-204 注释明示单宿主语义）⇒ 竞态面恰为 sweep×auto_execute
  两线程，与补丁目标一致；fresh read 后 `if inst_id in _PENDING: return "defer"` 复检
  是纵深防御。sweep 判定异常 pop（无 tombstone 无终态写）是**有意 fail-open**，
  非重复终态源。
- **HEALED 写库无 tombstone**（行 576）：不构成缺口——HEALED 经 fresh read → execute，
  方向是放行，不产生第二确认窗。

### 9.2 `6b9208355`（settler open-trade/非法终态）——机制核实 + A/B PASS

- **分工核实**：closed loader 过滤 `COALESCE(exit_price,0)>0 ∧ net IS NOT NULL`；
  existence 查询无此过滤 ⇒ 含 open 行。优先级 closed > open > invalid >
  all-ABANDONED 净 0 > unresolved；`type(...) is bool` 严格校验；invalid 旗标即使
  closed-trade 已解析仍披露；`actual_trade_ids=None` 回退 `set(joined)` 保旧调用语义。
- **A/B 重算（今日，只读）**：部署语义 vs 旧 open-trade 轴语义（existence 回退 closed
  键集）各跑一次 `main()`（OUT→/tmp）：
  - 经济块**逐臂逐字不变**：treatment assigned 147/resolved 127/unresolved 20/
    abandoned 52/closed 75/net −1646.17；holdout 46/41/5/0/41/−435.74。
  - verdict 双方 INSUFFICIENT，无翻转；顶层 diff 仅 `criteria` 内
    `assignment_integrity.{treatment,total}.open_trade_unresolved_n` 0→4（纯哨兵）。
  - 4 笔 open-only assignment（BA 11-23/GS 11-25/META 11-27/BABA 11-27）**全部
    CONFIRMED+open** ⇒ 旧语义本就 unresolved，守卫今日=纯保险；行为改变人群
    （全 ABANDONED+open）n=0。
  - FWD 全文件 entry_confirm n=200，非 bool still_triggers n=0 ⇒ 非法终态轴今日零影响。
  - 本次 new 与生产 OUT（11-28 06:37 部署版产物）除时间戳外**逐字一致**（可复现）。
- **边界披露**：settler 只修计量，**不平掉「弃单但有未平成交」的实际敞口**——敞口处置
  属退出账本/position monitor 职责，不在本两笔补丁范围（正确分工，非缺口）。

### 9.3 另一 agent 要求的四类边界 → 既有测试映射（无需补造）

| 要求 | 既有覆盖 | 今日状态 |
|---|---|---|
| 交错线程 | `test_stale_pending_snapshot_never_rebuilds_after_sweep_terminal`（确定性 pop→write 窄窗，fresh 刻意仍 PENDING，断言 tombstone 先于 fresh read 阻断 + forward 无第二终态行）+ `test_stale_pending_after_terminal_does_not_rebuild_with_real_db`（真 DB，清 tombstone 强制 fresh-read 防线） | 绿 |
| 真实重启孤儿 | `test_true_orphan_with_fresh_pending_still_restores_window` + `test_orphan_self_heals_after_restart_with_trace`（清 _TERMINAL）+ `test_orphan_heal_survives_db_failure`（DB 挂 fail-open） | 绿 |
| 未平成交 | settler ⑰⑱⑲⑳㉒（全弃单+open/冲突+open/holdout+open/closed 优先/main 接线） | 绿 |
| 非法终态值 | settler ㉑（None/"false"/"true"/0/1/[]）+ 缺键；gate fresh-read 未知态走 PENDING 同路径 | 绿 |

今日重跑：3 文件 129 绿；entry_confirm 全家族 7 文件 **148 绿**（gate/live_wiring/
direction_persistence/settler_integrity/chase_cap_evidence/fast_dispatch/observability）。
交错测试是**确定性顺序模拟**而非真多线程压测——单宿主拓扑下代表性充分（§9.1）。

### 9.4 残留边（披露，非合并阻断）

- **R1** tombstone→pop→DB write 顺序下，pop 与写库之间**进程崩溃**、或写库永久失败
  + TTL 1h 过期 ⇒ DB 仍 PENDING → 孤儿重建 → 第二生命周期。概率低（毫秒窗/本地
  sqlite）；settler dedup + closed ground truth 对由此产生的重复行计量鲁棒（纵深防御）。
  完全事务化修复非合并前置。
- **R2** tombstone TTL 过期/`_TERMINAL_MAX` 驱逐路径无显式测试（回落到已测的 fresh read）。
- **R3** `_evict_expired` 只 pop 不写终态 ⇒ 内存压力下 fail-open 重建，属既有设计，
  非重复终态源（被驱逐 arm 尚未判定）。
- **R4** `_PENDING`/`_TERMINAL` 无锁——GIL 原子 dict 操作 + 单宿主拓扑 + 复检行收窄
  TOCTOU；可接受。
- **R5** gate fresh-read 未知态未单独参数化测试（与 PENDING 共享 `not in tuple` 路径）。

### 9.5 前瞻效力读数（只读）

FWD 重复 assignment 组 n=7，**全部** 11-10/11-16/11-17 开盘窗（09:40–09:50 ET，
修复前）；其中 inst 5638 True→False 冲突组恰对应 integrity `terminal_conflict_n=1/
resolved_by_trade=1`。**部署重启（11-27 13:56 ET = 11-28 02:56 CST）后新写入重复行
n=0**（含 11-27 下午盘）⇒ 与补丁效力一致。样本仅 ~1.5 个交易日，是支持性证据非证明；
周一 11-30 起继续观察 `duplicate_assignment_n` 是否零增长。

### 9.6 合并就绪审计（技术可合并；动作须用户裁）

- ** ancestry**：两笔均在 `origin/main..HEAD`，NOT_IN_MAIN 复核不变。
- **文件重叠**：merge-base `244705657`；本支 35 文件 vs main-only（`9dac65aee`）4 文件
  （ADR DEB/collector script/test/handoff），**唯一重叠 = handoff.md**。
- **树级预演**：`git merge-tree --write-tree origin/main HEAD`（git 2.43.7，不动工作树）
  ⇒ **唯一冲突 = handoff.md 内容**（双方 prepend）；其余全部自动合并干净。
- **已验证的 checkout 阻断**：3 个「本支未跟踪、main 已提交」文件
  （`scripts/us_adr_context_collector.py`/`tests/test_us_adr_context_collector.py`/
  `docs/debates/DEB-20261128-us-adr-leg.md`）工作树 blob 与 main **逐字节相同**
  （hash-object 对比 YES×3）。隔离沙箱实测：git 2.43.7 对「未跟踪但内容相同」文件
  **同样拒绝 merge checkout**（case1 rc=1，"untracked working tree files would be
  overwritten"）⇒ 合并前须由**所有者/用户**处置这 3 个文件（内容与 main 相同，移除
  无信息损失，但属他人 WIP，本 agent 不动不提交）。
- **非阻断**：29 M + 6 ?? obsidian WIP 不在 main 改动路径上，合并不触碰；cron +2 行
  是活 crontab 非跟踪文件，无冲突。
- **建议顺序（供裁，未执行）**：① 所有者处置 3 个未跟踪 ADR 文件 → ② 合并（方向由
  用户裁；fix→main 使 main 反映已部署修复）→ ③ handoff 冲突保留双方条目按时间倒序。
  两方向均零 app/ 行为变更（main 批 record-only），**合并本身不需重启**。

### 9.7 裁决

**两笔补丁独立审查 PASS，技术可合并；无需改代码、无需补测试。** 合并是治理动作，
待用户裁 ①（含他人未跟踪 ADR 文件处置）。残留边 R1–R5 披露在案，非阻断。
本节不改变 §1–§8 任何裁决；A3/penetration/MAT 处置不变。

### 9.8 凭据与复跑

- 新脚本 `scripts/deb20261129_entry_confirm_patch_review.py`（只读；importlib 加载
  settler 模块非 app.*；OUT→/tmp；print-only）。
- 复跑：`PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python scripts/deb20261129_entry_confirm_patch_review.py`
  → `/tmp/entry_confirm_patch_review.log`（提交前复跑 `_precommit.log` diff identical）。
- 测试：`./venv/bin/python -m pytest tests/test_entry_confirm_*.py tests/test_settle_entry_confirm_assignment_integrity.py -q` ⇒ 148 passed。
- 合并审计：`git merge-tree --write-tree origin/main HEAD`（rc=1，仅 handoff 冲突）；
  blob 对比 `git hash-object <file>` vs `git rev-parse origin/main:<file>`；沙箱
  /tmp/merge_probe1.*（identical 未跟踪仍拒）/merge_probe2.*（different 拒）。
- 未做：真多线程压测、新变异测试（引原批 4 变异红→还原凭据 + 今日 148 绿）、合并动作。

## 10. 缺口二 A3 独立性合同：四类真值表已固定（2026-11-29 续批，只读，归一化待裁②）

### 10.1 范围与方法

兑现另一 agent 方案缺口二「**先固定**正常挑战/备用挑战/同模型自辩/缺字段四类真值表，
**再**归一独立性合同」的**前半**（真值表）。归一化属行为变更，须影子先行 + 用户裁②，
本轮**零行为变更、不注册影子、不合并、不改阈值/补分**。

- 三层按真实管线顺序 **merge → gate/adapter** 镜像（gate/adapter 消费 merge 输出，
  含 merge 改判后的 direction/score 与 debate_outcome 文案）。
- 镜像逐字对照行号（2026-11-29 读自仓外 skill 本体 `/root/.hermes/skills/deep-stock-analysis/scripts/`，
  **只读未改**）：`debate_state.py:31-58`（classify 优先级 1-8，ABSTAIN 先于 AGREE）；
  `llm_synth.py:3210-3217`（agreed 归一，DA_DEBATE_STATE_FIX 默认 1）、`3224`（sd）、
  `3293-3305`（升级谓词）、`3306-3330`（SKIP 文案）、`3331-3347`（真反向）；
  `signal_gate.py:386-435`（live conf/tier）、`414-422`（B2 抑制）；`adapter.py:191-254`。
- 新脚本 `scripts/deb20261129_a3_truth_table.py`（stdlib、print-only、glob+json 只读、
  不 import app.*、不连 OpenD/LLM/订单/拉数据）。Part A 合成枚举（score=7/conf0=中/state_fix=1）；
  Part B 历史发生数与 §3 同窗（10-28→11-27，22 天，742 checkpoint）。
- **镜像保真已对真实行抽验**：R8 US.CAT 10-28（confidence=中高、outcome="✅ 2模型一致(SKIP)"、
  agreed=False/state=ANALYST_SKIP）、R7 US.BA 10-29（明确反对文案/state=ABSTAIN）、
  R6 US.BABA 10-28（合法弃权文案/score=8）字段逐字吻合。

### 10.2 四类定义（+ 两个边界态）

| 类 | tier | fb | sd | 说明 |
|---|---|---|---|---|
| C1 正常挑战 | primary | F | F | T1 deepseek-v4.1-flash |
| C2 备用挑战 | fallback_independent* | T | F | T2 kimi-k2.6 / T3 glm-5.2（换家族） |
| C3 同模型自辩 | self_debate | T | T | T4 主模型 qwen（末位兜底） |
| C4 缺字段 | None/缺 | 缺→F | 缺→F | 历史行/非标准写入侧；三层 .get 默认 False |
| C0 无_debate | — | — | — | 挑战者全失败 `llm_synth:2671` 不 merge / `_fallback_synthesize:3619`→SKIP |

- 打标来源：`llm_synth:3073` sd **无条件写**、`3076` fb **仅非 primary 写**（故 T1 正常缺
  fb 键，非异常）；tier 自 v0.83/09-23 无条件写。C4 当前活代码成功路径**不产生**（sd 恒写）；
  窗内 tier=None n=0、sd 键缺 n=0、fb 键缺 n=0。

### 10.3 三层合同现状（独立性轴 / agreed 谓词 / 效应）

| 层 | 独立性轴 | 同向升级谓词 | 效应 |
|---|---|---|---|
| merge `llm_synth:3293` | **¬sd** | `(agreed ∨ verdict=="AGREE")` | conf_map 升 1 档 + outcome"✅2模型一致" |
| gate `signal_gate:395` | **¬fb** | `(agreed ∨ "AGREE"∈outcome.upper())` | 数值 +0.20 → tier |
| adapter `adapter:218` | **¬fb** | `(agreed ∨ "AGREE"∈outcome.upper())` | 数值 +0.20；score 差衰减 adapter-only(242-243) |

- **gate 内部轴不一致**：同向用 ¬fb(393)，SKIP-DISAGREE 抑制用 **¬sd**(414-422)。
- **子串死代码**：gate/adapter 的 `"AGREE"∈outcome` 当前恒不命中（outcome 文案全中文无
  ASCII AGREE；`llm_synth:3316-3321` 注释明示并**禁止写 DISAGREE 入文案**以免子串误命中）。
  故有效谓词实际只剩 `agreed`。
- **两套独立输出**：gate decision_conf/tier(386-435) 与 adapter voting_result confidence
  均从 0.50 起算（gate 386 / adapter 207），**不读 merge 中文 confidence 档**；后者另落
  raw_instruction/llm_self_conf 记录。**D1 分歧即 merge 中文档升而 gate/adapter 数值 conf 平。**
- gate v2 P0 影子(505-535，record-only 非 live) 同向 PARTIAL_AGREE +0.10 亦用 **¬fb** 轴；
  若将来转正，其独立性轴选择须与归一化合同一致（属另一待裁项，本轮不动）。

### 10.4 真值表（4 类 × 8 关系，合成枚举；格式 M升/G conf·tier/A conf）

| 关系 | C1 正常 | C2 备用 | C3 自辩 | C4 缺字段 | 分歧 |
|---|---|---|---|---|---|
| R1 同向 AGREE | Y/0.70优/0.70 | **Y/0.50中/0.50** | N/0.50中/0.50 | Y/0.70优/0.70 | **D1**(C2) |
| R2 同向 PARTIAL(raw=T) | N/0.50中/0.50 | N/0.50中/0.50 | N/0.50中/0.50 | N/0.50中/0.50 | — |
| R3 同向 DISAGREE | N/0.50中/0.50 | N/0.50中/0.50 | N/0.50中/0.50 | N/0.50中/0.50 | — |
| R4 真反向小分差 | N/0.35差/0.35 | N/0.35差/0.35 | N/0.35差/0.35 | N/0.35差/0.35 | — |
| R5 真反向大分差→SKIP | N/0.50SKIP/0.50 | N/0.50SKIP/0.50 | N/0.60SKIP/0.50 | N/0.50SKIP/0.50 | D2 余波(C3,不可执行) |
| R6 合法弃权 | N/0.70优/0.50 | N/0.70优/0.50 | N/0.70优/0.50 | N/0.70优/0.50 | **①**gate-only 抬升 |
| R7 DISAGREE+SKIP | N/0.50中/0.50 | N/0.50中/0.50 | **N/0.70优/0.50** | N/0.50中/0.50 | **D2**(C3) |
| R8 双 SKIP+verdict=AGREE | **Y**/0.50SKIP/0.50 | **Y**/0.50SKIP/0.50 | N/0.50SKIP/0.50 | **Y**/0.50SKIP/0.50 | **D3**(C1/C2/C4,不可执行) |

探针（固定 score=7/conf0=中，另注除外）：
- **②score 差衰减**（C1/R1，7 vs 3）：G=0.70优 / A=**0.685**（adapter −(4−3)×0.015，gate 无）。
- **legacy 回滚**（state_fix=0，R2 PARTIAL raw=T）：C1 Y/0.70优/0.70、C2 **Y/0.50中/0.50（D1 再现）**、C3 N/0.50中/0.50。
- **C0 无_debate**：三层一致 0.50/SKIP，无独立性问题。

### 10.5 三个分歧 cell + 两个已知非独立性差异

- **D1 同向 AGREE × C2**：merge 升（¬sd，T2/T3 换家族视为独立，09-18 设计意图）/
  gate+adapter 不升（¬fb，P1 07-10 旧轴）。同一指令中文档升而数值 conf 平。**历史 n=0。**
- **D2 DISAGREE+SKIP × C3**：gate B2 抑制用 ¬sd ⇒ T4 自辩**反而被 score/10 抬升**（0.70/优），
  T1/T2/T3 被抑制（0.50/中）；adapter 全 0.50。gate 同向轴(¬fb)与 B2 轴(¬sd)内部不一致。
  **历史 T4 臂 n=0**（窗内 self_debate tier=0）；D2 总人群 23=T1 21+T2/T3 2，均被抑制（无分歧物化）。
- **D3 双 SKIP+verdict=AGREE（第二谓词轴）**：merge 谓词含 `verdict=="AGREE"` 析取 ⇒
  agreed=False(ANALYST_SKIP) 仍升中文档（实例 US.CAT 10-28 confidence=中高）；gate/adapter
  子串死代码 ⇒ 不升。方向 SKIP 不可执行。**历史 n=184，可执行 0。**
- **① 合法弃权 gate 抬升 vs adapter 中性**（已知，gate 注释 381-385 自认）：全类，score≥6
  时实际改 conf/tier，窗内 **n=108**。非独立性轴问题，是 gate↔adapter 弃权分支差异。
- **② score 差衰减 adapter-only**（已知）：同向全类，diff>3 时 A 比 G 低 (diff−3)×0.015。
- **子串死代码隐患**：若未来 outcome 文案含 DISAGREE/PARTIAL_AGREE，`"AGREE"∈outcome` 变 True
  ⇒ 同向 ¬fb 类白捡 +0.20。merge 3316-3321 已设防，但合同本身脆弱。
- **legacy 回滚轴**：DA_DEBATE_STATE_FIX=0 ⇒ agreed=bool(raw∨verdict==AGREE)，PARTIAL raw=T
  升级；窗内敏感行 **n=221**（10-23 修复的保护人群）。回滚会重新引入 D1(C2) 并放大升级面。

### 10.6 历史发生数（与 §3 同窗，复核 + 新增）

- 742 checkpoint：tier primary 737 / fallback_independent 5 / self_debate 0 / tier=None 0；C0 n=0。
- 5 笔 fallback **全挑战者 SKIP**（R6 合法弃权 3 + R7 DISAGREE+SKIP 2）⇒ **D1 n=0**（复核 §3）。
- **D2 人群 23**（T1 21 / T2/T3 2），**T4 臂 0**。
- **D3 184** 全 (SKIP,SKIP,AGREE)，**可执行 0**（复核 §3）。
- ① score≥6 合法弃权 **108**；legacy 敏感 **221**。
- **结论：三个独立性分歧 cell 的历史物化数全为 0**（D1=0、D2-T4=0、D3 可执行=0）。
  A3 是合同正确性/未来鲁棒性问题，**不是已量到的盈利杠杆或已发生的错误分级**。与 §3/§8 一致。

### 10.7 归一化合同 DRAFT（待裁②，本轮零行为变更、不注册影子）

- **单一独立性函数（建议）**：`independent = tier ∈ {primary, fallback_independent,
  fallback_independent_nonthinking}`；tier 缺时回退 `¬fb`（保守处理 C4 历史行，避免
  pre-09-18 伪独立被当独立）。sd 存在时等价 ¬sd，但对缺字段更稳健。
- **单一 agreed 谓词**：`state == "AGREE"`（classify_debate 归一），删 merge 的
  `verdict=="AGREE"` 析取与 gate/adapter 的 `"AGREE"∈outcome` 子串（消除 D3 与死代码隐患）。
- **gate B2 抑制轴统一**到同一独立性函数（消除 D2 内部不一致）。
- **方向选择须裁**：统一到 merge 语义（¬sd，T2/T3 独立）⇒ D1 cell gate/adapter 改为升级
  （供给增加，但理由是合同正确**非供给目标**）；统一到 fb ⇒ B2 改为也抑制 T4（T4 行为变更）。
  两方向都改行为，须影子量化分级分布 + 用户裁，**不以增加供给为目标**。
- **若推进**：影子先行（record-only 对照现/归一 conf/tier），n≥30 ∧ ≥10 交易日，
  判据=分级分布差异 + 供给 + edge，停止=不可解释账实异常；D1/D2-T4 发生数 0 ⇒ **优先级可降**，
  不必为修而修。本轮不实施、不注册、不改阈值/补分。

### 10.8 裁决与凭据

- **真值表已固定**（四类 × 八关系 × 三层 + 两边界态 + 两已知差异 + legacy 回滚轴），
  **历史发生数已量**（三 cell 物化 0）。归一化属行为变更，待用户裁②（含第二谓词轴与 B2 轴）；
  优先级可降（发生数 0）。本节不改变 §1–§9 任何裁决；缺口一合并待裁①、MAT/EXT 12-21 §6
  待裁③ 处置不变。
- **凭据**：新脚本 `scripts/deb20261129_a3_truth_table.py`（stdlib/print-only/glob+json 只读/
  不 import app.*/不连 OpenD/LLM/订单/拉数据）；复跑 → `/tmp/a3_truth_table.log`（提交前复跑
  `_precommit.log` diff identical）；`py_compile`+`check_undefined_names`+`check_stale_index_guard` rc0；
  镜像保真抽验 R8 US.CAT 10-28 / R7 US.BA 10-29 / R6 US.BABA 10-28 字段逐字吻合。
- **未做**：归一化实施、影子注册、多线程/新变异、DB join 复算（§3 已做 sanity 89.2%）。

## 11. 缺口一合并执行 + 优化空间普查闭合（2026-11-29 续批，用户「授权你完善优化」）

### 11.1 授权与执行

- 用户「授权你完善优化」→ 按 §9 建议方向执行 **fix→main 合并**。merge `cf08f1c7e`
  （双亲 main `9dac65aee` + fix `a8948d333`），经临时 worktree `/tmp/ftseek-merge-20261129`
  提交推送 `origin/main`（`9dac65aee..cf08f1c7e`）。
- §9 所述「所有者先处置 3 个未跟踪 ADR 文件」阻断经 **worktree 路线消解**：不触碰所有者 WIP；
  C 批 handoff 自述同款 worktree 推 main 先例。主 checkout HEAD/WIP（38 项）原样，
  服务 active/running 启动时刻 11-28 18:00:53 CST 未变（**无重启**）。

### 11.2 安全证据链（零部署行为变更）

- main 侧 since merge-base `244705657` 仅 4 文件（ADR 三件套 + handoff）**零 app/**。
- **时间线疑点澄清**：`e09487efd` commit 时刻 18:03:04 晚于服务启动 18:00:53，但其 app/ 文件
  mtime 17:51:31–43 **早于**启动 ⇒ 重启加载的是该批工作区状态，commit 是事后记录；
  `d10df98da` mtime 02:52；`e09487efd..HEAD` 零 app/ commit；工作区 app/==HEAD
  ⇒ **运行代码 == HEAD app/ == 合并内容**，合并纯 SSOT 对齐。
- 合并树 vs 分支 diff 仅 4 个 main 侧文件，app/tests/scripts/config **逐字节一致**。
- 主 checkout 全家族 **148 passed**（`/tmp/merge_20261129_family_primary.log`）。
  worktree 内 1 红 = `test_main_uses_tail_objective` 打开未跟踪生产库 `data/ftseek_us.db`
  在干净 worktree 不存在（**环境因非代码回归**；未复制/软链生产库入 worktree，conftest 守卫防生产写）。
- handoff 冲突解析：保留双方时间倒序，C 批 03:50 插入 18:05 与 02:57 之间；
  412 = 分支 411 + main 独有 1，union-superset **零丢失**，无残留标记。

### 11.3 优化空间普查闭合（「优化」的诚实结论）

本轮普查安全非冗余优化空间，结论 = **受限，无新解锁盈利杠杆**：

- **成本/执行杠杆已被现役 RFC 覆盖**，贸然介入 = 撞车/重复：RFC-152（TCA spread 影子）/
  153（fade-short 开盘追价 cap）/163（入场滑点影子）/185（reprice quote-age 门）。
- `entry_cost_decomposition_latest.json`（n34，已核实）：exec→fill **−0.9bps ∧
  execution_optimal=true** ⇒ 限价 vs 市价已证伪（④段无可回收）；open→exec **+36.3bps** =
  唯一可回收段但由 RFC-153/163 覆盖；prev_close→open +57.1bps 不可回收（隔夜跳空）。
- `execution_tca_latest.json`（11-19，已核实）：gate_passed=false（filled 9<30、2 日<10）
  样本不足；planned_to_exec 121.84bps、exec_to_fill −3.14bps。
- **A3 归一化（②）**：§10 三 cell 历史物化 0 ⇒ 合同正确性非盈利杠杆，优先级可降；
  正式本体在仓外只读 skill（`/root/.hermes/...`），live 影子须改该体 = 受阻，须所有者授权。
- **MAT（③）**：§5 数据 BLOCKED（EFA/TLT/GLD 日线全缺）+ 预算包络 $1668 vs $10000
  差一个数量级；12-21 §6 与 EXT 竞争 C1/KR4 不并行。
- ⇒ 唯一已审查 PASS/就绪/零部署行为变更动作 = **本合并（已执行）**。其余杠杆均 gated，
  不新增门/不调阈值/不造第二套 MOM。

### 11.4 剩余裁决与日历（不变）

- ② A3 归一化影子：优先级可降（发生数 0）；须仓外 skill 本体修改授权 + 影子先行 + 用户裁。
- ③ 12-21 §6：MAT 命题包 vs EXT 盘前复活，竞争 C1/KR4，不并行。
- 日历：11-30 KR1 结算（不顺延）/ 12-02 RFC-213 首切片 / 12-15 MOM 再平衡 / 12-21 §6。
- 合并后状态：fix 分支 handoff 比 main 多本条记录（正常，下次合并平凡冲突）；
  3 个未跟踪 ADR 文件仍留主 checkout（main 已跟踪逐字节相同内容，所有者可安全处置，本 agent 不动）。

### 11.5 凭据与回滚

- **凭据**：merge `cf08f1c7e`；本节纯追加（§0–§10 逐字不动）；handoff prepend 本条；
  无 app/config/.env.us/注册表/crontab 改动，无重启，无订单/LLM/OpenD/拉数据。
- **回滚**：`git revert -m 1 cf08f1c7e`（main，纯 SSOT 对齐，运行服务不受影响）；
  本节 `git revert` 本 commit（纯 .md）。

### 11.6 勘误：RFC-163 状态（纠正 §11.3「现役」表述）

- §11.3 把 RFC-163 列为「现役 RFC 覆盖」**有误**。核实 `docs/decisions/` 文件头：
  **RFC-163 = rejected**（2026-10-23 用户裁「暂不立项；留档，不加代码/cron/字段」；
  OKR-2026-11 KR5 原文亦确认「RFC-163 未立项，不作为 live 前置」）。
- 准确表述：成本/执行杠杆由**已实施**的 RFC-152（Phase0 只读 TCA 台账+点差/报价年龄影子）/
  RFC-153（FADE_SHORT 开盘禁追门，SIM 启用）/ RFC-185（re-price 报价陈旧度门，SIM 2026-11-06）覆盖；
  **RFC-163（通用入场滑点影子）已被裁 rejected，非现役**。
- 含义修正：open→exec +36.3bps 段中 FADE_SHORT 追价（planned_to_exec 162bps）归 RFC-153、
  陈旧报价归 RFC-185；残余 PULLBACK_LIMIT 滑点（89.56bps）**无现役影子覆盖**（163 被拒），
  但重提须**新证据推翻原拒裁**（原拒因：剂量反应非单调/中位近零/尾损主导/102 缺字段/10bps 恰 t 峰值），
  仍 gated——by rejection，非 by active coverage。§11.3「无新解锁盈利杠杆」结论不变，理由表述以此为准。

## 12. KR1 11-30 结算就绪核查（2026-11-29 续批，只读预览 as-of 11-27，非官方结算）

> 明天 11-30（周一 ET 交易日）是 §5 结算日，**不顺延**。本节用 §12.7 唯一取数入口判分器
> 以最新已完成 ET 交易日 11-27（感恩节 11-26 休市、11-27 半日、11-28/29 周末）取**结算前预览**，
> 核装置/数据/判据就绪。**不是**官方 11-30 结算，不预判/不替代明天读数。

### 12.1 装置就绪（PASS）

- 契约测试 `tests/test_okr_2026_11_scoring.py` **52 passed**（OKR §12.7 记 46 例，现已增至 52，全绿）。
- `okr_2026_11_scoring.py --as-of 2026-11-27 --json` rc0，`warnings=[]`，fail-close 完好。
- A9/A10 双口径并列：`a9_excluded_n=0`、`a10_excluded_n=0`（KR5 双口径满足）。
- 字段覆盖 100%：gross/fee/net `missing_n=0`、KR2 `mfe_missing=0`（≥95% 数据质量门满足）。

### 12.2 预览读数（as-of 11-27，官方明天 as-of 11-30 会纳入周一新已平行）

- **KR1 主口径**（DA·≥11-01·A9 干净）：**n=147≥120**（功效足）；毛 **−21.00** / 费 **+9.66** /
  净 **−30.66 bps/笔**；日聚类 mean −53.92、t −1.775、**MDE80=85.09**、CI80 **[−92.84, −14.99]**
  含0=**false**；verdict **NOT_MET**（点估计 ≤0）。
- **不回归 nuance**：净 −30.66 低于前进基线 −2.25 达 28.41bps，但 **28.41 < MDE80 85.09 ⇒ 不可分辨**，
  判分器原文「不得宣称已回归」。（vs 0 显著为负 ≠ vs −2.25 基线可分辨，两比较不同。）
- **§12 P1 cohort 拆分**（方案 B，11-17 模型切换）：pre（qwen3.7-max）n107 净 −27.07 CI[−46.34,−15.11]
  含0=false 功效足；post（qwen4-max）**n40<120** 净 −42.18 CI **[−205.64, +12.78] 含0=true** 功效不足。
- **KR2 MET**：死单率 **21.77% ≤23.0%**（margin +1.23pp，A11 落库 mfe_pct<0.3，mfe_missing=0）；
  死单笔均 −95.80 vs 活单 +9.52。
- **KR5**：warnings=[]、`kr5_disclosure_complete=true`。
- **structure 尾部**：OVERNIGHT_GAP_STOP n11 **−$2508.65**（−572.84bps）最大出血、SL_INITIAL n14 −$1503.35；
  SL_TRAIL_LOCK n38 +$1143.65、SL_BREAKEVEN n65 +$555.33。尾部族入场/出场修法已被 C11/C12/C14/C15/C16/C17 终局证伪。

### 12.3 结算 vs pivot 区分（不得混淆）

- **§5 11-30 结算不顺延**：`section12.settlement.deferred=false`，原文「§12.6：§5 未被 §12.4 裁决顺延，
  agent 不得类推」；`pivot_ruling.settlement_date_deferred=false`。
- **§6 pivot（三选一）顺延**：`pivot_ruling.ruled=B`（2026-11-18）、`pivot_population=post`、
  `defer_to=post_n_ge_120_or_dec_kickoff_whichever_first`、`threshold_changed=false`；
  post_projection gate_date_range **[12-14, 12-21]**、planning **12-21**（post 速率 5.0/日 vs 整窗 7.74/日并列）。
- 即：明天照常结算（KR1 未达标如实报），换类别三选一留到 12-21（post n40<120 功效不足）。

### 12.4 预期 11-30 结论（预览，非官方）

- 按当前数据明天 §5 结算：**KR1 未达标**（点 ≤0 且功效足，属§5「未达标」非「不算失败」）；
  KR2 MET；KR5 零违规；不回归 **不可分辨**（不得宣称已回归）。
- caliber 注：as_of 仅供评估/外推，**不设 trade_date 上界**，新已平行自动进入重跑 ⇒
  明天 as-of 11-30 会纳入周一交易；**须确保周一交易结算入库后再跑结算**（settler cron）。

### 12.5 就绪缺口（flag，明天结算前须闭合）

- **KR4 合规判分器不算**：`okr_2026_11_scoring.py` 无 KR4 块；`okr_status.py` 的 KR4 是旧 OKR-2026-09
  四锁/IC，**与现行 OKR-2026-11 KR4（并行实验≤5）不同源**。注册表原始 `OBSERVING=69`（另 KILLED48/
  SUPERSEDED4/GRADUATED2）含大量 record-only 测量影子，**≠ KR4「与净期望直接相关并行实验」数**。
  11/07 已盘点≤5；**明天结算前须 curated 复核当前活跃实验清单≤5**（本 agent 未做该盘点，非判分器可算，
  不据原始计数断言达标/违规）。§5 达标须 KR4 合规 ⇒ 此为结算前置项。

### 12.6 凭据与回滚

- **凭据**：判分器输出 `/tmp/okr_1129_readiness_1127.json`（as-of 11-27）；契约 52 passed；
  本节 + §11.6 纯追加（§0–§11.5 逐字不动）；handoff prepend 本条。无 app/config/.env/注册表/crontab 改动、
  无重启、无订单/LLM/OpenD；DB 全程 mode=ro。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。

### 12.7 KR4 curated 盘点已执行（只读）+ §12.5 勘误：超编未收敛，合规未成立

> 兑现 §12.5 flag「明天结算前须 curated 复核活跃实验≤5」。本轮**已做**该盘点（只读 importlib
> 加载注册表，stdlib-only，无 refresh_counts/无写入/无退役）。结论与 §12.5 的乐观表述相反，
> 须先勘误再给明天结算的诚实 KR4 输入。

**勘误（纠正 §12.5「11/07 盘点≤5」）**：该表述两处失实——
1. 盘点**不是 11/07 完成**：OKR §4 要求 11/07 前完成 94 项盘点，但 11 月初 handoff 明记
   「KR4 超编另账（OBSERVING 67 vs ≤5），且『11/07 前完成 94 项盘点』**未见落档**」；
   实际盘点完成于 **11-14**（DEB-20261114-KR4-consolidation §1）。
2. 盘点结论**不是≤5**：11-14 实测 OBSERVING 61 = 16 PERMANENT_MEASURE + **~40 活跃实验
   （超编 ~8×）** + 7 挂账。用户 11-14「同意」批准的 **KEEP ≤5 是目标定案，不是已达成状态**；
   24 条 A 类退役候选逐项六面审计**全部命中活跃消费方 ⇒ 全 STOP**，须逐项路由 staged 推进，
   本批不 mass-delete/不 mass-KILLED/不摘 cron（DEB-20261114 §8）。

**最新 curated 基线（11-22 F5，DEB-20261122-trading-system-full-chain-and-survival-review §14，
主线程 AST 复核）**：120 项 = 66 OBSERVING / 48 KILLED / 2 GRADUATED / 4 SUPERSEDED；
66 中 26 不可裁理由（19 永久 + 7 冻结/门）、~38 有毕业门。**KEEP5 占满 5 名额**；
**超编在采候选 5**（entry_confirm_forward / be_half_at_arm_d / s1_short_after_open /
thesis_management_shadow / exit_session_window）归属待用户路由；**A 类 ~24 闭轴仍采未路由，
不能算腾位**；da_event_prompt_canary UNKNOWN（注入开/记录停）须查。F5 明示「不能据此裁 KR4
或退役；KEEP5 之外名额归属须用户裁」。

**本轮 11-29 只读复核实测**（`/tmp/kr4_inventory_1129.log`）：
- TOTAL **123** = OBSERVING **69** / KILLED **48** / GRADUATED 2 / SUPERSEDED 4。
- vs F5 增量 **+3 全为 11-27 新建** USER_ADJUDICATION record-only 供给面影子
  （ext_blacklist_guard / ext_afterhours_halfday_guard / hk_us_linkage_context），
  **零 KILLED 变迁（48=48）、零退役**——11-22 以来无任何名额收敛动作。
- 69 现役机械分桶：**19 PERM**（no_adjudication_reason=PERMANENT_MEASURE，不占名额）
  + **3 DORMANT**（设计内休眠，sim 永不写）+ **10 OTHER_HOLD**（6 A 类冻结/门 + 3 新
  USER_ADJUDICATION + 1 NO_CRITERIA sltp_verify）+ **37 EXPERIMENT**（有毕业门、无挂账理由）。
- 37 EXPERIMENT = **KEEP5** + **超编候选 5**（逐一核实仍 OBSERVING）+ B 类测量/审计 8
  （转 PERM 未执行）+ A 类闭轴 ~18 + ticket_size_breakeven（mechanical_certain 已结案 stale）。
  A 类合计 ~24（18 EXPERIMENT + 6 OTHER_HOLD）与 F5 一致。

**curated 结论（与 F5 同口径，对分类选择稳健）**：**KR4 ≤5 合规截至 11-29 未成立**。
KEEP5 占满；超编候选 5 **全部与净期望直接相关**（降大亏/BE 退出/空头时点/thesis 管理/退出窗口），
即便不计 A 类闭轴与 B 类测量，**KEEP5 + 5 = 10 > 5**。超编自 11-14 KEEP5 批准已 15 天未收敛，
且 s1_short_after_open（11-15）/ thesis_management（11-18）在批准后新登，进一步超编。
名额归属 + A 类路由**仍待用户裁决**（agent 不得自行 KILLED/退役/豁免）。

**对明天 §5 结算的含义**：
- §5「未达标」含「KR4/KR5 出现违规」。KR1 已 NOT_MET ⇒ **总结论未达标与 KR4 无关地成立**。
- 但结算报告须**诚实披露 KR4 = 超编未收敛、合规未成立**，不得以「11/07 盘点≤5」宣称合规。
- 「超编待路由」算 §5「违规」还是用户已批的 staged 过渡态，属**用户裁决**，非 agent 可类推；
  本轮只给证据与 flag，不替用户定性。canary UNKNOWN 仍未解（OBSERVING/no-hold/last_eval=None），
  另查项，不阻断结算但须披露。

**凭据**：`/tmp/kr4_inventory_1129.log`（importlib 加载 `app/playbook/shadow_registry.py`，
stdlib-only，先注册 sys.modules 再 exec_module 解 dataclass 解析；**未调 refresh_counts**，
current_n≡0 已披露，status/created/no_adjudication_reason 为磁盘真值）；F5 数字引
DEB-20261122 §14 + handoff 11-22 条；11-14 盘点引 DEB-20261114 §1/§8。本节纯追加
（§0–§12.6 逐字不动）；handoff prepend 本条。无 app/config/.env/注册表/crontab 改动、
无重启、无订单/LLM/OpenD/拉数据；DB 未触（注册表为 .py 非 DB）。
**回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。

## 13. KR4 名额收敛裁决简报（2026-11-29 续批，只读逐件取证，呈裁非执行）

> 用户「授权 下一步」。明天 11-30 官方结算须等周一交易入库（今天周日休市无法提前），
> 故现在可推进且卡关键路径的下一步 = **KR4 名额收敛裁决**（自 11-14 KEEP5 批准悬置 15 天，
> 既是明天结算 KR4 披露前置，也是 12-21 §6 MAT/EXT 竞争名额前置）。本节把 §12.7 的
> 「待用户裁」推进到**逐件证据 + 分级处置建议 + ≤5 算术**，供用户一件件拍板。
> **纪律：本节是建议非裁决；本批零注册表写入/零 KILLED/零退役/零 config/cron 改动**，
> 执行须用户逐项批准 + 落档 + 退役走六面零引用（A 类命中活跃消费方=STOP，不 mass-batch）。

### 13.1 逐件取证（`_count_samples` 纯读真实样本量 + 产物 mtime，`/tmp/kr4_routing_evidence_1129.log`）

**KEEP5（用户 11-14 已批，全 OBSERVING）**

| id | n/min_n | 产物 mt | 状态判读 |
|---|---|---|---|
| da_frequency_cap_pivot_shadow | 0/30 | 11-14 | RFC-209 前瞻 cohort 11-16 起攒日，n≥30 日≈**12-28** 决策；真开放 |
| fee_gate_shadow | 405/30 | 11-28 | 样本远超门、在采；费地板候选门净期望测量，** ripe 待 eval** |
| execution_tca_spread_shadow | 124/30 | 11-28 | RFC-152 **Phase0 只读 TCA 台账**，性质偏测量基建（见 §13.3） |
| risk_size_tier_forward | 135/30 | 11-28 | RFC-155 前瞻仓位分层，在采，真开放 |
| budget_p3_sizing | 50/60 | **11-07** | 未达门且 **mt 停 22 天**，须 eval/refresh 核是否断采 |

**超编候选 5（全 OBSERVING，全净期望相关，名额归属待裁）**

| id | n/min_n | 产物 mt | 状态判读 |
|---|---|---|---|
| entry_confirm_forward | 127/60 | 11-28 | **11-05 用户裁重开**（RFC-158），与刚合并缺口一直接相关，活跃 ripe |
| be_half_at_arm_d | 80/30 | 11-28 | D 臂 BE 减半（breakeven_shadow_settle D 节+cron 06:38），活跃 **ripe 待结算** |
| s1_short_after_open | 4/40 | 11-17 | B23 11-15 预注册，**14 天仅 4 样本**，慢、远未熟 |
| thesis_management_shadow | 1/30 | 11-28 | 11-18 新建，**仅 1 样本**，极 young |
| exit_session_window | **0/20** | 11-25 | 11-04 建，**25 天零样本**、stale_expected，疑似设计休眠/断采 |

**B 类测量/审计 8（DEB-20261114 §3B 早建议转 PERM，未执行）**

| id | n/min_n | mt | 备注 |
|---|---|---|---|
| blocked_exit_opportunity | 174/30 | 11-27 | 被阻退出机会测量 |
| instruction_conflict_shadow | 24/5 | 11-09 | eval=None（NO_EVAL_SCRIPT），指令冲突测量 |
| futu_channel_capital_flow | 1362/540 | 11-28 | FAIL_INTERIM 08-29（ic 0.051/t 0.595），测量继续 |
| futu_channel_ofi_baseline | 5168/600 | 11-28 | OFI 基线测量 |
| ssr_shadow_daily | —/30 | 11-29 | SHORT 日标记测量（BACKFILL_DONE 09-01） |
| da_blocked_cf | 368/50 | 11-28 | 被阻信号反事实测量（KEEP_SAMPLING） |
| penetration_shadow | 338/20 | 11-28 | 穿透 LLM 测量（B17 KEEP_SAMPLING） |
| **da_event_prompt_canary** | 32/30 | **11-13** | **UNKNOWN**：n≥30 但记录停 16 天，F5 flag 注入开/记录停，**须先查非简单转 PERM** |

**已结案/挂账**：ticket_size_breakeven n=—/30、mt **10-03（停 57 天）**、stale、
mechanical_certain 机制已结案无攒样判据 ⇒ 干净 KILL 候选。

### 13.2 分级处置建议（建议非裁决）

- **Tier 1 干净动作（低争议，建议批准）**：
  1. B 类 **7 条转 PERMANENT_MEASURE**（blocked_exit_opportunity / instruction_conflict_shadow /
     futu_channel_capital_flow / futu_channel_ofi_baseline / ssr_shadow_daily / da_blocked_cf /
     penetration_shadow）——测量基建非净期望实验，DEB-20261114 §3B 原建议；canary 除外。
  2. **ticket_size_breakeven → KILLED**（mechanical_certain 结案、stale 57 天、无攒样）。
  3. **exit_session_window → 先核 n0 根因**（设计休眠?断采?）再 KILL 或转 dormant/PERM；25 天零样本不宜占实验名额。
- **Tier 2 先查后裁**：da_event_prompt_canary UNKNOWN（注入开/记录停）另查，不并入 Tier 1。
- **Tier 3 真名额取舍（用户必须拍板，见 §13.3）**：entry_confirm_forward / be_half_at_arm_d
  活跃 ripe 值得留；s1_short_after_open（n4 慢）/ thesis_management（n1 young）建议**暂缓采集、
  腾位后重新预注册**（young 低机会成本）；KEEP5 组成是否调整见 §13.3。
- **Tier 4 A 类 ~24 闭轴路由（staged 工程，非一次裁决）**：DEB-20261114 §8 逐项六面全命中
  活跃消费方⇒全 STOP，须路由生产消费方/lexicon→真停采→观察一周→退役；**不 mass-KILLED**。
  这是实验桶最大占用（37 中 ~18），建议先推 lexicon-only（factor_neg_edge / confidence_tier_gate，
  §10 已起步）。**A 类未路由前仍占名额（F5 定论），不能算腾位。**

### 13.3 ≤5 算术：不存在无痛收敛，名额分配须用户裁

即便 Tier 1 全批（B7 转 PERM + ticket KILL + exit_session_window 处置），**核心超编仍在**：
KEEP5 + 活跃前瞻 entry_confirm_forward + be_half_at_arm_d = **7 > 5**。三条可选路径（呈裁）：

- **路径甲（重分类 KEEP5 中测量项，推荐）**：execution_tca_spread_shadow（RFC-152 Phase0 只读
  TCA 台账）+ fee_gate_shadow（费地板测量）性质偏测量基建 ⇒ 转 PERM；KEEP3（da_frequency_cap /
  risk_size_tier_forward / budget_p3）+ entry_confirm_forward + be_half_at_arm_d = **5**。
  代价：**重开用户 11-14 KEEP5 组成**（fee_gate/execution_tca 原被批为实验），须用户重新批准；
  budget_p3 mt 停 22 天须先 eval/refresh 核断采。
- **路径乙（保 KEEP5 不动，砍活跃前瞻）**：KILL/暂缓 entry_confirm_forward + be_half_at_arm_d。
  代价：浪费 n127/n80 已攒活跃样本、与 11-05 重开裁矛盾，**不推荐**。
- **路径丙（用户批临时上限=7 + 日落）**：保 KEEP5 + 2 活跃前瞻，待 be_half/entry_confirm 结算后
  回落 ≤5。代价：违反严格 ≤5，须用户显式豁免 + 明确日落日，**非默认**。

**无论哪条，A 类 ~24 闭轴路由是独立工程前置**——不路由则实验桶永远 >5。§6 12-21 MAT/EXT
竞争新名额前，须先经 Tier 1 + Tier 3 + Tier 4 腾出空位（C1 至多一个新入场假设）。

### 13.4 呈裁项（用户拍板后本 agent 才执行，逐项落档）

1. Tier 1 三动作是否批准（B7 转 PERM / ticket KILL / exit_session_window 先查根因）。
2. Tier 3 名额分配选甲/乙/丙（甲须重批 KEEP5 组成；丙须显式豁免+日落）。
3. s1_short_after_open / thesis_management 是否暂缓采集腾位。
4. Tier 4 A 类路由优先级与责任人（staged，先 lexicon-only）。
5. canary UNKNOWN 另查授权。

### 13.5 凭据与回滚

- **凭据**：`/tmp/kr4_routing_evidence_1129.log`（importlib 加载注册表，`_count_samples` 纯读
  真实 n + 产物 mtime；未调 refresh_counts/未迁状态/未写盘）；处置建议引 DEB-20261114 §3B/§8/§10、
  DEB-20261122 §14（F5）。本节纯追加（§0–§12.7 逐字不动）；handoff prepend 本条。
  无 app/config/.env/注册表/crontab 改动、无重启、无订单/LLM/OpenD；DB 未触。
- **未验证**：budget_p3/exit_session_window 断采 vs 设计休眠未定根因（仅 mtime+n 推断）；
  canary 注入开/记录停未查；A 类逐项六面本批未重跑（引 11-14 定论）；路径甲重分类是否成立
  须用户裁（fee_gate/execution_tca 实验 vs 测量定性非 agent 可独断）。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。

## 14. 三处「须先查根因」核查闭合（2026-11-29 续批，只读取证，纠正 §13 推断）

承接用户「继续」。§13.5 把 budget_p3 / exit_session_window / canary 三件标为「断采 vs 设计休眠未定根因／
注入开记录停未查」。本轮逐件磁盘取证 + 注册表纯读探针，**三件根因全部定论**，其中两件纠正 §13 的
「疑似断采」推断，canary 是真正的测量缺口（且比 §13 设想更紧迫）。**零行为变更、无重启、无注册表写入、
无 flag 翻转、无评估器重跑（重跑会写影子产物）、无代码修复、DB 未触（注册表为 .py）。**

### 14.1 exit_session_window：不是断采，是慢实验 ＋ 一个真实的计数显示 bug（纠正 §13「25 天零样本疑似休眠/断采」）

- **采集活着**：config `playbook.exit_session_window_shadow_enabled: true`（unified_config.yaml:1137，
  模块 `_enabled()` 真门控）；写方 `app/playbook/exit_session_window_shadow.py` 接线
  `pipeline_parts/exit_monitor_flow.py:840`（exit_reason 判定后／真实平仓前，try/except 隔离，record-only，
  记完照常平仓）。数据文件 `data/shadow/exit_session_window_shadow.jsonl` **4 条真实记录／4 个不同 ET 日**：
  11-05 US.ALB SL_BREAKEVEN、11-11 US.NET SL_TRAIL_LOCK、11-16 US.PDD SL_TRAIL_LOCK、11-25 US.BABA
  SL_TRAIL_LOCK，全 `rth_open`。事件本身窄（隔夜仓 ∧ BE/trail 退出 ∧ 开盘窗）⇒ 自然慢累积，
  `stale_expected=True` 恰当。**不是断采、不是设计休眠。**
- **n=0 是计数 bug，不是零样本**：`count_mode="distinct:(date_et,symbol,exit_reason)"` 是**复合键**，
  但 `_count_samples`（shadow_registry.py:5310）的 `distinct:` 分支只做 `fld=count_mode.split(":",1)[1]`
  再 `row.get(fld)`——把整串 `"(date_et,symbol,exit_reason)"` 当**单个字段名**查，每行 `.get` 返回 None，
  `seen.discard(None)` 后 `len=0`。手工按三元组去重实测 **distinct=4**。全注册表**仅此一条**用复合
  distinct 键（line 4442），故 bug 影响面=本条。`_count_samples` 纯读探针返回 0（`/tmp/kr4_rootcause_probe_1129.log`），
  磁盘真值 4。**这是测量显示层缺陷（低报真实样本），不是采集断流。**
- **处置建议（非裁决）**：合法慢实验，**不应以「断采/坏了」为由干净 KILL**。是否留是价值判断
  （4 条/4 日 vs min_n=20 ＋ 毕业须≥10 交易日，远未达门、产出低），不是缺陷。计数 bug 的修复属
  `shadow_registry.py` 代码变更（测量层行为变更）⇒ **须用户裁 ＋ 影子先行，本 agent 不独断改**。
- **KR4 含义**：仍占一个实验名额、仍 OBSERVING；把显示从 0 纠正到 4 **不改变超编算术**（§13.3 仍成立）。
  §13.1「n0/20 25 天零样本 stale」与 §13.2「先核 n0 根因再 KILL」据此修正：根因已明=慢实验＋计数 bug，
  不是「零样本待查」。

### 14.2 budget_p3_sizing：不是断采，是按需评估快照未重跑（纠正 §13「mt 停 22 天须核断采」）

- **生产帽持续生效**：`config_key="playbook.admission.max_open_risk_pct"` 是**生产键**，
  unified_config.yaml:1925 `max_open_risk_pct: 4.0`（2026-10-31 用户「笔数太少」知情裁，三道帽同时生效：
  组合在险总帽／名义下限 $5,500／止损宽度上限 8%）。这是**已上线的生产行为变更**，不是待毕业实验。
- **快照 stale ≠ 断采**：写方 `scripts/budget_p3_eval.py`，`eval_on_demand=True`、`last_evaluated=None`、
  **无 cron**。产物 `data/shadow/budget_p3_latest.json` mt **11-07**T07:54，`count_mode="json_key:live.n"`
  ⇒ n=50（探针实测）。mt 停 22 天 = **评估快照未重跑**，生产帽在此期间持续生效，**不是采集断流**。
- **处置建议（非裁决）**：重跑评估（只读）即可刷新快照，非缺陷。它是生产仓位控制，倾向 KEEP／或按
  「已上线生产行为」另类路由（非纯前瞻实验），定性属用户裁。§13.1「须 eval/refresh 核是否断采」据此
  修正：根因已明=按需评估未重跑，生产帽活着。

### 14.3 da_event_prompt_canary：真正的测量缺口——活跃已批生产 Prompt 注入的安全监控停摆 16 天（纠正 §13「UNKNOWN，非简单转 PERM」）

**这是三件里唯一真正的风险项，且性质比 §13 设想更紧迫：不是「记录停的休眠影子」，而是「治疗在跑、
安全仪表停摆」。**

- **治疗是活跃、已用户批准的生产行为变更（非 record-only）**：RFC-208 文件头
  `status: canary_quality_passed_pending_forward_economics`、`approved_by: 用户「请确认如何直接接入，今晚验证效果」`
  （11-13）。`DA_EVENT_CONTEXT_INJECT=1`（.env.us:221）**且运行服务 env 同值**（MainPID 299974，
  `/proc/.../environ` 三 flag 全 1：SHADOW=1/INJECT=1/PREEXECUTE=1）。注入模块
  `app/event_stream/da_prompt_injection.py` 自述 `advisory_only=True / record_only=False`（直接改生产 DA Prompt）。
- **注入确在每日生产批次生效**（只读 checkpoint `_event_context` 实测）：
  - 11-27：32/32 卡 `injected=True`（brief_id `0ed9693974979b9a6dd0`、injection_hash `91dcbd0b103f`，与当日新鲜简报一致）；
  - 11-24：36/36 `injected=True`；
  - 11-25：35/35 `injected=False` reason=`brief_date_mismatch`（**结构 fail-close 正确行为**，简报非当日不注入）。
  简报写方 cron `30 6 * * 1-5`（`da_event_context_shadow.py --execute`）活着，简报新鲜（mt 11-27T19:30，as_of 11-27T11:30 UTC，status OK）。
  ⇒ **治疗端结构安全（过期/非当日/未校验简报不注入）持续生效且行为正确。**
- **安全仪表停摆**：canary 验收器 `scripts/da_event_inject_report.py`（`eval_on_demand=True`、**无 cron**）
  正是 RFC-208 / handoff 11-13 下一步定义的**kill-switch 监控器**（ungrounded ID／重复订单／绕门／
  valid_card 或 research_complete 率较 control 跌 >5pp ⇒ 立即置 0）。它**最后一次运行 11-13**
  （`--date 2026-11-13`，check_count=1，status=WARN/canary_pass=True，产物 mt 11-13T22:23）。
  其姊妹新鲜度监控 `da_event_preexecute_shadow`（PERMANENT_MEASURE，亦 on-demand 无 cron）**同样停 11-13**
  （mt 11-13T22:25，n=3）。crontab 有别的影子 eval bundle（ue_tier/gap_chase_gate/da_blocked_signal_cf），
  **唯独没有这两个**；cron 注释甚至明写「eval_script 从未挂 cron」是已知模式。
  ⇒ **11-13→11-29 共 16 天，注入每日改生产 Prompt，但 grounding／质量-vs-control 的 kill 条件无人复核。**
- **n=32≥30 是误导**：`count_mode="json_key:metrics.injected_count"`=32 来自**单日 11-13**（check_count=1）。
  毕业门须 **≥30 position-event pairs ∧ ≥10 ET 日 ∧ 费后经济评估**（registry graduation_criteria）。
  日数轴只测了 1 天（远未 ≥10），且仪表停摆 ⇒ **canary 既不接近毕业，也不是「样本够只差经济评估」**。
- **处置建议（非裁决，本 agent 不独断执行）**：
  1. **不 unilateral 置 0**：治疗已用户批准、结构 fail-close 正确，翻 flag 是行为变更须用户裁。
  2. **不转 PERM**：毕业门未达（日数轴＋经济评估），registry 明写「任何转常态生产须用户另裁，不自动晋级」。
  3. **建议用户授权重跑 canary 验收器**（对 11-24/11-27 等近日批次，只读 re 生产、零付费调用、零生产写，
     仅写 canary 影子产物）以刷新安全测量、复核 kill 条件；姊妹 preexecute 同步重跑。**重跑会写影子产物，
     属测量层动作，本批未执行，呈用户授权。** 若重跑发现 ungrounded ID／率跌 >5pp ⇒ 按 RFC-208 立即置 0。
  4. 中长期：这两个安全仪表是否挂 cron（避免再次停摆）属行为变更，须用户裁 ＋ 落档。
- **KR4 含义（特殊名额）**：RFC-208 §1 明写「本项占用 11 月 **C1 唯一新入场假设**」——canary 占的是
  C1 假设名额，**不是可因超编被 KILL 的普通实验**，其路由绑定 RFC-208 前瞻经济评估。§13.3 超编算术
  应把 canary 当 C1 假设位单列，不与 KEEP5＋超编候选混算。§13.1「UNKNOWN…须先查非简单转 PERM」据此
  修正：根因已明=活跃已批治疗＋安全仪表停摆，处置=授权重跑监控（非 KILL/非 PERM）。

### 14.4 对 §13 的净修正与新增呈裁项

- **§13.1/§13.2 修正**：exit_session_window 与 budget_p3 的「疑似断采/须核断采」均**证伪**——前者是慢实验
  ＋复合 distinct 计数 bug（真实 4 条），后者是按需评估快照未重跑（生产帽活着）。两者都**不是干净 KILL
  的「坏了」候选**。canary 从「UNKNOWN 待查」升级为「**活跃已批生产治疗的安全监控停摆 16 天**」，是
  三件中唯一须优先用户关注项。
- **§13.3 超编算术不变**：exit_session_window 纠正显示 0→4 不改其 OBSERVING/占名额事实；canary 单列 C1 位。
  KEEP5＋entry_confirm＋be_half=7>5 的核心矛盾仍在，路径甲/乙/丙仍待用户裁。
- **新增呈裁项（在 §13.4 五项之外）**：
  6. **canary 安全仪表重跑授权**（对近日批次重跑 `da_event_inject_report.py` ＋ preexecute，只读 re 生产、
     写影子产物）——**建议优先**，因这是活跃生产 Prompt 变更的 kill 监控缺口；是否随后挂 cron 另裁。
  7. **`_count_samples` 复合 distinct 计数 bug 修复授权**（shadow_registry.py 测量层代码变更，影响
     exit_session_window 显示 0→4；须影子先行＋用户裁，本 agent 不独断改）。
- **诚实边界**：canary 治疗端结构 fail-close 活着且正确（11-25 mismatch 正确跳过），故风险**有界**——
  停摆的是 grounding/质量-vs-control 这层 kill 监控，不是「注入失控」。不夸大为「生产事故」，也不淡化
  为「无关休眠」。

### 14.5 凭据与回滚

- **凭据**：`/tmp/kr4_rootcause_probe_1129.py`＋`.log`（importlib 加载 shadow_registry.py，先注册
  `sys.modules["shadow_registry_ro"]` 解 dataclass；`_count_samples` 纯读，未调 refresh_counts/未迁状态/未写盘）；
  checkpoint 注入实测（11-27/11-24/11-25 `_event_context.injected`/reason/brief_id）；简报 mt＋as_of；
  运行服务 `/proc/299974/environ`；crontab grep；RFC-208 文件头＋handoff 11-13 下一步（line 1483）；
  config 1137/1925；数据文件 exit_session_window.jsonl（4 条）/budget_p3_latest.json（mt 11-07）/
  canary latest.json（mt 11-13，metrics.injected_count=32）/preexecute latest.json（mt 11-13）。
  本节纯追加（§0–§13.5 逐字不动）；handoff prepend 本条。
- **未验证/未做**：canary 验收器**未重跑**（写影子产物，呈用户授权）；计数 bug **未修**（代码变更须裁）；
  近日批次 grounding/质量 kill 条件**未复核**（待重跑）；A 类逐项六面本批未重跑（引 11-14 定论）；
  路径甲 fee_gate/execution_tca 实验 vs 测量定性仍须用户裁。无 app/config/.env/注册表/crontab 改动、
  无重启、无订单/LLM/OpenD/拉数据；DB 未触。他人 WIP（38 项）未触碰未提交。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。

## 15. 路径甲取证勘误：fee_gate / execution_tca 是已批开放轴实验，不是「测量项」（纠正 §13.3 推荐）

承接用户「继续」。§13.3 推荐路径甲（fee_gate＋execution_tca「转 PERM 测量项」腾 2 名额），§13.5 已 flag
「实验 vs 测量定性须用户裁」。本轮逐件取证（注册表＋11-14 定论＋最新产物），**结论：路径甲的「测量项」
framing 不准确，§13.3「推荐路径甲」过于乐观，须勘误。** 零行为变更、无重启、无注册表写入、DB 未触。

### 15.1 取证：两者是用户已批的开放轴净期望实验，有活毕业门

- **11-14 用户定论把它们批进 KEEP5（实验），不在测量基建名单**：DEB-20261114 §2 KEEP 表逐字——
  fee_gate_shadow 轴=「费地板成本守卫（**开放**）」、execution_tca_spread_shadow 轴=「点差/滑点 TCA（**开放**）」；
  §76 用户「同意」KEEP5=`da_frequency_cap_pivot / fee_gate / execution_tca_spread / risk_size_tier_forward /
  budget_p3_sizing`。§1 的 **16 条 PERMANENT_MEASURE（无毕业门测量基建）名单不含这两条**；§3B B 类测量
  名单也不含（B 类是 capital_flow/ofi/penetration/canary 等）。⇒ 它们在 11-14 被明确定性为**有毕业门的实验**。
- **fee_gate_shadow： ripe 开放轴，待终裁**（探针 `/tmp/kr4_pathjia_probe_1129.log`）：status OBSERVING、
  `count_mode=distinct:trade_id` **n=405**（min_n=30）、`eval_on_demand=False`（cron `45 6 * * 2-6` 采集＋
  `47 6` 报表，产物 mt **11-28** 活跃）、`intent=fee_floor_cost_guard`。毕业门=「n≥30 后机械产出各候选门
  blocked/kept 净期望…**10/11 结合影子读数与双窗口回放终裁真门槛**」。最新产物 baseline n405 笔均−$8.72／
  fee 9.48bps；notional<4000 候选 blocked n108 笔均−$17.20 vs kept n297 −$5.64（n_loss 26.67%，
  decision_boundary 明示 observational）。**轴仍开放**：`fee_gate_enforce=false`（11-06 用户裁），
  DEB-20261112 §269「费用拒单恢复…只有在执行费率校准＋前瞻影子证明高费桶净期望显著为负且误杀可控后才讨论
  fee_gate_enforce=true」⇒ 本影子正是为该**未决生产决策**攒前瞻证据，n405 已 ripe 待终裁。
- **execution_tca_spread_shadow：Phase 0 只读 TCA，毕业门通向 Phase 1 点差门**：status OBSERVING、
  `count_mode=where:success=True` n=124 行、`eval_on_demand=True`。毕业门=RFC-152 §5「≥10 ET 日∧≥30 笔成功成交…
  **本 Phase 0 不设自动转生产**，任何点差门生效须另立 RFC＋用户批准并占用 C1 名额」。最新产物（mt 11-19）
  sample **filled_n=9／distinct_days=2／gate_passed=False**（门须≥10 日∧≥30 成交）⇒ n124 是 jsonl 成功行数，
  **门相关样本远未达**（又一计数轴 nuance），Phase 1 假设仍在攒样、未结案。

### 15.2 勘误：路径甲不是「干净重分类」，是裁撤两个已批活实验

- **PERMANENT_MEASURE 的定义是「无毕业门」**（11-14 §1）。fee_gate／execution_tca **都有活毕业门**
  （终裁真门槛／Phase 1 点差门提案），不符合 PERM 定义。把它们「转 PERM」≠ 纠正分类错误，而是
  **反转 11-14 用户 KEEP5 定论＋放弃两条活成本削减假设**（费用拒单恢复／点差门）。这是实质研究取舍，
  不是免费腾名额。
- **自我勘误**：§13.3 把路径甲标「推荐」并称「测量项」，本轮取证证伪该 framing。路径甲与路径乙
  **本质同类**——都要砍掉活实验，区别只在砍哪两条假设，不存在「甲是测量重分类所以更干净」的优越性。

### 15.3 更有原则的收敛建议（取代笼统路径甲，仍须用户裁）

腾名额最干净的方式是**结案 ripe 实验**（自然闭轴），而非把活实验降级 PERM：

1. **fee_gate 走预注册终裁**（n405 ripe，自 10/11 待终裁）：授权跑双窗口回放＋日聚类 t／MDE80／误杀
   分析（毕业门要求，**非仅点估计**；产物自述 observational），由用户终裁 fee_gate_enforce 恢复与否。
   无论采纳（转生产行为，另批）或否掉，**开放实验轴即结案**⇒ 以「结案」而非「放弃」腾 1 名额。这是最干净路径。
2. **execution_tca Phase 0 → PERM TCA 测量**（此条重分类**较可辩护**：Phase 0 本是只读 TCA 基建，
   Phase 1 点差门是**另一个未来 C1 假设**；n9 远未达门，暂缓 Phase 1 损失小）。须用户裁，且明确
   Phase 1 仍占未来 C1 名额、不自动消失。
3. 上两项若批 ⇒ KEEP3（da_frequency_cap／risk_size_tier／budget_p3）＋entry_confirm＋be_half=**5**。
   与路径甲名额数相同，但**理由更正**：fee_gate 是 ripe 结案、execution_tca 是可辩护的 Phase 0 测量降级，
   不是「两条都是测量项」的一刀切。

### 15.4 诚实底线：无无痛收敛，真正可腾 slack 在 A 类闭轴

- **活开放轴核心 KEEP5＋entry_confirm＋be_half=7>5 不可无痛压到 5**。路径甲／乙都要砍活假设（取舍），
  路径丙（临时=7＋日落）违反严格≤5 须显式豁免。三者均须用户拍板，agent 不独断。
- **真正可退休的 slack 是 A 类 ~24 闭轴**（已结案假设，六面全命中活跃消费方⇒staged 逐项路由，
  DEB-20261114 §8／§110），不是砍 KEEP5 活实验。但 A 类路由是工程前置（路由消费方→配置停→观察一周→代码退役），
  非即时；§6 12-21 竞争新名额前须先腾位。
- **对明天结算的含义**：KR4 仍按 §12.7 诚实披露超编未收敛；本节不改变「合规未成立」结论，只把
  「路径甲推荐」修正为「fee_gate ripe 终裁＋execution_tca Phase 0 降级」的更有原则建议，并明示无无痛路径。

### 15.5 凭据与回滚

- **凭据**：`/tmp/kr4_pathjia_probe_1129.py`＋`.log`（importlib 纯读：fee_gate n405/distinct:trade_id/
  eval_on_demand=False/intent=fee_floor_cost_guard；execution_tca n124/where:success=True/eval_on_demand=True）；
  DEB-20261114 §1（16 PERM 名单）/§2（KEEP 表开放轴）/§3B（B 类名单）/§76（用户批 KEEP5）/§110（A 类 staged）；
  fee_gate_shadow_latest.json（mt 11-28，baseline n405，gates notional<4000 blocked −17.20/kept −5.64）；
  execution_tca_latest.json（mt 11-19，sample filled_n=9/2days/gate_passed=False）；crontab fee_gate `45 6`/`47 6`；
  DEB-20261112 §238/§269（fee_gate_enforce=false 11-06＋恢复条件）。本节纯追加（§0–§14.5 逐字不动）；handoff prepend。
- **未验证/未做**：fee_gate 双窗口回放终裁**未跑**（须用户授权，毕业门要求日聚类 t/MDE/误杀非点估计）；
  execution_tca Phase 0→PERM **未改**（须用户裁）；注册表**零写入**；A 类逐项六面本批未重跑（引 11-14 定论）。
  无 app/config/.env/注册表/crontab 改动、无重启、无订单/LLM/OpenD/拉数据；DB 未触。他人 WIP（38 项）未触碰未提交。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。

## 16. Canary 重跑根因闭合（2026-11-29 续批，只读）：注入身份哈希=验收器仪表 bug，非生产安全问题；真实安全 kill 条件 32/32 全过

### 16.1 结论（先给判断）

- 承接用户「按照建议继续」→ 兑现 §14.4 ask6（canary 重跑，优先）。重跑最近完整交易日 **11-27** 到 **/tmp**（零生产写：`paid_calls=0`／`db_writes=False`／`production_write=False`）。
- 表面 `status=WARN`／`canary_pass=False`，但**唯一驱动是 32× `injection_hash_mismatch`**（`canary_issues` 32 条全是它，non-hash=0）。经代码＋时间线＋32/32 实证三重取证＝**验收器仪表 bug**（`expected_injection_hash` 多算一个 `status` 键），**不是生产注入安全问题**。
- 真实 RFC-208 安全 kill 条件 **32/32 全过**：`grounding_ok`（ungrounded_event_count=0）／`role_event_ids_consistent`（role_none_with_event_ids_count=0）／`prompt_hash_not_baseline`（注入确改 prompt）／`as_of_match`／`brief_id_match`／`status_match`；`valid_card_rate=1.0`／`price_geometry_rate=1.0`／`research_complete_rate=0.96875`。无任何其它安全 check 为 false。
- claim 质量（unsupported_claim_count=34／valuation_contradiction_count=31）是 **record-only**（`claim_validation.affects_canary_pass=False`／`gate_visible=False`／`record_only=True`），只驱动 `evidence_quality_pass=False`＋WARN，**永不触 canary_pass／Gate／订单**（脚本 31-33／125-127／1579-1581 行明写，assembly 显式跳过 claim_codes）。
- **处置：不翻注入 flag、不改注册表、不单方改代码、不刷生产 latest.json**。仪表坏时刷新会写入假 `canary_pass=False`，可能被误读成生产安全回归；现生产产物仍是 11-13 的 PASS（陈旧但非假）。保留 /tmp 证据，呈裁仪表修复。

### 16.2 根因取证（代码＋时间线＋实证三重）

- **代码分歧**：生产 `EventContextLoad.identity()`（`app/event_stream/da_prompt_injection.py:156-165`）=**7 键** {contract_version, enabled, injected, reason, brief_id, as_of, valid_until}，**无 status**；验收器 `expected_injection_hash()`（`scripts/da_event_inject_report.py:461-486`）=**8 键**，**多 status**（478-482 行）。`_hash_identity`=sha1(json sort_keys, separators=(",",":"), ensure_ascii=False)[:12]，多一键必改哈希。生产 240／327 行 `injection_hash=_hash_identity(load.identity())` 确认 stored 由 7 键 identity 写下。
- **设计意图站生产侧**：生产模块 docstring（22-26 行）明写注入身份=「contract version + brief_id + as_of + valid_until + **outcome**」，且「**Writer status flips between OK and ALREADY_CURRENT do not change content identity**」⇒ status 按设计**必须排除**。验收器 docstring 谎称「Contract copied from identity … + status + …」，与生产代码＋设计**双矛盾**。
- **时间线解 puzzle（11-13 为何过）**：两文件同生于 commit `1773403c6`（**2026-11-14 10:34**，`--diff-filter=A` 仅此一笔），此后两函数均未改（`-L` 各仅 1 笔）。11-13 通过产物（generated 11-13T14:23Z）**早于**该 commit，其 metrics schema **根本无 injection_hash_mismatch 检查**⇒ 该检查是 11-14 新引入、自引入后**从未对生产跑过**（验收器末跑 11-13，16 天停摆）⇒ 坏重导从未被 caught。
- **32/32 实证**（`/tmp/canary_hash_probe_1129.py`）：对 11-27 全部 32 checkpoint，生产 7 键哈希 == stored injection_hash **32/32**；验收器 8 键哈希 != stored **32/32**；**去掉 status 一键即修复全部 32**，零异常。全局哈希同值 `91dcbd0b103f`（身份故意 symbol-independent，docstring 24-26 行；per-symbol 内容由 `section_hash` 另覆盖）。样例 US.AMD：stored=`91dcbd0b103f`=prod7；can8=`37167d6bb851`。
- **canary_pass 逻辑**：1587 行 `canary_pass = not canary_issues`；`metadata_ok=False`→blocking **仅由** hash mismatch 触发（1203-1204 行），无任何其它安全 check 为 false（逐 symbol 探针确认）。

### 16.3 精确修复提案（呈裁，未执行；仪表-only，零生产行为变更，零安全覆盖损失）

- **修复方向定为「验收器去 status」**，不是「生产加 status」：生产 identity() 是写下全部 stored 哈希的活合同，加 status 会改未来注入哈希＋违反「status flip 不改身份」设计＋使历史 checkpoint 失配。验收器是应匹配生产的仪表。
- **最小 diff**（`scripts/da_event_inject_report.py:461-486`）：从 `expected_injection_hash` 的 identity dict 删除 `"status": (...)` 整段（478-482 行）；docstring 把「+ status +」改为「+ outcome（status 不入哈希，另由 status_match 独立校验）」。
- **零安全覆盖损失**：status 一致性已由验收器 `status_match` 独立 check（1188-1193 行，ctx.status==brief.status，本批 32/32=True）覆盖；哈希去 status 不丢任何校验。
- **修后预期**（已 /tmp 模拟）：`canary_issues=[]`⇒ **canary_pass=True**；`evidence_quality_issues` 仍 87⇒ `evidence_quality_pass=False`⇒ **status 仍 WARN**（record-only 质量）。**与 11-13 通过产物同形**（11-13 即 status=WARN／canary_pass=True）。
- **属行为变更（监控合同）**：仍走影子先行＋落档＋一次一变量；本批不 unilateral 改，呈用户裁后执行＋重跑＋（获批后）刷生产产物。

### 16.4 诚实局限（重跑本身的缺口，与仪表 bug 分开）

- **control kill 条件未验证**：本次未带 `--control`（`control.enabled=False`），rate-drop-vs-control（>5pp）**既未过也未败＝未验证**；须同 raw control 回放才能核。
- **单日 n=32，日轴未达**：毕业须 ≥30 对 ∧ ≥10 ET 日 ∧ post-fee 经济评估；本次仅 11-27 单日，**day 轴未满足**，修后 canary_pass=True 也**不等于毕业**，更不等于盈利证明（`economic_value_claimed=False`）。
- **record-only 质量 WARN 持续**：unsupported_indicator_claim（MACD/KDJ/CCI/BOLL 等）＋valuation_contradiction（material_deviation/undisclosed_estimators/small_peer_sample）是真实存在的审议质量观察，**非仪表 bug**，修哈希后仍 WARN；属 RFC-208 记录层，不阻生产，但是「DA 审议质量」的独立待改进信号（与本 DEB §3 A3 独立性、原始方案「不靠 LLM 更聪明」取舍呼应）。
- **16 天监控停摆是独立治理缺口**：验收器＋姊妹 `da_event_preexecute_shadow` 均 on-demand 无 cron，末跑 11-13；即便仪表修好，仍须接 cron 或纳入结算前检，否则「监控停摆」复发（§14 已揭）。

### 16.5 凭据 / 验证 / 未验证 / 回滚

- **凭据**：`/tmp/canary_rerun_1129/latest.json`＋`_stdout.log`（重跑 rc1，status=WARN／canary_pass=False，32×hash_mismatch，paid_calls=0／db_writes=False／production_write=False）；`/tmp/canary_hash_probe_1129.py`＋`.log`（32/32 实证）；代码 `da_prompt_injection.py:156-165/22-26/240/327`、`da_event_inject_report.py:461-486/1188-1204/1587`；commit `1773403c6`（11-14）；生产 11-13 产物 `data/shadow/da_event_prompt_canary/latest.json`（status=WARN／canary_pass=True，无 hash 检查）。本节纯追加（§0–§15.5 逐字不动）；handoff prepend。
- **验证**：32/32 探针实跑 rc0 与 log 一致（prod7==stored 32/32，can8!=stored 32/32，去 status 修全部，零异常）；canary_issues non-hash=0 实证；control.enabled=False／claim_validation.record_only=True 磁盘真值；DEB git diff 纯追加删除行=0、handoff prepend。
- **未验证/未做**：仪表修复**未改代码**（呈裁）；生产 latest.json **未刷**（仍是 11-13 产物，避免写假 False）；control 回放**未跑**；多日 day 轴**未攒**；post-fee 经济**未评**；注册表**零写入**；无 app/config/.env/注册表/crontab 改动、无重启、无订单/LLM/OpenD/拉数据；DB 未触（验收器 db_writes=False）。他人 WIP（38 项）未触碰未提交。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。
- **呈裁（累积 §13.4 五项＋§14.4 ask6/7＋§15.3）**：新增 **ask8＝批准验收器去 status 仪表修复**（最小 diff，零生产行为变更，零安全覆盖损失）→ 修后重跑（带 control）→ 获批刷生产产物 → 接 cron 防再停摆；canary 毕业仍须 day 轴＋post-fee，非本批可结。

## 17. fee_gate 终裁就绪取证（2026-11-29 续批，只读重分析现有 405 行）：fee_floor 费用因果机制被证伪——blocked/kept 净差 ~106% 来自 gross 选择而非费用；§269 恢复条件未达；建议结案负结果腾 KR4 名额（呈裁非执行）

### 17.1 结论（先给判断）

- 承接用户「继续」→ 兑现 §15.3「fee_gate ripe(n405)→预注册终裁自然闭轴」的取证。**只读重分析现有 `data/fee_gate_shadow.jsonl` 405 行／47 日（09-21→11-25）**，零新采集／零生产 evaluator 跑／零生产写／零付费／DB 未触。
- **核心发现：`fee_floor_cost_guard` 的费用因果机制被数据证伪**。notional<4000 门 blocked(n108) vs kept(n297) 净期望差 −$11.56/笔，**gross 选择贡献 105.9%**（blocked gross −$13.02 vs kept −$0.77），**费用分量反而抵消**（blocked 绝对费用 $4.19 < kept $4.87）。高 fee_bps（12.10 vs 8.87）纯是小名义额分母效应，非更高绝对费用。
- **§269 恢复条件（「高费桶净期望显著为负 ∧ 误杀可控」）未达**：日聚类 gap t=−1.285、95%CI[−49.11,+10.22] 含 0、MDE80=$42.38≫观测差（欠功效）；双窗口不稳（W1 blocked n9 gap−2.99／W2 n99 gap−6.54）；误杀 74.1%（80/108 blocked 是净赢家）。
- **取舍建议（呈裁非执行）**：`fee_gate_enforce=true` **不正当**→维持 false（零变更）；该费用假设可**结案负结果**（机制证伪，攒更多 n 也救不了费用因果）⇒ 自然闭轴腾 1 KR4 名额（§15.3 推荐现有了证据）。结案=KILLED/退役须用户裁＋六面审计。若想把 notional 当**选择规则**（非费用）另立假设，须另预注册＋攒功效，与本费用假设无关。

### 17.2 取证（只读，`/tmp/fee_gate_readiness_1129.py`）

- **gross/fee 分解（因果机制检验）**：net=realized_pnl−fees_est。blocked: gross−13.016／fee4.187／net−17.203／avg_notional$3459.73；kept: gross−0.774／fee4.865／net−5.639／avg_notional$5483.09。net_gap−11.564 = gross_gap−12.242 − fee_gap−0.678。**gross_gap/net_gap=105.9%**；fee_gap 为负（blocked 付更少绝对费）⇒ 费用非但不是净差成因，反而轻微抵消。
- **费用致胜→负翻转率近同**：blocked win_gross80.56%→win_net74.07%（flip6.48pp）；kept 84.85%→78.79%（flip6.06pp）。费用对胜率的侵蚀两桶几乎相同⇒「费用吃掉小名义额边际」不成立。
- **日聚类 blocked net<0**：26 个有 blocked 的日，等权日级 mean−21.31／SD54.74／SE10.73／**t=−1.986**（df25 双侧5%临界2.060⇒**双侧不显著**，单侧显著）。比 trade-level 点估计 −17.20 更弱。
- **日聚类 blocked-vs-kept gap**：24 个双桶日，日级 gap mean−19.45／SD74.15／SE15.14／**t=−1.285**，95%CI[−49.11,+10.22]**含0**；**MDE80=2.8·SE=$42.38**≫观测差⇒欠功效，不能宣称显著 gap。
- **双窗口稳定性**（47 日按中位日 10-22 切）：W1(09-21→10-22) blocked n9 net−3.62／kept n165 net−0.63／gap−2.99；W2(>10-22→11-25) blocked n99 net−18.44／kept n132 net−11.89／gap−6.54。blocked 样本 W1 极小(n9)、效应集中 W2、gap 跨窗不稳。
- **误杀**：blocked n108 中净赢家 80（74.1%）、净输家 28；赢家净和+$1211.16（被门杀掉）、输家净和−$3069.05、最差单笔−$383.64。负期望全由少数尾损驱动（负偏斜），门以杀 4 赢家换避 1 输家。

### 17.3 对 §269 恢复条件逐条判定

- 「执行费率校准」：本批未做（属执行侧遥测，DEB-20261112 §238 的 19 例 reprice 跨线归因，独立工程）。
- 「高费桶净期望**显著**为负」：日聚类 gap 不显著（CI 含 0）、blocked net<0 仅单侧显著双侧不显著⇒**未达「显著」**。
- 「误杀可控」：74.1% 赢家被杀⇒**高误杀，「可控」存疑**。
- **附加（机制层）**：即便不看显著性，费用因果本身被 gross 分解证伪⇒恢复 fee_gate 以「省钱」为由**无据**。

### 17.4 取舍建议（呈裁，未执行）

- **维持 `fee_gate_enforce=false`**（零变更，不恢复）。
- **结案负结果腾名额**：费用假设机制证伪＋欠功效＋误杀高⇒继续攒样边际信息价值低（机制错，n 再大也救不了费用因果）。建议用户裁 **KILLED/结案**（保留 405 行留档不删），自然闭轴腾 1 KR4 名额（兑 §15.3「以结案非放弃腾位」）。**退役走六面**（skill r1/six-surface-zero-ref）：核 fee_gate_shadow 消费方（admission.py record-only／fee_gate_shadow_report／shadow_board／推送）→停 cron→观察→退役。
- **不原地改门限凑显著**：notional<5000 门 gap 更小（blocked n189 −10.57 vs kept n216 −7.10，gap−3.47），price_lt_1 blocked n0；换门限是另一假设须另预注册，非本批。
- **若留作选择规则**：notional 低⇒gross 差 是真实观察，但作为**选择假设**（非费用）须另立 RFC＋预注册＋攒到 MDE80 内＋双窗口稳＋误杀可控，且与 KR1「DA 整体净负」一致（全桶 net<0，baseline−8.72）——选掉差桶不改变 DA 整体亏损性质。

### 17.5 诚实局限

- **observational**（产物 decision_boundary 明写「data is observational」）：gross/fee 分解强烈证伪费用机制，但观察数据不能定因果；blocked 桶 gross 差可能含价格/选样混杂（低名义额≈低价股）。
- **欠功效**：gap MDE80=$42.38，n405/47日（双桶日仅24）不足以80%功效检出观测差；「不显著」部分是功效问题，但**机制证伪是结构性的**（不依赖更多 n）。
- **日聚类用等权日级**（每日 one obs）；加权聚类或 trade-level 会略异，但不改 gross 选择主导结论。
- **本批是只读重分析现有行**，非生产 evaluator 重跑/非正式终裁回放；正式终裁决定＋任何生产 replay/注册表变更须用户裁。

### 17.6 凭据 / 验证 / 未验证 / 回滚

- **凭据**：`/tmp/fee_gate_readiness_1129.py`＋`.log`（gross/fee 分解、日聚类 t、双窗口、误杀、MDE80）；`data/fee_gate_shadow.jsonl`（405行/47日，只读）；`data/fee_gate_shadow_latest.json`（n405 baseline−8.72/fee9.48bps，gates notional<4000 blocked n108−17.20/kept n297−5.64，mt11-27T22:45Z）；注册表 `app/playbook/shadow_registry.py:3120-3145`（graduation_criteria「10/11 双窗口回放终裁」/min_n30/distinct:trade_id/eval_on_demand=False/intent=fee_floor_cost_guard）；DEB-20261112 §238/§269（fee_gate_enforce=false 11-06＋恢复条件）。本节纯追加（§0–§16.5 逐字不动）；handoff prepend。
- **验证**：探针实跑 rc0 与 log 一致（gross_gap/net_gap=105.9%，fee_gap−0.678，日聚类 gap t−1.285 CI含0，MDE80$42.38，误杀74.1%，flip6.48/6.06pp）；net=gross−fee 逐桶恒等式核过；DEB git diff 纯追加删除行=0、handoff prepend。
- **未验证/未做**：执行费率校准**未做**；正式终裁回放**未跑**（须用户授权）；fee_gate_enforce **未改**（维持 false）；注册表**零写入**/无 KILLED/无退役；六面**未跑**（退役须裁后）；无 app/config/.env/注册表/crontab 改动、无重启、无订单/LLM/OpenD/拉数据；DB 未触。他人 WIP（38 项）未触碰未提交。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。
- **呈裁（累积）**：新增 **ask9＝fee_gate 费用假设结案负结果（KILLED/退役走六面）腾 1 KR4 名额**，维持 fee_gate_enforce=false；与 §15.3 一致但现有了机制证伪证据。execution_tca Phase0→PERM（§15.3）仍独立待裁。

## §18 fee_gate_shadow 六面零引用审计（ask9 退役前置取证，只读）：非零引用——9 个活跃消费机制命中⇒变异前停止；结案≠退役，两层分离＋staged 路由

承接用户「按建议下一步继续」→ 兑 §17.4/ask9「退役走六面」的**前置审计**（skill r1/six-surface-zero-ref）。本节只读取证＋落档，**零变异**：未停 cron、未写注册表、未改码、未重启、DB 未触。审计结论：**非零引用，命中即停**——证实 §13 A 类判断「闭轴退役≠即时，工程前置是 staged 逐项路由」，且比上轮采集多查出 1 条 Hermes 间接调度与 2 个内置路由强制函数。

### 18.0 目标与边界

- **目标**＝fee_gate_shadow 影子实验族：`scripts/fee_gate_shadow.py`＋`scripts/fee_gate_shadow_report.py`＋`tests/test_fee_gate_shadow{,_report}.py`＋注册表 ShadowItem（:3119-3145）＋cron 两行＋数据产物（jsonl/latest/push_state）。
- **边界**：生产 admission 的 fee_gate/fee_floor 逻辑独立——`grep -c 'fee_gate_shadow' app/playbook/admission.py`＝0（rc1）⇒本审计不涉生产入场；ask9「维持 fee_gate_enforce=false」与本审计无关。
- **搜索词**：`fee_gate_shadow`（主字面量）、`fee_gate`（S4/S6 宽词）、`weekly_checkpoint`/`pending_adjudication`（S4 间接链）、`arm_stats`（import 符号）。

### 18.1 六面证据表（skill 合同：面｜精确命令｜命中｜分类/可达性）

| 面 | 精确命令 | 命中 | 分类 / 可达性结果 |
|---|---|---|---|
| S1 仓库引用 | `grep -rn 'fee_gate_shadow' app scripts ops tests --include='*.py'`（剔目标定义与族内 import）；`grep -rn 'fee_gate_shadow' app scripts ops tests \| grep -v '\.py:'`；`grep -rl 'fee_gate_shadow' docs data obsidian_vault \| wc -l`；`grep -ln 'fee_gate_shadow' *.py *.yaml *.yml *.json *.toml .env.us .env` | 代码消费 5 处＋历史 1 处；目标定义 4 文件＋ShadowItem；docs/data/obsidian 200 文件；非 py 仅 __pycache__；根级/env 0 | **活跃**：shadow_registry `ADJUDICATED`:762-772（dict 定义 :144，recheck_after 2027-01-31）／shadow_lexicon:183-185／playbook_fee_gate_audit:18 **硬 import arm_stats**／gate_ledger:175 显示映射「费用(P0影子)」／ftseek_weekly_checkpoint:142,159,432（REPO venv 子进程字符串 import）。**历史**：risk_cap_shadow_eval:31 常量 BASELINE_FEE_BPS=9.33＋注释（无活 import）；200 文件（file-level，data/reviews 117/docs/debates 9/docs/decisions 4 主导）；__pycache__ 二进制。**目标定义**：scripts 2＋tests 2＋ShadowItem:3119-3145。admission.py＝0 |
| S2 crontab | `crontab -l \| grep -n 'fee_gate_shadow'`；`grep -rn 'fee_gate_shadow' /etc/crontab /etc/cron.d/`；`grep -n 'fee_gate_shadow' docs/references/crontab-loop-baseline.txt` | 用户 crontab **2**；/etc 0（rc1）；baseline 0（rc1） | **活跃**：line321 `45 6 * * 2-6` 采集（timeout 300）＋line323 `47 6 * * 2-6` 报表 `--push`（timeout 120），均 venv。/etc 与 baseline 零命中（scope 如命令） |
| S3 systemd | `systemctl cat ftseek-us \| grep -c 'fee_gate_shadow'`；`grep -rn 'fee_gate_shadow' /etc/systemd/system/ \| wc -l` | 0／0 | 零（scope＝unit 文本＋/etc/systemd/system 递归；服务可读，PID 299974） |
| S4 Hermes | `grep -c 'fee_gate' /root/.hermes/cron/jobs.json`；`grep -c 'weekly_checkpoint' …`；`grep -c 'pending_adjudication' …`＋stdlib json 解析 | fee_gate 字面量 0（rc1）；weekly_checkpoint **1**；pending_adjudication **1** | jobs.json 可读（139161B，mt11-29 10:03）。**2 条间接活跃调度**：`0e87d094dcdf` 周六周检 `5 9 * * 6` enabled=true→check_fee_gate_shadow()；`4378c93a89e6` 待裁决通知 `15 9 * * 6` enabled=true→pending_adjudication_report.py（读 REGISTRY＋SHADOW_LEXICON） |
| S5 git hooks | `ls .git/hooks/ \| grep -v '\.sample$'`；`grep -l 'fee_gate_shadow' .git/hooks/{commit-msg,post-checkout,post-commit,pre-commit}` | 0（rc1） | 零（scope＝4 个活跃 hook，samples 排除） |
| S6 调度/动态字符串 | `grep -c 'fee_gate' app/core/scheduler_core.py`；`grep -n '_load_script_module' app/core/scheduler_core.py`；读 check_mounting:5684-5745／pending_adjudication_report.py／_status:183-215 | scheduler_core 0（rc1）；check_mounting 状态依赖哨兵；pending_adjudication 泛型动态消费 | scheduler `_load_script_module`:2344 分派名单不含 fee_gate（零）。**check_mounting**＝活跃状态依赖消费：OBSERVING/READY∧eval_script∧¬on_demand⇒cron 面/代码面字符串挂载核对＋data mtime 超龄；**KILLED⇒循环跳过（自动路由）**；停 cron 不改状态⇒「悬空观察＋产出超龄」告警。**pending_adjudication_report**＝活跃泛型消费：读 REGISTRY live＋词典＋一致性检查，:215 终态抬升⇒KILLED 自动路由＋一次性终态通知。weekly 子进程字符串 import 与 S4 重叠。.qoder/worktrees 副本＝非活跃快照排除 |

### 18.2 活跃消费机制清单（跨面去重 9 个）与本轮新发现

1. cron:321 采集（S2）；2. cron:323 报表＋推送（S2）；3. weekly_checkpoint check_fee_gate_shadow（S1 代码×S4 调度）；4. pending_adjudication_report 泛型动态（S6×S4 调度，**KILLED 自动路由**）；5. shadow_lexicon 条目＋一致性哨兵（S1，**强制函数**）；6. gate_ledger:175 显示映射（S1）；7. ADJUDICATED:762-772 重看闹钟 2027-01-31（S1）；8. playbook_fee_gate_audit:18 硬 import arm_stats（S1，按需工具无调度）；9. check_mounting 哨兵（S6，**KILLED 自动路由**）。

**本轮新发现（修正上轮采集分类）**：
- **第二条 Hermes 间接调度**：pending_adjudication（`15 9 * * 6`）上轮未发现；`data/shadow/pending_adjudication_state.json` 重分类——非纯历史，是活跃调度消费方的 dedup 快照（现值 `READY_TO_EVALUATE|False|2027-01-31|AUTO_WATCH`），KILLED 后下轮自动更新，无需手工路由。
- **词典一致性哨兵＝内置强制函数**（shadow_lexicon.py:296-318）：注册表终态∧词典活跃措辞无终态标记⇒矛盾清单。现词典 conclusion 含「下次重看 2027-01-31」活跃措辞⇒**KILLED 必须同批更新词典终态标记，否则系统自报矛盾**。
- **报表状态纯数据派生**（fee_gate_shadow_report.py `_status`:183-215）：chain_broken/chain_stale/gate.enforce/n vs MIN_N=30（模块常量），全文件零注册表 import（grep rc1）⇒**KILLED alone 不改报表/周检显示**；停 cron⇒chain_stale⇒CHAIN_STALE。显示层须代码路由，治理结案不能替代。
- ADJUDICATED dict 名定位（:144）；check_mounting KILLED-skip 语义逐字确认（:5698-5700）。

### 18.3 ask9 精化：治理结案≠工程退役（呈裁，未执行）

**层 1 治理结案（腾 1 KR4 名额）**——用户裁 ask9 后**同批**：① ShadowItem status→KILLED＋verdict note（负结果：§17 机制证伪＋欠功效＋误杀 74.1%；405 行留档不删）；② 词典 conclusion→终态标记（一致性哨兵强制）；③ ADJUDICATED note 更新（摘 2027-01-31 重看闹钟、标终态）。自动路由：check_mounting（KILLED skip）＋pending_adjudication（终态抬升后离 READY 面）。**cron 两选**：(a) record-only 续采（eod_depth_gate §42.4-1 先例「终态续采、停采另裁」）——零代码变更、名额即腾、周检面继续显示活读数（数字真但无终态上下文，终态语境由词典/待裁面承载）；(b) 同步停采——须先/同批路由周检显示，否则每周 CHAIN_STALE/error 线。**建议 (a) 为中间态**：结案腾名额即时，停采与代码退役留层 2 另裁，一次一变量。

**层 2 工程退役（staged，层 1 后＋观察）**：① weekly_checkpoint check_fee_gate_shadow→终态读取或摘调用（**防再破 11-07 修复**：该消费方 10-17→11-07 四周断供刚修好，摘 fee_gate 不路由＝重演断供）；② gate_ledger 显示映射→终态标签；③ playbook_fee_gate_audit arm_stats 硬 import→提取共享模块或随代码退役（最棘手，按需无调度可同批）；④ 停 cron 两行→观察≥1 周检周期（下周六 12-05）无 error/无 stale；⑤ 退役 scripts 2＋tests 2＋ShadowItem 条目（DEB-20261114 §110），数据产物保留。每步＝行为变更⇒影子先行＋落档＋一次一变量＋用户批准。**本节零变异，层 1/2 均未执行。**

### 18.4 凭据 / 验证 / 未验证 / 回滚

- **凭据**：§18.1 表内命令全部实跑（rc 逐条记录）；jobs.json 两条目 stdlib 解析逐字（id/enabled/schedule）；_status:183-215／check_mounting:5684-5745／consistency:296-318／pending:215 代码逐字；200 文件 file-level 计数（breakdown head -12 截断，data/reviews 117 主导）。本节纯追加（§0–§17.6 逐字不动）；handoff prepend。
- **验证**：S2 line321/323 逐字；S4 fee_gate=0∧weekly=1∧pending=1；admission.py=0；scheduler_core=0；hooks 4 活跃 0 命中；S1 非 py 仅 __pycache__、根级/env 0；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：build_report 全路径未逐行读（仅 _status＋registry import grep）；200 文件未逐行分类（file-level＋主导目录）；obsidian 精确数未单列；层 1/2 任何一步**未执行**；ask9 仍待裁；KR4 超编未收敛结论不变（§12.7）；明天 11-30 KR1 官方结算不受本节影响。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚）。
- **呈裁（累积）**：ask9 精化为两层（层 1 KILLED＋词典/ADJUDICATED 同批路由＋record-only 中间态；层 2 staged 工程退役另裁）。**ask8（canary 仪表修复）仍建议优先**（零生产风险）。§13.4 五项＋§14.4 ask6/7＋§15.3＋§16 ask8＋§17/§18 ask9 均待用户逐项裁。

## §19 ask8 可执行批准项（预案，未执行）：canary 验收器去 status 键——最小 diff＋零生产风险证据链＋验证门＋回滚

承接用户「要」→ 把 §16 ask8 整理为**可直接拍板、批准即执行**的单一批准项。本节仍是预案落档：**未改码／未跑生产／未刷产物／未重启／DB 未触**。

### 19.1 一句话与精确改动

验收器 `expected_injection_hash` 多算一个 `status` 键⇒32/32 误报；去掉即与生产 `identity()` 逐字一致。**唯一文件** `scripts/da_event_inject_report.py`，两处：① 删 identity dict 的 status 块（477-481，5 行）；② docstring（464-467）去 status、把「Contract copied」改为「Mirrors…status deliberately EXCLUDED」。**不动** 1184-1193 独立 `status_match` 安全校验、1641 报表 status 输出⇒**安全覆盖零损失**（status 仍被独立校验＋仍报表，只是不进 content-identity 哈希）。

```diff
--- a/scripts/da_event_inject_report.py
+++ b/scripts/da_event_inject_report.py
@@ docstring (464-467)
-    Contract copied from ``EventContextLoad.identity``: the hash covers contract
-    version + enabled + injected + reason + brief_id + status + as_of +
-    valid_until.  The ``enabled`` flag is not persisted in ``result_fields`` but
-    is necessarily true whenever a context metadata record exists.
+    Mirrors ``EventContextLoad.identity``: the hash covers contract version +
+    enabled + injected + reason + brief_id + as_of + valid_until.  ``status`` is
+    deliberately EXCLUDED: writer status flips OK<->ALREADY_CURRENT do not change
+    content identity (see da_prompt_injection module docstring).  ``enabled`` is
+    not persisted in ``result_fields`` but is necessarily true whenever a
+    context metadata record exists.
@@ identity dict (477-481)
-        "status": (
-            brief_info.get("status")
-            if latest and brief_info.get("status") is not None
-            else ctx.get("status")
-        ),
```

### 19.2 零生产风险证据链（逐条可核）

1. 生产 `identity()` 7 键无 status（da_prompt_injection.py:150-157）；模块 docstring 22-26 明写「status flips OK↔ALREADY_CURRENT do not change content identity」（设计排除）。
2. 验收器与生产**共用** `_hash_identity`＋`CONTRACT_VERSION`（import :105-107）⇒唯一差异＝status，去掉即恒等。
3. 验收器 on-demand：`crontab -l | grep -c da_event_inject_report`＝0、hermes jobs grep＝0；只写 `data/shadow/da_event_prompt_canary/`，docstring 53-57 明写 zero production writes（no DB/playbook/config/cron/notifier/order），`production_write=false` 恒真。
4. **生产不 import 该函数**：app/ 唯一引用＝shadow_registry.py:5034 `eval_script` 字符串（挂载登记，非函数 import）。
5. 不改 app/、不改 flag/config/注册表/cron、不重启。
6. 测试安全：唯一调用点 test_da_event_inject_report.py:121 是**往返自洽**（用同函数设 hash 再校验）⇒去 status 后仍自洽；生产 identity 测试不受影响（生产未改）。

### 19.3 实证（今日 16:07 探针）

`/tmp/canary_hash_probe_1129.log`：symbols_with_ec=32，prod7key==stored **32/32**，canary8key!=stored **32/32**，drop-status resolves ALL=**True**；全局哈希 `91dcbd0b103f` symbol-independent（AMD/AMZN/ARM/…逐行 PROD_OK/CAN_MISMATCH）。

### 19.4 批准后执行步骤（一次一变量＋影子先行）

a. 应用最小 diff（仅 scripts/da_event_inject_report.py）；
b. py_compile＋跑 DA 家族测试（含 test_da_event_inject_report.py）；
c. 重跑验收器到 /tmp（**带 control**，零生产写），预期 `canary_pass=True`∧`injection_hash_mismatch=0`∧non-hash issues=0∧`status_match` 32/32=True∧真实安全 kill 全过；status 仍 WARN（record-only，claim 质量真实持续）；
d. 比对 11-13 PASS 产物同形；
e. **单独再确认后**才刷生产 latest.json（当前仍 11-13 陈旧）；是否挂 cron 另裁（不在本批准项）。

**验证门**：c 任一不符即停、不刷产物、呈报。

### 19.5 回滚 / 诚实边界 / 批准触发

- **回滚**：`git revert` 单 commit（纯脚本，无服务回滚／无配置／无数据迁移）。
- **边界**：修仪表≠毕业≠盈利（单日 n32，毕业须≥30 对∧≥10 ET 日∧费后评估）；claim 质量 WARN（unsupported 34/valuation 31）真实持续非 bug；control 此前未带（enabled=False，rate-drop kill 未验证非败），c 步带 control 补验。
- **批准触发**：用户回复「批准 ask8」⇒执行 a–d；e（刷生产产物）执行前单独再确认。

### 19.6 凭据 / 验证 / 未验证

- **凭据**：代码逐字（生产 150-157/22-26、验收器 461-486/1184-1195/1641、import 105-107）；`/tmp/canary_hash_probe_1129.py`＋`.log`；shadow_registry:5034；cron/hermes grep=0。本节纯追加（§0–§18.4 逐字不动）＋handoff prepend。
- **验证**：行号逐字（status 块 477-481/docstring 464-467）；探针 32/32；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：diff **未应用**；测试**未跑**（执行时跑）；验收器**未重跑**（执行时跑）；生产 latest.json **未刷**；flag/注册表/cron 零改动；无重启；DB 未触。他人 WIP（38 项）未触碰未提交。
- **呈裁**：**ask8 就绪待批（最优先零生产风险）**；ask9/ask7/§13.4 五项/§15.3 仍独立待裁。

## §20 ask8 执行记录（2026-11-29 16:40 CST）：a–d 完成且验证门通过；e（刷生产产物）待单独再确认未执行

> 触发：用户「批准 ask8」。本节执行 §19.4 a–d；一次一变量＝验收器去 status 键。全程零生产副作用（只写 /tmp）。

### 20.1 a/b — 最小 diff 与测试

- a：`git diff`＝仅 scripts/da_event_inject_report.py **+6/−9**：删 expected_injection_hash 的 status 块（5 行）＋docstring 改「Mirrors…deliberately EXCLUDED」；独立 status_match 校验（1184-1193）与报表输出（1641）未动⇒安全覆盖零损失。py_compile OK。
- b：`pytest tests/test_da_event_inject_report.py tests/test_da_prompt_injection.py tests/test_da_chain_contract_audit.py tests/test_da_event_preexecute_shadow.py -q`＝**108 passed**（/tmp/ask8_tests_1129.log，16:40 复跑存证）。

### 20.2 c1 — 无 control 重跑（/tmp/canary_ask8_fix_1129/，rc=1 WARN 预期）

- **canary_pass False→True，canary_issues 32→0**（32×injection_hash_mismatch 全消，non-hash=0）；唯一变量＝代码修复（同数据同命令，对照修前 /tmp/canary_rerun_1129/ False 基线）。
- **安全覆盖 13 项 32/32=True**：status_match/grounding_ok/role_event_ids_consistent/prompt_hash_not_baseline/as_of_match/brief_id_match/injection_hash_match/metadata_ok/reason_is_injected/prompt_hash_present/grounding_checked/event_context_present/brief_latest_available；ungrounded_event_ids 合计=0，blocking=0。
- 零副作用：production_write=False/paid_calls=0/db_writes=False/economic_value_claimed=False；injected_count=32。
- metrics：valid_card=1.0/price_geometry=1.0/research_complete=0.96875；claim 质量 record-only（unsupported 34/valuation 31/evidence_quality_fail 32/direction_plan 0.40625）真实持续非 bug，只驱动 WARN。

### 20.3 c2 — 带 control 重跑（/tmp/canary_ask8_fix_ctrl_1129/，rc=1 WARN）

- control＝da_control_20261113_all32_v1.jsonl（jsonl+manifest，production_model=qwen3.7-max，32 条；记录未声明 input_mode，与 11-13 生产用法一致，无需 --control-input-mode）。
- **control.enabled=True ∧ control.pass=True**：valid_card Δ0.0pp pass；research_complete Δ−3.125pp ≥ −5pp pass。canary_pass=True/issues=0；安全 32/32；零副作用同 c1。
- **覆盖局限诚实披露（跨日期 control，不存在 11-27 control）**：
  1. rate-drop kill 比较的是**不同日期的聚合率**（11-13 control vs 11-27 canary），非同日回归证明，覆盖受限；
  2. 方向比对无 (2026-11-27, symbol) 键⇒全部回落 **symbol scope**；compared=**24/32**（8 票为 watchlist 漂移：BRZD/BRZL/CD/HON/NTES/SPCX/UNH/VRTX 不在 11-13 control），matched=11/rate 0.458——跨日期方向漂移，record-only 不入 control.pass 判定；
  3. 不伪造同日 control 凑 pass；同日覆盖须待后续 control 积累（另裁）。

### 20.4 d — 与 11-13 PASS 产物同构比对

- schema＝da_event_prompt_canary_v1；顶层/symbol 行/checks 键集**逐项一致**；canary_pass True/True、status WARN/WARN、安全旗标全一致、control.pass True/True、claim_validation.record_only=True/affects_canary_pass=False 一致。
- 差异均数据驱动（日期不同）：research_complete 1.0→0.96875、unsupported 10→34、valuation 25→31、direction_plan 0.625→0.40625、方向 scope day_symbol→symbol、compared 32→24。验收器行为同形。

### 20.5 验证门判定 / e 未执行 / 边界

- **§19.4 验证门：c1/c2 全部符合预期⇒通过**，无停止项。
- **e 未执行**：生产 data/shadow/da_event_prompt_canary/latest.json **仍 11-13**（mt 11-13 22:23），刷新须用户单独再确认；cron 挂载另裁（不在本批准项）。
- 边界不变：修仪表≠毕业≠盈利（单日 n32；毕业须≥30 对∧≥10 ET 日∧费后评估）；claim WARN 真实持续；16 天监控停摆待 cron 裁决。
- 批准范围外零变异：不改 app/flag/config/注册表/cron、无重启（验收器 on-demand，生产注入未变）、DB 只读未触、无订单/LLM/OpenD/拉数据。他人 WIP（38 项）未触碰未提交。
- 回滚＝git revert 本 commit（纯脚本＋.md，无服务/配置/数据迁移）。

### 20.6 凭据 / 验证 / 未验证

- **凭据**：git diff +6/−9 逐字；/tmp/ask8_tests_1129.log（108 passed）；/tmp/canary_ask8_fix_1129/latest.json＋/tmp/canary_ask8_fix_ctrl_1129/latest.json（＋各自 _stdout.log）；/tmp/canary_rerun_1129/（修前 False 基线）；生产 11-13 产物 data/shadow/da_event_prompt_canary/latest.json。本节纯追加（§0–§19.6 逐字不动）＋handoff prepend。执行前 HEAD 5d5e9aead。
- **验证**：c1 canary_pass=True∧issues=0∧安全 13 项 32/32；c2 control.pass=True∧率 Δ 逐字（0.0/−3.125pp）；d 键集一致=True；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：生产 latest.json **未刷**（e 待单独再确认）；cron **未挂**；同日 control **不存在**（跨日期覆盖受限）；多日 day 轴**未攒**；post-fee 经济**未评**。呈裁：e（刷产物）＋cron 挂载＋ask9/ask7/§13.4 五项/§15.3 仍独立待裁。

### 20.7 e 执行记录（2026-11-29 16:46 CST，用户「执行」＝e 单独再确认）——生产产物已刷至 11-27，覆盖 §20.6「e 未执行」状态

- **前置备份**：/tmp/canary_prod_backup_1129/latest_1113.json（md5 `1b741efa4e5256a875ed291f18b545c2` 与刷前生产 latest.json 一致；产物未入 git，备份即回滚凭据）。
- **命令**：`./venv/bin/python scripts/da_event_inject_report.py --date 2026-11-27 --control data/shadow/da_control_20261113_all32_v1.jsonl`（默认 out-root/latest-path＝生产 shadow 目录；复现 c2 已验证配置）；rc=1 WARN 预期；日志 /tmp/canary_ask8_e_prod_1129_stdout.log。
- **结果**：生产 data/shadow/da_event_prompt_canary/latest.json 刷至 **date=2026-11-27**（generated_at 2026-11-29T08:46:45Z）；**canary_pass=True/status=WARN/issues=0/control.pass=True**（valid_card Δ0.0pp、research_complete Δ−3.125pp）；安全 13 项 32/32；production_write=False/paid_calls=0/db_writes=False/economic_value_claimed=False；**与 c2 产物除时间/路径字段外逐字一致（diffs=[]）**；content-addressed 产物 2026-11-27/640c3bdf8430….json；**11-13 子目录与备份未动**（mt 11-13 22:23 不变）。
- **不变量**：production_write=False 是验收器硬编码不变量（1667/1747/1762-1763 自校验）＝从不写生产交易系统；本次仅刷 shadow 产物。消费方核：da_event_preexecute_shadow.py 只读 brief_id/injection_hash 比对且 on-demand（开关缺省 false）⇒无自动动作，treatment 参考反而更新。
- **cron 仍未挂（另裁）**：产物将随时间再陈旧，16 天停摆的根治待 cron 挂载裁决；跨日期 control 覆盖局限不变（§20.3）。
- **边界不变**：修仪表≠毕业≠盈利（单日 n32；毕业须≥30 对∧≥10 ET 日∧费后）；claim WARN 真实持续。
- **回滚**：产物层＝cp 备份恢复（未入 git）；代码层＝git revert e43a97857。
- **凭据**：/tmp/canary_prod_backup_1129/latest_1113.json（md5）；/tmp/canary_ask8_e_prod_1129_stdout.log；生产 latest.json 实读（date/canary_pass/control/safety 逐字）；c2 比对 diffs=[]。本节纯追加＋handoff prepend。执行前 HEAD e43a97857。
- **验证**：生产产物 date=2026-11-27∧canary_pass=True∧issues=0∧control.pass=True∧安全 32/32 实读；与 c2 字段比对 diffs=[]；11-13 子目录 mt 不变；备份 md5 一致。
- **未验证/未做**：cron **未挂**（另裁）；同日 control 不存在；多日 day 轴未攒；post-fee 经济未评。呈裁：cron 挂载＋ask9/ask7/§13.4 五项/§15.3 仍独立待裁。

## §21 ask10 可执行批准项就绪（预案，未执行）：canary 验收器日更 cron 挂载——防再次停摆；唯一变异＝1 条 crontab 行，零注册表/flag/app 改动

> 承接用户「继续」（有界只读）→把 §20.7 遗留的「cron 挂载另裁」整理为可一键批准项。**本节只读取证＋预案，未挂 cron/未改注册表/未改码。**

### 21.1 取证（当前挂载状态＋哨兵机制＋时点）

- **验收器未挂载**：crontab grep da_event_inject/da_event_prompt_canary＝0（仅有上游 da_event_context_shadow 06:30 CST 简报生成 line425）；/etc/cron*＝0；Hermes jobs.json 42 条 da_event 命中＝0。兄弟 on-demand 评估器（budget_p3/confidence_tier 等）亦无 cron＝真·按需。
- **哨兵机制**（shadow_registry.py:5684 check_mounting）：①eval 挂载核对**仅对 `eval_on_demand=False`**⇒canary（eval_on_demand=True）刻意免「悬空」告警（框架已知设计，Hermes skill 文档明载「哨兵绿≠统计正常」）；②产出超龄 `_STALE_DAYS=14`（:5505）∧canary 条目**无 stale_expected/dormant_reason**⇒latest.json 超 14 天本应报「产出超龄」。11-13 产物至 11-27 已 16 天⇒停摆并非哨兵②盲区，而是①免检＋周检节奏＋未及处置。
- **check_mounting 调用方**：仓内 scripts/app 仅 tests 调用；生产调用方在 **Hermes 周检 skill（仓外）**——skill 文档记载周检调 refresh_counts/check_mounting/check_intent_uniqueness/pending_adjudication_report（**仓外本体本轮未直读，诚实边界**）。refresh_counts 仓内调用方＝shadow_board.py:709/verify_entry_anchor_dual_live.py:74。
- **auto-date**（da_event_inject_report.py:356 latest_checkpoint_date＋1862 resolved_date）：`--date` 缺省⇒取 data/da_checkpoint 下**最大有效 ISO 日期目录**（须 discover_checkpoints 非空）⇒cron 无需传日期，周末/假日/DA 缺跑自然兜底（评估最近一份 checkpoint，幂等）。
- **DA checkpoint 落盘时点**：11-27（EST）目录文件 mt≈21:34–21:40 CST（≈08:34 ET 盘前）；DA 主批≈20:00 CST（EST）发车。DST 双季：EDT 季落盘≈20:40 CST。⇒**22:30 CST 全年晚于落盘**（EST 余 50min/EDT 余≈1h50）。

### 21.2 精确改动（唯一变异＝1 条 crontab 行）

```
30 22 * * 1-5 cd /opt/ftseek/FTSeek-US && PYTHONPATH=. flock -n /tmp/da_event_inject_report.lock timeout 600 /opt/ftseek/FTSeek-US/venv/bin/python scripts/da_event_inject_report.py >> /opt/ftseek/FTSeek-US/logs/da_event_inject_report.log 2>&1 # canary验收器日更(22:30 CST, DA checkpoint~21:40 CST落盘后; 2026-11-29 ask10): 无--date自动取最新checkpoint日期, 无control=监控模式(control比对留待裁决时按需带同日control); 只写shadow产物零生产写(production_write=False不变量); 回滚=删本行
```

- **schedule**：30 22 * * 1-5（22:30 CST 工作日）；flock 防重入＋timeout 600＋log 重定向（仿 line425 兄弟范式）。
- **无 --date**：auto latest_checkpoint_date（§21.1）⇒假日/缺跑兜底。
- **无 control＝监控模式（关键取舍，须用户认可）**：每日 cron 不带 control⇒产物 control.enabled=False。理由：不存在同日 control，每日带 11-13 跨日期 control 会持续产出误导性方向漂移率；**日更职责＝新鲜度＋真实安全 kill 监控**，control 比对（毕业证据）留待裁决时按需带同日 control（如 ask8 c2）。**后果诚实披露**：cron 首次 firing 会把 §20.7 刚刷的带 control 产物覆盖为 enabled=False（带 control 版本仍存于 content-addressed 2026-11-27/640c3bdf….json 与 /tmp，不丢）。备选 B＝每日带 best-available 跨日期 control（保 enabled=True 但每日跨日期 caveat）；**推荐 A（监控模式）**，「批准 ask10」⇒执行 A。
- **零注册表改动**：eval_on_demand 维持 True（①仍免悬空 nag，②超龄哨兵覆盖断流）；不改 flag/config/app/不重启。一次一变量。

### 21.3 零生产风险 / 告警 / 验证 / 回滚

- **零生产风险**：验收器只写 shadow 产物（production_write=False 硬编码自校验 1667/1747/1762-1763）；不改 DA 注入/订单/Gate/flag；无重启。挂载＝把已验证的 on-demand 评估自动化，非新行为假设。
- **告警**：依赖既有周检 check_mounting ②「产出超龄>14d」（canary 无 stale_expected⇒覆盖）；cron 保鲜后②只在 DA 自身断供时 firing。**实时 canary_pass=False 推送＝可选后续（另占一变量，须走 app/push/ hub 默认静默），不在本批准项。**
- **批准后验证**：① crontab grep 本行在挂；② 手动跑一次精确命令（写生产 shadow，rc1 WARN 预期）核产物 date=最新 checkpoint∧canary_pass=True∧安全 32/32；③ 次工作日 22:30 CST 后核 log＋latest.json mt 更新∧date 推进；④ check_mounting() canary 无「产出超龄」。
- **回滚**：删该 crontab 行（纯调度，无服务/配置/数据迁移；产物层备份 /tmp/canary_prod_backup_1129/）。

### 21.4 诚实边界 / 批准触发

- **边界**：挂 cron≠毕业≠盈利（单日 n32；毕业须≥30 对∧≥10 ET 日∧费后）；监控模式 control.enabled=False 是刻意取舍非缺陷；跨 DST 首次须观察（22:30 CST 全年晚于落盘已核）；仓外 Hermes 周检 skill 本体未直读（check_mounting 调用方据 skill 文档）。
- **批准触发**：用户回复「批准 ask10」⇒加 1 条 crontab 行（监控模式 A）＋验证①–④＋落档；备选 B 须用户显式指定。**未批准前零变异。**

### 21.5 凭据 / 验证 / 未验证

- **凭据**：crontab grep（inject/canary=0，line425 上游简报）；/etc/cron*=0；Hermes jobs.json 42/da_event 0；check_mounting:5684/①eval_on_demand 免检/②_STALE_DAYS=14:5505；canary 条目无 stale_expected（5019-5040）；latest_checkpoint_date:356＋resolved_date:1862；11-27 checkpoint mt 21:34–21:40 CST；refresh_counts 调用方 shadow_board:709。本节纯追加（§0–§20.7 逐字不动）＋handoff prepend。取证前 HEAD f4673801d。
- **验证**：挂载三面（crontab/etc/hermes）grep 实跑 rc；哨兵①②逻辑代码逐字；auto-date 函数逐字；checkpoint mt 实读；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：cron **未挂**（待批）；注册表/flag/app **零改动**；仓外 Hermes 周检 skill 本体**未直读**；跨 DST  firing **未观察**；实时 canary_pass=False 推送**未接**（另裁）。呈裁：**ask10（cron 挂载，推荐监控模式 A）**＋ask9/ask7/§13.4 五项/§15.3 仍独立待裁。

### 21.6 ask10 执行记录（2026-11-29 16:54 CST，用户「按照建议执行」＝批准监控模式 A）——cron 已挂，覆盖 §21.5「cron 未挂」状态

- **精确变异**：crontab 460→461 行，diff 仅 `460a461` 一行新增（§21.2 原文逐字），无其他改动；备份 /tmp/crontab_backup_1129.txt（460 行）。`crontab -l | grep -c da_event_inject_report.py`=1。
- **验证②手动跑精确命令**（flock+timeout600，监控模式无 control）：rc=1 WARN 预期；产物 date=2026-11-27（auto 最新 checkpoint）∧canary_pass=True∧status=WARN∧issues=0∧**control.enabled=False（监控模式如设计）**∧安全 13 项 32/32∧production_write=False/paid_calls=0/db_writes=False；generated_at 2026-11-29T08:54:03Z；日志 logs/da_event_inject_report.log。
- **验证④哨兵**：`check_mounting()` canary 告警=**NONE**（无悬空/超龄/缺失；总 6 条属其他项）。
- **披露后果兑现**：latest.json 由带 control（§20.7）覆盖为 enabled=False；**带 control 版本仍存** content-addressed 2026-11-27/640c3bdf8430….json（enabled=True）＋/tmp/canary_ask8_fix_ctrl_1129/，监控版＝c4e0d523d9d8….json（enabled=False），两版并存不丢。
- **验证③次工作日 22:30 CST firing**：今日周日（11-29）cron 1-5 不 firing，**未观察**（待 11-30 周一 22:30 CST 后核 log＋mt＋date 推进）。
- **零批准范围外变异**：注册表/flag/config/app 零改动、无重启、DB 未触、无订单/LLM/OpenD/拉数据；eval_on_demand 维持 True。他人 WIP（38 项）未触碰未提交。
- **回滚**：删该 crontab 行（crontab 备份 /tmp/crontab_backup_1129.txt 可恢复）；产物层备份 /tmp/canary_prod_backup_1129/。
- **凭据**：/tmp/crontab_backup_1129.txt＋diff 460a461；logs/da_event_inject_report.log；生产 latest.json 实读；check_mounting canary=NONE；content-addressed 两版并存。本节纯追加＋handoff prepend。执行前 HEAD 7578555b4。
- **未验证/未做**：次工作日 firing 未观察（周日）；跨 DST firing 未观察；实时 canary_pass=False 推送未接（另裁）；仓外周检 skill 本体未直读。呈裁：ask9/ask7/§13.4 五项/§15.3 仍独立待裁（本轮核查给方案，见 §22）。

## §22 其余累积项核查确认＋可执行方案（2026-11-29 16:57 CST，只读提案，未执行任何治理变异）

> 承接用户「其余累积项请核查确认给出合理有效方案」。本节逐项核查现状（注册表纯读＋代码逐字）＋给可一键批准方案。**未写注册表/未改码/未停 cron/未翻 flag/无重启/DB 未触。** 每项独立待裁，一次一变量。

### 22.1 现状核查（注册表纯读，全 OBSERVING）

- 18 相关项全 `ShadowStatus.OBSERVING`（探针逐字）。ask7 复合 distinct 键**全注册表仅 exit_session_window 一条**（count_mode=`distinct:(date_et,symbol,exit_reason)`，:4442）。
- **ask7 bug 精确位**（_count_samples `distinct:` 分支）：`fld=count_mode.split(":",1)[1]` 把整串 `"(date_et,symbol,exit_reason)"` 当单字段名⇒`row.get(fld)`=None⇒`seen.discard(None)`⇒len=0；磁盘真值 distinct=4（§14.1）。其余 distinct 用户均单字段（fee_gate trade_id／ofi ts_et／instruction_conflict date／blocked_exit intent_id）⇒不受影响。
- §13.4 第 5 项（canary 另查）**已闭合**：ask6 重跑（§16）→ask8 仪表修复（§20）→e 刷产物（§20.7）→ask10 cron 挂载（§21.6）。

### 22.2 ask7＝_count_samples 复合 distinct 计数 bug 修复（测量层，独立低风险，建议批）

- **精确最小 diff**（仅 `distinct:` 分支，约 +6 行）：解析复合键——`if fld.startswith("(") and fld.endswith(")"): fields=[f.strip() for f in fld[1:-1].split(",")] else: fields=[fld]`；行内 `key=tuple(row.get(f) for f in fields) if len(fields)>1 else row.get(fields[0])`；`seen.add(key)`；标量分支 `seen.discard(None)` 行为逐字保留，复合分支丢弃全 None 元组。
- **向后兼容**：单字段用户 fields=[fld]⇒key=row.get(fld)⇒行为逐字不变；唯一变化 exit_session_window 0→4。**不改判据/不改 min_n/不改状态机**。
- **影子先行**：修前纯读探针 `_count_samples` 核 exit_session_window=0＋其余 distinct 项基线；修后同探针核 exit_session_window=4∧其余逐项不变（**不调 refresh_counts，避免状态迁移副作用**）；补单测（复合 4 记录/4 日⇒4、单字段回归、缺字段/空行）。
- **KR4 含义**：显示 0→4 **不改超编算术**（§14.1）；exit_session_window 是合法慢实验**不应 KILL**。
- **回滚**：git revert 单 commit（纯 .py＋测试）。**批准触发**：回复「批准 ask7」。

### 22.3 ask9 层 1＝fee_gate 治理结案（腾 1 KR4 名额，证据已齐 §17/§18，建议批）

- **依据**：§17 费用因果机制证伪（gross_gap 占 net_gap 105.9%，费用反抵消）＋欠功效（MDE80 $42.38）＋误杀 74.1%；§18 六面审计 9 活跃消费方⇒**结案≠即时退役**。
- **同批三件**（用户裁后一次执行）：① ShadowItem fee_gate_shadow status→KILLED＋verdict note（负结果留档，405 行不删）；② 词典 conclusion→终态标记（一致性哨兵 lexicon:296-318 强制）；③ ADJUDICATED note 更新（摘 2027-01-31 重看闹钟、标终态）。自动路由：check_mounting（KILLED skip）＋pending_adjudication（离 READY 面）。
- **cron 中间态＝record-only 续采**（eod_depth_gate §42.4-1 先例）：零代码变更、名额即腾、周检继续显示活读数（终态语境由词典/待裁面承载）；停采与代码退役留层 2。
- **维持 fee_gate_enforce=false**（零变更）；生产 admission fee_gate/fee_floor 独立（admission.py 字面量 0）不受影响。
- **层 2 staged 工程退役另裁**：周检路由→gate_ledger→audit 硬 import→停 cron→观察≥1 周检（12-05）→退役代码（DEB-20261114 §110），每步影子先行＋一次一变量。
- **回滚**：git revert 单 commit（注册表/词典/ADJUDICATED 纯 .py/.md）＋cron 未停故无调度回滚。**批准触发**：回复「批准 ask9 层 1」。

### 22.4 §15.3＝execution_tca Phase0→PERM（腾 1 KR4 名额，较可辩护，建议批）

- **依据**：Phase0 本只读 TCA 基建（n124 行但 gate 相关 filled_n=9/2days，远未达≥10 日∧≥30 成交门）；Phase1 点差门是**另一未来 C1 假设**，暂缓损失小。
- **精确改动**：ShadowItem execution_tca_spread_shadow graduation_criteria→PERMANENT_MEASURE（无毕业门）＋status 路由＋note（Phase0 只读 TCA 测量；Phase1 点差门须另立 RFC＋占未来 C1，不自动消失）。eval_on_demand 维持 True。
- **与 ask9 互补**：ask9（fee_gate KILL）＋本项（execution_tca PERM）⇒KEEP3（da_frequency_cap/risk_size_tier/budget_p3）＋entry_confirm＋be_half=**5**（§15.3 核心收敛）。**一次一变量：先 ask9 后本项，分两次批准/执行。**
- **诚实边界**：这是反转 11-14 KEEP5 定论的实质取舍（放弃点差门活假设的 Phase0 实验定性），非免费；Phase1 仍占未来 C1。最终 KR4 合规判属用户官方结算。
- **回滚**：git revert 单 commit。**批准触发**：回复「批准 execution_tca Phase0→PERM」。

### 22.5 §13.4 五项处置方案（第 5 项已闭）

1. **Tier 1 三动作**：(a) B7 转 PERMANENT_MEASURE（blocked_exit_opportunity/instruction_conflict/futu_channel_capital_flow/futu_channel_ofi_baseline/ssr_shadow_daily/da_blocked_cf/penetration_shadow——测量基建非净期望实验，DEB-20261114 §3B 原建议）；(b) ticket_size_breakeven→KILLED（mechanical_certain 结案、stale 57 天、无攒样判据，干净）；(c) **exit_session_window 不 KILL**（§14.1 根因已明=合法慢实验＋计数 bug，保留 OBSERVING，显示经 ask7 纠正）。B7/ticket 是否计实验桶须按 F5 口径核（B 类测量倾向不计）。
2. **Tier 3 名额分配＝采 §15.3 精化甲**（ask9＋execution_tca，见 22.3/22.4），非笼统「两条都是测量」一刀切；乙（砍 entry_confirm/be_half 浪费 n127/n80＋矛盾 11-05 重开裁）不推荐；丙（临时=7＋日落）须显式豁免非默认。
3. **s1_short_after_open（n4/40 慢）/ thesis_management（n1/30 young）**：建议暂缓采集腾位、重新预注册（低机会成本）；属价值判断须用户裁。exit_session_window 保留（合法慢实验）。
4. **Tier 4 A 类 ~24 闭轴 staged 路由**（最大占用但工程前置非即时）：先 lexicon-only（factor_neg_edge/confidence_tier_gate，§10 已起步）→路由生产消费方→配置停→观察一周→代码退役；**不 mass-KILLED**（六面全命中活跃消费方）。建议立 staged 责任人＋优先级清单，逐项六面（skill r1）。
5. **canary 另查——已闭合**（ask6/8/10）。

### 22.6 推荐执行顺序（一次一变量，每项独立批准）

1. **ask9 层 1**（fee_gate 治理结案，腾 1 名额，证据齐）→ 2. **execution_tca Phase0→PERM**（腾 1 名额）⇒核心 KEEP3+2=5 → 3. **ask7**（计数修复，独立低风险）→ 4. **Tier 1 B7→PERM＋ticket KILL**（治理清理）→ 5. **s1/thesis 暂缓**（用户价值裁）→ 6. **Tier 4 A 类 lexicon-only 起步**（staged）→ 7. **ask9 层 2**（12-05 周检观察后）。
- **KR4 收敛诚实底线**（§15.4）：无无痛路径；核心 7>5 经 ask9＋execution_tca 压到 5；A 类 ~24 闭轴是更大 slack 但 staged 工程前置；§6 12-21 MAT/EXT 竞争新名额前须先腾位。最终合规判属用户官方结算（明天 11-30 KR1）。

### 22.7 凭据 / 验证 / 未验证

- **凭据**：注册表纯读探针（18 项 status/count_mode/eval_on_demand 逐字）；_count_samples `distinct:` 分支代码逐字（fld=row.get 整串复合键⇒None⇒0）；复合键唯一用户 :4442；§13.1-§15.5/§17/§18 既有取证。本节纯追加（§0–§21.6 逐字不动）＋handoff prepend。取证前 HEAD 7578555b4（ask10 执行后未提交，本节与 §21.6 同批提交）。
- **验证**：注册表探针实跑；distinct 分支逐字；复合键 grep 唯一；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：ask7/ask9/execution_tca/Tier1/Tier4 **任何一项未执行**（全待裁）；注册表零写入；计数 bug 未修；A 类逐项六面本批未重跑（引 11-14 定论）；F5 实验桶精确计数口径未逐条核（B 类是否计入须确认）；仓外周检 skill 本体未直读。无 app/config/.env/注册表/crontab 改动（ask10 cron 除外，已批）、无重启、无订单/LLM/OpenD/拉数据；DB 未触。他人 WIP（38 项）未触碰未提交。

## §23 ask9 层 1 执行记录（2026-11-29 17:07 CST，用户「按建议执行」＝批准推荐顺序第一项）——fee_gate 治理结案三件同批已执行＋验证门通过；KR4 核心开放轴 7→6（仍 >5 合规未成立）

> 承接用户「按建议执行」。按 §22.6 推荐顺序与「一次一变量、每项独立批准」，本轮执行**第一项 ask9 层 1**（fee_gate 治理结案）；execution_tca/ask7/Tier1/s1+thesis/Tier4/ask9 层 2 仍逐项待裁。11-19 先例（注册表 :394）「按建议执行」=批准推荐提案。证据基＝§17 已完成之日聚类 t/MDE80/误杀/双窗口只读重分析（兑 §15.3 毕业门要求，非仅点估计）。

### 23.1 精确变异（三件同批＝一个治理变量，2 文件 30 insertions/12 deletions）

- **① ShadowItem fee_gate_shadow**（app/playbook/shadow_registry.py:3119-）：status OBSERVING→**KILLED**；＋last_evaluated=2026-11-29；＋verdict_history[1]（verdict=KILLED，evidence＝§17 机制证伪 gross 选择 105.9%/费用反抵消 blocked $4.19<kept $4.87＋日聚类 t−1.285 CI[−49.11,+10.22]含0/MDE80 $42.38 欠功效/双窗口不稳 W1 n9/W2 n99/误杀 74.1% 80of108；定性＝负结果治理结案**非统计证明零效应** observational 不能定因果；复活＝notional 当选择规则另立 RFC+预注册+攒功效）；notes 改 record-only 续采＋结案凭据＋层 2 另裁。**collection_retired=False 维持**（判据 KILLED≠停采，:75 设计分离）；eval_on_demand=False/intent=fee_floor_cost_guard/min_n=30/count_mode=distinct:trade_id/graduation_criteria 逐字不动。
- **② ADJUDICATED["fee_gate_shadow"]**（同文件 :762-）：read_at 2026-10-31→2026-11-29；**recheck_after 2027-01-31→""（摘重看闹钟）**；needs_user=False 维持；note_latest/note 改终态（✅终态＋结案凭据＋复活血路）；历史 10-22 重看注释留档不动＋加 11-29 终态注释。
- **③ 词典 SHADOW_LEXICON["fee_gate_shadow"]**（app/review/shadow_lexicon.py:183-）：conclusion 改终态标记「**已结案（KILLED, 2026-11-29 终裁, ask9 层 1）**」＋§17 负结果摘要＋复活血路；**删「下次重看 2027-01-31」活跃措辞**（一致性哨兵 :296-318 强制）；cls=AUTO_WATCH 维持（meta_label/overnight 终态先例同型，终态标记⇒合法）。
- **零其他改动**：config/unified_config.yaml fee_gate_enforce=false（:1894，11-06 用户裁）逐字不动；admission.py 不动（:333 读 config flag 非注册表 status）；crontab fee_gate 2 行（45 6 采集/47 6 报表）record-only 续采不动；数据产物 data/fee_gate_shadow.jsonl 405 行不删。

### 23.2 验证门（全过）

- py_compile 2 文件 OK。
- 注册表探针：fee_gate status=KILLED∧collection_retired=False∧eval_on_demand=False∧last_evaluated=2026-11-29∧verdict_history[0].verdict=KILLED。
- ADJUDICATED：read_at=2026-11-29∧recheck_after=''∧needs_user=False。
- **词典一致性哨兵** check_lexicon_registry_consistency()＝**0 矛盾**（fee_gate 无命中；终态标记=True∧cls=AUTO_WATCH∉_ACTIVE_CLS{WINDOW,NEEDS_USER}）。
- **check_mounting** fee_gate 命中=0（KILLED⇒:5699 `status not in (OBSERVING,READY)` 循环跳过自动路由）；总 6 条属其他项不变（budget_p3_sizing/confidence_tier_gate/instruction_conflict/backfill_fidelity_probe/us_overnight/da_event_preexecute）。
- **pending_adjudication 自动路由**：fee_gate 离活跃面（active face=False）；test_pending_adjudication_report 过（KILLED⇒状态变化面「结论已出」一次性抬升，非 READY 待裁）。
- **KR4 核心开放轴 7→6**：探针 core active=[da_frequency_cap_pivot_shadow/risk_size_tier_shadow/budget_p3_sizing/execution_tca_spread_shadow/entry_confirm_forward/be_half_at_arm_d]＝6（fee_gate 已闭）；**仍 >5，合规未成立**（§15.4），execution_tca 待下一项批准⇒5。最终合规判属用户官方结算。
- **测试**：registry 结构＋lexicon＋pending＋criteria 共 **39 passed**；test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle **1 失败＝既有**（budget_p3_sizing 悬空告警；git stash 隔离 2 文件后 pristine HEAD 复跑**同失败**实证，与 ask9 无关；属另项累积，本轮不修＝一次一变量）。
- **零生产副作用**：fee_gate_enforce=false 维持（admission 只判不拦写 metrics.would_reject）；live 路径读 config flag 非注册表 status⇒**无重启 needed**（治理消费方 Hermes 周检/脚本每次 fresh read；refresh_counts :5292 跳过非活跃⇒不会回改 KILLED）；DB 未触/无订单/LLM/OpenD/拉数据。

### 23.3 凭据 / 验证 / 未验证

- **凭据**：git diff（shadow_registry.py＋shadow_lexicon.py 合 30 insertions/12 deletions）；注册表/词典/check_mounting/ADJUDICATED 探针实跑；git stash 隔离 pristine HEAD 复跑 mounting 测试证既有失败；config:1894/crontab fee_gate 2 行实读。本节纯追加（§0–§22.7 逐字不动）＋handoff prepend。执行前 HEAD 66e2b89e4。
- **验证**：py_compile rc0；探针逐字；39 passed；stash 隔离复跑；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：execution_tca/ask7/Tier1/s1+thesis/Tier4/ask9 层 2 **未执行**（逐项待裁）；层 2 staged 工程退役未启动（12-05 周检观察锚点）；budget_p3_sizing 悬空告警＝既有另项未修；仓外周检 skill 本体未直读；KR4 最终合规判属用户官方结算（明天 11-30 KR1）。无重启（live 路径不消费 fee_gate status）；他人 WIP（38 项）未触碰未提交。
- **回滚**：git revert 本 commit（2 .py＋DEB＋handoff）；cron 未停故无调度回滚；config 未动；数据产物未删。

## §24 execution_tca Phase0→PERM 执行记录（2026-11-29 17:17 CST，用户「批准 execution_tca」＝批准推荐顺序第二项）——三处同批已执行＋验证门通过；KR4 核心开放轴 6→5（§15.3 核心收敛达成；总体合规仍未成立）

> 承接用户「批准 execution_tca」。按 §22.6 推荐顺序与「一次一变量、每项独立批准」，本轮执行**第二项 execution_tca Phase0→PERM**（§22.4）；ask7/Tier1/s1+thesis/Tier4/ask9 层 2 仍逐项待裁。批准触发与 §22.4 原文「批准 execution_tca Phase0→PERM」匹配（用户简写「批准 execution_tca」＝本项）。证据基＝§15.3（Phase0 本只读 TCA 基建，gate 相关 filled_n=9/2 ET 日远未达门，Phase1 点差门是另一未来 C1 假设）＋§12.7/§15.4 诚实底线。

### 24.1 精确变异（三处同批＝一个治理变量，2 文件 40 insertions/11 deletions）

- **① ShadowItem execution_tca_spread_shadow**（app/playbook/shadow_registry.py:1407-）：graduation_criteria→**PERMANENT_MEASURE**（无毕业门/无自动转生产；样本门 ≥10 ET 日 ∧ ≥30 笔仅用于复核而非自动裁决；**原 RFC-152 §5 预注册判据逐字留档**于新文本内）；＋no_adjudication_reason="PERMANENT_MEASURE:…"（refresh_counts :5299 提升条件 `not s.no_adjudication_reason` ⇒ 永久屏蔽机械迁 READY，ext_entry_risk_shadow :4543 先例同型）；＋last_evaluated=2026-11-29；＋verdict_history[1]（verdict=PERMANENT_MEASURE，evidence＝重分类依据＋定性反转披露＋Phase1 未来 C1＋采集不停）；notes 追加 reclassification 记录（原 late_fill 第二写方历史逐字留档）。**status 维持 OBSERVING**（PERM 不占 KR4 实验名额，非 KILLED/非停采）；eval_on_demand=True/config_key/min_n=30/count_mode=where:success=True/created=2026-10-20 **逐字不动**。
- **② ADJUDICATED["execution_tca_spread_shadow"]**（同文件 :170-）：read_at 2026-10-31→2026-11-29（记重分类治理决定日，非新统计读数）；**recheck_after 2027-01-31→""（摘重看闹钟**，PERM 由 no_adjudication_reason 永久屏蔽裁决通道不周期性推回）；needs_user=False 维持；note 改 ✅PERMANENT_MEASURE＋Phase1 未来 C1＋**历史 10/31 读数留档**（37 笔/8 ET 日未过门/点差 p50 13.79 p90 29.46/报价年龄 p50 1.89s p90 14.3s/计划→成交 均+111.4 中位+126.8 方向语义未定谳）。
- **③ 词典 SHADOW_LEXICON["execution_tca_spread_shadow"]**（app/review/shadow_lexicon.py:215-）：conclusion 改「已重分类为永久测量（PERMANENT_MEASURE）」＋Phase1 未来 C1＋历史读数留档＋KR4 核心 6→5（总体未成立）；**删「下次重看 2027-01-31」活跃措辞**；**cls WINDOW→AUTO_WATCH**（WINDOW=「等预注册窗到期自动结算」对无结算窗的 PERM 已不成立；AUTO_WATCH=「自动续观无需用户动作」合 PERM 语义；fee_gate/meta_label/top_movers 无动作先例同型。消费方核实：pending_adjudication_report cls 仅用于 ready 面路由＋sig 变化检测，本项 PERM 后离 ready 面 ⇒ cls 不影响路由，只关语义正确＋一次性 ④ 状态变化面推送；一致性哨兵 :296-318 只查 KILLED/SUPERSEDED/GRADUATED，本项 OBSERVING ⇒ 不触发）。
- **零其他改动**：config/unified_config.yaml execution_tca_shadow_enabled=true（:1429）逐字不动 ⇒ 两写方（pipeline＋late_fill_evidence.py）续采；crontab 不动；data/shadow/execution_tca.jsonl 不删；其他注册表项/词典条目逐字不动。

### 24.2 验证门（全过）

- py_compile 2 文件 OK。
- 注册表探针：execution_tca status=OBSERVING ∧ no_adjudication_reason.startswith('PERMANENT_MEASURE')=True ∧ graduation_criteria.startswith('PERMANENT_MEASURE')=True ∧ eval_on_demand=True ∧ config_key 不变 ∧ min_n=30/count_mode/created 不变 ∧ last_evaluated=2026-11-29 ∧ verdict_history[0]=(2026-11-29, PERMANENT_MEASURE)。
- ADJUDICATED：read_at=2026-11-29 ∧ recheck_after='' ∧ needs_user=False。
- **词典一致性哨兵** check_lexicon_registry_consistency()＝**0 矛盾**；cls=AUTO_WATCH ∧ conclusion 无「重看」。
- **check_mounting** execution_tca 命中=**0**（eval_on_demand=True 免①挂载核对；数据文件存在续采 ⇒ ②不超龄）；总 6 条属其他项不变（budget_p3_sizing/confidence_tier_gate/instruction_conflict/backfill_fidelity_probe/us_overnight/da_event_preexecute）。
- **pending_adjudication 自动路由**：execution_tca 离 READY 面（refresh_counts 不再提升 ⇒ status=OBSERVING/ready=False/needs_adjudication=False/recheck_after=''）；一次性 ④ 状态变化面推送（sig 变化：READY→OBSERVING＋recheck 摘＋cls 变），随后静默。
- **KR4 核心开放轴 6→5**：探针 core open（OBSERVING ∧ 非 PERM）=[da_frequency_cap_pivot_shadow/risk_size_tier_shadow/budget_p3_sizing/entry_confirm_forward/be_half_at_arm_d]＝**5**（§15.3 核心收敛达成＝KEEP3＋entry_confirm＋be_half）。**口径注**：risk_size_tier_shadow 带 IN_SAMPLE_COUNTERFACTUAL 挂账（非 PERM）仍计核心开放实验轴（与 ask9 记录 6 同口径）；若按「空 reason」计会误排除它。机械分桶：OBSERVING 68（不变）/ PERM 19→**20** / 空 reason（EXPERIMENT＋3 DORMANT）39→38。
- **诚实底线（总体合规仍未成立）**：§12.7/§15.4 — 核心 6→5 只是 §15.3 窄口径收敛；总体 OBSERVING 68 仍远超 ≤5（EXPERIMENT ~35＋A 类 ~24 闭轴 staged 未路由＋超编候选 s1/thesis/exit_session_window 仍开放），**KR4 ≤5 合规截至 11-29 未成立**，本项不改变该结论；最终合规判属用户官方结算（明天 11-30 KR1）。
- **测试**：registry 结构＋lexicon＋pending＋criteria 8 文件共 **48 passed/0 failed**；test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle **1 失败＝既有**（budget_p3_sizing 产出超龄 22 天悬空；本轮 pathspec 限定 git stash 隔离 2 文件后 pristine HEAD 复跑**同失败**实证，stash 期间 WIP=38 未触碰 ⇒ 与本项无关属另项累积本轮不修＝一次一变量）。
- **零生产副作用**：execution_tca_shadow_enabled=true 维持（采集不停）；live 路径读 config_key 非注册表 status ⇒ **无重启 needed**（治理消费方 Hermes 周检/脚本每次 fresh read；refresh_counts :5299 `not no_adjudication_reason` 屏蔽提升不回改 OBSERVING）；DB 未触/无订单/LLM/OpenD/拉数据。

### 24.3 凭据 / 验证 / 未验证

- **凭据**：git diff（shadow_registry.py 38+/9− ＋ shadow_lexicon.py 2+/2− ＝ 40 insertions/11 deletions）；注册表/词典/check_mounting/ADJUDICATED/pending 探针实跑；pathspec 限定 stash 隔离 pristine HEAD 复跑 mounting 测试证既有失败（WIP=38 未触碰）；config:1429/crontab 实读。本节纯追加（§0–§23.3 逐字不动）＋handoff prepend。执行前 HEAD 90eb3ec02。
- **验证**：py_compile rc0；探针逐字（OBSERVING/PERM/eval_on_demand=True/recheck_after=''/一致性 0/check_mounting execution_tca=0/KR4 core=5/PERM 20）；48 passed；stash 隔离复跑；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：ask7/Tier1/s1+thesis/Tier4/ask9 层 2 **未执行**（逐项待裁）；Phase1 点差门**未提案**（仍占未来 C1，须另立 RFC＋预注册＋用户批准）；层 2 staged 工程退役未启动（12-05 周检锚点）；budget_p3_sizing 悬空＝既有另项未修；仓外周检 skill 本体未直读；KR4 最终合规判属用户官方结算。无重启（live 路径不消费 execution_tca status）；他人 WIP（38 项）未触碰未提交。
- **回滚**：git revert 本 commit（2 .py＋DEB＋handoff）；采集未停故无采集回滚；config 未动；数据产物未删。**定性反转披露**：本项反转 11-14 KEEP5 实质取舍（放弃 Phase0 作为毕业门实验的定性），非免费腾位；Phase1 仍占未来 C1、不自动消失。

## §25 ask7 可执行批准项就绪（预案，未执行）：_count_samples 复合 distinct 计数修复——唯一变异＝`distinct:` 分支解析复合键（~+8 行）＋新单测文件；零判据/min_n/状态机/其他计数分支改动

> 承接用户「继续」（有界只读，§21 先例）→把 §22.2 ask7 整理为可一键批准项。**本节只读取证＋预案，未改码/未写注册表/未调 refresh_counts/未重启。** 推荐顺序第三项（§22.6：ask9 层 1✅→execution_tca✅→**ask7**→Tier1→s1/thesis→Tier4→ask9 层 2）。

### 25.1 取证（bug 机理＋磁盘真值＋唯一复合用户＋消费方＋影响面）

- **bug 精确位**（app/playbook/shadow_registry.py:5418-5430，`.jsonl` 块内 `distinct:` 分支）：`fld=s.count_mode.split(":",1)[1]` 把整串 `"(date_et,symbol,exit_reason)"` 当**单字段名**⇒`row.get(fld)`=None⇒`seen={None}`⇒`seen.discard(None)`⇒**恒 0**。
- **磁盘真值**（data/shadow/exit_session_window_shadow.jsonl 实读）：4 行 0 坏行，date_et/symbol/exit_reason 三字段全在，**4 个不同元组**＝(11-05, US.ALB, SL_BREAKEVEN)/(11-11, US.NET, SL_TRAIL_LOCK)/(11-16, US.PDD, SL_TRAIL_LOCK)/(11-25, US.BABA, SL_TRAIL_LOCK)。修前真实 `_count_samples` 探针＝**0**（/tmp/ask7_probe_1129.log）。
- **唯一复合用户**：全注册表 16 个 `distinct:` 用户，复合键仅 exit_session_window（:4489；条目 :4476-4500，min_n=20，created 2026-11-04，stale_expected=True，eval_on_demand=True，no_adjudication_reason=''）；其余 15 个均标量（ts_et/collected_at/trade_id/date/decision_id/et_date/intent_id/stop_order_id）。
- **修前基线＋内联模拟**（不改文件，带 `.jsonl` 后缀守卫）：仅 exit_session_window **0→4**，其余 15 项逐项不变（ofi 5168/gap_alignment 820/fee_gate 405/blocked_exit 174/instruction_conflict 24/short_funnel 69/ue_quote_freshness 53/eth_held 2/overnight_earnings 2/ue_tier 20/premarket_peer 98/regime_divergence 51/ue_short_boost 54/iv_hv 317/broker_stop_drift None）。**诚实披露（模拟伪影）**：首轮模拟未带后缀守卫曾把 iv_hv 误算 0——其 data_path＝`iv_hv_residual_latest.json`（**.json** 走固定键扫描分支，根本不经过 `distinct:` 分支）；加守卫后消除。真实修复只动 `.jsonl` 块内 `distinct:` 分支，iv_hv 型路径零影响。broker_stop_drift None＝数据文件缺失（另轴，本项不覆盖）。
- **消费方与状态机**：`refresh_counts`（:5327）提升条件 :5346-5348＝`OBSERVING ∧ not no_adjudication_reason ∧ current_n≥min_n`；调用方＝criteria_status.py:100（pending_adjudications）/shadow_board.py:709/verify_entry_anchor_dual_live.py:74。esw min_n=20，**4<20 ⇒ 修后无状态迁移**；no_adjudication_reason='' ⇒ 未来 n≥20 机械迁 READY 是**设计路径**（修前被 bug 永久堵死，修后恢复）。探针**不调 refresh_counts**（避免内存态迁移副作用）。
- **影响面＝测量显示层**：注册表 current_n 显示 0/20→4/20＋机械提升通道恢复；**eval_script 不受影响**——scripts/exit_session_window_shadow_report.py 自计 `len(rows)`/distinct date_et（:78/:84），不 import `_count_samples` ⇒ 判据证据面从来独立于本 bug。写方 app/playbook/exit_session_window_shadow.py＋config unified_config.yaml:1137 `exit_session_window_shadow_enabled: true` 不动 ⇒ 采集不停。
- **无词典/ADJUDICATED 条目**（grep rc=1）⇒ 本项＝单 .py 文件＋新测试文件，不触词典一致性哨兵（esw OBSERVING 非终态，哨兵 :296-318 只查 KILLED/SUPERSEDED/GRADUATED）。
- **KR4 算术不变**（探针实跑）：OBSERVING 68/PERM 20/core_open 5（be_half_at_arm_d/budget_p3_sizing/da_frequency_cap_pivot_shadow/entry_confirm_forward/risk_size_tier_shadow）；esw 属超编候选非核心 7 ⇒ 本项**不腾名额**，总体合规未成立结论不变。check_mounting esw 命中＝0（stale_expected=True 豁免超龄；总 6 属其他项）。
- **测试面**：tests/test_exit_session_window_shadow.py 只测写方模块，无断言依赖 buggy 0；既有测试无 `distinct:` 计数覆盖（grep 空白）⇒ 新增独立测试文件，不改既有测试。

### 25.2 精确改动（预案，未应用；唯一 .py 变异＝`distinct:` 分支）

app/playbook/shadow_registry.py :5418-5430 替换为（净 ~+8 行，执行时以 git diff --numstat 实测为准）：

```python
            if s.count_mode.startswith("distinct:"):
                fld = s.count_mode.split(":", 1)[1]
                # 2026-11-29 ask7: 复合键 "(a,b,c)" 解析为字段元组 (此前整串当单字段名 ⇒ 恒 0);
                # 标量路径逐字保留; 复合行缺任一键字段 ⇒ 跳过不伪造样本。
                _compound = fld.startswith("(") and fld.endswith(")")
                _fields = [f.strip() for f in fld[1:-1].split(",")] if _compound else [fld]
                seen = set()
                for _line in open(p, encoding="utf-8"):
                    if not _line.strip():
                        continue
                    try:
                        _r = _j.loads(_line)
                        if len(_fields) > 1:
                            _key = tuple(_r.get(f) for f in _fields)
                            if any(v is None for v in _key):
                                continue
                            seen.add(_key)
                        else:
                            seen.add(_r.get(_fields[0]))
                    except Exception:
                        _log.warning("jsonl parse failed", exc_info=True)
                        continue
                seen.discard(None)
                return len(seen)
```

- **语义取舍（与 §22.2 的微差，诚实披露）**：复合行**缺任一键字段即跳过**（不伪造样本），较 §22.2「丢弃全 None 元组」略收紧；当前数据 4 行全字段齐，两种语义同＝4。标量分支（含 `seen.discard(None)`／异常 warning 日志）行为逐字保留；单字段括号 `"(date)"` 退化标量。
- **零其他改动**：`distinct_where:`/`where:`/`where_nonempty:`/`json_key:`/目录分支/固定键扫描/`.json` 分支全不动；判据/min_n/count_mode/状态机/注册表条目/词典/config/cron 全不动。
- **新单测** tests/test_shadow_registry_compound_distinct.py（新文件，不改既有测试）：①复合 4 行 4 元组⇒4；②重复元组去重；③缺字段行不计；④坏 JSON/空行跳过；⑤标量回归（distinct:date 等）行为不变；⑥单字段括号退化标量；⑦非 .jsonl 路径不经过本分支（iv_hv 型 .json 固定键回归）。

### 25.3 影子先行验证门 / 零生产风险 / 回滚

- **批准后验证门**：a. py_compile OK；b. 修后同探针（**不调 refresh_counts**）核 esw＝4 ∧ 其余 15 distinct 用户逐项＝修前基线（/tmp/ask7_probe_1129.log）；c. 新单测＋registry/lexicon/pending/criteria 8 文件（48 基线）＋test_exit_session_window_shadow.py 全过；既有 mounting batch_a 失败若复现按 pathspec 限定 stash 隔离 pristine HEAD 复跑实证归属（WIP 不触碰）；d. KR4 分桶探针不变（OBSERVING 68/PERM 20/core 5）∧ check_mounting esw＝0；e. config:1137=true/写方/cron 实读未动。任一不符即停不落档执行记录。
- **零生产风险**：`_count_samples` 仅治理测量层消费（refresh_counts/看板/待裁面），live 交易路径不 import；无重启（治理消费方 fresh read）；DB 未触/无订单/LLM/OpenD/拉数据。
- **回滚**：git revert 单 commit（1 .py＋1 新测试＋DEB＋handoff）；数据未删/config 未动/采集未停。

### 25.4 诚实边界 / 批准触发

- **修计数≠实验毕业≠盈利**：esw 4/20 仍远未达门；预注册判据（≥10 交易日 ∧ ≥20 记录 ∧ 09:35 档 ΣΔ>0 ∧ 日聚类 t≥2 ∧ 正日占比≥60%）逐字不变；历史 35 笔同类回放六档全负 ⇒「不改行为先留痕」定性不变。
- **本项不腾 KR4 名额**（esw 仍 OBSERVING 超编候选）；总体 KR4 ≤5 合规未成立结论不变（§12.7/§15.4），最终判属用户官方结算。
- **修后未来 n≥20 会机械迁 READY**（设计路径恢复，非本项新增行为）；READY≠毕业，仍须 eval_script 实测判据。
- 仓外 Hermes 周检 skill 本体未直读（消费方据 §21 取证＋仓内 grep）。
- **批准触发**：用户回复「**批准 ask7**」⇒应用 §25.2 diff＋新单测＋验证门 a–e＋落档执行记录（§25.x）；**未批准前零变异**。

### 25.5 凭据 / 验证 / 未验证

- **凭据**：/tmp/ask7_probe_1129.log（修前 16 项基线＋内联模拟仅 esw 0→4＋磁盘真值 4 元组＋KR4 分桶 68/20/5＋check_mounting esw=0）；代码逐字 :5418-5430/:5346-5348/:4476-4500；config:1137 实读；词典/ADJUDICATED grep rc=1；tests grep（写方测试无 buggy 0 依赖）。本节纯追加（§0–§24.3 逐字不动）＋handoff prepend。取证前 HEAD 3cdf2a701。
- **验证**：探针实跑（未调 refresh_counts）；数据 4 行实读；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：diff **未应用**；新单测**未写未跑**；修后探针**未跑**（执行时跑）；注册表/flag/config/app/cron **零改动**；无重启；DB 未触/无订单/LLM/OpenD/拉数据。他人 WIP（38 项）未触碰未提交。呈裁：**ask7**＋后续 Tier1（B7→PERM＋ticket KILL＋esw KEEP）/s1+thesis/Tier4 lexicon/ask9 层 2 仍逐项待裁。

### 25.6 ask7 执行记录（2026-11-29 17:32 CST，用户「批准 ask7」＝批准推荐顺序第三项）——distinct: 分支复合键修复已应用＋验证门 a–e 全过；esw 计数 0→4，其余 15 项逐字不变，KR4 算术不变（本项不腾名额）

> 承接用户「批准 ask7」。按 §22.6 推荐顺序与「一次一变量、每项独立批准」，本轮执行**第三项 ask7**（§25.2 预案原文应用）；Tier1/s1+thesis/Tier4/ask9 层 2 仍逐项待裁。

- **精确变异（2 文件）**：① app/playbook/shadow_registry.py `distinct:` 分支（:5418-5430）按 §25.2 原文应用，git diff --numstat 实测 **12 insertions/1 deletion**（预案「~+8」为估计，实测净 +11，诚实披露）；复合键解析 `_compound`/`_fields`，复合行缺任一键字段跳过不伪造样本，标量分支含 `seen.discard(None)`/warning 逐字保留；`distinct_where:`/`where:`/`where_nonempty:`/`json_key:`/目录/固定键/`.json` 分支零改动。② 新文件 tests/test_shadow_registry_compound_distinct.py（**8 测试**：契约钉/4 元组/去重/缺字段/坏行空行/标量回归/单字段括号/非 jsonl `.json` 固定键回归）。注册表条目/判据/min_n/count_mode/状态机/词典/config/cron 全不动。
- **验证门 a–e 全过**：
  - a. py_compile 2 文件 OK。
  - b. 修后探针（/tmp/ask7_after_probe_1129.log，**不调 refresh_counts**）：esw＝**4** ∧ 其余 15 distinct 用户逐项＝修前基线（**ALL_MATCH=True**）；esw status=OBSERVING 不变（4<20 无迁移）。
  - c. 新单测 8＋8 文件基线 48＋写方 test_exit_session_window_shadow 22＝**78 passed/0 failed**（/tmp/ask7_tests_1129.log）；修前 pristine 8 文件基线 48 已先跑确认（/tmp/ask7_baseline8_1129.log）。
  - d. KR4 分桶探针不变：OBSERVING **68**/PERM **20**/core_open **5**；check_mounting esw 命中＝0（总 6 属其他项）。
  - e. config:1137 `exit_session_window_shadow_enabled: true` 实读未动；写方/报表 git status clean；crontab **461** 行不变（esw cron＝0，eval_on_demand）。
- **既有失败诚实披露**：test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle 1 失败＝budget_p3_sizing 产出超龄悬空；pathspec 限定 git stash 隔离 shadow_registry.py 后 pristine HEAD 复跑**同失败**实证（stash 期间 WIP＝38 未触碰，pop 后 diff 12/1 恢复、新测试文件在）⇒ 与 ask7 无关属另项累积本轮不修（一次一变量）。
- **零生产副作用**：`_count_samples` 仅治理测量层消费，live 交易路径不 import；无重启（治理消费方 fresh read）；DB 未触/无订单/LLM/OpenD/拉数据；采集不停（config＝true/写方不动）。
- **凭据**：/tmp/ask7_probe_1129.log（修前）＋/tmp/ask7_after_probe_1129.log（修后 ALL_MATCH）＋/tmp/ask7_baseline8_1129.log（48）＋/tmp/ask7_tests_1129.log（78）；git diff 12/1；stash 隔离复跑；config:1137/crontab 461 实读。本节纯追加（§0–§25.5 逐字不动）＋handoff prepend。执行前 HEAD 6e0795099。
- **验证**：py_compile rc0；探针逐字；78 passed；stash 隔离；DEB git diff --numstat 删除＝0、grep -c '^-[^-]'＝0；handoff prepend。
- **未验证/未做**：Tier1/s1+thesis/Tier4/ask9 层 2 **未执行**（逐项待裁）；esw 4/20 远未达门（**修计数≠毕业≠盈利**）；总体 KR4 合规未成立结论不变；仓外周检 skill 未直读；budget_p3_sizing 悬空＝既有另项未修。
- **回滚**：git revert 本 commit（1 .py＋1 新测试＋DEB＋handoff）；数据未删/config 未动/采集未停。

## §26 Tier1 执行记录（2026-11-29 17:42 CST，用户「批准 Tier1」）——干净子集 ticket_size_breakeven KILL 已执行（注册表唯一变异，OBSERVING 68→67）；B7 blanket PERM 前提证伪 ⇒ HALTED 未执行，逐项纠正方案呈裁；esw KEEP＝no-op

> 承接用户「批准 Tier1」。Tier1 原定义（§13.5/§22.6）＝(a) B7 七项→PERMANENT_MEASURE＋(b) ticket_size_breakeven→KILLED＋(c) exit_session_window KEEP。**本轮取舍：只执行干净无争议子集 (b)；(c) 已是 no-op；(a) 取证证伪前提 ⇒ HALTED 不盲批，逐项纠正方案呈用户重裁。** 一次一变量、影子先行＋落档。

### 26.1 为什么 B7 blanket PERM 被 HALTED（前提证伪，关键诚实披露）

- **原前提**：§22.6 (a) 引 DEB-20261114-KR4-consolidation §3B 把 B7 归「B 测量/审计（测量基建非净期望实验）」⇒ 建议转 PERM 腾 KR4 名额。
- **取证更正①（原文条件式）**：§3B 原文（:37）是「**转 PERMANENT_MEASURE 或保留**」——条件式，非一刀切 mandate；且 da_event_prompt_canary 早已单列 Tier2（UNKNOWN），B7＝8−canary＝7。
- **取证更正②（逐项 graduation_criteria 实读）**：5/7 带**预注册毕业门**＝活实验，非测量基建。blanket PERM 会 (i) 把 capital_flow 的 FAIL_INTERIM 负结果洗白成「永久测量」(ii) 把 4 条活假设的毕业门抹掉 ⇒ **违反用户「失败保留失败结果／不靠增加功能维持快要盈利叙事」原则**。PERM 重分类＝实质取舍非免费腾位（execution_tca §24 先例已披露同型反转）。
- **结论**：(a) 不执行。逐项纠正方案见 §26.4，呈用户独立批准（一次一变量）。

### 26.2 B7 逐项取证（graduation_criteria 实读，未改任何条目）

| id (line) | graduation_criteria 实读 | 定性 | 纠正建议（未执行） |
|---|---|---|---|
| ssr_shadow_daily (:2000) | 「**无独立毕业门** — 先验分布采集…供 RFC-062 G2-2 引用」 | 真测量基建 | **PERM 可成立**（唯一干净候选；notes 已明「达标≠转正」） |
| blocked_exit_opportunity (:4617) | 「判据未定 N/M 前本项不转正（纯观测）」但读数供另立 DEB 预注册 N/M 行为变更 | 边界（前置测量→未来行为实验） | PERM 边界／倾向 KEEP（转 PERM 会封死未来 N/M 实验路径）；ADJ recheck |
| instruction_conflict_shadow (:4303) | RFC-125 §5 预注册 5 条件 enforcement 门 | **活实验** | **KEEP**（阶段1 enforcement 前置门） |
| futu_channel_ofi_baseline (:1211) | 「OFI 增量与后续窗口收益 IC 显著才毕业」 | **活实验** | **KEEP**（capital_flow 增量 IC 的 OFI 基线） |
| da_blocked_cf (:1974) | 判据字典 B14 预注册 ±0.15%/p≤0.05 三态门 | **活实验** | **KEEP**（门有效性审计，cron 在采） |
| penetration_shadow (:2045) | 判据字典 B17 n≥20/matched≥8/precision≥0.7/**minority≥8** | **活实验**（10-24「数学上不可裁」minority 5<8） | **另案复核**（minority 臂在 0.942 V回基率下可能不可达 ⇒ 是否重预注册须用户裁，非 blanket PERM） |
| futu_channel_capital_flow (:1139) | DEB-20260812 §五预注册增量 IC 门；verdict **FAIL_INTERIM**（8/29 OOS 双窗异号） | **活实验带负结果** | **KILL 判据（带证据）非 PERM**；🔒 9/21 用户裁「不停采」⇒ collection_retired=False 维持（原料有生产消费方 intraday_reentry 盘中背离门） |

### 26.3 ticket_size_breakeven KILL 执行（注册表唯一变异，干净子集）

- **精确变异（1 文件 20 insertions/2 deletions）**：app/playbook/shadow_registry.py ticket_size_breakeven（:4189-）status OBSERVING→**KILLED**＋last_evaluated=2026-11-29＋verdict_history[1]（KILLED，evidence＝mechanical_certain 治理结案）＋notes 追加结案（原文逐字保留）；graduation_criteria/eval_on_demand=True/stale_expected=True/min_n=30/config_key=None/created=2026-07-11/data_path/eval_script 逐字不动。**无 no_adjudication_reason**（KILLED 不需要，refresh_counts :5346 只提升 OBSERVING）。
- **安全核实（KILL 零生产副作用）**：① 无 cron（crontab grep=0）② 无词典条目（shadow_lexicon grep=0）③ 无 ADJUDICATED 条目（grep=0）⇒ **注册表唯一变异**，不触一致性哨兵（lexicon:296-318 只迭代 SHADOW_LEXICON.items()，本项无条目）。④ 消费方 rfc192_verification.py（SSO_FEE_CONST=0.21/费用公式 max(39800/N,262/P)+0.21）/session_attribution.py/trivial_rule_control_arm.py 引用**脚本常量与 SSOT 公式**，不读注册表 status ⇒ KILL 安全。⑤ 产物 latest.json＋scripts/ticket_size_breakeven.py 保留备查（非停采，无采集可停）。
- **验证门全过**：a py_compile OK；b 探针 ticket=KILLED∧verdict_history[-1]=KILLED∧last_evaluated=2026-11-29∧保留字段逐字；c KR4 分桶 pristine→patched **OBSERVING 68→67／activePERM 20→20／core_open 5→5**（activePERM＝OBSERVING∧nar PERMANENT_MEASURE；ticket 非 core7、无 nar ⇒ PERM/core 不变；premarket_peer_shadow KILLED 带 nar 故 all-nar=21 但 active=20，与 handoff 基线一致）；d 一致性哨兵 **0 矛盾**；e check_mounting ticket 命中=**0**（KILLED 自动跳过，总 6 属其他项）；f 8 文件基线 **48 passed/0 failed**；g config/cron 实读未动（crontab 461）。
- **既有失败诚实披露**：test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle 1 失败＝budget_p3_sizing 超龄 22 天悬空；pathspec 限定 git stash 隔离 shadow_registry.py 后 pristine HEAD 复跑**同失败**实证（stash 期间他人 WIP 38 未触碰，pop 后 ticket=KILLED 恢复）⇒ 与本轮无关属另项累积本轮不修。
- **诚实底线**：ticket KILL＝治理结案（mechanical_certain 已定案），**非盈利结论**；不腾核心名额（ticket 非 core7）；总体 KR4 ≤5 合规仍未成立（OBSERVING 67 远超 5），最终判属用户官方结算。

### 26.4 纠正后的 B7 逐项方案（全部未执行，呈用户独立批准）

推荐逐项顺序（一次一变量，每项回复「批准 X」独立执行）：
1. **ssr_shadow_daily→PERM**（唯一干净候选，真无毕业门）：graduation_criteria→PERMANENT_MEASURE＋no_adjudication_reason＋last_evaluated＋verdict_history；status 维持 OBSERVING；采集不停（cron 25 6 在采，eval 写库不整跑走只读 SQL）。**腾 1 KR4 名额**（activePERM 20→21，OBSERVING 不变）。
2. **futu_channel_capital_flow→KILL 判据（带 FAIL_INTERIM 证据）**：status KILLED＋verdict_history 记 8/29 FAIL_INTERIM 负结果；**collection_retired=False 维持**（🔒 9/21 用户裁不停采，原料有生产消费方）；判据退役≠采集退役。**这是保留失败结果，非洗白**。须用户确认「KILL 判据但不停采」语义。
3. **instruction_conflict_shadow／futu_channel_ofi_baseline／da_blocked_cf→KEEP 活实验**（不动；毕业门保留，继续攒样/裁决）。
4. **blocked_exit_opportunity→KEEP 或 PERM 边界**（倾向 KEEP：纯观测但供未来 N/M 行为变更 DEB；转 PERM 封死该路径＝实质取舍须用户裁）。
5. **penetration_shadow→另案复核**（B17 minority≥8 臂在 0.942 V回基率下 10-24 实测 minority=5「数学上不可裁」⇒ 复核门是否可达；若不可达须重预注册＝用户裁，非 blanket PERM／非自动 KILL）。

### 26.5 凭据 / 验证 / 未验证 / 回滚

- **凭据**：/tmp/tier1_probe_1129.py（ticket=KILLED/分桶/一致性0/mounting ticket=0）＋/tmp/final_buckets_1129.py（pristine 68/20/5→patched 67/20/5 ALL_BUCKET_GATES_PASS）＋/tmp/perm_status_1129.py（activePERM=20 reconciled）；git diff shadow_registry.py 20/2；8 文件 48 passed；stash 隔离复跑 mounting 既有失败；config/crontab 461 实读；B7 七项 graduation_criteria 逐字 :2000/:4617/:4303/:1211/:1974/:2045/:1139；DEB-20261114 §3B :37 原文「或保留」。本节纯追加（§0–§25.6 逐字不动）＋handoff prepend。执行前 HEAD b7b04fac4。
- **验证**：py_compile rc0；探针逐字；48 passed；stash 隔离；DEB git diff --numstat 删除=0、grep -c '^-[^-]'=0；handoff prepend。
- **未验证/未做**：**B7 任何一项未执行**（ssr PERM/capital_flow KILL/三项 KEEP/blocked_exit/penetration 全待裁）；esw KEEP＝no-op（已 OBSERVING，ask7 已修计数）；总体 KR4 合规未成立；仓外周检 skill 未直读；budget_p3_sizing 悬空＝既有另项未修。无重启（live 路径不消费 ticket status）；DB 未触/无订单/LLM/OpenD/拉数据；他人 WIP 38 未触碰未提交。
- **回滚**：git revert 本 commit（1 .py＋DEB＋handoff）；ticket 数据/脚本未删/config 未动/采集未停（本项无采集）。

## §27 B7 逐项第①项 ssr_shadow_daily→PERM 已执行（注册表唯一变异，2026-11-29 17:53 CST，用户裁「批准 继续」）

### 27.1 批准范围与取舍

- 承接用户「批准 继续」＝批准 §26.4 纠正后 B7 逐项推荐顺序**第①项 ssr_shadow_daily→PERM**（唯一干净候选）。**一次一变量**：本轮只执行 ssr 一项；②capital_flow KILL／③三项 KEEP／④blocked_exit／⑤penetration 仍逐项待裁，未执行。
- **为什么 ssr 是干净候选**：B7 七项 graduation_criteria 实读（§26.2），仅 ssr 自述「**无独立毕业门** — 先验分布采集」，是给未来 RFC-062 G2-2 合规拒单门实盘化提供触及率分布的**原料面**，不是一道要裁决的门；notes 2026-09-26 已裁「达标≠转正/接线，给 READY 反而造永不结案的假待裁项」。本次重分类把该裁定**正式固化**为 PERMANENT_MEASURE，非新结论。
- **与 blanket PERM 的区别**：§26 已证伪 B7 一刀切前提（5/7 带预注册毕业门＝活实验），blanket PERM 会洗白 capital_flow FAIL_INTERIM 负结果＋抹掉 4 活假设 ⇒ HALTED。ssr 单独 PERM 不触及其余六项，**不洗白任何负结果**。

### 27.2 精确变异（1 文件 28 insertions/4 deletions）

app/playbook/shadow_registry.py ssr_shadow_daily（:2000-）：
- graduation_criteria → `PERMANENT_MEASURE: …` 前缀＋**原判据逐字留档**（「无独立毕业门 — 先验分布采集…供 RFC-062 G2-2 引用」）。
- **新增** no_adjudication_reason=`PERMANENT_MEASURE: …`（堵 refresh_counts :5364 机械迁 READY 提升门：`status==OBSERVING and not no_adjudication_reason`）。
- last_evaluated 2026-09-01→**2026-11-29**（记治理决定日，非新读数）。
- verdict_history **追加** {2026-11-29, PERMANENT_MEASURE}，**BACKFILL_DONE（2026-09-01）逐字保留**。
- notes 追加结案段（**原文逐字保留**，含 2026-09-26 真 n 读数与 2026-11-07 复算 191 行/56 日期）。
- **status 维持 OBSERVING**；config_key=None/min_n=30/created=2026-08-02/data_path/eval_script **逐字不动**；无 eval_on_demand/stale_expected 字段（默认 False，未新增）。

### 27.3 安全核实（PERM 零生产副作用）

- **无词典条目**（shadow_lexicon grep=0）、**无 ADJUDICATED 条目**（grep=0）⇒ **注册表唯一变异**，不触一致性哨兵（lexicon 只迭代 SHADOW_LEXICON.items()，本项无条目）。
- **消费方**：仅 scripts/kr3_runup_shadow.py:125 注释＋scripts/ssr_shadow_daily.py 自身；无任何生产路径读注册表 status ⇒ PERM 零生产副作用。
- **采集不停**：cron `25 6 * * 2-6 scripts/ssr_shadow_daily.py`（crontab 第255行）维持，PERM≠停采；**eval 写库**（scripts/ssr_shadow_daily.py:103 UPDATE）⇒ 按副作用纪律**不整跑**，真 n 走只读 SQL（2026-11-07 复算 191 行/56 日期≥30，本轮未重跑 eval/未触 DB）。
- **check_mounting**：①eval 经 cron 在挂⇒不报悬空；②data_path `.db` 型跳过超龄⇒**ssr 命中=0**（总 6 属其他项）。

### 27.4 验证门全过

- a py_compile rc0。
- b 探针（/tmp/ssr_probe_1129.py）：ssr=OBSERVING∧graduation_criteria/nar 均 PERMANENT_MEASURE 前缀∧last_evaluated=2026-11-29∧verdict_history[-1]=PERMANENT_MEASURE∧BACKFILL_DONE 保留∧config_key/min_n/created/data_path/eval_script 逐字∧notes 原文保留＋结案追加。
- c KR4 分桶（/tmp/ssr_buckets_1129.py，pristine=cd04919ab）：**OBSERVING 67→67／activePERM 20→21／core_open 5→5**（ssr 非 core7⇒不腾核心名额，腾 1 非核心 OBSERVING 名额；activePERM＝OBSERVING∧nar PERMANENT_MEASURE）。
- d 一致性哨兵 **0 矛盾**（ssr=0）。
- e check_mounting ssr=**0**（总 6 属其他项：budget_p3_sizing/confidence_tier_gate/instruction_conflict/backfill_fidelity_probe/us_overnight/da_event_preexecute）。
- f 8 文件基线 **48 passed/0 failed**。
- g config/cron 实读未动（crontab **461**，ssr 第255行在挂）。
- **既有失败诚实披露**：test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle 1 失败＝budget_p3_sizing（＋confidence_tier_gate）超龄 22 天悬空；pathspec 限定 stash 隔离 shadow_registry.py 后 pristine HEAD 复跑**同失败**实证（stash 期间他人 WIP 38 未触碰，pop 后 ssr PERM 恢复，WIP 39→提交后 38）⇒ 与本轮无关属另项累积本轮不修。

### 27.5 诚实底线 / 未验证 / 回滚

- **诚实底线**：ssr PERM＝治理重分类（测量基建固化），**非盈利结论**；不腾核心名额（ssr 非 core7）；总体 KR4 ≤5 合规**仍未成立**（OBSERVING 67 远超 5），最终判属用户官方结算。
- **未验证/未做**：B7 ②–⑤ 未执行（逐项待裁）；eval 未整跑（写库纪律）；真 n 沿用 2026-11-07 只读复算未本轮重算；仓外周检 skill 未直读；budget_p3_sizing/confidence_tier_gate 悬空＝既有另项未修。无重启（live 路径不消费 ssr status）；DB 未触/无订单/LLM/OpenD/拉数据；他人 WIP 38 未触碰未提交。
- **回滚**：git revert 本 commit（1 .py＋DEB＋handoff）；ssr 数据/cron 未删/config 未动/采集未停。
- **凭据**：/tmp/ssr_probe_1129.py＋/tmp/ssr_buckets_1129.py（pristine 67/20/5→patched 67/21/5 ALL_BUCKET_GATES_PASS）；git diff shadow_registry.py 28/4；8 文件 48 passed；stash 隔离复跑；crontab 461 实读。本节纯追加（§0–§26.5 逐字不动）＋handoff prepend。执行前 HEAD cd04919ab。

## §28 B7 逐项第②项 futu_channel_capital_flow 判据结案 KILLED 已执行（2026-11-29 18:10 CST，用户裁「批准执行」）——判据退役≠采集退役（🔒9/21 不停采维持），FAIL 负结果留档非洗白

### 28.1 批准范围与语义边界

- 承接用户「批准执行」＝批准 §27.5 呈裁的 B7 逐项第②项唯一候选：capital_flow 日级聚合增量 IC **研究判据** KILLED；**collection_retired=False 维持 MAINTAINED**（🔒9/21 用户「不停采」锁）。
- **判据退役≠采集退役**：被杀的是 DEB-20260812 预注册的日级聚合增量 IC 毕业门（双窗 OOS≥40% 或 ρ≥0.15＋非空率≥95%＋n≥30），不是采集、也不是盘中门本身。分钟级原料 `data/futu_capital_flow.jsonl` 继续喂生产盘中资金背离门 `intraday_reentry`。二者禁互相反推（dataclass 注释明载，本轮 collect_gate 契约测试钉死）。
- **KILL 保留 FAIL 负结果**，非 PERM、非洗白——符合用户「失败保留失败结果／不靠增加功能维持快要盈利叙事」。复活＝新 RFC＋预注册＋用户批准。
- **一次一变量**：本轮只执行 capital_flow；B7③（instruction_conflict/ofi_baseline/da_blocked_cf KEEP no-op）→④（blocked_exit_opportunity KEEP/PERM 边界）→⑤（penetration_shadow 另案复核）仍逐项待裁。MAT-ETF-SIM-V1 替代方案＋三处生命周期缺口（确认门竞态/LLM 独立性合同/BE 触发≠成交）＝**另一轨道未启动**，本轮未动。

### 28.2 证据校正（诚实披露：registry verdict_history 滞后于真实读数）

- registry verdict_history 停在 8/29 FAIL_INTERIM；**最新负读数＝10/31 复算 FAIL**（IC +0.0071/t=0.079/n_pairs=127；增量 vs OFI −0.0248；OOS 双窗异号 −0.0708/+0.0547；9/26 旧值 IC −0.1447 作废），载于 lexicon conclusion 与 ADJUDICATED note_latest（DEB-20261031-shadow-clear §二），**未入 verdict_history**。
- 10/31 读数满足 8/29 FAIL_INTERIM **预授权升级条件**（verdict_history 原文「若下次IC继续衰减/OOS仍异号 → 建议提前裁KILLED」）：IC 0.0511→0.0071 继续衰减 ∧ OOS 仍异号 ⇒ 提前裁 KILL 有预注册依据，**非事后改门**。
- 本轮追加 {2026-11-29, KILLED} 条目引用 10/31 读数；**不伪造 10/31 日期的 verdict_history 条目**（11/29＝治理决定日非新读数；本轮未重跑 eval）。

### 28.3 精确变异（5 文件；与原预案 4 文件的偏差披露）

原预案 4 文件（registry＋lexicon＋DEB＋handoff）→ 实际 **5 文件**（＋tests/test_shadow_artifact_consumers.py）。**偏差原因**：审计发现 KILL 后 check_artifact_consumers 会新报 capital_flow——日级产物 `data/capital_flow_daily.jsonl` 的 cron 活跃引用 `scripts/capital_flow_daily_aggregate.py` 实为**写方/日级聚合刷新**（FLOW_OUT 常量），哨兵写者排除按同名 stem 匹配漏掉 `_aggregate` 后缀 ⇒ 被误计为下游消费者。处置＝`_CONSUMER_ACK` 显式认领＋测试 expected 集合同步（镜像 premarket_invalidation/entry_anchor_dual 先例：逐条实测的合法保留认领，非批量豁免；停采与否另裁，须先拆 intraday_reentry 依赖）。

- **registry（26 insertions/6 deletions）**：
  - REGISTRY(:1142)：status OBSERVING→**KILLED**；last_evaluated 2026-08-29→2026-11-29（治理决定日）；verdict_history **追加** {2026-11-29, KILLED}（WEAK_EVIDENCE 8/24＋FAIL_INTERIM 8/29 **逐字保留**）；notes 追加结案段（**原文逐字保留**，含 🔒9/21 段）。
  - **逐字不动**：graduation_criteria/min_n=540/config_key/created=2026-08-12/data_path/eval_script/eval_on_demand=True/**collection_retired=False**。无 no_adjudication_reason（KILLED 不需要，refresh_counts 只提升 OBSERVING）。
  - ADJUDICATED(:458)：read_at→2026-11-29；recheck_after 2027-01-31→""（**摘重看闹钟**）；needs_user=False；note_latest 记 KILL 终裁；9/26 历史 note 逐字保留；新增终态注释块。
  - _CONSUMER_ACK(:5678) 新增 capital_flow 认领（写方误判说明＋分钟级原料生产消费＋采集不停另裁）。
- **lexicon（1/1）**：conclusion→终态「已结案（KILLED, 2026-11-29 终裁, B7②）」，摘「下次重看 2027-01-31」；10/31 实测值与 9/26 作废声明逐字保留；cls AUTO_WATCH 维持。
- **test（5/1）**：expected 集合＋futu_channel_capital_flow＋docstring 认领理由（禁批量豁免契约不放松）。

### 28.4 六面零引用审计（目标＝判据 status，非采集/脚本；按 six-surface-zero-ref skill）

| 面 | 实查命令/路径 | 命中 | 定性 |
|---|---|---|---|
| 1 仓内引用 | 全仓 grep `futu_channel_capital_flow`；live 模块（scheduler_core/mfff/trade_quality_gate/capital_flow/intraday_reentry/trigger_flow/intraday_indicators/pipeline/analytics）grep shadow_registry/REGISTRY | 治理消费：shadow_lexicon:242＋criteria_status:10＋_collector_gate（scripts/futu_channel_shadow_collect.py:492 **只读 collection_retired 不读 status**，:77-91）＋契约测试；live 模块 **0** | 全为治理面/定义/契约测试，无生产 status 消费者；docs/reviews/logs/archive 命中＝历史记录 |
| 2 crontab | `crontab -l`（461 行）＋/etc/crontab＋/etc/cron.d/*（4 文件） | 字面 grep=0；第207行 `0 7 * * 2-6 capital_flow_daily_aggregate.py` 为采集 cron 不读 status | 采集维持（本轮不动），非判据 status 消费者 |
| 3 systemd | `systemctl cat ftseek-us` | grep=0 | 可读，零命中 |
| 4 Hermes | /root/.hermes/cron/jobs.json | grep=0 | 可读，零命中 |
| 5 git hooks | .git/hooks 4 个非 sample 实读 | grep=0 | 无引用 |
| 6 调度器/动态字符串 | _load_script_module/importlib/getattr 分派面＋字符串文件 | 无按路径/字符串消费本项 status 的活体 | 零生产消费者 |

- **派生缓存披露**：data/shadow/pending_adjudication_state.json:11 仍为 "READY_TO_EVALUATE|False|2027-01-31|AUTO_WATCH"＝**派生缓存非 SSOT**，下次 pending_adjudication 报表自动刷新，**未手改**（避免手改派生物造第二真相源）。
- 结论：判据 status 变异零生产消费者 ⇒ 零生产副作用，无需重启（MainPID 299974 不变）。

### 28.5 验证门（全过，日志可复跑）

- a py_compile rc0；commit-msg 高危模式扫 staged .py diff＝**NO_HIGH_RISK_PATTERN**。
- b 探针 /tmp/cf_probe_1129.py（log /tmp/cf_probe_1129.log）：**ALL_CF_GATES_PASS**（KILLED∧collection_retired=False∧verdict[-1]=KILLED∧WEAK/FAIL_INTERIM 保留∧last_evaluated=2026-11-29∧ADJUDICATED 终态∧lexicon 终态∧ack）。
- c KR4 分桶 /tmp/cf_buckets_1129.py（pristine＝4acfbcdb7 导出 /tmp/pristine_reg_1129.py）：**OBSERVING 67→66／activePERM 21→21／core_open 5→5** ALL_BUCKET_GATES_PASS（cf 非 core7 ⇒ 不腾核心名额，腾 1 非核心 OBSERVING 名额）。
- d 一致性哨兵 **0 矛盾**（cf=0）。
- e check_mounting cf=**0**（总 6 属其他项）。
- f check_artifact_consumers cf=**0**（总 1＝既有 fee_gate_shadow，见 28.6）。
- g 8 文件基线 **48 passed/0 failed**（/tmp/cf_baseline8_1129.log）。
- h collect_gate **36 passed**（/tmp/cf_collect_gate_1129.log），含 `test_terminal_status_alone_must_not_stop_collection` ⇒ 契约测试钉死「KILL≠停采」。
- i config/cron 实读未动：crontab **461**、第207行采集 cron 在挂；unified_config.yaml :3730 `shadow_collect_enabled: true`＋:3759 `capital_flow_collect_enabled: true` 未动（:3787 false＝macro_calendar **另一节**非本项）；MainPID **299974** 无重启。

### 28.6 既有失败诚实披露（2 项，pristine 补丁前已失败，非本补丁引入）

pristine 基线（**补丁前**跑，/tmp/cf_baseline_tests_1129.log，2 failed/52 passed）＝补丁后（/tmp/cf_known_fail_1129.log，同 2 failed/16 passed）⇒ 两项均与本补丁无关，无需 stash 隔离：

1. `test_shadow_artifact_consumers::test_baseline_is_clean` — **fee_gate_shadow**（ask9 遗留 KILLED）产物消费者 fee_gate_shadow_report.py 未认领。**本轮不修**（一次一变量）；建议 ask9 层2（12-05 周检锚点）单独修。
2. `test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle` — budget_p3_sizing（＋confidence_tier_gate）超龄 22 天悬空（既有另项，§25–§27 已多次披露）。

### 28.7 诚实底线 / 未验证 / 回滚

- **诚实底线**：KILL＝治理结案保留负结果，**非盈利结论**；不腾核心名额（cf 非 core7）；总体 KR4 ≤5 合规**仍未成立**（OBSERVING 66 远超 5），最终判属用户官方结算。
- **未验证/未做**：B7③–⑤ 未执行（逐项待裁）；eval 未整跑（裁点手动触发纪律，本轮未重跑未触 DB）；仓外周检 skill 未直读；派生缓存未手工刷新（待下次报表自动刷新）；fee_gate_shadow 认领缺口＋budget_p3_sizing 悬空＝既有另项未修；MAT-ETF-SIM-V1＋三处生命周期缺口＝另一轨道未启动。无重启/DB 未触/无订单/LLM/OpenD/拉数据；他人 WIP 38 项未触碰未提交。
- **回滚**：git revert 本 commit（3 .py＋DEB＋handoff）；capital_flow 数据/cron 未删/config 未动/采集未停。
- **凭据**：git diff --numstat registry 26/6＋lexicon 1/1＋test 5/1；探针/分桶/基线/collect_gate 日志如上；本节纯追加（§0–§27.5 逐字不动）＋handoff prepend 删除=0。执行前 HEAD 4acfbcdb7。

## §29 B7 逐项收尾：③④⑤ 全 KEEP（no-op 零注册表变异）＋⑤penetration 另案复核纠正「数学上不可裁」（2026-11-29 18:15 CST，用户裁「批准B7 继续推进」）——B7 七项全部结案

### 29.1 批准范围与一次一变量

- 用户「批准B7 继续推进」＝批准 B7 剩余逐项方案：③三项 KEEP／④blocked_exit KEEP（按 §28.7 建议倾向）／⑤penetration 另案复核。
- **③④⑤ 全 KEEP＝no-op**：零注册表/判据/采集变异；本轮唯一落档＝DEB §29＋handoff（2 文件）。一次一变量满足（零行为变量）。
- **B7 七项至此全部结案**：①ssr_shadow_daily PERM（§27）②futu_channel_capital_flow KILLED（§28）③instruction_conflict_shadow／futu_channel_ofi_baseline／da_blocked_cf KEEP ④blocked_exit_opportunity KEEP ⑤penetration_shadow KEEP（复核后）。
- 桶不变（五项均非 core7 且 KEEP 不改 status）：**OBSERVING 66／activePERM 21／core_open 5**（沿用 §28 分桶，本轮无变异故无需重跑）。

### 29.2 ③ 三项 KEEP（活实验，毕业门逐字不动）

逐项实读 registry＋ADJUDICATED＋lexicon 现状：

- **instruction_conflict_shadow**(:4356) OBSERVING，RFC-125 §5 五条 enforcement 预注册门（①≥5 交易日落盘 ②非空 decision_id 多行恒 0 ③checkpoint 扫描=落盘 ④写失败率<1% 不阻断 ⑤用户显式裁启用）。10/31 实跑判据①②过、③**无结算器**（eval_script=None）⇒ 转正前须先补 eval。ADJUDICATED(:194) recheck 2026-12-31（未来）。**KEEP＝维持活实验，不 PERM**（PERM 会抹掉 enforcement 毕业门）。⚠️ 旧代 conflict_shadow（KILLED，collection_retired=True，路径已漂移）是**另一项**，本轮不动。
- **futu_channel_ofi_baseline**(:1222) OBSERVING，OFI 自身 IC 门 min_n=600，live n=3246（5× 越门）；但 OFI **自身** IC 从未单独测（只测过 capital_flow 相对它无增量 −0.1192）⇒ **无 KILL 依据**，列测量任务。ADJUDICATED(:446) recheck 2026-11-21（**已过期 8 天**，needs_user=False＝到期重看非待裁）。KEEP＝维持，OFI 自身 IC 测量任务另排。
- **da_blocked_cf**(:1985) OBSERVING，B14 门（T+1 mean ±0.15% ∧ p≤0.05）min_n=50 live n=253；9/1＋10/22 读数 T+1 −0.088%/−0.051% 未越线 ⇒ KEEP_SAMPLING。ADJUDICATED(:434) recheck 2026-11-21（过期）。KEEP＝维持攒样。
- **三项过期 recheck 闹钟本轮不重置**：KEEP 是处置裁决非新数据复读，未重跑 ofi/da_blocked_cf eval（裁点手动触发纪律）；到期重看由 12-05 周检按真实数据刷新，避免无读数假重置造第二真相源。

### 29.3 ④ blocked_exit_opportunity KEEP（KEEP/PERM 边界裁 KEEP）

- (:4670) OBSERVING，min_n=30 distinct intent_id，eval_on_demand 无 cron。判据本身写明「**未定 N/M 前本项不转正（纯观测）**」，读数只用于另立 DEB 预注册 N/M 阈值（行为变更），不自动改任何出场路径。
- 10/31 实跑 48 episode：冻结时长 median/p90=**0s**（max 66.5s），adverse_move median/p90=0，stop_breach **1/48=2.1%**（US.CRM 10/30 单例）⇒ 冻结代价极小，无「告警升级/受控重评」门立项依据。
- **裁 KEEP 不 PERM 的理由**：与 ssr（无毕业门纯基建）不同，本项有**条件路径**——若未来冻结代价变大可另立 DEB 定 N/M。10/31 是「当前无依据」非「永远无」；PERM 会过早封死该条件路径。KEEP 维持纯观测正确。ADJUDICATED(:201) recheck 2027-01-31（未来）不动。

### 29.4 ⑤ penetration_shadow 另案复核（重点：纠正「数学上不可裁」过强措辞）

**复核问题**：B17 minority≥8 臂是否数学不可达（10/24 verdict_history＋旧 handoff 措辞「数学上不可裁/不可达」）。

**权威定义**（docs/ADJUDICATED-CRITERIA.md B17③ 慢环毕业门）：n_labeled≥20 ∧ 某假设 matched≥8 ∧ precision≥0.7 ∧ 命中集少数类(未V回)≥8。9/23 收紧理由＝86 例实测 V回84/未回2 ⇒ precision 门在 0.977 基线即过、无鉴别力，**只收紧不放宽**。

**当前只读实测**（data/shadow/penetration_shadow.jsonl＋penetration_analysis_latest.json 11-28；未调 LLM/未触 DB/未跑 eval）：

- jsonl 338 penetration＋338 outcome；path 分布 breakeven_floor 305／marketable_limit 24／early_tight_initial 9。
- **B17 队列**（排除 early_tight 9——该 path 属 DEB-20261105 独立轨，penetration_llm_analysis 不消费）：**n_labeled=329，nonv=16，v_rate=0.951**（与 analysis json 逐字吻合，338−9=329 reconcile）。
- active n=305 nonv=8 v_rate=0.974；**passive n=24 nonv=8 v_rate=0.667**。

**可达性结论（纠正）**：

- minority≥8 **并非数学不可达**：总 nonv=16≥8，**passive 队列单独 nonv=8 已达阈值**。
- precision≥0.7 把命中集少数类占比压到 ≤30%；minority≥8 ⇒ 命中集 m≥27 且含 ≥8 nonv（如 m=30/k=9 可同时满足）⇒ 要求假设把少数类富集 ~5×（8/27≈30% vs 基率 4.9%）＝**高门槛而非不可能**，正是该门要的鉴别力。
- 10/24「数学上不可裁」措辞**过强，予以纠正**：真实情况＝「当前无假设 cleared 该高门槛」＋「LLM 出题环零产出」，**非门设计数学缺陷**。passive「全取」假设 matched=24✓ minority=8✓ 但 precision=0.667✗（差 0.033）——precision 与 minority 两臂在 passive 边界处张力，需真正有鉴别力的条件而非门本身不可满足。

**即时阻塞（flagged 维护项，另批）**：11-28 run `llm_called=true` 但 `hypotheses_scored=[]`、`hypotheses_dropped=0` ⇒ LLM 出题环零可判分假设（与 9/13 [] 同型复发；10/24 曾修 validate_hypotheses 后出 3 条）。这是**出题环可靠性问题**非门设计问题；修它＝代码变更须另批，本轮不动。

**处置＝KEEP**：record-only 零交易行为，是 live 议题二 marketable limit 的**审计尺**（非其开关）；KILL 会丢 functioning 审计仪；改门＝重裁且字典明禁放宽。early_tight cohort（n=9<30，不得提 SIM A/B）独立轨继续。**不突变**：status/判据/采集逐字不动；ADJUDICATED(:413) recheck 2026-11-21 过期闹钟不重置（同③理由，12-05 周检按真实数据刷新；其 note 仍载 9/21 旧读数「假设集 None」滞后于 10/24 verdict，属派生展示层待周检刷新，本轮未手改）。

### 29.5 验证 / 诚实底线 / 未验证 / 回滚

- **零注册表变异**：本轮 git diff 仅 DEB＋handoff 2 文件；registry/lexicon/test 未触（git status 38 WIP 不变，MainPID 299974 无重启，crontab 461 未动）。
- **只读核**：penetration jsonl/analysis 读取未调 LLM 未触 DB；B17 队列 329/nonv16/passive nonv8 与 analysis json 吻合；early_tight 9 分切核实；core7 核对③④⑤均非核心。
- **既有失败 2 项仍在**（fee_gate_shadow 认领缺口／budget_p3_sizing＋confidence_tier_gate 悬空），本轮不修（一次一变量），ask9 层2（12-05 周检锚点）处理。
- **诚实底线**：KEEP＝维持活实验/纯观测，**非盈利结论**；B7 结案不腾核心名额（③④⑤非 core7 且 KEEP 不改桶）；OBSERVING 仍 66，KR4 ≤5 合规**仍未成立**，最终判属用户官方结算。
- **未验证/未做**：OFI 自身 IC 测量任务未跑；penetration LLM 出题环零产出维护项未修（另批）；s1/thesis→Tier4 lexicon→ask9 层2 未启动（逐项待裁）；MAT-ETF-SIM-V1＋三处生命周期缺口（确认门竞态 d10df98d/6b920835 未合并审查／LLM 独立性合同／BE 触发≠成交）＝另一轨未启动。无重启/DB 写/订单/LLM/OpenD/拉数据；他人 WIP 38 未触碰未提交。
- **回滚**：git revert 本 commit（DEB＋handoff）；零代码变异故无生产回滚面。
- **凭据**：执行前 HEAD 18f37268b；只读计数输出 B17 n=329/nonv=16/passive nonv=8（reconcile 338−9=329）；DEB 纯追加（§0–§28.7 逐字不动）＋handoff prepend 删除=0。

## §30 s1/thesis 处置预案（2026-11-29 18:22 CST，只读准备，未执行任何治理变异）——纠正 §22.5 第3项「暂缓采集腾位（低机会成本）」三前提，推荐两项均 KEEP

> 承接用户「继续」（§25 先例＝有界只读准备 → 整理成一键可批项，**不执行**）。推荐顺序第五项（§22.6：ask9 层1✅→execution_tca✅→ask7✅→Tier1✅(B7 七项全结)→**s1/thesis**→Tier4 lexicon→ask9 层2）。**本节只读取证＋预案，未改码/未写注册表/未调 refresh_counts/未写产物/未重启。** 价值判断（暂缓/重预注册/KEEP）须用户裁「批准 s1/thesis」。

### 30.1 取证（全部只读实跑）

- **挂载面**：crontab 无 s1/thesis 行（grep exit1）；`/root/.hermes/cron/jobs.json` 对 `s1_short_after_open_cohort`/`thesis_management_shadow`/`s1_cohort` 精确 grep＝**0**（先前模糊命中均为 DA prompt bear_case「thesis」无关子串，已逐条排除）；app 内 `eval_on_demand` 无自动分派（grep 注册表外＝0）。⇒ **两项评估器均 on-demand、无 cron 挂载**。
- **s1_short_after_open**（registry :5164，OBSERVING，config_key=**None**，min_n=40，count_mode=`json_key:forward_n`，eval_on_demand=True，stale_expected=False）：脚本 `scripts/s1_short_after_open_cohort.py:83` sqlite `mode=ro` 只读，仅写 `data/s1_cohort/latest.json`（:202），`main` 有 `__name__` 守卫 ⇒ import 安全。**latest.json 停更 11-16**（forward_n=4，mtime 11-17 08:29 CST）。**只读重算**（import 模块调 `load_rows()`+`evaluate()`，**不调 main、不写产物**）：前瞻 **n=30、净 +$125.05、+10.98bps、WR90%、verdict KEEP_SAMPLING、停止条件零触发**（S1 需 n≥15∧净bps<0：n=30≥15 但 +10.98>0 不触发；S2 Σ净<−$300：+$125 不触发）。⇒ 队列随真实已平空单**被动增长**，§22.5「n4/40 慢」前提 **materially 失效**（已 30/40＝75%）。
- **s1 无采集开关**：config_key=None；cohort＝真实交易（A10∧SHORT∧ET≥09:45∧已平，前瞻窗 trade_date≥2026-11-16）的只读视图 ⇒ **「暂缓采集」物理上不可能**（交易照常发生，队列照常长）；唯一可停的是评估器产物刷新，而它本就无 cron。`s1_arm_enabled=false` 全 inert（ADJUDICATED B23 载明）。
- **thesis_management_shadow**（registry :4554，OBSERVING，config_key=`playbook.thesis_management_shadow.enabled`，min_n=30，count_mode=`distinct_where:decision=FAILED_RECLAIM`，eval_on_demand=True，stale_expected=True，复核日 **2026-12-02**）：写手门实读 `app/playbook/thesis_manager_shadow.py:157/:211` `if not cfg.get("enabled"): return`；`config/unified_config.yaml:1872` enabled=**true**，注释明示「enabled 热重载可停采」⇒ **真开关存在**（与 s1 不同）。写手活着：jsonl 147 行跨 11-18/19/23/24/25/27（末行 11-27 12:25 ET），旁路 `exit_monitor_flow.py:280/:885` record-only。
- **thesis FAILED_RECLAIM 实测**：15 行 / **distinct inst_id=1（指令 5662）/ distinct trade_id=1（仓 1920）/ 1 天（11-18）**。11-19 起 6 个活跃日（19/23/24/25/27，11-20 无行）**零新 FR**（仅 ABSTAIN/CENSORED）。`distinct_where` 去重键＝**inst_id**（registry :5495 实现，无则退 decision_id/ts）⇒ 机械 n=1，与 §22.5「n1/30」吻合。
- **口径差留痕（flagged 另批，本轮不改）**：毕业门轴＝「≥30 个 FAILED_RECLAIM **独立仓**」(trade_id)，计数轴＝inst_id；本例两者均=1 无实际差，但一仓多指令时计数会偏大 ⇒ 潜在口径差，一次一变量另批核。
- **分桶官方口径**（nar=`no_adjudication_reason`）：**OBSERVING=66 / activePERM=21 / core_open=5**；**s1/thesis 均非 core7**（core7={da_frequency_cap_pivot_shadow, risk_size_tier_shadow, budget_p3_sizing, fee_gate_shadow, execution_tca_spread_shadow, entry_confirm_forward, be_half_at_arm_d}）。
- **ShadowStatus 枚举无 PAUSED**（registry :40-45 仅 OBSERVING/READY_TO_EVALUATE/GRADUATED/KILLED/SUPERSEDED）⇒ **「暂缓采集」不减少机械桶计数**；腾位只能经 KILLED/GRADUATED/SUPERSEDED/PERM 重分类。
- **ADJUDICATED B23 既有载明（s1 定性）**：s1＝**决策数据实验非利润源**（19.5 笔/月、名义 $106k/月、+30.7bps≈+$325/月量级）；逐笔净 bps sd=121 ⇒ 检出 10bps 需 ~2,302 笔≈118 个月、20bps 需 ~30 个月 ⇒ **净 bps 不能作短周期实盘判据**，短期只判 S3（滑点/成交质量）与引擎臂同号；t=2.58 取自 ~20 切片最大值（多重比较噪声上沿）；**S3 仍未实现**（入场追价 bps 全库无持久化，宁缺勿半，前置＝采集落库归签署日批）；P13 未闭（today_count 含多头）；C5（s1_arm_enabled=true）不得先于 P6/P8/P9/P10/P11/P13 全绿。

### 30.2 §22.5 第3项前提纠正（诚实披露）

原建议「s1（n4/40 慢）/ thesis（n1/30 young）暂缓采集腾位、重新预注册（低机会成本）」**三处前提不成立**：

1. **腾位不可达**：无 PAUSED 态 ⇒ 暂停不减桶；s1 无开关物理不可暂停；thesis 暂停（enabled=false）status 仍 OBSERVING ⇒ 桶计数不变。「腾位」只能经终态重分类，暂停是 cosmetic。
2. **s1 机会成本不低**：前瞻窗已 **30/40（75%）**，重新预注册＝改 `FORWARD_START`＝**重新裁决**（脚本 docstring 明示「改它=重新裁决」），将丢弃近完整预注册窗；按 ~2.4 笔/交易日，~4-5 交易日（约 **12-3/12-4**）可达 n≥40 机械四门判。「低机会成本」前提已失效。
3. **thesis 暂停自毁证据**：复核日 **12-02（3 天后）** 恰需覆盖率证据；现在 enabled=false 会停掉复核前最后 3 个交易日（11-30/12-1/12-2）观测，且不减桶 ⇒ 反使复核证据更弱。

### 30.3 推荐处置＝两项均 KEEP（零注册表变异），按各自预注册判据到期裁

- **s1_short_after_open：KEEP**。不暂缓（不可能）、不重新预注册（丢弃 30/40 窗）。到 **n≥40 机械四门判**：①净 bps≥该窗费×1.5（≈13.4bps——当前 +10.98 **低于门**，即便到 n=40 亦可能不过①，此乃实验正常运作非失败）②Σ净>0 ③剔最大单笔仍>0 ④对照臂（SHORT<09:45 与 LONG≥09:45）不矛盾。停止条件 S1/S2 当前零触发；S3 仍不可实现（既有 flagged 另批）。**产物陈旧＝独立维护项**：latest.json n=4 vs 实 30 ⇒ 看板低估；可选 (a) **12-05 周检 on-demand 跑评估器刷新（推荐，零新接线）** (b) 批准 cron 挂载（行为变更另批）。**本轮不写产物**。
- **thesis_management_shadow：KEEP 至 12-02 预注册复核**。当前证据（1 独立仓/1 天，后续 6 活跃日零 FR）强烈指向判据原文「**触发过少/覆盖不足 ⇒ KILLED**」分支；若 11-30/12-1/12-2 仍无新 FR，复核日按预注册判据裁 KILLED 是**合法腾位路径**（腾 1 非核心 OBSERVING 名额，66→65）。**不现在暂停、不现在 KILL**（复核日前证据未走完；提前 KILL＝绕过预注册复核日）。复核须报（判据原文）：ACTIVE 覆盖率/触发率、相对 early-tight/DEAD_SIGNAL 提前量、实际盈利仓误伤、paired Δ；禁止网格改 pivot/bar 数救参；任何真实 EXIT/TIGHTEN 灰度须用户另裁。
- 两项均非 core7 ⇒ KEEP 不改 **core_open=5**；OBSERVING 维持 **66**。

### 30.4 呈裁选项（一键批准）

- **选项 A（推荐）＝「批准 s1/thesis」：两项 KEEP**，零注册表变异；s1 到 n≥40 机械判（约 12-3/4）、thesis 12-02 复核裁；s1 产物刷新走 12-05 周检 on-demand。本项结案＝**治理裁决非盈利结论**。
- **选项 B＝thesis 现在 enabled=false 暂停采集**：诚实代价＝不减桶＋停掉复核前 3 日证据＋12-02 复核仍须裁（届时证据更弱）。**不推荐**。
- **选项 C＝s1 重新预注册（重置 FORWARD_START）**：诚实代价＝丢弃 30/40 近完整窗＋重新裁决成本；「低机会成本」前提已失效。**不推荐**。
- 无论何选项，**KR4≤5 总体合规仍未成立**（OKR-2026-11 §KR4 定义＝并行实验≤5 个；OBSERVING 66≫5），最终判属用户官方结算（11-30 KR1）。s1/thesis 均非 core7，处置不动 core_open=5。

### 30.5 验证 / 诚实底线 / 未验证 / 回滚

- **零变异**：git diff 仅 DEB＋handoff 2 文件；registry/lexicon/config/crontab/hermes 未触；**latest.json 未写**（只读重算不调 main）；git status 38 WIP 不变；MainPID 299974 无重启。
- **只读核**：s1 `load_rows` mode=ro；thesis jsonl 纯读；DB 只读；无订单/LLM/OpenD/拉数据。
- **既有失败 2 项仍在**（fee_gate_shadow 认领缺口／budget_p3_sizing＋confidence_tier_gate 悬空），ask9 层2（12-05 周检锚点）处理，本轮不修（一次一变量）。
- **诚实底线**：KEEP＝维持活实验，**非盈利结论**；s1 interim +10.98bps 低于毕业门①且 B23 已载「净 bps 不能作短周期判据」「产出是决策数据不是利润」，**不得据此宣称盈利**；thesis 覆盖不足指向 KILL 分支但须复核日数据裁，非本轮预判。
- **未验证/未做**：s1 产物未刷新（n=4 陈旧仍在）；thesis 12-02 复核未跑；inst_id vs trade_id 口径差未修（另批）；Tier4 lexicon／ask9 层2 未启动；MAT-ETF-SIM-V1＋三处生命周期缺口（确认门竞态 d10df98d/6b920835 未合并审查／LLM 独立性合同／BE 触发≠成交）＝另一轨未启动。
- **回滚**：git revert 本 commit（DEB＋handoff）；零代码变异故无生产回滚面。
- **凭据**：执行前 HEAD 126f683db；只读重算输出 s1 forward n=30/net+$125.05/+10.98bps/WR90%/stops=[]；thesis FR distinct inst_id=1(5662)/trade_id=1(1920)/days=1(11-18)；分桶 66/21/5（nar 口径）；DEB 纯追加（§0–§29.5 逐字不动）＋handoff prepend 删除=0。

## §31 ask9 层2 卫生项提前执行（2026-11-29 18:44 CST，用户裁「批准 继续，将发现的问题完成优化修复」）——s1/thesis 选项A KEEP 落档＋2 项既有基线测试失败修复（fee_gate ack 缺口／budget_p3＋confidence 悬空），零交易行为变更

### 31.0 批准语义与范围

- 用户「批准 继续，将发现的问题完成优化修复」＝①批准 §30.4 **选项 A**（s1/thesis 两项 KEEP，零注册表变异）；②修复 §28/§29/§30 反复诚实披露的「既有失败 2 项」。
- 「既有失败 2 项」＝ask9 层2 的**卫生部分**（原锚点 12-05 周检，按用户指示提前本轮）：
  1. `test_shadow_artifact_consumers::test_baseline_is_clean` — fee_gate_shadow 终态产物消费者未认领；
  2. `test_shadow_mounting_batch_a::test_batch_a_items_no_longer_dangle` — budget_p3_sizing＋confidence_tier_gate 产出超龄悬空。
- **不含** ask9 层2 的 fee_gate staged **代码退役**（停 cron→gate_ledger→audit 硬 import→观察→退役＝行为变更，仍另裁）。
- **一次一变量**：两处修复同属「哨兵误报修复／零行为变更卫生」（不改 status/判据/min_n/采集/config/cron），同批执行；与 §28「判据结案＋ack＋test 同批」先例一致。

### 31.1 s1/thesis 批准落档（选项 A＝KEEP，no-op）

- 队列第五项结案：s1 KEEP 到 n≥40 机械四门判（约 12-3/4）；thesis KEEP 至 12-02 预注册复核（覆盖不足指向 KILLED 分支，须复核日数据裁）。
- 零注册表变异（本项）；s1 产物刷新走 12-05 周检 on-demand（本轮不写产物）；inst_id vs trade_id 口径差另批。
- 下一项＝**Tier4 lexicon**（factor_neg_edge/confidence_tier_gate staged）。

### 31.2 修复① fee_gate_shadow 消费者认领（_CONSUMER_ACK）

- **根因**：ask9 层1（§23）fee_gate 治理结案 KILLED，但 collection_retired=False（采集不停）⇒ 产物 data/fee_gate_shadow.jsonl 仍有活跃 cron 引用，check_artifact_consumers 报「终态项产物有活跃 cron 引用但未认领」。
- **实测消费方**（逐条 grep，非批量豁免）：
  - crontab 第323行 `47 6 * * 2-6 scripts/fee_gate_shadow_report.py --push`＝**终点诊断报表＋PushHub 推送器**：读 jsonl/latest 链接生产 admission fee_gate 做反事实诊断，输出仅飞书推送＋push_state/lock；grep 全仓无生产脚本读其输出 ⇒ 停采只让诊断报表停增，不断生产料。
  - 写方 crontab 第321行 `45 6 * * 2-6 scripts/fee_gate_shadow.py` 同名 stem 已被写者排除；`_report` 后缀逃过排除＝**§28 capital_flow `_aggregate` 同型**。
  - 生产 admission fee_gate/fee_floor 独立；fee_gate_enforce=false（unified_config:1894）维持未动。
- **修复**：_CONSUMER_ACK 新增 `fee_gate_shadow` 显式认领（逐条实测理由）＋test expected 集合同步（禁批量豁免契约不放松，集合仍严格相等）。
- **认领≠退役**：层2 staged 代码退役仍另裁；本轮不停 cron、不删代码、不改 config。

### 31.3 修复② budget_p3_sizing／confidence_tier_gate stale_expected

- **根因**：两项均 eval_on_demand=True（按需结算，无 cron），read-only 重算写 latest.json ⇒ 产物超龄属**设计内预期状态**非采集断流；check_mounting 报「产出超龄」误报 ⇒ batch_a 契约（10694b619 [RFC-199][RFC-200] 收口）失败。
- **修复**：两项加 `stale_expected=True`（语义 :101-105，2026-10-18 减法批引入；同 thesis_management_shadow／ticket_size_breakeven 先例）。仅抑制超龄误报，**文件缺失仍照常告警**；不改采集/交易/current_n 口径。
- **纪律：本轮不跑 eval 脚本**——confidence_tier_gate full.low.n=454≥min_n300 ⇒ 跑 eval 会触发 OBSERVING→READY 迁移＝另一治理变量；budget_p3_sizing 属 core7（min_n=60/current_n=0）。本轮只改元数据，不跑 eval、不写产物、不触 DB。

### 31.4 验证 / 诚实底线 / 未验证 / 回滚

- **验证**（可复跑）：
  - `tests/test_shadow_artifact_consumers.py`＋`tests/test_shadow_mounting_batch_a.py`＝**18 passed**（16＋2）。
  - `check_artifact_consumers()` warnings＝**0**；`check_mounting()` budget_p3/confidence hits＝**0**（总告警 6→4，余 4 属其他项）。
  - 分桶探针 `/tmp/s31_buckets_1129.py`：pristine(e65e5dde1)→patched **OBSERVING 66/activePERM 21/core_open 5 零变化**；逐项 dataclass diff 仅 `budget_p3_sizing.stale_expected`＋`confidence_tier_gate.stale_expected`（False→True）＋ack 仅新增 fee_gate_shadow（既有 ack 文本逐字不动）⇒ ALL_S31_GATES_PASS。
  - 广扫 `-k "shadow or mounting or consumer or lexicon or consistency"`＝**1185 passed/45 skipped/4 failed/3 errors**（/tmp/s31_broad_sweep_1129.log）；4 failed＋3 errors 与上一轮 pathspec-stash 隔离 pristine HEAD 复跑实证的既有失败集**完全一致，无新增**（capital_flow falsification 写测试×2／production_data_write_isolation／pullback_limit telemetry／futu_kline_sick_gate×3 errors＝另项，本轮不修）。
- **numstat**：registry **22/0**（纯增）＋test **5/1**（expected 集合行重写＋docstring，契约不放松）＋DEB 纯追加＋handoff prepend 删除=0。
- **诚实底线**：本轮＝**测试卫生／挂载元数据修复，零交易行为变更，非盈利结论**；KR4≤5 总体合规仍未成立（OBSERVING 66≫5）；fee_gate 代码退役仍另裁；s1/thesis KEEP＝维持活实验非盈利。
- **未验证/未做**：fee_gate 层2 staged 退役未启动；4 failed＋3 errors 既有失败未修（另项）；Tier4 lexicon 未启动；s1 产物未刷新（12-05）；thesis 12-02 复核未跑；MAT-ETF-SIM-V1＋三处生命周期缺口＝另一轨未启动。
- **零生产副作用**：MainPID 299974 无重启；DB 未触/无订单/LLM/OpenD/拉数据；config/crontab 461/hermes/latest.json 未动；他人 WIP 38 项未触碰未提交。
- **回滚**：git revert 本 commit（2 .py＋DEB＋handoff）；revert 后哨兵误报恢复（2 基线失败回归），零生产回滚面（无交易行为变更）。
- **凭据**：执行前 HEAD e65e5dde1；crontab 第321/323行实读；stale_expected 语义 :101-105 实读；分桶 66/21/5（nar 口径）；DEB 纯追加（§0–§30.5 逐字不动）＋handoff prepend 删除=0。

## §32 MAT-ETF＋三处生命周期缺口 轨现状对账（2026-11-29 18:52 CST，用户「先回到 MAT-ETF-SIM-V1＋三处生命周期缺口」）——新鲜只读复核四项现状，纠正另一 Agent 过时前提，呈剩余裁决点（零行为变更）

> 方法：本轨 §0–§17 已深度裁决，本轮不重复调查，只**新鲜复核可变事实**＋对账。全部只读：gap1 测试复跑、penetration 确定性重读（stdlib 不调 LLM）、MAT 覆盖审计复跑、git ancestry。未改 app/注册表/config/crontab，无重启，不拉数据不连 OpenD。

### 32.1 缺口一（入场确认竞态）＝**已完成**（纠正另一 Agent「未合并」前提）

- **git 实证**：`d10df98da`/`6b9208355` 均 `merge-base --is-ancestor` **origin/main=YES ∧ HEAD=YES**（§11 已执行 fix→main 合并 `cf08f1c7e`）。另一 Agent「两者尚未进入当前远程 main」**前提过时**（且 §2 早已澄清「未合并≠未部署」，服务即本 checkout）。
- **审查结论**（§9）：两笔补丁独立审查 **PASS**；另一 Agent 要求的四类边界（交错线程／真实重启孤儿／未平成交／非法终态值）**既有测试全覆盖「无需补造」**；settler「弃单但有未平成交」的实际敞口处置属退出账本/position monitor 职责（正确分工非缺口）。
- **今日复跑**：`test_entry_confirm_gate`＋`test_entry_confirm_live_wiring`＋`test_settle_entry_confirm_assignment_integrity`＝**129 passed**。
- **残留**：§9.5 R1（pop→写库间进程崩溃＋TTL 过期，毫秒窗低概率）/R2（TTL 驱逐无显式测试，回落已测 fresh read）/R5（未知态共享 PENDING 路径）＝有意 fail-open 已披露，非缺口。**本项无剩余动作。**

### 32.2 缺口二（A3 独立性合同）＝gated（合同正确性，非盈利杠杆）

- §10 四类真值表（正常挑战／备用挑战／同模型自辩／缺字段）**已固定**；§3 历史 join 可执行方向分歧 **n=0**（合成 18/567 是枚举非历史频率；第二谓词轴 184 行不一致但全双 SKIP）。
- 归一化 live 影子须改**仓外 skill 本体**（`/root/.hermes/...`）＝受阻，须所有者授权＋影子先行＋用户裁；§11.3 优先级可降（发生数 0）。**本轮无新动作。**

### 32.3 缺口三（BE 触发≠成交）＝维持攒样（新鲜重读仍未达）

- 新鲜重读（`deb20261129_penetration_readout.py`）：B17 cohort n=329/v_rate0.9514/未V回16；passive∧SL_BREAKEVEN **matched=21/nonv=6＜GRAD_MINORITY=8 仍未达**（n_labeled≥20✓/matched≥8✓/precision≥0.7✓/nonv≥8✗）。
- 机制描述：active 触发瞬间 depth_bps **305/305 全<0**（med−19bps）vs passive **24/24≥0**——另一 Agent「触发≠成交」担忧方向一致，但 95%V 回；现有仪器已覆盖，**不改 BE/trailing 参数**（先测再动正确）。
- 10-24 后 passive 仅+4（攒样慢）；**nonv≥8 再走注册表 eval 正式结算**。修复前 passive 重建（13 事件）属另案未做。**本项无即时动作。**

### 32.4 MAT-ETF-SIM-V1＝12-21 候选，数据/预算/许可三重 gated（新鲜复跑仍 BLOCKED）

- **数据复跑仍 BLOCKED**：EFA/TLT/GLD 本地日线**全缺**；SPY n=228 仅 **29 可评估日**（首日 10-19），当前收 728.32<MA200 732.32 ∧ 126日−3.47% ⇒ **不合格**；QQQ 参照亦不合格 ⇒ 权益槽当前应现金；复权未验证、09:50 匹配未做。
- **预算包络**（11-28 快照，周日休市未变）：remaining=equity−0.95×peak=**$1,668.28**（equity96667.80/peak99999.50，config:2212/sim_entry_budget.py:368）vs $10,000 诉求**差一个数量级**；DA 在仓风险先占；独立账本≠新增现金。
- **NO_TRADE 结构性冲突**：`auto_execute_flow.py:628-639` round-level preflight 拦全部 LONG（含 TLT/GLD），跨资产 risk-off 轮动恰在 NO_TRADE 高发窗最需建仓 ⇒ 许可替换须**另立变量预注册＋用户裁**，不静默豁免。
- **治理地位**：命题包 `PROPOSAL-20261129-mat-etf-sim-v1.md` 完整 draft/待裁（冻结规则/退出合同/KR4 四要素含评估单元错配/P0.5 撞车/双对照/停止条件/接线/信号-only 先行）；已从「首选替代」降为 **12-21 §6 候选**，与 **EXT 复活（用户已选路径②）竞争 C1/KR4 名额，不并行**。**未实施/未回测/无年化夏普胜率可报。**

### 32.5 剩余裁决点（须用户裁，agent 不自动实施）

1. **MAT 队列优先级**：(A) 维持 12-21 候选（**推荐**，尊重 EXT 优先＋KR4 纪律＋数据 BLOCKED）；(B) 提前推进＝批数据回补＋信号-only 影子先行（**跳队**，须 KR4 腾位〔已 66≫5 超预算〕＋数据采购批准＋配额墙＋显式裁优先级）。
2. **若推进 MAT 的四个预注册必答**：① 数据回补（EFA/TLT/GLD 日线＋SPY 延长＋复权合同，受富途日K 1000只/7天配额墙，见 EXT 复活 DEB §10）；② 评估单元（月度配对差 n≥24 月 vs 逐笔门 n≥30 不可达〔年 4–12 笔〕vs 仅研究件）＋顺势家族 0.30% 地板折算；③ 预算 a 信号-only〔零本金推荐〕/b 等包络恢复〔禁重置峰值〕/c 显式例外；④ NO_TRADE 许可替换是否另立变量。
3. **缺口二 A3 归一化**：是否授权仓外 skill 本体修改＋影子先行（优先级低，发生数 0）。
4. **缺口三**：维持攒样 nonv≥8（无即时动作）；缺口一已结案无动作。

### 32.6 验证 / 诚实底线 / 回滚

- **验证**（可复跑）：gap1 `pytest tests/test_entry_confirm_gate.py tests/test_entry_confirm_live_wiring.py tests/test_settle_entry_confirm_assignment_integrity.py -q`＝129 passed；`deb20261129_penetration_readout.py` nonv=6；`deb20261129_mat_etf_data_coverage.py` BLOCKED＋$1668.28；git ancestry 双 YES。
- **诚实底线**：本轮＝现状对账＋纠正过时前提，**零行为变更/零注册表变异/非盈利结论**；MAT 数据 BLOCKED 无任何收益数字可报；KR4≤5 仍未成立。
- **零生产副作用**：MainPID 299974 无重启；DB 只读/无订单/LLM/OpenD/拉数据；config/crontab/hermes 未动；他人 WIP 38 项未触碰未提交。
- **回滚**：git revert 本 commit（纯 .md＋handoff），零代码变异无生产回滚面。
- **凭据**：执行前 HEAD 970a8a0fa；本节纯追加（§0–§31.4 逐字不动）＋handoff prepend 删除=0。

## §33 MAT 优先级裁决＝A 维持 12-21 候选（2026-11-29 18:54 CST，用户「按建议执行」＝批准 §32.5 推荐）——no-op 零变异落档，期间不启动 MAT 数据回补/影子/SIM

### 33.1 批准语义

- 用户「按建议执行」＝批准 §32.5/§32.6 推荐＝**选项 A：MAT 维持 12-21 §6 候选**。期间**不批数据回补、不注册信号-only 影子、不接 SIM、不跳队抢 EXT 的 C1/KR4 名额**。
- 这是 **no-op 治理裁决**（同 §29 B7③④⑤ KEEP 先例）：零注册表/lexicon/config/crontab/app 变异；不 fabricated MAT 实施动作（那会违背已批推荐）。

### 33.2 四项处置落档（按批准）

- **缺口一**：已结案（§32.1，合并 `cf08f1c7e`＋129 passed），无动作。
- **缺口二 A3**：归一化**未授权**（仓外 skill 本体修改须所有者另裁），优先级降低（可执行方向分歧发生数 0），维持现状。
- **缺口三**：维持攒样，**nonv≥8** 再走注册表 eval 正式结算；不改 BE/trailing 参数；修复前 passive 重建（13 事件）另案。
- **MAT**：维持 `PROPOSAL-20261129-mat-etf-sim-v1.md` draft/待裁，**12-21 §6 与 EXT 复活同场呈裁** C1/KR4 名额归属；数据回补/评估单元/预算/NO_TRADE 四必答留待 12-21（或用户提前另裁）。

### 33.3 日历（不变）

- **11-30 周一 22:30 CST** ask10 cron 首触发＋KR1 官方结算（最近硬节点）；12-02 RFC-213 首切片＋thesis 复核；12-05 周检（s1 产物刷新＋fee_gate 层2 观察锚点）；12-15 MOM 再平衡；**12-21 §6 三选一（MAT vs EXT）**。

### 33.4 验证 / 诚实底线 / 回滚

- **零变异**：git diff 仅 DEB＋handoff 2 文件；registry/lexicon/config/crontab/hermes/app 未触；分桶 **66/21/5 不变**（无变异无需重跑探针）；MainPID 299974 无重启；DB 未触/无订单/LLM/OpenD/拉数据；他人 WIP 38 项未触碰未提交。
- **诚实底线**：维持候选＝治理裁决**非盈利结论**；MAT 数据 BLOCKED 无任何收益数字可报；KR4≤5 总体合规仍未成立（OBSERVING 66≫5）。
- **回滚**：git revert 本 commit（纯 .md＋handoff），零代码变异无生产回滚面。
- **凭据**：执行前 HEAD 84ac0f206；本节纯追加（§0–§32.6 逐字不动）＋handoff prepend 删除=0。

## §34 KR1 11-30 官方结算「时点/落库/披露」就绪＋runbook（2026-11-29 19:05 CST，用户「继续」，只读，**未执行官方结算**）

> 承接用户「继续」。MAT 轨已 §33 结案 parked（选项 A 维持 12-21 候选），队列最近硬节点＝**11-30 §5 官方结算**。
> §12 已做装置就绪＋as-of 11-27 预览，本节**不重复调查**，只闭合 §12.4 遗留依赖「须确保周一交易结算入库后再跑结算」：
> 把时点钉到墙钟、把官方读数钉成冻结产物、把今日治理变异后的披露输入更新。
> 全程只读：零注册表/lexicon/config/crontab/app 变异，DB 全程 `mode=ro`，无重启，无订单/LLM/OpenD/拉数据。

### 34.1 装置复跑（PASS，与 §12.1 一致）

- 契约 `tests/test_okr_2026_11_scoring.py` **52 passed**；`warnings=[]`；`a9_excluded_n=0`／`a10_excluded_n=0`；gross/fee/net `missing_n=0`；KR2 `mfe_missing=0`。
- **as-of 11-27 与 as-of 11-30 跑在同一份数据上**（当前库最新已平 `trade_date=11-25`）⇒ KR1/KR2 逐字相同：n=**147**／毛 **−20.9977**／费 **+9.6578**／净 **−30.6555 bps**；日聚类 mean −53.9153、t −1.7751、MDE80 **85.0921**、CI80 **[−92.8409, −14.9896]** 含0=**false** ⇒ **NOT_MET**；KR2 死单率 **21.7687% ≤23.0% MET**。
- 三行并列：pre n107 净 −27.0715 CI[−46.3358,−15.1131] 含0=false；post **n40<120** 净 −42.1766 CI **[−205.6403, +12.7768] 含0=true**（功效不足须如实标）。
- **这不是官方结算**：周一数据尚未产生，本节全部读数为结算前预览。

### 34.2 落库时点实证（闭合 §12.4 依赖）——三个必须知道的事实

1. **`trade_records` 行在入场时创建、平仓时更新**，不存在「夜间 settler 批量入库当日成交」这一环。实证：`trade_date=11-23` 行 `created_at=2026-11-23T22:54:33`（CST）≈09:54 ET 入场、`exit_time=10:00:45-05:00`；`trade_date=11-25` BABA 行 `created_at=2026-11-26T00:17:44`、`exit_time=2026-11-27T09:30:43-05:00`。⇒ `live_ledger_sync`（crontab:292/293，17:10 CST 工作日）写的是 **live 库** `live_deal_records`/`live_position_snapshots`，**不是** `trade_records`，与 KR1 取数无关；§12.4 括号里的「settler cron」对 KR1 不成立，予以纠正。
2. **当前库最新已平 `trade_date=11-25`**：11-27 半日市 2 笔入场（BABA/META）`exit_price=NULL` **尚未平**，GS（11-25 SHORT）亦未平；11-26 感恩节休市、11-28/29 周末无行。`open_positions` 4 行＝3 笔 DA（GS/BABA/META，`owner_strategy=playbook_sim`）＋1 笔 BA `auto_main` SHORT（**不属 PLAYBOOK_SIM ⇒ 不入 KR1**）。
3. **`trade_date`＝入场日，不是平仓日**（GS/BABA 11-25 入场、11-27 平仓仍记 11-25）；且 `BASE_SELECT` **只有下界没有上界**（scorer:598-606，caliber 原文「as_of 仅供评估/外推，不设 trade_date 上界，新已平行进入重跑」）。

**由此得到两个陷阱（写进 runbook）**：

- **陷阱A（时点）**：11-30 **22:30 CST ＝ 09:30 ET 周一开盘那一刻**。若把官方结算与 ask10 cron 同时刻跑，**周一 0 笔已平**入库，读数与今天预览逐字相同（n=147），却会被当成「官方 11-30 结算」⇒ 形式上按日结算、实质上漏掉结算日自身交易。
- **陷阱B（漂移）**：周一入场的仓若周二/周三才平，其 `trade_date=11-30` 行会在**日后**进入同一查询 ⇒ 官方读数**重跑即变**。§5 官方结算必须是**带运行时刻的冻结产物**，不是可重跑查询。

### 34.3 官方结算窗口（建议，时点须用户认可）

- 周一 RTH 收盘 16:00 ET ＝ **12-01 周二 05:00 CST**；EXT 延长时段出场闸运行至 20:05 ET ＝ **12-01 09:05 CST**（crontab:315）。
- **建议官方运行窗＝12-01（周二）09:10–09:30 CST**：① 周一 RTH＋延长时段出场全部落库之后；② 周二 DA 盘前入场（~21:40 CST 起）之前 ⇒ 不混入 `trade_date=12-01` 行。
- 若用户要求「11-30 当天出读数」：只能出**盘中预览**并显式标注「周一未收盘、n 不含结算日自身交易」，**不得**称官方结算。
- 存量 3 笔未平 DA 仓周一若平 ⇒ 计入各自 `trade_date`（11-25/11-27），**不是** 11-30；周一新入场当日平仓才记 11-30。

### 34.4 冻结产物＋命令（runbook，**未执行**）

```bash
cd /opt/ftseek/FTSeek-US
# 运行前核（只读）: 最新已平 trade_date + 未平仓数
PYTHONPATH=. ./venv/bin/python - <<'PY'
import sqlite3
c = sqlite3.connect('file:data/ftseek_us.db?mode=ro', uri=True)
print(c.execute("SELECT MAX(trade_date) FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND exit_price>0").fetchone())
print(c.execute("SELECT COUNT(*) FROM open_positions").fetchone())
PY
# 官方判分（只读判分 + 显式写研究报告，零生产写）
PYTHONPATH=. ./venv/bin/python scripts/okr_2026_11_scoring.py \
  --as-of 2026-11-30 --json \
  --out data/reports/okr_2026_11_settlement_1130_official.json
```

- 运行后必须记录**三件凭据**：运行时刻（CST/UTC）＋ n ＋ Σ净额，落 DEB/handoff；产物路径固定带 `1130_official` 以免与预览混淆。
- **fail-close**：取数失败 rc2、空分母 `NOT_MEASURABLE`，**不得**以 0 笔冒充（scorer 契约，52 测试钉死）。
- **无 cron 自动出官方结算**（crontab 461 行 grep `okr|scoring` ＝ 0 命中）⇒ 官方结算是一次**人工/agent 显式动作**，须有人在该窗口执行。这是就绪缺口①（本节只 flag；挂 cron＝变异须另批，不擅自做）。

### 34.5 官方报告必须并列的披露（§12.3 三行＋KR3/KR4/KR5）

- **三行（whole/pre/post）各 8 统计量**：`section12.disclosure.windows` 直出，缺一即 KR5 WARNING。
- **§6 外推会随 as-of 移动（新发现，影响 12-21 计划日）**：同一份数据下 as-of 11-27 → post 速率 **5.0/日**、`gate_date_range` **[12-14, 12-21]**、planning **12-21**；as-of 11-30 → 速率 **4.4444/日**、range **[12-15, 12-24]**、planning **12-24**（分母交易日 +1、分子 n 不变）。⇒ 若周一新增已平很少，**外推 planning 日会越过 12-21**。但 §12.4 裁决 `defer_to = post_n_ge_120_or_dec_kickoff_whichever_first` ⇒ **12 月开跑会先到即触发**，12-21 §6 三选一**不必**等 n≥120；届时须如实标 post 功效不足，**不得把外推日当成顺延裁决**（§5 不顺延同理）。
- **KR3 EXT 读数已变（纠正 OKR 原文陈旧证据）**：OKR §4 KR3/§9 写「EXT 16 笔 +53.19bps」；**当前 11 月 cohort 实测 EXT n=47／净 −604.31／−29.9502bps／CI80 [−98.0239, +8.2640] 含0=true**（`decision_id` 前缀分源，scorer:108-120）。⇒ 官方结算 KR3 须报**当前 47 笔负读数**，不得引 16 笔 +53bps；**12-21「EXT 复活」路径②的证据基线也须以此重核**（本节只 flag，不重裁 EXT）。
- **KR4**：判分器无 KR4 块（§12.5），须附 curated 盘点（34.6）；`okr_status.py` 的 KR4 是旧 OKR-2026-09 四锁/IC，**不同源不可用**。
- **KR5**：`warnings=[]`、a9/a10 `excluded_n=0/0`、字段覆盖 100%、`fees_source='est'` 须标注（模型估计非逐笔对账；借券/资金/数据/模型运营成本未统一计入）。

### 34.6 KR4 curated 盘点复跑（§12.7 同口径，今日变异后更新）

- TOTAL **123** ＝ OBSERVING **66**／KILLED **51**／GRADUATED 2／SUPERSEDED 4（§12.7 时 69/48 ⇒ 今日 −3 OBSERVING／+3 KILLED：fee_gate_shadow、futu_channel_capital_flow、ticket_size_breakeven）。
- 66 分桶：**EXPERIMENT 32／PERM 21／DORMANT 3／OTHER_HOLD 10**（§12.7：37/19/3/10 ⇒ EXPERIMENT −5 ＝ 3 KILLED ＋ 2 转 PERM；PERM +2 ＝ execution_tca_spread_shadow、ssr_shadow_daily）。
- **KEEP5 组成已变**：fee_gate_shadow=KILLED、execution_tca_spread_shadow=PERM ⇒ KEEP5 中**仅 3 项仍在 EXPERIMENT 桶**（da_frequency_cap_pivot_shadow／risk_size_tier_forward／budget_p3_sizing）。
- **超编候选 5 全部仍在桶**（entry_confirm_forward／be_half_at_arm_d／s1_short_after_open／thesis_management_shadow／exit_session_window）⇒ **3 + 5 = 8 > 5**，即便不计 A 类闭轴与 B 类测量，**KR4 ≤5 合规仍未成立**（与 §12.7 同结论，数字更新）。
- **口径披露**：DORMANT 3 项是 **curated 覆盖层**（写方调用点条件门 ⇒ sim 永不写），**不是注册表字段**（三项 `no_adjudication_reason` 为空，本轮实读确认）；core7（§24 口径）与 KEEP5（F5 口径）**成员不同**，今日两者都=5 但**不可混称**。
- 「超编待路由」算 §5「违规」还是用户已批 staged 过渡态＝**用户裁决**，agent 不替定性（承 §12.7）。KR1 已 NOT_MET ⇒ **总结论未达标与 KR4 无关地成立**。

### 34.7 ask10 首触发就绪（11-30 22:30 CST）

- `crond` active（MainPID 984，since 2026-09-02）；crontab 第 **461** 行 `30 22 * * 1-5` 在位（周一=1 命中）；`/tmp/da_event_inject_report.lock` 0 字节无持有者；`flock -n` + `timeout 600`。
- checkpoint root `data/da_checkpoint/`，最新日期目录 **2026-11-27**（11-28/29 周末无目录，符合预期）；产物 root `data/shadow/da_event_prompt_canary/`，现有 `2026-11-13/`、`2026-11-27/`（含带 control 的 `640c3bdf….json` 与 §20.7 刷的 `c4e0d523….json`）＋`latest.json`。
- **fallback 风险（披露）**：脚本无 `--date` 时取 `latest_checkpoint_date()`；若周一 DA checkpoint 未落盘，cron 会**重跑 11-27**并把 `latest.json` 覆盖为 `control.enabled=False`；带 control 的内容寻址文件**不丢**。⇒ 明天核验须先看**是否出现 `2026-11-30/` 目录**，不能只看 `latest.json` mtime。
- 明天核验（只读）：`ls data/da_checkpoint/ | tail -3`；`ls data/shadow/da_event_prompt_canary/`；`tail -c 2000 logs/da_event_inject_report.log`；不变量 `production_write=false`／`economic_value_claimed=false`。

### 34.8 就绪缺口汇总（flag，本轮未执行任何变异）

1. 官方结算**无 cron／无指定执行人**＋**运行窗须用户认可**（34.3/34.4）——最近硬节点的唯一真缺口。
2. 官方产物**冻结口径**未落档（本节给出建议路径＋三件凭据，执行时落）。
3. **KR4 超编未收敛**（EXPERIMENT 32；KEEP5 在桶 3＋超编候选 5＝8>5）——结算须诚实披露，收敛路由仍待用户裁（承 §13–§31 队列）。
4. **KR3 EXT 证据陈旧**（16→47 笔、+53.19→−29.95bps）——官方报告与 12-21 EXT 复活须用新读数。
5. **§6 外推 planning 日可能移到 12-24**——12-21 会议按「whichever first」照常，须标功效不足。

### 34.9 凭据 / 未验证 / 回滚 / 下一步

- **凭据**：执行前 HEAD 066e9a1a5；探针 `/tmp/s34_kr1_settle_readiness_1129.py`（log `/tmp/s34_readiness_1129.log`）、`/tmp/s34_kr4_curated_1129.py`（log `/tmp/s34_kr4_curated_1129.log`）、section12 双 as-of 对比 `/tmp/s34_section12_1129.log`；契约 52 passed；DB 全程 `mode=ro`；crontab 461 行未动；MainPID 299974 无重启；他人 WIP 38 项未触碰未提交。本节纯追加（§0–§33.4 逐字不动）＋handoff prepend 删除=0。
- **未验证**：周一实际成交/落库（未发生）；**官方结算未跑**；09:10–09:30 CST 窗口未经用户认可；ask10 首触发未观察；EXT 47 笔尾部结构未逐笔复核（只取判分器聚合）；DORMANT 覆盖层沿用 §12.7 判定，本轮未重新取证写方调用点。`data/reports/` 已实读存在（430 项）⇒ `--out` 写入属研究报告面非生产写，无需建目录。
- **回滚**：`git revert` 本 commit（纯 DEB＋handoff），零代码变异无生产回滚面。
- **下一步**：① 用户认可官方结算窗口（或指定执行人/时刻）；② 12-01 09:10–09:30 CST 跑冻结官方结算＋落档三件凭据；③ 11-30 22:30 后核 ask10 首触发（先看 11-30 目录）；④ 12-02 RFC-213 首切片＋thesis 复核；⑤ 12-05 周检（s1 产物刷新＋fee_gate 层2 观察）；⑥ 12-15 MOM 再平衡；⑦ **12-21 §6 三选一（MAT vs EXT）**先裁 C1/KR4 名额，EXT 证据须用 47 笔新读数。

## §35 官方结算批准落档＋守卫式只读 runner（2026-11-29 19:15 CST，用户「同意，确认，继续」＝批准 §34.3 窗口＋继续）

> 承接用户「同意，确认，继续」＝**批准 §34.3 官方结算运行窗 12-01 周二 09:10–09:30 CST**＋继续执行。
> 本节做两件事：① 把批准钉成可核合同（窗口/执行人/冻结产物/三件凭据）；② 把 §34.4 runbook 从「散文命令」
> 升级成**机器门守卫的只读 runner**（新增脚本＋契约测试，判分本体 `okr_2026_11_scoring.py` 零改动）。
> **官方结算仍未跑**（周一数据未生）；今日生产 check-only 演示正确降级 PREVIEW。
> 零生产副作用：无重启、DB 全程 mode=ro、无订单/LLM/OpenD/拉数据、registry/lexicon/config/crontab/hermes 未动、**不挂 cron**（挂 cron＝变异须另批，承 §34.8）。

### 35.1 批准合同（落档，执行日据此核）

- **运行窗**：12-01（周二）**09:10–09:30 CST** ＝ 11-30 20:10–20:30 ET（EST=UTC-5）。实质条件：周一 RTH 收盘（05:00 CST）＋EXT 出场闸结束（09:05 CST，crontab:315）之后、周二盘前入场（~21:40 CST）之前。
- **执行人**：该窗口内值守的 agent（用户批准窗口＋机制，未另指名人）；无人执行则顺延须重新呈裁，**不得**静默改时。
- **冻结产物**：`data/reports/okr_2026_11_settlement_1130_official.json`（今日实读该名不存在，槽位空）；重跑须 `--version N` ⇒ `…_official_vN.json`，**永不覆盖**。
- **三件凭据**（§34.4）：运行时刻 CST/UTC ＋ KR1 DA n ＋ Σ净额（USD），产物 `credentials` 块自动落，执行人须再抄进 DEB/handoff。
- **零变异**：本节只新增只读工具＋测试＋落档；不新增 cron、不改判分常量、不改 registry/config。

### 35.2 runner 设计（`scripts/okr_2026_11_settlement_runner.py`，五门＋rc 语义）

| 门 | 内容 | 硬/软 | 未过后果 |
|---|---|---|---|
| G1 时间硬底 | now_et ≥ 11-30 16:00 ET（周一 RTH 收盘） | **硬**（ack 不可绕） | PREVIEW（陷阱A：收盘前「官方」＝周一 0 笔冒充） |
| G1b 安全带 | [11-30 20:05 ET, 12-01 08:00 ET) | 软（`--ack-window-caveat`） | 无 ack ⇒ PREVIEW；有 ack ⇒ OFFICIAL＋caveat 留痕 |
| G2 周一证据 | 结算日已平>0 或 入场>0 或 `data/da_checkpoint/2026-11-30` 存在 | 软（`--ack-no-monday-activity`） | 同上（周一真可能零交易，ack＝执行人 attestation） |
| G2b 次日污染 | trade_date=12-01 的 PLAYBOOK_SIM 行＝0 | **硬**（ack 不可绕） | 有 12-01 行 ⇒ 永远 PREVIEW（取数无上界会混入官方读数，客观可验） |
| G3 冻结 | 目标产物不存在；PREVIEW 默认名带 preview＋时刻，**永不占 official 槽**；显式 --out 指 official 名而 label=PREVIEW ⇒ 拒绝 | 硬 | rc4 |
| G4 漂移 | 判分前后主口径行集指纹 (n, Σ净额) 一致 | 硬 | rc5 不冻结 |

- **rc**：0＝OFFICIAL 就绪/已冻结；2＝读库/判分/注册表失败 fail-close（绝不以 0 笔冒充）；3＝PREVIEW；4＝冻结拒绝；5＝漂移。
- **默认 check-only 零写入**；`--write` 才冻结。标签二值：`OFFICIAL` / `PREVIEW_NOT_OFFICIAL`。
- **批准槽 vs 安全带**：用户精确槽 09:10–09:30 CST 落带内；带内槽外只记 caveat 不降级（实质条件由 G2/G2b 客观核验）；带外须 ack。硬底/污染门任何 ack 都不可绕。
- **指纹口径（比 DA 更严）**：覆盖整个主口径取数人群（DA＋EXT＋MOM 全部已平行），任一行的 n/净额变化都使冻结失效——官方产物附 by_source 披露，非 DA 行漂移同样污染报告。
- **KR4 curated 块只报事实不定性**（承 §34.6）：TOTAL/status_counts/live 分桶（EXPERIMENT/PERM/DORMANT/OTHER_HOLD）＋KEEP5/超编5/core7 成员表＋`keep5_plus_over5_in_experiment_n`/`exceeds_parallel_5` 算术；DORMANT＝curated 覆盖层非注册表字段、core7≠KEEP5 不可混称，均写进 `caliber_note`；「超编算违规还是 staged 过渡态」留用户裁决。
- **判分本体零改动**：importlib 复用 `resolve_era_where`/`fetch_rows`×3/`collect_and_score`/`render_lines`/`_row_net`，as_of 钉死 `2026-11-30`（不暴露 --as-of，防误用）；量纲承 scorer（USD/bps/百分数，fees_est 模型估计须标注）。
- **回滚**：删脚本＋测试即可；不被服务 import（无需重启），唯一写面＝--write 显式研究报告。

### 35.3 验证（可复跑）

- **新契约** `tests/test_okr_2026_11_settlement_runner.py` **32 passed**：时间硬底/带边界/批准槽边界（20:10 含、20:30 不含）、标签判定 8 例（含硬门 ack 不可绕×2）、指纹相等/漂移/None fail-close、命名/版本/preview 不占槽×4、KR4 分桶算术（3+5=8>5）、tmp sqlite 集成 12 例（check-only 零写入、OFFICIAL 冻结＋凭据、rc4 拒覆盖＋v2、污染降级、零证据 ack 路径、带外 ack 路径、漂移 rc5 不写、**全连接 mode=ro 钉死**、--json）。隔离纪律：全部写入落 tmp_path（参数化 --db/--out＋monkeypatch REPORTS_DIR/CHECKPOINT_DIR），不登记新生产缝。
- **scorer 契约复跑** `tests/test_okr_2026_11_scoring.py` **52 passed**（判分本体未动）。
- **生产 check-only 演示**（log `/tmp/s35_runner_checkonly_1129.log`）：rc=**3** PREVIEW——周日 now_et=11-29 06:13 ET，G1 硬底/G1b 带/G2 证据三门皆未过、G2b 污染门通过；读数与 §34 预览**逐字一致**：KR1 DA n=**147** 净 **−30.6555bps**（毛 −20.9977/费 +9.6578）净$**−1970.87** t=−1.7751/17日 MDE80=85.0921 CI80[−92.8409,−14.9896] 含0=false **NOT_MET**；KR2 **21.7687% MET**；post n40<120 功效不足、planning **12-24**；KR4 live=**66**＝EXPERIMENT32/PERM21/DORMANT3/OTHER_HOLD10，KEEP5 在桶 **3**＋超编5 在桶 **5**＝**8>5**。指纹 fp=**(196, −2580.32)**（196＝DA147＋EXT47＋MOM2，全人群）。
- **零写入实证**：`data/reports/` 运行前后均 **430** 项、settlement 产物 **0**；git status 40＝38 他人 WIP＋本轮 2 新文件。
- **测试中发现并披露（非缺陷）**：WAL 库的只读连接会重建 `-wal/-shm` 基础设施文件（SQLite 读取器标准行为，非逻辑写入）；生产库已有活跃读者，shm 常驻。零写入断言据此排除 wal/shm、改钉产物目录为空＋全连接 ro。

### 35.4 执行日 runbook（12-01 周二 09:10–09:30 CST，取代 §34.4 散文命令）

```bash
cd /opt/ftseek/FTSeek-US
# ① check-only（零写入）：核 gates 全 true、label=OFFICIAL、读数合理
PYTHONPATH=. ./venv/bin/python scripts/okr_2026_11_settlement_runner.py
# ② 门全过 ⇒ 冻结官方产物（rc0）；三件凭据自动打印
PYTHONPATH=. ./venv/bin/python scripts/okr_2026_11_settlement_runner.py --write
# ③ 把 run_at_cst/utc＋n＋Σ净额＋产物路径抄进 DEB/handoff（§34.4 合同）
```

- rc4（产物已存在）⇒ 核既有产物是否当日官方；确需重出用 `--version 2`，**不删不覆盖**。
- rc5（漂移）⇒ 判分期间有行落库/更新，直接重跑（冻结产物的意义即在此）。
- rc3 且 G2 未过 ⇒ 先核周一是否真零活动（checkpoint 目录/逐日查询）；确认后才可 `--ack-no-monday-activity`，attestation 留痕。
- 窗口错过（带外）⇒ `--ack-window-caveat` 并自核周一 EXT 已落库/周二未入场；**硬底（周一收盘前）与污染（12-01 行已入）任何 ack 都不可绕**，只能 PREVIEW。
- 官方报告披露承 §34.5：三窗 8 统计量＋KR3 EXT 用 47 笔负读数＋KR4 curated 8>5 如实报＋fees_source='est' 标注＋post 功效不足标注。

### 35.5 诚实底线

- 今日全部读数＝**PREVIEW 非官方结算**；runner 是工具不是盈利结论。KR1 NOT_MET（预览）、KR4 超编未收敛须如实披露；不承诺收益。
- 60 天 SIM/低换手等 MAT 轨事项维持 §33 裁决（parked，12-21 候选），本节不重启该轨。
- 新增脚本无 cron、无服务接线 ⇒ 不存在「忘了重启」面；判分常量一字未动 ⇒ 不存在「改尺子」面。

### 35.6 凭据 / 未验证 / 回滚 / 下一步

- **凭据**：执行前 HEAD 80b78df53；本轮新增 2 文件（runner＋test）＋DEB 纯追加＋handoff prepend 删除=0；新契约 32 passed＋scorer 52 passed；生产 check-only log `/tmp/s35_runner_checkonly_1129.log`（rc3）；data/reports 430→430；MainPID 299974 无重启；DB 全程 mode=ro（测试钉死）；他人 WIP 38 项未触碰未提交。
- **未验证**：周一实际成交/落库（未发生）；**官方结算未跑**；OFFICIAL 冻结路径仅在 tmp sqlite 集成验证，未在产库实跑（今日硬底未过得不到 OFFICIAL，属设计）；ask10 首触发未观察；EXT 47 笔尾部未逐笔复核（承 §34）。
- **回滚**：`git revert` 本 commit（2 新文件＋DEB＋handoff）；新文件不被任何生产路径 import，删除即零残留，无生产回滚面。
- **下一步**：① **11-30 周一 22:30 CST 后核 ask10 首触发**（先看 `data/da_checkpoint/2026-11-30/` 目录是否出现，不能只看 latest.json mtime，承 §34.7）；② **12-01 09:10–09:30 CST 按 §35.4 跑官方结算**＋落三件凭据；③ 12-02 RFC-213 首切片＋thesis 复核；④ 12-05 周检（s1 产物刷新＋fee_gate 层2）；⑤ 12-15 MOM 再平衡；⑥ **12-21 §6 三选一（MAT vs EXT）**先裁 C1/KR4 名额，EXT 用 47 笔新读数；⑦ 治理队列 Tier4 lexicon 随后。

## §36 push＋合并 main 执行（2026-11-29 19:25 CST，用户「请push 合并到main主线，确保主线和分支一致」）——合并提交 8da847be3 落 main，main＝分支，零冲突/零部署变更/无重启

- **结论**：兑现用户指令「请push 合并到main主线，确保主线和分支一直（一致）」。①合并提交 **M=`8da847be3`**（parents＝`cf08f1c7e`［origin/main，含 ADR 批C `9dac65aee`］＋`0821e1dba`［分支 §35 HEAD］）已 push origin/main（`cf08f1c7e..8da847be3`，FF）；②本地 main 引用 `9dac65aee→8da847be3`（fetch FF）；③生产 checkout 分支 FF 同步至 M；④本 §36 落档 commit 再推分支＋main 两侧 ⇒ **最终 main＝分支＝HEAD**。分支 28 commits（§12–§35）全部进入 main，主线不再落后于已部署修复。
- **拓扑与方法**：merge-base＝`a8948d333`；main 侧净改动仅 4 文件（3 ADR 新增＋handoff 时间位插入），分支侧 28 commits；FF 不可行 ⇒ 沿先例 `cf08f1c7e` 用临时 worktree `/tmp/merge_main_1129` 执行 `--no-ff` 合并，绕开本目录 untracked ADR 副本被覆盖时 git 拒绝（rc1，§9 阻塞 `7f7ecbd05` 实证）的问题。
- **冲突＝0**：handoff.md 自动合并成功——分支纯顶部 prepend（§11–§35，均 11-29 15:07 后）vs main 侧 ADR 条目（11-28 03:50）按时间位置插入 :282，两改动区不重叠；合并后 handoff 对分支版纯 +7/0，双方条目全保留（§ 条目 30＋ADR 条目 1）。交接预案中「双方顶部追加冲突」未发生（main 侧实为时间位插入非顶部 prepend，已实读 diff 核实）。
- **app/ 零差异 ⇒ 无重启**：main 侧 `a8948d333..cf08f1c7e` 无 app/ 改动；merged tree vs `0821e1dba` 的 app/ diff＝0；HEAD..origin/main 所见 app/ 差异（shadow_registry/shadow_lexicon）全部为分支侧已部署治理变更的携带，非新行为。MainPID 299974 全程不变；DB/订单/LLM/OpenD/拉数据/config/crontab/hermes 全未触。
- **WIP 处理（无损）**：3 个 ADR untracked 副本（DEB-20261128-us-adr-leg.md／us_adr_context_collector.py／test_us_adr_context_collector.py）先核 blob SAME×3（vs `9dac65aee` 与 M）→备份 `/tmp/adr_untracked_backup_1129/`（BACKUP-IDENTICAL×3）→移除→FF 合并恢复 tracked 版→复核 RESTORED-SAME×3。遵循 owner 批C handoff 留痕指引「合并前先移除 untracked 副本，合并后恢复 tracked 版」。他人 WIP 38→35 项（29 M obsidian symbols＋6 ?? obsidian daily×3/US_BRZD/BRZL/CD），全程未触碰未提交；cron 引用的 collector 路径内容字节不变，cron 行为零变更。
- **凭据**：M=`8da847be3a99f955598ad02fe8e97bf407cb6cf5`；push 输出 `cf08f1c7e..8da847be3 -> main`；merged tree vs 0821e1dba 恰 4 文件（3A＋handoff 7/0）；合并 message `/tmp/merge_main_1129_msg.txt`（首版无 [RFC-213] 被 commit-msg 高风险门拦截——staged 合并 diff 携带 app/scripts 命中关键词，按先例补 [RFC-213] 后重提交成功，**未用 --no-verify**）；执行前 HEAD `0821e1dba`，本 §36 落档仅 2 文件＝DEB 纯追加＋handoff prepend 删除＝0。
- **验证**：合并树 **111 passed**（runner 32＋scorer 52＋ADR 27，临时 worktree，2.69s）；生产 checkout FF 后 **84 passed**（1.66s）；`git rev-parse HEAD origin/main main` 三同；`git status --porcelain -- app/ scripts/`＝0；`git diff 0821e1dba HEAD -- app/`＝0。
- **未验证**：全量 pytest/CI 未跑（111＋84 目标面为界）；合并后 main 侧 ADR collector 首个自然盘前 tick（周一 17:07 CST）未观察（owner 批C遗留，非本批变量）；官方结算未跑（承 §35，12-01 窗口）。
- **回滚**：main 侧 `git push origin cf08f1c7e:main`（force 回退，仅治理文档面，无服务回滚）；分支侧 `git reset --hard 0821e1dba`＋从 `/tmp/adr_untracked_backup_1129/` 恢复 untracked 副本；无配置/数据/服务回滚面。
- **下一步**：①11-30 周一 22:30 CST 后核 ask10 首触发（先看 `data/da_checkpoint/2026-11-30/` 目录）；②12-01 09:10–09:30 CST 按 §35.4 跑官方结算＋落三件凭据；③12-02 RFC-213 首切片＋thesis 复核；④12-05 周检；⑤12-15 MOM 再平衡；⑥12-21 §6 MAT vs EXT 先裁 C1/KR4 名额；⑦Tier4 lexicon 随后。

## §37 三项收敛指令第1项＝DA_CAPITAL_CODE_FIX 单变量验证·搬运层取证完成（2026-11-29 20:15 CST，用户「不新增角色/管理器/管线，一次只推进一项」）——开关 OFF 三处确认，67/67 有效分布被丢，OFF 回放与真实 prompt 逐字节一致，契约 48 passed；**零激活**，激活仍 BLOCKED 于 RFC-218 §10.4 A/B，呈预注册草案待裁

- **结论**：用户收敛三项（①资金分布修复单变量验证 ②挑战者关键论据核验 ③去重提速），一次一项；本轮＝第1项「先核生产开关及实际渲染」。取证完成（只读，零 LLM/零代码变更）：开关 OFF、渲染缺口 67/67 量化、OFF 回滚不变量在真实数据成立、契约 48 绿。**§10.4 激活条件未 met ⇒ 不激活**；呈 A/B 预注册草案 D1–D6 待用户裁。第2/3项排队未启动。
- **开关现状（三处一致 OFF）**：skill `config.py:153` 读 env 默认 "0"，import 实测 `DA_CAPITAL_CODE_FIX=False`；`.env.us` 无任何 DA_* 开关行；生产进程（PID 383386）environ 0 个 DA_* 键。DA_SHORTK_NA／DA_EARNINGS_TRISTATE／DA_SOURCE_STATUS_FULL／DA_CHALLENGER_FACT_CONSISTENCY／DA_INPUT_FULL 同 OFF，本轮零捆绑（用户红线「不要同时开启财报、短K、来源状态」遵守）。
- **实际渲染缺口（只读回放探针）**：`/tmp/capital_fix_render_audit_1129.py`（log 同名 .log，rc0）。11-25：n=35，valid=35（全过 §19 八字段有效性校验器，非假完整），OFF 正式块 0/分时 34/无段 1，ON 正式 35；11-27：n=32，valid=32，OFF 分时 32，ON 正式 32。**OFF 回放 vs 真实保存 user_prompt 资金段逐字节一致 67/67**（回滚不变量在真实数据成立）；recovered=67/67，off_eq_on=0（缺口仍在持续，非历史已修）。
- **具体示例 US.AMD 11-27**：OFF＝「## 资金面 (分时) 最新主力流入: N/A／超大单流入 12299691.486／大单流入 16100842.162」（main_in_flow 缺失保 N/A 不补零）；ON＝「## 资金面 主力净流入: -2.98亿／超大单净 -330610556／大单净 32265549／主力占比 -6.90%」——模型当前看不到的真实事实，方向可能相关（负净流入）。
- **红线核查（用户四条全过）**：①正常数据不再被 code==0 错判——ON 以八字段存在＋§19 校验器判有效（67/67 恢复）；②缺失保 N/A 不补零——test_flow_na_string_preserved＋§19 异常矩阵 6 态（partial/string/bool/NaN/inf/上游缺值）一律拒不补零；③分析师与规则消费端一致合同——单一真源 `L._capital_dist_valid`，deep_analyzer 惰性导入同源（48 契约覆盖）；④不接买卖门/加仓依据——`net_main_flow` 仅 skill deep_analyzer:333 写/:746 读＝规则资本子分 ±0.5＋bull/bear 证据文本，**app/ 零引用**，非硬门非 sizing。
- **验证**：`tests/test_da_capital_code_fix.py` **48 passed**（0.95s）；探针 rc0；零 LLM/零 OpenD/零拉数据/零 DB 写（只读）/零订单；MainPID 383386 无重启。
- **激活裁决（本轮不激活）**：RFC-218 §10.4 原文「建议方案，未批准」；§15/§18/§19 反复钉死「激活须用户批准单变量 A/B（n≥120 ∧ ≥20 独立 ET 日，预注册 MDE），不得以契约测试代替经济裁决」。搬运层✓；机制层（判断变化超模型随机性，需 LLM 采样预算）与经济层（完整成本配对净 bps，需前向样本）未跑 ⇒ 条件未 met。
- **§10.4 A/B 预注册草案（呈裁非执行）**：D1 机制层先行（record-only 回放零 live 变更）：冻结 raw（现有 67 份可累积）×OFF/ON 两臂×同模型同参数，同输入重复调用建随机性基线，报方向/分翻转率超基线幅度；LLM 预算另批。D2 经济层前向：机制层过（或用户裁并行）后 `.env.us` 加 `DA_CAPITAL_CODE_FIX=1`（cron fresh-import 无重启，s23 先例）；单变量＝本开关其余 DA_* 保持 OFF；n≥120 已平 ∧ ≥20 独立 ET 日，按当前 ~6–7 笔/日估 ≈4–5 周（12 月下旬–1 月）；MDE 运行前按新 cohort 基线预注册（不照搬 post 80.0408bps）；周度批量裁决；不足只报 UNDERPOWERED 不加仓增频补样。D3 日历冲突披露：11-30 为 KR1 窗口末日（12-01 官方结算）⇒ **建议最早激活在 12-01 结算冻结之后**，不给 11 月官方读数加变量；12-02 RFC-213 首切片/12-21 §6 MAT vs EXT 为其他变量须错峰；§10.4 建议的 12-21 中期检查未获批准不自动顺延。D4 停止条件（§10.4 逐字）：身份不完整/成本不清/混入第二变量/预算超限/既有风险闸触发/效应低于 MDE（低于 MDE 只写不可分辨）。D5 回滚：删 `.env.us` 行⇒旧渲染，无重启零数据迁移。D6 每组必报（§10.4 逐字）：n/独立 ET 日/名义额/毛费净 bps 与金额/费用覆盖/均盈均亏胜率/A11/最大单笔最大日贡献/日聚类 t/CI/MDE/版本完整度；DA/EXT、whole/pre/post、RFC-216/217、LONG/SHORT、已平未平分列。
- **诚实底线**：67/67 恢复是搬运层事实恢复，**不证预测力/收益**；大单流入不得直接解释为「机构确定看多」（§19.4 逐字）；本轮零激活零行为变更零经济证据，不声称收益提高。
- **未验证**：机制层/经济层未跑；ON 态首个自然生产 tick 未观察（未激活）；全量 pytest 未跑（48 目标面为界）；11-25 无段 1 例的分时超时原因未逐笔复核（承 RFC §8 冻结证据）。
- **凭据**：探针＋log `/tmp/capital_fix_render_audit_1129.{py,log}`；48 passed；执行前 HEAD 1bb475bad；本落档 git diff 仅 2 文件＝DEB 纯追加＋handoff prepend 删除＝0；他人 WIP 35 项未触碰未提交。
- **回滚**：`git revert` 本 commit（纯 .md＋handoff），零代码变异零生产回滚面。
- **下一步**：①用户裁 §10.4 A/B 预注册（D1–D6）；②裁后机制层回放（LLM 预算另批）；③经济层前向最早 12-01 结算后；④第2项挑战者来源状态可见性验证排队（一次一项）；⑤第3项去重提速排队。日历不变：11-30 ask10→12-01 官方结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

## §38 输入正确性修复直接激活＝DA_CAPITAL_CODE_FIX 上线（2026-11-29 20:45 CST，用户「我需要确保输入的信息是合理有效的，如果明确存在错误、异常和有影响判断缺失的部分，可以直接做修复优化，也即输入到大模型的信息内容是真实有效的，不要隐藏」）——用户授权覆盖 §10.4 A/B 门，单变量激活＋2 测试隔离修复＋生产组合全 prompt 取证；纠正 §37 两处不实凭据

- **结论**：用户明确授权「输入正确性修复可直接做、模型输入须真实有效不隐藏」⇒ 把 §37 取证完成的资金分布 code 错判修复**直接激活**（`.env.us` 追加 `DA_CAPITAL_CODE_FIX=1`），不再等 §10.4 经济层 A/B。本轮三件：①单变量激活＋fresh-import 核实；②诊断并修复激活引发的 2 个测试隔离假失败（非生产病灶）；③生产组合全 prompt 级取证 67/67 零跨段副作用。**另纠正 §37 两处不实凭据**（见下），并按用户「不隐藏」原则如实披露基线既有 canary 变量与日历污染。第2/3项排队未启动。
- **授权与重分类**：RFC-218 §10.4 的 A/B 门（n≥120∧≥20ET 日预注册 MDE）针对的是**收益假设的经济裁决**；本修复是**搬运层输入正确性**——把被旧 `code==0` 门误丢的 67/67 真实有效分布恢复进 prompt，属「明确存在错误/有影响判断缺失」类，用户本轮直接授权修复优化，覆盖 §10.4 对该正确性修复的激活前置。**重分类不等于经济验证**：机制层/经济层 A/B 仍未跑，不声称收益提高（§19.4：大单流入不得直接解释为机构确定看多）。
- **激活动作（单变量·纯追加）**：`.env.us` 247→253 行，`diff` 备份＝`247a248,253`（注释块 5 行＋`DA_CAPITAL_CODE_FIX=1`），其余字节未动。备份 `/tmp/env_us_pre_capital_fix_1129.bak`（247 行，mtime 20:27:09）**sha256＝`c21ebcdd0ec5e5e5436fd28e2f001748e07ddf3e83144d91fe6c50f8ad87ebf2`**（交接摘要所记 `29ca4913…` 为 40 位 SHA1 长度，不实，以此 sha256 为准）。机制：skill `config._read_env` 先 os.environ 后 `.env.us`，import 时读；DA 经 cron/Hermes **每轮 fresh-import** ⇒ **无需重启**（s23 先例）。fresh-import 实测：`DA_CAPITAL_CODE_FIX=True`，`DA_SHORTK_NA/DA_EARNINGS_TRISTATE/DA_SOURCE_STATUS_FULL/DA_CHALLENGER_FACT_CONSISTENCY=False`（5 呈现层开关单变量，不捆绑）。`.env.us` gitignored ⇒ 经 DEB/handoff 落档非 git 提交。首暴露窗 **11-30 周一**。
- **纠正 §37 不实凭据（用户「不隐藏」）**：§37 记「`grep -c DA_ .env.us`＝0／`.env.us` 无任何 DA_* 开关行」**事实错误**——激活前备份本就含 4 个 DA_* 行（:217 `DA_EVENT_CONTEXT_SHADOW=1`／:219 `DA_INSTRUCTION_QUALITY_SHADOW=1`／:221 `DA_EVENT_CONTEXT_INJECT=1`／:223 `DA_EVENT_PREEXECUTE_SHADOW=1`），且同一 DEB §13 期 line 759 自引 `.env.us:221 DA_EVENT_CONTEXT_INJECT=1`，自相矛盾。澄清：这 4 个是**既有生产基线**非本批变量——`DA_EVENT_CONTEXT_INJECT` 是 RFC-208 C1 canary（用户 11-13 已批，skill `llm_synth.py:2559`/`pipeline.py:703` 消费，handoff:186 详档其 fail-close 正确＋安全仪表停摆），另 3 个是 app/event_stream＋app/playbook/shadow_registry＋scripts/da_*_shadow 影子评估开关；`config.py` 不读这 4 个（非呈现层）。§37 关心的 5 呈现层开关确 OFF 无误，但 blanket「无 DA_* 行」断言错，据此修正。本批 capital 修复相对真实基线仍是**唯一新增变量**（备份证明 4 开关原值未触）；canary 是基线既有并发变量，对 11 月归因的污染早在 §13 已记录，非本批引入。`.env.us` 本批注释亦从「其余 DA_* 保持 OFF」修正为「其余呈现层开关 OFF；基线 canary 等 4 开关非本批变量未触」（仅注释零行为变更）。
- **2 测试失败＝激活引发的测试隔离假失败（非生产病灶）**：组合套件（capital＋shortk＋earnings＋srcstatus＋challenger）激活后 **260 passed 2 FAILED**＝`test_da_srcstatus_full.py::test_status_notes_invariant_to_input_full[True]/[False]`。根因：`_render(capital_fix=None)` 不钉 capital 开关；该例用 ticker-code payload 断言 `资金分布: RENDER_DROPPED` 披露，**前提是 capital OFF**（旧 code==0 门丢弃）；激活后 env 默认 ON ⇒ 有效 payload 走正式块无披露 ⇒ 假失败。复现证实：当前 env ON 2 fail；`DA_CAPITAL_CODE_FIX=0` 覆盖（os.environ 优先）2 pass ⇒ 纯隔离问题。`test_da_chain_contract_audit.py` 当前 env 37 passed 不受影响。
- **测试隔离修复（同域卫生·§31 stale_expected 先例）**：`tests/test_da_srcstatus_full.py` 11+/5−，对 3 个依赖「资金丢弃」场景的用例显式钉 `capital_fix=False`（5 个 `_render` 调用点）：`test_independent_from_earnings_tristate`／`test_independent_from_shortk`（ equality 断言两态本巧合通过但场景已静默漂移，钉死还原确定夹具）／`test_status_notes_invariant_to_input_full`（假失败本体）。其余调用点或已显式钉（:249/259/267/276/303）或为两态同值 flag-无关比较（ON vs OFF vs bak），不动。fix-ON 正式块行为由第4节 `capital_fix=True` 用例独立覆盖，不重复。**验证**：组合 5 DA 文件＋chain_contract_audit＝**299 passed**（19.90s，当前生产 env capital ON）；钉 OFF 回归 srcstatus_full **68 passed** ⇒ 修复在两态均确定。
- **生产组合全 prompt 取证（只读探针）**：`/tmp/capital_fix_prod_combo_probe_1129.{py,log}`（rc0，fresh-import 真实 `.env.us`，零 LLM/DB/网络）。67 份真实 checkpoint 全量回放：①开关组合 capital ON＋其余 4 呈现层 OFF；②ON 正式块 67/67（OFF 0），recovered 67/67；③**去资金段（含连接空行）后 ON vs OFF 全文逐字节一致 67/67 ⇒ 零跨段副作用**；④源状态段 ON/OFF 逐字节一致（10 段为 OFF 旧有四 list 源行为，非激活引入）；⑤无伪 N/A；⑥AMD 11-27 示例「主力净流入 -2.98亿/占比 -6.90%」与 §37 一致。**探针自身两处断言 bug 已纠并披露**：初版误断「源状态段须不存在」（OFF 旧行为本就有 list 源段）＋strip 正则未吞连接空行致 UBER 11-25 假跨段差异；经全量 diff 核实 UBER OFF→ON **唯一差异＝资金正式块插入本身**（`capital_flow` 超时但 distribution 有效 ⇒ 正确渲染分布块，`-0.00亿` 为真近零值非伪 N/A），修正判据后 67/67 全过。
- **日历披露（不隐藏）**：11-30 周一为 KR1 窗口末日，12-01 09:10–09:30 CST 官方结算。本激活给 11 月官方读数的尾部加了一个输入变量；叠加基线既有 canary（§13 已记录），11 月 KR1 cohort 输入非纯净。用户正确性指令优先于日历纯净（§37 D3「最早 12-01 结算后激活」建议被本轮用户授权取代）。**结算照常报事实**：G2b 污染门针对 12-01 行而非输入变更；结算报告须注明 11-30 起 capital 修复 ON＋canary 基线，不掩盖。12-02 RFC-213/12-21 §6 为其他变量须错峰。
- **诚实底线**：67/67 是搬运层事实恢复，**不证预测力/收益**；正确性修复≠经济验证；机制层/经济层 A/B 未跑；不声称收益提高。基线 canary 与 4 影子开关如实披露为非本批变量。§37 两处不实凭据已纠正不掩盖。
- **未验证**：机制层/经济层 A/B 未跑（需 LLM 预算＋前向样本）；ON 首个自然生产 tick 未观察（周日休市，激活刚落地，首窗 11-30）；全量 pytest 未跑（299 目标面为界）；10 段旧有源状态段内容未审计（srcstatus OFF，超本批 scope）；canary 安全仪表停摆承 handoff:186 未在本批重跑（非本批变量）。
- **凭据**：激活＝`.env.us` `247a248,253`（gitignored，备份 sha256 c21ebcdd…）；测试修复＝`tests/test_da_srcstatus_full.py` 11/5；探针＋log `/tmp/capital_fix_prod_combo_probe_1129.{py,log}`（rc0）＋诊断 `/tmp/capital_fix_mismatch_debug_1129.py`／`/tmp/capital_fix_uber_debug_1129.py`；299 passed＋68 passed；执行前 HEAD f49d7c249；本落档 git diff＝tests 11/5＋DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启；他人 WIP 35 项未触碰未提交。
- **回滚**：删 `.env.us` 的 `DA_CAPITAL_CODE_FIX=1` 行（或置 0）⇒ 旧渲染，cron fresh-import 无重启零数据迁移（备份可整文件还原）；测试修复 `git revert` 本 commit（tests＋.md）零生产回滚面。
- **下一步**：①11-30 周一 22:30 CST 后核 ask10 首触发＋capital ON 首个自然 tick（看 `data/da_checkpoint/2026-11-30/` 目录＋保存 user_prompt 资金正式块出现）；②12-01 官方结算注明 capital ON＋canary 基线；③第2项挑战者来源状态可见性验证（DA_CHALLENGER_FACT_CONSISTENCY，同正确性原则，一次一项）；④第3项去重提速排队；⑤机制层/经济层 A/B 若需收益裁决另批 LLM 预算。日历不变：11-30 ask10→12-01 官方结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

## §39 三项收敛第2项＝挑战者来源状态可见性 DA_CHALLENGER_FACT_CONSISTENCY 验证＋正确性激活（2026-11-29 21:00 CST，用户「继续」＝推进第2项，同 §38 正确性原则）——单变量激活＋测试隔离修复＋67 份取证；诚实披露当前边际缺口小（9/67 仅 list 源）＋完整价值依赖 §27＋第二变量归因

- **结论**：用户「继续」推进第2项。验证完成（只读取证）＋按 §38 已确立的「输入正确性修复可直接做」原则**单变量激活**（`.env.us` 追加 `DA_CHALLENGER_FACT_CONSISTENCY=1`）。本修复属分析师/挑战者**信息对称正确性**（挑战者看不到分析师可见的源 FAILED/EMPTY 状态）。三件：①只读验证（开关 OFF 三处＋契约 45 绿＋OFF==备份 67/67＋ON 隔离/对称 67/67＋缺口量化）；②测试隔离修复（fresh-import 抗 `.env.us`）；③激活态真实数据确认（生产挑战者恢复 9 处缺口、10 段全对称）。**诚实披露**：当前生产边际缺口小（9/67，仅旧四 list 源笔记），完整价值依赖 §27（srcstatus）ON；本批为第二输入变量（capital §38 已 ON），归因复杂化；机制层（挑战者是否真质疑关键论据）未跑需 LLM 预算。第3项去重排队。
- **开关语义（§28，与 §27 正交）**：`_challenger_data_view` 的 `_FULL` 白名单含「资金面」却不含「数据源状态」⇒「## 数据源状态」段被丢弃，挑战者看不到源 FAILED/EMPTY/RENDER_DROPPED，与分析师信息不对称（无法核验弃权 SKIP 是否因缺材料、无法据源失败反证「没有催化剂」）。ON 仅补「数据源状态」白名单放行（先于 `_TRUNC` 判），其余段/截断/回退逐字节不动。§27 改分析师可见内容（dict 源扩面），§28 改挑战者可见性，独立开关不捆绑。
- **只读验证**：开关 OFF 三处（config import False／`.env.us` 0 行／进程 383386 environ 0 键）；契约 `tests/test_da_challenger_fact_consistency.py` **45 passed**；探针 `/tmp/challenger_fact_gap_probe_1129.{py,log}`（rc0）67 份真实 checkpoint：**OFF 视图==改前备份逐字节 67/67**（`llm_synth.py.bak-20261128-rfc218-challenger`），**ON 隔离 67/67**（契约同法 `on.replace(分析师全量段, OFF形态段,1)==off`），**ON 对称 67/67**（挑战者该段==分析师该段）。
- **缺口量化（诚实）**：10/67 含源状态段；**9/67 OFF 完全丢弃＝真实缺口**；1/67（US.UNH 某日）首注「- 研报: FAILED」含 `_TRUNC` 关键词「研报」但段短<600 无截断标记 ⇒ OFF 经碰撞分支已全量保留，挑战者本已可见无缺口；57/67 无段。**内容全是旧四 list 源笔记**（Futu新闻/Finnhub新闻/研报/社区情绪 FAILED/EMPTY），dict 源笔记 0、RENDER_DROPPED 0 ⇒ 因 srcstatus OFF（§27 未激活）＋capital ON（§38 已修复无丢弃）。**§28 完整价值（dict 源 FAILED/EMPTY＋RENDER_DROPPED 可见）依赖 §27 ON，本轮未实现**。
- **探针自身纠偏（披露）**：初版 `stat_sec` 用 `find("\n## ")` 边界与契约 `_status_part`（`re.split(r'(?=^## )')` 返回整段含尾换行）不一致 ⇒ replace 失配假阴；镜像契约 helper 后隔离 67/67。初版碰撞计数只认「原文截断」标记，漏短段<600 无标记碰撞（UNH）⇒ 改计「OFF 形态段非空」涵盖截断/短段两态。
- **测试隔离修复（同域卫生·§38 先例）**：`test_flag_default_off_fresh_import` 删 os.environ 后 fresh-import config，但 `config.FTSEEK_ENV` 硬编码 `.env.us` ⇒ 激活后读文件值 ON 假失败。修法：用**空 env 文件的 config 副本**验真实默认 OFF（只测 config 默认值，不受生产文件干扰，隔离更强）。`tests/test_da_challenger_fact_consistency.py` 12+/3−；验证当前 OFF 45 绿＋模拟 ON（os.environ=1）default-off/on-via-env 2 绿 ⇒ 抗激活。**srcstatus/earnings 测试有同款 fresh-import 隐患**（:133/:134），因其开关未激活本轮不修（一次一项），留待各自激活批处理。
- **激活（单变量纯追加）**：`.env.us` 253→259，diff 备份＝`253a254,259`（注释 5 行＋`DA_CHALLENGER_FACT_CONSISTENCY=1`）其余字节未动；备份 `/tmp/env_us_pre_challenger_fix_1129.bak` **sha256＝`cd9dba56e0e8e5aabac3212036fa10f7b42f2473f19a72e57a04ce930905d225`**。fresh-import：challenger True／capital True／srcstatus/shortk/earnings False。cron/Hermes fresh-import 无重启（s23 先例）；`.env.us` gitignored 经 DEB/handoff 落档。首暴露窗 11-30。
- **激活态确认**：探针 `/tmp/challenger_fact_prod_probe_1129.{py,log}`（rc0）生产 fresh-import：挑战者见全部 10 段、对称 67/67、prod==ON 67/67、**恢复 9 处 OFF 丢弃缺口**。组合 5 DA 文件＋chain_contract_audit **299 passed**（激活态 capital ON＋challenger ON）。
- **诚实披露（归因/日历）**：本批是**第二输入变量**（capital §38 已 ON），11 月 KR1 cohort 尾部叠加 capital＋challenger 两变量＋基线 canary（§13/handoff:186），归因复杂化；用户正确性指令优先于日历纯净（承 §38），12-01 官方结算照常报事实须注明 capital ON＋challenger ON＋canary 基线（G2b 门针对 12-01 行非输入变更）。**正确性修复≠经济验证**：机制层（挑战者是否真质疑决定方向的关键论据 vs 重复分析师摘要）未跑，需 LLM 采样预算另批；不声称收益提高。独立性判据分歧（merge `_self_debate` vs gate/adapter `_fallback`）承用户「历史可执行样本影响很小、优先级低于输入真实消费」未在本批处理。
- **未验证**：机制层未跑（需 LLM 预算）；ON 首个自然 tick 未观察（周日休市首窗 11-30）；全量 pytest 未跑（299 目标面）；§27 未激活故 dict 源/RENDER_DROPPED 挑战者可见性未实现；srcstatus/earnings fresh-import 隐患未修（未激活）；canary 安全仪表停摆承 handoff:186 未重跑（非本批变量）。
- **凭据**：激活 `.env.us` `253a254,259`（备份 sha256 cd9dba56…）；测试修复 `tests/test_da_challenger_fact_consistency.py` 12/3；探针 `/tmp/challenger_fact_gap_probe_1129.{py,log}`＋`/tmp/challenger_fact_prod_probe_1129.{py,log}`（rc0）；299 passed＋45 passed；执行前 HEAD e12803bc9；本落档 git diff＝tests 12/3＋DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启；他人 WIP 35 项未触碰。
- **回滚**：删 `.env.us` 的 `DA_CHALLENGER_FACT_CONSISTENCY=1` 行（或置 0）⇒ 旧挑战者视图，cron fresh-import 无重启（备份可整文件还原）；测试修复 git revert 本 commit（tests＋.md）零生产回滚面。
- **下一步**：①11-30 22:30 CST 核 capital＋challenger 首自然 tick（`data/da_checkpoint/2026-11-30/`＋挑战者视图含源状态段）；②12-01 官方结算注明 capital＋challenger＋canary；③第3项去重提速排队（一次一项）；④§27 srcstatus 激活另裁（实现 §28 完整价值，独立变量）；⑤机制层「挑战者真质疑」核验需 LLM 预算另批。日历不变：11-30 ask10→12-01 结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

## §40 三项收敛第3项＝去重提速（2026-11-29 21:30 CST，用户「继续」＝推进第3项）——只读审计现存重复取数＋落地 D1 company_profile 去重（输入字节不变可证）＋D2/D3 量化提案待裁；不增并发/不改思考/不改 120s 确认与 600s TTL

- **结论**：用户「继续」推进第3项（去重提速）。按用户验收四条件（①同一事实版本和时点 ②保存的有效输入内容不变 ③候选集合与指令结果不变 ④API 次数/排队/整轮耗时确实下降）＋「只接受小补丁、复用已有缓存/批次、不增模型并发、不压缩思考、不改 120s 确认/600s TTL、快速派发已实现不重建」执行。本轮＝**只读审计＋落地唯一可证输入中性的 D1**（company_profile 按标的 memoize），**D2/D3 量化呈裁未实现**（涉事实版本共享语义，属行为邻近，须影子/另批）。零 LLM/零 DB 写/零订单/零 OpenD/零外网（探针全 transport 打桩）。
- **审计：现存重复取数三处（代码级＋真实数据双证）**：
  - **D1 company_profile 双取（确定·已修）**：`collect_all`（data_collector.py:1389）把 `company_profile` 与 `industry_peers` 作为两个并发任务提交（6 线程池），而 `collect_industry_peers`（:1264）内部第一步又调 `collect_company_profile(同标的)`（:1275）⇒ **每标的每轮 2 次 Finnhub `stock/profile2`**（同一静态公司元数据：行业/名称/交易所/股本，秒级间隔）。`market_scanner._collect_sector_data`（:617）亦对每个 scored 标的调一次 ⇒ 扫描+深析同标的最高 3 次。profile2 无缓存（与已有 `_MC_CACHE`/`_IP_CACHE` 不同）。
  - **D2 market_context 并发惊群（量化·提案未实现）**：`_MC_CACHE`（TTL 600s）的 `_MC_LOCK` 只护缓存读写**不护取数**⇒ 8 worker 同轮启动时首批集体 miss、各自取数。每次 MC 取数＝SPY 日K＋QQQ 日K＋SPY 快照＋QQQ 快照＋VIXY 快照＝**5 个 OpenD 子进程**。真实数据实证：11-25 35 标的 saved market_context **11 个不同变体**、11-27 32 标的 **9 个变体**，而 22min/18min 运行窗按 600s TTL 仅 ~2 个合法刷新窗 ⇒ ~7–9 次冗余取数/轮 ≈ **35–45 个冗余 OpenD 子进程/轮**。变体差异是**真实盘前报价＋snapshot_time**（如 AVGO 08:09:11 vs CAT 08:10:56 vs AMD 簇 08:22:39）⇒ 惊群不仅浪费，还**违背注释自述合同「market_context 对所有标的完全相同」**（不同标的看到不同事实版本）。
  - **D3 industry_peers 并发惊群（量化·提案未实现）**：`_IP_CACHE`（TTL 1800s）同款只护读写不护取数；同行业标的首批并发 miss 各自取 peers API＋≤8×(快照+6日K)。真实数据：Semiconductors 6 标的→2 变体、Retail 5→2、Financial Services/Media/Automobiles 各→2（部分为 30min TTL 合法刷新，部分为惊群，未逐笔拆分）。
- **D1 修法（小补丁·复用已有缓存纪律）**：`collect_company_profile` 按 bare symbol memoize＋**per-key 锁 single-flight**（持锁取数双检，同标的并发两调用收敛为 1；不同标的并行不串行）＋**仅成功入缓存**（失败不缓存保留重试，同 `_IP_CACHE` 纪律）＋浅拷贝返回（下游只读，同 `_MC_CACHE`）。TTL＝`DA_PROFILE_CACHE_TTL` 默认 600s（对齐 `_MC_CACHE_TTL`）；**TTL<=0 旁路回退旧双取**（回滚开关，cron fresh-import 无重启）。拆出 `_company_profile_fetch` 纯取数函数。**不新增字段/不改阈值/不改候选/不改并发度/不改 120s 确认与 600s TTL/不重建快速派发**。`.env.us` 未触（MC/IP/profile 三缓存均用默认 TTL，无显式行，一致）。
- **验收四条件逐条取证**：
  - **①同一事实版本和时点**：profile2 是静态公司元数据，同轮两调用秒级间隔＝同一事实版本；真实数据 67 对 company_profile/industry_peers **industry 一致 65/65**（both_ok 65，cp_err_ip_ok 0，cp_ok_ip_err 2 与 profile 去重无关）⇒ 两取历史上恒返回同行业，memoize 安全。
  - **②保存的有效输入内容不变（可证）**：打桩探针冻结 time＋确定性 per-symbol payload，`collect_all("US.TEST")` 全 payload **缓存态 vs 旁路态（TTL=0）逐字节一致＝True**（`/tmp/dedup_payload_{pre,post}.json`）。成功路径字节不变；失败语义保留（首败不缓存→次取重试）。**诚实边界**：若历史上两取之一恰失败（429），去重后共享成功值——真实数据 cp_err_ip_ok=0 无此例；此为任何去重的固有语义，已披露。
  - **③候选集合与指令结果不变**：D1 只减 HTTP 次数，不改任何 collected 字段值/结构（②已证字节不变）⇒ 喂给 deep_analyzer/llm_synth 的材料不变 ⇒ 候选与指令不变。MC/IP 惊群（D2/D3）未触。
  - **④API 次数确实下降（打桩计数）**：单标的 profile2 **2→1**；8 并发同标的 **16→8**；扫描→深析跨阶段 **3→1**（深析新增 2→0）。total_transport 单标的 30→29。真实每轮节省下界＝深析 N（11-25 N=35／11-27 N=32）次 profile2，上界含扫描复用≈2N；**扫描 scored 总数未落 checkpoint 未精确计量**（诚实：节省以深析 N 为确定下界）。
- **D2/D3 提案（呈裁未实现，行为邻近须影子/另批）**：D2＝`collect_market_context` 双检持 `_MC_LOCK` 取数（single-flight），恢复「所有标的同一 MC」合同＋省 ~35–45 子进程/轮；D3＝`_IP_CACHE` per-industry single-flight。**为何本轮不做**：二者改变「晚到标的看到哪个事实版本」（从各自惊群取数→共享首取缓存值），虽在既有 TTL 合同等价类内、且修复注释自述合同，但**非逐字节可证输入不变**（惊群本就不确定，补丁使其确定＝首取胜出），属行为邻近 ⇒ 按军规影子先行＋用户另批，不静默激活。精确补丁草图＋真实变体证据已备（本节量化），待裁后单独落地（建议 DA_MC_SINGLE_FLIGHT 默认 OFF 影子）。
- **测试与变异**：新契约 `tests/test_da_profile_dedup.py` **8 passed**（collect_all 单取／缓存vs旁路字节一致／TTL=0 旁路双取／失败不缓存重试／同标的并发 single-flight／跨标的独立／命中返回拷贝不污染／扫描→深析复用）。组合 6 DA 文件＋chain_contract_audit＋新文件＝**307 passed**（299＋8，当前生产 env capital ON＋challenger ON）。**变异**（还原 pre-patch 备份）→**6 红/2 绿**（红＝单取/字节一致/TTL旁路/single-flight/拷贝/扫描复用；2 绿＝失败重试/跨标的独立，本就不依赖缓存）→还原 **sha256 逐字一致**（`161e8217c984d701effed25b764da6ccecb540c205bd80de73773f63dda689dc`）→复跑 **8 绿**。py_compile OK。
- **诚实底线**：D1 是**输入中性性能修复**（字节不变可证），**非收益证据**，不声称收益提高；**不新增 11 月归因输入变量**（与 capital/challenger/canary 不同，D1 零输入变化）。D2/D3 未实现不声称其节省已落地。打桩探针 MC 惊群因 stub 过快未复现（mc_fetches 1–2），**MC 冗余以真实 saved 变体数（11/9）为准非 stub**；stub 仅证 D1 计数与字节不变。扫描 scored 规模未精确计量。机制层/经济层未跑。
- **未验证**：D1 首个自然生产 tick 未观察（周日休市，cron fresh-import 首窗 11-30）；全量 pytest 未跑（307 目标面为界）；D2/D3 未实现未验证；扫描→深析复用节省的扫描侧规模未计量；真实网络下 profile2 两取偶发失败率未计量（真实数据 cp_err_ip_ok=0）。
- **凭据**：skill 改 `data_collector.py`（仓外 `/root/.hermes/skills/deep-stock-analysis/scripts/`，备份 `data_collector.py.bak-20261129-dedup-profile`，改后 sha256 `161e8217…`）；新测试 `tests/test_da_profile_dedup.py`（8 例）；探针 `/tmp/dedup_probe_1129.py`＋`/tmp/dedup_{pre,post}.json`＋`/tmp/dedup_payload_{pre,post}.json`（rc0，全 transport 打桩零网络）；307 passed＋8 passed＋变异 6红/2绿；执行前 HEAD `3625cf6cd`；本落档 git diff＝新测试＋DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启（skill cron fresh-import 非服务代码）；`.env.us` 未触；他人 WIP 35 项未触碰未提交。
- **回滚**：`DA_PROFILE_CACHE_TTL=0`（env，cron fresh-import 无重启）⇒ 旁路缓存恢复旧双取；或还原 `data_collector.py.bak-20261129-dedup-profile`；测试＋.md `git revert` 本 commit 零生产回滚面。
- **下一步**：①11-30 22:30 CST 核 capital＋challenger 首自然 tick＋D1 去重首窗（profile2 单取，saved 材料字节不变）；②12-01 官方结算注明 capital＋challenger＋canary（D1 输入中性不加变量）；③用户裁 D2/D3（MC/IP single-flight，行为邻近影子先行另批）；④§27 srcstatus 激活另裁；⑤机制层 LLM 预算另批。日历不变：11-30 ask10→12-01 结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

## §41 D2/D3 共享取数惊群 single-flight 修复＋激活（2026-11-29 22:10 CST，用户裁「需要修复，避免重复浪费」）——MC 持锁取数＋IP per-industry key 锁；OFF 默认逐字节旧路径；17 契约·变异 17 红·组合 324 绿·真实取数体 OFF/ON 字节一致；行为邻近事实版本确定性修复（非逐字节不变量）已落档激活

- **结论**：用户批准修复 §40 呈裁的 D2/D3 惊群重复浪费。按「小补丁·复用已有缓存纪律·不增并发·不改思考·不改 120s 确认/600s TTL·失败重试保留」执行。本轮＝**落地 D2（market_context 全局单键持锁取数）＋D3（industry_peers per-industry key 锁 single-flight）＋激活两开关**。零 LLM/零 DB 写/零订单/零 OpenD/零外网（测试全 transport/取数体打桩）。**与 D1 的关键区别（诚实）**：D1 是输入字节中性（静态公司元数据 memoize）；D2/D3 改变「晚到标的看到哪个事实版本」（惊群不确定→首取确定），属**行为邻近**，虽在既有 TTL 合同等价类内且修复注释自述合同，但**非逐字节可证输入不变** ⇒ 是一个输入时点确定性变量，归因须注明。
- **病灶 recap（§40 审计，代码级＋真实数据双证，本轮复核一致）**：`_MC_LOCK`/`_IP_LOCK` 只护缓存读写**不护取数** ⇒ 8 worker 同轮首批集体 miss 各自取数。MC 每次＝SPY 日K＋QQQ 日K＋SPY 快照＋QQQ 快照＋VIXY 快照＝5 OpenD 子进程。真实复核：11-25 saved MC **11 变体**、11-27 **9 变体**（vs ~2 合法 TTL 窗）⇒ ~7–9 冗余取数/轮 ≈ 35–45 冗余子进程/轮，且违背 2026-08-14 注释「market_context 对所有标的完全相同」合同。IP 同款（同行业并发各自取 peers API＋≤8×(快照+6日K)）。
- **修法（小补丁·复用既有纪律）**：
  - **D2**：拆出 `_market_context_fetch()` 纯取数体（OFF/ON 共用，代码搬移不改语义）＋`_mc_cache_core_ok()`（核心 SPY/QQQ 至少一个成功才缓存，与原实现逐字一致）。`DA_MC_SINGLE_FLIGHT=1` ⇒ 持 `_MC_LOCK` 双检＋取数＋写缓存（全局单键，同轮并发收敛为 1）；内层取数线程只用 `_OPEND_SEM` 不取 `_MC_LOCK` ⇒ 无死锁；全失败不缓存 ⇒ 下一等待者持锁双检后重试（重试语义保留）。`=0`（默认）⇒ 逐字节旧路径（锁只护读写，惊群保留）。
  - **D3**：拆出 `_industry_peers_fetch(bare, industry)` 纯取数体（含真实 `_ip_done` 收尾/成功入缓存）＋`_IP_KEY_LOCKS`/`_ip_key_lock(ck)`（字典操作由 `_IP_LOCK` 护）。`DA_IP_SINGLE_FLIGHT=1` ⇒ per-industry key 锁 single-flight：同行业并发收敛为 1，**不同行业各持各 key 锁并行不串行**；锁序恒 key→`_IP_LOCK`（取/建 key 锁短暂持 `_IP_LOCK` 即放，`_ip_done` 写缓存只取 `_IP_LOCK`），无反向持锁 ⇒ 无死锁；失败不缓存 ⇒ 下一等待者重试。`=0`（默认）⇒ 逐字节旧路径。
  - **不变量**：TTL（MC 600s/IP 1800s）/成功入缓存/失败重试/浅拷贝返回纪律两态完全一致；不新增字段/不改阈值/不改候选/不改并发度/不改 120s 确认与 600s TTL/不重建快速派发。开关走 `config._read_env`（os.environ>.env.us），与 §38/§39 同源；cron fresh-import 无重启。
- **验收取证（四条件适配·诚实区分 D1）**：
  - **①同一事实版本时点**：single-flight 使同轮所有标的共享**首取**缓存值（TTL 窗内同一事实版本），恢复「所有标的同一 MC」合同；IP 同行业共享首取。
  - **②保存输入内容**：**同事实版本下可证字节不变**——确定性取数体打桩，MC/IP 的 OFF vs ON 全 payload 逐字节一致（`test_mc_off_on_byte_identical_same_fact`/`test_ip_off_on_byte_identical_same_fact`）；**真实取数体完整性**——只打桩 transport（futu kline/OpenD 快照）走真实 `_get_index_kline`/`_get_vix`/`classify_market_trend`，OFF vs ON 字节一致（`test_real_mc_fetch_body_off_on_identical`）⇒ 代码搬移未改取数语义。**诚实边界**：真实惊群下晚到标的的事实版本从「各自取数时刻」变为「首取时刻」（TTL 等价类内，非逐字节不变量）——这是本修复的**目的**（消除不确定冗余＋恢复合同），不是副作用掩盖。
  - **③候选集合与指令结果**：同事实版本字节不变 ⇒ 候选/指令不变；跨事实版本（TTL 刷新窗）本就允许更新，single-flight 不改变 TTL 语义只消除窗内冗余。
  - **④API 次数下降（打桩计数）**：MC 8 并发 **8→1**（OFF 惊群 8 次/ON 1 次）；TTL 过期刷新 8 并发 **8→1**；IP 同行业 6 并发 **6→1**；不同行业各 1 且并行在飞（max_inflight≥2，未全局串行化）。真实每轮节省：MC ~7–9 次取数×5 子进程≈35–45 子进程/轮（§40 量化，本轮复核变体 11/9 一致）；IP 同行业冗余消除（§40 Semiconductors 6→2 变体等）。
- **测试与变异**：新契约 `tests/test_da_herd_single_flight.py` **17 passed**（开关 bool/默认 OFF 隔离 fresh-import/env ON；MC OFF 惊群保留 8 次 8 变体/ON single-flight 1 次 1 变体合同恢复/TTL 过期单刷新/全失败不缓存重试/部分成功入缓存/同事实字节一致/命中顶层拷贝；IP OFF 惊群 6/ON 同行业 1/不同行业并行/失败重试/拷贝/字节一致；真实取数体 OFF/ON 字节一致）。**隔离**：默认 OFF 测试用空 env 文件 config 副本（§39 模式），与生产 .env.us 解耦。**拷贝语义诚实**：既有纪律是「浅拷贝＋下游只读」，嵌套 dict 共享是原设计（非本批引入），测试只验顶层隔离，不主张深拷贝。**变异**：还原 pre-patch 备份（data_collector＋config）→ **17/17 全红**（测试绑定新代码：config 无开关属性＋dc 无拆出函数）→ 重打补丁 **sha256 与记录逐字一致**（dc `7e8bd559…`/config `29828df5…`）→ 复跑 **17 绿**。组合 8 DA 文件＝**324 passed**（307＋17，OFF 态与 ON 态各跑一次均 324）。py_compile OK。
- **激活**：`.env.us` 259→266 纯追加（备份 `/tmp/env_us_pre_herd_1129.bak`）。OFF 三处核验（config import False/.env.us 0 行/进程 383386 environ 0 键）→ 追加 `DA_MC_SINGLE_FLIGHT=1`＋`DA_IP_SINGLE_FLIGHT=1` → config import 两 True。基线 canary 等 4 开关＋capital §38＋challenger §39 非本批变量未触。首暴露窗 **11-30 周一**（cron fresh-import 无重启，MainPID 383386 不变）。
- **诚实底线**：D2/D3 是**去重＋合同恢复＋事实版本确定性修复**，**非收益证据**，不声称收益提高。**与 D1 不同，本批是输入时点确定性变量**（晚到标的共享首取事实版本）⇒ 11-30 tick 归因须注明 capital＋challenger＋herd 确定性＋canary（§42 srcstatus 激活后再加）。真实节省以 §40 量化＋本轮变体复核为准；打桩计数证机制，真实网络下冗余消除规模未逐轮计量。机制层/经济层未跑。
- **未验证**：首自然生产 tick 未观察（周日休市，首窗 11-30）；全量 pytest 未跑（324 目标面为界）；真实网络下 MC/IP 冗余消除的逐轮子进程节省未计量（以 §40 变体证据＋打桩计数为据）；IP 不同行业并行度在真实 OpenD  semaphore(4) 下的实际排队未计量。
- **凭据**：skill 改 `data_collector.py`＋`config.py`（仓外，备份 `.bak-20261129-herd`，改后 sha256 dc `7e8bd559afe04468c60ceeffbf3f935d08bfc989b48cf4794b16713f4c6149c3`/config `29828df5813564b12a41c412b8d66ffb7324e6e0ce094a35704a5ebd3913d2fb`，patched 副本 `/tmp/herd_patched_{data_collector,config}.py`）；新测试 `tests/test_da_herd_single_flight.py` 17 例；激活 `.env.us` 259→266（备份 sha 见 /tmp）；324 passed×2（OFF/ON）＋变异 17 红→sha 一致→17 绿；真实变体复核 11-25 MC 11/11-27 MC 9；执行前 HEAD `910525050`；本落档 git diff＝新测试＋DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启；他人 WIP 35 项未触碰。
- **回滚**：删 `.env.us` 两行（或置 0）⇒ 旧惊群路径，cron fresh-import 无重启；或还原 `.bak-20261129-herd`；测试＋.md `git revert` 本 commit 零生产回滚面。
- **下一步**：①11-30 22:30 CST 核 capital＋challenger＋herd 确定性首自然 tick（MC 同轮单一变体·IP 同行业单一变体·saved 材料同事实版本）；②§42 srcstatus 全量激活（用户同批授权，独立变量）；③12-01 官方结算注明 capital＋challenger＋herd＋srcstatus＋canary；④机制层 LLM 预算另批。日历不变：11-30 ask10→12-01 结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

## §42 来源状态全量激活 DA_SOURCE_STATUS_FULL（2026-11-29 22:30 CST，用户裁「全量激活」）——RFC-218 §27 呈现层正确性单变量激活＋两处测试隔离修复（srcstatus fresh-import＋shortk/earnings 正交钉死）；67 份真实 checkpoint 隔离/OFF==备份/挑战者对称全 67/67；诚实边际增量小（capital 已 ON⇒RENDER_DROPPED=0，dict 披露 2/67）

- **结论**：用户「全量激活」⇒ 激活 `DA_SOURCE_STATUS_FULL=1`（RFC-218 §27，呈现层正确性，独立单变量）。ON 扩面「## 数据源状态」至 dict 型源 FAILED/EMPTY＋渲染丢弃 RENDER_DROPPED 具名披露，资金丢弃判定复用 `_render_capital_section` 同源门，计算/采集/19 维审计分类不动。零 LLM/零 DB 写/零订单/零 OpenD/零外网（探针只读渲染真实冻结 checkpoint）。
- **OFF 三处核验→激活**：config import False／`.env.us` 0 行／进程 383386 environ 0 键 → 备份 `/tmp/env_us_pre_srcstatus_1129.bak` → `.env.us` 266→272 纯追加 `DA_SOURCE_STATUS_FULL=1` → config import True。基线 canary 4＋capital §38＋challenger §39＋herd §41 非本批变量未触。首暴露窗 11-30（cron fresh-import 无重启，MainPID 383386 不变）。
- **激活取证（67 份真实 checkpoint，11-25/11-27，探针 `/tmp/srcstatus_full_probe_1129.py`）**：
  - **隔离 67/67**：ON 去「## 数据源状态」段 == OFF 去该段（其余段落含覆盖统计/质量审计逐字节不动）。
  - **OFF==改前备份 67/67**：`llm_synth.py.bak-20261127-rfc218-srcstatus` 逐字节一致。
  - **挑战者对称 67/67**：生产 challenger ON 下，挑战者视图源状态段 == 分析师 ON 段（§39 白名单放行＋§42 扩面内容全对称）。
  - **诚实边际增量（关键）**：`off_has=10/on_has=10/gained=0`（无新增段，10 段旧四 list 源笔记已在）；`dict_note_on=2/67`（仅 US.BRZD/US.BRZL 两稀疏新标的：分析师评级 FAILED×2＋行业对比 FAILED×2，共 4 条）；`render_dropped_on=0`（**capital §38 已 ON ⇒ 资金正式块恢复渲染 ⇒ RENDER_DROPPED 病灶已解**，§27 核心病灶「资金丢弃不可见」已被 §38 先行解决）；EMPTY=0。⇒ **当前冻结 cohort 上 srcstatus 全量的边际输入增量小（2/67）**，完整价值在稀疏/失败源场景（未来新标的/源故障时披露 FAILED≠无数据）。激活后生产确认：挑战者见 2 处 dict FAILED 披露，对称 67/67。
- **两处测试隔离修复（必要·非掩盖回归）**：
  - **① srcstatus `test_flag_default_off_fresh_import`**：原 fresh-import 读硬编码 `.env.us`，激活后假失败 → 改空 env 文件 config 副本验真实默认 OFF（§38/§39 同款隔离模式）。
  - **② shortk/earnings 正交污染（47 例假失败）**：激活 srcstatus ON 后组合面 47 红（earnings 32＋shortk 15）。根因：两模块字节对比基线为 **pre-srcstatus 备份（grep srcstatus 代码=0）**，而其 `_render`/直接渲染未钉死 `DA_SOURCE_STATUS_FULL` ⇒ live ON 渲染增 dict 源状态行 ⇒ 与无 srcstatus 的 bak 比较假失败。**修法**：两模块各加 autouse 夹具 `_pin_srcstatus_off`（每测试钉死正交开关 OFF＋restore＋skill 不可用守卫）。**这是标准正交隔离，非掩盖回归**：srcstatus 生产增量由 `test_da_srcstatus_full.py`＋67 份真实 checkpoint 探针专验（隔离 67/67），短K/财报三态自身行为由其本模块测试验（钉死 srcstatus 后 324 全绿）。与 §39 挑战者激活需修挑战者测试隔离同理。
- **测试**：srcstatus 68 passed（隔离修复后）；组合 8 DA 文件 **324 passed**（全 ON 态：capital＋challenger＋herd＋srcstatus；修复前 47 红→修复后 324 绿）。shortk/earnings 钉死夹具覆盖 `_render` 与直接 `_format_data_for_prompt` 全路径。
- **诚实底线**：呈现层正确性修复**非收益证据**，不声称收益提高。**本批是第 4 输入变量**（capital/challenger/herd/srcstatus）＋canary ⇒ 11-30 tick 与 12-01 官方结算归因须注明四变量叠加（herd 为时点确定性、srcstatus 为呈现扩面，边际增量均已量化披露）。当前 cohort srcstatus 边际增量小（2/67）如实报告，不夸大为「完整价值已兑现」。机制层（挑战者是否真据源失败反证）/经济层未跑，需 LLM 预算另批。
- **未验证**：首自然生产 tick 未观察（周日休市首窗 11-30）；全量 pytest 未跑（324 目标面为界）；机制层/经济层未跑；srcstatus 在源故障/稀疏标的场景的完整披露价值未在真实失败 cohort 上验证（当前仅 2 稀疏新标的例）。
- **凭据**：激活 `.env.us` 266→272（备份 `/tmp/env_us_pre_srcstatus_1129.bak`）；探针 `/tmp/srcstatus_full_probe_1129.py`（rc0，隔离 67/67＋OFF==bak 67/67＋挑战者对称 67/67＋dict 2/67＋RENDER_DROPPED 0）＋激活后生产确认（对称 67/67，dict 挑战者可见 2）；测试改 `tests/test_da_srcstatus_full.py`（fresh-import 隔离）＋`tests/test_da_shortk_na.py`/`tests/test_da_earnings_tristate.py`（autouse 正交钉死）；324 passed（全 ON）；执行前 HEAD `cd63c8ac0`；本落档 git diff＝3 测试＋DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启；他人 WIP 35 项未触碰。
- **回滚**：删 `.env.us` 的 `DA_SOURCE_STATUS_FULL=1` 行（或置 0）⇒ 旧四源渲染，cron fresh-import 无重启；测试隔离修复 git revert 本 commit（3 测试＋.md）零生产回滚面（隔离夹具只影响测试态，不改生产）。
- **下一步**：①11-30 22:30 CST 核 capital＋challenger＋herd＋srcstatus 四变量首自然 tick（`data/da_checkpoint/2026-11-30/`：MC 同轮单变体·源状态段含 dict 披露·挑战者对称）；②12-01 官方结算注明四变量＋canary；③机制层「挑战者真据源失败反证」核验需 LLM 预算另批；④§26 财报三态/§24 短K N/A 仍 OFF（用户未授权，不捆绑）。日历不变：11-30 ask10→12-01 结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT。

- **§42 补记（探针状态无关化＋激活后全量复跑，2026-11-29 21:25 CST）**：提交后按落档「可复跑」复核，发现 `/tmp/srcstatus_full_probe_1129.py` 前置断言「激活前须 OFF」⇒ 激活后复跑在前置断言假失败（与「可复跑」声明矛盾）。根因仅为前置状态耦合：对照逻辑 `render(col,flag)` 本就进程内钉死 `C.DA_SOURCE_STATUS_FULL`，OFF 臂走与生产 OFF 完全相同门路径。修复＝该断言改 bool 校验＋打印生产当前态，对照语义逐字节不变；只读探针零生产影响。**激活后复跑 rc0 ALL PASS**：隔离 67/67＋OFF==bak 67/67＋挑战者对称 67/67，stats 与激活前逐项一致（n67·off_has10·on_has10·gained0·dict2·RENDER_DROPPED0·challenger_sees_dict2）⇒「可复跑」声明成立，并构成激活后全量探针复证（强于此前部分确认）。仪器修复非行为变更、非新变量，§42 激活结论与边际披露不变。
- **补记凭据/验证**：执行前 HEAD `1f98a2eae`（§42 已推送，HEAD=main=origin/main 已核）；组合 324 绿提交前复跑确认（23.10s）；探针改后激活态复跑 rc0（stats 全 67/67＋ALL PASS）；可复跑命令不变 `PYTHONPATH=. ./venv/bin/python /tmp/srcstatus_full_probe_1129.py`（激活前后均可）。本补记 git diff＝DEB 纯追加＋handoff prepend，删除 0；MainPID 383386 无重启；他人 WIP 35 项未触碰。回滚＝探针为 /tmp 只读仪器无生产回滚面；本补记 .md＋handoff `git revert` 即可。

## §43 三项收敛 scoping 定稿＋机制层回放预注册（2026-11-29 21:50 CST，用户「按照建议执行」）——零成本只读 scoping：capital 67/67 语义级事实修正（最佳回放靶）、earnings 65/67 健康空、shortk 假零 0/67、srcstatus 生产增量 2/67；纠正继承摘要两处误述（usage 实测存在 67/67＋延迟中位 217s）；预算升级为实测 token 口径（pilot≈$6-7，建议帽≤$10）；D1 capital 机制层回放预注册（record-only，预算门非日历门，待用户确认预算）；earnings/shortk 排队 12-01 后单变量；A3 搁置

- **结论**：用户「按照建议执行」批准三项收敛建议。本轮＝**零成本 scoping 定稿＋预注册＋排队**，不激活开关／不付费 LLM／不 DB 写／不订单／不 OpenD／不外网／不重启。scoping 探针 `/tmp/scope_probe_1129.py` 复跑 rc0（只读渲染 67 份真实冻结 checkpoint）。**继承摘要两处误述经实测纠正**（见下）。机制层回放靶锁定 **capital 优先**（已生产激活、eff 67/67、离线冻结 checkpoint ⇒ **预算门非日历门**）；earnings/shortk 激活排队 12-01 结算后（日历门、单变量）；A3 搁置（历史分歧=0）。**唯一剩余决策＝用户确认回放预算金额**（建议 pilot 帽≤$10）。
- **scoping 数字（67 份真实冻结 checkpoint，11-25/11-27，探针复跑 rc0）**：
  - **capital**：eff（ON!=OFF）**67/67**。**语义级事实修正**（非仅「恢复被丢段」）：OFF `## 资金面 (分时)`＋`最新主力流入: N/A`＋超大单/大单**毛流入** → ON `## 资金面`＋`主力净流入: 真实值（如 0.61亿）`＋超大单/大单**净额**。字符增量 median 3／max 69（**字符增量小≠事实增量小**——N/A→真值、毛→净是实质事实差异，AMD/AMZN/ARM 三例逐行核实）。**最佳机制回放靶**：67 份全收到不同事实，且已生产激活（§38）。
  - **earnings**：eff **65/67**；段存在 OFF 2→ON 67；**健康空 65/67（~97%）**（`_quality=ok` ∧ 无 next_earnings ⇒「无即将财报」非「缺数据」，RFC-218 §26.1 确认）。真病灶修复，但激活日历门 12-01 后。
  - **shortk**：eff **65/67** 但**假零病灶（OFF "MA60: 0.00"）＝0/67**（当前 cohort 全大盘满 K 线）。eff 65/67 仅 2 条信息行（"K线覆盖: 60/60根close>0…"＋"⚠️ N/A=样本不足…"）；n_bars=60 时表头不变。**核心 N/A-vs-假零价值在当前 cohort≈0**，未来稀疏/新标的才兑现 ⇒ 低优先，排 earnings 后。
  - **srcstatus**：隔离探针 eff=67/67 是**伪影**（base 臂 capital OFF ⇒ RENDER_DROPPED 笔记出现）。**生产相关增量＝2/67**（capital ON ⇒ RENDER_DROPPED=0，仅 BRZD/BRZL dict FAILED×4，§42 探针确认）。报 2/67 非 67。
  - **user_prompt 字符**：min 17500／median 33034／mean 33412／max 44436。
- **继承摘要两处误述纠正（诚实·实测优先于断言）**：
  - **❌「analysis json 无 token usage」→ ✅ `_llm_output._usage` 存在 67/67**（model qwen4-max 67/67）：prompt_tokens median 22234／mean 22790／max 31192；completion_tokens median 22533／mean 22989／max 34232；reasoning_tokens median 16573／max 27957；cached_tokens median 6138／max 6292。**预算估算从「猜输出 8k-30k」升级为实测 token 口径。**（亦镜像于 `_ftseek/signal_score/metadata/llm_raw/_usage`。）
  - **❌「延迟 ~380-500s/call」（代码注释 llm_synth.py:2639）→ ✅ 实测 `_llm_latency_ms` median 217s／max 340s（n=67）**。注释值保留为保守上界；时间预算用实测。
  - **challenger usage 未落档**（`_debate` 无 `_usage`；`challenger_primary_raw_len` 仅 n=2：2181-2770 字符）⇒ challenger 输出按 max_tokens 2000 帽估、输入≤分析师（子集视图）。
- **预算估算（实测 token×代理价，假设显式，非伪精确）**：
  - **qwen4-max 价不在仓** ⇒ 代理＝qwen3.7-max `qwen` 实体 cost_in 0.001191／cost_out 0.003574 USD/1k（**不确定**；qwen4-max 新旗舰可能不同；pilot 实测真实计费）。deepseek-v41-flash 0.000149/0.000596。FX 6.7156（2026-09-14）。
  - **分析师/call ≈ $0.102（cached-free 下界）–$0.109（cached-full-price 上界）**：mean pt 22790×0.001191/1k ＋ mean ct 22989×0.003574/1k；cached ~6026 或有折扣（DashScope 缓存价不在仓 ⇒ 区间括）。
  - **挑战者 ≤$0.005/call**（输入≤分析师 pt×0.000149/1k ＋ 输出≤2000×0.000596/1k）。
  - **Pilot** n=10×2 臂×k=3＝**60 分析师＋60 挑战者 ≈ $6.1–6.6＋≤$0.3 → ~$6.5–7**；**建议帽≤$10**。Pilot 目的＝仪器校准（真实 qwen4-max 价＋输出 token）＋temp0 随机性基线＋harness  sanity，**非效应裁决**。
  - **Full capital** n=67×2 臂：**k=1（若 temp0 确定）＝134 calls ≈ $13.7–14.7**；**k=3＝402 calls ≈ $41–44**。k 由 pilot 基线定。
  - **时间（实测 median 217s／max 340s）**：pilot 串行 3.6h（median）–5.7h（max）；≤6 路并行 ~36–57min。Full k1 串行 8.1h／k3 24.2h（median），k3 max 38h。**并发≤6，避开生产 DA 窗（11-30 周一 22:30 CST ask10＋自然 tick）**；离线 record-only 用同一 DASHSCOPE_API_KEY ⇒ 限流竞争风险披露。
  - `DA_PROMPT_CACHE=1` 默认 ⇒ 重复输入缓存折扣（实测 cached ~6k/call）。`.env.us` 无 DA temp/thinking/model 覆盖（核实：LLM_MODEL=qwen4-max 默认、DA_THINKING_ENABLED=1、DA_THINKING_BUDGET=0→uncapped 131072、DA_LLM_TEMPERATURE=0.0、DA_ANALYST_TIMEOUT=900）。
- **D1 机制层回放预注册（capital，record-only，待预算批准；RFC-218 §10.4 机制层＋§12.1 付费 LLM 不自动授权）**：
  - **问题**：恢复正确资金事实是否改变模型判断超过其自身随机性？**买知识非买收益。**
  - **臂**：OFF vs ON，**仅 `DA_CAPITAL_CODE_FIX` 不同**；其余 DA 开关两臂均钉 OFF（历史时代配置，匹配冻结 checkpoint 出处＋已录 usage；herd 对冻结 collected 无关；challenger/srcstatus OFF ⇒ 干净单变量隔离）。同冻结 raw collected／model qwen4-max／temp0／uncapped thinking／timeout 900／候选母池。**另问「当前生产配置反事实」（challenger ON＋srcstatus ON，OFF 臂显 RENDER_DROPPED）是独立后续问题，不捆绑。**
  - **随机性基线**：每臂每标的 k=3 重复 @temp0（§10.4：采样参数不能代替随机性基线；temp0≠保证确定——MoE 路由/batch 效应）。同臂翻转率＝基线。
  - **Pilot 样本（预注册·系统抽样 step-7 over sorted (day,symbol)，不挑样）**：11-25 AMD/CAT/GS/MU/SNDK ＋ 11-27 AMD/BRZL/GS/NVDA/TSM（n=10；BRZL＝稀疏例含入）。60 分析师＋60 挑战者。
  - **主指标（full n=67）**：每臂多数票方向（基线>0 用 k=3，确定用 k=1），**配对 OFF/ON 方向 McNemar 精确检验 p<0.05 预注册**。确定基线（b=0）下需≥6 个单向不一致对/67 才显著；1–5 翻转＝方向性信号低于显著 ⇒ 报「suggestive, underpowered for significance」非「proven」。次指标：score delta 分布、rating band 变化、挑战者方向/同意变化。
  - **经济层本 cohort 不可裁**：n=67<120 ∧ 2 ET 日<20（§10.4 样本门）⇒ **经济 UNDERPOWERED**；机制回放买知识非收益。前向经济证据在激活后生产累积（11-30 起），12-01 结算＋周度批量按 §10.4 裁。
  - **Record-only**：零 live/DB/订单/生产写；开关进程内按臂钉死（探针模式），**不改 `.env.us`、不改生产 skill 代码**；结果→`/tmp/da-mechanism-replay-capital-<stamp>/`（每 call usage/model_reported/latency/direction/score＋臂＋重复），跑后关键数字＋文件 hash 转录 DEB §44。
  - **身份门**：每分析师 call 核 `_model_reported==qwen4-max`（挑战者==deepseek-v4.1-flash 或声明 fallback）；fallback/不符⇒中止该臂（§10.4 身份不完整停）。
  - **停止条件**：预算帽（pilot≤$10）／身份不符／混入第二变量／效应低于 MDE⇒不可分辨／既有风险闸。**不为补样加仓或增频**（§10.4）。
  - **Runner**：现有 `/tmp/da-replay-independent-runner-20261121.py` 是 prompt 重建（llm_calls:0，非付费）⇒ 可复用建 prompt；**付费机制回放需新建 actual-LLM runner**（沙箱 skill 副本＋审计钩子禁网络/子进程/非 temp 写/.env，同隔离模式；唯 LLM call 本身真网络）。预算批准后建。
- **earnings/shortk 排队激活预注册（12-01 结算后，日历门，单变量）**：
  - **earnings（变量 5）**：12-01 官方结算后单变量激活 `DA_EARNINGS_TRISTATE=1`；影子先行＋结算注明 §10.4 A/B；OFF 三处核验→`.env.us` 纯追加→config True；324 绿＋模块测试；DEB 落档；cron fresh-import 无重启。健康空 65/67 披露为「无即将财报」非缺失。
  - **shortk（变量 6）**：排 earnings 后；核心假零病灶 0/67 当前 cohort ⇒ 仅当稀疏/新标的出现或用户指示才激活；eff 65/67 仅信息行，现不激活以免稀释归因。同激活纪律。
  - **两者本轮均未授权激活**（用户「按照建议执行」＝scoping/准备/排队非激活；一次一变量＋12-01 结算需干净归因窗）。
- **A3 搁置**：独立性判据分歧（merge `_self_debate` vs gate/adapter `_fallback`）历史可执行样本分歧格＝0（§10/§32）；需仓外 skill owner 授权；用户「影响小优先级低」⇒ 搁置本轮不动。
- **诚实底线**：**以上均非盈利证据。** 机制回放买知识（恢复的事实是否改变判断）非收益；预算为代理价（qwen4-max 真实价 pilot 前未知）；capital/earnings/shortk/srcstatus 是正确性修复，正确性≠盈利。**唯一剩余决策＝用户确认回放预算金额**（建议 pilot 帽≤$10）。本轮不激活、不付费、不重启。
- **未验证**：机制回放未跑（预算门）；earnings/shortk 未激活（日历门）；qwen4-max 真实价未知（代理）；temp0 确定性未测（pilot 测）；challenger usage 未落档（按帽估）；全量 pytest 未跑（324 目标面）；4 激活变量首自然生产 tick 未观察（周日休市首窗 11-30）。
- **凭据**：探针 `/tmp/scope_probe_1129.py` 复跑 rc0（n67·capital eff67/67·earnings eff65/67 健康空 65/67·shortk 假零 0/67·srcstatus 隔离 67/67 伪影·prompt 字符 17500/33034/33412/44436）；usage 实测 67/67（`_llm_output._usage`，qwen4-max，pt/ct/rt/cached/latency 统计见上）；capital 语义差核实（AMD/AMZN/ARM：N/A→净流入、毛→净）；价目 `config/unified_config.yaml` qwen 实体 0.001191/0.003574＋deepseek-v41-flash 0.000149/0.000596＋FX 6.7156；skill config LLM_MODEL=qwen4-max／CHALLENGER_MODEL=deepseek-v4.1-flash／fallbacks kimi-k2.6＋glm-5.2／DA_THINKING_ENABLED=1／DA_THINKING_BUDGET=0→131072／temp0.0／timeout900／DA_PROMPT_CACHE=1；`.env.us` 272 行无 DA 覆盖；pilot 系统抽样 step-7 索引 [0,7,14,21,28,35,42,49,56,63]；324 passed（21.29s）提交前；执行前 HEAD `353960cc3`（HEAD=main=origin/main 已核）；本落档 git diff＝DEB 纯追加＋handoff prepend 删除 0；MainPID 383386 无重启；WIP 35 项未触碰。
- **回滚**：本轮＝只读 scoping＋.md 落档零生产变更 ⇒ `git revert` 本 commit（DEB＋handoff）即可；无开关/代码/env 回滚面。未来回放＝record-only /tmp 零生产回滚面；结果归档 DEB。
- **下一步**：①**用户确认机制回放预算**（建议 pilot 帽≤$10）⇒ 建付费 runner＋跑 capital pilot（60 分析师＋60 挑战者，record-only）⇒ 实测真实价/输出/temp0 确定性⇒ DEB §44 结果＋full 预算决策；②11-30 周一 22:30 CST 核 capital＋challenger＋herd＋srcstatus 四变量首自然 tick＋D1 去重首窗；③12-01 周二 09:10-09:30 官方结算注明四变量＋canary（KR1 预览 n147 −30.6555bps NOT_MET；KR2 21.7687% MET；KR4 66=32/21/3/10）；④12-01 后 earnings 单变量激活（变量 5）、shortk 排队（变量 6）；⑤A3 搁置。日历不变：11-30 ask10→12-01 结算→12-02 RFC-213＋thesis→12-05 周检→12-15 MOM→12-21 §6 MAT vs EXT（用户选 EXT 复活；MAT-ETF-SIM-V1 parked：数据 BLOCKED EFA/TLT/GLD、envelope $668 vs $10000、NO_TRADE 冲突）。

## 独立复查修复批（2026-11-29 23:30 CST，用户「复查…有把握且合理可以直接做优化修复」）——DA 故障路径/回滚、测试顺序依赖与 Obsidian/复盘正确性修复；972 绿＋重启冒烟 7/7；既有 2 棘轮红灯不掩盖

- **范围与方法**：仓内 `main...HEAD` 已为空，故实审仓外生产 skill `config.py`/`data_collector.py`/prompt 渲染及当前未提交 Obsidian 产物的生成器。每项先以真实数据或打桩探针复现，再补失败契约后修复；零付费 LLM、零订单，付费 pilot/既有 Obsidian WIP 未触碰。本批由当前提交入库，未 push。
- **DA 修复 ①（回滚真实可达）**：D1 原 `_PROFILE_CACHE_TTL=float(os.environ...)`，不读 `.env.us`，使 §40 的文件-only `DA_PROFILE_CACHE_TTL=0` 回滚无效。现由 skill `config.py` 以既有 `_read_env`（进程环境＞`.env.us`＞默认 600 秒）读取，collector 复用该值。新增 `test_profile_ttl_zero_in_env_file_is_loaded`：修前 AttributeError/红，修后绿；生产 fresh-import 600.0==600.0，其余已激活开关未变。
- **DA 修复 ②（single-flight 故障放大）**：原 MC/IP 持锁取数在全失败时让每个同批等待者依次重取；实测 8 并发 MC＝8 次/0.404s，IP 6 并发＝6 次。按现有 MC 单次约 30s 超时形态，尾端可放大约 240s。改为 `Future` 只共享**当前在飞调用**：同批共享成功或失败；完成即摘除，失败不进 TTL 缓存，稍后独立调用仍重试；成功缓存、TTL、OFF 旧路径、跨行业并行不变。新增 MC/IP 并发失败＋后续重试 2 例，修前分别 8!=1/6!=1，修后绿。真实网络故障节省未实测（打桩为界）。
- **测试隔离根治**：完整 39 个 DA 测试文件首次扩展为 **774 passed/115 failed**；对照证实 citation replay 导入器重复导入 `llm_synth` 却恢复旧顶层 `config`，使后续夹具钉错对象。现已有技能模块直接复用；相关测试 `C=L.config`，备份 loader 在 `patch.dict(sys.modules, {"config": C})` 下导入并共用对象；profile 夹具 teardown 清缓存。反向顺序 79 绿＋199 绿，完整 DA **890 passed**。这是测试仪器修复，非生产输入变量。
- **Obsidian/复盘正确性修复（只影响展示与复盘 MTM 分类，不改交易闸）**：
  - `symbol_memory` 为 `UNIQUE(symbol,direction)`，旧代码无 ORDER BY 取首行；改 `SUM(total_trades)/SUM(wins)` 聚合全部方向。真实只读探针：CAT 19/0.74、AVGO 36/0.78、MU 28/0.61、TSM 27/0.63（不再把 SHORT 战绩贴到 BUY 页）。
  - `_regular_close_et` 复用 `get_us_close_minutes_et`，renderer 同步动态标签；`_exact_daily_closes` 日期比较归一为前 10 字符。新增 13:00 边界＋`2026-11-27 00:00:00` 日 K 契约；真实 SPY 读 close 728.32，真实 11-27 只读重建为 `13:00 ET`/MTM 13:00。
  - 盘前 targets/restricted 点号转下划线；盘后数字 trade_records 主键不再伪造成不可解析的交易页 wikilink，改明码 `台账 #id`；总交易行明示「今日触达/当前过夜持仓」。
  - `N/A/unknown` 等占位行业不再互相配对（BRZL→ZCSH 错链类型）；标的数据质量优先展示 `effective_ok/effective_coverage_pct` 并具名 `source_failed`，原始返回数并列，不再把 sentiment FAILED 展示成 100% 有效。
- **验证**：新 Obsidian/复盘＋相关既有契约 **49 passed**；最终 DA＋Obsidian＋review＋timezone 合并 **972 passed**（日志 `/tmp/final_review_regressions_1129.log`）；`py_compile` 5 个生产脚本＋本批 scoped `diff --check` 全过。全棘轮家族 **39 passed/2 failed**：except:pass 897→901、pipeline.py 3700→3793；pristine HEAD worktree 同两项同数复现（`/tmp/pristine_ratchet_1129.log`），属既有红灯，未抬基线/未删守卫。
- **部署**：重启前 4 仓 BA/BABA/GS/META 与 app 差异逐项核对；23:24 CST `systemctl restart ftseek-us`，启动冒烟 **7/7 PASS**，MainPID 423257，4 仓 entry_time/方向逐字不变。仓外 skill 由 cron fresh-import 生效，无额外重启。
- **诚实边界/遗留**：未跑全仓全量 pytest（972 目标面）；11-30 DA 自然 tick、真实网络 outage 尚未观察；历史/当前已生成 Obsidian artifact 未回写，待后续自然生成或另批重建。未仓促处理：playbook_signal_context 上游停写、symbol 日期服务器本地时区、长文截断/None 文案、空判据待裁决展示及 close_gap None 既有日志。测试框架另报告 5 次**已登记存量**生产库写入（capital_state/history/sqlite_master），非本批新增，不宣称测试零 DB 写。
- **回滚**：仓外恢复 `config.py.bak-20261129-independent-review` 与 `data_collector.py.bak-20261129-independent-review` 即回本批前形态（备份 sha256 分别 `29828df5…`/`7e8bd559…`）；仓内本批起始下列 app/tests 均干净，可按文件清单恢复 HEAD，app 回滚后须再重启＋冒烟。不要动 `.env.us` 其他激活变量或付费 replay 产物。
- **下一步**：①11-30 自然窗核 MC/IP 去重、profile 文件回滚语义与四输入变量；②既有两棘轮及剩余展示项另批，不为修绿抬基线；③paid pilot 仍由原 runner/产物续跑与分析，本批不重建不重复付费；④若需历史 Obsidian 页面纠正，另做可审 regeneration 批。

## 2026-11-30 四输入变量首个自然生产 tick 核验（只读运行核查，21:00–21:47 CST）

- **主链结论**：ET-pinned job `9694df7b6024` 于 21:00:10 认领、08:00:34 ET 进入 carrier，21:33:37 CST `completed` 且 `delivered`；交易日/07:55–08:15 ET 窗通过，单实例锁正常。漏斗 **110 raw→53 评分候选→31 深析→14 bridge→14 DB**；终态 `batch_observation.state=complete`，`selected=analysed=31`、`publishable=14`，missing/unexpected/gate_unknown/unreadable 均为空。31 重活完成、0 缓存复用、0 重活失败；Traceback/ERROR/LLM失败/Gate失败/DB失败/Bridge失败/timeout 均为 0。
- **输入合理性与 capital**：watchlist 44 只，pullback 21:02:12 刷新 44/44；31/31 raw 为 `da_raw_inputs/v2`、`session=premarket`、盘前有效价非空且时间为当日。31/31 prompt 已补写；capital 八字段全部有效、`code` 均为 ticker（非旧成功码 0），31/31 出现行首正式 `## 资金面`，含主力净流入/超大单净/大单净/主力占比，且无 `资金分布: RENDER_DROPPED`。这是旧 code 误判修复的强自然样本正证据，但不是收益证据。
- **srcstatus / challenger**：SKHU 的 dict 型 `analyst_consensus`、`industry_peers` 均含 `_error`，实际 prompt 的 `## 数据源状态` 分别展示 `分析师评级: FAILED`、`行业对比: FAILED`；Finnhub 新闻/研报 EMPTY 也可见，故 source-status 扩面本 tick 有正样本。31/31 分析师为 qwen4-max、31/31 挑战者为 primary deepseek-v4.1-flash，双方均 `finish=stop` 且 usage 非空，无 fallback。**证据边界**：实际 `challenger_user` 未落盘，prompt hash 不含动态 data_text，故不能把上述元数据说成挑战者传输级源状态对称实证；仅能确认当前 ON 代码视图及分析师侧原文。
- **D1/D2/D3 去重**：MC canonical hash（剔 pipeline 后注入的 `scan_condition`）有 2 版，时段分别 08:09:37–08:18:51、08:21:37–08:29:10，跨过 600 秒 TTL；差异仅 SPY/QQQ 盘前价、涨幅、快照时间及微小昨收精度刷新，符合 TTL 后续取，不是同一在飞调用分叉。IP 14 个行业均无同行业多 hash；多票组如 semiconductors 6 只、technology 4 只均共享一版。D1 的 31/31 profile 内容存在且行业一致，但无生产 fetch-count/flight-id，**不能由产物证明 profile2 仅调用一次**；本轮也未做在线 TTL=0 回滚切换，避免改变生产输入。
- **输出对账**：31/31 analysis↔Gate（symbol/decision/prompt_hash/challenger_model）一致，31/31 `_ic_decision_id` 在 signal_snapshots 存在且方向/日期/simulate 口径一致。14 个 PASS/WARN 方向性标的与 bridge/DB 集合、decision_id 完全一致；DB=BUY 10/SELL_SHORT 4，admission 全 PASS，无 noic。价格序、symbol/decision_id 唯一性均通过；FTSeek 21:35 盘前定桶 14 条、ATR 缺失 0。21:45 EST 季预检 21:46:55 `completed/delivered`，报 bridge=14、指令=14、Ready=GO，与直接核查一致。
- **风险/遗留而非链路失败**：预检提示 UE IC 偏弱、risk_off 同 regime 历史 AvgPnL=-0.21%、SHORT IC=-0.051、Event Ingest P90=2889min；这些是信号质量/输入时效风险。Obsidian 盘前页市场状态长文仍在“跌幅最深”处截断，属既有展示遗留，bridge/DB 不受影响。
- **可复核凭据**：`/root/.hermes/cron/output/9694df7b6024/2026-11-30_21-33-34.md`；`data/shadow/da_main_schedule.jsonl` 当日终态；`data/shadow/candidate_funnel.jsonl` batch `DA:0633bf4f24559dda17bc697f`；`data/da_checkpoint/2026-11-30/`；`data/opportunity_scan_2026-11-30.json`；`logs/da_pipeline_stderr.log`；`/root/.hermes/cron/output/99009068d9eb/2026-11-30_21-46-55.md`。DB 复核：`SELECT symbol,direction,decision_id FROM playbook_instructions WHERE date='2026-11-30' AND decision_id LIKE 'DA-%';` 与 `SELECT decision_id,symbol,direction,trade_date,trade_mode FROM signal_snapshots WHERE trade_date='2026-11-30' AND strategy_id='deep_analysis';`。
- **未验证/纪律**：未重跑 pipeline、未注入真实网络 outage、未做额外付费 LLM、未改代码/配置、未重启；未核未来收益或机制层因果。挑战者实际请求传输级对称、D1 真实调用次数仍缺生产遥测；后续不得把本 tick 的正确性核验写成盈利证据。


## 2026-12-01 官方结算执行记录（§35.4 runbook 落地，09:57 CST，值守 agent 执行既有批准）

- **执行**：09:56 check-only rc0（time_floor/band/monday_evidence/no_next_day_contamination 全过）→ 09:57:02 `--write` 冻结 OFFICIAL。产物 `data/reports/okr_2026_11_settlement_1130_official.json`（14789B，git_head=857d22156，db_mtime_before==after，全程 mode=ro，零交易副作用）。
- **三件凭据**：`run_at_cst=2026-12-01T09:57:02+08:00` `run_at_utc=2026-12-01T01:57:02+00:00` `n=159 Σ净=-2149.38USD (-31.1761bps)`；fp=(208, -2758.83)。
- **窗口偏差（如实记录）**：批准精确槽 09:10–09:30 CST，实际 09:57 执行（晚 27 分钟）。仍在 G1b 安全带 [20:05 ET, 次日 08:00 ET) 内（now_et=11-30 20:57），G2 周一证据/G2b 次日污染（12-01 行=0）客观核验通过；偏差由 runner 自动记录在产物 caveat。执行动机：值守复查发现官方结算未跑，而今晚 22:30 CST 起 12-01 ET 新行将永久关闭 G2b 污染硬门，当下是最后干净窗口。
- **官方读数**：KR1 DA n=159 净 **−31.1761bps**（毛 −21.4329/费 9.7432）净$−2149.38，CI80=[−83.21, −9.09] 含0=False → **NOT_MET**；低于不回归线 −2.25bps 达 28.93bps 但差异<MDE80(81.01) ⇒ 不可分辨、不得宣称已回归。KR2 死单率 22.0126%（35/159）≤23% → **MET**。post n=52 功效不足 ⇒ §6 Kill/Pivot 不触发、顺延 2026-12-16。KR4 live=66（EXPERIMENT 32/PERM 21/OTHER_HOLD 10/DORMANT 3）超编，定性属用户裁决。§5 结算日 11-30 未顺延。
- **边界**：本记录是结算执行凭据，不是盈利结论；KR1 月度净期望仍为负。11-30 周一当日 12 笔平仓净 −$178.51（当日新开的 9 笔全盈净 +$195.28，被 GS/BA 两笔遗留隔夜空单跳空止损净 −$396.57 压倒）——「盈利小尾损大」结构未变。

## §45 Capital pilot 一次性收尾 + fee_gate 层 2 裁决（2026-12-04）

### Capital：不做 full，不重复付费

- 既有 pilot 已 60/60 units completed；本次只读分析现有 `/tmp/da-mechanism-replay-capital-20261129-220632/`，零新增 LLM/费用。
- 同臂 temp0 多数票不稳定：OFF 5/10 组翻转、ON 5/10 组翻转；OFF/ON 多数票仅 1/10 不同，且该组 ON 为 BUY/SELL_SHORT/SKIP 三方平票，**无明确方向翻转对**。逐 call OFF/ON 10/29 差异不能越过同臂随机性基线。
- 29 对有效 analyst score 的 ON−OFF 均值 −0.0517，17/29 非零；pilot n=10 本就不用于显著性/经济裁决。full 预计另花约 $14–44 且 k=1 已被随机性基线否定，k=3 也没有足够事前信息价值。
- **用户裁「全部按推荐」**：不做 full、不重建 runner、不重复付费；现有生产 capital 正确性修复保持 ON，不回滚。机制结论仅为「pilot 未显示越过随机性的多数票方向改变」，不是收益结论。
- 凭据：`run_summary.json` sha256=`7855d0b6c55c53123568b6ddea6cdfb9a7612aab101de98f0d40ba9a9d4ccc8e`。

### fee_gate：批准 12-05 staged 工程退役

- 用户同批批准既定层 2 路由。12-04 日志仍显示 45 6 采集 437 行、47 6 终点诊断 `pushed=False`，且文案仍写「进入10/11终裁」，证明其继续运行只剩陈旧诊断，没有生产读方。
- **执行窗仍为 12-05，本日不提前停 cron**。届时先核六面引用与 gate_ledger/audit，再注释 45 6/47 6 两行，观察一周；数据保留、代码暂不删、生产 admission fee_gate/fee_floor 与 `fee_gate_enforce=false` 不动。
- 一周无回归后才可另批代码退役；回滚=恢复两行 cron。
