"""capital_flow 已结案 replay 的内容指纹去重契约。"""
import importlib.util
import json
import subprocess
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "capital_flow_daily_aggregate", ROOT / "scripts/capital_flow_daily_aggregate.py")
flow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flow)


@pytest.fixture(autouse=True)
def replay_inputs(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "capital_flow_replay_test", ROOT / "scripts/capital_flow_replay.py")
    replay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(replay)
    replay.FLOW_DAILY = tmp_path / "daily.jsonl"
    replay.FLOW_DAILY.write_text(json.dumps({
        "symbol": "US.TEST", "date": "2026-12-01", "large_in_flow": 10,
        "aggregated_at": "2026-12-02T07:00:00",
    }) + "\n")
    replay.SNAP_DB = tmp_path / "snapshots.db"
    with sqlite3.connect(replay.SNAP_DB) as conn:
        conn.execute("CREATE TABLE signal_snapshots "
                     "(symbol TEXT, trade_date TEXT, close_t0 REAL, close_t1 REAL)")
        conn.execute("INSERT INTO signal_snapshots VALUES ('US.TEST','2026-12-01',100,110)")
    monkeypatch.setattr(flow, "_replay_input_fingerprint", replay.input_fingerprint)
    monkeypatch.setattr(flow, "REPLAY_STATE", tmp_path / "state.json")
    monkeypatch.setattr(flow, "REPLAY_VERDICT", tmp_path / "verdict.json")
    flow.REPLAY_VERDICT.write_text('{}')
    return replay


