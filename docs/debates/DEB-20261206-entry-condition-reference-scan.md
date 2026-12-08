# DEB-20261206 · 入场参考条件只读扫描（族定义 / 分桶口径 / 多重比较声明）

- 日期：2026-12-06
- 触发：用户「如果让你分析选择入场满足的三个条件…」→「当前 DA 入场的 entry_confirm 是否有效？」→「继续分析参考条件」→「需要」（固化本轮扫描）
- 性质：**record-only 探针 + 读数落档**。零下单、零改闸、零阈值改动、零重启、零新增采集（全部读既有库表与日 K 缓存）。
- 产物：`scripts/entry_condition_reference_probe.py` + `tests/test_entry_condition_reference_probe.py`（27 例）+ `data/shadow/entry_condition_reference_latest.json` + 本 DEB + handoff 条目。

## 0. 勘误（先写，避免旧数字继续被引用）

本轮固化过程中发现此前两轮**口头读数有一处错**，在此更正：

| 旧说法 | 问题 | 正确读数 |
|---|---|---|
| 「DA 路径 862 笔已平中 128 笔（14.8%）MAE ≥ 止损距离」 | ①方向判定用了 `direction.startswith('L')`，而实际取值是 `BUY`/`SELL_SHORT` ⇒ **所有 BUY 行被排除在命中之外**；②`max_adverse_excursion` 被当成百分比 | **38/862 = 4.41%** |
| 「盘后 11 笔有 MAE 的样本里 7 笔（63.6%）≥5%」 | 分母是 `mae_pct` **非零子集**，不是全样本 | 全样本口径 **7/40 = 17.5%**（非零子集口径 7/11 仍成立，但必须带分母引用） |

单位已读代码确认，不靠猜：`app/playbook/shadow_tracker.py::_calc_mfe_mae` = `(峰值价差) × position_size`，**持仓总美元、恒正幅度**；`position_monitor.py:765` 同义（unrealized_pnl）。换算 % 必须除以名义本金 `execution_price × position_size`（缺省 100，与写入侧一致）。

**交叉验证**：修正后 DA 指令层 4.41%（38/862）与 trade_records `regular` 桶 3.97%（33/832）两个独立来源互洽；DA 指令层 MAE% 分布 p50=0.521% / p90=2.715%，量级合理。探针内有 `mae_pct_of_notional` 单测守住这个单位。

## 1. 预注册口径（读数前写死，事后不得放宽）

| 项 | 口径 |
|---|---|
| 人群 P1 | `trade_records.source_type='PLAYBOOK_SIM'` ∧ `exit_time` 非空 ∧ `coalesce(pnl_net, realized_pnl)` 非空 |
| 人群 P2 | `playbook_instructions.executed=1`（指令层，用于失效锚/止损覆盖） |
| 标签 L「入场即错」 | `mfe_pct < 0.3` ∧ 净盈亏 < 0（**从未走向有利且亏损**） |
| 族 | `exit_reason` 映射：`SL_INITIAL`→entry_wrong；`MFE_STALL_EXIT`/`TIME_EXIT`→entry_stall；`OVERNIGHT_GAP_STOP`→overnight_gap；`DEAD_SIGNAL_EXIT`→dead_signal；`SL_TRAIL_LOCK`/`PRE_CLOSE_EXIT`→winner；`SL_BREAKEVEN`→breakeven；其余→other |
| 分桶 | 方向 / entry_session / ET 时段（0930-0945、0945-1030、1030-1300、1300-1600、off_rth）/ market_regime / entry_vix（<18、18-22、22-28、≥28）/ 持有期 / 星期 / owner_strategy |
| 小样本 | 桶 n<30 ⇒ `hint_only=True`，**提示级，不得据此建门** |
| 止损几何 | `metadata_json.stop_loss` 与 `entry_price` 的距离（%，方向感知）；ATR14（Wilder）**只用 trade_date 之前的日 K**（防时间穿越，有单测守住） |
| 制度切换 | 2026-12-07 起 23 小时交易；产物带 `post_cutover_n`，新旧制度样本不得混算 |

**多重比较声明**：一次扫描约 10 个变量 ⇒ 所有分层都是**假设生成，不是结论**。任何升级为门的动作都需另立预注册 + 影子先行（C4）+ 用户裁。净额分层须日聚类后才可解读。

