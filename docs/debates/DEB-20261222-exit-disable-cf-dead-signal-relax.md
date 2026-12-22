# DEB-20261222 · exit_disable_cf 达门裁决: DEAD_SIGNAL_EXIT 放宽 (mfe 0.2→0.15)

- 状态: 已执行 (2026-12-22, 用户「按建议执行」授权; 助手执行)
- 关联: `docs/debates/DEB-20261222-shadow-16-adjudication.md` (exit_disable_cf 判据全过 → needs_user)
  · `docs/debates/DEB-20260904-*` (该影子预注册出处) · `docs/debates/DEB-20261222-w7-chg-denominator-residual.md` (同批)
- 改动: **单变量** `config/unified_config.yaml` `playbook.execution_parameters.dead_signal_exit_mfe_pct`: `0.2` → `0.15`
  (+ `app/playbook/config.py` 默认值同步 + 退出哈希登记 + 重启)。**不动 minutes(60) / enabled(true)**。

## 1. 缘起: 预注册判据三条全过 (不可事后改)

`exit_disable_cf` 影子 (DEAD_SIGNAL_EXIT 反事实: 若不触发死信号, 按 β紧SL→BE/dd→EOD 回放):

| 规则 | n | saved 中位 | 均值 | 持有更优率 | saved 合计 | 判据 (n≥50 ∧ 中位>0.15% ∧ 更优率≥65%) |
|---|---|---|---|---|---|---|
| **DEAD_SIGNAL_EXIT** | **75** | **+0.2173%** | +0.1122% | **78.7%** | $473.44 | ✅ 全过 |
| MFE_STALL_EXIT | 31 | +0.3309% | +0.2626% | 61.3% | $282.47 | 已 EXHAUSTED_FINAL_READOUT (8/15 禁用, 不动) |

数据 `data/shadow/exit_disable_cf.jsonl` (12-22 实跑)。

## 2. 裁决: 三选一 → ① 放宽 (单变量), ② 全禁留后备, ③ 再攒不选

- ① **放宽**: 少杀误杀 + 尾部暴露小于全禁 + 可单变量验证。
- ② 全禁 (`dead_signal_exit_enabled=false`): 覆盖率最高但尾部最大、回放近似 (`TIME_EXIT`/隔夜未回放)、与「防大亏」取向冲突 → **留作后备, 不关闭提案**。
- ③ 再攒: 已过预注册门槛仍不动 = 与「达门即呈裁」不一致 → 不选。

**已披露的反证 (不掩盖)**:
- 12 月读数变差: 6 笔 saved 中位 +0.075% / 均值 −0.139% / 持有更优仅 50% (8 月 n22 +0.226 / 10 月 n14 +0.276 / 11 月 n21 +0.212)。整体效应集中在 8/10 月, 12 月样本太小不可下结论 → 后述 §4 预注册继续看 12 月方向是否延续到 1 月。
- 均值 < 中位 = 有尾部: 少数单子「不禁用反而亏更多」。
- 回放是近似: 只回放 β紧SL→BE/dd→收盘, 未回放 TIME_EXIT 与隔夜。

## 3. 为什么选 mfe 0.2→0.15 而不是 minutes 60→90 (同批回放对比)

用 75 笔 DEAD_SIGNAL_EXIT 当日 1 分钟 bar (`data/replay_bars`) 从入场重放 (β紧SL→BE/dd→EOD,
死信号规则按 (M,T) 变体执行; 脚本临时产物不入库, 方法与口径见本节):

| 变体 | 中位 saved | 均值 | 持有更优率 | 最差单笔 | 净亏<-1% 笔数 | 按日聚类 t (vs 基线变体) |
|---|---|---|---|---|---|---|
| 基线 (60min, MFE<0.2%) | −0.165% | −0.439% | 37.3% | −3.24% | 14 | — |
| **mfe 0.2→0.15** | **−0.062%** | **−0.335%** | **46.7%** | −3.24% | **12** | **+2.03** |
| minutes 60→90 | −0.122% | −0.349% | 45.3% | −3.19% | 12 | +2.31 |
| 全禁 (off) | +0.212% | +0.061% | 77.3% | −1.92% | 3 | — (≈ 影子 saved 读数 校验臂) |

- 两放宽变体同向、量级相近 (配对 Δ 均值 ≈ +0.09~0.10pp, 按日聚类 t≈2.0-2.3)。
- 选 mfe 0.15 的依据: ① 只影响 75 笔中 mfe∈[0.15,0.2) 的 37 笔 (其余仍 60min 照杀), 而 60→90 把
  全部 75 笔的暴露时间都延后 30 分钟; ② 语义上 0.15% 恰是往返费用线 ≈「从未到过费后保本线」,
  保留「60 分钟死信号立刻离场」的时间纪律; ③ 极端尾部 (最差单笔/净亏<-1% 笔数) 不劣于 90min 变体。
