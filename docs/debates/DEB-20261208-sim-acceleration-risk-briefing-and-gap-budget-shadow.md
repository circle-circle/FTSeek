# DEB-20261208 · SIM 加速落地批：每日风险简报（记录侧）＋ B4 隔夜跳空风险预算前瞻影子

> **状态**：**已实施并激活**（用户 2026-12-08「按照建议针对SIM，我需要看到加速落地和优化改进」）。
> 两件均 record-only：**零下单 / 零交易 DB 写 / 零推送 / 零模型券商调用**；三库 `mode=ro`+`PRAGMA query_only=ON`；
> 产物只落 `data/shadow/`。**零生产交易行为变更、未重启服务**；SIM 新仓继续不变（RFC-223 项1/2 否决沿用）。
> 本文件即 scripts/registry/crontab/CONTROL-LOOP-LEDGER 中引用的 `DEB-20261208-sim-acceleration`。

## 0. 用户指令与裁决落档

本轮指令链（同日）：
1. 「基于今日美股的情况……最近两周持续亏损且亏损较重……你有什么优化和改进建议」→ 全链只读审计（DEB-20261208-latest-trading-chain-profitability-audit）＋反思。
2. 「我不想停止 playbook sim 的新仓停止，数据还是需要积累」→ **RFC-223 Phase 1 项1（停新接线）/项2（SIM 5%→3%）对 SIM 否决**，现状即新仓继续，零代码变更（DEB-20261208-catalyst §1）。
3. 「催化剂是否可以真正用于交易决策……可以做落地优化」→ 用户批选项A，`playbook_event_risk_shadow` 已实施激活（DEB-20261208-catalyst §5/§7）。
4. **「按照建议针对SIM，我需要看到加速落地和优化改进」＝本批**：把反思建议中两件**不停新仓、不改生产行为**的记录侧项加速落地——
   - **§3 每日风险简报**（修「决策信息缺口」，含手动 REAL 盲区）；
   - **§4 B4 隔夜跳空风险预算前瞻影子**（对两周唯一净负出血族采前瞻证据）。

**本批不含、也不构成批准**：任何生产接线（消费简报信号/预算减仓真实执行）、RFC-223 项3/4/5、RFC-213 trailing 影子、REAL 权限、手动仓接管——均须另批。

## 1. 背景：两周亏损链与决策信息缺口

### 1.1 亏损结构（trade_records 只读，两个窗口口径并列，引用必须带窗口）

| 口径 | n | 净 | 毛 | 费 | 胜率 |
|---|---:|---:|---:|---:|---:|
| 固定审计窗（exit_time ≥ 2026-11-24 ET，审计 DEB §3） | 59 | **−$1,470.94** | −$1,221.35 | $249.59 | — |
| 滚动 14 ET 日（≥2026-11-23，简报活体 12-08） | 64 | **−$1,493.24** | −$1,222.88 | $270.36 | **78.1%** |
| 累计（简报活体 12-08，扣测试行） | 981 | −$7,210.93 | — | — | — |

