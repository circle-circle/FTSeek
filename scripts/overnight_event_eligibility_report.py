#!/usr/bin/env python3
"""RFC-240 隔夜事件风险 × 隔夜资格：一次性离线只读分析。

只读 PLAYBOOK_SIM 已平仓交易、既有 playbook_event_risk JSONL 与历史 K 线；
不写交易库、不注册影子、不取现价/未来价、不产生交易授权。

历史 EOD 的报价、逐轮退出状态、当时配置/再入场/patient 状态并未完整留存，
故本报告不冒充可复现 ``would_hold_overnight``：默认逐笔 UNKNOWN 并披露可判定率。
EOD 反事实只对将来可证明 would_hold=True 且价格、原净额均可得的行计算。
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.execution.fee_model import estimate_round_trip  # noqa: E402
from app.data.daily_bar_basis import normalize_basis, raw_anchor_comparable  # noqa: E402

DB = ROOT / "data" / "ftseek_us.db"
EVENT_DIR = ROOT / "data" / "shadow" / "playbook_event_risk"
SNAPSHOT_DIR = ROOT / "data" / "shadow" / "overnight_event_eligibility"
KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
REPLAY_DIR = ROOT / "data" / "replay_bars"
DEFAULT_OUT = Path("/tmp/overnight_event_eligibility_report.json")
ET = ZoneInfo("America/New_York")
EOD_DECISION_TIME = time(15, 52)
MIN_POOL_N = 120
MIN_POOL_ET_DAYS = 40
MIN_COVERAGE = 0.95


def _aware_ts(value: Any) -> datetime | None:
    """交易/事件时间只接受带时区 ISO；naive 不猜 ET/UTC。"""
    try:
        dt = datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo is not None else None


def _float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _pct(numerator: int, denominator: int) -> float | None:
    return numerator / denominator * 100.0 if denominator else None


def _sum(values: Iterable[float | None]) -> float | None:
    known = [float(v) for v in values if v is not None]
    return sum(known) if known else None


def _quantile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = q * (len(ordered) - 1)
    lo = int(math.floor(position))
    hi = int(math.ceil(position))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)


def _distribution(values: Iterable[float | None]) -> dict[str, Any]:
    known = [float(v) for v in values if v is not None]
    return {
        "n": len(known),
        "min": min(known) if known else None,
        "p25": _quantile(known, 0.25),
        "median": _quantile(known, 0.50),
        "p75": _quantile(known, 0.75),
        "max": max(known) if known else None,
        "mean": statistics.fmean(known) if known else None,
    }


def _cluster(rows: Sequence[dict[str, Any]], value_key: str = "pnl_net") -> dict[str, Any]:
    """按 ET trade_date 聚合净额/名义；MDE80=2.8016×日聚类标准误。"""
    by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in rows:
        value = row.get(value_key)
        notional = row.get("notional")
        day = str(row.get("trade_date") or "")
        if value is None or notional is None or notional <= 0 or not day:
            continue
        by_day[day][0] += float(value)
        by_day[day][1] += float(notional)
    daily = [net / notional * 10000.0 for net, notional in by_day.values() if notional > 0]
    out: dict[str, Any] = {
        "n_days": len(daily),
        "daily_mean_bps": None,
        "daily_sd_bps": None,
        "t": None,
        "ci80_bps": None,
        "mde80_bps": None,
        "unit": "daily summed USD / daily summed entry notional, bps; t dimensionless",
    }
    if not daily:
        return out
    out["daily_mean_bps"] = statistics.fmean(daily)
    if len(daily) < 2:
        return out
    sd = statistics.stdev(daily)
    se = sd / math.sqrt(len(daily))
    out["daily_sd_bps"] = sd
    out["t"] = out["daily_mean_bps"] / se if se > 0 else None
    out["ci80_bps"] = [out["daily_mean_bps"] - 1.2816 * se,
                       out["daily_mean_bps"] + 1.2816 * se]
    out["mde80_bps"] = 2.8016 * se
    return out


def bucket_stats(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """金额只用 pnl_net 已知行；未知行的毛额与名义单独披露。"""
    known = [r for r in rows if r.get("pnl_net") is not None]
    unknown = [r for r in rows if r.get("pnl_net") is None]
    notional = sum(float(r["notional"]) for r in known
                   if r.get("notional") is not None and r["notional"] > 0)
    net = _sum(r.get("pnl_net") for r in known)
    cluster = _cluster(rows)
    return {
        "n": len(rows),
        "et_days": len({r.get("trade_date") for r in rows if r.get("trade_date")}),
        "known_net_n": len(known),
        "net_unknown_n": len(unknown),
        "net_usd": net,
        "entry_notional_known_net": notional,
        "net_bps": net / notional * 10000.0 if net is not None and notional > 0 else None,
        "net_per_trade": net / len(known) if net is not None and known else None,
        "net_unknown_gross_sum": _sum(r.get("realized_pnl") for r in unknown),
        "net_unknown_gross_known_n": sum(r.get("realized_pnl") is not None for r in unknown),
        "net_unknown_notional": _sum(r.get("notional") for r in unknown),
        "direction_counts": dict(Counter(str(r.get("direction") or "UNKNOWN") for r in rows)),
        "day_cluster": cluster,
        # 常用读数同时平铺，避免消费者另找字段。
        "daily_mean_bps": cluster["daily_mean_bps"],
        "daily_t": cluster["t"],
        "mde80_bps": cluster["mde80_bps"],
    }


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        handle = path.open("r", encoding="utf-8")
    except OSError:
        return rows
    with handle:
        for line in handle:
            try:
                row = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def _load_daily(path: Path, wanted: set[str]) -> dict[str, list[dict[str, Any]]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {}
    symbols = payload.get("symbols") if isinstance(payload, dict) else None
    if not isinstance(symbols, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for symbol in wanted:
        symbol_payload = symbols.get(symbol) or {}
        bars = symbol_payload.get("bars") or []
        daily_basis = normalize_basis(symbol_payload, bars)
        valid = []
        for bar in bars:
            if not isinstance(bar, dict):
                continue
            day = str(bar.get("time") or "")[:10]
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except ValueError:
                continue
            valid.append(dict(bar, _date=day, _daily_basis=daily_basis))
        out[symbol] = sorted(valid, key=lambda b: b["_date"])
    return out


def _daily_bar(daily: dict[str, list[dict[str, Any]]], symbol: str,
               day: str) -> dict[str, Any] | None:
    return next((b for b in daily.get(symbol, []) if b["_date"] == day), None)


def _next_daily_bar(daily: dict[str, list[dict[str, Any]]], symbol: str,
                    after_day: str) -> dict[str, Any] | None:
    return next((b for b in daily.get(symbol, []) if b["_date"] > after_day), None)


def _decision_context(row: dict[str, Any],
                      daily: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """首个可评估的 15:52 ET EOD 决策点；不得晚于实际出场。"""
    entry = row.get("_entry_dt")
    exit_ = row.get("_exit_dt")
    if entry is None or exit_ is None:
        return {"decision_ts": None, "decision_date": None, "usable": False,
                "reason": "timestamp_unknown"}
    local = entry.astimezone(ET)
    day = local.date().isoformat()
    if local.time() > EOD_DECISION_TIME:
        next_bar = _next_daily_bar(daily, row["symbol"], day)
        if next_bar is None:
            return {"decision_ts": None, "decision_date": None, "usable": False,
                    "reason": "post_cutoff_entry_next_session_unknown"}
        day = next_bar["_date"]
    decision = datetime.combine(datetime.strptime(day, "%Y-%m-%d").date(),
                                EOD_DECISION_TIME, tzinfo=ET)
    if decision >= exit_:
        return {"decision_ts": decision, "decision_date": day, "usable": False,
                "reason": "decision_not_before_actual_exit"}
    return {"decision_ts": decision, "decision_date": day, "usable": True, "reason": None}


def _replay_eod_close(path: Path, day: str) -> float | None:
    """精确读取该 ET 日 16:00（或半日市 13:00）分钟收盘，不取文件最后一根凑数。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    bars = payload.get("bars") if isinstance(payload, dict) else payload
    if not isinstance(bars, list):
        return None
    closes: dict[str, float] = {}
    for bar in bars:
        try:
            if isinstance(bar, dict):
                raw_ts, close = bar.get("time"), bar.get("close")
            else:
                raw_ts, close = bar[0], bar[4]
            dt = datetime.fromisoformat(str(raw_ts).strip().replace("Z", "+00:00"))
            # replay_bars 的既有口径是 naive ET；只有这个来源允许该显式假设。
            local = dt.replace(tzinfo=ET) if dt.tzinfo is None else dt.astimezone(ET)
            price = _float(close)
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if local.date().isoformat() != day or price is None or price <= 0:
            continue
        if local.strftime("%H:%M") in ("15:59", "16:00", "12:59", "13:00"):
            closes[local.strftime("%H:%M")] = price
    for hhmm in ("16:00", "15:59", "13:00", "12:59"):
        if hhmm in closes:
            return closes[hhmm]
    return None


