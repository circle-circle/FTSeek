"""position_sync queued-trim 最终 owner 复核；SQLite 钉住实际临时文件。"""
from __future__ import annotations

import sqlite3

from app.core import position_sync as ps


def _db(path, rows):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE open_positions (symbol TEXT, trader_type TEXT, owner TEXT)"
        )
        conn.executemany("INSERT INTO open_positions VALUES (?,?,?)", rows)


def _sync():
    return ps.USPositionSync.__new__(ps.USPositionSync)


class _Config:
    def __init__(self, manual=(), error=None):
        self.manual = manual
        self.error = error

    def get(self, key, default=None):
        if self.error is not None:
            raise self.error
        assert key == "risk.self_managed_symbols"
        return self.manual


def _manual_config(monkeypatch, symbols=(), error=None):
    monkeypatch.setattr(
        "app.core.config_container.get_config", lambda: _Config(symbols, error)
    )


def test_queued_trims_recheck_playbook_manual_and_unknown(monkeypatch, tmp_path):
    db = tmp_path / "trim-owner.db"
    _db(
        db,
        [
            ("US.PB", "AUTO", "auto"),
            ("US.MANUAL", "MANUAL", "manual"),
            ("US.LEGACY", "AUTO", "auto"),
            ("US.UNKNOWN", None, None),
        ],
    )
    monkeypatch.setattr(ps, "_get_db_path", lambda: str(db))
    _manual_config(monkeypatch)
    monkeypatch.setattr(
        "app.playbook.pipeline.is_playbook_open_position",
        lambda symbol: symbol == "US.PB",
    )
    trims = {
        symbol: {"shares": 1, "direction": "LONG", "reason": "test"}
        for symbol in ("US.PB", "US.MANUAL", "US.LEGACY", "US.UNKNOWN", "US.MISSING")
    }

    allowed = _sync()._filter_trim_execution_ownership(trims)

    assert set(allowed) == {"US.LEGACY"}


def test_watchlist_manual_is_excluded_even_with_auto_row(monkeypatch, tmp_path):
    db = tmp_path / "trim-watchlist.db"
    _db(db, [("US.WATCH", "AUTO", "auto")])
    monkeypatch.setattr(ps, "_get_db_path", lambda: str(db))
    _manual_config(monkeypatch, {"US.WATCH"})
    monkeypatch.setattr(
        "app.playbook.pipeline.is_playbook_open_position", lambda symbol: False
    )

    allowed = _sync()._filter_trim_execution_ownership(
        {"US.WATCH": {"shares": 1, "direction": "LONG"}}
    )

    assert allowed == {}


def test_owner_query_failure_fails_closed(monkeypatch, tmp_path):
    db = tmp_path / "trim-no-schema.db"
    sqlite3.connect(db).close()
    monkeypatch.setattr(ps, "_get_db_path", lambda: str(db))
    _manual_config(monkeypatch)
    monkeypatch.setattr(
        "app.playbook.pipeline.is_playbook_open_position", lambda symbol: False
    )

    allowed = _sync()._filter_trim_execution_ownership(
        {"US.LEGACY": {"shares": 1, "direction": "LONG"}}
    )

    assert allowed == {}


def test_explicit_unknown_and_ext_owner_are_not_legacy(monkeypatch, tmp_path):
    db = tmp_path / "trim-explicit-unknown.db"
    _db(
        db,
        [
            ("US.UNKNOWN", "AUTO", "unknown"),
            ("US.BOGUS", "bogus", ""),
            ("US.EXT", "AUTO", "extended_hours_entry"),
            ("US.LEGACY", "AUTO", "auto"),
        ],
    )
    monkeypatch.setattr(ps, "_get_db_path", lambda: str(db))
    _manual_config(monkeypatch)
    monkeypatch.setattr(
        "app.playbook.pipeline.is_playbook_open_position", lambda symbol: False
    )
    trims = {
        symbol: {"shares": 1, "direction": "LONG"}
        for symbol in ("US.UNKNOWN", "US.BOGUS", "US.EXT", "US.LEGACY")
    }

    assert set(_sync()._filter_trim_execution_ownership(trims)) == {"US.LEGACY"}


def test_self_managed_config_failure_cancels_all_trims(monkeypatch, tmp_path):
    db = tmp_path / "trim-config-error.db"
    _db(db, [("US.LEGACY", "AUTO", "auto")])
    monkeypatch.setattr(ps, "_get_db_path", lambda: str(db))
    _manual_config(monkeypatch, error=RuntimeError("config unavailable"))
    monkeypatch.setattr(
        "app.playbook.pipeline.is_playbook_open_position", lambda symbol: False
    )

    assert _sync()._filter_trim_execution_ownership(
        {"US.LEGACY": {"shares": 1, "direction": "LONG"}}
    ) == {}
