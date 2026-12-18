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
            str(i), row["job_id"], "builtin", "p", 1, 1, row["status"],
            row.get("claimed_at", ""), row.get("started_at", ""),
            row.get("finished_at"), row.get("error"), 0, None,
            row.get("delivery_outcome", "suppressed"),
            row.get("scheduled_instant", ""), row.get("progress_at")))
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
    assert fb.main(["--job-id", "alert", "--db", str(db), "--jobs", str(jobs),
                    "--state", str(tmp_path / "missing-alert-state.json"),
                    "--logs-dir", str(tmp_path / "logs"), "--dry-run"]) == 0
    assert len(calls) == 1 and calls[0]["dry_run"] is True


def test_failed_receipt_runs_fallback(tmp_path, monkeypatch):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "failed", "error": "boom",
              "finished_at": (now - timedelta(seconds=10)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    monkeypatch.setattr("scripts.error_alert.run", lambda **kwargs: 0)
    assert fb.main(["--job-id", "alert", "--db", str(db), "--jobs", str(jobs),
                    "--state", str(tmp_path / "missing-alert-state.json"),
                    "--logs-dir", str(tmp_path / "logs"), "--dry-run"]) == 0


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
                    "--jobs", str(jobs), "--state", str(tmp_path / "missing-alert-state.json"),
                    "--logs-dir", str(tmp_path / "logs"), "--dry-run"]) == 0


# ── DEB-20261212 §11.1B: 15-min SLO 相位 / hung / delivery 故障注入 ──

def _health_at(db, jobs, now):
    return fb.health("alert", now=now, db_path=db, jobs_path=jobs)


def test_phase_15min_slo_detects_first_missed_tick(tmp_path):
    """last success :00 → system :04 健康; :15 missed → :19 检出 (missed 后 4min)。"""
    db = tmp_path / "exec.db"
    t0 = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
    _db(db, [{"job_id": "alert", "status": "completed", "finished_at": t0.isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    assert _health_at(db, jobs, t0 + timedelta(minutes=4))["state"] == "healthy"
    assert _health_at(db, jobs, t0 + timedelta(minutes=14))["state"] == "healthy"
    st = _health_at(db, jobs, t0 + timedelta(minutes=19))
    assert st["state"] == "degraded" and st["reason"] == "receipt_stale"


def test_fresh_running_does_not_mask_stale_completed(tmp_path):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [
        {"job_id": "alert", "status": "completed",
         "finished_at": (now - timedelta(minutes=20)).isoformat()},
        {"job_id": "alert", "status": "running",
         "started_at": (now - timedelta(seconds=30)).isoformat(),
         "finished_at": None},
    ])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    st = _health_at(db, jobs, now)
    assert st["state"] == "degraded" and st["reason"] == "receipt_stale"


def test_newer_hung_running_degrades_even_with_fresh_completed(tmp_path):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [
        {"job_id": "alert", "status": "completed",
         "finished_at": (now - timedelta(minutes=5)).isoformat()},
        {"job_id": "alert", "status": "running",
         "claimed_at": (now - timedelta(seconds=240)).isoformat(),
         "started_at": (now - timedelta(seconds=240)).isoformat(),
         "finished_at": None},
    ])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    st = _health_at(db, jobs, now)
    assert st["state"] == "degraded" and st["reason"] == "active_hung:running"


def test_older_hung_active_not_masked_by_newer_fresh_active(tmp_path):
    """预注册：不存在更新的 active 超 180s；较新 fresh active 不得掩盖另一条 hung。"""
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [
        {"job_id": "alert", "status": "completed",
         "finished_at": (now - timedelta(minutes=5)).isoformat()},
        {"job_id": "alert", "status": "running",
         "started_at": (now - timedelta(seconds=240)).isoformat(), "finished_at": None},
        {"job_id": "alert", "status": "running",
         "started_at": (now - timedelta(seconds=30)).isoformat(), "finished_at": None},
    ])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    st = _health_at(db, jobs, now)
    assert st["state"] == "degraded" and st["reason"] == "active_hung:running"
    assert st["age_sec"] >= 240


