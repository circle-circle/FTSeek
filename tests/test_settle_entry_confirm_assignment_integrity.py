# -*- coding: utf-8 -*-
"""P0-3 结算器 assignment 完整性契约 (DEB-20261128 §14.5/§14.6, RFC-158 §10.2)。

根因: gate 跨线程 stale-snapshot 孤儿重建竞态对同一 (inst_id,arm) 写重复/冲突终态行
(实测 cohort 200 行 / 193 唯一键 / 7 重复键全 treatment; inst5638 CONFIRMED+ABANDONED
冲突但 trade1902 +41.34 真实)。RFC-158 §10.2 预注册口径 = resolved **assignment**,
非 jsonl 行数 ⇒ 结算器必须:
  1. 按 (inst_id,arm) 折叠唯一 assignment (缺 inst_id 回落 decision_id, 皆缺按行);
  2. 实际已平 PLAYBOOK_SIM 成交 = ground truth 优先 (即使终态行含 ABANDONED);
  3. 无成交 + 全 ABANDONED (treatment) ⇒ abandoned 净 0;
  4. 无成交 + 终态冲突 ⇒ unresolved + 哨兵 (不补 0, 不入 resolved 分母);
  5. 同键多 decision_id / 多成交命中 ⇒ identity 冲突哨兵 + unresolved (防御);
  6. assignment_integrity 块逐臂披露, total = 分臂和;
  7. main 的 tail_joined 取全部 tail_rows 的 decision_id (含 ABANDONED 行);
  8. §15: open trade 存在但未平 ⇒ unresolved（不得先记弃单净 0）；
  9. §15: still_triggers 非 bool（None/缺键/字符串/0/1）⇒ invalid + unresolved。
本文件只修计量实现的契约, 不改 RFC-158 判据阈值文本。
"""
import datetime
import json
import sqlite3

import pytest

from scripts import settle_entry_confirm_forward as st


def _row(inst, arm, still, did, date="2026-11-10", status="ok"):
    return {"inst_id": inst, "arm": arm, "still_triggers": still,
            "decision_id": did, "date": date, "status": status}


def _integrity(report, arm):
    return report["assignment_integrity"][arm]


# ── ① 重复 CONFIRMED 有成交: 计一次, net/SL 不翻倍 ─────────────────────────────
def test_duplicate_confirmed_with_trade_counts_once():
    rows = [_row(5539, "treatment", True, "d-1"), _row(5539, "treatment", True, "d-1")]
    joined = {"d-1": {"net": -100.0, "exit_reason": "SL_INITIAL"}}
    report = st.tail_objective(rows, joined)
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 1
    assert arm["closed_trade_n"] == 1
    assert arm["net_sum"] == -100.0          # 逐行计会翻成 -200
    assert arm["sl_initial_n"] == 1          # 逐行计会翻成 2
    ig = _integrity(report, "treatment")
    assert ig["duplicate_assignment_n"] == 1
    assert ig["duplicate_extra_rows_n"] == 1
    assert ig["terminal_conflict_n"] == 0


# ── ② 重复 ABANDONED 无成交: 计一次, 净 0 ─────────────────────────────────────
def test_duplicate_abandoned_without_trade_counts_once_zero():
    rows = [_row(5539, "treatment", False, "d-1"), _row(5539, "treatment", False, "d-1")]
    report = st.tail_objective(rows, {})
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 1
    assert arm["abandoned_n"] == 1
    assert arm["closed_trade_n"] == 0
    assert arm["net_sum"] == 0.0
    ig = _integrity(report, "treatment")
    assert ig["duplicate_assignment_n"] == 1
    assert ig["duplicate_extra_rows_n"] == 1


# ── ③ 终态冲突但有成交 ⇒ closed_trade ground truth (inst5638 真实案例) ──────────
def test_terminal_conflict_with_trade_resolves_to_closed_trade():
    rows = [_row(5638, "treatment", True, "d-1"), _row(5638, "treatment", False, "d-1")]
    joined = {"d-1": {"net": 41.34, "exit_reason": "SL_TRAIL_LOCK"}}
    report = st.tail_objective(rows, joined)
    arm = report["arms"]["treatment"]
    assert arm["resolved_n"] == 1
    assert arm["closed_trade_n"] == 1
    assert arm["abandoned_n"] == 0           # 不得把冲突弃单错记净 0
    assert arm["net_sum"] == 41.34
    ig = _integrity(report, "treatment")
    assert ig["terminal_conflict_n"] == 1
    assert ig["terminal_conflict_resolved_by_trade_n"] == 1
    assert ig["terminal_conflict_unresolved_n"] == 0


# ── ④ 终态冲突无成交 ⇒ unresolved: 不补 0, 不入 resolved 分母 ──────────────────
def test_terminal_conflict_without_trade_is_unresolved_never_zero():
    rows = [_row(5638, "treatment", True, "d-1"), _row(5638, "treatment", False, "d-1")]
    report = st.tail_objective(rows, {})
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert arm["closed_trade_n"] == 0
    assert arm["resolution_coverage"] == 0.0
    ig = _integrity(report, "treatment")
    assert ig["terminal_conflict_n"] == 1
    assert ig["terminal_conflict_unresolved_n"] == 1
    assert ig["terminal_conflict_resolved_by_trade_n"] == 0


