#!/usr/bin/env python3
"""Record-only QFQ/NONE price-basis decision shadow.

Reads only current open positions and current-ET-day Playbook candidates, then
writes counterfactual JSONL.  It never imports or calls the live execution flow.
NONE has its own disk cache; missing/stale/quota-blocked NONE data stays UNKNOWN
and is never replaced by QFQ.  ``--dry-run`` only reads SQLite and prints a plan:
no market-data client, cache write, or JSONL write is created.

Units: prices/ATR/SL/TP are USD/share; ``atr_pct`` is a fraction; fields ending
``_pct`` (except ``atr_pct``) are percentages; request/quota fields are counts.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "price_basis_decision_shadow.v1"
ET = ZoneInfo("America/New_York")
DEFAULT_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_OUTPUT = ROOT / "data" / "shadow" / "price_basis_decision_shadow.jsonl"
DEFAULT_NONE_CACHE = ROOT / "data" / "cache" / "daily_kline_none_v1.json"
MAX_SYMBOLS = 30
BAR_COUNT = 60

OPEN_SQL = """
SELECT id, symbol, direction, entry_price, entry_time, decision_id, source_type
FROM trade_records
WHERE (exit_price = 0 OR exit_price IS NULL OR exit_time = '' OR exit_time IS NULL)
ORDER BY id
"""
CANDIDATE_SQL = """
SELECT id, date, symbol, direction, entry_price, stop_loss, take_profit,
       horizon, decision_id, skip_reason, executed
