#!/usr/bin/env python3
"""DEB-20261218 large-loss path attribution with profitable controls.

Read-only SQLite + local replay_bars; no broker/network/config writes.  The
report separates ledger facts from RTH bar measurements.  Missing premarket/
after-hours paths and naive mixed-era timestamps remain unknown, never zero.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
import json
import math
from pathlib import Path
import sqlite3
import statistics
from typing import Any
from urllib.parse import quote

from app.review.net_basis import resolve_net_pnl
from scripts.deb20261218_offline_lib import (
    ET, classify_path, net_r, normalize_side, parse_et, planned_risk_usd,
    signed_return_pct, write_new_text_atomic,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_BARS = ROOT / "data" / "replay_bars"
LARGE_LOSS_USD = -50.0
A9_CLEAN = (
    "AND (NOT json_valid(COALESCE(metadata_json,'')) "
    "OR COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'') = '')"
)


def connect_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(str(path.resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    return conn


def _json_object(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _explicit_timezone(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.tzinfo is not None
    except ValueError:
        return False


def load_trades(db_path: Path, start: str, end: str) -> list[dict[str, Any]]:
    sql = """
        SELECT id, symbol, direction, entry_time, exit_time, entry_price, exit_price,
               quantity, realized_pnl, pnl_net, fees_est, fees_source, exit_reason,
               source_type, trade_mode, data_quality, owner_strategy, strategy_id,
               entry_session, config_version, metadata_json
        FROM trade_records
        WHERE source_type='PLAYBOOK_SIM' AND trade_mode='simulate'
          AND COALESCE(data_quality,'') IN ('clean','real')
          AND exit_time IS NOT NULL AND date(exit_time) BETWEEN ? AND ?
    """ + A9_CLEAN + " ORDER BY exit_time, id"
    with connect_readonly(db_path) as conn:
        rows = [dict(row) for row in conn.execute(sql, (start, end))]
    result = []
    for row in rows:
        meta = _json_object(row.get("metadata_json"))
        row["metadata"] = meta
        row["net_pnl_usd"] = resolve_net_pnl(row)
        row["net_basis"] = (
            "pnl_net" if row.get("pnl_net") not in (None, "")
            else "realized_pnl_minus_fees_est" if row["net_pnl_usd"] is not None
            else "NOT_MEASURABLE"
        )
        row["side"] = normalize_side(row.get("direction"))
        owner = str(row.get("owner_strategy") or row.get("strategy_id") or meta.get("owner_strategy") or "")
        row["source_family"] = (
            "EXT" if owner == "extended_hours_entry"
            else "DA" if owner == "playbook_sim"
            else "UNKNOWN"
        )
        gate_mode = str(meta.get("gate_mode") or "")
        row["strategy_arm"] = (
            "EXT_STRICT" if gate_mode == "strict"
            else "EXT_RESEARCH" if gate_mode.startswith("research")
            else "EXT_UNKNOWN" if owner == "extended_hours_entry"
            else "DA" if owner == "playbook_sim"
            else "UNKNOWN"
        )
        session = str(row.get("entry_session") or meta.get("entry_session") or meta.get("session") or "").lower()
        if not session and _explicit_timezone(row.get("entry_time")):
            entry_t = parse_et(row["entry_time"]).time()
            session = "premarket" if entry_t < time(9, 30) else "afterhours" if entry_t >= time(16) else "regular"
        row["session"] = session or "UNKNOWN"
        row["cohort_era"] = (
            f"cohort={meta.get('cohort') or 'UNKNOWN'};"
            f"config={row.get('config_version') or meta.get('config_version') or 'UNKNOWN'}"
        )
        result.append(row)
    return result


def _bar_path(bar_dir: Path, symbol: str, day: str) -> Path:
    return bar_dir / f"{symbol.replace('.', '_')}_{day}.json"


def read_bars(bar_dir: Path, symbol: str, day: str) -> list[dict[str, Any]] | None:
    path = _bar_path(bar_dir, symbol, day)
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"empty/non-list bar cache: {path}")
    bars = []
    previous = None
    for row in raw:
        if not isinstance(row, list) or len(row) < 5:
            raise ValueError(f"bad bar row in {path}")
        stamp = parse_et(row[0])
        values = [float(value) for value in row[1:5]]
        if not all(math.isfinite(value) and value > 0 for value in values):
            raise ValueError(f"nonpositive/nonfinite bar in {path}")
        if previous is not None and stamp <= previous:
            raise ValueError(f"unsorted/duplicate bars in {path}")
        previous = stamp
        bars.append({"t": stamp, "o": values[0], "h": values[1], "l": values[2], "c": values[3]})
    return bars


def _weekdays(start, end) -> list[str]:
    days = []
    current = start
    while current <= end:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _entry_ceiling(value: datetime) -> datetime:
    floor = value.replace(second=0, microsecond=0)
    return floor if value == floor else floor + timedelta(minutes=1)


def _exit_floor(value: datetime) -> datetime:
    return value.replace(second=0, microsecond=0)


def measure_trade_path(
    trade: dict[str, Any], bars_by_day: dict[str, list[dict[str, Any]] | None]
) -> dict[str, Any]:
    """Measure only complete post-entry/pre-exit bars; no entry/exit bar extremes."""
    base = {
        "path_status": "UNMEASURABLE", "missing_bar_days": [], "bar_error_days": [],
        "signed_mfe_pct": None, "signed_mae_pct": None, "rth_mfe_pct": None,
        "rth_mae_pct": None, "first_mfe_0_4_time_et": None,
        "first_close_return_pct": None, "worst_overnight_gap_pct": None,
        "post_open_continuation_pct": None, "rth_underwater_minutes": None,
        "rth_bars_used": 0, "path_label": "other",
    }
    if not _explicit_timezone(trade.get("entry_time")) or not _explicit_timezone(trade.get("exit_time")):
        return {**base, "path_status": "AMBIGUOUS_NAIVE_TIMESTAMP", "path_label": "execution_or_identity_gap"}
    side = trade.get("side")
    if side not in {"LONG", "SHORT"}:
        return {**base, "path_status": "UNKNOWN_DIRECTION", "path_label": "execution_or_identity_gap"}
    entry = parse_et(trade["entry_time"])
    exit_ = parse_et(trade["exit_time"])
    entry_price = float(trade.get("entry_price") or 0)
    quantity = float(trade.get("quantity") or 0)
    if entry_price <= 0 or quantity <= 0 or exit_ < entry:
        return {**base, "path_status": "INVALID_TRADE_GEOMETRY", "path_label": "execution_or_identity_gap"}

    missing = list(bars_by_day.get("missing_bar_days") or [])
    errors = list(bars_by_day.get("bar_error_days") or [])
    selected: list[dict[str, Any]] = []
    for day, bars in bars_by_day.items():
        if day in {"missing_bar_days", "bar_error_days"} or not bars:
            continue
        for bar in bars:
            if bar["t"].date() == entry.date() and bar["t"] <= _entry_ceiling(entry):
                continue
            if bar["t"].date() == exit_.date() and bar["t"] > _exit_floor(exit_):
                continue
            if entry < bar["t"] <= exit_:
                selected.append(bar)
    selected.sort(key=lambda bar: bar["t"])

    favorable = []
    adverse = []
    underwater = 0
    first_mfe = None
    for bar in selected:
        fav_price = bar["h"] if side == "LONG" else bar["l"]
        adv_price = bar["l"] if side == "LONG" else bar["h"]
        fav = signed_return_pct(side, entry_price, fav_price)
        adv = signed_return_pct(side, entry_price, adv_price)
        close_ret = signed_return_pct(side, entry_price, bar["c"])
        if fav is not None:
            favorable.append(fav)
            if fav >= 0.4 and first_mfe is None:
                first_mfe = bar["t"].isoformat()
        if adv is not None:
            adverse.append(adv)
        if close_ret is not None and close_ret < 0:
            underwater += 1
    rth_mfe = max([0.0, *favorable]) if selected else None
    rth_mae = min([0.0, *adverse]) if selected else None

    meta = trade.get("metadata") or {}
    canary = meta.get("overnight_gap_budget_canary") or {}
    partial = bool(canary.get("events"))
    observed_days = sorted(day for day, bars in bars_by_day.items()
                           if day not in {"missing_bar_days", "bar_error_days"} and bars)

    first_close = None
    for day in observed_days:
        if day < entry.date().isoformat() or day > exit_.date().isoformat():
            continue
        close_bar = bars_by_day[day][-1]
        # RTH full/half-day closes only; an after-hours entry cannot reuse the
        # 16:00 close that preceded it.  Incomplete intraday caches are skipped.
        if close_bar["t"].time() not in {time(13, 0), time(16, 0)}:
            continue
        if entry < close_bar["t"] <= exit_:
            first_close = signed_return_pct(side, entry_price, close_bar["c"])
            break

    gaps = []
    continuations = []
    for index in range(1, len(observed_days)):
        previous_day, day = observed_days[index - 1], observed_days[index]
        if previous_day < entry.date().isoformat() or day > exit_.date().isoformat():
            continue
        # Only adjacent observed trading caches are paired.  A missing weekday is
        # disclosed and prevents an interpolated/multi-day move being called a gap.
        expected = _weekdays(datetime.fromisoformat(previous_day).date() + timedelta(days=1),
                             datetime.fromisoformat(day).date())
        if expected != [day]:
            continue
        previous_bars = bars_by_day[previous_day] or []
        current_bars = bars_by_day[day] or []
        if not previous_bars or not current_bars:
            continue
        first_bar = current_bars[0]
        first_bar_open_time = first_bar["t"] - timedelta(minutes=1)
        if day == exit_.date().isoformat() and first_bar_open_time > exit_:
            continue
        # The 09:31 bar OPEN is 09:30 and is valid for a 09:30:xx exit;
        # its high/low/close remain forbidden until their timestamps precede exit.
        gap = signed_return_pct(side, previous_bars[-1]["c"], first_bar["o"])
        if gap is not None:
            gaps.append(gap)
        visible_current = [bar for bar in current_bars
                           if day != exit_.date().isoformat() or bar["t"] <= _exit_floor(exit_)]
        last_mark = None
        if day != exit_.date().isoformat() and visible_current:
            last_mark = visible_current[-1]["c"]
        elif not partial and float(trade.get("exit_price") or 0) > 0:
            last_mark = float(trade["exit_price"])
        elif visible_current:
            last_mark = visible_current[-1]["c"]
        continuation = (signed_return_pct(side, first_bar["o"], last_mark)
                        if last_mark is not None else None)
        if continuation is not None:
            continuations.append(continuation)
    full_rth_scope = (
        time(9, 30) <= entry.time() <= time(16)
        and time(9, 30) <= exit_.time() <= time(16)
        and not missing and not errors
    )
    signed_mfe = rth_mfe if full_rth_scope else None
    signed_mae = rth_mae if full_rth_scope else None
    final_return = None
    if trade.get("realized_pnl") is not None:
        final_return = float(trade["realized_pnl"]) / (entry_price * quantity) * 100.0
    execution_gap = any(meta.get(key) for key in (
        "execution_anomaly", "entry_uncorrectable", "exit_uncorrectable", "eod_close_fail_count",
    ))
    label = classify_path(
        final_return_pct=final_return,
        signed_mfe_pct=signed_mfe,
        first_close_return_pct=first_close,
        worst_overnight_gap_pct=min(gaps) if gaps else None,
        post_open_continuation_pct=min(continuations) if continuations else None,
        execution_or_identity_gap=execution_gap,
    )
    status = "OK" if full_rth_scope else "PARTIAL_RTH_ONLY"
    if not selected and first_close is None and not gaps:
        status = "UNMEASURABLE"
    return {
        **base,
        "path_status": status,
        "missing_bar_days": missing,
        "bar_error_days": errors,
        "signed_mfe_pct": signed_mfe,
        "signed_mae_pct": signed_mae,
        "rth_mfe_pct": rth_mfe,
        "rth_mae_pct": rth_mae,
        "first_mfe_0_4_time_et": first_mfe if full_rth_scope else None,
        "first_close_return_pct": first_close,
        "worst_overnight_gap_pct": min(gaps) if gaps else None,
        "post_open_continuation_pct": min(continuations) if continuations else None,
        "rth_underwater_minutes": underwater if selected else None,
        "rth_bars_used": len(selected),
        "partial_exit_legs_observed": partial,
        "final_gross_return_pct": final_return,
        "execution_anomaly_observed": execution_gap,
        "path_label": label,
    }


def enrich_trade(trade: dict[str, Any], bar_dir: Path) -> dict[str, Any]:
    output = {key: value for key, value in trade.items() if key != "metadata_json"}
    meta = trade.get("metadata") or {}
    entry_price = float(trade.get("entry_price") or 0)
    quantity = float(trade.get("quantity") or 0)
    try:
        initial_stop = float(meta["stop_loss"]) if meta.get("stop_loss") is not None else None
    except (TypeError, ValueError):
        initial_stop = None
    if initial_stop is not None and initial_stop <= 0:
        initial_stop = None
    risk = planned_risk_usd(
        entry_price=entry_price,
        entry_time_initial_stop_price=initial_stop,
        entry_quantity=quantity,
    )
    output["planned_risk_usd"] = risk
    output["net_r"] = net_r(trade.get("net_pnl_usd"), risk)
    output["initial_stop_source"] = ("trade_records.metadata_json.stop_loss(entry_frozen)"
                                     if initial_stop is not None else "MISSING_OR_INVALID")
    if not _explicit_timezone(trade.get("entry_time")) or not _explicit_timezone(trade.get("exit_time")):
        output.update(measure_trade_path(trade, {}))
        return output
    entry, exit_ = parse_et(trade["entry_time"]), parse_et(trade["exit_time"])
    bars_by_day: dict[str, list[dict[str, Any]] | None] = {}
    missing, errors = [], []
    for day in _weekdays(entry.date(), exit_.date()):
        try:
            bars_by_day[day] = read_bars(bar_dir, trade["symbol"], day)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            bars_by_day[day] = None
            errors.append(day)
        if bars_by_day[day] is None and day not in errors:
            missing.append(day)
    bars_by_day["missing_bar_days"] = missing  # type: ignore[assignment]
    bars_by_day["bar_error_days"] = errors  # type: ignore[assignment]
    output.update(measure_trade_path(trade, bars_by_day))
    return output


def _stratum(row: dict[str, Any]) -> tuple:
    return (row["source_family"], row.get("strategy_arm", "UNKNOWN"),
            row["session"], row["side"], row["cohort_era"])


def match_profitable_controls(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic no-replacement match; outcome is never a matching feature."""
    large = sorted((row for row in rows if (row.get("net_pnl_usd") is not None
                                             and row["net_pnl_usd"] <= LARGE_LOSS_USD)), key=lambda row: row["id"])
    winners = [row for row in rows if (row.get("net_pnl_usd") is not None and row["net_pnl_usd"] > 0)]
    used: set[int] = set()
    pairs = []
    for loss in large:
        key = _stratum(loss)
        candidates = [row for row in winners if row["id"] not in used and _stratum(row) == key]
        if not candidates:
            pairs.append({"large_loss_trade_id": loss["id"], "control_trade_id": None,
                          "match_status": "UNMATCHED_STRATUM"})
            continue
        def distance(row):
            risk_distance = 0.0
            if loss.get("planned_risk_usd") and row.get("planned_risk_usd"):
                risk_distance = abs(math.log(row["planned_risk_usd"] / loss["planned_risk_usd"]))
            date_distance = abs((parse_et(row["entry_time"]).date() - parse_et(loss["entry_time"]).date()).days)
            return risk_distance, date_distance, row["id"]
        control = min(candidates, key=distance)
        used.add(control["id"])
        pairs.append({
            "large_loss_trade_id": loss["id"], "control_trade_id": control["id"],
            "match_status": "MATCHED", "stratum": key,
            "risk_log_distance": distance(control)[0],
            "entry_date_distance_days": distance(control)[1],
        })
    return pairs


