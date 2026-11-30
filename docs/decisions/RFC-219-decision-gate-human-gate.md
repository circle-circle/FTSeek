# RFC-219: 人门面 (Decision Gate) — 把三处「要人拍板」面归并成一页可排序待办

> **状态**: 已实施
> **日期**: 2026-11-30
> **作者**: Hermes (本会话)
> **审批人**: 用户 (2026-11-30 飞书「继续」= 按建议执行 ①「F 最小自动班脚本骨架」)

---

## 摘要

本仓自动化面已很厚 (系统 crontab 90+ 行 + 25 个 enabled Hermes job + 每日 6-21 条飞书推送),
但**「要人拍板」的事项没有一块可排序的板**: meta_audit findings 只在状态变化时推、
影子裁决只覆盖影子通道、不变量自检只报红不排序。结果是人门欠账无人看见 ——
实测 2026-11-30: 2 条 `owner=用户(裁决)` 的 finding 逾期 2-56 天仍 OPEN, 15 条影子达样本门无人抬出。
本 RFC 补的正是 A/F 配方里的第四味「风险分级人门」: 一个 L1 只读聚合器 + 一条 no_agent 日环,
**不新增探测器、不碰交易**。

---

## 问题陈述

1. **待办面分散且互不通**: `data/loops/meta_audit/findings.json` (10 条 active)、
   `app/review/criteria_status.pending_adjudications()` (26 条 READY, 其中
   `needs_adjudication=True` 15 条)、`data/invariant_check_latest.json` (4 类违反) 三处各推各的。
2. **各自只按「变化」推**: 静默契约正确地压掉了噪音, 副作用是**存量欠账永不再被提醒** ——
   W7 昨收分母分叉 (`decide_by=2026-10-04`) 与 META 平仓卡单 P0 (`due=2026-11-28`) 都只出现过一次。
3. **逾期不可见**: 没有任何一页按逾期天数排序, 于是「哪件最贵」靠人记。

---

## 提议方案

### 方案概述

新增 `scripts/decision_gate.py` (聚合器, 纯读) + `ops/hermes/decision_gate_carrier.py`
(no_agent 载体) + Hermes job `5ba71662a71d` (`50 7 * * 2-6`)。

### 详细设计

- **输入 (三个既有源, 零新探测器)**
  1. `meta_audit.findings.json`: 取 `OPEN`/`UNVERIFIABLE`; 逾期轴**逐字沿用**
     `meta_audit_loop._due_for` (`decide_by → action_due_by → review_by`), 防两处两个逾期数;
     `owner` 含「用户」⇒ ①面, 其余 ⇒ ③面的「维护批在跟」计数。
  2. `pending_adjudications()`: 只取 `needs_adjudication=True`, 分「从未读过判据」/「重看线已到」。
  3. `invariant_check_latest.json`: `violations` + `examples`; 与①同键者标「↑见①」。
- **源新鲜度面**: 每源印 age; 产物缺失或超 96h (日环 2-6 的最长自然间隔 + 1 tick) ⇒ 显式「源不可用 / 读数作废」。
- **静默契约**: 签名 = 项集 ∪ 状态 ∪ 逾期**档位** (未到期/1-7d/8-30d/>30d) ∪ 源可用性 ∪ `RULE_VERSION`;
  无变化 ⇒ 零 stdout。档位进签名是为了让「今天刚变逾期」必然触发一次播报 (日期字段自身不随天变)。
- **不自动执行治理动作**: 每面只给「三选一」建议动作, 裁决权留人。

### 影响范围

- 服务焦点: F2 (可维护性/可裁性), 不触碰 F1 交易行为。
- 改动指标: 无交易指标; 新增每日 1 条推送 (静默契约下仅变化时)。
- 预期变化: 待办项可见性 0 → 100%; 不改变任何门/参数/仓位。

---

## 风险评估

### 最坏情况
新增一条每日推送占用注意力。缓解: 仅当待办面或逾期档位变化才出声, 实测二跑 0 行静默;
与周六「影子验收清单」互补 (那份给逐条判据读数, 本页只给排序与计数)。

### 失效模式
| # | 失效 | 处置 |
| --- | --- | --- |
| 1 | 源产物停更 ⇒ 该面失明 | ④新鲜度面显式标注, 不静默 |
| 2 | 逾期轴与元环分叉 | `test_due_axis_matches_meta_audit` 钉死同源 |
| 3 | 签名含 mtime ⇒ 每天推同一块板 | `test_signature_ignores_mtime_but_moves_on_bucket_crossing` |
| 4 | gateway 死 ⇒ Hermes 侧静默 | 无 crontab 并行版 (与其他载体同), 试点期接受 |
| 5 | 判据口径变更未升版 ⇒ 换尺子被读成「消失 N 条」 | 改判据必须升 `RULE_VERSION` (进签名) |

---

## 验证记录 (2026-11-30 实弹)

- 首跑: 全量输出, 2 件待你拍板 / 15 件影子待裁 / 4 项不变量红 / 源新鲜度 49.8h·39.2h·50.7h 全 ✅。
- 二跑: rc=0 且 **0 行输出** (`logs/decision_gate.log` 取证头 `rc=0 dur=1.7s lines=0`)。
- 契约测试 10 例绿 (`tests/test_decision_gate.py`): 逾期轴同源 / 档位边界 / 缺失与过期源可见 /
  用户与维护批分列并排序 / 签名幂等 / mtime 不敏感 / 跨档敏感 / RULE_VERSION 敏感 /
  禁区扫描 (无 DB·下单·推送·subprocess) / state 唯一写。
- `tests/test_ops_scripts_sync.py` 双向 sha256 绿; `tests/test_control_loop_ledger.py` 中
  **本环相关用例全绿**, 唯一红项为他人批次的 `da_event_inject_report.py` / `us_adr_context_collector.py`
  未入账 (非本批引入, 见 9dac65aee / e43a97857 的 cron +N 行)。

## 回滚

删 Hermes job `5ba71662a71d` + 删 `ops/hermes/decision_gate_carrier.py` 与 `/root/.hermes/scripts/` 副本
+ 删本行台账 + 本 RFC。`scripts/decision_gate.py` 无副作用, 可留作手工查询
(`PYTHONPATH=. venv/bin/python scripts/decision_gate.py --dry`)。