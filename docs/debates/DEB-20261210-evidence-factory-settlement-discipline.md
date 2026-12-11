---
title: 自动证据工厂 · 批1 结算纪律编排器（提案，待用户裁决）
status: draft
module: governance
related_code: scripts/auto_adjudicate.py, app/review/criteria_status.py, app/review/criteria_spec.py, scripts/data_freshness_watchdog.py, scripts/shadow_board.py
related_okr: OKR-2026-11
related_adr: docs/ADAPTATION-CONTROL-LAW.md
tags: [governance, shadow, settlement, orchestration, record-only]
updated: 2026-12-10
---

# DEB-20261210 · 自动证据工厂 · 批1 结算纪律编排器

> **状态：draft / 方案已补充，待用户裁决与另行排期。本文件是提案，不是实施。** 未写任何脚本、未挂任何 cron、
> 未改任何 config/env/注册表状态、未重启、未新增/修改 Hermes job、未发真实推送。
> **2026-12-10 用户仅授权完善方案，明确「待我决策什么时候执行」⇒ 方案批准与激活执行是两个门；
> 在用户另发明确执行指令前，任何实施/排程/真实推送均未获授权。最新决策口径集中见 §15。**
> **性质：治理编排基础设施（record-only），不是新 alpha 实验，不占五槽。** 分类须用户确认（见 §8 D1）。
> 立案动机：用户 2026-12-10 提出"基于每日每笔交易、参考 RSI（递归自我改进）思想实现主动/自主/持续优化"，
> 并裁「要」起草本 DEB。本文是该思考点的**可落地子集**：把慢环的"证据/验证段"编排自动化，
> **作动段（改参/转正）仍人工门**，与 G5 裁决和适应律相容（§3）。

---

## 1. 一句话与边界

**一句话**：造一个每晚运行的 record-only 编排器，把"注册表待裁面 → 跑结算 → 到期催办/呈裁 →
静默死亡告警"这条目前靠人记得才跑的链，变成机器自动跑、无料不推、状态翻转仍人工确认的闭环。

**明确不做（本批红线，逐条可核）**：
- ❌ 不自动改任何生产参数/阈值/退出行为/入场门禁（G5 维持不做，`ADAPTATION-CONTROL-LAW.md` §7）。
- ❌ 不自动转正、不自动放大、不接实盘、不动四锁。
- ❌ 不做逐笔在线学习/逐笔参数更新（噪声放大器，§2 物理约束）。
- ❌ 不重开已终局证伪轴（判据字典 C 类，尤其 C11/C12/C14–C17 尾部族同轴）。
- ❌ 不做"假设生成"（那是批2，另立 DEB，带多重比较预算 + 红线查重；本批不含）。
- ❌ 不自动翻转注册表 status（批1 只产"结算/退役提案 dossier"，翻转仍人工确认；§8 D3）。
- ❌ 不写交易 DB、不改 config、不发下单/券商调用、不绕过 `app/push/` hub。

**它不解决什么（诚实预期）**：不增加样本量、不推翻统计下限。当前 SIM 单笔净 bps sd≈231
（本次只读复算，11 月以来 n=258），~7 笔/日，MDE80 检出 10bps 需 ~4,200 笔≈600 交易日。
编排自动化提升的是**实验吞吐与结算纪律**，不是 edge 本身。"转正慢"的根因是信息量，不是人力观察速度。

---

## 2. 为什么不是"逐笔自主改参"（物理约束，付过学费）

RSI（递归自我改进）在代码/数学/游戏成立的前提是**适应度函数便宜、快速、可信**；交易三条全反：

| 约束 | 实测/出处 | 后果 |
|---|---|---|
| 单笔噪声 | sd≈231bps（本次复算）；S1 臂 sd=121bps（判据字典 B23） | 费用线≈10bps、edge 量级 10–30bps ⇒ 单笔信噪比 ~0.05–0.13 |
| 信息速率 | ~7 笔/日；同日信号强相关（宪章第 9 律：有效样本=天数） | 检出 10bps 需 ~4,200 笔≈600 交易日（MDE80） |
| 反馈延迟 | 裁决日/周级落定（适应律 §0） | 误差永远滞后一个对象时间常数 |
| 非平稳 | regime 漂移 | 逐笔在线更新=对最近噪声过拟合 |

**本仓实证（不是推演）**：
- 8 月"每周五改一个退出参数"循环：7 周 7 版本、每窗 46 笔，输出与掷硬币不可区分
  （`ADAPTATION-CONTROL-LAW.md` §0/§1，DEB-20260823，已永久废止）。
- **G5 自调器（自动改参）用户已裁不做**（适应律 §7）：延迟×小样本×强相关噪声下，自动增益大概率发散；
  "自动观测 + 人工裁决 + 门控生效"是小样本控制的正确解。
- 费用线地板：声称增量 <~10bps 即使统计显著也无工程价值（8/22 证伪，费=毛利 42 倍）。

⇒ 本提案**只自动化"证据/验证段"，不自动化"增益段"**。这是 RSI 思想在本系统唯一可迁移的一半。

---

## 3. 与适应律 / G5 / "秘书不是法官" 的相容性

适应律五段：**触发 → 证据 → 增益上限 → 验证 → 回滚**（`ADAPTATION-CONTROL-LAW.md`）。

| 段 | 现状 | 本批动作 |
|---|---|---|
| 触发 | 机械判定输出（证伪门/毕业门 verdict） | 不动 |
| 证据 | 宪章 §二 各律 + 守卫 | **自动化编排**（跑结算/收 verdict/产 dossier） |
| 增益上限 | 一次一变量 + 独立开关 + 冻结 + 人工签字 | **不动（人工门保留）** |
| 验证 | config_version + 周六周检 | **自动化编排**（到期催办/静默死亡告警） |
| 回滚 | 一行配置 / git revert | 本批自带 env 开关 + 注释 cron 回滚 |

- **G5 否的是"自动增益"，不是"自动证据"** ⇒ 本批不触 G5，无需知情破例。
- `auto_adjudicate.py` 已立纪律"**agent 是秘书不是法官**"（零 LLM、同输入同输出、判分权在预注册判据+用户）。
  本编排器**复用该 runner，不新增任何判定层**；它只"执行并呈报"，状态翻转/转正仍用户签字。
- 统计口径一律沿用宪章第 6/9 律（预注册 + 日聚类 + MDE）；编排器不发明判据、不改阈值。

---

## 4. 已有机器件盘点（防重复造轮子，逐条可核）

| 件 | 位置 | 已覆盖 | 挂载 |
|---|---|---|---|
| 注册表 SSOT | `app/playbook/shadow_registry.py` | status/min_n/current_n/eval_script/data_path/graduation_criteria/count_mode；`adjudication_state()` overdue 旗标（recheck_after≤today） | 活体 |
| 待裁面读层 | `app/review/criteria_status.py` | `pending_adjudications()`（needs_adjudication 语义）；`escalation_candidates()`（READY∧>14 天，每日≤1 条催办，`ESCALATION_OVERDUE_DAYS=14`） | 经 `scripts/review_bundle.py` 消费 |
| 判据机器投影 | `app/review/criteria_spec.py`（RFC-139 L1） | 冻结预注册判据的结构化投影；**当前仅 2 项收录**（"77 项全量属后续批次"） | 活体 |
| 统一结算总线 | `scripts/auto_adjudicate.py`（RFC-139 L2） | 遍历待裁面→渲染判据门→跑 eval_script→产 verdict+白话；四分类 VERDICT_ARTIFACT/COLLECTOR_ONLY/NO_EVAL_SCRIPT/SCRIPT_FAILED；零 LLM | **未挂 cron（crontab/Hermes 均无调用），仅手动/裁决批触发** |
| 看板推送门 | `scripts/shadow_board.py` | `_board_actionable`（无料不推）；逐产物陈旧告警（stale_days 阈、终态豁免） | cron `15 6 * * 2-6` |
| 新鲜度守卫 | `scripts/data_freshness_watchdog.py` | D1 表活性 / D2 调度应跑未跑 / D3 跑了失败未恢复 / D4 测量不变量；棘轮基线 | cron（watchdog） |
| 每晚不变量 | `scripts/daily_invariant_check.py` | W2 基数棘轮 / config 冻结 / env  demix 等 | cron `5 5 * * 2-6` |
| 周六周检 | `/root/.hermes/scripts/ftseek_weekly_checkpoint.py` | overdue 重看项呈报 / waiver 到期 / freeze 核查 | Hermes |

---

## 5. 真实缺口（本批靶点，逐条有事故出处）

- **G1 统一结算总线未排程**：`auto_adjudicate --execute` 只在有人记得时跑。注册表级"到期自动结算"
  不是自主的（个别 settle cron 存在，但统一编排靠人触发）。
- **G2 KR4"到期无结论→自动 KILLED"无执行器**：全仓 grep `auto_kill/AUTO_KILLED` 仅命中注册表里
  引用 OKR 原文的 note，**无任何执行代码**。到期退役目前靠人工裁决批（如 12-04 批手动 KILL S1/eod_depth/risk_size）。
- **G3 crontab 结算器活性盲区**：`data_freshness_watchdog` D2/D3 只读 **Hermes** `jobs.json`+`executions.db`
  （`HERMES_JOBS_JSON`/`HERMES_EXEC_DB` 常量），而大量 settle cron 挂在**系统 crontab**。
  事故实证：breakeven 影子**停更 37 天**（根因=从未挂 cron，crontab 行 128 注）；
  12-05 cron 被 **timeout 300 静默杀死**（log 空+artifact 停于带偏旧读数，后修 300→1800）；
  fee_gate 结算**逾期 2 天**（DEB-20261204）。shadow_board 陈旧告警仅部分覆盖（需逐产物配 stale_days、终态豁免、且须接进看板段）。
- **G4 结构化判据覆盖极小**（criteria_spec 仅 2 项）：多数项只有自由文本判据 ⇒ runner 回落"只跑 eval 不结构化判分"，
  dossier 质量受限。**本批不 boil-the-ocean 全量收录**，只如实标 NO_SPEC，不臆造判据。

> 注：G1–G3 是"编排/活性"缺口，不是"判断力"缺口。已有件覆盖了单点，缺的是把它们串成自主闭环 + 补 crontab 活性面。

---

## 6. 批1 设计：结算纪律编排器（record-only）

**载体（提案，未建）**：`scripts/evidence_factory_settle.py`，scripts-only，独立 env 开关
`EVIDENCE_FACTORY_SETTLE`（默认 0），cron 挂在 shadow_board（06:15）**之前**（如 `50 5 * * 2-6`，带 timeout 守卫，
教训：timeout 300 静默杀死 ⇒ 超时须显式落 finding 而非空 log）。

