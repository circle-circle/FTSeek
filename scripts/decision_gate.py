#!/usr/bin/env python3
"""人门面 (Decision Gate) — 一页回答两个问题: 「今天要我拍板什么」「系统哪里坏了」。

为什么要这一页 (2026-11-30)
    本仓的自动化面已经很厚 (60+ cron 行 + 25 个 enabled Hermes job + 每天 6-21 条飞书推送),
    但「要人拍板」的事项散落在三处互不相通的面: meta_audit findings (按变化推送, 不推存量欠账)、
    影子裁决清单 (只覆盖影子通道)、不变量自检 (只报红不排序)。结果是**没人拥有一个可排序的待办面**:
    实测 meta_audit 里 2 条 owner=用户(裁决) 的项逾期 2-57 天仍 OPEN, 26 条影子挂 READY。
    A/F 配方里的第四味「风险分级人门」缺的就是这块板, 不是缺探测器。

设计纪律 (与 ftseek-loop-engineering 一致)
    · **不新增探测器**: 全部读数来自既有产物, 本脚本只做归并/去重/排序/白话化。
    · **L1 只读**: 不写库、不下单、不改注册表状态、不推送。唯一的写是自家 state 签名文件。
    · **源不可用 ⇒ 明说**: 产物缺失/过期时印「源不可用」行, 绝不留白 (留白会被读成「今天没事」)。
    · **静默契约**: 待办面签名与逾期档位都没变 ⇒ 零输出 (不产生推送)。
    · 判据口径改动必须升 RULE_VERSION, 否则换尺子会被播报成「消失 N 条」。

用法
    python scripts/decision_gate.py            # 打印 (签名未变时零输出)
    python scripts/decision_gate.py --dry      # 只打印, 不写 state
    python scripts/decision_gate.py --force    # 忽略签名, 强制全量
    python scripts/decision_gate.py --json     # 机读投影
    python scripts/decision_gate.py --today 2026-11-30   # 复算历史某日 (测试/复核用)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

RULE_VERSION = "v1:findings+shadows+invariants"

FINDINGS = REPO / "data" / "loops" / "meta_audit" / "findings.json"
INVARIANTS = REPO / "data" / "invariant_check_latest.json"
WATCHDOG = REPO / "data" / "watchdog_liveness_latest.json"
STATE = Path(os.environ.get("DECISION_GATE_STATE",
                            str(REPO / "data" / "loops" / "decision_gate" / "STATE.json")))

# 各源「最长自然间隔 + 1 tick」; 超龄 ⇒ 源不可用 (不是「没事」)。日环 2-6 ⇒ 96h 口径。
MAX_AGE_H = {"findings": 96.0, "invariants": 96.0, "watchdog": 96.0}

SEV_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
# 泛化标题 (无裁决信息量) ⇒ 改用证据首个分句当事项名。
_GENERIC_TITLE = re.compile(r"^盘中日志 ERROR|^日志 ERROR|^invariant violation$")


# ── 基础 ──────────────────────────────────────────────────────────────────
def _et_today() -> date:
    from app.utils.timezone import now_et
    return now_et().date()


def _beijing_today() -> date:
    from datetime import timedelta, timezone
    from app.utils.timezone import now_et
    return now_et().astimezone(timezone(timedelta(hours=8))).date()


def _age_h(path: Path) -> float | None:
    try:
        return (datetime.now().timestamp() - path.stat().st_mtime) / 3600.0
    except OSError:
        return None


def _days_overdue(due: str | None, today: date) -> int | None:
    if not due:
        return None
    try:
        d = datetime.strptime(str(due)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    return (today - d).days


def _bucket(overdue: int | None) -> str:
    if overdue is None:
        return "未到期"
    if overdue <= 0:
        return "未到期"
    if overdue <= 7:
        return "逾期1-7d"
    if overdue <= 30:
        return "逾期8-30d"
    return "逾期>30d"


def _clip(text: str, n: int) -> str:
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _row_due(f: dict) -> str:
    """逾期轴必须与 meta_audit_loop._due_for 逐字同源 (2026-09-30 曾因两处不同轴,
    同一条 finding 显示 due=9/23 却按 10/04 算逾期)。顺序: decide_by → action_due_by → review_by。
    tests/test_decision_gate.py::test_due_axis_matches_meta_audit 钉死这条同源。"""
    return str(f.get("decide_by") or f.get("action_due_by")
               or f.get("review_by") or "")[:10]


# ── 三个既有源 ────────────────────────────────────────────────────────────
def source_health(name: str, path: Path) -> dict:
    age = _age_h(path)
    limit = MAX_AGE_H[name]
    try:
        shown = path.relative_to(REPO)
    except ValueError:                       # 路径在仓外 (测试/改载路径) = 原样显示
        shown = path
    if age is None:
        return {"name": name, "ok": False, "age_h": None,
                "note": f"产物缺失 ({shown}) ⇒ 本面失明, 不得读成「无待办」"}
    if age > limit:
        return {"name": name, "ok": False, "age_h": age,
                "note": f"产物 {age:.0f}h 未更新 (阈值 {limit:.0f}h) ⇒ 读数作废, 不得读成「无待办」"}
    return {"name": name, "ok": True, "age_h": age, "note": ""}


def load_findings(today: date) -> list[dict]:
    """meta_audit findings → 统一行。只取 OPEN / UNVERIFIABLE (CLOSED 不进待办面)。"""
    data = json.loads(FINDINGS.read_text(encoding="utf-8"))
    raw = data.get("findings", data) or {}
    items = raw.values() if isinstance(raw, dict) else raw
    out = []
    for f in items:
        st = (f.get("status") or "").upper()
        if st not in ("OPEN", "UNVERIFIABLE"):
            continue
        due = _row_due(f)
        od = _days_overdue(due, today)
        title = f.get("title") or ""
        # 泛化标题 (如「盘中日志 ERROR ×1」) 对裁决人无信息量 ⇒ 用证据首个分句当事项名。
        if _GENERIC_TITLE.match(title):
            title = _clip((f.get("evidence") or "").split(" / ")[0], 40) or title
        out.append({
            "bucket": "finding",
            "id": f.get("key") or f.get("id") or "?",
            "severity": f.get("severity") or "P2",
            "owner": f.get("owner") or "?",
            "status": st,
            "due": due,
            "overdue": od,
            "overdue_bucket": _bucket(od),
            "title": title,
            "evidence": _clip(f.get("evidence") or "", 140),
            "since": str(f.get("first_seen") or "")[:10],
        })
    return out


def load_shadows(today: date) -> list[dict]:
    """影子裁决面: 只取真待裁面 (needs_adjudication), 分「从未读过判据」与「重看线已到」。"""
    from app.review.criteria_status import pending_adjudications
    out = []
    for r in pending_adjudications():
        if not r.get("needs_adjudication"):
            continue
        read_at = r.get("adjudicated_at") or ""
        recheck = r.get("recheck_after") or ""
        od = _days_overdue(recheck, today) if read_at else None
        out.append({
            "bucket": "shadow",
            "id": r.get("id") or "?",
            "kind": "重看线已到" if read_at else "从未读过判据",
            "read_at": read_at,
            "recheck": recheck,
            "progress": r.get("progress") or "",
            "overdue": od if (od or 0) > 0 else None,
            "overdue_bucket": _bucket(od if (od or 0) > 0 else None),
        })
    return out


def load_invariants() -> dict:
    data = json.loads(INVARIANTS.read_text(encoding="utf-8"))
    viol = data.get("violations") or {}
    return {
        "checked_at": data.get("checked_at") or "",
        "window_since": data.get("window_since") or "",
        "sample": data.get("sample"),
        "violations": {k: v for k, v in viol.items() if v},
        "examples": data.get("examples") or {},
    }


# ── 汇总 ──────────────────────────────────────────────────────────────────
def build(today: date) -> dict:
    health = [source_health("findings", FINDINGS),
              source_health("invariants", INVARIANTS),
              source_health("watchdog", WATCHDOG)]
    model: dict = {"today": today.isoformat(), "rule": RULE_VERSION,
                   "health": health, "findings": [], "shadows": [], "invariants": None,
                   "errors": []}
    if health[0]["ok"]:
        try:
            model["findings"] = load_findings(today)
        except Exception as e:                                        # noqa: BLE001
            model["errors"].append(f"findings 读取失败 ({type(e).__name__}: {e})")
    if health[1]["ok"]:
        try:
            model["invariants"] = load_invariants()
        except Exception as e:                                        # noqa: BLE001
            model["errors"].append(f"invariants 读取失败 ({type(e).__name__}: {e})")
    try:
        model["shadows"] = load_shadows(today)
    except Exception as e:                                            # noqa: BLE001
        model["errors"].append(f"影子裁决面不可用 ({type(e).__name__}: {e}) ⇒ 本面失明, 不得读成「无待裁」")

    model["for_user"] = sorted(
        [f for f in model["findings"] if "用户" in f["owner"]],
        key=lambda f: (-(f["overdue"] or -10 ** 6), SEV_ORDER.get(f["severity"], 9)))
    model["for_maint"] = [f for f in model["findings"] if "用户" not in f["owner"]]
    return model


def signature(model: dict) -> str:
    """只含状态维度 (不取 mtime): 待办项集合 + 状态 + 逾期档位 + 判据版本 + 源可用性。"""
    parts = [model["rule"]]
    for h in model["health"]:
        parts.append(f"H|{h['name']}|{h['ok']}")
    for f in model["findings"]:
        parts.append(f"F|{f['id']}|{f['status']}|{f['severity']}|{f['owner']}|{f['due']}|{f['overdue_bucket']}")
    for s in model["shadows"]:
        parts.append(f"S|{s['id']}|{s['kind']}|{s['read_at']}|{s['recheck']}")
    inv = model.get("invariants") or {}
    for k, v in sorted((inv.get("violations") or {}).items()):
        parts.append(f"I|{k}|{v}")
    parts.extend(f"E|{e}" for e in model["errors"])
    return hashlib.sha1("\n".join(sorted(parts)).encode("utf-8")).hexdigest()


# ── 渲染 ──────────────────────────────────────────────────────────────────
ADVICE = {
    "finding": "落 DEB 定口径 / 登记基线豁免 / 判退役 —— 三选一, 不移动窗口",
    "shadow_new": "跑 eval_script 取读数 → 登记 read_at (勿凭 READY 当判据过)",
    "shadow_recheck": "登记新 recheck 日期 (结论没翻面) / 裁退役 / 提转正",
}


def render(model: dict) -> str:
    today = model["today"]
    fu, fm = model["for_user"], model["for_maint"]
    sh_new = [s for s in model["shadows"] if s["kind"] == "从未读过判据"]
    sh_re = [s for s in model["shadows"] if s["kind"] == "重看线已到"]
    inv = model.get("invariants") or {}
    n_bad = len(inv.get("violations") or {})
    dead_src = [h["name"] for h in model["health"] if not h["ok"]]
    # 时区: 数据按 ET 日期算; 同时印北京日期, 防「ET 11-29 = 北京 11-30 早晨」被读成不同一批。
    _bj = _beijing_today().isoformat()
    stamp = f"ET {today}" + (f" / 北京 {_bj}" if _bj and _bj != today else "")

    L = [f"📋 **值班简报 · {stamp}**  (人门面 · 只读, 不碰交易)", ""]
    head = (f"要你拍板 **{len(fu)} 件**"
            + (f"（最久逾期 {max(f['overdue'] for f in fu)} 天）" if fu and any(f["overdue"] and f["overdue"] > 0 for f in fu) else "")
            + f" · 影子待裁 **{len(model['shadows'])} 件**"
            + f" · 体检红项 **{n_bad} 项**（维护批 {len(fm)} 件在跟）")
    L += [head, ""]

    if dead_src:
        L += ["⚠️ **先看这行**: " + " / ".join(dead_src) + " 源不可用 ⇒ 下面相关面是失明, 不是「今天没事」。", ""]

    L.append("**① 要你拍板**（按逾期排序）")
    if not fu:
        L.append("（无 —— 待办面干净）")
    else:
        L.append("| # | 级别 | 事项 | 起算 | 逾期 | 出处 |")
        L.append("| --- | --- | --- | --- | --- | --- |")
        by_id = {}
        for i, f in enumerate(fu, 1):
            od = f"{f['overdue']}d" if f["overdue"] and f["overdue"] > 0 else "未到期"
            L.append(f"| {i} | {f['severity']} | {_clip(f['title'] or f['id'], 30)} | {f['since']} | {od} | `{f['id']}` |")
            by_id[i] = f
        L.append("")
        for i, f in by_id.items():
            L.append(f"{i}) 证据: {_clip(f['evidence'], 110)}")
        L.append(f"建议动作: {ADVICE['finding']}（逐条证据见 meta_audit STATE）")
    L.append("")

    L.append(f"**② 影子待裁**（真欠账 {len(model['shadows'])} 件: 首次 {len(sh_new)} / 重看到期 {len(sh_re)}）")
    if sh_new:
        for s in sh_new:
            L.append(f"- 首次·`{s['id']}`（{s['progress']}）⇒ 跑判据取读数")
    if sh_re:
        worst = max(sh_re, key=lambda s: s["overdue"] or -1)
        od = f", 最久逾期 {worst['overdue']}d (`{worst['id']}`)" if worst["overdue"] else ""
        L.append(f"- 重看到期 {len(sh_re)} 件{od}: " + ", ".join(f"`{s['id']}`" for s in sh_re))
    if model["shadows"]:
        L.append(f"  建议动作: {ADVICE['shadow_recheck']}（逐条判据与读数见周六「影子验收清单」）")
    L.append("")

    L.append("**③ 体检红项**（不用你动手, 列出来是因为它们让读数失明）")
    user_keys = {f["id"].split(":", 1)[-1] for f in fu if f["id"].startswith("invariant:")}
    if n_bad:
        L.append("| 不变量 | 计数 | 说明 |")
        L.append("| --- | --- | --- |")
        for k, v in sorted((inv.get("violations") or {}).items(), key=lambda kv: -int(kv[1] or 0)):
            ex = _clip((inv.get("examples") or {}).get(k, ""), 60)
            L.append(f"| {k}{' ↑见①' if k in user_keys else ''} | {v} | {ex} |")
        if inv.get("window_since"):
            L.append(f"（窗口 {inv['window_since']}→, 样本 {inv.get('sample')}）")
    else:
        L.append("（无）")
    L.append("")

    L.append("**④ 读数新鲜度**（源停更 = 上面读数是旧的）")
    for h in model["health"]:
        mark = "✅" if h["ok"] else "❌"
        age = f"{h['age_h']:.1f}h" if h["age_h"] is not None else "缺失"
        L.append(f"- {mark} {h['name']} {age}" + (f" — {h['note']}" if h["note"] else ""))
    for e in model["errors"]:
        L.append(f"- ❌ {e}")
    L.append("")
    L.append("_本页只读: 不写库/不下单/不改注册表。要改任何一项都请明示, 我不自行执行治理动作。_")
    return "\n".join(L)


# ── 主 ────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只打印, 不写 state")
    ap.add_argument("--force", action="store_true", help="忽略签名, 强制全量输出")
    ap.add_argument("--json", action="store_true", help="输出机读 JSON")
    ap.add_argument("--today", default="", help="复算历史某日 YYYY-MM-DD")
    a = ap.parse_args()

    today = datetime.strptime(a.today, "%Y-%m-%d").date() if a.today else _et_today()
    model = build(today)
    sig = signature(model)
    model["signature"] = sig

    if a.json:
        print(json.dumps(model, ensure_ascii=False, indent=1))
        return 0

    prev = ""
    if STATE.exists():
        try:
            prev = (json.loads(STATE.read_text(encoding="utf-8")) or {}).get("signature") or ""
        except (OSError, ValueError):
            prev = ""
    forced = a.force or not prev
    if not forced and prev == sig:
        return 0                                     # 静默: 待办面与逾期档位均未变

    print(render(model))
    if not a.dry:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"signature": sig, "ts": datetime.now().isoformat(timespec="seconds"),
                                   "today": model["today"], "rule": RULE_VERSION},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(STATE)
    return 0


if __name__ == "__main__":
    sys.exit(main())