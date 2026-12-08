"""入场参考条件只读扫描 (DEB-20261206 · record-only, 零下单/零改闸/零新采集)。

把 2026-12-06 三轮手工分层扫描固化成可复跑凭据。所有读数都是**回顾性描述**,
不是前瞻证据, 不产生 PASS/FAIL, 不建门、不改阈值、不改执行路径。

预注册口径 (写死在本文件与 DEB, 读数后不得事后放宽):

  人群 P1 (DA 主链已平)  = trade_records.source_type='PLAYBOOK_SIM'
                          ∧ exit_time 非空 ∧ coalesce(pnl_net, realized_pnl) 非空
  人群 P2 (DA 指令层)    = playbook_instructions.executed=1
  标签 L「入场即错」     = mfe_pct < 0.3 ∧ 净盈亏 < 0  (从未走向有利且亏损)
  族 (exit_reason 映射)  = 事后标签; T19 红线禁止 exit_reason 进门前置 ⇒ 只作描述
  分桶                   = 方向 / entry_session / ET 时段 / market_regime / entry_vix /
                          持有期 / 星期 / owner_strategy
  小样本                 = 桶 n < 30 ⇒ hint_only=True (提示级, 不得据此建门)
  止损几何               = metadata_json.stop_loss 与 entry_price 的距离 (%);
                          ATR14 (Wilder) 只用 **trade_date 之前** 的日 K (防时间穿越)
  制度切换               = 2026-12-07 起 23 小时交易; 新旧制度样本不得混算,
                          产物带 pre/post cutover 计数

多重比较声明: 一次扫描约 10 个变量 ⇒ 所有分层都只是**假设生成**, 不是结论。
任何升级为门的动作都需另立预注册 + 影子先行 (C4) + 用户裁。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics as st
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

DB = Path("data/ftseek_us.db")
DAILY_CACHE = Path("data/cache/daily_kline_v1.json")
OUT = Path("data/shadow/entry_condition_reference_latest.json")

LABEL_MFE_MAX_PCT = 0.3
MIN_N_FOR_READ = 30
REGIME_CUTOVER = "2026-12-07"
ATR_LEN = 14

FAMILY_MAP = {
    "SL_INITIAL": "entry_wrong",
    "MFE_STALL_EXIT": "entry_stall",
    "TIME_EXIT": "entry_stall",
    "OVERNIGHT_GAP_STOP": "overnight_gap",
    "DEAD_SIGNAL_EXIT": "dead_signal",
    "SL_TRAIL_LOCK": "winner",
    "PRE_CLOSE_EXIT": "winner",
    "SL_BREAKEVEN": "breakeven",
    "SL_FIXED_PCT": "other",
    "BROKER_GHOST_CLOSE": "other",
}
FACTOR_FIELDS = ("f1_trend", "f2_momentum", "f3_volume", "f4_orderflow",
                 "f5_lifecycle", "final_strength", "consensus_level")


def num(value: Any) -> Optional[float]:
    try:
        if value is None or isinstance(value, bool):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def family_of(exit_reason: Any) -> str:
    return FAMILY_MAP.get(str(exit_reason or ""), "other")


def is_entry_wrong(mfe_pct: Any, pnl: Any) -> bool:
    mfe, net = num(mfe_pct), num(pnl)
    return mfe is not None and net is not None and mfe < LABEL_MFE_MAX_PCT and net < 0


def session_min_bucket(entry_time: Any) -> Optional[str]:
    """按 entry_time 原串取 ET 时分 (串内自带 ET 墙钟, 不做时区换算)。"""
    text = str(entry_time or "")
    if "T" not in text or len(text) < 16:
        return None
    try:
        hm = int(text[11:13]) * 60 + int(text[14:16])
    except ValueError:
        return None
    if 570 <= hm < 585:
        return "open_0930_0945"
    if 585 <= hm < 630:
        return "open_0945_1030"
    if 630 <= hm < 780:
        return "midday_1030_1300"
    if 780 <= hm < 960:
        return "late_1300_1600"
    return "off_rth"


def vix_bucket(value: Any) -> Optional[str]:
    v = num(value)
    if v is None:
        return None
    if v < 18:
        return "vix_lt_18"
    if v < 22:
        return "vix_18_22"
    if v < 28:
        return "vix_22_28"
    return "vix_ge_28"


def holding_bucket(hours: Any) -> Optional[str]:
    h = num(hours)
    if h is None:
        return None
    if h < 1:
        return "lt_1h"
    if h < 6:
        return "h1_6"
    if h < 24:
        return "h6_24"
    return "overnight_ge_24h"


def stop_distance_pct(entry_price: Any, stop_price: Any, direction: Any = None) -> Optional[float]:
    """止损距离 (%, 恒正)。LONG 止损在下方、SHORT 在上方; 方向缺失时取绝对值并留痕。"""
    entry, stop = num(entry_price), num(stop_price)
    if entry is None or stop is None or entry <= 0:
        return None
    side = str(direction or "").upper()
    if side in ("SHORT", "SELL_SHORT", "SELL"):
        return (stop - entry) / entry * 100.0
    if side in ("LONG", "BUY"):
        return (entry - stop) / entry * 100.0
    return abs(entry - stop) / entry * 100.0


def mae_pct_of_notional(mae_dollars: Any, price: Any, position_size: Any) -> Optional[float]:
    """playbook_instructions.max_adverse_excursion 是**持仓总美元** (幅度, 恒正)。

    出处: shadow_tracker._calc_mfe_mae = (峰值价差) * position_size; position_size 缺失时
    写入侧默认 100, 此处沿用同一默认以与落库值同尺。与 stop_distance_pct (%) 比较前
    必须除以名义本金 (price * size), 否则高价股/大仓位几乎恒判「穿止损」。
    """
    mae, entry = num(mae_dollars), num(price)
    if mae is None or entry is None or entry <= 0:
        return None
    size = num(position_size) or 100.0
    notional = entry * size
    if notional <= 0:
        return None
    return abs(mae) / notional * 100.0


def atr14_before(bars: Iterable[Dict[str, Any]], trade_date: str) -> Optional[float]:
    """Wilder ATR14, 只用 trade_date 之前的日 K; 不足 ATR_LEN+1 根返回 None。"""
    prior = sorted(
        (b for b in bars if str(b.get("time", ""))[:10] < trade_date),
        key=lambda b: str(b.get("time", "")),
    )
    if len(prior) < ATR_LEN + 1:
        return None
    trs: List[float] = []
    prev_close: Optional[float] = None
    for bar in prior:
        high, low, close = num(bar.get("high")), num(bar.get("low")), num(bar.get("close"))
        if high is None or low is None or close is None:
            continue
        tr = high - low if prev_close is None else max(
            high - low, abs(high - prev_close), abs(low - prev_close)
        )
        trs.append(tr)
        prev_close = close
    if len(trs) < ATR_LEN + 1:
        return None
    window = trs[-(ATR_LEN + 1):]
    atr = sum(window[:ATR_LEN]) / ATR_LEN
    for tr in window[ATR_LEN:]:
        atr = (atr * (ATR_LEN - 1) + tr) / ATR_LEN
    return atr


def summarize_bucket(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    nets = [r["pnl"] for r in rows]
    labelled = [r for r in rows if r["mfe"] is not None]
    wrong = sum(1 for r in labelled if r["L_entry_wrong"])
    mfes = sorted(r["mfe"] for r in labelled)
    return {
        "n": len(rows),
        "hint_only": len(rows) < MIN_N_FOR_READ,
        "net_sum": round(sum(nets), 2),
        "net_mean": round(st.mean(nets), 4) if nets else None,
        "entry_wrong_rate": round(wrong / len(labelled), 4) if labelled else None,
        "mfe_median_pct": round(st.median(mfes), 4) if mfes else None,
        "post_cutover_n": sum(1 for r in rows if str(r["trade_date"]) >= REGIME_CUTOVER),
    }


def bucket_scan(rows: List[Dict[str, Any]], keyfn: Callable[[Dict[str, Any]], Any]) -> Dict[str, Any]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = keyfn(row)
        if key is None:
            continue
        groups[str(key)].append(row)
    return {k: summarize_bucket(v) for k, v in sorted(groups.items())}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def load_trades(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    raw = conn.execute(
        "SELECT trade_date, symbol, direction, entry_time, exit_time, entry_price, exit_price,"
        " quantity, pnl_net, realized_pnl, mae_pct, mfe_pct, exit_reason, holding_hours,"
        " entry_session, entry_vix, market_regime, owner_strategy, source_type, metadata_json,"
        " signal_confidence, final_strength, consensus_level, f1_trend, f2_momentum, f3_volume,"
        " f4_orderflow, f5_lifecycle"
        " FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND exit_time IS NOT NULL"
        " AND COALESCE(pnl_net, realized_pnl) IS NOT NULL"
    ).fetchall()
    rows: List[Dict[str, Any]] = []
    for record in raw:
        row = dict(record)
        row["pnl"] = num(record["pnl_net"])
        if row["pnl"] is None:
            row["pnl"] = num(record["realized_pnl"]) or 0.0
        row["mfe"] = num(record["mfe_pct"])
        row["mae"] = num(record["mae_pct"])
        row["family"] = family_of(record["exit_reason"])
        row["L_entry_wrong"] = is_entry_wrong(row["mfe"], row["pnl"])
        rows.append(row)
    return rows


def family_table(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row["family"]].append(row)
    out = {}
    for name, members in sorted(groups.items()):
        entry = summarize_bucket(members)
        entry["exit_reasons"] = sorted({str(m["exit_reason"]) for m in members})
        with_time = [m for m in members if session_min_bucket(m["entry_time"])]
        open_win = [m for m in with_time if session_min_bucket(m["entry_time"]) == "open_0930_0945"]
        entry["open_window_share"] = round(len(open_win) / len(with_time), 4) if with_time else None
        entry["long_share"] = round(
            sum(1 for m in members if m["direction"] == "LONG") / len(members), 4
        ) if members else None
        out[name] = entry
    return out


def dead_field_census(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {}
    for field in FACTOR_FIELDS + ("signal_confidence", "entry_vix"):
        values = [num(r.get(field)) for r in rows]
        present = [v for v in values if v is not None]
        nonzero = [v for v in present if v != 0]
        per_family = {}
        if nonzero:
            groups: Dict[str, List[float]] = defaultdict(list)
            for row in rows:
                value = num(row.get(field))
                if value:
                    groups[row["family"]].append(value)
            per_family = {
                k: {"n": len(v), "median": round(st.median(v), 4)}
                for k, v in sorted(groups.items()) if len(v) >= 5
            }
        out[field] = {
            "nonnull_n": len(present),
            "nonzero_n": len(nonzero),
            "nonzero_coverage": round(len(nonzero) / len(rows), 4) if rows else None,
            "distinct_values": len(set(present)),
            "per_family_median_nonzero_subset": per_family,
            "note": "非零子集跨代且稀疏 ⇒ 不构成入场条件; 全零中位数族为二值哑弹标记",
        }
    return out


def stop_geometry(rows: List[Dict[str, Any]], cache: Dict[str, Any]) -> Dict[str, Any]:
    symbols = cache.get("symbols", {}) if cache else {}
    sessions: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        try:
            meta = json.loads(row.get("metadata_json") or "{}")
        except (TypeError, ValueError):
            meta = {}
        stop = meta.get("stop_loss") or meta.get("initial_sl")
        dist = stop_distance_pct(row["entry_price"], stop, row["direction"])
        if dist is None:
            continue
        bars = (symbols.get(row["symbol"]) or {}).get("bars") or []
        atr = atr14_before(bars, str(row["trade_date"]))
        entry = num(row["entry_price"])
        atr_pct = (atr / entry * 100.0) if (atr is not None and entry) else None
        sessions[str(row["entry_session"] or "unknown")].append({
            "dist": dist,
            "atr_pct": atr_pct,
            "mae": row["mae"],
            "stop_hit": (abs(row["mae"]) >= dist) if row["mae"] is not None else None,
            "atr_ratio": (dist / atr_pct) if atr_pct else None,
        })
    out = {}
    for session, items in sorted(sessions.items()):
        dists = sorted(i["dist"] for i in items)
        hits = [i for i in items if i["stop_hit"] is not None]
        with_atr = [i for i in items if i["atr_ratio"] is not None]
        out[session] = {
            "n": len(items),
            "hint_only": len(items) < MIN_N_FOR_READ,
            "stop_distance_pct": {
                "p10": round(dists[len(dists) // 10], 3),
                "p50": round(st.median(dists), 3),
                "p90": round(dists[int(len(dists) * 0.9)], 3),
            },
            "mae_available_n": len(hits),
            "mae_ge_stop_distance_n": sum(1 for i in hits if i["stop_hit"]),
            "mae_ge_stop_distance_rate": (
                round(sum(1 for i in hits if i["stop_hit"]) / len(hits), 4) if hits else None
            ),
            "atr_available_n": len(with_atr),
            "stop_inside_1atr_n": sum(1 for i in with_atr if i["atr_ratio"] < 1.0),
            "stop_inside_1atr_rate": (
                round(sum(1 for i in with_atr if i["atr_ratio"] < 1.0) / len(with_atr), 4)
                if with_atr else None
            ),
            "atr_ratio_median": (
                round(st.median([i["atr_ratio"] for i in with_atr]), 4) if with_atr else None
            ),
        }
    return out


def da_instruction_layer(conn: sqlite3.Connection) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT direction, execution_price, stop_loss, max_adverse_excursion, invalidation,"
        " anchor_dev_pct, position_size, raw_instruction_json FROM playbook_instructions WHERE executed=1"
    ).fetchall()
    total = len(rows)
    stop_hit = 0
    mae_n = 0
    mae_pcts: List[float] = []
    devs: List[float] = []
    ttl_n = 0
    for row in rows:
        mae = num(row["max_adverse_excursion"])
        dist = stop_distance_pct(row["execution_price"], row["stop_loss"], row["direction"])
        mae_pct = mae_pct_of_notional(mae, row["execution_price"], row["position_size"])
        if mae is not None:
            mae_n += 1
            if mae_pct is not None:
                mae_pcts.append(mae_pct)
            if dist is not None and mae_pct is not None and mae_pct >= dist:
                stop_hit += 1
        dev = num(row["anchor_dev_pct"])
        if dev is not None:
            devs.append(dev)
        try:
            raw = json.loads(row["raw_instruction_json"] or "{}")
        except (TypeError, ValueError):
            raw = {}
        if isinstance(raw.get("confirmation"), dict) and raw["confirmation"].get("ttl_min") is not None:
            ttl_n += 1
    devs.sort()
    mae_pcts.sort()
    return {
        "n": total,
        "has_stop_loss_n": sum(1 for r in rows if num(r["stop_loss"]) is not None),
        "has_invalidation_text_n": sum(1 for r in rows if str(r["invalidation"] or "").strip()),
        "mae_available_n": mae_n,
        "mae_ge_stop_distance_n": stop_hit,
        "mae_ge_stop_distance_rate": round(stop_hit / mae_n, 4) if mae_n else None,
        "mae_unit": "max_adverse_excursion 为持仓总美元 (shadow_tracker._calc_mfe_mae), "
                    "已除以名义本金 (execution_price * position_size, 缺省 100 同写入侧) 换算 %",
        "mae_pct_distribution": ({
            "p50": round(st.median(mae_pcts), 3),
            "p90": round(mae_pcts[int(len(mae_pcts) * 0.9)], 3),
        } if mae_pcts else None),
        "anchor_dev_pct": ({
            "n": len(devs),
            "p10": round(devs[len(devs) // 10], 3),
            "p50": round(st.median(devs), 3),
            "p90": round(devs[int(len(devs) * 0.9)], 3),
            "max": round(devs[-1], 3),
        } if devs else None),
        "confirmation_ttl_present_n": ttl_n,
        "ttl_caveat": "execution_time 与 created_at 口径不可比 (实测中位 execution 早 179 分钟) "
                      "⇒ TTL 新鲜度当前不可测, 先修尺子再谈条件",
    }


CAVEATS = [
    "回顾性描述, 非前瞻证据; 不得据此宣称省钱/提盈, 不得直接建门 (C4 影子先行)",
    "多重比较: 一次扫约 10 个变量 ⇒ 所有分层均为假设生成, 非结论; 任何升级须另立预注册",
    "族 (exit_reason) 为事后标签, T19 红线禁止进门前置",
    "桶 n<30 ⇒ hint_only=True (提示级)",
    "净额分层须日聚类后才可解读; 星期/单日桶大概率被少数大单日驱动",
    "2026-12-07 起 23 小时新制度为外生变化, 新旧制度样本不得混算 (post_cutover_n 列)",
    "C8/C12/C15/C16 红线: 不得用 bear/跌幅、confidence 等分析产物、方向偏斜硬拦、"
    "入场形态/追价帽建门; C9 禁止用未触发集错失收益论证改确认门或 entry 定价",
    "C1/C7: 改止损算法=退出参数, 冻结; 本探针只量化止损几何, 不改任何参数",
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    cache = json.loads(DAILY_CACHE.read_text()) if DAILY_CACHE.exists() else {}
    conn = _connect()
    try:
        rows = load_trades(conn)
        da_layer = da_instruction_layer(conn)
    finally:
        conn.close()

    doc = {
        "schema": "entry_condition_reference_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "declarations": {
            "record_only": True,
            "no_gate": True,
            "label_entry_wrong": f"mfe_pct < {LABEL_MFE_MAX_PCT} AND net < 0",
            "min_n_for_read": MIN_N_FOR_READ,
            "regime_cutover": REGIME_CUTOVER,
            "atr": "Wilder ATR14, 只用 trade_date 之前日 K (防时间穿越)",
        },
        "population": {
            "n": len(rows),
            "date_range": [min(r["trade_date"] for r in rows), max(r["trade_date"] for r in rows)] if rows else None,
            "net_sum": round(sum(r["pnl"] for r in rows), 2),
            "entry_wrong_base_rate": (
                round(sum(1 for r in rows if r["L_entry_wrong"]) /
                      sum(1 for r in rows if r["mfe"] is not None), 4)
                if any(r["mfe"] is not None for r in rows) else None
            ),
            "post_cutover_n": sum(1 for r in rows if str(r["trade_date"]) >= REGIME_CUTOVER),
        },
        "families": family_table(rows),
        "buckets": {
            "direction": bucket_scan(rows, lambda r: r["direction"]),
            "entry_session": bucket_scan(rows, lambda r: r["entry_session"] or "unknown"),
            "session_min": bucket_scan(rows, lambda r: session_min_bucket(r["entry_time"])),
            "market_regime": bucket_scan(rows, lambda r: r["market_regime"]),
            "entry_vix": bucket_scan(rows, lambda r: vix_bucket(r["entry_vix"])),
            "holding_hours": bucket_scan(rows, lambda r: holding_bucket(r["holding_hours"])),
            "owner_strategy": bucket_scan(rows, lambda r: r["owner_strategy"]),
            "weekday": bucket_scan(
                rows,
                lambda r: datetime.strptime(str(r["trade_date"]), "%Y-%m-%d").strftime("%a")
                if r["trade_date"] else None,
            ),
        },
        "stop_geometry": stop_geometry(rows, cache),
        "da_instruction_layer": da_layer,
        "dead_field_census": dead_field_census(rows),
        "caveats": CAVEATS,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    if not args.no_write:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(text)
        tmp.replace(path)
    print(json.dumps({"population": doc["population"],
                      "families": {k: {"n": v["n"], "net_sum": v["net_sum"]} for k, v in doc["families"].items()},
                      "stop_geometry": doc["stop_geometry"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