# ── ⑤ 全 ABANDONED 但有成交 ⇒ closed_trade (HON trade1843 型) ──────────────────
def test_all_abandoned_with_trade_uses_ground_truth():
    rows = [_row(5547, "treatment", False, "d-1"), _row(5547, "treatment", False, "d-1")]
    joined = {"d-1": {"net": -168.27, "exit_reason": "OVERNIGHT_GAP_STOP"}}
    report = st.tail_objective(rows, joined)
    arm = report["arms"]["treatment"]
    assert arm["resolved_n"] == 1
    assert arm["closed_trade_n"] == 1
    assert arm["abandoned_n"] == 0
    assert arm["net_sum"] == -168.27
    ig = _integrity(report, "treatment")
    assert ig["terminal_conflict_n"] == 0    # 全 False 无冲突, 只是重复
    assert ig["duplicate_assignment_n"] == 1


# ── ⑥ 同键多 decision_id ⇒ identity 冲突哨兵 + unresolved (防御, 实测 0) ────────
def test_same_key_multiple_decision_ids_is_identity_conflict():
    rows = [_row(9001, "treatment", True, "d-1"), _row(9001, "treatment", True, "d-2")]
    joined = {"d-1": {"net": 10.0, "exit_reason": "TP"}}
    report = st.tail_objective(rows, joined)
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert _integrity(report, "treatment")["identity_conflict_n"] == 1


# ── ⑦ 缺 inst_id 回落 decision_id: 唯一 did 不折叠 / 同 did 折叠 ────────────────
def test_missing_inst_id_falls_back_to_decision_id():
    # 旧 fixture 形态: 无 inst_id, 每行唯一 did ⇒ 逐行语义不变 (既有 5 tail 测试的基础)
    rows = [{"arm": "treatment", "status": "ok", "date": "2026-11-10",
             "decision_id": f"d-{i}", "still_triggers": False} for i in range(3)]
    report = st.tail_objective(rows, {})
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 3
    assert arm["abandoned_n"] == 3
    assert _integrity(report, "treatment")["duplicate_assignment_n"] == 0
    # 同 did 重复行 (无 inst_id) ⇒ 仍按 did 折叠
    dup = [dict(rows[0]), dict(rows[0])]
    report2 = st.tail_objective(dup, {})
    assert report2["arms"]["treatment"]["assigned_n"] == 1
    assert report2["arms"]["treatment"]["abandoned_n"] == 1
    assert _integrity(report2, "treatment")["duplicate_extra_rows_n"] == 1


# ── ⑧ 缺 inst_id 且缺 decision_id ⇒ 按行, 不折叠 ───────────────────────────────
def test_missing_both_ids_keeps_per_row_semantics():
    rows = [{"arm": "treatment", "status": "ok", "date": "2026-11-10",
             "still_triggers": False} for _ in range(2)]
    report = st.tail_objective(rows, {})
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 2
    assert arm["abandoned_n"] == 2
    assert _integrity(report, "treatment")["duplicate_assignment_n"] == 0


# ── ⑨ holdout 永不 abandoned-resolved ─────────────────────────────────────────
def test_holdout_never_resolves_as_abandoned():
    rows = [_row(7001, "holdout", False, "h-1"),      # 无成交 ⇒ unresolved, 不补 0
            _row(7002, "holdout", True, "h-2")]
    joined = {"h-2": {"net": 1.0, "exit_reason": "TP"}}
    report = st.tail_objective(rows, joined)
    arm = report["arms"]["holdout"]
    assert arm["assigned_n"] == 2
    assert arm["resolved_n"] == 1
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert arm["closed_trade_n"] == 1


# ── ⑩ holdout 终态冲突无成交 ⇒ unresolved + 哨兵 ───────────────────────────────
def test_holdout_terminal_conflict_without_trade_is_unresolved():
    rows = [_row(7001, "holdout", True, "h-1"), _row(7001, "holdout", False, "h-1")]
    report = st.tail_objective(rows, {})
    arm = report["arms"]["holdout"]
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    ig = _integrity(report, "holdout")
    assert ig["terminal_conflict_n"] == 1
    assert ig["terminal_conflict_unresolved_n"] == 1


# ── ⑪ 配对日用去重 assignment: 重复 SL 不得稀释 treatment 亏损负担 ──────────────
def test_paired_day_uses_deduped_assignments():
    # treatment 日 D: instA 重复 CONFIRMED SL -100 (2 行) + instB ABANDONED 净 0 (1 行)
    # holdout 日 D: -100 SL (1 行)
    # 去重: t 负担 = 100/2 = 50 ⇒ daily SL reduction = 100-50 = 50
    # 逐行 (变异): t 负担 = 200/3 ≈ 66.67 ⇒ reduction ≈ 33.33 (假改善)
    rows = [_row(8001, "treatment", True, "tA"), _row(8001, "treatment", True, "tA"),
            _row(8002, "treatment", False, "tB"),
            _row(8003, "holdout", True, "hH")]
    joined = {"tA": {"net": -100.0, "exit_reason": "SL_INITIAL"},
              "hH": {"net": -100.0, "exit_reason": "SL_INITIAL"}}
    report = st.tail_objective(rows, joined)
    assert report["arms"]["treatment"]["resolved_n"] == 2
    assert report["arms"]["treatment"]["sl_initial_loss_per_resolved_assignment"] == 50.0
    daily = report["daily_paired"]
    assert daily["sl_initial_loss_burden_reduction"]["n_days"] == 1
    assert daily["sl_initial_loss_burden_reduction"]["mean"] == 50.0
    assert daily["total_net_per_assignment_delta"]["mean"] == 50.0


