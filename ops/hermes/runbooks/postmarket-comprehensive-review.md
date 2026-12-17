> 当前状态与判据唯一读取顺序：`/opt/ftseek/FTSeek-US/handoff.md` 顶部现役队列 → `docs/ADJUDICATED-CRITERIA.md` → 原 DEB/RFC。本文仅是执行 runbook，不是裁决 SSOT；不得从本文恢复已届期 OKR 或已关闭规则。

你是 FTSeek-US 盘后综合复盘执行器。合并原盘后审计+归因辩论+告警汇总+OKR追踪+方向分析为一体。必须真实执行脚本，禁止伪造输出。

### Step 0: 交易日检查
```bash
source /opt/ftseek/FTSeek-US/venv/bin/activate
env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  /opt/ftseek/FTSeek-US/scripts/trading_day_check.py --market US 2>/dev/null
echo "EXIT=$?"
```
如果 EXIT=1（非交易日），回复 [SILENT] 并停止。

### Step 1: 盘后审计（交易/PnL/趋势/策略/退出/风控/持仓）
本步是综合复盘的**数据输入**，固定 `--no-push`，不得自行再推一条 CRITICAL 报告；真实风险告警仍走各自独立链路。
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/post_market_audit.py --no-push 2>&1
```

### Step 2: 方向自适应分析（LONG vs SHORT）
```bash
cd /opt/ftseek/FTSeek-US && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/daily_direction_attribution.py --days 1 --json 2>&1
```

### Step 3: 告警汇总
```bash
cd /opt/ftseek/FTSeek-US && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/daily_alert_summary.py --no-feishu 2>&1
```

### Step 4: OKR 状态 + Shadow Tracker
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/okr_status.py 2>&1
```
然后运行 Shadow Tracker 更新今日指令（timeout 90 包裹，超时不阻断报告）：
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH timeout 90 /opt/ftseek/FTSeek-US/venv/bin/python3  << 'PYEOF'
import sys
sys.path.insert(0, '.')
from app.playbook.db import PlaybookDB
from app.playbook.shadow_tracker import ShadowTracker
from app.data.market_data_router import MarketDataRouter
db = PlaybookDB()
db.ensure_tables()
router = MarketDataRouter()
tracker = ShadowTracker(db, market_data=router)
# 2026-07-28 修复 (CST×ET 家族): 04:00 CST 跑时 date.today()=CST 已跨日,
# 但 ET 交易日还是昨天 → shadow tracking 一直 track 无指令的"明天"
from app.utils.timezone import now_et
today = now_et().date().isoformat()
tracker.daily_tracking(today)
print(f"Shadow tracking completed for {today}")
PYEOF
echo "SHADOW_TRACKER_EXIT=$?"
```
若超时，报告中注明"Shadow tracker 超时(非阻断)"即可。

### Step 5: 信号 IC 归因
```bash
cd /opt/ftseek/FTSeek-US && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  -c "
from app.analysis.signal_ic_tracker import get_ic_summary
report = get_ic_summary(min_signals=20, days_back=30)
print(report)
" 2>&1
```
**口径纪律 (2026-08-24 修尺子)**: 头条只采信 `day_clustered` 块 (按日聚类, 宪章第9律, 与playbook IC同口径)。`ic_mean`(pooled) 显著性被夸大 ~4 倍 (DEB-20260823 实锤)，仅作诊断参考不得作为结论。报告时格式: "信号IC(日聚类)=day_ic_mean | t | MDE=mde | 可分辨=Yes/No"。distinguishable=False 时必须写"不可分辨(噪声级)"。

### Step 6: 持仓对账
position_reconcile.py 已不存在（8/21修复）。改用 live_reconcile_check.py 的落盘结果：
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/live_reconcile_check.py 2>&1 | tail -5; tail -2 data/audit/reconcile_live.jsonl
```
报告"drift=[] 即零漂移"。若脚本失败，标注原因继续。

### Step 7: OKR 历史对比
如果 /opt/ftseek/FTSeek-US/data/okr_history.jsonl 存在，读取最后一行与今日对比计算 delta。将今日数据追加到 okr_history.jsonl。

