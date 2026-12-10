"""A2 批0 perf_where 组合入口契约 (2026-12-11, DEB-20261211-arch-batch §2.2/§2.4).

钉死: era+A9 组合顺序/缺列 fail-open/JOIN alias 限定/合成库零差与排除生效。
okr_status 点1 迁移的冻结快照 5 查询零差对拍见 DEB 凭据 (双跑 JSON 除时间戳全等)。
"""
import sqlite3

import pytest

from app.core.db_utils import a9_clean_where, era_clean_where, perf_where


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("""CREATE TABLE trade_records (
        id INTEGER, trade_date TEXT, data_quality TEXT, source_type TEXT,
        metadata_json TEXT, pnl_net REAL, realized_pnl REAL)""")
    yield c
    c.close()


def test_combination_is_era_plus_a9(conn):
    assert perf_where(conn) == era_clean_where(conn) + a9_clean_where(conn)
    assert perf_where(conn).startswith("AND ")


def test_fail_open_missing_columns(conn):
    c2 = sqlite3.connect(":memory:")
    c2.execute("CREATE TABLE trade_records (id INTEGER)")
    assert perf_where(c2) == ""
    c2.execute("ALTER TABLE trade_records ADD COLUMN trade_date TEXT")
    c2.execute("ALTER TABLE trade_records ADD COLUMN data_quality TEXT")
    c2.execute("ALTER TABLE trade_records ADD COLUMN source_type TEXT")
    assert perf_where(c2) == era_clean_where(c2)  # a9 缺 metadata_json → 空
    c2.close()


def test_alias_qualifies_all_columns(conn):
    pw = perf_where(conn, alias="tr")
    assert "tr.trade_date" in pw and "tr.data_quality" in pw
    assert "tr.source_type" in pw and "tr.metadata_json" in pw
    import re
    for col in ("trade_date", "data_quality", "source_type", "metadata_json"):
        for m in re.finditer(col, pw):
            assert pw[m.start() - 3:m.start()] == "tr.", (col, m.start(), pw)


def test_synthetic_zero_diff_and_exclusion(conn):
    rows = [
        (1, "2026-11-20", "clean", "PLAYBOOK_SIM", "{}", 6.0, 10.0),
        (2, "2026-11-21", "clean", "PLAYBOOK_SIM", "{}", -4.0, -2.0),
        (3, "2026-11-22", "clean", "PLAYBOOK_SIM",
         '{"exclusion_reason": "first_run_test_2026-09-17"}', 100.0, 100.0),
        (4, "2026-06-01", "clean", "PLAYBOOK_SIM", "{}", 50.0, 50.0),  # era 外
    ]
    conn.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?)", rows)
    base = "SELECT COUNT(*), SUM(COALESCE(pnl_net, realized_pnl)) FROM trade_records WHERE trade_date >= '2026-11-01'"
    a = conn.execute(base).fetchone()
    b = conn.execute(base + " " + perf_where(conn)).fetchone()
    assert a == (3, 102.0)  # 含污染/含测试批
    assert b == (2, 2.0)    # A9 剔测试批, era 剔 6 月行
    # 窗内无被剔行时零差
    conn.execute("DELETE FROM trade_records WHERE id IN (3,4)")
    assert conn.execute(base).fetchone() == conn.execute(base + " " + perf_where(conn)).fetchone()