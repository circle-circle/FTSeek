#!/usr/bin/env python3
"""DEB-20261225 只读复算: 出血结构 / 隔夜反事实 / peak 轴 / 入场侧切片.

只读承诺: sqlite `mode=ro`, 只读仓内 `data/replay_bars_daily` 缓存;
不写库、不下单、不改配置、不写任何文件.

口径: A10 = trade_date >= 2026-07-01 AND data_quality IN ('clean','real')
      AND source_type NOT IN ('POSITION_SYNC','MANUAL')
      AND exit_time IS NOT NULL AND pnl_net IS NOT NULL
      (SSOT: app/core/db_utils.py::ERA_CLEAN_PERFORMANCE_WHERE)

用法:
    venv/bin/python scripts/deb20261225_bleed_structure_probe.py

每个数字的出处 (文档 DEB-20261225) 都在本文件注释里标了节号.
"""
from __future__ import annotations

import glob
import json
import math
import os
import sqlite3
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "ftseek_us.db"

A10 = """
SELECT * FROM trade_records
 WHERE exit_time IS NOT NULL AND pnl_net IS NOT NULL
   AND trade_date >= '2026-07-01'
   AND COALESCE(data_quality, '') IN ('clean', 'real')
   AND COALESCE(source_type, '') NOT IN ('POSITION_SYNC', 'MANUAL')
 ORDER BY entry_time, id
"""
TAIL = ("OVERNIGHT_GAP_STOP", "SL_INITIAL")


def load_daily():
    """data/replay_bars_daily: [{date,o,h,l,c}] -> {symbol: {date: close}}."""
    out = {}
    for f in glob.glob(str(ROOT / "data" / "replay_bars_daily" / "*.json")):
        sym = os.path.basename(f)[:-5].replace("_", ".", 1)
        out[sym] = {row[0]: float(row[4]) for row in json.load(open(f))}
    return out


def md(r):
    try:
        return json.loads(r["metadata_json"] or "{}")
    except Exception:
        return {}


def bps(rs):
    n = sum(x["quantity"] * x["entry_price"] for x in rs)
    return sum(x["pnl_net"] for x in rs) / n * 1e4 if n else 0.0


def day_t(rs):
    days = defaultdict(float)
    for x in rs:
        days[x["trade_date"]] += x["pnl_net"]
    dv = list(days.values())
    if len(dv) < 2 or st.stdev(dv) == 0:
        return 0.0, len(dv)
    return st.mean(dv) / (st.stdev(dv) / math.sqrt(len(dv))), len(dv)


