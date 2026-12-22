"""P0 isolation contracts for DA baseline vs EXT_X1 (DEB-20261221)."""
from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.playbook.pipeline_parts import execution_flow
from app.risk import sim_entry_budget as budget


def _seed_budget_db(path):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, symbol TEXT, entry_time TEXT, "
            "exit_time TEXT, entry_price REAL, quantity REAL, source_type TEXT, metadata_json TEXT)"
        )
        for index in range(5):
            conn.execute(
                "INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?)",
                (index + 1, f"US.B{index}", "2026-12-21 10:00:00",
                 None if index < 3 else "2026-12-21 11:00:00", 100, 50,
                 "PLAYBOOK_SIM", "{}"),
            )
        for index in range(2):
            conn.execute(
                "INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?)",
                (index + 101, f"US.X{index}", "2026-12-21 10:05:00",
                 None if index == 0 else "2026-12-21 11:05:00", 100, 50,
                 "PLAYBOOK_SIM", json.dumps({"experiment_arm": "EXT_X1"})),
            )
        conn.execute(
            "INSERT INTO trade_records VALUES (999,'US.BAD','2020-01-01','2020-01-02',100,50,"
            "'PLAYBOOK_SIM','notjson')"
        )
        conn.execute(
            "INSERT INTO trade_records VALUES (1000,'US.EMPTY','2020-01-01','2020-01-02',100,50,"
            "'PLAYBOOK_SIM','')"
        )
        conn.commit()


def test_da_baseline_allocation_excludes_x1_but_global_deploy_includes(tmp_path, monkeypatch):
    db = tmp_path / "budget.db"
    _seed_budget_db(db)
    monkeypatch.setattr("app.core.db_utils.safe_sqlite_connect", lambda path, timeout=5: sqlite3.connect(path))
    monkeypatch.setattr("app.core.paths.get_trade_records_db_for_arm", lambda env: db)
    monkeypatch.setattr("app.core.paths.get_trade_records_db", lambda: db)
    monkeypatch.setattr("app.playbook.config.get_playbook_config", lambda: {
        "daily_notional_cap_pct": 0.8, "max_daily_positions": 16,
        "max_new_positions_per_cycle": 3, "max_open_positions": 999,
    })
    safety = SimpleNamespace(get_auto_budget_status=lambda: {
        "budget": 100000.0, "status": "ok",
    })
    monkeypatch.setattr("app.risk.capital_safety.get_capital_safety_system", lambda: safety)
    logger = SimpleNamespace(info=lambda *args: None, error=lambda *args: None, warning=lambda *args: None)
    context, terminal = execution_flow.load_budget_and_guardrails(
        "2026-12-21", resolve_sizing_base=lambda config: 100000.0, logger=logger,
    )
    assert terminal is None
    # DA baseline = 5 trades / $25k / 3 open; X1 = 2 trades / $10k excluded.
    assert context["today_opened_count"] == 5
    assert context["today_opened_notional"] == 25000.0
    assert context["open_positions_count"] == 3
    # Global exposure remains 4 open positions / $20k, including X1.
    assert context["max_deploy"] == 20000.0


def _lock_holder(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_x1_lock_attempt_defers_immediately(tmp_path, monkeypatch):
    monkeypatch.setattr(budget.core_paths, "get_data_dir", lambda: tmp_path)
    holder = _lock_holder(tmp_path / "locks" / "sim-entry-account.lock")
    started = time.monotonic()
    try:
        with budget.sim_entry_account_guard("sim") as guard:
            assert guard.acquired is False
            assert guard.reason == "account_busy"
        assert time.monotonic() - started < 0.5
    finally:
        os.close(holder)


def test_baseline_waits_for_x1_lock_and_then_acquires(tmp_path, monkeypatch):
    monkeypatch.setattr(budget.core_paths, "get_data_dir", lambda: tmp_path)
    holder = _lock_holder(tmp_path / "locks" / "sim-entry-account.lock")
    released = threading.Event()
    def release_later():
        time.sleep(0.08)
        os.close(holder)
        released.set()
    threading.Thread(target=release_later, daemon=True).start()
    started = time.monotonic()
    with budget.sim_entry_account_guard("sim", wait_sec=1.0) as guard:
        assert guard.acquired is True
    assert time.monotonic() - started >= 0.05
    assert released.is_set()


def test_baseline_wait_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(budget.core_paths, "get_data_dir", lambda: tmp_path)
    holder = _lock_holder(tmp_path / "locks" / "sim-entry-account.lock")
    started = time.monotonic()
    try:
        with budget.sim_entry_account_guard("sim", wait_sec=0.03) as guard:
            assert guard.acquired is False
            assert guard.reason == "account_busy"
        assert time.monotonic() - started < 0.5
    finally:
        os.close(holder)


def test_baseline_guard_helper_preserves_legacy_stub(monkeypatch):
    @contextmanager
    def legacy_guard(target_env="sim"):
        yield SimpleNamespace(acquired=True, reason=None)

    monkeypatch.setattr(budget, "sim_entry_account_guard", legacy_guard)
    with budget.sim_entry_account_guard_with_baseline_priority("sim") as guard:
        assert guard.acquired is True


def test_baseline_helper_releases_thread_lock_between_flock_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(budget.core_paths, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(budget, "_DA_BASELINE_WAIT_SEC", 1.0)
    holder = _lock_holder(tmp_path / "locks" / "sim-entry-account.lock")
    outcome = []

    def wait_for_baseline():
        with budget.sim_entry_account_guard_with_baseline_priority("sim") as guard:
            outcome.append(guard.acquired)

    worker = threading.Thread(target=wait_for_baseline, daemon=True)
    worker.start()
    time.sleep(0.12)
    # 旧实现等待 flock 时一直持有 _THREAD_LOCK；新实现必须在重试间隙放行。
    owned = budget._THREAD_LOCK.acquire(blocking=False)
    assert owned is True
    budget._THREAD_LOCK.release()
    os.close(holder)
    worker.join(timeout=1.0)
    assert not worker.is_alive() and outcome == [True]


def test_baseline_helper_wait_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(budget.core_paths, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(budget, "_DA_BASELINE_WAIT_SEC", 0.03)
    holder = _lock_holder(tmp_path / "locks" / "sim-entry-account.lock")
    started = time.monotonic()
    try:
        with budget.sim_entry_account_guard_with_baseline_priority("sim") as guard:
            assert guard.acquired is False and guard.reason == "account_busy"
        assert time.monotonic() - started < 0.5
    finally:
        os.close(holder)


def test_da_entry_uses_baseline_guard_helper():
    import inspect
    from app.playbook.playbook_service import PlaybookService
    source = inspect.getsource(PlaybookService._execute_via_dual_broker)
    assert "sim_entry_account_guard_with_baseline_priority" in source