"""EXT 分段结算契约：原始价、边界、UNKNOWN、费用双口径与功效门。"""
import json
import sqlite3
from pathlib import Path

import pytest

from scripts.ext_segment_pnl_report import RawBarLoader, run

_COLS = """
id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
decision_id TEXT, entry_time TEXT, exit_time TEXT, entry_price REAL,
exit_price REAL, quantity REAL, realized_pnl REAL, pnl_net REAL,
fees_est REAL, fees_source TEXT, exit_reason TEXT, source_type TEXT,
metadata_json TEXT
"""


def _trade(i=1, *, day="2026-12-18", symbol="US.A", direction="LONG",
           entry_dt=None, exit_dt=None, entry=100.0, exit_=105.0, qty=10.0,
           gross=None, fees=4.0, net=None, decision=None, excluded=""):
    gross = (exit_ - entry) * qty * (1 if direction == "LONG" else -1) if gross is None else gross
    net = gross - fees if net is None and fees is not None else net
    entry_dt = entry_dt or f"{day}T08:00:00-05:00"
    exit_dt = exit_dt or f"{day}T10:00:00-05:00"
    meta = {"exclusion_reason": excluded} if excluded else {}
    return (i, day, symbol, direction, decision or f"EXT-{i}", entry_dt, exit_dt,
            entry, exit_, qty, gross, net, fees, "est", "TEST", "PLAYBOOK_SIM",
            json.dumps(meta))


def _mkdb(tmp_path, trades):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(f"CREATE TABLE trade_records ({_COLS})")
    conn.executemany("INSERT INTO trade_records VALUES (%s)" % ",".join("?" * 17), trades)
    conn.commit()
    conn.close()
    return db


def _bars(data_dir, symbol, day, rows):
    path = data_dir / "replay_bars" / f"{symbol.replace('.', '_')}_{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows), encoding="utf-8")


def _run_one(tmp_path, trade, bars=(( "2026-12-18 09:30:00", 0, 0, 0, 102.0),)):
    data = tmp_path / "data"
    if bars is not None:
        _bars(data, trade[2], trade[1], [list(row) for row in bars])
    db = _mkdb(tmp_path, [trade])
    return run(db, days=90, data_dir=data)


def test_boundary_0930_1600_and_reconciliation(tmp_path):
    trade = _trade(exit_dt="2026-12-19T10:00:00-05:00", exit_=103.0)
    out = _run_one(tmp_path, trade, (
        ("2026-12-18 09:31:00", 0, 0, 0, 102.0),
        ("2026-12-18 16:00:00", 0, 0, 0, 101.0),
    ))
    row = out["trades"][0]
    pre, rth, night = (row["segments"][name] for name in
                       ("premarket_to_open", "rth", "overnight_and_after"))
    assert pre["gross_usd"] == pytest.approx(20.0)       # 100→102
    assert rth["gross_usd"] == pytest.approx(-10.0)      # 102→101
    assert night["gross_usd"] == pytest.approx(20.0)     # 101→103
    assert night["nights"] == 1
    assert pre["end_source"].endswith("09:31:00-05:00")
    assert row["decomposition_complete"] is True
    assert row["gross_reconciliation_delta"] == pytest.approx(0.0)
    assert row["net_reconciliation_delta"] == pytest.approx(0.0)


def test_exit_at_open_has_no_rth_and_exit_at_close_has_no_overnight(tmp_path):
    at_open = _trade(exit_dt="2026-12-18T09:30:00-05:00", exit_=102.0)
    out = _run_one(tmp_path, at_open, bars=None)
    seg = out["trades"][0]["segments"]
    assert seg["premarket_to_open"]["gross_usd"] == pytest.approx(20.0)
    assert seg["rth"]["status"] == "NOT_APPLICABLE"
    assert seg["overnight_and_after"]["status"] == "NOT_APPLICABLE"

    tmp2 = tmp_path / "close_case"
    tmp2.mkdir()
    at_close = _trade(exit_dt="2026-12-18T16:00:00-05:00", exit_=101.0)
    out = _run_one(tmp2, at_close, (
        ("2026-12-18 09:30:00", 0, 0, 0, 102.0),
    ))
    seg = out["trades"][0]["segments"]
    assert seg["rth"]["end_price"] == pytest.approx(101.0)
    assert seg["rth"]["end_source"] == "actual_exit_fill"
    assert seg["overnight_and_after"]["status"] == "NOT_APPLICABLE"


def test_missing_boundary_is_unknown_not_zero(tmp_path):
    out = _run_one(tmp_path, _trade(), bars=None)
    seg = out["trades"][0]["segments"]
    assert seg["premarket_to_open"]["status"] == "UNKNOWN"
    assert seg["premarket_to_open"]["gross_usd"] is None
    assert seg["rth"]["status"] == "UNKNOWN"
    assert out["by_entry_session"]["premarket"]["segments"]["premarket_to_open"]["coverage_pct"] == 0.0
    assert out["premarket_edge"]["verdict"] == "INSUFFICIENT"


