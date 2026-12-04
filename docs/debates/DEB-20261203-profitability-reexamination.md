# DEB-20261203 · 美股交易链路与策略盈利复审（第四轮续 · 只读证据审计 + 决策包更新）

> **性质**：record-only。只读 DB（`file:data/ftseek_us.db?mode=ro`）＋富途日历**零配额只读**探针（C10 先例）＋官方判分器复跑。
> **零行为变更**：不改 app/config/crontab/注册表/方向/阈值/仓位/live 权限/四锁；无重启、无下单、无 commit/push、无新门/新影子。
> **增量定位**：本 DEB 是对 `DEB-20261128-livermore-firstprinciples-strategy-review.md`（§14 裁决简报 / §15 C 路径边界 / §16 正交筛查 / §17 路线图 / §18 用户裁向）、
> `DEB-20261129-another-agent-proposal-review.md`（§11.3 优化空间普查闭合 / §11.6 RFC-163 勘误）、
> `DEB-20261128-ext-premarket-revival-application.md`（M1/M2/M3）的**增量补充与口径纠正**，不重复其已裁结论。
> **本轮新增实证**：①财报夜轴「双重死亡」（尺子覆盖退化 ＋ 5 笔 event_gap 真实财报日独立核验 0/5）；②S1 停止条件触发（B23 转正路径按预注册关闭）；③OGS carry_stop>event_gap 分类。
> **数字溯源**：`/tmp/profit_review_1203/{verify.py,verify_rerun_1203.log,okr_asof_1202.json,analyze.log,analyze3.log,earnings_verify.py,earnings_verify.log,earnings_verify_control.log}`。

---

## 1. 口径纠正（先读，防误读）

官方判分唯一入口 `scripts/okr_2026_11_scoring.py`；as-of 2026-12-02 产物 `/tmp/profit_review_1203/okr_asof_1202.json`。三个窗口必须分清，**禁把 rolling 标成「11 月」**：

| 窗口 | 定义 | n | 净 bps | 毛 bps | 费 bps | 日聚类 t | MDE80 | CI80 | 含 0 | 判定 |
|---|---|---|---|---|---|---|---|---|---|---|
| **自然 11 月**（§5 结算窗） | trade_date 11-01~11-30 | 159 | **−31.18** | −21.43 | 9.74 | −1.596 | 81.01 | [−83.21, −9.09] | 否 | NOT_MET |
| **rolling**（官方主口径） | trade_date ≥11-01（含 12 月已平） | 169 | **−27.39** | −17.70 | 9.68 | −1.482 | 74.29 | [−73.28, −5.31] | 否 | NOT_MET |
| **post**（§6 判据人群） | trade_date ≥11-17（qwen4-max） | 62 | −28.01 | −17.45 | 10.56 | −0.878 | 155.52 | [−119.86, +22.43] | **是** | UNDERPOWERED（n<120） |

- pre（11-01~11-16，qwen3.7-max）n107 净 −27.07 CI80[−46.34, −15.11] 不含 0。
- **KR2 死单率（A11 口径 mfe_pct<0.3）MET**：自然 11 月 22.01% / rolling 21.89%（门 ≤23.0%）。
- **§6 判日**（§12.4 方案 B 已批，判据人群=post，n≥120 门一字未动）：as-of 12-02 双速率外推 **post 速率→12-17 / 整窗速率→12-14**，规划取较晚端 **12-17**；或 12 月开跑会取先到者。post n62<120 ⇒ 本次**不触发** Kill/Pivot（`pivot_evaluation.triggered=false, deferred_to=2026-12-17`）。
- **不回归线披露**：rolling −27.39 低于 −2.25 达 25.14bps，但差异 <MDE80=74.29 ⇒ **不可分辨**，不得宣称「已回归/新模型已证伪」（官方 JSON note 逐字）。
- ⚠️ 早期探针 `analyze.log` 把 rolling n169 误标「DA whole 11月」，本 DEB 一律以官方 JSON 窗口标签为准。WR/avgW/avgL/PF 等结构数（§2）均为 **rolling** 口径。

## 2. 核心读数：病在亏损尺寸，不在胜率

