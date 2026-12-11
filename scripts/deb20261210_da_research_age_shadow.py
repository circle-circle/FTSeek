"""DA 研报旧闻年龄标注 (P-A) 影子评估 — 只读。

对比 P-A 上线前后两个 DA 窗口 (data/da_checkpoint/<date>/US.*.json):
  M1 方向性结论把「今日/今晨」与评级类词连用的条数及占比
  M2 其中引用金额只出现在**非当日**研报条目的条数 (P-A 直接针对的病灶)
  M3 其中引用金额在**上一 DA 日**同标的研报里也出现的条数 (跨日重复推送病灶, P-A 不覆盖)
  M4 action 分布与每日分析数 — 结构跳变检查
  M5 token 用量 (分析师 + 挑战者) 与非当日研报条目占比

判据 (DEB-20261210-da-supply-hygiene §5): 后窗 ≥10 个 DA 交易日; M2 占比下降;
M4 SKIP 占比变化 <10pp; M5 prompt token 增幅 <5%。M3 若占主导则 P-A 不足以修复,
须另立跨日去重提案。启发式是下界, 须配合每日抽样人工复核; 前瞻盈亏只并列披露。

用法: PYTHONPATH=. ./venv/bin/python scripts/deb20261210_da_research_age_shadow.py \
        --from 2026-11-09 --to 2026-12-10 --out data/reports/da_research_age_shadow_baseline.json
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import logging
import os
import re
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
logger = logging.getLogger(__name__)
TODAY_NEWS = re.compile(r"(今日|今晨)[^。]{0,40}(评级|目标价|研报|首覆|上调|下调)")


def _ts(v):
    try:
        t = float(str(v))
        return t / 1000.0 if t > 1e12 else t
    except (TypeError, ValueError):
        return None


def _amounts(text):
    return {str(int(float(x))) for x in re.findall(r"(?<![\d.])(\d{2,4}(?:\.\d+)?)(?![\d%])", text or "")
            if 10 <= float(x) <= 5000}


def _research_amounts(path):
    a = json.load(open(path))
    amounts = set()
    for r in (a.get("sentiment") or {}).get("research_reports") or []:
        amounts |= _amounts(r.get("title"))
    return a.get("symbol"), amounts


def _default_end_exclusive():
    """默认覆盖到当前 ET 日；--to 始终为排他端点，避免冻结在历史日期。"""
    return (dt.datetime.now(ET).date() + dt.timedelta(days=1)).isoformat()


def scan(root, start, end):
    out = {"window": [start, end], "days": 0, "analyses": 0, "actions": collections.Counter(),
           "today_rating_claims": 0, "claims_noncurrent_only": 0, "claims_repeat_of_prev_day": 0,
           "examples": [], "research_items": 0, "research_noncurrent": 0, "by_day": {},
           "usage": {"prompt_tokens": 0, "completion_tokens": 0, "n_with_usage": 0,
                     "challenger_prompt_tokens": 0}}
    for day in sorted(os.listdir(root)):
        if not (start <= day < end):
            continue
        files = [f for f in glob.glob(os.path.join(root, day, "US.*.json"))
                 if not f.endswith(".raw.json") and not f.endswith(".bak")]
        if not files:
            continue
        out["days"] += 1
        prev_amounts = {}
        prev_days = sorted(d for d in os.listdir(root) if d < day)
        if prev_days:
            for pf in glob.glob(os.path.join(root, prev_days[-1], "US.*.json")):
                if pf.endswith(".raw.json") or pf.endswith(".bak"):
                    continue
                sym, am = _research_amounts(pf)
                prev_amounts[sym] = am
        day_claims = 0
        for f in files:
            a = json.load(open(f))
            lo = a.get("_llm_output") or {}
            action = a.get("action") or "NA"
            out["actions"][action] += 1
            out["analyses"] += 1
            usage = lo.get("_usage") or {}
            if usage.get("prompt_tokens"):
                out["usage"]["prompt_tokens"] += usage["prompt_tokens"]
                out["usage"]["completion_tokens"] += usage.get("completion_tokens") or 0
                out["usage"]["n_with_usage"] += 1
            ch = (lo.get("_debate") or {}).get("challenger_usage") or {}
            out["usage"]["challenger_prompt_tokens"] += ch.get("prompt_tokens") or 0
            rr = (a.get("sentiment") or {}).get("research_reports") or []
            ref = _ts(a.get("timestamp")) or dt.datetime.fromtimestamp(os.path.getmtime(f), ET).timestamp()
            ref_date = dt.datetime.fromtimestamp(ref, ET).date()
            noncurrent_amounts = set()
            for r in rr:
                ts = _ts(r.get("publish_time")) or _ts(r.get("time"))
                is_cur = ts is not None and dt.datetime.fromtimestamp(ts, ET).date() == ref_date
                out["research_items"] += 1
                if not is_cur:
                    out["research_noncurrent"] += 1
                    noncurrent_amounts |= _amounts(r.get("title"))
            if action not in ("BUY", "SELL_SHORT"):
                continue
            concl = lo.get("executive_summary") or a.get("conclusion") or ""
            if not TODAY_NEWS.search(concl):
                continue
            out["today_rating_claims"] += 1
            day_claims += 1
            cited = set()
            for mt in TODAY_NEWS.finditer(concl):
                cited |= _amounts(concl[mt.start():mt.start() + 90])
            repeated = cited & prev_amounts.get(a.get("symbol"), set())
            if repeated:
                out["claims_repeat_of_prev_day"] += 1
            noncurrent_only = bool(cited and cited <= noncurrent_amounts)
            if noncurrent_only:
                out["claims_noncurrent_only"] += 1
            if (repeated or noncurrent_only) and len(out["examples"]) < 25:
                out["examples"].append({"date": day, "symbol": a.get("symbol"),
                                        "repeat_amounts": sorted(repeated),
                                        "noncurrent_only": noncurrent_only,
                                        "summary": concl[:150]})
        out["by_day"][day] = {"analyses": len(files), "today_rating_claims": day_claims}
    if out["days"] == 0 or out["analyses"] == 0:
        raise ValueError(
            f"DA 空窗/零分析不得产出 0% 结论: window=[{start},{end}) root={root}"
        )
    n = out["analyses"]
    out["claim_share_pct"] = round(out["today_rating_claims"] / n * 100, 2)
    out["noncurrent_only_share_pct"] = round(out["claims_noncurrent_only"] / n * 100, 2)
    out["repeat_of_prev_day_share_pct"] = round(out["claims_repeat_of_prev_day"] / n * 100, 2)
    out["research_noncurrent_share_pct"] = round(out["research_noncurrent"] / max(1, out["research_items"]) * 100, 1)
    out["skip_share_pct"] = round(out["actions"].get("SKIP", 0) / n * 100, 1)
    u = out["usage"]
    out["prompt_tokens_per_analysis"] = round(u["prompt_tokens"] / max(1, u["n_with_usage"]), 1)
    out["actions"] = dict(out["actions"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="data/da_checkpoint")
    ap.add_argument("--from", dest="start", default="2026-11-09")
    ap.add_argument("--to", dest="end", default=None,
                    help="排他结束日；默认=当前 ET 日+1（覆盖当前 ET 日）")
    ap.add_argument("--out", default="data/reports/da_research_age_shadow_baseline.json")
    args = ap.parse_args()
    end = args.end or _default_end_exclusive()
    try:
        rep = scan(args.ckpt, args.start, end)
    except (OSError, ValueError):
        logger.exception("DA 研报年龄影子输入无效，拒绝写出空窗报告")
        raise SystemExit(2)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(rep, open(args.out, "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k not in ("by_day", "examples")}, ensure_ascii=False, indent=1))
    for c in rep["examples"][:10]:
        print("  ", c["date"], c["symbol"], c["repeat_amounts"], c["noncurrent_only"], c["summary"][:100])
    print("report ->", args.out)


if __name__ == "__main__":
    main()