## 2. 人群与族（n=972，2026-06-24→2026-12-04，Σ净 −$6757.26，入场即错基率 18.72%）

| 族 | n | Σ净 | 笔均 | MFE中位 | 即错率 | 开盘窗占比 | LONG占比 |
|---|---|---|---|---|---|---|---|
| entry_wrong（SL_INITIAL） | 52 | −7131.48 | −137.14 | **0.051%** | 80.8% | **57.7%** | 67.3% |
| entry_stall（MFE_STALL+TIME_EXIT） | 67 | −2547.80 | −38.03 | 0.156% | 74.6% | **62.7%** | 89.6% |
| overnight_gap | 35 | **−9839.30** | −281.12 | 0.244% | 65.7% | **34.3%** | **91.4%** |
| winner（TRAIL_LOCK+PRE_CLOSE） | 311 | **+12861.80** | +41.36 | **1.330%** | 3.2% | 45.0% | 78.1% |
| breakeven | 379 | +1704.26 | +4.50 | 0.566% | 0.0% | 41.7% | 72.6% |
| dead_signal | 73 | −193.46 | −2.65 | 0.154% | 39.7% | 23.3% | 86.3% |
| other（15 种退出原因合并） | 55 | −1611.28 | −29.30 | 0.218% | 50.9% | 12.7% | 63.6% |

**族是事后标签（T19 红线禁止 exit_reason 进门前置），以上只作描述。**

三个结构性结论：
1. **MFE 中位数是最强的事后判别量**（赢家 1.330% vs 入场即错 0.051%），但事后量不能当门。
2. **开盘窗只富集 entry_wrong / entry_stall 两族**（+12.7pp / +17.7pp），**对最大亏损族 overnight_gap 不富集**（34.3%，还低于赢家的 45.0%）⇒ 开盘窗门治不了最大的病。
3. **盘后的亏损不是「入场即错」**：afterhours 笔均 −31.98 但即错率只有 **10.0%**（低于基率 18.72%）⇒ 盘后亏在跳空与无人管，不是入场瞬间判错。这解释了为什么 entry_confirm 这类「入场时看方向是否仍站」的门对盘后无效。

## 3. 分桶读数（全部 hint 标记见产物；n<30 一律提示级）

- **方向**：LONG n=743 Σ−8613.97 均−11.59 即错率 20.46%；SHORT n=229 Σ**+1856.71** 均**+8.11** 即错率 13.10%。⇒ C15 封方向偏斜硬拦 + 用户多空不偏向 ⇒ **只作分层，不得建门**。
- **entry_session**：afterhours n=40 均−31.98；premarket n=43 均+2.06；regular n=832 均−5.67；unknown n=57 均−14.88 即错率 35.09%。
- **时段**：0930-0945 n=406 均−7.73；0945-1030 n=339 均−3.25；1030-1300 n=119 均−0.18；**1300-1600 n=16 均−12.12、即错率 43.75%、MFE中位 0.383%（提示级）**；off_rth n=92 均−25.02。
- **market_regime**：risk_off n=92 均−16.94 最差；risk_on/cautious 均−5.10；RANGE −2.66。但即错率 risk_off 反而最低 14.13% ⇒ **对净额有分层、对入场即错无判别力** ⇒ 维持现役 regime 软降权，不升级硬门。
- **entry_vix**：18-22 档 n=72 即错率 **29.17%** vs <18 档 n=768 即错率 17.06%；但各族 entry_vix 中位几乎相同（14.98–17.76）⇒ 只在粗分档有提示。22-28 档 n=1，不可用。
- **持有期**（结局代理，非入场条件）：<1h 均−1.81；1-6h 均+3.75；6-24h 均−44.95；跨夜>24h n=13 均−74.33（提示级）⇒ 代价主要由 6h+ 仓位贡献，属退出侧问题。
- **星期**：Wed 均−21.08、Fri 均−21.46（Σ−3734.90）vs Thu +5.71 ⇒ 需日聚类，大概率被少数大单日驱动，**不推荐**当条件。

## 4. 止损几何（本轮最硬的量化结果）

