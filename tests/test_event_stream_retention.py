"""event_stream 保留窗治理的契约测试 (2026-10-15; NOT NULL schema 修复 2026-10-17).

钉死: ①老行 artifact 清空但行保留 (dedup 基座不动) ②新行不动
③canonical_events 不动 ④dry-run 零写入 ⑤生产 `TEXT NOT NULL` schema 下可执行
(原实现置 NULL ⇒ IntegrityError, 每轮清理静默失败)。
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import scripts.event_stream_retention as ret


def _mk_db(path):
    conn = sqlite3.connect(str(path))
    # 与 app/event_stream/store.py 的生产 schema 同约束 — 正是旧实现踩雷处
    conn.execute("""CREATE TABLE raw_events (
        raw_id TEXT PRIMARY KEY, source_id TEXT, source_tier TEXT,
        source_url TEXT, source_published_at TEXT, fetched_at TEXT,
        payload_hash TEXT, raw_artifact TEXT NOT NULL, parse_status TEXT, error TEXT)""")
    conn.execute("""CREATE TABLE canonical_events (
        event_id TEXT PRIMARY KEY, payload TEXT, first_seen_at TEXT)""")
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    new = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    conn.execute("INSERT INTO raw_events VALUES ('r-old','S','t','u','p',?, 'h','BODY_OLD','ok','')", (old,))
    conn.execute("INSERT INTO raw_events VALUES ('r-new','S','t','u','p',?, 'h','BODY_NEW','ok','')", (new,))
    conn.execute("INSERT INTO raw_events VALUES ('r-empty','S','t','u','p',?, 'h','','ok','')", (old,))
    conn.execute("INSERT INTO canonical_events VALUES ('c1','keepme',NULL)")
    conn.commit()
    conn.close()


def test_old_artifact_cleared_rows_kept(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(days=14)
    assert out["rows_to_null"] == 1 and out["nulled"] == 1
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    assert rows["r-old"] == ""              # 老行清空 (NOT NULL 列只能置空串)
    assert rows["r-new"] == "BODY_NEW"      # 新行不动
    assert rows["r-empty"] == ""            # 已清过的行不重复计数/写入
    assert len(rows) == 3                   # 行全保留 (dedup 基座)
    assert conn.execute("SELECT payload FROM canonical_events").fetchone()[0] == "keepme"
    conn.close()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(days=14, dry_run=True)
    assert out["rows_to_null"] == 1 and "nulled" not in out
    conn = sqlite3.connect(str(db))
    assert conn.execute(
        "SELECT raw_artifact FROM raw_events WHERE raw_id='r-old'").fetchone()[0] == "BODY_OLD"
    assert "idx_raw_events_fetched_at" not in {
        row[1] for row in conn.execute("PRAGMA index_list(raw_events)")}
    conn.close()


def test_retention_creates_fetched_at_index_only_when_writing(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_db(db)
    monkeypatch.setattr(ret, "DB", db)
    ret.clean(days=14)
    conn = sqlite3.connect(str(db))
    names = {row[1] for row in conn.execute("PRAGMA index_list(raw_events)")}
    assert "idx_raw_events_fetched_at" in names
    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT raw_id FROM raw_events WHERE fetched_at < '2000-01-01'").fetchall()
    assert any("SEARCH raw_events" in row[-1] for row in plan)
    conn.close()


def test_clean_is_idempotent_on_not_null_schema(tmp_path, monkeypatch):
    """第二轮不得再命中 (也即旧实现第一轮就会 IntegrityError、清零从未发生)。"""
    db = tmp_path / "es.db"
    _mk_db(db)
    monkeypatch.setattr(ret, "DB", db)
    assert ret.clean(days=14)["nulled"] == 1
    assert ret.clean(days=14)["rows_to_null"] == 0


# ── A3-E1 分源短窗 (2026-12-11, DEB-20261211-arch-batch §3.1/§9) ──────────────

def _mk_source_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE raw_events (
        raw_id TEXT PRIMARY KEY, source_id TEXT, source_tier TEXT,
        source_url TEXT, source_published_at TEXT, fetched_at TEXT,
        payload_hash TEXT, raw_artifact TEXT NOT NULL, parse_status TEXT, error TEXT)""")
    conn.execute("CREATE TABLE canonical_events (event_id TEXT PRIMARY KEY, payload TEXT, first_seen_at TEXT)")
    now = datetime.now(timezone.utc)
    rows = [
        ("g-5d", "GOOGLE_NEWS_RSS", 5, "G_BODY_5D"),   # 超 3d 窗 → 清
        ("g-2d", "GOOGLE_NEWS_RSS", 2, "G_BODY_2D"),   # 3d 窗内 → 留
        ("o-5d", "FINNHUB_NEWS", 5, "O_BODY_5D"),      # 非 GOOGLE 14d 窗内 → 留
        ("o-20d", "FINNHUB_NEWS", 20, "O_BODY_20D"),   # 超 14d → 清
    ]
    for rid, src, age, body in rows:
        ts = (now - timedelta(days=age)).isoformat()
        conn.execute("INSERT INTO raw_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (rid, src, "t", "u", "p", ts, "h", body, "ok", ""))
    conn.commit()
    conn.close()


def test_e1_google_short_window_other_sources_unchanged(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_source_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(days=14)
    assert out["rows_to_null"] == 2 and out["nulled"] == 2
    assert out["google_rss_days"] == 3
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    assert rows["g-5d"] == "" and rows["o-20d"] == ""
    assert rows["g-2d"] == "G_BODY_2D" and rows["o-5d"] == "O_BODY_5D"
    assert len(rows) == 4  # 行全保留 (dedup 基座)
    conn.close()


def test_e1_shorter_days_override_wins(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_source_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(days=1)
    assert out["google_rss_days"] == 1  # min(3, 1)
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    assert rows["g-2d"] == "" and rows["o-5d"] == ""  # 全部超 1d 窗
    conn.close()


def test_e1_dry_run_zero_write(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_source_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(days=14, dry_run=True)
    assert out["rows_to_null"] == 2 and "nulled" not in out
    conn = sqlite3.connect(str(db))
    assert conn.execute(
        "SELECT raw_artifact FROM raw_events WHERE raw_id='g-5d'").fetchone()[0] == "G_BODY_5D"
    conn.close()


# ── B2/S5 canonical 400 天保留（2027-01-01） ─────────────────────────────

def _mk_canonical_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE raw_events (
        raw_id TEXT PRIMARY KEY, source_id TEXT, source_tier TEXT,
        source_url TEXT, source_published_at TEXT, fetched_at TEXT,
        payload_hash TEXT, raw_artifact TEXT NOT NULL, parse_status TEXT, error TEXT)""")
    conn.execute("""CREATE TABLE canonical_events (
        event_id TEXT PRIMARY KEY, first_seen_at TEXT, status TEXT)""")
    now = datetime.now(timezone.utc)
    rows = [
        ("old", now - timedelta(days=401), "UNVERIFIED"),
        ("recent", now - timedelta(days=399), "UNVERIFIED"),
        ("missing-time", None, "UNVERIFIED"),
    ]
    for event_id, seen_at, status in rows:
        conn.execute(
            "INSERT INTO canonical_events VALUES (?,?,?)",
            (event_id, seen_at.isoformat() if seen_at else None, status),
        )
    conn.commit()
    conn.close()


def test_canonical_400_day_retention_is_time_only_and_preserves_missing_time(
        tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_canonical_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean()
    assert out["canonical_days"] == 400
    assert out["canonical_rows_to_delete"] == 1
    assert out["canonical_deleted"] == 1
    conn = sqlite3.connect(str(db))
    remaining = {row[0] for row in conn.execute("SELECT event_id FROM canonical_events")}
    assert remaining == {"recent", "missing-time"}
    conn.close()
    # 幂等：第二轮不再删除；raw 无命中也不能提前 return 跳过 canonical 清理。
    assert ret.clean()["canonical_rows_to_delete"] == 0


def test_canonical_dry_run_is_zero_write(tmp_path, monkeypatch):
    db = tmp_path / "es.db"
    _mk_canonical_db(db)
    monkeypatch.setattr(ret, "DB", db)
    out = ret.clean(dry_run=True)
    assert out["canonical_rows_to_delete"] == 1
    assert "canonical_deleted" not in out
    conn = sqlite3.connect(str(db))
    assert conn.execute("SELECT COUNT(*) FROM canonical_events").fetchone()[0] == 3
    conn.close()
