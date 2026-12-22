#!/usr/bin/env python3
"""RFC-225 SIM 隔夜预算 canary 实臂结算（只读，不自动回补）。

与原 B4 影子不同：实臂减仓后持有 remaining，不在次日开盘回补。每个事件用
触发时参考价与次日日K open 重建「实际 remaining vs 当晚不减少 qty_before」的
跳空段差；成本只计真实减仓退出腿费用与相对参考价的方向性滑点，不把原入场费、
后续最终平仓费或虚构回补费重复计入。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Sequence
from zoneinfo import ZoneInfo

from app.playbook.overnight_gap_budget import load_kline
from app.utils.holiday_calendar import US_HOLIDAYS, get_holiday_calendar

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "ftseek_us.db"
KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
ET = ZoneInfo("America/New_York")
RTH_OPEN_ET = time(9, 30)


def _exit_date_and_clock(exit_time: Any) -> tuple[str, Any]:
    """exit_time → (ET 日期, ET 时刻或 None)。

    精确带时区的 ISO 才转换; date-only/naive 只取日期前缀, 时刻返回 None
    (调用方不得据此猜"开盘前" — 缺时刻就不排除)。
    """
    text = str(exit_time or "").strip()
    if not text:
        return "", None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10], None
    if dt.tzinfo is None:
        return text[:10], None
    local = dt.astimezone(ET)
    return local.date().isoformat(), local.time()


def _trim_slippage_usd(reference: float, fill: float, trim: float, direction: str) -> float:
    """减仓腿相对触发参考价的方向性滑点（USD）。

    LONG 减仓=卖出：fill<reference ⇒ 卖低=不利 ⇒ 正成本；
    SHORT 减仓=回补：fill>reference ⇒ 买高=不利 ⇒ 正成本。
    与 settle_event 同一口径（共用本函数），供隔夜结算腿与当日即平冗余腿一致计量。
    输入须为正（调用方负责守卫）；本函数不做 None 兜底以保持纯函数语义。
    """
    sign = 1.0 if str(direction).upper() == "LONG" else -1.0
    return ((reference - fill) if sign > 0 else (fill - reference)) * trim


def settle_event(event: Dict[str, Any], direction: str, next_bar_date: str,
                 next_open: float) -> Dict[str, Any]:
    plan = event.get("plan") or {}
    reference = float(plan["reference_price"])
    qty_before = float(plan["qty_before"])
    remaining = float(event["remaining_qty"])
    trim = float(event["qty"])
    if min(reference, qty_before, remaining, trim, float(next_open)) <= 0:
        raise ValueError("invalid canary settlement inputs")
    if abs((qty_before - remaining) - trim) > 1e-6:
        raise ValueError("canary quantity identity mismatch")
    sign = 1.0 if str(direction).upper() == "LONG" else -1.0
    move = (float(next_open) - reference) * sign
    actual = move * remaining
    baseline = move * qty_before
    delta_gross = actual - baseline
    fill = float(event["filled_price"])
    slippage = _trim_slippage_usd(reference, fill, trim, direction)
    fee = ((event.get("fee_breakdown") or {}).get("exit") or {}).get("total")
    cost = slippage + (float(fee) if fee is not None else 0.0)
    return {
        "next_bar_date": next_bar_date, "next_open": float(next_open),
        "reference_price": reference, "qty_before": qty_before,
        "remaining_qty": remaining, "trim_qty": trim,
        "actual_gap_pnl": round(actual, 4), "no_trim_gap_pnl": round(baseline, 4),
        "delta_gross": round(delta_gross, 4),
        "exit_fee_est": float(fee) if fee is not None else None,
        "trim_slippage_usd": round(slippage, 4),
        "delta_net": round(delta_gross - cost, 4) if fee is not None else None,
        "winner_miss": (delta_gross - cost < 0) if fee is not None else None,
    }


def _next_bar(symbols: Dict[str, Any], symbol: str, after_date: str):
    for bar in (symbols.get(symbol) or {}).get("bars") or []:
        if str(bar.get("time", ""))[:10] > after_date:
            try:
                if float(bar["open"]) > 0:
                    return bar
            except (TypeError, ValueError, KeyError):
                continue
    return None


def _next_session_date(day: str) -> str | None:
    current = date.fromisoformat(day)
    calendar = get_holiday_calendar()
    supported_years = {holiday.year for holiday in US_HOLIDAYS}
    for _ in range(14):
        current += timedelta(days=1)
        if current.year not in supported_years:
            return None
        # next_trading_day 会在冷缓存查询 API；测量只读既有缓存或离线历表。
        if not calendar.is_us_holiday(current):
            return current.isoformat()
    return None


def aggregate(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    known = [r for r in rows if r.get("delta_net") is not None]
    total = sum(r["delta_net"] for r in known)
    ex_max = None
    if known:
        top = max(known, key=lambda r: abs(r["delta_net"]))
        ex_max = total - top["delta_net"]
    return {
        "events": len(rows), "settled": len(known),
        "sum_delta_gross": round(sum(r["delta_gross"] for r in known), 4),
        "sum_delta_net": round(total, 4),
        "winner_miss_n": sum(r["winner_miss"] is True for r in known),
        "winner_miss_rate": (sum(r["winner_miss"] is True for r in known) / len(known)
                             if known else None),
        "sum_delta_net_ex_max_abs_event": (round(ex_max, 4) if ex_max is not None else None),
    }


def run(db_path: Path, kline_path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        trades = conn.execute(
            "SELECT id,symbol,direction,metadata_json,exit_reason,exit_time,realized_pnl,pnl_net "
            "FROM trade_records WHERE source_type='PLAYBOOK_SIM'").fetchall()
    finally:
        conn.close()
    symbols = load_kline(kline_path)
    rows = []
    pending = []
    excluded = []
    trade_outcomes = []
    for trade in trades:
        try:
            meta = json.loads(trade["metadata_json"] or "{}")
        except ValueError:
            continue
        state = meta.get("overnight_gap_budget_canary") or {}
        events = state.get("events") or []
        if not events:
            continue
        closed = bool(trade["exit_time"])
        combined = (meta.get("exit_telemetry") or {}).get("partial_reductions_combined")
        trade_outcomes.append({
            "trade_id": trade["id"], "symbol": trade["symbol"], "closed": closed,
            "exit_reason": trade["exit_reason"], "exit_time": trade["exit_time"],
            "realized_pnl": trade["realized_pnl"] if closed else None,
            # 外部平仓竞态可能只合并 gross、pnl_net 仍仅覆盖剩余腿；未显式确认
            # combined=True 时不得把该净额当整笔最终净额。
            "pnl_net": trade["pnl_net"] if closed and combined is True else None,
            "net_basis": ("open_final_unknown" if not closed else
                          "combined_final_ledger" if combined is True else
                          "unknown_partial_legs_not_combined"),
            "partial_reductions_combined": combined,
        })
        # F1-b（2026-12-10 修尺子）：当日即平（exit ET 日 == 减仓 ET 日）⇒ 该仓从未持有到
        # 次日开盘，隔夜跳空反事实（next_open）对其无意义。机械按 exit_time 日期判定，
        # 不解析 thesis；单列排除（不静默丢弃），不再混入隔夜经济样本。仍持仓/次日退出者照常。
        exit_day, exit_clock = _exit_date_and_clock(trade["exit_time"])
        for event in events:
            day = str(event.get("date_et") or "")
            if exit_day and day and exit_day == day:
                # F1-a 前置测量 (DEB-20261209 §20 → DEB-20261208 §10.10): 冗余减仓腿
                # FULL 代价描述。费用与 settle_event 同源 fee_breakdown.exit.total；滑点
                # 用既录 plan.reference_price vs filled_price 按方向计算（与 settle_event
                # 共用 _trim_slippage_usd，非外部单独落库字段、非猜补）；total=滑点+费用
                # （与 settle_event cost 同口径）。输入非正/缺费用 ⇒ None（fail-soft，描述
                # 测量不崩溃）。供"先量化冗余腿频率/代价，再裁执行侧过滤"——非执行侧过滤
                # 本身、非影子信号定义（profit_atr 启发式信号+预注册仍待用户签）。
                _ref = float((event.get("plan") or {}).get("reference_price") or 0.0)
                _fill = float(event.get("filled_price") or 0.0)
                _trim = float(event.get("qty") or 0.0)
                _fee = ((event.get("fee_breakdown") or {}).get("exit") or {}).get("total")
                _slip = (_trim_slippage_usd(_ref, _fill, _trim, trade["direction"])
                         if min(_ref, _fill, _trim) > 0 else None)
                excluded.append({
                    "trade_id": trade["id"], "symbol": trade["symbol"], "date_et": day,
                    "exit_reason": trade["exit_reason"],
                    "exit_time": trade["exit_time"],
                    "reason": "same_day_exit_no_overnight_exposure",
                    "trim_qty": event.get("qty"),
                    "trim_price": event.get("filled_price"),
                    "trim_fee_est": _fee,
                    "trim_slippage_usd": round(_slip, 4) if _slip is not None else None,
                    "trim_total_cost_usd": (round(_slip + float(_fee), 4)
                                            if (_slip is not None and _fee is not None) else None),
                })
                continue
            bar = _next_bar(symbols, trade["symbol"], day)
            # 次日开盘前已退: 有时刻才精确判断 (date-only/naive 不猜)。
            # 只排除「首个次交易日」开盘前退出; 更晚日期退出说明已跨过该开盘,
            # 仍按该开盘结算 (合法 RTH 样本保留)。
            if (bar is not None and exit_clock is not None
                    and exit_day == str(bar["time"])[:10]
                    and exit_clock < RTH_OPEN_ET):
                _ref = float((event.get("plan") or {}).get("reference_price") or 0.0)
                _fill = float(event.get("filled_price") or 0.0)
                _trim = float(event.get("qty") or 0.0)
                _fee = ((event.get("fee_breakdown") or {}).get("exit") or {}).get("total")
                _slip = (_trim_slippage_usd(_ref, _fill, _trim, trade["direction"])
                         if min(_ref, _fill, _trim) > 0 else None)
                excluded.append({
                    "trade_id": trade["id"], "symbol": trade["symbol"], "date_et": day,
                    "exit_reason": trade["exit_reason"], "exit_time": trade["exit_time"],
                    "next_bar_date": str(bar["time"])[:10],
                    "reason": "next_day_premarket_exit_before_open",
                    "trim_qty": event.get("qty"),
                    "trim_price": event.get("filled_price"),
                    "trim_fee_est": _fee,
                    "trim_slippage_usd": round(_slip, 4) if _slip is not None else None,
                    "trim_total_cost_usd": (round(_slip + float(_fee), 4)
                                            if (_slip is not None and _fee is not None) else None),
                })
                continue
            if bar is None:
                pending.append({"trade_id": trade["id"], "date_et": day})
                continue
            try:
                expected = _next_session_date(day)
            except (TypeError, ValueError):
                # 单行缺失/损坏 date_et 只让该行的日历诊断未知，不中止整份只读报告。
                expected = None
            row = {"trade_id": trade["id"], "symbol": trade["symbol"],
                   "date_et": day, "expected_next_session": expected,
                   "next_session_match": (str(bar["time"])[:10] == expected
                                          if expected is not None else None),
                   **settle_event(event, trade["direction"],
                                  str(bar["time"])[:10], float(bar["open"]))}
            rows.append(row)
    return {
        "schema": "overnight_gap_budget_sim_canary_report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "read_only_no_reentry",
        "events": rows, "pending": pending,
        "intraday_exit_excluded": excluded, "aggregate": aggregate(rows),
        "trade_outcomes": trade_outcomes,
        "measurement_coverage": {
            "position_nights": len({(r["trade_id"], r["date_et"]) for r in rows}),
            "et_days": len({r["date_et"] for r in rows}),
            "known_delta_net": sum(r["delta_net"] is not None for r in rows),
            "next_session_matched": sum(r["next_session_match"] is True for r in rows),
            "next_session_mismatch": sum(r["next_session_match"] is False for r in rows),
            "calendar_unknown": sum(r["next_session_match"] is None for r in rows),
            "calendar_basis": "ssot_read_only_cache_or_offline_holidays",
        },
        "interpretation_guard": (
            "单夜反事实：实际 remaining vs 当晚不减少；无次日回补。成本仅真实减仓退出腿费用+滑点。"
            "当日即平（exit ET 日==减仓 ET 日）仓位从未隔夜，已单列 intraday_exit_excluded、不入隔夜样本。"
            "次日开盘前已退（精确 exit 时刻 < 09:30 ET）同样单列；date-only 不猜，仍按原口径结算。"
            "next_session_match 仅作日K缺口诊断，不改原样本/聚合；False/未知不能当合格次日证据。"
            "这不是全持有路径的因果证明；trade_outcomes 每交易仅列一次，且仅 "
            "partial_reductions_combined=True 才把原账本 pnl_net 当整笔最终净额，"
            "其余已平/未平仓最终净额均为未知；不得再加减仓事件净额，也不得与单夜反事实相加。"
        ),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--trade-db", type=Path, default=DB)
    p.add_argument("--kline", type=Path, default=KLINE)
    p.add_argument("--output", type=Path, default=None, help="可选原子覆盖 JSON；缺省只打印")
    args = p.parse_args(argv)
    report = run(args.trade_db, args.kline)
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        from scripts import shadow_runtime
        shadow_runtime.atomic_write_json(args.output, report)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