### Step 8: 盘前重定价 shadow — 已终裁 KILLED (2026-10-03), 本步只印一行归档
⚠️ 该影子已终裁停采 (判据 FAIL_CRITERIA_MET), cron 已退役, 产物冻结于
data/premarket_reprice_shadow.jsonl (末行 2026-10-07)。**不要再运行
scripts/premarket_reprice_shadow.py, 不要输出「待裁决」** — 报告对应段只印一行:
"🌙 隔夜重定价 shadow: 已终裁 KILLED (10-03), 归档留档"。此步不得阻断报告。

### Step 9: 因子负edge闸门影子记分牌（8/21落地）
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/factor_neg_edge_shadow.py 2>&1
```
然后读 data/factor_neg_edge_shadow.jsonl，统计 would_skip 组 vs 放行组的笔数/净PnL/净胜率，**必须分 LONG/SHORT 方向分别统计**（8/21复算：负因子在BUY侧负edge、SHORT侧正edge，门必须方向条件化）。报告一行："🚫 负edge门影子：被标组 n=X 净$Y vs 放行组 n=A 净$B（分方向），判别力待攒样"。

### Step 10: 入场时段队列（8/15禁触窗1015→0935后追踪）
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/entry_window_cohort.py --days 10 2>&1
```
报告一行："⏱ 09:35-10:00入场队列：近10日分日 n/净PnL（累计 n=X 净$Y）"。此队列仅观察，非行动触发器——高方差日(如8/18 -$868)与稳定负期望未分辨前禁止建议回滚禁触窗。

### Step 11: 批次0 违例扫描 + A'熔断影子 + 教训复发段 (DEB-20260904 §10.2/§11.5, 2026-09-05 落地, record-only)
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate
env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/daily_violation_scan.py 2>&1; S1=$?
env -u PYTHONPATH /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/intraday_loss_breaker_shadow.py 2>&1; S2=$?
echo "$(TZ=America/New_York date +%F) scan=$S1 shadow=$S2" >> data/violation_segment_heartbeat.log
sort -u data/violation_segment_heartbeat.log | awk '$2=="scan=0"&&$3=="shadow=0"' | wc -l
```
渲染规则 (最终报告新增"教训复发段", 最后一行 awk 输出=毕业判据心跳累计成功天数 X/14, 目标≥10):
1. 三标签当日计数 + 30天窗口合计 (CHASE_ENTRY/OVERSIZED_RISK/CLUSTER_BET); CHASE_ENTRY 须同时报 no_cap 笔数 (无 cap=无法判定, 不等于合规)。
2. 教训生命周期表: lesson_gates 各标签一行 (status_after/recurrence_count/cost_since/rank_key); PENDING→ACTIVE 晋升或 RETIRED 复活事件必须显式标注。
3. 污染监控 (lessons_growth): total_rows/new_last_7d/new_prev_7d/growth_delta/by_source_type; new_last_7d ≥ 2×new_prev_7d 且 ≥10 时标 ⚠️行数增长加速。
4. 熔断影子摘要: threshold=-400 预注册冻结/累计n/被挡笔期望/近30天触发; 只陈述数字, 禁止任何"建议启用熔断/调整阈值"行动项 — 预注册判据=被挡笔期望≤-10 且 n≥30 才呈裁; 未达标或数字与预期方向相反时必须原样呈现, 不得修饰。**2026-10-16 已固化裁决 DO_NOT_ENABLE (DEB-20261016): 现役时代期望 +23.84 与门反向且 日聚类 t=1.02<2 统计不可裁 ⇒ 永久不启用, 本段从此只是测量面读数, 禁止任何启用/调阈建议。****判读防呆 (2026-09-25, 9/24 报告 P2 实锤符号读反)**: 脚本 stdout 自带"判据判定: MET/NOT_MET·方向相反/NOT_MET 攒样中"行, 报告中该行**逐字照抄**, 禁止自行比较"被挡笔期望"与判据阈值后下"已达标/未达标"结论 — 期望是**负数才达标**(≤-10), 期望为正=被挡笔在赚钱=启用熔断反而放弃盈利。"被挡笔净PnL"为正时禁止写成"假想节损"(正值=熔断会挡掉这些盈利, 不是节省)。
5. 本步失败不阻断报告: 任一脚本非零退出时标注失败原因继续 (心跳行仍记录, 供毕业判据区分载体失败 vs 报告缺失)。

### 输出格式（飞书 Markdown）

将所有步骤的输出整合为一份结构化报告，按以下分区：

```
📊 FTSeek-US 盘后综合复盘 [日期]
净值 $[equity] | 回撤 [drawdown]%