def _mean(values):
    values = [float(value) for value in values if value is not None]
    return statistics.mean(values) if values else None


def _median(values):
    values = [float(value) for value in values if value is not None]
    return statistics.median(values) if values else None


def summarize_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    nets = [row["net_pnl_usd"] for row in rows if row.get("net_pnl_usd") is not None]
    return {
        "n": len(rows),
        "measurable_net_n": len(nets),
        "net_usd_sum": sum(nets) if nets else None,
        "net_usd_mean": _mean(nets), "net_usd_median": _median(nets),
        "net_r_mean": _mean([row.get("net_r") for row in rows]),
        "planned_risk_coverage_n": sum(row.get("planned_risk_usd") is not None for row in rows),
        "full_path_coverage_n": sum(row.get("path_status") == "OK" for row in rows),
        "mfe_pct_mean": _mean([row.get("signed_mfe_pct") for row in rows]),
        "mae_pct_mean": _mean([row.get("signed_mae_pct") for row in rows]),
        "first_close_return_pct_mean": _mean([row.get("first_close_return_pct") for row in rows]),
        "path_labels": dict(Counter(row.get("path_label") or "other" for row in rows)),
    }


def build_report(db_path: Path = DEFAULT_DB, bar_dir: Path = DEFAULT_BARS,
                 start: str = "2026-12-01", end: str = "2026-12-14") -> dict[str, Any]:
    trades = load_trades(db_path, start, end)
    rows = [enrich_trade(trade, bar_dir) for trade in trades]
    large = [row for row in rows if row.get("net_pnl_usd") is not None and row["net_pnl_usd"] <= LARGE_LOSS_USD]
    winners = [row for row in rows if row.get("net_pnl_usd") is not None and row["net_pnl_usd"] > 0]
    strata: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        strata[_stratum(row)].append(row)
    return {
        "schema_version": "deb20261218-large-loss-path-v1",
        "record_only": True, "production_behavior_changed": False,
        "window": {"exit_date_start": start, "exit_date_end": end, "timezone": "America/New_York"},
        "definitions": {
            "large_loss_usd_max": LARGE_LOSS_USD, "profitable_control": "net_pnl_usd>0, all retained",
            "net": "pnl_net else realized_pnl-fees_est; unknown=NULL",
            "planned_risk": "abs(entry-entry_time_frozen_stop)*original_entry_quantity USD",
            "mfe_mae": "full post-entry/pre-exit RTH bars only; entry/exit containing bars excluded",
            "mae_sign": "negative=adverse", "r_units": "dimensionless",
            "classification": "descriptive, not causal; n<30 no stable-rule conclusion",
        },
        "coverage": {
            "closed_trades": len(rows), "unknown_net_n": sum(row["net_pnl_usd"] is None for row in rows),
            "large_loss_n": len(large), "profitable_control_n": len(winners),
            "full_path_n": sum(row["path_status"] == "OK" for row in rows),
            "partial_rth_only_n": sum(row["path_status"] == "PARTIAL_RTH_ONLY" for row in rows),
            "unmeasurable_path_n": sum(row["path_status"] not in {"OK", "PARTIAL_RTH_ONLY"} for row in rows),
            "path_status_counts": dict(Counter(row["path_status"] for row in rows)),
        },
        "groups": {"large_loss": summarize_group(large), "all_profitable_controls": summarize_group(winners)},
        "by_strategy_arm": {
            arm: {
                "large_loss": summarize_group([row for row in large if row.get("strategy_arm") == arm]),
                "profitable_controls": summarize_group([row for row in winners if row.get("strategy_arm") == arm]),
            } for arm in sorted({row.get("strategy_arm", "UNKNOWN") for row in rows})
        },
        "matched_controls": match_profitable_controls(rows),
        "strata": [
            {"key": {"source_family": key[0], "strategy_arm": key[1], "session": key[2],
                     "side": key[3], "cohort_era": key[4]},
             "large_loss": summarize_group([row for row in group if row in large]),
             "profitable_controls": summarize_group([row for row in group if row in winners])}
            for key, group in sorted(strata.items(), key=lambda item: str(item[0]))
        ],
        "trades": rows,
    }


