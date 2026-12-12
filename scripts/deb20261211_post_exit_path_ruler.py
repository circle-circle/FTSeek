"""DEB-20261211 出场后路径尺 (post-exit path ruler) — 只读, 描述性, 非毕业门。

## 要回答什么
用户观察「方向对、出场过早、盈利有限」。现役账本 (11-01 起 201 笔已平) 显示
SL_BREAKEVEN/SL_TRAIL_LOCK 中位持仓 21/30 分钟、均 +0.036/+0.132R, 而
SL_INITIAL/OVERNIGHT_GAP_STOP 均 −0.426/−1.145R。但**没有任何在册仪器能回答
「出场后价格还走了多远」**: RFC-188 分段影子只在真实仓位存活时观察, 真实出场后
的路径一律 censored (41 仓中 27 仓); breakeven_shadow_settle 的 A/W/D 三节测的是
「换一条规则会怎样」, 不是「这条规则砍掉了什么」。本尺补的是后者。

## 与三次保真门失败的关系 (必须先读)
退出回放轴已三次撞保真门 (2026-10-14 v1 reason_match 0.588 / v2 0.729;
2026-11-06 pess 53.6% / opt 182.6%), 根因是**重放退出引擎的判定**。
本尺**不重放引擎**: 真实出场时点与成交价全部取自 DB 既有记录, 只在真实出场之后
读 K 线。因此它不承担引擎保真风险, 但仍受下列硬约束:
  ① K 线对成交价存在未定位偏差 ±13bps/笔 (DEB-20261210-nightly-100 §8, t=4.23),
     凡 |读数| < 13bps/笔 一律记「偏差内不可判」;
  ② replay_bars_1m 为 QFQ 前复权, data/replay_bars/{SYM}_{day}.json 为原始价
     (与成交原值逐字一致) ⇒ 优先逐日文件, 逐笔记 bar_basis;
  ③ 缺 bar 一律剔除, 绝不填 0; 覆盖不足即 INCONCLUSIVE_COVERAGE。

## 三层
L1 几何 (无需 K 线, 全 cohort): 保本武装线/出场幅度相对 ATR 与初始止损的倍数,
    回答「出场线是否落在噪声带内」——这一层与 L2/L3 无关, 独立成立。
L2 路径 (需 K 线): 真实出场之后, 同日与次一交易日的同向最大延伸 / 反向最大延伸,
    以及 +1R 与初始 SL 谁先被碰 (含开盘跳空)。
L3 反事实 (预注册两规则, 与真实净额配对):
    C1_EOD  持有到出场当日收盘;
    C2_1R_SL 持有到 +1R 或初始 SL (先到者), 上限 3 个交易日, 未触则按末根 bar 标记。
    成本: 沿用该笔自身往返费 (同名义额) + 反事实出场腿 3bps 不利滑点
    (与 be_tp_grid_20261106 slip_bps=3.0 同口径)。**未建模**: 多日空头借券/融资、
    隔夜跳空的真实成交 (C2 用 bar 开盘价承接跳空, 属乐观近似)。

## 预注册读数规则 (运行前写死, 不得事后改)
V0 覆盖门: 有 bar 的笔数 / cohort < 60% ⇒ verdict=INCONCLUSIVE_COVERAGE,
   只报覆盖与缺口, 不给经济读数结论。
V1 几何门: exit_atr_multiple 中位 < 0.25 ⇒ 记「出场线位于 0.25 ATR 噪声带内」
   (结构性陈述, 不依赖 L2/L3)。
V2 路径门: share(R1_FIRST) < 25% ⇒ 「出场后同向延伸不足以支持'砍掉趋势'假设」;
   ≥ 50% ⇒ H2 值得另立 RFC。25–50% 之间只并列披露, 不作方向性表述。
V3 反事实门: C1/C2 保守口径配对差 ≤ 0 ⇒ 「持有更久不优于现役」, 与既有四项负结论
   (be_tp_grid 抬武装线 / A 0.8% / W 开盘窗 gating / D 减半仓修正重算) 一致,
   不得再据此提案; 若 > 0 且剔 top3 后仍 > 0 且日聚类 t > 2 ⇒ 只构成
   「另立 RFC + 影子先行」的理由, **不构成转正**。
V4 噪声门: 任何 |配对差均值| < 13bps/笔 ⇒ 记「K 线偏差内不可判」。

## 不做
不改任何出场参数 (C1 冻结红线)、不写生产表、不加 cron、不重启、不注册影子、
不产出毕业判据。唯一落盘 = --out 报告。

用法:
  PYTHONPATH=. ./venv/bin/python scripts/deb20261211_post_exit_path_ruler.py \
      [--from 2026-11-01] [--to 2026-12-11] [--out data/reports/deb20261211_post_exit_path_ruler.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import re
import sqlite3
import statistics as st
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BARS_FULL = DATA / "replay_bars_1m"
BARS_DAY = DATA / "replay_bars"
MIN_DAY_BARS = 180          # 逐日文件根数闸 (全天 390 / 半天市 ≥210), 排除离场窗口小文件
SLIP_BPS = 3.0              # 反事实出场腿不利滑点, 同 be_tp_grid_20261106
KBAR_BIAS_BPS = 13.0        # K 线对成交价未定位偏差 (DEB-20261210-nightly-100 §8)
COVERAGE_GATE = 0.60
C2_MAX_SESSIONS = 3
DEFAULT_REASONS = ("SL_BREAKEVEN", "SL_TRAIL_LOCK")

SENTINELS: dict[str, list] = collections.defaultdict(list)


def _et_naive(ts: str | None):
    """ISO(带偏移) → ET naive datetime; 仅日期或不可解析 → None。"""
    if not ts or len(ts) <= 10:
        return None
    try:
        return datetime.fromisoformat(ts).astimezone(ET).replace(tzinfo=None)
    except ValueError:
        SENTINELS["bad_ts"].append(ts)
        return None


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100.0


def _signed(direction: str, entry: float, price: float) -> float:
    """方向签名收益率 (%), 空头取反。"""
    return _pct(price, entry) * (-1.0 if direction == "SHORT" else 1.0)


_FULL_CACHE: dict[str, dict[str, list] | None] = {}
_DAY_CACHE: dict[tuple[str, str], list | None] = {}


def _parse_bars(raw) -> dict[str, list]:
    out: dict[str, list] = collections.defaultdict(list)
    for b in raw:
        if len(b) < 5:
            continue
        out[str(b[0])[:10]].append((str(b[0]), float(b[1]), float(b[2]), float(b[3]), float(b[4])))
    for v in out.values():
        v.sort(key=lambda r: r[0])
    return out


def full_days(sym: str) -> dict[str, list]:
    if sym not in _FULL_CACHE:
        p = BARS_FULL / (sym.replace(".", "_") + ".json")
        val = None
        if p.exists():
            try:
                val = _parse_bars(json.loads(p.read_text()))
            except Exception as e:
                SENTINELS["bad_bar_files"].append(f"{p.name}: {type(e).__name__}")
        _FULL_CACHE[sym] = val
    return _FULL_CACHE[sym] or {}


def future_session_days(sym: str, day: str) -> list[str]:
    """后续候选日=全史1m快照 ∪ 逐日原始K文件；实际可用性仍由 day_bars 质量门判定。"""
    days = {d for d in full_days(sym) if d > day}
    prefix = sym.replace(".", "_") + "_"
    for path in BARS_DAY.glob(prefix + "*.json"):
        candidate = path.stem.rsplit("_", 1)[-1]
        if candidate > day:
            days.add(candidate)
    return sorted(days)


def day_bars(sym: str, day: str):
    """返回 (bars, basis); 逐日原始价优先, 回退全史 QFQ。"""
    key = (sym, day)
    if key in _DAY_CACHE:
        return _DAY_CACHE[key]
    p = BARS_DAY / (sym.replace(".", "_") + "_" + day + ".json")
    res = None
    if p.exists():
        try:
            raw = json.loads(p.read_text())
            if len(raw) >= MIN_DAY_BARS:
                res = (_parse_bars(raw).get(day, []), "day_raw")
        except Exception as e:
            SENTINELS["bad_bar_files"].append(f"{p.name}: {type(e).__name__}")
    if res is None:
        bars = full_days(sym).get(day)
        res = (bars, "full_qfq") if bars else (None, None)
    _DAY_CACHE[key] = res
    return res


def _arm_pct() -> tuple[float, str]:
    try:
        txt = (ROOT / "config" / "unified_config.yaml").read_text()
        m = re.search(r"^\s*breakeven_at_pct:\s*([0-9.]+)", txt, re.M)
        if m:
            return float(m.group(1)), "config/unified_config.yaml"
    except Exception as exc:
        print(f"读取 breakeven_at_pct 失败，使用 fallback_constant=0.4: {exc}", file=sys.stderr)
    return 0.4, "fallback_constant"


def load_cohort(db: str, start: str, end: str, reasons: tuple[str, ...]):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    q = """SELECT pi.id, pi.date, pi.symbol, pi.direction, pi.exit_reason, pi.execution_time,
                  pi.exit_time, pi.execution_price, pi.exit_price, pi.stop_loss, pi.position_size,
                  pi.risk_amount, pi.pnl, pi.atr_pct, pi.vol_bucket, pi.max_favorable_excursion,
                  tr.id AS tr_id, tr.realized_pnl, tr.fees_est, tr.pnl_net, tr.entry_price AS tr_entry
           FROM playbook_instructions pi
           LEFT JOIN trade_records tr
             ON tr.trade_date = pi.date AND tr.symbol = pi.symbol
            AND tr.direction = CASE pi.direction WHEN 'BUY' THEN 'LONG' ELSE 'SHORT' END
            AND ABS(tr.entry_price - pi.execution_price) <= pi.execution_price * 0.005
           WHERE pi.date >= ? AND pi.date < ? AND pi.executed = 1 AND pi.exit_reason IN (%s)
           ORDER BY pi.date, pi.symbol""" % ",".join("?" * len(reasons))
    raw = [dict(r) for r in con.execute(q, (start, end, *reasons))]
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
    rows = sorted(best.values(), key=lambda r: (r["date"], r["symbol"]))
    out = []
    for r in rows:
        if r["execution_price"] is None or r["exit_price"] is None:
            SENTINELS["no_price"].append(f"{r['date']} {r['symbol']}")
            continue
        d = "SHORT" if r["direction"] == "SELL_SHORT" else "LONG"
        net = r["pnl_net"] if r["pnl_net"] is not None else r["pnl"]
        basis = "trade_records.pnl_net" if r["pnl_net"] is not None else "playbook.pnl"
        if r["pnl_net"] is not None and r["pnl"] is not None and abs(r["pnl_net"] - r["pnl"]) > 0.01:
            SENTINELS["net_basis_mismatch"].append(f"{r['date']} {r['symbol']} pi={r['pnl']} tr={r['pnl_net']}")
        if r["tr_id"] is None:
            SENTINELS["unmatched_trade_record"].append(f"{r['date']} {r['symbol']}")
        out.append({
            "date": r["date"], "symbol": r["symbol"], "dir": d, "reason": r["exit_reason"],
            "entry": float(r["execution_price"]), "exit": float(r["exit_price"]),
            "sl": float(r["stop_loss"]) if r["stop_loss"] else None,
            "qty": float(r["position_size"] or 0), "risk": r["risk_amount"],
            "net": float(net or 0), "net_basis": basis,
            "fee": float(r["fees_est"]) if r["fees_est"] is not None else None,
            "atr_pct": (float(r["atr_pct"]) * 100) if r["atr_pct"] else None,
            "vol_bucket": r["vol_bucket"], "mfe_usd": r["max_favorable_excursion"],
            "entry_dt": _et_naive(r["execution_time"]), "exit_dt": _et_naive(r["exit_time"]),
            "overnight": bool(r["execution_time"] and r["exit_time"]
                              and r["execution_time"][:10] != r["exit_time"][:10]),
        })
    return out


def l1_geometry(rows, arm_pct: float):
    recs = []
    for r in rows:
        if not r["sl"] or not r["entry"]:
            continue
        sl_pct = abs(_pct(r["sl"], r["entry"]))
        mv = _signed(r["dir"], r["entry"], r["exit"])
        hold = ((r["exit_dt"] - r["entry_dt"]).total_seconds() / 60.0
                if r["entry_dt"] and r["exit_dt"] else None)
        recs.append({
            "date": r["date"], "symbol": r["symbol"], "dir": r["dir"], "reason": r["reason"],
            "vol_bucket": r["vol_bucket"], "sl_pct": sl_pct, "exit_move_pct": mv,
            "r_price": mv / sl_pct if sl_pct else None,
            "r_net": (r["net"] / r["risk"]) if r["risk"] else None,
            "arm_atr_mult": (arm_pct / r["atr_pct"]) if r["atr_pct"] else None,
            "exit_atr_mult": (mv / r["atr_pct"]) if r["atr_pct"] else None,
            "hold_min": hold, "net": r["net"],
        })

    def dist(key):
        v = [x[key] for x in recs if x[key] is not None]
        if not v:
            return None
        return {"n": len(v), "mean": round(st.mean(v), 4), "median": round(st.median(v), 4),
                "p25": round(sorted(v)[len(v) // 4], 4), "p75": round(sorted(v)[(3 * len(v)) // 4], 4)}

    def by(key):
        g = collections.defaultdict(list)
        for x in recs:
            g[str(x[key])].append(x)
        out = {}
        for k, v in sorted(g.items()):
            out[k] = {"n": len(v),
                      "median_exit_atr_mult": round(st.median([x["exit_atr_mult"] for x in v
                                                               if x["exit_atr_mult"] is not None]), 4)
                      if any(x["exit_atr_mult"] is not None for x in v) else None,
                      "median_r_price": round(st.median([x["r_price"] for x in v
                                                         if x["r_price"] is not None]), 4),
                      "median_hold_min": round(st.median([x["hold_min"] for x in v
                                                          if x["hold_min"] is not None]), 1)
                      if any(x["hold_min"] is not None for x in v) else None,
                      "net_sum": round(sum(x["net"] for x in v), 2)}
        return out

    ex_atr = [x["exit_atr_mult"] for x in recs if x["exit_atr_mult"] is not None]
    return {
        "n": len(recs),
        "sl_pct": dist("sl_pct"), "exit_move_pct": dist("exit_move_pct"),
        "r_price": dist("r_price"), "r_net": dist("r_net"),
        "arm_atr_mult": dist("arm_atr_mult"), "exit_atr_mult": dist("exit_atr_mult"),
        "hold_min": dist("hold_min"),
        "share_exit_inside_quarter_atr": round(sum(1 for v in ex_atr if v < 0.25) / len(ex_atr), 3)
        if ex_atr else None,
        "by_reason": by("reason"), "by_direction": by("dir"), "by_vol_bucket": by("vol_bucket"),
    }


def _scan_exit_day(r, bars, day, next_bars=None):
    """真实出场之后，同日＋次一交易日路径；缺次日由调用方剔除出 L2。"""
    path_bars = list(bars) + list(next_bars or [])
    after = [b for b in path_bars if b[0] > r["exit_dt"].strftime("%Y-%m-%d %H:%M:%S")]
    if not after:
        return None
    short = r["dir"] == "SHORT"
    fav = max(0.0, max(((r["exit"] - b[3]) if short else (b[2] - r["exit"])) for b in after) / r["exit"] * 100)
    adv = max(0.0, max(((b[2] - r["exit"]) if short else (r["exit"] - b[3])) for b in after) / r["exit"] * 100)
    sl_pct = abs(_pct(r["sl"], r["entry"]))
    r1_px = r["entry"] * (1 - sl_pct / 100) if short else r["entry"] * (1 + sl_pct / 100)
    order, first_r1, first_sl = "NEITHER", None, None
    for i, b in enumerate(after):
        hit_sl = (b[2] >= r["sl"]) if short else (b[3] <= r["sl"])
        hit_r1 = (b[3] <= r1_px) if short else (b[2] >= r1_px)
        if hit_sl and first_sl is None:
            first_sl = i
        if hit_r1 and first_r1 is None:
            first_r1 = i
        if first_sl is not None or first_r1 is not None:
            break
    if first_sl is not None and first_r1 is not None:
        order = "AMBIGUOUS_SAME_BAR" if first_sl == first_r1 else ("SL_FIRST" if first_sl < first_r1 else "R1_FIRST")
    elif first_sl is not None:
        order = "SL_FIRST"
    elif first_r1 is not None:
        order = "R1_FIRST"
    peak_held = None
    if not r["overnight"]:
        peak_held = max(((r["entry"] - b[3]) if short else (b[2] - r["entry"]))
                        for b in bars if b[0] > r["entry_dt"].strftime("%Y-%m-%d %H:%M:%S")) / r["entry"] * 100
    return {
        "date": r["date"], "symbol": r["symbol"], "dir": r["dir"], "reason": r["reason"],
        "overnight": r["overnight"],
        "path_days": len({b[0][:10] for b in path_bars}),
        "next_day_bars": len(next_bars or []),
        "bars_after": len(after),
        "post_fav_pct": round(fav, 4), "post_adv_pct": round(adv, 4),
        "post_fav_in_r": round(fav / sl_pct, 4) if sl_pct else None,
        "post_adv_in_r": round(adv / sl_pct, 4) if sl_pct else None,
        "peak_exit_day_from_entry_pct": round(peak_held, 4) if peak_held is not None else None,
        "order": order,
    }


def _cf_c1(r, bars, day):
    ses = [b for b in bars if b[0] <= f"{day} 16:00:00"]
    if not ses:
        return None
    px = ses[-1][4]
    short = r["dir"] == "SHORT"
    px_sl = px * (1 + SLIP_BPS / 1e4) if short else px * (1 - SLIP_BPS / 1e4)
    gross = (r["entry"] - px_sl) * r["qty"] if short else (px_sl - r["entry"]) * r["qty"]
    fee = r["fee"] if r["fee"] is not None else 0.0
    return {"why": "EOD", "px": round(px_sl, 4), "gross": round(gross, 2),
            "net": round(gross - fee, 2), "sessions": 1, "gap": False}


def _cf_c2(r, sessions):
    """sessions: [(day, bars)] 已按日升序; 从出场时点向后扫。"""
    short = r["dir"] == "SHORT"
    sl_pct = abs(_pct(r["sl"], r["entry"]))
    r1_px = r["entry"] * (1 - sl_pct / 100) if short else r["entry"] * (1 + sl_pct / 100)
    start = r["exit_dt"].strftime("%Y-%m-%d %H:%M:%S")
    used = 0
    exit_day = r["exit_dt"].strftime("%Y-%m-%d")
    for day, bars in sessions:
        used += 1
        # 仅实际出场日过滤出场时点；不能用 r['date']（入场日），否则隔夜仓整天绕过过滤。
        seq = [b for b in bars if day != exit_day or b[0] > start]
        for b in seq:
            o, h, l, _c = b[1], b[2], b[3], b[4]
            if short:
                if o >= r["sl"]:
                    return _cf_out(r, o, "SL_GAP", used, True)
                if o <= r1_px:
                    return _cf_out(r, o, "R1_GAP", used, True)
                hit_sl, hit_r1 = h >= r["sl"], l <= r1_px
            else:
                if o <= r["sl"]:
                    return _cf_out(r, o, "SL_GAP", used, True)
                if o >= r1_px:
                    return _cf_out(r, o, "R1_GAP", used, True)
                hit_sl, hit_r1 = l <= r["sl"], h >= r1_px
            if hit_sl and hit_r1:
                SENTINELS["ambiguous_same_bar"].append(f"{r['date']} {r['symbol']}")
                return _cf_out(r, r["sl"], "SL_AMBIGUOUS", used, False)
            if hit_sl:
                return _cf_out(r, r["sl"], "SL", used, False)
            if hit_r1:
                return _cf_out(r, r1_px, "R1", used, False)
        if used >= C2_MAX_SESSIONS:
            break
    last = sessions[used - 1][1][-1][4]
    return _cf_out(r, last, "TIMEOUT", used, False)


def _cf_out(r, px, why, sessions, gap):
    short = r["dir"] == "SHORT"
    px_sl = px * (1 + SLIP_BPS / 1e4) if short else px * (1 - SLIP_BPS / 1e4)
    gross = (r["entry"] - px_sl) * r["qty"] if short else (px_sl - r["entry"]) * r["qty"]
    fee = r["fee"] if r["fee"] is not None else 0.0
    return {"why": why, "px": round(px_sl, 4), "gross": round(gross, 2),
            "net": round(gross - fee, 2), "sessions": sessions, "gap": gap}


def day_cluster(pairs):
    if len(pairs) < 3:
        return {"n": len(pairs)}
    by_day, cnt = collections.defaultdict(float), collections.Counter()
    for v, d in pairs:
        by_day[d] += v
        cnt[d] += 1
    m = st.mean(v for v, _ in pairs)
    k = len(by_day)
    out = {"n": len(pairs), "days": k, "mean": round(m, 4), "median": round(st.median(v for v, _ in pairs), 4),
           "win_pct": round(sum(v > 0 for v, _ in pairs) / len(pairs) * 100, 1)}
    if k >= 3:
        z = [by_day[d] - m * cnt[d] for d in by_day]
        se = math.sqrt(k / (k - 1) * sum((x - st.mean(z)) ** 2 for x in z)) / len(pairs)
        if se > 0:
            out["t_day_clustered"] = round(m / se, 2)
    return out


def paired_summary(recs, key):
    pairs = [(x[key] - x["actual_net"], x["date"]) for x in recs if x.get(key) is not None]
    if not pairs:
        return {"n": 0}
    vals = sorted(v for v, _ in pairs)
    keep = sorted(range(len(pairs)), key=lambda i: -abs(pairs[i][0]))[3:]
    rest = [pairs[i][0] for i in keep]
    notional = sum(x["notional"] for x in recs if x.get(key) is not None)
    mean = st.mean(vals)
    s = day_cluster(pairs)
    s.setdefault("mean", round(mean, 4))
    s.setdefault("median", round(st.median(vals), 4))
    avg_notional = notional / len(pairs) if notional else 0
    bps = mean / avg_notional * 1e4 if avg_notional else None
    s.update({
        "sum_usd": round(sum(vals), 2),
        "mean_excl_top3": round(st.mean(rest), 4) if rest else None,
        "mean_bps_per_trade": round(bps, 2) if bps is not None else None,
        "within_kbar_bias": (abs(bps) < KBAR_BIAS_BPS) if bps is not None else None,
    })
    return s


def _sessions_through_first_complete(sessions):
    """保留到首个完整交易日为止的连续路径；半日市 bars 也真实参与路径。"""
    path = [sessions[0]]
    for day, bars in sessions[1:]:
        path.append((day, bars))
        if bars and bars[-1][0] >= f"{day} 15:59:00":
            return path
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DATA / "ftseek_us.db"))
    ap.add_argument("--from", dest="start", default="2026-11-01")
    ap.add_argument("--to", dest="end", default="2026-12-11")
    ap.add_argument("--reasons", default=",".join(DEFAULT_REASONS))
    ap.add_argument("--out", default=str(DATA / "reports" / "deb20261211_post_exit_path_ruler.json"))
    args = ap.parse_args()
    reasons = tuple(x.strip() for x in args.reasons.split(",") if x.strip())
    arm_pct, arm_src = _arm_pct()
    now_et = datetime.now(ET).replace(tzinfo=None)

    rows = load_cohort(args.db, args.start, args.end, reasons)
    report = {"meta": {"window": [args.start, args.end], "reasons": list(reasons),
                       "arm_pct": arm_pct, "arm_pct_source": arm_src,
                       "slip_bps": SLIP_BPS, "kbar_bias_bps": KBAR_BIAS_BPS,
                       "coverage_gate": COVERAGE_GATE, "c2_max_sessions": C2_MAX_SESSIONS,
                       "generated_et": now_et.isoformat(timespec="seconds"),
                       "verdict_class": "DESCRIPTIVE_ONLY"}}

    report["L1_geometry"] = l1_geometry(rows, arm_pct)

    l2, cf = [], []
    basis_mix = collections.Counter()
    for r in rows:
        if not r["exit_dt"] or not r["sl"] or not r["qty"]:
            SENTINELS["no_exit_ts_or_sl"].append(f"{r['date']} {r['symbol']}")
            continue
        day = r["exit_dt"].strftime("%Y-%m-%d")
        bars, basis = day_bars(r["symbol"], day)
        if not bars:
            SENTINELS["no_bars"].append(f"{r['date']} {r['symbol']}")
            continue
        if day == now_et.strftime("%Y-%m-%d") and now_et.hour < 16:
            SENTINELS["partial_day"].append(f"{r['date']} {r['symbol']}")
            continue
        if bars[-1][0] < f"{day} 15:59:00":
            SENTINELS["day_bars_truncated"].append(f"{r['date']} {r['symbol']} last={bars[-1][0]}")
            continue
        basis_mix[basis] += 1
        sessions = [(day, bars)]
        for d in future_session_days(r["symbol"], day)[:C2_MAX_SESSIONS - 1]:
            b2, _ = day_bars(r["symbol"], d)
            if b2:
                sessions.append((d, b2))

        # L2 预注册范围=出场当日＋次一完整交易日；缺次日不混成纯同日样本。
        path_sessions = _sessions_through_first_complete(sessions)
        next_bars = ([b for _, session_bars in path_sessions[1:] for b in session_bars]
                     if path_sessions else None)
        if next_bars is None:
            SENTINELS["l2_next_day_missing"].append(f"{r['date']} {r['symbol']} exit_day={day}")
        else:
            rec = _scan_exit_day(r, bars, day, next_bars=next_bars)
            if rec:
                rec["bar_basis"] = basis
                l2.append(rec)
            else:
                SENTINELS["no_bars_after_exit"].append(f"{r['date']} {r['symbol']} exit={r['exit_dt']}")
        notional = r["entry"] * r["qty"]
        c1 = _cf_c1(r, bars, day)
        c2 = None
        if len(sessions) == C2_MAX_SESSIONS:
            c2 = _cf_c2(r, sessions)
        else:
            SENTINELS["c2_horizon_truncated"].append(f"{r['date']} {r['symbol']} sessions={len(sessions)}")
        cf.append({"date": r["date"], "symbol": r["symbol"], "dir": r["dir"], "reason": r["reason"],
                   "actual_net": r["net"], "notional": round(notional, 2),
                   "c1_net": c1["net"] if c1 else None, "c1_why": c1["why"] if c1 else None,
                   "c2_net": c2["net"] if c2 else None, "c2_why": c2["why"] if c2 else None,
                   "c2_sessions": c2["sessions"] if c2 else None, "c2_gap": c2["gap"] if c2 else None,
                   "bar_basis": basis})

    n_cohort = len(rows)
    covered = len(l2)
    report["coverage"] = {"cohort": n_cohort, "with_post_exit_bars": covered,
                          "share": round(covered / n_cohort, 3) if n_cohort else None,
                          "overnight_in_cohort": sum(1 for r in rows if r["overnight"]),
                          "bar_basis_mix": dict(basis_mix),
                          "gate_pass": (covered / n_cohort >= COVERAGE_GATE) if n_cohort else False}

    if l2:
        fav_r = [x["post_fav_in_r"] for x in l2 if x["post_fav_in_r"] is not None]
        adv_r = [x["post_adv_in_r"] for x in l2 if x["post_adv_in_r"] is not None]
        orders = collections.Counter(x["order"] for x in l2)
        judge = orders["R1_FIRST"] + orders["SL_FIRST"]
        report["L2_path"] = {
            "n": len(l2),
            "post_fav_pct": {"median": round(st.median(x["post_fav_pct"] for x in l2), 4),
                             "mean": round(st.mean(x["post_fav_pct"] for x in l2), 4)},
            "post_adv_pct": {"median": round(st.median(x["post_adv_pct"] for x in l2), 4),
                             "mean": round(st.mean(x["post_adv_pct"] for x in l2), 4)},
            "post_fav_in_r": {"median": round(st.median(fav_r), 4) if fav_r else None,
                              "mean": round(st.mean(fav_r), 4) if fav_r else None},
            "post_adv_in_r": {"median": round(st.median(adv_r), 4) if adv_r else None,
                              "mean": round(st.mean(adv_r), 4) if adv_r else None},
            "order_counts": dict(orders),
            "share_r1_first_of_judgeable": round(orders["R1_FIRST"] / judge, 3) if judge else None,
            "judgeable_n": judge,
            "by_reason": {k: {"n": sum(1 for x in l2 if x["reason"] == k),
                              "median_post_fav_in_r": round(st.median([x["post_fav_in_r"] for x in l2
                                                                      if x["reason"] == k and x["post_fav_in_r"] is not None]), 4)}
                          for k in sorted({x["reason"] for x in l2})},
        }

    if cf:
        report["L3_counterfactual"] = {
            "n": len(cf),
            "actual_net_sum": round(sum(x["actual_net"] for x in cf), 2),
            "C1_EOD": paired_summary(cf, "c1_net"),
            "C2_1R_SL": paired_summary(cf, "c2_net"),
            "c2_why_counts": dict(collections.Counter(x["c2_why"] for x in cf if x["c2_why"])),
            "c2_gap_share": round(sum(1 for x in cf if x["c2_gap"]) / len(cf), 3),
            "by_reason": {k: {"C1": paired_summary([x for x in cf if x["reason"] == k], "c1_net"),
                              "C2": paired_summary([x for x in cf if x["reason"] == k], "c2_net")}
                          for k in sorted({x["reason"] for x in cf})},
        }

    report["sentinels"] = {k: (v[:40] if isinstance(v, list) else v) for k, v in SENTINELS.items()}
    report["sentinels_counts"] = {k: len(v) for k, v in SENTINELS.items()}
    report["trades"] = cf
    report["l2_trades"] = l2

    # ── 事后诊断 (非预注册读数, 仅供复核; 不得用于判据) ──
    ph = {}
    if cf:
        g = collections.defaultdict(list)
        for x in cf:
            if x["c2_net"] is not None:
                g[x["c2_why"]].append(x)
        ph["c2_by_why"] = {k: {"n": len(v),
                               "cf_net_sum": round(sum(x["c2_net"] for x in v), 2),
                               "actual_net_sum": round(sum(x["actual_net"] for x in v), 2),
                               "delta_sum": round(sum(x["c2_net"] - x["actual_net"] for x in v), 2),
                               "delta_mean": round(st.mean(x["c2_net"] - x["actual_net"] for x in v), 2)}
                           for k, v in sorted(g.items())}
    if l2:
        ph["l2_symmetry"] = {
            "share_post_fav_gt_post_adv": round(sum(1 for x in l2 if x["post_fav_pct"] > x["post_adv_pct"]) / len(l2), 3),
            "median_fav_over_adv": round(st.median([x["post_fav_pct"] / x["post_adv_pct"]
                                                    for x in l2 if x["post_adv_pct"] > 0]), 3),
        }
    report["post_hoc_diagnostics"] = ph

    # ── 预注册读数 (V0–V4), 规则见 docstring, 运行前写死 ──
    ro = {}
    cov = report["coverage"]
    ro["V0_coverage"] = ("PASS" if cov["gate_pass"] else "INCONCLUSIVE_COVERAGE")
    g = report["L1_geometry"]
    med_ex_atr = g["exit_atr_mult"]["median"] if g["exit_atr_mult"] else None
    ro["V1_geometry"] = (f"exit_atr_multiple 中位 {med_ex_atr} < 0.25 ⇒ 出场线位于 0.25 ATR 噪声带内"
                         if med_ex_atr is not None and med_ex_atr < 0.25 else
                         f"exit_atr_multiple 中位 {med_ex_atr} ≥ 0.25 ⇒ 不成立")
    if "L2_path" in report and report["L2_path"]["share_r1_first_of_judgeable"] is not None:
        s = report["L2_path"]["share_r1_first_of_judgeable"]
        jn = report["L2_path"]["judgeable_n"]
        ro["V2_path"] = ("share(R1_FIRST) < 25% ⇒ 出场后同向延伸不足以支持'砍掉趋势'假设" if s < 0.25
                         else ("share(R1_FIRST) ≥ 50% ⇒ H2 值得另立 RFC" if s >= 0.50
                               else f"share(R1_FIRST)={s} 落在 25–50% ⇒ 只并列披露, 不作方向性表述"))
        # 披露而非改判据: V2 预注册时未设 n 下限, 实测 judgeable 远小于 30 ⇒ 按本仓 n<30 只描述不裁决
        ro["V2_judgeable_n"] = jn
        ro["V2_underpowered"] = jn < 30
    if "L3_counterfactual" in report:
        for k in ("C1_EOD", "C2_1R_SL"):
            d = report["L3_counterfactual"][k]
            if d.get("n"):
                ok = d["mean"] > 0 and (d.get("mean_excl_top3") or 0) > 0 and (d.get("t_day_clustered") or 0) > 2
                ro[f"V3_{k}"] = ("配对差>0 且剔top3>0 且日聚类t>2 ⇒ 仅构成另立RFC+影子的理由, 不构成转正" if ok
                                 else f"配对差均值 {d['mean']}，但未同时满足 均值>0/剔top3>0/日聚类t>2；不构成另立RFC理由")
                ro[f"V4_{k}"] = ("K 线 ±13bps 偏差内不可判" if d.get("within_kbar_bias") else "超出 K 线偏差带")
    report["readout"] = ro

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: report[k] for k in ("meta", "coverage", "L1_geometry", "L2_path",
                                             "L3_counterfactual", "sentinels_counts", "readout")
                      if k in report}, ensure_ascii=False, indent=1, default=str))
    print("report ->", args.out)


if __name__ == "__main__":
    main()
