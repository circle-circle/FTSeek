"""cf_pullback combined: target 日期 / 空日 v1 / 按日幂等 / 原子写 (DEB-20261212 §11.1E)。"""
import json
import sys
from datetime import datetime

import pytest

import scripts.cf_pullback_limit_replay as replay


def _row(symbol, date):
    return {
        "date": date, "symbol": symbol, "entry_archetype": "PULLBACK_LIMIT",
        "status": "no_bars", "actual_executed": False, "actual_net": 0.0,
        "cf_pnl": None, "chase_cap_violated": False, "actual_exit_reason": None,
    }


def _setup(tmp_path, monkeypatch, dates=("2026-12-10", "2026-12-11"), empty=()):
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
        if date in empty:
            return [], [], True, []
        symbol = "US.LATEST" if date == "2026-12-11" else "US.OLD"
        return [_row(symbol, date)], [], True, []

    monkeypatch.setattr(replay, "build_rows", fake_build_rows)
    monkeypatch.setattr(replay, "_dates_in_range", lambda *_args: list(dates))
    monkeypatch.setattr(replay, "summarize_v2", lambda rows, pairs: {"n_rows": len(rows)})
    return outputs, calls


def _run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["prog", *args])
    replay.main()


def _jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_with_latest_reuses_target_rows_and_keeps_both_outputs(tmp_path, monkeypatch):
    outputs, calls = _setup(tmp_path, monkeypatch)
    _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert calls == ["2026-12-10", "2026-12-11"]
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    v2 = json.loads(outputs["OUT_V2_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-11"
    assert v1["summary"]["schema"] == "v2"
    assert v1["summary"]["n_instructions_with_archetype"] == 1
    assert v1["rows"][0]["symbol"] == "US.LATEST"
    assert v1["rows"][0]["date"] == "2026-12-11"
    assert [r["symbol"] for r in v2["rows"]] == ["US.OLD", "US.LATEST"]
    assert len(_jsonl(outputs["OUT_JSONL"])) == 1
    assert len(_jsonl(outputs["OUT_V2_JSONL"])) == 2


def test_rerun_is_idempotent_and_preserves_other_dates(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    outputs["OUT_JSONL"].write_text(
        json.dumps(_row("US.OTHER", "2026-12-09")) + "\n"
        + json.dumps(_row("US.STALE", "2026-12-11")) + "\n"
        + json.dumps(_row("US.STALE2", "2026-12-11")) + "\n")
    for _ in range(2):
        _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    rows = _jsonl(outputs["OUT_JSONL"])
    assert [r["symbol"] for r in rows if r["date"] == "2026-12-09"] == ["US.OTHER"]
    target = [r for r in rows if r["date"] == "2026-12-11"]
    assert len(target) == 1 and target[0]["symbol"] == "US.LATEST"
    assert len(_jsonl(outputs["OUT_V2_JSONL"])) == 2


def test_empty_target_not_in_window_builds_once_and_emits_empty_v1(tmp_path, monkeypatch):
    outputs, calls = _setup(tmp_path, monkeypatch, dates=("2026-12-10",), empty=("2026-12-11",))
    _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert calls == ["2026-12-10", "2026-12-11"]
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-11"
    assert v1["summary"]["n_instructions_with_archetype"] == 0
    assert v1["rows"] == []
    assert outputs["OUT_JSONL"].read_text() == ""
    assert [r["date"] for r in _jsonl(outputs["OUT_V2_JSONL"])] == ["2026-12-10"]


def test_empty_target_already_built_is_not_rebuilt(tmp_path, monkeypatch):
    outputs, calls = _setup(tmp_path, monkeypatch, empty=("2026-12-11",))
    _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert calls == ["2026-12-10", "2026-12-11"]
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-11" and v1["rows"] == []


def test_default_target_is_yesterday_not_max_rows_date(tmp_path, monkeypatch):
    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 13, 0, 0)

    monkeypatch.setattr(replay, "datetime", FakeDatetime)
    outputs, calls = _setup(tmp_path, monkeypatch, dates=("2026-12-10",), empty=("2026-12-12",))
    _run(monkeypatch, "--from-date", "2026-09-08", "--with-latest")
    assert calls == ["2026-12-10", "2026-12-12"]
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-12" and v1["rows"] == []


def test_multi_window_without_with_latest_does_not_emit_v1(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    _run(monkeypatch, "--from-date", "2026-09-08")
    assert not outputs["OUT_LATEST"].exists()
    assert not outputs["OUT_JSONL"].exists()


def test_malformed_existing_jsonl_fails_closed(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    old = json.dumps(_row("US.OTHER", "2026-12-09")) + "\n{bad json\n"
    outputs["OUT_JSONL"].write_text(old)
    outputs["OUT_LATEST"].write_text('{"old": true}')
    with pytest.raises(ValueError, match="malformed JSONL"):
        _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert outputs["OUT_JSONL"].read_text() == old
    assert outputs["OUT_LATEST"].read_text() == '{"old": true}'
    assert not list(tmp_path.glob(".*.tmp"))


def test_existing_row_missing_date_fails_closed(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    old = json.dumps({"symbol": "US.NO_DATE"}) + "\n"
    outputs["OUT_JSONL"].write_text(old)
    with pytest.raises(ValueError, match="missing/invalid date"):
        _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert outputs["OUT_JSONL"].read_text() == old


def test_current_row_missing_date_fails_closed(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="missing/mismatched date"):
        replay._write_single_day_outputs(
            "2026-12-11", [{"symbol": "US.NO_DATE"}],
            {"actual_net_sum": 0.0, "cf_net_sum": 0.0}, False)
    assert not outputs["OUT_JSONL"].exists()
    assert not outputs["OUT_LATEST"].exists()


def test_atomic_failure_preserves_old_file_and_cleans_tmp(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    outputs["OUT_JSONL"].write_text(json.dumps(_row("US.OLD", "2026-12-11")) + "\n")
    outputs["OUT_LATEST"].write_text('{"old": true}')
    old_jsonl = outputs["OUT_JSONL"].read_bytes()
    old_latest = outputs["OUT_LATEST"].read_bytes()
    real_write = replay._atomic_write_text

    def fail_jsonl(path, text):
        if path == outputs["OUT_JSONL"]:
            raise RuntimeError("disk full")
        return real_write(path, text)

    monkeypatch.setattr(replay, "_atomic_write_text", fail_jsonl)
    with pytest.raises(RuntimeError, match="disk full"):
        _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert outputs["OUT_JSONL"].read_bytes() == old_jsonl
    assert outputs["OUT_LATEST"].read_bytes() == old_latest
    assert not list(tmp_path.glob(".*.tmp"))


def test_latest_failure_after_v1_is_recoverable_by_rerun(tmp_path, monkeypatch):
    outputs, _calls = _setup(tmp_path, monkeypatch)
    outputs["OUT_LATEST"].write_text('{"old": true}')
    real_write = replay._atomic_write_text
    state = {"failed": False}

    def fail_latest_once(path, text):
        if path == outputs["OUT_LATEST"] and not state["failed"]:
            state["failed"] = True
            raise RuntimeError("latest write failed")
        return real_write(path, text)

    monkeypatch.setattr(replay, "_atomic_write_text", fail_latest_once)
    with pytest.raises(RuntimeError, match="latest write failed"):
        _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    assert outputs["OUT_LATEST"].read_text() == '{"old": true}'
    assert len(_jsonl(outputs["OUT_JSONL"])) == 1
    # 双文件整体非原子：v1 已更新、latest 仍旧；重跑幂等恢复 latest，不重复 v1。
    _run(monkeypatch, "--from-date", "2026-09-08", "--to-date", "2026-12-11", "--with-latest")
    v1 = json.loads(outputs["OUT_LATEST"].read_text())
    assert v1["summary"]["date"] == "2026-12-11"
    assert len(_jsonl(outputs["OUT_JSONL"])) == 1
