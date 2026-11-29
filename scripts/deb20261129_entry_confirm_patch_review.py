#!/usr/bin/env python3
"""DEB-20261129 §9 — 缺口一补丁独立审查：结算语义只读 A/B 复核。

对象: 6b9208355 (settler open-trade/非法终态硬化) 对「当前经济读数」的实际影响。
方法: importlib 加载 scripts/settle_entry_confirm_forward.py (纯 stdlib、__main__
      守卫、import 无副作用)，把 st.OUT 重定向到 /tmp 后跑两次 st.main()：
        run_new     = 部署语义 (existence 含 open trade)
        run_oldopen = patch 前 open-trade 轴语义 (existence 回退 closed 键集,
                      即旧 tail_objective(rows, joined) 的 fallback)
      逐块 diff current_cohort.tail_objective + 顶层 verdict。
边界: strict-bool 非法终态轴内建于新代码无法关闭 ⇒ 另扫 FWD 全文件非 bool
      still_triggers 计数, 证明该轴今日零影响 (生产 terminal_state_invalid_n=0)。
纪律: 不 import app.*; 模块内全部 sqlite 连接 file:...?mode=ro; 本脚本不写生产
      路径 (main() 产物只落 /tmp); 不连 OpenD 不拉数据不下单不调 LLM; print-only。
"""
from __future__ import annotations

import importlib.util
import io
import json
import contextlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTLER = ROOT / "scripts" / "settle_entry_confirm_forward.py"
PROD_OUT = ROOT / "data" / "shadow" / "entry_confirm_forward_latest.json"
FWD = ROOT / "data" / "shadow" / "entry_confirm_forward.jsonl"
TMP_NEW = Path("/tmp/deb20261129_settle_new.json")
TMP_OLD = Path("/tmp/deb20261129_settle_oldopen.json")

ECON_KEYS = ("assigned_n", "resolved_n", "unresolved_n", "abandoned_n",
             "closed_trade_n", "net_sum")


