#!/usr/bin/env python3
"""DEB-20261225 §11 独立复查：只算在决策时刻可执行的反事实。

只读承诺：SQLite mode=ro；只读日K/1m缓存；不写文件、不写DB、不下单。

关键修正：
1. 盘后入场不能用入场前的同日收盘价平仓；peak<0.1 的 15:52 决策还要求
   60分钟检查点已经存在（常规日用 entry<=14:52 ET 代理）。
2. C17 的 SL_TRAIL_LOCK / SL_BREAKEVEN 修复腿必须单列，不能只看总Δ。
3. 日K与15:52必须在同一批trade_id上配对；覆盖不同不能互称稳健性。
4. “前3笔”是滚动最近3笔，不是该标的全部既往成交。

 naive entry_time 按原DEB约定视为ET；带偏移时间先转ET。费用沿用原DEB的
 fees_est 不变口径，结果仍是SIM反事实，不含新增滑点/队列模型。
"""
from __future__ import annotations

import glob
import json
import math
import os
import sqlite3
import statistics as st
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
A10 = """
SELECT * FROM trade_records
 WHERE exit_time IS NOT NULL AND pnl_net IS NOT NULL
   AND trade_date >= '2026-07-01'
   AND COALESCE(data_quality, '') IN ('clean', 'real')
   AND COALESCE(source_type, '') NOT IN ('POSITION_SYNC', 'MANUAL')
 ORDER BY entry_time, id
"""


