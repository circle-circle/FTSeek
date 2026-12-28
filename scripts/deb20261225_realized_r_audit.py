#!/usr/bin/env python3
"""DEB-20261225 · 净RR与已实现R只读审计（SQLite mode=ro，无文件写入）。"""
import json
import math
import sqlite3
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.playbook.price_ledger import calculate_net_risk_metrics

ET = ZoneInfo("America/New_York")


def et_day(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        # 仓内约定: naive 时间戳按服务器本地 CST 解释 (同 app.utils.timezone.to_et)
        dt = dt.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    return dt.astimezone(ET).date().isoformat()


def executable_risk(row, meta):
    metrics = calculate_net_risk_metrics(
        row["direction"], row["entry_price"], meta.get("stop_loss"), meta.get("take_profit"),
        row["quantity"], row["fees_est"], row["pnl_net"])
    if not str(metrics.get("status") or "").startswith(("OK", "FEES_MISSING")):
        return None
    return {
        "rr": metrics["planned_net_rr"],
        "risk": metrics["planned_net_risk_usd"],
        "reward": metrics["planned_net_reward_usd"],
        "realized_r": metrics["realized_r"],
    }


def stats(rows):
    if not rows:
        return "n=0"
    days = defaultdict(float)
    for row in rows:
        days[et_day(row["entry_time"])] += row["pnl_net"]
    values = list(days.values())
    day_t = st.mean(values) / (st.stdev(values) / math.sqrt(len(values))) if len(values) > 1 and st.stdev(values) else 0
    realized = [row["_risk"]["realized_r"] for row in rows if row["_risk"]["realized_r"] is not None]
    return (
        f"n={len(rows):3d} days={len(values):2d} net={sum(r['pnl_net'] for r in rows):+9.1f} "
        f"WR={sum(r['pnl_net'] > 0 for r in rows) / len(rows):.2f} "
        f"Rmed={st.median(realized) if realized else 0:+.2f} day_t={day_t:+.2f} "
        f"gap={sum(r['exit_reason'] == 'OVERNIGHT_GAP_STOP' for r in rows)} "
        f"sl={sum(r['exit_reason'] == 'SL_INITIAL' for r in rows)}"
    )


def main():
    conn = sqlite3.connect(f"file:{ROOT / 'data/ftseek_us.db'}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(row) for row in conn.execute("""
        SELECT * FROM trade_records
         WHERE exit_time IS NOT NULL AND pnl_net IS NOT NULL AND trade_date >= '2026-07-01'
           AND COALESCE(data_quality, '') IN ('clean', 'real')
           AND COALESCE(source_type, '') NOT IN ('POSITION_SYNC', 'MANUAL')
    """)]
    valid = []
    for row in rows:
        risk = executable_risk(row, json.loads(row["metadata_json"] or "{}"))
        if risk and risk["rr"] is not None:
            row["_risk"] = risk
            valid.append(row)
    print(f"valid executable RR: {len(valid)} / {len(rows)}")
    for start in ("2026-07-01", "2026-11-12", "2026-12-05"):
        cohort = [row for row in valid if et_day(row["entry_time"]) >= start]
        print(f"\nSTART {start}")
        for lower, upper in ((0, 1), (1, 1.5), (1.5, 2), (2, float("inf"))):
            print(f"RR[{lower},{upper})", stats([row for row in cohort if lower <= row["_risk"]["rr"] < upper]))
        for reason in ("SL_INITIAL", "OVERNIGHT_GAP_STOP", "SL_BREAKEVEN", "SL_TRAIL_LOCK", "TAKE_PROFIT"):
            selected = [row for row in cohort if row["exit_reason"] == reason]
            if selected:
                print(reason, stats(selected))
        print("ALLOW net RR>=1 (exploratory, not a production gate):", stats([row for row in cohort if row["_risk"]["rr"] >= 1]))


if __name__ == "__main__":
    main()