FROM playbook_instructions
WHERE date = ? AND direction IN ('BUY', 'SELL_SHORT')
ORDER BY id
"""


def _canonical_symbol(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    return text if text.startswith("US.") else f"US.{text}"


def _positive(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _direction(value: Any) -> str:
    text = str(value or "").upper()
    if text in ("LONG", "BUY"):
        return "BUY"
    if text in ("SHORT", "SELL", "SELL_SHORT"):
        return "SELL_SHORT"
    return text


def _unknown_metadata(reason: str, basis: str = "UNKNOWN") -> Dict[str, Any]:
    return {
        "basis": "UNKNOWN", "autype": "UNKNOWN", "source": "unknown",
        "as_of": None, "fetched_at": None, "price_unit": "USD/share",
        "requested_basis": basis, "unknown_reason": reason,
    }


def load_scope(
    db_path: Path, as_of_et: str, *, dry_run: bool = False,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, int]]:
    """Read the two bounded cohorts without writes.

    Dry-run uses SQLite's immutable snapshot mode because even ``mode=ro`` may
    create WAL/SHM sidecars.  It is only a scope plan, never a decision input;
    the recording path retains ordinary read-only mode so committed WAL rows
    remain visible.
    """
    immutable = "&immutable=1" if dry_run else ""
    uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro{immutable}"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    targets: Dict[str, Dict[str, Any]] = {}
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.row_factory = sqlite3.Row
        positions = [dict(r) for r in conn.execute(OPEN_SQL)]
        candidates = [dict(r) for r in conn.execute(CANDIDATE_SQL, (as_of_et,))]
    finally:
        conn.close()
    for row in positions:
        symbol = _canonical_symbol(row.get("symbol"))
        if symbol:
            targets.setdefault(symbol, {"symbol": symbol, "positions": [], "candidates": []})
            targets[symbol]["positions"].append(row)
    for row in candidates:
        symbol = _canonical_symbol(row.get("symbol"))
        if symbol:
            targets.setdefault(symbol, {"symbol": symbol, "positions": [], "candidates": []})
            targets[symbol]["candidates"].append(row)
    return targets, {"open_position_rows": len(positions), "candidate_rows": len(candidates)}


def select_targets(targets: Dict[str, Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """Bound unique symbols while fairly interleaving candidate/position-only names."""
    candidate_order = [s for s, t in targets.items() if t["candidates"]]
    position_order = [s for s, t in targets.items() if t["positions"] and not t["candidates"]]
    ordered: List[str] = []
    for index in range(max(len(candidate_order), len(position_order))):
        if index < len(candidate_order):
            ordered.append(candidate_order[index])
        if index < len(position_order):
            ordered.append(position_order[index])
    return [targets[s] for s in ordered[: max(1, min(int(limit), MAX_SYMBOLS))]]


def _previous_trading_day(as_of_et: str) -> Optional[str]:
    try:
        from app.data.market_data_router import _prev_us_trading_day_str
        return _prev_us_trading_day_str(as_of_et)
    except Exception:
        try:
            day = datetime.strptime(as_of_et, "%Y-%m-%d").date() - timedelta(days=1)
            while day.weekday() >= 5:
                day -= timedelta(days=1)
            return day.isoformat()
        except Exception:
            return None


def calculate_basis_metrics(
    bars: Optional[List[Dict[str, Any]]], metadata: Optional[Dict[str, Any]],
    expected_basis: str, as_of_et: str,
) -> Dict[str, Any]:
    """Mirror the router's daily ATR14, 2% floor, and fresh prev_close formulas."""
    expected_basis = expected_basis.upper()
    meta = dict(metadata or {})
    actual_basis = str(meta.get("basis") or meta.get("autype") or "UNKNOWN").upper()
    result: Dict[str, Any] = {
        "requested_basis": expected_basis, "basis": actual_basis,
        "status": "UNKNOWN", "metadata": meta,
        "prev_close": None, "prev_close_as_of": None, "prev_close_status": "UNKNOWN",
        "atr_raw": None, "atr": None, "atr_context_percent": None,
        "atr_floor_applied": None, "atr_status": "UNKNOWN", "unknown_reasons": [],
    }
    if actual_basis != expected_basis:
        result["unknown_reasons"].append("basis_missing_or_mismatched")
        return result
    clean: List[Dict[str, Any]] = []
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        try:
            clean.append({
                "date": str(bar.get("time_key") or bar.get("time") or "")[:10],
                "high": float(bar["high"]), "low": float(bar["low"]),
                "close": float(bar["close"]),
            })
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    clean.sort(key=lambda b: b["date"])
    if not clean:
        result["unknown_reasons"].append("bars_unavailable")
        return result

    prior = [b for b in clean if b["date"] and b["date"] < as_of_et and b["close"] > 0]
    if prior:
        last = prior[-1]
        expected = _previous_trading_day(as_of_et)
        if expected is None or last["date"] == expected:
            result.update(prev_close=last["close"], prev_close_as_of=last["date"],
                          prev_close_status="OK")
        else:
            result["unknown_reasons"].append("stale_prev_close")
    else:
        result["unknown_reasons"].append("prev_close_unavailable")

    recent = clean[-30:]
    if len(recent) < 30:
        result["unknown_reasons"].append("fewer_than_30_valid_bars")
    else:
        true_ranges: List[float] = []
        for index, bar in enumerate(recent):
            high, low, close = bar["high"], bar["low"], bar["close"]
            previous_close = recent[index - 1]["close"] if index else None
            candidates = [high - low]
            if previous_close is not None:
                candidates.extend([abs(high - previous_close), abs(low - previous_close)])
            true_ranges.append(max(candidates))
        raw_atr = sum(true_ranges[-14:]) / 14.0
        if math.isfinite(raw_atr) and raw_atr > 0 and recent[-1]["close"] > 0:
            basis_price = recent[-1]["close"]
            raw_pct = raw_atr / basis_price * 100.0
            effective_atr = round(raw_atr, 2)
            floor_applied = raw_pct < 0.5
            if floor_applied:
                effective_atr = round(basis_price * 0.02, 2)
            result.update(atr_raw=raw_atr, atr=effective_atr,
                          atr_context_percent=(2.0 if floor_applied else round(raw_pct, 2)),
                          atr_floor_applied=floor_applied, atr_status="OK")
        else:
            result["unknown_reasons"].append("invalid_atr")
    if result["prev_close_status"] == "OK" and result["atr_status"] == "OK":
        result["status"] = "OK"
    return result


