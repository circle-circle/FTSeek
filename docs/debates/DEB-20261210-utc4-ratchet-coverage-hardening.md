---
title: 2026-12-10 UTC−4 棘轮覆盖完备性硬化＋测试假钟清零＋午夜夹具根因修复
status: verified_tests_only_zero_restart
module: tests
related_code: tests/test_hardcoded_utc4_ratchet.py
updated: 2026-12-10
---

# DEB-20261210 · UTC−4 棘轮如何彻底修复和完善

## 1. 授权与范围

- 用户问：「UTC−4 棘轮的问题如何彻底修复和完善」。属宪章「修尺子」白名单（测试/判据守卫本体），**tests-only＋纯 .md ⇒ 零重启**。
- 本批只做三件事：① 清零 `tests/` 全部固定偏移 ET 假钟；② 把 UTC−4 棘轮从「单向计数」硬化为「覆盖完备＋双向钉值＋AST 兜底核验」；③ 修复硬化过程中暴露的**测试夹具午夜跨日根因**。
- **不动任何生产 `.py`**、不动 gated 项/四锁、不动 cron/env、不动仓外 skill。生产兜底集中化与 naive-now 棘轮扩面只作 Tier-2 提案（§7），不实施。
- 服务全程未重启：MainPID **339155**、NRestarts=0、ActiveEnterTimestamp 12:12:44 CST（与批前逐字一致）。

## 2. 病灶三层根因

固定偏移 ET（恒 EDT −4 或恒 EST −5）换季后全程错 1 小时，且 ET 23:00–24:00 窗日期戳跨日错位。本批定位到三层：

1. **测试假钟（28 处）**：15 个测试文件用 `timezone(timedelta(hours=-4/-5))` 构造「现在」。EST 期固定 −4 快 1h，与被测载体真实 ET 错配 ⇒ 假红/假绿。
2. **棘轮覆盖缺口（4 点）**：旧棘轮只扫 app/scripts/ops、只数总量、只匹配部分构造形态、不核验白名单命中是否真在 except 兜底 ⇒ 可被「拆一处＋加一处」「扫描面外生长」「注释假绿」「主路径假钟冒充兜底」穿透。
3. **夹具午夜跨日（本批新发现，§4）**：`da_selection_driver.py` 的 `rec()` 用 `NOW−age_min` 反推批次 `date`，真实 ET 午夜后 age_min 分钟内减龄跨回昨日 ⇒ `date≠today_et` 被 `latest_valid_batch` 拒。固定 −4 假钟曾以 +1h 提前掩盖此洞；改真 ET 后暴露。**根因在夹具日期标签，不在时钟源。**

## 3. 实现面

### 3.1 测试假钟清零（Phase 1，15 文件 28 构造位）

- 13×−4＋15×−5 全部改 `ZoneInfo("America/New_York")`（历史时刻按日期自适 DST，`now()` 假钟取真实 ET）；清理失用 `timezone` import、补 `zoneinfo` import、加口径注释。
- 12 个 pytest 模块＋2 个非 pytest 驱动器（`da_selection_driver.py`/`offline_chain_driver.py`）＋重量 `test_offline_full_chain.py`。`py_compile` 15/15；`tests/` 固定偏移残留 **0**。

### 3.2 棘轮四点硬化（Phase 2，重写 `test_hardcoded_utc4_ratchet.py` 305 行）

- **① 扫描面**：app/scripts/ops → ＋config/tests/data＋根 main.py；元测试 `test_scan_surface_covers_all_python` 钉死「含 .py 的顶层目录/根 .py ⊆ 扫描面 ∪ 显式豁免」。docs 显式豁免（离线材料，except-pass 家族先例）；**不排除 archive**（归档复活也要拦）。
- **② 模式扩**：−4/−5 全形态＋kwarg `now(tz=timezone.utc)`＋负号构造 `timezone(-timedelta(hours=[45]))`＋`_dt.`/`datetime.` 前缀＋`FixedOffset(-(240|300))`＋`Etc/GMT+[45]`（存量全 0，防变种绕过）。
- **③ 双向棘轮**：总计数 ≤ 基线 AND 逐文件命中数 == 白名单钉值 AND 命中文件 ⊆ 白名单（堵总量不变穿透）。`BASELINE_UTC4=20`，20 文件各 1。
- **④ AST 兜底核验**：白名单逐 hit 须在 except 块内（3 处文档化链形例外各有结构核验），且主路径 ZoneInfo/pytz 必须出现在**代码行**（防注释/docstring 假绿）。
- 白名单 20 处全为生产 except 链末端兜底（ZoneInfo/pytz 主路径在前）＋2 处合法 −5 兜底（`pullback_failure.py`、`app/utils/timezone.py` 能力链 else 末端带 logger.error）。**tests/ 零命中**。

### 3.3 午夜夹具根因修复（Phase 3，本会话）

- `da_selection_driver.py` `rec()`：批次 `date` 由 `(NOW−age_min).strftime` 改钉 `TODAY.isoformat()`（与同文件 `fresh_event` 既有口径一致）。时间戳仍带真实年龄（age/未来/naive 校验照旧），仅日期标签锚定当日。
- 这是**夹具正确性修复**，非时钟回退：`NOW` 仍取真实 ET（棘轮绿）；生产 `latest_valid_batch`/`_load_ue_short_candidates` 逐字未动。

## 4. 关键勘误：仓外 skill 时钟已是真 ET（推翻前轮假设）

