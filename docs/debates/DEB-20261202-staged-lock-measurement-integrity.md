# DEB-20261202 · RFC-188 分段保护仪器完整性修复

## 状态

- [x] 已实施（测量/采集/注册层）
- [ ] 自然前向样本验收
- [ ] 经济判据裁决

## 1. 立案原因

用户要求按“先修测量、再做受控动态优化”的建议落地。只读复查发现 RFC-188 虽在采集，但注册缺失、结算产物停留在 11-06，且旧结算器存在会让错误经济结论进入裁决的结构性缺陷。

## 2. 实证问题

对 `data/shadow/exit_staging_shadow.jsonl` 只读复跑旧
`scripts/exit_staging_shadow_settle.py`：

- 352,500 行被折叠成 897 个所谓仓位，768 个被标“持仓中”；
- 混全退出原因、未覆盖路径与模糊价格配对后，输出 `READY_TO_ADJUDICATE`；
- `top1_share=-0.219`，证明旧的 `max(abs(delta))/sum(delta)` 不是有效集中度；
- 文件实测 125MB；2026-11-12 有 347,244 行，其中 346,684 行为空 symbol/无效行；
- 旧行均无 `trade_id`，多夜仓会按 ET 日拆成多笔；
- 影子线未触发时被直接赋值为真实出场，Δ=0；但新规则本可能在真实 BE 后继续持仓，属于 censoring，不是零效应。

旧产物与原始 JSONL 均保留，不删除、不改写历史。

## 3. 修复设计

### 3.1 新采集契约

`app/playbook/exit_staging_shadow.py` 新增：

- `trade_id`：正整数标识符，bool 明确非法；
- `decision_id`：可选身份辅助；
- `mae_pct`：百分比（1.0=1%），截至快照的累计最大不利 excursion，LONG/SHORT 同向归一。

### 3.2 结算器 v2

`scripts/exit_staging_shadow_settle.py`：

1. 流式读取；无身份、空 symbol、坏行只进 intake 隔离计数。
2. 只按 trade_id 连接 DB，并核 symbol/entry/source；同仓跨日不重复计数。
3. 真实出场前未破线且实际价未越最终线 ⇒ `censored`，禁止伪记零差。
4. 主判据严格限定真实 `SL_BREAKEVEN` 且 DB `mfe_pct∈[0.3,0.8)`。
5. `pnl_net` 优先，旧行才用 `realized_pnl-fees_est`；反事实净额在同股数下同费平移。
6. top1 按标的净美元贡献/总净差计算；MAE 缺值、净额缺失、censoring、身份冲突均阻止 READY。
7. 经济阈值保持 RFC-188 §5 原值，未调任何交易参数。

## 4. 注册与运行

- 注册表新增 `staged_lock`，计数轴=`primary.paired_n`，而非 JSONL 行数。
- 首次尝试每日 cron 时通用授权不足而被拒绝；随后用户在明确询问中选择「授权每日自动结算」，现已新增 `39 6 * * 2-6`，只读 DB+影子 JSON、不交易、不推送。注册表随之 `eval_on_demand=False / stale_expected=False`。
- 复跑：

```bash
PYTHONPATH=. ./venv/bin/python scripts/exit_staging_shadow_settle.py \
  --out /tmp/exit_staging_after_20261202.json
```

实测旧数据：`INSTRUMENT_RESET`，identified positions=0；346,684 无效行与 5,816 无身份旧行均不进入裁决。

## 5. 验证

```bash
PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_exit_staging_shadow.py tests/test_exit_staging_shadow_settle.py -q
```

覆盖：身份、多夜仓、censoring、净额回退、主桶、MAE 缺失、top1 集中度、LONG/SHORT 单位和注册轴。合并 C2/路由回归结果见 handoff。

## 6. 未验证与边界

- 新 trade_id/MAE 字段需重启后才有自然生产行；未重启前不能声称已生效。
- 当前没有有效 v2 前向样本，无任何经济改善结论。
- censored 仓若要结算，必须另补真实平仓后的前向路径与完整规则状态机；不得用简单“持有到收盘”冒充现役其余规则。
- 本批不改入场、SL/TP/BE/trailing/W_WEEK、仓位或 LIVE 开关。

## 7. 独立复核轮次 R1（2026-12-02 16:41 CST，只读复现）

**结论：仪器修复方向正确且必要（旧 352,500 行假 READY 已隔离）；但 v2 仍存在一处可复现的样本轴口径缺口，须在自然样本累积前预注册对齐。**

### 7.1 独立重跑