# ── ⑫ integrity total = 分臂和 ────────────────────────────────────────────────
def test_integrity_total_equals_sum_of_arms():
    rows = [_row(8001, "treatment", True, "tA"), _row(8001, "treatment", True, "tA"),
            _row(8003, "holdout", True, "hH"), _row(8003, "holdout", False, "hH")]
    joined = {"tA": {"net": -100.0, "exit_reason": "SL_INITIAL"}}
    report = st.tail_objective(rows, joined)
    ig = report["assignment_integrity"]
    for key in ig["treatment"]:
        assert ig["total"][key] == ig["treatment"][key] + ig["holdout"][key]
    # holdout 冲突组同为 2 行同键 ⇒ 也计 duplicate; total = treatment 1 + holdout 1
    assert ig["total"]["duplicate_assignment_n"] == 2
    assert ig["total"]["terminal_conflict_n"] == 1
    assert ig["total"]["terminal_conflict_unresolved_n"] == 1
    assert "DEB-20261128" in ig["rule"]


# ── ⑬ 空 cohort: integrity 全 0, verdict TOO_EARLY ─────────────────────────────
def test_empty_cohort_integrity_all_zero_and_too_early():
    report = st.tail_objective([], {})
    assert report["verdict"] == "TOO_EARLY"
    ig = report["assignment_integrity"]
    for arm in ("treatment", "holdout", "total"):
        assert all(v == 0 for v in ig[arm].values())
    assert report["arms"]["treatment"]["assigned_n"] == 0
    assert report["arms"]["treatment"]["resolution_coverage"] is None


# ── ⑭ main  spy: tail_joined 取全部 did (含 ABANDONED 行) ───────────────────────
def test_main_tail_joined_includes_abandoned_decision_ids(tmp_path, monkeypatch):
    # instA: 全 ABANDONED 重复行但 gate 竞态有成交 (HON trade1843 型) ⇒ 必须按 ground truth 对账
    rows = [_row(5547, "treatment", False, "ab-1"), _row(5547, "treatment", False, "ab-1"),
            _row(5539, "treatment", True, "cf-1"),
            _row(7001, "holdout", True, "h-1")]
    joined = {"ab-1": {"net": -168.27, "exit_reason": "OVERNIGHT_GAP_STOP"},
              "cf-1": {"net": 10.0, "exit_reason": "TP"},
              "h-1": {"net": 1.0, "exit_reason": "TP"}}
    for row in rows:
        row.update({"schema": st.SCHEMA_V2, "type": "entry_confirm", "symbol": "US.TAIL",
                    "direction": "LONG", "opp_cost_pct": 0.1})
    fwd = tmp_path / "forward.jsonl"
    fwd.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = tmp_path / "latest.json"
    monkeypatch.setattr(st, "FWD", fwd)
    monkeypatch.setattr(st, "OUT", out)
    monkeypatch.setattr(st, "load_sim_pnl", lambda _: [])
    monkeypatch.setattr(st, "load_fills", lambda _: {})
    monkeypatch.setattr(st, "load_experiment_arm_decision_ids", lambda _arm: set())
    calls = []

    def _spy(ids):
        ids = list(ids)
        calls.append(ids)
        return {d: joined[d] for d in ids if d in joined}

    monkeypatch.setattr(st, "load_trade_by_decision", _spy)
    monkeypatch.setattr(st, "load_trade_existence_by_decision",
                        lambda ids: set(joined).intersection(map(str, ids)))
    monkeypatch.setattr(st, "load_terminal_no_trade_proofs", lambda *a, **k: {})
    assert st.main() == 0
    # rfc153_progress 另有一次调用 (本 fixture 无 FADE_SHORT ⇒ 空列表);
    # 钉死: 含 confirmed did 的那次 tail 调用必须同时含 abandoned did。
    tail_calls = [ids for ids in calls if "cf-1" in ids]
    assert len(tail_calls) == 1
    assert "ab-1" in tail_calls[0]
    assert "h-1" in tail_calls[0]
    report = json.loads(out.read_text(encoding="utf-8"))
    tail = report["current_cohort"]["tail_objective"]
    arm = tail["arms"]["treatment"]
    assert arm["assigned_n"] == 2            # 3 行 treatment 折叠为 2 assignment
    assert arm["closed_trade_n"] == 2        # 全弃单有成交也按 ground truth 计
    assert arm["abandoned_n"] == 0
    assert arm["net_sum"] == pytest.approx(-158.27)
    assert tail["assignment_integrity"]["treatment"]["duplicate_assignment_n"] == 1


# ── ⑮ resolution_contract 钉死 dedup + ground-truth 口径 ───────────────────────
def test_resolution_contract_pins_dedup_and_ground_truth():
    report = st.tail_objective([], {})
    contract = report["resolution_contract"]
    assert "resolved assignment (not jsonl rows)" in contract
    assert "dedup by (inst_id,arm)" in contract
    assert "ground-truth priority" in contract
    assert "never zero" in contract


