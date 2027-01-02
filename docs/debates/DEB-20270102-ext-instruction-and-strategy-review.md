# 议题：EXT 盘前车道的指令与策略逻辑——补充、修正与收缩

## 状态

- [x] 进行中
- [ ] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

## 背景

用户 2027-01-02 问 EXT 的交易指令与策略逻辑是否有合理补充和调整。三路核查：规则事实（通用代理）、成交与执行实证（通用代理）、策略证伪（Kimi）。本轮以评审为主，工程修正单列实施记录。

## 一、EXT 现行规则（事实）

- **候选与方向**：Top50 榜＋Futu/Finnhub 当日 BMO、昨日 AMC；研究臂加 7 日 beat 榜与自选，**非 UE/DA 供票**。LONG 顺势 0.5–2%＋EPS beat；SHORT 对上跳≥3% 逆势；研究源 LONG 放宽到 0.5–10%。
- **准入**：价 $5–5000、市值≥$1B；07:30–07:59 量≥2 万、08:00 后≥20 万（研究源仅>0）；现价×累计量≥$10M；A/B 点差≤0.5/1%、深度≥2/1 倍、漂移≤0.5%；VWAP 上 0–0.8%、量比≥0.5。**报价龄只记录**，共享 SIM 预算处另有 60s 新鲜盘口硬限。
- **时段与额度**：A 07:30–09:15、B 08:15–09:15 ET；票面 $5000/$2500；日 10、盘前 9、在仓 5/$25k；X1 仅研究（日+2、在仓+2、名义+$10k）。主链日 16 与名义额度**计基线 EXT、剔 X1**，账户锁与峰值回撤预算共享。
- **指令与退出**：多取 ask、空取 bid 限价；SL=成交价×0.95/1.05，TP 空；ETH DAY、90s 撤余。盘前仅 BE/trail/B 档 3% 锁盈，初始 SL 与水下均 `hold_no_stop`，默认不在 09:20 收口；RTH 交 Playbook；EOD 净盈利平、净水下 W_WEEK 最多 5 交易日。

## 二、确认的问题

| 问题 | 证据 | 分类 |
|---|---|---|
| 结算口径与策略定位不符：定位「盘前→开盘」，实际可持有到 RTH 乃至 T+5，结算却用整笔已实现 PnL | `extended_hours_profit_exit_rules.py:164-211`、`settle_ext_revival_forward.py:208-229` | **工程可修（分段测量）**；改退出须预注册 |
| EXT 报价龄不进门；最终预算只看 60s 新鲜盘口，不重验缺口/VWAP | `extended_hours_entry_executor.py:2006-2058`、`sim_entry_budget.py:302-327` | 报价龄工程可补记录；**经济意义须预注册** |
| 隔夜标签自相矛盾：执行器称可隔夜/恒 true，实际仅水下豁免 | `extended_hours_entry_executor.py:4540,4619` vs `config:1634-1644` | 标签工程修正 |
| 研究臂 held 读取失败返空 ⇒ 可重复送单 | `extended_hours_entry_executor.py:2549-2553` | **工程可修（fail-close）** |
| 黑名单读取异常返空 ⇒ 禁票可入 | `extended_hours_entry_executor.py:311-317` | 影响真实准入，**须裁决**是否 fail-close |
| 死参：150 日 period、2% 涨幅下限被其他条件覆盖 | `extended_hours_entry_executor.py:154-170,479-492` | 工程清理（先零引用） |
| 盘后停开仍预留配额，有盘后财报日白丢一笔 | `extended_hours_entry_executor.py:4158-4165 vs 4786-4793` | 需预注册 |
| 与 C13 的关系未区分：研究臂追正缺口、严格臂可 fade；C13 否决的是 open→close | — | 需预注册的分段研究 |

## 三、建议

1. **先做分段结算**：把 EXT 每笔拆成「盘前入场→09:30」「RTH」「隔夜」三段净损益与跳空穿透，才能回答盘前段是否有 edge；整笔 PnL 不能支持复活或加码。
2. **工程修正**：研究臂 held 读取 fail-close、隔夜标签纠偏、死参清理、预算口径与 RFC-244 表述对齐（主链计基线 EXT、剔 X1 是现行设计，写清楚即可）。
3. **预注册后再谈**：报价龄门、最终预算前的缺口/VWAP 重验、盘后配额预留、任何方向或阈值调整。
4. **放弃**：为 EXT 补更多阈值、更多模型；若分段后盘前段及 DA 差集无 edge，应收缩而非复活。

## 四、实施与实证记录

