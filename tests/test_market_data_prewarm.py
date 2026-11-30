"""主 router 日 K/SPY/VIX 受控预热生命周期契约（2026-11-30）。"""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.data.market_data_router import MarketDataRouter
from app.data.quote_cache_policy import DATA_CACHE_PUBLICATION_ALLOWED


@pytest.fixture
def router():
    value = MarketDataRouter(enable_futu_lv3=False)
    yield value
    value.close()


@pytest.fixture(autouse=True)
def _active_prewarm_window(monkeypatch):
    from app.core import scheduler_triggers
    monkeypatch.setattr(scheduler_triggers, "get_market_phase",
                        lambda: SimpleNamespace(name="PRE_MARKET"))


def test_prewarm_once_uses_publication_allowed_context(router, monkeypatch):
    calls = []

    class _Futu:
        def _daily_disk_load(self):
            calls.append(("daily", DATA_CACHE_PUBLICATION_ALLOWED.get()))

    router.futu = _Futu()
    monkeypatch.setattr(router, "get_spy_context", lambda: calls.append(
        ("spy", DATA_CACHE_PUBLICATION_ALLOWED.get())) or {})
    monkeypatch.setattr(router, "get_vix_or_none", lambda: calls.append(
        ("vix", DATA_CACHE_PUBLICATION_ALLOWED.get())) or 18.0)
    assert router.prewarm_runtime_context_once() == {
        "daily_disk": True, "spy": True, "vix": True}
    assert calls == [("daily", True), ("spy", True), ("vix", True)]


def test_prewarm_failure_is_isolated_per_input(router, monkeypatch):
    calls = []

    class _Futu:
        def _daily_disk_load(self):
            raise OSError("bad snapshot")

    router.futu = _Futu()
    monkeypatch.setattr(router, "get_spy_context", lambda: calls.append("spy") or {})
    monkeypatch.setattr(router, "get_vix_or_none", lambda: (_ for _ in ()).throw(
        RuntimeError("vix unavailable")))
    assert router.prewarm_runtime_context_once() == {
        "daily_disk": False, "spy": True, "vix": False}
    assert calls == ["spy"]


def test_prewarm_start_is_single_flight_and_close_stops(router):
    entered = threading.Event()

    class _Futu:
        def _daily_disk_load(self):
            entered.set()

    router.futu = _Futu()
    router.get_spy_context = lambda: {}
    router.get_vix_or_none = lambda: 18.0
    assert router.start_runtime_prewarm(interval_sec=5) is True
    assert entered.wait(timeout=1)
    first = router._prewarm_thread
    assert router.start_runtime_prewarm(interval_sec=5) is False
    assert router._prewarm_thread is first
    router.close()
    assert not first.is_alive()


def test_outside_entry_window_only_local_daily_probe_runs(router, monkeypatch):
    from app.core import scheduler_triggers
    monkeypatch.setattr(scheduler_triggers, "get_market_phase",
                        lambda: SimpleNamespace(name="OVERNIGHT"))
    calls = []

    class _Futu:
        def _daily_disk_load(self):
            calls.append("daily")

    router.futu = _Futu()
    monkeypatch.setattr(router, "get_spy_context", lambda: calls.append("spy"))
    monkeypatch.setattr(router, "get_vix_or_none", lambda: calls.append("vix"))
    assert router.prewarm_runtime_context_once() == {
        "daily_disk": True, "spy": False, "vix": False}
    assert calls == ["daily"]


def test_phase_failure_skips_spy_vix_but_keeps_daily_probe(router, monkeypatch):
    from app.core import scheduler_triggers
    monkeypatch.setattr(scheduler_triggers, "get_market_phase",
                        lambda: (_ for _ in ()).throw(RuntimeError("clock unavailable")))
    calls = []

    class _Futu:
        def _daily_disk_load(self):
            calls.append("daily")

    router.futu = _Futu()
    monkeypatch.setattr(router, "get_spy_context", lambda: calls.append("spy"))
    monkeypatch.setattr(router, "get_vix_or_none", lambda: calls.append("vix"))
    assert router.prewarm_runtime_context_once() == {
        "daily_disk": True, "spy": False, "vix": False}
    assert calls == ["daily"]


def test_spy_history_respects_daily_quota(router):
    calls = []

    class _Futu:
        def get_quote(self, symbol):
            return {"price": 700.0, "update_time": "2026-11-30 10:00:00"}

        def _acquire_daily_kline_quota(self, key, max_wait):
            calls.append((key, max_wait))
            return False

        def _ensure_connected(self):
            return True

        _quote_ctx = SimpleNamespace(request_history_kline=lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("quota-full path must not request history")))

    router.futu = _Futu()
    result = router.get_spy_context()
    assert result["spy_price"] == 700.0
    assert "spy_ma200" not in result
    assert calls == [("D::US.SPY", 0.0)]


def test_close_with_stuck_prewarm_does_not_disconnect_and_reconnect(router):
    started = threading.Event()
    release = threading.Event()
    calls = []

    class _Futu:
        def _daily_disk_load(self):
            started.set()
            release.wait(timeout=2)

        def disconnect(self):
            calls.append("disconnect")

    router.futu = _Futu()
    router.get_spy_context = lambda: calls.append("spy")
    router.get_vix_or_none = lambda: calls.append("vix")
    assert router.start_runtime_prewarm(interval_sec=5) is True
    assert started.wait(timeout=1)
    router.close()  # 有界 join 后旧线程仍未退出
    assert calls == []  # 不得先 disconnect 让旧线程稍后重连
    release.set()
    router._prewarm_thread.join(timeout=2)
    assert not router._prewarm_thread.is_alive()
    assert calls == ["disconnect"]  # 预热线程 finally 自动完成延迟释放


def test_startup_daily_hydration_reports_real_cache_size(router):
    class _Futu:
        _daily_disk_mtime_ns = 123
        _daily_kline_cache = {"US.PAL": [{"close": 1}]}

        def _daily_disk_load(self):
            pass

    router.futu = _Futu()
    assert router.prewarm_daily_disk_snapshot() == {
        "status": "ok", "cache_symbols": 1, "mtime_ns": 123}
    router.futu = None
    assert router.prewarm_daily_disk_snapshot()["status"] == "disabled"


def test_main_startup_orders_disk_hydration_freeze_and_runtime_prewarm():
    text = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    disk = text.index("scheduler.data_router.prewarm_daily_disk_snapshot()")
    freeze = text.index('freeze_long_lived("startup")')
    start = text.index("scheduler.data_router.start_runtime_prewarm()")
    run = text.rindex("\n    scheduler.run_forever()")
    assert disk < freeze < start < run