# ── ⑯ assigned_n = 唯一键数 (非行数); status!=ok 不进人群 ───────────────────────
def test_assigned_n_counts_unique_keys_not_rows():
    rows = [_row(8001, "treatment", False, "tA")] * 3          # 同键 3 行 ⇒ 1 assignment
    rows = [dict(r) for r in rows]
    rows.append(_row(8002, "treatment", False, "tB"))          # 第二键
    rows.append(_row(8001, "treatment", False, "tA", status="error"))  # 非 ok 不进人群
    rows += [_row(8003, "holdout", True, "hH"), _row(8003, "holdout", True, "hH")]
    joined = {"hH": {"net": 1.0, "exit_reason": "TP"}}
    report = st.tail_objective(rows, joined)
    assert report["arms"]["treatment"]["assigned_n"] == 2
    assert report["arms"]["holdout"]["assigned_n"] == 1
    assert report["arms"]["treatment"]["abandoned_n"] == 2
    assert _integrity(report, "treatment")["duplicate_extra_rows_n"] == 2


# ── ⑰ 全 ABANDONED + open trade ⇒ unresolved，不得先记实际净 0 ─────────────────
def test_all_abandoned_with_open_trade_is_unresolved():
    rows = [_row(9001, "treatment", False, "d-open"),
            _row(9001, "treatment", False, "d-open")]
    report = st.tail_objective(rows, {}, {"d-open"})
    arm = report["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert arm["net_sum"] == 0.0
    ig = _integrity(report, "treatment")
    assert ig["open_trade_unresolved_n"] == 1
    assert ig["terminal_state_invalid_n"] == 0


# ── ⑱ 终态冲突 + open trade ⇒ unresolved，同时保留两类哨兵 ─────────────────────
def test_terminal_conflict_with_open_trade_is_unresolved():
    rows = [_row(9002, "treatment", True, "d-open"),
            _row(9002, "treatment", False, "d-open")]
    report = st.tail_objective(rows, {}, {"d-open"})
    arm = report["arms"]["treatment"]
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    ig = _integrity(report, "treatment")
    assert ig["open_trade_unresolved_n"] == 1
    assert ig["terminal_conflict_n"] == 1
    assert ig["terminal_conflict_unresolved_n"] == 1


# ── ⑲ holdout + open trade 同样 unresolved ────────────────────────────────────
def test_holdout_with_open_trade_is_unresolved():
    report = st.tail_objective(
        [_row(9003, "holdout", True, "h-open")], {}, {"h-open"})
    arm = report["arms"]["holdout"]
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert _integrity(report, "holdout")["open_trade_unresolved_n"] == 1


# ── ⑳ closed trade 与 existence 同时存在时，已平净额仍优先 ─────────────────────
def test_closed_trade_takes_priority_over_open_existence_marker():
    joined = {"d-1": {"net": -25.0, "exit_reason": "SL_INITIAL"}}
    report = st.tail_objective(
        [_row(9004, "treatment", False, "d-1")], joined, {"d-1"})
    arm = report["arms"]["treatment"]
    assert arm["resolved_n"] == 1
    assert arm["closed_trade_n"] == 1
    assert arm["net_sum"] == -25.0
    assert _integrity(report, "treatment")["open_trade_unresolved_n"] == 0


# ── ㉑ 非 bool still_triggers 一律 invalid + unresolved，不归零 ─────────────────
@pytest.mark.parametrize("bad", [None, "false", "true", 0, 1, []])
def test_non_bool_terminal_state_is_invalid_unresolved(bad):
    report = st.tail_objective([_row(9005, "treatment", bad, "d-bad")], {})
    arm = report["arms"]["treatment"]
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert arm["net_sum"] == 0.0
    assert _integrity(report, "treatment")["terminal_state_invalid_n"] == 1


def test_missing_terminal_state_is_invalid_unresolved():
    row = _row(9006, "treatment", False, "d-missing")
    del row["still_triggers"]
    report = st.tail_objective([row], {})
    assert report["arms"]["treatment"]["resolved_n"] == 0
    assert report["arms"]["treatment"]["abandoned_n"] == 0
    assert _integrity(report, "treatment")["terminal_state_invalid_n"] == 1


# ── ㉒ main 同时接 closed PnL 与 open existence，且 open 不进 resolved ──────────
def test_main_tail_uses_open_trade_existence(tmp_path, monkeypatch):
    rows = [_row(9007, "treatment", False, "open-1")]
    for row in rows:
        row.update({"schema": st.SCHEMA_V2, "type": "entry_confirm", "symbol": "US.TAIL",
                    "direction": "LONG", "opp_cost_pct": 0.1})
    fwd = tmp_path / "forward.jsonl"
    fwd.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = tmp_path / "latest.json"
    monkeypatch.setattr(st, "FWD", fwd)
    monkeypatch.setattr(st, "OUT", out)
    monkeypatch.setattr(st, "load_sim_pnl", lambda _: [])
    monkeypatch.setattr(st, "load_fills", lambda _: {})
    monkeypatch.setattr(st, "load_experiment_arm_decision_ids", lambda _arm: set())
    monkeypatch.setattr(st, "load_trade_by_decision", lambda ids: {})
    existence_calls = []

    def _existence(ids):
        existence_calls.append(list(ids))
        return {"open-1"}

    monkeypatch.setattr(st, "load_trade_existence_by_decision", _existence)
    monkeypatch.setattr(st, "load_terminal_no_trade_proofs", lambda *a, **k: {})
    assert st.main() == 0
    assert existence_calls == [["open-1"]]
    tail = json.loads(out.read_text(encoding="utf-8"))["current_cohort"]["tail_objective"]
    arm = tail["arms"]["treatment"]
    assert arm["assigned_n"] == 1
    assert arm["resolved_n"] == 0
    assert arm["unresolved_n"] == 1
    assert arm["abandoned_n"] == 0
    assert tail["assignment_integrity"]["treatment"]["open_trade_unresolved_n"] == 1
    assert "open trade" in tail["resolution_contract"]


# ══════════════════════════════════════════════════════════════
# RFC-158 §12 终态未成交证据化记 0 (T1 / T2a; 2026-12-23)
# ══════════════════════════════════════════════════════════════
def _proof_inst(inst_id, did, date="2026-11-10", **over):
    row = {
        "id": inst_id, "date": date, "symbol": "US.TEST", "decision_id": did,
        "execution_state": "PENDING", "execution_attempt": 0, "executed": 0,
        "broker_order_id": None, "broker_env": None, "broker_order_status": None,
        "metadata_json": "{}", "outcome": "missed",
        "execution_price": None, "execution_time": None,
        "exit_price": None, "exit_time": None, "exit_reason": None,
    }
    row.update(over)
    return row


def _make_proof_db(tmp_path, instructions, trades=(), outbox=(), telemetry=()):
    db = tmp_path / "proof.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE playbook_instructions ("
        "id INTEGER, date TEXT, symbol TEXT, decision_id TEXT, execution_state TEXT, "
        "execution_attempt INTEGER, executed INTEGER, broker_order_id TEXT, "
        "broker_env TEXT, broker_order_status TEXT, metadata_json TEXT, outcome TEXT, "
        "execution_price REAL, execution_time TEXT, exit_price REAL, exit_time TEXT, "
        "exit_reason TEXT)")
    con.execute("CREATE TABLE trade_records (decision_id TEXT, source_type TEXT)")
    con.execute("CREATE TABLE entry_booking_outbox (instruction_id INTEGER, state TEXT)")
    cols = ("id", "date", "symbol", "decision_id", "execution_state", "execution_attempt",
            "executed", "broker_order_id", "broker_env", "broker_order_status",
            "metadata_json", "outcome", "execution_price", "execution_time",
            "exit_price", "exit_time", "exit_reason")
    for inst in instructions:
        con.execute(
            f"INSERT INTO playbook_instructions ({','.join(cols)}) "
            f"VALUES ({','.join('?' for _ in cols)})",
            [inst.get(c) for c in cols])
    for trade in trades:
        if isinstance(trade, tuple):
            con.execute("INSERT INTO trade_records VALUES (?, ?)", trade)
        else:
            con.execute("INSERT INTO trade_records VALUES (?, 'PLAYBOOK_SIM')", (trade,))
    for iid in outbox:
        con.execute("INSERT INTO entry_booking_outbox VALUES (?, 'BOOKED')", (iid,))
    con.commit()
    con.close()
    tel = tmp_path / "telemetry.jsonl"
    tel.write_text("\n".join(json.dumps(r) for r in telemetry) + ("\n" if telemetry else ""),
                   encoding="utf-8")
    return db, tel


