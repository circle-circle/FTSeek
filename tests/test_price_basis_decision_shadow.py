"""Contracts for the record-only QFQ/NONE decision-basis shadow."""
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import price_basis_decision_shadow as shadow


ET = ZoneInfo("America/New_York")
AS_OF = datetime.now(ET).date().isoformat()


def _previous_trading_day():
    return datetime.strptime(shadow._previous_trading_day(AS_OF), "%Y-%m-%d").date()


def _bars(close, half_range):
    """30 valid daily bars ending on the expected previous trading day."""
    days = []
    day = _previous_trading_day()
    while len(days) < 30:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    return [{
        "time": day.isoformat(), "open": close, "high": close + half_range,
        "low": close - half_range, "close": close, "volume": 1000,
    } for day in days]


def _meta(basis):
    return {"basis": basis, "autype": basis, "source": "fixture",
            "as_of": _previous_trading_day().isoformat(), "fetched_at": 1.0,
            "price_unit": "USD/share"}


def _horizon():
    return {"short": {
        "rr_ratio": 2.0,
        "vol_buckets": {
            "low": {"atr_pct_max": 0.015, "sl_multiplier": 1.2, "sl_floor_pct": 2.0,
                    "sl_ceil_pct": 2.5, "tp_multiplier": 2.0, "short_widen_pct": 0.2},
            "medium": {"atr_pct_max": 0.035, "sl_multiplier": 1.5, "sl_floor_pct": 2.5,
                       "sl_ceil_pct": 4.5, "tp_multiplier": 1.8, "short_widen_pct": 0.3},
            "high": {"atr_pct_max": 0.08, "sl_multiplier": 1.5, "sl_floor_pct": 3.5,
                     "sl_ceil_pct": 5.0, "tp_multiplier": 1.5, "short_widen_pct": 0.5},
            "extreme": {"atr_pct_max": 999.0, "sl_multiplier": 1.2, "sl_floor_pct": 3.5,
                        "sl_ceil_pct": 5.0, "tp_multiplier": 1.5, "short_widen_pct": 0.8},
        },
    }}


def _target():
    return {"symbol": "US.TEST", "positions": [], "candidates": [{
        "id": 7, "symbol": "US.TEST", "direction": "BUY", "horizon": "short",
        "entry_price": 90.0, "decision_id": "DA-fixture",
    }]}


def test_qfq_none_fixture_changes_knife_bucket_and_sl_tp():
    # Same economic series at two scales: raw prev_close=100/ATR=4 vs QFQ=50/ATR=2.
    record = shadow.build_shadow_record(
        _target(), {"price": 90.0, "bid": 89.9, "ask": 90.0, "timestamp": 1.0},
        (_bars(50.0, 1.0), _meta("QFQ")), (_bars(100.0, 2.0), _meta("NONE")),
        _horizon(), AS_OF, "fixture-run")

    qfq, none = record["arms"]["QFQ"], record["arms"]["NONE"]
    assert qfq["prev_close"] == 50.0 and none["prev_close"] == 100.0
    assert qfq["atr"] == 2.0 and none["atr"] == 4.0
    assert qfq["decision"]["knife_gate_triggered"] is False
    assert none["decision"]["knife_gate_triggered"] is True
    assert qfq["decision"]["vol_bucket"] == "medium"
    assert none["decision"]["vol_bucket"] == "high"
    assert qfq["decision"]["stop_loss"] != none["decision"]["stop_loss"]
    assert qfq["decision"]["take_profit"] != none["decision"]["take_profit"]
    assert record["comparison"]["knife_gate_changed"] is True
    assert record["comparison"]["vol_bucket_changed"] is True
    assert record["units"]["prices_atr_sl_tp"] == "USD/share"
    assert record["units"]["atr_pct"] == "fraction"


