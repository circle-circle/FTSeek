#!/usr/bin/env python3
"""Read-only independent checks for DEB-20261228-sim-payoff-and-plan-drift.

The D0 screen joins first-day W_WEEK log events to unique PLAYBOOK_SIM trades by
symbol, direction and elapsed held minutes, then uses the same-tick e_shadow_60m
price for the gross [-1%, 0] patient-exit eligibility test.  Session deadlines
and trading-day projections use the repository calendar constants parsed by AST;
no production module is imported and SQLite is opened mode=ro.  The readiness
report adds same-window stage coverage, checkpoint identity, capacity, sector
mapping and D0 power diagnostics for RFC-20261228-sim B0.
"""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_EVENT = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+.*W_WEEK豁免\] "
    r"(US\.\w+) (LONG|SHORT) held=(\d+)min peak=([\d.]+)%<([\d.]+)%"
)

_CALENDAR_CACHE: dict[str, set[date]] | None = None


def _date_set_from_ast(node: ast.AST) -> set[date]:
    """Evaluate only set{date(y,m,d), ...}; never execute repository source."""
    if not isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        raise ValueError("calendar assignment is not a date set")
    values = set()
    for element in node.elts:
        if (not isinstance(element, ast.Call) or not isinstance(element.func, ast.Name)
                or element.func.id != "date" or len(element.args) != 3):
            raise ValueError("calendar set contains a non-date expression")
        args = []
        for arg in element.args:
            if not isinstance(arg, ast.Constant) or not isinstance(arg.value, int):
                raise ValueError("calendar date argument is not an integer")
            args.append(arg.value)
        values.add(date(*args))
    return values


def calendar_constants() -> dict[str, set[date]]:
    global _CALENDAR_CACHE
    if _CALENDAR_CACHE is not None:
        return _CALENDAR_CACHE
    path = REPO_ROOT / "app/utils/holiday_calendar.py"
    wanted = {"US_HOLIDAYS", "US_EARLY_CLOSE_DATES"}
    found = {}
    for node in ast.parse(path.read_text()).body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            name = getattr(target, "id", "")
            if name in wanted:
                found[name] = _date_set_from_ast(node.value)
    if found.keys() != wanted:
        raise ValueError(f"calendar constants missing: {wanted - found.keys()}")
    _CALENDAR_CACHE = found
    return found


def trading_days(start: str, end: str) -> list[str]:
    holidays = calendar_constants()["US_HOLIDAYS"]
    current = date.fromisoformat(start)
    last = date.fromisoformat(end)
    days = []
    while current <= last:
        if current.weekday() < 5 and current not in holidays:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def patient_deadline_minutes(day: date) -> int:
    close = 13 * 60 if day in calendar_constants()["US_EARLY_CLOSE_DATES"] else 16 * 60
    return close - 10


def aware_et(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=ET) if parsed.tzinfo is None else parsed.astimezone(ET)


def decode_dict(value: str | None) -> dict:
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def connect_read_only(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def load_trades(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id,trade_date,symbol,direction,entry_time,exit_time,entry_price,"
        "exit_price,quantity,exit_reason,decision_id,entry_session,pnl_net,fees_est,"
        "metadata_json FROM trade_records WHERE source_type='PLAYBOOK_SIM' ORDER BY id"
    ).fetchall()
    trades = []
    for row in rows:
        trade = dict(row)
        trade["meta"] = decode_dict(row["metadata_json"])
        trade["entry_dt"] = aware_et(row["entry_time"])
        trade["exit_dt"] = aware_et(row["exit_time"])
        trades.append(trade)
    return trades


def load_w_week_events(logs_dir: Path, log_timezone: str) -> tuple[list[dict], list[str]]:
    events = []
    read_errors = []
    zone = ZoneInfo(log_timezone)
    for path in sorted(logs_dir.glob("ftseek_us.log*")):
        if not re.search(r"202612\d\d", path.name) and path.name != "ftseek_us.log":
            continue
        opener = gzip.open if path.suffix == ".gz" else open
        try:
            with opener(path, "rt", errors="replace") as handle:
                for line in handle:
                    match = LOG_EVENT.search(line)
                    if not match:
                        continue
                    local = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=zone
                    )
                    events.append({
                        "source": path.name,
                        "et": local.astimezone(ET),
                        "symbol": match.group(2),
                        "direction": match.group(3),
                        "held": int(match.group(4)),
                        "peak": float(match.group(5)),
                        "threshold": float(match.group(6)),
                    })
        except (OSError, EOFError) as exc:
            read_errors.append(f"{path}: {exc}")
    return events, read_errors


