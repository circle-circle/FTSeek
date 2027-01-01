# DEB-20261208 · 催化剂→交易决策可行性核查 ＋ Playbook SIM 持仓事件风险影子（选项A已批已实施）

> **状态**：①用户决策已落档（SIM 新仓继续；RFC-223 Phase 1 项1/2 对 SIM 否决）；②可行性核查完成（全程只读）；③§5 影子提案＝**待用户批准**，批准前零建设。**零生产变更**：未改 .py/config/crontab/.env、未重启、未下单、未触碰任何持仓（含 MU/HK 手动仓）。

## 0. 用户指令（2026-12-08）

「我不想停止playbook sim的新仓停止，数据还是需要积累，其次你既然能找到某些挑空和增长的催化剂，是否可以真正用于交易决策」

＝①**决策**：Playbook SIM 新仓不停（数据积累优先）；②**问题**：跳空/上涨催化剂能否真正进入交易决策。本 DEB 回答②并落档①；提案仅 record-only，不构成任何交易授权。

## 1. 决策落档：SIM 新仓继续

- RFC-223 Phase 1 菜单（DEB-20261208-rfc223-phase0-owner-reconciliation §6）**项1（FLAT_ALL 停新接线）与项2（SIM 5%→3%）对 SIM 不批**（用户 12-08 否决，数据积累优先）。
- **执行该决策无需任何代码变更**：现状即「新仓继续」——FLAT_ALL 无入场消费方（G2），ACB SIM 5% 线在当前峰值回撤 ≈4.5% 下未触发（12-07 23:12:50 GOOG 新开仓为活体凭据）。
- 项3（计量/执行分离）/项4（墓碑宽限）/项5（REAL 新鲜度告警）为**计量/保护面，不停新仓**，仍属另批候选，不受本决策影响。
- **既有护栏不动**：`risk.account.sim.max_peak_drawdown=0.05`（unified_config.yaml:2220）维持。当前 dd≈4.5%，**若破 5% 仍会按现行 ACB 规则停新**——这是既有制度而非本批新增；抬高/删除该 5% 线＝风险放宽，须用户另行显式批准（不建议；审计红线禁止顺带放宽）。
- 自动全平仍不授权；MU REAL 10股 / HK.00100 手动仓仍用户自决，系统不接管。

## 2. 现状核查：催化剂已有一条生产决策路径（SIM 入场侧），缺口在出场/隔夜侧

| 面 | 状态 | 凭据 |
|---|---|---|
| **DA_EVENT_CONTEXT_INJECT=1** | **生产已生效（仅 SIM 指令）**：EventContext 简报注入 DA prompt | .env.us:225；RFC-208 C1 单变量 canary（registry `da_event_prompt_canary` OBSERVING）；app/event_stream/da_prompt_injection.py（advisory_only，Gate/下单/仓位代码不得读 `_event_context`；无效/过期简报不注入） |
| 每日事件简报 | cron 06:30 CST 工作日，≤2 次 LLM | crontab:428 `da_event_context_shadow.py --execute`；brief 12-07：55 事件/48 facts（**3 CORROBORATED / 45 UNVERIFIED**） |
| canary 验收器 | 每日 22:30 CST 监控模式 | crontab:464；latest 12-07 `canary_pass=true`、control.enabled=false、`economic_value_claimed=false`；毕业门＝≥30 position-event pairs ∧ ≥10 ET 日 ∧ valid/research≥control−5pp ∧ 无 ungrounded ID/重复单/绕门，经济评估须 DA-only 费后净 bps＋日聚类 CI/MDE＋误杀成本；**转常态须用户另裁** |
| event_stream 采集 | 4 源 */5min，全 OK | data/event_stream.db source_health（12-08T03:14Z）：FINNHUB/GOOGLE_NEWS/SEC_8K/FEDERAL_REGISTER；canonical_events 49,140 行，含 `published_to_seen_ms` 延迟字段 |
| event_stream_clue | UE 扫描材料（观察/次日供料） | config:2654 `event_stream_clue_enabled: true`；10-18 起 UE 不写当日指令（DA 为主） |
| ext_event_risk_live_shadow | */15 record-only，**仅 EXT-% 持仓** | crontab:431；latest 12-08T03:15Z evaluated=1/no_change=1；SQL `decision_id LIKE 'EXT-%'` ⇒ **不覆盖 PLAYBOOK_SIM** |
| da_event_preexecute_shadow | 执行前简报新鲜度 NO_CHANGE/REVIEW，record-only | registry（OBSERVING） |
| catalyst 模块 | **休眠**：catalyst.enabled=false / reverse_catalyst.enabled=false | config:88/96；历史用户裁「盘中不介入」；reverse 设计＝行情先行→新闻确认→盘前消费，不触发交易 |
| overnight_known_event_flag | **10-23 已退役** | crontab:346-347 注释；死因＝样本饿死（4/20）＋EXT 计划断供 19 日；重开＝新预注册 |
| require_catalyst | 仅 moderate/warning 市况 true；tier 默认 false | config:2834/2845；消费方 signal_pipeline/risk_merger/dynamic_pool |