rolling DA n169：**WR 77.5% 但 avgW +$18.38 / avgL −$116.51 / PF 0.54**（`analyze.log:3`）。高胜率掩盖倒偏斜——赢小赢频繁、亏大亏罕见。出场引擎拆分（官方 JSON `structure.da_exit_reason_breakdown`，rolling）：

| exit_reason | n | Σ净 $ | 净 bps | WR | 角色 |
|---|---|---|---|---|---|
| OVERNIGHT_GAP_STOP | 13 | **−2905.22** | −564.97 | 0% | 尾部族 |
| SL_INITIAL | 14 | **−1503.35** | −223.29 | 0% | 尾部族 |
| SL_TRAIL_LOCK | 46 | +1433.71 | +70.22 | — | 修复腿 |
| SL_BREAKEVEN | 72 | +606.41 | +19.66 | — | 修复腿 |
| PRE_CLOSE_EXIT | 5 | +225.56 | +95.86 | — | 修复腿 |
| SL_CERT_LOCK | 1 | +107.86 | +301.70 | — | 修复腿 |
| DEAD_SIGNAL_EXIT | 18 | +15.06 | +1.90 | 66.7% | 修复腿 |

两尾部族合 **−$4408.57**，修复腿合 +$2388.60 ⇒ 净 −$2019.97。**尾部族的入场/出场侧修法已被 C11/C12/C14/C15/C16/C17 终局证伪**（官方 JSON structure.note 逐字）。

方向×隔夜（自然 11 月，官方日聚类，`verify_rerun_1203.log`）：

| 桶 | n | 净 bps | CI80 | 含 0 | 备注 |
|---|---|---|---|---|---|
| LONG 日内 | 81 | −0.22 | [−10.22, +17.47] | 是 | ≈盈亏平衡（毛+9.39−费9.61） |
| LONG 隔夜 | 18 | **−276.17** | [−376.12, −129.76] | 否 | n<30 UNDERPOWERED，但效应≫MDE |
| SHORT 日内 | 49 | +13.49 | [−9.80, +35.52] | 是 | 毛+23.18−费9.69 |
| SHORT 隔夜 | 11 | −93.18 | [−265.41, +106.69] | 是 | n<30 |

**出血几乎全在隔夜桶**（LONG 隔夜 −$2002.68 ＋ SHORT 隔夜 −$427.20 = −$2429.88）；日内两桶毛 edge 均≈0/微正、CI 含 0。逐月看（`analyze3.log【F】`）LONG 日内 8/9/10 月 +19.85/+31.08/+27.33bps → 11 月 −0.22 ⇒ **LONG 日内 edge 已衰减到≈0**；SHORT 日内 9/10 月负 → 11 月 +13.49 ⇒ **方向不对称是 regime 依赖、非稳定事前判别器**（C12/C15 已封方向过滤建门）。

## 3. OGS 分类新发现：carry_stop > event_gap（名不副实机制锚）

13 笔 OGS（rolling，全在 11 月）按**出场晨实际跳空幅度**（`metadata_json.exit_gap.gap_pct`，方向调整后 adv_gap）分两类（`verify.py`/`verify_rerun_1203.log`）：

- **event_gap**（adv_gap≤−1%）：**5 笔 −$1229.16** = PDD −177.31 / CRM −191.92 / MU −260.79 / BABA空 −383.64 / GS空 −215.50。
- **carry_stop**（adv_gap>−1%，多日水下累积触发）：**8 笔 −$1676.06** = BA多 −190.46 / HON −168.27 / AMZN −299.92 / LMT −179.60 / GS多 −158.80 / META −171.26 / ELV −326.68 / BA空 −181.07。

**机制锚点** `app/playbook/exit_engine.py` 规则[2]（~:340 注释 / ~:802 触发）：OGS **名不副实**（2026-09-24 勘误）——触发条件 = `持仓过夜 ∧ profit_pct ≤ −overnight_gap_stop_pct`，**无 gap 校验**，开盘跳空只是其中一种触发方式。⇒ 「OGS」≠「跳空事件」，多数（8/13）是**多日水下累积**被快平，不是单一事件缺口。
（勘误补注：~:340 旧注释「metadata 也不落 gap 字段」已过时——本批 13 笔均有 `exit_gap` 落库（`recorded_for=OVERNIGHT_GAP_STOP, quote_source=futu_lv3_push`），系后续归因仪表批所加；触发侧无 gap 校验这一核心机制不变。）

