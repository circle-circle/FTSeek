# RFC-220: EXT-盘前复活 · 新前瞻窗预注册（路径② · 待用户签批）

> **状态**：**已签批 · 已实施（2026-12-03，用户裁「都接」+「继续推进 EXT 实施批」+ KR4 临时豁免）**。结算器+注册+env 死线+重启冒烟已落地（见 §9 实施回执）；EXT 研究臂供给已恢复（`_research_arm_active=True`）。**判据 cohort ≥2026-12-08**（结算器强制 trade_date 闸）；供给恢复即时生效，窗前 12-03–12-07 SIM 笔不入判据（历史参照，已披露边界 §9）。仍 SIM-only、四锁不松、未接实盘；转正/放大须用户另批。
> **2026-12-04 后续裁决**：C10 历史日历/盘前补库**不做**，从关键路径关闭；strict 臂只走新前瞻两对照，不以补齐后的历史 n12 凑样。M3 专用入场追价落库由 RFC-222 复查取消（已有 `metadata.execution.slippage_bps`），其余 M3 保真测量不变。12 月开跑会已正式选 §6②，EXT 占用五槽之一；原临时豁免仅作历史，不追溯改变 11 月 KR4 未达标。
> **日期**：2026-12-03
> **承接**：`DEB-20261128-ext-premarket-revival-application.md`（复活申请 §7 工作令步 5）＋ `DEB-20261203-profitability-reexamination.md` §8/§9（主线）。
> **取代关系**：RFC-149 研究源旧窗 `EXT_RESEARCH_SOURCE_UNTIL=2026-11-13` 已到期零流量未转正。本 RFC = **新预注册新死线**，**不得 retroactive 延长旧窗**；旧窗 11-13 前数据只作历史参照，**不入新判据**。
> **变更类型**：L2（政策级 + 执行链），走完整 6 Gate；本批只到 **Gate 5（预注册 + 影子采集准备）**，Gate 6（转正/接实盘）须用户另批。

---

## 0. 用户裁向记录（2026-12-03）

1. **SIM 模拟交易继续按现有流程跑，不终止**；12-17 结算选项③「承认无 edge 转研究项目」**不得被解读为自动停 SIM**。**转实盘须用户明确授权**（与现役 `ALLOW_REAL_TRADING=false` 一致，四锁不松）。
2. **EXT 作为路径②「换类别·新入场源」批准推进复活**。
3. 三项子授权：①批准起草本新窗预注册；②KR4 腾位 = **退役一个已终裁影子**；③富途日历补库 = **先只读覆盖审计再定是否写库**。

**治理边界（钉死）**：「批准推进复活」≠「复活成立」≠「立即恢复 EXT 交易/跳过前瞻门」。复活仍须逐门过（C10/C13 复活条件 + M1 前瞻两对照 + M3 实盘保真 + KR4 腾位 + 本新窗）+ 用户终裁。agent 不自动启动复活/转正/放大。

## 1. 区分假设与两臂（采信待用户终裁，非已成立）

M2 精化（复活 DEB §3）：EXT-盘前历史 n37 是**两套机制**，不是一个门：

| 臂 | 历史 n | 机制 | 复活门 |
|---|---|---|---|
| **strict-财报**（带 point-in-time earnings_report_date） | 12（+2 无元数据 SHORT 大异动） | 财报催化 + 盘前顺势 | **C10 两对照（M1）+ C13** |
| **research_momentum**（无财报元数据，全 LONG 普通股） | 23 | 通用盘前动量（无财报门） | **C13（非 C10）** |

**核心区分假设**：C13 当年裁的是「盘前 |chg|≥4% → **open→close**」，缺口在开盘价已 price-in（延续✓的 622 笔中 50% 开盘后为负）。EXT-盘前在 **07:30–09:15 开盘前**入场，吃「盘前→开盘」段，假设赚「开盘价尚未把消息定价完」的钱 + 管理型 trail/BE 出场。**可信区分假设，须前瞻确认，非历史 t4.87 即成立。**

## 2. 复活门（逐字引 ADJUDICATED-CRITERIA，全部满足才复活成立）