def render_markdown(report: dict[str, Any]) -> str:
    coverage = report["coverage"]
    lines = [
        "# DEB-20261218 大亏路径与盈利对照（离线）", "",
        "> 描述性归因，不是因果或生产策略 PASS。净额未知/路径缺失保持 NULL。", "",
        f"- 平仓 {coverage['closed_trades']}；大亏 {coverage['large_loss_n']}；盈利对照 {coverage['profitable_control_n']}；净额未知 {coverage['unknown_net_n']}。",
        f"- 完整 RTH 路径 {coverage['full_path_n']}；仅部分 RTH {coverage['partial_rth_only_n']}；不可测 {coverage['unmeasurable_path_n']}。", "",
        "## 分组", "", "| 组 | n | 净额合计USD | 净R均值 | MFE%均值 | 首日收盘%均值 |", "|---|---:|---:|---:|---:|---:|",
    ]
    for name, group in report["groups"].items():
        def fmt(value):
            return "N/A" if value is None else f"{value:.4f}"
        lines.append(f"| {name} | {group['n']} | {fmt(group['net_usd_sum'])} | {fmt(group['net_r_mean'])} | {fmt(group['mfe_pct_mean'])} | {fmt(group['first_close_return_pct_mean'])} |")
    lines.extend(["", "## 按策略臂分栏", "", "| 策略臂 | 大亏n | 大亏净额USD | 大亏净R均值 | 盈利对照n | 盈利对照净R均值 |", "|---|---:|---:|---:|---:|---:|"])
    for arm, groups in report["by_strategy_arm"].items():
        loss, control = groups["large_loss"], groups["profitable_controls"]
        lines.append(f"| {arm} | {loss['n']} | {fmt(loss['net_usd_sum'])} | {fmt(loss['net_r_mean'])} | {control['n']} | {fmt(control['net_r_mean'])} |")
    lines.extend(["", "## 大亏逐笔", "", "| ID | 标的 | 方向 | 净额USD | 计划风险USD | 净R | 首日收盘% | 最差缺口% | 路径 |", "|---:|---|---|---:|---:|---:|---:|---:|---|"])
    for row in report["trades"]:
        if row.get("net_pnl_usd") is None or row["net_pnl_usd"] > LARGE_LOSS_USD:
            continue
        def fmt(value):
            return "N/A" if value is None else f"{value:.4f}"
        lines.append(f"| {row['id']} | {row['symbol']} | {row['side']} | {fmt(row['net_pnl_usd'])} | {fmt(row['planned_risk_usd'])} | {fmt(row['net_r'])} | {fmt(row['first_close_return_pct'])} | {fmt(row['worst_overnight_gap_pct'])} | {row['path_label']} |")
    lines.extend(["", "## 路径标签（同函数用于赢家）", "", "```json", json.dumps({name: group["path_labels"] for name, group in report["groups"].items()}, indent=2), "```", ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--bar-dir", type=Path, default=DEFAULT_BARS)
    parser.add_argument("--from", dest="start", default="2026-12-01")
    parser.add_argument("--to", dest="end", default="2026-12-14")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.db, args.bar_dir, args.start, args.end)
    write_new_text_atomic(args.output_json, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    write_new_text_atomic(args.output_md, render_markdown(report))
    print(json.dumps({"coverage": report["coverage"], "groups": report["groups"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
