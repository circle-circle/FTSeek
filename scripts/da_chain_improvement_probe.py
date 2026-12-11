#!/usr/bin/env python3
"""入场链路改进探针 (只读研究, 零交易行为变更)。

三个独立读数, 均为探索性研究, 不得据此建门/改参数:
  panel        — 用本地 404 只日K实测「面板扩样」的功效: sd_row / sd_day / 同日相关膨胀,
                 以及检出 30bps 与 10bps 所需交易日 (80% 功效, MDE=2.802·sd_day/√days)。
  invalidation — 用 stop_invalidation_audit.jsonl 的结构化触发器(收盘价口径)与实际结局做
                 paired Δ, 按 C15 四件纪律报 Σ/剔最大单笔/中位/赢亏笔数 + 误杀。
  factoric     — 给 claim_type 级 IC 补按日聚类 t 与 MDE (原产物是 pooled, 违宪章第9律)。

只读承诺: 所有 sqlite 连接 mode=ro; 只读本地 K 线缓存与影子 jsonl;
          唯一写入 = --out 指定的新报告文件 (拒绝覆盖既有文件)。
不接 cron / 不接服务 / 不改 config / 不写生产库。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sqlite3
import statistics as st
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
PROD = REPO / "data" / "ftseek_us.db"
SNAP = REPO / "data" / "signal_snapshots.db"
DAILY_DIR = REPO / "data" / "replay_bars_daily"
AUDIT = REPO / "data" / "shadow" / "stop_invalidation_audit.jsonl"
MDE_Z = 2.802  # 80% 功效, 双侧 5%


def ro(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(f"缺库: {path}")
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def load_daily() -> dict:
    out = {}
    for f in sorted(DAILY_DIR.glob("US_*.json")):
        sym = "US." + f.stem[3:]
        try:
            rows = json.loads(f.read_text())
        except Exception as exc:
            print(f"日K缓存读取失败 {f}: {exc}", file=sys.stderr)
            continue
        out[sym] = {r[0]: r[4] for r in rows if len(r) >= 5 and r[4]}
    return out


def _stats(xs):
    n = len(xs)
    if n < 2:
        return None
    m = st.mean(xs)
    sd = st.pstdev(xs)
    se = sd / math.sqrt(n)
    return {"n": n, "mean": m, "sd": sd, "se": se, "t": (m / se if se else None)}


def mode_panel(args) -> dict:
    """面板扩样功效 (2026-12-03 扩展到 P=400, R2 修正三处):
    1. 数据质量过滤: |ret|>50% 的坏行显式剔除并计数 (2026-09-24 US.CTNT
       +14,619% 单行把未过滤 sd_row 打到 3188bps, 全部读数被污染);
    2. P=400: 只用当日标的数 >= P 的日子, 精确抽 P (原中位守卫把 P=200/400
       静默跳过, 而全区间每日中位仅 111 只);
    3. 删除构造性退化读数 sd_day(全量): 全宇宙超额日均值恒等于 0 (减同一
       均值), 是假读数; 改报 sd_day(P)=P 行日均值实测 sd 与隐含同日相关。
    主口径 = 2026 窗口 (宇宙实际 ~400 只的时代); 全区间为次口径对照。
    """
    daily = load_daily()
    RET_CAP = 0.50          # 固定阈值: 日收益 |>50%| 视为坏行, 显式计数不静默
    ERA = "2026-01-01"      # 主口径起点 (2026 窗每日中位 ~393 只)
    rng = random.Random(20261203)
    out = {"n_symbols": len(daily), "ret_cap": RET_CAP, "seed": 20261203,
           "horizons": {}, "windows": ["2026 (主口径)", "full (对照)"]}
    for k in (1, 3, 5):
        all_days = sorted({d for s_ in daily.values() for d in s_})
        for win, lo in (("2026", ERA), ("full", "0000")):
            per_day, unis, bad_rows = {}, {}, []
            for i, d0 in enumerate(all_days):
                if d0 < lo or i + k >= len(all_days):
                    continue
                d1 = all_days[i + k]
                rets = {}
                for s_, px in daily.items():
                    if d0 in px and d1 in px and px[d0] > 0:
                        r = (px[d1] - px[d0]) / px[d0]
                        if abs(r) > RET_CAP:
                            bad_rows.append((d0, s_, round(r * 100, 1)))
                        else:
                            rets[s_] = r
                if len(rets) < 20:
                    continue
                uni = st.mean(rets.values())
                per_day[d0] = {s_: r - uni for s_, r in rets.items()}
                unis[d0] = uni  # 过滤后原始收益的等权日均值 = 市场日读数
            if not per_day:
                continue
            rows = [v for ex in per_day.values() for v in ex.values()]
            sd_row = st.pstdev(rows)
            p_days = [len(v) for v in per_day.values()]
            # 宇宙等权日均收益的日间 sd = 市场日噪声 (上下文读数, 已过滤)
            sd_mkt = st.pstdev(list(unis.values())) if len(unis) > 1 else None
            # 原始收益同日平均两两相关 (市场因子, 跨日估计: 符号×日矩阵的
            # pairwise 相关均值): 同宇宙超额把它消成负的 ~-1/(N-1);
            # 若 verdict 选股在同因子上聚簇, 正相关会回来 (随机抽样测不到),
            # 本表给的是随机面板的噪声下界
            try:
                import pandas as pd
                days_l = sorted(per_day)
                syms_l = sorted({s_ for ex in per_day.values() for s_ in ex})
                mat = pd.DataFrame(
                    {d0: {s_: per_day[d0].get(s_) for s_ in syms_l}
                     for d0 in days_l}).T
                raw = mat.add(pd.Series(unis), axis=0)  # excess + uni = 原始
                tri = raw.corr().values[np.triu_indices(len(syms_l), 1)]
                rho_raw = (float(np.nanmean(tri))
                           if np.isfinite(tri).any() else None)
            except Exception:
                rho_raw = None
            scaling = []
            for P in (20, 50, 100, 200, 400):
                dm = []
                for d0, ex in per_day.items():
                    if len(ex) < P:
                        continue          # 只用真有 >=P 只的日子, 不缩样本充数
                    pick = rng.sample(list(ex), P)
                    dm.append(st.mean([ex[s_] for s_ in pick]))
                if len(dm) < 10:
                    scaling.append({"P": P, "n_days": len(dm), "note": "可用日不足"})
                    continue
                sd_d = st.pstdev(dm)
                infl = sd_d * math.sqrt(P) / sd_row
                rho = (infl * infl - 1) / (P - 1) if P > 1 else None
                # 退化守卫: 样本占当日池 >95% 时, 样本均值≈基准本身 (同宇宙
                # 去均值构造), 无可检 edge, days 不得照印 0 充当读数
                pool_ratio = P / max(len(ex) for ex in per_day.values()) if per_day else 1.0
                if pool_ratio > 0.95:
                    scaling.append({
                        "P": P, "n_days": len(dm),
                        "sd_day_bps": round(sd_d * 1e4, 1),
                        "inflation": round(infl, 3),
                        "implied_same_day_rho": round(rho, 5),
                        "days_for_30bps": None, "days_for_10bps": None,
                        "note": "退化: 样本≈全宇宙, 均值即基准, 同宇宙口径下无可检 edge; "
                                "sd_day 仅是 1~4 只漏抽残差, 不是功效量"})
                    continue
                need30 = (MDE_Z * sd_d / 0.0030) ** 2
                need10 = (MDE_Z * sd_d / 0.0010) ** 2
                scaling.append({
                    "P": P, "n_days": len(dm),
                    "sd_day_bps": round(sd_d * 1e4, 1),
                    "inflation": round(infl, 3),
                    "implied_same_day_rho": round(rho, 5),
                    "days_for_30bps": round(need30, 1),
                    "days_for_10bps": round(need10, 1)})
            if win == "2026":
                print(f"\n== t+{k} 收盘→收盘, 减同日等权宇宙均值, 窗口 {win} (主口径) ==")
            else:
                print(f"\n== t+{k}, 窗口 full (对照, 每日中位仅 ~111 只) ==")
            print(f"  行 n={len(rows)} 独立日={len(per_day)} 每日标的中位={int(st.median(p_days))}"
                  f" 坏行(>|50%|)剔除={len(bad_rows)}")
            if bad_rows:
                print(f"  剔除样例: {sorted(bad_rows, key=lambda x: -abs(x[2]))[:3]}")
            print(f"  sd_row={sd_row*1e4:.1f}bps  市场日噪声sd={sd_mkt*1e4:.1f}bps"
                  + (f"  原始收益同日平均ρ={rho_raw:+.3f}" if rho_raw is not None else ""))
            for sc in scaling:
                if sc.get("days_for_30bps") is None:
                    print(f"  P={sc['P']:>3} n_days={sc['n_days']:4d} sd_day={sc['sd_day_bps']:6.1f}bps "
                          f"膨胀={sc['inflation']:5.3f} 隐含同日ρ={sc['implied_same_day_rho']:+.4f} "
                          f"[{sc.get('note', '')}]")
                else:
                    print(f"  P={sc['P']:>3} n_days={sc['n_days']:4d} sd_day={sc['sd_day_bps']:6.1f}bps "
                          f"膨胀={sc['inflation']:5.3f} 隐含同日ρ={sc['implied_same_day_rho']:+.4f} "
                          f"检出30bps需{sc['days_for_30bps']:7.1f}日 检出10bps需{sc['days_for_10bps']:8.1f}日")
            key = f"t+{k}" if win == "2026" else f"t+{k}_full"
            out["horizons"][key] = {
                "n_rows": len(rows), "n_days": len(per_day),
                "p_median": int(st.median(p_days)),
                "sd_row_bps": round(sd_row * 1e4, 2),
                "sd_market_day_bps": round(sd_mkt * 1e4, 2) if sd_mkt else None,
                "raw_same_day_avg_rho": round(rho_raw, 4) if rho_raw is not None else None,
                "bad_rows_excluded": len(bad_rows),
                "bad_rows_sample": sorted(bad_rows, key=lambda x: -abs(x[2]))[:5],
                "scaling": scaling,
            }
    return out


def mode_invalidation(args) -> dict:
    con = ro(PROD)
    daily = load_daily()
    rows = [json.loads(l) for l in AUDIT.read_text().splitlines() if l.strip()]
    recs = []
    skip = {"no_instruction": 0, "no_trade": 0, "no_trigger": 0, "no_bars": 0}
    for r in rows:
        trig = r.get("trigger") or {}
        if not trig.get("value"):
            skip["no_trigger"] += 1
            continue
        q = con.execute("SELECT decision_id FROM playbook_instructions WHERE date=? AND id=?",
                        (r["date"], r["instruction_id"])).fetchone()
        if not q:
            skip["no_instruction"] += 1
            continue
        t = con.execute(
            "SELECT symbol,direction,quantity,entry_price,entry_time,exit_time,pnl_net,fees_est "
            "FROM trade_records WHERE decision_id=? AND exit_price>0 AND pnl_net IS NOT NULL "
            "AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')='' LIMIT 1",
            (q[0],)).fetchone()
        if not t:
            skip["no_trade"] += 1
            continue
        sym = t["symbol"]
        px = daily.get(sym)
        if not px:
            skip["no_bars"] += 1
            continue
        entry_day = t["entry_time"][:10]
        exit_day = (t["exit_time"] or "")[:10]
        deadline = trig.get("deadline") or "9999-12-31"
        op = trig.get("operator") or "<"
        val = float(trig["value"])
        hit_day, hit_px = None, None
        for d in sorted(px):
            if d <= entry_day or d > deadline:
                continue
            if exit_day and d > exit_day:
                break  # 实际已先平仓, 反事实不可执行
            c = px[d]
            if (op == "<" and c < val) or (op == ">" and c > val) or (op == "<=" and c <= val) or (op == ">=" and c >= val):
                hit_day, hit_px = d, c
                break
        long_ = t["direction"] in ("BUY", "LONG")
        sgn = 1 if long_ else -1
        qty = t["quantity"] or 0
        fees = t["fees_est"] or 0.0
        if hit_px is None:
            cf_net = t["pnl_net"]
            state = "未触发或实际先出"
        else:
            cf_net = sgn * (hit_px - t["entry_price"]) * qty - fees
            state = "触发"
        recs.append({"symbol": sym, "date": r["date"], "cls": r["classification"],
                     "state": state, "hit_day": hit_day, "actual": t["pnl_net"],
                     "cf": cf_net, "delta": cf_net - t["pnl_net"], "fees": fees})
    print(f"审计 {len(rows)} 行 → 可配对 {len(recs)} 笔; 跳过 {skip}")

    def four(seg, label):
        if not seg:
            print(f"  {label}: n=0")
            return None
        d = sorted(x["delta"] for x in seg)
        s = sum(d)
        ex_max = s - d[-1]
        ex_min = s - d[0]
        pos = sum(1 for x in d if x > 0)
        neg = sum(1 for x in d if x < 0)
        fired = [x for x in seg if x["state"] == "触发"]
        miskill = sum(1 for x in fired if x["actual"] > 0 and x["delta"] < 0)
        helped = sum(1 for x in fired if x["actual"] <= 0 and x["delta"] > 0)
        res = {"label": label, "n": len(seg), "n_fired": len(fired),
               "sum_delta": round(s, 2), "sum_ex_largest": round(ex_max, 2),
               "sum_ex_smallest": round(ex_min, 2), "median_delta": round(st.median(d), 2),
               "n_better": pos, "n_worse": neg,
               "miskill_winners": miskill, "saved_losers": helped}
        print(f"  {label}: n={len(seg)} 触发={len(fired)} ΣΔ={s:+.2f} 剔最大={ex_max:+.2f} "
              f"剔最小={ex_min:+.2f} 中位={st.median(d):+.2f} 更优{pos}/更差{neg} "
              f"误杀赢家={miskill} 救回亏损={helped}")
        return res

    print("\n== paired Δ (cf=结构化收盘价触发器当日收盘出场, 费沿用实际 fees_est) ==")
    blocks = [four(recs, "全部")]
    for c in ("invalidation_before_stop", "stop_before_invalidation", "aligned"):
        blocks.append(four([x for x in recs if x["cls"] == c], c))
    fired = [x for x in recs if x["state"] == "触发"]
    blocks.append(four(fired, "仅实际触发者"))
    return {"n_audit": len(rows), "n_paired": len(recs), "skipped": skip,
            "blocks": [b for b in blocks if b],
            "note": "cf 用日K收盘价近似 EOD 成交, 无队列/滑点建模; 费沿用实际 fees_est; 探索性读数, 不建门"}


def mode_factoric(args) -> dict:
    if not SNAP.exists():
        return {"error": f"缺 {SNAP}"}
    con = ro(SNAP)
    cols = [r[1] for r in con.execute("PRAGMA table_info(signal_snapshots)")]
    print("signal_snapshots 列:", cols)
    sample = con.execute("SELECT * FROM signal_snapshots LIMIT 1").fetchone()
    if sample:
        print("样例行:", {k: str(sample[k])[:90] for k in sample.keys()})
    return {"columns": cols}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["panel", "invalidation", "factoric"])
    ap.add_argument("--since", default="2026-09-01", help="panel 窗口起始日 (默认 2026-09-01)")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    fn = {"panel": mode_panel, "invalidation": mode_invalidation, "factoric": mode_factoric}[a.mode]
    res = fn(a)
    res = {"mode": a.mode, "generated_at": datetime.now().isoformat(timespec="seconds"),
           "read_only": True, "result": res}
    if a.out:
        p = Path(a.out)
        if p.exists():
            print(f"拒绝覆盖既有文件: {p}", file=sys.stderr)
            return 2
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1))
        print(f"\n报告已写: {p}")
    else:
        print("\n" + json.dumps(res, ensure_ascii=False)[:400])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())