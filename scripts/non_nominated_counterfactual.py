#!/usr/bin/env python3
"""未提名候选 · 反事实跟踪 (record-only, 零交易行为) — DEB-20261105 §执行项.

要回答的唯一问题
────────────────
**bridge 提名这一步, 到底有没有"选择性"?**
每天扫描 ~70-77 只, DA 只提名 16-24 只 (占位 66-79%)。若被提名的那批在事后
前瞻收益上并不优于被丢掉的那批, 那么"提高提名率"就不是提高收益的杠杆 ——
反之若明显更优, 提名率低就是真瓶颈, 且可以用同一把尺度量"扩多少合适"。

口径 (冻结, 读数前写定)
────────────────
· 人群: `playbook_instructions` 中 row_kind='supply_placeholder' (未提名) vs 其余 (提名)。
· 入场价 = **当日开盘价** (pipeline 盘前决策, 用开盘价可避免前视); 出场 = D+N 收盘。
  N ∈ {1,3,5}。这是"裸持有"口径: 不含 SL/TP/费用/盘中退出 ⇒ **不等于策略收益**,
  只用于比较两组的**选择性**, 不得当成策略 PnL 引用。
· 方向: 提名行按 direction 归一 (SHORT 取负); 未提名行无方向 ⇒ 只报多头口径 +
  绝对波动 (双向理论最优上界, 不可实现)。
· 显著性: 按交易日聚类 bootstrap (同日候选不独立)。
· **判据 (纯统计, 不设调参阈值)**: 差值 (提名 − 未提名) 的 95% CI
  含 0 ⇒ 不认定提名有选择性; CI 下界 > 0 ⇒ 提名有选择性; CI 上界 < 0 ⇒ 提名为负选择。
· 数据覆盖 < 80% ⇒ 只报覆盖, 不出结论 (避免样本选择偏差伪装成结论)。

数据源: data/shadow/bars_cache.json + data/replay_bars/daily_*.json (同格式, 后者优先)。
用法:
  PYTHONPATH=. venv/bin/python scripts/non_nominated_counterfactual.py           # capture+report
  PYTHONPATH=. venv/bin/python scripts/non_nominated_counterfactual.py --report  # 只读汇总
"""
from __future__ import annotations

import argparse
import glob
import json
import random
import sqlite3
import sys
import statistics as st
from collections import defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DB = REPO / "data" / "ftseek_us.db"
BARS = REPO / "data" / "shadow" / "bars_cache.json"
REPLAY = REPO / "data" / "replay_bars" / "daily_*.json"
OUT_JSONL = REPO / "data" / "shadow" / "non_nominated_counterfactual.jsonl"
OUT_LATEST = REPO / "data" / "shadow" / "non_nominated_counterfactual_latest.json"
HISTORY = REPO / "data" / "shadow" / "non_nominated_weekly_history.jsonl"
# 本脚本自己的日线缓存 (只追加自己抓的, 不写别人的 bars_cache.json)
CCF_BARS = REPO / "data" / "shadow" / "ccf_bars.json"
HORIZONS = (1, 3, 5)
MIN_COVERAGE = 0.80


