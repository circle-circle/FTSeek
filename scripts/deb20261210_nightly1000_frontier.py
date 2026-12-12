"""DEB-20261210 每晚≥1000 性能极限复盘 — 只读复核脚本。

重算 DEB 引用的全部数字 (零生产写入, 唯一落盘是 --out 报告):
  A 成交解剖: trade_records 窗内逐笔毛/费/净, 日聚类 t 与 CI80, MDE
  B 安慰剂检验 (1 分钟线): 择时 alpha / 延迟入场 / 标的选择 / MFE 上限
  C 目标反推: 现换手与封顶换手下达标所需毛 edge, 费用结构随单笔名义额
  D 日线简单效应扫描: 是否存在 t≥3 的可得信号 (与 DA 无关的客观基准)

用法: PYTHONPATH=. ./venv/bin/python scripts/deb20261210_nightly1000_frontier.py \
        [--from 2026-07-01] [--to 2026-12-09] [--equity 95646.73] [--out data/reports/...json]
"""
from __future__ import annotations

import argparse
import bisect
import collections
import datetime as dt
import glob
import json
import math
import os
import random
import sqlite3
import statistics as st
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
Z80 = 1.2816  # 双侧 80% 置信的正态分位
Z80P = 0.8416  # 80% 功效的正态分位
HORIZONS = (30, 60, 120)
DELAYS = (0, 5, 15, 30, 60, 120)
MFE_H = 60


def _ts(values):
    """(均值, t, n); 样本不足返回 (None, None, n)。"""
    if len(values) < 3:
        return None, None, len(values)
    m = st.mean(values)
    sd = st.stdev(values)
    return m, (m / (sd / math.sqrt(len(values))) if sd > 0 else None), len(values)


def _cluster(mean, influence, n):
    """日聚类稳健 SE: influence=每日 (残差和), n=观测总数 (逐笔数或名义额)。"""
    k = len(influence)
    zbar = st.mean(influence)
    se = math.sqrt(k / (k - 1) * sum((x - zbar) ** 2 for x in influence)) / n
    return {"k": k, "mean": round(mean, 3), "t": round(mean / se, 2) if se > 0 else None,
            "ci80": [round(mean - Z80 * se, 3), round(mean + Z80 * se, 3)],
            "mde80": round((Z80 + Z80P) * se, 3)}


def cluster_mean(pairs):
    """[(取值, 日)] → 逐笔均值 + 日聚类稳健 SE (单位: 每笔)。"""
    by_day = collections.defaultdict(float)
    cnt = collections.Counter()
    for v, d in pairs:
        by_day[d] += v
        cnt[d] += 1
    if len(by_day) < 3:
        return {"k": len(by_day), "n_obs": len(pairs)}
    m = st.mean(v for v, _ in pairs)
    out = _cluster(m, [by_day[d] - m * cnt[d] for d in by_day], len(pairs))
    out["n_obs"] = len(pairs)
    return out


def pooled_bps(trades, field):
    """货币加权 bps (Σfield/Σnotional) + 日聚类稳健 SE。"""
    num = collections.defaultdict(float)
    den = collections.defaultdict(float)
    for r in trades:
        num[r["exit_day"]] += r[field]
        den[r["exit_day"]] += r["notional"]
    total_n, total_d = sum(num.values()), sum(den.values())
    out = _cluster(total_n / total_d * 1e4, [(num[d] - total_n / total_d * den[d]) / total_d * 1e4 for d in num], 1.0)
    bps = out.pop("mean")
    out["bps"] = bps
    for key in ("ci80",):
        out[key] = [round(v, 2) for v in out[key]]
    return out


def _et(value):
    parsed = dt.datetime.fromisoformat(value)
    return parsed.astimezone(ET) if parsed.tzinfo is not None else parsed.replace(tzinfo=ET)


def load_trades(db, start, end):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND exit_time IS NOT NULL "
        "AND exit_price>0 AND trade_date>=? AND trade_date<?", (start, end))]
    con.close()
    for r in rows:
        r["notional"] = r["entry_price"] * r["quantity"]
        r["gross"] = r["realized_pnl"] or 0.0
        r["fees"] = r["fees_est"] or 0.0
        r["net"] = r["pnl_net"] if r["pnl_net"] is not None else r["gross"] - r["fees"]
        entry, exit_ = _et(r["entry_time"]), _et(r["exit_time"])
        r["entry_dt"], r["exit_dt"] = entry, exit_
        r["exit_day"] = exit_.date().isoformat()
        r["overnight"] = exit_.date() > entry.date()
        r["sym"] = r["symbol"].split(".")[-1]
        r["sgn"] = 1 if r["direction"] == "LONG" else -1
    return rows


