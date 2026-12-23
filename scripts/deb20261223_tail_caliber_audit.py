#!/usr/bin/env python3
"""DEB-20261223 尾部与口径只读审计；只描述，不生成经济裁决。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable

from app.core.db_utils import a9_clean_where, era_clean_where

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "ftseek_us.db"
BASE_WHERE = (
    "trade_date >= '2026-07-01' AND exit_time IS NOT NULL "
    "AND pnl_net IS NOT NULL AND quantity > 0"
)


def _meta(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        value = json.loads(row.get("metadata_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def summarize(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    values = [float(r["pnl_net"]) for r in rows]
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]
    avg_win = sum(wins) / len(wins) if wins else None
    avg_loss = sum(losses) / len(losses) if losses else None
    return {
        "n": len(values),
        "net": round(sum(values), 4),
        "win_rate": round(len(wins) / len(values), 6) if values else None,
        "avg_win": round(avg_win, 4) if avg_win is not None else None,
        "avg_loss": round(avg_loss, 4) if avg_loss is not None else None,
        "payoff_ratio": (round(avg_win / abs(avg_loss), 6)
                         if avg_win is not None and avg_loss not in (None, 0) else None),
    }


def _groups(rows, key_fn) -> Dict[str, Any]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[str(key_fn(row))].append(row)
    return {key: summarize(grouped[key]) for key in sorted(grouped)}


def _overnight_bucket(row) -> str:
    entry = str(row.get("entry_time") or "")[:10]
    exit_day = str(row.get("exit_time") or "")[:10]
    if not entry or not exit_day:
        return "unknown_clock"
    if entry != exit_day:
        return "true_cross_day"
    if (row.get("holding_hours") or 0) >= 6:
        return "same_day_ge_6h"
    return "other_intraday"


def _is_early_tight(row) -> bool:
    meta = _meta(row)
    return bool(meta.get("_tight_sl_killed") is True
                or (meta.get("exit_telemetry") or {}).get("tight_sl_triggered") is True)


def run(db_path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        era, a9 = era_clean_where(conn), a9_clean_where(conn)
        if not era or not a9:
            raise RuntimeError("A9/A10 清洁谓词不可用；拒绝静默退回全量")
        fields = (
            "id,trade_date,symbol,direction,entry_time,exit_time,holding_hours,"
            "pnl_net,exit_reason,source_type,owner_strategy,metadata_json"
        )
        legacy = [dict(r) for r in conn.execute(
            f"SELECT {fields} FROM trade_records WHERE {BASE_WHERE}")]
        clean = [dict(r) for r in conn.execute(
            f"SELECT {fields} FROM trade_records WHERE {BASE_WHERE} {era} {a9}")]
        join_base = (BASE_WHERE.replace("trade_date", "t.trade_date")
                     .replace("exit_time", "t.exit_time")
                     .replace("quantity", "t.quantity"))
        planned = conn.execute(
            "SELECT COUNT(*) n,"
            "SUM(json_extract(i.raw_instruction_json,'$.planned_entry') IS NOT NULL) raw_n,"
            "SUM(json_extract(i.metadata_json,'$.quality_shadow.planned_entry') IS NOT NULL) quality_n "
            "FROM trade_records t JOIN playbook_instructions i "
            "ON i.id=CAST(json_extract(t.metadata_json,'$.playbook_instruction_id') AS INTEGER) "
            f"WHERE t.source_type='PLAYBOOK_SIM' AND {join_base} "
            f"{era.replace('trade_date', 't.trade_date').replace('data_quality', 't.data_quality').replace('source_type', 't.source_type')} "
            f"{a9.replace('metadata_json', 't.metadata_json')}"
        ).fetchone()
    finally:
        conn.close()
    sl_initial = [r for r in clean if r.get("exit_reason") == "SL_INITIAL"]
    early = [r for r in sl_initial if _is_early_tight(r)]
    combined = [r for r in clean if (_meta(r).get("exit_telemetry") or {}).get(
        "partial_reductions_combined") is True]
    return {
        "schema": "deb20261223_tail_caliber_audit/v1",
        "read_only": True,
        "economic_verdict_eligible": False,
        "cohorts": {
            "legacy_document": summarize(legacy),
            "a9_a10_clean": summarize(clean),
        },
        "overnight": _groups(clean, _overnight_bucket),
        "by_source_type": _groups(clean, lambda r: r.get("source_type") or "UNKNOWN"),
        "by_owner_strategy": _groups(clean, lambda r: r.get("owner_strategy") or "UNATTRIBUTED"),
        "by_exit_reason": _groups(clean, lambda r: r.get("exit_reason") or "UNKNOWN"),
        "by_exit_config_version": _groups(
            clean, lambda r: _meta(r).get("config_version") or "UNKNOWN"),
        "sl_initial": {
            **summarize(sl_initial),
            "early_tight_n": len(early),
            "early_tight_net": round(sum(float(r["pnl_net"]) for r in early), 4),
            "base_or_other_n": len(sl_initial) - len(early),
        },
        "multi_leg_combined": summarize(combined),
        "planned_entry_coverage": {
            "joined_playbook_sim_n": planned["n"],
            "raw_planned_entry_n": planned["raw_n"],
            "quality_shadow_planned_entry_n": planned["quality_n"],
            "note": "raw 与 quality_shadow 是不同覆盖载体；不得用后者代表全窗。",
        },
        "predicates": {"base": BASE_WHERE, "a10": era.strip(), "a9": a9.strip()},
        "interpretation_guard": (
            "A9/A10 只统一表现样本；净额不等于当日权益归属。真跨日与同日>=6h分列；"
            "SL_INITIAL 拆 early-tight；多腿 exit_reason 是末腿标签。所有切片仅作描述，"
            "不得把剔除尾部后的算术和当成可实现收益，也不得据事后切片直接改参数。"
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run(args.db)
    if args.output:
        from scripts import shadow_runtime
        shadow_runtime.atomic_write_json(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