- 诚实局限: 回放峰值用 bar 极值, 与实盘巡检 tick 峰值有差 (基线变体自身与实盘读数差中位 ≈ 0.17pp);
  两变体的相对比较不受影响。`TIME_EXIT` 与隔夜路径未回放。

## 4. 预注册: 放宽后的观察与回滚判据 (改前写定)

- 观察窗: 2026-12-23 (下一 ET 交易日) 起 **20 个交易日**, 或新参数下 DEAD_SIGNAL_EXIT 样本 n≥20 笔 (先到者)。
- 读数: 新参数下 DEAD_SIGNAL_EXIT 的笔数 / 净 PnL (`pnl_net`) / 每笔均值, 与旧参数基线对比
  (基线: 全史 8/10-12/21 n=79, 毛 +$36.94; 12 月 n=8 毛 −$66.85 / 净 −$102.49)。
- **回滚触发 (任一)**: ① 窗满时新参数下 DEAD_SIGNAL_EXIT 净 PnL/笔 差于旧基线 且 n≥20;
  ② 出现单笔净亏 ≥ $150 且归因于「持有过久/β紧SL被打」; ③ 12 月方向延续到 1 月 (saved 中位 <0) 且窗内读数同向。
- 回滚 = 一行 YAML 改回 0.15→0.2 + `systemctl restart ftseek-us` (哈希回旧值, 豁免登记保留)。
- 复核时点写入 `handoff` 队列: 2027-01-22 前后复算 `exit_disable_cf` 影子分月读数。

## 5. 变更登记 (改动前算定)

- 退出参数哈希: `exit-ca4487172a6f` → 新哈希见 §7 实测 (由 `PlaybookConfig().get_exit_config_version()` 现算),
  已登记 `data/config_freeze_baseline.json` `exit_versions` (+ 钉子 `tests/test_kr2_freeze_exemption.py`)。
- 治理影响 (如实): `W1_oct_cohort_broken` 早在 10-08 已是既有 ✓ (本案不新增破判);
  `post_ca4487` 清洁观测面将由 `single_version` 变 `hash_drift` (只报告不告警, 不得被读成 KR 达标)。
- `tests/test_exit_config_version_annotation.py` BASELINE_VERSION / `tests/test_graduation_golden.py`
  现役哈希字面量同步 + 本 DEB 留痕 (该测试自身规定: 改退出参数须同步改字面量)。
- 生效: `playbook.*` 键热重载穿不透 → `systemctl restart ftseek-us`;
  核未平仓 1 笔 (US.COIN SHORT 19 @93.62, 12-21 09:45 ET 入场, 隔夜仓) 后重启。
- 生效验证: 新进程 `PlaybookConfig().get('dead_signal_exit_mfe_pct')` == 0.15 + 启动后新平仓行
  `metadata_json.config_version` == 新哈希。

## 6. 未做 / 后备

- ② 全禁提案不关闭: 若放宽后 20 交易日窗读数仍指向误杀 (saved 中位 >0.15% 且样本足够), 再按 ② 单独 DEB。
- 90min 变体不实施 (本 DEB 记录其回放读数供后继对照)。

## 7. 执行回执 (实测, 补于实施后)

- YAML: `dead_signal_exit_mfe_pct: 0.15` (docs/config 同步); `app/playbook/config.py` 默认值同步 0.15。
- 新进程回读: `PlaybookConfig().get('dead_signal_exit_mfe_pct')` → **0.15** (minutes=60);
  `get_exit_config_version()` → **exit-f33bc8c924aa**。
- `data/config_freeze_baseline.json` `exit_versions` 追加 `exit-f33bc8c924aa` + 裁决说明;
  `tests/test_kr2_freeze_exemption.py` KNOWN_EXEMPT 同步;
  `tests/test_exit_config_version_annotation.py` BASELINE_VERSION 与
  `tests/test_graduation_golden.py` 现役哈希字面量同步 (均引本 DEB)。
- 重启: 未平仓 1 笔 (US.COIN SHORT 19 @93.62, 隔夜) 确认后 `systemctl restart ftseek-us`;
  生效以「新平仓行 `metadata_json.config_version` == exit-f33bc8c924aa」为活体证据 (§5)。

## 8. 12-21 NUE 边界补记（2026-12-22 独立复查）

- NUE #2090 的 bar/报表 `mfe_pct=0.1549%`，但在线触发字段 `mfe_gate_pct=0.1285%`、实际 `dead_signal_exit.mfe_at_trigger=0.1285%`。
- 因此 §3 的 bar 回放会把 NUE 归为「0.15 新阈值不触发」，在线新规则却仍触发。**§3「两变体相对比较不受影响」仅可作分布级近似，不适用于阈值边界样本的触发分类**；NUE 的全禁反事实 saved +$19.03 不能当作 0.15 变体的在线收益证据。
- 观察期逐笔并列记录 `mfe_gate_pct / mfe_pct / 新旧阈值是否触发`，单独统计分类翻转数。该边界不触发即时回滚，也不支持继续放宽；原 §4 的 20 交易日/样本与回滚判据不变。
