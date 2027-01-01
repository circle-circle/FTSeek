# 议题：Anthropic「四种 ambition（高度/深度/广度）」对 FTSeek 交易链路的适用性

- 版本：**v2（2026-12-26，含 RFC-192 撞车修正）** — v1 的"首选做组合层 gap 排序影子"已撤回，证伪源 = `docs/decisions/RFC-192-fewer-larger-trades.md`（⛔ VOID）§10.2/§10.3/§11.4
- 状态：**待决策**（多 agent 独立复审已收敛：hermes / claude-code / codex 三方 → B＞C＞A′，只保留 B）；B 的预注册已出：`docs/decisions/RFC-233-challenger-claim-checks.md`（待签，阶段 0 只测不判）

## 背景

外部来源：Anthropic 工程经理 Felix Rieseberg 2026-10-13 博客《How to be more ambitious: A tutorial for humans with models》。中文媒体转述为"高度/深度/广度三步"，原文实为四种：Speed（略）、Altitude、Depth、Range。
原文自陈边界：对开放创作类效果差；"Claude, go make money" 2026 年不成立 —— **是给人用的提问法，不是让模型预测更准的魔法。**

| 维度 | 原文要求 |
|---|---|
| Altitude 高度 | 要 outcome 不要 task；自问"目标背后的目标"；连交付形式本身也要质疑 |
| Depth 深度 | 按领域顶级专家的**工具和方法**做事；设"不合理"目标；把"大家都知道"的当假设对抗检验；**用外部裁判，不让模型自己判** |
| Range 广度 | 名词换动词；跨领域小队（分析师/记者/编辑 + 红队：做空/法证会计）**实际做该领域的动作** |

## 目标

1. 三条对 FTSeek 的 LLM 链路（DA 分析师 / 证伪官 / UE / 复盘）有没有真增量，落在哪一条？
2. 若有，先做哪条、判据是什么、失败长什么样？
3. 哪些已被既有裁决封死、不得重提？

## 立案前强制检查（P0.5）

- [x] **同轴既有影子枚举**（`app/playbook/shadow_registry.py` 133 个注册项，grep 关键词 gap/排序/top/claim/断言/base/统计）：
  - `追涨极端缺口门 (aligned_gap≥5%)`（:1652）— 本题"组合层 TopN"与其人群不同（门 vs 选择）。
  - `影子组合 (全门被拦指令反事实 P&L 台账)`（:4421）— 选择 ≠ 拦截。
  - **在册另有一条不在 REGISTRY 的只读台账**：`scripts/gap_rank_attribution.py` → `data/shadow/gap_rank_attribution.jsonl`（76 天，差额笔均 +8.42，日聚类 t=2.70；Hermes cron `fcec2b6482b6` 在跑，RFC-192 §11.2 已确认）。
  - grep claim / 断言 / tripwire / base-rate 条件分桶 ⇒ **0 个注册项**（B、C 在册无同轴影子）。
- [x] **既有裁决碰撞普查（v2 补全，v1 漏了最关键的 RFC-192）**：
  - **`RFC-192`（禁止跳空单 + 名义 ×2）⛔ VOID**，三条作废理由（§11.4 最终处置）：
    1. 证据字段 `entry_gap` 是**开盘跳空** `(today_open−prev_close)/prev_close`（`playbook_service.py:2131`），DA 在 **08:00 ET 出卡时该价格不存在** ⇒ "事前筛选"物理不可实现；
    2. C1 抬帽 = RFC-191 Option C，已撤；实测只 29% 的笔顶帽；
    3. 主推臂 A 实盘口径 **日聚类 t=+0.68**、大亏率 3.5%、单日最大占比 70% ⇒ 自证过不了它自己 §5 的三道门。
    - 重启门槛（写死）：`entry_gap` 覆盖率 **≥95%（现 86%）** + 执行层 record-only 影子满 20 交易日 + 阈值按实盘口径重标。
  - `DEB-20261106 §43/§44`：`|跳空|` 最小 TopN 日内配对 +$10.67/笔、t=2.73、安慰剂 99 分位 —— **但同一口径在 RFC-192 §10.3（加费用/分时代/实盘口径）重算为 t=0.68~0.76，且保留组 +$866 里 2026-08 一个月占 136%**。
  - `DEB-20261114 selection-discrimination`：DA panel score 逐日 rank IC = −0.006/+0.015/+0.010（t<0.3）；18 个结构化子信号 |IC|≤0.11（t<2）⇒ 已无横截面选择力。
  - `DEB-20261225 §11`：K4 只能写"**没有找到足以设门的稳定特征**"，不得写"没有可分特征"；原 §5"前3笔"实现有错。
  - C8–C18：方向命中 ≈50% 已封。

## 数据与实证（2026-12-26 复算，命令见文末）

| 口径 | 值 |
|---|---|
| 近 10 交易日 `playbook_instructions` | 139 条 / 触发 118 / 执行 49 = **13.9 / 11.8 / 4.9**（executed/triggered 41.5%）|
| A10 口径已平 `trade_records` | **1,083 笔**（外部材料写 1,074，时点差）|

