"""A3-E2 写侧无损压缩契约 (2026-12-11, DEB-20261211-arch-batch §3.1/§9).

钉死: roundtrip 无损/幂等/空串/payload_hash 对原文不变 (dedup 基座)/ legacy 无前缀
fail-open/ env 回滚开关/回填双向+坏哈希跳过不死循环。
"""
import hashlib
import sqlite3
from unittest.mock import patch

import pytest

from app.event_stream.models import RawEvent
from app.event_stream.store import EventStore, decode_artifact, encode_artifact


def _raw(body="整份响应体" * 50, phash=None):
    return RawEvent(
        raw_id="r1", source_id="GOOGLE_NEWS_RSS", source_tier="T2",
        source_url="u", source_published_at=None,
        fetched_at="2026-12-11T00:00:00+00:00",
        payload_hash=phash or hashlib.sha256(body.encode()).hexdigest(),
        raw_artifact=body, parse_status="PARSED")


def test_roundtrip_and_idempotent():
    body = "中文 response body <xml>&amp; " * 100
    enc = encode_artifact(body)
    assert enc.startswith("z64:")
    assert decode_artifact(enc) == body
    assert encode_artifact(enc) == enc  # 幂等
    assert len(enc) < len(body)  # 重复文本压缩有效


def test_empty_and_legacy_passthrough():
    assert encode_artifact("") == ""
    assert decode_artifact("") == ""
    assert decode_artifact("legacy plain text") == "legacy plain text"


def test_append_stores_compressed_hash_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("EVENT_STREAM_COMPRESS", raising=False)
    store = EventStore(path=tmp_path / "es.db")
    body = "full response " * 200
    raw = _raw(body)
    assert store.append_raw_event(raw) is True
    conn = sqlite3.connect(str(tmp_path / "es.db"))
    stored, phash = conn.execute(
        "SELECT raw_artifact, payload_hash FROM raw_events WHERE raw_id='r1'").fetchone()
    conn.close()
    assert stored.startswith("z64:")
    assert decode_artifact(stored) == body
    assert phash == hashlib.sha256(body.encode()).hexdigest()  # dedup 基座不动
    assert store.append_raw_event(raw) is False  # raw_id 幂等拒重


def test_env_kill_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT_STREAM_COMPRESS", "0")
    store = EventStore(path=tmp_path / "es.db")
    store.append_raw_event(_raw("plain body"))
    conn = sqlite3.connect(str(tmp_path / "es.db"))
    stored = conn.execute("SELECT raw_artifact FROM raw_events").fetchone()[0]
    conn.close()
    assert stored == "plain body"


def test_env_kill_switch_skips_z64_probe_and_warning(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("EVENT_STREAM_COMPRESS", "0")
    body = "z64: this is plain text"
    with patch("app.event_stream.store.decode_artifact", side_effect=AssertionError("不得 probe")):
        assert encode_artifact(body) == body
    assert not caplog.records


@pytest.fixture()
def backfill_db(tmp_path, monkeypatch):
    import scripts.event_stream_compress_backfill as bf
    db = tmp_path / "es.db"
    conn = sqlite3.connect(str(db))
    conn.execute("""CREATE TABLE raw_events (
        raw_id TEXT PRIMARY KEY, source_id TEXT, source_tier TEXT,
        source_url TEXT, source_published_at TEXT, fetched_at TEXT,
        payload_hash TEXT, raw_artifact TEXT NOT NULL, parse_status TEXT, error TEXT)""")
    good = "good body " * 100
    bad_hash_body = "hash mismatch body"
    rows = [
        ("r-good", hashlib.sha256(good.encode()).hexdigest(), good),
        ("r-good-trunc", hashlib.sha256(good.encode()).hexdigest()[:20], good),
        ("r-badhash", "0" * 64, bad_hash_body),
        ("r-empty", "", ""),
    ]
    for rid, ph, body in rows:
        conn.execute("INSERT INTO raw_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (rid, "S", "t", "u", None,
                      "2026-12-11T00:00:00+00:00", ph, body, "PARSED", ""))
    conn.commit()
    conn.close()
    monkeypatch.setattr(bf, "DB", db)
    return bf, db


