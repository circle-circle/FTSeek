#!/usr/bin/env python3
"""SMC/killzone 只读核对 (2026-12-27, DEB-20261227-smc-killzone-review)。

三项 (全部只读, 不写 DB/不写任何表):
  A. SL_INITIAL 止损单画像: 笔数/净额/MFE<0.3% 占比/中位持仓
  B. 止损后是否"狂飙": 用 1m 覆盖的 SL_INITIAL, 算 (i) 止损后当日顺向最大移动
     (ii) 是否回到原入场价 (iii) 与随机时点+随机方向基线比较 (iv) fwd_return_intraday 正值占比
  C. 入场时段 (killzone) 分桶: 笔数/净额/日均/日簇 t

用法: PYTHONPATH=. venv/bin/python scripts/smc_killzone_audit.py
"""
from __future__ import annotations

import glob
import json
import os
import random
import sqlite3
import statistics as st
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "ftseek_us.db")
BARS_1M = os.path.join(ROOT, "data", "replay_bars_1m")
ET = ZoneInfo("America/New_York")
ERA = ("trade_date>='2026-07-01' and coalesce(data_quality,'') in ('clean','real') "
       "and coalesce(source_type,'') not in ('POSITION_SYNC','MANUAL')")


def conn():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def _net_usd(row) -> float | None:
    """项目净额约定：pnl_net优先，否则毛盈亏减已知费用；费用未知不冒充净额。"""
    if row["pnl_net"] is not None:
        return float(row["pnl_net"])
    if row["realized_pnl"] is None or row["fees_est"] is None:
        return None
    return float(row["realized_pnl"]) - float(row["fees_est"])


def section_a():
    c = conn()
    rows = c.execute(f"""select mfe_pct, pnl_net, realized_pnl, fees_est, holding_hours
        from trade_records where exit_price>0 and {ERA} and exit_reason='SL_INITIAL'""").fetchall()
    net_values = [_net_usd(r) for r in rows]
    known_net = [x for x in net_values if x is not None]
    mfe = [r["mfe_pct"] for r in rows if r["mfe_pct"] is not None]
    print("== A. SL_INITIAL 画像 ==")
    print(f"n={len(rows)} net_known={len(known_net)} net={sum(known_net):+.0f} "
          f"mfe<0.3%={sum(1 for x in mfe if x < 0.3)}/{len(mfe)} "
          f"hold_h_min_median={st.median([r['holding_hours'] for r in rows if r['holding_hours'] is not None] or [0]):.2f}")
    if len(known_net) != len(rows):
        print(f"  net_unknown={len(rows) - len(known_net)} (未计入净额)")


