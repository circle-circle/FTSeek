# DEB-20261225 · DA/EXT 标的供给减少与源头质量/时效独立核查（第一步）

> 状态：**只读核查完成；执行链未见漏单/错单，上游扫描可观测性与证据链需补强；未改生产。**
> 快照：2026-12-25 10:38–11:00 CST；`data/ftseek_us.db` md5 `7b96fb760d131d4ee5b26340dd8326c0`，MAX(trade_date)=2026-12-24。
> 当前进程：MainPID=2100437，2026-12-25 08:25:56 CST 启动，cwd=`/opt/ftseek/FTSeek-US`，`ALLOW_REAL_TRADING=false`。
> 范围：DA候选源→筛选→深度分析→指令→触发/确认→成交；EXT候选源→研究/严格臂→成交；行情、研报/事件、历史记忆和另一Agent修复。

---

## 1. 结论先行

1. **标的减少主要不是执行器故障。** 每日可执行分析均完整转成指令，身份关联无冲突；DA未成交均有具体原因，EXT仍持续成交。
2. **下降由两部分共同构成**：市场扫描母体 50→43→27 收缩；DA主动SKIP增加，12-24为20/24张，最终方向卡12→7→4。12-24是半日市且盘前薄量，低确信/低RR回避具有合理性，但不能用“假期正常”替代逐层证据。
3. **价格、ATR和实际成交流动性检查通过**：12-23/12-24所有DA分析标的昨收与盘前推导一致；12-24 ATR日线均为12-23；EXT实际成交均为高成交额正股，成交价接近到达价。
4. **不能宣布上游扫描完全正常**：最终pipeline JSON丢弃了scanner的`data_quality`、原始渠道计数和评分失败明细，现有产物无法严格区分50→43→27中“榜单原始供给减少、质量门收缩、评分异常跳过”各占多少。
5. **交易论断证据可审性不足**：多数方向卡的claim精确链接为0，虽然部分卡内确实存在新鲜公司事件。必须区分“证据不存在”与“证据存在但未链接”，不能仅凭UNLINKED判方向错误，也不能仅凭新闻数量判质量合格。
6. **事件简报在12-23/12-24全部未注入**，原因均为`brief_date_mismatch`。RFC-229已提交并离线验证，但下一自然交易日12-28才具备生产验收条件，不能提前宣称已修复。
7. **历史记忆生产路径没有审计器所称的窗口故障**：实际prompt使用真实30日滚动聚合；`SL_TRAIL_LOCK=54笔/+$2,331.95`与12-24 prompt逐字一致。原累计表与真实窗口混用的审计告警是**审计器误报**，不列为生产病灶。

---

## 2. 全链漏斗：减少发生在何处

### 2.1 三日同口径对照

| ET日 | 市场扫描 scored | DA深分析 | 主池 | 额外watchlist | UE feed | 盘前异动 | DA方向卡/指令 | DA成交 | EXT成交（含X1） | 合计新开 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 12-22 | 50 | 30 | 10 | 17 | 3 | 0 | 12 | 5 | 7 | 12 |
| 12-23 | 43 | 22 | 1 | 18 | 3 | 0 | 7 | 2 | 3 | 5 |
| 12-24 | 27 | 24 | 6 | 17 | 0 | 1 | 4 | 2 | 4 | 6 |

- `opportunity_scan_<date>.json`的`candidate_count`与`playbook_instructions`数量逐日一致：12 / 7 / 4。
- `da_chain_contract_audit.py`：12-24 actionable analyses=4、instructions=4、matched=4、actionable_without_instruction=0、ambiguous=0、model_mismatch=0；12-23对应为7/7/7/0/0/0。
- 12-24 DA两张未成交：RIVN=`PRICE_BELOW_FEE_FLOOR(13.05<17.33)`；BWXT=价格未达入场确认条件。12-23五张未成交：两张entry-confirm reversed、一张费用地板、两张falsification slope。不是漏执行。
- 12-24 EXT新开：NVDA/TSLA/INTC baseline + AVGO X1；12-23为AMZN baseline + META/GOOG X1。EXT-X1扩的是配额，不增加候选源，二者不可混淆。

### 2.2 12-24 DA资格筛选是确定性规则，不是随机断供

`data/shadow/candidate_funnel.jsonl`批次`DA:bae0e43120ee08858543ae59`：

| 阶段 | 输入→选中 | 拒绝原因 |
|---|---:|---|
| da_main_pool | 9→6 | low_atr=3 |
| da_extra_watchlist | 44→17 | low_atr=26、price_floor=1 |
| da_premarket_mover | 5→1 | leveraged_etf=4 |