def eod_price(row: dict[str, Any], daily: dict[str, list[dict[str, Any]]],
              replay_dir: Path) -> dict[str, Any]:
    context = row.get("_decision_context") or {}
    if not context.get("usable"):
        return {"status": "UNKNOWN", "price": None, "source": None,
                "date": context.get("decision_date"),
                "reason": context.get("reason") or "decision_unknown"}
    day = context["decision_date"]
    snapshot = row.get("_eod_snapshot")
    if snapshot is not None and snapshot.get("decision_reproducible") is True:
        snapshot_price = _float(snapshot.get("current_price_usd"))
        if snapshot_price is not None and snapshot_price > 0:
            return {"status": "KNOWN", "price": snapshot_price,
                    "source": snapshot.get("quote_source") or "eod_snapshot.current_price_usd",
                    "date": day, "reason": None}
    bar = _daily_bar(daily, row["symbol"], day)
    close = _float(bar.get("close")) if bar else None
    daily_basis = (bar or {}).get("_daily_basis") or normalize_basis()
    daily_raw_ok = raw_anchor_comparable(daily_basis)
    if close is not None and close > 0 and daily_raw_ok:
        return {"status": "KNOWN", "price": close, "source": "daily_kline_v1.close",
                "date": day, "reason": None, "basis": daily_basis}
    path = replay_dir / f"{row['symbol'].replace('.', '_')}_{day}.json"
    close = _replay_eod_close(path, day)
    if close is not None:
        return {"status": "KNOWN", "price": close, "source": "replay_bars.session_close",
                "date": day, "reason": None,
                "basis": normalize_basis({"autype": "NONE", "source": "replay_bars"})}
    if close is None and daily_basis["basis"] != "NONE" and bar is not None and _float(bar.get("close")):
        return {"status": "UNKNOWN", "price": None,
                "source": "daily_kline_v1.close", "date": day,
                "reason": "basis_mismatch", "basis": daily_basis}
    return {"status": "UNKNOWN", "price": None, "source": None, "date": day,
            "reason": "exact_historical_eod_close_missing"}