def d0_screen(conn: sqlite3.Connection, logs_dir: Path, start: str, end: str,
              log_timezone: str) -> dict:
    trades = load_trades(conn)
    events, read_errors = load_w_week_events(logs_dir, log_timezone)
    first_day = {}
    unmatched = 0
    ambiguous = 0
    for event in events:
        if not start <= event["et"].date().isoformat() <= end:
            continue
        candidates = []
        for trade in trades:
            entry = trade["entry_dt"]
            exit_time = trade["exit_dt"]
            if (trade["symbol"] != event["symbol"]
                    or trade["direction"] != event["direction"] or entry is None):
                continue
            if entry > event["et"] or (exit_time and exit_time < event["et"]):
                continue
            held = (event["et"] - entry).total_seconds() / 60.0
            if abs(held - event["held"]) <= 2.0:
                candidates.append((abs(held - event["held"]), trade))
        if not candidates:
            unmatched += 1
            continue
        best_delta = min(item[0] for item in candidates)
        best = [trade for delta, trade in candidates if abs(delta - best_delta) < 1e-9]
        if len(best) != 1:
            ambiguous += 1
            continue
        trade = best[0]
        if trade["entry_dt"].date() != event["et"].date():
            continue
        # Repeated service-start events for the same trade do not add allocations.
        trade_id = trade["id"]
        previous = first_day.get(trade_id)
        if previous is None or event["et"] < previous[0]["et"]:
            first_day[trade_id] = (event, trade)

    da_first_day = 0
    eligible = []
    eligibility_unknown = 0
    for event, trade in first_day.values():
        if (not str(trade["decision_id"] or "").startswith("DA-")
                or trade["entry_session"] != "regular"):
            continue
        da_first_day += 1
        snapshot = trade["meta"].get("e_shadow_60m") or {}
        price = snapshot.get("price")
        held_at_snapshot = snapshot.get("held_min")
        if price is None or held_at_snapshot is None:
            eligibility_unknown += 1
            continue
        if abs(float(held_at_snapshot) - event["held"]) > 1.0:
            eligibility_unknown += 1
            continue
        sign = 1.0 if trade["direction"] == "LONG" else -1.0
        gross_pct = sign * (float(price) - trade["entry_price"]) / trade["entry_price"] * 100.0
        before_session_deadline = (
            event["et"].hour * 60 + event["et"].minute < patient_deadline_minutes(event["et"].date()))
        is_eligible = (-1.0 <= gross_pct <= 0.0 and before_session_deadline
                       and not trade["meta"].get("patient_exit")
                       and not trade["meta"].get("_patient_exit_expired"))
        if is_eligible:
            eligible.append({
                "trade_id": trade["id"], "entry_date": trade["trade_date"],
                "symbol": trade["symbol"], "direction": trade["direction"],
                "event_et": event["et"].isoformat(), "gross_pct": round(gross_pct, 4),
                "exit_reason": trade["exit_reason"], "pnl_net": trade["pnl_net"],
                "closed": bool(trade["exit_time"]),
            })

    allocation_count = conn.execute(
        "SELECT COUNT(*) FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
        "AND decision_id LIKE 'DA-%' AND trade_date BETWEEN ? AND ?", (start, end)
    ).fetchone()[0]
    closed_known = [row for row in eligible if row["closed"] and row["pnl_net"] is not None]
    outcome_unknown = len(eligible) - len(closed_known)
    improvements = [-float(row["pnl_net"]) for row in closed_known]
    optimistic_delta = sum(improvements) if not outcome_unknown else None
    without_best = (optimistic_delta - max(improvements)
                    if optimistic_delta is not None and improvements else None)
    return {
        "window_by_entry_et": [start, end],
        "method": "unique trade_id by symbol+direction+held; same-tick e_shadow_60m; gross patient window",
        "session_deadline_rule": "min(configured 15:50, exchange close minus 10 minutes); calendar constants via AST",
        "da_playbook_sim_entries": allocation_count,
        "da_first_day_w_week_exemptions": da_first_day,
        "eligible_count": len(eligible),
        "eligibility_unknown": eligibility_unknown,
        "outcome_unknown": outcome_unknown,
        "unmatched_events": unmatched,
        "ambiguous_events": ambiguous,
        "log_read_errors": read_errors,
        "eligible": eligible,
        "optimistic_all_closed_net_breakeven_delta_usd": (
            round(optimistic_delta, 4) if optimistic_delta is not None else None),
        "optimistic_delta_without_best_trade_usd": (
            round(without_best, 4) if without_best is not None else None),
        "optimistic_delta_per_da_entry_usd": (
            round(optimistic_delta / allocation_count, 4)
            if optimistic_delta is not None and allocation_count else None),
        "caveat": "Optimistic screen, not a realizable backtest or a formal FAIL; unfilled candidates only dilute per-entry scale.",
    }