def _load_proofs(monkeypatch, db, tel, rows, as_of="2026-11-12"):
    monkeypatch.setattr(st, "DB", db)
    return st.load_terminal_no_trade_proofs(
        rows, closed_ids=set(), existing_ids=set(), as_of_et_date=as_of,
        telemetry_path=tel)


def test_load_terminal_no_trade_proofs_only_t1_and_t2a(tmp_path, monkeypatch):
    t1_meta = json.dumps({"entry_fill": {"observed_qty": 0, "dealt_qty": None}})
    insts = [
        _proof_inst(1, "d-t1", execution_attempt=2, broker_env="sim",
                    broker_order_id="", broker_order_status="DEFINITIVE_REJECT",
                    metadata_json=t1_meta),
        _proof_inst(2, "d-t2a"),
        _proof_inst(3, "d-t2b-no-after-cutoff"),
        _proof_inst(4, "d-t2c-late-after-cutoff"),
        _proof_inst(5, "d-label-only", execution_attempt=1,
                    metadata_json=json.dumps({"terminal_block_reason": "vol_gate_block"})),
    ]
    telemetry = [
        {"inst_id": 2, "date": "2026-11-10", "reason": "after_cutoff",
         "ts": "2026-11-10T15:58:00-05:00"},
        {"inst_id": 4, "date": "2026-11-10", "reason": "after_cutoff",
         "ts": "2026-11-10T15:58:00-05:00"},
        {"inst_id": 4, "date": "2026-11-10", "reason": "after_cutoff",
         "ts": "2026-11-10T23:58:00-05:00"},
    ]
    db, tel = _make_proof_db(tmp_path, insts, telemetry=telemetry)
    rows = [_row(i, "treatment", True, did) for i, did in [
        (1, "d-t1"), (2, "d-t2a"), (3, "d-t2b-no-after-cutoff"),
        (4, "d-t2c-late-after-cutoff"), (5, "d-label-only")]]
    proofs = _load_proofs(monkeypatch, db, tel, rows)
    assert set(proofs) == {"d-t1", "d-t2a"}
    assert proofs["d-t1"]["tier"] == "T1"
    assert proofs["d-t2a"]["tier"] == "T2a"
    assert "d-t2b-no-after-cutoff" not in proofs
    assert "d-t2c-late-after-cutoff" not in proofs
    assert "d-label-only" not in proofs