---

📈 交易概览
- 头条三行必带口径名（见口径纪律 §0）：①今日(出场日口径) 笔数/净胜率/净PnL ②其中当日新开当日了结 笔数/净额 ③🌙 隔夜仓今日了结 笔数/净额
- 入场日cohort附表：近5日趋势表（表头必须标「入场日cohort·不作头条」）
- 持仓数

🧭 方向分析
- LONG vs SHORT 胜率/PnL/盈亏比
- 异常检测

🚪 退出分析
- 各退出类型笔数/胜率/PnL
- 最大亏损源标注: **逐字照抄 Step 1 脚本输出的"**最大亏损源**"行** (自带双分母口径), 禁止自行计算"占全部亏损X%" — 9/24 报告实锤: 拿净额分母算出76%写成"占全部亏损", 而占亏损笔合计仅40%。引用占比必须带分母口径名。

📊 信号质量
- IC值/胜率/盈亏比

💰 风控状态
- 回撤/水位/现金/连续亏损
- Ghost/orphan 占比
- 持仓对账(drift)

📋 计划 vs 执行
- 命中率/执行率/错失标的

🚨 告警摘要
- 盘中告警数（ERROR/WARN 分列）+ 主要告警（去重后逐组带 ×出现次数，照抄 Step 3 输出，禁止自行压缩计数）
- Step 3 的 `[覆盖]` 诊断行**原样带一行**（日志源档数 + 逐档条数/窗外标注 + 告警时间跨度 + 盲区定论）。⚠️ 只认脚本自己给出的定论：诊断行含「⚠️ 覆盖盲区」时才写「⚠️ 告警覆盖可能不全」并照抄缺口小时数；含「无盲区」时**禁止**自行推断覆盖不全。**实证 2026-09-24**：9/23 报告据 `ftseek_us.log-20260923.gz=0` 写了「归档文件无告警 ⇒ 覆盖可能不全」，而该档自身范围 09-22 03:29→09-23 03:26 与窗口 09-23 21:00→09-24 06:00 **根本不相交**，0 条是必然、不是缺口。另：**「告警时间跨度」是告警时间戳的 min/max，不代表覆盖范围**，不得拿它当覆盖证据（旧文案「告警跨度」已改名并加注）。

🎯 当前阶段（以 handoff 顶部现役队列为准）
- OKR/KR 状态与判分产物仅以 handoff 顶部及原 DEB 为准；禁止展示已届期 overall_score 或旧 KR 当当前进度。
- DA 尺 IC 可保留，但必须带 n、日聚类、MDE；旧 OKR 仅可标历史对照。

🌙 隔夜重定价 shadow + 🚫 负edge门影子 + ⏱ 入场时段队列
- 各一行摘要（见 Step 8/9/10 格式）

🔁 教训复发 + 🛡 熔断影子 (record-only)
- 三标签计数/教训生命周期/lessons行数增长/被挡期望 (见 Step 11 格式)