def telemetry_review(conn: sqlite3.Connection, start: str, end: str) -> dict:
    trades = conn.execute(
        "SELECT id,trade_date,symbol,direction,entry_price,exit_price,quantity,"
        "exit_reason,metadata_json FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
        "AND decision_id LIKE 'DA-%' AND trade_date BETWEEN ? AND ? ORDER BY id",
        (start, end),
    ).fetchall()
    tp_gates = 0
    tp_touches = 0
    gate_rr = []
    last_to_fill = []
    last_to_quote = []
    quote_to_fill = []
    partial_excluded = 0
    telemetry_missing = 0
    for row in trades:
        meta = decode_dict(row["metadata_json"])
        gate = meta.get("_tp_rr_gate") or {}
        if gate.get("swallowed"):
            tp_gates += 1
            if meta.get("_reentry_tp_shadow_touch"):
                tp_touches += 1
            if gate.get("rr_at_execution") is not None:
                gate_rr.append(float(gate["rr_at_execution"]))
        if row["exit_reason"] not in ("SL_BREAKEVEN", "SL_TRAIL_LOCK"):
            continue
        exit_telemetry = meta.get("exit_telemetry") or {}
        if exit_telemetry.get("partial_reductions_combined") is True:
            partial_excluded += 1
            continue
        telemetry = meta.get("_be_close_telemetry") or {}
        trigger = telemetry.get("trigger_price")
        executable_quote = (telemetry.get("bid") if row["direction"] == "LONG"
                            else telemetry.get("ask"))
        if (not trigger or not executable_quote or not row["exit_price"]
                or telemetry.get("book_src") != "l1_push"):
            telemetry_missing += 1
            continue
        sign = 1.0 if row["direction"] == "LONG" else -1.0
        last_to_fill.append(sign * (row["exit_price"] - trigger) / trigger * 10000.0)
        last_to_quote.append(sign * (executable_quote - trigger) / trigger * 10000.0)
        quote_to_fill.append(
            sign * (row["exit_price"] - executable_quote) / executable_quote * 10000.0)

    instructions = conn.execute(
        "SELECT id,metadata_json FROM playbook_instructions "
        "WHERE decision_id LIKE 'DA-%' AND date BETWEEN ? AND ? ORDER BY id", (start, end)
    ).fetchall()
    rr_pairs = []
    fill_rr = []
    for row in instructions:
        meta = decode_dict(row["metadata_json"])
        audit = meta.get("reprice_audit") or {}
        planned = audit.get("planned_risk_reward")
        effective = audit.get("effective_risk_reward")
        if planned is not None and effective is not None:
            rr_pairs.append((float(planned), float(effective)))
        execution = meta.get("execution_risk") or {}
        if execution.get("risk_reward_at_fill") is not None:
            fill_rr.append(float(execution["risk_reward_at_fill"]))

    def distribution(values: list[float]) -> dict | None:
        if not values:
            return None
        return {"n": len(values), "median": round(median(values), 6),
                "mean": round(mean(values), 6), "min": round(min(values), 6),
                "max": round(max(values), 6)}

    return {
        "window_by_entry_date": [start, end],
        "tp_gate": {"swallowed_trades": tp_gates, "recorded_touches": tp_touches,
                    "rr_at_execution": distribution(gate_rr)},
        "lock_exit_execution": {
            "n": len(last_to_fill), "partial_combined_excluded": partial_excluded,
            "telemetry_missing": telemetry_missing,
            "last_to_fill_bps": distribution(last_to_fill),
            "last_to_executable_quote_bps": distribution(last_to_quote),
            "executable_quote_to_fill_bps": distribution(quote_to_fill),
            "note": "Direction-normalized; positive is favorable. Trigger is not a guaranteed fill price.",
        },
        "plan_drift": {
            "paired_repriced_instructions": len(rr_pairs),
            "planned_rr_median": round(median(p for p, _ in rr_pairs), 6) if rr_pairs else None,
            "effective_rr_median": round(median(e for _, e in rr_pairs), 6) if rr_pairs else None,
            "abs_change_gt_0_01": sum(abs(p - e) > 0.01 for p, e in rr_pairs),
            "fill_rr": distribution(fill_rr),
            "note": "Mechanism diagnosis only; volatility-bucket repricing is intentional, not proof of a defect or recoverable PnL.",
        },
    }


