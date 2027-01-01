"""D0 first-day weak-signal recovery canary assignment (SIM only).

Assignment happens only after the production exit engine has established
DEAD_SIGNAL -> W_WEEK. Eligible positions are split deterministically 50/50 by
trade_id: the treatment arm enters the existing patient_exit path; the baseline
arm keeps W_WEEK. Both arms persist the same eligibility record for later
paired evaluation. No order method is called from this module.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

ARM = "D0_FIRST_DAY_RECOVERY"
RULE_VERSION = "d0-sim-canary-20261228-v1"
SCHEMA = "d0_first_day_recovery_v1"


def allocation_bucket(trade_id: Any, decision_id: Any = "") -> int:
    identity = str(trade_id or decision_id or "")
    digest = hashlib.sha1(f"{RULE_VERSION}:{identity}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _et_now() -> datetime:
    from app.core.scheduler_triggers import ET
    return datetime.now(ET)


def _aware_et(value: datetime, fallback_tz) -> datetime:
    return value.replace(tzinfo=fallback_tz) if value.tzinfo is None else value.astimezone(fallback_tz)


def build_assignment(*, meta: Dict[str, Any], entry_time_str: str,
                     gross_profit_pct: float, net_profit_pct: float,
                     mfe_pct: float, held_minutes: float,
                     pb_cfg: Dict[str, Any], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Return a new eligibility/assignment record, or None when out of scope.

    Fail closed on malformed identity/time/config. Existing records are never
    overwritten, which makes repeated exit polls idempotent.
    """
    try:
        if not _bool(pb_cfg.get("d0_first_day_recovery_enabled", False)):
            return None
        if not _bool(pb_cfg.get("patient_exit_enabled", False)):
            return None
        if meta.get("d0_first_day_recovery") or meta.get("patient_exit") \
                or meta.get("_patient_exit_expired"):
            return None
        if meta.get("_source_type") != "PLAYBOOK_SIM" or meta.get("_entry_session") != "regular":
            return None
        decision_id = str(meta.get("decision_id") or "")
        if not decision_id.startswith("DA-"):
            return None
        existing_arm = meta.get("experiment_arm")
        if existing_arm not in (None, "", ARM):
            return None
        allocation_pct = int(pb_cfg.get("d0_first_day_recovery_allocation_pct", 50))
        if not 0 < allocation_pct <= 100:
            return None
        max_underwater = float(pb_cfg.get("patient_exit_max_underwater_pct", 1.0))
        gross = float(gross_profit_pct)
        if not -max_underwater <= gross <= 0.0:
            return None
        from app.core.scheduler_triggers import ET
        current = _aware_et(now or _et_now(), ET)
        entry = datetime.fromisoformat(entry_time_str)
        entry = _aware_et(entry, ET)
        if entry.date() != current.date():
            return None
        configured = int(pb_cfg.get("patient_exit_deadline_hhmm", 1550))
        configured_minutes = configured // 100 * 60 + configured % 100
        from app.utils.holiday_calendar import get_us_close_minutes_et
        close_minutes = get_us_close_minutes_et(current.date())
        deadline = min(configured_minutes, close_minutes - 10)
        if current.hour * 60 + current.minute >= deadline:
            return None
        trade_id = meta.get("_trade_id")
        if trade_id is None:
            return None
        bucket = allocation_bucket(trade_id, decision_id)
        assigned = bucket < allocation_pct
        return {
            "schema": SCHEMA,
            "rule_version": RULE_VERSION,
            "event_id": f"{trade_id}:{RULE_VERSION}",
            "trade_id": int(trade_id),
            "decision_id": decision_id,
            "source_account": "PLAYBOOK_SIM",
            "eligible": True,
            "assigned": assigned,
            "experiment_arm": ARM if assigned else None,
            "allocation_bucket": bucket,
            "allocation_pct": allocation_pct,
            "eligible_at": current.isoformat(),
            "gross_profit_pct": round(gross, 4),
            "net_profit_pct": round(float(net_profit_pct), 4),
            "mfe_at_trigger_pct": round(float(mfe_pct), 4),
            "held_minutes": round(float(held_minutes), 1),
            "patient_deadline_hhmm": deadline // 60 * 100 + deadline % 60,
            "units": {"profit_mfe": "percent", "held": "wall_clock_minutes"},
        }
    except Exception:
        # Any new-canary failure falls back to the pre-existing W_WEEK path.
        logger.warning("[D0] assignment fallback to W_WEEK", exc_info=True)
        return None