def _bucket_and_sl(atr_pct: float, direction: str, horizon: Mapping[str, Any]) -> Dict[str, Any]:
    buckets = horizon.get("vol_buckets") or {}
    selected: Optional[Tuple[str, Mapping[str, Any]]] = None
    if buckets:
        for name, cfg in sorted(buckets.items(), key=lambda item: item[1].get("atr_pct_max", 999.0)):
            if atr_pct < cfg.get("atr_pct_max", 999.0):
                selected = (str(name), cfg)
                break
    if selected:
        name, cfg = selected
        sl_pct = max(float(cfg.get("sl_floor_pct", 1.5)), min(
            float(cfg.get("sl_ceil_pct", 3.0)),
            atr_pct * 100.0 * float(cfg.get("sl_multiplier", 0.7))))
        if direction == "SELL_SHORT":
            sl_pct += float(cfg.get("short_widen_pct", 0.3))
        tp_mult = float(cfg.get("tp_multiplier", 1.5))
        bucket: Optional[str] = name
    else:
        bucket = None
        sl_pct = float(horizon.get(
            "buy_fixed_stop_loss_pct" if direction == "BUY" else "sell_fixed_stop_loss_pct",
            2.5 if direction == "BUY" else 2.0))
        tp_mult = float(horizon.get("rr_ratio", 1.5))
    if buckets:
        min_floor = min(float(b.get("sl_floor_pct", 1.5)) for b in buckets.values())
        max_ceil = max(float(b.get("sl_ceil_pct", 3.0)) for b in buckets.values())
        max_widen = max(float(b.get("short_widen_pct", 0.3)) for b in buckets.values())
        sl_pct = max(min_floor, min(max_ceil + (max_widen if direction == "SELL_SHORT" else 0.0), sl_pct))
    return {"vol_bucket": bucket, "sl_pct": sl_pct, "tp_multiplier": tp_mult}


def evaluate_counterfactual(
    metrics: Dict[str, Any], raw_price: Any, entry_price: Any, direction: Any,
    horizon: Mapping[str, Any], decision_id: Any = None,
) -> Dict[str, Any]:
    """Pure formulas only; no live gate/execution/context function is called."""
    direction = _direction(direction)
    price, entry = _positive(raw_price), _positive(entry_price)
    prev_close = _positive(metrics.get("prev_close"))
    chg_pct = ((price - prev_close) / prev_close * 100.0
               if price is not None and prev_close is not None else None)
    knife = (direction == "BUY" and chg_pct < -5.0) if chg_pct is not None else None
    atr = _positive(metrics.get("atr"))
    atr_pct = atr / entry if atr is not None and entry is not None else None
    out: Dict[str, Any] = {
        "raw_price": price, "entry_price": entry, "direction": direction,
        "knife_change_pct": chg_pct, "knife_threshold_pct": -5.0,
        "knife_gate_triggered": knife,
        "knife_rule": "B_long_knife" if knife else None,
        "atr_pct": atr_pct, "atr_percent_at_raw_entry": atr_pct * 100.0 if atr_pct is not None else None,
        "vol_bucket": None, "sl_pct": None, "tp_multiplier": None,
        "stop_loss": None, "take_profit": None,
    }
    if atr_pct is None or entry is None:
        return out
    out.update(_bucket_and_sl(atr_pct, direction, horizon))
    if str(decision_id or "").startswith("intraday_reentry-"):
        try:
            from app.playbook.intraday_reentry import quick_sl_pct
            quick_sl = quick_sl_pct(atr_pct * 100.0)
            if quick_sl is not None:
                out.update(sl_pct=quick_sl, tp_multiplier=0.0)
        except Exception as exc:
            out["reentry_rule_error"] = str(exc)[:160]
    sl_pct = float(out["sl_pct"])
    tp_mult = float(out["tp_multiplier"])
    out["stop_loss"] = round(entry * (1 - sl_pct / 100.0 if direction == "BUY" else 1 + sl_pct / 100.0), 2)
    if 0 < tp_mult < 100:
        out["take_profit"] = round(entry * (1 + sl_pct * tp_mult / 100.0 if direction == "BUY"
                                            else 1 - sl_pct * tp_mult / 100.0), 2)
    else:
        out["take_profit"] = 0.0
    return out


