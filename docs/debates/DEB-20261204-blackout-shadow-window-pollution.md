# DEB-20261204 · 黑窗影子评估器 RTH 窗过滤＋污染隔离（A2）

> **状态**：2026-12-04 用户「全部」批准（RFC-158/224 复核三建议 A1/A2/M1 全收）。A2 已实施：
> `scripts/entry_blackout_shadow_eval.py` 默认按 09:30–09:45 ET 窗过滤＋窗外行隔离上报。
> **边界**：只改**读侧评估器**；原始 `data/entry_blackout_shadow.jsonl` **逐字不改写**（历史保留）；
> 不改写方/不改交易判定/不下单/不重启。回滚 = `--no-window-filter`（复现未过滤旧读数）。
> **出处**：RFC-224 §6.3 攻击点 A2（独立复核）；关联 RFC-200 §6（黑窗影子）、RFC-224（RTH 相位闸）。

## 1. 问题（复核 A2，自行重算）

- `data/entry_blackout_shadow.jsonl` 663 行：cycle 窗内(09:30–09:45) 70 / overnight 114 / pre_market 220；
  hit 窗内 227 / **窗外 32**（全在 08:40 ET，et_min=520，最早 2026-12-02T08:40:47-05:00）。
- 根因：12-02 宿主迁移后独立入场循环跨相位运行，open-floor 分支条件 `_now_min < _open_floor_min(=585)`
  对**任何 09:45 前时刻**为真（含盘前/深夜）⇒ 影子在合法窗外 append。
- 评估器 `evaluate()` 原仅按 kind/date 取行，`et_min` 只用于排序/间隔/跨度，**无窗过滤**
  ⇒ 盘前 hit 计入命中读数，OBSERVING 影子度量被污染；12-04 深夜 cycle 甚至让停摆哨兵误报 OK。
- RFC-224 RTH 闸（L405 早退，位于 emit_blackout_shadow L436 之前）**停未来污染**，但不处理
  ①历史污染行 ②评估器窗过滤缺口 ③注册表代际边界。本 DEB 收口 ①②（③见 A1）。

## 2. 变更（一次一变量）

- **唯一变量**：评估器窗过滤开关 `window_filter`（默认 True）。
- 窗界用 RFC-200 规格**固定** `[RTH_OPEN_MIN=570, RTH_OPEN_END_MIN=585)` = 09:30–09:45 ET。
  - 不逐行取 `blackout_hhmm` 推上界：生产 663 行 blackout_hhmm 全 = 945，固定/逐行等价；
    逐行上界会误剔「盘中改配置」混合 hhmm 行（`blackout_hhmm_mixed` 契约），配置漂移仍由
    `cycle.blackout_hhmm_seen / blackout_hhmm_mixed` 单独可见，不靠剔行表达。
  - 窗成员判定用权威 `ts`（ET-local ISO）推分钟，缺 ts 回退 `et_min`；两者皆缺的旧行**保留**并单独计数
    （`n_rows_missing_time`），不静默丢弃。
- 窗外行**剔除并隔离上报**（原始 jsonl 不改写）：`data_quality.n_excluded_out_of_window /
  n_excluded_cycles / n_excluded_hits / excluded_et_min_range / window_et_min_lower / upper`。
- `--no-window-filter`（CLI）/ `window_filter=False`（API）复现未过滤旧读数 = 回滚开关。
- CAVEATS 增窗过滤口径一条；`_render_text` 增窗外隔离计数行。

## 3. 影子先行差分（生产 jsonl 实跑，--no-write，before/after）

| ET 日 | 旧（--no-window-filter） | 新（默认窗过滤） | 窗外隔离 |
|---|---|---|---|
| 2026-12-02 | OK · cycle 138 · hit 21 | OK · cycle 5 · hit 4 | 150（cyc 133 / hit 17），ET分钟 [173, 568] |
| 2026-12-03 | OK · cycle 195 · hit 21 | OK · cycle 5 · hit 6 | 205（cyc 190 / hit 15），ET分钟 [0, 568] |
| 2026-12-04 | OK · cycle 11 · hit 0 | **NO_CYCLES** · cycle 0 · hit 0 | 11（cyc 11 / hit 0），ET分钟 [2, 31] |

- 命中读数去污染：12-02 hit 21→4、12-03 hit 21→6（窗外盘前 hit 17/15 被隔离）。
- **停摆哨兵纠偏**：12-04 旧读数凭 11 条深夜 cycle 误报 OK（观测活着）；新读数正确报 NO_CYCLES
  （窗内尚无观测，今日 ET 凌晨未开盘）——这是读侧正确性提升，非新增停摆。
- 窗内合法 cycle（每日 5 轮 09:30–09:44）与窗内 hit 全部保留，未被误剔。

## 4. 测试与验证

- `tests/test_entry_blackout_shadow_eval.py`：**23 passed**（16 既有契约全绿 + 7 新 A2 契约）。
  新契约钉住：窗外行剔除＋隔离字段、`--no-window-filter` 复现旧数、窗内保留、缺时间旧行保留计数、
  混合 blackout_hhmm 不被上界误剔、窗界 09:30 含/09:45 不含、窗过滤 caveat 存在。
- 注册表消费方 `tests/test_shadow_artifact_consumers.py` + 评估器注册表契约：合跑 **41 passed**。
- `py_compile` 评估器/注册表通过；`git diff --check` 无空白错误。
- M1 5 文件执行面 **187 passed / 2 failed**（2 红 = 离线夹具 `trigger_context: query_failed`，
  干净 HEAD worktree 同失败，存量；C2 `trigger_context_equivalence` 通过）。详见 RFC-224 §6.4。

## 5. 关联 A1（注册表代际边界，纯 notes）

- `app/playbook/shadow_registry.py` `entry_blackout_shadow` 条目 `notes` 追加代际边界注：
  RFC-224 停 PRE_MARKET/OVERNIGHT/AFTER_HOURS emit；合法窗 09:30–09:45 属 TRADING 不受影响；
  12-02→12-04 部署前历史污染（原始行保留）；评估器 12-04 起默认窗过滤；读数代际以 12-04 为界。
- 仅 `notes` 文本，不改 status/data_path/config_key/eval_script/eval_on_demand/count_mode/created
  ⇒ 注册表契约测试不受影响（已验证 41 passed）。

## 6. 未重启理由 / 回滚 / 未验证

- **未重启**：评估器 `eval_on_demand=True`，无 cron、不被服务 import（纯 stdlib 只读脚本）；
  A1 仅注册表 notes 文本（无行为）；RFC-224 写方 .py 已在运行（MainPID=985420，active 13:36:01 CST）。
  本批读侧/文档变更不触发重启（符合 AGENT.md「纯 .md 治理接线不触发重启」＋评估器按需手跑）。
- **回滚**：`--no-window-filter` 即复现旧读数（无需改文件/重启）；彻底回滚 = 还原评估器窗过滤补丁。
  原始 jsonl 从未改写，历史污染行永久留档可追溯。
- **未验证 / 边界**：本过滤只剔窗外行，**不**回填/修复历史污染行的经济含义；窗内 hit 仍只是带几何上限
  （后续门未观测，不等于成交，不计算收益）；下一 AFTER_HOURS 自然窗仍待自然复核（RFC-224 §6.5）。
- **凭据**：起点 HEAD=677f90b80；变更面 = 评估器 .py + 其测试 + 注册表 notes + 本 DEB + RFC-224 §6.4(M1)；
  零交易判定/写方/cron 改动。**最后更新：2026-12-04。**