- 前轮假设「仓外 skill `_et_now()` 用固定 EDT 假钟，跨仓两错相消」。**本会话实证推翻**：`/root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py:177 _et_now()` 早在 **2026-10-06** 已改 `ZoneInfo("America/New_York")`（仅 tzdata 缺失才回退月份近似），与 driver 真 ET **同源**。
- 故回归根因**不是**跨仓时钟错配，而是 §2.3 夹具午夜跨日。前轮「driver 复用 skill 时钟」修复候选对此根因**无效**（两者本就同源），已弃用；正确修复是钉 `date=TODAY`。
- **结论：仓外 skill 无需任何改动**；前轮 Tier-2「skill 假钟生产修复」提案撤销。

## 5. 验证凭据（本会话实际复跑）

| 测试面 | 命令 | 真实结果 |
|---|---|---|
| 新棘轮 4 测试 | `pytest -q tests/test_hardcoded_utc4_ratchet.py` | **4 passed**（66s） |
| 批 A：12 修改 pytest＋event-gate＋naive-now＋except-pass | `pytest -q <15 文件>` | **528 passed**（29s） |
| event-gate 单跑 | `pytest -q tests/test_intraday_diagnose_event_gate.py` | **20 passed** |
| 批 B：offline_full_chain＋da_candidate_selection | `pytest -q <2 文件>` | **2 failed / 95 passed** |
| 驱动器单跑 | `python da_selection_driver.py --workdir … --out …` | rc=0、`_failed_cases={}`、ue_feed 16 键全产出 |

- 复跑环境：`PYTHONPATH=. ./venv/bin/python -m pytest -q -p no:cacheprovider`；DB 只读 `file:data/ftseek_us.db?mode=ro`。
- `git diff --check -- tests/ scripts/ app/ ops/ config/ main.py docs/ handoff.md`：**clean**（obsidian_vault 他人 WIP 的 trailing-whitespace 不在本批范围、不提交）。
- 服务：MainPID 339155、NRestarts=0、12:12:44 CST，**零重启**。

### 5.1 批 B 两个既存红的因果判定（净增 0）

- 2 个 offline 失败：`TestChainExecuteStage::test_eligible_rows_reach_sim_broker`＋`test_execute_gate_consumes_screening_snapshot`，断言 `"basis=candidate_screening" in caplog` 失败，实际日志 `trigger_context: query_failed`。
- **独立 stash 对照**（本会话重做，非仅引前轮）：`git stash push -- offline_chain_driver.py test_offline_full_chain.py` 回退 HEAD 复跑这两测试 ⇒ **仍 2 failed**（逐字同错）。⇒ **HEAD 既存，与本批无关，净增 0**。已 `git stash pop` 还原。
- 前轮 10 个 `test_da_candidate_selection` 红已由 §3.3 修复清零（批 B 95 passed 含 da_candidate 全绿）。
- 另注：`test_pipeline_size_ratchet` HEAD 既存红 3842>3700（见 DEB-20261210-trading-chain-review-fixes §3.2），本批净增 0、未改基线。

## 6. 未验证

- 未跑全仓 pytest（只跑本批相关面）；未做真实券商/外部平仓故障演练；未发外部行情请求。
- 午夜跨日修复以**当前真实 ET 午夜后窗**（00:0x EST）实证复跑绿；未人工伪造其他 DST 边界（3 月第二周日/11 月第一周日）逐点演练——ZoneInfo 自适 DST 由标准库保证，历史时刻构造已按日期自适。
- 批 B 两个 HEAD 既存 offline 红**未修**（非本批范围，落档注明）；其根因（`trigger_context: query_failed` 而非 `basis=candidate_screening`）属另一议题。

## 7. Tier-2 提案（只提案不实施，另批一次一变量）

1. **生产兜底集中化**：20 处白名单兜底多为 scripts/ops 各自重复的「ZoneInfo→固定偏移」链，可集中到 `app/utils/timezone.py`（SSOT 正例范本，pytz→zoneinfo→固定 −5 带 logger.error）。**收益**＝减重复、单点维护；**代价**＝涉 app/ 须重启＋一次一变量另批；当前兜底仅 tzdata 缺失才触发（实测 tzdata 在位，永不触发），属低优先卫生项，非正确性缺口。
2. **naive-now 棘轮扫描面对齐**：`test_naive_datetime_now_ratchet.py` 当前 `_SCAN_ROOT=app/`（排除 tests/archive），窄于本批 utc4 棘轮（app/scripts/ops/config/tests/data＋main.py）。scripts/ops/config/data 的裸 `datetime.now()` 不受其守卫。**扩面会 surfaced 存量命中**，须先摸底＋定基线＋分批清剿（另批 tests-only），不可直接扩面即红。
3. ~~仓外 skill `_et_now()` 假钟生产修复~~：**撤销**（§4 实证 skill 已是真 ET）。

## 8. 回滚

- 本批 tests-only＋纯 .md，零重启。回滚＝`git checkout -- tests/` 还原 16 测试文件＋删本 DEB＋还原 handoff 条目；无需重启、无生产影响。
- 若回滚 §3.3 夹具修复而保留真 ET 时钟，午夜后窗批 B 会复现 10 红（§2.3）——故 §3.3 与 Phase 1 真 ET 化是**绑定**的，不可单独回退其一。

## 9. 提交记录

- 用户本批明示「请commit」。主提交 **`73984a6af`**：`[DEB-20261210] UTC−4棘轮覆盖完备性硬化＋tests/假钟清零(28处)＋午夜夹具根因修复(tests-only零重启)`；18 文件（16 测试＋handoff＋本 DEB），437+/154−；**未 push**。
- 他人 WIP（`scripts/da_chain_improvement_probe.py`/`da_forward_edge_scorecard.py`/`validation_ruler_probe.py`＋`tests/test_da_forward_edge_scorecard.py`＋obsidian_vault .md）未混入提交。
- 提交后 handoff 顶部 dated 条目标题/凭据已同步 sha（本「提交注同步」随后续小提交入库）。
