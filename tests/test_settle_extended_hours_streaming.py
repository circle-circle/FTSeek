"""settle_extended_hours 流式装载/聚合契约（DEB-20261212 性能批）。"""
import json
import sys
from pathlib import Path

import futu
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import scripts.settle_extended_hours as settle  # noqa: E402


def _settle(ret):
    return {
        "t0_close_ret_pct": ret,
        "mfe_pct": ret + 1,
        "capture_pct": 50.0,
        "holdout": {"d0_close_ret_pct": ret},
        "flip": {"initial_loss": ret < 0, "flipped": False},
    }


def _source_row(source, symbol, action, hhmm, age):
    row = {
        "symbol": symbol,
        "trade_date": "2026-01-02",
        "action": action,
        "hhmm_et": hhmm,
        "quote_age_seconds": age,
    }
    if source == "premarket_exit":
        row["in_premarket_window"] = True
    else:
        row["in_afterhours_window"] = True
    return row


def test_aggregate_accepts_one_shot_iterator_and_preserves_values():
    rows = [
        {"_source": "premarket_exit", "trade_date": "2026-01-02",
         "symbol": "US.A", "action": "tighten", "settle": _settle(2.0)},
        {"_source": "premarket_exit", "trade_date": "2026-01-02",
         "symbol": "US.A", "action": "tighten", "settle": _settle(2.0)},
        {"_source": "afterhours_exit", "trade_date": "2026-01-02",
         "symbol": "US.B", "action": "tighten", "settle": _settle(-1.0)},
    ]
    assert settle._aggregate(iter(rows)) == {
        "premarket_exit:tighten": {
            "n": 2, "positive_share": 1.0, "avg_t0_close_ret": 2.0,
            "avg_best_holdout_ret": 2.0, "avg_mfe": 3.0,
            "avg_capture_pct": 50.0, "initial_loss_n": 0, "flip_rate": None,
        },
        "afterhours_exit:tighten": {
            "n": 1, "positive_share": 0.0, "avg_t0_close_ret": -1.0,
            "avg_best_holdout_ret": -1.0, "avg_mfe": 0.0,
            "avg_capture_pct": 50.0, "initial_loss_n": 1, "flip_rate": 0.0,
        },
    }
    assert settle._aggregate(iter(rows), by_position=True)["premarket_exit:tighten"]["n"] == 1


def test_main_streams_sources_and_keeps_report_contract(tmp_path, monkeypatch):
    pre = tmp_path / "pre.jsonl"
    after = tmp_path / "after.jsonl"
    out = tmp_path / "settled.jsonl"
    report_path = tmp_path / "latest.json"

    old = _source_row("premarket_exit", "US.OLD", "tighten", 925, 20)
    new = _source_row("afterhours_exit", "US.NEW", "SL_BREAKEVEN", 1800, 130)
    outside = _source_row("premarket_exit", "US.OLD", "tighten", 955, 20)
    pre.write_text("\n".join(map(json.dumps, [old, outside])) + "\nnot-json\n")
    after.write_text(json.dumps(new) + "\n")

    old_record = {
        "source": "premarket_exit", "symbol": "US.OLD", "trade_date": "2026-01-02",
        "hhmm_et": 925, "action": "tighten", "settle": _settle(2.0),
    }
    out.write_text(json.dumps(old_record) + "\n")

    monkeypatch.setattr(settle, "SOURCES", [("premarket_exit", pre), ("afterhours_exit", after)])
    monkeypatch.setattr(settle, "SETTLE_OUT", out)
    monkeypatch.setattr(settle, "REPORT", report_path)
    monkeypatch.setattr(settle, "_load_rows", lambda: (_ for _ in ()).throw(
        AssertionError("main must not materialize all source rows")))
    monkeypatch.setattr(settle, "settle_row", lambda row, ctx: _settle(-1.0))

    class _Ctx:
        def close(self):
            return None

    monkeypatch.setattr(futu, "OpenQuoteContext", lambda **kwargs: _Ctx())
    monkeypatch.setattr(sys, "argv", ["settle_extended_hours.py", "--days", "10000"])
    settle.main()

    report = json.loads(report_path.read_text())
    written = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(written) == 2
    assert report["newly_settled"] == 2 - 1
    assert report["total_settled"] == 2
    assert report["out_of_window_skipped"] == 1
    assert report["b21_exec_settled_n"] == 2
    assert report["b21_exec_settled_pos_n"] == 2
    assert report["b22_exec_aged_n"] == 3
    assert report["b22_exec_aged_pos_n"] == 2
    assert report["b22_aged_by_bucket"] == {">120s": 1, "<=30s": 2}
    assert report["ledger"]["premarket_exit:tighten"]["avg_t0_close_ret"] == 2.0
    assert report["ledger"]["afterhours_exit:SL_BREAKEVEN"]["avg_t0_close_ret"] == -1.0
    assert report["ledger_by_position"]["premarket_exit:tighten"]["n"] == 1


def test_settled_iterator_skips_bad_lines_without_reading_whole_file(tmp_path, monkeypatch):
    path = tmp_path / "settled.jsonl"
    path.write_text('{"source":"premarket_exit"}\n[]\ninvalid\n')
    monkeypatch.setattr(settle, "SETTLE_OUT", path)
    assert list(settle._iter_settled_records()) == [{"source": "premarket_exit"}]