**每晚流程（确定性，零 LLM）**：
1. 读 `pending_adjudications()` + 注册表死线（graduation_criteria/notes 里的到期日）。
2. 对 READY/overdue/到期且有 eval_script 的项，**复用 `auto_adjudicate --execute`**（逐项、有界、超时守卫）收 verdict。
3. **到期∧无 verdict** ⇒ 产 `EXPIRED_NO_CONCLUSION` dossier + **退役提案**（不自动翻 status；采集保留，
   遵"判据退役≠采集退役"，先查 `_CONSUMER_ACK`/消费方）。
4. **crontab 结算器活性对账**（补 G3）：枚举系统 crontab 里的 settle 行 → 反推应跑槽 → 比对产物新鲜度/执行痕迹；
   应跑未跑/静默死亡 ⇒ finding（终态/已停采项豁免，复用 shadow_board 豁免语义）。
5. 汇总统一 dossier，经 `app/push/` hub 推送，**无料不推**（复用 `_board_actionable` 状态变化语义）。
6. 编排器**自身活性**纳入守卫（其产物落 D1 表活性面或独立 freshness 契约；尺子坏了 fail-open 落 finding，不静默）。

**零接触证明（契约测试断言）**：不写交易 DB / 不改 config / 无下单/券商调用 / 不自动翻注册表 status /
推送仅经 hub / 无状态变化不推。

**dossier 质量**：有 spec 的项带 KR4 四件套（预期效应量/所需 n/MDE/决策日期）+ 可复跑命令 + 判据出处锚点；
无 spec 的项如实标 `NO_SPEC`（不臆造）。

---

## 7. 预注册验收判据（先写死，激活后看数；改=重裁）

> 对象是**编排器自身的可靠性**，不是经济收益。观察窗 = 激活后 **≥10 ET 日**（与五槽采样门同形态），
> 到期一次性结算；死线 **2027-01-15**（或 10 ET 日取先到）。

| 编号 | 判据 | 门 | 测法 |
|---|---|---|---|
| R1 结算及时率 | 到期应结算项当日产出 verdict-or-退役 dossier 的比例 | **100%** | 编排器 log + 注册表死线对账 |
| R2 静默死亡检出 | 结算器应跑未跑/被静默杀死 → 告警延迟 | **≤1 日** | 契约测试注入 miss + 自然 tick |
| R3 零行为变更 | 交易DB/config/下单/注册表status 写入 | **0**（任一违反=当日回滚） | 契约测试 + 只读对账 |
| R4 呈裁质量 | dossier 带 KR4 四件套（有 spec 项）+ 可复跑命令 + 出处；无 spec 如实标 NO_SPEC | 抽检全过 | 人工抽检 + 契约 |
| R5 误报 | 终态/停采项误告警 | **0 已知误报** | 窗内 finding 逐条核 |

**停止/回滚条件**：R3 任一违反 ⇒ 当日回滚（env=0 + 注释 cron）；误报洪泛 ⇒ 回滚。
**FAIL≠停采**：编排器判 FAIL 不自动停任何采集环（先查消费方）。

---

## 8. 待用户一次性裁决（agent 不自动执行）

| 编号 | 决策点 | 推荐 | 备选/代价 |
|---|---|---|---|
| D1 分类与编额 | 本件属"治理编排基础设施"还是需占槽/知情破例 | **治理编排基础设施，不占五槽**（先例：RFC-139 L2 auto_adjudicate 用户 10-08 批、daily_invariant_check、watchdog） | 若认定受 §13"非五槽不再新增开发"约束 ⇒ 须记知情破例+归因影响评估 |
| D2 批1范围 | G1+G2+G3 全做，还是更窄 | **G1+G2+G3**（一个编排器覆盖三缺口，最小闭环） | 更窄=先只做 G2 到期 dossier（G1/G3 另批）；代价=闭环不完整 |
| D3 状态翻转权限 | 到期退役是否自动翻 status | **批1 人工确认**（秘书不是法官；只产提案） | 按 KR4 字面实现自动 KILLED（须六面消费方核查）；代价=越出"秘书"边界，建议批2 再议 |
| D4 crontab 活性接入 | 扩 watchdog D2 到 crontab，还是编排器内独立契约 | **编排器内独立最小契约**（不动 watchdog 基线/棘轮） | 扩 D2；代价=触守卫基线，须另批 |
| D5 阈值签批 | R1–R5 + 观察窗 + 死线 | **按 §7 原值** | 改值=重裁 |
| D6 批2 边界 | 假设生成自动化 | **明确不在本批**，另立 DEB（带多重比较预算+FDR+红线查重） | — |

---

## 9. 实施分批与回滚（批准后才动）

- **批1（本 DEB）**：结算纪律编排器，scripts-only，env 开关默认 0，独立 cron。**无重启**（不触 app/）。
- **批2（另立 DEB，不在本批）**：假设生成自动化（nightly 归因→预注册切片目录体检→假设卡→自动 DEB 草稿），
  带每周新假设≤K + FDR 校正 + C 类红线/已 KILLED 同轴查重。**仍不自动改参/转正。**
- **回滚（批1）**：`.env.us` 置 `EVIDENCE_FACTORY_SETTLE=0` + 注释 cron 行；注册表零自动翻转故无需还原；
  产物留档不删。**无服务影响、无重启。**
- **一次一变量**：批1 只新增编排器这一个 record-only 变量；不与其他生产变更同日叠加。

---

## 10. 可复现凭据（本提案的事实锚点）

- 已有件/缺口核对（只读）：
  - `grep -n "auto_adjudicate" <(crontab -l) /root/.hermes/cron/jobs.json` ⇒ 无调用（仅 .pyc）。
  - `grep -rn "auto_kill\|AUTO_KILLED" app/ scripts/ --include=*.py` ⇒ 仅注册表 note 引用 OKR 原文，无执行器。
  - `grep -c "CriteriaSpec(" app/review/criteria_spec.py` ⇒ **2**。
  - `grep -n "HERMES_JOBS_JSON\|HERMES_EXEC_DB\|crontab" scripts/data_freshness_watchdog.py` ⇒ D2/D3 仅 Hermes，无系统 crontab。
- 噪声/信息速率复算（只读，`data/ftseek_us.db`，11 月以来 SIM 干净口径）：n=258、mean −42.2bps、sd≈231bps；
  MDE80 检出 10bps≈4,187 笔、30bps≈465 笔（pooled，日聚类更保守）。
- 事故出处：crontab 行 128（breakeven 停更 37 天/timeout 300→1800）；DEB-20261204（fee_gate 逾期 2 天）；
  判据字典 B17（悬置 7 周）；适应律 §0/§1/§7（7 周掷硬币/G5）；OKR-2026-11 §13（五槽/EXT）。

---

## 11. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-10 | 初版提案（draft，待裁） | 用户提出 RSI 式自主迭代思考点并裁「要」起草；本文是其可落地子集（批1 结算纪律），作动段仍人工门 |
| 2026-12-10 | 新增 §12 外部方案交叉复核轮（只读） | 用户贴另一模型 RSI 闭环方案令「请核查」；按宪章证伪式独立重跑，结论写回本 DEB；批1 范围/R1–R5/D1–D6 不变 |
| 2026-12-10 | 新增 §13 推送与执行可靠性复核轮（只读） | 用户要求建议/补充并询问飞书推送；钉住旧产物掩盖执行失败、到期面口径、调度预算、独立活性、幂等/outbox 与 hub 接线前置条件；仍待裁未实施 |
| 2026-12-10 | 新增 §14 Hermes 载体与角色分工复核轮（只读） | 用户追问由哪个 Agent 执行分析/检查、现有 Hermes 是否可行；推荐 no_agent 日环＋系统 watchdog 独立检查＋到期异会话复核，补 D8；未实施 |
| 2026-12-10 | 新增 §15 决策版整合方案；顶部明确执行时间另裁 | 用户令「先完善补充方案到 DEB，待我决策什么时候执行」；仅把 §13/§14 建议收敛成可签批设计、R0–R6、D1–D9 和分阶段门，不视为批准/实施 |
| 2026-12-10 | 新增 §16 Claude Code §13–§15 增补复核轮（只读） | 用户令「另外Agent Claude code更新了DEB，请分析复查」；证伪式独立重跑全部主张属实、预注册未偷改、零实施；攻击点=D4 反转触守卫棘轮未披露＋R1 口径/首个闭环案例重锚（entry_band_widen）＋P0-1 须保留 read-only 语义；修订要求待 D5 一并签 |
| 2026-12-10 | 新增 §17 公开先例对照轮（只读检索） | 用户令「搜索公开类似框架/逻辑/产品」；一手核验 AgonAlpha/RD-Agent(Q)/BRAIN/TFX/MLflow/Statsig/AlphaEvolve/DGM/AI Scientist/Adam/StrategyQuant/QuantRocket 等；结论=架构已被公开系统独立验证但无单一产品可原样套进单账户 SIM，批1a 定制、批2 借三模式；预注册/D1–D9 不变 |

> **落档纪律**：本 DEB 为提案，未实施。批准后实施须另批 + 写回本文件实施记录 + handoff 同步。
> 复核结论强制写回本 DEB 新轮次，不允许只在会话里说。

---

## 12. 外部方案交叉复核轮（2026-12-10，用户「请核查」，只读）

**对象**：用户贴入的另一模型方案（RSI=递归自我改进；"每笔更新证据、系统主动找下一条规则、但不让每笔盈亏改写策略"；
成功标准="一个假设自行走到结案，失败后系统改变下一轮要测的问题"；批1 两试点=entry_confirm 自诊断 + DA-only vs DA+EXT 同预算配对）。
**方法**：宪章 §一.2 证伪式复核——全部关键数字/史实独立重跑（只读 sqlite `mode=ro` + crontab + 代码/DEB 锚点亲读），不采信原文转述。

### 12.1 事实核对表（逐条独立复核）

