#!/usr/bin/env python3
"""DEB-20261129-another-agent-proposal-review §10 · A3 独立性合同四类真值表 (只读, record-only).

兑现另一 agent 方案缺口二「先固定正常挑战/备用挑战/同模型自辩/缺字段四类真值表,
再归一独立性合同」的**前半**(真值表)。归一化属行为变更, 须影子先行+用户裁②,
本脚本不改任何代码/配置/注册表, 不注册影子。

Part A: 按真实管线顺序 merge→gate/adapter 纯镜像枚举 4 类×8 关系真值表。
  镜像逐字对照 (2026-11-29 读自 /root/.hermes/skills/deep-stock-analysis/scripts/):
    classify_debate: debate_state.py:31-58 (优先级 1-8, ABSTAIN 先于 AGREE)
    merge:  llm_synth.py:3210-3217 (agreed 归一, DA_DEBATE_STATE_FIX 默认 1),
            3224 (_self_debate), 3293-3305 (升级谓词 (agreed∨verdict=="AGREE")∧¬sd),
            3306-3330 (SKIP 分支文案), 3331-3347 (真反向: 差>3→SKIP+score=min, 否则降档)
    gate:   signal_gate.py:386-425 (live conf: 同向 (agreed∨"AGREE"∈outcome)∧¬fb +0.20;
            414-422 B2 抑制用 ¬sd 轴; 真反向 −0.15; clamp[0.10,0.95]), 427-435 (tier)
    adapter: adapter.py:191-254 (同向 ∧¬fb +0.20; score 差衰减 adapter-only;
            SKIP 中性 0.50 不抬升; 真反向 −0.15)
  注意: merge 分支比较用 raw .upper() (非 norm_direction), classify 用 norm_direction;
  合成枚举用规范方向 BUY/SELL_SHORT/SKIP 故二者一致。gate/adapter 读的是 merge 输出
  (含 merge 改判后的 direction/score 与 debate_outcome 文案), 镜像保持该顺序。

Part B: 与 §3 同窗 (da_checkpoint 全 2026-* 目录, 含 _debate 行) 统计各 cell 真实发生数。
  只读 glob+json, 不写文件, 不 import app.*, 不连 OpenD/LLM/订单/拉数据。

复现: PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python scripts/deb20261129_a3_truth_table.py
"""
from __future__ import annotations

import glob
import json
import os
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CKPT = os.path.join(ROOT, "data", "da_checkpoint")

VALID_DIRS = ("BUY", "SELL_SHORT", "SKIP")
VALID_VERDICTS = ("AGREE", "PARTIAL_AGREE", "DISAGREE")
CONF_UP = {"低": "中低", "中低": "中", "中": "中高", "中高": "高", "高": "高"}
CONF_DOWN = {"高": "中高", "中高": "中", "中": "中低", "中低": "低", "低": "低"}


def norm_dir(v):
    d = str(v or "").strip().upper()
    return {"LONG": "BUY", "SHORT": "SELL_SHORT", "SELL": "SELL_SHORT"}.get(d, d)


def classify_state(a, c, v, available=True):
    """镜像 debate_state.classify_debate (只取 state)."""
    a, c = norm_dir(a), norm_dir(c)
    v = str(v or "").strip().upper()
    if a == "SKIP":
        return "ANALYST_SKIP"
    if not available:
        return "UNAVAILABLE"
    if a not in VALID_DIRS or c not in VALID_DIRS or v not in VALID_VERDICTS:
        return "CONFLICT"
    if c == "SKIP":
        return "ABSTAIN"
    if a == c and v == "AGREE":
        return "AGREE"
    if a == c and v == "PARTIAL_AGREE":
        return "PARTIAL_AGREE"
    if a != c and v == "DISAGREE":
        return "DISAGREE"
    return "CONFLICT"


