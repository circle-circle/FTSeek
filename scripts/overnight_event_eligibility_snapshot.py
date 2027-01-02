#!/usr/bin/env python3
"""RFC-240 EOD 决策前只读快照：事件可得性 × would_hold_overnight。

每个 ET 交易日 15:40–15:50 对开放 PLAYBOOK_SIM 仓记录一行；不在此时窗/非交易日
直接跳过。事件分类复用 playbook_event_risk_shadow，EOD 豁免复用
app.playbook.overnight_decision，不复制豁免规则。patient-exit 等运行时状态不能安全
复现时只记录输入并标 decision_reproducible=false。

硬边界：所有 SQLite 连接 mode=ro + query_only；Futu 仅 get_market_snapshot；不下单、
不写交易库、不改仓位、不推送。产物仅写 --output-dir；--dry-run 零文件写入。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import shadow_runtime  # noqa: E402
from scripts.ext_event_risk_shadow import _iso_utc, _open_ro, _parse_ts, evaluate  # noqa: E402
from scripts.extended_hours_market_session import _parse_quote_time, quote_metrics  # noqa: E402
from scripts.playbook_event_risk_shadow import (  # noqa: E402
    CST,
    EXTRA_ALIASES,
    MATERIALITY_THRESHOLD,
    _ticker,
    classify_position,
    load_open_sim_positions,
    load_recent_events,
    load_us_news_events,
)
from app.playbook.config import BE_FALLBACK_FEE_CUSHION_PCT, get_playbook_config  # noqa: E402
from app.playbook.exit_engine import cohort_b_skip_eligible, overnight_master_switch_on  # noqa: E402
from app.playbook.overnight_decision import overnight_eod_decision  # noqa: E402
from app.playbook.overnight_gap_budget import lane_median_q99, load_kline, resolve_gap  # noqa: E402
from app.playbook.shadow_tracker import is_trading_day  # noqa: E402

SCHEMA = "overnight_event_eligibility_snapshot.v1"
ET = ZoneInfo("America/New_York")
DEFAULT_TRADE_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_EVENT_DB = ROOT / "data" / "event_stream.db"
DEFAULT_NEWS_DB = ROOT / "data" / "rsshub_us" / "news_us.db"
DEFAULT_KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "shadow" / "overnight_event_eligibility"
WINDOW_START = time(15, 40)
WINDOW_END = time(15, 50)
MAX_QUOTE_AGE_SECONDS = 30.0  # 只读数据质量门；与退出链陈旧告警阈值一致，不是交易门。


def _finite(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _metadata(position: Dict[str, Any]) -> Dict[str, Any]:
    try:
        value = json.loads(position.get("metadata_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _decision_ts(as_of: datetime) -> datetime:
    from app.utils.holiday_calendar import get_us_close_minutes_et

    local = as_of.astimezone(ET)
    close_minutes = get_us_close_minutes_et(local.date())
    close = datetime.combine(local.date(), time(0, 0), tzinfo=ET) + timedelta(minutes=close_minutes)
    return close - timedelta(minutes=8)


def in_capture_window(as_of: datetime) -> bool:
    local = as_of.astimezone(ET)
    return is_trading_day(local.date()) and WINDOW_START <= local.time().replace(tzinfo=None) <= WINDOW_END


def fetch_quotes(symbols: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """只读 Futu 快照；不创建交易上下文。调用方负责异常隔离。"""
    if not symbols:
        return {}
    from futu import OpenQuoteContext, RET_OK

    ctx = OpenQuoteContext(
        host=os.getenv("FUTU_OPD_HOST", "127.0.0.1"),
        port=int(os.getenv("FUTU_OPD_PORT", "11111")),
    )
    try:
        ret, frame = ctx.get_market_snapshot(list(symbols))
        if ret != RET_OK:
            raise RuntimeError(f"get_market_snapshot: {frame}")
        return {str(row["code"]): row.to_dict() for _, row in frame.iterrows()}
    finally:
        ctx.close()


def reentry_checker(conn: sqlite3.Connection) -> Callable[[str, str], bool]:
    """与 intraday_reentry._is_reentry_instruction 同查询，但强制只读连接。"""
    def check(symbol: str, date_str: str) -> bool:
        try:
            row = conn.execute(
                "SELECT decision_id FROM playbook_instructions "
                "WHERE date = ? AND symbol = ? "
                "AND COALESCE(decision_id,'') NOT LIKE 'EXT-%' ORDER BY id DESC LIMIT 1",
                (date_str, symbol),
            ).fetchone()
            return str(row[0] or "") if row else ""
        except sqlite3.Error:
            return ""
    return lambda symbol, date_str: check(symbol, date_str).startswith("intraday_reentry-")


def evaluate_eod(
    position: Dict[str, Any],
    quote: Optional[Dict[str, Any]],
    as_of: datetime,
    gap: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
    is_reentry: Optional[Callable[[str, str], bool]] = None,
    decision_fn: Callable[..., Any] = overnight_eod_decision,
    master_switch_fn: Callable[[], bool] = overnight_master_switch_on,
) -> Dict[str, Any]:
    """记录 EOD 输入；可安全复用时调用权威豁免器并投影 PRE_CLOSE 分支。"""
    cfg = config if config is not None else get_playbook_config()
    meta = _metadata(position)
    entry = _finite(position.get("entry_price"))
    qty = _finite(position.get("quantity"))
    direction = str(position.get("direction") or "").upper()
    quote = quote or {}
    price = _finite(quote.get("last_price"))
    quote_dt = _parse_quote_time(quote.get("update_time"))
    quote_age = ((as_of.astimezone(ET) - quote_dt.astimezone(ET)).total_seconds()
                 if quote_dt is not None else None)
    metrics = quote_metrics(quote, direction, now=as_of.astimezone(ET))
    gross_pct = (((price - entry) / entry * 100.0) if direction == "LONG"
                 else ((entry - price) / entry * 100.0)
                 if direction == "SHORT" else None) if price and entry and entry > 0 else None
    gross_usd = (((price - entry) * qty) if direction == "LONG"
                 else ((entry - price) * qty)
                 if direction == "SHORT" else None) if price and qty is not None else None
    fee_cushion = _finite(cfg.get("breakeven_fee_cushion_pct", BE_FALLBACK_FEE_CUSHION_PCT))
    fee_basis = "configured_fallback_pct"
    if cfg.get("breakeven_fee_aware_enabled") and entry and qty and qty > 0:
        try:
            from app.execution.fee_model import estimate_round_trip

            fees = estimate_round_trip(qty, entry, entry, direction)
            fee_cushion = float(fees["total"]) / (qty * entry) * 100.0
            fee_basis = "fee_model.estimate_round_trip_two_legs"
        except (TypeError, ValueError, KeyError):
            pass
    net_pct = gross_pct - fee_cushion if gross_pct is not None and fee_cushion is not None else gross_pct
    try:
        from app.playbook.intraday_reentry import _cfg as get_reentry_cfg

        reentry_cfg = get_reentry_cfg()
        reentry_enabled = reentry_cfg.get("overnight_hold_loser_enabled")
    except Exception:
        reentry_enabled = None
    entry_local = _parse_ts(str(position["entry_time"]), field="entry_time").astimezone(ET)
    try:
        reentry_match = bool(is_reentry(str(position["symbol"]), entry_local.date().isoformat())) if is_reentry else None
    except Exception:
        reentry_match = None
    inputs = {
        "source_type": "PLAYBOOK_SIM",
        "cohort": meta.get("cohort", "A"),
        "horizon": meta.get("horizon", "short"),
        "instruction_id": meta.get("playbook_instruction_id"),
        "stop_loss_usd": _finite(meta.get("stop_loss")),
        "take_profit_usd": _finite(meta.get("take_profit")),
        "peak_price_usd": _finite(meta.get("peak_price")),
        "patient_exit": meta.get("patient_exit"),
        "fee_cushion_pct": fee_cushion,
        "fee_basis": fee_basis,
        "overnight_hold_enabled": None,
        "cohort_b_skip_eligible": None,
        "loser_overnight_enabled": cfg.get("loser_overnight_enabled"),
        "loser_overnight_max_hold_days": cfg.get("loser_overnight_max_hold_days"),
        "loser_overnight_max_depth_pct": cfg.get("loser_overnight_max_depth_pct"),
        "reentry_overnight_hold_loser_enabled": reentry_enabled,
        "reentry_instruction_match": reentry_match,
        "entry_date_et": entry_local.date().isoformat(),
        "gap_q99_fraction": gap.get("gap_q99"),
        "gap_q99_pct": gap.get("gap_q99") * 100.0 if gap.get("gap_q99") is not None else None,
        "gap_q95_fraction": gap.get("gap_q95"),
        "gap_n_obs": gap.get("gap_n_obs"),
        "gap_source": gap.get("gap_source"),
    }
    base = {
        "current_price_usd": price,
        "quote_ts_et": quote_dt.astimezone(ET).isoformat() if quote_dt is not None else None,
        "quote_age_seconds": quote_age,
        "quote_source": "futu.get_market_snapshot.last_price",
        "bid_usd": metrics.get("bid_price"),
        "ask_usd": metrics.get("ask_price"),
        "unrealized_gross_pct": gross_pct,
        "unrealized_net_pct": net_pct,
        "unrealized_gross_usd": gross_usd,
        "decision_reproducible": False,
        "would_hold_overnight": "UNKNOWN",
        "decision_reason": None,
        "eod_exempt": None,
        "eod_track": None,
        "decision_inputs": inputs,
    }
    if price is None or price <= 0 or entry is None or entry <= 0 or qty is None or qty <= 0:
        return dict(base, decision_reason="missing_or_invalid_quote_or_position_geometry")
    if quote_age is None or quote_age < 0 or quote_age > MAX_QUOTE_AGE_SECONDS:
        return dict(base, decision_reason="quote_age_unknown_future_or_above_30s")
    if direction not in ("LONG", "SHORT") or gross_pct is None or net_pct is None:
        return dict(base, decision_reason="direction_or_profit_not_computable")
    if isinstance(meta.get("patient_exit"), dict) and meta.get("patient_exit"):
        return dict(base, decision_reason="patient_exit_runtime_state_requires_sequential_evaluation")
    try:
        master = bool(master_switch_fn())
        skip = bool(cohort_b_skip_eligible(str(meta.get("cohort", "A")), "PLAYBOOK_SIM")) and master
        exempt, track = decision_fn(
            str(position["symbol"]), "PLAYBOOK_SIM", str(position["entry_time"]),
            float(net_pct), is_reentry=is_reentry,
        )
        # exit_engine PRE_CLOSE 原分支：盈利 cohort B 跳过；否则复用权威豁免器。
        would_hold = bool((skip and gross_pct > 0) or exempt)
    except Exception as exc:
        return dict(base, decision_reason=f"authoritative_eod_decision_unavailable:{type(exc).__name__}")
    inputs.update({"overnight_hold_enabled": master, "cohort_b_skip_eligible": skip})
    return dict(
        base,
        decision_reproducible=True,
        would_hold_overnight=would_hold,
        decision_reason=None,
        eod_exempt=bool(exempt),
        eod_track=track,
        decision_authority="exit_engine PRE_CLOSE composition + overnight_decision.overnight_eod_decision",
    )


def build_snapshot(
    position: Dict[str, Any],
    classified: Dict[str, Any],
    eod: Dict[str, Any],
    as_of: datetime,
    event_error: Optional[str] = None,
) -> Dict[str, Any]:
    decision = _decision_ts(as_of)
    meta = _metadata(position)
    row = {
        "schema": SCHEMA,
        "identity": shadow_runtime.sha256_json({
            "schema": SCHEMA, "trade_id": position["id"],
            "decision_date_et": decision.date().isoformat(),
        }),
        "trade_id": position["id"],
        "decision_id": position.get("decision_id"),
        "instruction_id": meta.get("playbook_instruction_id"),
        "symbol": position["symbol"],
        "direction": position["direction"],
        "quantity_shares": position.get("quantity"),
        "entry_time": position.get("entry_time"),
        "entry_price_usd": position.get("entry_price"),
        "snapshot_ts_utc": _iso_utc(as_of),
        "snapshot_ts_et": as_of.astimezone(ET).isoformat(),
        "decision_ts_et": decision.isoformat(),
        "decision_date_et": decision.date().isoformat(),
        "event_verdict": "UNKNOWN" if event_error else classified.get("verdict", "UNKNOWN"),
        "event_as_of_ts_utc": _iso_utc(as_of),
        "event_error": event_error,
        "adverse_hits": classified.get("adverse_hits") or [],
        "supportive_hits": classified.get("supportive_hits") or [],
        "units": {
            "entry_price_usd": "USD/share", "current_price_usd": "USD/share",
            "bid_usd": "USD/share", "ask_usd": "USD/share",
            "unrealized_gross_usd": "USD", "unrealized_gross_pct": "percent",
            "unrealized_net_pct": "percent", "quote_age_seconds": "seconds",
            "gap_q99_fraction": "fraction", "gap_q99_pct": "percent",
            "timestamps": "ISO-8601 with numeric offset",
        },
        "production_write": False,
        "auto_action": False,
    }
    row.update(eod)
    return row


def _append_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n")


def collect(args: argparse.Namespace, quote_fetcher: Callable[[Sequence[str]], Dict[str, Dict[str, Any]]] = fetch_quotes) -> int:
    now = _parse_ts(args.as_of, field="--as-of") if args.as_of else datetime.now(timezone.utc)
    if not in_capture_window(now):
        print(json.dumps({"status": "OUTSIDE_ET_CAPTURE_WINDOW_OR_NON_TRADING_DAY",
                          "as_of_et": now.astimezone(ET).isoformat(), "rows": 0}))
        return 0
    out_dir = Path(args.output_dir)
    snapshots_path = out_dir / "snapshots.jsonl"
    trade_conn = _open_ro(Path(args.trade_db))
    try:
        positions = load_open_sim_positions(trade_conn)
        if not positions:
            print(json.dumps({"status": "NO_OPEN_SIM_POSITIONS", "rows": 0}))
            return 0
        checker = reentry_checker(trade_conn)
        try:
            quotes = quote_fetcher([p["symbol"] for p in positions])
        except Exception as exc:
            quotes = {}
            quote_error = f"{type(exc).__name__}: {exc}"
        else:
            quote_error = None
        min_entry = min(_parse_ts(p["entry_time"], field="entry_time") for p in positions)
        events: List[Dict[str, Any]] = []
        news_events: List[Dict[str, Any]] = []
        try:
            event_conn = _open_ro(Path(args.event_db))
            try:
                events = load_recent_events(event_conn, _iso_utc(min_entry))
            finally:
                event_conn.close()
            news_conn = _open_ro(Path(args.news_db))
            try:
                news_events = load_us_news_events(news_conn, min_entry.astimezone(CST).isoformat())
            finally:
                news_conn.close()
        except (OSError, sqlite3.Error) as exc:
            event_load_error = f"{type(exc).__name__}: {exc}"
        else:
            event_load_error = None
        cfg = get_playbook_config()
        kline = load_kline(Path(args.kline))
        lane_median = lane_median_q99(kline)
        known = set()
        if snapshots_path.exists() and not args.dry_run:
            with snapshots_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        known.add(json.loads(line)["identity"])
                    except (ValueError, KeyError, TypeError):
                        continue
        rows: List[Dict[str, Any]] = []
        for position in positions:
            event_error = event_load_error
            try:
                if event_error is None:
                    base = evaluate(
                        trade_db=Path(args.trade_db), event_db=Path(args.event_db),
                        trade_id=int(position["id"]), decision_id=str(position["decision_id"]),
                        as_of_override=_iso_utc(now), extra_aliases=EXTRA_ALIASES.get(_ticker(position["symbol"]), ()),
                        materiality_threshold=MATERIALITY_THRESHOLD,
                    )
                    classified = classify_position(position, base, events, news_events, now)
                else:
                    classified = {}
            except (OSError, sqlite3.Error, ValueError, LookupError) as exc:
                event_error = f"{type(exc).__name__}: {exc}"
                classified = {}
            eod = evaluate_eod(
                position, quotes.get(position["symbol"]), now,
                resolve_gap(kline, position["symbol"], lane_median),
                config=cfg, is_reentry=checker,
            )
            row = build_snapshot(position, classified, eod, now, event_error=event_error)
            if row["identity"] not in known:
                rows.append(row)
                known.add(row["identity"])
    finally:
        trade_conn.close()
    latest = {
        "schema": SCHEMA, "as_of_utc": _iso_utc(now), "mode": "live_record_only",
        "counts": {"open_positions": len(positions), "snapshots_new": len(rows),
                   "snapshots_total": len(known), "decision_reproducible": sum(
                       r["decision_reproducible"] for r in rows)},
        "quote_error": quote_error, "event_error": event_load_error,
        "production_write": False, "auto_action": False, "orders_placed": 0,
        "rfc": "RFC-240", "dry_run": bool(args.dry_run),
    }
    if args.dry_run:
        print(json.dumps({"preview": latest, "rows": rows}, ensure_ascii=False, indent=2, default=str))
        return 0
    _append_jsonl(snapshots_path, rows)
    shadow_runtime.atomic_write_json(out_dir / "latest.json", latest)
    print(json.dumps({"status": "RECORDED", "counts": latest["counts"],
                      "quote_error": quote_error, "event_error": event_load_error}, ensure_ascii=False))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trade-db", default=str(DEFAULT_TRADE_DB))
    parser.add_argument("--event-db", default=str(DEFAULT_EVENT_DB))
    parser.add_argument("--news-db", default=str(DEFAULT_NEWS_DB))
    parser.add_argument("--kline", default=str(DEFAULT_KLINE))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--as-of", help="带时区 ISO；仅测试/审计")
    parser.add_argument("--dry-run", "--dry", dest="dry_run", action="store_true", help="零文件写入")
    return collect(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
