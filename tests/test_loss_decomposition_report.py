"""损耗分解报告契约测试 (RFC-239)。

钉：只读口径、DA/EXT 分源、exclusion_reason 剔除、最大亏损桶的
「入场偏移 vs 持有路径 vs 费用」分解、计划价 join 身份校验、日聚类字段存在。
"""
import json
import sqlite3

from scripts.loss_decomposition_report import run

_TRADE_COLS = """
id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
quantity REAL, realized_pnl REAL, fees_est REAL, pnl_net REAL,
fees_source TEXT, exit_reason TEXT, holding_hours REAL, mfe_pct REAL,
mae_pct REAL, decision_id TEXT, metadata_json TEXT, data_quality TEXT,
source_type TEXT
"""


def _trade(i, *, date="2026-12-30", symbol="US.A", direction="LONG", decision="DA-1",
           entry=100.0, exit_=95.0, qty=10, gross=-50.0, fees=4.0, net=-54.0,
           reason="OVERNIGHT_GAP_STOP", mfe=0.1, inst=None, excluded=""):
    meta = {}
    if inst is not None:
        meta["playbook_instruction_id"] = inst
    if excluded:
        meta["exclusion_reason"] = excluded
    return (i, date, symbol, direction, f"{date}T09:45:00-05:00", f"{date}T15:00:00-05:00",
            entry, exit_, qty, gross, fees, net, "est", reason, 5.0, mfe, -6.0,
            decision, json.dumps(meta), "clean", "PLAYBOOK_SIM")


def _mkdb(tmp_path, trades, instructions=()):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(f"CREATE TABLE trade_records ({_TRADE_COLS})")
    conn.execute("""CREATE TABLE playbook_instructions (
        id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT,
        entry_price REAL, stop_loss REAL, take_profit REAL, risk_reward REAL,
        raw_instruction_json TEXT)""")
    conn.executemany("INSERT INTO trade_records VALUES (%s)" % ",".join("?" * 21), trades)
    conn.executemany("INSERT INTO playbook_instructions VALUES (?,?,?,?,?,?,?,?,?)", instructions)
    conn.commit()
    conn.close()
    return db


def test_decomposition_and_identity(tmp_path):
    plan = json.dumps({"planned_entry": 99.0})
    db = _mkdb(
        tmp_path,
        [
            # 计划 99、成交 100 ⇒ 不利偏移 1 美元/股 × 10 = 10；若按计划价成交，毛亏少 10 ⇒ -40
            _trade(1, inst=7),
            _trade(2, symbol="US.B", decision="EXT-2", reason="TRAIL", gross=20.0,
                   net=16.0, exit_=102.0, mfe=1.0),
            _trade(3, symbol="US.C", decision="DA-3", excluded="first_run_test"),
        ],
        [(7, "2026-12-30", "US.A", "BUY", 99.0, 95.0, 110.0, 1.5, plan)],
    )
    out = run(db, days=90)
    assert out["window"]["n"] == 2            # 剔除首跑批
    assert out["window"]["excluded_n"] == 1
    assert out["by_source"]["DA"]["n"] == 1
    assert out["by_source"]["EXT"]["n"] == 1
    assert out["largest_exit_decomp"]["exit_reason"] == "OVERNIGHT_GAP_STOP"
    matched = out["largest_exit_decomp"]["matched_planned"]
    assert matched["entry_offset_cost"] == 10.0
    assert matched["gross_at_plan"] == -40.0
    assert matched["coverage_pct"] == 100.0
    assert out["join_coverage"]["EXT"]["planned_n"] == 0   # EXT 不写指令表，不是缺数
    assert out["overall"]["days"] == 1
    assert "mde80_bps" in out["overall"]


def test_direction_mismatch_not_used_for_plan_geometry(tmp_path):
    plan = json.dumps({"planned_entry": 99.0})
    db = _mkdb(
        tmp_path,
        [_trade(1, inst=7)],
        [(7, "2026-12-30", "US.A", "SELL_SHORT", 99.0, 95.0, 110.0, 1.5, plan)],
    )
    out = run(db, days=90)
    assert out["join_coverage"]["ALL"]["joined_n"] == 1
    assert out["join_coverage"]["ALL"]["identity_ok_n"] == 0
    assert out["largest_exit_decomp"]["matched_planned"]["n"] == 0


def test_empty_window_returns_null_stats(tmp_path):
    db = _mkdb(tmp_path, [])
    out = run(db, days=90)
    assert out["window"]["n"] == 0
    assert out["overall"]["net"] is None
    assert out["overall"]["n"] == 0


def test_net_unknown_rows_are_disclosed_not_dropped_silently(tmp_path):
    db = _mkdb(tmp_path, [
        _trade(1),
        _trade(2, symbol="US.B", decision="EXT-2", net=None, gross=100.0, fees=None),
    ])
    out = run(db, days=90)
    assert out["overall"]["n"] == 2
    assert out["overall"]["known_net_n"] == 1
    assert out["overall"]["net_missing_n"] == 1
    assert out["overall"]["net_unknown_gross_sum"] == 100.0
    assert out["overall"]["net_unknown_notional"] == 1000.0


def test_zero_notional_bucket_does_not_divide_by_zero(tmp_path):
    db = _mkdb(tmp_path, [_trade(1, entry=0.0, qty=0, gross=0.0, fees=0.0, net=0.0)])
    out = run(db, days=90)
    assert out["window"]["n"] == 1
    for bucket in out["notional_bins"].values():
        assert bucket["roundtrip_min_commission_bps"] is None or bucket["roundtrip_min_commission_bps"] > 0
