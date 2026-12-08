"""Offline regressions: shared API ledger and market earnings failure reuse."""
import builtins
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import importlib.util
import io
import json
import multiprocessing
import os
from pathlib import Path
import socket
import sqlite3
import sys
import threading
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(monkeypatch, tmp_path):
    violations, messages = [], []

    def forbidden(kind):
        def fail(*args, **kwargs):
            violations.append(kind)
            raise AssertionError(f"forbidden boundary: {kind}")
        return fail

    for name in ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg"):
        if hasattr(socket.socket, name):
            monkeypatch.setattr(socket.socket, name, forbidden(f"socket.{name}"))
    monkeypatch.setattr(socket, "create_connection", forbidden("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", forbidden("socket.getaddrinfo"))
    monkeypatch.setattr(requests.sessions.Session, "send", forbidden("HTTP"))
    monkeypatch.setattr(sqlite3, "connect", forbidden("SQLite"))
    monkeypatch.setattr(sqlite3.dbapi2, "connect", forbidden("SQLite"))

    def in_tmp(path):
        try:
            if isinstance(path, int):
                path = os.readlink(f"/proc/self/fd/{path}")
            return Path(os.fsdecode(path)).resolve().is_relative_to(tmp_path.resolve())
        except (OSError, TypeError, ValueError):
            return False

    def checked_open(original):
        def open_file(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in "wax+") and not in_tmp(file):
                return forbidden(f"file write {file}")()
            return original(file, mode, *args, **kwargs)
        return open_file

    monkeypatch.setattr(builtins, "open", checked_open(builtins.open))
    monkeypatch.setattr(io, "open", checked_open(io.open))
    raw_os_open = os.open

    def checked_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            if not in_tmp(path):
                return forbidden(f"os.open write {path}")()
        return raw_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", checked_os_open)
    for name in ("replace", "rename", "unlink"):
        original = getattr(os, name)

        def checked_mutation(*args, _original=original, _name=name, **kwargs):
            if not all(in_tmp(path) for path in args[:2] if isinstance(path, (str, bytes, Path))):
                return forbidden(f"os.{_name}")()
            return _original(*args, **kwargs)

        monkeypatch.setattr(os, name, checked_mutation)

    def module(name, **attrs):
        mod = ModuleType(name)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    for name in ("app", "app.data", "app.utils", "app.playbook", "app.observability", "scripts"):
        module(name, __path__=[])
    module("dotenv", load_dotenv=lambda *args, **kwargs: None)
    clock = SimpleNamespace(now=datetime(2026, 12, 8, 12))

    class ClockDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now

    module("app.utils.timezone", now_et=lambda: clock.now, now_utc=lambda: clock.now)
    module("app.observability.progress_beat", progress_ping=lambda *args, **kwargs: None)

    class FakeHub:
        def __init__(self, **kwargs):
            pass

        def send_markdown(self, title, content):
            messages.append((title, content))
            return True

    module("app.push", HubTextAdapter=FakeHub)
    module("app.push.message", Category=SimpleNamespace(HEALTH="health"))

    def load(name, relative):
        spec = importlib.util.spec_from_file_location(name, ROOT / relative)
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        return mod

    monitor = load("scripts.api_limit_monitor", "scripts/api_limit_monitor.py")
    monkeypatch.setattr(monitor, "datetime", ClockDatetime)
    # All default constructors and wrapper functions are redirected before use.
    monkeypatch.setattr(monitor, "STATE_FILE", tmp_path / "repo" / "data" / "api_limit_state.json")
    monkeypatch.setattr(monitor, "LEGACY_STATE_FILE", tmp_path / "outer" / "api_limit_state.json")
    load("app.data.finnhub_limiter", "app/data/finnhub_limiter.py")
    load("app.data.quote_cache_policy", "app/data/quote_cache_policy.py")
    monkeypatch.setattr(sys, "path", list(sys.path))
    fh = load("app.data.finnhub_provider", "app/data/finnhub_provider.py")
    monkeypatch.setattr(fh, "datetime", ClockDatetime)
    collector = load("app.playbook.data_collector", "app/playbook/data_collector.py")
    yield SimpleNamespace(monitor=monitor, fh=fh, collector=collector, clock=clock,
                          messages=messages, tmp=tmp_path, load=load, violations=violations)
    assert not violations, violations


def _write_state(path, day="2026-12-08", td=0, fh=0, av=0, **extra):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_reset_date": day, "twelvedata_calls": td,
                               "finnhub_calls": fh, "alphavantage_calls": av,
                               "current_source": "twelvedata", "warning_sent": False,
                               "limit_reached_sent": False, **extra}), encoding="utf-8")