- 所有入选及主要被拒行的`bars_asof=2026-12-23`，ATR通常15根已完成日线；ETHK只有10根且随后因杠杆ETF被拒。
- 阈值：`min_price=$5`、`min_atr=3%`。NIO因价格$2.6393被拒；AAPL/GOOG/AMZN等因ATR<3%被拒；BWXT=3.0036%、PDD=3.0555%刚好过线。
- 低ATR规则来源与执行端一致：`config/unified_config.yaml:1551`、`app/playbook/pipeline_parts/trigger_flow.py:409-428`。这对日内动量有既有依据，但结构上会偏向高波标的、减少低波大盘股权重，应作为策略选择持续披露，而不是当作无成本“质量提升”。
- `source_asof`在多数筛选行缺失，因此筛选快照不能单独证明报价龄；但原始checkpoint的盘前`price_as_of`及独立昨收一致性检查弥补了这一证据面。

### 2.3 上游扫描的严格归因缺口

`market_scanner.scan()`本来返回`data_quality`（渠道状态、质量门），但`pipeline.py:1611-1615`只保存：

```python
results["stages"]["signal"] = {
    "market_condition": ...,
    "candidates_total": ...,
}
```

因此当前三日产物只能证明scored集合缩小，不能完整还原raw channels→quality gate→scoring success的变化。`market_scanner.py:81-98`还允许单票评分异常后跳过，只有stderr留痕，最终JSON没有`scoring_attempted/succeeded/failed`。

**这是第一项应补的测量，不是应先改的策略参数。**

---

## 3. 源头质量与时效逐项验收

### 3.1 行情与可交易性：通过

- `da_chain_contract_audit.py --date 2026-12-23 --json`：22/22价格状态OK；12-24为24/24 OK。昨收、盘前价和推导昨收一致。
- 12-24 EXT实际成交：

| 标的 | EXT臂 | 成交额（决策时） | 到达价→成交价 | 方向归一滑点 |
|---|---|---:|---:|---:|
| NVDA | baseline | $142.12M | 140.50→140.496 | −0.28bps |
| TSLA | baseline | $29.92M | 396.90→396.90 | 0.00bps |
| AVGO | X1 | $33.66M | 399.99→399.82 | −4.25bps |
| INTC | baseline | $18.21M | 57.72→57.70 | −3.47bps |

以上均为`research_momentum/research_watchlist`，不是strict财报事件臂；`entry_structure`含7–16根分钟bar和量比，未见用陈旧价格下单的证据。EXT RFC-220当前41笔、research=41、strict=0，说明当前样本全部来自研究动量臂，不能冒充strict事件源已恢复。

### 3.2 DA方向卡：事实新鲜度与证据链接必须分开

- **TSLA 12-23 BUY**：有当日Robotaxi、德国EMAG、交付预期等新鲜材料；但5条核心claim精确链接=0。证据新鲜存在，claim级可审计性不足。
- **BWXT 12-24 BUY**：12-22回购/TRISO扩产主claim为`EXACT_SOURCE_MATCH`，是良好范例；其余5条claim未精确链接。12-22的TRISO扩产卡也有当日材料。
- **DELL 12-24 SHORT**：核心空头理由包括12-22 Nscale、12-23政策/期权及当日技术数据；不是纯旧闻，但6条claim均未链接。
- **PDD 12-24 BUY**：21条新闻全部早于分析日1天以上、19条超过7天；但卡内明确写“趋势跟随而非新增信息edge”，主依据是12-23均线、12-24盘前价量与估值数据。故旧新闻只能视为背景，**该卡只能按技术/趋势策略验收，不能按新事件驱动验收**。
- **RIVN 12-24 BUY**：新闻在近一周内，研究重发标记6/10；最终因费用地板未成交，不影响实际交易。
- **VST 12-22 BUY**：12-21亚马逊20年购电协议及12-22卖方更新，属于近期公司事件，但claim同样未精确链接。

结论：实际方向并非都建立在陈旧新闻上，但“核心claim→原始证据ID/URL”的链接普遍缺失，使系统无法机器验证哪条论据真正驱动方向。建议复用`recommendation_evidence.claim_lineage`增加`setup_type=EVENT|TECHNICAL`记录：EVENT必须有近期、公司直接相关、精确链接证据；TECHNICAL必须有当时行情/bar，旧研报只能标背景。先record-only，不直接新增交易门。

### 3.3 研报年龄影子：部分修复有效，但不能外推为全面质量通过

实际运行：

```bash
venv/bin/python scripts/deb20261210_da_research_age_shadow.py \
  --from 2026-12-10 --to 2026-12-25
```

结果：11个DA日、302张分析；`claims_noncurrent_only=0`、`claims_repeat_of_prev_day=0`，说明“只凭旧闻下方向”与“上一日同论断直接重发”两个既定指标通过。`research_noncurrent=1102/1303=84.6%`只说明大量研报不是当日材料，不能一概视为错误；技术/估值背景本来就可以较旧。

