# RFC-224 · Playbook 独立入场循环 RTH 相位边界

> **状态**：**已实施并部署（2026-12-04，用户「按照建议执行」）**。独立开关 `playbook.entry_rth_phase_gate_enabled=true`；当前 OVERNIGHT 已有真实拦截日志。非 RTH 不下新单，四锁不变。
> **目的**：恢复旧宿主的 RTH 执行语义，防止 RTH 遗留指令在 AFTER_HOURS 以不同微观结构成交并污染 SIM/TCA/RFC-188 基线。
> **出处**：`DEB-20261202-entry-execution-host-and-cutoff.md` §8D。

## 1. 现状与边界

- 独立 `run_playbook_auto_execute` 循环只以 WEEKEND 休眠和 open-floor 下界限制入场；AFTER_HOURS 可继续复评 `triggered=1 ∧ executed=0` 的非 MOM 指令。
- C4 14:00 cutoff 只拦新触发；`after_entry_cutoff` 仅 MOM 使用；RFC-185 报价新鲜度在盘后仍可能放行。
- 旧宿主只在 TRADING 分支复评；LIVE 已有 `market_phase != TRADING ⇒ LIVE_MARKET_PHASE_REJECTED` 硬闸。
- 12-03 自然盘后 80 轮零订单只证明当期未发生，不消除结构性可达性。

## 2. 已批准的目标补丁

在共享 `app/playbook/pipeline_parts/auto_execute_flow.py::run_playbook_auto_execute` 的入场执行入口、bridge/preflight/券商查询之前：

1. 读取 `get_market_phase()`；仅 `MarketPhase.TRADING` 允许继续。
2. AFTER_HOURS / OVERNIGHT / PRE_MARKET / WEEKEND：直接返回结构化 skipped 结果，写 `entry_phase_not_trading` 遥测；不逐票取价、不触发订单。
3. 相位读取异常：**fail-close**，拒绝本轮新入场并 warning(exc_info=True)，不得退回可执行。
4. open-floor、C4、entry-confirm、预算和全部既有闸保持原顺序/阈值；本门是最外层时段上界，不替代它们。
5. `force=True` 不得成为生产盘后绕过后门；测试通过 monkeypatch 相位构造各分支。
6. 只影响 Playbook 独立/旧宿主共用的这个函数；**不得全局 gate `scan_loop`、退出监控、EXT executor 或 LIVE 既有硬闸**。

## 3. 开关与实施纪律

- 未来实施增加独立配置 `playbook.entry_rth_phase_gate_enabled`，先默认 false 做契约/影子差分；激活须另一次用户批准。
- 激活前至少比较一个 AFTER_HOURS 自然窗：ON/OFF 只应有「遗留指令是否继续进入执行链」这一差异，无其他输入/退出变化。
- `.py` 改动后必须 `systemctl restart ftseek-us` + 启动冒烟；重启前核在途出场和 app/scripts WIP。

## 4. 必过测试

1. AFTER_HOURS 有 RTH 遗留可复评指令：零 bridge/preflight/broker 调用、零订单，遥测 reason 正确。
2. TRADING 同一夹具：既有执行结果逐字不变。
3. PRE_MARKET/OVERNIGHT/WEEKEND 与相位异常：均 fail-close，不进入执行链。
4. `force=True` 不绕过 RTH；open-floor/C4/entry-confirm 既有契约不回归。
5. EXT 与 LIVE 测试面零变化；scan_loop housekeeping 和退出链不被 gate。
6. 变异测试：移除相位判断后，AFTER_HOURS 契约必须转红。

## 5. 实施回执与回滚

- 代码：`auto_execute_flow.py` 在 bridge/preflight/预算/券商链之前检查相位；仅 TRADING 放行，异常 fail-close，force 不绕过。
- 配置实际位置为 **playbook 根层** `entry_rth_phase_gate_enabled=true`，因为运行回调是 `runtime_context._playbook_cfg("playbook.<key>")`。初次放在 execution_parameters 时自然日志仍走旧 open-floor，已据此增加「实际回调读值=true」契约并纠正。
- 测试覆盖 PRE_MARKET/AFTER_HOURS/OVERNIGHT/WEEKEND × force、TRADING 放行、相位异常、配置 false 回滚。
- 最终执行面 **443 passed / 3 failed**；3 红在干净 HEAD worktree 同失败（两个离线夹具 + C2 `trigger_context_equivalence`），非本批新增。
- 棘轮 44 passed / 2 个既有红（except 906>897、pipeline 3793>3700）；py_compile/scoped diff-check 通过。
- 受控重启 MainPID=985420，冒烟 8/8；原 7 持仓不变。自然日志两次出现 `非RTH不执行新入场 (phase=overnight)`。
- 回滚=`entry_rth_phase_gate_enabled=false` + 重启冒烟；历史遥测保留。AFTER_HOURS 的下一自然窗仍应复核，不凭 OVERNIGHT 结果冒称全相位自然验收。

