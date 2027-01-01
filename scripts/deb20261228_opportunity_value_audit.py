#!/usr/bin/env python3
"""Read-only four-stage opportunity-value audit for RFC-20261228-sim B2.

ANALYSIS uses the immutable raw plan and checkpoint identity. TRIGGER uses the
first live trigger and L1 when available. CONFIRMED uses the entry-confirm
reference price (mid/px, never relabelled as executable bid/ask). FILL uses the
actual fill, effective SL/TP, quantity and recorded estimated fees. No order,
position, configuration or production module is touched; SQLite is mode=ro.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
REPO_ROOT = Path(__file__).resolve().parents[1]
JSONL_PARSE_ERRORS = Counter()


def decode_dict(value) -> dict:
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def nonnegative(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result >= 0 else None


def aware_et(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=ET) if parsed.tzinfo is None else parsed.astimezone(ET)


def jsonl(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    with path.open(errors="replace") as handle:
        for line in handle:
            try:
                rows.append(json.loads(line))
            except (ValueError, json.JSONDecodeError):
                JSONL_PARSE_ERRORS[str(path)] += 1
                continue
    return rows


def norm_direction(value) -> str:
    text = str(value or "").upper()
    if text in ("BUY", "LONG"):
        return "LONG"
    if text in ("SELL_SHORT", "SHORT", "SELL"):
        return "SHORT"
    return "UNKNOWN"


def raw_plan(raw: dict) -> tuple[float, float, float] | None:
    values = []
    for key in ("planned_entry", "planned_stop_loss", "planned_take_profit"):
        value = number(raw.get(key))
        if value is None:
            return None
        values.append(value)
    return tuple(values)


def geometry(direction: str, entry, stop, target) -> dict:
    entry, stop, target = number(entry), number(stop), number(target)
    result = {"gross_rr": None, "risk_per_share_usd": None,
              "reward_per_share_usd": None, "valid": False}
    if entry is None or stop is None or target is None or direction not in ("LONG", "SHORT"):
        return result
    risk = entry - stop if direction == "LONG" else stop - entry
    reward = target - entry if direction == "LONG" else entry - target
    result["risk_per_share_usd"] = round(risk, 6)
    result["reward_per_share_usd"] = round(reward, 6)
    if risk > 0 and reward > 0:
        result["gross_rr"] = round(reward / risk, 6)
        result["valid"] = True
    return result


def value_at_price(direction: str, plan: tuple[float, float, float], price) -> dict:
    planned_entry, planned_stop, planned_target = plan
    current = geometry(direction, price, planned_stop, planned_target)
    planned = geometry(direction, planned_entry, planned_stop, planned_target)
    result = dict(current)
    if planned["valid"] and number(price) is not None:
        result["reward_consumption_pct"] = round(
            (1 - current["reward_per_share_usd"] / planned["reward_per_share_usd"]) * 100, 4)
        result["risk_expansion_pct"] = round(
            (current["risk_per_share_usd"] / planned["risk_per_share_usd"] - 1) * 100, 4)
    else:
        result["reward_consumption_pct"] = None
        result["risk_expansion_pct"] = None
    return result


def net_geometry(direction: str, entry, stop, target, quantity, fees) -> dict:
    base = geometry(direction, entry, stop, target)
    qty, fee = number(quantity), nonnegative(fees)
    out = {"net_rr": None, "net_risk_usd": None, "net_reward_usd": None}
    if not base["valid"] or qty is None or fee is None:
        return out
    gross_risk = base["risk_per_share_usd"] * qty
    gross_reward = base["reward_per_share_usd"] * qty
    net_risk = gross_risk + fee
    net_reward = gross_reward - fee
    out.update({
        "net_rr": round(net_reward / net_risk, 6) if net_risk > 0 else None,
        "net_risk_usd": round(net_risk, 6),
        "net_reward_usd": round(net_reward, 6),
    })
    return out


def distribution(values: list[float]) -> dict | None:
    values = sorted(value for value in values if value is not None)
    if not values:
        return None

    def quantile(q):
        position = (len(values) - 1) * q
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        fraction = position - lower
        return values[lower] + (values[upper] - values[lower]) * fraction

    return {"n": len(values), "median": round(median(values), 6),
            "p10": round(quantile(0.1), 6), "p90": round(quantile(0.9), 6)}


def build_rows(conn: sqlite3.Connection, start: str, end: str) -> tuple[list[dict], dict]:
    JSONL_PARSE_ERRORS.clear()
    instructions = [dict(row) for row in conn.execute(
        "SELECT id,date,symbol,direction,decision_id,entry_price,stop_loss,take_profit,"
        "position_size,metadata_json,raw_instruction_json FROM playbook_instructions "
        "WHERE decision_id LIKE 'DA-%' AND date BETWEEN ? AND ? ORDER BY id", (start, end))]
    by_id = {row["id"]: row for row in instructions}

    timing = [row for row in jsonl(REPO_ROOT / "data/entry_timing_shadow.jsonl")
              if start <= str(row.get("ts") or "")[:10] <= end and row.get("inst_id") in by_id]
    triggered = [row for row in timing if row.get("live_triggered") is True]
    first_trigger = {}
    trigger_duplicates = 0
    for row in sorted(triggered, key=lambda item: str(item.get("ts") or "")):
        iid = row["inst_id"]
        if iid in first_trigger:
            trigger_duplicates += 1
        else:
            first_trigger[iid] = row

    confirm = [row for row in jsonl(REPO_ROOT / "data/shadow/entry_confirm_forward.jsonl")
               if start <= str(row.get("ts") or row.get("date") or "")[:10] <= end
               and row.get("inst_id") in by_id and row.get("arm") in ("treatment", "holdout")]
    first_confirm = {}
    confirm_duplicates = 0
    for row in sorted(confirm, key=lambda item: str(item.get("ts") or "")):
        iid = row["inst_id"]
        if iid in first_confirm:
            confirm_duplicates += 1
        else:
            first_confirm[iid] = row

    tca = [row for row in jsonl(REPO_ROOT / "data/shadow/execution_tca.jsonl")
           if start <= str(row.get("ts_et") or row.get("date") or "")[:10] <= end
           and row.get("inst_id") in by_id and row.get("executed") is True]
    first_fill = {}
    fill_duplicates = 0
    for row in sorted(tca, key=lambda item: str(item.get("ts_et") or "")):
        iid = row["inst_id"]
        if iid in first_fill:
            fill_duplicates += 1
        else:
            first_fill[iid] = row

    trade_by_iid = defaultdict(list)
    for trade in conn.execute(
            "SELECT id,trade_date,entry_price,quantity,fees_est,pnl_net,metadata_json "
            "FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND decision_id LIKE 'DA-%' AND trade_date BETWEEN ? AND ?", (start, end)):
        meta = decode_dict(trade["metadata_json"])
        trade_by_iid[(trade["trade_date"], meta.get("playbook_instruction_id"))].append({
            **dict(trade), "meta": meta})

    checkpoint_timestamps = {}
    checkpoint_root = REPO_ROOT / "data/da_checkpoint"
    for day_dir in sorted(checkpoint_root.iterdir()) if checkpoint_root.exists() else []:
        if not day_dir.is_dir() or not start <= day_dir.name <= end:
            continue
        for path in day_dir.glob("*.json"):
            if path.name.endswith(".raw.json"):
                continue
            try:
                obj = json.loads(path.read_text())
            except (OSError, ValueError, json.JSONDecodeError):
                JSONL_PARSE_ERRORS[str(path)] += 1
                continue
            llm = obj.get("_llm_output") or {}
            decision_id = obj.get("_ic_decision_id") or llm.get("_decision_id")
            if decision_id:
                checkpoint_timestamps[(day_dir.name, str(decision_id))] = (
                    obj.get("timestamp") or llm.get("_timestamp"))

    rows = []
    for inst in instructions:
        raw = decode_dict(inst["raw_instruction_json"])
        plan = raw_plan(raw)
        direction = norm_direction(raw.get("direction") or inst["direction"])
        if direction not in ("LONG", "SHORT") or plan is None:
            continue
        planned_entry, planned_stop, planned_target = plan
        plan_hash = hashlib.sha256(
            json.dumps(plan, separators=(",", ":")).encode()).hexdigest()
        row = {
            "inst_id": inst["id"], "date": inst["date"], "symbol": inst["symbol"],
            "direction": direction, "decision_id": inst["decision_id"],
            "analysis": {
                "entry": planned_entry, "stop": planned_stop, "target": planned_target,
                "plan_sha256": plan_hash,
                "checkpoint_timestamp": checkpoint_timestamps.get(
                    (inst["date"], str(inst["decision_id"] or ""))),
                **geometry(direction, planned_entry, planned_stop, planned_target),
            },
            "trigger": None, "confirmed": None, "fill": None,
        }

        event = first_trigger.get(inst["id"])
        if event:
            micro = event.get("micro") or {}
            bid, ask = number(micro.get("bid1")), number(micro.get("ask1"))
            executable = ask if direction == "LONG" else bid
            price_basis = "l1_executable" if executable is not None else "last_reference"
            price = executable if executable is not None else number(event.get("current_price"))
            row["trigger"] = {
                "ts": event.get("ts"), "price": price, "price_basis": price_basis,
                "bid": bid, "ask": ask, "quote_source": micro.get("quote_src"),
                **value_at_price(direction, plan, price),
            }

        event = first_confirm.get(inst["id"])
        if event:
            price = number(event.get("mid_at_confirm")) or number(event.get("px_at_confirm"))
            row["confirmed"] = {
                "ts": event.get("ts"), "arm": event["arm"],
                "status": event.get("status"), "still_triggers": event.get("still_triggers"),
                "price": price, "price_basis": "mid_or_px_reference_not_executable",
                **value_at_price(direction, plan, price),
            }

        event = first_fill.get(inst["id"])
        if event:
            metadata = decode_dict(inst["metadata_json"])
            execution = metadata.get("execution_risk") or {}
            trade_candidates = trade_by_iid.get((inst["date"], inst["id"])) or []
            trade = trade_candidates[0] if len(trade_candidates) == 1 else None
            trade_meta = trade["meta"] if trade else {}
            gate = trade_meta.get("_tp_rr_gate") or {}
            fill_price = number(execution.get("fill_price")) or number(event.get("fill_price"))
            if not fill_price and trade:
                fill_price = number(trade["entry_price"])
            stop = (number(gate.get("initial_sl")) or number(execution.get("stop_loss"))
                    or number(trade_meta.get("stop_loss")) or number(inst["stop_loss"]))
            target = (number(gate.get("tp")) or number(execution.get("take_profit"))
                      or number(trade_meta.get("take_profit")) or number(inst["take_profit"]))
            quantity = (number(execution.get("fill_quantity")) or number(event.get("size"))
                        or (number(trade["quantity"]) if trade else None)
                        or number(inst["position_size"]))
            fees = nonnegative(trade["fees_est"]) if trade and trade["fees_est"] is not None else None
            original = value_at_price(direction, plan, fill_price)
            regenerated = geometry(direction, fill_price, stop, target)
            original_net = net_geometry(direction, fill_price, planned_stop, planned_target, quantity, fees)
            regenerated_net = net_geometry(direction, fill_price, stop, target, quantity, fees)
            row["fill"] = {
                "ts": event.get("ts_et"), "price": fill_price, "quantity": quantity,
                "effective_stop": stop, "effective_target": target,
                "fees_est": fees, "trade_id": trade["id"] if trade else None,
                "trade_identity": "unique" if trade else "missing_or_ambiguous",
                "original": original, "regenerated": regenerated,
                "original_net": original_net, "regenerated_net": regenerated_net,
                "target_shift_usd": round(target - planned_target, 6) if target else None,
                "stop_shift_usd": round(stop - planned_stop, 6) if stop else None,
            }
        rows.append(row)

    diagnostics = {
        "trigger_repeat_polls": trigger_duplicates,
        "confirm_duplicate_decisions": confirm_duplicates,
        "fill_duplicate_success_events": fill_duplicates,
        "skipped_skip_or_invalid_plan": len(instructions) - len(rows),
        "jsonl_parse_errors": dict(JSONL_PARSE_ERRORS),
    }
    return rows, diagnostics


def stage_summary(rows: list[dict], stage: str) -> dict:
    present = [row[stage] for row in rows if row.get(stage)]
    if stage == "fill":
        original = [item["original"] for item in present]
        return {
            "n": len(present),
            "original_gross_rr": distribution([item["gross_rr"] for item in original]),
            "original_gross_rr_below_1_descriptive_only": sum(
                item["gross_rr"] is not None and item["gross_rr"] < 1 for item in original),
            "original_net_rr": distribution([item["original_net"]["net_rr"] for item in present]),
            "original_net_risk_usd": distribution([
                item["original_net"]["net_risk_usd"] for item in present]),
            "regenerated_gross_rr": distribution([item["regenerated"]["gross_rr"] for item in present]),
            "regenerated_net_rr": distribution([item["regenerated_net"]["net_rr"] for item in present]),
            "effective_net_risk_usd": distribution([
                item["regenerated_net"]["net_risk_usd"] for item in present]),
            "net_risk_expansion_usd": distribution([
                item["regenerated_net"]["net_risk_usd"] - item["original_net"]["net_risk_usd"]
                for item in present
                if item["regenerated_net"]["net_risk_usd"] is not None
                and item["original_net"]["net_risk_usd"] is not None]),
            "target_shift_usd": distribution([item["target_shift_usd"] for item in present]),
            "stop_shift_usd": distribution([item["stop_shift_usd"] for item in present]),
            "fees_known": sum(item["fees_est"] is not None for item in present),
            "trade_identity_unique": sum(item["trade_identity"] == "unique" for item in present),
            "reward_consumption_pct": distribution([item["reward_consumption_pct"] for item in original]),
            "risk_expansion_pct": distribution([item["risk_expansion_pct"] for item in original]),
        }
    values = present
    result = {
        "n": len(present),
        "gross_rr": distribution([item["gross_rr"] for item in values]),
        "gross_rr_below_1_descriptive_only": sum(
            item["gross_rr"] is not None and item["gross_rr"] < 1 for item in values),
    }
    if stage != "analysis":
        result.update({
            "reward_consumption_pct": distribution([
                item["reward_consumption_pct"] for item in values]),
            "risk_expansion_pct": distribution([item["risk_expansion_pct"] for item in values]),
        })
    if stage == "trigger":
        result["l1_executable"] = sum(item["price_basis"] == "l1_executable" for item in present)
        result["reference_only"] = sum(item["price_basis"] != "l1_executable" for item in present)
    if stage == "confirmed":
        result["treatment"] = sum(item["arm"] == "treatment" for item in present)
        result["holdout_not_applicable"] = sum(item["arm"] == "holdout" for item in present)
        result["reference_only"] = sum(item["price"] is not None for item in present)
        result["price_missing"] = sum(item["price"] is None for item in present)
    return result


def build_report(conn: sqlite3.Connection, start: str, end: str) -> dict:
    rows, diagnostics = build_rows(conn, start, end)
    return {
        "schema": "opportunity_value_summary_v1",
        "read_only": True,
        "actual_db": conn.execute("PRAGMA database_list").fetchone()[2],
        "window_by_instruction_date": [start, end],
        "units": {"prices_risk_reward_fees": "USD", "gross_net_rr": "dimensionless",
                  "consumption_expansion": "percent"},
        "stages": {stage: stage_summary(rows, stage)
                   for stage in ("analysis", "trigger", "confirmed", "fill")},
        "diagnostics": diagnostics,
        "limitations": [
            "Descriptive drift only; no rejection gate and no counterfactual PnL.",
            "CONFIRMED prices are mid/px references, not executable bid/ask.",
            "Pre-fill regenerated SL/TP is not reconstructed; fill uses the best persisted execution/trade geometry.",
            "Fees are recorded whole-trade estimates (including any extra legs), not a counterfactual execution model; missing fee/identity/price stays UNKNOWN, never zero.",
            "Target/stop shifts are signed USD price changes, not direction-normalized favorable/adverse labels.",
            "Fill-only outcomes are survivorship; all instruction-stage denominators are reported separately.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=REPO_ROOT / "data/ftseek_us.db")
    parser.add_argument("--start", default="2026-12-01")
    parser.add_argument("--end", default="2026-12-24")
    args = parser.parse_args()
    conn = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        report = build_report(conn, args.start, args.end)
    finally:
        conn.close()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