def cf_close(r, px):
    s = 1 if r["direction"] == "LONG" else -1
    return (px - r["entry_price"]) * r["quantity"] * s - (r["fees_est"] or 0)


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(A10)]
    daily = load_daily()
    print(f"[A10] n={len(rows)} net={sum(r['pnl_net'] for r in rows):.1f} "
          f"gross={sum(r['realized_pnl'] for r in rows):.1f} "
          f"fees={sum(r['fees_est'] for r in rows):.1f}")

    # ---- §2 出血结构 (tail vs ex-tail) ----
    tail = [r for r in rows if r["exit_reason"] in TAIL]
    ex = [r for r in rows if r["exit_reason"] not in TAIL]
    print("\n[§2] tail n=%d net=%.1f | ex-tail n=%d net=%.1f gross=%.1f fees=%.1f "
          "bps=%.1f wr=%.3f" % (
              len(tail), sum(r["pnl_net"] for r in tail), len(ex),
              sum(r["pnl_net"] for r in ex), sum(r["realized_pnl"] for r in ex),
              sum(r["fees_est"] for r in ex), bps(ex),
              sum(1 for r in ex if r["pnl_net"] > 0) / len(ex)))
    by = defaultdict(list)
    for r in ex:
        by[r["trade_date"][:7]].append(r)
    print("[§2] ex-tail by month:",
          {k: (len(v), round(sum(x["pnl_net"] for x in v)), round(bps(v), 1))
           for k, v in sorted(by.items())})

    # ---- §2b 切片 × 去尾 ----
    def src(r):
        d = r["decision_id"] or ""
        if d.startswith("DA-"):
            return "DA"
        if d.startswith("EXT"):
            return "EXT"
        if d.startswith("universe_expansion"):
            return "UE"
        if "reentry" in d:
            return "REENTRY"
        return "OTHER"

    print("\n[§2b] 切片的 净额 / 净bps / 去尾净bps:")
    slices = {
        "LONG": lambda r: r["direction"] == "LONG",
        "SHORT": lambda r: r["direction"] == "SHORT",
        "DA": lambda r: src(r) == "DA",
        "EXT": lambda r: src(r) == "EXT",
        "UE": lambda r: src(r) == "UE",
        "REENTRY": lambda r: src(r) == "REENTRY",
        "0930-0945": lambda r: "09:30" <= r["entry_time"][11:16] < "09:45",
        "0945-1015": lambda r: "09:45" <= r["entry_time"][11:16] < "10:15",
    }
    for name, fn in slices.items():
        sel = [r for r in rows if fn(r)]
        sel_ex = [r for r in sel if r["exit_reason"] not in TAIL]
        print(f"  {name:10s} n={len(sel):4d} net={sum(r['pnl_net'] for r in sel):9.1f} "
              f"bps={bps(sel):6.1f} ex-tail_bps={bps(sel_ex):6.1f}")

    # ---- §3 跨夜反事实 (C17 同口径, 7/1-12/24) ----
    cross = [r for r in rows if str(r["entry_time"])[:10] < str(r["exit_time"])[:10]]
    dl, byday, bymonth, nb = [], defaultdict(float), defaultdict(float), 0
    act = cfr = 0.0
    for r in cross:
        d = r["entry_time"][:10]
        px = daily.get(r["symbol"], {}).get(d)
        if px is None:
            continue
        c = cf_close(r, px)
        act += r["pnl_net"]
        cfr += c
        x = c - r["pnl_net"]
        dl.append(x)
        byday[d] += x
        bymonth[r["trade_date"][:7]] += x
        nb += 1
    dv = list(byday.values())
    t = st.mean(dv) / (st.stdev(dv) / math.sqrt(len(dv))) if len(dv) > 1 else 0
    print(f"\n[§3] cross-night n={len(cross)} bars={nb} actual={act:.2f} cf={cfr:.2f} "
          f"delta={cfr - act:.2f} day_t={t:.2f} posdays={sum(1 for x in dv if x > 0)}/{len(dv)}")
    print("[§3] monthly delta:", {k: round(v, 1) for k, v in sorted(bymonth.items())})
    sd = sorted(dl)
    print("[§3] trim best/worst: +%.1f / +%.1f" % (sum(dl) - sd[-1], sum(dl) - sd[0]))

    # ---- §4 peak 轴 (W_WEEK, mfe_gate_pct=入场60min检查点peak) ----
    arm = [r for r in rows if isinstance(md(r).get("overnight_arm"), dict)]
    print(f"\n[§4] arm rows={len(arm)} net={sum(r['pnl_net'] for r in arm):.1f}")
    for label, fn in (("peak<0.1", lambda r: r["mfe_gate_pct"] is not None and r["mfe_gate_pct"] < 0.1),
                      ("0.1-0.3", lambda r: r["mfe_gate_pct"] is not None and 0.1 <= r["mfe_gate_pct"] < 0.3),
                      ("peak>=0.3", lambda r: r["mfe_gate_pct"] is not None and r["mfe_gate_pct"] >= 0.3)):
        sel = [r for r in arm if fn(r)]
        a = c = 0.0
        n = 0
        for r in sel:
            px = daily.get(r["symbol"], {}).get(r["entry_time"][:10])
            if px is None:
                continue
            a += r["pnl_net"]
            c += cf_close(r, px)
            n += 1
        print(f"  {label:10s} n={len(sel):3d} nbars={n:3d} actual={a:.1f} cf={c:.1f} "
              f"delta={c - a:.1f} gapstops={sum(1 for r in sel if r['exit_reason'] == 'OVERNIGHT_GAP_STOP')} "
              f"win_net={sum(r['pnl_net'] for r in sel if r['pnl_net'] > 0):.1f}")

    # ---- §5 标的自身历史无预测力 ----
    prev = defaultdict(list)
    pairs, mfe_pairs = [], []
    mfe_prev = defaultdict(list)
    buckets = defaultdict(list)
    for r in rows:
        s = r["symbol"]
        h = prev[s]
        if len(h) >= 3:
            avg = sum(h) / len(h)
            wr = sum(1 for x in h if x > 0) / len(h)
            pairs.append((avg, r["pnl_net"]))
            buckets[(avg > 0, wr >= 0.6)].append(r)
        prev[s].append(r["pnl_net"])
        hm = mfe_prev[s]
        if len(hm) >= 3:
            mfe_pairs.append((sum(hm) / len(hm), r["mfe_pct"] or 0))
        mfe_prev[s].append(r["mfe_pct"] or 0)

    def corr(ps):
        xs = [p[0] for p in ps]
        ys = [p[1] for p in ps]
        mx, my = st.mean(xs), st.mean(ys)
        cov = sum((a - mx) * (b - my) for a, b in ps) / len(ps)
        sd = math.sqrt(sum((a - mx) ** 2 for a in xs) / len(xs) *
                       sum((b - my) ** 2 for b in ys) / len(ys))
        return cov / sd if sd else 0.0

    print("\n[§5] corr(prior3 avg pnl, current pnl) n=%d r=%.3f" % (len(pairs), corr(pairs)))
    print("[§5] corr(prior3 avg MFE, current MFE) n=%d r=%.3f" % (len(mfe_pairs), corr(mfe_pairs)))
    for k, v in buckets.items():
        print(f"  prior avg>0={k[0]} wr>=60%={k[1]} n={len(v)} net={sum(x['pnl_net'] for x in v):.1f}")


if __name__ == "__main__":
    main()