该脚本按默认路径更新了`data/reports/da_research_age_shadow_baseline.json`（分析产物，不是生产DB/交易行为）。

### 3.4 事件简报：12-23/12-24均未注入，RFC-229待自然窗

- 12-23 22/22、12-24 24/24的`_event_context.injected=false`，原因`brief_date_mismatch`。
- 当前`data/shadow/event_intelligence/live/latest.json`仍指向12-22简报。
- RFC-229提交`1eac259c4`已修挑战者字段消毒、`--retry-invalid`和30h新鲜度告警；文档明确生产观察点为**12-28 06:30 ET简报 + DA收尾**。
- 另有一处契约不一致需同批复核：代码注释称“LLM调用失败仍整篇fail-closed”，但`market_brief.py:432-436`把`challenger_call_failed:`归为可降级错误，`:552-559`随后可发布degraded简报；现有测试未见该分支的明确契约测试。主分析调用失败仍应阻断，挑战者调用失败究竟降级还是阻断须统一文档、实现和测试。

这不是候选池缩小的直接原因，但意味着DA部分交易日缺少共享事件上下文，属于信息覆盖不足。

### 3.5 `event_symbols`侧车存在事件类型/实体映射噪声，但不是本次DA缩容主因

12-24 `data/event_symbols_2026-12-24.json`把“三星旗下机器人公司获准进入美国”标为`FDA_APPROVAL`，并同时映射ARM/AVGO/MU/AMD/QCOM/NVDA。`app/catalyst/event_classifier.py:127-130`的“获批”关键词过宽，`gen_event_symbols.py:120-142`直接继承新闻`related_stocks`，没有公司直接性/角色校验。

当前DA主载体`da_main_carrier.py:98-101,587-592`使用的是`get_stock_codes()`的44只watchlist，并非该文件的`symbols_arg`；12-24 UE feed=0、UE直注也已停用。因此没有证据说明该噪声造成本次DA交易减少或实际错单。它影响UE clue/盘前报告的事件解释，应单列为P2源质量问题，不能混成主因。

### 3.6 历史记忆：审计误报已排除

`strategy_memory.py:315-367`的`_window_patterns`直接聚合`trade_date>=cutoff`的真实30日窗口，不再用`pattern_memory.last_trade_date`筛全史。独立调用得到`SL_TRAIL_LOCK n=54/pnl=+$2,331.95`，与12-24 DELL/PDD等实际prompt一致。审计脚本只比较原始`pattern_memory`累计表，因此其`memory_window/memory_era`高严重度告警不能作为生产结论。

---

## 4. 另一Agent近期修复的验收状态

| 修复 | 独立核查结论 | 不能误读为 |
|---|---|---|
| EXT-X1（55b10a3c2、e8216d6e5） | 已见实际独立成交与隔离标签；增加样本配额 | 新增/改善候选源 |
| prev_close新鲜度守卫（a82f70098） | 12-23/12-24实际价格一致性全部通过 | 候选数量恢复 |
| RFC-229（1eac259c4） | 已实现并离线验证，当前HEAD包含 | 生产自然窗已恢复 |
| P-A/P-C研报年龄/重发标注 | 11日/302张两个既定claim指标通过 | 所有资料都新鲜、所有claim都已链接 |
| 推送/复盘/半日市修复 | 与候选源无直接策略关系 | 交易标的供给修复 |

近期提交中没有直接修改DA/EXT候选宇宙、候选合并或过滤阈值的记录，因此不能把标的减少归因于近期某个候选源提交。

---

## 5. 建议的下一步顺序（测量优先，不改交易行为）

### P0 · 先补源头可观测性（复用现有pipeline，不新增系统）

1. 在`pipeline.py`的`stages.signal`保留scanner `data_quality`、各raw channel数量、质量门前后数量、`scoring_attempted/succeeded/failed`及每源as_of；失败必须显式，不允许空列表与真空混同。
2. 在日级报告增加一行：`raw→quality_gated→scored→main_pool→extra_watchlist→analyses→actionable→instructions→fills`。以后可直接定位缩量层，不再靠猜。
3. 保留现有`candidate_funnel`的ATR/bar_asof，并给筛选报价补`source_asof/quote_age_sec`；缺失保持UNKNOWN，不伪造0年龄。

### P0 · 给方向卡补来源类型与最小证据契约（先record-only）

- `EVENT`：公司直接相关、事件时间有效、至少一条精确claim链接；板块泛映射不得冒充公司催化。
- `TECHNICAL`：当时价格/bar/ATR必须新鲜；旧研报和旧新闻只作背景，不得写成“今日催化”。
- 同时显示`claim_count/linked_count/fresh_direct_event_count/source_cluster`。先测量覆盖率，达到可审计后再讨论是否成为准入硬门。