def to_et(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return (dt.replace(tzinfo=ET) if dt.tzinfo is None else dt).astimezone(ET)


def load_bars(dirname: str) -> dict:
    out = {}
    for filename in glob.glob(str(ROOT / dirname / "*.json")):
        symbol = os.path.basename(filename)[:-5].replace("_", ".", 1)
        with open(filename) as fh:
            out[symbol] = {row[0]: row for row in json.load(fh)}
    return out


def meta(row: dict) -> dict:
    try:
        return json.loads(row["metadata_json"] or "{}")
    except Exception:
        return {}


def cf_net(row: dict, price: float) -> float:
    sign = 1 if row["direction"] == "LONG" else -1
    return sign * (price - row["entry_price"]) * row["quantity"] - (row["fees_est"] or 0)


def price_1552(minute_bars: dict, row: dict, day: str):
    symbol = row["symbol"]
    for hhmm in ("15:52", "15:57", "16:00"):
        bar = minute_bars.get(symbol, {}).get(f"{day} {hhmm}:00")
        if bar is not None:
            return float(bar[4])
    return None


def summarize(rows: list[dict], cf_key: str) -> str:
    selected = [row for row in rows if row.get(cf_key) is not None]
    by_day = defaultdict(float)
    for row in selected:
        day = to_et(row["entry_time"]).date().isoformat()
        by_day[day] += row[cf_key] - row["pnl_net"]
    values = list(by_day.values())
    mean = st.mean(values) if values else 0.0
    se = st.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
    t_value = mean / se if se else None
    ci = (mean - 2 * se, mean + 2 * se)
    return (
        f"n={len(selected):3d} days={len(values):2d} "
        f"actual={sum(r['pnl_net'] for r in selected):+9.2f} "
        f"cf={sum(r[cf_key] for r in selected):+9.2f} "
        f"delta={sum(r[cf_key] - r['pnl_net'] for r in selected):+9.2f} "
        f"day_t={t_value if t_value is not None else float('nan'):+.2f} "
        f"approx_ci95_per_day=[{ci[0]:+.2f},{ci[1]:+.2f}]"
    )


def corr(pairs: list[tuple[float, float]]) -> float:
    xs = [x for x, _ in pairs]
    ys = [y for _, y in pairs]
    mx, my = st.mean(xs), st.mean(ys)
    denominator = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return sum((x - mx) * (y - my) for x, y in pairs) / denominator if denominator else 0.0


def main() -> None:
    conn = sqlite3.connect(f"file:{ROOT / 'data/ftseek_us.db'}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(row) for row in conn.execute(A10)]
    daily = load_bars("data/replay_bars_daily")
    minute = load_bars("data/replay_bars_1m")

    cross = [r for r in rows if to_et(r["entry_time"]).date() < to_et(r["exit_time"]).date()]
    for row in cross:
        day = to_et(row["entry_time"]).date().isoformat()
        bar = daily.get(row["symbol"], {}).get(day)
        row["daily_cf"] = cf_net(row, float(bar[4])) if bar is not None else None
        p52 = price_1552(minute, row, day)
        row["m1_cf"] = cf_net(row, p52) if p52 is not None else None

    print("[C17 原始口径]", summarize(cross, "daily_cf"))
    afterhours = [r for r in cross if to_et(r["entry_time"]).time() >= time(16, 0)]
    valid = [r for r in cross if to_et(r["entry_time"]).time() < time(16, 0)]
    print("[盘后：收盘早于入场，不可执行]", summarize(afterhours, "daily_cf"))
    print("[仅16:00前入场]", summarize(valid, "daily_cf"))
    paired = [r for r in valid if r["daily_cf"] is not None and r["m1_cf"] is not None]
    print("[同笔配对·日K]", summarize(paired, "daily_cf"))
    print("[同笔配对·15:52]", summarize(paired, "m1_cf"))
    current = [r for r in valid if to_et(r["entry_time"]).date().isoformat() >= "2026-12-05"]
    print("[12-05盘后停新后·日K]", summarize(current, "daily_cf"))
    print("[12-05盘后停新后·15:52]", summarize(current, "m1_cf"))

    arm = [r for r in cross if isinstance(meta(r).get("overnight_arm"), dict)]
    low = [r for r in arm if r["mfe_gate_pct"] is not None and r["mfe_gate_pct"] < 0.1]
    timely = [r for r in low if to_et(r["entry_time"]).time() <= time(14, 52)]
    late = [r for r in low if to_et(r["entry_time"]).time() > time(14, 52)]
    print("\n[peak<0.1 原始有bar子集]", summarize(low, "daily_cf"))
    print("[peak<0.1·60min检查点在15:52前已可得]", summarize(timely, "daily_cf"))
    print("[peak<0.1·同笔15:52]", summarize(timely, "m1_cf"))
    print("[peak<0.1·决策时不可得]", summarize(late, "daily_cf"))
    repair = [r for r in low if r["exit_reason"] in ("SL_TRAIL_LOCK", "SL_BREAKEVEN")]
    print("[C17指定修复腿]", summarize(repair, "daily_cf"))
    for reason in ("SL_TRAIL_LOCK", "SL_BREAKEVEN"):
        print(f"[{reason}]", summarize([r for r in low if r["exit_reason"] == reason], "daily_cf"))

    print("\n[方向臂全样本与逐月：不去尾，毛/费/净]")
    for direction in ("LONG", "SHORT"):
        group = [r for r in rows if r["direction"] == direction]
        for month in sorted({r["trade_date"][:7] for r in group}):
            selected = [r for r in group if r["trade_date"].startswith(month)]
            gross = sum(r["realized_pnl"] for r in selected)
            fees = sum(r["fees_est"] or 0 for r in selected)
            net = sum(r["pnl_net"] for r in selected)
            notional = sum(r["quantity"] * r["entry_price"] for r in selected)
            print(
                f"{direction} {month} n={len(selected):3d} gross={gross:+9.2f} "
                f"fees={fees:8.2f} net={net:+9.2f} net_bps={net / notional * 1e4:+7.2f}"
            )
        gross = sum(r["realized_pnl"] for r in group)
        fees = sum(r["fees_est"] or 0 for r in group)
        net = sum(r["pnl_net"] for r in group)
        notional = sum(r["quantity"] * r["entry_price"] for r in group)
        print(
            f"{direction} ALL n={len(group)} gross={gross:+.2f} fees={fees:.2f} "
            f"net={net:+.2f} net_bps={net / notional * 1e4:+.2f}"
        )

    print("\n[当前入场cohort：已平子集，不去尾；不是完整前向结算]")
    def source_name(row):
        decision_id = row["decision_id"] or ""
        if decision_id.startswith("DA-"):
            return "DA"
        if decision_id.startswith("EXT"):
            return "EXT"
        if decision_id.startswith("universe_expansion"):
            return "UE"
        return "REENTRY" if "reentry" in decision_id else "OTHER"

    for start in ("2026-11-12", "2026-12-05", "2026-12-08"):
        cohort = [r for r in rows if to_et(r["entry_time"]).date().isoformat() >= start]
        print(f"entry_date>={start}")
        for source in ("ALL", "DA", "EXT"):
            for direction in ("LONG", "SHORT"):
                selected = [
                    r for r in cohort
                    if r["direction"] == direction and (source == "ALL" or source_name(r) == source)
                ]
                if not selected:
                    continue
                by_day = defaultdict(float)
                for row in selected:
                    by_day[to_et(row["entry_time"]).date().isoformat()] += row["pnl_net"]
                values = list(by_day.values())
                mean = st.mean(values)
                se = st.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
                gross = sum(r["realized_pnl"] for r in selected)
                fees = sum(r["fees_est"] or 0 for r in selected)
                net = sum(r["pnl_net"] for r in selected)
                notional = sum(r["quantity"] * r["entry_price"] for r in selected)
                print(
                    f"  {source:4s} {direction:5s} n={len(selected):3d} days={len(values):2d} "
                    f"gross={gross:+8.1f} fees={fees:6.1f} net={net:+8.1f} "
                    f"net_bps={net / notional * 1e4:+7.1f} "
                    f"day_t={mean / se if se else 0.0:+.2f}"
                )

    print("\n[标的历史：滚动最近3笔 vs 全部既往]")
    for mode in ("last3", "all"):
        history = defaultdict(list)
        pnl_pairs, bps_pairs, good = [], [], []
        for row in rows:
            prior = history[row["symbol"]]
            use = prior[-3:] if mode == "last3" else prior
            if len(use) >= 3:
                avg = sum(x[0] for x in use) / len(use)
                avg_bps = sum(x[1] for x in use) / len(use)
                pnl_pairs.append((avg, row["pnl_net"]))
                current_bps = row["pnl_net"] / (row["quantity"] * row["entry_price"]) * 1e4
                bps_pairs.append((avg_bps, current_bps))
                if avg > 0 and sum(x[0] > 0 for x in use) / len(use) >= 0.6:
                    good.append(row)
            notional = row["quantity"] * row["entry_price"]
            history[row["symbol"]].append((row["pnl_net"], row["pnl_net"] / notional * 1e4))
        print(
            f"{mode}: n={len(pnl_pairs)} corr_usd={corr(pnl_pairs):+.4f} "
            f"corr_bps={corr(bps_pairs):+.4f} good_n={len(good)} "
            f"good_net={sum(r['pnl_net'] for r in good):+.2f}"
        )


if __name__ == "__main__":
    main()