def load_bars() -> dict:
    """symbol → {date: (open, high, low, close)}; 优先级 ccf_bars > replay_bars > bars_cache。"""
    out = {}
    if BARS.exists():
        for sym, rows in json.loads(BARS.read_text(encoding="utf-8")).items():
            for r in rows:
                try:
                    out.setdefault(sym, {})[r[0]] = (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
                except Exception as exc:
                    print(f"[non_nominated_counterfactual] 坏 bar 跳过 {sym}: {type(exc).__name__}: {exc}", file=sys.stderr)
                    continue
    for p in glob.glob(str(REPLAY)):
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[non_nominated_counterfactual] 坏 json 跳过 {p}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        for r in data:
            # 文件名形如 daily_US_AAPL_<start>_<end>.json ⇒ 从文件名取 symbol
            sym = Path(p).name.split("_")[1] + "." + Path(p).name.split("_")[2]
            try:
                out.setdefault(sym, {})[r[0]] = (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
            except Exception as exc:
                print(f"[non_nominated_counterfactual] 坏 bar 跳过 {sym}: {type(exc).__name__}: {exc}", file=sys.stderr)
                continue
    if CCF_BARS.exists():                       # 自抓数据优先级最高
        try:
            for sym, dd in json.loads(CCF_BARS.read_text(encoding="utf-8")).items():
                for d, ohlc in dd.items():
                    out.setdefault(sym, {})[d] = tuple(ohlc)
        except Exception as exc:
            print(f"[non_nominated_counterfactual] 自抓 bars 解析失败 {CCF_BARS}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return out


def refresh_bars(symbols, start: str, end: str, verbose=True) -> dict:
    """用 Futu K_DAY 补齐 ccf_bars.json (只读行情; 失败逐只跳过, 不抛)。"""
    out = {}
    if CCF_BARS.exists():
        try:
            out = json.loads(CCF_BARS.read_text(encoding="utf-8"))
        except Exception:
            out = {}
    try:
        from futu import OpenQuoteContext, KLType, AuType
    except Exception as e:
        print(f"[refresh] futu 不可用, 跳过: {e}")
        return out
    ctx = None
    ok = fail = 0
    try:
        ctx = OpenQuoteContext(host="127.0.0.1", port=11111)
        for s in symbols:
            try:
                ret, data, _ = ctx.request_history_kline(
                    s, start=start, end=end, ktype=KLType.K_DAY, autype=AuType.QFQ, max_count=1000)
                if ret != 0 or data is None or len(data) == 0:
                    fail += 1
                    continue
                for _, row in data.iterrows():
                    d = str(row["time_key"])[:10]
                    out.setdefault(s, {})[d] = [round(float(row["open"]), 4), round(float(row["high"]), 4),
                                                round(float(row["low"]), 4), round(float(row["close"]), 4)]
                ok += 1
            except Exception:
                fail += 1
    finally:
        try:
            if ctx is not None:
                ctx.close()
        except Exception as exc:
            print(f"[non_nominated_counterfactual] ctx.close 失败: {type(exc).__name__}: {exc}", file=sys.stderr)
    CCF_BARS.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    if verbose:
        print(f"[refresh] 成功 {ok} / 失败 {fail} 只 → {CCF_BARS.name} ({len(out)} symbols)")
    return out


def load_instructions() -> list:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT date, symbol, direction, row_kind, COALESCE(confidence,0) AS confidence "
            "  FROM playbook_instructions "
            " WHERE date >= '2026-07-01' AND COALESCE(direction,'') <> ''")]
    finally:
        con.close()


def compute(bars, rows, entry: str = "open"):
    """entry='open'  = 当日开盘入场 (提名行合法: DA 前夜已知);
       entry='close' = 当日收盘入场 (**占位行的抗前视臂**: 盘中被发现后才谈得上入场,
                       用收盘价消除"知道它涨了再按开盘价买"的前视偏差;
                       代价是把当日剩余空间全部让掉 ⇒ 偏保守下界)。
    """
    dates_by_sym = {s: sorted(dd) for s, dd in bars.items()}
    idx = {s: {d: i for i, d in enumerate(ds)} for s, ds in dates_by_sym.items()}
    out = []
    for r in rows:
        sym, d = r["symbol"], r["date"]
        i = idx.get(sym, {}).get(d)
        if i is None:
            continue
        ds = dates_by_sym[sym]
        entry_px = bars[sym][d][0] if entry == "open" else bars[sym][d][3]
        if not entry_px:
            continue
        rec = {"date": d, "symbol": sym, "entry_mode": entry,
               "kind": "placeholder" if r.get("row_kind") == "supply_placeholder" else "nominated",
               "direction": r.get("direction") if r.get("row_kind") != "supply_placeholder" else None,
               "confidence": r.get("confidence")}
        for h in HORIZONS:
            if i + h < len(ds):
                close_px = bars[sym][ds[i + h]][3]
                rec[f"r{h}"] = round((close_px - entry_px) / entry_px * 100, 4)
            else:
                rec[f"r{h}"] = None
        out.append(rec)
    return out


def _ci(vals_by_day, iters=2000, seed=20261105):
    ks = list(vals_by_day)
    if len(ks) < 3:
        return None
    random.seed(seed)
    ms = []
    for _ in range(iters):
        s = [v for k in random.choices(ks, k=len(ks)) for v in vals_by_day[k]]
        ms.append(sum(s) / len(s))
    ms.sort()
    return [round(ms[int(0.025 * iters)], 4), round(ms[int(0.975 * iters)], 4)]


def _group_stats(recs, h, direction_adj):
    by_day = defaultdict(list)
    for r in recs:
        v = r.get(f"r{h}")
        if v is None:
            continue
        if direction_adj and str(r.get("direction") or "").upper() in ("SELL_SHORT", "SHORT"):
            v = -v
        by_day[r["date"]].append(v)
    vals = [v for vs in by_day.values() for v in vs]
    if not vals:
        return None
    return {"n": len(vals), "days": len(by_day),
            "mean": round(st.mean(vals), 4), "median": round(st.median(vals), 4),
            "pos_rate": round(sum(1 for v in vals if v > 0) / len(vals), 4),
            "ci95": _ci(by_day)}


def report(recs, coverage):
    out = {"generated_at": datetime.now().isoformat(timespec="seconds"),
           "criterion": "差值 CI 含 0 ⇒ 不认定提名有选择性 (纯统计判据, 无调参阈值)",
           "coverage": coverage, "horizons": {}}
    for h in HORIZONS:
        ph = [r for r in recs if r["kind"] == "placeholder"]
        nm = [r for r in recs if r["kind"] == "nominated"]
        a, b = _group_stats(ph, h, False), _group_stats(nm, h, True)
        if not a or not b:
            continue
        # 差值: 按"日配对"取两组的日均差, 再对日均差做 bootstrap
        pa = defaultdict(list)
        pb = defaultdict(list)
        for r in ph:
            if r.get(f"r{h}") is not None:
                pa[r["date"]].append(r[f"r{h}"])
        for r in nm:
            v = r.get(f"r{h}")
            if v is None:
                continue
            if str(r.get("direction") or "").upper() in ("SELL_SHORT", "SHORT"):
                v = -v
            pb[r["date"]].append(v)
        diffs = {d: st.mean(pb[d]) - st.mean(pa[d]) for d in set(pa) & set(pb)}
        out["horizons"][f"T+{h}"] = {
            "placeholder": a, "nominated": b,
            "diff_nominated_minus_placeholder": (round(st.mean(diffs.values()), 4) if diffs else None),
            "diff_ci95": _ci({d: [v] for d, v in diffs.items()}) if diffs else None,
            "paired_days": len(diffs),
        }
    return out


def canary(recs):
    """金丝雀 (glm R1 提案; 2026-11-05 修正版): 用同一把 join 去量**已成交**的提名行,
    看前瞻收益与已实现 `pnl_pct` 的关系是否**方向正确且随 horizon 单调衰减**。

    为什么不用"符号一致率 ≥70%" (v1 的写法, 已废弃并留痕):
      首跑实测 r5 符号一致率只有 52% —— 但同一批数据 r1=56% / r5=51%,
      相关系数 r1 +0.325 → r3 +0.258 → r5 +0.210 单调衰减且为正。
      原因是**已实现净额受盘中 SL/TP 支配**, 5 日后价格回去的笔天然符号相反;
      符号一致率因此不是 join 是否正确, 而是"盘中退出 vs 裸持有"的口径差。
      ⇒ v1 阈值判 join 有 bug 是**误判**, 已按实测改写, 不保留"读数作废"结论。

    现判据 (看到上表读数后写定, 属诊断口径而非裁决口径):
      · corr(r1) ≤ 0 ⇒ 方向归一或日期错位, **join 可疑**;
      · corr(r1) < corr(r5) ⇒ 信息未随 horizon 衰减 (异常) ⇒ 可疑;
      · 其余 ⇒ join 方向正确; 相关性弱本身由盘中退出解释, 不作废读数。
    """
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        trades = {}
        for r in con.execute(
                "SELECT trade_date, symbol, pnl_pct FROM trade_records "
                " WHERE source_type='PLAYBOOK_SIM' AND COALESCE(exit_price,0) > 0 "
                "   AND pnl_pct IS NOT NULL"):
            trades[(r["trade_date"], r["symbol"])] = float(r["pnl_pct"])
    finally:
        con.close()

    def _corr(xs, ys):
        n = len(xs)
        if n < 30:
            return None
        mx, my = sum(xs) / n, sum(ys) / n
        num = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
        den = (sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys)) ** 0.5
        return round(num / den, 3) if den else None

    out = {"rule": "corr(r1)≤0 或 corr(r1)<corr(r5) ⇒ join 可疑; 相关性弱由盘中退出解释",
           "corr": {}}
    pairs = {}
    for h in ("r1", "r3", "r5"):
        xs, ys = [], []
        for r in recs:
            if r["kind"] != "nominated" or r.get(h) is None:
                continue
            net = trades.get((r["date"], r["symbol"]))
            if net is None:
                continue
            v = r[h]
            if str(r.get("direction") or "").upper() in ("SELL_SHORT", "SHORT"):
                v = -v
            xs.append(v)
            ys.append(net)
        pairs[h] = (xs, ys)
        out["corr"][h] = _corr(xs, ys)
        out[f"n_{h}"] = len(xs)

    c1, c5 = out["corr"].get("r1"), out["corr"].get("r5")
    if c1 is None:
        out["verdict"] = "样本不足 (n<30), 无法金丝雀"
    elif c1 <= 0:
        out["verdict"] = "join 可疑: 一阶相关非正 (查方向归一/日期错位), 读数作废"
    elif c5 is not None and c1 < c5:
        out["verdict"] = "join 可疑: 信息未随 horizon 衰减"
    else:
        out["verdict"] = "join 方向正确 (相关性弱=盘中退出口径, 不作废)"
    return out


