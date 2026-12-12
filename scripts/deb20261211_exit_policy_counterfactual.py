"""DEB-20261211 出场政策级反事实 (从入场起算) — 只读, 描述性, 非毕业门。

## 为什么要它
`deb20261211_post_exit_path_ruler.py` 的 L3 只在 **SL_BREAKEVEN/SL_TRAIL_LOCK 子集**
(142 笔"早出场赢家") 上比较「持有更久 vs 真实出场」。该子集是**按结果筛选**的:
能被保本线/锁利线收走的仓, 本身就是入场后先朝有利方向走的仓。所以那一份读数回答的是
「早出场留下了什么」, **不能**回答「换一套出场政策整体是否更好」——后者必须回到
全部已成交指令, 并让对照政策**从入场时点**起算, 与真实出场发生在哪无关。

本脚本补这一问。三条预注册固定政策 (读数前写死, 不得事后增删):
  P1_EOD_ENTRY   从入场持有到**入场当日**收盘 (不隔夜)。
  P2_1R_SL_3D    从入场持有到 +1R 或初始 SL (先到者), 上限 3 个交易日; 跳空按开盘价承接。
  P3_1R_SL_EOD   同 P2 但只在入场当日内判定, 未触则当日收盘平 (不隔夜)。
P1/P3 之所以要单列: OVERNIGHT_GAP_STOP 是 11 月以来均 −1.145R 的最大单一失血桶,
「根本不隔夜」是一个真实存在的替代方案, 不能只测「多拿一会儿」。

## 口径 (硬约束)
  ① 1R 与止损一律用 DB `stop_loss` (初始止损), **不是**实盘生效线——实盘可能被
     early_tight_sl 收到 1~2.5%。因此 P2/P3 的亏损腿是 1R, 而真实 SL_INITIAL 腿常只有
     0.25~0.5R; 这是「固定 1R 政策」的定义, 不是对现役紧 SL 的复现。
  ② 成本: 沿用该笔自身往返费 (fees_est, 同名义额) + 反事实出场腿 3bps 不利滑点
     (同 be_tp_grid_20261106)。**未建模**: 多日空头借券/融资 ⇒ P2 对空头偏乐观。
  ③ 缺 bar 一律剔除, 绝不填 0; 覆盖 <60% ⇒ INCONCLUSIVE_COVERAGE。
  ④ K 线对成交价有未定位偏差 ±13bps/笔 (DEB-20261210-nightly-100 §8, t=4.23):
     |配对差均值| < 13bps/笔 一律记「偏差内不可判」。
  ⑤ 只含**已成交且已平仓**的指令。未成交集不参与 (C9: 未成交前瞻收益不可变现,
     不得用于改变入场/出场定价)。
  ⑥ 逐日原始价文件优先 (与成交原值逐字一致), 回退全史 QFQ 并逐笔记 bar_basis。

## 预注册读数规则 (运行前写死)
W0 覆盖门: 有 bar 的笔数 / cohort < 60% ⇒ INCONCLUSIVE_COVERAGE, 只报缺口。
W1 每条政策并列: 配对差 (政策净额 − 真实净额) 的 n / 均值 / 中位 / 胜率 / 日聚类 t /
   剔 top3 均值 / bps per trade。
W2 「值得另立 RFC」须同时满足: 配对差均值 > 0 且剔 top3 > 0 且日聚类 t > 2 且
   |bps| ≥ 13 (在 K 线偏差带外)。四条缺一即记「不优于现役」。
W3 本脚本**不授权**改任何出场参数 (C1 冻结红线), 不是毕业门, 不注册影子、不加 cron、
   不重启、不写生产表。唯一落盘 = --out 报告。
W4 P1/P2/P3 **不是**现役退出引擎的等价替代: 它们不含 DEAD_SIGNAL_EXIT / PRE_CLOSE_EXIT /
   MFE_STALL / 早期紧 SL / 分段锁利。读数含义是「固定目标-止损持有 vs 自适应引擎」,
   不是「用这条规则替换引擎」。

用法:
  PYTHONPATH=. ./venv/bin/python scripts/deb20261211_exit_policy_counterfactual.py \
      [--from 2026-11-01] [--to 2026-12-11] [--out data/reports/deb20261211_exit_policy_counterfactual.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3
import statistics as st
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deb20261211_post_exit_path_ruler as R  # noqa: E402  复用 bar 载入/统计口径

ET = R.ET
DATA = R.DATA
SLIP_BPS = R.SLIP_BPS
KBAR_BIAS_BPS = R.KBAR_BIAS_BPS
COVERAGE_GATE = 0.60
MAX_SESSIONS = 3

SENT: dict[str, list] = collections.defaultdict(list)


def load_all_executed(db: str, start: str, end: str):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    q = """SELECT pi.id, pi.date, pi.symbol, pi.direction, pi.exit_reason, pi.execution_time,
                  pi.exit_time, pi.execution_price, pi.exit_price, pi.stop_loss, pi.position_size,
                  pi.risk_amount, pi.pnl, pi.atr_pct, pi.vol_bucket,
                  tr.id AS tr_id, tr.fees_est, tr.pnl_net, tr.entry_price AS tr_entry
           FROM playbook_instructions pi
           LEFT JOIN trade_records tr
             ON tr.trade_date = pi.date AND tr.symbol = pi.symbol
            AND tr.direction = CASE pi.direction WHEN 'BUY' THEN 'LONG' ELSE 'SHORT' END
            AND ABS(tr.entry_price - pi.execution_price) <= pi.execution_price * 0.005
           WHERE pi.date >= ? AND pi.date < ? AND pi.executed = 1
           ORDER BY pi.date, pi.symbol"""
    raw = [dict(r) for r in con.execute(q, (start, end))]
    con.close()
    best: dict[int, dict] = {}
    for r in raw:
        cur = best.get(r["id"])
        if cur is None:
            best[r["id"]] = r
            continue
        if r["tr_id"] is None:
            continue
        if cur["tr_id"] is None or (abs(r["tr_entry"] - r["execution_price"])
                                    < abs(cur["tr_entry"] - cur["execution_price"])):
            best[r["id"]] = r
    out = []
    for r in sorted(best.values(), key=lambda x: (x["date"], x["symbol"])):
        if r["exit_price"] is None or r["execution_price"] is None:
            SENT["still_open_or_no_fill"].append(f"{r['date']} {r['symbol']}")
            continue
        if not r["stop_loss"]:
            SENT["no_initial_sl"].append(f"{r['date']} {r['symbol']}")
            continue
        net = r["pnl_net"] if r["pnl_net"] is not None else r["pnl"]
        out.append({
            "date": r["date"], "symbol": r["symbol"],
            "dir": "SHORT" if r["direction"] == "SELL_SHORT" else "LONG",
            "reason": r["exit_reason"] or "OPEN",
            "entry": float(r["execution_price"]), "exit": float(r["exit_price"]),
            "sl": float(r["stop_loss"]), "qty": float(r["position_size"] or 0),
            "risk": r["risk_amount"], "net": float(net or 0),
            "fee": float(r["fees_est"]) if r["fees_est"] is not None else None,
            "atr_pct": (float(r["atr_pct"]) * 100) if r["atr_pct"] else None,
            "vol_bucket": r["vol_bucket"],
            "entry_dt": R._et_naive(r["execution_time"]),
        })
    return out


def _net(r, px):
    short = r["dir"] == "SHORT"
    px_sl = px * (1 + SLIP_BPS / 1e4) if short else px * (1 - SLIP_BPS / 1e4)
    gross = (r["entry"] - px_sl) * r["qty"] if short else (px_sl - r["entry"]) * r["qty"]
    return round(gross - (r["fee"] or 0.0), 2)


def _levels(r):
    sl_pct = abs(R._pct(r["sl"], r["entry"]))
    r1 = r["entry"] * (1 - sl_pct / 100) if r["dir"] == "SHORT" else r["entry"] * (1 + sl_pct / 100)
    return sl_pct, r1


def scan_from_entry(r, sessions, max_sessions):
    """从入场时点向后扫; 返回 (why, px, sessions_used, gap)。"""
    short = r["dir"] == "SHORT"
    _sl_pct, r1 = _levels(r)
    start = r["entry_dt"].strftime("%Y-%m-%d %H:%M:%S")
    used = 0
    for day, bars in sessions[:max_sessions]:
        used += 1
        seq = [b for b in bars if b[0] > start]
        for b in seq:
            o, h, l = b[1], b[2], b[3]
            if short:
                if o >= r["sl"]:
                    return "SL_GAP", o, used, True
                if o <= r1:
                    return "R1_GAP", o, used, True
                hit_sl, hit_r1 = h >= r["sl"], l <= r1
            else:
                if o <= r["sl"]:
                    return "SL_GAP", o, used, True
                if o >= r1:
                    return "R1_GAP", o, used, True
                hit_sl, hit_r1 = l <= r["sl"], h >= r1
            if hit_sl and hit_r1:
                SENT["ambiguous_same_bar"].append(f"{r['date']} {r['symbol']} {day}")
                return "SL_AMBIGUOUS", r["sl"], used, False
            if hit_sl:
                return "SL", r["sl"], used, False
            if hit_r1:
                return "R1", r1, used, False
    last = sessions[used - 1][1][-1][4]
    return "TIMEOUT", last, used, False


def paired(recs, key):
    pairs = [(x[key] - x["actual_net"], x["date"]) for x in recs if x.get(key) is not None]
    if not pairs:
        return {"n": 0}
    vals = sorted(v for v, _ in pairs)
    keep = sorted(range(len(pairs)), key=lambda i: -abs(pairs[i][0]))[3:]
    rest = [pairs[i][0] for i in keep]
    notional = sum(x["notional"] for x in recs if x.get(key) is not None)
    avg_notional = notional / len(pairs) if notional else 0
    mean = st.mean(vals)
    s = R.day_cluster(pairs)
    s.setdefault("mean", round(mean, 4))
    s.setdefault("median", round(st.median(vals), 4))
    bps = mean / avg_notional * 1e4 if avg_notional else None
    s.update({
        "sum_usd": round(sum(vals), 2),
        "mean_excl_top3": round(st.mean(rest), 4) if rest else None,
        "mean_bps_per_trade": round(bps, 2) if bps is not None else None,
        "within_kbar_bias": (abs(bps) < KBAR_BIAS_BPS) if bps is not None else None,
        "policy_net_sum": round(sum(x[key] for x in recs if x.get(key) is not None), 2),
        "actual_net_sum": round(sum(x["actual_net"] for x in recs if x.get(key) is not None), 2),
    })
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DATA / "ftseek_us.db"))
    ap.add_argument("--from", dest="start", default="2026-11-01")
    ap.add_argument("--to", dest="end", default="2026-12-11")
    ap.add_argument("--out", default=str(DATA / "reports" / "deb20261211_exit_policy_counterfactual.json"))
    args = ap.parse_args()
    now_et = datetime.now(ET).replace(tzinfo=None)

    rows = load_all_executed(args.db, args.start, args.end)
    recs = []
    basis_mix = collections.Counter()
    for r in rows:
        if not r["entry_dt"] or not r["qty"]:
            SENT["no_entry_ts"].append(f"{r['date']} {r['symbol']}")
            continue
        day = r["entry_dt"].strftime("%Y-%m-%d")
        bars, basis = R.day_bars(r["symbol"], day)
        if not bars:
            SENT["no_bars"].append(f"{r['date']} {r['symbol']}")
            continue
        if bars[-1][0] < f"{day} 15:59:00":
            SENT["day_bars_truncated"].append(f"{r['date']} {r['symbol']} last={bars[-1][0]}")
            continue
        if day == now_et.strftime("%Y-%m-%d") and now_et.hour < 16:
            SENT["partial_day"].append(f"{r['date']} {r['symbol']}")
            continue
        basis_mix[basis] += 1
        sessions = [(day, bars)]
        fd = R.full_days(r["symbol"])
        for d in sorted(x for x in fd if x > day)[:MAX_SESSIONS - 1]:
            b2, _ = R.day_bars(r["symbol"], d)
            if b2:
                sessions.append((d, b2))

        why1, px1, _u1, _g1 = scan_from_entry(r, sessions, 1)
        rec = {"date": r["date"], "symbol": r["symbol"], "dir": r["dir"], "reason": r["reason"],
               "vol_bucket": r["vol_bucket"], "actual_net": r["net"],
               "notional": round(r["entry"] * r["qty"], 2), "bar_basis": basis,
               # P1 = 无条件持有到入场当日收盘 (不设止损/目标), 取当日末根 bar 收盘
               "p1_net": _net(r, bars[-1][4]), "p1_why": "EOD_FORCED"}
        if len(sessions) == MAX_SESSIONS:
            why2, px2, u2, g2 = scan_from_entry(r, sessions, MAX_SESSIONS)
            rec.update(p2_net=_net(r, px2), p2_why=why2, p2_sessions=u2, p2_gap=g2)
        else:
            SENT["p2_horizon_truncated"].append(f"{r['date']} {r['symbol']} sessions={len(sessions)}")
        # P3 = 当日内 +1R/SL, 未触则收盘平 (与 P1 同一扫描上限, 但触线优先)
        why3, px3, _u3, _g3 = scan_from_entry(r, sessions, 1)
        rec.update(p3_net=_net(r, px3), p3_why=why3)
        recs.append(rec)

    n_cohort = len(rows)
    report = {"meta": {"window": [args.start, args.end], "slip_bps": SLIP_BPS,
                       "kbar_bias_bps": KBAR_BIAS_BPS, "coverage_gate": COVERAGE_GATE,
                       "max_sessions": MAX_SESSIONS,
                       "generated_et": now_et.isoformat(timespec="seconds"),
                       "verdict_class": "DESCRIPTIVE_ONLY",
                       "policies": {"P1_EOD_ENTRY": "入场当日收盘平",
                                    "P2_1R_SL_3D": "+1R 或初始SL, ≤3 交易日, 跳空按开盘",
                                    "P3_1R_SL_EOD": "+1R 或初始SL, 仅入场当日, 未触收盘平"}}}
    report["coverage"] = {"cohort_executed_closed": n_cohort, "with_bars": len(recs),
                          "share": round(len(recs) / n_cohort, 3) if n_cohort else None,
                          "bar_basis_mix": dict(basis_mix),
                          "gate_pass": (len(recs) / n_cohort >= COVERAGE_GATE) if n_cohort else False}
    report["actual"] = {"n": len(recs), "net_sum": round(sum(x["actual_net"] for x in recs), 2),
                        "by_reason": {k: {"n": sum(1 for x in recs if x["reason"] == k),
                                          "net_sum": round(sum(x["actual_net"] for x in recs
                                                               if x["reason"] == k), 2)}
                                      for k in sorted({x["reason"] for x in recs})}}
    for key, name in (("p1_net", "P1_EOD_ENTRY"), ("p2_net", "P2_1R_SL_3D"), ("p3_net", "P3_1R_SL_EOD")):
        report[name] = paired(recs, key)
        report[name]["why_counts"] = dict(collections.Counter(
            x[key.replace("_net", "_why")] for x in recs if x.get(key) is not None))
        report[name]["by_reason"] = {k: paired([x for x in recs if x["reason"] == k], key)
                                     for k in sorted({x["reason"] for x in recs})}
    report["trades"] = recs
    report["sentinels"] = {k: v[:40] for k, v in SENT.items()}
    report["sentinels_counts"] = {k: len(v) for k, v in SENT.items()}

    ro = {"W0_coverage": "PASS" if report["coverage"]["gate_pass"] else "INCONCLUSIVE_COVERAGE"}
    for name in ("P1_EOD_ENTRY", "P2_1R_SL_3D", "P3_1R_SL_EOD"):
        d = report[name]
        if not d.get("n"):
            ro[f"W2_{name}"] = "无样本"
            continue
        ok = (d["mean"] > 0 and (d.get("mean_excl_top3") or 0) > 0
              and (d.get("t_day_clustered") or 0) > 2 and not d.get("within_kbar_bias"))
        ro[f"W2_{name}"] = ("四条全过 ⇒ 仅构成另立 RFC + 影子的理由, 不构成转正" if ok
                            else f"未过门 (mean={d['mean']}, excl_top3={d.get('mean_excl_top3')}, "
                                 f"t={d.get('t_day_clustered')}, within_bias={d.get('within_kbar_bias')})"
                                 f" ⇒ 不优于现役")
    report["readout"] = ro

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: report[k] for k in ("meta", "coverage", "actual", "P1_EOD_ENTRY",
                                             "P2_1R_SL_3D", "P3_1R_SL_EOD",
                                             "sentinels_counts", "readout") if k in report},
                     ensure_ascii=False, indent=1, default=str)[:7000])
    print("report ->", args.out)


if __name__ == "__main__":
    main()
