"""RFC-220 EXT 复活新前瞻窗结算器契约测试 (只读, 临时 DB fixture).

锁住测量完整性关键面: ①cohort trade_date>=window_start 制度分段闸 (窗前笔不入判据);
②计数键 cohort.n_trades 与 count_mode 对齐; ③三行读数 (全样本/剔最大/分source);
④样本门未达 → KEEP_SAMPLING; ⑤gate_mode 分臂对齐 M2 (strict/research_momentum)。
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


def _row(sym, td, net, gm=None, erd=None, notional=1000.0):
    meta = {}
    if gm:
        meta["gate_mode"] = gm
    if erd:
        meta["earnings_report_date"] = erd
    qty = 10
    px = notional / qty
    return {"symbol": sym, "trade_date": td, "pnl_net": net,
            "realized_pnl": net + 2.0, "fees_est": 2.0,
            "entry_price": px, "quantity": qty, "exit_price": px + net / qty,
            "meta": meta}


@pytest.fixture
def run_settle(tmp_path, monkeypatch):
    def _run(rows, window_start="2026-12-08"):
        db = tmp_path / "t.db"
        if db.exists():
            db.unlink()
        _mkdb(db, rows)
        report = tmp_path / "out.json"
        monkeypatch.setattr(mod, "DB", db)
        monkeypatch.setattr(mod, "REPORT", report)
        monkeypatch.setattr("sys.argv", ["settle", "--window-start", window_start])
        mod.main()
        return json.loads(report.read_text())
    return _run


def test_cohort_regime_gate_excludes_pre_window(run_settle):
    rows = [_row("US.A", "2026-12-03", 50.0, "research_momentum"),  # 窗前
            _row("US.B", "2026-12-08", 30.0, "research_momentum"),  # 窗内
            _row("US.C", "2026-12-09", -20.0, "research_momentum")]
    out = run_settle(rows)
    assert out["cohort"]["n_trades"] == 2  # 窗前 12-03 排除
    assert out["historical_pre_window_reference"]["n"] == 1
    assert out["cohort"]["research_n"] == 2


def test_count_key_aligns_count_mode(run_settle):
    rows = [_row(f"US.{i}", "2026-12-08", 10.0, "research_momentum") for i in range(5)]
    out = run_settle(rows)
    # count_mode = json_key:cohort.n_trades
    assert out["cohort"]["n_trades"] == 5
    assert out["sample_gate"]["combined_n"] == 5


def test_three_rows_and_excl_top1(run_settle):
    rows = [_row("US.A", "2026-12-08", 100.0, "research_momentum"),
            _row("US.B", "2026-12-09", 10.0, "research_momentum"),
            _row("US.C", "2026-12-10", 10.0, "research_momentum")]
    out = run_settle(rows)
    tr = out["three_rows"]
    assert tr["all_net_bps"] > tr["excl_top1_net_bps"]  # 剔最有利1笔后降
    assert tr["top1_symbol"] == "US.A"
    assert set(tr["by_source"]) == {"strict", "research_momentum"}


def test_underpowered_keep_sampling(run_settle):
    rows = [_row("US.A", "2026-12-08", 10.0, "research_momentum")]
    out = run_settle(rows)
    assert out["verdict"] == "KEEP_SAMPLING"
    assert out["sample_gate"]["combined_n_ge_120"] is False


def test_gate_mode_arm_split_aligns_m2(run_settle):
    # strict 无 erd (CMG/SHEL 型) 仍归 strict (gate_mode), 不归 research
    rows = [_row("US.CMG", "2026-12-08", 10.0, "strict", erd=None),
            _row("US.NVDA", "2026-12-08", 10.0, "research_momentum"),
            _row("US.AC", "2026-12-08", 10.0, "strict", erd="2026-12-08")]
    out = run_settle(rows)
    assert out["cohort"]["strict_n"] == 2  # CMG + AC
    assert out["cohort"]["research_n"] == 1
    assert out["cohort"]["strict_erd_n"] == 1  # 仅 AC 有 erd (C10 子集)


def test_empty_cohort_no_crash(run_settle):
    out = run_settle([])
    assert out["cohort"]["n_trades"] == 0
    assert out["verdict"] == "KEEP_SAMPLING"
    assert out["three_rows"]["all_net_bps"] == 0.0


def test_x1_never_enters_original_research_cohort(run_settle):
    baseline_rows = [
        _row("US.A", "2026-12-08", 10.0, "research_momentum"),
        _row("US.B", "2026-12-09", 20.0, "research_momentum"),
    ]
    baseline = run_settle(baseline_rows)
    x1 = _row("US.X1", "2026-12-10", 999.0, "research_momentum")
    x1["meta"]["experiment_arm"] = "EXT_X1"
    expanded = run_settle(baseline_rows + [x1])
    assert expanded["cohort"] == baseline["cohort"]
    assert expanded["three_rows"] == baseline["three_rows"]
    assert expanded["arms"] == baseline["arms"]
    assert expanded["sample_gate"] == baseline["sample_gate"]
    assert expanded["x1_excluded"]["n"] == 1
    assert expanded["x1_excluded"]["symbols"] == ["US.X1"]