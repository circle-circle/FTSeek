"""Synthetic contracts for large-loss paths and profitable-control matching."""
from __future__ import annotations

from datetime import datetime
import sqlite3

import pytest

from scripts.deb20261218_offline_lib import ET, parse_et
from scripts import deb20261218_large_loss_path_attribution as attribution


def _bar(stamp, o, h, l, c):
    return {"t": parse_et(stamp), "o": o, "h": h, "l": l, "c": c}


def _trade(**overrides):
    row = {
        "id": 1, "symbol": "US.TEST", "side": "LONG",
        "entry_time": "2026-12-08T10:18:06-05:00",
        "exit_time": "2026-12-08T10:30:40-05:00",
        "entry_price": 100, "quantity": 10, "realized_pnl": 0,
        "metadata": {},
    }
    row.update(overrides)
    return row


def test_entry_and_exit_containing_bar_extremes_are_not_looked_through():
    trade = _trade()
    bars = [
        _bar("2026-12-08 10:18", 100, 140, 60, 100),
        _bar("2026-12-08 10:19", 100, 130, 70, 100),
        _bar("2026-12-08 10:20", 100, 105, 99, 102),
        _bar("2026-12-08 10:30", 102, 104, 101, 103),
        _bar("2026-12-08 10:31", 103, 200, 1, 199),
    ]
    result = attribution.measure_trade_path(trade, {"2026-12-08": bars})
    assert result["path_status"] == "OK"
    assert result["rth_bars_used"] == 2
    assert result["signed_mfe_pct"] == pytest.approx(5)
    assert result["signed_mae_pct"] == pytest.approx(-1)
    assert result["first_mfe_0_4_time_et"] == "2026-12-08T10:20:00-05:00"


def test_short_mfe_mae_use_opposite_extremes():
    trade = _trade(side="SHORT")
    bars = [
        _bar("2026-12-08 10:20", 100, 103, 95, 98),
        _bar("2026-12-08 10:30", 98, 101, 97, 99),
    ]
    result = attribution.measure_trade_path(trade, {"2026-12-08": bars})
    assert result["signed_mfe_pct"] == pytest.approx(5)
    assert result["signed_mae_pct"] == pytest.approx(-3)


def test_overnight_gap_and_continuation_do_not_use_prices_after_actual_exit():
    trade = _trade(
        entry_time="2026-12-08T10:18:06-05:00",
        exit_time="2026-12-09T10:30:40-05:00",
    )
    bars = {
        "2026-12-08": [
            _bar("2026-12-08 10:20", 100, 101, 99, 100),
            _bar("2026-12-08 16:00", 100, 101, 99, 100),
        ],
        "2026-12-09": [
            _bar("2026-12-09 09:31", 97, 98, 96, 97),
            _bar("2026-12-09 10:30", 97, 97, 95, 96),
            _bar("2026-12-09 10:31", 96, 97, 80, 80),
        ],
    }
    result = attribution.measure_trade_path(trade, bars)
    assert result["first_close_return_pct"] == pytest.approx(0)
    assert result["worst_overnight_gap_pct"] == pytest.approx(-3)
    assert result["post_open_continuation_pct"] == pytest.approx((96 / 97 - 1) * 100)
    assert result["path_label"] == "adverse_overnight_gap"


def test_missing_day_makes_full_mfe_unknown_instead_of_interpolating():
    trade = _trade()
    result = attribution.measure_trade_path(trade, {
        "2026-12-08": [_bar("2026-12-08 10:20", 100, 105, 99, 102)],
        "missing_bar_days": ["2026-12-09"], "bar_error_days": [],
    })
    assert result["path_status"] == "PARTIAL_RTH_ONLY"
    assert result["signed_mfe_pct"] is None
    assert result["rth_mfe_pct"] == pytest.approx(5)


def test_naive_historical_timestamp_is_explicitly_ambiguous():
    result = attribution.measure_trade_path(_trade(entry_time="2026-12-08 10:18:06"), {})
    assert result["path_status"] == "AMBIGUOUS_NAIVE_TIMESTAMP"
    assert result["signed_mfe_pct"] is None
    assert result["path_label"] == "execution_or_identity_gap"


