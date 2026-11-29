#!/usr/bin/env python3
"""DEB-20261129-another-agent-proposal-review §3 · A3 独立性分歧历史台账 join (只读, record-only).

背景 (DEB-20261128-da-chain-fact-boundary-audit §2.1 钉死待裁):
  merge(llm_synth) 用 `_self_debate` 判独立, gate(signal_gate)/adapter 用 `_fallback`。
  换家族备用挑战者 (fallback_independent*) AGREE 同向时 merge 升中文档而 gate 不 +0.20。
  合成 567 行中 18 行分歧; 历史发生数当时不可定量 (gate jsonl n=10 缺 challenger_tier)。
  本脚本兑现该 DEB「需 bridge/raw_instruction 台账 join, 列后续」: 用 da_checkpoint
  (含完整 _debate 字段) join DB playbook_instructions, 定量历史发生数与下游落点。

量的是 **合同分歧的历史发生数与落点**, 不是收益, 也不是修复裁决。修复属行为变更,
  须先影子量化拦截分布 + 用户单独裁决 (原 DEB 处置不变)。本脚本只打印, 不写任何文件,
  不改注册表/配置/代码, 不连接 OpenD, 不调 LLM。

口径:
  - checkpoint = data/da_checkpoint/{ET date}/{symbol}.json (非 .raw/.bak), 每日每票
    末次运行覆盖写 ⇒ join 是「当日末次分析 vs 当日指令」近似, 非逐运行配对 (披露)。
  - gate conf 复算逐字镜像 signal_gate.py (2026-10-27 B2 后): 基准 0.50, 同向独立
    AGREE +0.20, 真反向 −0.15, 弃权 max(0.50, score/10) 但 DISAGREE+非自辩不抬升。
    复算只覆盖 conf/tier 核心, 不含破位硬买门 (scanner_direction 不在 checkpoint),
    与 DB decision_conf 的一致率如实披露。
  - 反事实 = 仅把同向分支的独立性判据从 _fallback 换成 _self_debate (merge 语义),
    其余分支不动。这是「若统一到 merge」的落点测量, 不是推荐修复方向。
  - DB join: row_kind='instruction' ∧ decision_id LIKE 'DA-%' ∧ (date,symbol) 唯一
    (窗内实测 0 重复)。

复现: PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
        scripts/deb20261129_a3_independence_history_join.py
"""
from __future__ import annotations

import glob
import json
import os
import sqlite3
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "ftseek_us.db")
CKPT = os.path.join(ROOT, "data", "da_checkpoint")


def gate_conf(debate, direction, score, outcome, independence_key):
    """镜像 signal_gate.py decision_conf 核心; independence_key 选 _fallback 或 _self_debate."""
    conf = 0.50
    if debate:
        cd = str(debate.get("challenger_direction", "")).upper()
        od = str(direction).upper()
        ag = debate.get("challenger_agreed", False)
        oc = str(outcome).upper()
        nonind = bool(debate.get(independence_key))
        if cd == od:
            if (ag or "AGREE" in oc) and not nonind:
                conf += 0.20
        elif "SKIP" in (cd, od):
            vd = str(debate.get("challenger_verdict", "")).upper()
            sd = bool(debate.get("challenger_self_debate"))
            if vd == "DISAGREE" and not sd:
                pass  # B2: 明确反对不抬升 (DA_GATE_DISAGREE_NO_LIFT 默认 1)
            else:
                conf = max(conf, (score or 0) / 10.0)
        else:
            conf -= 0.15
    return max(0.10, min(0.95, conf))


def tier_of(direction, score, conf):
    if direction not in ("BUY", "SELL_SHORT"):
        return "SKIP"
    s = score or 0
    if s >= 7 and conf >= 0.7:
        return "优"
    if s >= 6 and conf >= 0.6:
        return "良"
    if s >= 5 and conf >= 0.5:
        return "中"
    return "差"