**C13 复活条件**（research 臂 + strict 臂均须过）：
> 新论据 + 新数据源；人群预过滤到可执行集（排杠杆/加密 ETF、<$5、低流动性，同族同日不重复计数）；干净窗扣费 mean≥0.30% ∧ 日聚类 |t|≥2 ∧ 双窗同号；与现役通道重叠切分后差集仍有增量。不得引用本轮已裁参数点（4% 阈值 / open→close 出口）。

**C10 复活条件**（strict-财报臂另须过）：
> 新论据 + 新数据源 + 减无条件事件基线后的增量≥0.30% + 同条件非事件日对照组的增量≥0.30%；不得引用本轮已裁决的参数点。

**多重检验**：历史 strict+research 合并统计过门 = 支持性证据，非复活本身；须前瞻 + Harvey-Liu-Zhu |t|≥3。**不得引用** C13 的 4%/open→close、C10 的 surprise 带/先涨后跌参数点。

## 3. 新前瞻窗参数（提案 · 签批即冻结 · 改=重裁）

| 项 | 提案值 | 依据 |
|---|---|---|
| 窗起点 | **max(签批后首个交易日, 2026-12-08)**（新制度首交易周，避开 12-07 首日过渡） | 不 retroactive + 23 小时制度分段（见 §3.1） |
| 日历死线 | **2027-02-28**（≈60 个交易日） | 流率 ~2.3 笔/日（含研究臂）⇒ 合并 n≥120 约需 52 交易日；取整 60 + ≥2 自然月（12/1/2）同号 |
| 研究源开关 | `EXT_RESEARCH_SOURCE_UNTIL` 改为新死线（**新值，不延长旧 11-13**） | 执行层 cron 已在跑（9/17 用户裁 SIM 真下单），饿死仅因源窗到期 |
| 样本门 | research 臂 n≥60 ∧ strict 臂 n≥30（支持性）；合并 n≥120 **两臂分报** | strict 历史 n12 功效不足；仅 strict ~1.4 笔/日 ⇒ n≥120 须更久，披露 |
| 同号要求 | ≥2 自然月同号 + 两臂分报 | strict 臂窗敏感（11 月 n5 负 vs 10–11 月 n14 正） |
| cohort | 新窗 = **新 cohort**，pre/post 分开（OKR §8） | 行为变更重置 cohort |
| 票面/流率 | 沿用现役 EXT SIM（$5000 票面、`EXT_ENTRY_MAX_PER_DAY=10`/`MAX_OPEN=5`），**不放大** | KR6 放大门是 DA 专用；EXT 放大须另立门 |
| 时段 | 仅 SIM、仅盘前研究臂；**四锁不接实盘** | 用户决定①转实盘须另批 |

**到期结算**（RFC-167 §6 三行读数）：全样本 / 剔最大单笔 / 分 source 三行；PASS / FAIL / 不可分辨；**到期无结论自动 KILLED**（KR4），不无限期观测、不 retroactive 延长（延长须新裁）。

### 3.1 23 小时交易制度变更处置（2026-12-06/12-07 起 · 强制）

> 依据 `DEB-20261203-futu-opend-overnight-readiness.md` §2/§3.2/§3.3：NYSE 首个夜盘 12-06（周日）21:00 ET 归 12-07 交易日；新增 21:00→04:00 ET 夜盘组成 ~23 小时交易日；**扩容前后行情制度不同，必须按制度分段，不做跨段收益推断**。

1. **cohort 制度分段**：新窗起点 ≥2026-12-08（新制度首交易周），全程逐笔打 `market_structure=exchange_overnight` 标签；**不得与 12-06 前旧制度（ats_overnight/RTH-only）样本混算**。若签批晚于 12-08，从签批后首交易日起（仍全在新制度）。12-07 首日作过渡观察不入判据。
2. **区分假设混淆披露**：EXT 复活核心假设「赚开盘价尚未定价完的钱（盘前→开盘段）」在 23 小时连续交易下**制度基础改变**——夜间持续价格发现可能收窄开盘跳空。⇒ 历史 t4.87 **更不能外推**；C13 区分假设须在新制度下前瞻重新验证；本窗读数只对新制度有效。
3. **尺子不跨制度复用**：prev_close/VWAP/量能分母/holding time/MFE/MAE 不得直接套用到新夜盘段（DEB §3.2）；EXT 盘前入场仍 `Session.ETH`，夜盘段（21:00–04:00）不在本窗入场范围。
4. **M2/M3 保真在新制度下采**：盘前点差/arrival-vs-fill/借券须在新制度下测量；夜盘流动性/集中度风险不得拿 RTH 量能点差外推（DEB §2）。
5. **不启用夜盘交易**：SIM 不支持夜盘；本窗仅 EXT 盘前 ETH SIM。任何夜盘交易另立 RFC + SIM 能力确认 + 实盘明确授权，不得 `Session.ALL`。
6. **隔夜风险观察（并行，非本窗判据）**：`us_overnight_shadow` 已覆盖实际持仓只读 + 制度标签，但**未挂 cron**；连续监控持仓夜盘风险须用户另批 cron（与本窗解耦，不影响 EXT 判据）。