def _difference(none_value: Any, qfq_value: Any) -> Optional[float]:
    none_number, qfq_number = _positive(none_value), _positive(qfq_value)
    if none_number is None or qfq_number is None:
        return None
    return (none_number - qfq_number) / qfq_number * 100.0


def _changed(left: Any, right: Any) -> Optional[bool]:
    if left is None or right is None:
        return None
    return left != right


def build_shadow_record(
    target: Dict[str, Any], quote: Optional[Dict[str, Any]],
    qfq: Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]],
    none: Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]],
    horizons: Mapping[str, Mapping[str, Any]], as_of_et: str, run_id: str,
) -> Dict[str, Any]:
    primary: Dict[str, Any]
    applicability: str
    if target["candidates"]:
        primary = target["candidates"][0]
        applicability = "candidate_entry_gate_and_reprice_counterfactual"
        raw_price = (quote or {}).get("price")
        direction = _direction(primary.get("direction"))
        quote_key = "ask" if direction == "BUY" else "bid"
        entry = (quote or {}).get(quote_key) or raw_price or primary.get("entry_price")
    else:
        primary = target["positions"][0]
        applicability = "open_position_reference_only__live_does_not_reprice_open_positions"
        raw_price = (quote or {}).get("price")
        direction = _direction(primary.get("direction"))
        entry = primary.get("entry_price")
    horizon_name = str(primary.get("horizon") or "short")
    horizon = horizons.get(horizon_name) or horizons.get("short") or {}
    arms: Dict[str, Any] = {}
    for name, payload in (("QFQ", qfq), ("NONE", none)):
        metrics = calculate_basis_metrics(payload[0], payload[1], name, as_of_et)
        arms[name] = {**metrics, "decision": evaluate_counterfactual(
            metrics, raw_price, entry, direction, horizon, primary.get("decision_id"))}
    q, n = arms["QFQ"], arms["NONE"]
    qd, nd = q["decision"], n["decision"]
    comparison = {
        "prev_close_diff_pct": _difference(n.get("prev_close"), q.get("prev_close")),
        "atr_diff_pct": _difference(n.get("atr"), q.get("atr")),
        "knife_gate_changed": _changed(nd.get("knife_gate_triggered"), qd.get("knife_gate_triggered")),
        "vol_bucket_changed": _changed(nd.get("vol_bucket"), qd.get("vol_bucket")),
        "stop_loss_diff_pct": _difference(nd.get("stop_loss"), qd.get("stop_loss")),
        "take_profit_diff_pct": _difference(nd.get("take_profit"), qd.get("take_profit")),
        "stop_loss_changed": _changed(nd.get("stop_loss"), qd.get("stop_loss")),
        "take_profit_changed": _changed(nd.get("take_profit"), qd.get("take_profit")),
    }
    return {
        "schema": SCHEMA, "record_type": "symbol", "run_id": run_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(), "as_of_et": as_of_et,
        "symbol": target["symbol"], "direction": direction, "horizon": horizon_name,
        "decision_applicability": applicability, "counterfactual_only": True,
        "candidate_ids": [r.get("id") for r in target["candidates"]],
        "position_ids": [r.get("id") for r in target["positions"]],
        "quote": {k: (quote or {}).get(k) for k in ("price", "bid", "ask", "timestamp", "data_source")},
        "units": {"prices_atr_sl_tp": "USD/share", "atr_pct": "fraction",
                  "change_and_diff_pct": "percent", "requests_and_quota": "count"},
        "arms": arms, "comparison": comparison,
    }


class _CountingQuoteContext:
    """Process-local proxy measuring physical history-K SDK calls, including QFQ cache misses."""
    def __init__(self, wrapped: Any, telemetry: Dict[str, Any]):
        self._wrapped = wrapped
        self._telemetry = telemetry

    def request_history_kline(self, *args: Any, **kwargs: Any) -> Any:
        autype = str(kwargs.get("autype") or "QFQ").upper()
        basis = "NONE" if "NONE" in autype else "QFQ"
        self._telemetry["physical_history_kline_requests"][basis] += 1
        return self._wrapped.request_history_kline(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped, name)