def merge_mirror(od, cd, verdict, agreed_raw, fb, sd, tier, score, cscore,
                 conf0="中", state_fix=True):
    """镜像 _merge_debate_results 的 conf/direction/outcome/_debate 相关部分."""
    od_u, cd_u = str(od).upper(), str(cd).upper()  # merge 分支用 raw .upper()
    state = classify_state(od, cd, verdict, True)
    if state_fix:
        agreed = state == "AGREE"
    else:
        agreed = bool(agreed_raw or verdict == "AGREE")
    out = {"direction": od_u, "score": score, "confidence": conf0}
    deb = {"challenger_fallback": bool(fb), "challenger_self_debate": bool(sd),
           "challenger_tier": tier, "challenger_agreed": agreed,
           "challenger_direction": cd_u, "challenger_verdict": verdict,
           "challenger_score": cscore, "challenger_verdict_state": state}
    upgraded = False
    if od_u == cd_u:
        if (agreed or verdict == "AGREE") and not sd:
            out["confidence"] = CONF_UP.get(conf0, conf0)
            outcome = f"✅ 2模型一致({od_u}), confidence提升"
            upgraded = True
        elif agreed or verdict == "AGREE":
            outcome = f"✅ 方向一致({od_u}), 但挑战者=同模型自辩(非独立), confidence不升"
        else:
            outcome = f"⚠️ 方向一致但挑战者有质疑({od_u})"
    elif "SKIP" in (od_u, cd_u):
        if cd_u == "SKIP" and od_u != "SKIP":
            if str(verdict or "").strip().upper() == "DISAGREE":
                outcome = (f"➖ 挑战者弃权(SKIP) [明确反对但未给反方向, 输出自相矛盾], "
                           f"保持{od_u}, 不按弃权抬升confidence")
            else:
                outcome = f"➖ 挑战者弃权(SKIP) [合法弃权, 不罚], 保持{od_u}, confidence不罚"
        else:
            outcome = f"➖ 一方弃权({od_u} vs {cd_u}), 保持有观点方向, confidence不罚"
    else:
        if abs(float(score) - float(cscore)) > 3:
            out["direction"] = "SKIP"
            out["score"] = min(float(score), float(cscore))
            outcome = f"❌ 2模型真反向({od_u} vs {cd_u}), score差距→SKIP"
        else:
            out["confidence"] = CONF_DOWN.get(conf0, conf0)
            outcome = f"⚠️ 2模型真反向({od_u} vs {cd_u}), score接近→降confidence"
    out["debate_outcome"] = outcome
    out["_debate"] = deb
    return out, upgraded


def gate_mirror(lo, score):
    """镜像 signal_gate.py:386-435 live decision_conf + tier (B2 默认开)."""
    conf = 0.50
    dbt = lo.get("_debate") or {}
    if dbt:
        cd = str(dbt.get("challenger_direction", "")).upper()
        od = str(lo.get("direction", "")).upper()
        ag = dbt.get("challenger_agreed", False)
        oc = str(lo.get("debate_outcome", "")).upper()
        fb = bool(dbt.get("challenger_fallback"))
        if cd == od:
            if (ag or "AGREE" in oc) and not fb:
                conf += 0.20
        elif "SKIP" in (cd, od):
            vd = str(dbt.get("challenger_verdict", "")).upper()
            sd = bool(dbt.get("challenger_self_debate"))
            if vd == "DISAGREE" and not sd:
                pass  # DA_GATE_DISAGREE_NO_LIFT 默认 1: 明确反对不抬升
            else:
                conf = max(conf, (score or 0) / 10.0)
        else:
            conf -= 0.15
    conf = max(0.10, min(0.95, conf))
    direction = lo.get("direction")
    if direction not in ("BUY", "SELL_SHORT"):
        tier = "SKIP"
    elif (score or 0) >= 7 and conf >= 0.7:
        tier = "优"
    elif (score or 0) >= 6 and conf >= 0.6:
        tier = "良"
    elif (score or 0) >= 5 and conf >= 0.5:
        tier = "中"
    else:
        tier = "差"
    return conf, tier