## 4. 测量三段（M1/M2/M3）

- **M1（C10 两对照，strict 臂）**：设计冻结在复活 DEB §6。**覆盖审计已完成（只读，2026-12-03）→ 判定 INSUFFICIENT，M1 历史不可执行，须前瞻/补采**。产物 `/tmp/ext_revival_coverage_1203/`（arm_detail.jsonl / strict_coverage_audit.py / 两 log）；复跑既有 `scripts/deb20261129_ext_premarket_m1_coverage_audit.py` 与 DEB §10 逐字一致（缓存自 11-29 零变化）。实测：
  - 两臂人群 n=37（2026-10-01→11-12，29 票 16 日）：strict-财报 **12**（5L/7S，bmo7/amc5）+ strict-无财报 2（2S CMG/SHEL）+ research_momentum **23**（23L 普通股）。
  - `earnings_calendar` 表 **n=0**；metadata 财报字段填充 **12/37**（strict 臂内 12/12 全满）。
  - **盘前 1m `replay_1m_ah` 止于 2026-08-26**（26 票/~15 日期/8554 盘前 bar，覆盖 7–8 月）⇒ 对 strict 臂 10–11 月入场日/erd 日覆盖 **0/12**（绑定缺口）；**非事件日对照可构造 0/12**；SPY5m 止于 11-05 缺 NET 11-06；earnings_dir_cache 仅 1/12 票（AMD 陈旧至 08-04）。
  - **补数据缺口（须用户另批，本审计未拉任何数据）**：(a) 富途 `get_earnings_calendar` Oct1–Nov12 历史段（零配额、≤7 天/段×~6 段，**写库另批**）；(b) 盘前 1m 回补 12 strict 票×事件日+匹配非事件日（受日K 1000 只/7 天额度墙）；(c) SPY5m 延展至 11-12+；(d) 前瞻攒样 n≥120。即便补齐 n12<30 本就功效不足，只作支持性证据。
  - **结论**：strict 臂复活**只能靠新前瞻窗攒样**（本 RFC §3），历史 M1 不可执行；日历补库写库待用户另批（子授权③=先只读审计，已完成）。
- **M2（盘前执行保真一审）**：**已做**（复活 DEB §5）。净 +32.72bps 是 **SIM 乐观上界**（入场 arrival-vs-fill mean −10.41bps/不利占比 0%、出场 exit_slippage mean −23.18bps 偏有利、fees 全 est）。实盘各不利 10bps ⇒ 净可能缩到 ~+12bps 甚至更低。
- **M3（前瞻实盘保真，未做）**：新窗内逐笔采 **arrival-vs-fill 入场滑点 + 出场滑点 + SHORT 借券可得性/费率 + 盘前瞬时点差**（ext_turnover 是全段成交额非入场时刻瞬时流动性）。转正前必用 M3 扣减 M2 上界。**入场追价 bps 落库**是 S3/M3 前置（全库现无持久化字段，须数据采集行为变更，归签批后首批）。

## 5. KR4 腾位（用户已批「退役一个已终裁影子」→ six-surface 审计 STOP，须改路由）

**审计执行（2026-12-03，six-surface-zero-ref skill）**：候选 `eod_mfe_gate_shadow`（RFC-160 KILLED）＋备选 `eod_depth_gate`（B19 GATE_NOT_WORTH）。