class BasisFetcher:
    """Bounded provider adapter: existing QFQ cache/breaker + separate NONE cache."""
    def __init__(self, provider: Any, none_cache_path: Path, as_of_et: str):
        self.provider = provider
        self.none_cache_path = Path(none_cache_path)
        self.as_of_et = as_of_et
        self.none_entries: Dict[str, Dict[str, Any]] = {}
        self.none_dirty = False
        self.telemetry: Dict[str, Any] = {
            "quote_requests": 0,
            "daily_bar_api_calls": {"QFQ": 0, "NONE": 0},
            "cache_hits": {"QFQ": 0, "NONE": 0},
            "physical_history_kline_requests": {"QFQ": 0, "NONE": 0},
            # Only NONE is fetched directly here. QFQ breaker transitions are
            # reported by quota_breaker_before/after rather than false zeroes.
            "quota_wait_timeouts": {"NONE": 0},
            "quota_breaker_fallbacks": {"NONE": 0},
            "errors": [],
        }
        if self.none_cache_path.is_file():
            try:
                payload = json.loads(self.none_cache_path.read_text(encoding="utf-8"))
                entries = payload.get("symbols") or {}
                if isinstance(entries, dict):
                    self.none_entries = entries
            except Exception as exc:
                self.telemetry["errors"].append(f"NONE cache read: {exc}"[:240])

    def _wrap_context(self) -> None:
        ctx = getattr(self.provider, "_quote_ctx", None)
        if ctx is not None and not isinstance(ctx, _CountingQuoteContext):
            self.provider._quote_ctx = _CountingQuoteContext(ctx, self.telemetry)

    def _connect(self) -> bool:
        if not getattr(self.provider, "_connected", False) or getattr(self.provider, "_quote_ctx", None) is None:
            self.provider._connect_for_historical()
        self._wrap_context()
        return bool(getattr(self.provider, "_connected", False) and getattr(self.provider, "_quote_ctx", None))

    def quote(self, symbol: str) -> Optional[Dict[str, Any]]:
        self.telemetry["quote_requests"] += 1
        try:
            return self.provider.get_quote(symbol)
        except Exception as exc:
            self.telemetry["errors"].append(f"{symbol} quote: {exc}"[:240])
            return None

    def qfq(self, symbol: str) -> Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]]:
        self.telemetry["daily_bar_api_calls"]["QFQ"] += 1
        before = self.telemetry["physical_history_kline_requests"]["QFQ"]
        try:
            self._connect()
            bars, metadata = self.provider.get_daily_kline_with_basis(symbol, count=BAR_COUNT)
            if self.telemetry["physical_history_kline_requests"]["QFQ"] == before:
                self.telemetry["cache_hits"]["QFQ"] += 1
            if not bars or str((metadata or {}).get("basis") or "").upper() != "QFQ":
                return None, _unknown_metadata("QFQ unavailable or unlabeled", "QFQ")
            return bars[-BAR_COUNT:], metadata
        except Exception as exc:
            self.telemetry["errors"].append(f"{symbol} QFQ: {exc}"[:240])
            return None, _unknown_metadata(f"QFQ exception: {exc}"[:160], "QFQ")

    def _cached_none(self, symbol: str) -> Optional[Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
        entry = self.none_entries.get(symbol)
        if not isinstance(entry, dict):
            return None
        bars = entry.get("bars")
        if str(entry.get("autype") or entry.get("basis") or "").upper() != "NONE" or not bars:
            return None
        try:
            from app.data.futu_lv3_provider import daily_cache_acceptable
            from app.utils.timezone import now_et
            fetched_at = float(entry.get("fetched_at") or 0)
            if len(bars) < 5 or not daily_cache_acceptable(
                    str(bars[-1].get("time") or "")[:10], fetched_at, now_et(), time.time()):
                return None
        except Exception:
            return None
        metadata = {"basis": "NONE", "autype": "NONE",
                    "source": str(entry.get("source") or "none_cache"),
                    "as_of": entry.get("as_of") or str(bars[-1].get("time") or "")[:10],
                    "fetched_at": fetched_at, "price_unit": "USD/share"}
        self.telemetry["cache_hits"]["NONE"] += 1
        return bars[-BAR_COUNT:], metadata

    def none(self, symbol: str) -> Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]]:
        self.telemetry["daily_bar_api_calls"]["NONE"] += 1
        cached = self._cached_none(symbol)
        if cached:
            return cached
        token: Dict[str, Any] = {}
        try:
            if not self._connect():
                return None, _unknown_metadata("NONE connection unavailable", "NONE")
            token = self.provider._daily_quota_before()
            if token.get("action") == "fallback":
                self.telemetry["quota_breaker_fallbacks"]["NONE"] += 1
                return None, _unknown_metadata("NONE quota breaker open", "NONE")
            if not self.provider._acquire_daily_kline_quota(f"D::NONE::{symbol}"):
                self.telemetry["quota_wait_timeouts"]["NONE"] += 1
                self.provider._daily_quota_after(token, -1, "local_quota_window")
                return None, _unknown_metadata("NONE local quota window unavailable", "NONE")
            from futu import AuType, KLType
            end = datetime.now(ET).date()
            start = end - timedelta(days=400)
            try:
                ret, data, page = self.provider._quote_ctx.request_history_kline(
                    code=symbol, ktype=KLType.K_DAY, autype=AuType.NONE,
                    max_count=max(BAR_COUNT + 10, 320), start=start.isoformat(), end=end.isoformat())
            except Exception as exc:
                self.provider._daily_quota_after(token, -1, exc)
                raise
            error = data if isinstance(data, str) else page
            self.provider._daily_quota_after(token, ret, error if ret != 0 else None)
            if ret != 0 or data is None or len(data) == 0:
                return None, _unknown_metadata(f"NONE fetch failed: {error or ret}"[:160], "NONE")
            bars = [{
                "time": str(row.get("time_key") or ""), "open": float(row.get("open") or 0),
                "high": float(row.get("high") or 0), "low": float(row.get("low") or 0),
                "close": float(row.get("close") or 0), "volume": float(row.get("volume") or 0),
                "turnover": float(row.get("turnover") or 0),
            } for _, row in data.iterrows()][-BAR_COUNT:]
            if not bars:
                return None, _unknown_metadata("NONE parsed empty", "NONE")
            fetched_at = time.time()
            metadata = {"basis": "NONE", "autype": "NONE",
                        "source": "price_basis_decision_shadow.futu_lv3.request_history_kline",
                        "as_of": str(bars[-1]["time"] or "")[:10], "fetched_at": fetched_at,
                        "price_unit": "USD/share"}
            self.none_entries[symbol] = {**metadata, "bars": bars}
            self.none_dirty = True
            return bars, metadata
        except Exception as exc:
            self.telemetry["errors"].append(f"{symbol} NONE: {exc}"[:240])
            return None, _unknown_metadata(f"NONE exception: {exc}"[:160], "NONE")

    def flush(self) -> None:
        if not self.none_dirty:
            return
        self.none_cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": "daily_kline_none_cache.v1", "basis": "NONE",
                   "price_unit": "USD/share", "saved_at": time.time(), "symbols": self.none_entries}
        temporary = self.none_cache_path.with_name(f".{self.none_cache_path.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, self.none_cache_path)
        self.none_dirty = False


def _load_horizons() -> Dict[str, Mapping[str, Any]]:
    from app.playbook.config import get_playbook_config
    config = get_playbook_config()
    result: Dict[str, Mapping[str, Any]] = {}
    for name in ("short", "long"):
        params = dict(config.get_horizon_params(name) or {})
        if not params.get("vol_buckets") and config.get("vol_buckets"):
            params["vol_buckets"] = config.get("vol_buckets")
        result[name] = params
    return result


def _append_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="read scope only; zero writes and zero market-data requests")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--none-cache", type=Path, default=DEFAULT_NONE_CACHE)
    parser.add_argument("--max-symbols", type=int, default=8)
    parser.add_argument("--host", default=os.getenv("FUTU_OPD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("FUTU_OPD_PORT", "11111")))
    parser.add_argument("--as-of-et", default=datetime.now(ET).date().isoformat(), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    limit = max(1, min(args.max_symbols, MAX_SYMBOLS))
    run_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}:{os.getpid()}"
    try:
        targets, scope_counts = load_scope(args.db, args.as_of_et, dry_run=args.dry_run)
    except Exception as exc:
        print(json.dumps({"schema": SCHEMA, "record_type": "dry_run" if args.dry_run else "run_summary",
                          "status": "SCOPE_READ_FAILED", "error": str(exc)[:240], "writes": 0,
                          "new_market_data_requests": 0}, ensure_ascii=False))
        return 1
    selected = select_targets(targets, limit)
    base_summary = {
        "schema": SCHEMA, "run_id": run_id, "as_of_et": args.as_of_et,
        **scope_counts, "unique_symbols": len(targets), "selected_symbols": len(selected),
        "omitted_symbols": max(0, len(targets) - len(selected)), "max_symbols": limit,
        "counterfactual_only": True, "production_decision_calls": 0,
    }
    if args.dry_run:
        print(json.dumps({**base_summary, "record_type": "dry_run", "status": "DRY_RUN_OK",
                          "scope_snapshot_mode": "immutable_plan_only",
                          "symbols": [t["symbol"] for t in selected], "writes": 0,
                          "new_market_data_requests": 0}, ensure_ascii=False))
        return 0

    from app.data.futu_lv3_provider import FutuLV3Provider
    from app.data.kline_error_policy import daily_kline_quota_snapshot
    provider = FutuLV3Provider(host=args.host, port=args.port)
    fetcher = BasisFetcher(provider, args.none_cache, args.as_of_et)
    records: List[Dict[str, Any]] = []
    quota_before = daily_kline_quota_snapshot(args.host, args.port)
    try:
        horizons = _load_horizons()
        for target in selected:
            symbol = target["symbol"]
            try:
                record = build_shadow_record(target, fetcher.quote(symbol), fetcher.qfq(symbol),
                                             fetcher.none(symbol), horizons, args.as_of_et, run_id)
            except Exception as exc:
                fetcher.telemetry["errors"].append(f"{symbol} record: {exc}"[:240])
                record = {"schema": SCHEMA, "record_type": "symbol", "run_id": run_id,
                          "recorded_at": datetime.now(timezone.utc).isoformat(), "as_of_et": args.as_of_et,
                          "symbol": symbol, "status": "UNKNOWN", "counterfactual_only": True,
                          "error": str(exc)[:240]}
            records.append(record)
        telemetry = dict(fetcher.telemetry)
        telemetry["quota_consumed_upper_bound"] = sum(telemetry["physical_history_kline_requests"].values())
        summary = {**base_summary, "record_type": "run_summary", "status": "RECORDED",
                   "recorded_at": datetime.now(timezone.utc).isoformat(),
                   "symbol_records": len(records), "fetch_telemetry": telemetry,
                   "quota_breaker_before": quota_before,
                   "quota_breaker_after": daily_kline_quota_snapshot(args.host, args.port)}
        records.append(summary)
        _append_jsonl(args.output, records)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except Exception as exc:
        # Standalone failure only: no live decision, notifier, DB, or scheduler path is touched.
        print(json.dumps({**base_summary, "record_type": "run_summary", "status": "SHADOW_FAILED",
                          "error": str(exc)[:240], "fetch_telemetry": fetcher.telemetry}, ensure_ascii=False))
        return 1
    finally:
        try:
            fetcher.flush()
        except Exception as exc:
            print(f"NONE cache flush failed: {exc}", file=sys.stderr)
        try:
            provider.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