def load_bars_1m(directory):
    bars = {}
    for f in sorted(glob.glob(os.path.join(directory, "US_*.json"))):
        data = json.load(open(f))
        times = [r[0] for r in data]
        by_minute = collections.defaultdict(list)
        for i, t in enumerate(times):
            by_minute[t[11:16]].append(i)
        bars[os.path.basename(f)[3:-5]] = {
            "t": times, "c": [r[4] for r in data], "h": [r[2] for r in data], "l": [r[3] for r in data],
            "by_minute": by_minute}
    return bars


def section_a(trades, targets):
    out = {}
    notional = sum(r["notional"] for r in trades)
    out["n"] = len(trades)
    for k in ("gross", "fees", "net"):
        out[f"{k}_usd"] = round(sum(r[k] for r in trades), 2)
        out[f"{k}_bps"] = round(out[f"{k}_usd"] / notional * 1e4, 2)
        out[f"{k}_clustered"] = pooled_bps(trades, k)
    out["notional_usd"] = round(notional)
    out["avg_notional_per_trade"] = round(notional / len(trades))
    out["win_rate_net"] = round(sum(r["net"] > 0 for r in trades) / len(trades), 3)

    day_net = collections.defaultdict(float)
    for r in trades:
        day_net[r["exit_day"]] += r["net"]
    daily = sorted(day_net.values())
    rng = random.Random(20261210)
    boot = sorted(st.mean(rng.choices(daily, k=len(daily))) for _ in range(5000))
    out["daily"] = {
        "days": len(daily), "mean": round(st.mean(daily), 2), "median": round(st.median(daily), 2),
        "sd": round(st.stdev(daily), 1), "min": round(daily[0], 2), "max": round(daily[-1], 2),
        "mean_ci80_bootstrap": [round(boot[int(0.1 * len(boot))], 1), round(boot[int(0.9 * len(boot))], 1)],
        "days_at_or_above": {str(t): sum(v >= t for v in daily) for t in targets},
        "days_positive": sum(v > 0 for v in daily),
        "notional_per_day": round(notional / len(daily)),
        "trades_per_day": round(len(trades) / len(daily), 2),
    }

    def group(label, key):
        table = {}
        for k in sorted({key(r) for r in trades}, key=str):
            sub = [r for r in trades if key(r) == k]
            n = sum(r["notional"] for r in sub)
            table[str(k)] = {"n": len(sub), "net": round(sum(r["net"] for r in sub), 2),
                             "gross_bps": round(sum(r["gross"] for r in sub) / n * 1e4, 1)}
        out[label] = table

    group("by_month", lambda r: r["trade_date"][:7])
    group("by_overnight", lambda r: r["overnight"])
    group("by_direction", lambda r: r["direction"])
    group("by_exit_reason", lambda r: r["exit_reason"])

    mfe = [r for r in trades if r["mfe_pct"] is not None]
    out["mfe_ceiling"] = {
        "n": len(mfe),
        "perfect_mfe_usd": round(sum(r["notional"] * r["mfe_pct"] / 100 for r in mfe)),
        "gross_actual_usd": round(sum(r["gross"] for r in mfe)),
    }
    return out