| 面 | 命令/范围 | 命中 | 分类 |
|---|---|---|---|
| S1 仓内 | `grep -rnE "eod_mfe_gate_shadow\|mfe_pct_at_arm\|mfe_track" app/ scripts/ --include=*.py`（排除 registry 定义） | `overnight_decision.py:343`（emit mfe_pct_at_arm）/ `settle_eod_depth_gate_shadow.py:240,385,424`（mfe_track 结算） | **活跃生产消费方** |
| S2 crontab | `crontab -l` + `/etc/crontab` + `/etc/cron.d/*` | `30 6 * * 2-6 settle_eod_depth_gate_shadow.py` | **活跃 cron** |
| S3 systemd | `systemctl cat ftseek-us` + `/etc/systemd/system/` | 0 | 零 |
| S4 Hermes | `/root/.hermes/cron/jobs.json`（141932B 可读） | 0 | 零 |
| S5 git hooks | `.git/hooks/` 非 sample（commit-msg/post-checkout/post-commit/pre-commit） | 0 | 零 |
| S6 动态分派 | config `eod_depth_gate_shadow_enabled`（`overnight_decision.py:287` / `exit_engine.py:818`）+ 共享 data_path `eod_depth_gate_report_latest.json` | 活跃共享 config/载体 | **活跃** |

**结论 = STOP（不可干净退役）**，两个致命点：
1. `eod_mfe_gate_shadow` **status 已 KILLED**（registry:3032）⇒ 本就不占活跃 KR4 编额，**退役腾不出位**。
2. 与 `eod_depth_gate`（B19，仍 OBSERVING）**同载体同结算器同 cron 同 config**（registry:3034-3042 明文；`mfe_pct_at_arm` emit 两调用点 exit_engine/overnight_cleanup 已接）⇒ 退役须路由生产 emit + 共享结算器，且波及仍在采的 B19。`eod_depth_gate` 同样命中生产消费方。

**复现 11-14 KR4 盘点定论**（`DEB-20261114-KR4-consolidation.md` §8）：24 条 A 类已终裁候选**全部命中活跃消费方 ⇒ 全 STOP，无一可干净退役**；KEEP≤5 定案 = `da_frequency_cap_pivot_shadow`/`fee_gate_shadow`/`execution_tca_spread_shadow`/`risk_size_tier_forward`/`budget_p3_sizing`；真正超编的是 ~40 条活跃实验（PERMANENT_MEASURE 16 条不占名额）。

**⇒ 「退役腾位」路径结构性阻塞。须用户改路由（三选一）**：
- **(A) 批临时豁免**（推荐）：承认 KR4≤5 早已超编（~40 活跃，盘点未能退役），允许 RFC-220 EXT 新窗注册豁免编额，落档豁免理由 + 回收死线（到期结算后退役）。**零生产代码改动、零退役风险**。
- **(B) 路由 + 退役项目**：先路由某候选的生产消费方（如移除 settler mfe_track 段 + overnight_decision mfe_pct_at_arm emit + 处理共享 config），观察一周再退役——**高爆炸半径生产代码变更**，且对已 KILLED 项腾不出位，性价比低。
- **(C) 退役一个 KEEP5 活跃实验**：放弃一条开放轴（须用户裁哪条），腾真位。

**本批不执行任何退役/豁免**（待用户路由裁）。RFC-220 新窗注册（任务 3）阻塞于此路由决策。

### 5.1 用户路由裁决（2026-12-03）= (A) 批临时豁免

用户裁「批临时豁免」。**豁免内容**：承认 KR4≤5 早已超编（~40 活跃实验，11-14 盘点 24 条 A 类全命中活跃消费方未能退役），允许 RFC-220 EXT 新前瞻窗**豁免编额注册**，不强制退役既有影子。**回收死线**：新窗到期结算（2027-02-28 或 n 达标取先到）后，按判据退役本实验项（PASS→转正另批／FAIL/不可分辨→KILLED 退役）。**零生产代码退役改动、零退役风险**。豁免理由 + 回收死线落档本条 + 注册表新项 notes。

### 5.2 实施前置缺口（2026-12-03 核出 · 须专门实施批）