## 6. 2026-12-04 独立复核回执（reviewer，只读＋纯 .md 回写）

> 角色：协作宪章独立复核人。数据均**自行重跑**（不引用作者数字）；给出一处可证伪攻击点。结论：**核心 RTH 闸合理有效（已验证）**，但 §3「无其他输入/退出变化」差分承诺**不完整**，且注册影子 `entry_blackout_shadow` 存在**未披露的写面副作用＋既有污染**，需另批裁决（不构成 RFC-224 核心回滚理由）。

### 6.1 核心已独立验证（合理有效）
- 代码次序：`auto_execute_flow.py` RTH 闸 L392–411（`phase!=TRADING ⇒ return` L405；相位异常 fail-close L411），位于 open-floor/bridge/preflight/券商链**之前**；`force=True` 不绕过（force 旁路在 L385/428，均在本闸**之后**，闸本身无 force 条件）。
- 配置真源：`config/unified_config.yaml` L1110 `entry_rth_phase_gate_enabled: true` 在 **playbook 根层**（yaml 解析证实根层=True、execution_parameters 无此键），与运行回调 `_playbook_cfg("playbook.<key>")` 一致；§5「误放 execution_parameters 已纠正」属实。
- 自然实证：服务 active/running，MainPID=985420，ExecMainStart=13:36:01 CST；自然日志反复出现 `非RTH不执行新入场 (phase=overnight)`。
- 冒烟：单发 `startup_smoke_check.py`（无 --wait）**8/8 exit=0**。（注：`--wait 90` 在本次只读复核中报 7/8，第 8 项「启动段早于本次重启」是 --wait 陈旧守卫的**误报**——本次无新重启、启动段 13:36:06 早于脚本启动 14:12−120s；非健康问题。）
- 测试：`tests/test_auto_execute_open_floor.py` 49 passed（含 13 例新 RTH 契约）；7 持仓 intact。
- 12-03 ET 盘后 5 笔（ASML/ORCL/QCOM 16:27、AMD 17:47、AVGO 18:07）经核为 **EXT 臂**（decision_id=EXT-*-afterhours），非 Playbook RTH 遗留 ⇒ RFC-224 不 gate EXT 正确。

### 6.2 攻击点 A1（可证伪）：§3 差分承诺遗漏黑窗影子写面
- §3 预注册：「ON/OFF 只应有『遗留指令是否继续进入执行链』这一差异，**无其他输入/退出变化**」。
- 实测：RTH 闸 L405 早退发生在 open-floor 分支 L427–440 **之前**，而 `emit_blackout_shadow()` 在 L436。故 **PRE_MARKET/OVERNIGHT 相位下影子不再 append**（cycle/hit 写面改变）。这是 §3 差分设计未纳入的第二处差异，§5 回执未披露。
- 严重度界定（公允）：合法观测窗 **09:30–09:45 属 TRADING**（`scheduler_triggers.py` L86/140–142），闸放行 ⇒ 影子在合法窗**仍正常 emit**，未被破坏。副作用方向是**停止窗外污染**（偏有益），但「无其他变化」字面不成立，且注册影子的**代际边界**未落档。

