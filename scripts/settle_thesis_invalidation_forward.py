#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""论点失效退出前瞻攒样结算器 (B1, DEB-20261205-thesis-invalidation §3/§6/§8).

用户 2026-12-08「同意」= 批准 record-only 前瞻攒样 + 先覆盖审计 (白名单扩张暂缓)。
复用 RFC-213 资产: 判定 = 生产纯函数 app/playbook/pullback_failure.evaluate_pullback
(R10/R11, 含 plan_gap≤1% 门); 12-05 历史配对 (/tmp/thesis_invalidation_paired_1205)
INCONCLUSIVE 只作假设生成, 不入本判据 cohort (禁跨窗混算, 同 RFC-220 era 分段先例)。

预注册 (读数前写死, 改=重裁):
  cohort = PULLBACK_LIMIT 指令关联 ∧ trade_date>=FORWARD_START(2026-12-09) ∧
           data_quality clean/real ∧ 非 POSITION_SYNC/MANUAL ∧ 已平 ∧ pnl_net 已知
           (缺费不填零: pnl_net 双缺行剔出单列, 同审计 #12 口径);
  判定 known_at = fill 后第二根完整 5m 窗口 end + 1min (observed), 绝不时间穿越;
  A = 实际退出; B = FAILED_RECLAIM → known_at 后下一根 1m bar 开盘 +3bps 不利滑点早退,
      WAIT → 持到 planned_stop_loss 触碰或实际退出 (先到者); 费用同尺 estimate_round_trip;
  parity 门: |模型A费−fees_est| 或 |模型A净−pnl_net| > $0.02 ⇒ FIDELITY_FAIL;
  五证据门 (DEB §3.3 逐字):
    ①降亏损: B avgL/左尾(<−$100 笔数/worst5) 较 A 下降;
    ②不伤赢家: 右尾(>+$50 笔数/top5) 不减 ∧ 赢家保留率≥90% (误杀≤10%);
    ③净增量: ΣΔ_net>0 ∧ 日聚类 CI80 下界>0 ∧ |mean|>MDE80 (t 分布, 同 12-05 测量);
    ④稳健: 0bps/剔最大|Δ|单笔/剔最大|ΣΔ|日/前后半窗 均与主读数同向;
    ⑤样本: n≥30 独立仓 ∧ ≥10 ET 日。
  verdict: n<30 或 days<10 ⇒ KEEP_SAMPLING; parity 破 ⇒ FIDELITY_FAIL;
    五门全过 ⇒ PASS_FOR_USER_ADJUDICATION (上线仍须独立前瞻 n≥120/≥20 ET 日 + 用户另裁);
    ΣΔ≤0 ∧ CI80 上界<0 ⇒ NOT_WORTH; 其余 ⇒ INCONCLUSIVE。不自动部署、不换阈值救参。

record-only: 交易库 mode=ro+query_only, 零下单/零交易DB写/零推送/零模型券商调用。
产物: data/shadow/thesis_invalidation_forward/{latest.json,per_trade.jsonl,coverage_audit.json}
回滚: 注释 cron 行 + .env.us THESIS_INVALIDATION_FORWARD=0 (每轮现读, 无需重启)。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.playbook.pullback_failure import (  # noqa: E402
    aggregate_1m_to_5m, evaluate_pullback, _dt, _bar_key, _entry_window_end)
from app.execution.fee_model import estimate_round_trip  # noqa: E402
from scipy import stats as sst  # noqa: E402

DB = ROOT / "data" / "ftseek_us.db"
BARS_DIR = ROOT / "data" / "replay_bars_1m"
OUT = ROOT / "data" / "shadow" / "thesis_invalidation_forward"

# ── 预注册常量 (冻结, 改=重裁) ──────────────────────────────────────────────
FORWARD_START = "2026-12-09"
SLIP_BPS = 3.0 / 10000.0
PARITY_TOL = 0.02
MIN_N = 30
MIN_DAYS = 10
FLIP_CRITERIA = ("five prereg gates (DEB-20261205-thesis-invalidation §3.3): "
                 "avgL/left-tail down AND winner retention>=90% AND sum_delta>0 AND "
                 "day-clustered CI80 lo>0 AND |mean|>MDE80 AND robustness same-sign AND "
                 "n>=30 trades AND >=10 ET days; deployment additionally requires "
                 "independent forward n>=120/>=20 ET days + separate user adjudication")

COHORT_SQL = """
SELECT t.id, t.trade_date, t.symbol, t.direction, t.entry_time, t.exit_time,
       t.entry_price, t.exit_price, t.quantity, t.pnl_net, t.realized_pnl,
       t.fees_est, t.exit_reason, t.metadata_json
  FROM trade_records t
 WHERE t.trade_date>=? AND t.data_quality IN ('clean','real')
   AND t.source_type NOT IN ('POSITION_SYNC','MANUAL')
   AND t.exit_time IS NOT NULL AND t.exit_time!=''
 ORDER BY t.id
"""
INSTR_SQL = """
SELECT id, date, symbol, direction, raw_instruction_json
  FROM playbook_instructions WHERE date>=?
"""


def _connect():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    conn.row_factory = sqlite3.Row
    return conn


def _load_cohort(conn, start):
    instr = {}
    for r in conn.execute(INSTR_SQL, (start,)):
        try:
            raw = json.loads(r["raw_instruction_json"] or "{}")
        except Exception:
            raw = {}
        if raw.get("entry_archetype") == "PULLBACK_LIMIT":
            instr[r["id"]] = {
                "date": r["date"], "symbol": r["symbol"], "instr_dir": r["direction"],
                "pivot": (raw.get("confirmation") or {}).get("price_level"),
                "psl": raw.get("planned_stop_loss"),
            }
    cohort, net_unknown, open_n = [], [], 0
    for r in conn.execute(COHORT_SQL, (start,)):
        try:
            md = json.loads(r["metadata_json"] or "{}")
        except Exception:
            md = {}
        pid = md.get("playbook_instruction_id")
        if pid not in instr:
            continue
        if r["pnl_net"] is None:
            net_unknown.append({"trade_id": r["id"], "symbol": r["symbol"],
                                "day": r["trade_date"]})
            continue
        ins = instr[pid]
        cohort.append({
            "trade_id": r["id"], "trade_date": r["trade_date"], "symbol": r["symbol"],
            "direction": r["direction"], "entry_time": r["entry_time"],
            "exit_time": r["exit_time"], "fill": float(r["entry_price"]),
            "exit_price": float(r["exit_price"]), "qty": float(r["quantity"]),
            "pnl_net": float(r["pnl_net"]),
            "fees_est": float(r["fees_est"]) if r["fees_est"] is not None else None,
            "exit_reason": r["exit_reason"],
            "pivot": ins["pivot"], "psl": ins["psl"], "instr_dir": ins["instr_dir"],
            "sym_file": ins["symbol"].replace(".", "_") + ".json",
        })
    for r in conn.execute(
            "SELECT COUNT(*) FROM trade_records WHERE trade_date>=? AND data_quality IN ('clean','real') "
            "AND source_type NOT IN ('POSITION_SYNC','MANUAL') AND (exit_time IS NULL OR exit_time='')",
            (start,)):
        open_n = r[0]
    return cohort, net_unknown, open_n


_bars_cache: dict = {}


def sym_bars(sym_file):
    if sym_file not in _bars_cache:
        try:
            raw = json.load(open(BARS_DIR / sym_file))
        except (FileNotFoundError, json.JSONDecodeError):
            _bars_cache[sym_file] = None
            return None
        rows = []
        for b in raw:
            ts = str(b[0])
            if len(ts) >= 16:
                rows.append((ts[:16], float(b[1]), float(b[2]), float(b[3]), float(b[4])))
        rows.sort(key=lambda x: x[0])
        _bars_cache[sym_file] = rows
    return _bars_cache[sym_file]


def day_bars(sym_file, day):
    rows = sym_bars(sym_file)
    if rows is None:
        return None
    out = []
    for t in rows:
        if t[0][:10] == day:
            out.append({"time": t[0] + ":00", "open": t[1], "high": t[2],
                        "low": t[3], "close": t[4]})
        elif out:
            break
    return out


def next_bar_after(sym_file, when_iso):
    rows = sym_bars(sym_file)
    if rows is None:
        return None
    key = when_iso[:16].replace("T", " ")
    for t in rows:
        if t[0] > key:
            return t
    return None


def judge(rec):
    """生产纯函数判定; known_at = fill 后第二根完整 5m end + 1min (不时间穿越)."""
    entry = _dt(rec["entry_time"])
    rec["entry_dt"] = entry.isoformat() if entry else None
    if entry is None:
        rec.update(decision="ABSTAIN", reason="entry_time_unparseable", cohort_tag="EXCLUDE_OTHER")
        return rec
    day = entry.date().isoformat()
    db = day_bars(rec["sym_file"], day)
    if not db:
        rec.update(decision="ABSTAIN", reason="no_1m_bars", cohort_tag="NO_BAR_COVERAGE")
        return rec
    eod = entry.replace(hour=23, minute=59, second=0, microsecond=0)
    windows = aggregate_1m_to_5m(db, observed_at=eod)
    ewe = _bar_key(_entry_window_end(entry))
    w_after = [w for w in windows if w["end"] > ewe]
    if len(w_after) < 2:
        rec.update(decision="ABSTAIN", reason="insufficient_complete_5m", cohort_tag="EXCLUDE_OTHER")
        return rec
    observed = _dt(w_after[1]["end"]) + timedelta(minutes=1)
    out = evaluate_pullback(direction=rec["direction"], pivot=rec["pivot"],
                            fill_price=rec["fill"], entry_time=rec["entry_time"],
                            bars_1m=db, observed_at=observed.isoformat())
    rec["decision"] = out["decision"]
    rec["reason"] = out["reason"]
    rec["plan_gap_pct"] = out.get("plan_gap_pct")
    rec["known_at"] = observed.isoformat()
    rec["bar2_end"] = (out.get("bar2") or {}).get("end")
    if out["decision"] in ("FAILED_RECLAIM", "WAIT"):
        rec["cohort_tag"] = "MAIN"
    elif out["reason"] == "plan_gap_stale":
        rec["cohort_tag"] = "NOT_PULLBACK_ABSTAIN"
    else:
        rec["cohort_tag"] = "EXCLUDE_OTHER"
    if rec["cohort_tag"] == "NOT_PULLBACK_ABSTAIN":
        diag = evaluate_pullback(direction=rec["direction"], pivot=rec["pivot"],
                                 fill_price=rec["fill"], entry_time=rec["entry_time"],
                                 bars_1m=db, observed_at=observed.isoformat(),
                                 max_plan_gap_pct=1e9)
        rec["diag_decision"] = diag["decision"]
    return rec


def _slip(px, direction, bps):
    short = str(direction).upper() in ("SHORT", "SELL", "SELL_SHORT")
    return px * (1 + bps) if short else px * (1 - bps)


def arm_B(rec, bps):
    dr = rec["direction"]
    dec = rec.get("diag_decision") if rec["cohort_tag"] == "NOT_PULLBACK_ABSTAIN" else rec["decision"]
    if dec == "FAILED_RECLAIM":
        nb = next_bar_after(rec["sym_file"], rec["known_at"])
        if nb is None:
            return {"path": "EARLY_NO_BAR", "exit_time": None, "exit_px": None}
        return {"path": "EARLY_NEXT_BAR", "exit_time": nb[0] + ":00",
                "exit_px": round(_slip(nb[1], dr, bps), 6),
                "next_day": nb[0][:10] != rec["entry_dt"][:10]}
    if rec["psl"] is None:
        return {"path": "WAIT_NO_PSL_FALLBACK_ACTUAL",
                "exit_time": rec["exit_time"], "exit_px": rec["exit_price"]}
    sl = float(rec["psl"])
    rows = sym_bars(rec["sym_file"])
    if rows is None:
        return {"path": "WAIT_NO_BAR_FALLBACK_ACTUAL",
                "exit_time": rec["exit_time"], "exit_px": rec["exit_price"]}
    et_key = (rec["entry_dt"] or "")[:16].replace("T", " ")
    xt_key = (_dt(rec["exit_time"]).isoformat() if rec["exit_time"] else "")[:16].replace("T", " ")
    short = str(dr).upper() in ("SHORT", "SELL", "SELL_SHORT")
    for t in rows:
        if t[0] <= et_key:
            continue
        if xt_key and t[0] > xt_key:
            break
        o, h, l = t[1], t[2], t[3]
        touched = h >= sl if short else l <= sl
        if touched:
            fill_raw = (o if o >= sl else h) if short else (o if o <= sl else l)
            return {"path": "WAIT_SL_TOUCHED", "exit_time": t[0] + ":00",
                    "exit_px": round(_slip(fill_raw, dr, bps), 6),
                    "next_day": t[0][:10] != rec["entry_dt"][:10]}
    return {"path": "WAIT_HOLD_TO_ACTUAL",
            "exit_time": rec["exit_time"], "exit_px": rec["exit_price"]}


def model_net(rec, exit_px, exit_day):
    dr = rec["direction"]
    sgn = -1 if str(dr).upper() in ("SHORT", "SELL", "SELL_SHORT") else 1
    gross = sgn * rec["qty"] * (exit_px - rec["fill"])
    fees = estimate_round_trip(rec["qty"], rec["fill"], exit_px, dr,
                               rec["trade_date"], exit_day)
    return gross, fees["total"], gross - fees["total"]


def gstats(rows, key_net):
    if not rows:
        return {"n": 0}
    pn = [r[key_net] for r in rows]
    wins = [p for p in pn if p > 0]
    losses = [p for p in pn if p <= 0]
    return {"n": len(rows), "net": round(sum(pn), 2), "mean": round(sum(pn) / len(pn), 2),
            "avgW": round(sum(wins) / len(wins), 2) if wins else None,
            "avgL": round(sum(losses) / len(losses), 2) if losses else None,
            "n_lt_m100": sum(1 for p in pn if p < -100),
            "n_gt_p50": sum(1 for p in pn if p > 50),
            "worst5": sorted(round(p, 2) for p in pn)[:5],
            "best5": sorted(round(p, 2) for p in pn)[-5:]}


def cluster_stats(rows):
    d = defaultdict(list)
    for r in rows:
        d[r["trade_date"]].append(r["delta_net"])
    dm = {k: sum(v) / len(v) for k, v in d.items()}
    days = sorted(dm)
    vals = [dm[k] for k in days]
    n = len(vals)
    if n < 2:
        return {"n_days": n, "mean": None, "se": None, "ci80_lo": None, "ci80_hi": None,
                "mde80": None, "sum_daily": round(sum(vals), 2) if vals else 0}
    mean = statistics.mean(vals)
    se = statistics.stdev(vals) / math.sqrt(n)
    df = n - 1
    t90 = float(sst.t.ppf(0.90, df))
    t975 = float(sst.t.ppf(0.975, df))
    return {"n_days": n, "mean": round(mean, 2), "se": round(se, 3),
            "ci80_lo": round(mean - t90 * se, 2), "ci80_hi": round(mean + t90 * se, 2),
            "mde80": round((t90 + t975) * se, 2), "sum_daily": round(sum(vals), 2),
            "first_day": days[0], "last_day": days[-1]}


def settle(cohort):
    results = [judge(dict(t)) for t in cohort]
    paired, paths = [], defaultdict(int)
    for rec in results:
        ex = _dt(rec["exit_time"])
        rec["exit_dt"] = ex.isoformat() if ex else None
        if rec["cohort_tag"] not in ("MAIN", "NOT_PULLBACK_ABSTAIN"):
            continue
        gA, fA, nA = model_net(rec, rec["exit_price"], (rec["exit_dt"] or rec["trade_date"])[:10])
        rec.update(gross_A=round(gA, 4), fee_A=round(fA, 4), net_A=round(nA, 4))
        rec["parity_fee"] = round(abs(fA - (rec["fees_est"] if rec["fees_est"] is not None else fA)), 4)
        rec["parity_net"] = round(abs(nA - rec["pnl_net"]), 4)
        b = arm_B(rec, SLIP_BPS)
        paths[b["path"]] += 1
        if b["exit_px"] is None:
            rec.update(path=b["path"], delta_net=None, modeled=False)
            paired.append(rec)
            continue
        gB, fB, nB = model_net(rec, b["exit_px"], (b["exit_time"] or rec["trade_date"])[:10])
        rec.update(path=b["path"], exit_time_B=b["exit_time"], exit_px_B=b["exit_px"],
                   gross_B=round(gB, 4), fee_B=round(fB, 4), net_B=round(nB, 4),
                   delta_net=round(nB - nA, 4), delta_gross=round(gB - gA, 4),
                   next_day_exit=bool(b.get("next_day")), modeled=True)
        paired.append(rec)

    n_fidelity = sum(1 for r in paired
                     if r.get("parity_fee", 0) > PARITY_TOL or r.get("parity_net", 0) > PARITY_TOL)
    fidelity_fail = n_fidelity > 0
    MAIN = [r for r in paired if r["cohort_tag"] == "MAIN" and r.get("modeled")]
    ABST = [r for r in paired if r["cohort_tag"] == "NOT_PULLBACK_ABSTAIN" and r.get("modeled")]

    S_A, S_B = gstats(MAIN, "net_A"), gstats(MAIN, "net_B")
    deltas = [r["delta_net"] for r in MAIN]
    sum_d = sum(deltas)
    mean_d = sum_d / len(deltas) if deltas else 0.0
    cl = cluster_stats(MAIN)
    dead = [r for r in MAIN if r["decision"] == "FAILED_RECLAIM"]

    g1 = {"avgL_down": (S_A.get("avgL") or 0) < (S_B.get("avgL") or 0),
          "left_tail_count_down": S_B.get("n_lt_m100", 0) < S_A.get("n_lt_m100", 0),
          "worst5_up": sum(S_B.get("worst5", [])) > sum(S_A.get("worst5", []))}
    g1["pass"] = all(g1.values()) if MAIN else False
    winA = [r for r in MAIN if r["net_A"] > 0]
    kept = sum(1 for r in winA if r["net_B"] > 0)
    retention = kept / len(winA) if winA else None
    g2 = {"right_tail_count": S_B.get("n_gt_p50", 0) >= S_A.get("n_gt_p50", 0),
          "top5_sum": sum(S_B.get("best5", [])) >= sum(S_A.get("best5", [])),
          "winner_retention_pct": round(retention * 100, 2) if retention is not None else None,
          "misfire_pct": round((len(winA) - kept) / len(winA) * 100, 2) if winA else None}
    g2["pass"] = bool(g2["right_tail_count"] and g2["top5_sum"]
                      and retention is not None and retention >= 0.90)
    g3 = {"sum_delta": round(sum_d, 2), "mean_delta": round(mean_d, 2),
          "ci80_lo": cl["ci80_lo"], "mde80": cl["mde80"]}
    g3["pass"] = bool(sum_d > 0 and cl["ci80_lo"] is not None and cl["ci80_lo"] > 0
                      and abs(mean_d) > (cl["mde80"] or 1e9))

    rob = {}
    if MAIN:
        d0 = []
        for rec in MAIN:
            b = arm_B(rec, 0.0)
            if b["exit_px"] is None:
                continue
            _, _, nB = model_net(rec, b["exit_px"], (b["exit_time"] or rec["trade_date"])[:10])
            d0.append(nB - rec["net_A"])
        rob["slip0_sum"] = round(sum(d0), 2)
        rob["slip3_sum"] = round(sum_d, 2)
        ms = sorted(MAIN, key=lambda r: abs(r["delta_net"]))
        rob["drop_max_trade_sum"] = round(sum(r["delta_net"] for r in ms[:-1]), 2)
        dd = defaultdict(float)
        for r in MAIN:
            dd[r["trade_date"]] += r["delta_net"]
        worst_day = max(dd, key=lambda k: abs(dd[k]))
        rob["drop_max_day"] = worst_day
        rob["drop_max_day_sum"] = round(sum(v for k, v in dd.items() if k != worst_day), 2)
        days = sorted(dd)
        mid = days[len(days) // 2]
        rob["first_half_sum"] = round(sum(v for k, v in dd.items() if k < mid), 2)
        rob["second_half_sum"] = round(sum(v for k, v in dd.items() if k >= mid), 2)
        sign = 1 if sum_d > 0 else -1
        rob["pass"] = bool(
            sum(d0) * sign > 0
            and rob["drop_max_trade_sum"] * sign > 0
            and rob["drop_max_day_sum"] * sign > 0
            and rob["first_half_sum"] * sign > 0
            and rob["second_half_sum"] * sign > 0)
    else:
        rob["pass"] = False
    g5 = {"n": len(MAIN), "n_days": cl["n_days"],
          "pass": len(MAIN) >= MIN_N and cl["n_days"] >= MIN_DAYS}

    gates = {"g1_loss_down": g1, "g2_winners_kept": g2, "g3_net_increment": g3,
             "g4_robustness": rob, "g5_sample": g5}
    if len(MAIN) < MIN_N or cl["n_days"] < MIN_DAYS:
        verdict = "KEEP_SAMPLING"
    elif fidelity_fail:
        verdict = "FIDELITY_FAIL"
    elif all(g["pass"] for g in gates.values()):
        verdict = "PASS_FOR_USER_ADJUDICATION"
    elif sum_d <= 0 and cl["ci80_hi"] is not None and cl["ci80_hi"] < 0:
        verdict = "NOT_WORTH"
    else:
        verdict = "INCONCLUSIVE"

    tags = defaultdict(int)
    for r in results:
        tags[r["cohort_tag"]] += 1
    return {
        "schema": "thesis_invalidation_forward_v1",
        "prereg": {"forward_start": FORWARD_START, "slip_bps": 3.0, "parity_tol": PARITY_TOL,
                   "min_n": MIN_N, "min_days": MIN_DAYS, "flip_criteria": FLIP_CRITERIA},
        "summary": {"n_cohort": len(cohort), "n_pairs": len(MAIN),
                    "n_dead": len(dead), "n_days": cl["n_days"],
                    "n_diag_abstain": len(ABST), "cohort_tags": dict(tags),
                    "paths": dict(paths), "n_fidelity_fail": n_fidelity},
        "arm_A": S_A, "arm_B": S_B, "day_cluster": cl,
        "gates": gates, "verdict": verdict,
        "interpretation_guard": "record-only 反事实非可成交净值; 本读数≠盈利证明; "
                                "PASS 后仍须独立前瞻 n>=120/>=20 ET 日 + 用户另裁才上线; "
                                "12-05 历史配对 INCONCLUSIVE 只作假设生成, 与本前瞻窗不混算; "
                                "1m bar 收盘近似非 tick 真值; 组合容量/并发/借券费未验",
        "pairs": paired,
    }


def coverage_audit(conn, days):
    """只读覆盖审计: 近 days 日 PULLBACK_LIMIT 仓的可判定覆盖 (白名单扩张裁决输入)."""
    from zoneinfo import ZoneInfo
    now_et = datetime.now(ZoneInfo("America/New_York"))
    start = (now_et - timedelta(days=days)).strftime("%Y-%m-%d")
    cohort, net_unknown, open_n = _load_cohort(conn, start)
    results = [judge(dict(t)) for t in cohort]
    tags = defaultdict(int)
    reasons = defaultdict(int)
    no_bar_symbols = set()
    for r in results:
        tags[r["cohort_tag"]] += 1
        if r["cohort_tag"] == "NO_BAR_COVERAGE":
            no_bar_symbols.add(r["symbol"])
        if r["decision"] == "ABSTAIN":
            reasons[r["reason"]] += 1
    n = len(results)
    return {
        "schema": "thesis_invalidation_coverage_audit_v1",
        "window_days": days, "start": start,
        "n_pullback_closed": n, "n_open_excluded": open_n,
        "n_net_unknown_excluded": len(net_unknown),
        "judgeable_main": tags["MAIN"],
        "judgeable_pct": round(tags["MAIN"] / n * 100, 2) if n else None,
        "no_bar_coverage": tags["NO_BAR_COVERAGE"],
        "no_bar_symbols": sorted(no_bar_symbols),
        "chase_abstain": tags["NOT_PULLBACK_ABSTAIN"],
        "exclude_other": tags["EXCLUDE_OTHER"],
        "abstain_reasons": dict(reasons),
        "whitelist_1m_files": len(list(BARS_DIR.glob("US_*.json"))) if BARS_DIR.exists() else 0,
        "note": "覆盖审计只读; 白名单扩张是否批准须用户另裁 (API 配额成本); "
                "judgeable_pct 低 ⇒ 攒样可能偏向白名单票, 选择偏差须披露",
    }


def _atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coverage-audit", action="store_true")
    ap.add_argument("--days", type=int, default=45)
    args = ap.parse_args()
    if os.getenv("THESIS_INVALIDATION_FORWARD", "0").strip().lower() not in ("1", "true", "yes"):
        print("[thesis_invalidation_forward] disabled (THESIS_INVALIDATION_FORWARD!=1)")
        return 0
    conn = _connect()
    try:
        if args.coverage_audit:
            out = coverage_audit(conn, args.days)
            _atomic(OUT / "coverage_audit.json", out)
            print("[thesis_invalidation_forward] coverage: closed=%d judgeable=%s%% no_bar=%d chase=%d -> %s"
                  % (out["n_pullback_closed"], out["judgeable_pct"],
                     out["no_bar_coverage"], out["chase_abstain"], OUT / "coverage_audit.json"))
            return 0
        cohort, net_unknown, open_n = _load_cohort(conn, FORWARD_START)
    finally:
        conn.close()
    report = settle(cohort)
    report["net_unknown_excluded"] = {
        "n": len(net_unknown), "trades": net_unknown,
        "note": "cohort 口径同 12-05 测量: pnl_net 已知才入判据 (不用 realized−fees 替代口径); "
                "缺行剔出单列, 不以毛额冒净额 (缺费不填零)",
    }
    report["n_open_pending"] = open_n
    report["generated"] = datetime.now().isoformat(timespec="seconds")
    _bars_cache.clear()
    _atomic(OUT / "latest.json", report)
    lines = "\n".join(json.dumps(p, ensure_ascii=False) for p in report["pairs"])
    tmp = OUT / "per_trade.jsonl.tmp"
    tmp.write_text(lines + ("\n" if lines else ""), encoding="utf-8")
    tmp.replace(OUT / "per_trade.jsonl")
    print("[thesis_invalidation_forward] verdict=%s n=%d days=%d dead=%d fidelity_fail=%d -> %s"
          % (report["verdict"], report["summary"]["n_pairs"], report["summary"]["n_days"],
             report["summary"]["n_dead"], report["summary"]["n_fidelity_fail"], OUT / "latest.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())