"""B1 论点失效退出前瞻攒样结算器契约 (DEB-20261205-thesis-invalidation, 用户 12-08「同意」).

锁死:
  - 预注册常量冻结 (FORWARD_START/滑点/parity/样本门/判据文本);
  - era 分段: FORWARD_START 前的仓不入判据 cohort (12-05 历史配对不混算);
  - 缺费不填零: pnl_net 缺行剔出单列;
  - known_at = RECONSTRUCTED_BAR_END_PLUS_1M，非实际到达证据;
  - B=SL/实际退出/FAILED_RECLAIM可用下一完整分钟真实open先到者，+3bps不利滑点;
  - parity > $0.02 优先 FIDELITY_FAIL；死组小样本 KEEP_SAMPLING，设计不完整禁止PASS;
  - 覆盖审计只读分类 (MAIN/NO_BAR/追价/其它)。
全部夹具走临时 SQLite + 临时 bar 文件, 不触生产数据。
"""
from __future__ import annotations

import json
import sqlite3

import pytest

import scripts.settle_thesis_invalidation_forward as sf
from app.execution.fee_model import estimate_round_trip

DAY = "2026-12-09"  # >= FORWARD_START
SYM = "US.TEST"


def _mk_bars(tmp_path, overrides=None):
    """09:31–10:30 分钟末标签 1m bar; 默认平盘 100.2 (WAIT), overrides 按分钟覆盖."""
    overrides = overrides or {}
    bars = []
    for minute in range(9 * 60 + 31, 10 * 60 + 31):
        hh, mm = divmod(minute, 60)
        o, h, l, c = overrides.get((hh, mm), (100.2, 100.3, 100.1, 100.2))
        bars.append([f"{DAY} {hh:02d}:{mm:02d}", o, h, l, c, 1000])
    d = tmp_path / "bars"
    d.mkdir(exist_ok=True)
    (d / "US_TEST.json").write_text(json.dumps(bars))
    return d