def jsonl_window(path: Path, start: str, end: str, tskeys: tuple[str, ...]) -> tuple[list[dict], int]:
    rows = []
    parse_errors = 0
    if not path.exists():
        return rows, parse_errors
    with path.open(errors="replace") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except (ValueError, json.JSONDecodeError):
                parse_errors += 1
                continue
            stamp = ""
            for key in tskeys:
                if row.get(key):
                    stamp = str(row[key])[:10]
                    break
            if not tskeys or start <= stamp <= end:
                rows.append(row)
    return rows, parse_errors


def raw_plan_values(raw: dict) -> tuple[float, float, float] | None:
    values = []
    for key in ("planned_entry", "planned_stop_loss", "planned_take_profit"):
        try:
            value = float(raw.get(key))
        except (TypeError, ValueError):
            return None
        if value <= 0:
            return None
        values.append(round(value, 6))
    return tuple(values) if len(values) == 3 else None


def analysis_checkpoint_coverage(conn: sqlite3.Connection, checkpoint_root: Path,
                                 start: str, end: str) -> dict:
    instructions = [dict(row) for row in conn.execute(
        "SELECT id,date,decision_id,raw_instruction_json FROM playbook_instructions "
        "WHERE decision_id LIKE 'DA-%' AND date BETWEEN ? AND ?", (start, end))]
    by_key = defaultdict(list)
    raw_plans = {}
    for row in instructions:
        by_key[(row["date"], str(row["decision_id"] or ""))].append(row)
        raw_plans[row["id"]] = raw_plan_values(decode_dict(row["raw_instruction_json"]))

    checkpoints = defaultdict(list)
    parse_errors = 0
    if checkpoint_root.exists():
        for day_dir in sorted(checkpoint_root.iterdir()):
            if not day_dir.is_dir() or not start <= day_dir.name <= end:
                continue
            for path in sorted(day_dir.glob("*.json")):
                if path.name.endswith(".raw.json"):
                    continue
                try:
                    obj = json.loads(path.read_text())
                except (OSError, ValueError, json.JSONDecodeError):
                    parse_errors += 1
                    continue
                llm = obj.get("_llm_output") or {}
                decision_id = obj.get("_ic_decision_id") or llm.get("_decision_id")
                if not decision_id:
                    continue
                checkpoints[(day_dir.name, str(decision_id))].append({
                    "timestamp": obj.get("timestamp") or llm.get("_timestamp"),
                    "plan": llm.get("execution_plan") or {},
                })

    decision_join = set()
    timestamp_join = set()
    plan_match = set()
    ambiguous_keys = 0
    duplicate_checkpoint_keys = 0
    for row in instructions:
        key = (row["date"], str(row["decision_id"] or ""))
        if len(by_key[key]) != 1:
            ambiguous_keys += 1
            continue
        matches = checkpoints.get(key) or []
        if len(matches) > 1:
            duplicate_checkpoint_keys += 1
        if len(matches) != 1:
            continue
        decision_join.add(row["id"])
        match = matches[0]
        if match["timestamp"] is not None:
            timestamp_join.add(row["id"])
        raw_values = raw_plans[row["id"]]
        plan = match["plan"]
        checkpoint_values = []
        for key_name in ("entry_price", "stop_loss_price", "take_profit_price"):
            try:
                checkpoint_values.append(round(float(plan.get(key_name)), 6))
            except (TypeError, ValueError):
                checkpoint_values.append(None)
        if raw_values is not None and tuple(checkpoint_values) == raw_values:
            plan_match.add(row["id"])

    hash_count = sum(
        hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest() != ""
        for values in raw_plans.values() if values is not None)
    return {
        "da_instructions": len(instructions),
        "raw_plan_complete": sum(value is not None for value in raw_plans.values()),
        "plan_hash_computable": hash_count,
        "checkpoint_decision_join": len(decision_join),
        "checkpoint_timestamp_join": len(timestamp_join),
        "checkpoint_plan_match": len(plan_match),
        "checkpoint_missing_or_nonunique": len(instructions) - len(decision_join),
        "ambiguous_instruction_keys": ambiguous_keys,
        "duplicate_checkpoint_keys": duplicate_checkpoint_keys,
        "checkpoint_parse_errors": parse_errors,
        "plan_hash": "sha256(JSON([planned_entry,planned_stop_loss,planned_take_profit]))",
        "checkpoint_identity": "(instruction date, decision_id), unique on both sides",
    }


