"""日报行动项必须以合计已实现净额为准，不允许套话反转。"""
from app.core.scheduler_triggers import _format_daily_review


def _report(net):
    return {
        "report_date": "2026-12-28",
        "summary": {
            "total_trades": 7, "closed_trades": 5, "total_pnl_net": net,
            "total_pnl_gross": 52.11, "fees_total": 22.99,
            "net_measurable_n": 5, "net_unknown_count": 0,
            "realized_known_net": net, "win_rate_net": 0.8,
        },
        "improvement_suggestions": ["今日交易执行正常，继续保持"],
    }


def test_negative_realized_net_requires_loss_review_not_normal_text():
    text = _format_daily_review(_report(-8.79))
    assert "合计已实现可核 -8.79，先核查净亏损来源" in text
    assert "执行正常" not in text and "胜率达标" not in text


def test_positive_realized_net_replaces_generic_normal_text():
    text = _format_daily_review(_report(10.0))
    assert "合计已实现可核 +10.00，按既定策略继续" in text
    assert "今日交易执行正常" not in text


def test_empty_day_does_not_emit_action_suggestions():
    report = _report(0.0)
    report["summary"].update(total_trades=0, closed_trades=0)
    text = _format_daily_review(report)
    assert "📝 下一步" not in text