@pytest.mark.parametrize("over", [
    {"outcome": "win"},
    {"outcome": "loss"},
    {"outcome": "holding"},
    {"execution_price": 100.0},
    {"execution_time": "2026-11-10T10:00:00-05:00"},
    {"exit_price": 101.0},
    {"exit_reason": "TP"},
    {"execution_state": "UNKNOWN"},
    {"execution_state": "SUBMITTED"},
    {"execution_state": "FILLED_UNBOOKED"},
    {"executed": 1},
    {"execution_attempt": 1},                       # >0 但无 T1 券商终态
    {"execution_attempt": 1, "broker_order_status": "ACCEPTED"},
    {"execution_attempt": 1, "broker_order_status": "TIMEOUT",
     "metadata_json": json.dumps({"entry_fill": {"observed_qty": 0}})},
    {"execution_attempt": 1, "broker_order_id": "123",
     "broker_order_status": "DEFINITIVE_REJECT",
     "metadata_json": json.dumps({"entry_fill": {"observed_qty": 0}})},
    {"execution_attempt": 1, "broker_order_status": "DEFINITIVE_REJECT",
     "metadata_json": json.dumps({"entry_fill": {"observed_qty": 1}})},
    {"execution_attempt": 1, "broker_order_status": "DEFINITIVE_REJECT",
     "metadata_json": json.dumps({"entry_fill": {"observed_qty": 0, "dealt_qty": 1}})},
    {"execution_attempt": 1, "broker_order_status": "DEFINITIVE_REJECT",
     "metadata_json": "{}"},
    {"execution_attempt": 0, "broker_order_status": "DEFINITIVE_REJECT",
     "metadata_json": json.dumps({"entry_fill": {"observed_qty": 0}})},
])
def test_load_terminal_no_trade_rejects_conflicts_and_incomplete_t1(tmp_path, monkeypatch, over):
    # 只有 T2a 的 env 字段要求三空; 这里同时给正常 after_cutoff 也不能绕过否决项
    inst = _proof_inst(11, "d-bad", **over)
    telemetry = [{"inst_id": 11, "date": "2026-11-10", "reason": "after_cutoff",
                  "ts": "2026-11-10T15:58:00-05:00"}]
    db, tel = _make_proof_db(tmp_path, [inst], telemetry=telemetry)
    rows = [_row(11, "treatment", True, "d-bad")]
    assert _load_proofs(monkeypatch, db, tel, rows) == {}


def test_load_terminal_no_trade_rejects_trade_and_outbox(tmp_path, monkeypatch):
    inst = _proof_inst(21, "d-trade-linked")
    db, tel = _make_proof_db(
        tmp_path, [inst], trades=[("d-trade-linked", "PLAYBOOK_REAL")],
        telemetry=[{"inst_id": 21, "date": "2026-11-10", "reason": "after_cutoff",
                    "ts": "2026-11-10T15:58:00-05:00"}])
    rows = [_row(21, "treatment", True, "d-trade-linked")]
    assert _load_proofs(monkeypatch, db, tel, rows) == {}

    inst2 = _proof_inst(22, "d-outbox")
    sub = tmp_path / "outbox"
    sub.mkdir()
    db2, tel2 = _make_proof_db(
        sub, [inst2], outbox=[22],
        telemetry=[{"inst_id": 22, "date": "2026-11-10", "reason": "after_cutoff",
                    "ts": "2026-11-10T15:58:00-05:00"}])
    rows2 = [_row(22, "treatment", True, "d-outbox")]
    assert _load_proofs(monkeypatch, db2, tel2, rows2) == {}


def test_load_terminal_no_trade_strict_et_date_boundary(tmp_path, monkeypatch):
    insts = [_proof_inst(31, "d-prev", date="2026-11-11"),
             _proof_inst(32, "d-same", date="2026-11-12"),
             _proof_inst(33, "d-next", date="2026-11-13")]
    telemetry = [{"inst_id": i, "date": d, "reason": "after_cutoff",
                  "ts": f"{d}T15:58:00-05:00"}
                 for i, d in ((31, "2026-11-11"), (32, "2026-11-12"), (33, "2026-11-13"))]
    db, tel = _make_proof_db(tmp_path, insts, telemetry=telemetry)
    rows = [_row(31, "treatment", True, "d-prev", date="2026-11-11"),
            _row(32, "treatment", True, "d-same", date="2026-11-12"),
            _row(33, "treatment", True, "d-next", date="2026-11-13")]
    proofs = _load_proofs(monkeypatch, db, tel, rows, as_of="2026-11-12")
    assert set(proofs) == {"d-prev"}