def _read_state(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _collector(env, provider):
    collector = env.collector.PlaybookDataCollector.__new__(env.collector.PlaybookDataCollector)
    collector.finnhub = provider
    collector.earnings = SimpleNamespace(get_earnings_history=Mock(return_value=[]))
    provider.get_company_earnings = Mock(return_value=[])
    return collector


def test_default_path_matches_consumer(env):
    # Fresh source load checks literal defaults, without constructing a monitor.
    real = env.load("offline_monitor_path_check", "scripts/api_limit_monitor.py")
    assert real.STATE_FILE == ROOT / "data" / "api_limit_state.json"
    assert real.LEGACY_STATE_FILE == ROOT.parent / "data" / "api_limit_state.json"


def test_stale_two_instances_keep_both_deltas(env):
    path = env.tmp / "state.json"
    a, b = (env.monitor.APILimitMonitor(path) for _ in range(2))
    a.record_call("twelvedata")
    b.record_call("finnhub")
    a.record_call("alphavantage", 3)
    b.record_call("twelvedata")
    state = _read_state(path)
    assert (state["twelvedata_calls"], state["finnhub_calls"], state["alphavantage_calls"]) == (2, 1, 3)
    assert a.get_status()["finnhub"]["calls"] == 1


@pytest.mark.parametrize("shared_instance", [False, True])
def test_threads_keep_every_increment(env, shared_instance):
    path = env.tmp / "thread-state.json"
    a = env.monitor.APILimitMonitor(path)
    b = a if shared_instance else env.monitor.APILimitMonitor(path)
    start = threading.Barrier(2)

    def run(monitor):
        start.wait(timeout=3)
        for _ in range(30):
            monitor.record_call("alphavantage", 2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, monitor) for monitor in (a, b)]
        for future in futures:
            future.result(timeout=10)
    assert _read_state(path)["alphavantage_calls"] == 120
    assert not list(path.parent.glob(path.name + ".tmp.*"))


def _process_increments(module, path, start):
    monitor = module.APILimitMonitor(path)
    start.recv()
    for _ in range(40):
        monitor.record_call("alphavantage")
    start.close()


def test_process_flock_keeps_every_increment(env):
    path = env.tmp / "process-state.json"
    ctx = multiprocessing.get_context("fork")
    pairs = [ctx.Pipe(duplex=False) for _ in range(2)]
    processes = [ctx.Process(target=_process_increments, args=(env.monitor, path, rx))
                 for rx, _ in pairs]
    try:
        for process in processes:
            process.start()
        for _, tx in pairs:
            tx.send(True)
        for process in processes:
            process.join(timeout=10)
            assert process.exitcode == 0
        assert _read_state(path)["alphavantage_calls"] == 80
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=3)
        for rx, tx in pairs:
            rx.close()
            tx.close()


@pytest.mark.parametrize("new_td,old_td,expected", [(0, 735, 735), (760, 735, 760), (100, 735, 735)])
def test_same_day_migration_uses_max_and_preserves_flags(env, new_td, old_td, expected):
    new, old = env.monitor.STATE_FILE, env.monitor.LEGACY_STATE_FILE
    _write_state(new, td=new_td, fh=99, av=1)
    _write_state(old, td=old_td, fh=12, av=4, warning_sent=True,
                 last_warning_time="2026-12-08T11:00:00")
    old_bytes = old.read_bytes()
    monitor = env.monitor.APILimitMonitor()
    state = _read_state(new)
    assert (state["twelvedata_calls"], state["finnhub_calls"], state["alphavantage_calls"]) == (expected, 99, 4)
    assert state["warning_sent"] is True
    assert state["last_warning_time"] == "2026-12-08T11:00:00"
    assert state["legacy_migration_date"] == "2026-12-08"
    monitor.record_call("twelvedata")
    assert _read_state(new)["twelvedata_calls"] == expected + 1
    assert old.read_bytes() == old_bytes
    assert not env.messages  # inherited warning is not re-sent


def test_missing_or_stale_new_path_carries_same_day_legacy_usage(env):
    new, old = env.monitor.STATE_FILE, env.monitor.LEGACY_STATE_FILE
    _write_state(new, day="2026-07-26", td=999)
    _write_state(old, td=799)
    monitor = env.monitor.APILimitMonitor()
    assert monitor.get_status()["twelvedata"]["calls"] == 799
    monitor.record_call("twelvedata")
    assert monitor.get_current_source() == "finnhub"
    assert _read_state(new)["twelvedata_calls"] == 800