**结论**：入场侧「催化剂→决策」**已在 SIM 生产运行**（RFC-208 canary 观察中，非新提案、不在本批改动）；**出场/隔夜侧 Playbook SIM 持仓无任何事件再评估覆盖**＝真实缺口（SNDK/QCOM 隔夜跳空止损、MU 手动仓事件冲击均发生在该无覆盖面）。

## 3. 延迟与覆盖实测（诚实边界，全部可复跑）

- **us_news.fetched_at＝本机 CST**（app/data/rsshub_us_news.py:433 `datetime.now().isoformat()`，主机 TZ=Asia/Shanghai）；采集＝cron */3h(:15)（crontab 周末/工作日两行）＋ llm_pipeline 环内 fetch_all（盘中新闻窗 10min）。
- **Bernstein 下调 MU 实例**：published 12-07 11:48:22 GMT（06:48 ET）→ fetched 21:15:26 CST（08:15 ET）＝**滞后 87min，仍早于 09:30 ET 开盘 75min** ⇒ 该例盘前可行动；symbols 自动标注 `["US.MU"]` ✓。
- **event_stream 48h 延迟分布**：published→seen ≤24h 的事件 1,684 条，其中 **≤90min 占 1,224（73%）**；按源均值 GOOGLE_NEWS 82.8min / FINNHUB 269.2min / SEC_8K 8.6min（min 0.3/5.6/0.5min）。
- **覆盖反例（覆盖≠保证）**：Bernstein 下调原文**不在 canonical_events**（Micron 相关仅 18:09 GMT「battleground stock」文，seen 18:29Z＝13:09 ET，已在早盘下跌之后）；us_news 反而抓到。⇒ 双源互补必要，单源不保证抓到催化剂。
- **同日反向信号（误杀成本实例）**：SNDK「The Market Is Getting The NAND Cycle Wrong (Rating Upgrade)」published 12-07 13:52:36 -0500 → fetched 14:15 ET（滞后 23min），与 Bernstein MU 空头论**同日反向** ⇒ 方向冲突仲裁必须进入实验设计，不能「见负面就动」。
- **板块传播缺口**：Bernstein 行 symbols 仅 `["US.MU"]`；SNDK 不在 catalyst.sector_mapping.ai_chip（config:105-111，含 MU/QCOM 无 SNDK，且模块休眠）、也不在 sector_limits.DEFAULT_SECTOR_MAPPING.Technology（app/risk/sector_limits.py:19）⇒ 「MU 负面→SNDK 跳空 −6.08% 滑点」这条真实亏损链在现有自动化里**无映射可依**。
- **方法学红线**：事后按涨跌幅找原因（因 SNDK/MU 大跌才找到 Bernstein）≠事前实时 edge；幸存者偏差须由影子对照 cohort（无催化剂持仓）抵消；canary 简报 45/48 facts UNVERIFIED 亦提示事件事实质量本身待测。

## 4. 回答：能否真正用于交易决策

1. **已经在用（入场/SIM/canary）**：RFC-208 注入生产 SIM prompt，晋级/转常态须按其毕业门另裁——不需要新提案。
2. **尚未在用（出场/隔夜/Playbook SIM）**：无覆盖；§5 提案以 record-only 影子补齐，先测「有没有 edge、代价多大」。
3. **「真正用于」的门槛**：预注册影子 → 延迟/覆盖/误杀实测 → 经济判据（费后净 bps、日聚类 CI、winner-miss）过门 → 用户另批生产接线 → SIM 先行；REAL 永远另批；手动仓永不接管。**任何一步缺证据都不构成交易授权。**

## 5. 提案（2026-12-08 用户批选项A，已实施）：playbook_event_risk_shadow（record-only）

预注册（读数出来前不得改判据段；RULE_VERSION=prereg-20261208-v1）：

> **读前细化注（2026-12-08，零读数时落地）**：草案「次一盘点前开盘影子出场价」细化为
> **verdict 之后第一个官方 RTH 开盘（09:30 ET）为主反事实价**（verdict<09:30 当日，否则下一工作日；
> 假日无 bar 顺延首个可用 bar 并标 price_date），滑点 10bps；盘前 tick 仅作参考（30bps 不计经济）。
> 理由：盘前 tick 稀薄且 BMO 实测结构性不可得（§3），RTH open 才是可执行口径。
> 细化发生在任何读数存在之前，属预注册定稿而非事后改判据。