### P1 · 下一自然交易日验收

- 12-28验证RFC-229：brief生成成功、日期匹配、DA注入、warnings/challenger_degraded和30h告警；明确`challenger_call_failed`语义并补契约测试。
- 不因候选数量回升就判修复有效；验收的是输入时效与完整性，数量只是结果之一。

### P1 · 增加主题/板块集中度披露

12-24 premarket gainers候选5/5为crypto相关（MSTR/CRCL/HOOD/COIN/BMNR），说明“5只候选”不等于5个独立风险源。另DA的3%ATR规则系统性排除低波大盘股。先增加sector/theme/cluster计数与成交敞口，不直接改阈值。

### P2 · 事件分类器单独修

`获批`不能自动等同FDA批准；公司直接性、新闻角色和事件类型必须分离。该侧车不属本次DA缩容主因，不应为了修它改动主链交易规则。

---

## 6. 复现与未验证

主要命令：

```bash
PYTHONPATH=. venv/bin/python scripts/da_chain_contract_audit.py --date 2026-12-24 --json
PYTHONPATH=. venv/bin/python scripts/da_chain_contract_audit.py --date 2026-12-23 --json
venv/bin/python scripts/deb20261210_da_research_age_shadow.py --from 2026-12-10 --to 2026-12-25
```

数据锚：`data/shadow/candidate_funnel.jsonl`、`data/opportunity_scan_2026-12-{22,23,24}.json`、`data/da_checkpoint/<date>/`、`data/ftseek_us.db`、`logs/ext_entry*`、`/root/.hermes/cache/scratch/da_pipeline_out_20261224.json`。

未验证：12-28自然生产窗；上游历史raw channel完整组成（现有产物缺字段）；外部原始新闻全文真实性（本轮核的是仓内血缘、时点与公司相关性，不逐篇外部事实核验）；未改生产代码/config/env/DB，未重启、未下单、未提交或推送。

---

## 7. 按用户「按照建议执行调整优化」实施回执（2026-12-25）

### 7.1 已落地的结构修复

1. **扫描供给健康不再只剩候选总数**（cron DA新进程加载）：
   - `/root/.hermes/skills/deep-stock-analysis/scripts/market_scanner.py`：新增`scanner_supply_health_v1`，逐渠道`status/raw_count/error/as_of_status`；`channels_empty`与`channels_error`分离；评分`attempted/succeeded/failed/workers/errors`，缺symbol也计失败。
   - `/root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py`：新增`_signal_stage_result()`，在`stages.signal`持久化`data_quality`与`scan_error`。原采集顺序、去重、质量门、评分顺序与交易行为不变。
2. **方向卡来源类型与证据模式分离**（cron DA新进程加载）：
   - `/root/.hermes/skills/deep-stock-analysis/scripts/recommendation_evidence.py`：新增`da_source_quality_v1`。`setup_type`直接来自LLM已有`claim_type`，不靠标题猜；`evidence_mode`由精确链接、72小时窗口与行情时间戳决定。缺分析时间必须`MISSING_ANALYSIS_TIME`，不得伪造新鲜度；公司直接性仍明确`UNADJUDICATED`。
   - `claim_lineage`补`source_type/claim_type`，同时输出linked/unlinked、fresh linked、旧背景、研报重发、行业基数等。该块`record_only=true`，不是新交易门。
3. **新字段有真实消费方**：
   - `scripts/da_chain_contract_audit.py`新增`da_source_quality_summary_v1`，按标的汇总setup/evidence/status、时间戳缺失、fresh link与可执行行业集中度。旧checkpoint缺字段只报`UNAVAILABLE`，不回填。
   - 审计findings新增事件证据不足与行业集中提示；行业集中只披露，不改阈值。
4. **同类记忆误报不再反复出现**：
   - 原`memory_window/memory_net/memory_era`高危告警改为`legacy_pattern_cache`信息项，明确生产prompt已绕开累计cache。
   - 新增`production_rolling_window`，直接由trade_records独立聚合；12-24输出n=168、`SL_TRAIL_LOCK=54/+$2,331.95`，与实际生产prompt一致。
5. **挑战者失败语义统一**：`app/event_stream/market_brief.py`注释明确“主分析失败才整篇阻断；挑战者调用失败可降级，但warnings/degraded必须可见”，新增该分支契约测试。
6. **普通获批不再冒充FDA**：`app/catalyst/event_classifier.py`仅在FDA/新药/药品/临床/疫苗/医药/医疗器械语境允许“获批”映射`FDA_APPROVAL`。普通机器人/产品批准走其他既有分类，不再错误标成FDA。
7. **测试时间炸弹清理**：`tests/test_da_prompt_injection.py`三处动态日期用例统一使用同一个未来时刻，避免真实日期越过固定有效期后假红及hash抖动。

