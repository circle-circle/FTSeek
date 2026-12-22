# DEB-20261222 · 隔夜深亏快平阈值放宽 (overnight_gap_stop_pct 3→5, 方案A 直接落地)

- 状态: 已执行 (2026-12-22, 用户「同意方案A，但是不用影子，直接落地」授权; 助手执行)
- 关联: `DEB-20261222-exit-disable-cf-dead-signal-relax.md` (同日单变量直落先例, 用户豁免影子)
  · RFC-225 (`app/playbook/overnight_gap_budget.py`, 隔夜预算减仓 canary, **本批不动**)
  · `DEB-20261222-latest-optimization-and-20261221-chain-review.md` (同批链路复查, META 2038 盘前平仓审计正常)
- 改动: **单变量** `config/playbook_horizon.yaml` `short_horizon` + `long_horizon`
  `overnight_gap_stop_pct`: `3.0` → `5.0` (+ 退出哈希登记 + 三测试钉子同步 + 重启)。
  代码兜底默认**保持 3.0** (缺键/降级路径 fail 向更紧)。**不动初始 SL / BE / trail / TP /
  RFC-225 减仓 / dead_signal (上一批已改 0.15)**。

## 1. 缘起: 用户之问与数据

用户问 (2026-12-22, META 2038 盘前平仓复查后): 收盘未盈利标的已有减半执行 (RFC-225 预算减仓),
想确保其回撤后按锁利/保本再平仓, 最后兜底亏损到 10% 或其他值; 基于美股波动性, 既想保留充足
等待回撤空间, 也不想被错误方向拖亏过重。是否一刀切当夜减仓? 减仓后止损宽度如何设计?

咨询给出三案: **A** = 放宽隔夜深亏快平阈值 3→5 (单变量, 本批); **B** = 减仓时点/宽度重设计
(canary  mid-sample, 不动); **C** = EXT 兜底硬止损 10% 或其他 (另案)。用户裁 A 直接落地。

数据 (`trade_records`, **128 笔「标记时水下」隔夜仓**, `metadata_json.overnight_arm.underwater_pct_net < 0`,
标记时水下中位 **−1.49%**):

- 实际净和 **−8771.55**, **58.6% 最终净盈利** → 水下隔夜 ≠ 必死, 过半会回来。
- MAE 止损反事实 (口径: lifetime `mae_pct` (正数量级) ≥ 阈值 ⇒ 按 **−阈值% × 名义 (毛)** 离场;
  否则保留实际 `pnl_net`; 「误杀」= 最终净盈利却被阈值杀掉):

| 阈值 | 反事实净和* | 误杀最终净盈利仓 | 被杀仓实际净和 |
|---|---|---|---|
| 3% (旧) | −7275.18 | **18** | **+510.72** |
| 4% | −6915.07 | 5 | +72.00 |
| **5% (新)** | **−7012.28** | **0** | 0 |
| 7% | −8227.08 | 0 | 0 |
| 10% | −8572.26 | 0 | 0 |

  *止损分支未扣费 (毛), actual 分支净 — 混合口径, 见 §8 局限。扣费敏感性 (止损腿 −`fees_est`):
  3% → −7577.60 / 5% → −7140.57, 排序不变。纯毛口径敏感性: 3% 杀 20 笔 (+611.64), 5% 杀 0, 结论同向。
- 最坏 8 笔**全部** `OVERNIGHT_GAP_STOP`; NVDA 1864 MAE 14% 仍净亏 −686.88 → 跳空穿过止损价成交,
  **止损宽度管不住跳空尾部, 只有仓位 (减仓) 能管** (这是「不选 10% 兜底」的核心证据)。
- 5% 上界对齐: `vol_buckets` high/extreme `sl_ceil_pct = 5.0` (yaml L449/456, 7-08/09 桶收紧批注
  「>5%胜率仅14%」) — 5% 已是制度内「高波动桶允许的最大隔夜亏损」。

## 2. 裁决

用户: **「同意方案A，但是不用影子，直接落地」** = 明确豁免影子先行 (先例: 同日 dead_signal 批
「按建议执行」单变量直落, 用户裁决优先于默认流程)。

- **为什么 5 不是 10**: 反事实 >5% 读数单调转差 (7% −8227 / 10% −8572 vs 5% −7012); 10% 兜底把
  「错误方向」拖到双倍深度, 与用户「不想拖亏过重」直接冲突; 且 NVDA 案证明跳空尾部宽度管不住。