| 原文主张 | 判定 | 独立证据（本轮亲跑/亲读） |
|---|---|---|
| 11 月 DA 585 候选固定日线结局、158 SKIP；1h 口径 497；仅 20 交易日 | ✅ 逐字命中 | `verdict_outcomes` source='da_checkpoint' 11 月窗：daily/eod/t1/t3 各 **585**（BUY 275＋SELL_SHORT 152＋SKIP 158）、1m/30m/1h/2h 各 **497**、`COUNT(DISTINCT verdict_date)`=**20** |
| `edge_discovery_screener.py` record-only，ROBUST_CANDIDATE=待验证假设非交易许可 | ✅ | 脚本 :2–17：n≥30 ∧ 日聚类 t≥3.0（HLZ）∧ 留一日 t 全>0 ∧ 前后半段同号 ∧ top3<70% ∧ ≥2 月同号；"门内仍属探索，转正须前瞻预注册" |
| `verdict_outcomes_ledger.py` 记含弃权固定时窗结果；RFC-139 总线执行冻结判据 | ✅ | 脚本 DDL/PK(source,src_key,basis,horizon)；SKIP dir_source='none'、excess_dir=None；cron 已挂（crontab `10 6 * * 2-6`，--days 10） |
| 7 周 7 版退出规则、每版约 46 笔；识别 +$10/笔需约 283 笔 | ✅ | DEB-20260823-full-chain :105「七周=7 个退出参数版本，平均窗口 46 笔/7.1 天」、:113「功效缺口 6.2 倍…n=283；实际 n=46」 |
| 周度 Agent 自动提案因无人消费＋模型开销停掉 | ✅（补出处） | `app/llm/weekly_proposer.py`；DEB-20260731 §六⑧「三个 LLM 调用点产出推送到钉钉，但无下游代码消费」＋「冻结期内 LLM 调用=纯成本」→ `llm_pushes.weekly_proposer_enabled: false`（scheduler_triggers :865–866 RuntimeError 墓碑）。**注意与 WeeklyOptimizer P2-6 是两件事**：后者死因=第二套回放数学与生产链零共享（DEB-20261003），非"模型开销" |
| 记忆缺陷：无有效样本仍给教训加置信度 | ✅ | DEB-20261119 §13.1 :716（lesson_injector :276–287，0.50→0.55 已复现；11-22 已修） |
| 记忆缺陷：全历史毛额当近 30 日净额（引 DEB-20261119:697） | ⚠️ 事实真／**锚点错配** | 真源=**DEB-20260907-prompt-contract-role-boundary-review.md:523**：strategy_memory 曾用全史 pattern_memory 毛额按 last_trade_date 伪装 30 天（旧展示 31 组/513 笔 vs 修后 30 日 36 组/162 笔净 +$63.55），09-07 已修。所引 :697 实为 §13.1 盘后反馈最小修复（daily_review trades 键＋lesson 置信度），不含毛/净主张 |
| entry_confirm 20% 同期对照、两臂 95% 覆盖门、留档约 89% INSUFFICIENT | ✅ | handoff 现役队列③：约 89% 仍 INSUFFICIENT；已归因 23 confirmed_no_trade＋2 真实 open；不降门/不补 0 |
| 不逐笔改写策略、人工门保留、复用 RFC-139 总线不建第二套判分 | ✅ 与 G5/宪章/本 DEB §3 相容 | 适应律 §7（G5 否自动增益非自动证据）；auto_adjudicate"秘书不是法官" |

### 12.2 攻击点（证伪式复核，设计风险）

**🔴 A. 候选层≠成交层，"直接复用"高估了耦合度，桥未指定。**
screener 的样本是**已成交** PLAYBOOK_SIM 平仓笔（`trade_records`，含费净 bps、A9/A10 干净口径），
**不是** 585 候选的 `verdict_outcomes`（前向超额收益，无费、无成交、无滑点）。两层 schema/收益基准不同，
把候选层观察接进发现筛的 glue 正是缺失件，不是"已有零件接起来"那么轻。宪章第 3 律（代理变量）/第 8 律（价格基准）；
C18 UE 先例：scan 命中 42.9%/前向 −2.66% vs 成交 −46bps——候选层方向≠可成交净收益。
原文承认"市场涨跌≠扣费后能赚的钱"，但循环仍从候选层"找方向"，未指定费用地板（~10bps）与可成交性过滤如何过；
且 20 交易日<30（宪章第 5 律），候选层日聚类天然欠功效，对 585 候选切片的多重比较预算未承诺
（HLZ t≥3.0 是成交层尺子，不能直接背书候选层扫描）。⇒ 批2 必须显式设计该桥＋切片目录＋FDR，不得"直接复用"。

**🔴 B. 试点(b)给冻结 RFC 加新判据轴，且功效未预检。**
RFC-220 **签批冻结（改=重裁）**：冻结判据=C13（干净窗扣费净≥30bps ∧ 日聚类|t|≥2 ∧ ≥2 自然月同号 ∧ 重叠切分差集增量）
＋C10 两对照＋HLZ|t|≥3＋n≥120（research≥60/strict≥30）＋2027-02-28 到期无结论自动 KILLED。
"同账户同预算 DA-only vs DA+EXT 按日配对净收益、扣资金挤占"是**组合级资本占用轴**，不在冻结判据内
（C13"重叠切分差集"=候选集重叠，非预算挤占）。用它"主动淘汰该路线"=给冻结预注册新增 kill 判据，
触预注册冻结/一次一变量/KR4 纪律，**须用户裁**（RFC-220 修正案或独立预注册 readout），不能由编排器自决。
可行性：判据 cohort≥12-08，截至 12-10 仅开 2 个交易日；结算产物停于 12-03（registry :4907–4910
`eval_on_demand=True`/`stale_expected=True`，非静默死亡但"自己收尾"执行器确实缺）；12-03→12-09 EXT 共 17 笔/DA 24 笔，
$5000 票面 vs ~$95k 净值，挤占事件可能近零——按日配对比较须先做 MDE/功效预检，否则结构性欠功效。
"不加第六个实验槽"仅当定位为既有窗内只读 readout 才成立，但此时结论只能**呈裁**，不能自动淘汰。

**🔴 C. 自动结案的权限边界未划。**
研究侧假设（未注册槽位）自动淘汰=record-only，可行；但**注册项**（entry_confirm/ext_revival_forward 等）的结案/退役
受 KR4＋冻结判据＋六面消费方核查约束（判据退役≠采集退役；C 类终局证伪禁重开）。原文"避免换个名字重试"无执行机制
（须查 ADJUDICATED-CRITERIA＋shadow_registry verdict_history 同轴查重）。与本 DEB D3（批1 人工确认）存在分歧：
边界须显式划为——**自动结案仅限未注册研究假设；注册项产 dossier 呈裁，状态翻转人工确认**。

**⚠️ D. 引用卫生。** :697 锚点错配（见 12.1）；周度 agent 死因与 weekly_proposer 相符，但易与 WeeklyOptimizer P2-6 混淆——
后者"第二套数学≠生产策略"的教训其实**支持**原文"复用 RFC-139 总线"的选择，是原文未引的加分证据。

### 12.3 收敛点（与本 DEB 同向，非溢美）

- 成功标准"假设自行走到结案、失败改变下一轮问题"=本 DEB §5 G1/G2/G3 编排缺口；本轮新增实证：
  ext_revival_forward 结算 on-demand、产物 pre-window，"自动收尾"执行器缺口真实存在。
- 不逐笔 PnL→策略改写（G5）、人工门、不加常驻服务/LLM 调用、复用总线、记忆教训留研究侧待预注册 A/B——均与宪章/适应律相容。
- "未知不是零，没买的票后来涨了也不是错失利润"——与 ledger SKIP（dir_source='none'/excess_dir=None）语义一致。
- 试点(a) entry_confirm 自诊断（列清未结原因、按原判据回答、不改参数不降门）与批1 相容，可作首个闭环验证案例：
  其判据已预注册，缺的正是覆盖缺口分类执行器。

### 12.4 对本 DEB 的影响（预注册不变）

- **批1 范围/R1–R5/D1–D6 不变**（复核不构成预注册变更）。
- **批2 设计要求 +3**（源自攻击点 A/C）：①候选层→成交层桥（费用地板＋可成交性＋A9/A10 干净口径）显式设计；
  ②切片目录＋每周新假设≤K＋FDR（D6 已有）＋候选层日聚类 n<30 显式标 UNDERPOWERED；
  ③自动结案限未注册研究假设，注册项呈裁＋C 类/KILLED 同轴查重。
- **试点(b) 重定位**：若用户要做，走 RFC-220 修正案裁决（新 readout 轴＋MDE 预检），**不入批1**。

### 12.5 可复现凭据（本轮只读）

- `sqlite3 -readonly data/ftseek_us.db "SELECT source,basis,horizon,COUNT(*),COUNT(DISTINCT verdict_date) FROM verdict_outcomes WHERE verdict_date BETWEEN '2026-11-01' AND '2026-11-30' GROUP BY 1,2,3"` ⇒ da_checkpoint daily 585/1m 497/20 日；direction 分布 BUY 275/SELL_SHORT 152/SKIP 158。
- `crontab -l | grep verdict_outcomes` ⇒ `10 6 * * 2-6` 已挂；`grep -c revival` ⇒ 0（settle_ext_revival_forward 未挂 cron，registry eval_on_demand/stale_expected）。
- `sqlite3 -readonly … trade_records ≥12-03 GROUP BY owner_strategy` ⇒ extended_hours_entry 17 / playbook_sim 24（12-03→12-09）。
- 锚点亲读：DEB-20260823-full-chain :105/:113；DEB-20260731 :72–79/:187；DEB-20260907-prompt-contract :523；DEB-20261119 :697/:716；DEB-20261003 :3/:70；RFC-220 §2/§3；shadow_registry :4886–4919；scheduler_triggers :865–866；edge_discovery_screener :2–17/:42–52。
- **零代码/config/cron/env/注册表/重启改动；未 commit。**

---

## 13. 推送与执行可靠性复核轮（2026-12-10，用户「给出建议和补充，如何实现推送，比如通过飞书」，只读）

> 本轮是**修订建议，不是实施，也不静默改写 §6–§9 的待裁契约**。下列 P0 项在用户采纳并签批前，
> 不应激活 cron；若采纳，再把相应文字并回正式范围/验收表。零真实推送。

### 13.1 总评与推荐裁决

方向正确，但当前文本宜判 **NEEDS_REVISION_BEFORE_ACTIVATION**，不建议原样开 cron。
D1（治理基础设施不占槽）、D3（注册项人工翻转）、D4（独立最小活性契约）、D6（批2另立）维持推荐；
D2 建议由“三项一次性全量上线”改为**同一编排器的受控扩围**：先修 runner＋1 个白名单试点＋独立心跳＋推送影子，
自然窗通过后再扩大。D5 须连同本轮验收补充一起签，避免激活后再改预注册。

### 13.2 激活前 P0（逐项有现有代码证据）