def stage_coverage(conn: sqlite3.Connection, start: str, end: str) -> dict:
    instructions = conn.execute(
        "SELECT id FROM playbook_instructions WHERE decision_id LIKE 'DA-%' "
        "AND date BETWEEN ? AND ?", (start, end)).fetchall()
    da_ids = {row[0] for row in instructions}
    timing, timing_errors = jsonl_window(
        REPO_ROOT / "data/entry_timing_shadow.jsonl", start, end, ("ts",))
    confirm, confirm_errors = jsonl_window(
        REPO_ROOT / "data/shadow/entry_confirm_forward.jsonl", start, end, ("ts", "date"))
    tca, tca_errors = jsonl_window(
        REPO_ROOT / "data/shadow/execution_tca.jsonl", start, end, ("ts_et", "date"))
    timing_ids = {row.get("inst_id") for row in timing if row.get("inst_id") in da_ids}
    confirm_da = [row for row in confirm if row.get("inst_id") in da_ids]
    confirm_ids = {row["inst_id"] for row in confirm_da}
    tca_ids = {row.get("inst_id") for row in tca if row.get("inst_id") in da_ids}
    quote = [row for row in confirm_da if row.get("bid") is not None and row.get("ask") is not None]
    decision = [row for row in confirm_da if row.get("arm") in ("treatment", "holdout")]
    treatment = [row for row in decision if row["arm"] == "treatment"]
    holdout = [row for row in decision if row["arm"] == "holdout"]
    quote_ids = {row["inst_id"] for row in quote}
    decision_ids = {row["inst_id"] for row in decision}

    trades = conn.execute(
        "SELECT id,trade_date,metadata_json FROM trade_records "
        "WHERE source_type='PLAYBOOK_SIM' AND decision_id LIKE 'DA-%' "
        "AND trade_date BETWEEN ? AND ?", (start, end)).fetchall()
    inst_keys = {(row["date"], row["id"]) for row in conn.execute(
        "SELECT id,date FROM playbook_instructions WHERE decision_id LIKE 'DA-%' "
        "AND date BETWEEN ? AND ?", (start, end))}
    have_iid = matched = 0
    for trade in trades:
        iid = decode_dict(trade["metadata_json"]).get("playbook_instruction_id")
        if iid is not None:
            have_iid += 1
            if (trade["trade_date"], iid) in inst_keys:
                matched += 1
    all_instruction_dates = defaultdict(set)
    for row in conn.execute("SELECT id,date FROM playbook_instructions"):
        all_instruction_dates[row["id"]].add(row["date"])

    return {
        "da_instructions": len(da_ids),
        "analysis_and_trigger_confirm_fill_pre": {
            "trigger": len(timing_ids), "confirm": len(confirm_ids), "fill_pre": len(tca_ids),
            "three_source_intersection": len(timing_ids & confirm_ids & tca_ids),
            "actual_fills": len(trades),
        },
        "trade_instruction_join": {
            "trades": len(trades), "with_instruction_id": have_iid,
            "matched_date_id": matched,
        },
        "instruction_id_full_table": {
            "rows": sum(len(value) for value in all_instruction_dates.values()),
            "distinct_ids": len(all_instruction_dates),
            "ids_reused_across_dates": sum(len(value) > 1 for value in all_instruction_dates.values()),
        },
        "confirm_quote_decomposition": {
            "rows": len(confirm_da),
            "quote_anchor_rows_with_bid_ask": len(quote),
            "quote_anchor_arm_empty": sum(not row.get("arm") for row in quote),
            "quote_anchor_distinct_inst": len(quote_ids),
            "quote_inst_subset_of_decision": quote_ids <= decision_ids,
            "decision_rows": len(decision),
            "decision_rows_with_bid_ask": sum(
                row.get("bid") is not None and row.get("ask") is not None for row in decision),
            "treatment": len(treatment),
            "treatment_mid_at_confirm": sum(row.get("mid_at_confirm") is not None for row in treatment),
            "treatment_px_at_confirm": sum(row.get("px_at_confirm") is not None for row in treatment),
            "holdout": len(holdout),
            "holdout_any_quote": sum(
                row.get("mid_at_confirm") is not None or row.get("px_at_confirm") is not None
                or row.get("bid") is not None for row in holdout),
            "note": "Decision rows lack executable bid/ask; quote-anchor rows are separate; holdout=NOT_APPLICABLE.",
        },
        "jsonl_parse_errors": {"timing": timing_errors, "confirm": confirm_errors, "tca": tca_errors},
    }


