#!/usr/bin/env python3
"""DEB-20261129-another-agent-proposal-review §4 · penetration_shadow 确定性最新读数 (只读).

背景: 另一 agent 方案缺口三「触发锁盈≠成交锁盈」。现有审计尺 = penetration_shadow
  (注册表 OBSERVING, 判据 B17)。上次正式结算 2026-10-24: n_labeled=208, 最佳假设
  passive+SL_BREAKEVEN matched=18 / nonv=5<8 ⇒ 少数类臂未达, 不可裁。本脚本做
  **确定性只读重读**: 不调 LLM 出题 (正式 eval scripts/penetration_llm_analysis.py
  含付费 LLM 环, 本批避碰), 只对**已有假设** passive∧SL_BREAKEVEN 在更大样本上重判卷,
  并给出 10-24 后增量 census。不写注册表、不出正式 verdict、不改任何参数。

口径 (逐字对齐注册表 notes):
  - count_mode=where:type=penetration (每事件 1 penetration + ≤1 outcome, 不得按行双倍计)。
  - B17 人群 = path != early_tight_initial (2026-11-05 新增 early_tight 独立 cohort,
    penetration_llm_analysis 不消费, 本脚本同样分切单列)。
  - labeled = outcome.recovered_5m 非空 (次晨 1m bar 回填)。
  - v_rate_5m = recovered_5m 为真占比; nonv = 未 V 回 (少数类)。
  - B17: n_labeled≥20 ∧ matched≥8 ∧ precision≥0.7 ∧ 命中集内 nonv≥8。
    precision 按 10-24 结算同款口径 = 命中集 v_rate (基率失衡下该门无鉴别力, 如实披露)。
  - 9/3 起全为议题二 marketable 生效后 post-fix cohort; 修复前 passive 重建属另案
    (reconstructed=true 分段判分), 本脚本不做重建。

复现: PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
        scripts/deb20261129_penetration_readout.py
"""
from __future__ import annotations

import json
import os
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSONL = os.path.join(ROOT, "data", "shadow", "penetration_shadow.jsonl")
LAST_EVAL = "2026-10-24"
GRAD_MINORITY = 8


def quantiles(vals):
    if not vals:
        return "n=0"
    s = sorted(vals)
    n = len(s)

    def q(p):
        return s[min(n - 1, int(p * n))]
    return (f"n={n} min={s[0]:.1f} p25={q(0.25):.1f} med={q(0.5):.1f} "
            f"p75={q(0.75):.1f} max={s[-1]:.1f}")


def main():
    rows = []
    with open(JSONL) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    pen_all = [r for r in rows if r.get("type") == "penetration"]
    out = {r["event_id"]: r for r in rows if r.get("type") == "outcome"}
    early = [r for r in pen_all if r.get("path") == "early_tight_initial"]
    pen = [r for r in pen_all if r.get("path") != "early_tight_initial"]

    print("== penetration_shadow 确定性重读 (非正式结算, 不写注册表) ==")
    print(f"总行数={len(rows)} penetration={len(pen_all)} outcome={len(out)}")
    print(f"B17 cohort n={len(pen)} ({pen[0]['et_date']} → {pen[-1]['et_date']}); "
          f"early_tight 独立 cohort n={len(early)} (n<30 不得提 SIM A/B, 分切不判)")
    print(f"path 分布: {dict(Counter(r.get('path') for r in pen))}")
    print(f"side 分布: {dict(Counter(r.get('side') for r in pen))}")

    lab = [(p, out[p["event_id"]]) for p in pen
           if p["event_id"] in out and out[p["event_id"]].get("recovered_5m") is not None]
    n = len(lab)
    v = sum(1 for _, o in lab if o["recovered_5m"])
    print(f"\nn_labeled={n} v_rate_5m={v / n:.4f} 未V回={n - v}" if n else "n_labeled=0")

    sub = [(p, o) for p, o in lab
           if p.get("side") == "passive" and p.get("exit_reason") == "SL_BREAKEVEN"]
    m = len(sub)
    sv = sum(1 for _, o in sub if o["recovered_5m"])
    nonv = m - sv
    print(f"\n已有假设 passive∧SL_BREAKEVEN 重判卷 (10-24: matched=18 nonv=5):")
    print(f"  matched={m} v_rate={sv / m:.4f} nonv={nonv} "
          f"(GRAD_MINORITY={GRAD_MINORITY} → {'达' if nonv >= GRAD_MINORITY else '未达'})")
    print(f"  B17 逐项: n_labeled≥20 {'✓' if n >= 20 else '✗'} / matched≥8 "
          f"{'✓' if m >= 8 else '✗'} / precision≥0.7 {'✓' if m and sv / m >= 0.7 else '✗'} "
          f"/ nonv≥8 {'✓' if nonv >= GRAD_MINORITY else '✗'}")
    print("  披露: precision=命中集 v_rate, 基率失衡下无鉴别力 (10-24 结算同款口径);")
    print("  本重读不构成正式结算, 正式结算仍走注册表 eval 管线。")

    post = [p for p in pen if p["et_date"] > LAST_EVAL]
    print(f"\n10-24 后增量: n={len(post)} side={dict(Counter(p.get('side') for p in post))} "
          f"reasons={dict(Counter(p.get('exit_reason') for p in post))}")

    print("\n描述性分布 (B17 cohort, 触发瞬间特征, 非收益证据):")
    for side in ("active", "passive"):
        grp = [p for p in pen if p.get("side") == side]
        depth = [p["depth_bps"] for p in grp if isinstance(p.get("depth_bps"), (int, float))]
        give = [p["giveback_bps"] for p in grp if isinstance(p.get("giveback_bps"), (int, float))]
        neg = sum(1 for x in depth if x < 0)
        print(f"  {side}: depth_bps {quantiles(depth)} (触发即穿透 depth<0: {neg}/{len(depth)})")
        print(f"        giveback_bps {quantiles(give)}")
    pads = [p.get("pad_bps") for p in pen if p.get("side") == "passive"
            and isinstance(p.get("pad_bps"), (int, float))]
    print(f"  passive pad_bps 分布: {dict(Counter(pads))}")
    print("\n修复前 passive 重建 (13 事件, trade_records._be_close_telemetry + replay_bars)")
    print("属注册表 notes 另案 (须 reconstructed=true 分段判分), 本批未做。")


if __name__ == "__main__":
    main()