def test_migration_preserves_degraded_source_and_never_reimports(env):
    new, old = env.monitor.STATE_FILE, env.monitor.LEGACY_STATE_FILE
    _write_state(old, td=815, warning_sent=True, limit_reached_sent=True,
                 current_source="finnhub", last_switch_time="2026-12-08T11:00:00")
    monitor = env.monitor.APILimitMonitor()
    assert monitor.should_use_finnhub()
    assert monitor.state["limit_reached_sent"] is True
    _write_state(old, td=9999)
    env.monitor.APILimitMonitor().record_call("alphavantage")
    assert _read_state(new)["twelvedata_calls"] == 815
    monitor.reset()
    assert monitor.get_current_source() == "twelvedata"
    assert env.monitor.APILimitMonitor().get_status()["twelvedata"]["calls"] == 0


def test_cross_day_resets_under_lock_without_reimporting_old_path(env):
    old = env.monitor.LEGACY_STATE_FILE
    _write_state(old, td=815, fh=7, warning_sent=True, limit_reached_sent=True, current_source="finnhub")
    a, b = (env.monitor.APILimitMonitor() for _ in range(2))
    env.clock.now += timedelta(days=1)
    # A legacy writer still running must not overwrite the new day's ledger.
    _write_state(old, day="2026-12-09", td=999)
    assert a.should_use_twelvedata()
    a.record_call("twelvedata")
    b.record_call("finnhub", 2)
    state = _read_state(env.monitor.STATE_FILE)
    assert state["last_reset_date"] == "2026-12-09"
    assert state["legacy_migration_date"] == "2026-12-08"
    assert (state["twelvedata_calls"], state["finnhub_calls"]) == (1, 2)
    assert state["current_source"] == "twelvedata"
    assert state["warning_sent"] is False and state["limit_reached_sent"] is False


def test_yesterday_legacy_not_carried_into_today(env):
    _write_state(env.monitor.LEGACY_STATE_FILE, day="2026-12-07", td=801,
                 current_source="finnhub", warning_sent=True)
    monitor = env.monitor.APILimitMonitor()
    assert monitor.get_status()["twelvedata"]["calls"] == 0
    assert monitor.should_use_twelvedata()


def test_thresholds_and_concurrent_alerts_remain_700_800(env):
    path = env.tmp / "threshold-state.json"
    _write_state(path, td=699)
    a, b = (env.monitor.APILimitMonitor(path) for _ in range(2))
    a.record_call("twelvedata")
    assert len(env.messages) == 1
    assert a.get_status()["twelvedata"]["calls"] == 700
    assert a.should_use_twelvedata()
    b.record_call("twelvedata", 99)
    assert b.should_use_twelvedata()
    a.record_call("twelvedata")
    assert b.should_use_finnhub()
    assert b.get_status()["twelvedata"]["remaining"] == 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda mon: mon.check_and_alert(), (a, b)))
    assert len(env.messages) == 2
    state = _read_state(path)
    assert state["warning_sent"] and state["limit_reached_sent"]


def test_check_repairs_unswitched_at_limit_state(env):
    path = env.tmp / "unswitched.json"
    _write_state(path, td=800)
    monitor = env.monitor.APILimitMonitor(path)
    monitor.check_and_alert()
    assert monitor.should_use_finnhub()
    assert len(env.messages) == 2


def test_singleton_retains_minute_window_and_refreshes_shared_source(env, monkeypatch):
    assert env.monitor.get_monitor() is env.monitor.get_monitor()
    monkeypatch.setattr(env.monitor.time, "time", lambda: env.clock.now.timestamp())
    for _ in range(46):
        env.monitor.record_finnhub_call()
    assert len(env.messages) == 1
    assert len(env.monitor.get_monitor()._finnhub_call_times) == 46
    other = env.monitor.APILimitMonitor()
    other.record_call("twelvedata", 800)
    assert env.monitor.get_monitor().should_use_finnhub()
    env.clock.now += timedelta(seconds=61)
    env.monitor.record_finnhub_call()
    assert len(env.monitor.get_monitor()._finnhub_call_times) == 1
    assert not env.monitor.get_monitor()._finnhub_warned


