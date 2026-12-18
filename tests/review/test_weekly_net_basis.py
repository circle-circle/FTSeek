"""周报净额聚合与月报共用同一未知净额合同。"""
import pytest

from app.review.weekly_review import WeeklyReviewGenerator


def _summary(rows):
    return WeeklyReviewGenerator.__new__(WeeklyReviewGenerator)._generate_summary(rows, rows)


def test_weekly_known_net_and_real_zero_have_same_denominator():
    rows = [
        {"realized_pnl": 14.0, "fees_est": 4.0, "pnl_net": 10.0},
        {"realized_pnl": 4.0, "fees_est": 4.0, "pnl_net": 0.0},
    ]
    summary = _summary(rows)
    assert summary["total_pnl_net"] == pytest.approx(10.0)
    assert summary["net_measurable_n"] == 2
    assert summary["net_unknown_count"] == 0
    assert summary["win_rate_net"] == 0.5


def test_weekly_unknown_net_is_not_zero_or_gross():
    rows = [{"realized_pnl": 50.0, "fees_est": None, "pnl_net": None}]
    summary = _summary(rows)
    assert summary["total_pnl_net"] is None
    assert summary["net_measurable_n"] == 0
    assert summary["net_unknown_count"] == 1
    assert summary["win_rate_net"] is None
