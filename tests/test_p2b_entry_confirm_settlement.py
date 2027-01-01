"""Entry-confirm settlement must not mix raw entry/SL/TP with adjusted daily bars."""
import json

import pytest

from scripts.p2b_entry_confirm_settlement import load_bars, settle


def _bar(basis=None):
    bar = {"time": "2026-11-19", "open": 217.0, "high": 218.0,
           "low": 216.0, "close": 217.24875}
    if basis:
        bar["basis"] = basis
    return bar


def test_sndk_split_legacy_fake_return_becomes_unknown():
    entry = 1737.99
    assert (entry - 217.24875) / entry == pytest.approx(0.875)
    result = settle("SELL_SHORT", entry, 1800.0, 1600.0,
                    _bar("QFQ"), 5000.0)
    assert result["status"] == "UNKNOWN"
    assert result["basis_status"] == "basis_mismatch"
    assert result["r_close_pct"] is None
    assert result["r_path_pct"] is None


def test_none_basis_retains_absolute_settlement():
    result = settle("BUY", 100.0, 95.0, 110.0,
                    {"time": "2026-12-01", "open": 100.0, "high": 106.0,
                     "low": 99.0, "close": 105.0, "basis": "NONE"}, 5000.0)
    assert result["status"] == "KNOWN"
    assert result["r_close_pct"] == pytest.approx(4.9204)


def test_load_bars_legacy_metadata_is_unknown(tmp_path):
    path = tmp_path / "daily.json"
    path.write_text(json.dumps({"symbols": {"US.SNDK": {
        "bars": [_bar()], "fetched_at": 1.0}}}))
    loaded = load_bars(path)
    assert loaded["US.SNDK"]["_basis"]["basis"] == "UNKNOWN"
    assert loaded["US.SNDK"]["2026-11-19"]["close"] == 217.24875
