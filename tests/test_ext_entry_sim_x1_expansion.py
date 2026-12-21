"""Hermetic contracts for DEB-20261218 §10 EXT_X1 SIM expansion."""
from __future__ import annotations

import ast
import json
import sqlite3
from pathlib import Path

import pytest

import scripts.extended_hours_entry_executor as executor


def _schema(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, "
        "direction TEXT, entry_time TEXT, entry_price REAL, quantity REAL, source_type TEXT, "
        "trade_mode TEXT, mode TEXT, owner_strategy TEXT, strategy_id TEXT, futu_order_id TEXT, "
        "metadata_json TEXT, created_at TEXT, exit_price REAL, exit_time TEXT, config_version TEXT, "
        "entry_session TEXT, decision_id TEXT)"
    )
    conn.execute(
        "CREATE TABLE open_positions (position_id TEXT, symbol TEXT, direction TEXT, size REAL, "
        "avg_entry_price REAL, entry_time TEXT, strategy_id TEXT, source TEXT, owner_strategy TEXT, "
        "owner TEXT, mode TEXT, account_type TEXT, trader_type TEXT, is_filled INTEGER, version INTEGER, "
        "updated_at TEXT, metadata_json TEXT, sync_status TEXT, initial_sl REAL, current_sl REAL, "
        "stop_loss_price REAL)"
    )
    return conn


def _insert_trade(conn, trade_id, arm, session="premarket"):
    metadata = json.dumps({"experiment_arm": arm} if arm else {})
    conn.execute(
        "INSERT INTO trade_records (id,trade_date,symbol,direction,entry_time,entry_price,quantity,"
        "owner_strategy,strategy_id,futu_order_id,metadata_json,entry_session) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (trade_id, "2026-12-21", f"US.T{trade_id}", "LONG", "2026-12-21T08:00:00",
         100, 10, "extended_hours_entry", "extended_hours_entry", f"order-{trade_id}", metadata, session),
    )


def _insert_position(conn, symbol, arm, price=100):
    metadata = json.dumps({"experiment_arm": arm} if arm else {})
    conn.execute(
        "INSERT INTO open_positions (position_id,symbol,direction,size,avg_entry_price,entry_time,"
        "strategy_id,owner_strategy,metadata_json) VALUES (?,?,?,?,?,?,?,?,?)",
        (f"EXT-{symbol}", symbol, "LONG", 50, price, "2026-12-21T08:00:00",
         "extended_hours_entry", "extended_hours_entry", metadata),
    )


@pytest.fixture
def quota_env(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "DB", tmp_path / "quota.db")
    monkeypatch.setattr(executor, "MAX_PER_DAY", 10)
    monkeypatch.setattr(executor, "PREMARKET_MAX_PER_DAY", 9)
    monkeypatch.setattr(executor, "MAX_OPEN", 5)
    monkeypatch.setattr(executor, "MAX_OPEN_NOTIONAL_USD", 25000.0)
    monkeypatch.setattr(executor, "POSITION_USD", 5000.0)
    monkeypatch.setattr(executor, "EXECUTION_ARM", "BASELINE")
    monkeypatch.setattr(executor, "X1_MODE", False)
    return tmp_path / "quota.db"


def test_baseline_quota_rebuild_excludes_x1_but_x1_sees_all(quota_env, monkeypatch):
    with _schema(quota_env) as conn:
        _insert_trade(conn, 1, None)
        _insert_trade(conn, 2, "EXT_X1", session="afterhours")
    state = {"opened_today": {"stale": 99}}
    assert executor._rebuild_opened_today_from_ledger(state, "2026-12-21") == {
        "2026-12-21:premarket": 1,
    }
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    assert executor._rebuild_opened_today_from_ledger(state, "2026-12-21") == {
        "2026-12-21:premarket": 1,
        "2026-12-21:afterhours": 1,
    }
    assert executor._x1_opened_today_count("2026-12-21") == 1


def test_baseline_exposure_is_not_crowded_and_third_x1_is_blocked(quota_env, monkeypatch):
    with _schema(quota_env) as conn:
        for index in range(4):
            _insert_position(conn, f"US.B{index}", None)
        for index in range(2):
            _insert_position(conn, f"US.X{index}", "EXT_X1")
        conn.commit()
    assert executor._open_exposure_gate() is None  # baseline sees only 4 / $20k
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    assert executor._open_exposure_gate() is None  # X1 sees 6 / $30k, allows up to 7 / $35k
    with sqlite3.connect(quota_env) as conn:
        _insert_position(conn, "US.X2", "EXT_X1")
        conn.commit()
    blocked = executor._open_exposure_gate()
    assert blocked["skip"] == "ext_open_position_limit"
    assert blocked["limit"] == 7