def test_qfq_full_history_is_rejected(tmp_path):
    data = tmp_path / "data"
    full = data / "replay_bars_1m" / "US_A.json"
    full.parent.mkdir(parents=True)
    full.write_text(json.dumps([["2026-12-18 09:30:00", 0, 0, 0, 102.0]]))
    db = _mkdb(tmp_path, [_trade()])
    out = run(db, days=90, data_dir=data)
    seg = out["trades"][0]["segments"]["premarket_to_open"]
    assert seg["status"] == "UNKNOWN"
    assert seg["gross_usd"] is None
    bars, basis, reason = RawBarLoader(data).load("US.A", "2026-12-18")
    assert bars == [] and basis is None
    assert "QFQ" in reason


def test_explicit_adjusted_per_day_payload_is_rejected(tmp_path):
    data = tmp_path / "data"
    path = data / "replay_bars" / "US_A_2026-12-18.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"autype": "HFQ", "bars": [
        {"time": "2026-12-18 09:30:00", "close": 102.0}
    ]}))
    bars, basis, reason = RawBarLoader(data).load("US.A", "2026-12-18")
    assert bars == [] and basis is None
    assert "HFQ" in reason


def test_fee_conventions_entry_allocation_vs_independent_segment(tmp_path):
    out = _run_one(tmp_path, _trade())
    seg = out["trades"][0]["segments"]
    pre, rth = seg["premarket_to_open"], seg["rth"]
    assert pre["gross_usd"] == pytest.approx(20.0)
    assert rth["gross_usd"] == pytest.approx(30.0)
    assert pre["net_entry_allocated"] == pytest.approx(16.0)
    assert rth["net_entry_allocated"] == pytest.approx(30.0)
    assert pre["net_independent_segment"] == pytest.approx(16.0)
    assert rth["net_independent_segment"] == pytest.approx(26.0)
    assert out["by_entry_session"]["premarket"]["segments"]["rth"]["conventions"][
        "entry_allocated"]["usd"] == pytest.approx(30.0)
    assert out["by_entry_session"]["premarket"]["segments"]["rth"]["conventions"][
        "independent_segment"]["usd"] == pytest.approx(26.0)


def test_multi_day_overnight_is_merged_and_reports_calendar_nights(tmp_path):
    trade = _trade(exit_dt="2026-12-21T10:00:00-05:00", exit_=106.0)
    out = _run_one(tmp_path, trade, (
        ("2026-12-18 09:30:00", 0, 0, 0, 102.0),
        ("2026-12-18 16:00:00", 0, 0, 0, 103.0),
    ))
    night = out["trades"][0]["segments"]["overnight_and_after"]
    assert night["nights"] == 3                       # Fri→Mon
    assert night["start_time_et"].startswith("2026-12-18T16:00:00")
    assert night["end_time_et"].startswith("2026-12-21T10:00:00")
    assert night["gross_usd"] == pytest.approx(30.0)  # 合并段，不拆周末假价格
    assert out["segments"]["overnight_and_after"]["nights"]["eligible_total"] == 3


def test_afterhours_entry_only_uses_actual_endpoints(tmp_path):
    trade = _trade(entry_dt="2026-12-18T16:30:00-05:00",
                   exit_dt="2026-12-18T18:00:00-05:00")
    out = _run_one(tmp_path, trade, bars=None)
    row = out["trades"][0]
    assert row["entry_session"] == "afterhours"
    assert row["segments"]["premarket_to_open"]["status"] == "NOT_APPLICABLE"
    assert row["segments"]["rth"]["status"] == "NOT_APPLICABLE"
    assert row["segments"]["overnight_and_after"]["gross_usd"] == pytest.approx(50.0)
    assert row["decomposition_complete"] is True


def test_coverage_below_95pct_is_insufficient_even_with_30_known(tmp_path):
    trades = []
    data = tmp_path / "data"
    for i in range(32):
        symbol = f"US.S{i}"
        trades.append(_trade(i + 1, symbol=symbol))
        if i < 30:
            _bars(data, symbol, "2026-12-18", [["2026-12-18 09:30:00", 0, 0, 0, 102.0]])
    out = run(_mkdb(tmp_path, trades), days=90, data_dir=data)
    segment = out["by_entry_session"]["premarket"]["segments"]["premarket_to_open"]
    assert segment["measurable_n"] == 30
    assert segment["coverage_pct"] == pytest.approx(93.75)
    assert out["premarket_edge"]["verdict"] == "INSUFFICIENT"
    assert "coverage<95%" in out["premarket_edge"]["reasons"]


def test_exclusion_and_non_ext_are_out_of_cohort(tmp_path):
    data = tmp_path / "data"
    included = _trade(1)
    excluded = _trade(2, symbol="US.B", excluded="first_run")
    other = list(_trade(3, symbol="US.C"))
    other[4] = "DA-3"
    db = _mkdb(tmp_path, [included, excluded, tuple(other)])
    out = run(db, days=90, data_dir=data)
    assert out["cohort"]["n"] == 1
    assert out["trades"][0]["decision_id"] == "EXT-1"
