"""DEB-20261202 C2 轻量入场上下文：同源 VWAP 与门判定等价。"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock
import json
import sys

import pytest

import app.data.market_data_router as market_data_router
from app.data.market_data_router import MarketDataRouter, _intraday_vwap_from_klines
from app.playbook.entry_data_fetch import fetch_entry_data
from app.playbook.trigger_context_equivalence import compare_trigger_contexts


def _bars(day="2026-12-01", n=5):
    rows = [{"time_key": "2026-11-30 15:59:00", "high": 99, "low": 97,
             "close": 98, "volume": 100}]
    for i in range(n):
        price = 100.0 + i
        rows.append({"time_key": f"{day} 09:{30 + i:02d}:00", "high": price + 1,
                     "low": price - 1, "close": price, "volume": 100 + i})
    return rows


def test_intraday_vwap_ssot_filters_previous_day_and_requires_five_bars():
    # high/low 对称，typical=close；但成交量递增，必须按量加权而非简单平均。
    expected = sum((100.0 + i) * (100 + i) for i in range(5)) / sum(100 + i for i in range(5))
    assert _intraday_vwap_from_klines(_bars(), "2026-12-01") == pytest.approx(expected)
    assert _intraday_vwap_from_klines(_bars(n=4), "2026-12-01") == 0.0
    assert _intraday_vwap_from_klines(_bars(), "2026-12-02") == 0.0


def test_light_context_uses_quote_and_minute_k_without_daily_or_indicators():
    from app.utils.timezone import now_et
    today = now_et().date().isoformat()
    bars = _bars(day=today)
    expected = sum((100.0 + i) * (100 + i) for i in range(5)) / sum(100 + i for i in range(5))
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.futu = SimpleNamespace(get_kline=Mock(return_value=bars))
    router.get_quote = Mock(return_value={
        "price": 104.0, "high": 106.0, "low": 99.0, "prev_close": 100.0,
        "change_percent": 4.0, "volume": 12345, "data_source": "futu_lv3_push"})
    router.get_daily_bars = Mock(side_effect=AssertionError("light path must not fetch daily K"))
    ctx = router.get_entry_trigger_context("US.A")
    assert ctx["price"] == 104.0 and ctx["change_percent"] == 4.0
    assert ctx["vwap_intraday"] == pytest.approx(expected)
    assert ctx["vwap"] == ctx["vwap_intraday"]
    assert ctx["data_source"] == "entry_trigger_light:futu_lv3_push"
    router.futu.get_kline.assert_called_once_with("US.A", ktype="K_1M", count=800)
    router.get_daily_bars.assert_not_called()


def test_full_light_pair_uses_one_read_only_entry_fetch_call():
    pair = {"full": {"price": 101}, "light": {"price": 102}}
    router = SimpleNamespace(get_full_and_entry_trigger_context=Mock(return_value=pair))
    result = fetch_entry_data(SimpleNamespace(), "trigger_context", router,
                              "get_full_and_entry_trigger_context", "US.A")
    assert result is pair
    router.get_full_and_entry_trigger_context.assert_called_once_with("US.A")


def test_light_failure_cannot_suppress_successful_full_context():
    router = MarketDataRouter.__new__(MarketDataRouter)
    full = {"price": 101.0, "vwap_intraday": 100.0}
    router.get_full_market_context = Mock(return_value=full)
    router.get_entry_trigger_context = Mock(side_effect=RuntimeError("light unavailable"))
    result = router.get_full_and_entry_trigger_context("US.A")
    assert result["full"] is full and result["light"] is None
    assert "light unavailable" in result["light_error"]
    assert result["timing"]["full_s"] >= 0 and result["timing"]["light_s"] >= 0
    assert result["timing"]["light_after_warm_full_cache"] is True


def test_full_budget_guard_skips_light_instead_of_extending_critical_wait(monkeypatch):
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.get_full_market_context = Mock(return_value={"price": 101.0})
    router.get_entry_trigger_context = Mock()
    monkeypatch.setattr(market_data_router.time, "monotonic",
                        Mock(side_effect=[0.0, 2.1, 2.1, 2.1]))
    result = router.get_full_and_entry_trigger_context("US.A")
    assert result["full"]["price"] == 101.0 and result["light"] is None
    assert result["light_error"] == "skipped_full_budget_guard"
    router.get_entry_trigger_context.assert_not_called()


def test_full_budget_guard_skips_light_when_remaining_budget_is_too_small(monkeypatch):
    """full=1.9s 时旧经验守卫会放行 light；新守卫按剩余预算跳过，保住 full。"""
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.get_full_market_context = Mock(return_value={"price": 101.0})
    router.get_entry_trigger_context = Mock(return_value={"price": 101.0})
    monkeypatch.setattr(market_data_router.time, "monotonic",
                        Mock(side_effect=[0.0, 1.9, 1.9, 1.9]))
    result = router.get_full_and_entry_trigger_context("US.A")
    assert result["full"]["price"] == 101.0 and result["light"] is None
    assert result["light_error"] == "skipped_full_budget_guard"
    router.get_entry_trigger_context.assert_not_called()


def test_full_budget_guard_allows_light_when_budget_is_ample(monkeypatch):
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.get_full_market_context = Mock(return_value={"price": 101.0})
    light = {"price": 101.0, "vwap_intraday": 100.0}
    router.get_entry_trigger_context = Mock(return_value=light)
    monkeypatch.setattr(market_data_router.time, "monotonic",
                        Mock(side_effect=[0.0, 0.5, 0.5, 0.6]))
    result = router.get_full_and_entry_trigger_context("US.A")
    assert result["full"]["price"] == 101.0 and result["light"] is light
    assert result["light_error"] is None
    router.get_entry_trigger_context.assert_called_once_with("US.A")


def test_pair_reuses_full_quote_and_klines_without_second_sdk_read():
    from app.utils.timezone import now_et
    bars = _bars(day=now_et().date().isoformat())
    expected = sum((100.0 + i) * (100 + i) for i in range(5)) / sum(100 + i for i in range(5))
    quote = {"price": 104.0, "high": 106.0, "low": 99.0, "prev_close": 100.0,
             "change_percent": 4.0, "volume": 12345, "data_source": "futu_lv3_push"}
    full = {"price": 104.0, "vwap_intraday": expected}
    router = MarketDataRouter.__new__(MarketDataRouter)

    def full_read(symbol, *, _entry_parts=None):
        assert symbol == "US.A"
        _entry_parts.update(quote=quote, klines=bars)
        return full

    router.get_full_market_context = Mock(side_effect=full_read)
    router.get_quote = Mock(side_effect=AssertionError("pair must not reread quote"))
    router.futu = SimpleNamespace(get_kline=Mock(
        side_effect=AssertionError("pair must not reread K_1M")))
    result = router.get_full_and_entry_trigger_context("US.A")
    assert result["full"] is full
    assert result["light"]["price"] == 104.0
    assert result["light"]["vwap_intraday"] == pytest.approx(expected)
    assert result["timing"]["shared_full_inputs"] is True
    router.get_quote.assert_not_called()
    router.futu.get_kline.assert_not_called()


def test_compare_gate_decisions_not_just_numeric_field_differences():
    full = {"price": 101.0, "vwap_intraday": 100.0, "change_percent": 1.0}
    light = {"price": 101.0, "vwap_intraday": 100.0, "change_percent": 1.0}
    same = compare_trigger_contexts(full, light, is_short=False, entry_price=100.0)
    assert same["evaluable"] and same["all_gate_decisions_equal"]
    assert same["full_vwap_decision"] == "aligned"

    # 1% 价格漂移足以改变 LONG 的 0.3% VWAP 方向门，必须暴露分歧。
    changed = compare_trigger_contexts(full, {**light, "price": 99.0},
                                       is_short=False, entry_price=100.0)
    assert not changed["gate_equal"]["vwap"]
    assert not changed["all_gate_decisions_equal"]
    assert changed["full_vwap_decision"] == "aligned"
    assert changed["light_vwap_decision"] == "wrong_side"


def test_missing_vwap_is_explicit_fail_open_equivalence_not_zero_price():
    full = {"price": 101.0, "vwap_intraday": 0.0}
    light = {"price": 101.0}
    result = compare_trigger_contexts(full, light, is_short=True, entry_price=100.0)
    assert result["full_vwap_decision"] == result["light_vwap_decision"] == "missing"
    assert result["vwap_delta_pct"] is None
    assert result["all_gate_decisions_equal"]


def test_missing_price_is_not_evaluable_even_when_both_gate_results_are_false():
    result = compare_trigger_contexts({}, {}, is_short=False, entry_price=100.0)
    assert not result["evaluable"]
    assert not result["all_gate_decisions_equal"]


def _report_row(day="2026-12-02", gate_equal=True, light_s=0.01):
    return {"date": day, "symbol": "US.A", "trigger_context_timing": {"light_s": light_s},
            "trigger_context_equivalence": {
                "schema": "c2_trigger_context_equiv_v1", "evaluable": True,
                "price_delta_pct": 0.001, "vwap_delta_pct": 0.002,
                "full": {"vwap_intraday": 100.0},
                "light": {"vwap_intraday": 100.002},
                "gate_equal": {"band": gate_equal, "vwap": True, "extreme_gap": True}}}


def test_equivalence_report_requires_ten_days_and_three_hundred_pairs():
    from scripts.trigger_context_equivalence_report import summarize
    rows = [_report_row(day=f"2026-12-{2 + i:02d}") for i in range(9) for _ in range(34)]
    report = summarize(rows)
    assert report["sample"]["evaluable_n"] == 306
    assert report["sample"]["days"] == 9
    assert report["verdict"] == "KEEP_SHADOW"
    assert not report["gates"]["days>=10"]


def test_equivalence_report_zero_disagreement_gate_cannot_be_bypassed():
    from scripts.trigger_context_equivalence_report import summarize
    days = ["2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06",
            "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    rows = [_report_row(day=day) for day in days for _ in range(30)]
    good = summarize(rows)
    assert good["verdict"] == "EQUIVALENT_FOR_REVIEW"
    assert good["production_switch_implemented"] is False
    bad = summarize(rows + [_report_row(day=days[-1], gate_equal=False)])
    assert bad["verdict"] == "NOT_EQUIVALENT_DO_NOT_SWITCH"
    assert bad["gate_disagreements"] == {"band": 1}


def test_cli_jsonl_reader_yields_each_valid_row_exactly_once(tmp_path, monkeypatch):
    from scripts import trigger_context_equivalence_report as report
    source = tmp_path / "input.jsonl"
    output = tmp_path / "out.json"
    source.write_text(json.dumps(_report_row()) + "\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["report", "--input", str(source),
                                      "--output", str(output)])
    assert report.main() == 0
    result = json.loads(output.read_text())
    assert result["sample"]["rows_with_comparison"] == 1
    assert result["sample"]["evaluable_n"] == 1
