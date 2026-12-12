"""capital_flow 已结案 replay 的内容指纹去重契约。"""
import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "capital_flow_daily_aggregate", ROOT / "scripts/capital_flow_daily_aggregate.py")
flow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flow)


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