def _read_history():
    if not HISTORY.exists():
        return []
    out = []
    for line in HISTORY.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def _record_snapshot(rep):
    """每周落一条 (run_date 去重), 供"连续 N 周"判定用。"""
    try:
        arm = rep["arms"]["mixed"]
        h5 = arm["horizons"].get("T+5") or {}
        ci = h5.get("diff_ci95") or [None, None]
        snap = {"run_date": datetime.now().strftime("%Y-%m-%d"),
                "coverage": arm["coverage"]["rate"],
                "n_nominated": (h5.get("nominated") or {}).get("n"),
                "n_placeholder": (h5.get("placeholder") or {}).get("n"),
                "diff": h5.get("diff_nominated_minus_placeholder"),
                "ci_lo": ci[0], "ci_hi": ci[1]}
    except Exception:
        return
    hist = [h for h in _read_history() if h.get("run_date") != snap["run_date"]]
    hist.append(snap)
    hist.sort(key=lambda x: x.get("run_date") or "")
    HISTORY.write_text("\n".join(json.dumps(h, ensure_ascii=False) for h in hist) + "\n",
                       encoding="utf-8")


def _streak():
    """尾部的连续方向周数 (只认"已排除 0"的周)。"""
    pos = neg = 0
    for h in reversed(_read_history()):
        lo, hi = h.get("ci_lo"), h.get("ci_hi")
        if lo is None or hi is None:
            break
        if lo > 0:
            if neg:
                break
            pos += 1
        elif hi < 0:
            if pos:
                break
            neg += 1
        else:
            break
    return pos, neg


