#!/usr/bin/env python3
"""RFC-220 EXT-盘前复活新前瞻窗 · 只读结算器 (record-only, eval_on_demand).

用途: 产出 EXT 入场前瞻 edge 的「三行读数」(RFC-167 §6 形态: 全样本 / 剔最大单笔 / 分 source),
供注册表 ext_revival_forward 计数与到期裁决。**只读 mode=ro, 不取行情/不下单/不写交易 DB/不算 live 收益**。

人群 (复用 M2 SSOT, scripts/deb20261128_ext_premarket_execution_fidelity.py):
  PLAYBOOK_SIM 已平 ∧ A10 ERA ∧ A9 首跑排除 ∧ split_signal_artifact signal ∧
  decision_id 前缀 EXT ∧ entry_session='premarket'。
两臂: strict = 有 point-in-time earnings_report_date (走 C10+C13); research_momentum = 无 (走 C13)。

cohort 制度分段 (RFC-220 §3.1): 判据 cohort = WINDOW_START(2026-12-08) <= trade_date <= WINDOW_DEADLINE(2027-02-28);
  窗前 EXT 笔只作历史参照单列, 死线后成交单列 post_deadline_excluded, **均不入判据** (禁跨制度混算/死线不挪)。
  [批次4 2026-12-04] 缺费不填零: pnl_net 与 fees_est 双缺行净额不可算 ⇒ 剔出判据单列 net_unknown_excluded。
  证据充分性闸 (只扣 PASS 不放宽冻结门): research 独立交易日>=8 (k<8 UNDERPOWERED 同 RFC-188) ∧
  strict 臂有有效财报日期 (earnings_report_date) 才允许 DESCRIPTIVE_PASS; 否则 DESCRIPTIVE_ONLY_INSUFFICIENT_EVIDENCE。

三行净 bps = 10000 × Σpnl_net / Σ入场名义 (net 用 pnl_net, 缺则 realized_pnl − fees_est)。
日聚类: 按 trade_date 聚合日均净 bps, t = mean/(sd/√k), CI80 正态分位 1.2816 (k<8 标 UNDERPOWERED,
  小 k 正态偏窄披露同 RFC-188); MDE80 = (1.2816+0.8416)×sd/√k。

判据 (预注册冻结, RFC-220 §2/§3): 样本门 research n>=60 ∧ strict n>=30 ∧ 合并 n>=120;
  复活门 C13 干净窗净>=30bps ∧ 日聚类|t|>=2 ∧ >=2 自然月同号 ∧ 重叠增量 (重叠增量须另测, 本器只报描述);
  C10 两对照增量各>=30bps **须 M1 前瞻** (本器不算 C10, 标 PENDING_M1)。
  样本门未达 → KEEP_SAMPLING; 达 → 描述性 PASS/FAIL 旗标供用户终裁 (不自动转正)。

诚实边界: fees_est 非 live 逐笔; M2 净+32.72 是 SIM 乐观上界, M3 实盘保真扣减前不得宣称可转正;
  本器读数 ≠ 盈利证明。产物 data/shadow/ext_revival_forward_latest.json (atomic write)。

复现: PYTHONPATH=. ./venv/bin/python scripts/settle_ext_revival_forward.py [--window-start 2026-12-08]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics as st
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))

from scripts.utils.da_sample import split_signal_artifact  # noqa: E402

DB = ROOT / "data" / "ftseek_us.db"
REPORT = ROOT / "data" / "shadow" / "ext_revival_forward_latest.json"
WINDOW_START = "2026-12-08"
WINDOW_DEADLINE = "2027-02-28"
ERA = (
    "AND trade_date >= '2026-07-01' "
    "AND COALESCE(data_quality,'') IN ('clean','real') "
    "AND COALESCE(source_type,'') NOT IN ('POSITION_SYNC','MANUAL')"
)
A9 = "AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')=''"
Z80 = 1.2816  # 正态 80% 双侧分位
ZPOWER = 0.8416  # 80% power


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _meta(r, key):
    try:
        return json.loads(r.get("metadata_json") or "{}").get(key)
    except Exception:
        return None


def _gross(r):
    return _f(r.get("realized_pnl")) or 0.0


def _net(r):
    pn = _f(r.get("pnl_net"))
    return pn if pn is not None else _gross(r) - (_f(r.get("fees_est")) or 0.0)


def _has_net(r):
    """[批次4 2026-12-04] 净额是否可计算 (缺费不填零, 审计 #12)。

    pnl_net 已知 ⇒ True; pnl_net 缺但 fees_est 已知 ⇒ realized−fees 可算 True;
    pnl_net 与 fees_est 双缺 ⇒ 旧 _net 会 realized−0=毛额当净额 (缺费当零) ⇒ False,
    该行剔出判据 cohort 单列 net_unknown_excluded, 绝不以毛额冒充净额。
    """
    return _f(r.get("pnl_net")) is not None or _f(r.get("fees_est")) is not None


def _notional(r):
    return (_f(r.get("entry_price")) or 0.0) * (_f(r.get("quantity")) or 0)


def _bps(rs, valfn):
    notl = sum(_notional(r) for r in rs)
    return 10000 * sum(valfn(r) for r in rs) / notl if notl else 0.0


def _arm(r):
    """按 gate_mode 分臂 (对齐 M2 SSOT: strict 14 / research_momentum 23)。
    gate_mode 缺则回退 erd 有无。C10 子集 = strict 内有 earnings_report_date 者 (另报)。"""
    gm = str(_meta(r, "gate_mode") or "")
    if gm in ("strict", "research_momentum"):
        return gm
    return "strict" if _meta(r, "earnings_report_date") is not None else "research_momentum"


def _has_erd(r):
    return _meta(r, "earnings_report_date") is not None


def _day_cluster(rs):
    """按 trade_date 聚合日均净 bps → t / CI80 / MDE80 (正态, 小 k 披露)."""
    by_day = defaultdict(list)
    for r in rs:
        by_day[str(r.get("trade_date"))].append(r)
    daily = [_bps(g, _net) for g in by_day.values()]
    k = len(daily)
    if k == 0:
        return {"k": 0, "mean": 0.0, "t": None, "ci80": [0.0, 0.0], "mde80": None,
                "underpowered": True}
    mean = st.mean(daily)
    sd = st.pstdev(daily) if k == 1 else st.stdev(daily)
    se = sd / (k ** 0.5) if k else 0.0
    t = mean / se if se else None
    half = Z80 * se
    return {
        "k": k, "mean": round(mean, 4), "sd": round(sd, 4),
        "t": round(t, 4) if t is not None else None,
        "ci80": [round(mean - half, 4), round(mean + half, 4)],
        "mde80": round((Z80 + ZPOWER) * se, 4) if se else None,
        "underpowered": k < 8,
        "small_k_normal_narrow": k < 30,
    }


def _monthly(rs):
    by_m = defaultdict(list)
    for r in rs:
        by_m[str(r.get("trade_date"))[:7]].append(r)
    return {m: {"n": len(g), "net_bps": round(_bps(g, _net), 4)} for m, g in sorted(by_m.items())}


def _arm_stats(rs):
    if not rs:
        return {"n": 0, "net_bps": 0.0, "gross_bps": 0.0, "wr": 0.0, "sum_net": 0.0,
                "day_cluster": _day_cluster([]), "monthly": {}}
    wins = sum(1 for r in rs if _net(r) > 0)
    return {
        "n": len(rs),
        "net_bps": round(_bps(rs, _net), 4),
        "gross_bps": round(_bps(rs, _gross), 4),
        "wr": round(wins / len(rs), 4),
        "sum_net": round(sum(_net(r) for r in rs), 2),
        "day_cluster": _day_cluster(rs),
        "monthly": _monthly(rs),
    }


def _three_rows(rs):
    """RFC-167 §6 三行: 全样本 / 剔最大单笔 / 分 source."""
    all_net = _bps(rs, _net)
    excl = 0.0
    top1 = None
    if rs:
        # 剔「对净额贡献最大」单笔 (按 net$ 绝对贡献排序剔最有利1笔, 同 C17 稳健性口径)
        ordered = sorted(rs, key=_net)
        top1 = ordered[-1]
        rest = ordered[:-1]
        excl = _bps(rest, _net)
    by_source = {}
    for arm in ("strict", "research_momentum"):
        g = [r for r in rs if _arm(r) == arm]
        by_source[arm] = {"n": len(g), "net_bps": round(_bps(g, _net), 4)}
    return {
        "all_net_bps": round(all_net, 4),
        "excl_top1_net_bps": round(excl, 4),
        "top1_symbol": (top1 or {}).get("symbol"),
        "top1_trade_date": (top1 or {}).get("trade_date"),
        "by_source": by_source,
    }


def _months_same_sign(monthly, min_months=2):
    signs = [1 if v["net_bps"] > 0 else (-1 if v["net_bps"] < 0 else 0)
             for v in monthly.values() if v["n"] > 0]
    nonzero = [s for s in signs if s != 0]
    return len(nonzero) >= min_months and len(set(nonzero)) == 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window-start", default=WINDOW_START)
    ap.add_argument("--db", default="sim", choices=["sim"])
    args = ap.parse_args()
    wstart = args.window_start

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    q = ("SELECT * FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
         "AND exit_price>0 AND COALESCE(pnl_net,realized_pnl) IS NOT NULL "
         f"{ERA} {A9}")
    rows = [dict(r) for r in conn.execute(q)]
    conn.close()
    signal, artifact = split_signal_artifact(rows)
    extpm_all = [r for r in signal
                 if str(r.get("decision_id") or "").startswith("EXT")
                 and (r.get("entry_session") or "") == "premarket"]
    # X1 只进独立侧车，绝不进入 RFC-220 原预注册 research/combined 判据。
    x1_excluded = [r for r in extpm_all if _meta(r, "experiment_arm") == "EXT_X1"]
    extpm = [r for r in extpm_all if _meta(r, "experiment_arm") != "EXT_X1"]

    # [批次4 2026-12-04] 锁样本日期边界: cohort = wstart <= trade_date <= WINDOW_DEADLINE。
    #   死线后成交不入判据 (审计 #12 case B), 单列 post_deadline_excluded; 窗前笔历史参照。
    in_window = [r for r in extpm
                 if wstart <= str(r.get("trade_date")) <= WINDOW_DEADLINE]
    pre_window = [r for r in extpm if str(r.get("trade_date")) < wstart]
    post_deadline = [r for r in extpm if str(r.get("trade_date")) > WINDOW_DEADLINE]
    # [批次4] 缺费不填零: pnl_net 与 fees_est 双缺行剔出判据, 单列 net_unknown_excluded。
    net_unknown = [r for r in in_window if not _has_net(r)]
    cohort = [r for r in in_window if _has_net(r)]
    strict = [r for r in cohort if _arm(r) == "strict"]
    research = [r for r in cohort if _arm(r) == "research_momentum"]
    days = sorted({str(r.get("trade_date")) for r in cohort})
    months = sorted({str(r.get("trade_date"))[:7] for r in cohort})

    # 样本门 (预注册冻结)
    sample_gate = {
        "research_n_ge_60": len(research) >= 60,
        "strict_n_ge_30": len(strict) >= 30,
        "combined_n_ge_120": len(cohort) >= 120,
        "research_n": len(research), "strict_n": len(strict), "combined_n": len(cohort),
    }
    sample_ok = all(sample_gate[k] for k in
                    ("research_n_ge_60", "strict_n_ge_30", "combined_n_ge_120"))

    research_stats = _arm_stats(research)
    strict_stats = _arm_stats(strict)

    # [批次4] 证据充分性闸 (不改冻结样本门/C13 阈值, 只「扣住可裁决 PASS」):
    #   独立交易日不足 (复用本器 k<8 UNDERPOWERED 约定) 或 strict 臂无有效财报日期
    #   (财报对照未完成) ⇒ 即便 C13 描述旗标全绿也不报 DESCRIPTIVE_PASS (审计 #12 case A)。
    strict_erd_n = sum(1 for r in strict if _has_erd(r))
    research_days = research_stats["day_cluster"]["k"]
    evidence_sufficiency = {
        "research_independent_days_ge_8": research_days >= 8,
        "research_independent_days": research_days,
        "strict_earnings_dates_present": strict_erd_n >= 1,
        "strict_erd_n": strict_erd_n,
        "net_unknown_excluded_n": len(net_unknown),
        "note": "k<8=UNDERPOWERED (同 RFC-188 约定); strict 臂无 erd=财报对照未完成; "
                "本闸只扣 PASS, 不放宽任何冻结阈值",
    }
    evidence_ok = (evidence_sufficiency["research_independent_days_ge_8"]
                   and evidence_sufficiency["strict_earnings_dates_present"])

    # C13 描述性旗标 (research 臂; 重叠增量须另测, 本器只报 net/t/双窗)
    rc = research_stats["day_cluster"]
    c13_flags = {
        "net_bps_ge_30": research_stats["net_bps"] >= 30.0,
        "day_t_ge_2": (rc["t"] is not None and abs(rc["t"]) >= 2 and rc["mean"] > 0),
        "ge2_months_same_sign": _months_same_sign(research_stats["monthly"]),
        "overlap_increment": "PENDING_SEPARATE_MEASURE",
        "note": "C13 复活门须全过 + 多重检验|t|>=3 + 重叠增量; 本器只描述, 不自动转正",
    }
    c10_flags = {
        "status": "PENDING_M1",
        "note": "C10 两对照增量各>=30bps 须 M1 前瞻 (历史 INSUFFICIENT, 盘前缓存止于 08-26); 本器不算 C10",
    }

    if not sample_ok:
        verdict = "KEEP_SAMPLING"
    else:
        c13_pass = (c13_flags["net_bps_ge_30"] and c13_flags["day_t_ge_2"]
                    and c13_flags["ge2_months_same_sign"])
        if c13_pass and not evidence_ok:
            verdict = "DESCRIPTIVE_ONLY_INSUFFICIENT_EVIDENCE"
        elif c13_pass:
            verdict = "DESCRIPTIVE_PASS_FOR_USER_ADJUDICATION"
        else:
            verdict = "DESCRIPTIVE_FAIL"

    out = {
        "schema": "ext_revival_forward_settle_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rfc": "RFC-220",
        "window_start": wstart,
        "window_deadline": WINDOW_DEADLINE,
        "db": args.db,
        "regime_note": "cohort trade_date>=window_start (23小时新制度); 窗前笔单列历史参照不入判据",
        "cohort": {
            "n_trades": len(cohort), "n_days": len(days), "n_months": len(months),
            "strict_n": len(strict), "research_n": len(research),
            "strict_erd_n": strict_erd_n,
            "days": days, "months": months,
        },
        "three_rows": _three_rows(cohort),
        "arms": {"strict": strict_stats, "research_momentum": research_stats},
        "sample_gate": sample_gate,
        "evidence_sufficiency": evidence_sufficiency,
        "revival_gates_descriptive": {"C13_research": c13_flags, "C10_strict": c10_flags},
        "verdict": verdict,
        "post_deadline_excluded": {
            "n": len(post_deadline),
            "days": sorted({str(r.get("trade_date")) for r in post_deadline}),
            "note": f"trade_date>{WINDOW_DEADLINE} 死线后成交, 不入判据 (审计 #12); 死线不挪",
        },
        "net_unknown_excluded": {
            "n": len(net_unknown),
            "symbols": sorted({str(r.get("symbol")) for r in net_unknown}),
            "note": "pnl_net 与 fees_est 双缺 ⇒ 净额不可算, 剔出判据不以毛额冒充净额 (缺费不填零)",
        },
        "x1_excluded": {
            "n": len(x1_excluded),
            "symbols": sorted({str(r.get("symbol")) for r in x1_excluded}),
            "sidecar": "data/shadow/sim_expansion_latest.json",
            "note": "experiment_arm=EXT_X1 只进独立侧车，不进入原 research/combined 判据",
        },
        "historical_pre_window_reference": {
            "n": len(pre_window), "net_bps": round(_bps(pre_window, _net), 4),
            "note": "窗前 EXT 笔 (含旧制度), 仅参照, 不入判据, 禁跨制度混算",
        },
        "disclosures": [
            "fees_est 非 live 逐笔对账; SIM-only",
            "M2 净+32.72bps 是 SIM 乐观上界 (入场0%不利/出场偏有利); M3 实盘保真扣减前不得宣称可转正",
            "M3 入场追价 bps 专用落库未做 (单独批); 初期可用 planned_entry vs fill 计算 chase",
            "滑点口径=提交限价→模拟成交, 非决策时中间价→成交; 瞬时盘口/借券费率未形成完整逐笔证据, 净读数不得宣称可兑现 (审计 #13)",
            "C10 两对照须 M1 前瞻 (历史 INSUFFICIENT); 本器不算 C10",
            "C13 重叠增量须与现役通道切分另测; 本器只报 net/t/双窗",
            "日聚类 CI80 正态分位, k<30 偏窄披露 (同 RFC-188); 小 k 不宣称显著",
            "证据充分性闸: research 独立交易日<8 或 strict 臂无有效财报日期 ⇒ 扣住可裁决 PASS (只收紧不放宽冻结门)",
            "本器读数 ≠ 盈利证明; 转正/放大须用户另批 + 四锁 + EXT 放大另立门",
        ],
    }

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(REPORT.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, str(REPORT))

    print(f"== RFC-220 EXT 复活新前瞻窗结算 | window_start={wstart} ==")
    print(f"cohort n={len(cohort)} (strict {len(strict)} / research {len(research)}), "
          f"{len(days)} 日 / {len(months)} 月; 窗前参照 n={len(pre_window)}")
    print(f"三行净 bps: 全样本 {out['three_rows']['all_net_bps']} / "
          f"剔最大 {out['three_rows']['excl_top1_net_bps']} / 分source {out['three_rows']['by_source']}")
    print(f"research: net {research_stats['net_bps']}bps t={rc['t']} k={rc['k']} "
          f"CI80={rc['ci80']} 月{research_stats['monthly']}")
    print(f"strict: net {strict_stats['net_bps']}bps n={len(strict)} (C10 PENDING_M1)")
    print(f"样本门: {sample_gate}")
    print(f"verdict: {verdict}")
    print(f"证据充分性: {evidence_sufficiency}")
    print(f"死线后排除 n={len(post_deadline)} / 缺费净额未知排除 n={len(net_unknown)} / X1排除 n={len(x1_excluded)}")
    print(f"产物: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
