# DEB-20261207 · 夜盘数据 → DA 离线影子输入包

## 状态

- [x] 用户授权：「按照建议优化逻辑」
- [x] 阶段 A：离线汇总、质量门、末 tick 自动派生（record-only）
- [ ] 新制度完整自然窗验收：待 2026-12-07 03:55 ET 最后一轮采集
- [ ] ≥10 个 ET 交易日数据质量观察
- [ ] DA 有/无夜盘增强影子对照：**未实施，须届时另裁**
- [ ] 生产 DA prompt / score / gate / execution 接入：**未实施，须另立 RFC + 用户裁决**

## 1. 已核实现状

DA 并非从零开始：`data_collector.py::collect_snapshot` 已采集富途 `overnight_change_rate`，`llm_synth.py` 盘前材料已展示「隔夜涨跌幅」。2026-12-04 的 39 份 raw checkpoint 中，38 份 prompt 含该行、37 份为非零值。

本议题只补 RFC-221 原始快照的**路径/量能/质量摘要**；不重复建设已有单字段，不声称新制度下现有 DA 字段已验收。

## 2. 本批唯一变量

新增离线派生层：

`data/shadow/us_overnight/<session_date>.jsonl` → `data/shadow/us_overnight_da_input/<session_date>.json`

- 纯标准库读取既有 JSONL；不取新行情、不调用 LLM、不读写交易 DB、不下单。
- 复用现有 `us_overnight_shadow.py` cron；只在 **03:55–03:59 ET 最后一轮原始行追加成功后**生成摘要，不新增 cron。
- 原始采集与派生摘要故障隔离：摘要异常只写 stderr，不回滚或阻断原始行。
- 生产 DA prompt、模型、温度、评分、门禁、订单和退出逻辑均未改变；主服务无需重启。

## 3. 数据契约（`us_overnight_da_input_v1`）

### 3.1 时间与制度

- 文件名/`session_date` = 启动夜盘的 ET 日期；`trade_date` = 行内官方交易日。
- `market_structure=ats_overnight|exchange_overnight` 必须单值，禁止混算。
- `window_start=21:00` 的新制度预期 84 tick；旧 ATS 20:00 起点预期 96 tick。
- `ts` 是采集时刻；新增 `snapshot_update_time` 原样保留富途快照 `update_time`，二者不得互称。
- 首日前段没有 `snapshot_update_time`，不回填；逐 symbol 报告 `snapshot_timestamp_coverage`。源端时间语义/报价龄尚未据此宣称验证。

### 3.2 数值口径

- `overnight_change_pct = (overnight_close / rth_close - 1) × 100`，单位=百分比百分点。
- `provider_overnight_change_pct` 保留富途原字段；`provider_change_delta_pp` 用于核对两口径。
- `first_observed_price` **不是官方开盘价**；`first_observed_to_close_change_pct` 只描述已观察路径。
- `last_hour_change_pct`、`up_tick_ratio` 是描述性路径特征，不是 alpha 或交易门。
- 最高/最低 excursion 以 RTH close 为基准；成交量/成交额只描述夜盘，不外推 RTH 可成交性。
- 缺数保持 `null`，禁止填 0；累计成交量倒退以 `volume_reset_count` 显式记录。

### 3.3 DA 影子可用性门

会话只有在以下条件同时满足时标 `FINAL`：

1. 已到 03:55 ET 末 tick；
2. 全局 tick 覆盖率 ≥95%；
3. 坏行数=0。

逐 symbol 只有在会话 `FINAL` 且自身覆盖率 ≥95%、覆盖首尾窗时才标 `DA_SHADOW_ELIGIBLE`。动态 Top 40 中途出现的股票保留数据但标 `INSUFFICIENT_COVERAGE`，不补零、不冒充完整趋势。`PARTIAL/DEGRADED/DATA_QUALITY_FAIL` 均没有 eligible symbol。

`overnight_to_premarket_change_pct` 的纯函数已实现，但当前产物保持 `PENDING_EXPLICIT_PREMARKET_SNAPSHOT`；只有未来显式传入同 `trade_date` 的盘前价格才计算，禁止拿 RTH close 或不同日快照替代。

## 4. 后续门槛（不自动推进）

