#!/usr/bin/env python3
"""Hermes error_alert 的条件式独立兜底（健康时零业务扫描）。

正常：只读 executions.db + jobs.json，确认对应 Hermes job 仍在启用且最近完成。
失鲜/失败/回执不可读：通过 PushHub 报告接管，再运行原 error_alert.py 全量扫描。
主动暂停：保持静默，防止退役 job 被兜底反复拉起。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DB_PATH = Path("/root/.hermes/cron/executions.db")
JOBS_PATH = Path("/root/.hermes/cron/jobs.json")
DEFAULT_MAX_AGE_SEC = 1200


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def health(job_id: str, *, now: datetime, db_path: Path = DB_PATH,
           jobs_path: Path = JOBS_PATH, max_age_sec: int = DEFAULT_MAX_AGE_SEC) -> dict:
    """返回 healthy/degraded/disabled + reason，不修改任何状态。"""
    try:
        payload = json.loads(jobs_path.read_text(encoding="utf-8"))
        jobs = payload if isinstance(payload, list) else payload.get("jobs", [])
        job = next(j for j in jobs if j.get("id") == job_id)
        if job.get("enabled") is False:
            return {"state": "disabled", "reason": "intentional_pause"}
    except (OSError, ValueError, StopIteration, TypeError, json.JSONDecodeError):
        return {"state": "degraded", "reason": "job_missing_or_config_unreadable"}

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        row = conn.execute(
            "SELECT status, finished_at, COALESCE(error,'') FROM executions "
            "WHERE job_id=? AND finished_at IS NOT NULL "
            "ORDER BY datetime(finished_at) DESC LIMIT 1", (job_id,),
        ).fetchone()
        conn.close()
    except Exception as exc:
        return {"state": "degraded", "reason": f"receipt_unreadable:{type(exc).__name__}"}
    if not row:
        return {"state": "degraded", "reason": "no_completed_receipt"}
    status, finished_at, error = row
    finished = _parse_time(finished_at)
    if finished is None:
        return {"state": "degraded", "reason": "receipt_time_invalid"}
    age = max(0.0, (now - finished).total_seconds())
    if age > max_age_sec:
        return {"state": "degraded", "reason": "receipt_stale", "age_sec": age}
    if status != "completed" or error:
        return {"state": "degraded", "reason": f"receipt_not_success:{status}",
                "age_sec": age, "error": error}
    return {"state": "healthy", "reason": "completed_fresh", "age_sec": age}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-id", required=True)
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--jobs", default=str(JOBS_PATH))
    ap.add_argument("--max-age-sec", type=int, default=DEFAULT_MAX_AGE_SEC)
    ap.add_argument("--dry-run", action="store_true",
                    help="故障模拟仍执行全量扫描，但不推送、不写告警状态")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    state = health(args.job_id, now=now, db_path=Path(args.db),
                   jobs_path=Path(args.jobs), max_age_sec=args.max_age_sec)
    if state["state"] != "degraded":
        return 0

    if not args.dry_run:
        try:
            from app.push import Category, Level, push_text_safe
            body = (f"Hermes error_alert 回执失鲜，system 独立兜底已接管\n"
                    f"job={args.job_id}\nreason={state['reason']}\n"
                    f"age_sec={state.get('age_sec', 'unknown')}")
            push_text_safe(body, level=Level.HIGH, category=Category.SYSTEM,
                           title="error_alert 独立兜底接管", sync=True)
        except Exception as exc:
            print(f"[error_alert_fallback] 接管通知失败，仍继续独立扫描: {exc}")
    print(f"[error_alert_fallback] {args.job_id} {state['reason']} → 执行独立扫描")
    import scripts.error_alert as error_alert
    return error_alert.run(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
