"""2026-12-02 入场执行独立宿主：去 housekeeping 阻塞且禁止双执行。"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from app.core.scheduler_core import TradingScheduler


def _scheduler(enabled=True):
    scheduler = TradingScheduler.__new__(TradingScheduler)
    scheduler.PLAYBOOK_ENTRY_EXECUTION_LOOP_ENABLED = enabled
    scheduler.PLAYBOOK_AUTO_EXECUTE_INTERVAL_SEC = 180
    scheduler._playbook_auto_execute_last_run = None
    scheduler._entry_confirm_ready_generation = 0
    scheduler._entry_confirm_dispatched_generation = 0
    return scheduler


def test_housekeeping_loop_yields_when_dedicated_entry_loop_enabled(monkeypatch):
    scheduler = _scheduler(enabled=True)
    calls = []
    monkeypatch.setattr("app.playbook.pipeline.run_playbook_auto_execute",
                        lambda _: calls.append("unexpected"))
    assert scheduler._maybe_auto_execute(datetime(2026, 12, 2, 10, 0)) is False
    assert calls == []


def test_rollback_restores_original_housekeeping_execution(monkeypatch):
    scheduler = _scheduler(enabled=False)
    calls = []
    monkeypatch.setattr("app.playbook.pipeline.run_playbook_auto_execute",
                        lambda _: calls.append("execute"))
    assert scheduler._maybe_auto_execute(datetime(2026, 12, 2, 10, 0)) is True
    assert calls == ["execute"]


def test_dedicated_path_reuses_same_interval_gate(monkeypatch):
    scheduler = _scheduler(enabled=True)
    calls = []
    monkeypatch.setattr("app.playbook.pipeline.run_playbook_auto_execute",
                        lambda _: calls.append("execute"))
    start = datetime(2026, 12, 2, 10, 0)
    assert scheduler._maybe_auto_execute(start, _dedicated=True) is True
    assert scheduler._maybe_auto_execute(start + timedelta(seconds=60), _dedicated=True) is False
    assert scheduler._maybe_auto_execute(start + timedelta(seconds=181), _dedicated=True) is True
    assert calls == ["execute", "execute"]


def test_dedicated_path_preserves_ready_confirmation_generation(monkeypatch):
    scheduler = _scheduler(enabled=True)
    calls = []
    monkeypatch.setattr("app.playbook.pipeline.run_playbook_auto_execute",
                        lambda _: calls.append("execute"))
    scheduler._entry_confirm_ready_generation = 1
    now = datetime(2026, 12, 2, 10, 0)
    assert scheduler._maybe_auto_execute(now, _dedicated=True) is True
    assert scheduler._entry_confirm_dispatched_generation == 1
    assert scheduler._maybe_auto_execute(now, _dedicated=True) is False
    assert calls == ["execute"]


def test_entry_loop_drives_only_dedicated_path_and_stops_cleanly(monkeypatch):
    scheduler = _scheduler(enabled=True)
    scheduler.running = True
    calls = []

    def maybe(now, _dedicated=False):
        calls.append(_dedicated)
        scheduler.running = False

    scheduler._maybe_auto_execute = maybe
    scheduler._sweep_entry_confirmations = Mock(return_value=None)
    watchdog = SimpleNamespace(register=Mock(), ping=Mock())
    monkeypatch.setattr("app.observability.watchdog.get_watchdog", lambda: watchdog)
    monkeypatch.setattr("app.core.scheduler_triggers.sleep_if_market_closed",
                        lambda *_args, **_kwargs: False)
    scheduler._playbook_entry_execution_loop()
    assert calls == [True]
    scheduler._sweep_entry_confirmations.assert_called_once_with()
    watchdog.register.assert_called_once_with("playbook_entry_loop", stale_threshold_sec=120)


def test_confirmation_sweep_never_submits_and_preserves_generation(monkeypatch):
    scheduler = _scheduler(enabled=True)
    scheduler._entry_confirm_ready_generation = 4
    monkeypatch.setattr("app.playbook.entry_confirm_gate.pending_count", lambda: 1)
    monkeypatch.setattr("app.playbook.entry_confirm_gate.sweep_entry_confirmations",
                        lambda *_args: {"confirmed": 1, "abandoned": 0, "expired": 0})
    monkeypatch.setattr("app.playbook.db.route_playbook_db", lambda arm: SimpleNamespace())
    monkeypatch.setattr("app.utils.timezone.now_et", lambda: datetime(2026, 12, 2, 10, 0))
    result = scheduler._sweep_entry_confirmations()
    assert result["confirmed"] == 1
    assert scheduler._entry_confirm_ready_generation == 5