def test_backfill_compress_verify_and_skip_bad_hash(backfill_db):
    bf, db = backfill_db
    out = bf.run(decompress=False, dry_run=False, limit=0, batch_size=2)
    assert out["converted"] == 2          # good + trunc
    assert out["skipped_hash"] == 1       # badhash 跳过不写
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    conn.close()
    assert rows["r-good"].startswith("z64:")
    assert rows["r-badhash"] == "hash mismatch body"  # 未动
    assert rows["r-empty"] == ""
    # 幂等重跑: 无新候选
    out2 = bf.run(decompress=False, dry_run=False, limit=0, batch_size=2)
    assert out2["converted"] == 0 and out2["skipped_hash"] == 1


def test_backfill_decompress_rollback(backfill_db):
    bf, db = backfill_db
    bf.run(decompress=False, dry_run=False, limit=0, batch_size=2)
    out = bf.run(decompress=True, dry_run=False, limit=0, batch_size=2)
    assert out["converted"] == 2
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    conn.close()
    assert rows["r-good"] == "good body " * 100  # 无损还原
    assert not rows["r-good"].startswith("z64:")


def test_backfill_dry_run_zero_write(backfill_db):
    bf, db = backfill_db
    out = bf.run(decompress=False, dry_run=True, limit=0, batch_size=10)
    assert out["converted"] > 0
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT raw_id, raw_artifact FROM raw_events").fetchall())
    conn.close()
    assert not rows["r-good"].startswith("z64:")  # 零写入

# ── kimi 审查反例回归 (2026-12-11) ──────────────────────────────────────────

def test_plaintext_starting_with_z64_prefix_not_misjudged():
    """kimi a: 明文恰以 z64: 开头不得误判已压缩 (原实现解码报错)."""
    body = "z64: this is plain text, not compressed"
    enc = encode_artifact(body)
    assert enc != body and enc.startswith("z64:")
    assert decode_artifact(enc) == body


def test_backfill_latin1_hash_fallback(backfill_db):
    """kimi b: 源对 bytes 哈希而 text 经 ISO-8859-1 解码 — latin-1 校验防误跳."""
    bf, db = backfill_db
    body = "caf\xe9 r\xe9sum\xe9"  # latin-1 可编码, utf-8 哈希不同
    ph = hashlib.sha256(body.encode("latin-1")).hexdigest()
    conn = sqlite3.connect(str(db))
    conn.execute("INSERT INTO raw_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                 ("r-latin", "S", "t", "u", None, "2026-12-11T00:00:00+00:00",
                  ph, body, "PARSED", ""))
    conn.commit()
    conn.close()
    out = bf.run(decompress=False, dry_run=False, limit=0, batch_size=50)
    assert out["skipped_hash"] == 1  # 仅原 badhash 行
    conn = sqlite3.connect(str(db))
    stored = conn.execute("SELECT raw_artifact FROM raw_events WHERE raw_id='r-latin'").fetchone()[0]
    conn.close()
    assert stored.startswith("z64:") and decode_artifact(stored) == body


def test_backfill_limit_exact(backfill_db):
    """kimi c: limit 精确到行 (原 limit=1 实转整批).
    keyset 序: r-badhash(跳过) → r-good(转换); limit=2 恰处理 2 行."""
    bf, _ = backfill_db
    out = bf.run(decompress=False, dry_run=False, limit=2, batch_size=200)
    assert out["converted"] == 1 and out["skipped_hash"] == 1


def test_backfill_kill_switch_noop_not_converted(backfill_db, monkeypatch):
    """kimi c: EVENT_STREAM_COMPRESS=0 时 no-op 不得计 converted/不得 UPDATE."""
    bf, db = backfill_db
    monkeypatch.setenv("EVENT_STREAM_COMPRESS", "0")
    out = bf.run(decompress=False, dry_run=False, limit=0, batch_size=50)
    assert out["converted"] == 0 and out["skipped_noop"] >= 2
    conn = sqlite3.connect(str(db))
    stored = conn.execute("SELECT raw_artifact FROM raw_events WHERE raw_id='r-good'").fetchone()[0]
    conn.close()
    assert stored == "good body " * 100  # 未动