- **结算器对齐缺口**：现无结算脚本产出 RFC-220 新窗判据产物。`settle_extended_hours.py` 结算的是**出场**影子（premarket_exit/afterhours_exit，B21/B22），`settle_ext_short_nearmiss.py` 是空头近失带（RFC-167）——**均非 EXT 入场前瞻 edge 三行读数**。注册新窗须先建对齐结算脚本（可复用 `deb20261128_ext_premarket_execution_fidelity.py` 的 EXT 入场臂 bps 逻辑 + 加全样本/剔最大单笔/分 source 三行 + 制度分段 + 计数产物 `data/shadow/ext_revival_forward_latest.json`），否则 count_mode/eval_script 不对齐 ⇒ 假 READY/坏注册（测量完整性红线）。
- **窗起点时序**：新窗 ≥2026-12-08（§3.1 避 12-07 制度过渡）。env 死线改动恢复供给即生效（cron 每 tick 新进程），故**供给恢复应 timed 到窗起点**，避免 12-03–12-07 旧/过渡制度样本混入；或恢复供给但判据 cohort start=12-08 + 制度标签剔除窗前样本。
- **M3 入场追价 bps 专用落库**：全库现无持久化字段（S3/M3 前置），属独立数据采集行为变更，**单独一批**（一次一变量）；M3 初期可用 C16 法从 `raw_instruction_json.planned_entry` vs fill 计算 chase，专用持久化是后续精化。
- **⇒ RFC-220 实施 staged 为专门一批**（建结算脚本 → 注册新窗项+豁免 notes+us_overnight notes → env 死线 timed 12-08 → 测试+重启冒烟+验收），不在本长会话尾部仓促改交易供给。本批已完成：RFC-221 cron 上线、KR4 路由豁免裁决、实施缺口精确界定。

## 6. agent 不做清单

不自动重开 C13/C10；不 retroactive 延长 RFC-149 旧窗；不据单窗 t4.87 转正/放大；不宣称盈利；不给 DA 加新门当默认答案；**不接实盘**（转实盘须用户明确授权）；不自动启动复活/影子（签批后按工作令）；不用组合为正宣称 DA 有 edge；不触碰他人 WIP（obsidian_vault、us_adr 三件套、未归属 probe）；**不终止 SIM**（用户决定①）。

## 7. 签批后首批执行序（一次一变量）

1. KR4 腾位（盘点 + six-surface 审计 + 退役一个已终裁影子 + 落档）。
2. 注册本新窗影子（`EXT_RESEARCH_SOURCE_UNTIL` 新死线）+ M3 采集字段落库（入场追价 bps 等）。
3. 重启 EXT SIM 研究臂攒样（仅 SIM，执行层 cron 已在跑，改源窗死线即恢复供给）。
4. M1 覆盖审计结果回写 → 定历史可跑 vs 须前瞻；日历补库写库另批。
5. 到期（2027-02-28 或 n 达标取先到）按 RFC-167 §6 三行结算 → 用户终裁复活成立与否。
6. 即便 PASS：转正/放大须用户另批 + EXT 放大另立门 + 转实盘另须明确授权。

## 8. 凭据 / 验证 / 未验证 / 回滚

- **凭据**：新增本 RFC（纯 .md 草案）＋ handoff 条目。起点 HEAD=`ea9b24d64`；`git status --porcelain -- app/ scripts/ config/ tests/` 仅 4 个他人未归属 probe（未触碰）。零代码/配置/env/crontab/注册表改动。
- **验证**：复活门逐字核（ADJUDICATED-CRITERIA C10/C13）；EXT 执行层 cron 在跑 + 源窗 `EXT_RESEARCH_SOURCE_UNTIL=11-13` 到期（.env.us:179）；`earnings_calendar` n=0（只读）；`replay_1m_ah` 26 票/~15 日期/8554 盘前 bar（只读）；M1 覆盖审计可复跑（`/tmp/ext_revival_coverage_1203/`）。
- **未验证**：复活**未成立**（M1 历史 INSUFFICIENT／M2 上界／M3 未做／KR4 未腾位／本窗未签批）；区分假设待用户终裁；新窗死线/样本门为**提案待签**；流率估算非承诺；strict 臂 n≥120 须更久；盘前缓存对 strict 事件日/非事件对照覆盖率待审计回写。
- **回滚**：本批纯 .md 草案，`git revert` 即可，无服务回滚/配置项/数据迁移。签批后首批回滚 = `EXT_RESEARCH_SOURCE_UNTIL` 改回 + 注册表退役 revert + 重启冒烟（届时另列）。