def test_after_cutoff_proof_is_bound_to_instruction_and_date(tmp_path, monkeypatch):
    insts = [_proof_inst(41, "d-normal", date="2026-11-10"),
             _proof_inst(41, "d-late", date="2026-11-11")]
    telemetry = [
        {"inst_id": 41, "date": "2026-11-10", "reason": "after_cutoff",
         "ts": "2026-11-10T15:58:00-05:00"},
        {"inst_id": 41, "date": "2026-11-11", "reason": "after_cutoff",
         "ts": "2026-11-11T23:58:00-05:00"},
    ]
    db, tel = _make_proof_db(tmp_path, insts, telemetry=telemetry)
    rows = [_row(41, "treatment", True, "d-normal", date="2026-11-10"),
            _row(41, "treatment", True, "d-late", date="2026-11-11")]
    proofs = _load_proofs(monkeypatch, db, tel, rows)
    assert set(proofs) == {"d-normal"}


def test_invalid_instruction_date_cannot_use_t1(tmp_path, monkeypatch, capsys):
    inst = _proof_inst(
        45, "d-bad-date", date="not-a-date", execution_attempt=1,
        broker_order_status="DEFINITIVE_REJECT",
        metadata_json=json.dumps({"entry_fill": {"observed_qty": 0}}))
    db, tel = _make_proof_db(tmp_path, [inst])
    rows = [_row(45, "treatment", True, "d-bad-date", date="not-a-date")]
    assert _load_proofs(monkeypatch, db, tel, rows) == {}
    assert "指令日期非法跳过" in capsys.readouterr().err


def test_terminal_no_trade_resolver_prioritizes_trades_and_never_abandoned():
    proofs = {"d-closed": {"tier": "T2a"}, "d-open": {"tier": "T2a"},
              "d-abandoned": {"tier": "T2a"}}
    rows = [_row(41, "treatment", True, "d-closed"),
            _row(42, "treatment", True, "d-open"),
            _row(43, "treatment", False, "d-abandoned")]
    report = st.tail_objective(
        rows, {"d-closed": {"net": -12.5, "exit_reason": "SL_INITIAL"}},
        {"d-open"}, terminal_no_trade=proofs)
    arm = report["arms"]["treatment"]
    assert arm["closed_trade_n"] == 1
    assert arm["abandoned_n"] == 1
    assert arm["terminal_no_trade_n"] == 0
    assert arm["resolved_n"] == 2
    assert arm["unresolved_n"] == 1
    assert _integrity(report, "treatment")["open_trade_unresolved_n"] == 1
    assert report["terminal_no_trade_evidence"]["treatment"] == {}


def test_terminal_no_trade_resolves_zero_and_tier_breakdown():
    rows = [_row(51, "treatment", True, "d-1"),
            _row(52, "treatment", True, "d-2"),
            _row(53, "holdout", True, "d-3"),
            _row(54, "holdout", True, "d-4")]
    proofs = {"d-1": {"tier": "T1"}, "d-2": {"tier": "T2a"},
              "d-3": {"tier": "T2a"}, "d-4": {"tier": "T2b"}}
    report = st.tail_objective(rows, {}, terminal_no_trade=proofs)
    t = report["arms"]["treatment"]
    h = report["arms"]["holdout"]
    assert (t["resolved_n"], t["terminal_no_trade_n"], t["net_sum"]) == (2, 2, 0.0)
    assert (h["resolved_n"], h["terminal_no_trade_n"], h["net_sum"]) == (1, 1, 0.0)
    assert report["unresolved_reasons"]["total"] == {"confirmed_no_trade": 1}
    assert report["terminal_no_trade_evidence"]["total"] == {"T1": 1, "T2a": 2}
    assert "terminal_no_trade" in report["resolution_contract"]
    assert "never zero" in report["resolution_contract"]


def test_terminal_no_trade_duplicate_conflict_and_identity():
    dup = [_row(61, "treatment", True, "d-dup"), _row(61, "treatment", True, "d-dup")]
    report = st.tail_objective(dup, {}, terminal_no_trade={"d-dup": {"tier": "T2a"}})
    arm = report["arms"]["treatment"]
    assert (arm["assigned_n"], arm["resolved_n"], arm["terminal_no_trade_n"]) == (1, 1, 1)
    assert _integrity(report, "treatment")["duplicate_assignment_n"] == 1

    conflict = [_row(62, "treatment", True, "d-c"), _row(62, "treatment", False, "d-c")]
    report2 = st.tail_objective(conflict, {}, terminal_no_trade={"d-c": {"tier": "T2a"}})
    assert report2["arms"]["treatment"]["resolved_n"] == 0
    assert report2["arms"]["treatment"]["terminal_no_trade_n"] == 0
    assert _integrity(report2, "treatment")["terminal_conflict_unresolved_n"] == 1

    identity = [_row(63, "treatment", True, "d-i1"), _row(63, "treatment", True, "d-i2")]
    report3 = st.tail_objective(
        identity, {}, terminal_no_trade={"d-i1": {"tier": "T2a"}, "d-i2": {"tier": "T2a"}})
    assert report3["arms"]["treatment"]["terminal_no_trade_n"] == 0
    assert _integrity(report3, "treatment")["identity_conflict_n"] == 1