def test_legacy_schema_keeps_baseline_but_x1_fails_closed(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE open_positions (symbol TEXT, size REAL, avg_entry_price REAL, "
                     "owner_strategy TEXT, strategy_id TEXT, position_id TEXT)")
        conn.execute("INSERT INTO open_positions VALUES ('US.LEGACY',1,100,'extended_hours_entry',"
                     "'extended_hours_entry','EXT-LEGACY')")
    monkeypatch.setattr(executor, "DB", path)
    monkeypatch.setattr(executor, "X1_MODE", False)
    rows, exposure = executor._extended_open_exposure()
    assert len(rows) == 1 and exposure == 100
    monkeypatch.setattr(executor, "X1_MODE", True)
    with pytest.raises(RuntimeError, match="cannot isolate X1"):
        executor._extended_open_exposure()


def test_x1_notional_cap_also_fails_closed(quota_env, monkeypatch):
    with _schema(quota_env) as conn:
        for index in range(4):
            _insert_position(conn, f"US.B{index}", None, price=120)
        for index in range(2):
            _insert_position(conn, f"US.X{index}", "EXT_X1", price=120)
        conn.commit()
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    blocked = executor._open_exposure_gate()
    assert blocked["skip"] == "ext_open_notional_limit"
    assert blocked["limit_usd"] == 35000


def test_invalid_arm_and_non_sim_fail_closed(monkeypatch):
    monkeypatch.setattr(executor, "EXECUTION_ARM", "NOT_AN_ARM")
    monkeypatch.setattr(executor, "X1_MODE", False)
    assert executor.collect("premarket")[0]["skip"] == "invalid_execution_arm"
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    monkeypatch.setattr(executor, "X1_MODE", True)
    class RealMode:
        is_simulate = False
    monkeypatch.setattr(executor, "_mode", lambda: RealMode())
    assert executor.collect("premarket")[0]["skip"] == "x1_sim_only"


def test_collect_stops_before_broker_when_x1_daily_limit_reached(quota_env, monkeypatch, tmp_path):
    monkeypatch.setattr(executor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "_is_trading_day", lambda: True)
    monkeypatch.setattr(executor, "_in_session_window", lambda session: True)
    monkeypatch.setattr(executor, "ALLOW_SIM_ENTRY", True)
    class SimMode:
        is_simulate = True
        is_live = False
        def futu_trd_env(self): return "SIMULATE"
        def account_id(self): return "SIM"
    monkeypatch.setattr(executor, "_mode", lambda: SimMode())
    monkeypatch.setattr(executor, "_reconcile_broker_entry_orders", lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(executor, "_rebuild_opened_today_from_ledger", lambda state, today: None)
    monkeypatch.setattr(executor, "_x1_opened_today_count", lambda today: 2)
    class Context:
        def close(self): pass
    monkeypatch.setattr(executor, "_open_trade_context", lambda: Context())
    assert executor.collect("premarket") == [{"skip": "x1_daily_limit", "x1_opened": 2, "limit": 2}]


def test_x1_metadata_persists_to_both_position_tables(quota_env, monkeypatch):
    _schema(quota_env).close()
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "ensure_test_symbol_not_in_production_db", lambda *args: None)
    monkeypatch.setattr(executor, "_ext_entry_risk_shadow", lambda *args: None)
    position_id = executor._write_open_position(
        "US.X1DEMO", 5, 100.0, 100.0, "premarket", {}, 1.0, 1000,
        buy_order_id="x1-order", gate_mode="research_momentum",
    )
    assert position_id.startswith("EXT-")
    with sqlite3.connect(quota_env) as conn:
        position_meta = json.loads(conn.execute(
            "SELECT metadata_json FROM open_positions WHERE symbol='US.X1DEMO'").fetchone()[0])
        trade_meta = json.loads(conn.execute(
            "SELECT metadata_json FROM trade_records WHERE symbol='US.X1DEMO'").fetchone()[0])
    assert position_meta["experiment_arm"] == "EXT_X1"
    assert trade_meta["experiment_arm"] == "EXT_X1"
    assert trade_meta["gate_mode"] == "research_momentum"


def test_recovered_arm_comes_from_order_snapshot_not_recovering_process(quota_env, monkeypatch):
    _schema(quota_env).close()
    monkeypatch.setattr(executor, "ensure_test_symbol_not_in_production_db", lambda *args: None)
    monkeypatch.setattr(executor, "_ext_entry_risk_shadow", lambda *args: None)
    monkeypatch.setattr(executor, "X1_MODE", False)
    executor._write_open_position(
        "US.RECOVERX1", 5, 100.0, 100.0, "premarket", {}, 1.0, 1000,
        buy_order_id="recover-x1", experiment_arm="EXT_X1",
    )
    monkeypatch.setattr(executor, "X1_MODE", True)
    executor._write_open_position(
        "US.RECOVERBASE", 5, 100.0, 100.0, "premarket", {}, 1.0, 1000,
        buy_order_id="recover-base", experiment_arm=None,
    )
    with sqlite3.connect(quota_env) as conn:
        recovered_x1 = json.loads(conn.execute(
            "SELECT metadata_json FROM trade_records WHERE symbol='US.RECOVERX1'").fetchone()[0])
        recovered_base = json.loads(conn.execute(
            "SELECT metadata_json FROM trade_records WHERE symbol='US.RECOVERBASE'").fetchone()[0])
    assert recovered_x1["experiment_arm"] == "EXT_X1"
    assert "experiment_arm" not in recovered_base


def test_baseline_does_not_write_experiment_arm(quota_env, monkeypatch):
    _schema(quota_env).close()
    monkeypatch.setattr(executor, "ensure_test_symbol_not_in_production_db", lambda *args: None)
    monkeypatch.setattr(executor, "_ext_entry_risk_shadow", lambda *args: None)
    executor._write_open_position(
        "US.BASEDEMO", 5, 100.0, 100.0, "premarket", {}, 1.0, 1000,
        buy_order_id="baseline-order", gate_mode="research_momentum",
    )
    with sqlite3.connect(quota_env) as conn:
        metadata = json.loads(conn.execute(
            "SELECT metadata_json FROM trade_records WHERE symbol='US.BASEDEMO'").fetchone()[0])
    assert "experiment_arm" not in metadata


def test_state_lock_baseline_waits_while_x1_is_nonblocking(tmp_path, monkeypatch):
    attempts = []
    monkeypatch.setattr(executor.time, "sleep", lambda seconds: attempts.append(("sleep", seconds)))
    def retry_once(fd, flags):
        attempts.append(flags)
        if len(attempts) == 1:
            raise BlockingIOError
    monkeypatch.setattr(executor.fcntl, "flock", retry_once)
    monkeypatch.setattr(executor, "X1_MODE", False)
    with executor._state_lock(tmp_path / "baseline.json") as locked:
        assert locked is True
    assert attempts[0] == executor.fcntl.LOCK_EX | executor.fcntl.LOCK_NB
    assert attempts[1] == ("sleep", 0.25)

    attempts.clear()
    def always_blocked(fd, flags):
        attempts.append(flags)
        raise BlockingIOError
    monkeypatch.setattr(executor.fcntl, "flock", always_blocked)
    monkeypatch.setattr(executor, "X1_MODE", True)
    with executor._state_lock(tmp_path / "x1.json") as locked:
        assert locked is False
    assert attempts == [executor.fcntl.LOCK_EX | executor.fcntl.LOCK_NB]


def test_collect_reports_x1_quota_read_failure(quota_env, monkeypatch, tmp_path):
    monkeypatch.setattr(executor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(executor, "EXECUTION_ARM", "EXT_X1")
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "_is_trading_day", lambda: True)
    monkeypatch.setattr(executor, "_in_session_window", lambda session: True)
    monkeypatch.setattr(executor, "ALLOW_SIM_ENTRY", True)
    class SimMode:
        is_simulate = True
        is_live = False
        def futu_trd_env(self): return "SIMULATE"
        def account_id(self): return "SIM"
    monkeypatch.setattr(executor, "_mode", lambda: SimMode())
    monkeypatch.setattr(executor, "_reconcile_broker_entry_orders", lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(executor, "_rebuild_opened_today_from_ledger", lambda state, today: None)
    monkeypatch.setattr(executor, "_x1_opened_today_count", lambda today: (_ for _ in ()).throw(
        RuntimeError("quota db unavailable")))
    class Context:
        def close(self): pass
    monkeypatch.setattr(executor, "_open_trade_context", lambda: Context())
    result = executor.collect("premarket")
    assert result[0]["skip"] == "x1_quota_rebuild_failed"
    assert "quota db unavailable" in result[0]["error"]


def test_shared_attempt_key_prevents_duplicate_research_order(monkeypatch):
    monkeypatch.setattr(executor, "X1_MODE", True)
    monkeypatch.setattr(executor, "RESEARCH_SOURCES_ON", False)
    today = "2026-12-21"
    attempts = {f"{today}:US.DUP": {"status": "opened"}}
    monkeypatch.setattr(executor, "_execute", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("duplicate order must not execute")))
    total, session = executor._research_pass_real(
        [{"symbol": "US.DUP", "_source": "research", "px": 100, "chg": 1, "vol": 1000}],
        "premarket", today, None, {"attempts": attempts}, attempts, {},
        f"{today}:premarket", 0, 0, 9, [], [], {},
    )
    assert (total, session) == (0, 0)


def test_x1_strict_submission_is_structurally_suppressed_before_attempt():
    tree = ast.parse(Path(executor.__file__).read_text(encoding="utf-8"))
    collect = next(node for node in ast.walk(tree)
                   if isinstance(node, ast.FunctionDef) and node.name == "collect")
    guarded = []
    for node in ast.walk(collect):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.Name) or node.test.id != "X1_MODE":
            continue
        text = ast.get_source_segment(Path(executor.__file__).read_text(encoding="utf-8"), node) or ""
        if "x1_strict_suppressed" in text and "continue" in text:
            guarded.append(node)
    assert len(guarded) == 1
    source = Path(executor.__file__).read_text(encoding="utf-8")
    following = source[source.index('counts["x1_strict_suppressed"]'):]
    assert "decision_snapshot" in following
