"""`scripts/decision_gate.py` 契约钉 (2026-11-30, 人门面首版).

为什么钉这几条: 这一页的价值全在「排序可信 + 失明可见 + 不刷屏」三件事上, 三者都
**不会因为代码跑通就被保证**:
  1. 逾期轴若与 meta_audit 不同源, 同一条 finding 在两处印出两个逾期天数 ⇒ 排序不可信;
  2. 源产物缺失/过期若被渲染成空表 ⇒ 「今天没事」是假信号 (本仓最贵的失败模式);
  3. 签名若含 mtime/时间戳 ⇒ 每轮都变 ⇒ 每天推一遍同样的板 ⇒ 静默契约形同虚设。
另外钉死权限边界: 本脚本必须 L1 只读 (不 import 交易/DB/推送面), 唯一的写是自家 state。
"""
from __future__ import annotations

import importlib.util
import json
import re
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "decision_gate.py"


def _load():
    spec = importlib.util.spec_from_file_location("decision_gate_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


dg = _load()


# ── 1. 逾期轴同源 ─────────────────────────────────────────────────────────
def test_due_axis_matches_meta_audit():
    """meta_audit_loop._due_for 的顺序是 decide_by → action_due_by → review_by;
    本页必须逐字一致, 否则同一条 finding 两处两个逾期数 (2026-09-30 踩过)。"""
    src = (REPO / "scripts" / "meta_audit_loop.py").read_text(encoding="utf-8")
    body = src.split("def _due_for(", 1)[1].split("\ndef ", 1)[0]
    expr = body.split("return (", 1)[1]          # 只取 return 表达式, 避开 docstring 里的词序
    assert expr.find("decide_by") < expr.find("action_due_by") < expr.find("review_by")
    f = {"decide_by": "2026-10-04", "action_due_by": "2026-09-23", "review_by": "2026-09-27"}
    assert dg._row_due(f) == "2026-10-04"
    assert dg._row_due({"action_due_by": "2026-09-23"}) == "2026-09-23"
    assert dg._row_due({}) == ""


def test_overdue_days_and_buckets():
    today = date(2026, 11, 29)
    assert dg._days_overdue("2026-11-28", today) == 1
    assert dg._days_overdue("", today) is None
    assert dg._days_overdue("not-a-date", today) is None
    assert [dg._bucket(x) for x in (None, 0, 1, 7, 8, 30, 31)] == [
        "未到期", "未到期", "逾期1-7d", "逾期1-7d", "逾期8-30d", "逾期8-30d", "逾期>30d"]


# ── 2. 失明必须可见 ───────────────────────────────────────────────────────
def _findings_file(tmp_path: Path, rows: list[dict]) -> Path:
    p = tmp_path / "findings.json"
    p.write_text(json.dumps({"findings": {r["key"]: r for r in rows}}, ensure_ascii=False), encoding="utf-8")
    return p


def _finding(key="invariant:X", **kw):
    base = {"key": key, "status": "OPEN", "severity": "P1", "owner": "用户(裁决)",
            "title": "T", "evidence": "E", "first_seen": "2026-09-20", "decide_by": "2026-10-04"}
    base.update(kw)
    return base


def test_missing_source_is_reported_not_blank(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "FINDINGS", tmp_path / "nope.json")
    monkeypatch.setattr(dg, "STATE", tmp_path / "STATE.json")
    m = dg.build(date(2026, 11, 29))
    assert m["findings"] == []
    assert [h["ok"] for h in m["health"] if h["name"] == "findings"] == [False]
    out = dg.render(m)
    assert "源不可用" in out and "findings" in out
    assert "（无 —— 待办面干净）" in out          # 待办仍如实说「无」, 但上面已标明失明


def test_stale_source_is_reported(tmp_path, monkeypatch):
    p = _findings_file(tmp_path, [_finding()])
    old = 1_600_000_000  # 2020 ⇒ age 远超 96h
    import os
    os.utime(p, (old, old))
    monkeypatch.setattr(dg, "FINDINGS", p)
    m = dg.build(date(2026, 11, 29))
    assert [h["ok"] for h in m["health"] if h["name"] == "findings"] == [False]
    assert "读数作废" in dg.render(m)


def test_user_vs_maint_split_and_sort(tmp_path, monkeypatch):
    rows = [_finding("invariant:A", severity="P2", decide_by="2026-10-01"),
            _finding("intraday_health:B", severity="P0", decide_by="2026-11-28"),
            _finding("invariant:C", owner="维护批", decide_by="2026-09-01")]
    monkeypatch.setattr(dg, "FINDINGS", _findings_file(tmp_path, rows))
    m = dg.build(date(2026, 11, 29))
    assert [f["id"] for f in m["for_user"]] == ["invariant:A", "intraday_health:B"]  # 逾期久者在前
    assert [f["id"] for f in m["for_maint"]] == ["invariant:C"]
    out = dg.render(m)
    assert "**① 要你拍板**" in out and "`invariant:A`" in out


# ── 3. 静默契约: 签名只含状态维度 ─────────────────────────────────────────
def test_signature_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "FINDINGS", _findings_file(tmp_path, [_finding()]))
    a, b = dg.build(date(2026, 11, 29)), dg.build(date(2026, 11, 29))
    assert dg.signature(a) == dg.signature(b)