@pytest.mark.parametrize("target", ["new", "legacy"])
def test_corrupt_existing_ledger_is_not_silently_replaced_by_zero(env, target):
    path = env.monitor.STATE_FILE if target == "new" else env.monitor.LEGACY_STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        env.monitor.APILimitMonitor()
    assert path.read_text(encoding="utf-8") == "not-json"


@pytest.mark.parametrize("market", [None, {}, {"earningsCalendar": []}])
def test_five_empty_candidates_one_market_call_five_fallbacks_still_missing(env, market):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    calls = []

    def get(endpoint, params):
        assert endpoint == "calendar/earnings"
        calls.append(params)
        return {"earningsCalendar": []} if "symbol" in params else market

    provider._get = get
    collector = _collector(env, provider)
    results = [collector._collect_earnings("US." + ticker) for ticker in ("AAPL", "MSFT", "NVDA", "AMD", "GOOG")]
    assert sum("symbol" not in params for params in calls) == 1
    assert sum("symbol" in params for params in calls) == 5
    assert all(row.quality == "missing" and row.next_date is None for row in results)
    assert collector.earnings.get_earnings_history.call_count == 5


def test_negative_cache_keeps_successful_per_symbol_fallback(env):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    provider._get = Mock(side_effect=lambda endpoint, params: {
        "earningsCalendar": [{"symbol": params["symbol"], "date": "2026-12-10"}]
    } if "symbol" in params else None)
    results = [_collector(env, provider)._collect_earnings("US." + ticker) for ticker in ("AAPL", "MSFT")]
    assert provider._get.call_count == 3
    assert all(row.quality == "ok" and row.days_until == 2 for row in results)


@pytest.mark.parametrize("payload", [None, {"earningsCalendar": []}, RuntimeError("offline failure"),
                                     {"earningsCalendar": [{"symbol": "AAPL"}, None]}])
def test_negative_cache_retries_at_60_seconds_and_recovers(env, payload):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    if isinstance(payload, Exception):
        provider._get = Mock(side_effect=payload)
    else:
        provider._get = Mock(return_value=payload)
    for _ in range(5):
        assert provider.get_earnings_calendar_index() == {}
    assert provider._get.call_count == 1
    env.clock.now += timedelta(seconds=59)
    assert provider.get_earnings_calendar_index() == {}
    assert provider._get.call_count == 1
    provider._get.side_effect = None
    provider._get.return_value = {"earningsCalendar": [{"symbol": "aapl", "date": "2026-12-10"}]}
    env.clock.now += timedelta(seconds=1)
    assert "AAPL" in provider.get_earnings_calendar_index()
    assert provider._get.call_count == 2


def test_success_cache_stays_six_hours_and_keys_date_and_horizon(env):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    provider._get = Mock(return_value={"earningsCalendar": [{"symbol": "aapl", "date": "2026-12-10"}]})
    assert "AAPL" in provider.get_earnings_calendar_index()
    env.clock.now += timedelta(seconds=21599)
    assert "AAPL" in provider.get_earnings_calendar_index()
    assert provider._get.call_count == 1
    env.clock.now += timedelta(seconds=1)
    provider.get_earnings_calendar_index()
    assert provider._get.call_count == 2
    provider.get_earnings_calendar_index(days_ahead=7)
    assert provider._get.call_count == 3
    env.clock.now += timedelta(days=1)
    provider.get_earnings_calendar_index()
    assert provider._get.call_count == 4


@pytest.mark.parametrize("payload", [{"earningsCalendar": []}, None, RuntimeError("offline failure"),
                                     {"earningsCalendar": [{"symbol": "AAPL", "date": "2026-12-10"}]}])
def test_same_instance_calendar_single_flight(env, payload):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    gate, entered, release = threading.Barrier(6), threading.Event(), threading.Event()
    calls = []

    def get(endpoint, params):
        calls.append((endpoint, params))
        entered.set()
        assert release.wait(timeout=3)
        if isinstance(payload, Exception):
            raise payload
        return payload

    provider._get = get

    def query():
        gate.wait(timeout=3)
        return provider.get_earnings_calendar_index()

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(query) for _ in range(5)]
        try:
            gate.wait(timeout=3)
            assert entered.wait(timeout=3)
        finally:
            release.set()
        results = [future.result(timeout=3) for future in futures]
    expected = {"AAPL": payload["earningsCalendar"]} if isinstance(payload, dict) and payload["earningsCalendar"] else {}
    assert all(result == expected for result in results)
    assert len(calls) == 1


