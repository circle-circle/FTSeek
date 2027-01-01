"""周报资金曲线取收盘快照 (RFC-235): 真值 + 收盘后冻结 (内容 hash 稳定)。

背景: 原实现读 capital_state (当前态单行 UPSERT) → 窗口内恒 1 行 → 期初=期末=最新净值
(变动恒 $0), 且净值每 tick 变 → 周报每 5 分钟推一条【订正版】。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from app.review.weekly_review import WeeklyReviewGenerator
from app.utils.timezone import to_cst


def _cst(et_text: str) -> str:
    """把 ET 墙钟时间转成 capital_state_history 落库用的 CST naive ISO 串。"""
    return to_cst(datetime.fromisoformat(et_text)).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _generator(tmp_path):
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
    gen = object.__new__(WeeklyReviewGenerator)
    gen.db_path = str(db)
    return gen, db


def _insert(db, et_text: str, equity: float, cash: float = 1.0, dd: float = 0.0):
    ts = _cst(et_text)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO capital_state_history "
        "(current_equity, cash, drawdown_pct, water_level, snapshot_time) "
        "VALUES (?, ?, ?, 'green', ?)",
        (equity, cash, dd, ts))
    conn.commit()
    conn.close()


def test_curve_uses_et_close_snapshot_and_ignores_after_hours_drift(tmp_path):
    gen, db = _generator(tmp_path)
    # 12-28: ET 00:30 盘前、15:59 尾盘、16:00:20 收盘回写 (容差内应选中)、
    #        16:05 盘后(超 2 分钟容差)、20:00 盘后漂移 —— 后两条必须被忽略
    _insert(db, "2026-12-28T00:30:00", 950, dd=-0.06)
    _insert(db, "2026-12-28T15:59:00", 999, dd=-0.01)
    _insert(db, "2026-12-28T16:00:20", 1000, dd=-0.01)
    _insert(db, "2026-12-28T16:05:00", 1001, dd=-0.05)
    _insert(db, "2026-12-28T20:00:00", 1300, dd=-0.08)
    # 12-29 ET 16:00:10 收盘
    _insert(db, "2026-12-29T16:00:10", 1010, dd=-0.04)
    _insert(db, "2026-12-29T18:00:00", 1500)
    # 12-30 ET 16:00:15 收盘
    _insert(db, "2026-12-30T16:00:15", 1020, dd=-0.02)
    # 12-31 ET 16:00:25 收盘; 20:00 归 CST 次日但仍属 12-31 ET 盘后 → 忽略
    _insert(db, "2026-12-31T16:00:25", 1030, dd=-0.03)
    _insert(db, "2026-12-31T20:00:00", 1777)
    # 2027-01-01 是美股假日 (元旦): 即使有快照也不得算作交易日
    _insert(db, "2027-01-01T01:00:00", 7777)

    curve = gen._get_weekly_capital_curve("2026-12-28", "2027-01-01")

    assert [p["day"] for p in curve["daily_points"]] == [
        "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"]
    assert [p["equity"] for p in curve["daily_points"]] == [1000, 1010, 1020, 1030]
    assert curve["start_equity"] == 1000
    assert curve["end_equity"] == 1030
    assert curve["weekly_pnl"] == 30.0
    assert curve["weekly_return_pct"] == 3.0
    # 最大回撤 = 最负 (深) 的那条, 不是最浅的 -1%
    assert curve["max_drawdown_pct"] == -4.0

    # 收盘后再写多少盘后快照都不能改变结果 → 周报正文 hash 天然稳定
    _insert(db, "2026-12-31T16:03:00", 5555)
    _insert(db, "2026-12-31T23:59:00", 9999)
    assert gen._get_weekly_capital_curve("2026-12-28", "2027-01-01") == curve


def test_curve_respects_half_day_close_and_holiday(tmp_path):
    gen, db = _generator(tmp_path)
    # 2026-12-24 半日市 13:00 ET 收盘; 13:00:20 落在容差内, 13:05 盘后不得入选
    _insert(db, "2026-12-24T13:00:20", 500)
    _insert(db, "2026-12-24T13:05:00", 600)
    # 2026-12-25 圣诞休市
    _insert(db, "2026-12-25T12:00:00", 999)

    curve = gen._get_weekly_capital_curve("2026-12-21", "2026-12-25")

    assert [p["day"] for p in curve["daily_points"]] == ["2026-12-24"]
    assert curve["daily_points"][0]["equity"] == 500
    assert curve["start_equity"] == curve["end_equity"] == 500
    assert curve["weekly_pnl"] == 0.0


def test_curve_without_history_rows_falls_back_to_note(tmp_path):
    gen, _ = _generator(tmp_path)
    assert gen._get_weekly_capital_curve("2026-12-28", "2027-01-01") == {
        "note": "No capital state for this week"}


def test_close_cutoff_within_grace_boundary(tmp_path):
    """容差边界: 恰好 close+2min 的快照算收盘, 超过一秒不算。"""
    gen, db = _generator(tmp_path)
    # 2026-12-29 16:02:00 ET = close + 2min 整 → 在窗口内
    _insert(db, "2026-12-29T16:02:00", 200)
    _insert(db, "2026-12-29T16:02:01", 900)
    curve = gen._get_weekly_capital_curve("2026-12-29", "2026-12-29")
    assert curve["end_equity"] == 200