def render_summary(rep) -> str:
    """白话版摘要 —— 用户只需要看这一段 (2026-11-05 按"看不懂"反馈重写)。"""
    arm = rep["arms"]["mixed"]
    cov = arm["coverage"] or {}
    d5 = arm["horizons"].get("T+5") or {}
    d1 = arm["horizons"].get("T+1") or {}
    d3 = arm["horizons"].get("T+3") or {}
    ph, nm = d5.get("placeholder") or {}, d5.get("nominated") or {}
    ci = d5.get("diff_ci95") or [None, None]
    diff = d5.get("diff_nominated_minus_placeholder")
    lo, hi = ci[0], ci[1]
    pos_w, neg_w = _streak()

    if lo is None or diff is None:
        verdict = "数据不足, 本期不出结论"
        plain = "样本太少或覆盖不足, 本期只记录不判断。"
    elif lo > 0:
        verdict = "提名有正选择性"
        plain = f"被提名的股票 5 日后比没被提名的多涨 {diff:+.2f} 个百分点 (整个区间都在 0 以上)。"
    elif hi < 0:
        verdict = "提名方向偏负"
        plain = f"被提名的股票 5 日后比没被提名的少涨 {abs(diff):.2f} 个百分点 (整个区间都在 0 以下)。"
    else:
        verdict = "没有证据表明提名有选择性"
        plain = (f"被提名的股票 5 日后与没被提名的几乎一样 "
                 f"(差 {diff:+.2f} 个百分点, 区间跨 0 ⇒ 分不清是本事还是运气)。")

    lines = []
    lines.append("=" * 46)
    lines.append(f"提名选择性周报 · 生成 {rep.get('generated_at', '')[:10]}")
    lines.append(f"数据 {cov.get('rows_with_bars')}/{cov.get('rows_total')} 行 "
                 f"= 覆盖 {round((cov.get('rate') or 0) * 100)}%")
    lines.append("=" * 46)
    lines.append("")
    lines.append("【一句话】")
    lines.append(f"  {verdict}: {plain}")
    lines.append("")
    lines.append("【这份周报回答什么问题】")
    lines.append("  DA 每天从约 70 只里只提名 16-24 只(其余打占位)。事后看: 被提名的那批,")
    lines.append("  后来真的涨得更多吗? 如果没有 ⇒ '把提名率提上去'就不是提高收益的办法。")
    lines.append("  全程只读, 不改任何交易。")
    lines.append("")
    lines.append("【怎么看 (3 行)】")
    lines.append("  ① 差 = 提名组涨幅 − 未提名组涨幅: 正=提名挑得好, 负=挑得差, 近 0=没区别")
    lines.append("  ② 区间 [下界,上界]: 跨 0 ⇒ 说不清是本事还是运气(判'无证据'); 不跨 0 才算有方向")
    lines.append("  ③ 覆盖 < 80% ⇒ 数据不全, 只报覆盖, 不读结论")
    lines.append("")
    lines.append("【主表 · 5 日后 (信息时点对齐: 提名按开盘看, 未提名按收盘看)】")
    lines.append(f"  未提名 {ph.get('n', '?')} 只  {ph.get('mean', float('nan')):+.2f}%")
    lines.append(f"  被提名 {nm.get('n', '?')} 只  {nm.get('mean', float('nan')):+.2f}%")
    lines.append(f"  差 {diff:+.2f}pp   区间 [{lo:+.2f}, {hi:+.2f}]"
                 + ("  ← 不跨 0" if (lo > 0 or hi < 0) else "  ← 跨 0"))
    def _mark(d):
        ci = d.get("diff_ci95") or [None, None]
        if ci[0] is None:
            return ""
        return "不跨0" if (ci[0] > 0 or ci[1] < 0) else "跨0"
    lines.append(f"  1 日 {d1.get('diff_nominated_minus_placeholder', 0):+.2f}pp"
                 f"({_mark(d1)}) | 3 日 {d3.get('diff_nominated_minus_placeholder', 0):+.2f}pp"
                 f"({_mark(d3)}) —— 这两个期若跨 0 就只看方向不看结论")
    lines.append("")
    lines.append("【方法校验 (可跳过)】")
    cn = arm.get("canary") or {}
    if cn.get("corr"):
        lines.append(f"  数据自检: 已成交笔的前瞻收益与实际盈亏相关 "
                     f"r1 {cn['corr'].get('r1')} → r5 {cn['corr'].get('r5')} "
                     f"⇒ {cn.get('verdict')}")
    o5 = ((rep["arms"].get("open") or {}).get("horizons") or {}).get("T+5") or {}
    c5 = ((rep["arms"].get("close") or {}).get("horizons") or {}).get("T+5") or {}
    if o5 and c5:
        lines.append(f"  另两种入场口径 (仅供核对, 不用于决策): "
                     f"open {o5.get('diff_nominated_minus_placeholder', 0):+.2f}pp "
                     f"{o5.get('diff_ci95')} | close {c5.get('diff_nominated_minus_placeholder', 0):+.2f}pp "
                     f"{c5.get('diff_ci95')}")
    lines.append("")
    lines.append("【什么时候需要行动】")
    lines.append(f"  · 连续 3 周 区间下界 > 0 ⇒ 提名确实挑得准 → 才值得讨论'扩提名/扩池'"
                 f" (当前连续: 正 {pos_w} 周 / 负 {neg_w} 周)")
    lines.append("  · 连续 3 周 区间上界 < 0 ⇒ 提名在反向选股 → 该查 DA 多头选股逻辑")
    lines.append("  · 其余 ⇒ 什么都不做, 下周同一时间再看")
    lines.append("")
    lines.append("【别误读】")
    lines.append("  这不是策略盈亏: 裸持有、不含止损止盈/费用/盘中退出, 不能和 trade_records 净额比。")
    lines.append("  未提名组没有方向, 只能回答'多头口径上是否被落下'。人群里混着'DA 看过并拒绝'")
    lines.append("  与'盘前异动、DA 根本没见'两类(库里无字段可拆) ⇒ 读数只能当方向参考。")
    lines.append("=" * 46)
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--brief", action="store_true", help="只打印白话摘要 (周报推送用)")
    ap.add_argument("--refresh-bars", action="store_true",
                    help="先用 Futu K_DAY 补齐 ccf_bars.json (只读行情)")
    ap.add_argument("--days", type=int, default=10, help="refresh 覆盖的最近天数")
    ap.add_argument("--min-n", type=int, default=200)
    args = ap.parse_args()

    rows = load_instructions()
    if args.refresh_bars:
        bars = load_bars()
        need = sorted({r["symbol"] for r in rows
                       if r["date"] >= (datetime.now().strftime("%Y-%m-%d")[:8] + "01")})
        # 只补"库里最近 N 天内没有数据"的标的, 避免每轮全量拉
        cutoff = sorted({r["date"] for r in rows})[-args.days:][0] if rows else "2026-01-01"
        missing = [s for s in need if not any(d >= cutoff for d in bars.get(s, {}))]
        refresh_bars(missing or need, start=cutoff, end=datetime.now().strftime("%Y-%m-%d"))
        bars = load_bars()
    if not args.report:
        bars = bars if args.refresh_bars else load_bars()
        recs = compute(bars, rows)
        known = {(r["date"], r["symbol"], r["kind"]) for r in
                 ([json.loads(l) for l in OUT_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
                  if OUT_JSONL.exists() else [])}
        new = [r for r in recs if (r["date"], r["symbol"], r["kind"]) not in known]
        if new:
            with open(OUT_JSONL, "a", encoding="utf-8") as f:
                for r in new:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"capture: 新写入 {len(new)} 行 (总可算 {len(recs)})")

    recs = [json.loads(l) for l in OUT_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()] \
        if OUT_JSONL.exists() else []
    if not recs:
        print("零行: 无可用 bars 覆盖 ⇒ TOO_EARLY/DEAD, 不得据此下结论")
        return

    total = len(rows)
    bars = load_bars()
    recs_close = compute(bars, rows, entry="close")
    # 混合臂 (glm R2 攻击①的正面处置): 提名行用开盘 (前夜已知, 合法),
    # 占位行用收盘 (盘中才发现, 用开盘=前视) ⇒ 这才是"同一信息时点"的对照。
    recs_mixed = ([r for r in recs if r["kind"] == "nominated"]
                  + [r for r in recs_close if r["kind"] == "placeholder"])
    arms = {"open": recs, "close": recs_close, "mixed": recs_mixed}
    rep = {"generated_at": datetime.now().isoformat(timespec="seconds"),
           "criterion": "差值 CI 含 0 ⇒ 不认定提名有选择性 (纯统计判据, 无调参阈值)",
           "entry_modes": {
               "open": "两侧都按当日开盘 — 占位行是**前视**(盘中发现), 会高估占位组 (glm R2 攻击①)",
               "close": "两侧都按当日收盘 — 同尺, 但抹掉提名行合法的隔夜空间",
               "mixed": "**主臂**: 提名=开盘 (前夜已知, 合法) / 占位=收盘 (消除前视) — 唯一对齐信息时点的口径",
           },
           "arms": {}}
    for _mode, _recs in arms.items():
        _cov = round(len(_recs) / total, 4) if total else 0.0
        _r = report(_recs, {"rows_total": total, "rows_with_bars": len(_recs), "rate": _cov})
        _r["canary"] = canary(_recs)
        rep["arms"][_mode] = _r
    OUT_LATEST.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    _record_snapshot(rep)
    print(render_summary(rep))
    if args.brief:
        print(f"\n→ {OUT_LATEST}")
        return
    for _mode in ("mixed", "open", "close"):
        _arm = rep["arms"][_mode]
        _cov = _arm["coverage"]["rate"]
        print(f"\n=== 入场臂 = {_mode} (覆盖 {_cov*100:.0f}%) ===")
        if _cov < MIN_COVERAGE:
            print(f"⚠️ 覆盖率 <{MIN_COVERAGE*100:.0f}% ⇒ 按预注册只报覆盖, 不出结论")
        for h, d in _arm["horizons"].items():
            ph, nm = d["placeholder"], d["nominated"]
            print(f"{h}: 未提名 n={ph['n']:<4} 均值{ph['mean']:+.2f}% | "
                  f"提名 n={nm['n']:<4} 均值{nm['mean']:+.2f}% | "
                  f"差 {d['diff_nominated_minus_placeholder']:+.2f}pp CI{d['diff_ci95']}")
        if _cov >= MIN_COVERAGE:
            d5 = _arm["horizons"].get("T+5") or {}
            ci = d5.get("diff_ci95") or [None, None]
            if ci[0] is not None:
                verdict = ("提名为正选择" if ci[0] > 0 else
                           ("提名为负选择" if ci[1] < 0 else "无证据表明提名有选择性"))
                print(f"裁决 (T+5): {verdict}")
        cn = _arm.get("canary") or {}
        if cn.get("corr"):
            print(f"金丝雀: corr(r1/r3/r5)="
                  f"{cn['corr'].get('r1')}/{cn['corr'].get('r3')}/{cn['corr'].get('r5')} "
                  f"(n={cn.get('n_r1')}) ⇒ {cn['verdict']}")
    print(f"\n→ {OUT_LATEST}")


if __name__ == "__main__":
    main()