### 6.3 攻击点 A2（数据质量，需另批裁）：注册影子既有污染＋评估器无窗过滤
- 自行重算 `data/entry_blackout_shadow.jsonl`（663 行）：cycle 按相位 = 窗内(09:30–09:45) 70 / **overnight 114 / pre_market 220**；hit = 窗内 227 / **pre_market 32（窗外）**。32 笔窗外 hit 全在 **08:40 ET（et_min=520，盘前）**，最早 **2026-12-02T08:40:47-05:00**；污染集中 12-02(159 行)/12-03(216)/12-04(11，部署前残留)。
- 根因：12-02 宿主迁移后独立循环跨相位运行，open-floor 分支条件 `_now_min < _open_floor_min(=585)` 对**任何 09:45 前时刻**为真（含盘前/深夜），影子遂在窗外 emit。
- 评估器 `scripts/entry_blackout_shadow_eval.py::evaluate` 仅按 kind/date 取行，`et_min` 只用于排序/间隔/跨度（L43–44/98–102），**无 09:30–09:45 窗过滤** ⇒ 盘前 hit 被计入命中读数，OBSERVING 影子度量被污染。
- RFC-224 停未来污染，但**未**处理：①历史污染行；②评估器窗过滤缺口；③注册表 `entry_blackout_shadow`（shadow_registry.py:5083）代际边界。建议另批：评估器加 09:30–09:45 过滤＋隔离 12-04 部署前窗外行＋注册表标注代际边界。**非 RFC-224 核心回滚理由。**

### 6.4 次要 M1：443/3 无可复跑凭据
- §5（及 RFC-158 §11 L337）「最终执行面 443 passed/3 failed」**未给文件清单/命令**，无法按字面独立复现。两个离线夹具红已在干净 HEAD 证实为存量；C2 红标识不够精确（单跑/小面通过，广面偶发为 order-pollution）。建议回执补「可复跑命令＋文件清单」。

**M1 已落地（2026-12-04，用户「全部」批准；执行者补可复跑凭据）**：
- **可复跑命令（5 文件执行面，venv pytest）**：
  ```bash
  ./venv/bin/python -m pytest \
    tests/playbook/test_offline_full_chain.py \
    tests/test_trigger_context_equivalence.py \
    tests/test_auto_execute_open_floor.py \
    tests/test_entry_confirm_gate.py \
    tests/test_entry_blackout_shadow_eval.py \
    -q -p no:cacheprovider
  ```
- **实测结果：187 passed / 2 failed**（含 A2 新增 7 例窗过滤契约后；A2 前为 180/2）。
- **2 红精确身份**（均 `tests/playbook/test_offline_full_chain.py::TestChainExecuteStage`）：
  `test_eligible_rows_reach_sim_broker`、`test_execute_gate_consumes_screening_snapshot`；
  失败信息同为 `trigger_context: query_failed`（离线夹具取数 mock 漂移，存量基建债）。
  **干净 HEAD worktree 复跑同失败**（2026-12-04 自核：2 failed / 14 passed，C2 在内通过）⇒ 非本批新增。
- **C2 更正**：`tests/test_trigger_context_equivalence.py` 在本 5 文件面**通过**（非红）。§5「3 红含 C2」
  指的是 DEB-20261202 §8.3 R2 **26 文件广域 shadow 引用面 443/3**（更广、对合跑顺序敏感，C2 偶发
  order-pollution），与本 5 文件面**不是同一口径**；本面稳定红只有上述 2 个离线夹具。
- **443/3 出处**：`docs/debates/DEB-20261202-entry-execution-host-and-cutoff.md` §8.3 L147
  「广域 shadow 引用面 443 passed / 3 failed（3 红均 HEAD 既有）」——R2 26 文件面，未附命令/清单，
  故 §5 直接引用该数才「无可复跑凭据」。本 M1 以 5 文件面 187/2 + 精确红身份收口该缺口。

### 6.5 凭据 / 验证 / 未验证
- **凭据**：本复核纯只读＋纯 .md 回写（RFC-224 §6 / RFC-158 §11.1 复核注 / handoff 同步）；起点 HEAD=677f90b80（本批未 commit）；零 .py/config/cron/注册表改动。
- **验证**：代码次序/配置根层/相位边界/yaml 解析均自核；jsonl 污染自行重算（上数）；冒烟单发 8/8 exit=0；49 例 open_floor 绿；latest.json mtime 13:29 未被覆盖、unresolved_reasons 与 §11 逐字一致。
- **未验证**：广面 443/3 未独立复跑（无命令）；下一 AFTER_HOURS 自然窗仍待自然复核（不以 OVERNIGHT 冒称全相位）；A2 修复方案仅建议，未实施、未裁。**最后更新：2026-12-04。**
