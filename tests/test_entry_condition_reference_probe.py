import pytest

from scripts.entry_condition_reference_probe import (
    atr14_before,
    bucket_scan,
    family_of,
    is_entry_wrong,
    mae_pct_of_notional,
    session_min_bucket,
    stop_distance_pct,
    stop_geometry,
    vix_bucket,
)


def test_entry_wrong_label():
    assert is_entry_wrong(0.1, -5.0) is True
    assert is_entry_wrong(0.29, -0.01) is True
    assert is_entry_wrong(0.3, -5.0) is False
    assert is_entry_wrong(0.5, -5.0) is False
    assert is_entry_wrong(0.1, 5.0) is False
    assert is_entry_wrong(None, -5.0) is False
    assert is_entry_wrong(0.1, None) is False


@pytest.mark.parametrize("reason,family", [
    ("SL_INITIAL", "entry_wrong"),
    ("MFE_STALL_EXIT", "entry_stall"),
    ("TIME_EXIT", "entry_stall"),
    ("OVERNIGHT_GAP_STOP", "overnight_gap"),
    ("DEAD_SIGNAL_EXIT", "dead_signal"),
    ("SL_TRAIL_LOCK", "winner"),
    ("PRE_CLOSE_EXIT", "winner"),
    ("SL_BREAKEVEN", "breakeven"),
    ("SOMETHING_NEW", "other"),
    (None, "other"),
])
def test_family_mapping(reason, family):
    assert family_of(reason) == family


@pytest.mark.parametrize("entry_time,expected", [
    ("2026-12-04T09:30:00-05:00", "open_0930_0945"),
    ("2026-12-04T09:44:59-05:00", "open_0930_0945"),
    ("2026-12-04T09:45:00-05:00", "open_0945_1030"),
    ("2026-12-04T10:29:00-05:00", "open_0945_1030"),
    ("2026-12-04T10:30:00-05:00", "midday_1030_1300"),
    ("2026-12-04T13:00:00-05:00", "late_1300_1600"),
    ("2026-12-04T16:30:00-05:00", "off_rth"),
    ("", None),
    ("not-a-timestamp", None),
])
def test_session_min_bucket(entry_time, expected):
    assert session_min_bucket(entry_time) == expected


def test_vix_bucket_boundaries():
    assert vix_bucket(17.99) == "vix_lt_18"
    assert vix_bucket(18.0) == "vix_18_22"
    assert vix_bucket(21.99) == "vix_18_22"
    assert vix_bucket(22.0) == "vix_22_28"
    assert vix_bucket(28.0) == "vix_ge_28"
    assert vix_bucket(None) is None


def test_stop_distance_is_direction_aware():
    assert stop_distance_pct(100.0, 95.0, "LONG") == pytest.approx(5.0)
    assert stop_distance_pct(100.0, 105.0, "SHORT") == pytest.approx(5.0)
    assert stop_distance_pct(100.0, 105.0, "SELL_SHORT") == pytest.approx(5.0)
    assert stop_distance_pct(100.0, 95.0, None) == pytest.approx(5.0)
    assert stop_distance_pct(None, 95.0, "LONG") is None
    assert stop_distance_pct(0, 95.0, "LONG") is None
    assert stop_distance_pct(100.0, None, "LONG") is None


def test_mae_unit_conversion_guards_against_dollar_percent_mixup():
    # 98.23 美元总浮亏 / (364.17 * 5 股) = 5.39%, 不是 26.97% (漏乘股数) 也不是 98.23% (漏换算)
    assert mae_pct_of_notional(98.23, 364.17, 5) == pytest.approx(5.394, abs=0.001)
    # 5 美元总浮亏在 364.17*5 名义本金上只有 0.27%, 不得被判成「穿过 5% 止损」
    assert mae_pct_of_notional(5.0, 364.17, 5) < 5.0
    assert mae_pct_of_notional(-3.0, 100.0, 10) == pytest.approx(0.3)
    # position_size 缺省沿用写入侧的 100
    assert mae_pct_of_notional(50.0, 100.0, None) == pytest.approx(0.5)
    assert mae_pct_of_notional(5.0, None, 5) is None
    assert mae_pct_of_notional(5.0, 0, 5) is None


def _bars(n, tr=2.0, start_day=1):
    bars = []
    for i in range(n):
        bars.append({
            "time": f"2026-11-{start_day + i:02d} 00:00:00",
            "open": 100.0, "high": 100.0 + tr / 2, "low": 100.0 - tr / 2, "close": 100.0,
        })
    return bars


def test_atr14_ignores_trade_day_bar():
    bars = _bars(30)
    trade_date = "2026-12-01"
    calm = atr14_before(bars, trade_date)
    assert calm == pytest.approx(2.0)
    bars.append({"time": "2026-12-01 00:00:00", "open": 100.0, "high": 600.0,
                 "low": 100.0, "close": 500.0})
    assert atr14_before(bars, trade_date) == pytest.approx(calm)


def test_atr14_requires_enough_prior_bars():
    assert atr14_before(_bars(5), "2026-12-01") is None
    assert atr14_before([], "2026-12-01") is None


def test_bucket_scan_flags_small_samples():
    rows = [{"pnl": -1.0, "mfe": 0.1, "L_entry_wrong": True, "trade_date": "2026-12-04"}]
    out = bucket_scan(rows, lambda r: "only")
    assert out["only"]["n"] == 1
    assert out["only"]["hint_only"] is True
    assert out["only"]["entry_wrong_rate"] == 1.0
    assert out["only"]["post_cutover_n"] == 0


def test_stop_geometry_marks_stop_inside_one_atr():
    rows = [{
        "entry_session": "afterhours", "trade_date": "2026-12-04", "symbol": "US.X",
        "direction": "LONG", "entry_price": 100.0, "metadata_json": '{"stop_loss": 95.0}',
        "mae": 6.0, "mfe": 0.2, "pnl": -10.0, "L_entry_wrong": True, "family": "entry_wrong",
        "exit_reason": "SL_INITIAL",
    }]
    cache = {"symbols": {"US.X": {"bars": _bars(30, tr=20.0)}}}
    out = stop_geometry(rows, cache)["afterhours"]
    assert out["stop_distance_pct"]["p50"] == pytest.approx(5.0)
    assert out["mae_ge_stop_distance_n"] == 1
    assert out["stop_inside_1atr_n"] == 1
    assert out["stop_inside_1atr_rate"] == 1.0
    assert out["hint_only"] is True
