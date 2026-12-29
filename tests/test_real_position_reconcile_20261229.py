"""REAL open_positions 对账回归 (2026-12-29).

生产事实: live 库 open_positions 仅一行 US.MU LONG size=0 / pending_sync,
而 live_position_snapshots 最新 REAL 快照为 US.MU LONG 10 @ 958.5。
根因是 position_sync 跟随 AUTO_TRADE_ACCOUNT=sim + TRADE_ENV=1 写 sim 库,
live 库 REAL open_positions 只有看板手动下单留下的 stub, 无人回灌券商真值。

本文件钉住安全边界:
  · 能按可信快照把 size / direction / avg_entry_price 修到真实数量；
  · 不伪造 entry_time / 成交 / 费用, 不改 owner/SL/TP, 不动 trade_records；
  · 不删除任何历史行；SIM 行冲突只报异常不覆盖；
  · 没有可信快照时不当成空仓 (三态纪律)。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.web_dashboard import live_ledger  # noqa: E402


def _open_positions_ddl() -> str:
    return """
    CREATE TABLE open_positions (
        symbol TEXT PRIMARY KEY,
        direction TEXT NOT NULL,
        size REAL,
        avg_entry_price REAL,
        initial_sl REAL,
        current_sl REAL,
        initial_tp REAL,
        entry_time TEXT,
        strategy_id TEXT,
        updated_at TEXT NOT NULL,
        sync_status TEXT,
        last_sync_at TEXT,
        owner TEXT,
        account_type TEXT,
        is_anomalous INTEGER DEFAULT 0
    )
    """


def _trade_records_ddl() -> str:
    return """
    CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY,
        trade_date TEXT,
        symbol TEXT,
        direction TEXT,
        entry_time TEXT,
        entry_price REAL,
        quantity INTEGER,
        exit_time TEXT,
        exit_price REAL,
        realized_pnl REAL,
        exit_reason TEXT,
        source_type TEXT,
        trade_mode TEXT
    )
    """


@pytest.fixture
def live_db(tmp_path, monkeypatch):
    db = tmp_path / "ftseek_us_live_test.db"
    conn = sqlite3.connect(db)
    conn.execute(_open_positions_ddl())
    conn.execute(_trade_records_ddl())
    conn.commit()
    conn.close()
    live_ledger.ensure_tables(db)
    monkeypatch.setattr(live_ledger, "_db_path", lambda: db)
    return db


def _seed_snapshot(db, day, symbol, qty, cost, *, side="LONG",
                   synced_at="2026-12-28T09:10:05+00:00", market="US"):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO live_position_snapshots (snapshot_date, market, symbol,"
        " stock_name, qty, can_sell_qty, cost_price, cur_price, market_val,"
        " pl_val, pl_ratio, position_side, currency, synced_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (day, market, symbol, "测试", qty, abs(qty), cost, cost, abs(qty) * cost,
         0.0, 0.0, side, "USD", synced_at),
    )
    conn.commit()
    conn.close()


def _seed_production_mu(db):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " initial_sl, current_sl, initial_tp, entry_time, strategy_id, updated_at,"
        " sync_status, last_sync_at, owner, account_type, is_anomalous)"
        " VALUES ('US.MU', 'LONG', 0, 0, 0, 0, 0, '2026-11-02T21:18:38.616748',"
        " '', '2026-11-02T21:18:38.616748', 'pending_sync', NULL, 'manual', 'real', 0)"
    )
    # 生产 live 库 id=8 NVDA / id=12 AAPL 两条 6 月坏行: 必须原样保留, 不得被改写或删除
    conn.execute(
        "INSERT INTO trade_records VALUES (8,'2026-06-15','US.NVDA','LONG',"
        "'2026-06-11T13:20:57.672981',205.17,30,'2026-06-15T21:59:55.748979',"
        "0.0,0.0,'[全平] 手动平仓','MANUAL','live')"
    )
    conn.execute(
        "INSERT INTO trade_records VALUES (12,'2026-06-18','US.AAPL','LONG',"
        "'2026-06-18T12:33:14.963609',0.0,1,'2026-06-23 17:39:53',"
        "0.0,0.0,'GHOST_CLEAN','MANUAL','live')"
    )
    conn.commit()
    conn.close()


def test_repairs_real_mu_from_trusted_snapshot_without_fabricating(tmp_path, monkeypatch):
    db = tmp_path / "live.db"
    conn = sqlite3.connect(db)
    conn.execute(_open_positions_ddl())
    conn.execute(_trade_records_ddl())
    conn.commit()
    conn.close()
    live_ledger.ensure_tables(db)
    monkeypatch.setattr(live_ledger, "_db_path", lambda: db)
    _seed_production_mu(db)
    _seed_snapshot(db, "2026-12-28", "US.MU", 10.0, 958.5)

    r = live_ledger.reconcile_real_open_positions("2026-12-28")
    assert r["status"] == "OK", r
    assert [x["symbol"] for x in r["repaired"]] == ["US.MU"]
    assert r["summary"] == {"repaired": 1, "unchanged": 0, "anomalies": 0}

    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute("SELECT * FROM open_positions WHERE symbol='US.MU'").fetchone())
    trades = conn.execute(
        "SELECT id, symbol, exit_time, exit_price, realized_pnl FROM trade_records "
        "ORDER BY id").fetchall()
    conn.close()

    assert row["size"] == 10.0
    assert row["direction"] == "LONG"
    assert row["avg_entry_price"] == 958.5
    assert row["sync_status"] == "synced"
    assert row["last_sync_at"] == "2026-12-28T09:10:05+00:00", "同步时间取快照观测时刻"
    assert row["updated_at"] == "2026-12-28T09:10:05+00:00"
    # 不得伪造/改写交易时间、归属或止损
    assert row["entry_time"] == "2026-11-02T21:18:38.616748"
    assert row["owner"] == "manual"
    assert row["account_type"] == "real"
    assert row["initial_sl"] == 0 and row["current_sl"] == 0 and row["initial_tp"] == 0
    # 历史坏行与成交记录原样保留, 未新增伪造成交
    assert [(t["id"], t["symbol"], t["exit_time"], t["exit_price"], t["realized_pnl"])
            for t in trades] == [
        (8, "US.NVDA", "2026-06-15T21:59:55.748979", 0.0, 0.0),
        (12, "US.AAPL", "2026-06-23 17:39:53", 0.0, 0.0),
    ]

    # 幂等: 再跑一次不重复写, 状态稳定
    r2 = live_ledger.reconcile_real_open_positions("2026-12-28")
    assert r2["status"] == "OK"
    assert r2["repaired"] == []
    assert r2["unchanged"] == ["US.MU"]


def test_short_direction_and_abs_qty():
    # 纯函数方向推导: 券商空仓可能带负 qty 或 position_side=SHORT
    assert live_ledger._snapshot_symbol_direction({"qty": -3.0, "position_side": "SHORT"}) == "SHORT"
    assert live_ledger._snapshot_symbol_direction({"qty": 3.0, "position_side": "SHORT"}) == "SHORT"
    assert live_ledger._snapshot_symbol_direction({"qty": 3.0, "position_side": "LONG"}) == "LONG"


def test_sim_row_conflict_is_flagged_not_overwritten(live_db):
    conn = sqlite3.connect(live_db)
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " updated_at, sync_status, owner, account_type)"
        " VALUES ('US.ABC','LONG',5,100,'2026-12-27T10:00:00','synced','auto','simulate')"
    )
    conn.commit()
    conn.close()
    _seed_snapshot(live_db, "2026-12-28", "US.ABC", 10.0, 95.0)

    r = live_ledger.reconcile_real_open_positions("2026-12-28")
    assert r["status"] == "ANOMALIES"
    assert r["repaired"] == []
    assert [a["kind"] for a in r["anomalies"]] == ["SIM_ROW_CONFLICT"]

    conn = sqlite3.connect(live_db)
    row = conn.execute(
        "SELECT size, avg_entry_price, account_type, sync_status FROM open_positions "
        "WHERE symbol='US.ABC'").fetchone()
    conn.close()
    assert row == (5.0, 100.0, "simulate", "synced"), "绝不能覆盖 SIM 数据收集仓"


def test_missing_open_positions_row_is_flagged_not_fabricated(live_db):
    _seed_snapshot(live_db, "2026-12-28", "US.NVDA", 10.0, 205.0)
    r = live_ledger.reconcile_real_open_positions("2026-12-28")
    assert r["status"] == "ANOMALIES"
    assert [a["kind"] for a in r["anomalies"]] == ["MISSING_OPEN_POSITION_ROW"]
    conn = sqlite3.connect(live_db)
    assert conn.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0] == 0
    conn.close()


def test_stale_real_row_is_flagged_not_deleted(live_db):
    conn = sqlite3.connect(live_db)
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " updated_at, sync_status, owner, account_type)"
        " VALUES ('US.OLD','LONG',5,100,'2026-12-27T10:00:00','synced','manual','real')"
    )
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " updated_at, sync_status, owner, account_type)"
        " VALUES ('US.GONE','LONG',0,0,'2026-12-27T10:00:00','closed_by_sync','auto','real')"
    )
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " updated_at, sync_status, owner, account_type)"
        " VALUES ('US.MU','LONG',10,958.5,'2026-12-28T09:10:05+00:00','synced','manual','real')"
    )
    conn.commit()
    conn.close()
    _seed_snapshot(live_db, "2026-12-28", "US.MU", 10.0, 958.5)

    r = live_ledger.reconcile_real_open_positions("2026-12-28")
    assert r["status"] == "ANOMALIES"
    assert [(a["kind"], a["symbol"]) for a in r["anomalies"]] == [
        ("NOT_IN_LATEST_SNAPSHOT", "US.OLD")]
    conn = sqlite3.connect(live_db)
    rows = dict(conn.execute("SELECT symbol, size FROM open_positions").fetchall())
    conn.close()
    assert rows == {"US.OLD": 5.0, "US.GONE": 0.0, "US.MU": 10.0}, "历史行保留, 已关闭墓碑不误报"


def test_no_snapshot_does_not_claim_flat_or_write(live_db):
    conn = sqlite3.connect(live_db)
    conn.execute(
        "INSERT INTO open_positions (symbol, direction, size, avg_entry_price,"
        " updated_at, sync_status, owner, account_type)"
        " VALUES ('US.MU','LONG',0,0,'2026-11-02T21:18:38','pending_sync','manual','real')"
    )
    conn.commit()
    conn.close()

    r = live_ledger.reconcile_real_open_positions()
    assert r["status"] == "NO_SNAPSHOT"
    assert r["repaired"] == [] and r["anomalies"] == []
    conn = sqlite3.connect(live_db)
    row = conn.execute("SELECT size, sync_status FROM open_positions WHERE symbol='US.MU'").fetchone()
    conn.close()
    assert row == (0.0, "pending_sync"), "没有快照不得当作空仓/写账本"


def test_dry_run_reports_plan_without_writing(live_db):
    _seed_production_mu(live_db)
    _seed_snapshot(live_db, "2026-12-28", "US.MU", 10.0, 958.5)
    r = live_ledger.reconcile_real_open_positions("2026-12-28", dry_run=True)
    assert r["status"] == "OK" and r["dry_run"] is True
    assert [x["symbol"] for x in r["repaired"]] == ["US.MU"]
    conn = sqlite3.connect(live_db)
    row = conn.execute("SELECT size, sync_status FROM open_positions WHERE symbol='US.MU'").fetchone()
    conn.close()
    assert row == (0.0, "pending_sync"), "dry_run 不得写库"


def test_sync_all_runs_reconcile_only_when_us_snapshot_leg_ok(live_db, monkeypatch):
    _seed_production_mu(live_db)
    _seed_snapshot(live_db, "2026-12-28", "US.MU", 10.0, 958.5)
    monkeypatch.setattr(live_ledger, "sync_deals", lambda days=30: {"status": "OK"})
    monkeypatch.setattr(live_ledger, "sync_round_trips", lambda: {"status": "OK"})
    monkeypatch.setattr(live_ledger, "sync_position_snapshots", lambda snapshot_date=None: {
        "status": "OK", "snapshot_date": "2026-12-29",
        "snapshot_dates": {"HK": "2026-12-29", "US": "2026-12-28"},
        "unavailable_legs": [], "rows_today": 1, "per_market": {"US": 1, "HK": 0},
    })
    out = live_ledger.sync_all(days=7)
    assert out["overall"] == "OK"
    assert out["open_positions_reconcile"]["status"] == "OK"
    conn = sqlite3.connect(live_db)
    size = conn.execute("SELECT size FROM open_positions WHERE symbol='US.MU'").fetchone()[0]
    conn.close()
    assert size == 10.0


def test_sync_all_skips_reconcile_when_us_leg_unavailable(live_db, monkeypatch):
    _seed_production_mu(live_db)
    _seed_snapshot(live_db, "2026-12-28", "US.MU", 10.0, 958.5)
    monkeypatch.setattr(live_ledger, "sync_deals", lambda days=30: {"status": "OK"})
    monkeypatch.setattr(live_ledger, "sync_round_trips", lambda: {"status": "OK"})
    monkeypatch.setattr(live_ledger, "sync_position_snapshots", lambda snapshot_date=None: {
        "status": "PARTIAL", "snapshot_date": "2026-12-29",
        "snapshot_dates": {"HK": "2026-12-29", "US": "2026-12-28"},
        "unavailable_legs": ["US"], "rows_today": 0, "per_market": {"US": -1, "HK": 0},
    })
    out = live_ledger.sync_all(days=7)
    assert out["open_positions_reconcile"]["status"] == "SKIPPED"
    conn = sqlite3.connect(live_db)
    row = conn.execute(
        "SELECT size, sync_status FROM open_positions WHERE symbol='US.MU'").fetchone()
    conn.close()
    assert row == (0.0, "pending_sync"), "US 腿不可达时绝不用旧快照改 open_positions"
