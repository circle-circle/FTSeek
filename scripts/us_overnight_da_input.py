#!/usr/bin/env python3
"""将 RFC-221 夜盘快照汇总为 DA 影子输入包（record-only）。

本脚本只读 data/shadow/us_overnight/<session_date>.jsonl，不取行情、不调用 LLM、
不写交易 DB、不下单，也不修改生产 DA prompt。输出仅供给后续离线数据质量验收和
经另行批准的 DA 有/无夜盘增强影子对照使用。

关键口径：
- 文件名是 session_date（启动夜盘的 ET 日期）；官方交易日使用行内 trade_date。
- overnight_change_pct = overnight_close / rth_close - 1，单位=百分比百分点。
- first_observed_price 不是交易所官方开盘价；动态榜单中途出现的标的不补零。
- 只有 FINAL 会话且逐 symbol 覆盖率 >=95%、覆盖完整首尾窗，才标记 DA_SHADOW_ELIGIBLE。
- 夜盘→盘前变化只在显式提供盘前价格时计算；当前产物保持 PENDING，不伪造联接。

用法：
  PYTHONPATH=. venv/bin/python scripts/us_overnight_da_input.py --date 2026-12-06 --no-write
  PYTHONPATH=. venv/bin/python scripts/us_overnight_da_input.py --require-final
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "data" / "shadow" / "us_overnight"
DEFAULT_OUT_DIR = ROOT / "data" / "shadow" / "us_overnight_da_input"
ET = ZoneInfo("America/New_York")
MIN_COVERAGE = 0.95
SCHEMA = "us_overnight_da_input_v1"


def _number(value):
    """Return a finite float; missing/non-numeric values never become zero."""
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _positive(value):
    result = _number(value)
    return result if result is not None and result > 0 else None


def _pct(new, old):
    """Percentage-point change (not a fraction); None when the base is invalid."""
    new, old = _positive(new), _positive(old)
    if new is None or old is None:
        return None
    return round((new / old - 1.0) * 100.0, 4)


def overnight_to_premarket_change_pct(overnight_close, premarket_price):
    """Night-close → current-premarket change, in percentage points."""
    return _pct(premarket_price, overnight_close)


def _timestamp(value):
    try:
        result = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if result.tzinfo is None:
        return None
    return result.astimezone(ET)


def load_rows(path: Path):
    """Read valid snapshot rows; malformed rows are counted, never zero-filled."""
    rows = []
    bad_rows = 0
    with path.open(encoding="utf-8", errors="strict") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or not str(row.get("symbol") or ""):
                    raise ValueError("row/symbol missing")
                if _timestamp(row.get("ts")) is None or _positive(row.get("overnight_price")) is None:
                    raise ValueError("ts/overnight_price invalid")
                rows.append(row)
            except (ValueError, TypeError, json.JSONDecodeError):
                bad_rows += 1
    return rows, bad_rows


def _expected_bounds(session_date: str, window_start: str):
    start_hour, start_minute = (int(part) for part in window_start.split(":"))
    start = datetime.fromisoformat(session_date).replace(
        hour=start_hour, minute=start_minute, tzinfo=ET)
    end = (start + timedelta(days=1)).replace(hour=4, minute=0)
    expected_ticks = int((end - start).total_seconds() // 300)
    return start, end - timedelta(minutes=5), expected_ticks


def _round_ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else 0.0


def _symbol_summary(symbol: str, rows, *, expected_start, expected_last,
                    expected_ticks, session_status):
    rows = sorted(rows, key=lambda row: _timestamp(row["ts"]))
    times = [_timestamp(row["ts"]) for row in rows]
    first, latest = rows[0], rows[-1]
    observed_ticks = len({row["ts"] for row in rows})
    coverage = _round_ratio(observed_ticks, expected_ticks)
    covers_start = times[0] <= expected_start + timedelta(minutes=5)
    covers_end = times[-1] >= expected_last
    eligible = (session_status == "FINAL" and coverage >= MIN_COVERAGE
                and covers_start and covers_end)

    close = _positive(latest.get("overnight_price"))
    rth_close = _positive(latest.get("rth_close"))
    highs = [_positive(row.get("overnight_high")) for row in rows]
    lows = [_positive(row.get("overnight_low")) for row in rows]
    high = max((value for value in highs if value is not None), default=None)
    low = min((value for value in lows if value is not None), default=None)
    first_price = _positive(first.get("overnight_price"))

    last_hour_base = None
    target = times[-1] - timedelta(hours=1)
    for row, ts in zip(rows, times):
        if ts <= target:
            last_hour_base = row
        else:
            break

    prices = [_positive(row.get("overnight_price")) for row in rows]
    changes = [new - old for old, new in zip(prices, prices[1:])
               if old is not None and new is not None and new != old]
    up_tick_ratio = (round(sum(change > 0 for change in changes) / len(changes), 6)
                     if changes else None)
    volumes = [_number(row.get("overnight_volume")) for row in rows]
    volume_resets = sum(new < old for old, new in zip(volumes, volumes[1:])
                        if old is not None and new is not None)
    provider_change = _number(latest.get("overnight_change_rate"))
    computed_change = _pct(close, rth_close)
    snapshot_times = [str(row.get("snapshot_update_time") or "") for row in rows]

    return {
        "symbol": symbol,
        "status": "DA_SHADOW_ELIGIBLE" if eligible else "INSUFFICIENT_COVERAGE",
        "observed_ticks": observed_ticks,
        "expected_ticks": expected_ticks,
        "coverage_ratio": coverage,
        "covers_session_start": covers_start,
        "covers_session_end": covers_end,
        "first_ts": first["ts"],
        "last_ts": latest["ts"],
        "first_observed_price": first_price,
        "overnight_close": close,
        "rth_close": rth_close,
        "overnight_change_pct": computed_change,
        "provider_overnight_change_pct": provider_change,
        "provider_change_delta_pp": (round(computed_change - provider_change, 6)
                                     if computed_change is not None and provider_change is not None else None),
        "overnight_high": high,
        "overnight_low": low,
        "overnight_high_excursion_pct": _pct(high, rth_close),
        "overnight_low_excursion_pct": _pct(low, rth_close),
        "first_observed_to_close_change_pct": _pct(close, first_price),
        "last_hour_change_pct": (_pct(close, last_hour_base.get("overnight_price"))
                                 if last_hour_base is not None else None),
        "up_tick_ratio": up_tick_ratio,
        "overnight_volume": _number(latest.get("overnight_volume")),
        "overnight_turnover": _number(latest.get("overnight_turnover")),
        "volume_reset_count": volume_resets,
        "snapshot_update_time": latest.get("snapshot_update_time") or None,
        "snapshot_timestamp_coverage": _round_ratio(sum(bool(value) for value in snapshot_times), len(rows)),
        "premarket_price": None,
        "premarket_as_of": None,
        "overnight_to_premarket_change_pct": None,
        "premarket_join_status": "PENDING_EXPLICIT_PREMARKET_SNAPSHOT",
    }


def build_summary(rows, *, bad_rows=0, generated_at=None):
    """Build a deterministic-by-input shadow packet; no I/O or external calls."""
    if not rows:
        raise ValueError("no valid overnight rows")
    session_dates = {str(row.get("session_date") or "") for row in rows}
    trade_dates = {str(row.get("trade_date") or "") for row in rows}
    structures = {str(row.get("market_structure") or "") for row in rows}
    starts = {str(row.get("window_start") or "") for row in rows}
    if any(len(values) != 1 or "" in values
           for values in (session_dates, trade_dates, structures, starts)):
        raise ValueError("session/trade_date/market_structure/window_start must be single-valued")
    session_date = session_dates.pop()
    window_start = starts.pop()
    expected_start, expected_last, expected_ticks = _expected_bounds(session_date, window_start)
    times = [_timestamp(row["ts"]) for row in rows]
    observed_ticks = len({row["ts"] for row in rows})
    coverage = _round_ratio(observed_ticks, expected_ticks)
    reached_end = max(times) >= expected_last
    if bad_rows:
        session_status = "DATA_QUALITY_FAIL"
    elif not reached_end:
        session_status = "PARTIAL"
    elif coverage >= MIN_COVERAGE:
        session_status = "FINAL"
    else:
        session_status = "DEGRADED"

    grouped = defaultdict(list)
    for row in rows:
        grouped[str(row["symbol"])].append(row)
    symbols = [_symbol_summary(symbol, grouped[symbol], expected_start=expected_start,
                               expected_last=expected_last, expected_ticks=expected_ticks,
                               session_status=session_status)
               for symbol in sorted(grouped)]
    return {
        "schema": SCHEMA,
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": session_status,
        "input_use": "OFFLINE_DA_SHADOW_ONLY_NO_PRODUCTION_CONSUMER",
        "session_date": session_date,
        "trade_date": trade_dates.pop(),
        "market_structure": structures.pop(),
        "window_start": window_start,
        "session_quality": {
            "source_rows": len(rows) + bad_rows,
            "valid_rows": len(rows),
            "bad_rows": bad_rows,
            "observed_ticks": observed_ticks,
            "expected_ticks": expected_ticks,
            "coverage_ratio": coverage,
            "first_ts": min(rows, key=lambda row: _timestamp(row["ts"]))["ts"],
            "last_ts": max(rows, key=lambda row: _timestamp(row["ts"]))["ts"],
            "reached_session_end": reached_end,
        },
        "n_symbols": len(symbols),
        "n_da_shadow_eligible": sum(row["status"] == "DA_SHADOW_ELIGIBLE" for row in symbols),
        "symbols": symbols,
        "caveats": [
            "Record-only quote snapshots: no orders, fills, PnL or alpha verdict.",
            "first_observed_price is not the official exchange open; no missing-interval backfill.",
            "Overnight volume/turnover must not be interpreted as RTH liquidity or executable size.",
            "ATS and exchange_overnight regimes must never be pooled.",
            "Premarket join is pending an explicit same-trade-date premarket snapshot.",
            "Production DA prompts, scores, gates and execution are unchanged.",
        ],
    }


def evaluate_file(path: Path, *, generated_at=None):
    if not path.exists():
        return {"schema": SCHEMA, "status": "NO_DATA", "path": str(path),
                "n_symbols": 0, "n_da_shadow_eligible": 0}
    rows, bad_rows = load_rows(path)
    result = build_summary(rows, bad_rows=bad_rows, generated_at=generated_at)
    result["path"] = str(path)
    return result


def _write_atomic(path: Path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--date", help="session date YYYY-MM-DD；缺省取最新原始文件")
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--require-final", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    files = sorted(args.dir.glob("*.jsonl")) if args.dir.exists() else []
    path = args.dir / f"{args.date}.jsonl" if args.date else (files[-1] if files else args.dir / "NO_DATA.jsonl")
    try:
        result = evaluate_file(path)
    except (OSError, UnicodeError, ValueError) as error:
        result = {"schema": SCHEMA, "status": "READ_ERROR", "path": str(path), "error": str(error)}

    output_path = args.out_dir / f"{path.stem}.json"
    if not args.no_write and result["status"] not in ("NO_DATA", "READ_ERROR"):
        _write_atomic(output_path, result)
        result["output_path"] = str(output_path)
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"status={result['status']} session={result.get('session_date')} "
              f"trade_date={result.get('trade_date')} symbols={result.get('n_symbols', 0)} "
              f"eligible={result.get('n_da_shadow_eligible', 0)} "
              f"coverage={result.get('session_quality', {}).get('coverage_ratio')} "
              f"bad_rows={result.get('session_quality', {}).get('bad_rows')} "
              f"output={result.get('output_path') or 'NONE'}")
    if result["status"] in ("NO_DATA", "READ_ERROR"):
        return 1
    if args.require_final and result["status"] != "FINAL":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
