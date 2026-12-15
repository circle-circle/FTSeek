# 议题：DA 准入门三条 record-only 通路的口径澄清 —— 撤销「接线缩仓」提案，只余死标签清理与 pattern 展示口径两项

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

> 本 DEB **不含任何代码改动**。核心结论是「撤销一个提案 + 澄清两条通路」，
> 唯一待裁项是 §5 的两件小事，均非收益杠杆。

## 背景

2026-12-11 DA 产出 16 空 / 3 多 / 7 观望（方向内 84.2% 空）。复核时先报「准入门在放大空头
（18 条准入中 16 条引用 SHORT-赚钱 pattern，89%）」，随后自查发现该断言的因果含义错误，
再查判据字典发现**核心机制早已被 D3 裁决**。本 DEB 登记这次误判的完整证据链与更正，
避免后续 agent 重复踩同一个坑。

### 误判链（按纪律留痕，不删）

1. 第一轮：把「pattern 引用频率 89%」读成「门在放大空头」。
2. 第二轮自查：发现 tier 判定式不含 `quality_score`，更正为「record-only」，
   但同时提出**批1「把 tier size 改成上限 `min(tier_size, soft_hint)`」**——此提案错误。
3. 第三轮（本 DEB）：查 `docs/ADJUDICATED-CRITERIA.md` 发现 **D3 已明文裁决**
   `quality_score` 不 gating 任何决策、是测量字段，且明文警告
   「任何『把 X 升级为 quality_score 扣分项』的提案都是假修复」。
   批1 正属此类，且另有独立证伪（§3）。**批1 撤销。**

**流程教训**：断言「某门在放大/压制某方向」之前必须先查判据字典与注册表，
而不是从 reason 文本的出现频率反推决策权重。reason 是展示层，不是判定层。

## 目标

1. 把三条通路的真实消费关系钉死（代码 + 实证双证）。
2. 撤销批1，并给出撤销的独立理由（不依赖 D3 也成立）。
3. 登记两项未被既有裁决覆盖的小事，供用户裁。

## 立案前强制检查（P0.5）

### 同轴既有影子枚举（grep `app/playbook/shadow_registry.py`，非凭记忆）

| id | 与本题关系 | 本 DEB 增量 |
|---|---|---|
| `da_blocked_cf` | **同轴同人群**：DA 门被拦方向性信号前瞻，数据源 `da_gate_decisions.jsonl` + `replay_bars_daily`，判据字典 B14，cron `15 6 * * 2-6` | **零新增测量**。本 DEB 只复-read 其 2026-12-12 06:15 产物 + 做一个标注 EXPLORATORY 的 G1 子集切片 |
| `confidence_tier_gate` | 同轴（入场侧分数→结局），已裁 KEEP_SHADOW | 零新增。引用其 `welch_t=1.43<2.0 ⇒ 不许当门用` |
| `meta_label_shadow` | 同族，已 KILLED（入场侧特征无排序力，「只是少下注不是选样」） | 零新增，引用 |
| `risk_size_tier_shadow` / `risk_size_tier_forward` | 仓位分层轴 | 不触碰。本题不提案改仓位分层 |
| `ue_tier_gate` / `conf_tier_guard_shadow` | UE 侧 / conf 守卫 | 不同人群，不触碰 |

### 既有裁决/判据撞车普查

| 条款 | 内容 | 对本 DEB 的约束 |
|---|---|---|
| **D3** | `quality_score` 不 gating 任何决策，是测量字段；「扣分了却照样 PASS」是设计内非死门；**任何把 X 升级为 quality_score 扣分项的提案都是假修复**；唯一有效改动落点是 tier 链（= 行为变更，须影子 + 用户裁，且先过 C8） | **批1 撤销的直接依据**。本 DEB 不提案往 `quality_score` 写任何新扣分项 |
| **C12** | 恒真红线：不得以「加深 DA/UE 分析质量」降低「入场即错」，含 confidence/decision_conf/risk_reward/ok_dimensions/model_used/vol_bucket 六类分析产物字段建门或提配额；8/8 轴全否决 | 禁止把 tier/size_hint 接进 sizing 或 gating |
| **C8** | 高基率负面标签做入场否决已被证伪 | 若将来动 tier 链须先过此红线 |
| **B14** | `da_blocked_cf` 主窗 T+1 判据（±0.15% 费用线 + 单侧符号检验 p≤0.05，T+3/T+5 只披露不参裁） | G1 是否该动，只看此判据与其 2026-10-17 预注册分方向拆分 |
| **C1** | 退出参数冻结，变更预算 0 | 本题不触碰任何退出参数 |