def section_b(trades, bars):
    out = {"covered": 0}
    timing = {H: [] for H in HORIZONS}
    delayed = {d: [] for d in DELAYS}
    selection, mfe_pairs = [], []
    for r in trades:
        b = bars.get(r["sym"])
        if b is None:
            continue
        k0 = r["entry_dt"].strftime("%Y-%m-%d %H:%M")
        i = bisect.bisect_left(b["t"], k0)
        if i >= len(b["t"]) or b["t"][i][:10] != k0[:10]:
            continue
        out["covered"] += 1
        c, day = b["c"], k0[:10]
        sgn = r["sgn"]

        def ret(k, h):
            if k + h >= len(c) or c[k] <= 0 or c[k + h] <= 0:
                return None
            return c[k + h] / c[k] - 1

        minute = k0[11:16]
        other_days = [k for k in b["by_minute"].get(minute, []) if b["t"][k][:10] != day]
        for H in HORIZONS:
            act = ret(i, H - 1)
            placebo = [p for k in other_days if (p := ret(k, H - 1)) is not None]
            if act is not None and len(placebo) >= 5:
                timing[H].append(((sgn * act - st.mean(placebo)) * 1e4, day))
        for delay in DELAYS:
            act = ret(i + delay, MFE_H - 1)
            placebo = [p for k in other_days if (p := ret(k + delay, MFE_H - 1)) is not None]
            if act is not None and len(placebo) >= 5:
                delayed[delay].append(((sgn * act - st.mean(placebo)) * 1e4, day))

        k1 = r["exit_dt"].strftime("%Y-%m-%d %H:%M")
        j = bisect.bisect_left(b["t"], k1)
        hold = j - i
        if not 5 <= hold <= 1560:
            continue
        others = []
        for s2, b2 in bars.items():
            if s2 == r["sym"]:
                continue
            q = bisect.bisect_left(b2["t"], k0)
            if q < len(b2["t"]) and b2["t"][q][:16] == k0 and b2["c"][q] > 0 \
                    and q + hold - 1 < len(b2["c"]) and b2["c"][q + hold - 1] > 0:
                others.append(b2["c"][q + hold - 1] / b2["c"][q] - 1)
        actual, fill = ret(i, hold - 1), r["exit_price"] / r["entry_price"] - 1
        if actual is not None and len(others) >= 10:
            selection.append({"day": day, "bar_bps": sgn * actual * 1e4, "fill_bps": sgn * fill * 1e4,
                              "bar_vs_others_bps": sgn * (actual - st.mean(others)) * 1e4,
                              "fill_vs_others_bps": (sgn * fill - st.mean(others)) * 1e4,
                              "bar_minus_fill_bps": sgn * (actual - fill) * 1e4})
        if c[i] <= 0:
            continue
        exc = max(b["h"][i + 1:j + 1]) if sgn > 0 else min(b["l"][i + 1:j + 1])
        same_month = [k for k in b["by_minute"].get(minute, []) if b["t"][k][:7] == k0[:7] and b["t"][k][:10] != day]
        placebo = []
        for k in same_month:
            if k + hold < len(c) and c[k] > 0:
                e2 = max(b["h"][k + 1:k + hold + 1]) if sgn > 0 else min(b["l"][k + 1:k + hold + 1])
                placebo.append(sgn * (e2 / c[k] - 1))
        if len(placebo) >= 5:
            mfe_pairs.append(((sgn * (exc / c[i] - 1) - st.mean(placebo)) * 1e4, day))

    out["timing_alpha"] = {str(H): cluster_mean(v) for H, v in timing.items()}
    out["delayed_entry_alpha"] = {str(d): cluster_mean(v) for d, v in delayed.items()}
    out["selection_alpha"] = {k: cluster_mean([(s[k], s["day"]) for s in selection]) for k in ("bar_bps", "fill_bps", "bar_vs_others_bps", "fill_vs_others_bps", "bar_minus_fill_bps")} if selection else {}
    out["mfe_vs_placebo"] = cluster_mean(mfe_pairs)
    return out


def section_c(anatomy, equity, targets):
    from app.execution.fee_model import estimate_round_trip

    daily, cap = anatomy["daily"], 0.8 * equity
    out = {"daily_notional_now": daily["notional_per_day"], "daily_notional_cap": round(cap),
           "position_cap": round(0.06 * equity), "fee_by_notional": []}
    def model_bps(notional):
        return estimate_round_trip(notional / 150.0, 150.0, 150.0, "LONG")["total"] / notional * 1e4

    for notional in (4700, 5700, 9500, 14000, 20000):
        fee = estimate_round_trip(notional / 150.0, 150.0, 150.0, "LONG")["total"]
        out["fee_by_notional"].append({"notional": notional, "fee": round(fee, 2), "bps": round(fee / notional * 1e4, 1)})
    # 实收费 11.14bps 高于同名义额模型值 (多腿出场各付一次最低佣金) → 按模型比例外推
    avg = anatomy["avg_notional_per_trade"]
    cap_fee = model_bps(out["position_cap"]) / model_bps(avg) * anatomy["fees_bps"]
    now_fee = anatomy["fees_bps"]
    out["fee_bps_at_cap"] = round(cap_fee, 2)
    out["required_gross_edge_bps"] = {
        str(t): {"at_current_turnover": round(t / daily["notional_per_day"] * 1e4 + now_fee, 1),
                 "at_cap_turnover": round(t / cap * 1e4 + cap_fee, 1)}
        for t in targets}
    out["measured_gross_bps"] = anatomy["gross_bps"]
    out["days_for_t2_detection_of_daily_mean"] = {
        str(t): math.ceil((2 * daily["sd"] / t) ** 2) for t in targets}
    return out


