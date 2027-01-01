#!/usr/bin/env python3
"""D0 first-day recovery SIM canary report (read-only DB, explicit JSON output)."""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data/ftseek_us.db"
OUT = ROOT / "data/shadow/d0_first_day_recovery_latest.json"
ET = ZoneInfo("America/New_York")
ARM = "D0_FIRST_DAY_RECOVERY"
Z80 = 1.2815515655446004


def net_value(row) -> float | None:
    # load_rows 使用 sqlite3.Row（无 .get）；直接键访问同时兼容 dict 与 Row。
    if row["pnl_net"] is not None:
        return float(row["pnl_net"])
    if row["realized_pnl"] is not None and row["fees_est"] is not None:
        return float(row["realized_pnl"]) - float(row["fees_est"])
    return None


def load_rows(db_path: Path, activation_date: str) -> tuple[list[dict], str]:
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = []
    try:
        actual_db = conn.execute("PRAGMA database_list").fetchone()[2]
        for item in conn.execute(
                "SELECT id,trade_date,symbol,direction,entry_time,exit_time,exit_reason,"
                "pnl_net,realized_pnl,fees_est,metadata_json FROM trade_records "
                "WHERE source_type='PLAYBOOK_SIM' AND trade_date>=? ORDER BY id",
                (activation_date,)):
            try:
                meta = json.loads(item["metadata_json"] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                print(f"[D0] invalid trade metadata skipped id={item['id']}: {type(exc).__name__}",
                      file=sys.stderr)
                continue
            d0 = meta.get("d0_first_day_recovery")
            if not isinstance(d0, dict) or d0.get("eligible") is not True:
                continue
            net = net_value(item)
            rows.append({
                "trade_id": item["id"], "date": item["trade_date"], "symbol": item["symbol"],
                "direction": item["direction"], "assigned": bool(d0.get("assigned")),
                "closed": bool(item["exit_time"]), "net": net,
                "resolved": bool(item["exit_time"]) and net is not None,
                "exit_reason": item["exit_reason"],
                "patient_mode": (meta.get("patient_exit") or {}).get("exit_mode"),
                "actual_db": actual_db,
            })
    finally:
        conn.close()
    return rows, actual_db


def arm_stats(rows: list[dict]) -> dict:
    resolved = [row for row in rows if row["resolved"]]
    nets = [float(row["net"]) for row in resolved]
    wins = [value for value in nets if value > 0]
    losses = [value for value in nets if value < 0]
    tail_n = max(1, math.ceil(len(nets) * 0.1)) if nets else 0
    return {
        "assigned_n": len(rows), "resolved_n": len(resolved),
        "unresolved_n": len(rows) - len(resolved),
        "coverage": round(len(resolved) / len(rows), 4) if rows else None,
        "net_sum_usd": round(sum(nets), 4) if nets else 0.0,
        "net_mean_usd": round(statistics.mean(nets), 4) if nets else None,
        "win_rate": round(len(wins) / len(nets), 4) if nets else None,
        "avg_win_usd": round(statistics.mean(wins), 4) if wins else None,
        "avg_loss_usd": round(statistics.mean(losses), 4) if losses else None,
        "profit_factor": round(sum(wins) / abs(sum(losses)), 4) if losses else None,
        "bottom_decile_mean_usd": round(statistics.mean(sorted(nets)[:tail_n]), 4) if tail_n else None,
        "worst_net_usd": round(min(nets), 4) if nets else None,
        "patient_modes": dict(sorted(Counter(
            row["patient_mode"] or "NOT_PATIENT" for row in resolved).items())),
    }


def paired_delta(treatment: list[dict], baseline: list[dict]) -> dict:
    by_day = {"treatment": defaultdict(list), "baseline": defaultdict(list)}
    for name, rows in (("treatment", treatment), ("baseline", baseline)):
        for row in rows:
            if row["resolved"]:
                by_day[name][row["date"]].append(float(row["net"]))
    days = sorted(set(by_day["treatment"]) & set(by_day["baseline"]))
    deltas = []
    for day in days:
        deltas.append(statistics.mean(by_day["treatment"][day]) - statistics.mean(by_day["baseline"][day]))
    mean_delta = statistics.mean(deltas) if deltas else None
    mde = Z80 * statistics.stdev(deltas) / math.sqrt(len(deltas)) if len(deltas) >= 2 else None
    without_best_day = None
    if deltas:
        best_index = max(range(len(deltas)), key=lambda index: deltas[index])
        without_best_day = sum(deltas[:best_index] + deltas[best_index + 1:])
    return {
        "paired_days": len(days), "mean_delta_usd": round(mean_delta, 4) if deltas else None,
        "ci80": [round(mean_delta - mde, 4), round(mean_delta + mde, 4)] if mde is not None else None,
        "mde80_usd": round(mde, 4) if mde is not None else None,
        "delta_sum_usd": round(sum(deltas), 4) if deltas else None,
        "delta_without_best_day_usd": round(without_best_day, 4) if without_best_day is not None else None,
        "note": "Day-level difference of arm means; descriptive until the preregistered sample gate is met.",
    }


def summarize(rows: list[dict], actual_db: str, activation_date: str) -> dict:
    treatment = [row for row in rows if row["assigned"]]
    baseline = [row for row in rows if not row["assigned"]]
    t_stats = arm_stats(treatment)
    b_stats = arm_stats(baseline)
    delta = paired_delta(treatment, baseline)
    total_n = len(rows)
    resolved_n = len([row for row in rows if row["resolved"]])
    coverage = resolved_n / total_n if total_n else 0.0
    sample_gate = (total_n >= 30 and delta["paired_days"] >= 20 and coverage >= 0.95)
    return {
        "schema": "d0_first_day_recovery_report_v1",
        "generated_at": datetime.now(ET).isoformat(),
        "actual_db": actual_db,
        "activation_date": activation_date,
        "experiment_arm": ARM,
        "units": {"net": "USD", "coverage": "ratio"},
        "treatment": t_stats,
        "baseline": b_stats,
        "paired_delta": delta,
        "sample_gate": {
            "min_assignments": 30, "min_paired_days": 20, "min_coverage": 0.95,
            "actual_assignments": total_n, "actual_coverage": round(coverage, 4),
            "ok": sample_gate,
        },
        "verdict": "OBSERVE" if sample_gate else "INSUFFICIENT",
        "automatic_promotion": False,
        "note": "No PASS/FAIL is generated automatically. Economic adjudication requires robust net, tail and concentration checks after the sample gate.",
    }


def atomic_write(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--activation-date", default="2026-12-28")
    args = parser.parse_args()
    rows, actual_db = load_rows(args.db, args.activation_date)
    report = summarize(rows, actual_db, args.activation_date)
    atomic_write(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
