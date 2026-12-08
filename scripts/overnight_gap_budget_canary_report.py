#!/usr/bin/env python3
"""RFC-225 SIM 隔夜预算 canary 实臂结算（只读，不自动回补）。

与原 B4 影子不同：实臂减仓后持有 remaining，不在次日开盘回补。每个事件用
触发时参考价与次日日K open 重建「实际 remaining vs 当晚不减少 qty_before」的
跳空段差；成本只计真实减仓退出腿费用与相对参考价的方向性滑点，不把原入场费、
后续最终平仓费或虚构回补费重复计入。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Sequence

from app.playbook.overnight_gap_budget import load_kline

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "ftseek_us.db"
KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"


def settle_event(event: Dict[str, Any], direction: str, next_bar_date: str,
                 next_open: float) -> Dict[str, Any]:
    plan = event.get("plan") or {}
    reference = float(plan["reference_price"])
    qty_before = float(plan["qty_before"])
    remaining = float(event["remaining_qty"])
    trim = float(event["qty"])
    if min(reference, qty_before, remaining, trim, float(next_open)) <= 0:
        raise ValueError("invalid canary settlement inputs")
    if abs((qty_before - remaining) - trim) > 1e-6:
        raise ValueError("canary quantity identity mismatch")
    sign = 1.0 if str(direction).upper() == "LONG" else -1.0
    move = (float(next_open) - reference) * sign
    actual = move * remaining
    baseline = move * qty_before
    delta_gross = actual - baseline
    fill = float(event["filled_price"])
    slippage = ((reference - fill) if sign > 0 else (fill - reference)) * trim
    fee = ((event.get("fee_breakdown") or {}).get("exit") or {}).get("total")
    cost = slippage + (float(fee) if fee is not None else 0.0)
    return {
        "next_bar_date": next_bar_date, "next_open": float(next_open),
        "reference_price": reference, "qty_before": qty_before,
        "remaining_qty": remaining, "trim_qty": trim,
        "actual_gap_pnl": round(actual, 4), "no_trim_gap_pnl": round(baseline, 4),
        "delta_gross": round(delta_gross, 4),
        "exit_fee_est": float(fee) if fee is not None else None,
        "trim_slippage_usd": round(slippage, 4),
        "delta_net": round(delta_gross - cost, 4) if fee is not None else None,
        "winner_miss": (delta_gross - cost < 0) if fee is not None else None,
    }


def _next_bar(symbols: Dict[str, Any], symbol: str, after_date: str):
    for bar in (symbols.get(symbol) or {}).get("bars") or []:
        if str(bar.get("time", ""))[:10] > after_date:
            try:
                if float(bar["open"]) > 0:
                    return bar
            except (TypeError, ValueError, KeyError):
                continue
    return None


def aggregate(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    known = [r for r in rows if r.get("delta_net") is not None]
    total = sum(r["delta_net"] for r in known)
    ex_max = None
    if known:
        top = max(known, key=lambda r: abs(r["delta_net"]))
        ex_max = total - top["delta_net"]
    return {
        "events": len(rows), "settled": len(known),
        "sum_delta_gross": round(sum(r["delta_gross"] for r in known), 4),
        "sum_delta_net": round(total, 4),
        "winner_miss_n": sum(r["winner_miss"] is True for r in known),
        "winner_miss_rate": (sum(r["winner_miss"] is True for r in known) / len(known)
                             if known else None),
        "sum_delta_net_ex_max_abs_event": (round(ex_max, 4) if ex_max is not None else None),
    }


def run(db_path: Path, kline_path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        trades = conn.execute(
            "SELECT id,symbol,direction,metadata_json,exit_reason,realized_pnl,pnl_net "
            "FROM trade_records WHERE source_type='PLAYBOOK_SIM'").fetchall()
    finally:
        conn.close()
    symbols = load_kline(kline_path)
    rows = []
    pending = []
    for trade in trades:
        try:
            meta = json.loads(trade["metadata_json"] or "{}")
        except ValueError:
            continue
        state = meta.get("overnight_gap_budget_canary") or {}
        for event in state.get("events") or []:
            day = str(event.get("date_et") or "")
            bar = _next_bar(symbols, trade["symbol"], day)
            if bar is None:
                pending.append({"trade_id": trade["id"], "date_et": day})
                continue
            row = {"trade_id": trade["id"], "symbol": trade["symbol"],
                   "date_et": day, **settle_event(event, trade["direction"],
                                                str(bar["time"])[:10], float(bar["open"]))}
            rows.append(row)
    return {
        "schema": "overnight_gap_budget_sim_canary_report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "read_only_no_reentry",
        "events": rows, "pending": pending, "aggregate": aggregate(rows),
        "interpretation_guard": (
            "单夜反事实：实际 remaining vs 当晚不减少；无次日回补。成本仅真实减仓退出腿费用+滑点。"
            "这不是全持有路径的因果证明；最终合并交易净额仍须另看 trade_records 前瞻 cohort。"
        ),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--trade-db", type=Path, default=DB)
    p.add_argument("--kline", type=Path, default=KLINE)
    p.add_argument("--output", type=Path, default=None, help="可选原子覆盖 JSON；缺省只打印")
    args = p.parse_args(argv)
    report = run(args.trade_db, args.kline)
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        from scripts import shadow_runtime
        shadow_runtime.atomic_write_json(args.output, report)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
