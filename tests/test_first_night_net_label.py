"""A2 批0 点5 first_night_gate_report 净PnL 标签修复契约 (2026-12-11, DEB-20261211 §2.4/§7).

钉死: 显示层净额=pnl_net优先/毛+费均已知才回算/双缺不冒净单列计数;
判据1/4 的 realized_pnl 门用法冻结不动; 差额=费用合计。
"""
import contextlib
import io
import sqlite3

import pytest

import scripts.first_night_gate_report as fn


@pytest.fixture()
def fixture_db(tmp_path, monkeypatch):
    db = tmp_path / "ftseek_us.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE trade_records (
        symbol TEXT, direction TEXT, realized_pnl REAL, pnl_net REAL, fees_est REAL,
        mfe_pct REAL, mae_pct REAL, holding_hours REAL, quantity REAL,
        exit_reason TEXT, metadata_json TEXT, trade_date TEXT, exit_time TEXT,
        source_type TEXT)""")
    c.execute("CREATE TABLE playbook_instructions (date TEXT, market_regime TEXT)")
    rows = [
        # pnl_net 已知: 直接用
        ("US.A", "LONG", 10.0, 6.0, 4.0, 0.9, -0.2, 3.0, 10, "TP", "{}",
         "2026-12-10", "2026-12-10T10:00:00", "PLAYBOOK_SIM"),
        # pnl_net 缺, 毛+费已知: 回算 20-5=15
        ("US.B", "LONG", 20.0, None, 5.0, 0.9, -0.2, 3.0, 10, "TP", "{}",
         "2026-12-10", "2026-12-10T11:00:00", "PLAYBOOK_SIM"),
        # 双缺: 不可算, 不冒净, 单列计数
        ("US.C", "LONG", 30.0, None, None, 0.9, -0.2, 3.0, 10, "TIME_EXIT", "{}",
         "2026-12-10", "2026-12-10T12:00:00", "PLAYBOOK_SIM"),
    ]
    c.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    c.execute("INSERT INTO playbook_instructions VALUES ('2026-12-10','trending')")
    c.commit()
    c.close()
    monkeypatch.setattr(fn, "DB", db)
    monkeypatch.setattr(fn, "TELEMETRY", tmp_path / "no_telemetry.jsonl")
    return db


def _run(monkeypatch, day="2026-12-10"):
    monkeypatch.setattr("sys.argv", ["first_night_gate_report.py", day])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn.main()
    return rc, buf.getvalue()


def test_header_net_caliber_and_unknown_not_gross_as_net(fixture_db, monkeypatch):
    rc, out = _run(monkeypatch)
    assert rc == 0
    hdr = next(l for l in out.splitlines() if l.startswith("当日平仓"))
    # 6 + 15 = 21 (第三笔双缺不计入, 毛额 30 不得冒充)
    assert "净PnL +21.0" in hdr
    assert "另1笔净额不可算未计入" in hdr


def test_gate_criteria_frozen_on_gross(fixture_db, monkeypatch):
    rc, out = _run(monkeypatch)
    # 判据4 TIME_EXIT 桶仍用毛额 30 (门判据冻结, 不随显示层改)
    te_line = next(l for l in out.splitlines() if "[判据4]" in l)
    assert "+30.0" in te_line


def test_all_measurable_delta_equals_fees(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE trade_records (
        symbol TEXT, direction TEXT, realized_pnl REAL, pnl_net REAL, fees_est REAL,
        mfe_pct REAL, mae_pct REAL, holding_hours REAL, quantity REAL,
        exit_reason TEXT, metadata_json TEXT, trade_date TEXT, exit_time TEXT,
        source_type TEXT)""")
    c.execute("CREATE TABLE playbook_instructions (date TEXT, market_regime TEXT)")
    c.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        ("US.A", "LONG", 10.0, None, 4.0, 0.9, -0.2, 3.0, 10, "TP", "{}",
         "2026-12-10", "2026-12-10T10:00:00", "PLAYBOOK_SIM"),
        ("US.B", "LONG", 20.0, None, 5.0, 0.9, -0.2, 3.0, 10, "TP", "{}",
         "2026-12-10", "2026-12-10T11:00:00", "PLAYBOOK_SIM"),
    ])
    c.commit(); c.close()
    monkeypatch.setattr(fn, "DB", db)
    monkeypatch.setattr(fn, "TELEMETRY", tmp_path / "no.jsonl")
    rc, out = _run(monkeypatch)
    hdr = next(l for l in out.splitlines() if l.startswith("当日平仓"))
    # 毛 30 - 费 9 = 净 21; 差额恰为费用合计
    assert "净PnL +21.0" in hdr
    assert "不可算" not in hdr