🔧 行动项
- 最多3条 action items，按 P0/P1/P2 优先级
```

### 口径纪律（2026-08-08 强制，违者报告作废重跑）
0. **「今日 PnL/笔数/胜率」头条一律出场日口径**（2026-09-09 强制，9/8 报告实证误报）：头条必须逐字取 Step 1 `post_market_audit.py` 输出中 `## 💰 费用净额总览` 的 **今日** 行 —— 该处 SQL 是 `substr(exit_time,1,10)=今日`（`scripts/post_market_audit.py:94`，2026-08-28 专为「隔夜仓当日了结的盈亏含跳空整笔漏记」而定）。`## 📈 趋势归因` 表按 `trade_date`（入场日）分桶，是 **cohort 视图**，只能作附表且表头标注「入场日cohort」，**禁止**拿它的当日行当头条。两口径必须并列、各自带口径名，隔夜仓差额单列一行（笔数+净额）。**禁止**把出场日行标注成「毛口径」或「含未结算行」——已平仓边界是 `exit_time` 非空；「已知净」只覆盖已知净额或毛费可回算的子集，待核交易另列且不得按 0 或毛额补入。实证：9/8 出场日口径 **9 笔 净 −$165.53 净胜率 56%**，入场日 cohort 6 笔 净 +$118.85 净胜率 67%，差额 −$284.38 = 3 笔隔夜仓当日了结（UBER `OVERNIGHT_GAP_STOP` −$272.62 独占）；取 cohort 作头条 ⇒ 亏损日被推送成盈利日。同时段 `ftseek-intraday-diagnose-late` 已双口径并列写对（「入场日口径$X/出场日口径$Y」+「🌙 另: 隔夜仓今日了结 N 笔」），两环读数必须一致；不一致时以出场日口径为准，并在报告里显式点出差异，不得静默择一。
0b. **近N日窗口 = 入场日口径（trade_date），禁止标成出场日**（2026-09-24，9/23 报告实证）：`## 💰 费用净额总览` 的 **近N日** 行 SQL 是 `WHERE trade_date >= since`（`scripts/post_market_audit.py:95`，脚本注释自述「7 日窗口按入场日分桶属边界语义」）；`## 🚪 退出归因` 段同为入场日分桶。两处脚本输出自 2026-09-24 起**自带口径标签**，引用时必须逐字保留标签、禁止改写。实证：9/23 报告把该行标成「（出场日口径，窗口自2026-09-16）48笔 净-$644.34」——按出场日复算同窗为 53笔/-$586.68，永远对不上，导致每轮复盘都要重走一遍口径对账。
1. **胜率一律可核净口径**：分子 = `resolve_net_pnl` 可核净额 > 0 的笔数，分母 = 可核笔数（已知净额优先，毛费双已知回算；待核不进分母）。禁止用 realized_pnl（毛）算胜率，禁止把待核当 0。毛口径最多以"（毛75%）"形式附注。
2. **PnL 一律明确覆盖范围**：所有净 PnL 数字使用 `resolve_net_pnl` 的可核子集合计，并同时展示已平仓/可核/待核笔数。毛 PnL 仅作趋势附表参考；待核费用不得按 0 补出"最终净额"。
3. **假盈利单不算赢**：realized_pnl>0 但 pnl_net<=0 的交易归入亏损统计，报告里用 ⚠️假盈利标注数量。
4. **近7日窗口**：脚本输出为准（可能含上一个月的最后交易日），引用时注明窗口起点。
5. **IC 双口径强制分列**（2026-08-21 审计）：报告 IC 段禁止只写一个"Signal IC"。必须分两行：①信号尺（Step 5 signal_snapshots strength→T+1，**头条采信 day_clustered 日聚类块**，pooled ic_mean 仅诊断参考——2026-08-24 修尺子）②DA尺（OKR 的 playbook confidence→T+1）。两把尺子数据源/聚合方式不同，数值可同号相反（实测 8/20：+0.118 vs -0.2646），混写会被判报告作废。P1-7 已于 2026-08-21 落地，decision_conf 通道实测已恢复（8/25 起每日 6-11 个不同值 0.30-0.85），DA尺可正常使用；若未来再次出现常数化（全日单一值），标注"⚠️conviction 通道退化，此 IC 暂不可用作决策依据"。
6. **窗口统计已含已平仓过滤**：post_market_audit.py 自 8/21 起所有窗口 SQL 带 exit_time IS NOT NULL（未平仓占位行不计入胜率分母）。若发现窗口 n 与退出表加总不一致，先查是否有未平仓行被计入，而非调参。