**结论：本题不构成新立案轴。** 本 DEB 是「误判更正 + 两项未覆盖小事」的登记。

## §1 三条通路的真实消费关系（代码 + 实证）

### 1.1 `quality_score` —— 测量字段（D3 已裁，此处只补实证）

- 判定式 `signal_gate.py:428-436`：tier 只由 `score`（LLM 评分）+ `_decision_conf`（辩论一致度）决定。
- `quality_score` 落点：`signal_gate.py:537` result dict、`:560` 日志、
  `ic_writer.py:262` 落库、`pipeline.py:1857` 供 alpha_backfill 按 gate 分组算 IC。**无任何比较/gating**。
- 代码自注：`llm_synth.py:3503`「quality_score 对 PASS/BLOCK 影响恒为零（判定链无该字段）」；
  每条 reason 尾部明文「纯标的分析不计 RR/pattern/claim-IC/历史」。
- 独立同向读数（`da_blocked_cf_latest.json` 的 `by_quality_t1`，被拦人群）：
  `le30` n=139 mean **+0.379%** / `31to60` n=201 **+0.128%** / `gt60` n=41 **+0.489%** ⇒ **非单调**。

### 1.2 `position_size_hint` —— **全链零消费的死标签（未被 D3 覆盖，本 DEB 新登记）**

- 主仓 `app/` 全量 grep：**唯一命中** `app/playbook/pipeline_parts/bridge_adapters.py:185`（透传），
  **无任何消费方**。
- 真实 sizing SSOT = `app/playbook/instruction_generator.py:37 compute_position_size`：
  `size = risk_base × risk_pct × regime_mult × water_mult × conf_factor / |entry − SL|`，
  受 `max_position_pct` 与 `risk_cap_usd` 截断。**入参里没有 tier / quality_score / size_hint**。
- 仓内既有立场：`tests/test_ue_planned_preview.py:305 test_no_position_size_hint_fabricated`
  明文禁造这个键名——「它既不是执行侧的真列名（position_size），也不带任何 basis」，
  真股数预估必须走 `size_estimate + size_basis`。
- 实证：2026-12-11 全部 18 条准入的 `position_size_hint` 严格等于 tier 映射
  （优→normal / 良→small / 中→tiny / 差→tiny），与软提示无关。

### 1.3 `recommended_exit` / `recommended_hold` —— 零消费

- `app/` 全量 grep：**零命中**；bridge 字段表（`bridge_adapters.py:170-187`）不带这两个键。
- 即 gate 的「推荐退出方式」不进出场引擎。**本题不触碰出场（C1）。**

## §2 G1 破位硬买门：不动（既有仪器读数）

唯一活着的非对称硬门：`scanner_direction == "bearish" and direction == "BUY"` → tier=SKIP
（`signal_gate.py:451-453`，2026-07-22 用户B 批；bullish+SELL_SHORT 明确不拦）。
历史触发 253 次（2026-07-23…12-07），12-07 一次，**12-11 零次** ⇒ 当日偏空与它无关。

`da_blocked_cf` 产物（2026-12-12 06:15，只读复-read，未重跑）：

| 读数 | 值 | 判据 |
|---|---|---|
| B14 主判 | n_eval=381，T+1 mean **+0.258%**，p_over 0.5 / p_under 0.5408 | **KEEP_SAMPLING** |
| 预注册分方向（窗 ≥2026-10-17）BUY | n=137，WR 56.2%，mean **+0.121%**，p_over **0.0857** | **KEEP_SAMPLING**（未越 +0.15% 费用线且不显著）⇒ **不构成开门依据** |
| 预注册分方向 SELL_SHORT | n=8 < 50 | KEEP_SAMPLING（攒样中） |
| 一致性披露（不参裁） | T+3 −0.135% / T+5 **−1.25%**（p_under 0.0008） | 长窗方向为负 |