1. **旧 verdict 不得掩盖本次失败。** `auto_adjudicate.py:103–118` 先认任意已有 verdict，再认
   `exec_result.rc != 0`；本次失败/超时而旧产物仍在时会误归 `VERDICT_ARTIFACT`。`main()` 又在
   :245–263 无条件 `return 0`。激活前须修成：execute 模式本次失败优先 `SCRIPT_FAILED`；产物须以
   `run_id` 或 `data_as_of + content_hash` 绑定本轮/本数据窗，旧产物另标 `STALE_ARTIFACT`；顶层有明确
   `run_status` 与非零异常退出契约。补“旧 verdict＋rc≠0/timeout”回归测试。
2. **待裁面≠到期面，禁止从 notes 猜死线。** `criteria_status.py:113–118` 的 `needs_adjudication`
   只覆盖 READY 且未豁免、未读/待用户/recheck 到期的子集；未达 min_n 但有决策死线、或带
   `no_adjudication_reason` 的项会漏出 §6 的“到期∧无 verdict”。死线只能来自机器可读字段
   （如 registry/spec 的 `decision_date` 或 adjudication 的 `recheck_after`），不得 regex 解析自由文本
   `graduation_criteria/notes`。无结构死线者单列 `NO_STRUCTURED_DEADLINE`，不得进入 R1 的“已覆盖”分母。
3. **先定义执行资格，不要每晚全跑。** 本轮 `--dry --json-only` 只读快照为 **14 项待裁，13 项
   COLLECTOR_ONLY，仅 1 项 VERDICT_ARTIFACT**；跑 collector 不等于结算。逐项声明
   `auto_execute_safe / expected_artifact / timeout / expected_slot / data_as_of_key`，首批仅白名单内、
   幂等、无券商调用、无交易 DB 写的 settler；未声明者只读呈报缺口，不自动执行。
4. **KR4 四件套目前没有统一数据面。** `criteria_spec.py:21–48` 无统一 `decision_date/MDE` 字段，
   且 :51–83 仅 2 项 spec。R4 应对“机器字段齐全项”验收；缺项如实报 `NO_SPEC` /
   `NO_STRUCTURED_DEADLINE` / `MDE_UNAVAILABLE`，不得由编排器补算后冒充预注册值。
5. **总预算与依赖顺序须可证。** 现 runner 对每项串行默认 600s，而提案 05:50→06:15 只有 25 分钟；
   本轮 14 项的理论尾部远超窗口。现 crontab 另有 entry_confirm 06:37、breakeven 06:38、
   exit_staging 06:39、thesis 06:56，均晚于 06:15 看板。须设全局 monotonic budget＋逐项 timeout＋
   `flock`，只扫描已到时 expected_slot；推送以 `data_as_of` 判断本轮是否就绪，不机械提前所有 settler。
   timeout 须落可见 finding；若脚本会派生子进程，还须清理整个进程组。
6. **自身活性必须由外部消费者判。** 编排器死了就不能自己告警。编排器每次原子写 run receipt：
   `run_id/scheduled_for/started_at/finished_at/run_status/items_expected/items_succeeded/items_failed`；
   由独立 watchdog/守卫在下一应跑槽检查缺失/未完成/超龄，并经 Hub 告警。若借 `shadow_board`
   做检测，须先修其下述不可靠发送块，不能“检测到了却标假已推”。`last_attempt`、`last_success`、
   `data_as_of` 必须分列，否则“合法 no-op”和“静默死亡”无法区分。终态、停采、`eval_on_demand`、
   `stale_expected` 的豁免沿用注册表语义，不从注释行猜测。

另须统一 **ET business date**（`ZoneInfo("America/New_York")`）；现有 `adjudication_state()` 在
`shadow_registry.py:850–870` 用服务器 `date.today()`，不能直接把它当 §7 的 ET 观察窗口径。
非交易路径不得为判交易日开启 Futu 连接。所有 latest/state/outbox 采用原子写＋同锁；同一 finding 以
`item_id + finding_type + data_as_of + criteria_hash` 生成稳定键，`generated_at` 不进去重键。

### 13.3 飞书推送：推荐接法（通知-only，无按钮）

**现有能力已足够，无需新写 notifier。** `app/push/hub.py:66–73` 默认装配
`DingTalkChannel → FeishuChannel → FlagFileChannel`；飞书 channel 在 `app/push/channels.py:65–92`，
复用 `app/notifier/feishu.py`。使用现有 `FEISHU_WEBHOOK_URL_US` / `.env.us` secrets 面即可，
业务脚本不读取 webhook、不新增 secret。

**推荐拓扑**：

```text
evidence_factory_settle.py
  → 先原子落 latest dossier + 完整 findings/outbox + run receipt
  → 每轮仅构造一条 actionable 聚合消息（无料不推）
  → get_push_hub().push(PushMessage(...), sync=True)
  → 现有路由：普通治理消息钉钉优先，失败后飞书兜底
  → 仅 sync 返回 True 才标 delivered；否则保留下轮重投
  → finally: hub.stop()
```

调用形态固定为 `PushMessage(level=NORMAL/HIGH, category=REVIEW_DAILY 或 SYSTEM,
dedup_key='evidence_factory:<ET日期>:<稳定指纹>')`；不加 `aggregate_key`。真实 API 见
`app/push/hub.py:122–191` / `app/push/message.py:45–78`。短命 cron 不用默认异步返回值冒充送达：
异步 `True` 可能只是去重命中/入桶/已提交线程池；`sync=True` 才返回实际发送结果，但它会绕过
Hub 的短 TTL 去重/聚合，所以**持久 episode/outbox 去重是本脚本自己的责任**。

- **不直连 webhook，也不复用当前 shadow_board 发送块。** `scripts/shadow_board.py:927–933` 目前直接
  调 `app.notifier.feishu.send_text`，忽略布尔返回值并无条件记 episode 已推；与本 DEB “不绕过 hub”
  红线不符。是否按“谁先出 bug 谁先迁”单独修它是小修决策，不搭车静默改变其通道行为。
- **D7 通道路由待裁**：推荐接受现有 Hub 主备语义（NORMAL/HIGH 的 SYSTEM/REVIEW 为钉钉优先、
  飞书兜底），保持 scripts-only＋无重启。若要求“每条必到飞书”或“钉钉＋飞书双发”，须另改 Hub
  路由/消息契约和测试；不得把普通 dossier 伪装成 CRITICAL 来触发广播。广播返回 True 也只表示
  至少一个通道成功，不证明飞书成功。
- **outbox 是必需件，不是可选优化。** Hub 的进程内 60s 去重、失败日志和 flag file 都不是跨 cron
  可靠重放队列。先持久化完整 `finding_id/title/body/fingerprint/created_at`，再同步推送；False/异常
  保留 pending 并记 `attempts/last_error`，下轮先重投旧 pending。若“对端已收但本端在写 delivered 前
  崩溃”，允许下轮重复一次：承诺持久化＋去重的 **at-least-once**，不虚称 exactly-once。
- webhook 使用既有 TLS/超时实现，HTTP 200 之外仍须认 notifier 的业务返回结果。限流/网络失败不密集
  重试，留到下一调度槽。现有 Hub 飞书实现未加 timestamp/sign；若机器人启用了强制加签，须另批把
  既有签名能力封装进 Hub channel，不能由业务脚本旁路直发。
- 每条消息聚合最多 5 项＋总计数，完整 dossier 留仓内路径。每项只带：`id`、ET 日期、`n/min_n`、
  verdict/finding、MDE（无则 `MDE_UNAVAILABLE`）、决策日期、可复跑命令、出处、
  **“退役提案，注册表尚未变更”**。未变化/未恢复不每日重推；无料不推，也不发“今日健康”心跳。
- 批1 不加“确认 KILLED/批准转正”按钮。现有 Hub 飞书 channel 仅 `send_text`；回调按钮还需要飞书
  应用、持久 callback 服务、签验、用户白名单、幂等与审计，且不能绕过 D3 和六面消费方核查。

建议消息形态：

```text
【证据工厂｜待裁 2 · 异常 1】2026-12-10 ET
1) entry_confirm_forward · EXPIRED_NO_CONCLUSION
   n=…/60；MDE=…；决策日=…；提案=退役（未改注册表）
2) breakeven_shadow · SETTLER_TIMEOUT
   expected=06:38 CST；last_success=…；data_as_of=…
详情/复跑命令：见 data/review/evidence_factory_latest.json
```

### 13.4 验收与上线补充（采纳后再并入 §7/§9）

- **R1 补分母**：分别报 `structured_due / unstructured_due / settled_or_dossier / NO_SETTLER`；
  分母为 0 时记 `NOT_APPLICABLE`，不得当 100% PASS。及时率只对有资格且已到 expected_slot 的项承诺。
- **R2 做故障注入而非只等自然事故**：cron 未启动、timeout、旧 artifact、合法 no-op、编排器自身缺席、
  push 失败各一例；合法 no-op 不误报，其余均能在一个应跑槽内由独立消费者发现。
- **新增 R6 推送可靠性**：actionable finding 落 outbox=100%；同键已确认推送重复=0；无 actionable
  推送=0；hub/Feishu 失败后 finding 不丢且下轮重试；恢复事件只推一次。真实飞书测试须用户另行授权，
  先 mock HTTP 与业务错误码，再做唯一一条测试消息。
- **激活顺序**：①runner 回归＋dry-run；②单白名单项、无 push 自然 tick；③持久 outbox＋fake Hub
  契约＋独立活性守卫；④经授权发一条测试消息验证现役路由；⑤保持 R1–R6 观察窗后逐项扩围。
  每步都可只用 env=0＋注释 cron 回滚。
- 本轮只读亲核 `auto_adjudicate` / `criteria_status` / `criteria_spec` / `shadow_registry` /
  `app/push` / 飞书 channel / 现役 crontab；未写代码/config/cron/env/注册表，未重启，未发真实推送。

---

## 14. Hermes 载体与角色分工复核轮（2026-12-10，用户「由哪个 Agent 执行分析和检查？现有 Hermes 是否可行」，只读）

> 本节是 D8 载体建议；采纳后才替换 §6/§9 的“系统 crontab 独立行”实施措辞。批1 仍零 LLM 判定、
> 零自动 status 翻转。未新增/修改 Hermes job。

### 14.1 结论：现有 Hermes 可行，且比新增常驻服务更合适

推荐 **Hermes cron `no_agent`＋仓内版本化 carrier** 作为日环载体，业务逻辑仍在
`scripts/evidence_factory_settle.py`；不是让 Hermes LLM 自由分析/判分。现有先例已在运行：

