"""cf_pullback 多日窗口复用最新一天产 v1：build_rows 每日照例只一次。"""
import json
import sys

import scripts.cf_pullback_limit_replay as replay


def _row(symbol):
    return {
        "symbol": symbol, "entry_archetype": "PULLBACK_LIMIT", "status": "no_bars",
        "actual_executed": False, "actual_net": 0.0, "cf_pnl": None,
        "chase_cap_violated": False, "actual_exit_reason": None,
    }


def _setup(tmp_path, monkeypatch):
    db = tmp_path / "trades.db"
    db.write_text("")
    outputs = {name: tmp_path / name for name in [
        "OUT_V2_JSONL", "OUT_V2_LATEST", "OUT_JSONL", "OUT_LATEST"]}
    for name, path in outputs.items():
        monkeypatch.setattr(replay, name, path)
    monkeypatch.setattr(replay, "DB", db)
    calls = []

    def fake_build_rows(_db, date):
        calls.append(date)
        symbol = "US.LATEST" if date == "2026-12-11" else "US.OLD"
        return [_row(symbol)], [], True, []

    monkeypatch.setattr(replay, "build_rows", fake_build_rows)
    monkeypatch.setattr(replay, "_dates_in_range", lambda *_args: ["2026-12-10", "2026-12-11"])
    monkeypatch.setattr(replay, "summarize_v2", lambda rows, pairs: {"n_rows": len(rows)})
    return outputs, calls


def test_with_latest_reuses_latest_rows_and_keeps_both_outputs(tmp_path, monkeypatch):
    outputs, calls = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["prog", "--from-date", "2026-09-08", "--with-latest"])
    replay.main()
    assert calls == ["2026-12-10", "2026-12-11"]
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    v2 = json.loads(outputs["OUT_V2_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-11"
    assert v1["summary"]["schema"] == "v2"
    assert v1["summary"]["n_instructions_with_archetype"] == 1
    assert v1["rows"][0]["symbol"] == "US.LATEST"
    assert [r["symbol"] for r in v2["rows"]] == ["US.OLD", "US.LATEST"]
    assert len(outputs["OUT_JSONL"].read_text().splitlines()) == 1
    assert len(outputs["OUT_V2_JSONL"].read_text().splitlines()) == 2


def test_multi_window_without_with_latest_does_not_emit_v1(tmp_path, monkeypatch):
    outputs, calls = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["prog", "--from-date", "2026-09-08"])
    replay.main()
    assert not outputs["OUT_LATEST"].exists()
    assert not outputs["OUT_JSONL"].exists()
