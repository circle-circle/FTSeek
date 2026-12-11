"""DEB-20261210 DA 供给卫生回放 — 只读复核脚本。

四个只读分析 (零生产写入, 唯一落盘是 --out 报告):
  R1 冷却回放: DA 指令同标的同方向 3 交易日内第 2+ 笔 vs 首笔, t1_open 前瞻与已执行盈亏
  R2 固定名单信息增量: supply_selection.stage 分组 + 同标的连续日分析的方向/入场价变化率
  R3 翻转稳定性: 同标的前一条方向相反 (翻转) vs 相同 (持续) 的 t1_open
  R4 研报流重复推送: da_checkpoint 全历史逐日, 同标的+同目标价条目次日重复率,
     方向性结论写「今日/今晨」但研报列表无新条目 (归一化后) 的条数

判据 (读数前写死): 前瞻一律 fwd_return_t1_open (次日开盘价口径, C9 禁 anchor 口径);
日聚类稳健 t; n<30 的格子只描述不裁决; K线口径对成交价存在未定位偏差 (±13bps/笔)。

用法: PYTHONPATH=. ./venv/bin/python scripts/deb20261210_da_supply_hygiene.py \
        [--from 2026-07-01] [--to 2026-12-10] [--out data/reports/deb20261210_da_supply_hygiene.json]
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import math
import os
import re
import sqlite3
import statistics as st

REPEAT_WINDOW_DAYS = 3
Z80 = 1.2816


def cluster(pairs):
    """[(取值, 日)] → 均值 + 日聚类稳健 t/CI80。"""
    if len(pairs) < 3:
        return {"n": len(pairs)}
    by_day, cnt = collections.defaultdict(float), collections.Counter()
    for v, d in pairs:
        by_day[d] += v
        cnt[d] += 1
    m = st.mean(v for v, _ in pairs)
    k = len(by_day)
    out = {"n": len(pairs), "days": k, "mean_bps": round(m * 1e4, 1),
           "hit": round(sum(v > 0 for v, _ in pairs) / len(pairs), 3)}
    if k >= 3:
        z = [by_day[d] - m * cnt[d] for d in by_day]
        se = math.sqrt(k / (k - 1) * sum((x - st.mean(z)) ** 2 for x in z)) / len(pairs)
        if se > 0:
            out.update(t=round(m / se, 2),
                       ci80_bps=[round((m - Z80 * se) * 1e4, 1), round((m + Z80 * se) * 1e4, 1)])
    return out


def load_rows(db, start, end):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT id,date,symbol,direction,executed,pnl,entry_price,raw_instruction_json,"
        "fwd_return_t1_open,fwd_return_intraday_open FROM playbook_instructions "
        "WHERE date>=? AND date<? AND direction IN ('BUY','SELL_SHORT') ORDER BY date,id", (start, end))]
    con.close()
    da = []
    for r in rows:
        try:
            j = json.loads(r["raw_instruction_json"] or "{}")
        except Exception:
            j = {}
        if j.get("source") != "deep_analysis":
            continue
        r["stage"] = (j.get("supply_selection") or {}).get("stage")
        r["planned_entry"] = j.get("planned_entry")
        da.append(r)
    # 同日同标的同方向多行: 取已执行行, 否则首行 (防扇出重复计数)
    picked = {}
    for r in da:
        key = (r["date"], r["symbol"], r["direction"])
        if key not in picked or (r["executed"] and not picked[key]["executed"]):
            picked[key] = r
    return sorted(picked.values(), key=lambda r: (r["date"], r["symbol"]))


def trading_days(rows):
    return sorted({r["date"] for r in rows})


def r1_cooldown(rows, days):
    idx = {d: i for i, d in enumerate(days)}
    last_seen = {}
    groups = collections.defaultdict(list)
    for r in rows:
        key = (r["symbol"], r["direction"])
        prev = last_seen.get(key)
        repeat = prev is not None and idx[r["date"]] - idx[prev] <= REPEAT_WINDOW_DAYS
        groups["repeat_2plus" if repeat else "first"].append(r)
        last_seen[key] = r["date"]
    out = {}
    for name, rs in groups.items():
        out[name] = {
            "t1_open": cluster([(r["fwd_return_t1_open"], r["date"]) for r in rs
                                 if r["fwd_return_t1_open"] is not None]),
            "intraday_open": cluster([(r["fwd_return_intraday_open"], r["date"]) for r in rs
                                       if r["fwd_return_intraday_open"] is not None]),
            "executed": {"n": sum(bool(r["executed"]) for r in rs),
                         "pnl_sum": round(sum(r["pnl"] or 0 for r in rs if r["executed"]), 2)},
        }
        for d in ("BUY", "SELL_SHORT"):
            sub = [r for r in rs if r["direction"] == d]
            out[name][d] = cluster([(r["fwd_return_t1_open"], r["date"]) for r in sub
                                     if r["fwd_return_t1_open"] is not None])
    return out


def r2_stage(rows, days):
    idx = {d: i for i, d in enumerate(days)}
    seen = collections.defaultdict(list)
    out = {}
    staged = [r for r in rows if r["stage"]]
    for r in staged:
        prev = seen[r["symbol"]]
        r["prev_day_analyzed"] = bool(prev and idx[r["date"]] - idx[prev[-1]] == 1)
        prev.append(r["date"])
    for label, pred in (("extra_watchlist", lambda r: r["stage"] == "da_extra_watchlist"),
                        ("main_pool", lambda r: r["stage"] == "da_main_pool"),
                        ("watchlist_repeat_day", lambda r: r["stage"] == "da_extra_watchlist" and r["prev_day_analyzed"]),
                        ("watchlist_fresh_day", lambda r: r["stage"] == "da_extra_watchlist" and not r["prev_day_analyzed"])):
        sub = [r for r in staged if pred(r)]
        out[label] = {"t1_open": cluster([(r["fwd_return_t1_open"], r["date"]) for r in sub
                                           if r["fwd_return_t1_open"] is not None]),
                      "executed_pnl": round(sum(r["pnl"] or 0 for r in sub if r["executed"]), 2)}
    return out


def r3_flip(rows, days):
    idx = {d: i for i, d in enumerate(days)}
    last_dir = {}
    groups = collections.defaultdict(list)
    for r in rows:
        prev = last_dir.get(r["symbol"])
        if prev and idx[r["date"]] - idx[prev[0]] <= REPEAT_WINDOW_DAYS:
            groups["flip" if prev[1] != r["direction"] else "persistent"].append(r)
        last_dir[r["symbol"]] = (r["date"], r["direction"])
    return {name: cluster([(r["fwd_return_t1_open"], r["date"]) for r in rs
                            if r["fwd_return_t1_open"] is not None]) for name, rs in groups.items()}


def _rr_key(title):
    """归一化评级行动: 动作类型 + 标题里全部金额 (中英文同一次行动应得到同 key)。"""
    t = title.lower()
    if re.search("首覆|首次覆盖|initiat", t):
        action = "init"
    elif re.search("上调|提高|raised|upgrade|上调至", t):
        action = "up"
    elif re.search("下调|cut|downgrade|lower", t):
        action = "down"
    elif re.search("维持|重申|maintain|reiterat", t):
        action = "keep"
    else:
        action = "other"
    amounts = sorted({str(int(float(x))) for x in re.findall(r"(?<![\d.])(\d{2,4}(?:\.\d+)?)(?![\d%])", title)
                      if 10 <= float(x) <= 5000})
    return (action, tuple(amounts))


def r4_news(ckpt_root):
    days = sorted(os.listdir(ckpt_root))
    prev = {}
    out = {"days": len(days), "items": 0, "repeat_items": 0, "by_day": {}, "stale_today_claims": []}
    for day in days:
        files = [f for f in glob.glob(os.path.join(ckpt_root, day, "US.*.json"))
                 if not f.endswith(".raw.json") and not f.endswith(".bak")]
        cur, day_items, day_rep = {}, 0, 0
        for f in files:
            a = json.load(open(f))
            sym = a.get("symbol")
            items = []
            for n in (a.get("sentiment") or {}).get("research_reports") or []:
                key = (sym,) + _rr_key(n.get("title") or "")
                items.append((key, n.get("time")))
            keys = {k for k, _ in items}
            day_items += len(keys)
            rep = len(keys & prev.get(sym, set()))
            day_rep += rep
            cur[sym] = keys
            if a.get("action") in ("BUY", "SELL_SHORT"):
                concl = ((a.get("_llm_output") or {}).get("executive_summary") or a.get("conclusion") or "")
                if re.search(r"(今日|今晨)[^。]{0,40}(评级|目标价|研报|报道|公告|宣布|发布|首覆|上调|下调|裁员|并购|批准|认证|ET)", concl) and keys and keys <= prev.get(sym, set()):
                    out["stale_today_claims"].append({"date": day, "symbol": sym, "summary": concl[:160]})
        out["items"] += day_items
        out["repeat_items"] += day_rep
        out["by_day"][day] = {"symbols": len(files), "items": day_items, "repeat_items": day_rep}
        prev = cur
    out["repeat_share"] = round(out["repeat_items"] / out["items"], 3) if out["items"] else None
    return out


def r2b_checkpoint_continuity(ckpt_root):
    """连续两日同标的: 方向是否变 / 计划入场价变化幅度 / 结论词集合 Jaccard。"""
    days = sorted(os.listdir(ckpt_root))
    prev, pairs = {}, []
    for day in days:
        cur = {}
        for f in glob.glob(os.path.join(ckpt_root, day, "US.*.json")):
            if f.endswith(".raw.json") or f.endswith(".bak"):
                continue
            a = json.load(open(f))
            sym = a.get("symbol")
            lo = a.get("_llm_output") or {}
            cur[sym] = {"action": a.get("action"),
                        "entry": ((lo.get("execution_plan") or {}).get("entry_price")
                                  if isinstance(lo.get("execution_plan"), dict) else None),
                        "text": (lo.get("executive_summary") or a.get("conclusion") or "")}
            if sym in prev:
                p, c = prev[sym], cur[sym]
                pw, cw = set(re.findall(r"[A-Za-z0-9]+|[一-鿿]", p["text"])), set(re.findall(r"[A-Za-z0-9]+|[一-鿿]", c["text"]))
                jac = len(pw & cw) / len(pw | cw) if pw | cw else None
                pairs.append({"date": day, "symbol": sym, "prev_action": p["action"], "action": c["action"],
                              "direction_changed": p["action"] != c["action"],
                              "jaccard": round(jac, 3) if jac is not None else None})
        prev = cur
    out = {"consecutive_pairs": len(pairs),
           "action_changed": sum(p["direction_changed"] for p in pairs),
           "jaccard_median": round(st.median([p["jaccard"] for p in pairs if p["jaccard"] is not None]), 3) if pairs else None}
    flips = [p for p in pairs if p["prev_action"] in ("BUY", "SELL_SHORT") and p["action"] in ("BUY", "SELL_SHORT")
             and p["prev_action"] != p["action"]]
    out["directional_flips_next_day"] = len(flips)
    out["flip_examples"] = [{k: p[k] for k in ("date", "symbol", "prev_action", "action")} for p in flips[:12]]
    return out



def paired_day_diff(rows_a, rows_b, field="fwd_return_t1_open"):
    """同一交易日内 组A均值 − 组B均值 的逐日差 (两组同日都有观测才算)。"""
    def day_mean(rs):
        by = collections.defaultdict(list)
        for r in rs:
            if r[field] is not None:
                by[r["date"]].append(r[field])
        return {d: st.mean(v) for d, v in by.items()}
    a, b = day_mean(rows_a), day_mean(rows_b)
    common = sorted(set(a) & set(b))
    diffs = [(a[d] - b[d], d) for d in common]
    out = cluster(diffs)
    out["paired_days"] = len(common)
    return out


def month_split(pairs):
    by = collections.defaultdict(list)
    for v, d in pairs:
        by[d[:7]].append((v, d))
    return {m: cluster(v) for m, v in sorted(by.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/ftseek_us.db")
    ap.add_argument("--ckpt", default="data/da_checkpoint")
    ap.add_argument("--from", dest="start", default="2026-07-01")
    ap.add_argument("--to", dest="end", default="2026-12-10")
    ap.add_argument("--out", default="data/reports/deb20261210_da_supply_hygiene.json")
    args = ap.parse_args()
    rows = load_rows(args.db, args.start, args.end)
    days = trading_days(rows)
    report = {"window": [args.start, args.end], "da_directional_rows": len(rows),
              "repeat_window_trading_days": REPEAT_WINDOW_DAYS}
    report["R1_cooldown"] = r1_cooldown(rows, days)
    idx = {d: i for i, d in enumerate(days)}
    last_seen, rep, fir = {}, [], []
    for r in rows:
        key = (r["symbol"], r["direction"])
        prev = last_seen.get(key)
        (rep if prev is not None and idx[r["date"]] - idx[prev] <= REPEAT_WINDOW_DAYS else fir).append(r)
        last_seen[key] = r["date"]
    report["R1_paired_repeat_minus_first"] = {
        "all": paired_day_diff(rep, fir),
        "BUY": paired_day_diff([r for r in rep if r["direction"] == "BUY"], [r for r in fir if r["direction"] == "BUY"]),
        "SELL_SHORT": paired_day_diff([r for r in rep if r["direction"] == "SELL_SHORT"], [r for r in fir if r["direction"] == "SELL_SHORT"]),
        "by_month_all": month_split([(r["fwd_return_t1_open"], r["date"]) for r in rep if r["fwd_return_t1_open"] is not None]),
        "executed_pnl_per_trade": {
            "first": round(sum(r["pnl"] or 0 for r in fir if r["executed"]) / max(1, sum(bool(r["executed"]) for r in fir)), 2),
            "repeat": round(sum(r["pnl"] or 0 for r in rep if r["executed"]) / max(1, sum(bool(r["executed"]) for r in rep)), 2)}}
    report["R2_stage"] = r2_stage(rows, days)
    report["R3_flip"] = r3_flip(rows, days)
    last_dir, flips, pers = {}, [], []
    for r in rows:
        prev = last_dir.get(r["symbol"])
        if prev and idx[r["date"]] - idx[prev[0]] <= REPEAT_WINDOW_DAYS:
            (flips if prev[1] != r["direction"] else pers).append(r)
        last_dir[r["symbol"]] = (r["date"], r["direction"])
    report["R3_paired_flip_minus_persistent"] = paired_day_diff(flips, pers)
    report["R3_flip_by_month"] = month_split([(r["fwd_return_t1_open"], r["date"]) for r in flips if r["fwd_return_t1_open"] is not None])
    report["R3_flip_executed"] = {"n": sum(bool(r["executed"]) for r in flips),
                                   "pnl_sum": round(sum(r["pnl"] or 0 for r in flips if r["executed"]), 2)}
    report["R4_news_repeats"] = r4_news(args.ckpt)
    report["R2b_checkpoint_continuity"] = r2b_checkpoint_continuity(args.ckpt)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(report, open(args.out, "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in report.items() if k != "R4_news_repeats"}, ensure_ascii=False, indent=1)[:6000])
    r4 = report["R4_news_repeats"]
    print("R4:", {k: r4[k] for k in ("days", "items", "repeat_items", "repeat_share")},
          "stale_today_claims:", len(r4["stale_today_claims"]))
    for c in r4["stale_today_claims"][:10]:
        print("  ", c["date"], c["symbol"], c["summary"][:110])
    print("report ->", args.out)


if __name__ == "__main__":
    main()