def section_b():
    c = conn()
    # 注意: playbook_instructions 存在同一 decision_id 的重复行 (实测 1 例 row_kind 均 instruction),
    #   直接 join 会 fan-out (53→54 笔); 用标量子查询取一次, 不做 join。
    rows = c.execute(f"""select t.symbol, t.direction, t.trade_date, t.exit_time,
        t.entry_price, t.exit_price, t.pnl_net,
        (select max(p.fwd_return_intraday) from playbook_instructions p
           where p.decision_id=t.decision_id and p.decision_id<>'') fi
        from trade_records t
        where t.exit_price>0 and t.exit_reason='SL_INITIAL' and t.exit_time is not null and t.exit_time<>'' and """ + ERA.replace("trade_date", "t.trade_date")
        .replace("data_quality", "t.data_quality").replace("source_type", "t.source_type")).fetchall()
    fwd = [r["fi"] for r in rows if r["fi"] is not None]
    pos_close = sum(1 for x in fwd if x > 0)
    med_fwd = st.median(fwd) if fwd else 0
    covered, moves, to_entry = 0, [], 0
    for r in rows:
        f = os.path.join(BARS_1M, r["symbol"].replace(".", "_") + ".json")
        if not os.path.exists(f):
            continue
        bars = json.load(open(f))
        todays = [b for b in bars if b[0].startswith(r["trade_date"])]
        et = datetime.fromisoformat(r["exit_time"])
        if et.tzinfo is None:
            et = et.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        et = et.astimezone(ET)
        after = [b for b in todays if b[0][11:16] > et.strftime("%H:%M")]
        if not after:
            continue
        sgn = 1 if r["direction"] == "LONG" else -1
        ep, xp = r["entry_price"], r["exit_price"]
        if not ep or not xp or ep <= 0 or xp <= 0:
            continue
        covered += 1
        if sgn == 1:
            best = max(b[2] for b in after)
            mv = (best - xp) / xp * 100
            reach = (best - ep) / ep * 100
        else:
            best = min(b[3] for b in after)
            mv = (xp - best) / xp * 100
            reach = (ep - best) / ep * 100
        moves.append(mv)
        to_entry += 1 if reach >= 0 else 0
    print("\n== B. 止损后「狂飙」核对 ==")
    print(f"SL_INITIAL n={len(rows)} 有 fwd={len(fwd)} 收盘为正={pos_close}/{len(fwd)} "
          f"med_fwd={med_fwd:+.4f}")
    if covered:
        print(f"1m 覆盖={covered} 止损后顺向峰值≥1%={sum(1 for x in moves if x >= 1)}/{covered} "
              f"med峰值={st.median(moves):+.2f}% 回到入场价={to_entry}/{covered}")
    # 随机基线: 随机票/日/时点/方向
    random.seed(7)
    files = sorted(glob.glob(os.path.join(BARS_1M, "*.json")))
    base = []
    for f in random.sample(files, min(40, len(files))):
        byday = defaultdict(list)
        for b in json.load(open(f)):
            byday[b[0][:10]].append(b)
        for d in random.sample(list(byday), min(10, len(byday))):
            bs = byday[d]
            cand = [b for b in bs if "10:00" <= b[0][11:16] <= "15:00"]
            if len(cand) < 10:
                continue
            b0 = random.choice(cand)
            i = bs.index(b0)
            after = bs[i + 1:]
            if not after:
                continue
            if random.random() < 0.5:
                mv = (max(x[2] for x in after) - b0[4]) / b0[4] * 100
            else:
                mv = (b0[4] - min(x[3] for x in after)) / b0[4] * 100
            base.append(mv)
    if base:
        print(f"随机基线 n={len(base)} P(峰≥1%)={sum(1 for x in base if x >= 1) / len(base):.0%} "
              f"med={st.median(base):+.2f}%")
    else:
        print("随机基线 n=0 (无可用 1m 样本) — 无法比较")


def section_c():
    c = conn()
    rows = c.execute(f"""select entry_time, trade_date, pnl_net, realized_pnl, fees_est
        from trade_records where exit_price>0 and {ERA}""").fetchall()
    buckets = defaultdict(list)
    n_bad_time = n_net_unknown = 0
    for r in rows:
        net = _net_usd(r)
        if net is None:
            n_net_unknown += 1
            continue
        try:
            t = datetime.fromisoformat(r["entry_time"])
        except Exception:
            n_bad_time += 1
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        t = t.astimezone(ET)
        m = t.hour * 60 + t.minute
        if m < 240:
            continue
        if m < 570:
            b = "premarket(04:00-09:30)"
        elif m < 600:
            b = "open 09:30-10:00"
        elif m < 660:
            b = "10:00-11:00"
        elif m < 960:
            b = "11:00-16:00"
        else:
            b = "afterhours"
        buckets[b].append((r["trade_date"], net))
    print("\n== C. 入场时段 (killzone) ==")
    if n_bad_time:
        print(f"  (entry_time 不可解析跳过 {n_bad_time} 行)")
    if n_net_unknown:
        print(f"  (pnl_net及费用回推均不可得的 net_unknown={n_net_unknown} 行，未计入净额/日簇)")
    for b, v in sorted(buckets.items(), key=lambda x: -len(x[1])):
        days = defaultdict(float)
        for d, n in v:
            days[d] += n
        ds = list(days.values())
        m = st.mean(ds)
        sd = st.stdev(ds) if len(ds) > 1 else 0
        t = m / (sd / len(ds) ** 0.5) if sd else 0
        print(f"{b:22s} n={len(v):4d} net={sum(n for _, n in v):+8.0f} 日均={m:+7.1f} "
              f"t={t:+.2f} days={len(ds)}")


if __name__ == "__main__":
    section_a()
    section_b()
    section_c()
