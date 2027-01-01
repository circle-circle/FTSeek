"""RFC-236: capital_state_history 收盘快照共享口径 + 日报/复盘轨迹改接。

背景: capital_state 自 2026-06-21 起是 1 行/env 当前态 UPSERT; 日报历史 as-of 与
复盘「资金轨迹」都把它当时间序列读 → 恒 0/1 行。改走共享 close_snapshots。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from app.review.capital_snapshots import (
    close_snapshots,
    latest_close_snapshot_on_or_before,
)
from app.review.daily_review import DailyReviewGenerator
from app.review.review_orchestrator import RichContextBuilder
from app.utils.timezone import to_cst


def _cst(et_text: str) -> str:
    return to_cst(datetime.fromisoformat(et_text)).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _make_db(tmp_path):
    db = tmp_path / "history.db"
    conn = sqlite3.connect(db)
    conn.execute("""
        CREATE TABLE capital_state_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            initial_capital REAL, current_equity REAL, peak_equity REAL,
            cash REAL, market_value REAL, buying_power REAL,
            drawdown_pct REAL, max_drawdown_pct REAL, water_level TEXT,
            is_locked INTEGER, lock_reason TEXT, last_update TEXT,
            trade_env INTEGER NOT NULL DEFAULT 1, snapshot_time TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()
    return db


def _insert(db, et_text: str, equity: float, *, cash=100.0, bp=200.0,
            dd=-0.01, mdd=-0.05, wl="green"):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO capital_state_history (current_equity, peak_equity, cash, "
        "buying_power, drawdown_pct, max_drawdown_pct, water_level, snapshot_time) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (equity, equity, cash, bp, dd, mdd, wl, _cst(et_text)))
    conn.commit()
    conn.close()


def _query(db):
    def q(sql, params=()):
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        conn.close()
        return rows
    return q


def test_close_snapshots_and_asof(tmp_path):
    db = _make_db(tmp_path)
    _insert(db, "2026-12-28T16:00:20", 1000.0)
    _insert(db, "2026-12-28T20:00:00", 9999.0)   # 盘后漂移不得入选
    _insert(db, "2026-12-29T16:00:10", 1010.0)

    rows = close_snapshots(_query(db), "2026-12-28", "2026-12-29")
    assert [r["day"] for r in rows] == ["2026-12-28", "2026-12-29"]
    assert [r["current_equity"] for r in rows] == [1000.0, 1010.0]

    assert latest_close_snapshot_on_or_before(
        _query(db), "2026-12-29")["current_equity"] == 1010.0
    # 当日无快照 → as-of 回溯到最近交易日
    assert latest_close_snapshot_on_or_before(
        _query(db), "2026-12-30")["current_equity"] == 1010.0
    # 窗口内无任何数据 → None
    assert latest_close_snapshot_on_or_before(
        _query(db), "2026-12-24") is None


def test_daily_capital_state_is_close_snapshot_not_live_row(tmp_path):
    db = _make_db(tmp_path)
    _insert(db, "2026-12-29T16:00:10", 1010.0, cash=55.0, bp=77.0, dd=-0.025, mdd=-0.06)
    gen = object.__new__(DailyReviewGenerator)
    gen.db_path = str(db)

    got = gen._get_capital_state("2026-12-29")
    assert got["current_equity"] == 1010.0
    assert got["cash"] == 55.0 and got["buying_power"] == 77.0
    assert got["drawdown_pct"] == -2.5 and got["max_drawdown_pct"] == -6.0
    assert got["water_level"] == "green"

    # 非交易日/无快照日 as-of 上一个收盘快照
    assert gen._get_capital_state("2026-12-30")["current_equity"] == 1010.0
    # 早于全部历史 → 明确不可用 (不静默挪用最新值)
    miss = gen._get_capital_state("2026-12-24")
    assert miss["data_available"] is False and miss["unavailable"] is True


def test_review_orchestrator_capital_trajectory_uses_history(tmp_path):
    db = _make_db(tmp_path)
    _insert(db, "2026-12-28T16:00:20", 1000.0)
    _insert(db, "2026-12-29T16:00:10", 1010.0)
    _insert(db, "2026-12-30T16:00:15", 1020.0)
    _insert(db, "2026-12-30T20:00:00", 8888.0)
    builder = RichContextBuilder(db_path=str(db))

    traj = builder._build_capital_trajectory("2026-12-30")
    assert [r["day"] for r in traj] == [
        "2026-12-28", "2026-12-29", "2026-12-30"]
    assert [r["current_equity"] for r in traj] == [1000.0, 1010.0, 1020.0]
    # 历史日不再是空轨迹 (旧实现对过去日期恒 [])
    assert len(builder._build_capital_trajectory("2026-12-29")) == 2


def test_trajectory_keeps_last_14_trading_days(tmp_path):
    db = _make_db(tmp_path)
    import datetime as _dt
    day = _dt.date(2026, 11, 2)  # Monday
    added = 0
    while added < 16:
        if day.weekday() < 5:
            _insert(db, f"{day.isoformat()}T16:00:10", 1000.0 + added)
            added += 1
        day += _dt.timedelta(days=1)
    builder = RichContextBuilder(db_path=str(db))
    traj = builder._build_capital_trajectory(day.isoformat())
    assert len(traj) == 14
    assert [r["day"] for r in traj] == sorted(r["day"] for r in traj)
