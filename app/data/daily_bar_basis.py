"""Daily-bar adjustment-basis metadata and cross-basis safety helpers.

Basis values are enums: ``QFQ`` (forward adjusted), ``HFQ`` (backward
adjusted), ``NONE`` (unadjusted), or ``UNKNOWN``.  ``as_of`` is the latest
bar's ET trading date (YYYY-MM-DD); ``fetched_at`` is Unix epoch seconds.
OHLC prices remain USD/share; no price conversion is performed here.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

KNOWN_BASES = frozenset({"QFQ", "HFQ", "NONE"})
BASES = KNOWN_BASES | {"UNKNOWN"}


def normalize_basis(
    metadata: Optional[Dict[str, Any]] = None,
    bars: Optional[list[Dict[str, Any]]] = None,
    *,
    source: Optional[str] = None,
    fetched_at: Optional[float] = None,
) -> Dict[str, Any]:
    """Return explicit basis metadata; missing/ambiguous legacy data is UNKNOWN."""
    metadata = metadata if isinstance(metadata, dict) else {}
    raw_basis = metadata.get("basis") or metadata.get("autype") or "UNKNOWN"
    basis = str(raw_basis).upper()
    if basis not in KNOWN_BASES:
        basis = "UNKNOWN"
    as_of = metadata.get("as_of")
    if not as_of and bars:
        as_of = str(bars[-1].get("time") or "")[:10] or None
    ts = metadata.get("fetched_at", fetched_at)
    try:
        ts = float(ts) if ts is not None else None
    except (TypeError, ValueError, OverflowError):
        ts = None
    return {
        "basis": basis,
        "autype": basis,
        "source": str(metadata.get("source") or source or "unknown"),
        "as_of": as_of,
        "fetched_at": ts,
        "price_unit": "USD/share",
    }


def basis_from_bars(bars: Optional[list[Dict[str, Any]]]) -> Dict[str, Any]:
    """Read explicit per-bar labels used by offline adapters; never infer legacy QFQ."""
    if not bars:
        return normalize_basis()
    labels = {
        str(bar.get("basis") or bar.get("autype") or "UNKNOWN").upper()
        for bar in bars
        if isinstance(bar, dict)
    }
    basis = labels.pop() if len(labels) == 1 else "UNKNOWN"
    first = bars[0] if isinstance(bars[0], dict) else {}
    return normalize_basis(
        {
            "basis": basis,
            "source": first.get("source"),
            "as_of": first.get("as_of"),
            "fetched_at": first.get("fetched_at"),
        },
        bars,
    )


def get_daily_bars_with_basis(
    market_data: Any, symbol: str, count: int = 30
) -> Tuple[Optional[list[Dict[str, Any]]], Dict[str, Any]]:
    """Fetch once through the metadata API, with a legacy-adapter fallback.

    Legacy adapters without labels return UNKNOWN by contract.  A mock's dynamic
    attribute is not accepted as a metadata response, so old test/integration
    adapters retain their original single-fetch behavior.
    """
    method = getattr(market_data, "get_daily_bars_with_basis", None)
    if callable(method):
        result = method(symbol, count=count)
        if (
            isinstance(result, tuple)
            and len(result) == 2
            and isinstance(result[1], dict)
        ):
            bars, metadata = result
            return bars, normalize_basis(metadata, bars)
    bars = market_data.get_daily_bars(symbol, count=count)
    return bars, basis_from_bars(bars)


def raw_anchor_comparable(metadata: Dict[str, Any]) -> bool:
    """Raw execution/plan prices compare only with explicitly unadjusted bars."""
    return normalize_basis(metadata)["basis"] == "NONE"


def same_bar_ratio_comparable(metadata: Dict[str, Any]) -> bool:
    """Open-to-close/close-to-close is valid only on one explicitly known basis."""
    return normalize_basis(metadata)["basis"] in KNOWN_BASES