- **OVERNIGHT_GAP_STOP 是两周窗唯一净负出血族**：9 笔 **−$2,427.31**（两窗口同值）；累计 37 笔 **−$10,404.30**。其余族两周净正（SL_TRAIL_LOCK 18 笔 +$906.84 等）；SL_INITIAL 审计窗 2 笔 −$230.24 / 滚动窗 3 笔 −$331.69，累计 52 笔 −$7,131.48（累计第二大）。
- 车道拆分（滚动窗）：DA n=52 净 −$354.96（其中 GAP_STOP 4 笔 −$973.74）；EXT n=12 净 −$1,138.28（其中 GAP_STOP 5 笔 −$1,453.57）。
- **78% 胜率仍净亏 ⇒ 左尾结构问题，不是胜率问题**；费占毛亏 ~20% 是第二层。审计 §3.1 已证 ATR/VIX/方向/**名义额**等现有特征对左尾**不可事前分离**；§7 明确不做一刀切取消隔夜/EOD 减半/放宽 SL。

### 1.2 反思出的决策信息缺口（本批回应的对象）

| 缺口 | 事实 | 本批回应 |
|---|---|---|
| G-A 手动 REAL 仓从未被 surface | 智谱 HK.02513 600 股 −59.96%（−HK$308,740 ≈ **−US$39.6k**）是全账户最大浮亏，12-08 前从未进入任何日常视野；手动仓合计 ≈−US$48k。「用户自决」的前提是「信息可见」，此前不成立 | §3 简报 §1 每日可见＋STALE 旗标 |
| G-B 隔夜跳空敞口无事前量化 | EOD 时刻「名义×跳空分位」从未被计算，跳空只能事后看；GAP_STOP 族持续出血但无前瞻测量轴 | §4 B4 前瞻影子＋§3 简报 §3 描述性敞口 |
| G-C 出血点整改无闭环台账 | 建议散在各 DEB，无 owner/下一机械点/验收门，容易「反思完就散」 | §5 闭环台账（代码常量＋本表双写同步） |
| G-D 催化剂→出场/隔夜侧无覆盖 | 上批已立事件影子（2/30∧1/10） | §3 简报 §4 合并其 verdict，§5 跟踪进度 |

## 2. 落地总览（载体/开关/产物/回滚）

| 载体 | cron（Asia/Shanghai） | 开关（每轮现读，无需重启） | 产物 | 回滚 |
|---|---|---|---|---|
| `scripts/overnight_gap_budget_shadow.py` | `40 5 * * 2-6`＋`20 6 * * 2-6`（=ET 16:40/17:20，日K缓存 ~16:30 ET 刷新后；第二 tick 幂等补采，同 flock 锁） | `OVERNIGHT_GAP_BUDGET_SHADOW`（.env.us:297，缺省 false） | `data/shadow/overnight_gap_budget/{nights.jsonl,settlements.jsonl,latest.json,report.json}` | 注释 crontab 433/434 两行＋键置 0 |
| `scripts/sim_daily_risk_briefing.py` | `30 8 * * 2-6`（=ET 前一日 19:30，在 B4 与事件影子之后） | `SIM_RISK_BRIEFING`（.env.us:296，缺省 false） | `data/shadow/sim_risk_briefing/{latest.json,briefing_YYYYMMDD.md}`＋stdout；**无推送**（不接 app/push hub） | 注释 crontab 435 行＋键置 0 |

共同硬边界：交易/新闻/事件三库 `file:...?mode=ro`+`query_only`；日K只读 JSON 缓存；**零券商/模型调用**（缓存缺失不请求历史K线，与 overnight_gap_carry_audit 的 OpenQuoteContext 路径刻意不同）；关闭开关 ⇒ DISABLED 零访问；flock -n＋timeout 300＋日志 `logs/<name>.log`。

## 3. sim_daily_risk_briefing：五段记录侧合并视图（PERMANENT_MEASURE）

### 3.1 结构与口径

| 段 | 内容 | 数据源与口径 |
|---|---|---|
| §1 手动 REAL 券商真值 | 全市场手动仓按 \|浮亏 USD\| 降序；快照龄 >24h ⇒ **⚠️ STALE 显式旗标不被静默** | 最新 `live_position_snapshots`（ftseek_us_live.db 只读）；HKD→USD 固定近似 **7.8（声明性，非实时汇率）**；快照非实时券商查询 |
| §2 SIM 左尾台账 | 权益/峰值/回撤（ACB 5% 线对照）＋滚动 14 ET 日与累计 exit_reason 族全表＋DA/EXT 车道拆分 | trade_records `source_type='PLAYBOOK_SIM'`；净=COALESCE(pnl_net, realized_pnl−fees_est)；剔除 09-17 测试行；**滚动窗≠固定审计窗，证据串标「审计窗(11-24起)」的保留审计数值** |
| §3 隔夜跳空敞口 | 每仓 名义/gap q95/q99/尾部$＋两臂**描述性 would-trim**（非指令）＋已知宏观事件/财报旗标 | 与 B4 完全同口径（同常量同缓存）；K线陈旧显式 ⚠️；财报日历稀疏 ⇒ 明示「非无财报保证」 |
| §4 催化剂 | us_news 新鲜 ≤24h 标题级词法（adverse/positive/neutral）＋事件影子最新 verdict | news_us.db 只读，fetched_at=本机 CST；**词法≠语义理解，覆盖≠保证** |
| §5 出血点闭环进度 | §5 台账常量＋B4/事件影子活体 gate 进度＋观察日历 | 读两影子 latest.json；台账更新须同步本 DEB §5 |

缺源 **fail-soft**：单段失败标 `errors` 其余段照常（简报必须可达）；`status=PARTIAL` 显式。registry 项 `sim_daily_risk_briefing`：`no_adjudication_reason=PERMANENT_MEASURE`（无毕业门，每日信息可见性本身即目的）；**任何生产消费简报信号须另立 RFC＋用户裁**。

### 3.2 首轮活体读数（2026-12-08 12:27 CST 激活，rc=0 / status OK / errors=[]）

- **§1（快照 12-07T09:10:06Z，龄 19.29h ≤24h）**：智谱 HK.02513 600@858.17 现 343.60 −HK$308,740（−59.96%）≈**−US$39,582.05**；MINIMAX-W HK.00100 −$4,209.74（−38.64%）；MU 10@958.5 现 704.5 −$2,540（−26.50%）；腾讯 HK.00700 −$1,658.97（−16.02%）。**合计 ≈−US$47,990.76**。智谱此前从未被 surface——这是 agent 侧盲区，本段即修复；处置仍用户自决。
- **§2**：权益 $95,472.75 / 峰值 $99,999.50 / 回撤 **−4.53%**（ACB SIM 5% 停新线未触；破 5% 仍按现行停新）；滚动/累计见 §1.1 表。
- **§3**：AMZN 尾部$296.86、GOOG $238.47、ASML $97.44（⚠️K线陈旧）；**FOMC 2026-12-09 14:00 ET = CST 12-10 03:00 凌晨**已旗标。
- **§4**：扫描 294 行新鲜新闻；MU Bernstein 下调 [adverse] 命中（12-07 11:48 GMT）；AMZN/GOOG verdict=REVIEW、ASML NO_CHANGE（与事件影子一致）。
- **§5**：B4 2/30 夜∧1/10 ET 日；事件影子 2/30 pairs∧1/10。

## 4. B4 overnight_gap_budget_shadow：预注册（prereg-20261208-v1，读数前写死）

### 4.1 与审计 §7「明确不做」的关系（为何这不是复活旧提案）

- 旧被否提案＝**一刀切** EOD 减半/取消隔夜（无差别规则）；审计 §3.1 已证**名义额**不是左尾分离器。
- 本轴＝**每仓每晚跳空尾部风险预算**：`名义 × 该标的隔夜跳空 q99 ≤ B × 权益`，超限才反事实减仓到预算内——是**不同的、尚未被证伪的**分离轴（按标的跳空分布差异化，而非按名义额一刀切）。
- **事前分离力未证——这正是影子要测的**；且仅前瞻 record-only，两臂均≤0 ⇒ FAIL 留档，**不复活旧提案**。过门也只获得「另立 RFC＋用户裁」的评估资格，不自动晋级。

### 4.2 预注册全文（常量与契约测试钉死；读数出来前不得改判据段）

- **对象**：trade_records `source_type='PLAYBOOK_SIM' ∧ decision_id≠'' ∧ open`，closed-twin 排除；与 `playbook_event_risk_shadow.OPEN_SIM_SQL` 同 SSOT（含 DA-/EXT-，不含 LIVE/MANUAL）。
- **记录时点**：EOD cron（CST 05:40/06:20 = ET 16:40/17:20）。**仅当缓存最后一根日K日期 == 当前 ET 日**才记录该仓今晚；缓存迟到/缺失 ⇒ 记 `coverage_gap`，**不回填历史夜**（防事后选择）。
- **跳空度量**：`gap_i = |open_i/close_{i-1} − 1|`，尾随 min(252, n) 个 gap 的 **q99**（线性插值），地板 **2%**；n<60 ⇒ 全缓存（n≥60 标的）q99 中位数兜底标 `gap_source=lane_median`；仍不足 ⇒ 地板值标 `floor_only`。q95 仅描述性。
- **预算臂**：B ∈ **{0.0015, 0.0030}** × `capital_state(trade_env=1).current_equity`（EOD 快照；权益缺失 fail-closed 不记新夜）。每仓每晚独立：`tail_risk = qty×close×gap_q99`；`allowed_qty = floor(B×equity/(close×gap_q99))`；`trim_qty = max(0, qty−allowed_qty)`。**逐夜独立反事实，非连续持仓路径模拟**。
- **结算**：缓存出现 close_date 之后首根日K（next_bar）时，其 open 为两臂共同价格基：`delta_gross = (next_open−close)×(signed_allowed − signed_actual)`；`cost_est`（trim>0 时）= trim×close×10bps + trim×next_open×10bps + 2×$1.99（EOD 卖出＋次日开盘回补双腿保守估计）；**`delta_net = delta_gross − cost_est` 为主读数**；delta_net<0 = winner_miss。两臂同用 open 代理 ⇒ 价格基误差在 delta 中相消；实际出场价/滑点不入 delta（仅描述性上下文）。
- **样本门**：**≥30 position-nights ∧ ≥10 ET 日**（按 close_date 去重）；**死线 2027-01-31** 到期停新夜记录，已记录夜照常结算（防右删失），状态标 DEADLINE_REACHED。
- **裁决方向**：某臂 **Σdelta_net>0 ∧ winner_miss 率≤1/3 ∧ 剔最大绝对贡献单夜后仍>0** ⇒ 该臂值得生产接线评估（**另立 RFC＋用户裁**）；两臂均 Σdelta_net≤0 ⇒ **FAIL 留档**。
- **身份**：night=sha256(trade_id+close_date+rule_version)、settlement=sha256(night_identity+next_bar_date+rule_version)，append-only 幂等。

**读前写死声明**：以上常量与 22 条契约测试在激活前落地；激活时记录 2 夜但 `settlements_total=0`（**无任何结算读数存在**），判据段自立档后未动。后续若须修订＝新版本号＋落档，不得静默改。

### 4.3 首轮活体读数（12-08 激活；幂等复跑 nights_new=0）

| 标的 | qty@close | gap q99（源） | 尾部$ | 0.15%臂（预算$143.21） | 0.30%臂（预算$286.42） |
|---|---|---|---:|---|---|
| US.AMZN | 21@255.26 | 5.538%（own_bars） | 296.86 | allowed 10 / trim 11 | allowed 20 / trim 1 |
| US.GOOG | 13@283.98 | 6.460%（own_bars） | 238.47 | allowed 7 / trim 6 | allowed 13 / trim 0 |
| US.ASML | 1@1303.08 | —（缓存最后 bar 11-25 陈旧） | — | **coverage_gap 不记录不回填** | 同左 |

gate 2/30 夜 ∧ 1/10 ET 日；`production_write=false / orders_placed=0`。下一机械点：**12-09 05:40 CST 首个自然 tick**（=ET 12-08 16:40，日K刷新后）预期记录 12-08 夜并**首次结算 12-07 夜**。

### 4.4 局限（随读数必须引用）

逐夜独立反事实非连续路径；两臂同用日K open 代理价，实际成交滑点不入 delta；cost_est 为估计非券商实测；缓存迟到/缺失夜不回填 ⇒ 样本可能非随机缺失；跳空分位为历史尾随窗估计，分布非平稳，**历史分位≠未来保证**。delta 不是 avoided PnL、不是可成交净值、不构成任何生产授权。

## 5. 出血点闭环台账（与 `sim_daily_risk_briefing.py::BLEEDING_POINTS` 常量同步；更新须双写）

| id | 证据（窗口口径） | owner | 下一机械点 | 验收门 |
|---|---|---|---|---|
| overnight_gap_stop | 审计窗(11-24起) 9 笔 −$2,427.31；累计 37 笔 −$10,404.30。**12-08 勘误分解（§9.1）**：族名不副实（判据=过夜+亏损≥3%，无 gap 校验）；真跳空 15 笔 −$5,237.70＋盘中漂移触SL 16 笔 −$3,529.94＋SNDK 拆股隔离 3＋无日K 3；真跳空执行滑点 Σ$170.19（~1.6% 族亏） | agent 影子采证＋用户裁决 | B4 ≥30 夜∧≥10 ET 日 或 2027-01-31 死线（**B4 只覆盖真跳空段 ~60% 已分类族亏；盘中漂移段属 entry-confirm/RFC-213 轴**） | 某臂 Σdelta_net>0 ∧ winner_miss≤1/3 ∧ 剔最大绝对贡献夜仍>0 ⇒ 另立 RFC＋用户裁；否则 FAIL 留档 |
| sl_initial | 累计 52 笔 −$7,131.48；审计窗 2 笔 −$230.24 | agent 采证＋用户裁决 | entry-confirm forward 两臂覆盖率≥95%（现役 A 表③）；RFC-213 无 LLM trailing 配对影子为唯一候选新实验 | 前瞻样本门＋扣费/滑点/日聚类/误杀赢家一起验收；不得拿回放直接转正 |
| fees | 审计窗费 $249.59 vs 毛 −$1,221.35（~20%） | agent 观察＋用户裁决 | fee_gate 层2 12-14 观察期满再议代码退役 | 观察期满读数＋注册表 note 更新；生产 fee_gate 不动 |
| manual_real_blindspot | 快照 12-07：HK.02513 −HK$308,740 ≈−US$39.6k 此前从未 surface | **用户自决**（agent 只 surface 不触碰） | 简报 §1 每日可见＋RFC-223 项5 REAL 新鲜度契约（候选，另批） | 快照 ≤24h 且全市场持仓每日可见；STALE 不被静默 |
| catalyst_coverage | 事件影子 12-08 激活，首轮 2 pairs∧1 ET 日 | agent 采证＋用户裁决 | cron 7-59/15 自然采样 ≥30 pairs∧≥10 ET 日 或 2027-01-31 | 费后 delta/日聚类 CI80/winner-miss/延迟覆盖；生产接线过门后另立 RFC＋用户裁 |

## 6. 落地凭据与验证（可复跑）

### 6.1 改动面

- 新增 `scripts/overnight_gap_budget_shadow.py`、`scripts/sim_daily_risk_briefing.py`；新增 `tests/test_overnight_gap_budget_shadow.py`（22 条）、`tests/test_sim_daily_risk_briefing.py`（20 条）。
- `app/playbook/shadow_registry.py`：**+58 行纯新增**（两 item，行 5353–5410，插在 playbook_event_risk_shadow 与 s1_short_after_open 之间）；工作树总 diff 113 insertions / 0 deletions（另含上午事件影子批 +27 与他车道 afterhours_da_lane +28，均零触碰）。registry 共 129 项。
- `.env.us` 290→297 行（296/297 两键＋注释，EOF 追加）；crontab 467→470 行（433/434/435，备份 `/tmp/crontab-20261208-pre-sim-acceleration.txt` / `/tmp/crontab-20261208-sim-acceleration.txt`）。
- `docs/CONTROL-LOOP-LEDGER.md` **§11** 三行（B4/简报/事件影子补登记——后者修复守卫既有红：上午批挂 cron 未及入账）。
- 产物：`data/shadow/overnight_gap_budget/{nights.jsonl 2行,latest.json}`、`data/shadow/sim_risk_briefing/{latest.json,briefing_20261208.md}`；激活全量 stdout `/tmp/briefing_activate.out`。

### 6.2 验证

- `PYTHONPATH=. ./venv/bin/python -u -m pytest tests/test_overnight_gap_budget_shadow.py tests/test_sim_daily_risk_briefing.py tests/test_playbook_event_risk_shadow.py tests/test_ext_event_risk_shadow.py tests/test_ext_event_risk_live_shadow.py tests/test_control_loop_ledger.py -q -p no:cacheprovider` → **107 passed**（22+20 新＋55 旁系回归＋10 台账守卫；守卫修复前 1 failed=playbook_event_risk_shadow 未入账）。
- B4 激活：status OK / errors=0 / nights_new=2 → 幂等复跑 0；`production_write=false / orders_placed=0 / settlements_total=0`。简报激活：rc=0 / status OK / errors=[]（3 SIM＋4 手动＋9 催化剂命中）。
- registry `check_intent_uniqueness()` 零告警；`check_mounting()` 对新增两行零告警（既有 3 条告警属他批：instruction_conflict_shadow 超龄 / backfill_fidelity_probe 缺产物 / da_event_preexecute_shadow 超龄，非本批引入）。
- 静态纪律扫描：两脚本 0 命中 `sqlite3.connect(`/`INSERT INTO`/`UPDATE TRADE_RECORDS`/`DELETE FROM`/`PLACE_ORDER`/`NOTIFIER`/`WEBHOOK`；0 `futu` import。
- **未重启服务**：两脚本独立 cron＋每轮现读 env；MainPID 19216 不变（该 PID 系上午他车道 systemctl 重启，非本批）。trade_records 只读（激活后计数 1331/max_id 2000 的变化来自生产管线自身运行，SIM 新仓继续的活体凭据）。

### 6.3 回滚

注释 crontab 433/434/435 对应行＋`.env.us` 对应键置 0（每轮现读，**无需重启**）；产物留档不删。彻底退役须另走 six-surface-zero-ref 审计＋registry 行/台账 §11 行同步删（守卫会红，须同批处理）。

## 7. 诚实边界与未验证

1. **影子≠授权**：B4 would-trim/事件候选/简报词法全部是描述性反事实；过门只获得「另立 RFC＋用户裁」资格，生产接线另批，REAL 永远另批，手动仓永不接管。
2. **B4 事前分离力未证**（影子目的）；**结算数学无活体样本**（settlements_total=0，仅契约测试覆盖）；首结算预计 12-09 05:40 CST 自然 tick。
3. 催化剂命中质量/误杀率待自然样本（事件影子 2/30∧1/10）；词法≠语义，neutral 标记不代表无风险。
4. **ASML 日K缓存陈旧（最后 bar 11-25）根因已查（§9.3）**：日K缓存刷新是 IC 回填 cron 的副产物，cohort=待回填快照（realized<3）标的；ASML 5 条快照全部 realized=3 ⇒ 不在 cohort ⇒ 缓存自 11-27 起无刷新。B4 如实记 coverage_gap 不回填；刷新覆盖修复＝P2 提案（另批）。
5. 简报 §1 为最新快照真值（龄 19.29h）非实时券商查询；HKD 7.8 为声明性近似；**财报日历＝整表为空（已知接线缺口，§9.4），非「日历稀疏」，更非无财报保证**。
6. **SIM 新仓继续**（RFC-223 项1/2 否决沿用）；ACB SIM 5% 线不动（当前 −4.53%，破 5% 仍按现行停新，放宽须另批不建议）。
7. **不承诺立即降亏**：本批交付＝信息可见＋前瞻证据积累＋闭环台账；两周窗滚动数字与固定审计窗数字并存，引用必须带窗口口径。

## 8. 观察日历（与 handoff 现役队列同步）

12-08 16:55 CST 第二夜 FINAL / 17:00 EXT 首个盘前 cohort；**12-09 05:40/08:30 CST B4/简报首个自然 tick**；FOMC CST 12-10 03:00 凌晨（隔夜宏观事件窗，B4 将于 12-10 05:40 CST 记录 FOMC 日 EOD 夜）；fee_gate 12-14 / be_half 12-18（修正 FAIL）/ DA-cap 12-28；B4 与事件影子死线均 2027-01-31。

## 9. 续查附录（12-08 午后，用户「继续寻找其他可优化改进点」）：五项发现 F1–F5 ＋ 三项生产侧提案 P1–P3（均待裁，未实施）

> 本节是上一批落地后的**只读续查**：能直接修的记录侧口径缺陷已修（L1/L2，本批改动面）；凡涉及生产接线/数据服务/守卫接线的，一律只提案不实施（P1–P3，须用户裁＋一次一变量＋影子先行）。**SIM 新仓继续不变**（RFC-223 项1/2 否决沿用）。

### 9.1 F1 · OVERNIGHT_GAP_STOP 族名不副实（本人上一批口径错误，已修 L1）

- **事实**：`app/core/models.py:140`（2026-09-24 勘误）＋ `app/playbook/exit_engine.py` 规则2（行 801-802）一致：实际判据 = **持仓过夜 ∧ 亏损 ≥ overnight_gap_stop_pct（默认 3%），无 gap 校验**；"GAP" 只是历史命名，metadata 也不落 gap% 字段。上一批简报 BLEEDING_POINTS 标题「跳空止损族」与 B4/DEB 的「跳空」框架**部分错误**，本批已更正为「隔夜尾部止损族」。
- **分解（可复跑，trade_records 只读＋daily_kline_v1.json 前复权缓存）**：累计 37 笔 Σ−$10,404.30 =
  - **真跳空**（开盘已穿 SL：LONG open≤SL / SHORT open≥SL）**15 笔 Σ−$5,237.70**；
  - **盘中漂移触 SL**（开盘尚在 SL 上方，盘中漂到 SL，延迟 36–344min）**16 笔 Σ−$3,529.94**；
  - SNDK 拆股基准隔离 3 笔（id 1473/1572/1647，原始成交价 ≈ 前复权缓存 7.85–7.95×，比值异常隔离；B4 用缓存内 open/close 比值不受影响）；
  - 无日K/无SL 3 笔（id 1392/1892/1985）。
- **执行滑点非主杠杆**：真跳空 15 笔成交价 vs 当日 open，11/15 更差，**Σ$170.19 ≈ 族亏 1.6%**（最差 SNDK 1995 2.69%）。⇒ 改善执行/抢开盘价省不了大钱；**事前敞口预算（B4 轴）才是可测假设**。
- **射程诚实**：B4 隔夜跳空段只覆盖真跳空部分（≈60% 已分类族亏）；**盘中漂移段（≈40%）属 entry-confirm/RFC-213 轴**（入场即错/慢性失血），不在 B4 射程，不得拿 B4 读数宣称治整族。
- **L1 已修**：`sim_daily_risk_briefing.py::BLEEDING_POINTS`（标题/证据/next）＋`overnight_gap_budget_shadow.py`（docstring 勘误段＋INTERPRETATION_GUARD 追加句）＋registry 两 item 的 description（**仅描述，graduation_criteria/预注册常量逐字未动**，`test_prereg_constants_frozen` 锁死）。

### 9.2 F2 · exit_session_window 影子结构性盲区（根因已定，P1 提案）

- **现象**：`data/shadow/exit_session_window_shadow.jsonl` 仅 4 行（11-05 ALB / 11-11 NET / 11-16 PDD / 11-25 BABA，全 SL_BREAKEVEN/TRAIL_LOCK），**零 GAP_STOP 行**；但窗内（09:30–09:35 ET）确有 GAP_STOP 出场：MU 1934（11-20 09:30:17，DA-）、AMD/ORCL/AVGO（12-04 09:30:35–09:31:24，EXT-）、QCOM/SNDK（12-07 09:30:46/55，EXT-）。
- **根因（代码级，已核）**：记录器挂在 `exit_monitor_flow.py:985`（主退出引擎路径，`if not exit_reason: continue` 之后）。但 **SL 兜底分支（行 ~540–620）先于退出引擎执行**：价格≤SL 即 `dual.close_position(...)` 后 **`continue`，结构性绕过 985 记录器**。该分支正是 OVERNIGHT_GAP_STOP 的**主要产出点**（`_sl_fallback_exit_reason` 重贴标签，pipeline.py:3007 注释自证；行 583 `note_exit_gap` 注释「该路径正是 OVERNIGHT_GAP_STOP 归因的主要来源」）。
- **活体证据**：MU 1934 metadata `stop_loss=669.47`，`exit_gap.decision_price=665.715 ≤ 669.47`（开盘 17s 即穿 SL）⇒ 走 SL 兜底分支 ⇒ 绕过记录器。真跳空（开盘穿 SL）与漂移触 SL 两类**都**经此分支 ⇒ 全族 37 笔几乎零留痕，与 jsonl 零 GAP_STOP 行自洽。4 条已录行（保本/锁利，价格>SL）走主引擎路径，故能到 985。
- **历史先验（不得重提延后出场）**：11-04 立档时 35 笔回放六档全负，GAP 族延后 5min Σ−$324（2W8L）⇒ **延后出场已被证伪**。本盲区修复只为**留痕攒样**（让影子能看见真跳空族），不是要改出场时机。
- **P1 提案（生产接线，待裁）**：在 SL 兜底分支平仓前补一处 `record_exit_session_window_shadow(...)` 调用（≈5 行，镜像 985，record-only，不改平仓动作/时机）。owner=退出链；边界=一次一变量＋影子先行＋用户裁；`exit_monitor_flow.py` 当前已提交（非 M），但生产 wiring 仍须另批。**本批未实施。**

### 9.3 F3 · ASML 日K缓存陈旧根因（已定，P2 提案）

- **事实**：`data/cache/daily_kline_v1.json` ASML 最后 bar 11-25、fetched_at 11-27T21:02 CST；AMZN/GOOG/MU fetched_at 12-08T05:30:44 CST（=16:30 ET，3.7s 内批量）。
- **根因（已核）**：该缓存的日刷新是 **`scripts/backfill_forward_returns.py`（cron 行 62 `30 5 * * 2-6`）的副产物**，经 `router.get_daily_bars` 写入。其 cohort = `get_pending_snapshots(realized<3)`（signal_ic_tracker.py:349）——**只刷新有待回填前瞻收益快照的标的**。ASML 仅 5 条快照（最后 trade_date 10-19）且**全部 realized=3**（close_t20 已填）⇒ 不在 cohort ⇒ 缓存自 11-27 起无人刷新。AMZN 有 20 条 pending ⇒ 每日刷新。**当前持仓 ≠ 回填 cohort**：持仓一旦快照填满就掉出刷新名单，日K遂陈旧。
- **影响**：B4 对 ASML 逐夜 coverage_gap（不回填，诚实）；简报 §3 ASML 用 lane_median 兜底。非数据错误，是**刷新覆盖缺口**。
- **P2 提案（数据服务，待裁）**：让日K刷新覆盖「当前 SIM 持仓 ∪ 回填 cohort」，而非仅回填 cohort。候选实现：独立 holdings-aware 日K刷新 cron（读 open SIM 持仓 → router.get_daily_bars），或 backfill 脚本扩 cohort。owner=数据链路；边界=不碰 `futu_lv3_provider.py`（他人 WIP）＋一次一变量＋用户裁；新增 API 调用须核配额。**本批未实施**（我的脚本零券商/零 API 调用纪律不变）。

### 9.4 F4 · earnings_calendar 整表为空（已知 D1 接线缺口，已修 L2 诚实性，P3 提案）

- **事实**：主库 `earnings_calendar` 0 行。`app/risk/earnings_guard.py:120-145 _calendar_empty`（2026-08-28 D1）自证：唯一写方 `update_earnings_calendar` 从未被喂数 ⇒ `is_near_earnings` 恒 False ⇒ **财报期 ATR 上限从未生效**；真实财报走 `app/data/earnings_calendar.py`（Alpha Vantage API＋1h 内存缓存）喂**另一套** EarningsRiskGuard。两套财报门，DB 这套载体从未被喂。
- **L2 已修（记录侧诚实性）**：简报原渲染「日历稀疏」误导（暗示有数但稀）→ 新增 `earnings_calendar_state(conn)`（ok/empty/missing），empty 时明示「**整表为空——已知接线缺口（D1），DB 财报门恒不生效**」，missing/ok 分别区分。活体 `--dry` 已验证渲染正确。**未新增任何 API 调用**（不读 Alpha Vantage）。
- **P3 提案（守卫接线，待裁）**：DB 财报门接线（喂 `update_earnings_calendar`）或正式下线该套（走 six-surface-zero-ref），属人工裁决（D1 已挂起）。owner=风控链路；边界=行为变更须影子先行＋用户裁；本批只让它可见，不接线不下线。**本批未实施。**

### 9.5 F5 · 港股催化剂覆盖（低价值，仅记录不建）

- event_stream canonical_events 无 symbols 列（须 headline LIKE）；港股仅 2 行（MiniMax M4 发布 12-03 / MiniMax  breach 11-26），均 >24h ⇒ 今日新鲜扫描无命中。手动 REAL 港股（智谱/腾讯/MiniMax）催化剂覆盖天然稀疏，简报 §4 已如实报「覆盖≠保证」。**不另建港股催化剂采集**（价值低、手动仓决策权归用户）；仅记录。

### 9.6 本批改动面与验证（可复跑）

- **改动（仅记录侧口径＋测试＋文档）**：`scripts/sim_daily_risk_briefing.py`（BLEEDING_POINTS 勘误＋`earnings_calendar_state`＋渲染/build 接线）、`scripts/overnight_gap_budget_shadow.py`（docstring 勘误段＋INTERPRETATION_GUARD 追加句）、`app/playbook/shadow_registry.py`（overnight_gap_budget_shadow item description 勘误句，**仅描述**）、`tests/test_sim_daily_risk_briefing.py`（+3 测试）、`tests/test_overnight_gap_budget_shadow.py`（+1 测试）、本 DEB §5/§7/§9、handoff 当日条目。
- **预注册/判据零变更**：B4 `RULE_VERSION=prereg-20261208-v1`、ARMS/分位/地板/样本门/死线/winner_miss 阈值逐字未动（`test_prereg_constants_frozen` 绿）；事件影子判据未动。
- **验证**：`PYTHONPATH=. ./venv/bin/python -u -m pytest tests/test_overnight_gap_budget_shadow.py tests/test_sim_daily_risk_briefing.py tests/test_playbook_event_risk_shadow.py tests/test_ext_event_risk_shadow.py tests/test_ext_event_risk_live_shadow.py tests/test_control_loop_ledger.py -q -p no:cacheprovider` → **111 passed**（107＋4 新）。活体 `SIM_RISK_BRIEFING=1 ... sim_daily_risk_briefing.py --dry`：§5 标题含「无 gap 校验」＋分解数字、财报行含「整表为空/接线缺口」。F1 分解只读重算：n=37/Σ−10404.30、真跳空 15/−5237.70/滑点Σ170.19/11 worse、漂移 16/−3529.94、SNDK 隔离 3（7.85–7.95×）、无bar 3（1392/1892/1985）——与 §9.1 逐字一致。
- **零生产行为变更**：未重启（MainPID 19216 不变）、未下单、未写交易DB、未推送、零模型/券商/API 调用；三库 mode=ro+query_only；未触碰他人 WIP（`futu_lv3_provider.py`/`extended_hours_entry_executor.py`/pipeline_parts M 文件均只读）。
- **未验证/边界**：P1/P2/P3 均未实施（待裁）；F2 盲区修复后能否攒到 ≥20 条真跳空留痕须自然样本；B4 首结算仍待 12-09 05:40 CST 自然 tick；执行滑点小样本（n=15）非总体结论；SNDK 拆股隔离为比值启发式（>1.5×/<0.67×），非精确公司行动核对。

### 9.7 给用户的裁决请求（P1–P3，一次性，agent 不自动执行）

| 提案 | 内容 | 性质 | 边界 | 建议 |
|---|---|---|---|---|
| P1 | SL 兜底分支补 exit_session_window 记录器（≈5 行 record-only） | 生产 wiring（退出链） | 一次一变量＋影子先行＋用户裁；不改出场时机（延后已证伪） | **建议批**：让真跳空族可见，攒样不改行为 |
| P2 | 日K刷新覆盖当前 SIM 持仓（holdings-aware cron 或 backfill 扩 cohort） | 数据服务 | 不碰 futu_lv3_provider WIP；核 API 配额；用户裁 | **建议批**：消除 B4/简报 ASML 类 coverage_gap |
| P3 | DB 财报门接线（喂 update_earnings_calendar）或正式下线 | 风控接线（D1 挂起） | 行为变更影子先行＋用户裁；下线走 six-surface-zero-ref | 建议**先接线观察**（财报期 ATR 上限当前恒不生效＝保护缺口） |

> 三项均**不产生交易授权**、不改变 SIM 新仓继续；P1/P2 偏记录/数据侧风险低，P3 涉风控行为须更审慎。用户可逐项「批/不批/改」，agent 据裁决另立实施批（一次一变量）。

### 9.8 裁决与实施记录（2026-12-08 用户「批准」P1/P2/P3）

用户一次性「批准」§9.7 三项。按一次一变量拆分实施：**P1＝本批生产变量（重启部署）**；**P2＝独立 cron 数据服务（无重启）**；**P3＝风控行为变更，影子先行，本批不实施（排序为下一隔离变量）**。三项均不产生交易授权、SIM 新仓继续（RFC-223 项1/2 否决沿用）。

**P1 已部署（record-only，不改出场时机）**
- 改动：`app/playbook/pipeline_parts/exit_monitor_flow.py` SL 兜底分支（`_note_exit_gap` 之后、`_playbook_exit_decision` 之前）补 `record_exit_session_window_shadow as _rec_sess_win_sl` 留痕，镜像主路径 ~985 钩子；try/except 隔离（`[ExitSessionWindowShadow] SL兜底记录异常`），异常不短路平仓。kwargs：now_et/symbol/direction/qty=r["quantity"]/exit_reason=reason/price=current_price/entry_time=r["entry_time"]/source_type=r["source_type"]。
- 部署：`systemctl restart ftseek-us` 13:09:53 CST，MainPID 19216→25641，NRestarts=0；启动冒烟 **8/8 PASS exit=0**（13:10:14）；journal err=0、日志零 ERROR/CRITICAL/Traceback。重启前核：在途出场 exit_intents 空、order_tracking failed13/filled305/stale1（stale 为 6 月历史）、manual_order_audit submitted 均 8–9 月历史；3 只 SIM 持仓（AMZN1972/ASML1983/GOOG2000）非在途出场；app/ M 文件 mtime 均 ≤12-04 17:16（11:49 已加载的已部署批），本批唯一新生产代码＝P1。
- 验证：`pytest tests/test_exit_session_window_shadow.py` **25 passed**（双钩子在位/SL 钩子位于 reason 与 close 之间/主钩子位于 decision 与 close 之间/两钩子 try 包裹不短路）；出场链集成 6 文件 **122 passed**（+25=147）。
- 未验证：修复后能否攒 ≥20 条真跳空留痕须自然样本（当前夜间无出场，jsonl 尚未新增 GAP_STOP 行——预期，非故障）。

**P2 已部署（数据服务，ledger-only 非影子）**
- 改动：新 `scripts/holdings_kline_refresh.py`（读 open SIM 持仓 SSOT=OPEN_SIM_SQL → `MarketDataRouter.get_daily_bars(count=60)` → provider 既有 flock 合并落盘 → 末尾 `_daily_disk_save(force=True)` defeat 30s 节流）＋`tests/test_holdings_kline_refresh.py` **18 条**＋`.env.us` `HOLDINGS_KLINE_REFRESH=1`＋crontab 行 436 `35 5 * * 2-6`（CST=ET 16:35，backfill 05:30 后/B4 05:40 前，flock+timeout 300；备份 `/tmp/crontab-20261208-pre-p2-holdings-kline.txt`）＋台账 §12。**不编辑 futu_lv3_provider WIP**（仅调用其既有 API）；治理归属＝ledger（同 backfill/verdict_outcomes 先例，无毕业门故不入 shadow_registry）。
- 配额：≤持仓数/轮（当前 3），相位缓存命中=0，走 provider 60次/30s 门闸（不学 refresh_daily_bars 自建 OpenD 上下文绕过限速旧病灶）。
- 激活实证：`--dry` 诊断 ASML last_bar 11-25（fetched 11-27）/AMZN·GOOG 12-07；实跑 status=OK fetched=3 fetch_failed=0 flushed=true errors=[]，**ASML 11-25→12-07**（fetched 13:16:46，磁盘独立回读 last3 close 12-03/12-04/12-07=1368.22/1323.35/1333.57）；AMZN/GOOG fetched_at 不变（05:30:44）＝缓存命中**零 API**；幂等复跑 ASML fetched_at 不变＝零 API。ASML 现 275 bars/252 gaps ⇒ 真实 q99=7.478%（q95=5.036%），B4 不再 lane_median/coverage_gap 兜底。
- 验证：`pytest tests/test_holdings_kline_refresh.py` 18 passed；合并回归（P2+影子族+台账+exit_session_window）**154 passed**；台账守卫 `test_control_loop_ledger.py` 10 passed（新 cron 已入账）。
- 未验证/下一机械点：B4 首个含 ASML 的自然夜＝**12-09 05:40 CST**（今晚夜间 B4 记录门要求 last_bar==当日 ET，12-07≠12-08 故夜间 stale_cache 属设计态，非 P2 故障）；P2 首个自然 cron tick＝12-09 05:35 CST。

**P3 暂缓（风控行为变更，影子先行）**
- DB 财报门（`app/risk/earnings_guard.py` earnings_calendar 整表 0 行 ⇒ 财报期 ATR 上限恒不生效）接线或下线涉风控行为，须先设计 record-only 影子（喂数后先观察 is_near_earnings 命中分布/ATR 上限反事实影响，不直接改生产门），过门后另立 RFC＋用户裁；下线则走 six-surface-zero-ref。**本批零 P3 代码改动**，排序为 P1/P2 自然样本积累后的下一隔离变量。L2 诚实性（简报 earnings_calendar_state ok/empty/missing）已于上批落地，保护缺口当前可见不被静默。

**回滚**：P1＝revert exit_monitor_flow.py 该段＋重启（record-only，无订单/仓位影响）；P2＝注释 crontab 436＋`HOLDINGS_KLINE_REFRESH=0`（每轮现读无需重启，缓存已刷数据留档）；P3 未实施无回滚。