def section_d(directory, start="2022-01-01", min_symbols=100):
    daily = {}
    for f in sorted(glob.glob(os.path.join(directory, "US_*.json"))):
        data = json.load(open(f))
        rows = [(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in data
                if r[1] and r[4] and float(r[4]) > 0 and float(r[1]) > 0]
        if len(rows) > 200:
            daily[os.path.basename(f)[3:-5]] = rows
    by_date = collections.defaultdict(dict)
    for sym, rows in daily.items():
        for i in range(1, len(rows)):
            d, o, h, low, c = rows[i]
            pc = rows[i - 1][4]
            by_date[d][sym] = {"gap": o / pc - 1, "intraday": c / o - 1, "cc": c / pc - 1,
                               "prev_intraday": rows[i - 1][2] / rows[i - 1][1] - 1,
                               "prev_range": (rows[i - 1][2] - rows[i - 1][3]) / pc,
                               "ret5": rows[i - 5][4] / pc - 1 if i >= 5 else None,
                               "mom12": rows[i - 21][4] / rows[i - 252][4] - 1 if i >= 252 else None}
    dates = sorted(d for d in by_date if d >= start and len(by_date[d]) >= min_symbols)
    out = {"symbols": len(daily), "dates": len(dates), "first": dates[0], "last": dates[-1], "factors": {}}

    def report(name, series, ds):
        m, t, n = _ts(series)
        by_year = collections.defaultdict(list)
        for v, d in zip(series, ds):
            by_year[d[:4]].append(v)
        out["factors"][name] = {
            "bps": round(m * 1e4, 2), "t": round(t, 2), "n": n,
            "by_year": {k: [round(st.mean(v) * 1e4, 1), round(st.mean(v) / (st.stdev(v) / math.sqrt(len(v))), 1), len(v)]
                         for k, v in sorted(by_year.items()) if len(v) >= 20 and st.stdev(v) > 0},
            "years_same_sign": sum(st.mean(v) * m > 0 for v in by_year.values()), "years": len(by_year)}

    def quintile(factor, field, low, ds):
        series = []
        for d in ds:
            info = by_date[d]
            ranked = sorted((s for s, v in info.items() if v[factor] is not None), key=lambda s: info[s][factor])
            if len(ranked) < min_symbols:
                continue
            k = len(ranked) // 5
            series.append(st.mean(info[s][field] for s in (ranked[:k] if low else ranked[-k:])))
        return series

    ds = dates
    report("ew_overnight", [st.mean(v["gap"] for v in by_date[d].values()) for d in ds], ds)
    report("ew_intraday", [st.mean(v["intraday"] for v in by_date[d].values()) for d in ds], ds)
    for name, factor, field, low in (
            ("ret5_losers_intraday", "ret5", "intraday", True), ("ret5_winners_intraday", "ret5", "intraday", False),
            ("gap_low_intraday", "gap", "intraday", True), ("gap_high_intraday", "gap", "intraday", False),
            ("prev_intraday_low_next", "prev_intraday", "intraday", True),
            ("prev_intraday_high_next", "prev_intraday", "intraday", False),
            ("prev_range_low_intraday", "prev_range", "intraday", True),
            ("prev_range_high_intraday", "prev_range", "intraday", False),
            ("mom12_low_cc", "mom12", "cc", True), ("mom12_high_cc", "mom12", "cc", False)):
        report(name, quintile(factor, field, low, ds), ds)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/ftseek_us.db")
    ap.add_argument("--bars-1m", default="data/replay_bars_1m")
    ap.add_argument("--bars-daily", default="data/replay_bars_daily")
    ap.add_argument("--from", dest="start", default="2026-07-01")
    ap.add_argument("--to", dest="end", default="2026-12-10")
    ap.add_argument("--equity", type=float, default=95646.73)
    ap.add_argument("--out", default="data/reports/deb20261210_nightly1000_frontier.json")
    args = ap.parse_args()
    targets = (138.89, 1000.0)

    trades = load_trades(args.db, args.start, args.end)
    report = {"window": [args.start, args.end], "equity": args.equity, "targets_usd_per_day": list(targets)}
    report["A_anatomy"] = section_a(trades, targets)
    report["B_placebo"] = section_b(trades, load_bars_1m(args.bars_1m))
    report["C_targets"] = section_c(report["A_anatomy"], args.equity, targets)
    report["D_daily_scan"] = section_d(args.bars_daily)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(report, open(args.out, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print("report ->", args.out)


if __name__ == "__main__":
    main()