- **对象**：Playbook SIM 未平仓（SSOT＝`load_playbook_open_symbols` 语义：source_type∈{PLAYBOOK_SIM} ∧ decision_id≠'' ∧ open ∧ closed-twin 排除；**不含 LIVE、不含 MANUAL**）。
- **输入**：event_stream.db canonical_events（主，*/5min）＋ us_news（兜底，*/3h）；均 `mode=ro`。
- **命中规则**：持仓 symbol 直接命中，或**影子本地**内存板块映射 {MU, SNDK, WDC, STX} 同业传播（映射只落影子配置，不改生产 sector map）；事件窗＝published→seen≤24h ∧ first_seen 在持仓期内；同标的同日多空冲突 ⇒ 记 CONFLICT、不产生候选。
- **输出**：NO_CHANGE / REVIEW / CONFLICT / SHADOW_EXIT_CANDIDATE（新鲜∧标题级 adverse 词法或官方显式反证；同日多空冲突⇒CONFLICT 不产生候选）。候选只记录「次一官方 RTH 开盘影子出场价 vs 实际出场」反事实，费后（$1.99/腿地板）＋滑点 10bps；delta<0=winner-miss；未平仓 provisional 标记；**不下单、不写交易 DB、不推送、不自称 avoided PnL**（沿 ext_event_risk_live_shadow 纪律）。
- **测量**：逐事件 published→seen→verdict 延迟；已知催化剂事后覆盖率；误杀/winner-miss 成本；日聚类。
- **样本门**：≥30 position-event pairs ∧ ≥10 ET 日；**死线 2027-01-31** 到期停采留档（overnight_known_event_flag 饿死教训：计 pairs 非 flags；供给＝新闻馈送非 EXT 计划，饿死风险较低但仍设死线）。
- **实施面（已落地 2026-12-08）**：新 scripts/playbook_event_risk_shadow.py（复用 scripts/ext_event_risk_shadow.py `evaluate()` 词法/实体引擎）＋registry 行（shadow_registry.py，OBSERVING，min_n=30，json_key:metrics.pairs_total）＋cron `7-59/15 * * * 1-5` Asia/Shanghai 与 ext_event_risk */15 错峰＋.env.us `PLAYBOOK_EVENT_RISK_SHADOW=1`＋契约测试 20 条；零生产消费方；回滚＝注释 cron＋.env flag 置 0（每轮现读，无需重启）。
- **明确不做**：不自动出场；不改 EXT 既有影子 cohort 语义；不触 DA 注入（RFC-208 独立变量，一次一变量）；不触 REAL/MU/HK 手动仓；不改生产 sector map/阈值/退出链。

## 6. 裁决选项

- **A（推荐）→ 2026-12-08 用户已批**（「如果可以从逻辑和流程上用于提升判断和决策的问题，可以做落地优化」）：§5 影子立项已实施（record-only，SIM 观察面）。
- **B**：不立项，维持现状（入场侧 canary 继续自然观察）。
- **C**：其他方向（如复活 overnight_known_event_flag）——不建议：与 §5 重叠且历史供给饿死。

无论 A/B，**生产接线（真实盘前出场/停新）都须在影子过门后另批**；本 DEB 不预授任何执行权。

## 7. 凭据 / 验证 / 未验证