**已跑过的候选集排序回放** `scripts/da_crosssection_replay.py`（17 日，10-08→11-06）：

| 选择方式 | 17 日合计 | 日均 |
|---|---|---|
| 模型看候选表选 3 只 | −$1,044.52 | −61.44 |
| 机械规则：\|跳空\| 最小 3 只 | −$107.17 | −6.30 |
| 当日全体（不选择） | −$1,224.88 | −72.05 |

模型选比"不选"好 +$10.61/日（17 天仅 5 天为正），比机械规则差 ≈$55/日。

**已有基础设施（grep 实测）**：

- 生产 DA prompt 在 skill 仓 `/root/.hermes/skills/deep-stock-analysis/scripts/llm_synth.py`；`app/llm/prompts/deep_target_analysis.py` 自 2026-07-25 死代码。
- 已有 per-symbol `股性档案`（:2490）、论据类型 IC 有效性提示（:2318）、`invalidation_triggers` 已是**机器可核**纯数字+阈值（metric 限 收盘价/量比/5日涨跌/盘前涨跌幅），下游 `tripwire_checker_enforce: false`（`config/unified_config.yaml:1630`）⇒ 影子。
- 同文件 :1783 记录"标的级历史胜负对下一笔无预测力" ⇒ 条件 base rate 必须先证明桶自身有预测力。
- `gap_rank_attribution` 台账（76 天）存在但在跑 Hermes cron，且 entry_gap 覆盖率 86% 退化中（RFC-192 §11.2）。

## 可选方案（v2 重排）

### A' · 组合层选择：**不做新案，只守 RFC-192 写死的重启门槛**

- v1 方案 A（"把 |跳空| 最小 TopN 做成组合层影子"）**撤回**：同轴台账已存在（gap_rank_attribution 76 天）；主证据 t=2.73 已在 RFC-192 §10.3 重算为 t≈0.68；且字段是开盘跳空、DA 出卡时不可得。
- 剩余可做的只有门槛本身：补 `entry_gap` 覆盖率 86%→≥95%（这是数据卫生，不是新策略）。
- 优点：不做错事；缺点：不产生新收益。

### B · 挑战者断言由代码核销（Depth + 外部裁判）

- 要求 challenger 每条 bear/bull 论据挂 `{metric, operator, value, deadline}`（复用 `invalidation_triggers` 枚举），结算日由脚本判真假，落 record-only 表。
- 增量：把"事后结算才知对错"提前为当期可判；在册无同轴影子。
- 风险：模型为凑格式编造无关可核断言（floor 效应）⇒ 先测覆盖率/可核率/准确率，不设门。

### C · 跨领域离线 review + 复盘三问（Range + Altitude）

- 每周一份只读离线清单（统计学家 n/MDE、做空研究员、微观结构 spread/费/借券各按自己的动作），与现有复盘对照。
- 复盘 prompt 改三问：变了什么/为什么 → 最紧急 3 个决策+正反论据 → 这个复盘形式本身怎么改。
- 风险：收益只能计"待裁决策项/盲区条目数"，**不是钱**，易成仪式。

### D（明确不做）

- 让模型更大胆给方向（C8–C18 已封）。
- 重开 gap 选择轴（RFC-192 VOID，重启门槛未满足）。
- 为 Range 新建并行链路/新影子注册表。

## 关键分歧（待复审填）

1. **在 RFC-192 VOID + DA 侧无横截面 + rank IC≈0 的三重前提下，"Altitude（做哪几笔）"这条还有没有可行的落点？** 还是只能承认：选择只能是执行层、且证据不足。
2. **B 是否真优于现有证伪官**：现有 challenger 是另一个 LLM（三级链），"外部裁判"是否只有代码核销才算。
3. **C 是否会被判为仪式**（无经济判据）。
4. **是否遗漏了第 5 条**（更便宜的 Depth 落点：如把已存在但未被消费的统计直接喂给模型；或有计算无执行的消费端缺失）。

## 决策

- 选择方案：**B（挑战者断言由代码核销，record-only）**，且**复用现有 `scripts/tripwire_checker.py`**，不新建核销链路。
- 决策依据：三方复审收敛（hermes / claude-code / codex 均 B＞C＞A′、只保留 B）。B 是三者中唯一 record-only、可逆、由外部代码结算、能直接以覆盖率/可核率/准确率证伪的项；且 in册 0 同轴影子。
- 保留空间：C（跨领域离线 review + 复盘三问）与 A′（RFC-192 重启门槛）列为后续，不并行开工。
- 未决：C 的"待裁决策项"口径须先预注册（防凑数）；B 的结算口径（交易日 deadline、费用计法）与 n≥30 的 MDE 须先预注册。
- 待办责任人/截止时间：待用户裁定后填。

## 执行项