## 4. 财报夜轴「双重死亡」（本轮核心新实证）

### 4.1 尺子覆盖退化（修正前轮解读）

`data/shadow/eod_depth_gate_shadow.jsonl` 167 行（arm_date 2026-09-08→12-02）按 `(is_earnings_night, 有无 report_date)` 分布（本轮复算）：

| 组合 | 行数 | 含义 |
|---|---|---|
| (False, 无 date) | 126 | **未覆盖**（symbol 不在 guard map） |
| (None, 无 date) | 32 | 不可用 |
| (False, 有 date) | 6 | 真覆盖·非财报夜 |
| (True, 有 date) | 3 | 真覆盖·财报夜 |

**真覆盖仅 9/167 = 5.4%**。代码锚 `app/playbook/overnight_decision.py:227 _earnings_night_info`：symbol 不在 `earnings_guard._earnings_symbols` ⇒ 返回 `(False, None, None)` ⇒ **「False」75% 是「未覆盖」而非「无财报」**。guard map 是内存态（`EarningsCalendar.get_recently_reported()`，1h TTL，富途源），liveness 文件只有 last_update/n_symbols 无日期；AV 缓存（`data/replay_bars/earnings_dir_cache/`）无 ≥2026-10 行。
⇒ **前轮「13 笔 DA OGS 全 False = 非财报夜」不成立**，只能写「DA 财报夜已结算 n=0 且标记覆盖不足，不可分辨」。3 个 True 全 EXT（TMUS id1742 10-28 / CRWV id1848 11-10 not_held / JD id1891 11-16→17）；settler earnings_night n=2（TMUS cf−96.36 / JD cf+141.06）min_n10 **KEEP_SAMPLING**。

### 4.2 5 笔 event_gap 真实财报日独立核验（本轮完成，富途历史日历零配额）

前轮此项标「未验证」。本轮用富途 `get_earnings_calendar(market=US, begin_date, end_date)` **历史段**核验（C10 数据基建先例：7 年历史、每段≤7 天、零配额；探针 `/tmp/profit_review_1203/earnings_verify.py`，只读、无订阅、无下单、不写库）。出场晨（缺口发生日）取自 DB 只读 `exit_time`：

| trade | 方向 | 出场晨（缺口日） | adv_gap | 该票真实财报日（富途） | 缺口是否财报驱动 |
|---|---|---|---|---|---|
| PDD id1833 | LONG | 2026-11-12 | −1.81% | **11-19 BMO**（在出场之后） | **否** |
| CRM id1903 | LONG | 2026-11-17 | −2.65% | **12-02 AMC**（在出场之后） | **否** |
| MU id1934 | LONG | 2026-11-20 | −3.59% | **12-17 AMC**（在出场之后） | **否** |
| BABA id1950 | SHORT | 2026-11-27 | −4.13% | **11-19 BMO**（在入场 11-25 之前一周） | **否** |
| GS id1951 | SHORT | 2026-11-30 | −1.87% | 覆盖窗（11-23~29 / 11-30~12-02）内**无** GS 财报行 | **否** |

**阳性对照通过**（`earnings_verify_control.log`，证历史窗返回真实完整数据）：NVDA 2026-11-17 AMC（Q3，11-16~22 窗 235 行内含）、MU 2026-12-17 AMC（Q1，12-14~20 窗内含）。窗口行数 687/235/81/50 与财报季节奏一致（11-23~29 感恩节周稀）。
⇒ **0/5 event_gap 是该票自身财报驱动**；缺口为宏观/板块/消息驱动（**具体驱动未归因**，NVDA 11-17 AMC 等市场级事件可能是 sympathy 来源，但那不是「该票财报夜」）。

### 4.3 含义（不重开 C17，是关闭一条复活候选路径）

