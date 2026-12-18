"""逐笔分析与聚合的净额合同：已知净、真实零、未知净不得混淆。"""
from app.review.trade_analyzer import TradeAnalyzer, aggregate_weekly_analyses


def _analysis(**changes):
    trade = {
        "id": 1, "symbol": "US.TEST", "direction": "LONG",
        "entry_price": 100.0, "exit_price": 101.0, "quantity": 20,
        "realized_pnl": 104.0, "fees_est": 4.0, "pnl_net": 100.0,
        "pnl_pct": 0.0, "exit_reason": "MANUAL", "holding_hours": 1.0,
        "signal_strength": 80, "signal_confidence": 80,
        "entry_time": "2026-12-18T09:30:00-05:00",
    }
    trade.update(changes)
    return TradeAnalyzer()._analyze_single_trade(trade, {})


def test_known_net_is_not_na_when_gross_and_fee_are_known():
    result = _analysis().to_dict()
    assert result["net_pnl"] == 100.0
    assert result["realized_pnl"] == 104.0


def test_known_net_without_gross_does_not_crash_aggregate():
    analysis = _analysis(realized_pnl=None, fees_est=None, pnl_net=10.0)
    result = analysis.to_dict()
    assert result["net_pnl"] == 10.0
    assert result["realized_pnl"] == 0
    aggregate = aggregate_weekly_analyses([result])
    assert aggregate["has_data"] is True and aggregate["total_trades"] == 1


def test_unknown_net_is_none_and_generates_no_pnl_learning_conclusion():
    analysis = _analysis(pnl_net=None, fees_est=None)
    result = analysis.to_dict()
    assert result["net_pnl"] is None
    assert result["pnl_attribution"] == "净收益不可测（净额/费用证据缺失）"
    assert result["needs_debate"] is False
    assert result["suggestions"] == []


def test_real_zero_is_breakeven_not_loss_or_missing():
    analysis = _analysis(realized_pnl=4.0, fees_est=4.0, pnl_net=0.0)
    result = analysis.to_dict()
    assert result["net_pnl"] == 0.0
    assert result["pnl_attribution"].startswith("持平退出")
    assert result["needs_debate"] is False
