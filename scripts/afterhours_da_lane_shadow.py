#!/usr/bin/env python3
"""盘后 DA 覆盖车道记录仪 (DEB-20261205 §14/§15 S0, record-only)。

回答的问题: 盘后 EXT 候选里, 有多少票当日有 DA 分析、方向是否一致、DA 的失效条件
在 RTH 收盘时是否已触发、盘后价离 DA 确认位多远; 以及「若按车道拦下」会拦掉哪些、
它们的真实/纸面结局是什么。**不下单、不改任何闸、不写生产库。**

原料全部是既有产物, 零新增采集:
  - data/ext_entry_research_funnel.jsonl  执行器每 tick 的候选漏斗 (决策时报价/阶段)
  - playbook_instructions                 当日 DA 指令 (thesis/confirmation/invalidation_triggers)
  - data/cache/daily_kline_v1.json        RTH 收盘与次日开/收 (16:00 ET 已可见, 无前视)
  - trade_records                         真实成交结局 (mode=ro)

纸面结局只给次日开盘/收盘的方向化涨跌, **不扣费、不模拟退出规则**, 不是可成交净值。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.data.daily_bar_basis import (
    basis_from_bars,
    normalize_basis,
    raw_anchor_comparable,
)

ROOT = Path(__file__).resolve().parent.parent
FUNNEL = ROOT / "data" / "ext_entry_research_funnel.jsonl"
RISK_SHADOW = ROOT / "data" / "shadow" / "ext_entry_risk_shadow.jsonl"
EXECUTIONS = ROOT / "data" / "extended_hours_entry_executions.jsonl"
DAILY_CACHE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DB = ROOT / "data" / "ftseek_us.db"
OUT = ROOT / "data" / "shadow" / "afterhours_da_lane_latest.json"

# 方向口径 (2026-12-05 实测, DEB-20261205 §17):
#   研究臂 `_execute` 调用不传 side (extended_hours_entry_executor.py:2500) ⇒ 默认 LONG;
#   严格臂传 side=_direction (:4132), 方向由 `_classify_ext_direction` (:431) 定。
#   故研究臂候选的假设方向恒 LONG, 不能用涨幅镜像去猜。
SHORT_GAP_MIN = 3.0
NOT_NOMINATED_MARKERS = ("bridge未提名", "非当前通道候选")


def implied_direction(change_pct: float, short_allow: bool = True,
                      short_gap_min: float = SHORT_GAP_MIN) -> str:
    """严格臂方向镜像 (RFC-099 SSOT 同式); 只用于无成交记录的严格臂候选。"""
    return "SHORT" if (short_allow and float(change_pct or 0) >= short_gap_min) else "LONG"


def expected_direction(gate_mode: Optional[str], change_pct: Optional[float],
                       recorded_side: Optional[str] = None) -> Tuple[str, str]:
    """返回 (方向, 依据)。已落库的方向优先, 其次按臂的代码事实, 最后才是镜像。"""
    if recorded_side:
        s = str(recorded_side).upper()
        return ("SHORT" if ("SHORT" in s or s == "SELL") else "LONG"), "recorded_side"
    if gate_mode == "research_momentum":
        return "LONG", "research_arm_default_long"
    if change_pct is None:
        return "LONG", "unknown_change_default_long"
    return implied_direction(change_pct), "strict_arm_mirror"


def classify_lane(da_rows: List[Dict[str, Any]], direction: str) -> Tuple[str, str]:
    """da_rows = 决策时刻之前已生成的当日指令 (按 id 升序)。返回 (车道, 说明)。"""
    live = [r for r in da_rows
            if (r.get("direction") or "") != "SKIP" and (r.get("thesis") or "").strip()]
    if live:
        last = live[-1]
        da_dir = (last.get("direction") or "").upper()
        da_long = da_dir in ("BUY", "LONG")
        same = da_long == (direction == "LONG")
        return ("A" if same else "B"), f"DA={da_dir}"
    if da_rows:
        reason = (da_rows[-1].get("skip_reason") or "").strip()
        if any(m in reason for m in NOT_NOMINATED_MARKERS):
            return "D", f"bridge未提名: {reason[:60]}"
        return "C1", f"DA分析后拒绝: {reason[:60]}"
    return "D", "当日无 DA 指令"


def close_trigger_hits(triggers: List[Dict[str, Any]], close: Optional[float],
                       trade_date: str) -> List[str]:
    """只对 `收盘价` 指标求值 (原生日粒度); 死线早于当日的阈值不再计入。"""
    hits = []
    if close is None:
        return hits
    for t in triggers or []:
        if t.get("metric") != "收盘价":
            continue
        deadline = str(t.get("deadline") or "")
        if deadline and deadline < trade_date:
            continue
        try:
            value = float(t.get("value"))
        except (TypeError, ValueError):
            continue
        op = t.get("operator")
        hit = (close > value) if op == ">" else (close < value) if op == "<" else False
        if hit:
            hits.append(f"收盘价{op}{value}(deadline {deadline or '-'})")
    return hits


def stop_breached_at_close(direction: str, close: Optional[float],
                           stop_loss: Optional[float]) -> Optional[bool]:
    if close is None or stop_loss is None:
        return None
    return (close > stop_loss) if direction == "SELL_SHORT" else (close < stop_loss)


def confirmation_state(confirmation: Dict[str, Any], created_at: str,
                       decision_ts: str, price: float) -> Dict[str, Any]:
    """确认条件是否已过 TTL + 盘后价相对确认位的偏离 (只记录, 不作闸门, 见 DEB §15.3)。"""
    out: Dict[str, Any] = {"ttl_min": confirmation.get("ttl_min"),
                           "price_level": confirmation.get("price_level"),
                           "ttl_expired": None, "dist_pct": None, "age_min": None}
    try:
        age = (datetime.fromisoformat(decision_ts) - datetime.fromisoformat(created_at)).total_seconds() / 60
        out["age_min"] = round(age, 1)
        ttl = confirmation.get("ttl_min")
        if ttl is not None:
            out["ttl_expired"] = age > float(ttl)
        level = confirmation.get("price_level")
        if level and price:
            out["dist_pct"] = round((float(price) / float(level) - 1) * 100, 3)
    except (TypeError, ValueError):
        pass
    return out


def paper_returns(direction: str, decision_price: float,
                  next_bar: Optional[Dict[str, Any]],
                  basis_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    sign = -1.0 if direction == "SHORT" else 1.0
    if not next_bar or not decision_price:
        return {"paper_open_pct": None, "paper_close_pct": None}
    basis_info = normalize_basis(basis_info) if basis_info else basis_from_bars([next_bar])
    if not raw_anchor_comparable(basis_info):
        return {
            "paper_open_pct": None, "paper_close_pct": None,
            "paper_status": "UNKNOWN", "basis_status": "basis_mismatch",
            "daily_bar_basis": basis_info,
        }
    return {
        "paper_open_pct": round((next_bar.get("open") / decision_price - 1) * 100 * sign, 3)
        if next_bar.get("open") else None,
        "paper_close_pct": round((next_bar.get("close") / decision_price - 1) * 100 * sign, 3)
        if next_bar.get("close") else None,
        "paper_status": "KNOWN", "basis_status": "ok",
        "daily_bar_basis": basis_info,
    }


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _utc(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return str(ts or "")


def _load_candidates(since: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """盘后候选人群 = 研究漏斗 (selected/ordered) ∪ 下单风险影子 (真实发起过下单的票)。

    每个 (ET日, 标的) 取最早一个决策时点; 风险影子提供权威 side。
    """
    days: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def put(date: str, sym: str, item: Dict[str, Any]) -> None:
        if not date or date < since or not sym:
            return
        item["ts"] = _utc(str(item.get("ts") or ""))
        item["sources"] = [item["source"]] if item.get("source") else []
        item["paused_execution"] = item.get("stage") == "paused"
        prev = days.setdefault(date, {}).get(sym)
        if prev is None:
            days[date][sym] = item
            return
        # 最早决策时点仍决定 DA 可见性；后续来源/暂停事实必须合并而非丢弃。
        sources = sorted(set(prev.get("sources") or []) | set(item.get("sources") or []))
        paused = bool(prev.get("paused_execution") or item.get("paused_execution"))
        recorded_side = prev.get("recorded_side") or item.get("recorded_side")
        if item["ts"] < prev["ts"]:
            item["sources"] = sources
            item["paused_execution"] = paused
            days[date][sym] = item
            prev = item
        else:
            prev["sources"] = sources
            prev["paused_execution"] = paused
        if recorded_side:
            prev["recorded_side"] = recorded_side

    if FUNNEL.exists():
        with FUNNEL.open() as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("session") != "afterhours" or r.get("stage") not in ("selected", "ordered"):
                    continue
                put(str(r.get("trade_date") or ""), str(r.get("symbol") or ""), {
                    "ts": r.get("ts"), "price": float(r.get("price") or 0),
                    "change_pct": r.get("change_pct"), "volume": r.get("volume"),
                    "source": r.get("source"), "gate_mode": r.get("gate_mode"),
                    "stage": r.get("stage"), "recorded_side": None,
                })
    if RISK_SHADOW.exists():
        with RISK_SHADOW.open() as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("session") != "afterhours":
                    continue
                put(str(r.get("date") or ""), str(r.get("symbol") or ""), {
                    "ts": r.get("ts"), "price": float(r.get("entry_px") or 0),
                    "change_pct": None, "volume": None, "source": "risk_shadow",
                    "gate_mode": None, "stage": "ordered",
                    "recorded_side": r.get("side") or r.get("ext_direction"),
                })
    if EXECUTIONS.exists():
        # 暂停期 (DEB-20261205 §18 R1): 被拦的下单落在这里, 含严格臂候选 (研究漏斗不含严格臂)。
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
        with EXECUTIONS.open() as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("skip") != "afterhours_new_entry_paused":
                    continue
                ts = _utc(str(r.get("ts") or ""))
                try:
                    date = datetime.fromisoformat(ts).astimezone(et).strftime("%Y-%m-%d")
                except ValueError:
                    continue
                put(date, str(r.get("symbol") or ""), {
                    "ts": ts, "price": float(r.get("price") or 0),
                    "change_pct": None, "volume": None, "source": "paused_execution",
                    "gate_mode": r.get("gate_mode"), "stage": "paused",
                    "recorded_side": r.get("side"),
                })
    return days


def _da_rows(conn: sqlite3.Connection, symbol: str, date: str,
             decision_ts: str) -> List[Dict[str, Any]]:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(playbook_instructions)")}
    ext_filter = ("AND COALESCE(decision_id,'') NOT LIKE 'EXT-%' "
                  if "decision_id" in columns else "")
    rows = conn.execute(
        "SELECT direction, skip_reason, thesis, created_at, stop_loss, raw_instruction_json "
        "FROM playbook_instructions WHERE symbol=? AND date=? "
        f"{ext_filter}ORDER BY id", (symbol, date)).fetchall()
    out = []
    for r in rows:
        try:
            if datetime.fromisoformat(r["created_at"]) > datetime.fromisoformat(decision_ts):
                continue
        except (TypeError, ValueError):
            continue
        d = dict(r)
        try:
            d["raw"] = json.loads(r["raw_instruction_json"] or "{}")
        except ValueError:
            d["raw"] = {}
        out.append(d)
    return out


def _actual_trades(conn: sqlite3.Connection, symbol: str, date: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT direction, entry_time, exit_time, entry_price, pnl_net, exit_reason "
        "FROM trade_records WHERE symbol=? AND trade_date=? AND entry_session='afterhours' "
        "AND decision_id LIKE 'EXT-%' ORDER BY entry_time", (symbol, date)).fetchall()
    return [dict(r) for r in rows]


def build_rows(conn: sqlite3.Connection, days: Dict[str, Dict[str, Dict[str, Any]]],
               cache: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for date, symbols in sorted(days.items()):
        per_day: Dict[str, Dict[str, Any]] = {}
        for sym, item in sorted(symbols.items()):
            ts = str(item.get("ts") or "")
            price = float(item.get("price") or 0)
            chg = item.get("change_pct")
            da = _da_rows(conn, sym, date, ts)
            trades = _actual_trades(conn, sym, date)
            recorded = item.get("recorded_side") or (trades[0]["direction"] if trades else None)
            direction, dir_basis = expected_direction(item.get("gate_mode"), chg, recorded)
            lane, why = classify_lane(da, direction)
            live = [r for r in da if (r.get("direction") or "") != "SKIP" and (r.get("thesis") or "").strip()]
            last = live[-1] if live else None
            cache_payload = cache.get(sym, {})
            bars = cache_payload.get("bars", [])
            bar_basis = normalize_basis(cache_payload, bars)
            raw_close_ok = raw_anchor_comparable(bar_basis)
            by_date = {str(b.get("time", ""))[:10]: b for b in bars}
            close = (by_date.get(date) or {}).get("close")
            later = sorted(k for k in by_date if k > date)
            next_bar = by_date[later[0]] if later else None
            row: Dict[str, Any] = {
                "symbol": sym, "decision_ts": ts, "decision_price": price,
                "change_pct": round(chg, 3) if chg is not None else None,
                "volume": item.get("volume"),
                "source": item.get("source"), "sources": item.get("sources") or [],
                "paused_execution": bool(item.get("paused_execution")),
                "gate_mode": item.get("gate_mode"),
                "funnel_stage": item.get("stage"),
                "implied_direction": direction, "direction_basis": dir_basis,
                "lane": lane, "lane_reason": why,
                "would_block_under_s1": lane in ("B", "C1", "D"),
                "rth_close": close, "next_bar_date": later[0] if later else None,
                "close_level_basis_status": "ok" if raw_close_ok else "basis_mismatch",
                "daily_bar_basis": bar_basis,
            }
            if last is not None:
                raw = last.get("raw") or {}
                da_dir = (last.get("direction") or "").upper()
                row["da_direction"] = da_dir
                row["da_archetype"] = raw.get("entry_archetype")
                row["da_stop_loss"] = last.get("stop_loss")
                row["stop_breached_at_close"] = (
                    stop_breached_at_close(da_dir, close, last.get("stop_loss"))
                    if raw_close_ok else None)
                row["close_trigger_hits"] = (
                    close_trigger_hits(raw.get("invalidation_triggers"), close, date)
                    if raw_close_ok else [])
                row["confirmation"] = confirmation_state(raw.get("confirmation") or {},
                                                         last["created_at"], ts, price)
            if trades:
                row["actual_direction"] = trades[0]["direction"]
                row["actual_trades"] = trades
                closed = [t for t in trades if t["pnl_net"] is not None]
                if closed:
                    row["actual_pnl_net"] = round(sum(float(t["pnl_net"]) for t in closed), 2)
                    row["outcome_kind"] = "actual"
                else:
                    row["actual_pnl_net"] = None
                    row["outcome_kind"] = "open_actual"
            else:
                row.update(paper_returns(direction, price, next_bar, basis_info=bar_basis))
                row["outcome_kind"] = (
                    "basis_mismatch" if next_bar and not raw_close_ok
                    else "paper" if next_bar else "pending_next_bar")
            per_day[sym] = row
        out[date] = per_day
    return out


def summarize(rows: Dict[str, Dict[str, Dict[str, Any]]]) -> Dict[str, Any]:
    lanes: Dict[str, int] = {}
    blocked_actual: List[float] = []
    kept_actual: List[float] = []
    blocked_paper_open: List[float] = []
    kept_paper_open: List[float] = []
    n_open = 0
    n_paused = 0
    for per_day in rows.values():
        for r in per_day.values():
            lanes[r["lane"]] = lanes.get(r["lane"], 0) + 1
            n_paused += bool(r.get("paused_execution"))
            blocked = r["would_block_under_s1"]
            if r["outcome_kind"] == "open_actual":
                n_open += 1
            elif r["outcome_kind"] == "actual":
                (blocked_actual if blocked else kept_actual).append(r["actual_pnl_net"])
            elif r["outcome_kind"] == "paper" and r.get("paper_open_pct") is not None:
                (blocked_paper_open if blocked else kept_paper_open).append(r["paper_open_pct"])
    def _s(v: List[float]) -> Dict[str, Any]:
        return {"n": len(v), "sum": round(sum(v), 2),
                "mean": round(sum(v) / len(v), 3) if v else None}
    return {
        "n_days": len(rows), "n_candidates": sum(len(v) for v in rows.values()),
        "n_open_actual": n_open,
        "n_paused_execution": n_paused,
        "lanes": lanes,
        "actual_blocked": _s(blocked_actual), "actual_kept": _s(kept_actual),
        "paper_open_blocked_pct": _s(blocked_paper_open), "paper_open_kept_pct": _s(kept_paper_open),
        "caveats": ["纸面结局=次日开盘方向化涨跌, 不扣费、不模拟退出规则, 非可成交净值",
                    "候选来自研究臂漏斗: 研究臂停摆日无行 ⇒ 该日盲 (coverage 可见)",
                    "分层 n 小, 只作描述, 不作显著性或收益宣称"],
    }


def window_quality(days: Dict[str, Dict[str, Dict[str, Any]]], now=None) -> Dict[str, Any]:
    """标记盘后自然窗是否已到 20:00 ET；中途产物不得伪装成终态。"""
    from zoneinfo import ZoneInfo
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("window quality requires timezone-aware now")
    now_utc = now.astimezone(timezone.utc)
    partial = []
    complete = []
    for value in sorted(days):
        end = (datetime.fromisoformat(value).replace(hour=20, minute=0, tzinfo=ZoneInfo("America/New_York"))
               .astimezone(timezone.utc))
        (complete if now_utc >= end else partial).append(value)
    return {"all_complete": not partial, "complete_dates": complete, "partial_dates": partial,
            "afterhours_end_et": "20:00"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=14, help="回看多少个自然日的漏斗")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    days = _load_candidates(since)
    cache = json.loads(DAILY_CACHE.read_text()).get("symbols", {}) if DAILY_CACHE.exists() else {}
    conn = _connect()
    try:
        rows = build_rows(conn, days, cache)
    finally:
        conn.close()
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(), "since": since,
           "coverage": {d: len(v) for d, v in sorted(days.items())},
           "window_quality": window_quality(days),
           "summary": summarize(rows), "rows": rows}
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    if not args.no_write:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(args.out).with_suffix(".json.tmp")
        tmp.write_text(text)
        tmp.replace(args.out)
    print(json.dumps(doc["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
