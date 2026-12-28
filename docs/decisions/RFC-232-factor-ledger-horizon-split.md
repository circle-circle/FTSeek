# RFC-232 · 因子台账 horizon 分层 (同日平仓口径) + 对账表口径文案修正

## 状态

- [x] 已实现 (2026-12-26, 用户裁「确认最新逻辑如无误 请执行」)
- 类型: L1 口径修复 (只读/统计层; **零交易行为变更**, 不改任何权重/yaml/门控)
- 回滚: `git revert <本提交>` + 删 `playbook_factor_stats` 里 `analysis_level='single_overnight'` 行
  (`sqlite3 data/ftseek_us.db "DELETE FROM playbook_factor_stats WHERE analysis_level='single_overnight'"`)
  + `systemctl restart ftseek-us`
- 同批文件: `app/playbook/db.py` · `app/playbook/factor_analyzer.py` ·
  `scripts/factor_weight_reconcile.py` · `ops/hermes/factor_weight_reconcile_carrier.py` (docstring) ·
  `tests/test_factor_analyzer.py` · `tests/test_factor_weight_reconcile.py`

## 一句话

因子台账把「同日平仓」与「跨日持有」两种行混池统计, 而跨日行 = 收盘时仍水下才获豁免的
**隔夜臂** (W_WEEK / 再入场首夜, `app/playbook/overnight_decision.py`), 按浮亏选样 ⇒
豁免臂的亏损被记到触发因子头上: 900 行窗实测 **日内 412 笔 +$3,098 / PF 1.82,
跨日 73 笔 −$5,863 / PF 0.19** ⇒ 6 个因子被错判 negative。本 RFC 把 verdict 口径收窄为
同日平仓行, 跨日行另记 `single_overnight` (只观测, 不入 verdict); 顺带修对账表两处失效文案。

## 1. 证据 (2026-12-26 复算台账窗口 900 行, 2026-09-10 → 12-24)

| 口径 | n | WR | 净额$ | PF |
|---|---|---|---|---|
| 已结算合计 | 485 | 79.2% | −2,765 | 0.75 |
| 同日平仓 (exit_time 同日历日) | 412 | 84.0% | **+3,098** | 1.82 |
| 跨日持有 | 73 | 52.1% | **−5,863** | 0.19 |

跨日平仓原因前二: `SL_BREAKEVEN` 28 笔 / `OVERNIGHT_GAP_STOP` 25 笔 (次日上午平仓)。
隔夜臂选样: `config/unified_config.yaml` `overnight_hold_enabled: false` (赢家当日平),
仅 `loser_overnight_enabled: true` (水下仓 W_WEEK 豁免 ≤5 交易日) + topup 首夜豁免
⇒ 跨日组只含「收盘时仍水下」的仓 ⇒ WR 52% 是选样结果, 不是因子排序力。

分层后 (同日平仓口径) 12/26 报表 ① 的 2 项 (insider_net_buy / earnings_beat_streak)
verdict 由 negative → **positive** (PF 2.04 / 3.34); 4 个 negative 因子全部翻正, ⑦ 归零。
**反之亦然**: 日内口径下各因子 WR 与「不含该因子的日内行」比较 |z| ≤1.32 (无一显著)
⇒ 也不能据此上调权重 — 这批样本的判别轴是 horizon, 不是因子。

## 2. 改动

| 文件 | 改动 |
|---|---|
| `app/playbook/db.py::get_instructions_with_outcome` | 新增 `same_day_only=False` 参数 → SQL 追加 `substr(execution_time,1,10)=substr(exit_time,1,10)`; 时间戳缺失行保留 (生产 7/1 起已结算行时间戳齐全) |
| `app/playbook/factor_analyzer.py` | `update_all_stats` 分两池: 同日行 → `single/pair` (verdict 口径), 跨日行 → `single_overnight` (只观测); `_update_single_factors(analysis_level=...)`; 新 `_is_cross_day()` |
| `scripts/factor_weight_reconcile.py` | 表列 `台账n / WR / 剔零WR` → `n总 / n结算 / WR` (RFC-112 后两 WR 恒等); ⑦ 改名为「金额腿判负」并删 `wins/全部行` 错除法 (113/277=40.8% 被标成 80.1%); 脚注写明同日平仓口径 |
| `ops/hermes/factor_weight_reconcile_carrier.py` | 仅 docstring 措辞 |
| `tests/` | 新增 horizon 分层测试 + G 类新判据断言 + 「剔零WR 已退役」钉 |

## 3. 不变式 / 验收

- 零权重变更: `config/playbook_screening.yaml` 未改; `playbook_factor_stats` 仍是唯一台账表, 无 schema 变更
  (复用 `UNIQUE(factor_key, analysis_level)`).
- verdict 消费方均不在交易路径 (`_FACTOR_BLACKLIST_ENABLED = False`, 7/11 停用) ⇒ 行为等价,
  仅 `single`/`pair` 口径含义变为同日平仓。
- 可观测: `single_overnight` 10 行 (news_positive n=46 WR 47.8% −$4,324 等) 保留隔夜臂的因子读数;
  臂级金额/修复率看 `scripts/overnight_arm_report.py`。
- 验收命令: `venv/bin/python -m pytest tests/test_factor_analyzer.py tests/test_factor_weight_reconcile.py
  tests/test_factor_stats_denominator.py tests/test_playbook_db.py -q` (93 passed) ·
  `venv/bin/python scripts/factor_weight_reconcile.py --dry` (报表 ① 归零, 表下脚注含「同日平仓行」)。

## 4. 遗留 (待裁, 本批未动)

1. ⑤ 罚错 项由 1 → **5 项**: pe_below_industry(eff−8, verdict=positive, +$1,010) /
   insider_net_sell / news_negative / volume_expansion / rsi_overbought —— 6/28-6/29 那批
   Σhist 罚分是按旧时代 (v1) 数据写的, 现在的同日口径 verdict 已翻正。改权重属策略变更, 待用户裁。
2. 隔夜臂预注册判据只看修复率 (58.9% ≥ 40% → REPAIR_RATE_OK) 而 n=129 净 −$8,621: 金额腿要不要预注册新判据, 另议。
3. 台账残留陈旧行 (窗口外因子: rsi_oversold / roe_high / f1-f3 / insider_cluster_buy) 沿用
   RFC-112 前旧值 — 存量问题, 非本批引入。

## 5. 窗口分区修正（2026-12-28 复查）

- 原实现分别查询同日池和全量池，且各自执行 `LIMIT days_back*10`：同日池在 SQL 过滤后截断，
  会越过原始全量窗口补入更旧的同日行；两次独立查询也无法保证同一快照。达到行数上限后，
  `single/pair/combo` 与 `single_overnight` 不再是同一原始窗口的完整分区。
- 已改为只调用一次 `get_instructions_with_outcome(days_back=...)`，再在同一份结果内按
  `_is_cross_day()` 分层。日期判据、统计口径、权重和交易行为均不变。
- 新增 `test_horizon_pools_share_one_limited_window`：11 行混排、`days_back=1`（LIMIT 10），
  钉住窗口外第 11 个同日行不得补入，同时保留窗口内跨日行。
- 验证：`tests/test_factor_analyzer.py tests/test_factor_weight_reconcile.py
  tests/test_factor_stats_denominator.py tests/test_playbook_db.py` → **94 passed**。
  测试框架仍报告 `test_playbook_db.py` 对生产库 capital_state 的 5 次已登记存量写入，非本修复新增。
- 本修正当前只在工作树，未提交/推送；因工作树含其他批次的 app WIP，未重启主服务，避免夹带上线。