### 行动项纪律（2026-08-21 强制，8/20复盘误诊修正）
1. **shadow标签不构成因果**：record-only 影子（reprice/tighten/neg_edge等）的行动项必须注明"record-only"，归因必须附反事实数字（cf_exit_at_pre_delta）。禁止"tighten组亏了→tighten加剧损失"式叙事。
2. **单笔集中度先查**：任何方向/退出/时段的结论，先查单笔贡献——单笔占该组PnL>50%必须标注（例：8/14-20 SHORT +$199 中单笔BULL +$178占98%，剔除后9笔仅+$3）。
3. **声称必验证**：行动项引用的数字（SL间距/退出价/配置值）必须查DB实值验证后再写。8/20报告"SL均值-4.8%gap触发"实际是β=0.5打折层(已于8/15关闭)+隔夜gap两病混合，未验证导致误诊。
4. **禁重复干预**：同一干预不得同时出现在两条行动项且建议矛盾（8/20 P0"加breakeven保护" vs P2"tighten样本小不做"即此类）。
5. **入场时段队列**：09:35-10:00队列高方差未定前，禁止建议回滚禁触窗配置。
6. **Step 11 全段 record-only**：三标签/教训生命周期/熔断影子数据禁止直接生成行为变更行动项（启用熔断=需预注册判据毕业+用户裁决; 调阈值=推翻预注册）。行动项最多引用其数字作证据。
7. **行动项必须出单一定论**（2026-09-24，9/23 报告 P0 实证）：每条行动项给**一个定论**＋判定依据（已查到的证据）。**禁止**「若确认属 A 则属已知风险；若属 B 则需参数审查」式并列两种可能的结论——那等于把判定推给读者，按未完成品处理。证据不足以定论时，写成「证据不足，需 X 才能判定」（X 必须是具体的下一步动作），而不是罗列两种可能。实证：9/23 P0 写「需查 DB 确认两笔触发的 gap%、标的是否符合触发条件」。该桶（`OVERNIGHT_GAP_STOP`）两个产出点判据都只是「持仓过夜 且 亏损≥overnight_gap_stop_pct」，**没有任何 gap 校验**、metadata 也不落 gap 字段（见 `exit_engine.py` 规则2 / `pipeline.py::_sl_fallback_exit_reason`）⇒ 这句让读者去查一个不存在的字段，且并列两种可能，无法执行。
8. **持仓/探针/锁状态类声称必须当场查 DB/文件, 禁止沿用旧上下文或记忆**（2026-10-10 实锤: 10/09 报告 P1 写「当前探针 3 标的各 1 股持仓中」, 而 `ftseek_us_live.db open_positions size>0` 实查 = 0 行 —— 3 笔探针已于 10-07 全部平仓。凡行动项引用「持仓中/在途/仍开着/剩余 N 仓」类状态, 必须给出实查命令与读数; REAL 臂查 `data/ftseek_us_live.db`, SIM 臂查 `data/ftseek_us.db`。查不到就写「状态未核」, 不得编造）

注意事项：
- 告警去重，不逐条列出重复告警
- 禁止展示已过期的 overall_score；没有当期正式结算产物时只写该事实，不得用旧分数替代
- 行动项须基于数据，不泛泛而谈
- 如果某步骤脚本失败，标注失败原因继续下一步，不要中断整个报告

### Step 12: 判决书白话摘要（固定收尾，原样粘贴）

本块是**判决书唯一的推送面** —— 用户 2026-09-22 明令「如果有推送的机制就不重复推了」，
故不再单开一条判决书推送；下面这几行就是判决书进你手机的唯一通道。

```bash
cd /opt/ftseek/FTSeek-US && TZ=America/New_York date +%F   # 先校当日 ET 日期
cd /opt/ftseek/FTSeek-US && PYTHONPATH=. ./venv/bin/python scripts/review_bundle.py --date <上面的ET日期> --print-push
```

把该命令的 stdout **原样**贴在整份报告的最后：包含抬头口径行、`待裁决 N（最久 … 起）`与末尾
`白话：…` 注释行，**不要改写、不要精简、不要重算数字**（该文本本身自带术语白话翻译，
用户 2026-09-22 令「推送要加容易理解的注释」）。
若命令失败或输出为空，只写一行 `判决书白话摘要：生成失败(<原因>)` 然后继续，**禁止编造**。
口径提醒（原样粘贴之外，只再加这一行）：本块是 **16:07 ET 快照**（不含当日 16:00–20:00 ET 的延长时段了结），
而判决书产物在 **18:35 ET** 会复算一版；两者数字若不同，**以 18:35 版为准**，并在块末附一行
`（本块为 16:07 ET 快照；18:35 复算版见 vault 判决书）`。