def test_newer_fresh_running_within_timeout_keeps_healthy(tmp_path):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [
        {"job_id": "alert", "status": "completed",
         "finished_at": (now - timedelta(minutes=4)).isoformat()},
        {"job_id": "alert", "status": "running",
         "started_at": (now - timedelta(seconds=60)).isoformat(),
         "finished_at": None},
    ])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    assert _health_at(db, jobs, now)["state"] == "healthy"


def test_zombie_active_older_than_fresh_completed_does_not_block(tmp_path):
    """历史 orphan claimed (后续 run 已证明活性) 不造成永久 degraded。"""
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [
        {"job_id": "alert", "status": "claimed",
         "claimed_at": (now - timedelta(hours=3)).isoformat(), "finished_at": None},
        {"job_id": "alert", "status": "completed",
         "finished_at": (now - timedelta(minutes=4)).isoformat()},
    ])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    assert _health_at(db, jobs, now)["state"] == "healthy"


def test_delivery_failed_degrades(tmp_path):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "completed", "delivery_outcome": "failed",
              "finished_at": (now - timedelta(seconds=30)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    st = _health_at(db, jobs, now)
    assert st["state"] == "degraded" and st["reason"] == "delivery_failed"


def test_delivery_unknown_or_missing_fails_closed(tmp_path):
    now = datetime.now(timezone.utc)
    for i, outcome in enumerate(("weird", None)):
        db = tmp_path / f"exec_unknown_{i}.db"
        _db(db, [{"job_id": "alert", "status": "completed", "delivery_outcome": outcome,
                  "finished_at": (now - timedelta(seconds=30)).isoformat()}])
        jobs = tmp_path / "jobs.json"
        _jobs(jobs)
        st = _health_at(db, jobs, now)
        assert st["state"] == "degraded" and st["reason"].startswith("delivery_unknown")


def test_delivery_queued_disclosed_not_claimed_delivered(tmp_path):
    db = tmp_path / "exec.db"
    now = datetime.now(timezone.utc)
    _db(db, [{"job_id": "alert", "status": "completed", "delivery_outcome": "queued",
              "finished_at": (now - timedelta(seconds=30)).isoformat()}])
    jobs = tmp_path / "jobs.json"
    _jobs(jobs)
    st = _health_at(db, jobs, now)
    assert st["state"] == "healthy"
    assert st["delivery_outcome"] == "queued" and "delivery_note" in st


def test_delivery_suppressed_and_delivered_healthy(tmp_path):
    now = datetime.now(timezone.utc)
    for i, outcome in enumerate(("suppressed", "suppressed_acked", "delivered")):
        db = tmp_path / f"exec_ok_{i}.db"
        _db(db, [{"job_id": "alert", "status": "completed", "delivery_outcome": outcome,
                  "finished_at": (now - timedelta(seconds=30)).isoformat()}])
        jobs = tmp_path / "jobs.json"
        _jobs(jobs)
        assert _health_at(db, jobs, now)["state"] == "healthy"


def test_fallback_replays_each_missing_slot_instead_of_only_recent_15min(tmp_path, monkeypatch):
    state = tmp_path / "alert-state.json"
    state.write_text(json.dumps({"last_run": {"window": "2026-12-18 09:45→10:00"}}))
    calls = []
    monkeypatch.setattr("scripts.error_alert.run",
                        lambda **kwargs: calls.append(kwargs) or 0)

    rc = fb._run_with_coverage(
        datetime(2026, 12, 18, 10, 19), state_path=state,
        logs_dir=tmp_path / "logs", dry_run=True)

    assert rc == 0
    assert [call["now"].strftime("%H:%M") for call in calls] == ["10:15", "10:19"]
    assert all(call["dry_run"] is True for call in calls)


def test_fallback_does_not_skip_failed_slot(tmp_path, monkeypatch):
    state = tmp_path / "alert-state.json"
    state.write_text(json.dumps({"coverage_until": "2026-12-18 10:00"}))
    calls = []
    monkeypatch.setattr("scripts.error_alert.run",
                        lambda **kwargs: calls.append(kwargs) or 1)

    rc = fb._run_with_coverage(
        datetime(2026, 12, 18, 10, 49), state_path=state,
        logs_dir=tmp_path / "logs", dry_run=False)

    assert rc == 1
    assert len(calls) == 1
    assert calls[0]["now"].strftime("%H:%M") == "10:15"