**G1 子集切片（EXPLORATORY，未预注册，不得作裁决/调阈依据）**：
按 `(trade_date, symbol, direction)` 回join gate 行取「破位硬买拦截」子集，n=232（253 中 21 笔删失）：

- T+1 mean +0.248% / **median −0.072%** / WR 49.6%；剔 top3 后 mean +0.226%
- **日聚类（67 日）mean +0.06%，t=0.11** ⇒ 交易加权均值由单笔 +47.67% 离群值驱动，按日等权后效应消失
- T+3 mean +0.015% / T+5 **−1.375%**，WR 41.8%

⇒ **无证据表明 G1 在亏钱。不动。** 裁决只看 B14 与预注册分方向拆分，本切片只作披露。

## §3 批1 撤销：两条独立理由（任一成立即撤销）

**理由一（治理）**：D3 明文「任何把 X 升级为 quality_score 扣分项的提案都是假修复」；
C12 恒真红线禁止分析产物字段建门。批1 把 tier/软提示接进 sizing 属同族。

**理由二（机制，独立于 D3 也成立）**：批1 想实现的「cautious 缩仓」意图
**早已在真实 sizing 路径里实现，且更激进**：

```
app/playbook/pipeline_parts/instruction_builder.py:87
_regime_multiplier = {"RISK_ON":1.0, "CAUTIOUS":0.5, "RISK_OFF":0.3, "NO_TRADE":0.0}  # 未知默认 0.5
```

2026-12-11 regime=risk_off ⇒ `regime_mult=0.3`，风险预算已砍到三成。
把 size_hint 再接进去会：①与 `regime_mult` **重复计权**同一个 regime 信号；
②接入一个已被 8/04 回测与 C12 判为无区分度的信号。

**因此「两条缩仓控制是死路」这一表述也需更正**：死的是**标签**，不是风险控制。
真实风险控制（regime_mult / water_mult / max_position_pct / risk_cap_usd）一直在生效。
12-11 实际成交 2 笔（CAT 7 股 @$531.62 / UBER 64 股 @$60.52，名义 $3,721 / $3,873），
另 16 条反弹空限价未成交——与「普跌行情下反弹空难成交」的预期一致。
（具体哪一道帽绑定未单独核实，不影响本结论：真实 sizing 在生效且产出温和名义。）

## §4 批0 撤销：两项测量均已有仪器/裁决，不另立尺子

- 「quality_score 区分度」→ D3 + C12 + `confidence_tier_gate`（KEEP_SHADOW，t=1.43）已定案；
  另 `by_quality_t1` 非单调独立同向。**不重复攒样。**
- 「G1 拦掉多头的前瞻收益」→ `da_blocked_cf`（B14）已在册且有 cron，
  其 `recheck_after=2026-11-21` 已过期 ⇒ 本 DEB 做的是**补账复-read**，不是新测量。

## §5 唯一待裁的两件小事（均非收益杠杆）

### 5.1 `position_size_hint` 死标签处置

现状：gate 产出 → bridge 透传 → **零消费**；且 `test_ue_planned_preview.py:305` 已禁造此键名。
选项：**(a) 删除该通路**（gate 不再产出、bridge 不再透传）／**(b) 保留但显式标注 record-only**
（在 gate docstring 与 bridge 字段注释写明「无消费方，勿据此判仓位」）。

- 倾向 **(b)**：删除属移除目标，须先跑 `six-surface-zero-ref` 六面零引用审计
  （代码/脚本/config/hook/cron/prompt 字段），且 `factor_ic_backfill.py:97`、
  `pre_market_check.py:275`、`validation_ruler_probe.py:43` 仍读该键做展示/IC 分组 ⇒ 非零引用。
