"""账户级日 K quota breaker / single-flight 契约（DEB-20261212 §12 A1）。"""
import pandas as pd
import pytest

from app.data.futu_lv3_provider import FutuLV3Provider
from app.data.kline_error_policy import (
    _reset_daily_kline_quota_guards_for_tests,
    daily_kline_after,
    daily_kline_before,
    daily_kline_quota_snapshot,
    record_daily_kline_quota,
)

QUOTA = "历史K线额度不足，请求失败（已用正股额度：300/300，期权额度：0/60）。额度会在7天后全部释放。"


@pytest.fixture(autouse=True)
def _reset_guard(monkeypatch):
    monkeypatch.setenv("FUTU_DAILY_K_QUOTA_BREAKER", "1")
    _reset_daily_kline_quota_guards_for_tests()
    yield
    _reset_daily_kline_quota_guards_for_tests()


def test_cross_instance_cooldown_and_singleflight_recovery():
    host, port = "127.0.0.1", 11111
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    assert daily_kline_before(host, port, now=1001.0)["action"] == "fallback"
    assert daily_kline_before(host, port, now=1002.0)["action"] == "fallback"

    probe = daily_kline_before(host, port, now=1300.0)
    assert probe["action"] == "probe"
    assert daily_kline_before(host, port, now=1300.1)["action"] == "fallback"
    daily_kline_after(probe, "success", now=1301.0)
    assert daily_kline_before(host, port, now=1301.1)["action"] == "allow"
    assert daily_kline_quota_snapshot(host, port, now=1301.1)["blocked"] is False


def test_old_success_cannot_clear_newer_cooldown_and_probe_failure_backoffs():
    host, port = "127.0.0.1", 11111
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    probe = daily_kline_before(host, port, now=1300.0)
    record_daily_kline_quota(host, port, QUOTA, now=1300.2)
    daily_kline_after(probe, "success", now=1300.3)
    assert daily_kline_quota_snapshot(host, port, now=1300.4)["blocked"] is True

    second = daily_kline_before(host, port, now=1600.4)
    assert second["action"] == "probe"
    daily_kline_after(second, "transient", "timeout", now=1601.0)
    snap = daily_kline_quota_snapshot(host, port, now=1602.0)
    assert snap["blocked"] is True and 28.9 <= snap["remaining_sec"] <= 30.0
    assert daily_kline_before(host, port, now=1602.1)["action"] == "fallback"


def test_concurrent_expired_calls_have_exactly_one_probe():
    import threading
    host, port = "127.0.0.1", 11111
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    barrier = threading.Barrier(16)
    actions = []

    def call():
        barrier.wait(timeout=2)
        actions.append(daily_kline_before(host, port, now=1300.0)["action"])

    threads = [threading.Thread(target=call) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert len(actions) == 16
    assert actions.count("probe") == 1
    assert actions.count("fallback") == 15


def test_kill_switch_returns_to_legacy_path(monkeypatch):
    host, port = "127.0.0.1", 11111
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    monkeypatch.setenv("FUTU_DAILY_K_QUOTA_BREAKER", "0")
    assert daily_kline_before(host, port, now=1001.0)["action"] == "allow"


def _live_provider(ctx):
    provider = FutuLV3Provider(host="127.0.0.1", port=11111)
    provider._connected = True
    provider._verify_connection_alive = lambda: True
    provider._quote_ctx = ctx
    provider._daily_disk_load = lambda: None
    provider._acquire_daily_kline_quota = lambda *args, **kwargs: True
    return provider


def test_second_provider_skips_wait_and_sdk_after_first_quota():
    class _Ctx:
        def __init__(self):
            self.calls = 0

        def request_history_kline(self, **kwargs):
            self.calls += 1
            return -1, QUOTA, None

    first = _live_provider(_Ctx())
    assert first.get_daily_kline("US.NVDA", count=30) is None
    assert first._quote_ctx.calls == 1

    second = _live_provider(_Ctx())
    second._acquire_daily_kline_quota = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("cooldown must bypass the 30s quota wait"))
    assert second.get_daily_kline("US.TSM", count=30) is None
    assert second._quote_ctx.calls == 0


def test_successful_probe_reopens_real_provider_path():
    record_daily_kline_quota("127.0.0.1", 11111, QUOTA, now=1000.0)

    class _Ctx:
        def __init__(self):
            self.calls = 0

        def request_history_kline(self, **kwargs):
            self.calls += 1
            return 0, pd.DataFrame([{
                "time_key": "2026-12-11 00:00:00", "open": 1, "high": 1,
                "low": 1, "close": 1, "volume": 1, "turnover": 1,
            }]), None

    provider = _live_provider(_Ctx())
    provider._daily_disk_save = lambda **kwargs: None
    assert provider.get_daily_kline("US.PROBE", count=1) is not None
    assert provider._quote_ctx.calls == 1
    snap = daily_kline_quota_snapshot("127.0.0.1", 11111)
    assert snap["blocked"] is False
    assert daily_kline_before("127.0.0.1", 11111)["action"] == "allow"
