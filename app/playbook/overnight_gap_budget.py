"""Playbook SIM 隔夜跳空风险预算 canary（RFC-225）。

数量单位为股、价格为 USD、预算比例为权益的小数。只有本模块定义的
``OVERNIGHT_GAP_BUDGET_TRIM`` 可以使用 durable-exit 的部分减仓契约；REAL、
手动仓、其他策略和其他退出理由均在下单前 fail-closed。
"""
from __future__ import annotations

import json
import logging
import math
import os
import statistics
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Sequence
from zoneinfo import ZoneInfo

from app.execution.exit_lifecycle import SIM_GAP_CANARY_RULE_VERSION

ET = ZoneInfo("America/New_York")
ENV_FLAG = "OVERNIGHT_GAP_BUDGET_SIM_CANARY"
RULE_VERSION = SIM_GAP_CANARY_RULE_VERSION
REASON = "OVERNIGHT_GAP_BUDGET_TRIM"
BUDGET_FRACTION = 0.0015
OPTIONAL_PARTIAL_RELEASE_MIN_TO_CLOSE = 13
OPTIONAL_PARTIAL_RELEASE_MIN_AGE_S = 30.0
logger = logging.getLogger(__name__)
TRIM_MINUTES_TO_CLOSE_MAX = 20
TRIM_MINUTES_TO_CLOSE_MIN = 10
DEFAULT_KLINE = Path(__file__).resolve().parents[2] / "data" / "cache" / "daily_kline_v1.json"

GAP_QUANTILE = 0.99
GAP_DESC_QUANTILE = 0.95
GAP_WINDOW_MAX = 252
GAP_MIN_BARS = 60
GAP_FLOOR = 0.02


def enabled() -> bool:
    """生产进程重启后读取环境；未知值与缺省均关闭。"""
    return os.getenv(ENV_FLAG, "0").strip().lower() in ("1", "true", "yes", "on")


def _percentile(values: Sequence[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    idx = (len(ordered) - 1) * q
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return float(ordered[lo])
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo))


def overnight_gaps(bars: Sequence[Dict[str, Any]]) -> list[float]:
    """相邻日K |open_i/close_{i-1}-1|；坏价格断开相邻链。"""
    gaps: list[float] = []
    prev_close: Optional[float] = None
    for bar in bars:
        try:
            close = float(bar.get("close"))
            open_ = float(bar.get("open"))
        except (TypeError, ValueError):
            prev_close = None
            continue
        if prev_close is not None and prev_close > 0 and open_ > 0:
            gaps.append(abs(open_ / prev_close - 1.0))
        prev_close = close if close > 0 else None
    return gaps


