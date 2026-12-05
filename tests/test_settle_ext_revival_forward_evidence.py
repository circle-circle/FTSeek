"""批次4a · RFC-220 EXT 复活前瞻结算器「修判分不调策略」验收 (只读, 临时 DB)。

锁住审计 #12/#13 的判分完整性修复, 同时证明冻结门未被放宽:
  ①死线后成交不入判据 (case B); ②缺费不填零 (case C); ③独立交易日不足/财报对照未完成
  扣住可裁决 PASS (case A); ④证据充分时 DESCRIPTIVE_PASS 仍可达; ⑤冻结样本门/C13 阈值原样。
"""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "settle_ext_revival_forward", ROOT / "scripts" / "settle_ext_revival_forward.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def _mkdb(path, rows):
    c = sqlite3.connect(str(path))
    c.execute("""CREATE TABLE trade_records (
        id INTEGER, symbol TEXT, direction TEXT, quantity REAL, entry_price REAL,
        exit_price REAL, realized_pnl REAL, pnl_net REAL, fees_est REAL,
        trade_date TEXT, data_quality TEXT, source_type TEXT, decision_id TEXT,
        entry_session TEXT, metadata_json TEXT)""")
    for i, r in enumerate(rows):
        c.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            i + 1, r["symbol"], r.get("direction", "LONG"), r.get("quantity", 10),
            r.get("entry_price", 100.0), r.get("exit_price", 101.0),
            r.get("realized_pnl", 10.0), r.get("pnl_net", 8.0), r.get("fees_est", 2.0),
            r["trade_date"], "real", "PLAYBOOK_SIM", r.get("decision_id", "EXT-x"),
            "premarket", json.dumps(r.get("meta", {}))))
    c.commit()
    c.close()


def _row(sym, td, net, gm=None, erd=None, notional=1000.0,
         pnl_net="__net__", fees=2.0, realized=None):
    meta = {}
    if gm:
        meta["gate_mode"] = gm
    if erd:
        meta["earnings_report_date"] = erd
    qty = 10
    px = notional / qty
    pn = net if pnl_net == "__net__" else pnl_net
    rz = realized if realized is not None else (None if net is None else net + (fees or 0.0))
    return {"symbol": sym, "trade_date": td, "pnl_net": pn,
            "realized_pnl": rz, "fees_est": fees,
            "entry_price": px, "quantity": qty, "exit_price": px + 1.0,
            "meta": meta}


@pytest.fixture
def run_settle(tmp_path, monkeypatch):
    def _run(rows, window_start="2026-12-08"):
        db = tmp_path / "t.db"
        _mkdb(db, rows)
        report = tmp_path / "out.json"
        monkeypatch.setattr(mod, "DB", db)
        monkeypatch.setattr(mod, "REPORT", report)
        monkeypatch.setattr("sys.argv", ["settle", "--window-start", window_start])
        mod.main()
        return json.loads(report.read_text())
    return _run


def test_post_deadline_fills_excluded_from_cohort(run_settle):
    rows = [_row("US.INWIN", "2027-02-27", 5.0, "research_momentum"),
            _row("US.LATE", "2027-03-05", 8.0, "research_momentum")]
    out = run_settle(rows)
    assert out["cohort"]["n_trades"] == 1
    assert "2027-03-05" not in out["cohort"]["days"]
    assert out["post_deadline_excluded"]["n"] == 1
    assert "2027-03-05" in out["post_deadline_excluded"]["days"]
    assert out["window_deadline"] == "2027-02-28"  # 死线不挪


def test_missing_fees_not_filled_as_zero(run_settle):
    # pnl_net 与 fees_est 双缺 ⇒ 净额不可算; 旧逻辑 realized−0=毛额当净额 (100bps)。
    rows = [_row("US.NOFEES", "2026-12-10", None, "research_momentum",
                 pnl_net=None, fees=None, realized=10.0)]
    out = run_settle(rows)
    assert out["cohort"]["n_trades"] == 0
    assert out["net_unknown_excluded"]["n"] == 1
    assert "US.NOFEES" in out["net_unknown_excluded"]["symbols"]
    assert out["arms"]["research_momentum"]["n"] == 0
    assert out["verdict"] == "KEEP_SAMPLING"


def test_known_fees_fallback_still_computes_net(run_settle):
    # pnl_net 缺但 fees_est 已知 ⇒ realized−fees 可算, 不被误剔。
    rows = [_row("US.FEEOK", "2026-12-10", None, "research_momentum",
                 pnl_net=None, fees=2.0, realized=10.0)]
    out = run_settle(rows)
    assert out["cohort"]["n_trades"] == 1
    assert out["net_unknown_excluded"]["n"] == 0
    assert out["arms"]["research_momentum"]["sum_net"] == pytest.approx(8.0)


