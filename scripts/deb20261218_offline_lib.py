#!/usr/bin/env python3
"""Pure helpers for DEB-20261218 offline win/loss analysis.

No market, brokerage, database, environment, or network access belongs here.
All timestamps are explicit; naive database timestamps are interpreted as ET by
``parse_et`` and never as the host timezone.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
import os
from pathlib import Path
import tempfile
from typing import Any, Literal
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
Side = Literal["LONG", "SHORT"]
ClockArm = Literal["actual_entry", "rth_open"]


def parse_et(value: str | datetime) -> datetime:
    """Parse an ISO timestamp; naive trade_records timestamps are ET by contract."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return value.replace(tzinfo=ET) if value.tzinfo is None else value.astimezone(ET)


def normalize_side(value: Any) -> Side | None:
    text = str(value or "").strip().upper()
    if text in {"LONG", "BUY", "TRDSIDE_BUY", "1"}:
        return "LONG"
    if text in {"SHORT", "SELL", "SELL_SHORT", "TRDSIDE_SELL", "2"}:
        return "SHORT"
    return None


def is_same_day_premarket(entry_time: str | datetime, evaluation_time: str | datetime) -> bool:
    entry = parse_et(entry_time)
    evaluation = parse_et(evaluation_time)
    return entry.date() == evaluation.date() and entry.time() < time(9, 30)


def management_held_minutes(
    entry_time: str | datetime,
    evaluation_time: str | datetime,
    arm: ClockArm,
) -> float:
    """The sole A/B variable: actual-entry clock versus same-day RTH-open clock."""
    if arm not in {"actual_entry", "rth_open"}:
        raise ValueError(f"unknown clock arm: {arm}")
    entry = parse_et(entry_time)
    evaluation = parse_et(evaluation_time)
    if evaluation < entry:
        raise ValueError("evaluation_time precedes entry_time")
    origin = entry
    if arm == "rth_open" and is_same_day_premarket(entry, evaluation):
        origin = datetime.combine(evaluation.date(), time(9, 30), tzinfo=ET)
    return max(0.0, (evaluation - origin).total_seconds() / 60.0)


def early_tight_time_window(
    entry_time: str | datetime,
    evaluation_time: str | datetime,
    arm: ClockArm,
    *,
    max_held_minutes: float = 30.0,
    cooldown_minutes: float = 15.0,
) -> dict[str, Any]:
    """Evaluate only time/cooldown eligibility, never claim a full stop trigger."""
    entry = parse_et(entry_time)
    evaluation = parse_et(evaluation_time)
    held = management_held_minutes(entry, evaluation, arm)
    rth_open = datetime.combine(evaluation.date(), time(9, 30), tzinfo=ET)
    cooldown_end = rth_open + timedelta(minutes=cooldown_minutes)
    if evaluation < rth_open:
        reason = "before_rth_open"
    elif evaluation < cooldown_end:
        reason = "rth_open_cooldown"
    elif held > max_held_minutes:
        reason = "outside_early_window"
    else:
        reason = "eligible"
    return {
        "eligible": reason == "eligible",
        "reason": reason,
        "held_minutes": held,
        "same_day_premarket": is_same_day_premarket(entry, evaluation),
        "evaluation_time_et": evaluation.isoformat(),
    }


def signed_return_pct(side: Side, start_price: float, end_price: float) -> float | None:
    """Signed mark-to-market return in percent; SHORT profits when price falls."""
    if side not in {"LONG", "SHORT"} or start_price <= 0 or end_price <= 0:
        return None
    direction = 1.0 if side == "LONG" else -1.0
    return direction * (end_price / start_price - 1.0) * 100.0


def planned_risk_usd(
    *,
    entry_price: float | None,
    entry_time_initial_stop_price: float | None,
    entry_quantity: float | None,
) -> float | None:
    """Only an entry-time frozen stop is valid; later stops must not be passed here."""
    if entry_price is None or entry_time_initial_stop_price is None or entry_quantity is None:
        return None
    risk = abs(entry_price - entry_time_initial_stop_price) * entry_quantity
    return risk if risk > 0 else None


def net_r(net_pnl_usd: float | None, planned_risk: float | None) -> float | None:
    if net_pnl_usd is None or planned_risk is None or planned_risk <= 0:
        return None
    return net_pnl_usd / planned_risk


def classify_path(
    *,
    final_return_pct: float | None,
    signed_mfe_pct: float | None,
    first_close_return_pct: float | None,
    worst_overnight_gap_pct: float | None,
    post_open_continuation_pct: float | None,
    execution_or_identity_gap: bool = False,
) -> str:
    """Frozen descriptive taxonomy; labels do not establish causality."""
    if execution_or_identity_gap:
        return "execution_or_identity_gap"
    if first_close_return_pct is not None and first_close_return_pct <= -2.0:
        return "deep_loss_before_first_close"
    if worst_overnight_gap_pct is not None and worst_overnight_gap_pct <= -1.0:
        return "adverse_overnight_gap"
    if post_open_continuation_pct is not None and post_open_continuation_pct <= -1.0:
        return "post_open_continuation"
    if signed_mfe_pct is not None and signed_mfe_pct < 0.4:
        return "never_effective_mfe"
    if (signed_mfe_pct is not None and signed_mfe_pct >= 0.4
            and final_return_pct is not None and final_return_pct <= 0):
        return "profit_then_reversal"
    return "other"


def write_new_text_atomic(path: str | Path, content: str) -> Path:
    """Publish a complete new report atomically; never overwrite existing evidence."""
    destination = Path(path)
    if not destination.parent.is_dir():
        raise FileNotFoundError(f"report parent does not exist: {destination.parent}")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, destination)  # atomic and fails if destination already exists
    finally:
        temporary.unlink(missing_ok=True)
    return destination