def test_disabled_provider_does_not_request_calendar(env):
    provider = env.fh.FinnhubProvider(api_key="***")
    provider._get = Mock(side_effect=AssertionError("disabled provider requested"))
    assert provider.get_earnings_calendar_index() == {}
    provider._get.assert_not_called()


def test_migration_cannot_upgrade_already_degraded_new_source(env):
    new, old = env.monitor.STATE_FILE, env.monitor.LEGACY_STATE_FILE
    _write_state(new, td=815, warning_sent=True, limit_reached_sent=True, current_source="finnhub")
    _write_state(old, td=600, current_source="twelvedata")
    monitor = env.monitor.APILimitMonitor()
    assert monitor.should_use_finnhub()
    assert _read_state(new)["twelvedata_calls"] == 815
    assert not env.messages


def test_cutover_imports_final_old_writer_count_once(env):
    new, old = env.monitor.STATE_FILE, env.monitor.LEGACY_STATE_FILE
    _write_state(old, td=720)
    # Simulate the last old-version increment BEFORE stopping that writer.
    _write_state(old, td=721)
    final_old_bytes = old.read_bytes()
    monitor = env.monitor.APILimitMonitor()  # First new-code operation, after cutover.
    monitor.record_call("twelvedata")
    env.monitor.APILimitMonitor().record_call("twelvedata")
    assert _read_state(new)["twelvedata_calls"] == 723
    assert old.read_bytes() == final_old_bytes
    assert _read_state(new)["legacy_migration_date"] == "2026-12-08"


@pytest.mark.parametrize("initial", [699, 799])
def test_concurrent_threshold_crossing_claims_alert_once(env, initial):
    path = env.tmp / "alert-race.json"
    _write_state(path, td=initial, warning_sent=initial == 799)
    a, b = (env.monitor.APILimitMonitor(path) for _ in range(2))
    gate = threading.Barrier(2)

    def record(monitor):
        gate.wait(timeout=3)
        monitor.record_call("twelvedata")

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(record, (a, b)))
    assert _read_state(path)["twelvedata_calls"] == initial + 2
    assert len(env.messages) == 1
    assert b.get_current_source() == ("finnhub" if initial == 799 else "twelvedata")


def test_slow_alert_does_not_hold_ledger_lock_or_overwrite_other_delta(env):
    path = env.tmp / "slow-alert.json"
    _write_state(path, td=699)
    a, b = (env.monitor.APILimitMonitor(path) for _ in range(2))
    entered, release = threading.Event(), threading.Event()

    def send(title, content):
        entered.set()
        assert release.wait(timeout=3)
        return True

    a.dingtalk.send_markdown = send
    with ThreadPoolExecutor(max_workers=2) as pool:
        warning = pool.submit(a.record_call, "twelvedata")
        try:
            assert entered.wait(timeout=3)
            increment = pool.submit(b.record_call, "alphavantage", 3)
            increment.result(timeout=1)
        finally:
            release.set()
        warning.result(timeout=3)
    state = _read_state(path)
    assert state["twelvedata_calls"] == 700 and state["alphavantage_calls"] == 3


def test_failed_replace_preserves_ledger_and_releases_lock(env, monkeypatch):
    path = env.tmp / "failed-save.json"
    _write_state(path, av=10)
    monitor = env.monitor.APILimitMonitor(path)
    original_replace = os.replace
    monkeypatch.setattr(os, "replace", Mock(side_effect=PermissionError("offline write failure")))
    with pytest.raises(PermissionError):
        monitor.record_call("alphavantage")
    assert _read_state(path)["alphavantage_calls"] == 10
    assert not list(path.parent.glob(path.name + ".tmp.*"))
    monkeypatch.setattr(os, "replace", original_replace)
    monitor.record_call("alphavantage")
    assert _read_state(path)["alphavantage_calls"] == 11


@pytest.mark.parametrize("status", [200, 429, 500])
def test_real_finnhub_request_records_success_and_error_once(env, monkeypatch, status):
    provider = env.fh.FinnhubProvider(api_key="offline-test")
    response = SimpleNamespace(status_code=status, headers={}, json=lambda: {"ok": True})
    response.raise_for_status = Mock(side_effect=requests.HTTPError(response=response) if status == 500 else None)
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    result = provider._get("calendar/earnings", {"from": "2026-12-08", "to": "2026-12-09"})
    assert result == ({"ok": True} if status == 200 else None)
    assert _read_state(env.monitor.STATE_FILE)["finnhub_calls"] == 1
    requests.get.assert_called_once()