- settle v2 只读复跑：`INSTRUMENT_RESET`，identified_positions=0（`/tmp/rfc188_independent_audit_20261202.json`）。
- 注册表 `staged_lock`：`min_n=120`，`count_mode=json_key:primary.paired_n`（`shadow_registry.py` L4185–4197）。
- cron `39 6 * * 2-6` 在位（只读 DB+影子 JSON）；首个自然日结 12-03 06:39 待验。

### 7.2 攻击点：sample_gate 与注册轴不同分母（已合成复现）

- settle：`sample_gate = len(closed) >= 120 or elapsed_days >= 14`，`closed`=全退出原因有 delta 的仓；经济判据与注册轴却只算主桶（真实 `SL_BREAKEVEN` ∧ DB `mfe_pct∈[0.3,0.8)`）`paired_n`。
- 合成复现（`/tmp/rfc188_sample_axis_repro_20261202.py`，只写 /tmp）：130 个仪器完整的 closed 仓（120 个 TP + 10 个主桶）⇒ **verdict=`READY_TO_ADJUDICATE`、mechanical_result=`PASS`，而 `primary.paired_n=10`**（注册轴 10/120）。即全样本够数即可毕业，主桶小样本均值/集中度可被少数票主导；「或 2 周」分支同理。
- 定性：RFC §5「n≥120 笔独立仓」字面未钉死分母，v2 把样本门放在全 closed、把经济判据放在主桶 ⇒ 口径/预注册缺口，不是可静默改的阈值。
- 建议（须用户裁/另批）：转正前预注册主桶最小 n（或样本门改主桶轴并同步注册表），报告并列披露 `closed_n` 与 `paired_n`；统计侧补按日聚类 CI/MDE（现仅点估计+机械门）。
- 其余边界维持 §6：censored 不得伪记零、新 trade_id/MAE 自然行未验、旧数据不混算。

## 8. 修复实施轮 R2（2026-12-02 17:07 CST，用户「按照建议做修复优化」批准）

§7.2 样本轴缺口已按「只收紧、不放宽、经济阈值不动」落地（方案与逐字处置见 RFC-188 §13）：

- **代码**：`scripts/exit_staging_shadow_settle.py`（n 分支 `closed→primary`、`criteria.sample=sample_gate`、
  `_day_clustered_delta_stats` CR0+k/(k−1) 描述统计、`underpowered_n_lt_30`+`statistical_note`、
  `criteria_definition.sample_axis`、控制台披露行）；`app/playbook/shadow_registry.py`（staged_lock
  graduation_criteria/notes 轴澄清，保留 censored 纪律原文）；`app/playbook/exit_staging_shadow.py`
  （docstring + `GRADUATION_CRITERIA.sample_axis/window`）。
- **测试**：`tests/test_exit_staging_shadow_settle.py` +4（130closed/10主桶⇒KEEP_SAMPLING、
  日聚类已知值 se=20/3 t=3、fail-close 六态、跨日集成 se=15）+注册表轴断言；
  `tests/test_exit_staging_shadow.py` +1（机器可读判据轴）。
- **凭据**：原合成复现翻转 `READY+PASS → KEEP_SAMPLING`（`/tmp/rfc188_sample_axis_repro_after_fix_20261202.log`）；
  真实影子 dry-run `INSTRUMENT_RESET` 不变、新键齐全（`/tmp/rfc188_settle_after_fix_20261202.json`）；
  目标 7 文件 **311 passed**；注册表相关 15 文件 **122 passed**；py_compile + check_undefined_names 通过。
- **治理债补登记**：本批 cron（`39 6 * * 2-6`）入 `docs/CONTROL-LOOP-LEDGER.md` §9。
  守卫测余下两未入账载体（us_adr_context_collector / da_event_inject_report）属其他批次 WIP，不代登记。
- **未验证**：自然主桶行未出现（今晚 22:30 CST RTH 起）；cron 12-03 06:39 首结待验；
  日聚类真实多日读数待验。**零经济阈值变更、零交易行为变更**；小 n 时间分支 PASS 不构成转正证据（披露纪律）。
- **既有失败甄别（非本轮引入）**：广域回归 3 红在干净 HEAD worktree 复现同红——
  ①cron 台账守卫（3 未入账脚本，本批已补自己的 1 个）；②except_pass 棘轮 897→901
  （+4 全在 11-28/11-29 其他批一次性分析脚本：deb20261128_structural_trail_feasibility_replay /
  deb20261129_a3_independence_history_join / deb20261129_a3_truth_table / deb20261129_entry_confirm_patch_review，
  HEAD~1 已 901，需另立卫生批逐处 R5 留痕）；③US_AAPL 量曲线单调性（数据基座问题，HEAD 同红）。