- 无论 (a)/(b)，**都不改任何决策或仓位**。
- 若选 (a)：另批执行，先六面审计 + 用户裁。

### 5.2 pattern 展示口径（认知污染，非决策问题）

pattern 键是 `direction + exit_reason`，而 `exit_reason` **只有平仓后才知道**；
匹配却只按 direction（`signal_gate.py:173` 与 `:201`），然后把
「SHORT+SL_TRAIL_LOCK WR=100%」当先验报出来，并随 bridge 推送。

这是**事后结局统计被包装成入场先验**。今天它不影响决策（D3），但它进了推送、
会误导阅读者——**本次已经误导了我一轮**。

提案（纯展示，走 `app/push/` hub、默认静默、不直连 notifier）：
把展示文案改为「历史结局分布（事后统计，非入场先验）」，或从推送里去掉 `exit_reason` 键。
**不动任何判定逻辑、不动 `quality_score` 数值。**

## §6 不做的事（明确边界）

- **不调方向配比、不加多头配额**：2026-07-18 用户已裁「不再人为设定多/空配额」；
  DEB-20261008 F2 又因实测「净压空头（SHORT 存活率 66.1% vs BUY 78.7%）」撤掉方向冲突降档。
  且当日偏空与已实现盈亏同向（11-01 起 SHORT 92 笔 +$510.46 / LONG 173 笔 −$4,471.27）。
- **不动 G1**（§2 读数不支持）。
- **不动出场参数**（C1 冻结，变更预算 0）。多头失血集中在隔夜跳空
  （11-01 起 LONG OVERNIGHT_GAP_STOP 22 笔 −$5,338.39），该杠杆在 **RFC-225** 线上，
  不与方向门混批；前两轮尺子已证放宽出场为负、去掉隔夜暴露在该桶值 +$2,134。
- **不往 `quality_score` 加任何扣分项**（D3 明文假修复）。

## §7 落地后强制核查

本 DEB 无代码落地，故不适用。若 §5 获批执行：

- [ ] 5.1(a) 须先 `six-surface-zero-ref` 六面审计并落档；5.1(b) 为纯注释，核 `git diff` 仅注释行。
- [ ] 5.2 须核推送仍走 `app/push/` hub、默认静默；核 `da_gate_decisions.jsonl` 的
      `decision/tier/decision_conf/quality_score` 四字段**逐字不变**（证明只动展示）。
- [ ] 两者均须核服务重启时刻晚于提交时刻（若触及 `playbook.*`）+ 启动冒烟；
      纯注释/纯展示若不触及热加载路径则不触发重启。
- [ ] 哨兵/失效模式同步进 `CONTROL-LOOP-LEDGER.md`（若新增）。

## §8 回滚

本 DEB 自身 = 纯 `.md`，删除即回滚，零服务影响。
§5 若执行：5.1(b)/5.2 均为文案级，`git checkout` 对应文件即回滚。

## §9 证据出处

- `signal_gate.py:109/173/201/375/428-436/451-453/465/537`（DA skill，只读）
- `llm_synth.py:205/3503`；`ic_writer.py:262`；`pipeline.py:1857`
- `app/playbook/pipeline_parts/bridge_adapters.py:170-187`
- `app/playbook/instruction_generator.py:37-95`；`app/playbook/pipeline_parts/instruction_builder.py:87-90`
- `tests/test_ue_planned_preview.py:305-315`
- `docs/ADJUDICATED-CRITERIA.md` D3 / C12 / C8 / B14 / C1
- `app/playbook/shadow_registry.py`：`da_blocked_cf` / `confidence_tier_gate` / `meta_label_shadow`
- `data/shadow/da_blocked_cf_latest.json`（2026-12-12T06:15:05）
- `data/shadow/confidence_tier_latest.json`（2026-11-07）
- `data/da_gate_decisions.jsonl`（3402 行，2026-07-13…12-11）
- 2026-12-11 实测：18 条准入 size==tier 映射；G1 触发 0；成交 CAT 7 / UBER 64，16 条 PENDING

**最后更新：2026-12-13。本轮零代码改动、零额度消耗、无重启、无提交。**