### 7.2 验证实数与真实回放

- 仓内事件与注入：`tests/test_market_brief.py`、`test_da_event_context_shadow.py`、`test_da_prompt_injection.py`、`test_data_freshness_watchdog_static.py` → **89 passed**。
- DA扫描与证据：`test_scanner_observability.py`、`test_scanner_parallel_order.py`、`test_recommendation_evidence.py`、`test_pipeline_finalize.py` → **44 passed**。
- 催化分类：`tests/test_event_pipeline_p0.py` → **9 passed**。
- DA审计：`tests/test_da_chain_contract_audit.py`、`test_da_chain_source_quality.py` → **45 passed**。
- 棘轮/锚点：**132 passed / 3 failed**；3项为既有`except:pass 934>930`与两个固定UTC偏移点，本批无新增。
- 真实历史回放：
  - 12-23：BWXT=`EVENT_WITH_FRESH_LINK`；PDD=`TECHNICAL_WITH_MARKET_TIMESTAMP`；TSLA等5张=`EVENT_UNLINKED_OR_STALE`。
  - 12-24：BWXT=`EVENT_WITH_FRESH_LINK`；PDD=`TECHNICAL_WITH_MARKET_TIMESTAMP`；DELL/RIVN=`EVENT_UNLINKED_OR_STALE`。
  - 12-24正式审计：价格24/24 OK；旧卡`source_quality UNAVAILABLE=24`，无历史回填；生产滚动窗n=168与prompt一致；不再出现memory高危误报。
- `git diff --check`通过；未跑全仓pytest。

### 7.3 激活边界与下一机械验收点

- DA scanner/pipeline/evidence、事件简报、`gen_event_symbols`和UE clue均由**cron新进程**读取，下一自然运行加载新代码，不需要也不执行主服务重启。
- 主服务`emergency_interceptor`可经`reverse_catalyst`间接消费分类器；当前有3个未平仓（CAT/AVGO/PDD）且`app/`、`scripts/`存在其他Agent WIP，因此**没有夹带重启，也不宣称该主进程分支已激活**。
- 未改候选阈值、方向、仓位、下单逻辑、REAL权限或退出参数；未提交、未push。

下一ET交易日（12-28）自然验收必须同时满足：

1. 新`da_pipeline_out`的`stages.signal.data_quality.schema=scanner_supply_health_v1`，且`scoring.attempted=succeeded+failed`；任何`channels_error/scoring.errors`不得被当成真实空源。
2. 新方向卡含`recommendation_evidence.source_quality.record_only=true`，`claim_count=linked+unlinked`；`fresh_linked_event_claim_count<=linked_claim_count`，缺分析时间必须显式UNKNOWN。
3. `da_chain_contract_audit.py`出现`da_source_quality_summary_v1`并正确汇总新卡，旧卡仍为UNAVAILABLE。
4. RFC-229简报日期匹配、DA实际注入，warnings/challenger_degraded与30h告警按契约出现；挑战者调用失败不得静默变成无警告成功。
5. 普通“获批”不再生成`FDA_APPROVAL`；真实新药审批仍保留。

只有自然产物满足这些机器断言，才称本批已在生产链闭环；测试通过不提前替代自然验收。

### 7.4 提交、重启与推送回执（2026-12-25 12:34 CST）

- **主仓提交**：`b2096d47d`（分支`fix/20261225-source-quality-observability`），只含本轮自有源码、测试、两份DEB及handoff；其他Agent WIP未纳入。
- **仓外DA Skill本地提交**：`afceb6f`（分支`feat/da-pricing-plan-contract-20261217`）。该仓库未配置remote，无法执行远程push。
- **主仓push**：首次`git push -u origin fix/20261225-source-quality-observability`被Auto Mode Stage 2分类器拦截；用户明确「允许」后重试成功，远端分支`origin/fix/20261225-source-quality-observability`已建立并设置upstream。主仓实现提交`b2096d47d`与部署文档提交`f773bb130`均已推送。
- **重启前**：CAT/AVGO/PDD三仓未平；`exit_intents=633 BOOKED`、`exit_legs=972 TERMINAL`。其他Agent在途文件时间均早于当时运行进程，未新增夹带其未提交改动。
- **重启结果**：`systemctl restart ftseek-us`成功，`startup_smoke_check.py --wait 90` **8/8通过**，MainPID=**2118579**，NRestarts=0，Dashboard 127.0.0.1:8901 LISTEN；三仓与633/972账本不变，启动日志零Traceback/CRITICAL。
- **边界**：主服务重启完成不等于12-28自然交易窗已验收；远程push现已成功。后续补记以最新主仓提交SHA为准。