| 先例 | 当前挂载 | 可复用能力 |
|---|---|---|
| `review_bundle_carrier.py` | Hermes 06:35 CST，今日 `last_status=ok` | 子进程 timeout、rc 传递、日志取证、**rc0 但产物未刷新→rc4**；repo/线上副本 `cmp` 一致 |
| `pending_adjudication_carrier.py` | Hermes 周六 09:15 | 无变化静默、异常非零；repo/线上副本一致 |
| `ftseek_weekly_checkpoint.py` | Hermes 周六 09:05 | no_agent 确定性周检；可承载 R1–R6 周度汇总，不能替代日级活性守卫 |
| `data_freshness_watchdog.py` D2/D3 | 系统 crontab | 读 Hermes `jobs.json + executions.db`，能识别未派发/未启动/最新失败，与 Hermes 执行面解耦 |

`review_bundle_carrier.py:65–102` 是最接近本件的模板，但新 carrier 要改成：内部全局预算小于 carrier
timeout、原子 receipt 必须刷新、无 actionable stdout 为空、推送由业务脚本经 Hub 完成。不要复制
`pending_adjudication_carrier` 的“stdout 原样投递”作为常规推送面，否则会绕开 §13 的 Hub/outbox 契约。

### 14.2 角色分工：执行、分析、检查、裁决不是同一个 Agent

| 角色 | 推荐承担者 | 权限/产出 |
|---|---|---|
| 调度载体 | **Hermes cron no_agent** | 到点启动 carrier；不生成判断，不直接改注册表 |
| 执行与定量分析 | **确定性 Python 编排器＋白名单 eval_script** | 跑判据、计算 n/MDE/verdict 读数、产 dossier；零 LLM |
| 载体/产物日检 | **系统 crontab 的既有 watchdog＋run receipt 契约** | 对账 Hermes executions 与产物 `data_as_of`；异常经 Hub 告警 |
| 周度完整性检查 | **现有 Hermes `ftseek_weekly_checkpoint`（no_agent）** | 汇总 R1–R6、漏检/误报/outbox 积压；不自动改状态 |
| 到期独立复核 | **非本次实现者的 Claude Code/Codex 独立会话** | 按宪章证伪式重跑原始数据/判据，写回本 DEB；不与日常 carrier 共用上下文 |
| 最终裁决 | **用户** | 退役/转正/改参/任何生产行为变更；Agent 只有呈裁权 |

可选的 Hermes **LLM Agent** 只允许把 dossier 翻成白话、原样引用证据；不得重算后覆盖 verdict、
补造缺失字段或自动结案。批1 默认不启用这个可选层，避免增加成本和非确定性。

### 14.3 Hermes 不能直接满足的部分

1. **D2 默认 `HERMES_MISS_SLOTS=2`**（`data_freshness_watchdog.py:190–192,477–507`）：每日任务连续缺
   两槽才告，不能单独证明 R2 ≤1 日。须为本 job 增加单槽 receipt freshness 检查（或经签批的 job 级
   miss_slots=1 覆盖），并注入“claim 但未 start / start 后挂死 / rc0 无新 receipt”三例。
2. **`last_status=ok` 只证明载体退出态，不证明经济结论正确。** 必须同时校验 run receipt、预期项数、
   产物 `data_as_of`、outbox pending 和 R3 零写入；这是 `review_bundle_carrier`“rc0 零产物=rc4”的扩展。
3. **Hermes 全挂时，Hermes 内自检也会一起缺席。** 因而日检仍放在系统 crontab watchdog 一侧；
   Hermes 内的周检只是第二读数，不能自我裁判。
4. **移到 Hermes 不消灭 G3。** 它只解决编排器自身的调度可见性；既有系统 crontab settler 的
   expected_slot/receipt/data_as_of 对账仍是批1独立工作面。

### 14.4 D8 推荐裁决与最小文件面

**D8 推荐：采用 Hermes no_agent 日环载体，不新增常驻服务；系统 watchdog 保留为独立日检。**
备选=沿用系统 crontab 编排器（也可行，但要另建同等的执行记录对账，当前反而是新增盲区）。

批准后最小新增/修改面：

```text
scripts/evidence_factory_settle.py             # 唯一业务实现，确定性
ops/hermes/evidence_factory_carrier.py         # 版本化载体模板
/root/.hermes/scripts/evidence_factory_carrier.py  # 与仓内 cmp 一致的线上副本
/root/.hermes/cron/jobs.json                  # 一个 no_agent job，默认不激活业务开关
scripts/data_freshness_watchdog.py             # 仅 receipt/单槽活性最小接线，不动既有豁免语义
tests/test_evidence_factory_settle.py
tests/test_evidence_factory_carrier.py
```

回滚=Hermes job `enabled=false`（或删 job）＋`EVIDENCE_FACTORY_SETTLE=0`；保留产物/outbox 取证。
无 app/ 改动、无新增常驻服务、无长驻交易服务重启。实施时须登记 job id、schedule、线上/仓内副本哈希、
executions.db 实跑记录和 watchdog 对应 finding key，防止“脚本存在但载体未挂”的纸面闭环复发。

---

## 15. 决策版整合方案（2026-12-10，文档完善；批准与执行时间均待用户裁决）

> 本节把 §13/§14 的复核建议合并成一份可签批设计，**不是对推荐项的默认采纳**。§1–§12 保留立案与
> 历史事实，§13–§14 保留复核过程；若措辞有差异，以本节作为**最新提案**，仍不得据此实施。

### 15.1 目标、范围与非目标

**批1a 推荐范围（最小闭环，scripts-only）**：

1. 修复 `auto_adjudicate` 的执行证据优先级、陈旧产物识别、机器可读汇总状态与退出码；
2. 只对**结构化死线已可读＋执行资格已声明**的到期/待裁项自动执行；其余只产缺口 dossier；
3. 对既有系统 crontab settler 建 expected_slot/receipt/data_as_of 最小活性对账；
4. Hermes no_agent 日环＋系统 watchdog 独立检查＋Hub/outbox  actionable 推送；
5. 注册项只产 verdict/退役提案，**不自动改 status、不停采、不改参、不转正**。

**明确不塞进批1a**：全量自由文本死线解析、为全部注册项补 spec、LLM 自主判分、飞书按钮回调、
普通消息强制双发、假设生成。若要让 G2 覆盖所有自由文本死线项，须另开 **批1b**：扩展
registry/spec 的结构化字段并逐条从原文机械翻译、用户核对；那将触及 `app/`，不再声称纯 scripts-only，
须另评重启。禁止用一个平行 JSON 清单偷偷复制注册表判据/死线。

### 15.2 组件与责任边界

```text
Hermes cron no_agent（默认 disabled，激活时间由用户另裁）
  └─ ops/hermes/evidence_factory_carrier.py（仓内版本化＋线上同哈希副本）
      └─ scripts/evidence_factory_settle.py
          ├─ 结构化到期面/待裁面读取
          ├─ auto_adjudicate（先修 P0，逐项有界执行）
          ├─ crontab settler expected_slot/receipt 对账
          ├─ latest dossier + history + run receipt + persistent outbox
          └─ app/push Hub（sync=True；仅 actionable 聚合消息）

系统 crontab data_freshness_watchdog（独立于 Hermes 日环）
  └─ executions.db + receipt freshness + data_as_of + outbox pending 检查 → Hub

Hermes ftseek_weekly_checkpoint（no_agent）
  └─ R0–R6 周度汇总，不自动裁决

非实现者 Claude Code/Codex 独立会话
  └─ 观察窗到期证伪式复跑 → 写回本 DEB → 用户最终裁决
```

Hermes LLM 仅可作为可选白话层，批1a 不启用。任何 Agent 都无权修改冻结判据、自动 KILL/PROMOTE、
改交易参数或发券商指令。

### 15.3 数据与执行契约

**注册/判据信息只认既有 SSOT**。批1a 从 registry/spec/adjudication 读取现有结构字段；执行侧新增的是
资格与调度元数据，不得复制或改写判据：

| 字段/产物 | 必需语义 |
|---|---|
| `decision_date/recheck_after` | ET 日期；没有结构值 → `NO_STRUCTURED_DEADLINE`，不进入“已覆盖到期面” |
| `auto_execute_safe` | 仅执行资格，不是判据；默认 False。须核幂等、无交易 DB 写、无券商调用、资源上界 |
| `expected_slot` | 应跑槽；只检查已到槽，不把未来任务误报缺失 |
| `timeout_s/global_budget_s` | 单项与全局双上界；内部预算小于 carrier timeout；超时显式 finding |
| `expected_artifact/data_as_of_key` | 验证业务数据窗，不只看 mtime；合法 no-op 也必须有 last_success receipt |
| `spec/source/min_effect/MDE` | 有才展示；缺则 `NO_SPEC`/`MDE_UNAVAILABLE`，不自动补造预注册值 |

每次运行原子写一份 receipt：

```json
{
  "run_id": "evidence_factory:<ET日期>:<计划槽>",
  "scheduled_for": "...带时区...",
  "started_at": "...带时区...",
  "finished_at": null,
  "run_status": "RUNNING|SUCCEEDED|PARTIAL_FAILED|FAILED|TIMED_OUT",
  "items_expected": 0,
  "items_succeeded": 0,
  "items_failed": 0,
  "outbox_pending": 0,
  "data_as_of": null
}
```

`last_attempt/last_success/data_as_of` 分列。所有 latest/state/outbox 原子写；编排器与人工执行共用 `flock`。
execute 模式必须先认本次 `rc/timeout`，再验本轮 artifact；旧 verdict 不得把失败洗成成功。
子进程若可能派生后代，timeout 清理整个进程组。

### 15.4 每晚确定性流程

1. 开关非 `1` → 不执行；手动 `--dry` 也只渲染，不写生产状态、不推送。
2. 用 `ZoneInfo("America/New_York")` 确定 business date；非交易日判定不开启 Futu。
3. 获取锁，先落 RUNNING receipt；先重投 outbox 中仍未 delivered 的完整消息。
4. 生成三个互不混淆的集合：`pending_adjudication`、`structured_due`、`unstructured_due`；
   输出各自计数和 id，防止 R1 分母漂移。
5. 仅对 `auto_execute_safe=True` 且到 expected_slot 的项执行；逐项记录 rc、耗时、artifact hash、
   data_as_of、verdict。collector/no spec/no eval/no deadline 都只产对应缺口，不伪装已结算。
6. 对既有 crontab settler 对账：活跃行→注册项→expected slot→receipt/产物；终态、停采、
   eval_on_demand/stale_expected 按注册表语义处理，不从注释文本推豁免。
7. 到期且无有效 verdict → `EXPIRED_NO_CONCLUSION`＋退役提案；采集是否停止另查消费方，状态不自动翻。
8. 完成 receipt；存在新增/变化/恢复 finding 时只构造**一条**聚合消息，经 Hub 同步发送；无料不推。
9. 外部 watchdog 在下一检查槽验证 Hermes 实跑、receipt 完成、data_as_of 和 outbox 积压；周检只汇总，
   到期由独立会话复核并写回 DEB。

