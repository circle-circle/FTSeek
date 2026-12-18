"""盘后 AI 判词只能基于可核净样本，未知净额不得伪装成 0% 胜率。"""
from scripts.post_market_audit import synthesize_debate


def _debate(measurable_n, total_n=11):
    signal = [{"bucket": "90+极高", "cnt": total_n,
               "net_measurable_n": measurable_n, "win_rate": 0.0,
               "total_pnl": 0.0}]
    return synthesize_debate(
        strategy=[], signal=signal, exit_attr=[], regime=[],
        trend={"avg5": None},
        execution={"ghost_orphan_pct": 0, "direction": []},
        shadow=[], risk={}, plan_attr={"plan_count": 0}, lessons=[])


def test_zero_measurable_samples_do_not_generate_calibration_failure():
    result = _debate(0, total_n=11)
    assert result["consensus"] == []
    assert result["actions"] == []


def test_less_than_30_measurable_samples_do_not_generate_strategy_action():
    result = _debate(29, total_n=40)
    assert result["consensus"] == []
    assert result["actions"] == []


def test_30_measurable_samples_keep_existing_conclusion():
    result = _debate(30, total_n=40)
    assert "30笔可核" in result["consensus"][0]
    assert result["actions"]