def adapter_mirror(lo, analysis_score):
    """镜像 adapter._compute_confidence (191-254)."""
    conf = 0.50
    deb = lo.get("_debate") or {}
    if deb:
        agreed = deb.get("challenger_agreed", False)
        cd = str(deb.get("challenger_direction", "")).upper()
        od = str(lo.get("direction", "")).upper()
        outcome = lo.get("debate_outcome", "")
        fb = bool(deb.get("challenger_fallback"))
        if cd == od:
            if (agreed or "AGREE" in outcome.upper()) and not fb:
                conf += 0.20
            asc = lo.get("score")
            if asc is None:
                asc = analysis_score
            csc = deb.get("challenger_score")
            if asc is not None and csc is not None:
                diff = abs(float(asc) - float(csc))
                if diff > 3.0:
                    conf -= (diff - 3.0) * 0.015
        elif "SKIP" in (cd, od):
            pass
        else:
            conf -= 0.15
    return max(0.10, min(0.95, conf))


CLASSES = [
    ("C1 正常挑战 T1 primary", False, False, "primary"),
    ("C2 备用挑战 T2/T3 fallback_independent*", True, False, "fallback_independent"),
    ("C3 同模型自辩 T4 self_debate", True, True, "self_debate"),
    ("C4 缺字段 (fb/sd/tier 缺→默认 False)", False, False, None),
]
RELATIONS = [
    ("R1 同向AGREE", "BUY", "BUY", "AGREE", True, 7.0, 7.0),
    ("R2 同向PARTIAL_AGREE(raw=T)", "BUY", "BUY", "PARTIAL_AGREE", True, 7.0, 7.0),
    ("R3 同向DISAGREE(自相矛盾)", "BUY", "BUY", "DISAGREE", False, 7.0, 7.0),
    ("R4 真反向小分差", "BUY", "SELL_SHORT", "DISAGREE", False, 7.0, 7.0),
    ("R5 真反向大分差(10/6→SKIP)", "BUY", "SELL_SHORT", "DISAGREE", False, 10.0, 6.0),
    ("R6 合法弃权(SKIP,非DISAGREE)", "BUY", "SKIP", "PARTIAL_AGREE", False, 7.0, 7.0),
    ("R7 DISAGREE+SKIP(自相矛盾)", "BUY", "SKIP", "DISAGREE", False, 7.0, 7.0),
    ("R8 双SKIP+verdict=AGREE", "SKIP", "SKIP", "AGREE", True, 7.0, 7.0),
]