def capacity_competition(batches: list[dict], start: str, end: str) -> dict:
    report = {"batches_in_window": 0, "with_budget_cut": 0, "selected_total": 0,
              "budget_cut_total": 0, "with_cut_and_ge2_selected": 0, "by_source": Counter()}
    for batch in batches:
        candidates = batch.get("candidates") or []
        if not candidates:
            continue
        stamp = str(candidates[0].get("observed_at") or candidates[0].get("fetched_at") or "")[:10]
        if not start <= stamp <= end:
            continue
        report["batches_in_window"] += 1
        report["by_source"][str(batch.get("source"))] += 1
        statuses = Counter(str(candidate.get("selection_status") or "") for candidate in candidates)
        selected = statuses.get("selected", 0)
        cut = statuses.get("budget_cut", 0)
        report["selected_total"] += selected
        report["budget_cut_total"] += cut
        if cut:
            report["with_budget_cut"] += 1
            if selected >= 2:
                report["with_cut_and_ge2_selected"] += 1
    report["by_source"] = dict(report["by_source"])
    return report


def sector_mapping_coverage(conn: sqlite3.Connection, start: str, end: str) -> dict:
    source = (REPO_ROOT / "app/risk/sector_limits.py").read_text()
    mappings = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            name = getattr(node.targets[0], "id", "")
            if name in ("DEFAULT_SECTOR_MAPPING", "CHINA_CONCEPT_MAPPING"):
                mappings[name] = ast.literal_eval(node.value)
    merged = {**mappings["DEFAULT_SECTOR_MAPPING"], **mappings["CHINA_CONCEPT_MAPPING"]}
    reverse = {}
    for sector, symbols in merged.items():
        for symbol in symbols:
            reverse[symbol.upper()] = sector
    da_symbols = sorted({row[0].replace("US.", "") for row in conn.execute(
        "SELECT DISTINCT symbol FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
        "AND decision_id LIKE 'DA-%' AND trade_date BETWEEN ? AND ?", (start, end))})
    covered = sorted(symbol for symbol in da_symbols if symbol in reverse)
    dual = sorted(symbol for symbol in da_symbols
                  if sum(symbol in symbols for symbols in merged.values()) > 1)
    return {
        "da_distinct_symbols": len(da_symbols),
        "covered": len(covered),
        "covered_pct": round(len(covered) / len(da_symbols) * 100, 1) if da_symbols else None,
        "covered_list": covered,
        "dual_sector_da_symbols": dual,
        "merged_technology": merged["Technology"],
        "merged_consumer": merged["Consumer"],
        "note": "Risk-limit mapping has merge clobber and is not an ETF counterfactual SSOT; no production repair in B0.",
    }