### 15.5 推送契约（D7）

- 现有 Hub 已含飞书 channel，复用 `FEISHU_WEBHOOK_URL_US`；不新增 notifier、不直读 webhook secret。
- 推荐接受现有路由：**NORMAL/HIGH 的 SYSTEM/REVIEW 消息钉钉优先、飞书失败兜底**。
  若用户要求每条必到飞书或双发，须另改 Hub 路由与测试；不得把普通 dossier 升为 CRITICAL 骗广播。
- 使用 `PushMessage(NORMAL/HIGH, REVIEW_DAILY/SYSTEM, dedup_key=稳定指纹)`＋`sync=True`，
  `finally hub.stop()`；不用 LOW 聚合桶，不把异步 True 当送达。
- outbox 保存完整正文与 `finding_id/fingerprint/created_at/attempts/last_error/delivered_at`；
  先落盘后发送，仅 sync True 标 delivered，False/异常下轮先重投。允许极端崩溃下重复一次，承诺
  at-least-once，不虚称 exactly-once。
- 一条消息最多 5 项＋总计数；含 ET 日期、id、n/min_n、verdict/finding、MDE、决策日、复跑命令、出处，
  以及“**仅为提案，注册表未变更**”。无变化不日推，不发健康心跳。
- 批1a 文本-only，无按钮。现有 Hub 飞书实现未加签；若机器人强制加签，另批修 Hub channel，不旁路。
- 不复用现 `shadow_board` 直连飞书发送块；其迁移/返回值修复另列小修，不与本变量捆绑。

### 15.6 激活后的预注册验收（签批后冻结）

| 编号 | 门 | 口径 |
|---|---|---|
| R0 覆盖可审计 | 每次必报 | pending/structured_due/unstructured_due/eligible/executed/NO_SETTLER/NO_SPEC 数量与 id；未知不得算已覆盖 |
| R1 到期及时率 | **100%** | 仅结构化死线＋有资格＋已到 expected_slot 项；当日有效 verdict 或完整 dossier。分母 0=`NOT_APPLICABLE`，非 PASS |
| R2 静默死亡 | **≤1 个应跑槽** | 未启动、timeout、rc0 无 receipt、旧 artifact、编排器缺席均可由外部检查发现；合法 no-op 不误报 |
| R3 零行为变更 | **0** | 交易 DB/config/券商下单/注册表 status 写入任一违反即回滚 |
| R4 dossier 质量 | **全过** | 有机器字段则带四件套＋复跑命令＋出处；缺字段显式缺口，不补造 |
| R5 误报 | **0 已知误报** | 终态/停采/on-demand/合法 no-op 不误报；洪泛即回滚 |
| R6 推送可靠性 | **100%落 outbox；同键确认后重复=0；无料推送=0** | False/异常不 delivered，下轮重投；恢复仅推一次；fake Hub 覆盖超时/业务失败/进程中断 |

观察窗改为**实际激活后满 10 个 ET 交易日**，激活时写回 `activated_at/window_start/window_end`；
不再预设用户一定在 12 月激活。原 2027-01-15 仅是早期排期参考，若尚未激活不得用它缩短观察窗；
到期如需改阈值/窗口，另裁留痕。

### 15.7 分阶段实施门（全部等待用户另行指令）

| 阶段 | 仅在被明确授权后做什么 | 通过门 |
|---|---|---|
| P0 文档 | 本轮仅完善 DEB/handoff | 已完成；**未实施** |
| P1 离线实现 | runner 修复、编排器/carrier/tests、env 模板占位；业务开关 0，不建 enabled job | 契约测试、静态零旁路、dry-run；不动生产 |
| P2 单项影子 | 一个通过执行资格审查的候选项，无推送自然运行；独立 receipt 检查 | 至少一次成功＋timeout/旧产物/no-op 故障注入 |
| P3 推送联调 | fake Hub 全测；真实测试消息当时另获授权；接入 Hub/outbox | R6 全过、无料不推、失败可重投 |
| P4 激活观察 | 用户指定日期才 enable Hermes job＋env=1 | 连续 10 ET 日 R0–R6；期间不扩项 |
| P5 独立结算 | 非实现者会话重跑并写回 DEB | 用户决定保留/扩围/回滚；仍无自动状态翻转 |

**回滚**：Hermes job disabled＋`EVIDENCE_FACTORY_SETTLE=0`；产物/history/outbox 留档。批1a 无 app/
改动则无长驻服务重启；若批1b 或 Hub 路由被另批修改，则按军规另做重启与启动冒烟。

### 15.8 一次性决策表（D1–D9）

| 编号 | 最新推荐 | 备选/后果 |
|---|---|---|
| D1 分类 | 治理编排基础设施，不占五槽 | 若认定需占槽/破例，记录理由与归因影响 |
| D2 范围 | **批1a 最小闭环；批1b 全量结构字段另批** | 原 G1+G2+G3 全量同日上线，面过大且与 scripts-only 冲突 |
| D3 权限 | 注册项状态翻转始终人工 | 自动 KILLED 越出秘书边界，本批不做 |
| D4 活性 | Hermes 执行记录＋系统 watchdog receipt 日检 | 只靠 Hermes 内自检会在整体停摆时同死 |
| D5 验收 | **按 §15.6 R0–R6** 签批并在激活时冻结 | 修改门=重新裁决 |
| D6 批2 | 假设生成另立 DEB，含桥/FDR/同轴查重 | 不并入批1 |
| D7 推送 | Hub 默认主备＋持久 outbox；文本-only | 强制飞书/双发/按钮另改基础设施并另裁 |
| D8 载体 | **Hermes no_agent＋版本化 carrier** | 系统 cron 也可行，但须补同等 executions 对账 |
| D9 执行时点 | **暂不执行；用户以后明确指定阶段与日期** | “批准方案”不自动等于“立即激活” |

**当前状态：仅 P0 文档完善；D1–D9 均未因本节自动获批，P1–P5 均未启动。**

---

## 16. Claude Code §13–§15 增补复核轮（2026-12-10，用户「另外Agent Claude code更新了DEB，请分析复查」，只读）

> **方法**：宪章 §一.2 证伪式复核——§13–§15 的代码/调度/载体主张全部本轮独立重跑（亲读代码＋
> `--dry --json-only` 重跑＋crontab/jobs.json/executions.db 直查＋契约测试定位），不采信 §13 自述快照；
> 预注册完整性核对（§7 R1–R5 / §8 D1–D6 / §12 原文未动）；零实施五面核对。结论写回本轮，不只留在会话。

### 16.1 事实核对表（逐条独立重跑）

| §13–§15 主张 | 判定 | 独立证据（本轮亲跑/亲读） |
|---|---|---|
| P0-1 旧 verdict 掩盖本次失败；main 无条件 return 0 | ✅ | `auto_adjudicate.py` `_classify` :103–118 先 `_verdict_code(artifact)` 后 `exec_result.rc≠0`；`main()` :263 `return 0`；`--timeout` 默认 600（:248）。**补充**：该顺序是 2026-10-08 P2 有意修复（read-only 语义，注释明示），修复须分模式（见 16.2-C） |
| P0-2 needs_adjudication 只覆盖 READY 子集 | ✅ | `criteria_status.py:113–118` `needs = ready ∧ ¬no_adjudication_reason ∧ (¬adjudicated ∨ needs_user ∨ overdue)`，非 READY 带死线项漏出 |
| P0-3 快照 14 待裁 / 13 COLLECTOR_ONLY / 1 VERDICT_ARTIFACT | ✅ 逐字命中 | 本轮重跑 `--dry --json-only`：pending_count=**14**、COLLECTOR_ONLY=**13**、VERDICT_ARTIFACT=**1**=`entry_band_widen`（verdict=NOT_ESTABLISHED_KEEP_SAMPLING）、with_spec=[entry_band_widen] |
| P0-4 CriteriaSpec 无 decision_date/MDE、仅 2 项 | ✅ | 字段=id/source/metric/metric_key/control/min_effect/predicted_sign/sample_gates/eval_script/verdict_artifact/known_gap；`CriteriaSpec(` 计数=**2**（entry_band_widen :54、eth_relative_volume_gate :67） |
| P0-5 调度预算与依赖顺序 | ✅ | crontab 亲读：shadow_board `15 6`／watchdog `25 6`／entry_confirm settler `37 6`（timeout 300）／breakeven `38 6`（**timeout 1800**，12-07 修复注）／exit_staging `39 6`（300）／thesis `56 6`（flock+900），均晚于 06:15 看板；14×600s=140min ≫ 05:50→06:15 的 25min |
| ET 口径 bug | ✅ | `app/playbook/shadow_registry.py` `adjudication_state` :866 `date.today()`（服务器 CST），非 ET |
| shadow_board 直连飞书、忽略返回值 | ✅ | :927–933 `send_text(msg)` 不接 bool、无条件 `_episode_mark_pushed(ep)` |
| Hub 默认钉钉>飞书>FlagFile；飞书无加签 | ✅ | `hub.py:66–73` 默认装配＋priority 升序；`notifier/feishu.py` `send_text` :159 返回 bool，无 timestamp/sign |
| watchdog D2 双槽＋棘轮基线 | ✅ | `HERMES_MISS_SLOTS=2` :192；D2 `missed<2 → continue` :497；`save_liveness_baseline`「只许减少不许新增」；**契约测试钉死**：`test_watchdog_liveness.py` :294 单槽不告／:283 双槽告／:97、:358 基线静默 |
| D8 Hermes no_agent 载体可行 | ✅ | `cmp` 仓内/线上 review_bundle_carrier **一致**；jobs.json `e86cd69ed2be` `35 6 * * 2-6` no_agent enabled（pending_adjudication `15 9 * * 6`、weekly_checkpoint `5 9 * * 6` 同 no_agent）；executions.db **今日 12-10 06:35:19→06:35:31 completed** |
| D7 通道拓扑与配置一致 | ✅（仅存在性） | `.env.us` 同时存在 `DINGTALK_WEBHOOK_URL_US` 与 `FEISHU_WEBHOOK_URL_US`（另有 DINGTALK_SECRET_US／FEISHU_APP_ID/APP_SECRET/CHAT_ID）；**只核键名未读值**；可达性未测（R6/P3 另授权） |
| 零实施 | ✅ | 无 `scripts/evidence_factory*`／`ops/hermes/evidence_factory*`／`tests/test_evidence_factory*`；crontab、jobs.json、`.env.us` grep 均 **0**；`git diff app/ scripts/ config/ tests/` 空 |
| 预注册未偷改 | ✅ | §7 R1–R5／§8 D1–D6／§12 本轮全文亲读 intact；§15 R0–R6 明示「签批后冻结」、D9=暂不执行、顶部两门声明 ⇒ R0–R6/D1–D9 是 **PROPOSED** 非静默改写，合规 |