### 4.1 成交与执行实证（2026-10-02—12-31，只读）

- 盘前 94 笔净 **+$1526.10/+36.77bps**，盘后 42 笔 **−$1985.73/−109.50bps**；严格 ET 跨夜 37 笔 −$2747.29，同日 99 笔 +$2287.66。盘前持有中位 0.2h，当日初始止损/保本/移动锁利占 2.1%/39.4%/38.3%。
- 研究臂真实决策价滑点 80 笔：中位 0、P90 +6.02bps ⇒ **不支持新增滑点门**；最终报价的决策价/点差/报价龄覆盖为 0，故本批补留痕。
- 前瞻 46 笔全为研究臂，strict=0 ⇒ 不得据此放宽财报门；X1 仅 10 笔/6 日，未见预算或锁拒绝，但不足以证明零挤占。

### 4.2 分段结算（`scripts/ext_segment_pnl_report.py`，10 项测试通过）

136 笔中 132 笔完整对账：

| 分段 | 可判覆盖 | 独立费净额 | 净bps | 日聚类 t |
|---|---|---:|---:|---:|
| 盘前（入场→09:30） | 90/94（95.74%） | **+$753.57** | +18.80 | 0.60 |
| RTH（09:30→16:00） | 66/70（94.29%） | **+$482.06** | +16.89 | — |
| 隔夜及以后 | 48/52（92.31%） | **−$1841.98** | −89.21 | −0.79 |

费用并列「按段独立计」与「全计入入场段」两口径；盘前段 80%CI 跨零、MDE80=31.79bps ⇒ **点估计为正、edge 未确认**。结论：EXT 亏损集中在隔夜段，盘前段与 RTH 段为正但统计功效不足；不支持加码，也不支持因整笔亏损而否定盘前段。

### 4.3 执行器修正与部署（2027-01-02，用户批准 §三.2–3；未部署）

- **研究臂 fail-close**：`_research_pass_real` 的 `_held_symbols()` 异常不再换成空集；本轮候选逐票记 `held_read_failed` 并跳过，warning 明示防重复送单。严格臂、dry 研究臂及真实准入不变。黑名单读取仍按原 fail-open 返空，只新增「禁票可能通过 EXT 准入」warning。
- **隔夜标签**：风险影子的误导性 `cross_night_candidate=True` 改为 `eod_overnight_eval_candidate=True`，并显式记录 `EOD_NET_PROFIT_CLOSE;NET_UNDERWATER_W_WEEK_EXEMPTION_MAX_5_TRADING_DAYS`；`cohort='B'` 路由键和全部退出行为不变，仅订正注释。
- **死参核对不删除**：`.env.us:165,196,198` 证实生产主判据为 `calendar_actual`、涨幅带 `0.5,2.0`；但 150 日参数仍由 `legacy_period` 回滚与新旧判据影子实读，2% 下限仍由空带/解析失败回滚、`replay_ext_entry_sources.py`、`overnight_earnings_carry_shadow.py` 及契约测试实读。故只标 legacy/回滚用途，原值与行为不变。
- **RFC-244 原钩子留痕**：最终 `place_order` 前复用 `_record_ext_instruction_intent`，在 `raw_instruction_json.submission_decision` 写原始决策价、bid/ask、midpoint 点差 bps、报价龄秒、VWAP、缺口%；键名和 `units` 明示 USD/share、bps、seconds、percent，缺值为 JSON null。数据只来自既有 `pretrade/structure/chg/quote_ts`，无新增取数或门；`place_order` 参数行未改，留痕构造/写库失败均不影响下单。
- **凭据**：`scripts/extended_hours_entry_executor.py`；`tests/test_ext_entry_research_arm.py`、`tests/test_extended_hours_order_execution.py`、`tests/test_ext_entry_risk_shadow.py`、`tests/test_ext_blacklist_guard.py`。
- **验证**：指定两文件＋新增故障/留痕/null/kwargs/隔夜契约 **69 passed**；黑名单 **48 passed**（合计 117 passed）；`py_compile` 与 `git diff --check` 通过。相邻九文件扩跑 **102 passed, 3 failed**，完整 order/research 文件另各 **44 passed, 3 failed / 18 passed, 2 failed**；8 个失败均为既有直接下单夹具进入 `sim_entry_preflight` 后缺 `capital_state`，未改预算或夹具逻辑，核心新增用例全绿。
- **未验证/未做**：未跑全仓 pytest，未重启、未提交、无自然窗样本；主会话统一部署。未改 EXT 方向、门槛、价格、数量、下单/撤单、黑名单 fail-open 或退出规则。