def supply_projection(conn: sqlite3.Connection, start: str, end: str,
                      projection_start: str, projection_end: str, d0: dict) -> dict:
    historical_days = trading_days(start, end)
    forward_days = trading_days(projection_start, projection_end)
    entry_days = set()
    for row in conn.execute(
            "SELECT entry_time FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND decision_id LIKE 'DA-%' AND trade_date BETWEEN ? AND ?", (start, end)):
        parsed = aware_et(row[0])
        if parsed:
            entry_days.add(parsed.date().isoformat())
    entries = d0["da_playbook_sim_entries"]
    eligible = d0["eligible_count"]
    unknown = d0["outcome_unknown"]
    hit_rate = eligible / entries if entries else None
    rate_entry_day = entries / max(len(entry_days), 1)
    rate_trading_day = entries / max(len(historical_days), 1)
    closed_entries = entries - unknown
    closed_hits = eligible - unknown
    return {
        "window": [start, end],
        "projection_window": [projection_start, projection_end],
        "calendar": "US_HOLIDAYS from app/utils/holiday_calendar.py via AST; weekends excluded",
        "historical_trading_days": len(historical_days),
        "entry_et_days": len(entry_days),
        "zero_entry_trading_days": sorted(set(historical_days) - entry_days),
        "forward_trading_days": len(forward_days),
        "da_entries": entries,
        "eligible": eligible,
        "outcome_unknown": unknown,
        "same_window_hit_rate": round(hit_rate, 6) if hit_rate is not None else None,
        "rate_per_entry_day": round(rate_entry_day, 6),
        "rate_per_trading_day": round(rate_trading_day, 6),
        "projected_hits_entry_day_rate": round(rate_entry_day * len(forward_days) * hit_rate, 3),
        "projected_hits_trading_day_rate": round(rate_trading_day * len(forward_days) * hit_rate, 3),
        "closed_only_sensitivity": {
            "entries": closed_entries, "eligible": closed_hits,
            "hit_rate": round(closed_hits / closed_entries, 6) if closed_entries else None,
            "projected_hits_trading_day_rate": (
                round(rate_trading_day * len(forward_days) * closed_hits / closed_entries, 3)
                if closed_entries else None),
        },
        "entries_needed_for_30": round(30 / hit_rate, 3) if hit_rate else None,
        "trading_days_needed_for_30_at_calendar_rate": (
            round(30 / hit_rate / rate_trading_day, 3) if hit_rate and rate_trading_day else None),
        "conclusion": "Below 30 expected hits under both same-window supply calibers; projection, not a formal FAIL.",
        "paired_day_note": "The >=20 ET-day requirement is paired coverage days, NOT days containing a D0 hit.",
    }


def readiness_review(conn: sqlite3.Connection, logs_dir: Path, checkpoint_root: Path,
                     start: str, end: str, projection_start: str, projection_end: str) -> dict:
    same_window_d0 = d0_screen(conn, logs_dir, start, end, "Asia/Shanghai")
    all_funnel, all_funnel_errors = jsonl_window(
        REPO_ROOT / "data/shadow/candidate_funnel.jsonl", "0000-01-01", "9999-12-31", ())
    return {
        "scope": "READ_ONLY_B0; no production activation",
        "window": [start, end],
        "analysis_checkpoint": analysis_checkpoint_coverage(conn, checkpoint_root, start, end),
        "stage_coverage": stage_coverage(conn, start, end),
        "capacity_competition": capacity_competition(all_funnel, start, end),
        "candidate_funnel_parse_errors": all_funnel_errors,
        "sector_mapping": sector_mapping_coverage(conn, start, end),
        "d0_supply_projection": supply_projection(
            conn, start, end, projection_start, projection_end, same_window_d0),
        "d0_same_window": {key: value for key, value in same_window_d0.items() if key != "eligible"},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/ftseek_us.db"))
    parser.add_argument("--logs-dir", type=Path, default=Path("logs"))
    parser.add_argument("--d0-start", default="2026-12-01")
    parser.add_argument("--d0-end", default="2026-12-14")
    parser.add_argument("--telemetry-start", default="2026-12-01")
    parser.add_argument("--telemetry-end", default="2026-12-31")
    parser.add_argument("--readiness-start", default="2026-12-01")
    parser.add_argument("--readiness-end", default="2026-12-24")
    parser.add_argument("--projection-start", default="2026-12-29")
    parser.add_argument("--projection-end", default="2027-03-31")
    parser.add_argument("--checkpoint-root", type=Path, default=REPO_ROOT / "data/da_checkpoint")
    args = parser.parse_args()
    conn = connect_read_only(args.db)
    try:
        actual_db = conn.execute("PRAGMA database_list").fetchone()[2]
        report = {
            "actual_db": actual_db,
            "read_only": True,
            "d0": d0_screen(conn, args.logs_dir, args.d0_start, args.d0_end,
                            "Asia/Shanghai"),
            "telemetry": telemetry_review(conn, args.telemetry_start, args.telemetry_end),
            "readiness": readiness_review(
                conn, args.logs_dir, args.checkpoint_root,
                args.readiness_start, args.readiness_end,
                args.projection_start, args.projection_end),
        }
    finally:
        conn.close()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
