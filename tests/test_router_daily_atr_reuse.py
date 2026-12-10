"""DEB-20261209：full context 内日 K ATR 复用的无损契约。

覆盖缓存发布开/关、Futu→TwelveData、首次空/短后恢复、quote-only 回退。
recorded_contexts() 同时供干净 HEAD worktree 与修改树做完整字典对拍。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

import pytest

from app.data.market_data_router import MarketDataRouter
from app.data.quote_cache_policy import DATA_CACHE_PUBLICATION_ALLOWED

ET = __import__("zoneinfo").ZoneInfo("America/New_York")


def _daily_bars(n: int = 60, *, final_close: float = 107.02) -> list[dict[str, Any]]:
    today = dt.datetime.now(ET).date()
    rows = []
    for index in range(n):
        day = today - dt.timedelta(days=n - index)
        close = final_close if index == n - 1 else 100.0 + index * 0.1
        rows.append({
            "time": day.isoformat(), "open": close - 0.1,
            "high": close + 1.0, "low": close - 1.0, "close": close,
            "volume": 1_000_000 + index, "turnover": 1e8,
        })
    return rows


def _minute_bars(n: int = 35) -> list[dict[str, Any]]:
    start = dt.datetime.now(ET).replace(hour=9, minute=30, second=0, microsecond=0)
    rows = []
    for index in range(n):
        at = start + dt.timedelta(minutes=index)
        price = 101.0 + index * 0.01
        rows.append({
            "time": at.strftime("%Y-%m-%d %H:%M:%S"),
            "time_key": at.strftime("%Y-%m-%d %H:%M:%S"),
            "open": price, "high": price + 0.2, "low": price - 0.2,
            "close": price, "volume": 10_000, "turnover": 1e6,
        })
    return rows


class _FakeFutu:
    def __init__(self, daily_results: list[Any], minute_bars: list[Any]):
        self.daily_results = list(daily_results)
        self.minute_bars = minute_bars
        self.daily_calls: list[int] = []
        self.quote_calls: list[str] = []

    def get_quote(self, symbol):
        self.quote_calls.append(symbol)
        return {
            "price": 101.24, "open": 103.0, "high": 103.5, "low": 100.8,
            "prev_close": 999.0, "volume": 100_000, "turnover": 1e7,
            "change_percent": -0.93, "bid": 101.2, "ask": 101.3,
            "bid_vol": 100, "ask_vol": 100, "data_source": "recorded_futu",
        }

    def get_kline(self, symbol, ktype="K_1M", count=800):
        assert ktype == "K_1M" and count == 800
        return self.minute_bars

    def get_daily_kline(self, symbol, count=60):
        self.daily_calls.append(count)
        result = (self.daily_results.pop(0) if len(self.daily_results) > 1
                  else self.daily_results[0])
        if isinstance(result, Exception):
            raise result
        return [dict(row) for row in result] if result else result

    def get_push_tickers(self, symbol):
        return None

    def get_push_orderbook(self, symbol):
        return None


class _FakeTD:
    enabled = True

    def __init__(self, daily_result):
        self.daily_result = daily_result
        self.daily_calls: list[int] = []

    def get_daily_bars(self, symbol, count=60):
        self.daily_calls.append(count)
        if isinstance(self.daily_result, Exception):
            raise self.daily_result
        return ([dict(row) for row in self.daily_result]
                if self.daily_result else self.daily_result)

    def get_full_market_context(self, symbol):
        return None


def _run_scenario(daily_results: list[Any], *, publish: bool,
                  minute_bars: list[Any] | None = None,
                  td_result: Any = None) -> dict[str, Any]:
    futu = _FakeFutu(daily_results, _minute_bars() if minute_bars is None else minute_bars)
    td = _FakeTD(td_result) if td_result is not None else None
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.futu = futu
    router.td = td
    router.av = None
    router.fh = None
    router._daily_bars_cache = {}
    router._daily_bars_cache_ttl = 300
    router.get_vix_or_none = lambda: 15.0
    router.get_spy_context = lambda: {}
    original_get_daily = router.get_daily_bars
    router_daily_calls = []

    def counted_daily(symbol, count=30):
        router_daily_calls.append(count)
        return original_get_daily(symbol, count=count)

    router.get_daily_bars = counted_daily
    token = DATA_CACHE_PUBLICATION_ALLOWED.set(publish)
    try:
        context = router.get_full_market_context("US.TEST")
    finally:
        DATA_CACHE_PUBLICATION_ALLOWED.reset(token)
    if context is not None:
        context = dict(context)
        context.pop("timestamp", None)  # 墙钟不是本次复用语义；其余字段逐字对拍
    return {
        "context": context,
        "futu_daily_calls": futu.daily_calls,
        "td_daily_calls": td.daily_calls if td else [],
        "router_daily_calls": router_daily_calls,
    }


def _expected_atr_raw(bars: list[dict[str, Any]]) -> float:
    recent = bars[-30:]
    true_ranges = []
    for index, bar in enumerate(recent):
        high, low = float(bar["high"]), float(bar["low"])
        if index == 0:
            true_ranges.append(high - low)
        else:
            previous_close = float(recent[index - 1]["close"])
            true_ranges.append(max(high - low, abs(high - previous_close),
                                   abs(low - previous_close)))
    return sum(true_ranges[-14:]) / 14


def _expected_atr(bars: list[dict[str, Any]]) -> float:
    return round(_expected_atr_raw(bars), 2)


def recorded_contexts() -> dict[str, Any]:
    """固定输入+故障序列；基线/修改树各自调用本函数并 JSON diff。"""
    bars = _daily_bars()
    return {
        "success_no_publication": _run_scenario([bars], publish=False),
        "success_with_publication": _run_scenario([bars], publish=True),
        "futu_down_td_success_no_publication": _run_scenario(
            [RuntimeError("recorded futu outage")], publish=False, td_result=bars),
        "empty_then_recovery_no_publication": _run_scenario(
            [[], bars], publish=False),
        "short_then_recovery_no_publication": _run_scenario(
            [bars[:20], bars], publish=False),
        "empty_and_no_1m_no_publication": _run_scenario(
            [[]], publish=False, minute_bars=[]),
        "futu_and_td_down_no_publication": _run_scenario(
            [RuntimeError("recorded futu outage")], publish=False,
            td_result=RuntimeError("recorded td outage")),
    }


@pytest.mark.parametrize("publish", [False, True])
def test_successful_daily_snapshot_is_reused_without_changing_gate_inputs(publish):
    bars = _daily_bars()
    original = json.dumps(bars, sort_keys=True)
    result = _run_scenario([bars], publish=publish)
    context = result["context"]
    assert result["futu_daily_calls"] == [60]
    assert result["router_daily_calls"] == [60]
    assert context["data_source"] == "futu_lv3_daily"
    assert context["atr"] == _expected_atr(bars)
    # 生产代码用未舍入 ATR ÷ 当时日K末价，再把百分比舍入；实时价稍后才覆盖 price。
    assert context["atr_percent"] == pytest.approx(
        round(_expected_atr_raw(bars) / bars[-1]["close"] * 100, 2))
    assert context["prev_close"] == pytest.approx(107.02)
    assert context["price"] == pytest.approx(101.24)
    assert context["change_percent"] == pytest.approx((101.24 - 107.02) / 107.02 * 100, abs=0.001)
    assert json.dumps(bars, sort_keys=True) == original  # 复用不得原地改共享 bar
    from app.playbook.premarket_invalidation import evaluate_rules
    assert "B_long_knife" in evaluate_rules("BUY", context["change_percent"])


def test_futu_to_td_snapshot_is_reused_when_cache_publication_is_disabled():
    bars = _daily_bars()
    result = _run_scenario([RuntimeError("futu down")], publish=False, td_result=bars)
    assert result["futu_daily_calls"] == [60]
    assert result["td_daily_calls"] == [60]
    assert result["router_daily_calls"] == [60]
    assert result["context"]["atr"] == _expected_atr(bars)
    assert result["context"]["prev_close"] == pytest.approx(107.02)


@pytest.mark.parametrize("initial", [[], _daily_bars()[:20]])
def test_missing_or_short_initial_daily_keeps_original_recovery_reads(initial):
    bars = _daily_bars()
    result = _run_scenario([initial, bars], publish=False)
    # provider 取数地板为 60；router count=30 只在切片层可见。
    expected_router_calls = [60, 30] if initial else [60, 30, 60]
    assert result["futu_daily_calls"] == [60] * len(expected_router_calls)
    assert result["router_daily_calls"] == expected_router_calls
    context = result["context"]
    assert context["data_source"] == "futu_lv3_1m_fallback"
    assert context["atr"] == _expected_atr(bars)
    # 首次短快照仍按原逻辑供昨收；只有空快照才会第三次重取并看到恢复值。
    assert context["prev_close"] == pytest.approx(101.9 if initial else 107.02)


def test_quote_only_fallback_keeps_second_daily_read_when_first_is_empty():
    result = _run_scenario([[]], publish=False, minute_bars=[])
    assert result["futu_daily_calls"] == [60, 60]
    assert result["router_daily_calls"] == [60, 30]
    assert result["context"]["data_source"] == "futu_lv3_quote_only"
    assert not result["context"].get("atr")


def test_retained_fallback_failures_keep_original_exception_behavior():
    result = _run_scenario([RuntimeError("futu down")], publish=False,
                           td_result=RuntimeError("td down"))
    assert result["futu_daily_calls"] == [60, 60, 60]
    assert result["td_daily_calls"] == [60, 60, 60]
    assert result["context"]["data_source"] == "futu_lv3_1m_fallback"
    assert result["context"]["prev_close"] == pytest.approx(999.0)