- **为什么 5 不是 4**: 4% 净和略优 (−6915 vs −7012) 但误杀 5 笔净盈利仓; 5% **误杀 0** 且与
  `sl_ceil` 制度对齐 → 最优区 4–5% 内取「零误杀 + 制度对齐」端。
- **B/C 不在本批**: RFC-225 canary 毕业门 (≥30 position-nights ∧ ≥10 ET 交易日) 未达
  (当前实测 **5 nights / 4 days**, `scripts/overnight_gap_budget_canary_report.py`), 预注册纪律
  「不得换参数追正」; EXT 兜底 (C) 未授权, 另案。

## 3. 机制与影响面 (谁的行为会变)

- **规则2** (`exit_engine.py:802`): `not exit_reason ∧ _skip_allowed ∧ 隔夜仓 ∧ profit_pct ≤ −阈值`
  → `OVERNIGHT_GAP_STOP`。`_skip_allowed` 默认 = cohort B ∨ long horizon (L406)。
  阈值 3→5: 深亏快平线从 −3% 放到 −5%。
- **SL 兜底归因尺子** (`exit_primitives._sl_fallback_exit_reason` / `exit_monitor_flow:603`) 同尺 3→5:
  **可观测性变更** — 部分原标 `OVERNIGHT_GAP_STOP` 的出场将改标 `SL_INITIAL`。审计不得把
  `OVERNIGHT_GAP_STOP` 桶变少误读为「规则失效」; §4 读数**两桶合并**看。
- **cohort A short 不受影响**: 当前唯一持仓 COIN 2086 (SHORT 19 @93.62, SIM, 12-21 09:45 ET 入场,
  12-21 收盘前 RFC-225 减 43 股余 19) cohort A + short → `_skip_allowed=False` → 规则2 本就不适用,
  初始 SL 98.93 管辖, **动作零变更** (重启前已核 metadata)。
- **风险几何 (三赢)**: 减仓后余仓 ~40% × 5% 止损 = 原名义 **2.0%** < 今天全仓 3%; 跳空尾部暴露在
  40% 而非 100% 仓位; 同时不再误杀回撤修复仓 (18 笔 +$510 量级)。

## 4. 预注册: 观察与回滚 (激活前写定)

- **观察窗**: 2026-12-23 (下一 ET 交易日) 起 **20 个 ET 交易日**, 或新参数下 `OVERNIGHT_GAP_STOP`
  n≥20 (先到者)。
- **基线 (旧 3%, 全史 2026-08-28 → 12-09)**: `OVERNIGHT_GAP_STOP` n=**40**, 净和 **−10777.08**,
  均净 **−269.43/笔** (SIM 33 / REAL 7)。
- **读数**: ① 新参数下 `OVERNIGHT_GAP_STOP` 笔数/净和/均净; ② **合并桶** = 隔夜仓的
  `OVERNIGHT_GAP_STOP` + `SL_INITIAL` (归因尺子同移, 防桶移盲区); ③ 被 5% 线放过、最终净亏 < −5%
  的「拖亏仓」逐笔列 (MAE 反事实预测这类仓存在, 是放宽的**已知代价**, 不是意外)。
- **回滚触发 (任一)**: ① 单笔净亏 ≥ $150 且归因「越过 −3% 旧线后继续持有致损」; ② 窗满 n≥20 且
  合并桶均净差于旧基线 −269.43; ③ 「5% 线附近反复钝刀」模式 (≥3 笔净亏落在 −5%~−7% 且 MFE 曾 >0.3%)。
- **回滚** = 两 horizon YAML 5.0→3.0 + `systemctl restart ftseek-us` + 启动冒烟
  (哈希回 `exit-f33bc8c924aa`, 豁免登记保留)。
- 复核时点: 2027-01-22 前后 (handoff 队列登记因他人 WIP 暂缓, 以本 DEB 为准)。

## 5. 变更登记

- 退出哈希 `exit-f33bc8c924aa` → **`exit-1ba9bf7973c5`** (新进程现算);
  `data/config_freeze_baseline.json` `exit_versions` 登记 (`data/*` gitignore, 运行时文件不入 git, 与上批同);
  `tests/test_kr2_freeze_exemption.py` KNOWN_EXEMPT + `tests/test_exit_config_version_annotation.py`
  BASELINE_VERSION + `tests/test_graduation_golden.py` 现役字面量同步 (均引本 DEB)。