1. 首个完整自然窗：原始文件 FINAL、坏行 0、五只实际持仓覆盖与摘要字段合理。
2. 新制度累计 ≥10 个 ET 交易日；只评估覆盖率、字段有效性、延续/反转描述，不作收益结论。
3. 若届时申请 DA 影子对照：一次一变量，只增加夜盘摘要；生产 DA 保持对照，按 `prompt_hash` 分桶，禁止跨 regime/跨 prompt 混算。
4. 任何生产 DA 接入另立 RFC 并由用户裁决。本批不自动设置生产开关，也不制造夜盘下单授权。

## 5. 凭据

- 新增 `scripts/us_overnight_da_input.py`
- 新增 `tests/test_us_overnight_da_input.py`
- 修改 `scripts/us_overnight_shadow.py`：保留 `snapshot_update_time` + 末 tick 派生摘要
- 修改 `tests/test_us_overnight_shadow.py`：上述两项契约测试
- 新增本 DEB 与 handoff 记录
- **未新增 cron、未改 Hermes 生产 skill/cron prompt、未改 config/.env、未重启、未下单。**

## 6. 验证

- `PYTHONPATH=. ./venv/bin/python -m pytest tests/test_us_overnight_da_input.py tests/test_us_overnight_shadow.py -q`
  - 首跑 20 passed / 1 failed：测试对四舍五入后的 `last_hour_change_pct` 使用默认 `pytest.approx` 容差过严；修正为 `abs=5e-5` 后复跑 **22 passed**。
- 加入 `tests/test_hermes_job_prompts.py` 合并复跑：**28 passed**。
- `PYTHONPATH=. ./venv/bin/python -m py_compile scripts/us_overnight_da_input.py scripts/us_overnight_shadow.py`
- `PYTHONPATH=. ./venv/bin/python scripts/us_overnight_da_input.py --date 2026-12-06 --no-write --json`
  - 23:55 ET 实测：`PARTIAL`，36/84 tick、1800 有效行、坏行 0、94 个动态去重 symbol、eligible=0；五只持仓均 36 tick，无缺失填 0。
- 生产自然 tick：2026-12-07 12:55/13:00 CST 均成功；00:00 ET 最新 50/50 行含 `snapshot_update_time`，采集时刻与源端字段分别保留。
- 已生成可检查的当前产物 `data/shadow/us_overnight_da_input/2026-12-06.json`：00:00 ET 时 `PARTIAL`、37/84 tick、95 symbol、eligible=0；03:55 ET 末 tick 将幂等覆盖为最终状态。

- 棘轮/根目录锚点族：**58 passed / 3 failed**。三红为当前工作树既有项：except pass/continue 897→913、pipeline.py 3700→3842、position_sync.py W6 14→15；本批未修改 pipeline/position_sync，新增代码无 `except: pass/continue`，未借本批调基线或修他人 WIP。
- 主服务 MainPID 1154123 / NRestarts=0 保持不变；夜盘开窗后新增交易 0。

## 7. 未验证 / 回滚

- 完整 FINAL 自然窗、末 tick 自动派生、源端 `update_time` 的夜盘语义、DA 决策改善/IC/收益均未验证。
- 未做 DA LLM 影子调用；没有「夜盘提高收益」主张。
- 回滚：移除 collector 的 `snapshot_update_time` 与 `maybe_write_da_input` 调用/函数，删除新增汇总脚本和测试；产物留档。无 cron、DB、服务或订单回滚。

## 8. 手动 REAL 持仓覆盖勘误（2026-12-08）

用户指出实仓手动 US.MU 后，券商 REAL 直查确认 **MU LONG 10 股**；原 `load_open_us_symbols()` 只查 PLAYBOOK_SIM/LIVE trade_records，故首夜持仓覆盖漏掉手动 REAL。现补充读取 LIVE 库最新 `live_position_snapshots` 的非零 US 仓，不采用 `open_positions size=0` 手动壳作数量真值。

- 实测观察池：AMZN/ASML/GOOG/MU；测试 **23 passed**（与 DA 输入包合并）。
- 12-06 首夜原始文件及 FINAL 摘要不回改，缺 MU 属历史覆盖边界；下一自然夜盘起纳入。
- MU 仍 MANUAL 隔离，未补录、未接管退出、未重启/下单。完整证据见 DEB-20261208 §9。