def test_profitable_control_matching_is_deterministic_and_without_replacement():
    rows = [
        {"id": 1, "net_pnl_usd": -100, "source_family": "DA", "session": "regular", "side": "LONG", "cohort_era": "A", "planned_risk_usd": 100, "entry_time": "2026-12-01T10:00:00-05:00"},
        {"id": 2, "net_pnl_usd": -80, "source_family": "DA", "session": "regular", "side": "LONG", "cohort_era": "A", "planned_risk_usd": 100, "entry_time": "2026-12-02T10:00:00-05:00"},
        {"id": 3, "net_pnl_usd": 20, "source_family": "DA", "session": "regular", "side": "LONG", "cohort_era": "A", "planned_risk_usd": 110, "entry_time": "2026-12-01T11:00:00-05:00"},
        {"id": 4, "net_pnl_usd": 30, "source_family": "EXT", "session": "regular", "side": "LONG", "cohort_era": "A", "planned_risk_usd": 100, "entry_time": "2026-12-01T10:00:00-05:00"},
    ]
    first = attribution.match_profitable_controls(rows)
    second = attribution.match_profitable_controls(rows)
    assert first == second
    assert [(row["large_loss_trade_id"], row["control_trade_id"]) for row in first] == [(1, 3), (2, None)]
    assert len({row["control_trade_id"] for row in first if row["control_trade_id"]}) == 1


def test_sqlite_connection_is_read_only(tmp_path):
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE trade_records(id INTEGER)")
        conn.execute("INSERT INTO trade_records VALUES (1)")
    with attribution.connect_readonly(path) as conn:
        assert conn.execute("SELECT count(*) FROM trade_records").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO trade_records VALUES (2)")


def test_0930_exit_uses_0931_bar_open_but_not_its_future_extremes():
    trade = _trade(
        entry_time="2026-12-08T16:27:00-05:00",
        exit_time="2026-12-09T09:30:35-05:00",
        entry_price=102, exit_price=96,
    )
    bars = {
        "2026-12-08": [_bar("2026-12-08 16:00", 100, 101, 99, 100)],
        "2026-12-09": [_bar("2026-12-09 09:31", 97, 120, 1, 110)],
    }
    result = attribution.measure_trade_path(trade, bars)
    assert result["first_close_return_pct"] is None  # 16:00 close preceded after-hours entry
    assert result["worst_overnight_gap_pct"] == pytest.approx(-3)
    assert result["post_open_continuation_pct"] == pytest.approx((96 / 97 - 1) * 100)
    assert result["rth_bars_used"] == 0
    assert result["rth_mfe_pct"] is None
    assert result["path_label"] == "adverse_overnight_gap"


def test_afterhours_first_close_is_next_post_entry_rth_close():
    trade = _trade(
        entry_time="2026-12-08T16:27:00-05:00",
        exit_time="2026-12-09T16:30:00-05:00",
        entry_price=102, exit_price=95,
    )
    bars = {
        "2026-12-08": [_bar("2026-12-08 16:00", 100, 101, 99, 100)],
        "2026-12-09": [
            _bar("2026-12-09 09:31", 97, 98, 96, 97),
            _bar("2026-12-09 16:00", 97, 98, 94, 95),
        ],
    }
    result = attribution.measure_trade_path(trade, bars)
    assert result["first_close_return_pct"] == pytest.approx((95 / 102 - 1) * 100)


def test_zero_or_nonnumeric_initial_stop_never_fabricates_r(tmp_path):
    for stop in (0, "bad"):
        trade = _trade(
            entry_time="2026-12-08 10:18:06", exit_time="2026-12-08 10:30:40",
            metadata={"stop_loss": stop}, net_pnl_usd=-100,
        )
        result = attribution.enrich_trade(trade, tmp_path)
        assert result["planned_risk_usd"] is None
        assert result["net_r"] is None
        assert result["initial_stop_source"] == "MISSING_OR_INVALID"
