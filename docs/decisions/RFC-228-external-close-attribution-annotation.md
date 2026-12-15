# RFC-228 · 外部对账竞态的出场机制标注（纯增量，不改 exit_reason）

## 状态

- [ ] 草稿
- [ ] 待用户批准激活
- [x] **已批准并激活（2026-12-15 11:30:37 CST，MainPID 984076）**
- [x] 已验证（W1/W3/W4/W5 通过；W2 窗口内未触发，见 §8）
- [ ] 已关闭（W2 待下一次真实竞态出现时复核）

## 一句话

RFC-227 修的是「卡单能收口」。本批补它留下的**记录质量**问题：把引擎真实出场机制
写进 `metadata_json`，**不改 `exit_reason`**。纯增量，无任何既有消费方受影响。

## 1. 问题

`position_sync.upsert_external_close_trade_record`（`app/core/position_sync.py:581-590`）
把 `exit_reason` 写死成 `external_close`，而真实机制在 intent 的 `decision.reason` 里。
12-14 的两笔实证：

| trade | 记录原因 | 真实机制证据 |
|---|---|---|
| 2032 US.MSFT | `external_close` | `breakeven_triggered=true`，`_effective_sl_at_exit=438.9011` vs 实出 438.91 ⇒ 保本 |
| 2035 US.ARM | `external_close` | `_effective_sl_at_exit=160.0807` vs 实出 160.175 ⇒ 保本/锁利 |

⇒ 按 `exit_reason` 分桶的结算器把这两笔归进了一个**不是出场机制**的桶。

## 2. 为什么不直接改写 `exit_reason`（本方案的取舍）

改写会让记录「更正确」，但下列消费方按 `exit_reason='external_close'` 圈人群，
改写会**静默改变已裁决 cohort 的组成**：

- `app/playbook/pipeline.py` 的 `OPEN_SIM_SQL`（`:2645`）
- `scripts/playbook_event_risk_shadow.py:187`（在册影子的输入人群）
- `scripts/reconcile_extended_hours_exits.py:131`
- `app/web_dashboard/routes/chain.py:395`（展示映射）
- `scripts/deb20260923_rth_independent_replay.py:241`（排除项）

**结论：出场机制与落账路径本是两个维度，不应挤在同一列。**
本批把机制另记 metadata，由结算方显式选用；列保持原值 ⇒ 所有既有查询人群不变。

## 3. 改动

`_annotate_external_close_race(conn, owner, *, intent_id, reason, marked_at)`，
只在 RFC-227 的身份核验通过后被调用：

```jsonc
metadata_json += {
  "exit_intent_id": "<intent>",            // 供 close_flow 幂等重放 + repair_compensation 定位
  "external_close_race": {
    "booking_path": "position_sync.external_close",
    "engine_exit_reason": "<decision.reason>",   // 引擎真实出场机制
    "ack_marked_at": "<ISO>"
  }
}
```

- **不改** `exit_reason / exit_price / exit_time / realized_pnl / quantity / fees_est / pnl_net`。
- `pnl_net` 继续为空：该路径「外部没有完整费用证据，不伪造」的设计保留。
- 幂等：`metadata.exit_intent_id` 已等于本 intent ⇒ 不再写。
- fail-closed：`metadata_json` 不可解析 ⇒ 不写。

## 4. 预注册验证判据（激活前写死）

- [ ] **W1 无副作用**：重启后 1 个交易日内，`trade_records` 中
      `exit_reason='external_close'` 的行数**不因本批而减少**（本批不改该列）。
- [ ] **W2 标注生效**：若窗口内发生新的外部对账竞态，其 `metadata_json` 必含
      `external_close_race.engine_exit_reason`，且与 intent 的 `decision.reason` 一致；
      若窗口内无竞态，则记「未触发」，不得当作 FAIL。
