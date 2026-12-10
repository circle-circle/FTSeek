"""A2 批0 点3 RichContextBuilder._build_performance_trend era+A9 谓词契约.

(2026-12-11, DEB-20261211-arch-batch §2.4/§7.4)
钉死: 当前窗干净行零差; A9 测试批/era 前行被剔; 缺列 fail-open 不崩。
生产日参数 120 复盘日零差核验与历史重跑差异见 DEB §7.4。
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.review.review_orchestrator import RichContextBuilder


@pytest.fixture()
def builder(tmp_path):
    db = tmp_path / "rich.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE trade_records (
        id INTEGER, trade_date TEXT, exit_time TEXT, exit_reason TEXT,
        pnl_net REAL, realized_pnl REAL, pnl_pct REAL,
        data_quality TEXT, source_type TEXT, metadata_json TEXT)""")
    day = "2026-12-10"
    rows = [
        (1, day, f"{day}T10:00:00", "TP", 6.0, 10.0, 0.6, "clean", "PLAYBOOK_SIM", "{}"),
        (2, day, f"{day}T11:00:00", "SL", -4.0, -2.0, -0.4, "clean", "PLAYBOOK_SIM", "{}"),
        # A9 测试批 → 剔
        (3, day, f"{day}T12:00:00", "TP", 100.0, 100.0, 1.0, "clean", "PLAYBOOK_SIM",
         '{"exclusion_reason": "first_run_test_2026-09-17"}'),
        # data_quality 脏 → 剔
        (4, day, f"{day}T13:00:00", "TP", 50.0, 50.0, 0.5, "suspect", "PLAYBOOK_SIM", "{}"),
        # POSITION_SYNC → 剔
        (5, day, f"{day}T14:00:00", "TP", 30.0, 30.0, 0.3, "clean", "POSITION_SYNC", "{}"),
    ]
    c.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()
    return RichContextBuilder(db_path=str(db))


def test_current_window_clean_rows_unchanged_polluted_excluded(builder):
    trend = builder._build_performance_trend("2026-12-10")
    assert len(trend) == 1
    d = trend[0]
    assert d["date"] == "2026-12-10"
    assert d["trades"] == 2          # 仅干净两笔
    assert d["total_pnl"] == 2.0     # 6 + (-4), 测试批/脏行/SYNC 不入
    assert d["win_rate"] == 0.5


def test_missing_columns_fail_open(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE trade_records (
        id INTEGER, trade_date TEXT, exit_time TEXT, exit_reason TEXT,
        pnl_net REAL, realized_pnl REAL, pnl_pct REAL)""")
    c.execute("INSERT INTO trade_records VALUES (1,'2026-12-10','2026-12-10T10:00:00','TP',6.0,10.0,0.6)")
    c.commit()
    c.close()
    b = RichContextBuilder(db_path=str(db))
    trend = b._build_performance_trend("2026-12-10")  # 不得抛 no such column
    assert len(trend) == 1 and trend[0]["trades"] == 1


def test_probe_connection_closed_on_perf_where_error(builder, monkeypatch):
    """kimi 审查低危修复钉死: perf_where 异常时 probe 连接必须关闭且 fail-open."""
    import app.core.db_utils as du
    import app.review.review_orchestrator as ro

    def _boom(conn):
        raise RuntimeError("probe boom")
    monkeypatch.setattr(du, "perf_where", _boom)
    closed = []
    real_connect = ro.sqlite3.connect

    class _ConnProxy:
        def __init__(self, c):
            object.__setattr__(self, "_c", c)
        def __getattr__(self, n):
            return getattr(self._c, n)
        def __setattr__(self, n, v):
            setattr(self._c, n, v)
        def close(self):
            closed.append(True)
            self._c.close()

    def tracked(*a, **k):
        return _ConnProxy(real_connect(*a, **k))
    monkeypatch.setattr(ro.sqlite3, "connect", tracked)
    trend = builder._build_performance_trend("2026-12-10")
    assert closed, "probe 连接未关闭"
    assert trend[0]["trades"] == 5  # fail-open: 无谓词, 全行计入