"""auto_adjudicate 本次执行证据与陈旧 verdict 防线。"""
import fcntl
import hashlib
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


# ── DEB-20261212 §11.1C: 并发锁 / run_id / artifact hash / 自身 receipt / gaps ──

def test_lock_contention_returns_1_without_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "OUT_LATEST", tmp_path / "out.json")
    lock = open(tmp_path / ".auto_adjudicate.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        monkeypatch.setattr(aa, "pending_adjudications", lambda: (_ for _ in ()).throw(
            AssertionError("持锁竞争时不得执行")))
        assert aa.main(["--execute", "--json-only"]) == 1
        assert not (tmp_path / "out.json").exists()
        assert not (tmp_path / "auto_adjudicate_receipt.json").exists()
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def test_main_writes_atomic_receipt_bound_to_report(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(aa, "OUT_LATEST", tmp_path / "out.json")
    monkeypatch.setattr(aa, "pending_adjudications", lambda: [])
    assert aa.main(["--json-only"]) == 0
    report = json.loads(aa.OUT_LATEST.read_text())
    receipt = json.loads((tmp_path / "auto_adjudicate_receipt.json").read_text())
    assert report["run_id"] and receipt["run_id"] == report["run_id"]
    assert receipt["report_sha256"] == hashlib.sha256(aa.OUT_LATEST.read_bytes()).hexdigest()
    assert receipt["exit_code"] == 0 and receipt["activation_ready"] is False
    assert receipt["started_at"] and receipt["finished_at"]
    assert report["activation_ready"] is False


def test_dry_writes_no_report_no_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "OUT_LATEST", tmp_path / "out.json")
    monkeypatch.setattr(aa, "pending_adjudications", lambda: [])
    assert aa.main(["--dry", "--json-only"]) == 0
    assert not (tmp_path / "out.json").exists()
    assert not (tmp_path / "auto_adjudicate_receipt.json").exists()


def test_execute_binds_artifact_sha256_not_only_mtime(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    artifact = tmp_path / "verdict.json"
    started = time.time() - 100
    _write_artifact(artifact, mtime=started + 1)
    row = {"id": "x", "eval_script": "scripts/example.py", "status": "READY",
           "needs_adjudication": True}
    monkeypatch.setattr(aa, "get_spec", lambda _id: type("Spec", (), {
        "verdict_artifact": str(artifact), "source": "t", "metric": "m",
        "control": "c", "min_effect": None, "sample_gates": None, "known_gap": None})())
    monkeypatch.setattr(aa, "_run_script", lambda *_a: {
        "rc": 0, "started_at": started, "stderr_tail": "", "stdout_tail": ""})
    out = aa.evaluate([row], execute=True)
    ev = out["items"][0]["artifact_evidence"]
    assert ev["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert ev["mtime"] == artifact.stat().st_mtime


def test_gaps_listed_but_not_execution_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "REPO", tmp_path)
    monkeypatch.setattr(aa, "get_spec", lambda _id: None)
    sc = tmp_path / "scripts" / "example.py"
    sc.parent.mkdir(parents=True)
    sc.write_text("# collector only\n")
    rows = [
        {"id": "no_script", "eval_script": None, "status": "READY", "needs_adjudication": True},
        {"id": "no_spec", "eval_script": "scripts/example.py", "status": "READY",
         "needs_adjudication": True},
    ]
    out = aa.evaluate(rows)
    assert out["summary"]["failed"] == 0 and out["summary"]["ok"] is True
    assert {(g["id"], g["gap"]) for g in out["gaps"]} == {
        ("no_script", "NO_EVAL_SCRIPT"), ("no_script", "NO_SPEC"),
        ("no_spec", "COLLECTOR_ONLY"), ("no_spec", "NO_SPEC")}
    assert out["activation_ready"] is False