def _load_module():
    spec = importlib.util.spec_from_file_location("settler_under_review", SETTLER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_once(tag: str, out_path: Path, old_open_axis: bool) -> dict:
    st = _load_module()                      # 每次全新模块, 避免跨跑状态
    st.OUT = out_path
    if old_open_axis:
        # patch 前语义: actual_trade_ids 回退 joined 键集 (仅 closed)。
        st.load_trade_existence_by_decision = (
            lambda ids: set(st.load_trade_by_decision(ids)))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = st.main()
    assert rc == 0, f"{tag} main rc={rc}"
    return json.loads(out_path.read_text(encoding="utf-8"))


def _strip_ts(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "generated_at"}


def main() -> int:
    print("=== DEB-20261129 §9 结算语义只读 A/B (open-trade 轴) ===")

    # ── 0. FWD 全文件非 bool 终态扫描 (非法终态轴今日影响面) ──
    total = nonbool = 0
    rows_all = []
    for line in FWD.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        rows_all.append(r)
        if r.get("type") != "entry_confirm":
            continue
        total += 1
        if type(r.get("still_triggers")) is not bool:
            nonbool += 1
    print(f"[scan] FWD entry_confirm 行 n={total}, 非 bool still_triggers n={nonbool}"
          f" ⇒ 非法终态轴今日影响 {'零' if nonbool == 0 else '非零(须逐行核)'}")

    # ── 1. 两次 main() (OUT 重定向 /tmp, 生产产物不动) ──
    new = _run_once("new", TMP_NEW, old_open_axis=False)
    old = _run_once("oldopen", TMP_OLD, old_open_axis=True)
    print(f"[run] new → {TMP_NEW} ; oldopen → {TMP_OLD}")

    # ── 2. 顶层 verdict / 判据块 diff ──
    tn = {k: v for k, v in new.items() if k not in ("generated_at", "current_cohort")}
    to = {k: v for k, v in old.items() if k not in ("generated_at", "current_cohort")}
    top_diff = [k for k in set(tn) | set(to) if tn.get(k) != to.get(k)]
    print(f"[verdict] new={new.get('verdict')} oldopen={old.get('verdict')} ;"
          f" 顶层(除 cohort/ts) diff 键={sorted(top_diff) or '无'}")

    # ── 3. tail_objective 逐臂经济块 + integrity diff ──
    cn = new["current_cohort"]["tail_objective"]
    co = old["current_cohort"]["tail_objective"]
    any_diff = False
    for arm in ("treatment", "holdout"):
        an, ao = cn["arms"][arm], co["arms"][arm]
        diffs = {k: (ao.get(k), an.get(k)) for k in ECON_KEYS
                 if an.get(k) != ao.get(k)}
        ig_n = cn["assignment_integrity"][arm]
        ig_o = co["assignment_integrity"][arm]
        ig_diff = {k: (ig_o.get(k), ig_n.get(k)) for k in ig_n
                   if ig_n.get(k) != ig_o.get(k)}
        any_diff = any_diff or bool(diffs) or bool(ig_diff)
        print(f"[{arm}] econ old→new diff={diffs or '无'} ; integrity diff={ig_diff or '无'}")
        print(f"[{arm}] new econ={ {k: an.get(k) for k in ECON_KEYS} }")
    print(f"[A/B] open-trade 轴对当前经济读数影响: {'有(见上)' if any_diff else '逐块不变'}")

    # ── 4. 定位 open-only 成交的 assignment (行为改变人群 vs 保险人群) ──
    st = _load_module()
    dids = [r.get("decision_id") for r in rows_all if r.get("decision_id")]
    existence = st.load_trade_existence_by_decision(dids)
    joined = st.load_trade_by_decision(dids)
    open_only = existence - set(joined)
    print(f"[open-only] 存在成交但未平 decision_id n={len(open_only)}: {sorted(open_only)}")
    groups: dict = {}
    for r in rows_all:
        if r.get("type") != "entry_confirm":
            continue
        if str(r.get("decision_id") or "") in open_only:
            key = (r.get("inst_id"), r.get("arm"))
            groups.setdefault(key, []).append(
                (r.get("date"), r.get("still_triggers"), r.get("decision_id")))
    for key, hist in sorted(groups.items(), key=lambda kv: str(kv[0])):
        states = {h[1] for h in hist}
        kind = ("全ABANDONED+open=行为改变人群(旧记净0→新unresolved)"
                if states == {False} else
                "含CONFIRMED+open=旧已unresolved(守卫纯保险)")
        print(f"[open-only] inst/arm={key} rows={hist} ⇒ {kind}")

    # ── 5. 与生产 OUT (11-28 06:37 部署版产物) 漂移对照 ──
    if PROD_OUT.exists():
        prod = json.loads(PROD_OUT.read_text(encoding="utf-8"))
        same = _strip_ts(prod) == _strip_ts(new)
        print(f"[drift] 生产 OUT generated_at={prod.get('generated_at')} ;"
              f" 本次 new 与生产 OUT 除时间戳外 {'逐字一致' if same else '有漂移(周末无新数据应一致)'}")

    # ── 6. 重复 assignment 世代分布 (gate 补丁前瞻效力: 修复后应零新增) ──
    #    部署时点: d10df98da 批 11-28 02:56:45 CST 重启 = 11-27 13:56 ET。
    groups: dict = {}
    for r in rows_all:
        if r.get("type") != "entry_confirm":
            continue
        key = (r.get("inst_id"), r.get("arm"))
        groups.setdefault(key, []).append((r.get("ts"), r.get("date"),
                                           r.get("still_triggers")))
    dups = {k: sorted(v) for k, v in groups.items() if len(v) > 1}
    print(f"[dup] 重复 assignment 组 n={len(dups)} (integrity duplicate_assignment_n 应一致)")
    post_fix = []
    for k, hist in sorted(dups.items(), key=lambda kv: str(kv[0])):
        print(f"[dup] inst/arm={k} rows={hist}")
        for ts, date, _st in hist:
            if str(ts or "") >= "2026-11-27T13:56":   # ET, 部署重启后
                post_fix.append((k, ts))
    print(f"[dup] 部署重启(11-27 13:56 ET)后新写入的重复行 n={len(post_fix)}"
          f" ⇒ {'零新增=与补丁效力一致' if not post_fix else '有新增(须逐笔核, 非自动归因)'}")
    print("=== A/B 复核结束 (只读; 生产 OUT/FWD/DB 未写) ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
