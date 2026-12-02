#!/usr/bin/env python3
"""DEB-20261202 C2 full/light 上下文等价报告（只读现有 entry_timing_shadow）。

切换前预注册：cohort 自 2026-12-02 起，≥10 ET 日且≥300 个双侧有价评估；
band/VWAP/extreme-gap 任一分歧或 light 错误均不允许切换；light VWAP 缺失率
相对 full 增幅≤1pp；light（warm-cache）p95<3s。数值价差仅披露，不做事后调门。
本报告永远不改配置/订单；代码未实现 light-only 生产开关。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "data/entry_timing_shadow.jsonl"
OUTPUT = ROOT / "data/shadow/trigger_context_equivalence_latest.json"
MIN_DAYS = 10
MIN_PAIRS = 300
MAX_ADDITIONAL_VWAP_MISSING_PP = 1.0
MAX_LIGHT_P95_S = 3.0


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _percentile(values, q):
    values = sorted(float(v) for v in values)
    if not values:
        return None
    position = (len(values) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    fraction = position - lower
    return round(values[lower] * (1 - fraction) + values[upper] * fraction, 6)


def summarize(rows, since="2026-12-02"):
    pairs = []
    light_errors = 0
    bad_rows = 0
    for row in rows:
        if str(row.get("date") or row.get("ts", "")[:10]) < since:
            continue
        if row.get("trigger_context_light_error"):
            light_errors += 1
        comparison = row.get("trigger_context_equivalence")
        if comparison is None:
            continue
        if comparison.get("schema") != "c2_trigger_context_equiv_v1":
            bad_rows += 1
            continue
        pairs.append((row, comparison))
    evaluable = [(row, eq) for row, eq in pairs if eq.get("evaluable") is True]
    days = sorted({str(row.get("date") or row.get("ts", "")[:10]) for row, _ in evaluable})
    symbols = sorted({row.get("symbol") for row, _ in evaluable if row.get("symbol")})
    disagreements = Counter()
    for _, eq in evaluable:
        for gate in ("band", "vwap", "extreme_gap"):
            if not (eq.get("gate_equal") or {}).get(gate):
                disagreements[gate] += 1
    full_missing = sum((eq["full"].get("vwap_intraday") is None) for _, eq in evaluable)
    light_missing = sum((eq["light"].get("vwap_intraday") is None) for _, eq in evaluable)
    full_missing_pct = 100.0 * full_missing / len(evaluable) if evaluable else None
    light_missing_pct = 100.0 * light_missing / len(evaluable) if evaluable else None
    missing_increase_pp = (light_missing_pct - full_missing_pct
                           if evaluable else None)
    price_deltas = [abs(eq["price_delta_pct"]) for _, eq in evaluable
                    if eq.get("price_delta_pct") is not None]
    vwap_deltas = [abs(eq["vwap_delta_pct"]) for _, eq in evaluable
                   if eq.get("vwap_delta_pct") is not None]
    prev_close_deltas = []
    change_deltas_pp = []
    for _, eq in evaluable:
        full_prev = _number(eq["full"].get("prev_close"))
        light_prev = _number(eq["light"].get("prev_close"))
        if full_prev is not None and light_prev is not None and full_prev > 0:
            prev_close_deltas.append(abs(light_prev - full_prev) / full_prev * 100.0)
        full_change = _number(eq["full"].get("change_percent"))
        light_change = _number(eq["light"].get("change_percent"))
        if full_change is not None and light_change is not None:
            change_deltas_pp.append(abs(light_change - full_change))
    light_times = [(row.get("trigger_context_timing") or {}).get("light_s")
                   for row, _ in pairs]
    full_times = [(row.get("trigger_context_timing") or {}).get("full_s")
                  for row, _ in pairs]
    light_times = [v for v in light_times if isinstance(v, (int, float))]
    full_times = [v for v in full_times if isinstance(v, (int, float))]
    light_p95 = _percentile(light_times, 0.95)
    gates = {
        "days>=10": len(days) >= MIN_DAYS,
        "pairs>=300": len(evaluable) >= MIN_PAIRS,
        "zero_gate_disagreement": bool(evaluable) and not disagreements,
        "zero_light_errors": light_errors == 0,
        "vwap_missing_increase<=1pp": (
            missing_increase_pp is not None
            and missing_increase_pp <= MAX_ADDITIONAL_VWAP_MISSING_PP),
        "light_p95<3s": light_p95 is not None and light_p95 < MAX_LIGHT_P95_S,
    }
    enough = gates["days>=10"] and gates["pairs>=300"]
    if not enough:
        verdict = "KEEP_SHADOW"
    elif all(gates.values()):
        verdict = "EQUIVALENT_FOR_REVIEW"
    else:
        verdict = "NOT_EQUIVALENT_DO_NOT_SWITCH"
    return {
        "schema": "c2_trigger_context_equivalence_report_v1",
        "cohort_since": since,
        "verdict": verdict,
        "production_switch_implemented": False,
        "sample": {"rows_with_comparison": len(pairs), "evaluable_n": len(evaluable),
                   "days": len(days), "symbols": len(symbols),
                   "bad_schema_rows": bad_rows, "light_errors": light_errors},
        "gate_disagreements": dict(disagreements),
        "vwap_missing": {"full_pct": full_missing_pct, "light_pct": light_missing_pct,
                         "increase_pp": missing_increase_pp},
        "numeric_differences": {
            "price_abs_pct": {"mean": mean(price_deltas) if price_deltas else None,
                              "p95": _percentile(price_deltas, 0.95)},
            "vwap_abs_pct": {"mean": mean(vwap_deltas) if vwap_deltas else None,
                             "p95": _percentile(vwap_deltas, 0.95)},
            "prev_close_abs_pct": {"mean": mean(prev_close_deltas) if prev_close_deltas else None,
                                   "p95": _percentile(prev_close_deltas, 0.95)},
            "change_abs_pp": {"mean": mean(change_deltas_pp) if change_deltas_pp else None,
                              "p95": _percentile(change_deltas_pp, 0.95)},
        },
        "timing_seconds_warm_cache": {
            "full_p95": _percentile(full_times, 0.95), "light_p95": light_p95,
            "light_max": max(light_times) if light_times else None,
            "note": "light 在 full 后运行，缓存已热；不是独立冷启动延迟上界。",
        },
        "gates": gates,
        "criteria": {"min_days": MIN_DAYS, "min_pairs": MIN_PAIRS,
                     "max_additional_vwap_missing_pp": MAX_ADDITIONAL_VWAP_MISSING_PP,
                     "max_light_p95_s": MAX_LIGHT_P95_S,
                     "gate_disagreement_allowed": 0},
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--since", default="2026-12-02")
    args = parser.parse_args()

    def rows():
        with args.input.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError as error:
                        print(f"[C2报告] 坏JSON行跳过: {error}", file=sys.stderr)
                    else:
                        yield json.loads(line)
    report = summarize(rows(), since=args.since)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