### 16.2 攻击点（证伪式，设计/治理风险）

**🔴 A. D4 推荐反转 §8 原案未披露；守卫棘轮/契约测试处理缺失。**
- §8 D4 原推荐=「编排器内独立最小契约（**不动 watchdog 基线/棘轮**）」，备选「扩 D2」注明「代价=触守卫基线，**须另批**」。
  §14.4/§15.8 D4 改推荐**修改** `data_freshness_watchdog.py`（receipt/单槽接线），但 D4 行未披露这是对原推荐的反转，
  也未写基线/棘轮/契约测试处理；§14.4 只说「不动既有豁免语义」，必要但不充分。
- 实锤：watchdog 有棘轮基线（`save_liveness_baseline`「只许减少不许新增」）＋钉死的契约测试
  （`test_watchdog_liveness.py:294` 单槽不告、`:283` 双槽告、`:97/:358` 基线静默）。§14.3 的「job 级 miss_slots=1 覆盖」
  选项与单槽不告契约**直接相抵**（即便做成 per-job opt-in 也须新契约测试＋基线声明）；「receipt 单槽检查」选项新增
  finding 键，按棘轮设计新键即告警（合理），但基线处理须显式声明。
- **要求（二选一，用户裁，不得默认）**：①D4 行显式改写为「反转 §8 原推荐；采纳=授权修改守卫，须同批交付：
  新 finding 键命名＋基线处理声明＋契约测试扩展（含 per-job 覆盖若选）」；或②退回原案（编排器内独立契约，watchdog 零改动）。
- 附带观察：watchdog 自身 cron 行兜底是 raw curl 钉钉（crontab :139 `|| curl …`），不经 Hub——「编排器缺席经 Hub 告警」
  链在 watchdog 自身崩溃时退化为钉钉单通道。既有应急设计，批1a 不改，但 R2 故障注入应补「watchdog 自身缺席」一例
  （§13.4 已列编排器缺席，未列守卫缺席）。

**🔴 B. R1 口径可把「缺口 dossier」算成「已结算」：批1a 可能 R1=100% 而待裁面纹丝不动；首个闭环案例须重锚。**
- 本轮实测（新证据）：14 待裁项中 **11 项有结构化 `recheck_after`**（9 项 @2026-11-21、entry_band_widen @2026-11-04、
  short_funnel_shadow @2026-11-30，**全部已逾期**），3 项无 ADJUDICATED 记录（winner_overnight／conf_tier_guard_shadow／
  da_event_prompt_canary）。结构化死线面是 **11，不是 0**。
- 但 11 项中**仅 entry_band_widen 有 spec+eval+verdict**；其余 10 项是 COLLECTOR_ONLY（有 eval 脚本但跑的是采集不是结算）。
  两种口径分支都须显式警告：
  - **窄资格**（仅白名单 `auto_execute_safe=True` 算 eligible）：R1 分母≈**1** ⇒ 批1a 验的是「管道＋1 个真结算」，**不是结算吞吐**；
  - **宽资格**（缺口 dossier 也算分子「完整 dossier」）：R1 分母=11，但每晚给 10 个结构性无法结算的项产 NO_SPEC 缺口 dossier
    即可 R1=100% PASS，**经济 backlog 一项未减**。
- 这与 §7「对象是编排器可靠性不是经济收益」自洽，但 DEB 未显式警告「**R1 PASS ≠ 待裁面缩小**」，用户易误读为积压已清。
  **要求**：R0/R1 把 `settled_verdict` 与 `gap_dossier` 分列（§13.4 现合并报 `settled_or_dossier`）；R1 表注「gap_dossier 不计经济结案；
  10 项 collector-only 逾期项的 spec/eval 补齐属批1b/逐项另批」；并写明 R1 分母采用哪种资格口径。
- **重锚**：§12.3 曾建议 entry_confirm 自诊断作首个闭环验证案例——本轮证实**不可经 auto_adjudicate 执行**：
  `entry_confirm_forward` 11-05 已重开为 **OBSERVING**（registry :2540–2543，20% 对照臂已落实），非 READY_TO_EVALUATE，
  **不在 14 待裁项内**，有自己的 06:37 settler cron；其覆盖分类是 handoff 现役队列③的独立分析，不是 auto_adjudicate 项。
  批1a P2 单白名单试点应命名 **`entry_band_widen`**（唯一 spec+eval+verdict 项，recheck 11-04 已逾期，settler 可复跑，
  verdict=NOT_ESTABLISHED_KEEP_SAMPLING 按预注册顺延攒样不翻开关——正好检验 D3 人工门）。§15.7 P2 未命名候选，须补。

**⚠️ C. P0-1 修复须保留 read-only 语义（现行顺序是有意设计）。**
- `_classify` 注释明示 2026-10-08 P2 修复：「产物是证据，与脚本文件当下是否存在无关」。read-only 模式 `exec_result=None`，
  rc 分支本就不触发；但「产物须绑定本轮 run_id/data_as_of 否则 STALE_ARTIFACT」若无条件适用，read-only 下**所有历史产物都会变
  STALE**（read-only 没有「本轮」），摧毁主要消费语义。
- **要求**：修复文字显式「新鲜度绑定**仅 execute 模式**；read-only 保留历史产物=VERDICT_ARTIFACT」；回归测试双模式各一例；
  非零退出契约仅 execute 模式，read-only 消费方 rc 语义不变。

**⚠️ D.（已消解）飞书/钉钉存在性**：两键均在（16.1），D7 主备拓扑与配置一致，不构成攻击；仅存在性≠可达性，
真实测试按 R6/P3 另授权。记录为收敛。

### 16.3 收敛点（与本 DEB 同向，非溢美）

- §13–§15 代码主张**全部属实**（16.1 十三行），NEEDS_REVISION_BEFORE_ACTIVATION 自判正确且自我约束（P0 未修不激活）。
- 治理干净：预注册变更走 PROPOSED＋D5 签批＋D9 两门，未静默改写 §7/§8；零实施（文件/cron/jobs/env/git 五面核空）；handoff 已同步。
- §15 把 §13/§14 收敛成可签批设计：R0 覆盖可审计、分母 0=NOT_APPLICABLE、at-least-once 不虚称 exactly-once、
  不伪装 CRITICAL 骗广播、shadow_board 修复不搭车——均与宪章/适应律同向。
- D8 Hermes no_agent 载体有今日实跑凭据（06:35 completed），比新增常驻服务更符合「无料不推/零 LLM」。

### 16.4 对本 DEB 的影响（预注册仍未变）

- §7 R1–R5／§8 D1–D6 原文维持；§15 R0–R6／D1–D9 仍为 **PROPOSED** 待 D5 签批。
- **激活前修订要求 +3**（源自 A/B/C）：①D4 行显式反转披露＋棘轮/契约测试同批交付（或退回原案）；
  ②R0/R1 分列 settled_verdict/gap_dossier＋「R1 PASS≠backlog 缩小」表注＋P2 试点命名 entry_band_widen；
  ③P0-1 修复分模式＋双模式回归测试。
- 上述修订属「签批前文字完善」，**不构成预注册变更**（尚未冻结）；D5 签批时须连同本轮修订要求一起签。
- 本轮只读：未写代码/config/cron/env/注册表/Hermes job，未重启，未发真实推送，未 commit。

### 16.5 可复现凭据（本轮只读）

- `python3 scripts/auto_adjudicate.py --dry --json-only` ⇒ pending_count=14／COLLECTOR_ONLY=13／VERDICT_ARTIFACT=1
  （entry_band_widen，NOT_ESTABLISHED_KEEP_SAMPLING）／with_spec=[entry_band_widen]。
- 结构化死线面：`from app.playbook.shadow_registry import ADJUDICATED` 对 14 项逐条 ⇒ 11 项有 recheck_after
  （9@11-21／entry_band_widen@11-04／short_funnel@11-30），3 项无记录；14 项 status 均 READY_TO_EVALUATE。
- `crontab -l` ⇒ shadow_board `15 6`／watchdog `25 6`（:139 `|| curl` 钉钉兜底）／entry_confirm `37 6`／breakeven `38 6` timeout 1800／
  exit_staging `39 6`／thesis `56 6` flock+900；无 auto_adjudicate/evidence_factory 行。
- `cmp ops/hermes/review_bundle_carrier.py /root/.hermes/scripts/review_bundle_carrier.py` ⇒ 一致；jobs.json 三 job no_agent enabled；
  `sqlite3 mode=ro executions.db` ⇒ e86cd69ed2be 今日 06:35:19→06:35:31 completed。
- `grep -n 'def test' tests/test_watchdog_liveness.py` ⇒ :283 双槽告／:294 单槽不告／:97、:358 基线静默；`save_liveness_baseline` 棘轮规则原文。
- `.env.us` 仅键名 grep（未读值）：DINGTALK_WEBHOOK_URL_US／FEISHU_WEBHOOK_URL_US 均在；`grep -c EVIDENCE_FACTORY .env.us`=0；
  `grep -c 'evidence_factory\|auto_adjudicate' /root/.hermes/cron/jobs.json`=0。
- `git diff --stat -- app/ scripts/ config/ tests/` 空；`ls scripts/evidence_factory* ops/hermes/evidence_factory* tests/test_evidence_factory*` ⇒ No such file。
- 锚点亲读：auto_adjudicate :95–130/:240–266；criteria_status :105–122；criteria_spec :54/:67；
  app/playbook/shadow_registry :182–206/:494–512/:845–875/:2540–2543；shadow_board :920–940；hub :60–80；
  notifier/feishu :159；data_freshness_watchdog :180–215/:470–510。

---

## 17. 公开先例对照轮（2026-12-10，用户「请基于这个目标搜索是否有公开的类似的框架、逻辑、产品能够实现」，只读检索）

> 方法：公开网络检索＋一手来源核验（GitHub/官方文档/arXiv/厂商博客）。对象=本 DEB 目标闭环
> （每笔证据→自主假设/证伪→冻结判据前瞻→自动结案→人工门作动）。**结论：架构已被公开系统独立验证，
> 但无单一产品可原样套进单账户 SIM playbook；批1a 结算纪律是真定制件，批2 可借三个公开模式。**
> 本轮不改变 §7/§8/§15 预注册与 D1–D9，仅供 D6/批2 设计参考。