- [ ] **W3 幂等**：同一 intent 重复 ACK 不重复写、不叠加键。
- [ ] **W4 零回归**：启动冒烟 8/8；`tests/playbook/` 失败清单与激活前差集为空。
- [ ] **W5 不影响收口**：`exit_intents` 非 BOOKED 计数保持 0。

## 5. 不在本批

- 历史两行（2032/2035）的**回填**：属数据修复，须六面审计另批，不随本批执行。
- `pnl_net` 空值的读侧 fallback（报表用 `COALESCE(pnl_net, realized_pnl)`）：
  属分析口径约定，不改库。
- Option C（position_sync 短窗让位给 pipeline 落账，可带完整费用）：
  需在 `upsert_external_close_trade_record` 引入跨库时序让位，风险高于本批，暂不做。

## 6. 测试

`tests/test_exit_external_close_ack.py` 新增 5 用例（合计 **21/21 通过**）：
增量标注且价格/数量/单号不动、既有 metadata 键保留、幂等、坏 metadata 拒绝、行缺失拒绝；
另有控制流用例验证 ACK 路径确实写入真实机制。

## 7. 回滚

`git checkout -- app/playbook/pipeline.py`（会同时回滚 RFC-227，故若只需回滚本批，
按 hunk 摘除 `_annotate_external_close_race` 及其调用）+ 重启 + 冒烟。
本批只写 metadata 新增键，无状态机变更。

## 8. 激活与验证实录（2026-12-15 11:30 CST）

**前置核对**：在途出场非 BOOKED = 0；`app/` 仅本批改动；在持仅 META LONG 2 股；
基线 `exit_reason='external_close'` **7 行**、含 `external_close_race` 标注 **0 行**。

**激活**：11:30:37 CST `systemctl restart ftseek-us` ⇒ MainPID 984076，NRestarts=0；
冒烟 **8/8 全绿**。

| 判据 | 结果 |
|---|---|
| W1 无副作用 | **PASS** — `external_close` 行数仍 **7**（本批不改该列，未被减少） |
| W2 标注生效 | **窗口内未触发**（盘后无新外部平仓竞态，已标注行数 0）。按预注册记「未触发」，**不算 FAIL**；待下一次真实竞态出现时复核 `engine_exit_reason` 与 intent 的 `decision.reason` 一致性 |
| W3 幂等 | **PASS** — 单测覆盖重复 ACK 不重复写、不叠加键 |
| W4 零回归 | **PASS（零新增失败）** — `tests/playbook/` + 新测试文件：**40 failed / 1735 passed**；
  与激活前基线（45F/1709P）做失败清单 diff：**无任何新增失败**。
  另有 5 个原失败用例转绿（`test_entry_data_bounded_fetch.py` 的入场取数超时/迟到系列），
  与本批改动（出场 ACK 路径）无因果关系，判为**时序/环境敏感**，不据此刻意记功 |
| W5 不影响收口 | **PASS** — `exit_intents` 非 BOOKED 保持 **0** |

重启后 `ERROR/CRITICAL` 新增 **0 条**；VIX/FRED 的读超时为既有瞬态（有兜底，VIX 18.56 正常读回）。

**未做**：历史两行（2032/2035）未回填（数据修复须六面审计另批）；无 git commit/push；
`handoff.md` 未触碰。

**最后更新：2026-12-15（激活后）。**

## §9 行数棘轮整改注（2026-12-15 晚）

本批 `_annotate_external_close_race` 与 RFC-227 的 `_exit_already_booked_elsewhere`
原直接加进 `pipeline.py`，致行数棘轮红（3771>3700，DEB-20261008 §9.5）。
已逐字迁移至 `app/playbook/pipeline_parts/exit_external_close.py`，`pipeline.py` re-export，
**3698≤3700**；迁移前后 A/B 失败清单逐字相同（40F/1735P）、35P、
重启冒烟 8/8（MainPID **1024613**，19:58:04 CST）。详见 RFC-227 §12。
W2「窗口内未触发」不因迁移改变，仍待下一次真实竞态复核。

**最后更新：2026-12-15（棘轮整改后）。**
