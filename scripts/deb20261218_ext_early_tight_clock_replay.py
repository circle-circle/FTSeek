#!/usr/bin/env python3
"""DEB-20261218 EXT early-tight clock A/B, offline bar-proxy replay.

A is the actual ledger outcome.  B changes only same-day-premarket held_minutes
from entry-time to 09:30 ET.  No production exit function is called.  RTH bars
have no historical bid/ask, so all counterfactual prices are explicitly
NON_EXECUTABLE proxies and cannot support a production economic PASS.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import time, timedelta
import json
import math
from pathlib import Path
from typing import Any

from app.execution.fee_model import estimate_round_trip
from app.playbook.exit_engine import _get_factor_exit_config
from app.review.net_basis import resolve_net_pnl
from scripts.deb20261218_large_loss_path_attribution import (
    DEFAULT_BARS, DEFAULT_DB, _explicit_timezone, _json_object, connect_readonly, read_bars,
)
from scripts.deb20261218_offline_lib import (
    early_tight_time_window, normalize_side, parse_et, write_new_text_atomic,
)
from scripts.early_tight_acceptance_replay import _cluster, _stop_fill, _window_split

DEFAULT_SHADOW = DEFAULT_DB.parent / "premarket_exit_shadow.jsonl"
VARIANTS = (
    ("extreme_previous_bar_peak", "bar_extreme", 1, False),
    ("extreme_same_bar_peak", "bar_extreme", 0, False),
    ("close_previous_bar_peak", "bar_close", 1, False),
    ("extreme_previous_bar_peak_include_0945", "bar_extreme", 1, True),
)


def load_ext_trades(db_path: Path, start: str, end: str) -> list[dict[str, Any]]:
    sql = """
        SELECT id, symbol, direction, entry_time, exit_time, entry_price, exit_price,
               quantity, realized_pnl, pnl_net, fees_est, fees_source, exit_reason,
               owner_strategy, strategy_id, entry_session, config_version, metadata_json
        FROM trade_records
        WHERE source_type='PLAYBOOK_SIM' AND trade_mode='simulate'
          AND COALESCE(data_quality,'') IN ('clean','real')
          AND exit_time IS NOT NULL AND date(exit_time) BETWEEN ? AND ?
          AND (NOT json_valid(COALESCE(metadata_json,''))
               OR COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'') = '')
        ORDER BY entry_time, id
    """
    with connect_readonly(db_path) as conn:
        raw_rows = [dict(row) for row in conn.execute(sql, (start, end))]
    rows = []
    for row in raw_rows:
        meta = _json_object(row.get("metadata_json"))
        owner = str(row.get("owner_strategy") or row.get("strategy_id") or "")
        session = str(row.get("entry_session") or meta.get("entry_session") or meta.get("session") or "")
        if owner != "extended_hours_entry" or session != "premarket":
            continue
        row["metadata"] = meta
        gate_mode = str(meta.get("gate_mode") or "")
        row["strategy_arm"] = ("EXT_STRICT" if gate_mode == "strict"
                               else "EXT_RESEARCH" if gate_mode.startswith("research")
                               else "EXT_UNKNOWN")
        row["side"] = normalize_side(row.get("direction"))
        row["net_pnl_usd"] = resolve_net_pnl(row)
        rows.append(row)
    return rows


def _hhmm(value: Any) -> int | None:
    try:
        text = str(value).replace(":", "")
        return int(text)
    except (TypeError, ValueError):
        return None


def load_entry_day_states(path: Path, trades: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Latest <=09:29 entry-day state; never a later-day/final-MFE backfill."""
    wanted = {(row["symbol"], row["entry_time"], row["entry_time"][:10]): row["id"] for row in trades}
    selected: dict[int, dict[str, Any]] = {}
    malformed = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except (TypeError, ValueError):
                malformed += 1
                continue
            key = (row.get("symbol"), row.get("entry_time"), row.get("trade_date"))
            trade_id = wanted.get(key)
            minute = _hhmm(row.get("hhmm_et"))
            if trade_id is None or minute is None or minute > 929:
                continue
            candidate = {
                "trade_date": row.get("trade_date"), "hhmm_et": minute,
                "update_time": row.get("update_time"), "recorded_at": row.get("recorded_at"),
                "peak_price": row.get("peak_price"), "peak_profit_pct": row.get("peak_profit_pct"),
                "breakeven_triggered": row.get("breakeven_triggered"),
                "bid_price": row.get("bid_price"), "ask_price": row.get("ask_price"),
                "quote_age_seconds": row.get("quote_age_seconds"),
            }
            previous = selected.get(trade_id)
            if previous is None or (minute, str(row.get("update_time") or ""), str(row.get("recorded_at") or "")) >= (
                    previous["hhmm_et"], str(previous.get("update_time") or ""), str(previous.get("recorded_at") or "")):
                selected[trade_id] = candidate
    for trade in trades:
        trade_id = trade["id"]
        state = selected.get(trade_id)
        if state is None:
            selected[trade_id] = {"state_status": "MISSING_ENTRY_DAY_PREMARKET_STATE"}
            continue
        try:
            peak = float(state.get("peak_price") or 0)
            entry = float(trade["entry_price"])
            side = trade["side"]
            valid_peak = peak > 0 and ((side == "LONG" and peak >= entry) or (side == "SHORT" and peak <= entry))
            if not valid_peak or not isinstance(state.get("breakeven_triggered"), bool):
                raise ValueError("invalid peak/breakeven state")
            state["state_status"] = "OK"
        except (TypeError, ValueError):
            state["state_status"] = "INVALID_ENTRY_DAY_PREMARKET_STATE"
    selected["malformed_jsonl_lines"] = malformed  # type: ignore[index]
    return selected