def _pair_identity_compatible(pair: dict[str, Any], row: dict[str, Any]) -> bool:
    if pair.get("symbol") not in (None, "", row["symbol"]):
        return False
    if pair.get("direction") not in (None, "", row["direction"]):
        return False
    return True


def _snapshot_for_row(row: dict[str, Any],
                      snapshots: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """同仓同 EOD 的决策前快照；晚于决策点或决策时刻不一致一律不用。"""
    context = row.get("_decision_context") or {}
    if not context.get("usable"):
        return None
    decision = context["decision_ts"]
    candidates = []
    for snapshot in snapshots:
        if str(snapshot.get("trade_id")) != str(row["id"]):
            continue
        if snapshot.get("decision_date_et") != context.get("decision_date"):
            continue
        if not _pair_identity_compatible(snapshot, row):
            continue
        snapshot_ts = _aware_ts(snapshot.get("snapshot_ts_utc"))
        snapshot_decision = _aware_ts(snapshot.get("decision_ts_et"))
        event_ts = _aware_ts(snapshot.get("event_as_of_ts_utc"))
        if (snapshot_ts is None or snapshot_decision is None or event_ts is None
                or snapshot_ts > decision or event_ts > decision
                or snapshot_decision != decision):
            continue
        candidates.append((snapshot_ts, snapshot))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def _event_for_row(row: dict[str, Any], pairs: Sequence[dict[str, Any]],
                   settlements: Sequence[dict[str, Any]],
                   snapshots: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """优先同事前快照（含 NO_CHANGE）；历史 pairs 仍按原口径回退。"""
    context = row.get("_decision_context") or {}
    base = {"event_marker": "UNKNOWN", "event_type": "UNKNOWN", "event_link": None,
            "event_pair_identity": None, "event_snapshot_identity": None,
            "event_available_ts": None, "settlement_status": None, "settlement_linked": False}
    if not context.get("usable"):
        return dict(base, event_unknown_reason=context.get("reason") or "decision_unknown")
    decision = context["decision_ts"]
    snapshot = _snapshot_for_row(row, snapshots)
    if snapshot is not None:
        snapshot_ts = _aware_ts(snapshot["snapshot_ts_utc"])
        verdict = str(snapshot.get("event_verdict") or "UNKNOWN").strip()
        hits = []
        supportive = []
        for source, target in ((snapshot.get("adverse_hits") or [], hits),
                               (snapshot.get("supportive_hits") or [], supportive)):
            for hit in source:
                seen = _aware_ts(hit.get("first_seen_at_utc"))
                if seen is not None and seen <= snapshot_ts and seen <= decision:
                    target.append(hit)
        original_hit_n = len(snapshot.get("adverse_hits") or []) + len(snapshot.get("supportive_hits") or [])
        if (verdict in ("SHADOW_EXIT_CANDIDATE", "CONFLICT")
                and len(hits) + len(supportive) != original_hit_n):
            return dict(base, event_link="eod_snapshot",
                        event_snapshot_identity=snapshot.get("identity"),
                        event_unknown_reason="snapshot_event_hits_not_available_before_decision")
        if verdict == "UNKNOWN":
            return dict(base, event_link="eod_snapshot",
                        event_snapshot_identity=snapshot.get("identity"),
                        event_available_ts=snapshot_ts.isoformat(),
                        event_unknown_reason=snapshot.get("event_error") or "snapshot_event_unknown")
        event_type = "ADVERSE" if hits else ("SUPPORTIVE" if supportive else verdict)
        return dict(base, event_marker=verdict, event_type=event_type,
                    event_link="eod_snapshot", event_snapshot_identity=snapshot.get("identity"),
                    event_available_ts=snapshot_ts.isoformat(), event_unknown_reason=None)

    trade_matches = [p for p in pairs
                     if p.get("trade_id") is not None and str(p.get("trade_id")) == str(row["id"])
                     and _pair_identity_compatible(p, row)]
    decision_matches = [p for p in pairs
                        if row.get("decision_id") and p.get("decision_id") == row["decision_id"]
                        and p.get("trade_id") in (None, "", row["id"])
                        and _pair_identity_compatible(p, row)]
    symbol_day_matches = [p for p in pairs
                          if p.get("trade_id") in (None, "")
                          and p.get("verdict_et_date") == context["decision_date"]
                          and _pair_identity_compatible(p, row)]
    if trade_matches:
        candidates, method = trade_matches, "trade_id"
    elif decision_matches:
        candidates, method = decision_matches, "decision_id"
    elif symbol_day_matches:
        identities = {p.get("identity") for p in symbol_day_matches}
        if len(identities) != 1:
            return dict(base, event_unknown_reason="ambiguous_symbol_decision_date")
        candidates, method = symbol_day_matches, "symbol_decision_date"
    else:
        return dict(base, event_unknown_reason="no_linked_pair")

    before = []
    for pair in candidates:
        verdict_ts = _aware_ts(pair.get("verdict_ts_utc"))
        if verdict_ts is not None and verdict_ts <= decision:
            before.append((verdict_ts, pair))
    if not before:
        return dict(base, event_link=method,
                    event_unknown_reason="linked_pair_not_available_before_decision")
    verdict_ts, pair = max(before, key=lambda item: item[0])
    verdict = str(pair.get("verdict") or "").strip()
    if not verdict:
        return dict(base, event_link=method, event_unknown_reason="linked_pair_verdict_missing")
    hits = pair.get("adverse_hits") or []
    supportive = pair.get("supportive_hits") or []
    event_type = "ADVERSE" if hits else ("SUPPORTIVE" if supportive else verdict)
    latest = None
    for settlement in settlements:
        if settlement.get("pair_identity") == pair.get("identity"):
            ts = _aware_ts(settlement.get("settled_ts_utc"))
            if latest is None or ((ts or datetime.min.replace(tzinfo=timezone.utc)) >
                                  (latest[0] or datetime.min.replace(tzinfo=timezone.utc))):
                latest = (ts, settlement)
    return {
        "event_marker": verdict,
        "event_type": event_type,
        "event_link": method,
        "event_pair_identity": pair.get("identity"),
        "event_available_ts": verdict_ts.isoformat(),
        "event_unknown_reason": None,
        "settlement_status": (latest[1].get("status") if latest else None),
        "settlement_linked": latest is not None,
    }


def would_hold_overnight(_row: dict[str, Any]) -> dict[str, Any]:
    """只消费可复现的事前快照；最终 metadata/overnight_arm 不能替代历史状态。"""
    snapshot = _row.get("_eod_snapshot")
    if snapshot is not None:
        value = snapshot.get("would_hold_overnight")
        if snapshot.get("decision_reproducible") is True and isinstance(value, bool):
            return {"value": value, "reason": None}
        return {
            "value": "UNKNOWN",
            "reason": snapshot.get("decision_reason") or "snapshot_decision_not_reproducible",
        }
    return {
        "value": "UNKNOWN",
        "reason": "missing_point_in_time_eod_quote_rule_state_config_and_reentry_patient_history",
    }


def compute_eod_counterfactual(row: dict[str, Any], eod: float,
                               eod_date: str) -> dict[str, Any]:
    """EOD 净额=方向×(EOD−entry)×qty−两腿估费；含每腿最低佣金。"""
    entry = _float(row.get("entry_price"))
    qty = _float(row.get("quantity"))
    direction = str(row.get("direction") or "").upper()
    if entry is None or qty is None or entry <= 0 or qty <= 0 or eod <= 0:
        raise ValueError("invalid EOD counterfactual geometry")
    if direction not in ("LONG", "SHORT"):
        raise ValueError("unknown direction")
    sign = 1.0 if direction == "LONG" else -1.0
    gross = sign * (float(eod) - entry) * qty
    fees = estimate_round_trip(qty, entry, float(eod), direction,
                               trade_date=row.get("trade_date"), exit_date=eod_date)
    net = gross - float(fees["total"])
    original = _float(row.get("pnl_net"))
    return {
        "eod_gross_usd": gross,
        "eod_fees_est_usd": float(fees["total"]),
        "eod_net_usd": net,
        "original_net_usd": original,
        "delta_net_usd": net - original if original is not None else None,
        "fees": fees,
        "fee_basis": "fee_model.estimate_round_trip_two_legs_with_minimum_commission",
        "price_basis": "point-in-time EOD snapshot quote when available, otherwise historical EOD close; no current/future price and no added slippage",
    }


def _first_night_gap(row: dict[str, Any],
                     daily: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    entry_bar = _daily_bar(daily, row["symbol"], row["entry_date_et"])
    next_bar = _next_daily_bar(daily, row["symbol"], row["entry_date_et"])
    prev_close = _float(entry_bar.get("close")) if entry_bar else None
    next_open = _float(next_bar.get("open")) if next_bar else None
    if prev_close is None or next_open is None or prev_close <= 0 or next_open <= 0:
        return {"gap_signed_pct": None, "gap_directional_pct": None, "abs_gap_pct": None,
                "gap_status": "UNKNOWN", "gap_reason": "entry_close_or_next_open_missing"}
    open_dt = datetime.combine(datetime.strptime(next_bar["_date"], "%Y-%m-%d").date(),
                               time(9, 30), tzinfo=ET)
    if row["_exit_dt"] < open_dt:
        return {"gap_signed_pct": None, "gap_directional_pct": None, "abs_gap_pct": None,
                "gap_status": "UNKNOWN", "gap_reason": "actual_exit_before_first_next_open"}
    # Both endpoints are from this same daily series; any common adjustment
    # factor cancels in open/prev_close.  No raw execution price enters this ratio.
    signed = (next_open / prev_close - 1.0) * 100.0
    sign = 1.0 if row.get("direction") == "LONG" else -1.0
    return {"gap_signed_pct": signed, "gap_directional_pct": sign * signed,
            "abs_gap_pct": abs(signed), "gap_status": "KNOWN", "gap_reason": None,
            "gap_prev_close_date": row["entry_date_et"], "gap_open_date": next_bar["_date"]}


def _gap_bucket(row: dict[str, Any]) -> str:
    value = row.get("abs_gap_pct")
    if value is None:
        return "UNKNOWN"
    if value == 0:
        return "0"
    if value <= 1:
        return "(0,1]"
    if value <= 3:
        return "(1,3]"
    if value <= 5:
        return "(3,5]"
    return ">5"


def _entry_close_bucket(row: dict[str, Any]) -> str:
    context = row.get("_decision_context") or {}
    if not context.get("usable"):
        return "UNKNOWN"
    minutes = (context["decision_ts"] - row["_entry_dt"]).total_seconds() / 60.0
    if minutes <= 30:
        return "<=30m"
    if minutes <= 120:
        return "(30,120]m"
    return ">120m"


def _public_row(row: dict[str, Any]) -> dict[str, Any]:
    private = {k for k in row if k.startswith("_") or k == "metadata"}
    return {k: v for k, v in row.items() if k not in private}


def _eod_aggregate(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    eligible = [r for r in rows if r.get("would_hold_overnight") is True]
    priced = [r for r in eligible if r.get("eod_price_status") == "KNOWN"]
    evaluated = []
    for row in priced:
        if row.get("pnl_net") is None:
            continue
        try:
            cf = compute_eod_counterfactual(row, row["eod_price"], row["eod_price_date"])
        except (TypeError, ValueError, KeyError):
            continue
        evaluated.append(dict(row, **cf))
    delta_rows = [dict(r, pnl_net=r["delta_net_usd"]) for r in evaluated
                  if r.get("delta_net_usd") is not None]
    delta_net = _sum(r.get("delta_net_usd") for r in evaluated)
    notional = sum(float(r["notional"]) for r in evaluated
                   if r.get("notional") is not None and r["notional"] > 0)
    return {
        "eligible_would_hold_true_n": len(eligible),
        "eod_price_known_n": len(priced),
        "eod_price_unknown_n": len(eligible) - len(priced),
        "original_net_unknown_n": sum(r.get("pnl_net") is None for r in priced),
        "paired_evaluable_n": len(evaluated),
        "original_net_sum": _sum(r.get("original_net_usd") for r in evaluated),
        "eod_net_sum": _sum(r.get("eod_net_usd") for r in evaluated),
        "delta_net_sum": delta_net,
        "mean_delta_net_per_trade": delta_net / len(evaluated) if delta_net is not None and evaluated else None,
        "delta_net_bps": delta_net / notional * 10000.0 if delta_net is not None and notional > 0 else None,
        "day_cluster_delta": _cluster(delta_rows),
        "blocked_original_winner_n": sum((r.get("original_net_usd") or 0) > 0 for r in evaluated),
        "eod_better_n": sum((r.get("delta_net_usd") or 0) > 0 for r in evaluated),
        "eod_worse_n": sum((r.get("delta_net_usd") or 0) < 0 for r in evaluated),
        "coverage_denominator": "would_hold_overnight=True only",
        "details": [_public_row(r) for r in evaluated],
    }


def run(db_path: Path = DB, days: int = 120, event_dir: Path = EVENT_DIR,
        kline_path: Path = KLINE, replay_dir: Path = REPLAY_DIR,
        snapshot_dir: Path = SNAPSHOT_DIR) -> dict[str, Any]:
    if days < 0:
        raise ValueError("days must be non-negative")
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        max_date = conn.execute("SELECT MAX(trade_date) FROM trade_records").fetchone()[0]
        start_date = conn.execute("SELECT date(?, ?)", (max_date, f"-{int(days)} days")).fetchone()[0]
        base = """
            source_type='PLAYBOOK_SIM' AND trade_date>=?
            AND exit_price>0 AND exit_time IS NOT NULL AND exit_time<>''
            AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')=''
        """
        raw = conn.execute(f"""
            SELECT id,trade_date,symbol,direction,entry_time,exit_time,entry_price,exit_price,
                   quantity,realized_pnl,pnl_net,fees_est,exit_reason,decision_id,metadata_json
            FROM trade_records WHERE {base} ORDER BY trade_date,id
        """, (start_date,)).fetchall()
        closed_clean_n = len(raw)
        excluded_n = conn.execute("""
            SELECT COUNT(*) FROM trade_records
            WHERE source_type='PLAYBOOK_SIM' AND trade_date>=?
              AND exit_price>0 AND exit_time IS NOT NULL AND exit_time<>''
              AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')<>''
        """, (start_date,)).fetchone()[0]
    finally:
        conn.close()

    rows: list[dict[str, Any]] = []
    same_day: list[dict[str, Any]] = []
    timing_unknown: list[dict[str, Any]] = []
    invalid_chronology: list[dict[str, Any]] = []
    for item in raw:
        row = dict(item)
        try:
            metadata = json.loads(row.get("metadata_json") or "{}")
        except (TypeError, ValueError):
            metadata = {}
        row["metadata"] = metadata if isinstance(metadata, dict) else {}
        entry_dt = _aware_ts(row.get("entry_time"))
        exit_dt = _aware_ts(row.get("exit_time"))
        row["_entry_dt"], row["_exit_dt"] = entry_dt, exit_dt
        if entry_dt is None or exit_dt is None:
            timing_unknown.append(row)
            continue
        row["entry_date_et"] = entry_dt.astimezone(ET).date().isoformat()
        row["exit_date_et"] = exit_dt.astimezone(ET).date().isoformat()
        if exit_dt <= entry_dt:
            invalid_chronology.append(row)
            continue
        if row["entry_date_et"] == row["exit_date_et"]:
            same_day.append(row)
            continue
        entry = _float(row.get("entry_price"))
        qty = _float(row.get("quantity"))
        row["notional"] = entry * qty if entry is not None and qty is not None and entry > 0 and qty > 0 else None
        row["decision_id"] = row.get("decision_id") or row["metadata"].get("decision_id")
        rows.append(row)

    daily = _load_daily(Path(kline_path), {r["symbol"] for r in rows})
    pairs = _load_jsonl(Path(event_dir) / "pairs.jsonl")
    settlements = _load_jsonl(Path(event_dir) / "settlements.jsonl")
    snapshots = _load_jsonl(Path(snapshot_dir) / "snapshots.jsonl")
    for row in rows:
        row["_decision_context"] = _decision_context(row, daily)
        row["_eod_snapshot"] = _snapshot_for_row(row, snapshots)
        row.update(_first_night_gap(row, daily))
        recorded_gap = _float((row["metadata"].get("exit_gap") or {}).get("gap_pct"))
        row["recorded_exit_gap_pct"] = recorded_gap
        row.update(_event_for_row(row, pairs, settlements, snapshots))
        hold = would_hold_overnight(row)
        row["would_hold_overnight"] = hold["value"]
        row["would_hold_reason"] = hold["reason"]
        price = eod_price(row, daily, Path(replay_dir))
        row["eod_price_status"] = price["status"]
        row["eod_price"] = price["price"]
        row["eod_price_source"] = price["source"]
        row["eod_price_date"] = price["date"]
        row["eod_price_unknown_reason"] = price["reason"]
        row["eod_price_basis"] = price.get("basis")
        context = row["_decision_context"]
        row["decision_ts_et"] = (context["decision_ts"].astimezone(ET).isoformat()
                                 if context.get("decision_ts") else None)
        row["decision_date_et"] = context.get("decision_date")

    by_exit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_direction: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_gap: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_entry_close: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_exit[str(row.get("exit_reason") or "<NULL>")].append(row)
        by_direction[str(row.get("direction") or "UNKNOWN")].append(row)
        by_gap[_gap_bucket(row)].append(row)
        by_event[str(row["event_marker"])].append(row)
        by_entry_close[_entry_close_bucket(row)].append(row)

    event_known = sum(r["event_marker"] != "UNKNOWN" for r in rows)
    hold_known = sum(r["would_hold_overnight"] in (True, False) for r in rows)
    pool_days = len({r["trade_date"] for r in rows if r.get("trade_date")})
    event_fraction = event_known / len(rows) if rows else 0.0
    hold_fraction = hold_known / len(rows) if rows else 0.0
    reasons = []
    if event_fraction < MIN_COVERAGE:
        reasons.append("event_coverage_below_95pct")
    if hold_fraction < MIN_COVERAGE:
        reasons.append("would_hold_overnight_coverage_below_95pct")
    if len(rows) < MIN_POOL_N:
        reasons.append("overnight_pool_n_below_120")
    if pool_days < MIN_POOL_ET_DAYS:
        reasons.append("overnight_pool_et_days_below_40")
    verdict = "MEASURABLE" if not reasons else "INSUFFICIENT"
    eod = _eod_aggregate(rows)
    overall = bucket_stats(rows)
    all_closed = list(rows) + same_day + timing_unknown + invalid_chronology
    label_audit = {
        "label_total_closed_clean_n": sum(r.get("exit_reason") == "OVERNIGHT_GAP_STOP" for r in all_closed),
        "confirmed_overnight_n": sum(r.get("exit_reason") == "OVERNIGHT_GAP_STOP" for r in rows),
        "same_day_name_mismatch_n": sum(r.get("exit_reason") == "OVERNIGHT_GAP_STOP" for r in same_day),
        "timing_unknown_n": sum(r.get("exit_reason") == "OVERNIGHT_GAP_STOP" for r in timing_unknown),
        "invalid_chronology_n": sum(r.get("exit_reason") == "OVERNIGHT_GAP_STOP" for r in invalid_chronology),
        "definition": "only entry/exit timezone-aware ET dates differing count as confirmed overnight",
    }
    report = {
        "schema": "overnight_event_eligibility_report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "one_off_offline_read_only",
        "window": {"start": start_date, "end": max_date, "days": days,
                   "closed_clean_n": closed_clean_n, "excluded_n": excluded_n},
        "population": {
            "overnight_n": len(rows), "overnight_et_days": pool_days,
            "same_day_n": len(same_day), "same_day_not_in_pool": True,
            "timing_unknown_n": len(timing_unknown), "invalid_chronology_n": len(invalid_chronology),
            "trade_date_entry_et_mismatch_n": sum(r.get("trade_date") != r.get("entry_date_et") for r in rows),
        },
        "overnight_gap_stop_label_audit": label_audit,
        "overall": overall,
        "buckets": {
            "by_exit_reason": {k: bucket_stats(v) for k, v in sorted(by_exit.items())},
            "by_overnight_gap_stop": {
                "OVERNIGHT_GAP_STOP": bucket_stats([r for r in rows if r.get("exit_reason") == "OVERNIGHT_GAP_STOP"]),
                "OTHER": bucket_stats([r for r in rows if r.get("exit_reason") != "OVERNIGHT_GAP_STOP"]),
            },
            "by_direction": {k: bucket_stats(v) for k, v in sorted(by_direction.items())},
            "by_abs_gap_pct": {k: bucket_stats(by_gap[k]) for k in
                               ("0", "(0,1]", "(1,3]", "(3,5]", ">5", "UNKNOWN") if k in by_gap},
            "by_event_marker": {k: bucket_stats(v) for k, v in sorted(by_event.items())},
            "by_entry_to_eod_decision": {k: bucket_stats(v) for k, v in sorted(by_entry_close.items())},
        },
        "gap_distributions": {
            "first_night_daily": {
                "known_n": sum(r["gap_status"] == "KNOWN" for r in rows),
                "unknown_n": sum(r["gap_status"] != "KNOWN" for r in rows),
                "signed_pct": _distribution(r.get("gap_signed_pct") for r in rows),
                "directional_pct": _distribution(r.get("gap_directional_pct") for r in rows),
                "absolute_pct": _distribution(r.get("abs_gap_pct") for r in rows),
                "basis": "entry-ET-date daily close to first later daily open; actual exit must be after that open",
            },
            "recorded_exit_gap_metadata": {
                "known_n": sum(r.get("recorded_exit_gap_pct") is not None for r in rows),
                "signed_pct": _distribution(r.get("recorded_exit_gap_pct") for r in rows),
                "absolute_pct": _distribution(abs(r["recorded_exit_gap_pct"]) for r in rows
                                               if r.get("recorded_exit_gap_pct") is not None),
                "basis": "metadata.exit_gap.gap_pct; separate caliber, never used to fill daily gaps",
            },
        },
        "event_coverage": {
            "known_n": event_known, "unknown_n": len(rows) - event_known,
            "coverage_pct": _pct(event_known, len(rows)),
            "coverage_fraction": event_fraction if rows else None,
            "link_method_counts": dict(Counter(r["event_link"] or "UNLINKED" for r in rows)),
            "unknown_reason_counts": dict(Counter(r.get("event_unknown_reason") or "NONE" for r in rows)),
            "settlement_linked_n": sum(r["settlement_linked"] for r in rows),
            "pairs_loaded_n": len(pairs), "settlements_loaded_n": len(settlements),
            "snapshots_loaded_n": len(snapshots),
            "snapshot_linked_n": sum(r.get("_eod_snapshot") is not None for r in rows),
            "rule": "linked pre-decision EOD snapshot (including NO_CHANGE) is preferred; historical pair verdict_ts_utc must be <= first usable 15:52 ET EOD decision; absence/late/ambiguous=UNKNOWN, never NO_EVENT",
        },
        "would_hold_overnight": {
            "known_n": hold_known, "true_n": sum(r["would_hold_overnight"] is True for r in rows),
            "false_n": sum(r["would_hold_overnight"] is False for r in rows),
            "unknown_n": len(rows) - hold_known,
            "determinable_rate_pct": _pct(hold_known, len(rows)),
            "coverage_fraction": hold_fraction if rows else None,
            "reason_counts": dict(Counter(r["would_hold_reason"] for r in rows)),
            "snapshot_reproducible_n": sum(
                r.get("_eod_snapshot") is not None
                and r["_eod_snapshot"].get("decision_reproducible") is True for r in rows),
            "gap": "Historical rows without a snapshot still lack point-in-time state. New snapshots persist quote, config, reentry and patient inputs; only decision_reproducible=true with a boolean value is determinable.",
        },
        "eod_no_overnight": eod,
        "verdict": {
            "status": verdict,
            "reasons": reasons,
            "economic_conclusion": None,
            "gates": {"pool_n": len(rows), "pool_n_required": MIN_POOL_N,
                      "pool_et_days": pool_days, "pool_et_days_required": MIN_POOL_ET_DAYS,
                      "event_coverage_required": MIN_COVERAGE,
                      "would_hold_coverage_required": MIN_COVERAGE},
            "actual_mde80_bps": overall["mde80_bps"],
            "rule": "RFC-240 §6: either coverage <95% or n<120 or ET days<40 => INSUFFICIENT; no economic conclusion",
        },
        "trades": [_public_row(r) for r in rows],
        "limitations": [
            "Read-only analysis plus RFC-240 record-only snapshots; no scheduler-installed assumption, order, trade-DB write or production authorization.",
            "pnl_net is the sole net-PnL field; realized_pnl is not substituted for missing net values.",
            "Naive/invalid trade timestamps are not assigned a timezone and stay outside the confirmed overnight pool.",
            "would_hold_overnight is UNKNOWN unless a compatible pre-decision snapshot has decision_reproducible=true; current production rules are not applied retroactively.",
            "EOD economics use exact historical daily/replay close and modeled two-leg fees, including per-order minimum commission; no current or latest-price fallback.",
            "Settlements are outcome linkage diagnostics only and cannot establish pre-decision event availability.",
        ],
    }
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--db", type=Path, default=DB)
    parser.add_argument("--event-dir", type=Path, default=EVENT_DIR)
    parser.add_argument("--snapshot-dir", type=Path, default=SNAPSHOT_DIR)
    parser.add_argument("--kline", type=Path, default=KLINE)
    parser.add_argument("--replay-dir", type=Path, default=REPLAY_DIR)
    args = parser.parse_args(argv)
    report = run(args.db, args.days, args.event_dir, args.kline, args.replay_dir,
                 snapshot_dir=args.snapshot_dir)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False, default=str)
    args.out.write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"out": str(args.out), "verdict": report["verdict"],
                      "population": report["population"],
                      "event_coverage": report["event_coverage"],
                      "would_hold_overnight": report["would_hold_overnight"]},
                     ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