def test_main_passes_terminal_no_trade_proofs_and_keeps_thresholds(tmp_path, monkeypatch):
    rows = []
    for inst, arm, did, day in [
            (71, "treatment", "t-1", "2026-11-10"),
            (72, "treatment", "t-2", "2026-11-12"),
            (73, "holdout", "h-1", "2026-11-10"),
            (74, "holdout", "h-2", "2026-11-12")]:
        row = _row(inst, arm, True, did, date=day)
        row.update({"schema": st.SCHEMA_V2, "type": "entry_confirm", "symbol": "US.TAIL",
                    "direction": "LONG", "opp_cost_pct": 0.1})
        rows.append(row)
    fwd = tmp_path / "forward.jsonl"
    fwd.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = tmp_path / "latest.json"
    monkeypatch.setattr(st, "FWD", fwd)
    monkeypatch.setattr(st, "OUT", out)
    monkeypatch.setattr(st, "load_sim_pnl", lambda _: [])
    monkeypatch.setattr(st, "load_fills", lambda _: {})
    monkeypatch.setattr(st, "load_experiment_arm_decision_ids", lambda _arm: set())
    monkeypatch.setattr(st, "load_trade_by_decision", lambda ids: {})
    monkeypatch.setattr(st, "load_trade_existence_by_decision", lambda ids: set())
    monkeypatch.setattr(st, "_settlement_as_of_et_date",
                        lambda: datetime.date(2026, 11, 15))
    calls = []

    def _proofs(tail_rows, **kwargs):
        calls.append({"dids": [r.get("decision_id") for r in tail_rows], **kwargs})
        return {"t-1": {"tier": "T1"}, "t-2": {"tier": "T2a"},
                "h-1": {"tier": "T2a"}, "h-2": {"tier": "T2a"}}

    monkeypatch.setattr(st, "load_terminal_no_trade_proofs", _proofs)
    assert st.main() == 0
    assert len(calls) == 1
    assert calls[0]["as_of_et_date"] == datetime.date(2026, 11, 15)
    assert calls[0]["closed_ids"] == set()
    assert calls[0]["existing_ids"] == set()
    assert set(calls[0]["dids"]) == {"t-1", "t-2", "h-1", "h-2"}
    report = json.loads(out.read_text(encoding="utf-8"))
    tail = report["current_cohort"]["tail_objective"]
    assert tail["arms"]["treatment"]["terminal_no_trade_n"] == 2
    assert tail["arms"]["holdout"]["terminal_no_trade_n"] == 2
    assert tail["arms"]["treatment"]["resolution_coverage"] == 1.0
    assert tail["arms"]["holdout"]["resolution_coverage"] == 1.0
    assert tail["terminal_no_trade_evidence"]["total"] == {"T1": 1, "T2a": 3}
    assert tail["unresolved_reasons"]["total"] == {}
    # 阈值/判据常量不得被本计量补丁改动
    assert st.RFC158_TAIL_MIN_COVERAGE == 0.95
    assert report["current_cohort"]["tail_objective"]["sample_gate"]["min_coverage"] == 0.95


def test_load_experiment_arm_decision_ids_filters_source_and_arm(tmp_path, monkeypatch):
    db = tmp_path / "arms.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE trade_records (decision_id TEXT, source_type TEXT, metadata_json TEXT)")
    con.executemany(
        "INSERT INTO trade_records VALUES (?,?,?)",
        [
            ("d0-t", "PLAYBOOK_SIM", json.dumps({"experiment_arm": "D0_FIRST_DAY_RECOVERY"})),
            ("baseline", "PLAYBOOK_SIM", "{}"),
            ("live-d0", "PLAYBOOK_LIVE", json.dumps({"experiment_arm": "D0_FIRST_DAY_RECOVERY"})),
            (None, "PLAYBOOK_SIM", json.dumps({"experiment_arm": "D0_FIRST_DAY_RECOVERY"})),
        ],
    )
    con.commit()
    con.close()
    monkeypatch.setattr(st, "DB", db)
    assert st.load_experiment_arm_decision_ids("D0_FIRST_DAY_RECOVERY") == {"d0-t"}


def test_main_excludes_d0_before_tail_evidence_and_discloses_count(tmp_path, monkeypatch):
    rows = [_row(8101, "treatment", False, "d0-1"), _row(8102, "treatment", False, "normal-1")]
    for row in rows:
        row.update({"schema": st.SCHEMA_V2, "type": "entry_confirm", "symbol": "US.TAIL",
                    "direction": "LONG", "opp_cost_pct": 0.1})
    fwd = tmp_path / "forward.jsonl"
    fwd.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = tmp_path / "latest.json"
    monkeypatch.setattr(st, "FWD", fwd)
    monkeypatch.setattr(st, "OUT", out)
    monkeypatch.setattr(st, "load_sim_pnl", lambda _: [])
    monkeypatch.setattr(st, "load_fills", lambda _: {})
    monkeypatch.setattr(st, "load_experiment_arm_decision_ids", lambda _arm: {"d0-1"})
    monkeypatch.setattr(st, "load_trade_existence_by_decision", lambda ids: set())
    monkeypatch.setattr(st, "load_terminal_no_trade_proofs", lambda *a, **k: {})
    evidence_calls = []

    def _no_d0(ids):
        ids = list(ids)
        evidence_calls.append(ids)
        assert "d0-1" not in ids
        return {d: {"net": 0.0, "exit_reason": "TP"} for d in ids}

    monkeypatch.setattr(st, "load_trade_by_decision", _no_d0)
    assert st.main() == 0
    assert ["normal-1"] in evidence_calls
    tail = json.loads(out.read_text(encoding="utf-8"))["current_cohort"]["tail_objective"]
    assert tail["arms"]["treatment"]["assigned_n"] == 1
    assert tail["excluded_experiment_assignments"] == {"D0_FIRST_DAY_RECOVERY": 1}