## 9. 实施回执（2026-12-03，用户裁「继续推进 EXT 实施批」）

**已落地（生产改动 3 文件 + 1 测试 + 产物）**：
1. **结算器** `scripts/settle_ext_revival_forward.py`（只读 mode=ro，复用 M2 SSOT 人群 + gate_mode 分臂）：三行读数（全样本/剔最大/分 source）+ 日聚类 CI80/MDE80 + 逐月 + cohort trade_date≥window_start 制度闸 + 样本门 + C13 描述旗标 + C10 PENDING_M1。**历史窗复验精确复现 M2**：ALL net 32.717（M2 +32.72）/ strict 14 net 47.4018（+47.40）/ research 23 net 23.4748（+23.47）。产物 `data/shadow/ext_revival_forward_latest.json`（count_mode `json_key:cohort.n_trades`）。
2. **注册表** `app/playbook/shadow_registry.py`：新项 `ext_revival_forward`（OBSERVING/min_n120/stale_expected/豁免 notes+回收死线）＋ `us_overnight_shadow` notes 补「已挂 cron RFC-221」。REGISTRY 124→125。
3. **env** `.env.us`：`EXT_RESEARCH_ARM_UNTIL`+`EXT_RESEARCH_SOURCE_UNTIL` = **2027-02-28**（新死线不延长旧 10-31/11-13 窗；回滚改回旧值下一 tick 生效）。
4. **测试** `tests/test_settle_ext_revival_forward.py` **6 passed**（cohort 制度闸/计数键对齐/三行剔最大/gate_mode 分臂对齐 M2/空 cohort）；注册表完整性 7 文件 **43 passed**。

**重启冒烟**：重启前核 exit_ledger 在途 **0**、持仓 BABA/AMZN intact、git status app/scripts 仅本批 2 文件 → `systemctl restart ftseek-us`（MainPID 845914→**885596**，NRestarts=0）→ 冒烟 **8/8 exit=0**。重启后 BABA LONG42@90.18 / AMZN LONG21@264.15 逐字不变，max_id 1973/count 1304 无新单；`_research_arm_active=True`/`_research_sources_active=True`（供给恢复）。

**已披露边界**：
- **供给恢复即时生效（12-03），判据 cohort ≥12-08**：窗前 12-03–12-07 EXT SIM 笔由结算器 trade_date 闸排除入判据（单列历史参照）。若须严格「窗前零交易」须另加 executor start 闸（单独批，本批未做）；当前判据完整性已由 cohort 闸保证。
- **M3 入场追价 bps 专用落库未做**（单独批）；M3 初期可用 C16 法 planned_entry vs fill 计算 chase。M2 净+32.72 是 SIM 上界，M3 实盘保真扣减前不得宣称可转正。
- **C10 两对照须 M1 前瞻**（历史 INSUFFICIENT，盘前缓存止于 08-26）；日历补库写库须用户另批。
- **到期结算**：2027-02-28 或 n 达标取先到，按三行读数 + C13/C10 门用户终裁；无结论自动 KILLED。转正/放大须另批 + 四锁 + EXT 放大另立门 + 转实盘明确授权。
- 未跑全仓 pytest（585 文件）；**已跑 shadow_registry 44 消费方回归面 638 passed / 2 failed**（2 红=存量基线：except 棘轮 906>897 来自他人批 + AAPL 量曲线单调性数据基座，本批未碰这两文件、新脚本零 except:pass/continue 贡献）＋注册表完整性关键 5 文件 60 passed（intent 唯一/lexicon/挂载哨兵/LEDGER/毕业黄金）＋结算器契约 6＋冒烟 8。本批生产改动验证干净，无新增红。未 commit/push 待用户授权。

**回滚**：env 死线改回 2026-10-31/2026-11-13（下一 tick 生效）+ 注册表删 `ext_revival_forward` 项 + revert 结算器/测试 + 重启冒烟；产物留档不删，无数据迁移。