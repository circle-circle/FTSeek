"""账户级日 K quota breaker / single-flight 契约（DEB-20261212 §12 A1）。"""
import logging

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
            # 2027-01-02: 原固定 2026-12-11 会随真实日期超过 provider 的 10 天
            # 新鲜度门而超时（时间炸弹），改为动态最近交易日，探测语义不变。
            from datetime import datetime, timedelta
            recent = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
            return 0, pd.DataFrame([{
                "time_key": recent, "open": 1, "high": 1,
                "low": 1, "close": 1, "volume": 1, "turnover": 1,
            }]), None

    provider = _live_provider(_Ctx())
    provider._daily_disk_save = lambda **kwargs: None
    assert provider.get_daily_kline("US.PROBE", count=1) is not None
    assert provider._quote_ctx.calls == 1
    snap = daily_kline_quota_snapshot("127.0.0.1", 11111)
    assert snap["blocked"] is False
    assert daily_kline_before("127.0.0.1", 11111)["action"] == "allow"


# ---- B3 观测补齐契约（DEB-20261212 §15.4/§15.6）：fallback 在 INFO 级可测 ----

def _quota_logs(caplog, token):
    return [r.getMessage() for r in caplog.records
            if "DailyKQuota" in r.getMessage() and token in r.getMessage()]


def test_fallback_aggregate_info_throttle_and_episode_totals(caplog):
    """episode 首笔 fallback 立即 INFO；60s 节流窗内静默计数；收尾带 episode 总量。"""
    host, port = "127.0.0.1", 11111
    caplog.set_level(logging.INFO, logger="app.data.kline_error_policy")
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)

    assert daily_kline_before(host, port, now=1001.0)["action"] == "fallback"
    first = _quota_logs(caplog, "quota_breaker_fallback")
    assert len(first) == 1 and "episode_fallback=1" in first[0]

    # 节流窗内 59 笔：计数累加但不再落 INFO（防 806 标的刷屏）
    for t in range(1002, 1061):
        assert daily_kline_before(host, port, now=float(t))["action"] == "fallback"
    assert len(_quota_logs(caplog, "quota_breaker_fallback")) == 1
    assert daily_kline_quota_snapshot(host, port, now=1060.0)["fallback_count"] == 60

    # 跨窗聚合第二条，episode 计数连续
    daily_kline_before(host, port, now=1061.0)
    second = _quota_logs(caplog, "quota_breaker_fallback")
    assert len(second) == 2 and "episode_fallback=61" in second[1]

    probe = daily_kline_before(host, port, now=1300.0)
    assert probe["action"] == "probe"
    assert len(_quota_logs(caplog, "quota_breaker_probe")) == 1
    daily_kline_after(probe, "success", now=1301.0)
    close = _quota_logs(caplog, "恢复探测成功")
    assert len(close) == 1 and "episode_fallback=61" in close[0]

    snap = daily_kline_quota_snapshot(host, port, now=1301.1)
    assert snap["fallback_count"] == 61
    assert snap["episode_fallback_count"] == 61  # 成功不清零，留作收尾核对
    assert snap["open_count"] == 1 and snap["probe_count"] == 1


def test_new_quota_error_starts_new_episode_and_first_fallback_logs(caplog):
    """冷却期内再撞 quota＝新 episode：计数清零、首笔 fallback 不受上一 episode 节流。"""
    host, port = "127.0.0.1", 11111
    caplog.set_level(logging.INFO, logger="app.data.kline_error_policy")
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    daily_kline_before(host, port, now=1001.0)
    daily_kline_before(host, port, now=1002.0)  # 节流窗内，episode=2 不落日志

    record_daily_kline_quota(host, port, QUOTA, now=1100.0)
    daily_kline_before(host, port, now=1101.0)
    logs = _quota_logs(caplog, "quota_breaker_fallback")
    assert len(logs) == 2
    assert "episode_fallback=1" in logs[0]
    assert "episode_fallback=1" in logs[1] and "total_fallback=3" in logs[1]
    snap = daily_kline_quota_snapshot(host, port, now=1101.0)
    assert snap["fallback_count"] == 3 and snap["episode_fallback_count"] == 1
    assert snap["open_count"] == 2


def test_kill_switch_emits_no_quota_telemetry(caplog, monkeypatch):
    host, port = "127.0.0.1", 11111
    caplog.set_level(logging.INFO, logger="app.data.kline_error_policy")
    monkeypatch.setenv("FUTU_DAILY_K_QUOTA_BREAKER", "0")
    record_daily_kline_quota(host, port, QUOTA, now=1000.0)
    assert daily_kline_before(host, port, now=1001.0)["action"] == "allow"
    assert _quota_logs(caplog, "DailyKQuota") == []