def test_none_missing_is_unknown_and_never_backfilled_from_qfq():
    record = shadow.build_shadow_record(
        _target(), {"price": 90.0, "ask": 90.0},
        (_bars(50.0, 1.0), _meta("QFQ")), (None, shadow._unknown_metadata("NONE quota", "NONE")),
        _horizon(), AS_OF, "fixture-run")

    none = record["arms"]["NONE"]
    assert none["status"] == "UNKNOWN"
    assert none["basis"] == "UNKNOWN"
    assert none["prev_close"] is None and none["atr"] is None
    assert none["decision"]["knife_gate_triggered"] is None
    assert none["decision"]["vol_bucket"] is None
    assert none["decision"]["stop_loss"] is None
    assert record["arms"]["QFQ"]["prev_close"] == 50.0
    assert record["comparison"]["prev_close_diff_pct"] is None
    assert record["comparison"]["knife_gate_changed"] is None


def test_none_quota_breaker_returns_unknown_without_qfq_fallback(tmp_path):
    class Provider:
        _connected = True
        _quote_ctx = object()

        def _daily_quota_before(self):
            return {"action": "fallback"}

        def get_daily_kline_with_basis(self, *_args, **_kwargs):
            pytest.fail("NONE quota failure must not fetch QFQ")

    cache = tmp_path / "daily_kline_none_v1.json"
    fetcher = shadow.BasisFetcher(Provider(), cache, AS_OF)
    bars, metadata = fetcher.none("US.TEST")

    assert bars is None
    assert metadata["basis"] == "UNKNOWN"
    assert metadata["requested_basis"] == "NONE"
    assert "quota breaker" in metadata["unknown_reason"]
    assert fetcher.telemetry["quota_breaker_fallbacks"]["NONE"] == 1
    assert fetcher.telemetry["daily_bar_api_calls"]["QFQ"] == 0
    assert not cache.exists()
    assert cache.name != "daily_kline_v1.json"


def _make_db(path: Path):
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE trade_records (
      id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
      entry_time TEXT, decision_id TEXT, source_type TEXT, exit_price REAL, exit_time TEXT);
    CREATE TABLE playbook_instructions (
      id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT, entry_price REAL,
      stop_loss REAL, take_profit REAL, horizon TEXT, decision_id TEXT,
      skip_reason TEXT, executed INTEGER);
    """)
    conn.execute("INSERT INTO trade_records VALUES (1,'US.AAPL','LONG',100,'2027-01-01','D1','PLAYBOOK_SIM',NULL,NULL)")
    conn.execute("INSERT INTO playbook_instructions VALUES (2,?,'US.MSFT','BUY',90,87,95,'short','D2',NULL,0)", (AS_OF,))
    conn.commit()
    conn.close()


def test_dry_run_has_zero_writes_and_constructs_no_market_fetcher(tmp_path, monkeypatch, capsys):
    db = tmp_path / "scope.db"
    output = tmp_path / "nested" / "shadow.jsonl"
    none_cache = tmp_path / "nested" / "none.json"
    _make_db(db)
    monkeypatch.setattr(shadow, "BasisFetcher", lambda *_args: pytest.fail("dry-run constructed market fetcher"))
    before = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}

    assert shadow.main(["--dry-run", "--db", str(db), "--output", str(output),
                        "--none-cache", str(none_cache)]) == 0

    after = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}
    assert after == before
    assert not output.exists() and not none_cache.exists()
    payload = json.loads(capsys.readouterr().out)
    assert payload["writes"] == 0 and payload["new_market_data_requests"] == 0
    assert payload["selected_symbols"] == 2


def test_shadow_does_not_call_live_decision_functions(monkeypatch):
    from app.data.market_data_router import MarketDataRouter
    from app.playbook.pipeline_parts import auto_execute_flow

    def forbidden(*_args, **_kwargs):
        raise AssertionError("live decision path called")

    monkeypatch.setattr(auto_execute_flow, "run_playbook_auto_execute", forbidden)
    monkeypatch.setattr(MarketDataRouter, "get_full_market_context", forbidden)
    monkeypatch.setattr(MarketDataRouter, "get_daily_bars", forbidden)

    record = shadow.build_shadow_record(
        _target(), {"price": 90.0, "ask": 90.0},
        (_bars(50.0, 1.0), _meta("QFQ")), (_bars(100.0, 2.0), _meta("NONE")),
        _horizon(), AS_OF, "fixture-run")
    assert record["counterfactual_only"] is True
    assert record["comparison"]["vol_bucket_changed"] is True