@pytest.fixture
def successful_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: (
        calls.append(args) or subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")))
    return calls


def test_replay_runs_once_per_input_hash(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(flow, "REPLAY_STATE", tmp_path / "state.json")
    monkeypatch.setattr(flow, "REPLAY_VERDICT", tmp_path / "verdict.json")
    flow.REPLAY_VERDICT.write_text('{}')

    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: (
        calls.append(args) or subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")))

    assert flow.trigger_replay("hash-a") == 0
    assert flow.trigger_replay("hash-a") == 0
    assert len(calls) == 1
    assert flow.trigger_replay("hash-b") == 0
    assert len(calls) == 2
    assert json.loads(flow.REPLAY_STATE.read_text())["source_sha256"] == "hash-b"


def test_failed_replay_is_not_marked_done(tmp_path, monkeypatch):
    monkeypatch.setattr(flow, "REPLAY_STATE", tmp_path / "state.json")
    monkeypatch.setattr(flow, "REPLAY_VERDICT", tmp_path / "verdict.json")
    flow.REPLAY_VERDICT.write_text('{}')
    calls = []

    import subprocess

    def fail(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 7, stdout="", stderr="bad")

    monkeypatch.setattr(subprocess, "run", fail)
    assert flow.trigger_replay("hash-a") == 7
    assert not flow.REPLAY_STATE.exists()
    assert flow.trigger_replay("hash-a") == 7
    assert len(calls) == 2


def test_manual_call_without_fingerprint_keeps_legacy_behavior(tmp_path, monkeypatch):
    monkeypatch.setattr(flow, "REPLAY_STATE", tmp_path / "missing-state.json")
    monkeypatch.setattr(flow, "REPLAY_VERDICT", tmp_path / "verdict.json")
    flow.REPLAY_VERDICT.write_text('{}')
    calls = []

    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: (
        calls.append(args) or subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")))
    flow.trigger_replay()
    flow.trigger_replay()
    assert len(calls) == 2


def test_snapshot_maturity_invalidates_unchanged_source(replay_inputs, successful_calls):
    with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
        conn.execute("UPDATE signal_snapshots SET close_t1=NULL")
    assert flow.trigger_replay("same-source") == 0
    with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
        conn.execute("UPDATE signal_snapshots SET close_t1=110")
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 2


def test_snapshot_correction_without_count_change_invalidates(replay_inputs, successful_calls):
    assert flow.trigger_replay("same-source") == 0
    old = json.loads(flow.REPLAY_STATE.read_text())["replay_inputs_sha256"]
    with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
        conn.execute("UPDATE signal_snapshots SET close_t1=120")
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 2
    assert json.loads(flow.REPLAY_STATE.read_text())["replay_inputs_sha256"] != old


def test_daily_flow_change_invalidates_unchanged_raw_source(replay_inputs, successful_calls):
    assert flow.trigger_replay("same-source") == 0
    record = json.loads(replay_inputs.FLOW_DAILY.read_text())
    record["large_in_flow"] = -10
    replay_inputs.FLOW_DAILY.write_text(json.dumps(record) + "\n")
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 2


def test_non_consumed_generation_timestamp_does_not_invalidate(replay_inputs, successful_calls):
    assert flow.trigger_replay("same-source") == 0
    record = json.loads(replay_inputs.FLOW_DAILY.read_text())
    record["aggregated_at"] = "2026-12-03T07:00:00"
    replay_inputs.FLOW_DAILY.write_text(json.dumps(record) + "\n")
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 1


def test_legacy_source_only_state_cannot_skip(successful_calls):
    flow.REPLAY_STATE.write_text(json.dumps({"source_sha256": "same-source", "returncode": 0}))
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 1
    assert json.loads(flow.REPLAY_STATE.read_text())["replay_inputs_sha256"]


def test_unreadable_inputs_cannot_use_cached_success(replay_inputs, successful_calls):
    assert flow.trigger_replay("same-source") == 0
    old_state = flow.REPLAY_STATE.read_bytes()
    with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
        conn.execute("ALTER TABLE signal_snapshots RENAME TO unavailable_snapshots")
    assert flow.trigger_replay("same-source") == 1
    assert len(successful_calls) == 1
    assert flow.REPLAY_STATE.read_bytes() == old_state


def test_input_changes_during_replay_are_not_marked_done(replay_inputs, monkeypatch, capsys):
    def changing_replay(args, **kwargs):
        with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
            conn.execute("UPDATE signal_snapshots SET close_t1=120")
        return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", changing_replay)
    assert flow.trigger_replay("same-source") == 1
    assert not flow.REPLAY_STATE.exists()
    assert "回放期间输入已变化" in capsys.readouterr().err


def test_replay_code_change_invalidates_fingerprint(replay_inputs, tmp_path):
    code = tmp_path / "replay.py"
    code.write_text("revision-a")
    replay_inputs.__file__ = str(code)
    old = replay_inputs.input_fingerprint()
    code.write_text("revision-b")
    assert replay_inputs.input_fingerprint() != old


def test_input_read_failure_after_replay_does_not_mark_done(monkeypatch, successful_calls):
    fingerprints = iter(["before"])
    monkeypatch.setattr(flow, "_replay_input_fingerprint", lambda: next(fingerprints))
    assert flow.trigger_replay("same-source") == 1
    assert len(successful_calls) == 1
    assert not flow.REPLAY_STATE.exists()


def test_missing_verdict_does_not_skip_completed_state(successful_calls):
    assert flow.trigger_replay("same-source") == 0
    flow.REPLAY_VERDICT.unlink()
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 2


@pytest.mark.parametrize("missing_input", ["FLOW_DAILY", "SNAP_DB"])
@pytest.mark.parametrize("empty_events", [False, True])
def test_missing_input_cannot_reuse_success(replay_inputs, successful_calls, missing_input, empty_events):
    if empty_events:
        with sqlite3.connect(replay_inputs.SNAP_DB) as conn:
            conn.execute("UPDATE signal_snapshots SET close_t1=NULL")
    assert flow.trigger_replay("same-source") == 0
    old_state = flow.REPLAY_STATE.read_bytes()
    getattr(replay_inputs, missing_input).unlink()
    assert flow.trigger_replay("same-source") == 1
    assert len(successful_calls) == 1
    assert flow.REPLAY_STATE.read_bytes() == old_state


def test_bad_state_is_recomputed(successful_calls):
    flow.REPLAY_STATE.write_text("not json")
    assert flow.trigger_replay("same-source") == 0
    assert len(successful_calls) == 1
    assert json.loads(flow.REPLAY_STATE.read_text())["returncode"] == 0