def main():
    rows = []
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
            continue
        date = os.path.basename(os.path.dirname(path))
        rows.append({
            "date": date, "symbol": d.get("symbol") or os.path.basename(path)[:-5],
            "direction": lo.get("direction"), "score": lo.get("score"),
            "outcome": lo.get("debate_outcome", ""), "debate": deb,
        })

    days = sorted({r["date"] for r in rows})
    print(f"== A3 历史 join · checkpoint 窗 {days[0]} → {days[-1]} ({len(days)} 天) ==")
    print(f"含 _debate 的 checkpoint n={len(rows)}")
    tiers = Counter(r["debate"].get("challenger_tier") for r in rows)
    print(f"challenger_tier 分布: {dict(tiers)}")

    # 分歧人群: fallback=True ∧ self_debate=False ∧ 同向 ∧ (agreed ∨ AGREE in outcome)
    div, rev = [], []
    for r in rows:
        deb = r["debate"]
        fb = bool(deb.get("challenger_fallback"))
        sd = bool(deb.get("challenger_self_debate"))
        cd = str(deb.get("challenger_direction", "")).upper()
        od = str(r["direction"]).upper()
        ag = deb.get("challenger_agreed", False)
        oc = str(r["outcome"]).upper()
        same_agree = cd == od and (ag or "AGREE" in oc)
        if fb and not sd and same_agree:
            div.append(r)
        if sd and not fb:
            rev.append(r)
    print(f"\n分歧人群 (fb=T ∧ sd=F ∧ 同向AGREE, merge升/gate平): n={len(div)}")
    print(f"反向人群 (sd=T ∧ fb=F, gate升/merge不升): n={len(rev)}")
    # merge 谓词 (agreed ∨ verdict==AGREE) 与 gate 谓词 (agreed ∨ AGREE in outcome) 差异核对
    pred_diff = [r for r in rows
                 if (r["debate"].get("challenger_agreed")
                     or str(r["debate"].get("challenger_verdict", "")).upper() == "AGREE")
                 != (r["debate"].get("challenger_agreed")
                     or "AGREE" in str(r["outcome"]).upper())]
    print(f"merge/gate AGREE 谓词在真实数据上不一致的行: n={len(pred_diff)}")
    # 第二分歧轴细化: 谓词差只在同向∧非fallback时改 conf; 再按最终方向分桶 —
    # SKIP 方向的票无论 conf 如何 tier 恒 SKIP, 对执行路径零影响 (如实分列)。
    pd_eff = [r for r in pred_diff
              if str(r["debate"].get("challenger_direction", "")).upper()
              == str(r["direction"]).upper()
              and not bool(r["debate"].get("challenger_fallback"))]
    pd_exec = [r for r in pd_eff if r["direction"] in ("BUY", "SELL_SHORT")]
    print(f"  其中同向∧非fallback (谓词差实际改 conf): n={len(pd_eff)}; "
          f"最终方向为 BUY/SELL_SHORT (可影响执行): n={len(pd_exec)}")
    pd_shapes = Counter((str(r["debate"].get("challenger_verdict", "")).upper(),
                         str(r["direction"])) for r in pd_eff)
    print(f"  形态分布 (verdict, 最终方向): {dict(pd_shapes)}")
    for r in pd_exec[:5]:
        print(f"    可执行向例: {r['date']} {r['symbol']} dir={r['direction']} "
              f"verdict={r['debate'].get('challenger_verdict')} "
              f"outcome={str(r['outcome'])[:40]}")

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    db = {}
    for r in con.execute(
            "SELECT date,symbol,decision_conf,confidence,executed,execution_state,"
            "skip_reason,decision_id FROM playbook_instructions "
            "WHERE row_kind='instruction' AND decision_id LIKE 'DA-%' AND date>=?",
            (days[0],)):
        db[(r["date"], r["symbol"])] = dict(r)
    print(f"DB DA instruction 窗内 n={len(db)} (checkpoint 含 SKIP/未落指令行, 两集合不等属正常)")

    print("\n== 分歧人群逐行 (反事实=gate 改用 _self_debate, 仅同向分支) ==")
    flips = Counter()
    for r in div:
        deb = r["debate"]
        c_cur = gate_conf(deb, r["direction"], r["score"], r["outcome"], "challenger_fallback")
        c_cf = gate_conf(deb, r["direction"], r["score"], r["outcome"], "challenger_self_debate")
        t_cur = tier_of(r["direction"], r["score"], c_cur)
        t_cf = tier_of(r["direction"], r["score"], c_cf)
        flips[(t_cur, t_cf)] += 1
        j = db.get((r["date"], r["symbol"]))
        print(f"  {r['date']} {r['symbol']} tier={deb.get('challenger_tier')} "
              f"dir={r['direction']} score={r['score']} "
              f"conf {c_cur:.2f}→{c_cf:.2f} tier {t_cur}→{t_cf}")
        if j:
            print(f"    DB: decision_conf={j['decision_conf']} confidence={j['confidence']} "
                  f"executed={j['executed']} state={j['execution_state']} "
                  f"skip={str(j['skip_reason'])[:60]}")
        else:
            print("    DB: 无对应 instruction (SKIP/未落库)")
    print(f"tier 翻转分布 (现→反事实): {dict(flips)}")

    # 复算可信度: 全窗 checkpoint vs DB decision_conf 一致率
    joined = matched = 0
    mism = []
    for r in rows:
        j = db.get((r["date"], r["symbol"]))
        if not j or j["decision_conf"] is None:
            continue
        joined += 1
        c = gate_conf(r["debate"], r["direction"], r["score"], r["outcome"], "challenger_fallback")
        if abs(c - float(j["decision_conf"])) < 1e-9:
            matched += 1
        else:
            mism.append((r["date"], r["symbol"], round(c, 2), j["decision_conf"]))
    print(f"\n== 复算 sanity == join 成功 n={joined}, decision_conf 一致 n={matched} "
          f"({matched / joined:.1%})" if joined else "\n== 复算 sanity == join n=0")
    for m in mism[:10]:
        print(f"  不一致: {m[0]} {m[1]} 复算={m[2]} DB={m[3]}")
    if len(mism) > 10:
        print(f"  … 其余 {len(mism) - 10} 行略")
    mism_dates = Counter(m[0] for m in mism)
    print(f"  不一致按日分布: {dict(sorted(mism_dates.items()))}")
    print("\n披露: checkpoint 为当日末次覆盖写, 非逐运行配对; 复算不含破位硬买门;")
    print("本读出不写注册表/不出裁决; 修复仍须影子量化 + 用户单独裁 (原 DEB 处置不变)。")
    con.close()


if __name__ == "__main__":
    main()
