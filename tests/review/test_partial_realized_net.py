"""部分减仓已实现净额：按事件日计入，最终全平不双算，未知不补 0。"""
import json
from pathlib import Path

import pytest

from app.core.obsidian_writer import ObsidianWriter
from app.core.scheduler_triggers import _format_daily_review
from app.review.daily_review import DailyReviewGenerator
from app.review.net_basis import summarize_open_partial_reductions


def _partial_trade(*, closed=False, net=-147.7361, gross=-143.405, date="2026-12-21"):
    event = {"date_et": date, "qty": 43, "filled_price": 96.955,
             "gross_pnl": gross, "net_pnl": net}
    return {
        "exit_time": "2026-12-22T10:00:00-05:00" if closed else None,
        "exit_price": 96.83 if closed else None,
        "metadata_json": json.dumps({"overnight_gap_budget_canary": {"events": [event]}}),
    }


def test_open_partial_event_uses_event_date_and_derives_fee_split():
    trade = _partial_trade()
    out = summarize_open_partial_reductions([trade], "2026-12-21")
    assert out["event_n"] == out["net_measurable_n"] == 1
    assert out["net"] == pytest.approx(-147.7361)
    assert out["gross"] == pytest.approx(-143.405)
    assert out["fees"] == pytest.approx(4.3311)
    assert out["complete"] is True
    assert summarize_open_partial_reductions([trade], "2026-12-22")["event_n"] == 0


def test_closed_final_ledger_is_never_double_counted():
    out = summarize_open_partial_reductions([_partial_trade(closed=True)], "2026-12-21")
    assert out["event_n"] == 0 and out["net"] == 0


def test_missing_partial_net_is_unknown_not_gross_or_zero():
    out = summarize_open_partial_reductions([_partial_trade(net=None)], "2026-12-21")
    assert out["event_n"] == 1 and out["net_measurable_n"] == 0
    assert out["net"] == 0 and out["net_unknown_n"] == 1 and out["complete"] is False


def test_daily_summary_keeps_closed_and_partial_realized_separate():
    closed = {"symbol": "US.BA", "realized_pnl": 52.24, "fees_est": 4.32,
              "pnl_net": 47.92, "exit_price": 159.791, "pnl_pct": 0.01,
              "mfe_pct": 1.5, "holding_hours": 1, "max_drawdown": 0}
    gen = DailyReviewGenerator.__new__(DailyReviewGenerator)
    summary = gen._generate_summary(
        [closed, _partial_trade()], [closed], None,
        report_date="2026-12-21", open_trades=[_partial_trade()])
    assert summary["total_pnl"] == pytest.approx(47.92)
    assert summary["partial_realized_net"] == pytest.approx(-147.74)
    assert summary["realized_known_net"] == pytest.approx(-99.82)
    assert summary["partial_reduction_count"] == 1


def test_obsidian_and_push_render_partial_and_combined_known_net(tmp_path):
    data = {
        "date": "2026-12-21", "market": "US", "total_trades": 2,
        "win_rate": 1.0, "total_pnl": 158.08, "net_measurable_n": 11,
        "net_unknown_count": 1, "partial_reduction_count": 1,
        "partial_realized_net": -147.7361, "realized_known_net": 10.3439,
        "trades": [],
    }
    writer = ObsidianWriter(vault_path=str(tmp_path))
    path = writer.write_daily_postmarket(data)
    text = Path(path).read_text(encoding="utf-8")
    assert "全平已知净额" in text and "+158.08" in text
    assert "未平仓部分减仓已实现净额 (1 腿)" in text and "-147.74" in text
    assert "含部分减仓的已实现可核净额" in text and "+10.34" in text

    report = {"report_date": "2026-12-21", "summary": {
        "total_trades": 2, "closed_trades": 0, "winning_trades": 0,
        "total_pnl": 158.08, "total_pnl_net": 158.08, "total_pnl_gross": 242.25,
        "fees_total": 46.89, "win_rate": 0.82, "win_rate_net": 0.82,
        "avg_pnl": 14.37, "net_measurable_n": 11, "net_unknown_count": 1,
        "partial_reduction_count": 1, "partial_realized_net": -147.7361,
        "realized_known_net": 10.3439,
    }}
    pushed = _format_daily_review(report)
    assert "部分减仓已实现：-147.74" in pushed
    assert "合计已实现可核：+10.34" in pushed
