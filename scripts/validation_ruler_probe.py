#!/usr/bin/env python3
"""验证层尺子修复探针 (只读研究, 零交易行为变更)。

两个读数:
  factoric — 只保留真正被闸门消费的 23 个 taxonomy 因子 (清掉漏过黑名单的结构键),
             补按日聚类 t / MDE80 / CI80 / 最大单日占比, 并按 era 与模型 cohort 切分。
             不改 scripts/factor_ic_backfill.py, 不改 factor_ic_latest.json。
  power    — 把面板功效表按同日相关 ρ 做敏感性放大: 随机面板是噪声下界,
             真实选股若因子聚簇, 所需交易日按 (1+(P-1)ρ) 放大。

只读承诺: sqlite mode=ro; 唯一写入 = --out 指定的新报告 (拒绝覆盖)。
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from app.core.paths import get_trade_records_db_for_arm  # noqa: E402

SNAP = REPO / "data" / "signal_snapshots.db"
MDE_Z = 2.802

# 与 app/playbook/condition_taxonomy.py 逐字一致 (闸门实际消费面)
BULLISH = {"insider_cluster_buy", "insider_net_buy", "macd_golden_cross", "ma_golden_cross",
           "news_positive", "sentiment_bullish", "earnings_beat_streak", "revenue_growth_high",
           "roe_high", "post_earnings_momentum", "near_52w_high", "bollinger_upper", "rsi_oversold"}
BEARISH = {"insider_net_sell", "macd_dead_cross", "ma_dead_cross", "news_negative",
           "sentiment_bearish", "below_ma20", "below_ma50", "near_52w_low",
           "bollinger_lower", "rsi_overbought"}
TAXONOMY = BULLISH | BEARISH
_STRUCT_KEYS = {"rubric_score", "rubric_shadow", "evidence_checklist", "self_tier", "verdict",
                "info_channel", "scan_price", "backfilled", "bucket_reason", "debate_outcome",
                "gate_decision", "position_size_hint", "quality_score", "signal_scores", "strategy_type"}


def _extract_factors(raw):
    """逐字复刻 factor_ic_backfill.py:100-131, 保证行集与原产物一致。"""
    out = []
    if isinstance(raw, list):
        for f in raw:
            if isinstance(f, str):
                if len(f) <= 80:
                    out.append(f)
            elif isinstance(f, dict):
                ct = f.get("claim_type") or f.get("source_type")
                if ct:
                    out.append(ct)
    elif isinstance(raw, dict):
        if "claims" in raw or "conditions" in raw:
            for c in (raw.get("conditions") or []):
                if isinstance(c, str):
                    out.append(c)
            for cl in (raw.get("claims") or []):
                if isinstance(cl, dict):
                    ct = cl.get("claim_type") or cl.get("source_type")
                    if ct:
                        out.append(ct)
        else:
            for k, v in raw.items():
                if not isinstance(k, str) or k in _STRUCT_KEYS:
                    continue
                if isinstance(v, (str, bool, int, float)) and v:
                    out.append(k)
    return list(dict.fromkeys(out))


def _rank(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def _spearman(a, b):
    if len(a) < 3:
        return None
    ra, rb = _rank(a), _rank(b)
    ma, mb = st.mean(ra), st.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return num / den if den else None


def _tcrit80(df):
    tab = [(1, 3.078), (2, 1.886), (3, 1.638), (4, 1.533), (5, 1.476), (6, 1.440),
           (7, 1.415), (8, 1.397), (9, 1.383), (10, 1.372), (12, 1.356), (15, 1.341),
           (20, 1.325), (25, 1.316), (30, 1.310), (40, 1.303), (60, 1.296), (120, 1.289)]
    if df <= 0:
        return None
    for d, t in tab:
        if df <= d:
            return t
    return 1.282


def _cluster(vals_by_day):
    days = sorted(vals_by_day)
    dm = [st.mean(vals_by_day[d]) for d in days]
    D = len(dm)
    if D < 2:
        return None
    m = st.mean(dm)
    se = st.pstdev(dm) / math.sqrt(D)
    tc = _tcrit80(D - 1)
    return {"D": D, "mean_bps": m * 1e4, "se_bps": se * 1e4,
            "t_day": (m / se if se else None),
            "ci80_bps": [(m - tc * se) * 1e4, (m + tc * se) * 1e4] if tc else None,
            "mde80_bps": 2 * tc * se * 1e4 if tc else None}


def mode_factoric(args):
    if not SNAP.exists():
        raise SystemExit(f"缺库 {SNAP}")
    con = sqlite3.connect(f"file:{SNAP}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT trade_date, direction, strength, fwd_ret_t1, alpha_t1, factors_json "
        "FROM signal_snapshots WHERE fwd_ret_t1 IS NOT NULL AND factors_json IS NOT NULL "
        "AND direction IN ('LONG','SHORT')").fetchall()
    print(f"原始信号行 {len(rows)}")
    hits = defaultdict(list)
    dropped = defaultdict(int)
    for r in rows:
        try:
            raw = json.loads(r["factors_json"])
        except Exception as exc:
            print(f"factors_json 解析失败，跳过该行: {exc}", file=sys.stderr)
            continue
        for f in _extract_factors(raw):
            if f not in TAXONOMY:
                dropped[f] += 1
                continue
            alpha = r["alpha_t1"] if r["alpha_t1"] is not None else r["fwd_ret_t1"]
            hits[f].append({"day": r["trade_date"], "strength": r["strength"],
                            "fwd": r["fwd_ret_t1"], "alpha": alpha, "dir": r["direction"]})
    print(f"taxonomy 因子 {len(hits)}/23 有命中; 非 taxonomy 键 {len(dropped)} 种被剔除")
    top = sorted(dropped.items(), key=lambda kv: -kv[1])[:8]
    print("被剔结构键样例:", top)

    def block(seg, label):
        if len(seg) < 3:
            return {"label": label, "n": len(seg), "verdict": "不可测(n<3)"}
        days = defaultdict(list)
        for x in seg:
            days[x["day"]].append(x["alpha"])
        cl = _cluster(days)
        ic = _spearman([x["strength"] for x in seg], [x["fwd"] for x in seg])
        mx = max(len(v) for v in days.values()) / len(seg)
        out = {"label": label, "n": len(seg), "pooled_ic": round(ic, 4) if ic is not None else None,
               "max_day_share": round(mx, 3)}
        if cl:
            out.update({k: (round(v, 3) if isinstance(v, float) else
                            [round(z, 2) for z in v] if isinstance(v, list) else v)
                        for k, v in cl.items()})
            if cl["t_day"] is not None and cl["mde80_bps"]:
                sig = abs(cl["t_day"]) >= 2
                pow_ok = abs(cl["mean_bps"]) >= cl["mde80_bps"]
                out["verdict"] = ("显著且效应≥MDE" if sig and pow_ok else
                                  "名义显著但效应<MDE(功效不足)" if sig else
                                  "不可分辨")
            else:
                out["verdict"] = "不可测"
        return out

    res = {}
    print(f"\n{'因子':24s} {'n':>5s} {'D':>4s} {'pooledIC':>9s} {'日均bps':>9s} {'t_day':>7s} {'MDE80':>7s} 判定")
    for f in sorted(hits, key=lambda k: -len(hits[k])):
        seg = hits[f]
        b = block(seg, "全窗")
        res[f] = {"all": b}
        for lab, lo, hi in (("era_pre0701", "0000", "2026-06-30"),
                            ("era_post0701", "2026-07-01", "9999"),
                            ("model_pre1117", "0000", "2026-11-16"),
                            ("model_post1117", "2026-11-17", "9999")):
            sub = [x for x in seg if lo <= x["day"] <= hi]
            res[f][lab] = block(sub, lab)
        print(f"{f:24s} {b.get('n',0):5d} {b.get('D',0) or 0:4d} "
              f"{b.get('pooled_ic') if b.get('pooled_ic') is not None else float('nan'):9.4f} "
              f"{b.get('mean_bps',float('nan')):9.1f} {b.get('t_day') or float('nan'):7.2f} "
              f"{b.get('mde80_bps') or float('nan'):7.1f} {b.get('verdict','')}")
    return {"n_signal_rows": len(rows), "n_taxonomy_hits": len(hits),
            "dropped_non_taxonomy_keys": dict(sorted(dropped.items(), key=lambda kv: -kv[1])),
            "factors": res}


def mode_power(args):
    """随机面板功效是下界; 按同日相关 ρ 放大所需交易日。"""
    rho_bar = 0.111  # scorer-build 实测原始收益同日平均相关 (2026 窗)
    base = {  # t+1, 随机面板实测 (data/reports/da_panel_power_2026-12-03.json)
        20: (104.4, 940.0), 50: (31.3, 281.3), 100: (13.2, 119.1), 200: (4.2, 38.1)}
    print(f"原始收益同日平均 ρ̄={rho_bar} (随机面板隐含 ρ≈-0.0025 是构造产物)")
    print(f"{'P':>5s} {'ρ=0(下界)':>18s} {'ρ=0.05':>18s} {'ρ=0.111':>18s}")
    out = {}
    for P, (d30, d10) in base.items():
        row = {}
        for rho in (0.0, 0.05, rho_bar):
            f = 1 + (P - 1) * rho
            row[rho] = (round(d30 * f, 1), round(d10 * f, 1))
        out[P] = row
        print(f"{P:5d} {str(row[0.0]):>18s} {str(row[0.05]):>18s} {str(row[rho_bar]):>18s}")
    print("\n单位: (检出30bps所需日, 检出10bps所需日); 放大因子 = 1+(P-1)ρ")
    return {"rho_bar_measured": rho_bar, "base_random_panel_t1": base,
            "inflated_days": {str(k): {str(r): v for r, v in row.items()} for k, row in out.items()},
            "note": "随机面板为噪声下界; 真实选股因子聚簇时按此放大, ρ 需由 verdict×收益配对面板实测"}


def mode_panelvar(args):
    """直接测「面板日均超额收益」的日间 sd, 不经相关系数推算。

    基准 = 当日宇宙中**不属于面板**的标的等权均值 (补集, 与面板不相交) ⇒ 消除
    「减同一均值」的零和构造产物。随机面板与真实 DA 面板各测一遍。
    所需交易日 = (2.802·sd_day / 目标效应)^2, 80% 功效双侧 5%。
    """
    import random
    from collections import defaultdict as dd
    daily = {}
    ddir = REPO / "data" / "replay_bars_daily"
    for f in sorted(ddir.glob("US_*.json")):
        try:
            rows = json.loads(f.read_text())
        except Exception as exc:
            print(f"日K缓存读取失败 {f}: {exc}", file=sys.stderr)
            continue
        daily["US." + f.stem[3:]] = {r[0]: r[4] for r in rows if len(r) >= 5 and r[4]}
    all_days = sorted({d for s in daily.values() for d in s})
    days = [d for d in all_days if d >= args.since]
    RET_CAP = 0.50
    rng = random.Random(20261203)
    out = {"since": args.since, "n_symbols": len(daily), "ret_cap": RET_CAP, "horizons": {}}

    def day_rets(d0, d1):
        r = {}
        for s, px in daily.items():
            if d0 in px and d1 in px and px[d0] > 0:
                v = (px[d1] - px[d0]) / px[d0]
                if abs(v) <= RET_CAP:
                    r[s] = v
        return r

    con = sqlite3.connect(f"file:{get_trade_records_db_for_arm('sim')}?mode=ro", uri=True)
    da = dd(set)
    for d, sym in con.execute(
            "SELECT date, symbol FROM playbook_instructions WHERE decision_id LIKE 'DA-%'"):
        if d:
            da[d].add(sym)

    for k in (1, 5):
        pairs = [(days[i], days[i + k]) for i in range(len(days) - k)]
        rets_by_day = {d0: day_rets(d0, d1) for d0, d1 in pairs}
        rets_by_day = {d: r for d, r in rets_by_day.items() if len(r) >= 60}
        res = {"n_days": len(rets_by_day)}
        print(f"\n== t+{k} | 窗 {args.since}+ | 可用日 {len(rets_by_day)} | 基准=面板补集 ==")

        # A. 真实 DA 面板
        dm_exc, dm_raw, ns = [], [], []
        for d, r in rets_by_day.items():
            panel = [s for s in da.get(d, ()) if s in r]
            if len(panel) < 5:
                continue
            comp = [v for s, v in r.items() if s not in set(panel)]
            if len(comp) < 30:
                continue
            b = st.mean(comp)
            dm_exc.append(st.mean([r[s] - b for s in panel]))
            dm_raw.append(st.mean([r[s] for s in panel]))
            ns.append(len(panel))
        if len(dm_exc) > 2:
            sd_e, sd_r = st.pstdev(dm_exc), st.pstdev(dm_raw)
            res["actual_da_panel"] = {
                "n_days": len(dm_exc), "panel_size_median": int(st.median(ns)),
                "mean_excess_bps": round(st.mean(dm_exc) * 1e4, 2),
                "sd_day_excess_bps": round(sd_e * 1e4, 2),
                "sd_day_raw_bps": round(sd_r * 1e4, 2),
                "days_for_30bps": round((MDE_Z * sd_e / 0.0030) ** 2, 1),
                "days_for_10bps": round((MDE_Z * sd_e / 0.0010) ** 2, 1)}
            a = res["actual_da_panel"]
            print(f"  真实DA面板: 日数={a['n_days']} 名数中位={a['panel_size_median']} "
                  f"日均超额={a['mean_excess_bps']:+.1f}bps sd_day={a['sd_day_excess_bps']:.1f}bps "
                  f"(原始 sd={a['sd_day_raw_bps']:.1f})")
            print(f"    检出30bps需 {a['days_for_30bps']} 日 | 检出10bps需 {a['days_for_10bps']} 日")
        else:
            res["actual_da_panel"] = {"n_days": len(dm_exc), "verdict": "不可测(独立日<3)"}
            print(f"  真实DA面板: 独立日 {len(dm_exc)} <3, 不可测")

        # B. 随机面板 (补集基准, 无零和构造)
        scaling = []
        for P in (20, 50, 100, 200):
            sds, means = [], []
            for _ in range(30):
                dm = []
                for d, r in rets_by_day.items():
                    if len(r) < P + 50:
                        continue
                    pick = rng.sample(list(r), P)
                    ps = set(pick)
                    b = st.mean([v for s, v in r.items() if s not in ps])
                    dm.append(st.mean([r[s] - b for s in pick]))
                if len(dm) > 2:
                    sds.append(st.pstdev(dm))
                    means.append(st.mean(dm))
            if not sds:
                continue
            sd_d = st.mean(sds)
            row = {"P": P, "sd_day_bps": round(sd_d * 1e4, 2),
                   "days_for_30bps": round((MDE_Z * sd_d / 0.0030) ** 2, 1),
                   "days_for_10bps": round((MDE_Z * sd_d / 0.0010) ** 2, 1)}
            scaling.append(row)
            print(f"  随机P={P:>3}: sd_day={row['sd_day_bps']:6.1f}bps "
                  f"30bps需{row['days_for_30bps']:7.1f}日 10bps需{row['days_for_10bps']:8.1f}日")
        res["random_panel_complement_benchmark"] = scaling
        out["horizons"][f"t+{k}"] = res
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["factoric", "power", "panelvar"])
    ap.add_argument("--since", default="2026-01-01")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    fn = {"factoric": mode_factoric, "power": mode_power, "panelvar": mode_panelvar}[a.mode]
    res = {"mode": a.mode, "generated_at": datetime.now().isoformat(timespec="seconds"),
           "read_only": True, "result": fn(a)}
    if a.out:
        p = Path(a.out)
        if p.exists():
            print(f"拒绝覆盖既有文件: {p}", file=sys.stderr)
            return 2
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1))
        print(f"\n报告已写: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())