- **KR2 判据处置**: 只豁免 `W1_exit_version_drift` 一维; 主 cohort 判分窗不动**仍 BROKEN**, 不重开不放宽;
  post-f33bc8 清洁观测面 `single_version` → `hash_drift` (只报告不告警, 不得读成 KR 达标)。
- 代码兜底 3.0 保留 (`exit_engine:412` / `exit_primitives:184` / `exit_monitor_flow:603` /
  `horizon_selector:43`): yaml 缺键/降级路径 fail 向更紧; 两 horizon 均显式 5.0, horizon 缺键解析为
  short → 无「3.0 静默生效」路径。

## 6. 未做 / 后备

- **B (减仓时点/宽度)**: canary 毕业门未达, 不动; 达标后另 DEB。8 笔已 BOOKED 减仓
  (1972/2001/2007/2014/2038/2045/2065/2086) 的全持有反事实 ≈ −$132 毛 (前批分析), 样本中位, 不追参数。
- **C (EXT 兜底 10% 或其他)**: 未授权, 另案; 若 §4 拖亏仓读数显著, 优先重提 C 而非继续放宽阈值。
- 通知展示 (合并出场价当路径终点 / SLIP 标签) 与 external_close 净额回填: 前批已识别, 不在本批。

## 7. 执行回执 (实测, 补于实施后)

- YAML: short/long 两 horizon `overnight_gap_stop_pct: 5.0` (带裁决注释); 代码兜底 3.0 未动。
- 测试: 29 文件出场 bundle **559 passed / 20 failed (存量) / 1 skipped** + `test_exit_recovery` **40 passed**
  + 前序指纹/豁免/黄金/w1/pilot/sl_fallback/t_arm bundle 98 passed (为 559 子集)。
  `test_large_move_exit_reachability` 20 failed 经 **HEAD 干净 worktree 复跑失败清单逐条 diff 一致**
  → 存量, **0 新增** (棘轮达标); 其引入时点不在本批考证范围 (12-08 曾全绿, 疑时段相关), 另案追查。
- 重启前核: 在途出场 intent non-BOOKED = **0** (606/606 BOOKED); 未平仓仅 COIN 2086 (cohort A,
  规则2 不适用, §3); `git status -- app/` 干净, `scripts/` 仅他人审计脚本 WIP (非服务运行时导入, 已 grep 核)。
- 重启: `systemctl restart ftseek-us` **2026-12-22 14:56:39 CST (01:56 ET, 盘后安全窗)**,
  MainPID 1727448 → **1748467**; 启动冒烟 **8/8 全过** (14:56:51, exit=0)。
- 生效验证 (新进程回读): `get_exit_config_version()` == **exit-1ba9bf7973c5**;
  `get_horizon_params('short'/'long').overnight_gap_stop_pct` == **5.0 / 5.0**;
  `dead_signal_exit_mfe_pct` == **0.15** (上一批值未动, **单变量确认**)。
- 链路无损: COIN 2086 SHORT qty=19 @93.62 仍持仓, SL=98.93, cohort=A (零变更);
  non-BOOKED intents = **0**; dashboard **8901 LISTEN**; journal err **0**;
  服务日志 errors=0, PlaybookExitFastLoop 启动, DualBroker sim/real 已连接, overnight 阶段正确不入场。
- 热重载旁证: **14:47:55** 旧进程日志 `[PlaybookConfig] 检测到 playbook_horizon.yaml 变更, 已重载退出配置
  | exit_config_version: unknown → exit-1ba9bf7973c5` — yaml 编辑即已热生效, 重启为清洁确定性证据。

## 8. 诚实局限

- **MAE 反事实高估触发**: lifetime MAE 含盘后/盘前极值, 而规则2 只在 RTH 巡检生效; 且假设恰在
  −阈值% 成交, 忽略跳空滑点 (NVDA 案证明实际更差)。故反事实是**方向性证据**非收益承诺。
- 样本以 SIM 为主 (基线 33/40), REAL 仅 7 笔; 实盘滑点/流动性不同。
- 4–5% 最优区是**样本内择优**, 存在过拟合风险 → §4 预注册窗外验证。
- 混合口径 (止损分支毛 / actual 分支净) 已在 §1 披露并给两种敏感性, 排序稳健。