def part_a():
    print("== Part A · 四类×八关系真值表 (合成枚举, score=7/conf0=中, state_fix=1) ==")
    print("列: M升=merge conf_map 升档; M-conf=merge 后中文档; M-dir=merge 后方向; "
          "G=gate conf/tier; A=adapter conf")
    for cname, fb, sd, tier in CLASSES:
        print(f"\n--- {cname} (fb={fb}, sd={sd}) ---")
        for rname, od, cd, vd, raw, sc, csc in RELATIONS:
            lo, up = merge_mirror(od, cd, vd, raw, fb, sd, tier, sc, csc)
            gconf, gtier = gate_mirror(lo, lo["score"])
            aconf = adapter_mirror(lo, lo["score"])
            flags = []
            if up and gconf < 0.69 and od == cd and od in ("BUY", "SELL_SHORT"):
                flags.append("D1:merge升/gate不升")
            if rname.startswith("R7") and sd:
                flags.append("D2:gate抑制轴=sd,T4反被抬升")
            if rname.startswith("R8") and up:
                flags.append("D3:第二谓词轴,merge升/gate平(方向SKIP不可执行)")
            if rname.startswith("R6") and gconf > aconf + 1e-9:
                flags.append("①弃权抬升gate-only(已知)")
            print(f"  {rname:<28} M升={'Y' if up else 'N'} M-conf={lo['confidence']:<3} "
                  f"M-dir={lo['direction']:<10} G={gconf:.2f}/{gtier} A={aconf:.2f}"
                  + ("  " + "; ".join(flags) if flags else ""))
    # 已知差异②: score 差衰减 adapter-only (C1/R1, 挑战者分 3 → diff 4)
    lo, up = merge_mirror("BUY", "BUY", "AGREE", True, False, False, "primary", 7.0, 3.0)
    gconf, gtier = gate_mirror(lo, lo["score"])
    aconf = adapter_mirror(lo, lo["score"])
    print(f"\n  ②score差衰减探针 (C1/R1, 7 vs 3): G={gconf:.2f}/{gtier} A={aconf:.3f} "
          f"(adapter −(4−3)×0.015, gate 无)")
    # legacy 回滚轴: DA_DEBATE_STATE_FIX=0 时 R2 raw=True → agreed=True
    print("\n  legacy 回滚探针 (state_fix=0, R2 PARTIAL_AGREE raw=T):")
    for cname, fb, sd, tier in CLASSES[:3]:
        lo, up = merge_mirror("BUY", "BUY", "PARTIAL_AGREE", True, fb, sd, tier,
                              7.0, 7.0, state_fix=False)
        gconf, gtier = gate_mirror(lo, lo["score"])
        aconf = adapter_mirror(lo, lo["score"])
        print(f"    {cname}: M升={'Y' if up else 'N'} G={gconf:.2f}/{gtier} A={aconf:.2f}")
    # C0: 无 _debate (challenge=None 全链失败 / _fallback_synthesize)
    lo = {"direction": "SKIP", "score": 5.0, "debate_outcome": ""}
    gconf, gtier = gate_mirror(lo, 5.0)
    aconf = adapter_mirror(lo, 5.0)
    print(f"\n  C0 无_debate (挑战者全失败 llm_synth:2671 不 merge / "
          f"_fallback_synthesize:3619 direction=SKIP): G={gconf:.2f}/{gtier} A={aconf:.2f} "
          f"(三层一致中性, 无独立性问题)")


def cell_of(od, cd, vd, agreed, state):
    """按 gate/adapter 实际看到的 (merge 后) 字段分桶."""
    od, cd, vd = str(od).upper(), str(cd).upper(), str(vd or "").upper()
    if od == cd and od in ("BUY", "SELL_SHORT"):
        if agreed:
            return "R1 同向AGREE"
        if vd == "PARTIAL_AGREE":
            return "R2 同向PARTIAL"
        return "R3 同向其他"
    if od == cd == "SKIP":
        return "R8 双SKIP" + ("+verdict=AGREE" if vd == "AGREE" else "")
    if "SKIP" in (od, cd):
        if cd == "SKIP" and od in ("BUY", "SELL_SHORT"):
            return "R7 DISAGREE+SKIP" if vd == "DISAGREE" else "R6 合法弃权"
        return "R6b 分析师SKIP挑战者有向"
    if state == "DISAGREE" and od == "SKIP":
        return "R5 真反向大分差(merge改判SKIP)"
    return "R4 真反向小分差"