- **财报夜门对 OGS 出血零覆盖**：event_gap 0/5 是财报、carry_stop 8 笔是多日累积（更非单一财报事件）⇒ 整个 OGS −$2905.22 **无法用财报日历门事前拦截**。
- **C17 复活条件检验**：C17 要求「新论据+新数据源给出**事前可识别**的跳空子集」。本轮把「财报夜」作为候选事前判别器实测 ⇒ **空**（0/5）。这是一条复活路径的**关闭**，不是 C17 的重开；C17「隔夜机制是减损器、病因在入场质量、入场侧修法已封」原判不变。
- 与 §4.1 合起来 = 财报夜轴**双重死亡**：尺子看不见（覆盖 5.4%）＋看见了也拦不到（实际亏损 0/5 是财报）。**「加财报夜门」不是盈利杠杆**（且 §6.1 停止加新门已生效、C10 财报方向入场红线）。

## 5. S1 停止条件触发（本轮新实证，B23 转正路径按预注册关闭）

复跑 `scripts/s1_short_after_open_cohort.py`（eval_on_demand，只读 DB，仅写自身产物 `data/s1_cohort/latest.json`，mtime→12-03 14:01；`latest_live.json` 未碰）：

- **前瞻 n39/40，净 −$74.72 / −4.80bps**（毛+5.78 − 费10.58）；**剔最大单笔（AVGO +$107.86）后净 −$182.58 / −12.01bps**（top1_share −144.4%）。11-29 时 n30 尚 +10.98 ⇒ 9 笔新成交亏约 −$199.77。
- 评估器打印 **「⚠️ S1 方向性触发：n=39 净 −4.80<0 → 当日回滚」**（`s1_short_after_open_cohort.py:163`；B23 停止条件 S1=前瞻 n≥15 ∧ 净 bps<0）。转正四门中 ②Σ净>0、③剔 top1>0 亦同时不满足。
- **无在跑实臂可回滚**：`s1_arm_enabled: false`（config:1333）＋ `ALLOW_REAL_TRADING=false`（.env.us:111）；kill→halt 持久化+镜像闸接线**归签署日批**（`app/playbook/pipeline_parts/auto_execute_flow.py:491`）。⇒ 实际语义 = **B23 转正路径按预注册关闭**，不是实盘停机。
- **§6①「降频保留正期望子集」失去唯一在跑前瞻候选**：S1 是唯一有前瞻 cohort 的子集转正候选；RFC-209 频率帽影子 t=1.24–1.58 探索未显著（Livermore §14.2）。叠加 C12（加深分析无区分度 eta²<5%）＋ §4（财报夜判别器空）⇒ **当前无存活的事前正子集预测器**。
- **S3 滑点停止条件仍未实现**（`s1_arm.py:268`）：`exit_slippage_bps` 有（727/871 行），但**入场追价 bps 全库无持久化字段** ⇒ 宁缺勿半，前置是采集落库（归签署日批）。在此之前不得宣称「三条停止条件已上线」。
- **B23 诚实边界**（判据字典原文）：S1 仅 19.5 笔/月、名义 $106k/月、历史 +30.7bps≈**$325/月** ⇒ 即便转正也是「决策数据不是利润」；逐笔净 bps sd=121 ⇒ 检出 10bps 需 2302 笔≈118 个月，**净 bps 不可能作短周期实盘判据**。历史 +30.75 取自约 20 切片最大值（多重比较噪声上沿），7 月仅 +2.9≈0。

## 6. MU arm=None 根因已闭（非新 bug）

MU id1934 无 `overnight_arm` 键（`night_n=None`）/无 shadow 行（`shadow_flags=[]`，本轮 DB 只读实证）= **已知事故的机制一致后果**：
- **事故与恢复（已落档）**：`DEB-20261120-mu-exit-protection-and-state-hygiene.md`——Playbook **提交失败响应被误判确定零成交**（提交误分类），源头修复 6 文件批＋生产 apply **11-20 12:49 CST（=11-19 23:49 ET）**恢复 id1934（LONG6@705），14:13 受控重启冒烟 7/7，MU 交回 Playbook 自管退出宿主。
- **机制锚**：`app/playbook/pipeline.py:3732 _mark_overnight_arm` 只在 **EOD 兜底豁免点**（再入场首夜 / W_WEEK）调用。MU 经事故恢复路径回到自管宿主，**绕过了正常 EOD arm 标记窗口** ⇒ 无 arm 键/无 shadow 行与该事故机制一致。
- **诚实边界**：MU DEB 本身记录的是事故与恢复，**未逐字写「arm=None」这一后果**；「绕过 EOD 标记窗口」是本复审把事故机制与 `_mark_overnight_arm` 调用点连接起来的**推断**（与实证 night_n=None 一致），非该 DEB 原文。本轮不重复立案、不改代码。