def _dead_overrides():
    ov = {}
    for m in range(9 * 60 + 41, 9 * 60 + 46):  # bar1: close 99 < pivot 100
        ov[(m // 60, m % 60)] = (99.2, 99.5, 98.8, 99.0)
    for m in range(9 * 60 + 46, 9 * 60 + 51):  # bar2: high 98.5 < 100, low 98 < bar1.low
        ov[(m // 60, m % 60)] = (98.4, 98.5, 98.0, 98.0)
    for m in range(9 * 60 + 51, 10 * 60 + 31):
        ov[(m // 60, m % 60)] = (98.0, 98.2, 97.8, 98.0)
    return ov


def _mk_db(tmp_path, trades, instr_pivot=100.0, psl=95.0):
    db = tmp_path / "fixture.db"
    if db.exists():
        db.unlink()
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE playbook_instructions (
        id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT,
        raw_instruction_json TEXT)""")
    conn.execute("INSERT INTO playbook_instructions VALUES (1,?,?,?,?)",
                 (DAY, SYM, "LONG", json.dumps({
                     "entry_archetype": "PULLBACK_LIMIT",
                     "confirmation": {"price_level": instr_pivot},
                     "planned_stop_loss": psl})))
    conn.execute("""CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
        entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
        quantity REAL, pnl_net REAL, realized_pnl REAL, fees_est REAL,
        exit_reason TEXT, metadata_json TEXT, data_quality TEXT, source_type TEXT)""")
    for t in trades:
        conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", t)
    conn.commit()
    conn.close()
    return db


def _trade(tid=1, day=DAY, exit_px=97.0, exit_hhmm="10:20", qty=100.0,
           fill=100.0, net="auto", archetype_pid=1):
    fees = estimate_round_trip(qty, fill, exit_px, "LONG", day, day)["total"]
    gross = (exit_px - fill) * qty
    pnl_net = (gross - fees) if net == "auto" else net
    md = json.dumps({"playbook_instruction_id": archetype_pid})
    return (tid, day, SYM, "LONG", f"{day}T09:36:00", f"{day}T{exit_hhmm}:00",
            fill, exit_px, qty, pnl_net, gross, fees, "SL_STOP", md, "clean", "PLAYBOOK_SIM")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    bars = _mk_bars(tmp_path)
    monkeypatch.setattr(sf, "BARS_DIR", bars)
    monkeypatch.setattr(sf, "OUT", tmp_path / "out")
    monkeypatch.setattr(sf, "DB", tmp_path / "fixture.db")
    monkeypatch.setattr(sf, "_bars_cache", {})
    return tmp_path


def _settle(env, trades, **kw):
    db = _mk_db(env, trades, **kw)
    import scripts.settle_thesis_invalidation_forward as m
    assert m.DB == db
    sf._bars_cache.clear()
    conn = m._connect()
    try:
        cohort, net_unknown, open_n = m._load_cohort(conn, m.FORWARD_START)
    finally:
        conn.close()
    rep = m.settle(cohort)
    rep["net_unknown_excluded"] = {"n": len(net_unknown), "trades": net_unknown}
    return rep


def test_prereg_constants_frozen():
    assert sf.FORWARD_START == "2026-12-09"
    assert sf.SLIP_BPS == 3.0 / 10000.0
    assert sf.PARITY_TOL == 0.02
    assert (sf.MIN_N, sf.MIN_DAYS) == (30, 10)
    assert "independent forward n>=120/>=20 ET days" in sf.FLIP_CRITERIA


def test_failed_reclaim_early_exit_next_bar_with_slip(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    assert rep["summary"]["n_pairs"] == 1
    p = rep["pairs"][0]
    assert p["decision"] == "FAILED_RECLAIM"
    assert p["path"] == "EARLY_NEXT_BAR"
    # 重建 known_at=09:51；END label 09:52 的 open 实为 09:51。
    assert p["known_at"] == f"{DAY}T09:51:00-05:00"
    assert p["bar2_end"] == f"{DAY} 09:50:00"
    assert p["known_at_source"] == "RECONSTRUCTED_BAR_END_PLUS_1M"
    assert p["exit_time_B"] == f"{DAY}T09:51:00-05:00"
    assert p["execution_bar_end_B"] == f"{DAY} 09:52:00"
    assert p["exit_px_B"] == pytest.approx(98.0 * (1 - 0.0003), abs=1e-6)
    assert p["delta_net"] > 0  # 97.97 早退优于 97.0 实际


def test_no_time_travel_known_at_after_bar2(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    p = rep["pairs"][0]
    assert p["known_at"] > p["bar2_end"].replace(" ", "T")


def test_wait_holds_to_actual_when_no_sl_touch(env):
    rep = _settle(env, [_trade()])  # 平盘 100.2 > pivot ⇒ WAIT; psl 95 未触
    p = rep["pairs"][0]
    assert p["decision"] == "WAIT"
    assert p["path"] == "WAIT_HOLD_TO_ACTUAL"
    assert p["delta_net"] == pytest.approx(0.0, abs=0.01)


def test_wait_sl_touched_before_actual_exit(env):
    ov = {(10, 0): (99.6, 99.7, 99.0, 99.4)}  # 10:00 触 psl 99.5
    _mk_bars(env, ov)
    rep = _settle(env, [_trade()], psl=99.5)
    p = rep["pairs"][0]
    assert p["decision"] == "WAIT"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert p["exit_time_B"] == f"{DAY} 10:00:00"
    assert p["exit_px_B"] == pytest.approx(99.0 * (1 - 0.0003), abs=1e-6)
    assert p["delta_net"] > 0


@pytest.mark.parametrize("exit_time", [None, ""], ids=["null-exit", "empty-exit"])
def test_open_count_uses_same_pullback_linkage_and_input_gates(env, exit_time):
    trades = [_trade()]
    for tid in range(2, 11):
        row = list(_trade(tid=tid))
        row[5] = exit_time
        if tid == 3:
            row[13] = json.dumps({"playbook_instruction_id": 2})
        elif tid == 4:
            row[13] = json.dumps({"playbook_instruction_id": 999})
        elif tid == 5:
            row[13] = "invalid-json"
        elif tid == 6:
            row[1] = "2026-12-08"
        elif tid == 7:
            row[15] = "MANUAL"
        elif tid == 8:
            row[15] = "POSITION_SYNC"
        elif tid == 9:
            row[14] = "dirty"
        elif tid == 10:
            row[9] = None
        trades.append(tuple(row))
    db = _mk_db(env, trades)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO playbook_instructions VALUES (2,?,?,?,?)",
                     (DAY, SYM, "LONG", json.dumps({"entry_archetype": "MOMENTUM"})))
    conn = sf._connect()
    try:
        cohort, net_unknown, open_n = sf._load_cohort(conn, sf.FORWARD_START)
    finally:
        conn.close()
    assert [trade["trade_id"] for trade in cohort] == [1]
    assert net_unknown == []
    assert open_n == 2


def test_pre_forward_start_excluded(env):
    rep = _settle(env, [_trade(day="2026-12-08")])
    assert rep["summary"]["n_cohort"] == 0
    assert rep["verdict"] == "KEEP_SAMPLING"


def test_net_unknown_excluded_not_gross_as_net(env):
    rep = _settle(env, [_trade(net=None)])
    assert rep["summary"]["n_pairs"] == 0
    assert rep["net_unknown_excluded"]["n"] == 1
    assert rep["net_unknown_excluded"]["trades"][0]["trade_id"] == 1


def test_parity_breach_counted(env):
    rep = _settle(env, [_trade(net=-999.0)])  # 与模型A净差 >$0.02
    assert rep["summary"]["n_fidelity_fail"] == 1
    assert rep["verdict"] == "FIDELITY_FAIL"


def test_no_bar_coverage_tagged(env):
    db = _mk_db(env, [_trade()])
    assert sf.DB == db
    sf._bars_cache.clear()
    (env / "bars" / "US_TEST.json").unlink()
    conn = sf._connect()
    try:
        cohort, _, _ = sf._load_cohort(conn, sf.FORWARD_START)
    finally:
        conn.close()
    rep = sf.settle(cohort)
    assert rep["summary"]["cohort_tags"].get("NO_BAR_COVERAGE") == 1
    assert rep["summary"]["n_pairs"] == 0


def test_small_sample_keep_sampling_and_guard(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    assert rep["verdict"] == "KEEP_SAMPLING"
    assert rep["gates"]["g5_sample"]["pass"] is False
    assert "非可成交净值" in rep["interpretation_guard"]


def test_coverage_audit_readonly_classification(env):
    _mk_bars(env, _dead_overrides())
    db = _mk_db(env, [_trade(), _trade(tid=2, net=None)])
    assert sf.DB == db
    sf._bars_cache.clear()
    conn = sf._connect()
    try:
        out = sf.coverage_audit(conn, days=45)
    finally:
        conn.close()
    assert out["n_pullback_closed"] == 1
    assert out["judgeable_main"] == 1
    assert out["n_net_unknown_excluded"] == 1
    assert out["judgeable_pct"] == 100.0


def test_idempotent_settle(env):
    _mk_bars(env, _dead_overrides())
    r1 = _settle(env, [_trade()])
    r2 = _settle(env, [_trade()])
    assert r1["pairs"] == r2["pairs"]
    assert r1["verdict"] == r2["verdict"]


@pytest.mark.parametrize("exit_hhmm", ["09:45", "09:50", "09:51"])
def test_exit_before_observation_never_generates_dead_event(env, exit_hhmm):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade(exit_hhmm=exit_hhmm)])
    p = rep["pairs"][0]
    assert p["decision"] == "ABSTAIN"
    assert p["reason"] == "terminal_before_observation"
    assert rep["summary"]["n_dead"] == 0
    assert sf._dt(p["exit_time_B"]) <= sf._dt(p["exit_time"])
    assert p["path"] == "WAIT_HOLD_TO_ACTUAL"


def test_planned_sl_before_observation_keeps_baseline_not_dead(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()], psl=99.5)
    p = rep["pairs"][0]
    assert p["decision"] == "ABSTAIN"
    assert p["reason"] == "terminal_before_observation"
    assert p["terminal_event"] == "PLANNED_SL"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert p["exit_time_B"] == f"{DAY} 09:41:00"
    assert p["exit_px_B"] == pytest.approx(99.2 * (1 - sf.SLIP_BPS), abs=1e-6)
    assert rep["summary"]["n_pairs"] == 1
    assert rep["summary"]["n_dead"] == 0


def test_terminal_baseline_never_bypasses_frozen_plan_gap_gate(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade(fill=102, exit_hhmm="09:45")])
    p = rep["pairs"][0]
    assert p["reason"] == "plan_gap_stale"
    assert p["cohort_tag"] == "NOT_PULLBACK_ABSTAIN"
    assert "diag_decision" not in p
    assert rep["summary"]["n_pairs"] == rep["summary"]["n_dead"] == 0
    assert rep["summary"]["n_diag_abstain"] == 1


@pytest.mark.parametrize("pivot", [None, 0, "unknown"])
def test_invalid_judgment_input_cannot_enter_terminal_baseline(env, pivot):
    rep = _settle(env, [_trade(exit_hhmm="09:45")], instr_pivot=pivot)
    assert rep["summary"]["n_pairs"] == 0
    assert rep["summary"]["cohort_tags"]["EXCLUDE_OTHER"] == 1


def test_pre_observation_sl_baseline_survives_incomplete_decision_windows(env):
    _mk_bars(env, _dead_overrides())
    path = env / "bars" / "US_TEST.json"
    rows = json.loads(path.read_text())
    path.write_text(json.dumps([bar for bar in rows if bar[0] != f"{DAY} 09:50"]))
    rep = _settle(env, [_trade()], psl=99.5)
    p = rep["pairs"][0]
    assert p["decision"] == "ABSTAIN"
    assert p["terminal_event"] == "PLANNED_SL"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert rep["summary"]["n_dead"] == 0


def test_fixture_connection_is_read_only(env):
    _mk_db(env, [])
    conn = sf._connect()
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM trade_records")
    finally:
        conn.close()


def test_planned_sl_precedes_actual_when_both_before_observation(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade(exit_hhmm="09:45")], psl=99.5)
    p = rep["pairs"][0]
    assert p["terminal_event"] == "PLANNED_SL"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert sf._dt(p["exit_time_B"]) < sf._dt(p["exit_time"])
    assert rep["summary"]["n_dead"] == 0


@pytest.mark.parametrize("known, expected_end", [
    ("09:51:00", "09:52"),
    ("09:51:00.000001", "09:53"),
    ("09:51:01", "09:53"),
])
def test_next_open_uses_real_interval_start_without_minute_truncation(env, known, expected_end):
    bar = sf.next_bar_after("US_TEST.json", f"{DAY}T{known}-05:00", f"{DAY}T10:20:00-05:00")
    assert bar[0] == f"{DAY} {expected_end}"


def test_future_bars_do_not_change_post_exit_baseline(env):
    _mk_bars(env, _dead_overrides())
    before = _settle(env, [_trade(exit_hhmm="09:45")])
    ov = _dead_overrides()
    for m in range(46, 60):
        ov[(9, m)] = (80.0, 85.0, 70.0, 80.0)
    _mk_bars(env, ov)
    after = _settle(env, [_trade(exit_hhmm="09:45")])
    assert before["pairs"] == after["pairs"]
    assert before["summary"] == after["summary"]


def test_sl_after_early_fill_does_not_override_earlier_event(env):
    ov = _dead_overrides()
    ov[(10, 0)] = (98.0, 98.2, 94.0, 95.0)
    _mk_bars(env, ov)
    rep = _settle(env, [_trade()], psl=95)
    assert rep["pairs"][0]["path"] == "EARLY_NEXT_BAR"
    assert rep["pairs"][0]["exit_time_B"] == f"{DAY}T09:51:00-05:00"


def test_same_minute_sl_is_conservatively_before_early_exit(env):
    ov = _dead_overrides()
    ov[(9, 52)] = (98.0, 98.2, 96.8, 97.0)
    _mk_bars(env, ov)
    rep = _settle(env, [_trade()], psl=97.0)
    p = rep["pairs"][0]
    assert p["decision"] == "FAILED_RECLAIM"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert p["exit_px_B"] == pytest.approx(96.8 * (1 - sf.SLIP_BPS), abs=1e-6)


@pytest.mark.parametrize("exit_time", ["09:51:01", "09:51:30", "09:51:59.999999"])
def test_partial_exit_minute_is_not_an_early_fill_bar(env, exit_time):
    _mk_bars(env, _dead_overrides())
    trade = list(_trade())
    trade[5] = f"{DAY}T{exit_time}"
    rep = _settle(env, [tuple(trade)])
    p = rep["pairs"][0]
    assert p["path"] == "WAIT_HOLD_TO_ACTUAL"
    assert p["exit_time_B"] == trade[5]
    assert p["delta_net"] == 0


@pytest.mark.parametrize("part", ["entry", "exit"])
def test_partial_minute_extremes_cannot_invent_sl_touch(env, part):
    ov = {(9, 37) if part == "entry" else (10, 21): (100.0, 100.5, 94.0, 100.2)}
    _mk_bars(env, ov)
    trade = list(_trade())
    trade[4 if part == "entry" else 5] = f"{DAY}T{'09:36:30' if part == 'entry' else '10:20:30'}"
    rep = _settle(env, [tuple(trade)])
    p = rep["pairs"][0]
    assert p["path"] == "WAIT_HOLD_TO_ACTUAL"
    assert p["delta_net"] == 0
    assert p["sl_partial_intervals_excluded"] == 1


def test_short_early_slippage_is_adverse_and_timestamp_is_interval_start(env):
    ov = {}
    for m in range(41, 46):
        ov[(9, m)] = (100.8, 101.2, 100.5, 101.0)
    for m in range(46, 51):
        ov[(9, m)] = (101.6, 102.0, 101.5, 102.0)
    ov[(9, 52)] = (102.0, 102.2, 101.8, 102.0)
    _mk_bars(env, ov)
    trade = list(_trade(exit_px=103.0))
    trade[3] = "SHORT"
    fees = estimate_round_trip(100, 100, 103, "SHORT", DAY, DAY)["total"]
    trade[9:12] = [-300 - fees, -300, fees]
    rep = _settle(env, [tuple(trade)], psl=105)
    p = rep["pairs"][0]
    assert p["decision"] == "FAILED_RECLAIM"
    assert p["exit_time_B"] == f"{DAY}T09:51:00-05:00"
    assert p["exit_px_B"] == pytest.approx(102 * (1 + sf.SLIP_BPS), abs=1e-6)


@pytest.mark.parametrize("field", [4, 5])
def test_unknown_entry_or_exit_time_abstains(env, field):
    trade = list(_trade())
    trade[field] = "unknown"
    rep = _settle(env, [tuple(trade)])
    assert rep["summary"]["n_pairs"] == 0
    assert rep["summary"]["n_dead"] == 0


def _synthetic_judge(rec):
    return dict(rec, entry_dt=f"{rec['trade_date']}T09:36:00-05:00",
                known_at=f"{rec['trade_date']}T09:51:00-05:00",
                known_at_source="RECONSTRUCTED_BAR_END_PLUS_1M", cohort_tag="MAIN",
                decision=rec.get("decision", "WAIT"), reason="synthetic")


def _synthetic_cohort(decision="WAIT", *, repeat_ids=False):
    return [{"trade_id": i % 10 if repeat_ids else i,
             "trade_date": f"2026-12-{9 + i % 10:02d}", "direction": "LONG",
             "entry_time": "2026-12-09T09:36:00", "exit_time": "2026-12-09T10:20:00",
             "fill": 100, "exit_price": 97, "qty": 100, "fees_est": 0,
             "pnl_net": -300, "decision": decision} for i in range(30)]


def test_thirty_wait_pairs_cannot_pass_dead_sample_gate(env, monkeypatch):
    monkeypatch.setattr(sf, "judge", _synthetic_judge)
    monkeypatch.setattr(sf, "model_net", lambda rec, px, day: ((px - 100) * 100, 0, (px - 100) * 100))
    monkeypatch.setattr(sf, "arm_B", lambda rec, bps: {"path": "WAIT_HOLD_TO_ACTUAL",
                                                    "exit_px": 97, "exit_time": rec["exit_time"]})
    rep = sf.settle(_synthetic_cohort())
    assert rep["summary"]["n_pairs"] == 30
    assert rep["summary"]["n_dead"] == rep["summary"]["n_dead_days"] == 0
    assert rep["gates"]["g5_sample"]["pass"] is False
    assert rep["verdict"] == "KEEP_SAMPLING"


def test_dead_sample_gate_counts_independent_trade_ids(env, monkeypatch):
    monkeypatch.setattr(sf, "judge", _synthetic_judge)
    monkeypatch.setattr(sf, "model_net", lambda rec, px, day: ((px - 100) * 100, 0, (px - 100) * 100))
    monkeypatch.setattr(sf, "arm_B", lambda rec, bps: {"path": "EARLY_NEXT_BAR",
                                                    "exit_px": 98, "exit_time": rec["exit_time"]})
    rep = sf.settle(_synthetic_cohort("FAILED_RECLAIM", repeat_ids=True))
    assert rep["summary"]["n_dead"] == 10
    assert rep["gates"]["g5_sample"]["pass"] is False


def test_five_green_gates_cannot_pass_incomplete_design(env, monkeypatch):
    monkeypatch.setattr(sf, "judge", _synthetic_judge)
    cohort = _synthetic_cohort("FAILED_RECLAIM")
    for i, rec in enumerate(cohort):
        rec["pnl_net"] = -200 if i < 20 else 100
        rec["exit_price"] = 98 if i < 20 else 101
    monkeypatch.setattr(sf, "model_net", lambda rec, px, day: ((px - 100) * 100, 0, (px - 100) * 100))
    monkeypatch.setattr(sf, "arm_B", lambda rec, bps: {"path": "EARLY_NEXT_BAR",
                                                    "exit_px": 99 if rec["pnl_net"] < 0 else 101.1,
                                                    "exit_time": rec["exit_time"]})
    monkeypatch.setattr(sf, "cluster_stats", lambda rows: {"n_days": 10, "ci80_lo": 20,
                                                         "ci80_hi": 40, "mde80": 1})
    rep = sf.settle(cohort)
    assert all(rep["gates"][name]["pass"] for name in
               ("g1_loss_down", "g2_winners_kept", "g3_net_increment", "g4_robustness", "g5_sample"))
    assert rep["design_completeness"]["pass"] is False
    assert rep["design_completeness"]["actual_arrival_evidence"] is False
    assert rep["design_completeness"]["pure_time_control_preregistered"] is False
    assert rep["verdict"] == "DESIGN_INCOMPLETE"


def test_natural_main_reads_env_file_and_process_zero_wins(env, monkeypatch):
    from scripts.shadow_runtime import env_flag
    env_file = env / "fixture.env"
    env_file.write_text("THESIS_INVALIDATION_FORWARD=1\n")
    _mk_db(env, [])
    monkeypatch.delenv("THESIS_INVALIDATION_FORWARD", raising=False)
    monkeypatch.setattr(sf, "env_flag", lambda name: env_flag(name, env_file=env_file))
    monkeypatch.setattr(sf.sys, "argv", ["settle_thesis_invalidation_forward.py"])
    assert sf.main() == 0
    assert (sf.OUT / "latest.json").exists()
    monkeypatch.setenv("THESIS_INVALIDATION_FORWARD", "0")
    monkeypatch.setattr(sf, "_connect", lambda: pytest.fail("explicit process 0 must not access DB"))
    assert sf.main() == 0


def test_registry_counts_dead_not_economic_pairs(tmp_path):
    from app.playbook.shadow_registry import REGISTRY, _count_samples
    item = next(item for item in REGISTRY if item.id == "thesis_invalidation_forward")
    assert item.count_mode == "json_key:summary.n_dead"
    target = tmp_path / item.data_path
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"summary": {"n_pairs": 30, "n_dead": 0}}))
    assert _count_samples(item, tmp_path) == 0