- [x] 出 B 的预注册文档：`docs/decisions/RFC-233-challenger-claim-checks.md`（2026-12-26，待签）
- [x] 实施 阶段 0（2026-12-27）：challenger `claim_checks` 字段 + `scripts/challenger_claim_checker.py`（只读）+ 12 tests + crontab `10 5 * * 2-6`（ET 16:10）→ 见 RFC-233 §10

## 验证项

- [ ] B：断言覆盖率 / 可核率 / 核销准确率；预注册判据与 n≥30(MDE) 后，先 record-only，不设门。
- [ ] B（前置风险）：现有 `tripwire_checker` 近期待检 **0 条**（log 2026-12-25 "待检 0 条 · enforce=False"），须先证明 challenger 能稳定产出可核断言样本；DB 10 条 `TRIPWIRE_INVALIDATED` 属 2026-08-26～09-02 历史，不替代当期覆盖率。
- [ ] C：产出里"可直接进待裁队列的决策项"数（口径先预注册），不比现有复盘差才留。
- [ ] A'：`entry_gap` 覆盖率 ≥95% 才谈重开（RFC-192 门槛原文，另需 20 交易日影子 + 实盘口径重标）。

## 讨论记录

### 第 1 轮：hermes（v2 自查）

- 立场：**撤回 v1 的首选 A**。证伪源 RFC-192（VOID）§10.2/§10.3/§11.4：字段是开盘跳空、DA 出卡时不可得；同一口径加费用/分时代重算 t≈0.68；保留组收益 136% 来自 2026-08 单月。同轴台账 `gap_rank_attribution` 已在跑 76 天，v1 未查即提"新建"= 违反 P0.5。
- 修正后排序：**B（挑战者断言核销）→ C（跨领域离线 review + 复盘三问）→ A'（只守门槛）**；D 不做。
- 自评最大风险：B 的"外部裁判"可能退化成格式合规；C 无经济判据。

### 第 1 轮：claude-code（详见 `patches/REVIEW-20261226-claude-code.md`）

- 复算数字一致（17 行 / −1044.52 / −107.17 / −1224.88）。RFC-192 引用忠实。
- 指出 B 应**复用 `tripwire_checker`** 而非新建；C 须补对照与停止线、按决策项计数会激励凑数（须盲比质量）。
- 关键风险：现有 `tripwire_checker` 近期待检 0 条 ⇒ B 须先证明 challenger 能稳定产出可核断言样本。
- 排序：**B＞C＞A′**；只保留 B。

### 第 1 轮：codex（详见 `patches/REVIEW-20261226-codex.md`）

- 复算数字一致；指出 `enforce=false` 只证明"未强制"、不等于"有 record-only 产出"（须另证记账真有产出）。
- 补三条遗漏：B 的结算口径（交易日 deadline/费用计法）与 n≥30 MDE 未预注册；A′ 覆盖率 86%→95% 无负责人/无验收 SQL。
- 排序：**B＞C＞A′**；只保留 B（复用现有 tripwire_checker，不另造设施）。

### 收敛记录

| 项 | hermes | claude-code | codex | 收敛 |
|---|---|---|---|---|
| 17 日回放数字 | 一致 | 一致 | 一致 | ✅（首轮"文件缺失"系 Hermes 简报路径笔误，已撤回）|
| A（gap 选择新案） | 撤回 | 不适用 | 不适用 | ✅ 不做，只守 RFC-192 门槛 |
| B | 首选 | 首选 | 首选 | ✅ **只做 B，复用 tripwire_checker** |
| C | 次 | 次 | 次 | 后续，先预注册口径 |
| A′ | 仅门槛 | 仅门槛 | 仅门槛 | 后续 |
| 新增遗漏 | — | tripwire 待检 0 条 ⇒ 样本不足 | 结算口径/MDE 未预注册；覆盖率无验收 SQL | ✅ 写入验证项 |

## 复算命令（可复现）

```bash
cd /opt/ftseek/FTSeek-US
sqlite3 -header -column data/ftseek_us.db "select date,count(*) n,sum(triggered) trig,sum(executed) exe from playbook_instructions where date>='2026-12-11' and date<='2026-12-24' group by date order by date;"
sqlite3 data/ftseek_us.db "select count(*) from trade_records where exit_price>0 and trade_date>='2026-07-01' and coalesce(data_quality,'') in ('clean','real') and coalesce(source_type,'') not in ('POSITION_SYNC','MANUAL');"
python3 -c "import json;rows=[json.loads(l) for l in open('data/shadow/da_crosssection_replay.jsonl')];print(len(rows),sum(r['net_pick'] for r in rows),sum(r['net_mech'] for r in rows),sum(r['net_all'] for r in rows))"
grep -n "tripwire_checker_enforce" config/unified_config.yaml
tail -3 logs/tripwire_checker.log
sqlite3 data/ftseek_us.db "select count(*) from playbook_instructions where skip_reason='TRIPWIRE_INVALIDATED';"
venv/bin/python scripts/gap_rank_attribution.py --summary | tail -5
sed -n 1,20p docs/decisions/RFC-192-fewer-larger-trades.md
sed -n 514,560p docs/decisions/RFC-192-fewer-larger-trades.md
```