## 7. 封闭轴地图 ＋ 仍开放项（不重提已证伪）

**已终局证伪（禁重提）**：C8–C18（含 C10 财报方向入场 / C11 缺口仓放宽 SL / C12 加深分析降死单 / C13 盘前顺势 / C14 EOD 减半 / C15 偏斜门 / C16 入场形态 / C17 取消隔夜 / C18 UE 打单）；B19 EOD 深水闸 GATE_NOT_WORTH；RFC-160 MFE 轨 GATE_NOT_WORTH。

**成本/执行侧已由现役 RFC 覆盖**（another-agent §11.3/§11.6）：RFC-152（TCA spread 影子）/ RFC-153（FADE_SHORT 开盘禁追门 SIM）/ RFC-185（reprice 报价陈旧度门 SIM）；**RFC-163 通用入场滑点影子=rejected**（重提须新证据推翻原拒裁）。`entry_cost_decomposition`：exec→fill −0.9bps execution_optimal=true（限价 vs 市价已证伪）；open→exec +36.3bps 唯一可回收段但归 RFC-153/185；prev_close→open +57.1bps 隔夜跳空不可回收。残余 PULLBACK_LIMIT 滑点 89.56bps 无现役覆盖但仍 gated-by-rejection。

**EXT 已饿死（出血是历史）**：rolling n47 −29.95bps CI 含 0；成交止于 11-13；`ext_entry_plan` 计划层 cron 全注释（10-15 用户裁 RFC-104 阶段0 FAIL 关停，`shadow_registry.py` ~3506 下游断供留痕）。**不得引 10 月 +53bps / 16 笔放大**（OKR §7/§9）。

**仍开放（须用户裁，非 agent 自启）**：
1. **§6 正式三选一结算**（12-17 或 12 月开跑会取先到）——见 §8。
2. **EXT-盘前复活（路径②，用户 11-28 已选方向）**——但**复活未成立**：M1 C10 两对照历史 **INSUFFICIENT**（revival DEB §10.2，earnings_calendar 表 n=0＋缓存覆盖缺口）须前瞻攒样；M2 一审揭示 **SIM 成交乐观伪影**（入场滑点 0% 不利 mean−10.41bps / 出场 mean−23.18bps 偏有利 ⇒ 历史净+32.72bps 是**上界**须实盘扣减）；M3 前瞻实盘保真（滑点/借券/瞬时点差）未做；KR4 ≤5 已超编须腾位/豁免；RFC-149 新前瞻窗须预注册（旧窗 11-13 到期零流量不得 retroactive 延长）。
3. **DA 针对性优化合法菜单**（Livermore §18）= 冻结止血 / 作参照基线＋scan_loop 供料 / 成本侧只读测量。**调参不造毛 edge**（毛≈0：§16 signal n581 gross+4.35/t0.51/MDE21.38 不可分辨，net−5.42）。

## 8. Pivot 决策包更新（引 Livermore §14/§18，不重开已裁方向）

**用户方向已定（11-28，§18）**：否决路径①「从零真新源」作首选（嫌「重新换太可惜」）；要求 **DA 针对性优化 ＋ EXT-盘前正式复活（路径②）**。正式 §6 三选一结算仍待判日（as-of 12-02 = **12-17**，或 12 月开跑会）。本节只更新证据状态，不重呈「未决三选一」。

| §6 选项 | 本轮证据状态更新 | 诚实结论 |
|---|---|---|
| ① 降频·保留正期望子集 | S1 前瞻翻负触发停止（§5）＋C12 封＋财报夜判别器空（§4）⇒ **无存活事前正子集预测器**；无差别降频 netbps 恒等不变（Livermore §14.2） | **止血姑息，非转正杠杆**；唯一在跑候选已关闭 |
| ② 换类别·新入场源 | 用户已选 EXT 复活；但复活**未成立**（M1 INSUFFICIENT／M2 SIM 上界／M3 未做／KR4 超编） | **唯一可能改变 E[毛 edge] 来源的根本杠杆**，须前瞻证据＋治理，非历史 t4.87 即复活 |
| ③ 承认无 edge | post n≥120 仍 ≤0 ∧ CI 含 0 即触发（判据原文一字未动） | 诚实兜底；当前 post n62<120 功效不足，**不预判** |