def load_kline(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return payload.get("symbols") if isinstance(payload, dict) and isinstance(
        payload.get("symbols"), dict) else {}


_KLINE_CACHE: Dict[str, Any] = {}


def cached_kline(path: Path):
    """按 path+mtime_ns+size 复用日K和全池中位数，避免退出快环重复解析大文件。"""
    path = Path(path)
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    if _KLINE_CACHE.get("key") != key:
        symbols = load_kline(path)
        _KLINE_CACHE.clear()
        _KLINE_CACHE.update({"key": key, "symbols": symbols,
                             "lane_median": lane_median_q99(symbols)})
    return _KLINE_CACHE["symbols"], _KLINE_CACHE["lane_median"]


def symbol_gaps(symbols: Dict[str, Any], symbol: str) -> list[float]:
    bars = (symbols.get(symbol) or {}).get("bars") or []
    return overnight_gaps(bars[-(GAP_WINDOW_MAX + 1):])


def lane_median_q99(symbols: Dict[str, Any]) -> Optional[float]:
    qs = []
    for symbol in symbols:
        gaps = symbol_gaps(symbols, symbol)
        if len(gaps) >= GAP_MIN_BARS:
            q = _percentile(gaps, GAP_QUANTILE)
            if q is not None:
                qs.append(q)
    return float(statistics.median(qs)) if qs else None


def resolve_gap(symbols: Dict[str, Any], symbol: str,
                lane_median: Optional[float]) -> Dict[str, Any]:
    gaps = symbol_gaps(symbols, symbol)
    n_obs = len(gaps)
    if n_obs >= GAP_MIN_BARS:
        q99 = _percentile(gaps, GAP_QUANTILE)
        q95 = _percentile(gaps, GAP_DESC_QUANTILE)
        source = "own_bars"
    elif lane_median is not None:
        q99 = lane_median
        q95 = _percentile(gaps, GAP_DESC_QUANTILE) if n_obs else None
        source = "lane_median"
    else:
        q99 = None
        q95 = _percentile(gaps, GAP_DESC_QUANTILE) if n_obs else None
        source = "floor_only"
    return {
        "gap_q99": round(max(GAP_FLOOR, float(q99)) if q99 is not None else GAP_FLOOR, 6),
        "gap_q95": round(float(q95), 6) if q95 is not None else None,
        "gap_n_obs": n_obs,
        "gap_source": source,
    }


def budget_trim(qty: float, price: float, gap_q: float,
                budget_usd: Optional[float]) -> Dict[str, Any]:
    """每仓尾部预算 → 允许股数/减仓股数。无效输入不制造减仓指令。"""
    qty = float(qty)
    per_share_tail = float(price) * float(gap_q)
    tail_risk = qty * per_share_tail
    if per_share_tail <= 0 or budget_usd is None or budget_usd <= 0:
        allowed = int(math.floor(qty))
    else:
        allowed = int(math.floor(float(budget_usd) / per_share_tail + 1e-9))
    allowed = max(0, min(int(math.floor(qty)), allowed))
    trim = int(math.floor(qty)) - allowed
    return {
        "budget_usd": round(float(budget_usd), 2) if budget_usd is not None else None,
        "tail_risk_usd": round(tail_risk, 2),
        "allowed_qty": allowed,
        "trim_qty": max(0, trim),
        "capped_tail_usd": round(allowed * per_share_tail, 2),
    }


def _close_key(db_path: str, row: Dict[str, Any], night_date: str) -> str:
    path = str(Path(db_path).resolve())
    return (f"partial:{path}:{int(row['id'])}:{row['entry_time']}:"
            f"{RULE_VERSION}:{night_date}")


def build_partial_owner(db_path: str, row: Dict[str, Any], meta: Dict[str, Any],
                        trim_qty: int, night_date: str) -> Dict[str, Any]:
    """完整原仓身份 + 本次减仓数量；close_key 每仓每晚唯一。"""
    path = str(Path(db_path).resolve())
    entry_id = str(row.get("futu_order_id") or "")
    return {
        "close_key": _close_key(path, row, night_date),
        "kind": "trade", "db_path": path, "trade_id": int(row["id"]),
        "instruction_id": meta.get("playbook_instruction_id"),
        "entry_order_id": entry_id, "entry_time": row["entry_time"],
        "entry_price": row["entry_price"], "quantity": float(row["quantity"]),
        "reduce_quantity": int(trim_qty), "exit_scope": "partial",
        "source_type": row["source_type"], "symbol": row["symbol"],
        "direction": row["direction"],
    }


def _partial_totals(meta: Dict[str, Any]) -> Dict[str, float]:
    state = meta.get("overnight_gap_budget_canary") or {}
    totals = state.get("completed_totals") or {}
    return {
        "qty": float(totals.get("qty") or 0),
        "gross": float(totals.get("gross") or 0),
        "fees": float(totals.get("fees") or 0),
        "exit_notional": float(totals.get("exit_notional") or 0),
        "fees_complete": bool(totals.get("fees_complete", False)),
    }


def combine_close_values(meta: Dict[str, Any], current_qty: float,
                         exit_price: float, gross: float,
                         fees: Optional[float], *, entry_price: float,
                         direction: str, trade_date: str,
                         current_fee_breakdown: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """合并减仓腿；原始入场单只计一次，退出订单逐次计费。"""
    part = _partial_totals(meta)
    if part["qty"] <= 0:
        return None
    original_qty = float(current_qty) + part["qty"]
    if original_qty <= 0:
        raise ValueError("partial reduction original quantity invalid")
    combined_gross = float(gross) + part["gross"]
    combined_exit = (float(exit_price) * float(current_qty) + part["exit_notional"]) / original_qty
    combined_fees = None
    fee_totals = None
    try:
        current_exit = float((current_fee_breakdown or {})["exit"]["total"])
    except (KeyError, TypeError, ValueError):
        current_exit = None
    if fees is not None and part["fees_complete"] and current_exit is not None:
        from app.execution.fee_model import estimate_fee
        entry_side = "SELL" if str(direction).upper() == "SHORT" else "BUY"
        entry_fee = estimate_fee(original_qty, entry_price, entry_side,
                                 trade_date=trade_date)["total"]
        exit_fees = current_exit + part["fees"]
        combined_fees = entry_fee + exit_fees
        fee_totals = {"entry": entry_fee, "exit": exit_fees,
                      "total": combined_fees, "original_qty": original_qty,
                      "partial_exit_fees": part["fees"], "final_exit_fees": current_exit}
    return {
        "original_qty": original_qty,
        "exit_price": combined_exit,
        "gross": combined_gross,
        "fees": combined_fees,
        "fee_totals": fee_totals,
    }


def load_exit_fill_legs(dual, intent_id: str, logger) -> Optional[list]:
    """读取 durable ledger 逐订单成交证据；证据不可用时让费用层回退单订单口径。"""
    from app.execution.exit_lifecycle import number
    try:
        rows = dual._exit_lifecycle().ledger.legs(intent_id)
        legs = []
        for leg in rows:
            qty = number(leg.get("dealt_qty"))
            amount = number(leg.get("dealt_amount"))
            if qty is not None and qty > 0 and amount is not None and amount > 0:
                legs.append({"qty": qty, "price": amount / qty,
                             "order_id": leg.get("order_id") or "",
                             "kind": leg.get("kind") or ""})
        return legs or None
    except Exception as exc:
        logger.warning("[playbook] exit leg fee evidence unavailable intent=%s: %s",
                       intent_id, exc, exc_info=True)
        return None


def book_partial_reduction(conn, *, owner: Dict[str, Any], decision: Dict[str, Any],
                           intent_id: str, price: float, qty: float,
                           confirmed_at: float, exit_fill_legs=None, logger=None) -> bool:
    """成交后原子更新原仓剩余数量和 open_positions；不提前结清 playbook instruction。"""
    if conn.in_transaction:
        raise ValueError("partial reduction bookkeeping requires a clean connection")
    if owner.get("exit_scope") != "partial" or owner.get("source_type") != "PLAYBOOK_SIM":
        raise ValueError("partial reduction owner scope invalid")
    if decision.get("reason") != REASON:
        raise ValueError("partial reduction reason invalid")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT metadata_json,direction,entry_price,entry_time,quantity,source_type,symbol,"
            "exit_time,exit_price,futu_order_id,trade_date,realized_pnl FROM trade_records WHERE id=?",
            (owner["trade_id"],),
        ).fetchone()
        if row is None:
            raise ValueError("partial reduction trade missing")
        meta = json.loads(row[0]) if row[0] else {}
        if not isinstance(meta, dict):
            raise ValueError("partial reduction metadata invalid")
        state = dict(meta.get("overnight_gap_budget_canary") or {})
        events = list(state.get("events") or [])
        # 簿记已提交但 ACK 丢失时，剩余数量已经变化；必须先按 intent 去重，
        # 再校验本次请求的 current quantity，否则恢复会被自己的成功簿记卡死。
        if any(str(e.get("intent_id")) == str(intent_id) for e in events):
            conn.rollback()
            return False
        owner_qty = float(owner["quantity"])
        trim_qty = float(qty)
        if trim_qty != float(owner["reduce_quantity"]) or not 0 < trim_qty < owner_qty:
            raise ValueError("partial reduction quantity mismatch")
        remaining = owner_qty - trim_qty
        immutable_match = (
            str(row[1]).upper() == str(owner["direction"]).upper()
            and float(row[2]) == float(owner["entry_price"])
            and row[3] == owner["entry_time"] and row[5] == owner["source_type"]
            and row[6] == owner["symbol"]
            and str(row[9] or "") == str(owner.get("entry_order_id") or "")
        )
        if not immutable_match:
            raise ValueError("partial reduction immutable owner mismatch")
        plan = (decision.get("metadata") or {}).get("overnight_gap_budget_canary") or {}
        direction = str(row[1]).upper()
        entry = float(row[2])
        gross = ((float(price) - entry) if direction == "LONG"
                 else (entry - float(price))) * float(qty)
        exit_date = datetime.fromtimestamp(confirmed_at, ET).date().isoformat()
        fees = None
        exit_fees = None
        fee_breakdown = None
        try:
            from app.execution.fee_model import estimate_round_trip
            try:
                from app.execution.fee_model import estimate_multi_leg_exit
            except ImportError:
                # 兼容尚未包含独立多腿费用批的 HEAD；单腿/回退仍须给出费用真值估计。
                estimate_multi_leg_exit = None
            if exit_fill_legs and estimate_multi_leg_exit is not None:
                fee_breakdown = estimate_multi_leg_exit(
                    qty, entry, price, direction, exit_fill_legs,
                    trade_date=str(row[10])[:10], exit_date=exit_date)
            if fee_breakdown is None:
                fee_breakdown = estimate_round_trip(
                    qty, entry, price, direction,
                    trade_date=str(row[10])[:10], exit_date=exit_date)
            fees = float(fee_breakdown["total"])
            exit_fees = float(fee_breakdown["exit"]["total"])
        except Exception as exc:
            if logger is not None:
                logger.warning("partial reduction fee estimate unavailable trade=%s: %s",
                               owner["trade_id"], exc, exc_info=True)
        previous = _partial_totals(meta)
        complete = bool(previous["qty"] == 0 or previous["fees_complete"]) and exit_fees is not None
        totals = {
            "qty": previous["qty"] + float(qty),
            "gross": previous["gross"] + gross,
            # 仅累计退出腿；原始入场订单在最终合并时按 original_qty 只估一次。
            "fees": previous["fees"] + (exit_fees or 0.0),
            "exit_notional": previous["exit_notional"] + float(price) * float(qty),
            "fees_complete": complete,
        }
        event = {
            "intent_id": str(intent_id), "date_et": exit_date,
            "qty": float(qty), "remaining_qty": remaining,
            "filled_price": float(price), "gross_pnl": round(gross, 4),
            "fees_est": fees, "exit_fees_est": exit_fees,
            "net_pnl": (round(gross - fees, 4) if fees is not None else None),
            "fee_breakdown": fee_breakdown,
            "plan": plan,
        }
        events.append(event)
        state.update({
            "rule_version": RULE_VERSION, "status": "BOOKED",
            "last_booked_date_et": exit_date, "events": events,
            "completed_totals": totals,
        })
        meta["overnight_gap_budget_canary"] = state
        meta_json = json.dumps(meta, ensure_ascii=False, default=str)
        is_closed = bool(row[7]) or row[8] not in (None, 0, 0.0)
        if is_closed:
            # 外部平仓先于 partial ACK 落账：成交已经发生，不能再等宿主仓“变 open”。
            # 仅当 closed 行数量恰为 owner_qty-trim（即外部只平了 remaining）且
            # 身份/数量全部吻合时，才把该已成交 partial 合并回 closed trade；
            # 保持 fees/net 原值（外部路径无完整费用证据），不伪造。
            if not row[7] or row[8] in (None, 0, 0.0):
                raise ValueError("partial reduction closed trade evidence incomplete")
            if not math.isclose(float(row[4]), remaining, abs_tol=1e-9):
                raise ValueError("partial reduction closed trade quantity conflict")
            try:
                prior_gross = float(row[11])
                prior_exit = float(row[8])
            except (TypeError, ValueError, OverflowError):
                raise ValueError("partial reduction closed trade pnl missing")
            if (not math.isfinite(prior_gross) or not math.isfinite(prior_exit)
                    or prior_exit <= 0):
                raise ValueError("partial reduction closed trade pnl invalid")
            combined_gross = prior_gross + gross
            combined_exit = (prior_exit * remaining + float(price) * float(qty)) / owner_qty
            combined_pct = combined_gross / (entry * owner_qty)
            changed = conn.execute(
                "UPDATE trade_records SET quantity=?,exit_price=?,realized_pnl=?,"
                "pnl_pct=?,metadata_json=? WHERE id=? AND quantity=? AND exit_price=? "
                "AND exit_time=? AND COALESCE(exit_price,0)>0 AND COALESCE(exit_time,'')!=''",
                (owner_qty, combined_exit, combined_gross, combined_pct, meta_json,
                 owner["trade_id"], row[4], row[8], row[7]),
            ).rowcount
            if changed != 1:
                raise ValueError("partial reduction closed trade CAS failed")
            conn.commit()
            return True
        # position_sync 的已知竞态只先写 open_positions；trade_records 若已 remaining
        # 而 intent 事件不存在，则可能是元数据丢失，不能猜测并重加 gross/fees。
        if not math.isclose(float(row[4]), owner_qty, abs_tol=1e-9):
            raise ValueError("partial reduction trade quantity conflict")
        changed = conn.execute(
            "UPDATE trade_records SET quantity=?,metadata_json=? WHERE id=? AND quantity=? "
            "AND (exit_time IS NULL OR exit_time='') AND (exit_price IS NULL OR exit_price=0)",
            (remaining, meta_json, owner["trade_id"], row[4]),
        ).rowcount
        if changed != 1:
            raise ValueError("partial reduction trade CAS failed")
        pos_cur = conn.execute("SELECT * FROM open_positions WHERE symbol=?", (row[6],))
        pos_row = pos_cur.fetchone()
        if pos_row is None:
            raise ValueError("partial reduction open_positions missing")
        pos = dict(zip((c[0] for c in pos_cur.description), pos_row))
        pos_order = str(pos.get("entry_broker_order_id") or "")
        owner_order = str(owner.get("entry_order_id") or "")
        if str(pos.get("direction")).upper() != str(row[1]).upper():
            raise ValueError("partial reduction open_positions identity mismatch")
        if pos_order and owner_order and pos_order != owner_order:
            raise ValueError("partial reduction open_positions identity mismatch")
        entry_time_matches = pos.get("entry_time") == row[3]
        same_order = bool(pos_order and owner_order and pos_order == owner_order)
        instruction_link = str(meta.get("playbook_instruction_id") or "")
        adopted_recovery = (
            not pos_order and owner_order and not entry_time_matches
            and meta.get("adopted") is True
            and meta.get("adopt_origin") == "position_sync"
            and bool(instruction_link)
            and instruction_link == str(owner.get("instruction_id") or "")
            and str(pos.get("owner_strategy") or "") == "auto_main"
        )
        # 仅接受三类已证身份：同一入场订单、旧式入场时间一致、或 PositionSync 采用记录
        # 的订单/指令链/数量全部吻合。缺订单号不是替换仓证据；成本与 owner 标签不作锚。
        if not (same_order or entry_time_matches or adopted_recovery):
            raise ValueError("partial reduction open_positions identity mismatch")
        try:
            pos_size = float(pos.get("size"))
        except (TypeError, ValueError):
            raise ValueError("partial reduction open_positions quantity invalid")
        if not any(math.isclose(pos_size, candidate, abs_tol=1e-9)
                   for candidate in (owner_qty, remaining)):
            raise ValueError("partial reduction open_positions quantity conflict")
        repair_projection = not entry_time_matches and (same_order or adopted_recovery)
        position_changed = conn.execute(
            "UPDATE open_positions SET size=?,is_partially_reduced=1,updated_at=?,"
            "entry_time=?,avg_entry_price=?,entry_broker_order_id=? "
            "WHERE symbol=? AND direction=? AND size=? AND entry_time=? "
            + ("AND (entry_broker_order_id IS NULL OR entry_broker_order_id='' "
               "OR entry_broker_order_id=?)" if owner_order else ""),
            (
                remaining, datetime.fromtimestamp(confirmed_at, ET).isoformat(),
                row[3] if repair_projection else pos.get("entry_time"),
                row[2] if repair_projection else pos.get("avg_entry_price"),
                owner_order or pos_order or None,
                row[6], row[1], pos_size, pos.get("entry_time"),
                *(() if not owner_order else (owner_order,)),
            ),
        ).rowcount
        if position_changed != 1:
            raise ValueError("partial reduction open_positions CAS failed")
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def request_trim(*, dual, db_path: str, row: Dict[str, Any], meta: Dict[str, Any],
                 current_price: float, now_et: datetime, minutes_to_close: int,
                 kline_path: Path = DEFAULT_KLINE) -> Optional[Dict[str, Any]]:
    """每笔原交易生命周期最多请求一次 SIM 部分减仓；None=无动作。"""
    if not enabled() or row.get("source_type") != "PLAYBOOK_SIM" or not row.get("decision_id"):
        return None
    # D0 与 RFC-225 不叠加：独立实验臂只允许一个退出变量。
    if meta.get("experiment_arm") == "D0_FIRST_DAY_RECOVERY":
        return None
    if not TRIM_MINUTES_TO_CLOSE_MIN <= minutes_to_close <= TRIM_MINUTES_TO_CLOSE_MAX:
        return None
    night_date = now_et.date().isoformat()
    state = meta.get("overnight_gap_budget_canary") or {}
    # 2026-12-09 用户裁：不是每日一次，而是每仓生命周期一次。
    # BOOKED/事件均持久化于原交易 metadata；跨日不得因日期变化重新打开闸门。
    if state.get("status") == "BOOKED" or state.get("events"):
        return None
    qty = int(float(row.get("quantity") or 0))
    if qty < 2 or current_price <= 0:
        return None
    equity_row = None
    # 由调用方传入的 row 不含 DB connection；权益经独立只读连接读取，避免复用事务。
    import sqlite3
    conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    try:
        equity_row = conn.execute(
            "SELECT current_equity FROM capital_state WHERE trade_env=1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    if equity_row is None or equity_row[0] is None or float(equity_row[0]) <= 0:
        raise ValueError("overnight gap canary equity unavailable")
    equity = float(equity_row[0])
    symbols, lane_median = cached_kline(Path(kline_path))
    if not symbols:
        raise ValueError("overnight gap canary kline unavailable")
    gap = resolve_gap(symbols, row["symbol"], lane_median)
    plan = budget_trim(qty, current_price, gap["gap_q99"], BUDGET_FRACTION * equity)
    if plan["trim_qty"] >= qty:
        raise ValueError("overnight gap canary requires full trim; auto-full-close is not authorized")
    if plan["trim_qty"] <= 0:
        return None
    canary = {
        "rule_version": RULE_VERSION, "date_et": night_date,
        "budget_fraction": BUDGET_FRACTION, "equity_usd": equity,
        "reference_price": float(current_price), "qty_before": qty,
        **gap, **plan,
    }
    decision_meta = dict(meta)
    decision_meta["overnight_gap_budget_canary"] = canary
    decision = {"reason": REASON, "reference_price": float(current_price),
                "metadata": decision_meta, "holding_hours": 0.0}
    owner = build_partial_owner(db_path, row, meta, plan["trim_qty"], night_date)
    result = dual.close_position(
        row["symbol"], plan["trim_qty"], row["direction"], target_env="sim",
        session="RTH", exit_owner=owner, exit_decision=decision)
    return result


def release_optional_partial_on_preclose(dual, intent, result, *, now_epoch=None,
                                         now_et=None) -> bool:
    """收盘前释放「自己、明确零成交」的可选 partial intent，恢复普通退出规则。

    只处理 RFC-225 partial（owner.exit_scope=partial ∧ reason=OVERNIGHT_GAP_BUDGET_TRIM）。
    成功回执、成交/未知成交、年龄不足、不在收盘前 13 分钟内、活跃腿/成交未落账
    均由本函数或 ``release_exit_intent`` 的既有守卫 fail-closed，绝不绕过。
    返回 True 表示已归档删除，调用方应从 blocked_exits 移除该标的。
    """
    owner = intent.get("owner") if isinstance(intent.get("owner"), dict) else {}
    decision = intent.get("decision") if isinstance(intent.get("decision"), dict) else {}
    if (owner.get("exit_scope") != "partial"
            or decision.get("reason") != REASON):
        return False
    if result.get("success"):
        return False
    dealt = result.get("dealt_qty")
    if (isinstance(dealt, bool) or not isinstance(dealt, (int, float))
            or not math.isfinite(float(dealt)) or float(dealt) != 0.0):
        return False
    now_epoch = time.time() if now_epoch is None else float(now_epoch)
    try:
        age_s = now_epoch - float(intent.get("created_at"))
    except (TypeError, ValueError, OverflowError):
        return False
    if age_s < OPTIONAL_PARTIAL_RELEASE_MIN_AGE_S:
        return False
    if now_et is None:
        from app.utils.timezone import now_et as _now_et
        now_et = _now_et()
    try:
        from app.utils.holiday_calendar import get_us_close_minutes_et
        close_minutes = get_us_close_minutes_et(now_et.date())
    except Exception:
        close_minutes = 16 * 60
    minutes_to_close = close_minutes - (now_et.hour * 60 + now_et.minute)
    if not 0 <= minutes_to_close <= OPTIONAL_PARTIAL_RELEASE_MIN_TO_CLOSE:
        return False
    evidence = {
        "dealt_qty": dealt, "exit_state": result.get("exit_state"),
        "partial_reduce_quantity": owner.get("reduce_quantity"),
        "minutes_to_close": minutes_to_close,
    }
    try:
        archive_path, refuse = dual.release_exit_intent(
            intent["intent_id"], reason="optional_partial_preclose_takeover",
            evidence=evidence, kind="optional_partial_preclose_release")
    except Exception as exc:
        logger.warning(
            "[playbook] 收盘前释放可选减仓 intent 异常 symbol=%s intent=%s "
            "(保持 fail-closed): %s", intent.get("symbol"), intent.get("intent_id"),
            exc, exc_info=True)
        return False
    if archive_path is not None:
        logger.warning(
            "[playbook] 收盘前释放未成交可选减仓 intent symbol=%s env=%s intent=%s "
            "archive=%s — 恢复普通退出规则 (SL/BE/trailing/PRE_CLOSE_EXIT) 评估",
            intent.get("symbol"), intent.get("target_env"), intent.get("intent_id"),
            archive_path)
        return True
    logger.warning(
        "[playbook] 收盘前释放可选减仓 intent 被拒 symbol=%s intent=%s refuse=%s "
        "— 保持 fail-closed (不绕过活跃腿/成交守卫)",
        intent.get("symbol"), intent.get("intent_id"), refuse)
    return False