- **凭据（实施，2026-12-08）**：新增 `scripts/playbook_event_risk_shadow.py`（record-only，RULE_VERSION=prereg-20261208-v1）＋`tests/test_playbook_event_risk_shadow.py`（20 条）＋`app/playbook/shadow_registry.py` 追加 1 行 ShadowItem（id=playbook_event_risk_shadow，OBSERVING，纯新增 27 行，他人在途 afterhours_da_lane 28 行零触碰）＋`.env.us:229-232` `PLAYBOOK_EVENT_RISK_SHADOW=1`＋crontab:432 `7-59/15 * * * 1-5`（Asia/Shanghai，与 ext_event_risk */15 错峰，flock+timeout 300）。产物 `data/shadow/playbook_event_risk/{pairs.jsonl,latest.json,report.json}`。决策面凭据沿 §1–§4（handoff 当日条目＋队列 RFC-223 行/B 节＋RFC-223 §6＋Phase 0 DEB §6）。
- **激活前两处修复（零读数时落地，非事后改判据）**：①**输入卫生**：GOOGLE_NEWS_RSS summary 为 HTML 锚 `<a href="https://news.google.com/...">`，别名 "Google" 词边界把 "." 当边界 ⇒ GOOG 对全 feed 假阳性（ dry 实测 19 条无关 adverse〔FCC/FDA/MSCS/Nvidia 等〕→ 假 SHADOW_EXIT_CANDIDATE）。修复＝本进程在 `_event_from_row` 咽喉剥 HTML 标签/裸 URL（monkeypatch 模块属性，**共享引擎文件零改动**，EXT 独立进程不受影响）；回归锁测试证明原始转换器假阳性 True→净化后 False，真 Google 标题仍命中。facts.query 别名命中本窗实测=0，不动 facts 语义。②**dry 指标双计**：known_identities 已含本轮 new_pairs，dry 再加 len(new_pairs) 致 pairs_total 虚增一倍；修正后 dry/实跑同口径。
- **验证**（可复跑）：`PYTHONPATH=. ./venv/bin/python -u -m pytest tests/test_playbook_event_risk_shadow.py tests/test_ext_event_risk_shadow.py tests/test_ext_event_risk_live_shadow.py -q -p no:cacheprovider` → **55 passed**（20 新＋35 旁系回归）；`PYTHONPATH=. ./venv/bin/python scripts/playbook_event_risk_shadow.py --dry` → 3 持仓 AMZN REVIEW/ASML NO_CHANGE/GOOG REVIEW、0 候选、errors=0（修复前 GOOG 假候选已消失）；实跑＋幂等复跑 → pairs_new 2→0、pairs_total=2、et_days=1、gate 2/30∧1/10、production_write=false、orders_placed=0；`--report` 出 report.json（interpretation_guard 明示非 avoided PnL/非生产授权）。AMZN REVIEW 驱动＝SEC 8-K 官方文件（entity_company 命中）；GOOG REVIEW 驱动＝Reuters「Supreme Court rejects Intel, Google challenge to patent-review policy」（真实相关、非新鲜标题级 adverse ⇒ REVIEW 非候选，符合预注册）。registry 校验：`check_mounting/check_intent_uniqueness` 对新行无告警。**服务重启与否与本影子无关**（独立 cron＋每轮现读 env＋registry 仅评估器读）；11:49:23 CST 服务经 systemctl 干净重启（MainPID 19216/NRestarts=0，journal 无 err）系他车道动作，非本影子触发。
- **未验证**：命中质量/误杀率/延迟分布需要自然样本积累（当前 2 pairs∧1 ET 日，门 30∧10，死线 2027-01-31）；SHADOW_EXIT_CANDIDATE 结算数学仅契约测试覆盖，尚无真实候选结算样本；event_stream 分析师评级类覆盖率未系统统计（仅 Bernstein 单反例）；RFC-208 canary 经济价值未评估（economic_value_claimed=false）；CONFLICT/内存同业传播路径尚无活体样本（当前 3 持仓均非内存组）。**零下单、零交易 DB 写、零推送、零模型/券商调用；未触 REAL/MU/HK 手动仓；生产接线（退出链/Gate 消费候选）须过门后另立 RFC＋用户裁。**

- **2027-01-01 非交易日调度降频（用户同意）**：保留上游非交易日新闻采集与全部预注册判决/结算规则，仅在本脚本 cron 增加 `--non-trading-hourly`。非交易日按 ET 日历仅保留每小时首个 15 分钟槽（现行 cron `:07`）实际评估，`:22/:37/:52` 快速返回且零 DB/产物访问；交易日仍每 15 分钟，手工运行不带开关不受影响。日历复用 `app.playbook.shadow_tracker.is_trading_day`，范围外 fail-closed，不新增节假日常量。独立 cron 脚本，无需重启主服务。
- **验证（2027-01-01）**：`pytest tests/test_playbook_event_risk_shadow.py tests/test_ext_event_risk_shadow.py tests/test_ext_event_risk_live_shadow.py tests/test_sim_daily_risk_briefing.py` → **89P**（`/tmp/ftseek-event-risk-cadence-targeted.log`）。真实 2027-01-01 日历 `:22` 槽输出 `NON_TRADING_CADENCE_SKIP` 且不建产物目录，`:07 --dry` 正常只读评估 4 仓/errors=0（`/tmp/ftseek-event-risk-cadence-on-slot.log`）。安装后自然 16:52 CST tick 已跳过（`logs/playbook_event_risk_shadow.log:53`），`latest.json` mtime 保持 16:37:45 未变。最终 diff-check rc=0（`/tmp/ftseek-event-risk-cadence-diffcheck.log`）。棘轮 **49P/2F**（`/tmp/ftseek-event-risk-cadence-ratchet.log`）：既有全局 `except:pass` 930→934 与 `app/data/listing_exchange.py` W4，非本次触及文件；台账 **9P/1F**（`/tmp/ftseek-event-risk-cadence-control-ledger.log`）：既有 cron `challenger_claim_checker.py` 未挂账，未顺带修改或抬基线。
- **未验证（2027-01-01）**：未等待 17:07 CST 首个 hourly 完整自然 tick（`:07 --dry` 已验）；未跑全仓 pytest，未重启/下单/推送，未改上游采集、判决/结算规则、生产 DB 或 REAL。

**最后更新：2027-01-01。**