def part_b():
    rows, no_deb = [], 0
    for path in sorted(glob.glob(os.path.join(CKPT, "2026-*", "*.json"))):
        if path.endswith((".raw.json", ".bak")):
            continue
        try:
            with open(path) as f:
                d = json.load(f)
        except Exception:
            continue
        lo = d.get("_llm_output") or {}
        deb = lo.get("_debate") or {}
        if not deb:
            no_deb += 1
            continue
        rows.append((os.path.basename(os.path.dirname(path)),
                     d.get("symbol") or os.path.basename(path)[:-5], lo, deb))
    days = sorted({r[0] for r in rows})
    print(f"\n== Part B · 历史发生数 (checkpoint 窗 {days[0]}→{days[-1]}, {len(days)} 天) ==")
    print(f"含 _debate n={len(rows)}; 无 _debate (C0) n={no_deb}")
    tiers = Counter(r[3].get("challenger_tier") for r in rows)
    print(f"tier 分布: {dict(tiers)}")
    miss_fb = sum(1 for r in rows if "challenger_fallback" not in r[3])
    miss_sd = sum(1 for r in rows if "challenger_self_debate" not in r[3])
    miss_tier = sum(1 for r in rows if r[3].get("challenger_tier") is None)
    print(f"C4 缺字段: fb 键缺 n={miss_fb} (T1 正常缺 fb 键属预期), sd 键缺 n={miss_sd}, "
          f"tier=None n={miss_tier}")

    cells = Counter()
    d1, d2, d3, r6_lift = [], [], [], []
    legacy_partial = []
    for date, sym, lo, deb in rows:
        od = str(lo.get("direction", "")).upper()
        cd = str(deb.get("challenger_direction", "")).upper()
        vd = str(deb.get("challenger_verdict", "")).upper()
        ag = bool(deb.get("challenger_agreed"))
        fb = bool(deb.get("challenger_fallback"))
        sd = bool(deb.get("challenger_self_debate"))
        state = deb.get("challenger_verdict_state", "")
        sc = lo.get("score") or 0
        cell = cell_of(od, cd, vd, ag, state)
        cls = ("T4" if sd else ("T2/T3" if fb else
               ("T1" if deb.get("challenger_tier") == "primary" else "缺tier")))
        cells[(cls, cell)] += 1
        if fb and not sd and od == cd and od in ("BUY", "SELL_SHORT") and (ag or vd == "AGREE"):
            d1.append((date, sym))
        if cd == "SKIP" and vd == "DISAGREE" and od in ("BUY", "SELL_SHORT"):
            d2.append((date, sym, cls, sd))
        if (ag or vd == "AGREE") != (ag or "AGREE" in str(lo.get("debate_outcome", "")).upper()):
            d3.append((date, sym, od, cd, vd))
        if cell == "R6 合法弃权" and sc >= 6:
            r6_lift.append((date, sym, sc))
        if (deb.get("challenger_agreed_raw") and vd == "PARTIAL_AGREE"
                and od == cd and od in ("BUY", "SELL_SHORT")):
            legacy_partial.append((date, sym))
    print("\n类×cell 发生数 (cls, cell): n")
    for k in sorted(cells):
        print(f"  {k[0]:<6} {k[1]:<32} n={cells[k]}")
    print(f"\nD1 同向AGREE×备用挑战 (merge升/gate不升): n={len(d1)} {d1[:5]}")
    print(f"D2 DISAGREE+SKIP 人群 (gate 抑制轴=sd): n={len(d2)}")
    print(f"  按类: {dict(Counter(x[2] for x in d2))}; T4(sd=T,反被抬升)臂: "
          f"{sum(1 for x in d2 if x[3])}")
    for x in d2[:8]:
        print(f"    {x[0]} {x[1]} cls={x[2]} sd={x[3]}")
    print(f"D3 第二谓词轴不一致行: n={len(d3)}; 形态 (od,cd,vd): "
          f"{dict(Counter((x[2], x[3], x[4]) for x in d3))}")
    print(f"  其中可执行方向 (od∈BUY/SELL_SHORT): "
          f"{sum(1 for x in d3 if x[2] in ('BUY', 'SELL_SHORT'))}")
    print(f"① 合法弃权且 score≥6 (gate 抬升实际改变 conf/tier vs adapter): n={len(r6_lift)}")
    print(f"legacy 回滚敏感 (raw=T∧PARTIAL_AGREE∧同向可执行): n={len(legacy_partial)}")


if __name__ == "__main__":
    part_a()
    part_b()
