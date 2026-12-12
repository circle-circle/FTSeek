"""auto_adjudicate 本次执行证据与陈旧 verdict 防线。"""
import json
import os
import time

import scripts.auto_adjudicate as aa


def _row(script="scripts/example.py"):
    return {"id": "x", "eval_script": script, "status": "READY"}


def _write_artifact(path, verdict="PASS", mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"verdict": verdict}))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_execute_failure_has_priority_over_old_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    artifact = tmp_path / "verdict.json"
    _write_artifact(artifact, mtime=time.time())
    assert aa._classify(_row(), str(artifact), {"rc": 7}, execute=True) == "SCRIPT_FAILED"


def test_execute_rc_zero_cannot_use_stale_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    artifact = tmp_path / "verdict.json"
    started = time.time()
    _write_artifact(artifact, mtime=started - 100)
    assert aa._classify(
        _row(), str(artifact), {"rc": 0, "started_at": started}, execute=True
    ) == "STALE_VERDICT_ARTIFACT"


def test_execute_rc_zero_accepts_fresh_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    artifact = tmp_path / "verdict.json"
    started = time.time() - 100
    _write_artifact(artifact, mtime=started + 1)
    assert aa._classify(
        _row(), str(artifact), {"rc": 0, "started_at": started}, execute=True
    ) == "VERDICT_ARTIFACT"


def test_read_only_keeps_legacy_artifact_semantics(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    artifact = tmp_path / "verdict.json"
    _write_artifact(artifact, mtime=1.0)
    assert aa._classify(_row(), str(artifact), None, execute=False) == "VERDICT_ARTIFACT"


def test_main_returns_nonzero_for_failed_execution(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    monkeypatch.setattr(aa, "OUT_LATEST", tmp_path / "out.json")
    script = tmp_path / "scripts/example.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    artifact = tmp_path / "verdict.json"
    _write_artifact(artifact)
    monkeypatch.setattr(aa, "pending_adjudications", lambda: [
        {"id": "x", "eval_script": "scripts/example.py", "needs_adjudication": True,
         "status": "READY", "n": 1, "min_n": 1}])
    monkeypatch.setattr(aa, "get_spec", lambda _id: type("Spec", (), {
        "verdict_artifact": str(artifact), "source": "test", "metric": "m",
        "control": "c", "min_effect": None, "sample_gates": None, "known_gap": None})())
    monkeypatch.setattr(aa, "_run_script", lambda *_args: {"rc": 9, "started_at": time.time(),
                                                          "stderr_tail": "boom", "stdout_tail": ""})
    assert aa.main(["--execute", "--json-only"]) == 1
    saved = json.loads(aa.OUT_LATEST.read_text())
    assert saved["summary"]["failed"] == 1 and saved["summary"]["ok"] is False
    assert saved["items"][0]["classification"] == "SCRIPT_FAILED"
    assert not (tmp_path / "out.tmp").exists()
