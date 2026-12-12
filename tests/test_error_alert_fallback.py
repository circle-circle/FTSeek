"""error_alert 条件兜底：健康不重复、失鲜接管、暂停不复活。"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import scripts.error_alert_fallback as fb


def _db(path: Path, rows):
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE executions (
        id TEXT, job_id TEXT, source TEXT, process_id TEXT, pid INTEGER,
        process_started_at INTEGER, status TEXT, claimed_at TEXT, started_at TEXT,
        finished_at TEXT, error TEXT, handoff_pending INTEGER, handoff_started_at REAL,
        delivery_outcome TEXT, scheduled_instant TEXT, progress_at TEXT)""")
    for i, row in enumerate(rows):
        conn.execute("INSERT INTO executions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            str(i), row["job_id"], "builtin", "p", 1, 1, row["status"], "",
            "", row["finished_at"], row.get("error"), 0, None,
            row.get("delivery_outcome", "suppressed"), "", None))
    conn.commit()
    conn.close()


def _jobs(path: Path, enabled=True):
    path.write_text(json.dumps([{"id": "alert", "enabled": enabled}]))


def test_fresh_completed_receipt_skips_business_scan(tmp_path, monkeypatch):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "completed",
              "finished_at": (now - timedelta(seconds=30)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("healthy Hermes must not duplicate full scan")))
    assert fb.main(["--job-id", "alert", "--db", str(db), "--jobs", str(jobs)]) == 0


def test_stale_receipt_runs_fallback_once(tmp_path, monkeypatch):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "completed",
              "finished_at": (now - timedelta(hours=2)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    calls = []
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: calls.append(kwargs) or 0)
    assert fb.main(["--job-id", "alert", "--db", str(db), "--jobs", str(jobs), "--dry-run"]) == 0
    assert calls == [{"dry_run": True}]


def test_failed_receipt_runs_fallback(tmp_path, monkeypatch):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "failed", "error": "boom",
              "finished_at": (now - timedelta(seconds=10)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: 0)
    assert fb.main(["--job-id", "alert", "--db", str(db), "--jobs", str(jobs), "--dry-run"]) == 0


def test_intentional_pause_does_not_reactivate(tmp_path, monkeypatch):
    jobs = tmp_path / "jobs.json"
    _jobs(jobs, enabled=False)
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("paused job must not be reactivated")))
    assert fb.main(["--job-id", "alert", "--db", str(tmp_path / "missing.db"),
                    "--jobs", str(jobs)]) == 0


def test_missing_receipt_db_runs_fallback(tmp_path, monkeypatch):
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: 0)
    assert fb.main(["--job-id", "alert", "--db", str(tmp_path / "missing.db"),
                    "--jobs", str(jobs), "--dry-run"]) == 0
