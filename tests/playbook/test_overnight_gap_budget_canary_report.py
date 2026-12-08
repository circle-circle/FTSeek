"""RFC-225 实臂无回补结算口径。"""
import pytest

from scripts import overnight_gap_budget_canary_report as report


def event(direction="LONG", fill=99.0, fee=2.0):
    return {
        "plan": {"reference_price": 100.0, "qty_before": 10},
        "remaining_qty": 6, "qty": 4, "filled_price": fill,
        "fee_breakdown": {"exit": {"total": fee}},
    }


def test_long_adverse_gap_actual_remaining_vs_no_trim():
    out = report.settle_event(event(), "LONG", "2026-12-09", 90.0)
    assert out["actual_gap_pnl"] == -60
    assert out["no_trim_gap_pnl"] == -100
    assert out["delta_gross"] == 40
    assert out["trim_slippage_usd"] == 4
    assert out["delta_net"] == 34
    assert out["winner_miss"] is False


def test_favorable_gap_and_cost_mark_winner_miss():
    out = report.settle_event(event(fill=100.0), "LONG", "2026-12-09", 110.0)
    assert out["delta_gross"] == -40
    assert out["delta_net"] == -42
    assert out["winner_miss"] is True


def test_short_direction_and_buyback_slippage():
    out = report.settle_event(event(fill=101.0), "SHORT", "2026-12-09", 110.0)
    # SHORT 遇上涨: actual=-60, no-trim=-100 ⇒ 少亏 40；回补滑点=(101-100)*4=4。
    assert out["actual_gap_pnl"] == -60 and out["delta_gross"] == 40
    assert out["trim_slippage_usd"] == 4 and out["delta_net"] == 34


def test_missing_exit_fee_is_unknown_not_zero():
    out = report.settle_event(event(fee=None), "LONG", "2026-12-09", 90.0)
    assert out["delta_net"] is None and out["winner_miss"] is None


def test_quantity_identity_fail_closed():
    bad = event()
    bad["remaining_qty"] = 5
    with pytest.raises(ValueError, match="quantity identity"):
        report.settle_event(bad, "LONG", "2026-12-09", 90.0)


def test_aggregate_ex_max_and_unknown_excluded():
    good = report.settle_event(event(), "LONG", "d", 90.0)
    bad = report.settle_event(event(fill=100), "LONG", "d", 110.0)
    unknown = report.settle_event(event(fee=None), "LONG", "d", 90.0)
    out = report.aggregate([good, bad, unknown])
    assert out["events"] == 3 and out["settled"] == 2
    assert out["sum_delta_net"] == -8  # 34 - 42
    assert out["winner_miss_n"] == 1
    assert out["sum_delta_net_ex_max_abs_event"] == 34  # 剔 |−42| 最大绝对贡献