### 7.5 main合并回执（2026-12-25）

- 用户令「请合并main」后，先验证`origin/main`为修复分支祖先，再执行`git push origin fix/20261225-source-quality-observability:main`。
- `origin/main`由`8af6b036c` fast-forward至`60c817e05`，无merge commit；包含实现提交`b2096d47d`与两份部署回执`f773bb130`、`60c817e05`。
- 本合并回执另行提交后，再次以fast-forward同步`origin/main`与修复分支。仓外DA Skill仍只有本地提交`afceb6f`，无remote。

### 7.6 文档一致性与残余时间炸弹修正（2026-12-28）

- §7.3 的「没有夹带重启」只描述当时尚未激活的边界，已被 §7.4 的实际重启回执取代；最终事实以
  §7.4 的 MainPID=2118579、启动冒烟8/8为准，不再把两段并读成相互矛盾的部署状态。
- §7.1.7 虽消除了固定日期过期问题，但三处 `now-1h` 仍在 ET 00:00–01:00 跨日，可能误报
  `brief_date_mismatch`。现把 `tests/test_da_prompt_injection.py` 的注入时钟统一冻结到固定
  `NOW=2026-11-13T14:00:00Z`，三处简报时间也由同一 `NOW` 派生；生产日期/新鲜度校验未改。
- 验证：`tests/test_da_prompt_injection.py` → **24 passed**。

### 7.7 分层复核后的真实性修复（2026-12-28）

- **供给健康**：复用既有 `SourceResult` 的 list 兼容契约保留 `source_status/source_error`，真实 collector 故障不再被 scanner 归为 `EMPTY`；评分输入失败新增 `degraded/data_errors` 子集，保持 `attempted=succeeded+failed` 与原候选集合。本组触及的日期窗口改走 aware ET `ZoneInfo`，不再按月份硬编码 UTC-4/-5。
- **证据契约**：EVENT 新鲜链接只统计 declared EVENT claims；零/未知 claim 不再默认 TECHNICAL/AUDITABLE；研报与新闻共用同一 72h 新鲜度窗口。`record_only` 与候选/交易门不变。
- **审计契约**：畸形计数不再使审计崩溃；旧卡缺字段仍为 `UNAVAILABLE`，新卡违约/版本不支持分别为 `CONTRACT_ERROR/UNSUPPORTED_VERSION`。checkpoint 新增文件哈希清单、错名/重复/非法 JSON/嵌套类型与可检测的重跑身份冲突；新 raw 以 `_prompt_hash/_ckpt_policy` 对接 analysis，异常时 `artifact_status=UNVERIFIED`；UNKNOWN 行业不再形成 100% 集中度假象。
- **事件链**：非 dict transmission 不再被规范化成合法空列表；挑战者抛出异常也进入 warnings/degraded，主分析异常仍 fail-closed。显式 `--execute --retry-invalid` 现可归档 JSON 损坏、非对象或 input_hash 不匹配的旧产物，回执记录归档路径；默认仍不自动重付。
- **事件分类**：医药/医疗行业词本身不再足以把融资、上市或普通产品准入标成 `FDA_APPROVAL`；药品、疫苗、医疗器械及 FDA 正例保留，未改 `reverse_catalyst` 行为。
- **凭据**：主仓改动位于 `app/catalyst/event_classifier.py`、`app/event_stream/market_brief.py`、`scripts/da_chain_contract_audit.py`、`scripts/da_event_context_shadow.py`、`scripts/data_freshness_watchdog.py` 及聚焦测试；仓外生产改动位于 `data_collector.py`、`market_scanner.py`、`pipeline.py`、`recommendation_evidence.py` 及聚焦测试。R0 净额另记 `DEB-20261225-stop-loss-and-net-rr-design.md` §9。文件 SHA256 以当次交接回执为准，未提交、未 push。
- **验证**：主仓联合束 **159 passed**；仓外 Skill 完整套件 **198 passed / 1 skipped**；棘轮/根目录治理 **51 passed / 4 warnings**；`py_compile`、undefined-name、scoped `git diff --check` 均通过。12-24 真实旧 checkpoint 只读回放 `artifact_status=OK`、24 张旧卡 `UNAVAILABLE`，无误报新契约错误；输出 `/tmp/ftseek-repair-audit-20261224.json`。
- **未执行/未验证**：未跑主仓全量 pytest。12-28 自然产物已于 21:26 CST 落盘（进程窗 21:02–21:26），最终审计器只读复核 `artifact_status=OK`、19 张卡无新契约错误，scanner 可见 `degraded=7`；但该进程结束后仍有 evidence/audit 修复，不能据此宣称全部修复已激活，须待下一自然运行并绑定文件身份。未主动重跑生产 DA、未重启、未下单、未推送；主仓常驻进程的实际激活状态须另凭部署回执确认。