def test_signature_ignores_mtime_but_moves_on_bucket_crossing(tmp_path, monkeypatch):
    import os
    import time
    p = _findings_file(tmp_path, [_finding()])
    monkeypatch.setattr(dg, "FINDINGS", p)
    s0 = dg.signature(dg.build(date(2026, 11, 29)))
    os.utime(p, (time.time() - 3600, time.time() - 3600))   # 只动 mtime, 仍在新鲜阈值内
    assert dg.signature(dg.build(date(2026, 11, 29))) == s0
    # 时间推进使逾期跨档 (逾期1-7d → >30d) ⇒ 签名必须变, 否则「今天刚逾期」永不播报
    s_early = dg.signature(dg.build(date(2026, 10, 10)))     # due=10-04 ⇒ 逾期 6d
    assert dg.signature(dg.build(date(2026, 12, 1))) != s_early   # ⇒ 逾期 58d


def test_rule_version_is_in_signature(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "FINDINGS", _findings_file(tmp_path, [_finding()]))
    m = dg.build(date(2026, 11, 29))
    s = dg.signature(m)
    monkeypatch.setattr(dg, "RULE_VERSION", "v2:test")
    m2 = dg.build(date(2026, 11, 29))
    assert dg.signature(m2) != s


# ── 4. 权限边界: L1 只读 ──────────────────────────────────────────────────
FORBIDDEN = re.compile(
    r"\b(place_order|modify_order|cancel_order|sqlite3\.connect|requests\.post|"
    r"crontab|subprocess\.(run|call|Popen)|systemctl)\b")


def test_script_has_no_trading_db_or_push_side_effects():
    src = SCRIPT.read_text(encoding="utf-8")
    hits = [ln.strip() for ln in src.splitlines()
            if FORBIDDEN.search(ln) and not ln.strip().startswith("#")]
    assert hits == [], f"decision_gate 必须是 L1 只读, 命中: {hits}"


def test_state_is_the_only_write(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "FINDINGS", _findings_file(tmp_path, [_finding()]))
    monkeypatch.setattr(dg, "STATE", tmp_path / "sub" / "STATE.json")
    monkeypatch.setattr(dg, "INVARIANTS", tmp_path / "no_inv.json")
    monkeypatch.setattr(dg, "WATCHDOG", tmp_path / "no_wd.json")
    # 子进程外的等价: 直接走 main 的分支逻辑 (argv 注入)
    monkeypatch.setattr("sys.argv", ["decision_gate"])
    rc = dg.main()
    assert rc == 0
    state = tmp_path / "sub" / "STATE.json"
    assert state.exists()
    payload = json.loads(state.read_text(encoding="utf-8"))
    assert payload["signature"] and payload["rule"] == dg.RULE_VERSION
    assert payload["signature"] == dg.signature(dg.build(dg._et_today()))