### 17.1 对照表（系统｜公开机制｜映射本 DEB｜缺口）

| 公开系统/产品 | 机制（一手核验） | 映射本 DEB | 缺口/为何不可原样采 |
|---|---|---|---|
| **AgonAlpha**（arXiv 2608.11250, 2026） | 搜索**冻结研究工件**（假设/表达式/平台证据/理由/复核态）；fresh-context 对抗复核员可重跑＋否决；pending-aware 并行预算（MCTS）；**外部评估器 WorldQuant BRAIN**（不可改实现/本地重算/放宽失败门）；完整公开证据 trail；选择风险审计引 White/Hansen/Harvey/Bailey | ≈§15 全部架构轴：候选卡冻结/独立证伪复核/五槽预算/冻结判据改=重裁/落档可复现/HLZ-FDR | 评估器=BRAIN 平台（截面公式 alpha），非本仓 DB/可成交性/费/挤占；60 投 17 SPECTACULAR 有 regime 依赖＋选择压力 |
| **RD-Agent(Q)**（microsoft/RD-Agent, 开源） | 5 LLM 单元闭环 Specification→Synthesis→Implementation→Validation→Analysis；**Analysis 诊断失败→下一假设**；因子按 IC 相关对 SOTA 库去重；Thompson 采样 bandit 排下一轮；每轮假设/实现/结果持久化；train/val/test LLM cutoff 前置；<$10/工作流；Qlib 回测 | ≈批2 假设生成＋「失败改变下一轮问题」成功标准＋同轴查重＋证据账本 | **环内无人工门**（自动接受 SOTA＝触 G5/D3）；Qlib 回测≠可成交扣费净（§12 攻击A）；无预注册冻结/FDR；日线因子/模型非事件驱动退出 |
| **WorldQuant BRAIN**（平台） | 提交门：Sharpe>1.25∧Fitness>1∧self-corr<0.7∧production-corr∧sub-universe Sharpe∧turnover∧权重集中；OS 资格＋OS tracking | self-corr<0.7≈同轴查重；sub-universe≈跨月/跨域稳健；OS≈前瞻影子先行 | 闭平台；截面公式 alpha；外部评估器≠本仓账本；不可复用其数据/模拟/门 |
| **TFX Evaluator＋MLflow Registry**（开源） | Evaluator：EvalConfig value+change threshold 对 baseline→「blessed」→Pusher 推生产；LatestBlessedModelStrategy；Registry：@champion/@challenger alias、Staging→Production、RBAC 审批 | ≈auto_adjudicate 冻结判据＋verdict＋D3 人工晋升（本仓已是手搓版） | TFX Pusher 自动推 blessed（人工门在写 EvalConfig）；本仓 D3 逐项人工翻更严；批 ML 模型生命周期非每笔经济结算 |
| **Statsig Warehouse Native／Eppo**（产品） | 假设→scorecard 指标→Pulse 分析；CUPED/sequential/switchback；protected rollouts/holdouts/mutual exclusion；仓内计算留审计 | ≈R0–R6 读数编排＋五槽/一次一变量（mutual exclusion）＋覆盖门 | 产品 A/B 非交易；无费/可成交性/挤占语义；**无「结算器自身静默死亡」检测＋棘轮基线 watchdog** |
| **QuantRocket／Moonshot**（产品） | 回测 vs 实盘 overlay＝implementation shortfall；「看哪些交易错过了」 | ≈§12 攻击A 候选层→成交层桥/执行丢失归因 | 无自主假设环；需自接本仓账本 |
| **mlfinlab／DSR／PBO／HLZ**（开源库/论文） | CSCV/PBO、Deflated Sharpe、Harvey-Liu-Zhu haircut、White Reality Check、Hansen SPA | ≈edge_discovery_screener HLZ t≥3＋批2 FDR 预算 | 是数学库不是编排；需自接 |
| **AlphaEvolve／OpenEvolve**（DeepMind, GA 2026-07-09＋开源） | 进化代码环＋**用户自备确定性 client-side evaluator** 返回标量；Define→Measure→Optimize→Apply；JetBrains：「工程师仍拥有基准/复核/发布决定」 | ≈RSI 哲学＋人工门（评估器/发布归人） | 前提=廉价确定评估；LLM 生成代码 Docker 沙箱仍不可全信；非交易结算 |
| **Darwin Gödel Machine**（Sakana, 开源） | 自改代码＋基准实证代替证明＋archive 血缘＋沙箱人类监督；SWE-bench 20→50% | ≈「实证验证门控自我改进」＋可追溯落档 | 评估器=廉价基准；改进自动入档（非逐项人工）；非市场 |
| **AI Scientist v2**（Sakana, Nature 2026） | 端到端 idea→实验→论文→自动审稿；首篇全 AI 论文过人类双盲评审；~$15/篇；agentic tree search | ≈「假设自行走到结案＋人类终审」 | 评估=论文审稿非经济结算；ARI 评测示显著局限 |
| **Robot Scientist Adam**（2009, 生物） | 假设→实验→重构假设闭环；1000+ 实验/20 假设/12 确认；人工手验 | ≈闭环科学发现原型（概念祖先） | 域=酵母/硬件；实验廉价快速 |
| **StrategyQuant X**（商业） | 遗传演化生成策略＋8 类 Monte Carlo 稳健性＋walk-forward＋retester＋人工导出实盘 | ≈自主生成＋稳健性门＋人工晋升（消费品） | **官方博客自认 OOS 在遗传演化中非 untouched（污染）**；仅回测无前瞻结算纪律/每笔账本 |
| 其他自主因子挖掘 | AlphaForge(AAAI2025)/AlphaJungle(MCTS)/FactorMiner(自进化记忆)/Chain-of-Alpha/Alpha-R1 | 批2 假设生成参考 | AgonAlpha 批其=作者自控管线（评估器在被设计系统内） |

### 17.2 诚实底线（为什么不能原样套）

1. **共同物理前提**：公开 RSI 系统都假设评估廉价/快速/确定（基准/代码任务/平台模拟器）。本仓评估器是噪声市场
   （~7 笔/日、sd≈231bps、MDE80 10bps≈600 交易日，§2 已付学费）。**无公开系统推翻此下限。**
2. **公开系统自动接受改进**（RD-Agent SOTA／DGM archive／AlphaEvolve program DB／TFX Pusher）＝适应律 G5/D3 禁止的
   无人值守作动。**本人工门不是落后，是对噪声＋真金白银的正确适配。**
3. **无公开产品做本仓批1a 三件**：每笔证据账本（SKIP/确认未交易/迟成交/仍持仓/缺账分离，未知≠0）＋结算器自身静默死亡
   检测（棘轮基线 watchdog）＋零行为变更/无料不推/outbox at-least-once。批1a 是真定制件。
4. AgonAlpha SPECTACULAR＝BRAIN 2019–2023 窗＋OS tracking，regime 依赖；17/60 是选择压力下成功率非无偏期望。

### 17.3 建议（借什么、不借什么；供 D6/批2 参考，非实施）

- **不买/不接平台**；批1a 保持定制（结算纪律无公开等价物）。
- **批2 借三个公开模式**：①RD-Agent Synthesis→Implementation→Validation→Analysis 反馈结构（仅研究侧，剥离自动 SOTA
  接受，加预注册冻结＋FDR＋前瞻 SIM）；②BRAIN self-corr 查重＋sub-universe 稳健＋OS 门逻辑（映射同轴查重/跨月一致/前瞻）；
  ③TFX blessing 契约词汇（EvalConfig≈CriteriaSpec，blessing≈verdict，Pusher 人工门≈D3）。
- **可选**：RD-Agent(Q) 当研究侧假设生成器喂预注册管线（<$10/轮），但必须解决 weekly_proposer 死因——**有消费者**
  （喂 DEB/预注册，非推钉钉无人读）。
- **参考语料**：AgonAlpha 公开 60 条完整 trail（prompts/decisions/reviews/platform evidence/expressions）可作批2 候选卡 schema 参考。
- **执行丢失桥**：参考 QuantRocket backtest-vs-live overlay 补 §12 攻击A 候选层→成交层 glue。
- 本轮只读检索：未写代码/config/cron/env/注册表，未重启，未 commit。

### 17.4 来源（一手核验）

- AgonAlpha: arxiv.org/html/2608.11250v1（§1/§5/§6，Table 1/3）
- RD-Agent: github.com/microsoft/rd-agent；arxiv.org/html/2505.15155v2（§2.4/§2.5/D.5）
- BRAIN: worldquant.com/brain/iqc-guidelines（OS 资格＋相关测试）；AgonAlpha Table 3 门套件＋self-corr 0.6321/0.70；
  社区门限 Sharpe>1.25/Fitness>1/self-corr<0.7（gentlecactus/quantt/scribd，二手一致）
- TFX: tensorflow.org/tfx/guide/evaluator（blessing/EvalConfig/LatestBlessedModelStrategy）
- MLflow: mlflow.org/docs/latest/ml/model-registry（alias/stages/RBAC）
- Statsig: docs.statsig.com/statsig-warehouse-native/introduction（Pulse/scorecard/protected rollouts/holdouts/mutual exclusion）
- AlphaEvolve: cloud.google.com/blog/products/ai-machine-learning/alphaevolve-is-available-for-everyone（GA 2026-07-09，
  Define/Measure/Optimize/Apply，client-side evaluator，JetBrains 引语）；github.com/google-deepmind/alphaevolve（Apache，Docker 沙箱，非官方产品）；
  OpenEvolve: github.com/algorithmicsuperintelligence/openevolve
- DGM: sakana.ai/dgm（实证/archive/沙箱监督，SWE-bench 20→50%）
- AI Scientist v2: sakana.ai/ai-scientist-nature；nature.com/articles/s41586-026-10265-5；github.com/sakanaai/ai-scientist-v2
- Adam: insight.kellogg.northwestern.edu/article/meet-adam-scientist-who-never-sleeps（1000+ 实验/20 假设/12 确认）
- StrategyQuant X: strategyquant.com/blog/how-to-build-algorithmic-trading-strategies-that-survive-live-markets（OOS 污染自认）；/blog/robustness-tests-and-analysis
- QuantRocket: quantrocket.com（backtest vs live overlay/implementation shortfall）；github.com/quantrocket-llc/moonshot
- 其他因子挖掘: AlphaForge arxiv 2406.18394／github dulyhao/alphaforge；AlphaJungle arxiv 2505.11122；FactorMiner arxiv 2602.14670；
  Chain-of-Alpha 2508.06312；Alpha-R1 2512.23515