### 7.8 主仓提交与隔离重启回执（2026-12-28）

- 主仓实现提交 `f91ad20fa2966f907deaf8ed3776690cd047d6e4`，只含本批 13 个文件；`D0_FIRST_DAY_RECOVERY` 及其他 Agent WIP 未纳入。暂存区独立副本复跑主仓联合束 **159 passed**。
- 重启前未平仓为 CAT SHORT3、AVGO LONG6、PDD LONG31、MSFT LONG10、AAPL LONG14；`playbook_exits.db` 为 633 BOOKED / 972 TERMINAL。其余 `app/scripts` 与非本批配置改动临时 stash，工作区仅保留本提交后执行 `systemctl restart ftseek-us`。
- 重启于 **22:18:11 CST**，MainPID **2405442**、NRestarts=0；`startup_smoke_check.py --wait 90` **8/8 通过**，Dashboard 127.0.0.1:8901 LISTEN，启动日志无 Traceback/CRITICAL/ERROR。重启后 5 笔未平仓及 633/972 账本不变，其他 WIP 已恢复。
- 仓外 Skill 仍由 cron 新进程加载；本节只证明主仓常驻进程已加载本提交，不把仓外全部修复视为已激活。

---

## 8. 独立验收（2026-12-29，Claude Code，只读）

### 8.1 自然产物五项断言

1. **scanner health通过**：12-28 `stages.signal.data_quality.schema=scanner_supply_health_v1`；raw=40、quality_gate kept=22、scoring attempted/succeeded=22/22、failed=0；`channels_error=[]`，`insider_movers`是`EMPTY/disabled`而非错误。`degraded=7`（snapshot empty）单列，未伪装成健康无降级。
2. **方向卡契约通过**：19/19含`source_quality.record_only=true`；claim计数均满足`claim_count=linked+unlinked`，`fresh_linked_event_claim_count<=linked_claim_count`，无缺失分析时间。EVENT 7张中3张`EVENT_WITH_FRESH_LINK`、4张`EVENT_UNLINKED_OR_STALE`，其余12张`NOT_APPLICABLE`。
3. **审计消费端通过**：`da_source_quality_summary_v1.verification_status=OK`；可执行7张，行业最高Semiconductors 3/7=42.86%，未触发≥50%集中告警。12-24旧卡仍`UNAVAILABLE`，未回填。
4. **事件简报通过**：12-28 19/19 `injected=true/reason=injected`；latest as_of=2026-12-28，`validation_errors=[]`、`warnings=[]`、`challenger_degraded=false`。
5. **FDA与R0**：`event_symbols_2026-12-28.json`只有财报临近项，无普通获批冒充FDA。R0净R输出存在且有效样本口径符合后续§8/§9修正。

### 8.2 需要保留的异常与边界

- 7张可执行分析只有6条指令，但US.NVDA的`_signal_gate.decision=BLOCK`（score=6、decision_conf=0.35），不是漏单；其余6条全部有身份匹配。
- `degraded=7`、`plan_vs_filled_rr_mismatch=4`、source duplicate=21、earnings render gap=19、source status gap=19、事件型`NEEDS_REVIEW=4`仍是真实待治理项，不能写成“全链无异常”。
- 12-28文件生成于当日21:26，之后仍有evidence/audit修复；本验收证明该自然文件含有上述契约，**不能替代下一次自然运行对当前全部修复的文件身份绑定验证**。
- 仓内功能测试 **165 passed**、仓外 **52 passed**；完整棘轮/锚点 **135 passed / 5 warnings**，无既有失败。
- 本轮只读，未改生产/config/env/DB、未重启/下单/提交或推送；未跑全仓pytest。

---

## 9. 最新自然运行复核（2027-01-01，Claude Code，只读）

- **连续契约**：12-29/30/31方向卡均100%含`source_quality`，claim/fresh计数不变量无违规；事件简报均100%注入。12-31 scanner `raw=98→quality kept=33 / scoring attempted=succeeded=33 / failed=0 / degraded=1`，`channels_error=[]`。
- **R0最新**：12-31 `fills=3 / valid_n=3 / geometry_valid_n=3 / coverage=1.0 / provisional_n=0`，净RR中位1.4696、realized_R+0.1131、winner capture+0.1131、风险$914.071、realized_R<−1=0，费用/几何缺失均0。
- **保留异常**：PTEN快照`prev_close=11.22` vs日K收盘11.03，偏差1.7226%（pre_change_rate=0）；GNVR多源失败且snapshot empty。两者均`SKIP/no_instruction`，未形成实际坏单。来源重复39、财报渲染缺口20、来源状态缺口18、事件型NEEDS_REVIEW 6、计划/成交RR差异2仍在。
- **验证**：仓内165P、仓外52P、完整棘轮/锚点135P/5 warnings；未跑全仓pytest。只读审计`/tmp/ftseek-confirm-20261231.json`。未改生产/config/env/DB、未重启/下单/提交或推送。

