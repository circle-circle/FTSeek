#!/usr/bin/env python3
"""Hermes error_alert 的条件式独立兜底（健康时零业务扫描）。

正常：只读 executions.db + jobs.json，确认对应 Hermes job 仍在启用且最近完成。
失鲜/失败/回执不可读：通过 PushHub 报告接管，再运行原 error_alert.py 全量扫描。
主动暂停：保持静默，防止退役 job 被兜底反复拉起。

DEB-20261212 §11.1B 预注册语义 (2026-12-13):
  · completed freshness 900s (15-min SLO; Hermes */15 + system :04/:19/:34/:49
    ⇒ last success :00 时首个 missed :15 在 :19 被检出, missed 后 4min);
  · 比最新 completed 更新的 claimed/running 活动超 180s (=carrier timeout) → hung;
    fresh running 不得掩盖已失鲜 completed (两条独立判据);
  · delivery: failed→degraded; suppressed/suppressed_acked/delivered→健康;
    queued/not_configured→不算执行失败但披露 outcome; unknown/missing→degraded fail-closed。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DB_PATH = Path("/root/.hermes/cron/executions.db")
JOBS_PATH = Path("/root/.hermes/cron/jobs.json")
DEFAULT_MAX_AGE_SEC = 900
ACTIVE_MAX_AGE_SEC = 180
_DELIVERY_OK = ("suppressed", "suppressed_acked", "delivered")
_DELIVERY_PENDING = ("queued", "not_configured")
_ACTIVITY_KEYS = ("finished_at", "progress_at", "started_at", "claimed_at", "scheduled_instant")


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _activity_time(row: dict) -> datetime | None:
    """执行活性时刻 = 可解析的 finished/progress/started/claimed/scheduled 之最新。"""
    times = [t for t in (_parse_time(row.get(k)) for k in _ACTIVITY_KEYS) if t is not None]
    return max(times) if times else None


def health(job_id: str, *, now: datetime, db_path: Path = DB_PATH,
           jobs_path: Path = JOBS_PATH, max_age_sec: int = DEFAULT_MAX_AGE_SEC,
           active_max_age_sec: int = ACTIVE_MAX_AGE_SEC) -> dict:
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
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT status, finished_at, delivery_outcome, COALESCE(error,'') AS error "
            "FROM executions WHERE job_id=? AND finished_at IS NOT NULL "
            "ORDER BY datetime(finished_at) DESC LIMIT 1", (job_id,),
        ).fetchone()
        active_rows = conn.execute(
            "SELECT status, claimed_at, started_at, progress_at, scheduled_instant "
            "FROM executions WHERE job_id=? AND status IN ('claimed','running')",
            (job_id,),
        ).fetchall()
        conn.close()
    except Exception as exc:
        return {"state": "degraded", "reason": f"receipt_unreadable:{type(exc).__name__}"}

    finished = _parse_time(row["finished_at"]) if row else None
    # 更新的 active hung 检查先于 completed freshness: 挂死的新 run 不得被 fresh completed 掩盖;
    # 比 completed 旧的 zombie active (历史 orphan) 不阻塞健康 — 后续 run 已证明活性。
    # 预注册要求“不存在更新的 active 超 180s”：须扫描全部 active，
    # 不能只看最新一条（较新 fresh active 不得掩盖另一条更新的 hung active）。
    hung = None
    for r in active_rows:
        act = _activity_time(dict(r))
        if act is None:
            return {"state": "degraded", "reason": "active_time_invalid"}
        if finished is not None and act <= finished:
            continue
        active_age = max(0.0, (now - act).total_seconds())
        if active_age > active_max_age_sec and (hung is None or active_age > hung[0]):
            hung = (active_age, r["status"])
    if hung is not None:
        return {"state": "degraded", "reason": f"active_hung:{hung[1]}",
                "age_sec": hung[0]}

    if not row:
        return {"state": "degraded", "reason": "no_completed_receipt"}
    if finished is None:
        return {"state": "degraded", "reason": "receipt_time_invalid"}
    age = max(0.0, (now - finished).total_seconds())
    if age > max_age_sec:
        return {"state": "degraded", "reason": "receipt_stale", "age_sec": age}
    status, error = row["status"], row["error"]
    if status != "completed" or error:
        return {"state": "degraded", "reason": f"receipt_not_success:{status}",
                "age_sec": age, "error": error}
    delivery = (row["delivery_outcome"] or "").strip()
    if delivery == "failed":
        return {"state": "degraded", "reason": "delivery_failed",
                "age_sec": age, "delivery_outcome": delivery}
    if delivery not in _DELIVERY_OK and delivery not in _DELIVERY_PENDING:
        # unknown/missing → fail-closed: 交付语义不明不得冒充健康
        return {"state": "degraded", "reason": f"delivery_unknown:{delivery or 'missing'}",
                "age_sec": age, "delivery_outcome": delivery or None}
    out = {"state": "healthy", "reason": "completed_fresh", "age_sec": age,
           "delivery_outcome": delivery}
    if delivery in _DELIVERY_PENDING:
        out["delivery_note"] = "queued/not_configured: 执行成功但交付未确认"
    return out


def _coverage_start(state: dict):
    """读取上次完成扫描的右边界，兼容旧 last_run.window 与显式水位。"""
    import scripts.error_alert as error_alert
    raw = str(state.get("coverage_until") or "")
    if not raw:
        window = str((state.get("last_run") or {}).get("window") or "")
        if "→" in window:
            left, right = window.split("→", 1)
            raw = f"{left[:10]} {right}" if len(right) == 5 else right
    if raw:
        try:
            return datetime.strptime(raw, "%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return None


def _run_with_coverage(now: datetime, *, state_path: Path, logs_dir: Path,
                       dry_run: bool) -> int:
    """按原15分钟槽补扫到 now；失败槽不越过，下一兜底继续重试。"""
    import scripts.error_alert as error_alert
    state = error_alert.load_state(state_path)
    start = _coverage_start(state)
    if start is None:
        return error_alert.run(now=now, state_path=state_path,
                               logs_dir=logs_dir, dry_run=dry_run)

    # 从上次右边界之后的第一槽开始；当前不足15分钟的尾槽也扫描。
    next_boundary = start + timedelta(minutes=error_alert.WINDOW_MIN)
    rc = 0
    while next_boundary <= now:
        rc = error_alert.run(now=next_boundary, state_path=state_path,
                             logs_dir=logs_dir, dry_run=dry_run)
        if rc != 0:
            return rc
        next_boundary += timedelta(minutes=error_alert.WINDOW_MIN)
    if next_boundary - timedelta(minutes=error_alert.WINDOW_MIN) < now:
        rc = error_alert.run(now=now, state_path=state_path,
                             logs_dir=logs_dir, dry_run=dry_run)
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-id", required=True)
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--jobs", default=str(JOBS_PATH))
    ap.add_argument("--max-age-sec", type=int, default=DEFAULT_MAX_AGE_SEC)
    ap.add_argument("--active-max-age-sec", type=int, default=ACTIVE_MAX_AGE_SEC)
    ap.add_argument("--state", default=None, help="error_alert 扫描水位/冷却状态")
    ap.add_argument("--logs-dir", default=None, help="业务日志目录")
    ap.add_argument("--dry-run", action="store_true",
                    help="故障模拟仍执行全量扫描，但不推送、不写告警状态")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    state = health(args.job_id, now=now, db_path=Path(args.db),
                   jobs_path=Path(args.jobs), max_age_sec=args.max_age_sec,
                   active_max_age_sec=args.active_max_age_sec)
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
    return _run_with_coverage(
        datetime.now(), state_path=Path(args.state or error_alert.STATE),
        logs_dir=Path(args.logs_dir or error_alert.LOG_DIR), dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