def test_two_independent_days_no_erd_withholds_pass(run_settle):
    # case A: research 60 笔只跨 2 日 (各 30), strict 60 笔无 erd 且亏损; 笔数门全过、
    #   C13 描述旗标全绿, 但独立交易日 2<8 ∧ strict_erd=0 ⇒ 不得报可裁决 PASS。
    rows = []
    for i in range(30):
        rows.append(_row(f"US.R{i:02d}", "2026-12-30", 4.0, "research_momentum"))
        rows.append(_row(f"US.R{i:02d}", "2027-01-04", 5.0, "research_momentum"))
        rows.append(_row(f"US.S{i:02d}", "2026-12-30", -2.0, "strict"))
        rows.append(_row(f"US.S{i:02d}", "2027-01-04", -2.0, "strict"))
    out = run_settle(rows)
    assert out["sample_gate"]["research_n_ge_60"] is True
    assert out["sample_gate"]["strict_n_ge_30"] is True
    assert out["sample_gate"]["combined_n_ge_120"] is True
    assert out["cohort"]["n_days"] == 2
    assert out["cohort"]["strict_erd_n"] == 0
    c13 = out["revival_gates_descriptive"]["C13_research"]
    assert c13["net_bps_ge_30"] and c13["day_t_ge_2"] and c13["ge2_months_same_sign"]
    assert out["evidence_sufficiency"]["research_independent_days_ge_8"] is False
    assert out["evidence_sufficiency"]["strict_earnings_dates_present"] is False
    assert out["verdict"] == "DESCRIPTIVE_ONLY_INSUFFICIENT_EVIDENCE"


def test_sufficient_evidence_still_allows_descriptive_pass(run_settle):
    # research 60 笔跨 10 日 (2 自然月), strict 60 笔带 erd; 证据充分 ⇒ PASS 可达。
    days = [f"2026-12-{d:02d}" for d in range(8, 13)] + \
           [f"2027-01-{d:02d}" for d in range(4, 9)]  # 10 日, 跨 12/01 两月
    rows = []
    for i in range(60):
        day = days[i % len(days)]
        day_idx = i % len(days)
        net = 3.0 + (day_idx % 3) * 1.0  # 日间 30/40/50bps 变异 ⇒ t 可算且>=2
        rows.append(_row(f"US.R{i:02d}", day, net, "research_momentum"))
        rows.append(_row(f"US.S{i:02d}", day, 1.0, "strict", erd=day))
    out = run_settle(rows)
    assert out["cohort"]["n_days"] == 10
    assert out["cohort"]["strict_erd_n"] == 60
    assert out["evidence_sufficiency"]["research_independent_days_ge_8"] is True
    assert out["evidence_sufficiency"]["strict_earnings_dates_present"] is True
    assert out["verdict"] == "DESCRIPTIVE_PASS_FOR_USER_ADJUDICATION"


def test_frozen_gates_unchanged(run_settle):
    rows = [_row("US.A", "2026-12-08", 10.0, "research_momentum")]
    out = run_settle(rows)
    sg = out["sample_gate"]
    assert set(k for k in sg if k.endswith(("ge_60", "ge_30", "ge_120"))) == {
        "research_n_ge_60", "strict_n_ge_30", "combined_n_ge_120"}
    c13 = out["revival_gates_descriptive"]["C13_research"]
    assert "net_bps_ge_30" in c13 and "day_t_ge_2" in c13 and "ge2_months_same_sign" in c13
    assert mod.WINDOW_START == "2026-12-08" and mod.WINDOW_DEADLINE == "2027-02-28"


def test_genuine_fail_still_reports_fail_not_withheld(run_settle):
    # 证据充分但 C13 净<30 ⇒ DESCRIPTIVE_FAIL (FAIL 不是 PASS, 无需扣住)。
    days = [f"2026-12-{d:02d}" for d in range(8, 13)] + \
           [f"2027-01-{d:02d}" for d in range(4, 9)]
    rows = []
    for i in range(60):
        day = days[i % len(days)]
        rows.append(_row(f"US.R{i:02d}", day, -1.0, "research_momentum"))
        rows.append(_row(f"US.S{i:02d}", day, 1.0, "strict", erd=day))
    out = run_settle(rows)
    assert out["verdict"] == "DESCRIPTIVE_FAIL"