---

## 10. 根因修复：prev_close可验证纠偏 + 双缺失禁止分析（2027-01-01）

### 10.1 PTEN：零涨跌幅下保留可验证的日K纠偏路径

旧逻辑在`pre_change_rate=0`时无法反推昨收，直接`conflict`，即使盘前价与最新完成日K完全一致也保留两天前价格。新增严格特例：

- 仅当`pre_price`与最新完成日K收盘一致（≤0.05%容差）时，才以日K收盘为`prev_close`；
- 价格不同、缺价或日K过旧仍保持`conflict/stale_bar`，不覆盖；
- `prev_close_raw`保留原始11.22，便于审计，另记`inference_basis=pre_price_matches_completed_bar`。

真实PTEN回放：`prev_close 11.22→11.03`、`effective_chg_pct −1.69→0.00`、`status conflict→applied`，不再把两天前收盘当昨收。该修复是数据真源纠偏，不是放宽价格门。

### 10.2 GNVR：快照与K线双缺失时禁止无锚LLM分析

新增`_maybe_skip_analysis`：

- 快照与K线均不可用 ⇒ `analysis_status=ANALYSIS_UNAVAILABLE`、`unavailable_reason=snapshot_and_kline_unavailable`，不调用LLM、不生成方向或交易计划；
- 快照有效但K线缺失，或K线有效但快照异常，仍允许降级分析；
- 有新闻不能替代价格锚。

真实GNVR回放现在返回`SKIP / confidence=UNKNOWN / score=0`，保留原始数据质量`total=19/ok=13/failed=6`，不再花钱生成无价格锚的分析。

### 10.3 验证与下一机械点

- `test_prev_close_reconcile.py`及相邻prompt/pipeline/availability套件 **69 passed**，含零涨跌一致、不同价格冲突、双缺失阻断和单边降级反例。
- 仅修改仓外DA Skill，由cron新进程加载，未改候选阈值、方向、仓位、REAL或实验判据；未重启主服务、未下单、未提交或推送。
- 下一自然运行需验证：PTEN类冲突按同规则解决；GNVR类双缺失停止调用LLM；单边可用不被误杀；旧历史卡不回填。

---

## 11. 提交前复核（2027-01-01，Qoder，只读 + 复跑仓外测试）

- **读数一致**：§9 的 R0 读数与 `/tmp/ftseek-confirm-20261231.json` 的 `stages.net_risk` 完全一致（fills/valid/geometry=3、coverage=1.0、provisional=0、净RR中位1.4696、realized_R 0.1131、风险 914.071）；GNVR 输入可见性 `reported_task_total=19 / reported_task_ok=13`，与 §10.2 的 `total=19/ok=13/failed=6` 相符。
- **归档状态**：12-31 `US.PTEN`、`US.GNVR` 的处理后档案 `direction=SKIP / rating=观望`，playbook_instructions 中两标的当日**零指令**，与「未形成实际坏单」一致。GNVR 当日档案仍是旧链产出的分析，§10 修复只作用于后续自然运行，文档未声称回填，属实。
- **修复实现存在**：仓外 `scripts/pipeline.py:1578 _maybe_skip_analysis`（快照与K线双缺失→`ANALYSIS_UNAVAILABLE`，单边可用放行）与 `scripts/prev_close_reconcile.py:100-135`（`pre_change_rate=0` 时仅在盘前价与已完成日K收盘 ≤0.05% 容差内采用日K，保留 `prev_close_raw` 与 `inference_basis`），与 §10.1/§10.2 描述一致。
- **测试计数需按选择器理解**：`pytest tests/test_prev_close_reconcile.py` 复跑 **9 passed**；`pytest tests/ -k "prev_close or availability or pipeline or prompt"` 复跑 **49 passed / 156 deselected**。§10.3 的「69 passed」对应原作者的另一组文件选择，本次未复现该精确计数，不等于测试失败。
- 仓内 165P、仓外 52P、棘轮 135P 沿用原作者记录，本次未独立重跑；§10 的仓外修复由 DA cron 新进程加载，下一自然运行的行为验证仍未做。
- 本次仅追加复核记录并提交文档，未改仓内/仓外代码、配置或数据，未重启。
