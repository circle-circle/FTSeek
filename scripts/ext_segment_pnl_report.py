#!/usr/bin/env python3
"""EXT 盘前/RTH/隔夜分段损益只读报告（DEB-20270102 §三.1）。

人群为 decision_id 以 EXT 开头的 PLAYBOOK_SIM 已平仓、exclusion_reason 为空；
--days 以库内最大 trade_date 向前取自然日，盘前/盘后按入场 ET 时刻分列。

价格账：真实入场/出场价作为端点，09:30/16:00 只使用与成交同基准的原始 1m
收盘（data/replay_bars 逐日文件；data/replay_bars_1m 仅接受显式 autype=NONE）。
仓内既有 replay_bars_1m 数组是 QFQ，明确拒绝；缺价绝不补 0 或用复权日 K。
边界取同 ET 日距目标时刻最近且不超过 5 分钟的 bar close，同距取较早者。

费用账并列：
* entry_allocated：fees_est 全计入该笔第一个实际存续段，可加总、与整笔净额对账；
* independent_segment：每段都独立扣同一笔 fees_est（保留最低佣金量级），是
  保守的单段独立往返代理，不可跨段相加，也不是重新估计券商费用。
滑点已含在真实进出场端点，但无法分配到中间段，故不另造分段滑点。

用法：PYTHONPATH=. venv/bin/python scripts/ext_segment_pnl_report.py \
          --days 90 --out /tmp/ext_segment_pnl_20270102.json
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
SEGMENT_NAMES = ("premarket_to_open", "rth", "overnight_and_after")
RAW_AUTYPES = {"NONE", "RAW", "UNADJUSTED", "NO_ADJUSTMENT"}
ADJUSTED_AUTYPES = {"QFQ", "HFQ", "FORWARD", "BACKWARD", "ADJUSTED"}
MAX_BOUNDARY_GAP_SECONDS = 5 * 60
MIN_EDGE_N = 30
MIN_EDGE_COVERAGE = 0.95
Z80 = 1.2816
ZPOWER = 0.8416


def _num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _trade_dt(value: Any) -> datetime | None:
    """成交时间必须自带时区；naive 时间不得猜测成 ET。"""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt.astimezone(ET)


def _bar_dt(value: Any) -> datetime | None:
    """逐日原始缓存的 naive time_key 按既有契约是 ET；带偏移则换算 ET。"""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=ET)
    return dt.astimezone(ET)


def _autype(payload: dict[str, Any]) -> str:
    for key in ("autype", "price_basis", "adjustment", "adjustment_type"):
        value = payload.get(key)
        if value is not None:
            return str(value).strip().upper().replace("AUTYPE.", "")
    return ""


def _parse_bars(payload: Any, *, legacy_raw: bool) -> list[dict[str, Any]]:
    """解析 1m close；复权或口径不明 fail-close，不返回可用价格。"""
    basis = ""
    if isinstance(payload, dict):
        basis = _autype(payload)
        if basis in ADJUSTED_AUTYPES:
            raise ValueError(f"adjusted_price_rejected:{basis}")
        if basis not in RAW_AUTYPES:
            raise ValueError("unknown_price_basis_rejected")
        payload = payload.get("bars")
    elif not legacy_raw:
        # scripts/fetch_minute_bars*.py 明确以 AuType.QFQ 写该数组格式。
        raise ValueError("adjusted_price_rejected:QFQ")
    if not isinstance(payload, list):
        raise ValueError("invalid_bar_payload")
    bars: list[dict[str, Any]] = []
    for item in payload:
        try:
            if isinstance(item, dict):
                item_basis = str(item.get("autype") or "").upper().replace("AUTYPE.", "")
                if item_basis in ADJUSTED_AUTYPES:
                    raise ValueError(f"adjusted_price_rejected:{item_basis}")
                ts = item.get("time") or item.get("time_key") or item.get("timestamp")
                close = item.get("close")
            else:
                ts, close = item[0], item[4]
            dt = _bar_dt(ts)
            price = _num(close)
            if dt is None or price is None or price <= 0:
                continue
            bars.append({"dt": dt, "close": price, "time": dt.isoformat()})
        except ValueError:
            raise
        except (TypeError, IndexError, KeyError):
            continue
    return sorted(bars, key=lambda row: row["dt"])


class RawBarLoader:
    """只加载原始逐日 1m；全史缓存须显式证明 NONE，旧 QFQ 数组不解析为价格。"""

    def __init__(self, data_dir: Path):
        self.replay_dir = data_dir / "replay_bars"
        self.full_dir = data_dir / "replay_bars_1m"
        self._cache: dict[tuple[str, str], tuple[list[dict[str, Any]], str | None, str | None]] = {}

    @staticmethod
    def _symbol_stem(symbol: str) -> str:
        text = str(symbol or "")
        if not text or "/" in text or "\\" in text or ".." in text:
            raise ValueError("invalid_symbol")
        return text.replace(".", "_")

    def load(self, symbol: str, day: str) -> tuple[list[dict[str, Any]], str | None, str | None]:
        key = (symbol, day)
        if key in self._cache:
            return self._cache[key]
        stem = self._symbol_stem(symbol)
        reasons: list[str] = []
        path = self.replay_dir / f"{stem}_{day}.json"
        if path.is_file():
            try:
                # 逐日数组由 exit_replay_backtest.fetch_bars 以 AuType.NONE 写入。
                bars = [b for b in _parse_bars(json.loads(path.read_text(encoding="utf-8")),
                                               legacy_raw=True)
                        if b["dt"].date().isoformat() == day]
                if bars:
                    result = (bars, f"replay_bars:{path.name}:AuType.NONE", None)
                    self._cache[key] = result
                    return result
                reasons.append(f"no_bars_for_day:{path.name}")
            except (OSError, ValueError, TypeError) as exc:
                reasons.append(f"{path.name}:{exc}")
        full = self.full_dir / f"{stem}.json"
        if full.is_file():
            try:
                # 避免为已知的数 MB QFQ 全史数组做无效 JSON 解析。
                with full.open("r", encoding="utf-8") as stream:
                    first = ""
                    while True:
                        char = stream.read(1)
                        if not char or not char.isspace():
                            first = char
                            break
                if first != "{":
                    raise ValueError("adjusted_price_rejected:QFQ")
                bars = [b for b in _parse_bars(json.loads(full.read_text(encoding="utf-8")),
                                               legacy_raw=False)
                        if b["dt"].date().isoformat() == day]
                if bars:
                    result = (bars, f"replay_bars_1m:{full.name}:AuType.NONE", None)
                    self._cache[key] = result
                    return result
                reasons.append(f"no_bars_for_day:{full.name}")
            except (OSError, ValueError, TypeError) as exc:
                reasons.append(f"{full.name}:{exc}")
        if not reasons:
            reasons.append("raw_1m_file_missing")
        result = ([], None, ";".join(reasons))
        self._cache[key] = result
        return result


def _nearest_close(bars: list[dict[str, Any]], boundary: datetime) -> tuple[dict[str, Any] | None, str | None]:
    same_day = [b for b in bars if b["dt"].date() == boundary.date()]
    if not same_day:
        return None, "raw_1m_boundary_missing"
    bar = min(same_day, key=lambda b: (abs((b["dt"] - boundary).total_seconds()), b["dt"]))
    gap = abs((bar["dt"] - boundary).total_seconds())
    if gap > MAX_BOUNDARY_GAP_SECONDS:
        return None, f"raw_1m_boundary_gap_gt_5m:{int(gap)}s"
    return bar, None


def _cluster(values: list[float]) -> dict[str, Any]:
    out: dict[str, Any] = {"days": len(values), "daily_mean": None, "daily_t": None,
                           "mde80": None, "ci80": None}
    if values:
        out["daily_mean"] = statistics.fmean(values)
    if len(values) >= 2:
        se = statistics.stdev(values) / math.sqrt(len(values))
        mean = out["daily_mean"]
        out.update(daily_t=mean / se if se else None,
                   mde80=(Z80 + ZPOWER) * se if se else None,
                   ci80=[mean - Z80 * se, mean + Z80 * se])
    return out


def _money_stats(rows: list[dict[str, Any]], value_key: str) -> dict[str, Any]:
    known = [r for r in rows if _num(r.get(value_key)) is not None]
    bps_rows = [r for r in known if (_num(r.get("notional")) or 0) > 0]
    total = math.fsum(float(r[value_key]) for r in known) if known else None
    notional = math.fsum(float(r["notional"]) for r in bps_rows) if bps_rows else 0.0
    by_day_bps: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    by_day_usd: dict[str, float] = defaultdict(float)
    for row in known:
        by_day_usd[str(row["trade_date"])] += float(row[value_key])
    for row in bps_rows:
        day = by_day_bps[str(row["trade_date"])]
        day[0] += float(row[value_key])
        day[1] += float(row["notional"])
    daily_bps = [value / denom * 10000.0 for value, denom in by_day_bps.values() if denom > 0]
    cb, cu = _cluster(daily_bps), _cluster(list(by_day_usd.values()))
    return {
        "measurable_n": len(known), "bps_measurable_n": len(bps_rows),
        "usd": total, "notional_usd": notional if bps_rows else None,
        "bps": total / notional * 10000.0 if total is not None and notional else None,
        "days": cb["days"], "daily_mean_bps": cb["daily_mean"],
        "daily_t_bps": cb["daily_t"], "mde80_bps": cb["mde80"], "ci80_bps": cb["ci80"],
        "daily_t_usd": cu["daily_t"], "mde80_usd": cu["mde80"],
    }


def _segment_stats(rows: list[dict[str, Any]], *, include_direction: bool = True) -> dict[str, Any]:
    eligible = [r for r in rows if r["status"] != "NOT_APPLICABLE"]
    price_known = [r for r in eligible if r["status"] == "OK"]
    gross = _money_stats(price_known, "gross_usd")
    out: dict[str, Any] = {
        "n": len(eligible), "price_measurable_n": len(price_known),
        "unknown_n": len(eligible) - len(price_known),
        "gross_usd": gross["usd"], "gross_bps": gross["bps"],
        "conventions": {},
    }
    for name in ("entry_allocated", "independent_segment"):
        stats = _money_stats(price_known, f"net_{name}")
        stats["coverage_pct"] = (100.0 * stats["bps_measurable_n"] / len(eligible)
                                 if eligible else None)
        stats["underpowered_measurable_n_lt_30"] = stats["bps_measurable_n"] < MIN_EDGE_N
        out["conventions"][name] = stats
    independent = out["conventions"]["independent_segment"]
    out["measurable_n"] = independent["bps_measurable_n"]
    out["coverage_pct"] = independent["coverage_pct"]
    if any(r["segment"] == "overnight_and_after" for r in eligible):
        out["nights"] = {
            "eligible_total": sum(int(r.get("nights") or 0) for r in eligible),
            "measurable_total": sum(int(r.get("nights") or 0) for r in price_known),
            "multi_night_trade_n": sum(int(r.get("nights") or 0) > 1 for r in eligible),
            "basis": "ET自然日差；同一ET日16:00后持有记0夜",
        }
    if include_direction:
        out["by_direction"] = {
            direction: _segment_stats([r for r in eligible if r["direction"] == direction],
                                      include_direction=False)
            for direction in ("LONG", "SHORT")
        }
    return out


def _empty_segments() -> dict[str, dict[str, Any]]:
    return {name: {"segment": name, "status": "NOT_APPLICABLE"} for name in SEGMENT_NAMES}


def segment_trade(trade: dict[str, Any], loader: RawBarLoader) -> dict[str, Any]:
    entry_dt, exit_dt = _trade_dt(trade.get("entry_time")), _trade_dt(trade.get("exit_time"))
    entry, exit_ = _num(trade.get("entry_price")), _num(trade.get("exit_price"))
    qty, fees = _num(trade.get("quantity")), _num(trade.get("fees_est"))
    direction = str(trade.get("direction") or "").upper()
    sign = 1 if direction == "LONG" else (-1 if direction == "SHORT" else 0)
    notional = entry * qty if entry is not None and qty is not None and entry > 0 and qty > 0 else None
    session = "unknown"
    segments = _empty_segments()
    mark_cache: dict[str, tuple[dict[str, Any] | None, str | None, str | None]] = {}

    def mark(day: str, hour: int, minute: int) -> tuple[dict[str, Any] | None, str | None, str | None]:
        key = f"{day}T{hour:02d}:{minute:02d}"
        if key not in mark_cache:
            bars, basis, load_error = loader.load(str(trade.get("symbol") or ""), day)
            boundary = datetime.combine(datetime.fromisoformat(day).date(), time(hour, minute), ET)
            bar, error = _nearest_close(bars, boundary)
            if bar is None:
                error = ";".join(str(part) for part in (load_error, error) if part)
            mark_cache[key] = (bar, basis, error)
        return mark_cache[key]

    specs: list[tuple[str, datetime, datetime, str, str]] = []
    if entry_dt is not None and exit_dt is not None and exit_dt > entry_dt:
        minute_of_day = entry_dt.hour * 60 + entry_dt.minute + entry_dt.second / 60.0
        session = "premarket" if minute_of_day < 570 else ("rth" if minute_of_day < 960 else "afterhours")
        day = entry_dt.date().isoformat()
        open_dt = datetime.combine(entry_dt.date(), time(9, 30), ET)
        close_dt = datetime.combine(entry_dt.date(), time(16, 0), ET)
        if entry_dt < open_dt:
            end = min(exit_dt, open_dt)
            specs.append(("premarket_to_open", entry_dt, end, "entry",
                          "exit" if exit_dt <= open_dt else "open"))
        rth_start, rth_end = max(entry_dt, open_dt), min(exit_dt, close_dt)
        if entry_dt < close_dt and exit_dt > open_dt and rth_start < rth_end:
            specs.append(("rth", rth_start, rth_end,
                          "open" if entry_dt < open_dt else "entry",
                          "close" if exit_dt > close_dt else "exit"))
        overnight_start = max(entry_dt, close_dt)
        if exit_dt > overnight_start:
            specs.append(("overnight_and_after", overnight_start, exit_dt,
                          "close" if entry_dt < close_dt else "entry", "exit"))
        for index, (name, start_dt, end_dt, start_kind, end_kind) in enumerate(specs):
            prices: dict[str, float | None] = {}
            sources: dict[str, str] = {}
            errors: list[str] = []
            for kind, dt, label in ((start_kind, start_dt, "start"), (end_kind, end_dt, "end")):
                if kind == "entry":
                    prices[label], sources[label] = entry, "actual_entry_fill"
                elif kind == "exit":
                    prices[label], sources[label] = exit_, "actual_exit_fill"
                else:
                    bar, basis, error = mark(day, 9, 30) if kind == "open" else mark(day, 16, 0)
                    prices[label] = bar["close"] if bar else None
                    sources[label] = (f"{basis}:{bar['time']}" if bar and basis else "UNKNOWN")
                    if error:
                        errors.append(f"{kind}:{error}")
            start_price, end_price = prices["start"], prices["end"]
            gross = None
            if start_price is not None and end_price is not None and qty is not None and qty > 0 and sign:
                gross = sign * (end_price - start_price) * qty
            if entry is None or exit_ is None or qty is None or qty <= 0 or not sign:
                errors.append("invalid_fill_or_quantity")
            status = "OK" if gross is not None and notional is not None and not errors else "UNKNOWN"
            fee_entry = (fees if index == 0 else (0.0 if fees is not None else None))
            fee_independent = fees
            segments[name] = {
                "segment": name, "status": status,
                "unknown_reason": ";".join(errors) if errors else None,
                "start_time_et": start_dt.isoformat(), "end_time_et": end_dt.isoformat(),
                "start_price": start_price, "end_price": end_price,
                "start_source": sources["start"], "end_source": sources["end"],
                "trade_date": trade.get("trade_date"), "symbol": trade.get("symbol"),
                "direction": direction, "notional": notional, "gross_usd": gross,
                "fees_entry_allocated": fee_entry, "fees_independent_segment": fee_independent,
                "net_entry_allocated": gross - fee_entry if gross is not None and fee_entry is not None else None,
                "net_independent_segment": (gross - fee_independent
                                             if gross is not None and fee_independent is not None else None),
                "nights": ((exit_dt.date() - entry_dt.date()).days
                           if name == "overnight_and_after" else 0),
            }
    else:
        for name in SEGMENT_NAMES:
            segments[name].update(status="UNKNOWN", unknown_reason="invalid_or_missing_ET_timestamp",
                                  trade_date=trade.get("trade_date"), symbol=trade.get("symbol"),
                                  direction=direction, notional=notional, gross_usd=None,
                                  net_entry_allocated=None, net_independent_segment=None, nights=0)
    ordered = [segments[name] for name in SEGMENT_NAMES]
    complete = bool(specs) and all(segments[name]["status"] == "OK" for name, *_ in specs)
    decomposed_gross = (math.fsum(segments[name]["gross_usd"] for name, *_ in specs)
                        if complete else None)
    ledger_gross = _num(trade.get("realized_pnl"))
    ledger_net = _num(trade.get("pnl_net"))
    if ledger_net is None and ledger_gross is not None and fees is not None:
        ledger_net = ledger_gross - fees
    expected_gross = sign * (exit_ - entry) * qty if sign and entry is not None and exit_ is not None and qty else None
    net_sum = None
    if complete and all(segments[name]["net_entry_allocated"] is not None for name, *_ in specs):
        net_sum = math.fsum(segments[name]["net_entry_allocated"] for name, *_ in specs)
    return {
        "id": trade.get("id"), "decision_id": trade.get("decision_id"),
        "trade_date": trade.get("trade_date"), "symbol": trade.get("symbol"),
        "direction": direction, "entry_session": session,
        "entry_time_et": entry_dt.isoformat() if entry_dt else None,
        "exit_time_et": exit_dt.isoformat() if exit_dt else None,
        "entry_price": entry, "exit_price": exit_, "quantity": qty,
        "notional": notional, "fees_est": fees, "ledger_gross_usd": ledger_gross,
        "ledger_net_usd": ledger_net, "decomposition_complete": complete,
        "decomposed_gross_usd": decomposed_gross,
        "gross_reconciliation_delta": (decomposed_gross - ledger_gross
                                        if decomposed_gross is not None and ledger_gross is not None else None),
        "endpoint_gross_delta": (decomposed_gross - expected_gross
                                  if decomposed_gross is not None and expected_gross is not None else None),
        "entry_allocated_net_sum": net_sum,
        "net_reconciliation_delta": net_sum - ledger_net if net_sum is not None and ledger_net is not None else None,
        "segments": segments,
        "_ordered_segments": ordered,
    }


def _whole_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    mapped = []
    for row in rows:
        mapped.append({"trade_date": row["trade_date"], "notional": row["notional"],
                       "gross_usd": row["ledger_gross_usd"], "net": row["ledger_net_usd"]})
    known_gross = [r for r in mapped if r["gross_usd"] is not None]
    known_net = [r for r in mapped if r["net"] is not None]
    return {"n": len(rows), "gross": _money_stats(known_gross, "gross_usd"),
            "net": _money_stats(known_net, "net"),
            "fees_est_usd": (math.fsum(float(r["fees_est"]) for r in rows
                                        if _num(r.get("fees_est")) is not None)
                             if any(_num(r.get("fees_est")) is not None for r in rows) else None)}


def _edge_verdict(premarket_segment: dict[str, Any]) -> dict[str, Any]:
    independent = premarket_segment["conventions"]["independent_segment"]
    allocated = premarket_segment["conventions"]["entry_allocated"]
    reasons: list[str] = []
    if independent["measurable_n"] < MIN_EDGE_N:
        reasons.append(f"measurable_n<{MIN_EDGE_N}")
    coverage = premarket_segment.get("coverage_pct")
    if coverage is None or coverage < 100.0 * MIN_EDGE_COVERAGE:
        reasons.append(f"coverage<{100.0 * MIN_EDGE_COVERAGE:.0f}%")
    if independent["days"] < 2:
        reasons.append("cluster_days<2")
    if reasons:
        verdict, positive = "INSUFFICIENT", None
    elif independent["usd"] is None:
        verdict, positive, = "INSUFFICIENT", None
        reasons.append("net_unknown")
    elif independent["usd"] <= 0:
        verdict, positive = "NOT_POSITIVE", False
    elif (allocated["usd"] or 0) <= 0:
        verdict, positive = "MIXED_FEE_CONVENTIONS", None
    elif independent["ci80_bps"] and independent["ci80_bps"][0] > 0:
        verdict, positive = "POSITIVE_80CI", True
    else:
        verdict, positive = "POSITIVE_POINT_ESTIMATE_NOT_CONFIRMED", True
    return {
        "question": "盘前入场→当日09:30 ET 是否在独立往返费用口径下为正",
        "verdict": verdict, "independently_positive": positive, "reasons": reasons,
        "gates": {"measurable_n_min": MIN_EDGE_N, "coverage_min_pct": 100.0 * MIN_EDGE_COVERAGE,
                  "cluster_days_min": 2},
        "independent_net_usd": independent["usd"], "independent_net_bps": independent["bps"],
        "entry_allocated_net_usd": allocated["usd"], "entry_allocated_net_bps": allocated["bps"],
        "daily_t_bps": independent["daily_t_bps"], "mde80_bps": independent["mde80_bps"],
        "ci80_bps": independent["ci80_bps"],
        "note": "点估计为正不等于已证实 edge；独立费用口径不可与其他段相加。",
    }


def run(db_path: Path, days: int = 90, data_dir: Path | None = None) -> dict[str, Any]:
    if days <= 0:
        raise ValueError("days must be positive")
    data_dir = Path(data_dir) if data_dir is not None else ROOT / "data"
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        max_date = conn.execute("SELECT MAX(trade_date) FROM trade_records").fetchone()[0]
        start_date = (conn.execute("SELECT date(?, ?)", (max_date, f"-{int(days)} days")).fetchone()[0]
                      if max_date else None)
        if not start_date:
            raw_rows: list[dict[str, Any]] = []
        else:
            raw_rows = [dict(r) for r in conn.execute("""
                SELECT id, trade_date, symbol, direction, decision_id, entry_time, exit_time,
                       entry_price, exit_price, quantity, realized_pnl, pnl_net, fees_est,
                       fees_source, exit_reason
                FROM trade_records
                WHERE source_type='PLAYBOOK_SIM' AND decision_id LIKE 'EXT%'
                  AND trade_date>=? AND exit_time IS NOT NULL AND exit_price>0
                  AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')=''
                ORDER BY trade_date,id
            """, (start_date,))]
    finally:
        conn.close()
    loader = RawBarLoader(data_dir)
    trades = [segment_trade(row, loader) for row in raw_rows]
    all_segment_rows = {name: [] for name in SEGMENT_NAMES}
    for trade in trades:
        for name in SEGMENT_NAMES:
            all_segment_rows[name].append(trade["segments"][name])
    segments = {name: _segment_stats(all_segment_rows[name]) for name in SEGMENT_NAMES}
    by_session: dict[str, Any] = {}
    for session in ("premarket", "afterhours", "rth", "unknown"):
        group = [t for t in trades if t["entry_session"] == session]
        session_segments = {
            name: _segment_stats([t["segments"][name] for t in group]) for name in SEGMENT_NAMES
        }
        by_session[session] = {"whole_trade": _whole_stats(group), "segments": session_segments}
    complete = [t for t in trades if t["decomposition_complete"]]
    reconciliation = {
        "complete_n": len(complete),
        "gross_reconciled_n": sum(t["gross_reconciliation_delta"] is not None
                                    and abs(t["gross_reconciliation_delta"]) <= 0.02 for t in complete),
        "net_reconciled_n": sum(t["net_reconciliation_delta"] is not None
                                  and abs(t["net_reconciliation_delta"]) <= 0.02 for t in complete),
        "max_abs_endpoint_gross_delta": (max(abs(t["endpoint_gross_delta"]) for t in complete
                                              if t["endpoint_gross_delta"] is not None)
                                           if any(t["endpoint_gross_delta"] is not None for t in complete)
                                           else None),
        "tolerance_usd": 0.02,
    }
    for trade in trades:
        trade.pop("_ordered_segments", None)
    return {
        "schema": "ext_segment_pnl_v1",
        "generated_at": datetime.now(ET).isoformat(timespec="seconds"),
        "window": {"start": start_date, "end": max_date, "days": days,
                   "basis": "entry trade_date cohort; closed at report run"},
        "cohort": {"n": len(trades), "premarket_n": sum(t["entry_session"] == "premarket" for t in trades),
                   "afterhours_n": sum(t["entry_session"] == "afterhours" for t in trades),
                   "rth_n": sum(t["entry_session"] == "rth" for t in trades),
                   "unknown_session_n": sum(t["entry_session"] == "unknown" for t in trades)},
        "whole_trade": _whole_stats(trades),
        "segments": segments,
        "by_entry_session": by_session,
        "premarket_edge": _edge_verdict(by_session["premarket"]["segments"]["premarket_to_open"]),
        "reconciliation": reconciliation,
        "methodology": {
            "price_basis": "actual fills + raw AuType.NONE 1m close; adjusted/unknown basis rejected",
            "boundary_rule": "nearest same-ET-day close within +/-5 minutes; tie chooses earlier",
            "segments": ["entry→entry-day 09:30 ET", "09:30→entry-day 16:00 ET",
                         "entry-day 16:00→actual exit, merged across later days"],
            "afterhours_rule": "入场已晚于09:30/16:00时前两段NOT_APPLICABLE；实际入场→出场计入第三段",
            "fee_entry_allocated": "每笔fees_est仅扣第一个存续段；跨段可加总并对账",
            "fee_independent_segment": "每个存续段独立扣同一fees_est（含最低佣金量级）；不可跨段相加",
            "slippage": "真实进出场端点已含成交滑点；中间段无法分解，不另加滑点假设",
            "nights": "exit ET date - entry ET date 的自然日差",
            "coverage": "净bps可判行（边界价、fees_est、正名义额均已知）/该段实际存续行",
        },
        "disclosures": [
            "SIM-only；fees_est为估算而非券商逐笔实收。",
            "独立费用口径是保守单段代理，段间不可加总；入场段费用口径才可加总。",
            "UNKNOWN不补0；replay_bars_1m旧数组为QFQ，禁止乘成交股数。",
            "日聚类按入场trade_date；CI80使用正态分位，小样本只作描述。",
        ],
        "trades": trades,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "ftseek_us.db")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data", help=argparse.SUPPRESS)
    args = parser.parse_args()
    report = run(args.db, days=args.days, data_dir=args.data_dir)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    args.out.write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"out": str(args.out), "cohort": report["cohort"],
                      "premarket_edge": report["premarket_edge"],
                      "reconciliation": report["reconciliation"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