| session | n | 止损距离 p10/p50/p90 | MAE≥止损距离 | 止损落在 1×ATR 内 | ATR 比中位 |
|---|---|---|---|---|---|
| afterhours | 40 | 4.996 / **5.000** / 5.003% | **7/40 = 17.5%** | **17/39 = 43.6%** | 1.038 |
| premarket | 43 | 4.998 / 5.000 / 5.002% | 1/43 = 2.33% | 15/39 = 38.5% | 1.337 |
| regular | 832 | 4.121 / 4.963 / 5.480% | 33/832 = 3.97% | **220/809 = 27.2%** | 1.256 |
| unknown | 57 | 1.997 / 2.907 / 5.724% | 4/57 = 7.02% | 35/55 = 63.6% | 0.764 |

- 盘后止损距离**零离散**（源码 `extended_hours_entry_executor.py: STOP_PCT = -5.0`），与标的波动完全脱钩。
- **盘后 43.6% 的入场，止损落在 1×ATR 之内**（ATR 比中位 1.038 ⇒ 约一半入场止损比单 ATR 还窄），且 MAE 触/穿止损率 17.5%，是 regular 的 4.4 倍。
- **纪律边界**：这是**测量**，不是改参。真要改止损算法 = 退出参数，撞 C1/C7 冻结与 C11（不得对跳空亏损仓放宽 SL）。本探针不触碰任何止损参数。

## 5. 实测排除的字段（别再往这些上加条件）

| 字段 | 覆盖 | 判据 |
|---|---|---|
| f1_trend / f2_momentum / f4_orderflow / f5_lifecycle | 非零 20.2% / 24.6% / 23.7% / 54.2%，`distinct=2` | **二值哑弹标记**；非零子集里各族中位全 1.000 ⇒ 无判别力 |
| f3_volume | 非零 8/972 | 死字段 |
| final_strength / consensus_level | 非零 35/972（3.6%） | 覆盖不足且跨代 |
| signal_confidence | 非零 91.5%，distinct=19 | 各族中位几乎全 0.5（entry_stall 0.35、other 0.805）⇒ 无判别力；且 **C12 禁止建门** |
| entry_vix（连续值） | 非零 81.5% | 各族中位 14.98–17.76 几乎无差别；仅粗分档有提示 |
| confidence_tier（另一产物） | low n=454 R−0.499% vs high n=283 R+3.71% | welch_t=1.432<2 ⇒ 明文 KEEP_SHADOW「不许当门用」 |

## 6. 候选参考条件（结论：只有两条值得新立预注册测量）

1. **时段桶**（开盘窗 / 尾盘）——已有活体 RFC-200（11-12 落地 0945 禁入）+ `entry_blackout_shadow`(OBSERVING)。下一步是**按 session_min 分桶读数**，不是再开一个门；且必须声明 RFC-200 已改变 entry_confirm 的裁决人群（RFC-200 §8）。
2. **止损/ATR 几何**——见 §4，有冒烟枪且两源互洽。第一阶段只量化。

只作分层参考、不得建门：方向（C15）、market_regime（软降权现役）、VIX 粗分档、星期（需日聚类）。
与此前三条（失效锚存在且入场时未失效 / 止损在波动外 / 可管理窗口）互补而非替代；**「有没有人管」与「入场即错」是两条独立的轴**，不要合并成一个「入场质量」分数。

## 7. 凭据 / 验证 / 回滚

- **凭据**：新增 `scripts/entry_condition_reference_probe.py`、`tests/test_entry_condition_reference_probe.py`；产物 `data/shadow/entry_condition_reference_latest.json`（schema `entry_condition_reference_v1`）；本 DEB + handoff 条目。**未改任何既有 .py、未进 shadow_registry、未加 cron**（按需跑，不自动刷新；若要升级为前瞻连续测量，须另立预注册 + 注册项 + cron）。
- **验证**：`PYTHONPATH=. ./venv/bin/python -m pytest tests/test_entry_condition_reference_probe.py -q` → **27 passed**；`PYTHONPATH=. ./venv/bin/python scripts/entry_condition_reference_probe.py --no-write` → 打印 population/families/stop_geometry；`--days` 无此参数（全量 P1 人群）。
- **未验证**：未做日聚类显著性、未做逐日稳定性、未做 12-07 后样本（当前 post_cutover_n=0）；所有分层为回顾性描述，**不得据此宣称省钱或提盈**。
- **回滚**：删探针脚本与测试文件即可；产物留档。无订单、无服务、无生产库回滚。
