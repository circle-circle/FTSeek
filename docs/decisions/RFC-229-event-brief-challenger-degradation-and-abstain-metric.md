# RFC-229 · 共享事件简报挑战者侧降级 + 挑战者弃权率口径根治

## 状态

- [x] 已实现并离线验证 (2026-12-24; 逐字复核见 §5)
- [ ] 生产观察 (下一交易日 12-28 06:30 ET 简报 + DA 收尾后日志)

## 一句话

两个同源系统缺陷：①挑战者输出一个字段形状错误就让整份共享事件简报作废 ⇒
11-24 起 6/22 交易日整天零注入 (177 张卡)；②挑战者弃权率把「两模型一致 SKIP」
算作挑战者弃权 ⇒ 12-24 报 88% 并喊「应降级辩论环节」(真实干净弃权 0/4)。
两处均为记录/影子链路修复，**不碰任何方向、门槛、仓位或交易指令**。

## 1. 病灶 A：共享事件简报整天失效

- 12-23 `counter_transmissions[1].horizon="SWING"` (契约固定 INTRADAY)。
- 12-24 挑战者 OPPOSE 但顶层 `detail/evidence_ids` 缺失, 内容写在 `fatal_flaw` 内。
  现行生产契约 `CHALLENGER_EVENT_CONTRACT` 与 `instructions.py:150-161` 都接受
  `fatal_flaw` 作为 OPPOSE 的证据；`market_brief.validate_challenger` 仍是旧规则。
- `normalize_challenger_payload` 的继承分支要求顶层 detail 已存在 (恰在 12-24 缺
  detail 时不触发)。
- 校验是整篇 all-or-nothing，且失败字段 (`horizon`、顶层 `opposition/detail`) 根本
  不被注入消费方 `compact_symbol_event_section` 读取；两天主分析 transmissions 均零错误。
- 无效产物按 `O_EXCL` 写入后，同日同哈希重跑一律 `raise` (不可恢复)；无任何告警。

## 2. 改动 A

`app/event_stream/market_brief.py`
- `normalize_challenger_payload`: `fatal_flaw` 存在时顶层缺 detail / evidence_ids 一律
  继承其同名字段 (只继承, 不补造 ID；逐 ID 接地检查不变)。
- 新增 `_is_challenger_error` / `_sanitize_challenger_payload`:
  - 主分析侧错误 (`transmissions*` / `main_*` / `llm_not_executed` 等) ⇒ 维持
    整篇 fail-closed (`validation_errors` 非空, 不发布)。
  - 仅挑战者侧错误 ⇒ 消毒掉不可接地的挑战者内容 (逐条过滤 counter_transmissions、
    去掉不接地 evidence_ids、无证据 fatal_flaw 置 None、无 detail/证据的 OPPOSE 降 ABSTAIN)，
    发布主分析简报；`brief.validation_errors=[]`、`brief.warnings=[...]`、
    `brief.challenger_degraded=true`、`degraded=true`。原始回包仍完整留在 artifact `llm_artifacts`。

`scripts/da_event_context_shadow.py`
- latest/summary 透出 `warnings` / `challenger_degraded`。
- 新增 `--retry-invalid` (须与 `--execute` 同用): 既有产物校验失败时先归档到
  `<date>/invalid/<hash前16>-<UTC>.invalid.json` 再重生成；**默认仍 fail-closed 不重付**。

`app/event_stream/da_prompt_injection.py`
- `_event_context.result_fields()` 增加 `brief_warnings` / `challenger_degraded`
  (只增元数据, 不进 `injection_hash` identity, 不改注入内容)。

`scripts/data_freshness_watchdog.py`
- WATCHLIST 补 `data/shadow/event_intelligence/live/latest.json` (30h, weekday_only)。
  ET 17:25 检查时成功 age≈11h、失败 >30h ⇒ 当日检出并走既有飞书告警。

## 3. 病灶 B：挑战者弃权率 88% 误报

`/root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py` 原判据
`_challenger_abstained is True or _cd == "SKIP"` 第二项把分析师自身 SKIP 的
20 张一致 SKIP 计入，分母又含 ANALYST_SKIP。且 `连续3天>80%` 文案只判当日。

## 4. 改动 B

- 抽出纯函数 `_debate_abstain_stats(analyses)`：分子=分析师有方向 & 挑战者主动 SKIP &
  非回退/主调用失败；分母=分析师有方向卡；另列 unavailable / both_skip。
- `challenger_abstain_rate` (旧口径) 保持原值；`challenger_abstain_rate_true` 改为
  真弃权率；新增 `challenger_abstain_detail` 计数；日志去掉不实「连续3天」字样。
- SKILL version 0.99 → 0.100；CHANGELOG 同步。

## 5. 离线验证 (2026-12-24)

对 11-12 起全部含 `validation_errors` 的落盘 artifact 用原 `llm_artifacts` 回放新代码：

| 日期 | 旧 validation_errors | 新结果 |
|---|---|---|
| 11-23 / 11-26 | oppose_requires_detail_and_evidence | 可用 + warnings + degraded |
| 11-25 | transmissions[1]:missing_event_ids (主分析) | 仍 ERROR (fail-closed) |
| 12-08 | counter_transmissions[*]:missing_event_ids | 可用 + warnings + degraded |
| 12-16 / 12-24 | oppose_requires_detail_and_evidence | **无 warnings** (继承修复直接通过) |
| 12-23 | counter_transmissions[1]:invalid_horizon | 可用 + warnings + degraded |

B 口径在 12-18~12-24 真实 checkpoint 复算：真弃权率 0% / 6% / 0% / 14% / 0%
(旧口径 60% / 43% / 73% / 77% / 88%)；12-24 = 0/4 有方向卡, 1 张为挑战者主调用失败回退。

测试：`tests/test_market_brief.py`、`tests/test_da_event_context_shadow.py`、
`tests/test_da_prompt_injection.py`、`tests/test_data_freshness_watchdog_static.py` 88 passed；
skill 套件 181 passed / 1 skipped。

## 6. 回滚

- 三处 `[RFC-229]` 标记块 + 新测试可整体 revert；无 config 开关变更、无 DB 迁移。
- 生产下一交易日 06:30 ET 简报脚本与 20:00 CST DA 进程均为新进程加载, 无需重启服务。