def _exit_cfg(trade: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    return _get_factor_exit_config(
        list((trade.get("metadata") or {}).get("conditions") or []),
        cfg["factor_exit_rules"], direction=trade["side"],
    )


def _peak_return(side: str, entry: float, peak: float) -> float:
    return ((peak - entry) if side == "LONG" else (entry - peak)) / entry * 100.0


def _update_peak(side: str, peak: float, price: float) -> float:
    return max(peak, price) if side == "LONG" else min(peak, price)


def _tight_spec(trade: dict[str, Any], cfg: dict[str, Any]) -> tuple[float, float, str]:
    entry = float(trade["entry_price"])
    pct = float(cfg["early_tight_sl_pct"])
    basis = "fixed"
    atr = float((trade.get("metadata") or {}).get("atr") or 0)
    if cfg["early_tight_sl_atr_enabled"] and atr > 0:
        atr_pct = atr / entry * 100.0
        candidate = max(pct, min(float(cfg["early_tight_sl_pct_max"]),
                                float(cfg["early_tight_sl_atr_mult"]) * atr_pct))
        if candidate > pct:
            pct = candidate
            basis = f"atr={atr_pct:.6f}%x{cfg['early_tight_sl_atr_mult']}"
    tight = entry * (1 - pct / 100.0) if trade["side"] == "LONG" else entry * (1 + pct / 100.0)
    return tight, pct, basis


def _canary_before_candidate(trade: dict[str, Any], candidate_day: str) -> dict[str, float]:
    events = ((trade.get("metadata") or {}).get("overnight_gap_budget_canary") or {}).get("events") or []
    gross = fees = qty = 0.0
    for event in events:
        # Candidate time is entry-day 09:45–10:00.  Same-day canary trims run
        # 15:40–15:50 ET, hence are future events and must not reduce quantity.
        if not isinstance(event, dict) or str(event.get("date_et") or "") >= candidate_day:
            continue
        event_qty = float(event.get("qty") or 0)
        event_gross = event.get("gross_pnl")
        event_exit_fees = event.get("exit_fees_est")
        if event_qty <= 0 or event_gross is None or event_exit_fees is None:
            continue
        qty += event_qty
        gross += float(event_gross)
        fees += float(event_exit_fees)
    return {"qty": qty, "gross": gross, "exit_fees": fees}


def _counterfactual_net(trade: dict[str, Any], candidate_price: float, candidate_day: str) -> dict[str, Any]:
    side = trade["side"]
    entry = float(trade["entry_price"])
    original_qty = float(trade["quantity"])
    prior = _canary_before_candidate(trade, candidate_day)
    remaining = original_qty - prior["qty"]
    if remaining <= 0:
        return {"candidate_net": None, "delta_net": None, "status": "INVALID_REMAINING_QUANTITY"}
    sign = 1.0 if side == "LONG" else -1.0
    remaining_gross = sign * (candidate_price - entry) * remaining
    candidate_gross = prior["gross"] + remaining_gross
    actual_net = trade.get("net_pnl_usd")
    actual_fees = trade.get("fees_est")
    if actual_net is None or actual_fees is None or trade.get("realized_pnl") is None:
        return {"candidate_net": None, "delta_net": None, "candidate_gross": candidate_gross,
                "remaining_qty": remaining, "status": "ECONOMIC_UNMEASURABLE"}
    estimated_remaining_fee = float(estimate_round_trip(
        remaining, entry, candidate_price, side,
        trade_date=candidate_day, exit_date=candidate_day,
    )["total"])
    # Never book fee savings versus the actual multi-leg ledger.  Candidate fees
    # are the higher of actual total fees and prior exit + estimated remaining RT.
    candidate_fees = max(float(actual_fees), prior["exit_fees"] + estimated_remaining_fee)
    candidate_net = candidate_gross - candidate_fees
    return {
        "candidate_gross": candidate_gross, "candidate_fees": candidate_fees,
        "candidate_net": candidate_net, "actual_net": float(actual_net),
        "delta_net": candidate_net - float(actual_net), "remaining_qty": remaining,
        "prior_partial_gross": prior["gross"], "prior_partial_exit_fees": prior["exit_fees"],
        "fee_savings_allowed": False, "status": "BAR_PROXY_NON_EXECUTABLE",
    }


def replay_trade_clock(
    trade: dict[str, Any], bars: list[dict[str, Any]] | None,
    state: dict[str, Any], cfg: dict[str, Any], *,
    sample_source: str = "bar_extreme", peak_lag: int = 1,
    include_0945: bool = False,
) -> dict[str, Any]:
    base = {
        "trade_id": trade["id"], "symbol": trade["symbol"], "side": trade["side"],
        "strategy_arm": trade.get("strategy_arm", "EXT_UNKNOWN"),
        "date": trade["entry_time"][:10], "entry_time": trade["entry_time"],
        "actual_exit_time": trade["exit_time"], "actual_net": trade.get("net_pnl_usd"),
        "sample_source": sample_source, "peak_lag": peak_lag, "include_0945": include_0945,
        "admissible_counterfactual": not include_0945,
        "time_eligible_bars_actual_entry": 0, "time_eligible_bars_rth_open": 0,
        "price_kind": "BAR_PROXY_NON_EXECUTABLE", "executable_bid_ask": None,
    }
    if not cfg.get("early_tight_sl_enabled"):
        return {**base, "status": "EARLY_TIGHT_DISABLED"}
    if not _explicit_timezone(trade.get("entry_time")) or not _explicit_timezone(trade.get("exit_time")):
        return {**base, "status": "AMBIGUOUS_TIMESTAMP"}
    if trade["side"] not in {"LONG", "SHORT"} or not bars:
        return {**base, "status": "NOT_REPLAYABLE_MISSING_BARS_OR_DIRECTION"}
    if state.get("state_status") != "OK":
        return {**base, "status": "NOT_REPLAYABLE_PREMARKET_STATE", "state_status": state.get("state_status")}
    meta = trade.get("metadata") or {}
    initial = float(meta.get("stop_loss") or 0)
    entry_price = float(trade.get("entry_price") or 0)
    if initial <= 0 or entry_price <= 0 or trade.get("net_pnl_usd") is None:
        return {**base, "status": "NOT_REPLAYABLE_LEDGER_OR_STOP"}
    tight, tight_pct, tight_basis = _tight_spec(trade, cfg)
    tighter = tight > initial if trade["side"] == "LONG" else tight < initial
    if not tighter:
        return {**base, "status": "EARLY_TIGHT_NOT_TIGHTER", "tight_sl": tight, "initial_sl": initial}

    entry = parse_et(trade["entry_time"])
    actual_exit = parse_et(trade["exit_time"])
    if entry.date() != actual_exit.date() and actual_exit.date() < entry.date():
        return {**base, "status": "INVALID_TIME_ORDER"}
    exit_floor = actual_exit.replace(second=0, microsecond=0)
    peak = float(state["peak_price"])
    be_pct = float(_exit_cfg(trade, cfg).get("breakeven_at_pct", 0.5))
    snapshot_be = bool(state["breakeven_triggered"])
    eligible_seen = False
    for bar in bars:
        stamp = bar["t"]
        if stamp.date() != entry.date() or stamp.time() < time(9, 31) or stamp > exit_floor:
            continue
        fav = bar["h"] if trade["side"] == "LONG" else bar["l"]
        adverse = bar["l"] if trade["side"] == "LONG" else bar["h"]
        if sample_source == "bar_close":
            fav = adverse = bar["c"]
        previous_peak = peak
        if peak_lag == 0:
            peak = _update_peak(trade["side"], peak, fav)
        gate_peak = peak if peak_lag == 0 else previous_peak
        first_allowed = time(9, 45) if include_0945 else time(9, 46)
        if stamp.time() < first_allowed or stamp.time() > time(10, 0):
            if peak_lag == 1:
                peak = _update_peak(trade["side"], peak, fav)
            continue
        current = early_tight_time_window(entry, stamp, "actual_entry",
                                          max_held_minutes=float(cfg["early_tight_sl_minutes"]))
        candidate = early_tight_time_window(entry, stamp, "rth_open",
                                            max_held_minutes=float(cfg["early_tight_sl_minutes"]))
        actual_expiry = entry + timedelta(minutes=float(cfg["early_tight_sl_minutes"]))
        actual_intrabar_boundary = (
            stamp - timedelta(minutes=1) < actual_expiry <= stamp
            and actual_expiry.time() >= time(9, 45)
        )
        actual_potentially_eligible = current["eligible"] or actual_intrabar_boundary
        base["time_eligible_bars_actual_entry"] += int(current["eligible"])
        base["time_eligible_bars_rth_open"] += int(candidate["eligible"])
        if not candidate["eligible"]:
            if peak_lag == 1:
                peak = _update_peak(trade["side"], peak, fav)
            continue
        eligible_seen = True
        peak_pct = _peak_return(trade["side"], entry_price, gate_peak)
        be_active = snapshot_be or peak_pct >= be_pct
        mfe_allowed = float(cfg["early_tight_sl_mfe_gate"]) <= 0 or peak_pct < float(cfg["early_tight_sl_mfe_gate"])
        hit = adverse <= tight if trade["side"] == "LONG" else adverse >= tight
        hard_overlap = ((bar["l"] <= initial) if trade["side"] == "LONG" else (bar["h"] >= initial))
        if not be_active and mfe_allowed and hit:
            gap_fill = _stop_fill(trade["side"], tight, [None, bar["o"], bar["h"], bar["l"], bar["c"]])
            adverse_fill = adverse
            economics = _counterfactual_net(trade, gap_fill, stamp.date().isoformat())
            adverse_economics = _counterfactual_net(trade, adverse_fill, stamp.date().isoformat())
            status = "NEW_TRIGGER_BAR_PROXY" if not actual_potentially_eligible else "TRIGGER_TIME_ELIGIBLE_IN_BOTH"
            if hard_overlap and sample_source == "bar_extreme":
                status = "AMBIGUOUS_HARD_OVERLAP"
            return {
                **base, "status": status, "candidate_exit_time_et": stamp.isoformat(),
                "candidate_exit_price_gap_aware_proxy": gap_fill,
                "candidate_exit_price_adverse_proxy": adverse_fill,
                "initial_sl": initial, "tight_sl": tight, "tight_pct": tight_pct,
                "tight_basis": tight_basis, "peak_pct_at_gate": peak_pct,
                "breakeven_active": be_active, "premarket_state_time": state.get("update_time"),
                "new_time_window": not actual_potentially_eligible,
                "actual_arm_intrabar_boundary": actual_intrabar_boundary,
                "hard_initial_stop_same_bar": hard_overlap,
                "economics_gap_aware": economics, "economics_adverse": adverse_economics,
                "delta_net": economics.get("delta_net"),
            }
        if peak_lag == 1:
            peak = _update_peak(trade["side"], peak, fav)
    return {
        **base, "status": "NO_TRIGGER" if eligible_seen else "NO_CANDIDATE_WINDOW",
        "initial_sl": initial, "tight_sl": tight, "tight_pct": tight_pct, "tight_basis": tight_basis,
        "delta_net": 0.0,
    }


def _variant_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    replayable = []
    for row in rows:
        if row["status"] in {"NEW_TRIGGER_BAR_PROXY", "TRIGGER_TIME_ELIGIBLE_IN_BOTH",
                             "NO_TRIGGER", "NO_CANDIDATE_WINDOW"}:
            item = dict(row)
            if row["status"] != "NEW_TRIGGER_BAR_PROXY":
                item["delta_net"] = 0.0
            if item.get("delta_net") is not None:
                replayable.append(item)
    deltas = [float(row["delta_net"]) for row in replayable]
    adverse_deltas = [
        float(row["economics_adverse"]["delta_net"])
        if row["status"] == "NEW_TRIGGER_BAR_PROXY" and row.get("economics_adverse", {}).get("delta_net") is not None
        else 0.0 for row in replayable
    ]
    triggers = [row for row in replayable if row["status"] == "NEW_TRIGGER_BAR_PROXY"]
    total = sum(deltas)
    adverse_total = sum(adverse_deltas)
    n_days = len({row["date"] for row in replayable})
    return {
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "paired_replayable_n": len(replayable), "new_trigger_n": len(triggers),
        "both_time_eligible_zero_delta_n": sum(row["status"] == "TRIGGER_TIME_ELIGIBLE_IN_BOTH" for row in replayable),
        "delta_net_bar_proxy": total,
        "delta_without_largest_beneficiary": total - max(deltas) if deltas else None,
        "delta_net_adverse_bar_proxy": adverse_total,
        "adverse_delta_without_largest_beneficiary": adverse_total - max(adverse_deltas) if adverse_deltas else None,
        "actual_winner_miss_n": sum(row["actual_net"] > 0 and row["delta_net"] < 0 for row in triggers),
        "actual_loser_improved_n": sum(row["actual_net"] < 0 and row["delta_net"] > 0 for row in triggers),
        "time_eligible_bars_actual_entry": sum(row["time_eligible_bars_actual_entry"] for row in rows),
        "time_eligible_bars_rth_open": sum(row["time_eligible_bars_rth_open"] for row in rows),
        "day_clustered_bar_proxy": _cluster(replayable),
        "window_split_bar_proxy": _window_split(replayable),
        "executable_quote_n": 0,
        "sample_gate": {"min_triggers": 30, "min_days": 10, "trigger_n": len(triggers),
                        "paired_days": n_days, "met": len(triggers) >= 30 and n_days >= 10},
        "sample_verdict": "EXPLORATORY" if len(triggers) >= 30 and n_days >= 10 else "EXPLORATORY_INSUFFICIENT_SAMPLE",
        "economic_verdict": "INSUFFICIENT_EXECUTABLE_DATA",
    }


def build_report(db_path: Path = DEFAULT_DB, bar_dir: Path = DEFAULT_BARS,
                 shadow_path: Path = DEFAULT_SHADOW, start: str = "2026-12-01",
                 end: str = "2026-12-14", cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    if cfg is None:
        from scripts.exit_path_replay import load_cfg
        cfg = load_cfg()
    trades = load_ext_trades(db_path, start, end)
    states = load_entry_day_states(shadow_path, trades)
    variants = {}
    for name, sample_source, peak_lag, include_0945 in VARIANTS:
        rows = []
        for trade in trades:
            try:
                bars = read_bars(bar_dir, trade["symbol"], trade["entry_time"][:10])
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                bars = None
            rows.append(replay_trade_clock(
                trade, bars, states.get(trade["id"], {}), cfg,
                sample_source=sample_source, peak_lag=peak_lag, include_0945=include_0945,
            ))
        variants[name] = {
            "summary": _variant_summary(rows),
            "by_arm": {arm: _variant_summary([row for row in rows if row.get("strategy_arm") == arm])
                       for arm in sorted({row.get("strategy_arm", "EXT_UNKNOWN") for row in rows})},
            "trades": rows,
        }
    primary = variants["extreme_previous_bar_peak"]["summary"]
    mechanism = primary["time_eligible_bars_rth_open"] > primary["time_eligible_bars_actual_entry"]
    cfg_public = {key: value for key, value in cfg.items() if key != "factor_exit_rules"}
    cfg_public["default_exit_cfg"] = dict((cfg.get("factor_exit_rules") or {}).get("default", {}))
    return {
        "schema_version": "deb20261218-ext-clock-replay-v1",
        "record_only": True, "production_behavior_changed": False,
        "window": {"exit_date_start": start, "exit_date_end": end, "timezone": "America/New_York"},
        "cohort_n": len(trades),
        "single_variable": "same-day EXT premarket early-tight held_minutes: entry_time -> 09:30 ET",
        "config_snapshot_current_parameters_on_history": cfg_public,
        "fidelity": {
            "baseline": "actual ledger outcome, other exits not reconstructed",
            "premarket_state": "latest <=09:29 entry-day premarket_exit_shadow; final MFE forbidden",
            "bar_labels": "minute-end ET; main first post-cooldown bar=09:46; 10:00 included",
            "prices": "OHLC proxies only; no historical RTH bid/ask; no executable economic verdict",
            "fees": "actual fees retained; no fee savings; same-day 15:40–15:50 canary is after candidate and excluded",
            "variant_admissibility": "include_0945 is non-admissible cooldown-boundary sensitivity only",
        },
        "mechanism_verdict": "MECHANISM_CONFIRMED" if mechanism else "MECHANISM_NOT_OBSERVED",
        "economic_verdict": "INSUFFICIENT_EXECUTABLE_DATA",
        "variants": variants,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# DEB-20261218 EXT 早期紧止损时钟离线 A/B", "",
        "> 仅 OHLC 反事实代理，不是可成交报价；经济判定恒为 INSUFFICIENT_EXECUTABLE_DATA。", "",
        f"- EXT 盘前平仓母体：{report['cohort_n']}。",
        f"- 机制判定：**{report['mechanism_verdict']}**；经济判定：**{report['economic_verdict']}**。",
        f"- 主口径样本门：**{report['variants']['extreme_previous_bar_peak']['summary']['sample_verdict']}**（触发<30或配对日<10不作经济结论）。", "",
        "| 变体 | 可配对n | 新增触发 | A时间窗bars | B时间窗bars | Δnet缺口代理USD | Δnet不利极值代理USD | 赢家误杀 |", "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, variant in report["variants"].items():
        s = variant["summary"]
        display_name = name + "（非准入，仅冷却边界敏感性）" if name.endswith("include_0945") else name
        lines.append(f"| {display_name} | {s['paired_replayable_n']} | {s['new_trigger_n']} | {s['time_eligible_bars_actual_entry']} | {s['time_eligible_bars_rth_open']} | {s['delta_net_bar_proxy']:.4f} | {s['delta_net_adverse_bar_proxy']:.4f} | {s['actual_winner_miss_n']} |")
    lines.extend(["", "## 主口径逐笔", "", "| ID | 标的 | 状态 | 候选时间ET | tight | Δnet代理USD |", "|---:|---|---|---|---:|---:|"])
    for row in report["variants"]["extreme_previous_bar_peak"]["trades"]:
        delta = row.get("delta_net")
        lines.append(f"| {row['trade_id']} | {row['symbol']} | {row['status']} | {row.get('candidate_exit_time_et') or 'N/A'} | {row.get('tight_sl') if row.get('tight_sl') is not None else 'N/A'} | {delta if delta is not None else 'N/A'} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--bar-dir", type=Path, default=DEFAULT_BARS)
    parser.add_argument("--shadow", type=Path, default=DEFAULT_SHADOW)
    parser.add_argument("--from", dest="start", default="2026-12-01")
    parser.add_argument("--to", dest="end", default="2026-12-14")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.db, args.bar_dir, args.shadow, args.start, args.end)
    write_new_text_atomic(args.output_json, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    write_new_text_atomic(args.output_md, render_markdown(report))
    print(json.dumps({"cohort_n": report["cohort_n"], "mechanism": report["mechanism_verdict"],
                      "economic": report["economic_verdict"],
                      "primary": report["variants"]["extreme_previous_bar_peak"]["summary"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