**对「提升盈利」的诚实回答**：现有数据**无「自由开放＋正交＋毛>0＋功效足＋可直接立项」的新入场源**（Livermore §16.6）；DA 局部修法全封；EXT 复活是用户选定的前进方向但**尚未证明**。⇒ **当前不存在可立即部署、有证据支持的合规盈利行为变更**。最高价值动作 = 备好 12-17 裁决 ＋ 按 revival DEB 执行 EXT 复活前瞻测量（M1 前瞻／M3 实盘保真），而非再加一个门。

## 9. 回应用户「策略实现」：须用户裁决项清单（agent 不自动启动）

1. **§6 正式结算**（12-17 或 12 月开跑会）：三选一裁决；判据人群=post、n≥120 门、CI 口径一字未动。
2. **EXT 复活前瞻批**：是否批准 RFC-149 新前瞻窗预注册 ＋ KR4 腾位/豁免 ＋ 委托 M1 前瞻两对照（覆盖审计先行）＋ M3 前瞻实盘保真（滑点/借券/瞬时点差）。富途日历历史补库（M1 步骤 a）技术路径本轮已验证可行（零配额、阳性对照通过），但**写库属数据采集行为变更，须另批**；M1 历史仍 INSUFFICIENT，复活结论须前瞻。
3. **DA 处置**：是否按 §18 合法菜单冻结止血/作参照基线（不改阈值/不加门），等待 §6 裁决。
4. **盘后 SIM 边界处置**（a 独立循环补 RTH 相位闸 / b telemetry 标签＋基线剔除）仍待裁（handoff 12-03 13:38 条目），本轮未实施。

**agent 本轮可做且已做**：只读复审＋口径纠正＋财报日独立核验＋决策包落档。**未做且不擅自做**：任何行为变更、新门/新影子、commit/push/重启/下单、富途日历写库、EXT 自动复活。

## 10. 凭据 / 验证 / 未验证 / 回滚

- **凭据**：新增本 DEB（纯 .md）＋ handoff 头部条目。起点 HEAD=`ea9b24d64`；`git status --porcelain -- app/ scripts/ config/ tests/` 空（4 个他人未归属 probe 未触碰）。**唯一非文档写** = 复跑 S1 评估器刷新 `data/s1_cohort/latest.json`（评估器自身产物，eval_on_demand 只读 DB）；其余产物全在 `/tmp/profit_review_1203/`。富途探针只读零配额、无订阅、无下单、不写库。
- **验证（可复跑）**：①`./venv/bin/python /tmp/profit_review_1203/verify.py`（官方判分器 import，自然 11 月/rolling/post 三窗＋方向×隔夜＋OGS 分类＋财报覆盖）与 `verify_rerun_1203.log` 逐字一致；②官方 JSON `/tmp/profit_review_1203/okr_asof_1202.json`（判分器 as-of 12-02）；③`./venv/bin/python /tmp/profit_review_1203/earnings_verify.py`＋`earnings_verify_control.log`（富途历史日历，NVDA/MU 阳性对照）；④S1 `data/s1_cohort/latest.json`（forward_n39/net−4.80/stop_triggered）。
- **未验证（必读）**：①5 笔 event_gap 的**具体非财报驱动**未归因（只证「非该票自身财报」）；②富途历史日历**完整性**无独立第二源对账（阳性对照 NVDA/MU 通过，但非全量保证）；③OGS 分类用 rolling（13 笔全在 11 月，与自然 11 月同集合）；④post n62<120 功效不足，§6 不预判；⑤EXT 复活毛 edge 未前瞻证实，M2 净+32.72 是 SIM 上界；⑥本轮无全仓 pytest（纯只读＋.md），不构成盈利证据；⑦12-02 单日+$91.16 仅描述，经济证据仍为零。
- **回滚**：`git revert` 本 commit（纯 .md，无服务回滚/无配置项/无数据迁移）；S1 latest.json 为评估器只读复跑产物，重跑即恢复，无交易语义。
