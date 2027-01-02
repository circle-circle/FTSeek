"""Shared, side-effect-free validation for Playbook instruction price geometry.

Prices are absolute prices in the instruction's quote currency. ``risk_reward``
is a dimensionless geometric reward/risk ratio, not a forecast or net-of-fee R.
Missing and unparseable inputs deliberately remain NOT_EVALUABLE so existing
validation and execution paths retain their prior behavior.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Any, Optional


GEOMETRY_VALID = "VALID"
GEOMETRY_INVALID = "INVALID"
GEOMETRY_NOT_EVALUABLE = "NOT_EVALUABLE"


@dataclass(frozen=True)
class GeometryVerdict:
    status: str
    reason: str = ""
    risk_reward: Optional[float] = None


def evaluate_instruction_geometry(
    direction: Any,
    entry_price: Any,
    stop_loss: Any,
    take_profit: Any,
) -> GeometryVerdict:
    """Validate explicit price contradictions without evaluating missing data.

    Long instructions require SL < entry < TP; short instructions require
    TP < entry < SL. Parsed prices must be finite and positive, and geometric
    reward/risk must be finite and positive. Unsupported directions and any
    missing/unparseable price are NOT_EVALUABLE rather than rejected.
    """
    side = str(direction or "").strip().upper()
    if side in ("BUY", "LONG"):
        side = "LONG"
    elif side in ("SELL_SHORT", "SHORT"):
        side = "SHORT"
    else:
        return GeometryVerdict(GEOMETRY_NOT_EVALUABLE, "unsupported_direction")

    prices = {}
    for name, value in (
        ("entry_price", entry_price),
        ("stop_loss", stop_loss),
        ("take_profit", take_profit),
    ):
        if value is None or (isinstance(value, str) and not value.strip()):
            return GeometryVerdict(GEOMETRY_NOT_EVALUABLE, f"{name}_missing")
        try:
            prices[name] = float(value)
        except (TypeError, ValueError, OverflowError):
            return GeometryVerdict(GEOMETRY_NOT_EVALUABLE, f"{name}_unparseable")

    # Validate only after all three parse: any absent/unparseable peer field
    # makes the whole instruction NOT_EVALUABLE, even if another value is <= 0.
    for name, price in prices.items():
        if not isfinite(price) or price <= 0:
            return GeometryVerdict(
                GEOMETRY_INVALID, f"{name}_not_finite_positive"
            )

    entry = prices["entry_price"]
    stop = prices["stop_loss"]
    target = prices["take_profit"]
    if side == "LONG":
        if not stop < entry:
            return GeometryVerdict(GEOMETRY_INVALID, "long_requires_sl_lt_entry")
        if not entry < target:
            return GeometryVerdict(GEOMETRY_INVALID, "long_requires_entry_lt_tp")
        risk_reward = (target - entry) / (entry - stop)
    else:
        if not target < entry:
            return GeometryVerdict(GEOMETRY_INVALID, "short_requires_tp_lt_entry")
        if not entry < stop:
            return GeometryVerdict(GEOMETRY_INVALID, "short_requires_entry_lt_sl")
        risk_reward = (entry - target) / (stop - entry)

    if not isfinite(risk_reward) or risk_reward <= 0:
        return GeometryVerdict(
            GEOMETRY_INVALID, "risk_reward_not_finite_positive", risk_reward
        )
    return GeometryVerdict(GEOMETRY_VALID, risk_reward=risk_reward)
