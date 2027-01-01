"""RFC-240 一次性隔夜资格只读报告契约测试。"""
import json
import sqlite3

from scripts.overnight_event_eligibility_report import (
    compute_eod_counterfactual,
    run,
)

_COLS = """
id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
quantity REAL, realized_pnl REAL, pnl_net REAL, fees_est REAL,
exit_reason TEXT, decision_id TEXT, metadata_json TEXT, source_type TEXT
"""


def _trade(i, *, symbol="US.A", decision="DA-1", direction="LONG",
           entry_time="2026-12-30T10:00:00-05:00",
           exit_time="2026-12-31T11:00:00-05:00",
           entry=100.0, exit_=95.0, qty=10, gross=-50.0, net=-54.0,
           fees=4.0, reason="OVERNIGHT_GAP_STOP", excluded=""):
    metadata = {"exclusion_reason": excluded} if excluded else {}
    return (i, "2026-12-30", symbol, direction, entry_time, exit_time,
            entry, exit_, qty, gross, net, fees, reason, decision,
            json.dumps(metadata), "PLAYBOOK_SIM")


def _inputs(tmp_path, trades, pairs=(), settlements=(), daily_symbols=None, snapshots=()):
    db = tmp_path / "trades.db"
    conn = sqlite3.connect(db)
    conn.execute(f"CREATE TABLE trade_records ({_COLS})")
    conn.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", trades)
    conn.commit()
    conn.close()
    event_dir = tmp_path / "events"
    event_dir.mkdir()
    (event_dir / "pairs.jsonl").write_text(
        "".join(json.dumps(p) + "\n" for p in pairs), encoding="utf-8")
    (event_dir / "settlements.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in settlements), encoding="utf-8")
    kline = tmp_path / "daily.json"
    kline.write_text(json.dumps({"version": 1, "symbols": daily_symbols or {}}), encoding="utf-8")
    replay = tmp_path / "replay"
    replay.mkdir()
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir()
    (snapshot_dir / "snapshots.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in snapshots), encoding="utf-8")
    return db, event_dir, kline, replay, snapshot_dir


def _run(tmp_path, trades, **kwargs):
    inputs = _inputs(tmp_path, trades, **kwargs)
    return run(inputs[0], days=120, event_dir=inputs[1], kline_path=inputs[2],
               replay_dir=inputs[3], snapshot_dir=inputs[4])


def test_same_day_close_not_in_pool_and_gap_label_mismatch(tmp_path):
    out = _run(tmp_path, [
        _trade(1, reason="TRAIL"),
        _trade(2, symbol="US.B", decision="DA-2",
               exit_time="2026-12-30T15:00:00-05:00"),
    ])
    assert out["population"]["overnight_n"] == 1
    assert out["population"]["same_day_n"] == 1
    audit = out["overnight_gap_stop_label_audit"]
    assert audit["same_day_name_mismatch_n"] == 1
    assert audit["confirmed_overnight_n"] == 0


def test_cross_overnight_uses_et_dates_and_admits_gap_stop(tmp_path):
    out = _run(tmp_path, [_trade(1)])
    assert out["population"]["overnight_n"] == 1
    assert out["trades"][0]["entry_date_et"] == "2026-12-30"
    assert out["trades"][0]["exit_date_et"] == "2026-12-31"
    assert out["overnight_gap_stop_label_audit"]["confirmed_overnight_n"] == 1
    assert out["overnight_gap_stop_label_audit"]["same_day_name_mismatch_n"] == 0


def test_unknown_net_is_counted_and_gross_disclosed(tmp_path):
    out = _run(tmp_path, [
        _trade(1),
        _trade(2, symbol="US.B", decision="DA-2", net=None, gross=12.0, fees=None),
    ])
    stats = out["overall"]
    assert stats["n"] == 2
    assert stats["known_net_n"] == 1
    assert stats["net_unknown_n"] == 1
    assert stats["net_usd"] == -54.0
    assert stats["net_unknown_gross_sum"] == 12.0
    assert stats["net_unknown_gross_known_n"] == 1
    assert stats["net_unknown_notional"] == 1000.0


def test_unlinked_event_is_unknown_not_no_event(tmp_path):
    out = _run(tmp_path, [_trade(1)])
    row = out["trades"][0]
    assert row["event_marker"] == "UNKNOWN"
    assert row["event_marker"] != "NO_CHANGE"
    assert row["event_unknown_reason"] == "no_linked_pair"
    assert out["event_coverage"]["coverage_pct"] == 0.0


def test_event_must_be_available_before_eod_decision(tmp_path):
    pairs = [
        {"identity": "p1", "trade_id": 1, "symbol": "US.A", "direction": "LONG",
         "decision_id": "DA-1", "verdict": "REVIEW", "verdict_et_date": "2026-12-30",
         "verdict_ts_utc": "2026-12-30T20:00:00+00:00"},
        {"identity": "p2", "trade_id": 2, "symbol": "US.B", "direction": "LONG",
         "decision_id": "DA-2", "verdict": "REVIEW", "verdict_et_date": "2026-12-30",
         "verdict_ts_utc": "2026-12-30T21:00:00+00:00"},
    ]
    out = _run(tmp_path, [_trade(1), _trade(2, symbol="US.B", decision="DA-2")], pairs=pairs)
    assert out["trades"][0]["event_marker"] == "REVIEW"
    assert out["trades"][0]["event_link"] == "trade_id"
    assert out["trades"][1]["event_marker"] == "UNKNOWN"
    assert out["trades"][1]["event_unknown_reason"] == "linked_pair_not_available_before_decision"
    assert out["event_coverage"]["known_n"] == 1


def test_missing_eod_price_is_unknown_without_latest_price_fallback(tmp_path):
    out = _run(tmp_path, [_trade(1)])
    row = out["trades"][0]
    assert row["eod_price_status"] == "UNKNOWN"
    assert row["eod_price"] is None
    assert row["eod_price_unknown_reason"] == "exact_historical_eod_close_missing"
    assert out["eod_no_overnight"]["paired_evaluable_n"] == 0


def test_eod_fee_model_charges_minimum_commission_on_both_legs():
    row = {"trade_date": "2026-12-30", "direction": "LONG", "entry_price": 100.0,
           "quantity": 10, "pnl_net": -54.0}
    out = compute_eod_counterfactual(row, 101.0, "2026-12-30")
    assert out["fees"]["entry"]["commission"] == 1.99
    assert out["fees"]["exit"]["commission"] == 1.99
    assert out["eod_gross_usd"] == 10.0
    assert out["eod_net_usd"] == 10.0 - out["fees"]["total"]
    assert out["delta_net_usd"] == out["eod_net_usd"] + 54.0


def test_would_hold_unknown_and_small_sample_force_insufficient(tmp_path):
    out = _run(tmp_path, [_trade(1)])
    assert out["trades"][0]["would_hold_overnight"] == "UNKNOWN"
    assert out["would_hold_overnight"]["determinable_rate_pct"] == 0.0
    verdict = out["verdict"]
    assert verdict["status"] == "INSUFFICIENT"
    assert verdict["economic_conclusion"] is None
    assert "event_coverage_below_95pct" in verdict["reasons"]
    assert "would_hold_overnight_coverage_below_95pct" in verdict["reasons"]
    assert "overnight_pool_n_below_120" in verdict["reasons"]
    assert "overnight_pool_et_days_below_40" in verdict["reasons"]
    assert "actual_mde80_bps" in verdict


def test_exact_daily_eod_close_is_used_but_no_economics_without_hold_eligibility(tmp_path):
    daily = {"US.A": {"autype": "NONE", "source": "test_unadjusted", "bars": [
        {"time": "2026-12-30 00:00:00", "open": 99.0, "close": 101.0},
        {"time": "2026-12-31 00:00:00", "open": 100.0, "close": 102.0},
    ]}}
    out = _run(tmp_path, [_trade(1)], daily_symbols=daily)
    row = out["trades"][0]
    assert row["eod_price"] == 101.0
    assert row["eod_price_source"] == "daily_kline_v1.close"
    assert row["gap_status"] == "KNOWN"
    assert row["gap_signed_pct"] == (100.0 / 101.0 - 1.0) * 100.0
    assert out["eod_no_overnight"]["paired_evaluable_n"] == 0


def test_qfq_daily_eod_close_is_unknown_but_same_basis_gap_survives(tmp_path):
    daily = {"US.A": {"autype": "QFQ", "source": "futu_test", "bars": [
        {"time": "2026-12-30 00:00:00", "open": 99.0, "close": 12.625},
        {"time": "2026-12-31 00:00:00", "open": 12.5, "close": 12.75},
    ]}}
    out = _run(tmp_path, [_trade(1, entry=800.0)], daily_symbols=daily)
    row = out["trades"][0]
    assert row["eod_price_status"] == "UNKNOWN"
    assert row["eod_price"] is None
    assert row["eod_price_unknown_reason"] == "basis_mismatch"
    assert row["eod_price_basis"]["basis"] == "QFQ"
    assert row["gap_status"] == "KNOWN"
    assert out["trades"][0]["entry_price"] == 800.0


def _snapshot(**overrides):
    row = {
        "identity": "s1", "trade_id": 1, "symbol": "US.A", "direction": "LONG",
        "decision_id": "DA-1", "decision_date_et": "2026-12-30",
        "snapshot_ts_utc": "2026-12-30T20:45:00+00:00",
        "decision_ts_et": "2026-12-30T15:52:00-05:00",
        "event_as_of_ts_utc": "2026-12-30T20:45:00+00:00",
        "event_verdict": "NO_CHANGE", "adverse_hits": [], "supportive_hits": [],
        "decision_reproducible": True, "would_hold_overnight": True,
        "decision_reason": None, "current_price_usd": 101.0,
        "quote_source": "fixture.last_price",
    }
    row.update(overrides)
    return row


def test_predecision_snapshot_supplies_no_change_hold_and_decision_quote(tmp_path):
    out = _run(tmp_path, [_trade(1)], snapshots=[_snapshot()])
    row = out["trades"][0]
    assert row["event_marker"] == "NO_CHANGE"
    assert row["event_link"] == "eod_snapshot"
    assert row["would_hold_overnight"] is True
    assert row["eod_price"] == 101.0
    assert row["eod_price_source"] == "fixture.last_price"
    assert out["event_coverage"]["coverage_pct"] == 100.0
    assert out["would_hold_overnight"]["determinable_rate_pct"] == 100.0
    assert out["eod_no_overnight"]["paired_evaluable_n"] == 1


def test_late_snapshot_cannot_supply_event_or_hold_coverage(tmp_path):
    late = _snapshot(snapshot_ts_utc="2026-12-30T20:53:00+00:00",
                     event_as_of_ts_utc="2026-12-30T20:53:00+00:00")
    out = _run(tmp_path, [_trade(1)], snapshots=[late])
    row = out["trades"][0]
    assert row["event_marker"] == "UNKNOWN"
    assert row["would_hold_overnight"] == "UNKNOWN"
    assert out["event_coverage"]["coverage_pct"] == 0.0
    assert out["would_hold_overnight"]["determinable_rate_pct"] == 0.0


def test_nonreproducible_snapshot_records_reason_without_boolean_hold(tmp_path):
    snapshot = _snapshot(decision_reproducible=False, would_hold_overnight="UNKNOWN",
                         decision_reason="patient_exit_runtime_state_requires_sequential_evaluation")
    out = _run(tmp_path, [_trade(1)], snapshots=[snapshot])
    row = out["trades"][0]
    assert row["event_marker"] == "NO_CHANGE"
    assert row["would_hold_overnight"] == "UNKNOWN"
    assert row["would_hold_reason"] == "patient_exit_runtime_state_requires_sequential_evaluation"


def test_event_hit_later_than_snapshot_or_decision_is_filtered(tmp_path):
    snapshot = _snapshot(
        event_verdict="SHADOW_EXIT_CANDIDATE",
        adverse_hits=[{"event_id": "late", "first_seen_at_utc": "2026-12-30T20:55:00+00:00"}],
    )
    out = _run(tmp_path, [_trade(1)], snapshots=[snapshot])
    row = out["trades"][0]
    assert row["event_marker"] == "UNKNOWN"
    assert row["event_unknown_reason"] == "snapshot_event_hits_not_available_before_decision"
