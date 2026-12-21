"""延长时段策略 (extended_hours_entry) 复盘判定口径钉 (2026-12-21).

背景: TradeAnalyzer 只看入场时段不看策略 → 8/8 笔 EXT 盘前单被恒判
"不合理" (issues=盘前入场 / signal_strength=0 / signal_confidence=0),
7 笔净盈利全部触发"盘前入场但净盈利"辩论推送, 而净亏的 AMD 反而不触发。

本文件钉住:
  1. EXT 盘前/盘后单不施加 "盘前入场"/"非交易时段入场"/signal_strength=0 issue
  2. EXT 盈利单 verdict=合理, 不触发辩论; EXT 亏损单 verdict=待定观察, 不触发辩论
  3. 非 EXT 盘前单仍带 "盘前入场" issue, 但不再一票定 UNREASONABLE (→ 待定观察)
  4. 非 EXT 盘前单净亏损也触发辩论 (与净盈利对称)
  5. review_loop 把 verdict_summary/debate_trades 写回 report 再 accumulate,
     推送抬头带总数且按 |净额| 降序
"""
from types import SimpleNamespace

import pytest

from app.review.trade_analyzer import TradeAnalyzer, TradeVerdict


def _ext_trade(**over):
    t = {
        "id": 2078, "strategy_id": "extended_hours_entry", "entry_session": "premarket",
        "symbol": "US.MSFT", "direction": "LONG",
        "entry_price": 458.7, "exit_price": 462.8, "quantity": 10,
        "entry_time": "2026-12-21T07:32:19-05:00", "exit_reason": "SL_TRAIL_LOCK",
        "holding_hours": 2.0, "realized_pnl": 41.0, "fees_est": 4.15, "pnl_net": 36.85,
        "pnl_pct": 0.0089, "signal_strength": 0, "signal_confidence": 0.0,
    }
    t.update(over)
    return t


def _premarket_plain(**over):
    """非 EXT 策略的盘前单 (带 LLM 信号, 避开 signal_strength=0 的干扰)."""
    t = {
        "id": 9001, "strategy_id": "playbook_sim", "entry_session": "",
        "symbol": "US.X", "direction": "LONG",
        "entry_price": 100.0, "exit_price": 101.0, "quantity": 20,
        "entry_time": "2026-12-21T07:30:00-05:00", "exit_reason": "SL_BREAKEVEN",
        "holding_hours": 1.5, "realized_pnl": 50.0, "fees_est": 5.0, "pnl_net": 45.0,
        "pnl_pct": 0.01, "signal_strength": 55, "signal_confidence": 0.6,
    }
    t.update(over)
    return t


@pytest.fixture
def analyzer():
    return TradeAnalyzer(db_path=":memory:")


class TestExtStrategyNotPenalized:
    def test_ext_premarket_profitable_is_reasonable(self, analyzer):
        a = analyzer._analyze_single_trade(_ext_trade(), {})
        assert a.verdict == TradeVerdict.REASONABLE
        joined = " ".join(a.issues)
        assert "盘前入场" not in joined
        assert "signal_strength=0" not in joined
        assert "signal_confidence=0" not in joined
        assert a.needs_debate is False
        assert "策略声明时段" in a.timing_assessment

    def test_ext_afterhours_not_flagged_as_nontrading(self, analyzer):
        a = analyzer._analyze_single_trade(
            _ext_trade(entry_time="2026-12-21T17:30:00-05:00",
                       entry_session="afterhours"), {})
        assert a.verdict == TradeVerdict.REASONABLE
        assert "非交易时段入场" not in " ".join(a.issues)
        assert "策略声明时段" in a.timing_assessment

    def test_ext_losing_trade_observe_without_debate(self, analyzer):
        a = analyzer._analyze_single_trade(
            _ext_trade(realized_pnl=-10.53, fees_est=4.14, pnl_net=-14.67,
                       pnl_pct=-0.0023), {})
        assert a.verdict == TradeVerdict.OBSERVE
        assert a.needs_debate is False
        assert a.issues == []


class TestNonExtPremarketSymmetric:
    def test_premarket_not_sufficient_for_unreasonable(self, analyzer):
        a = analyzer._analyze_single_trade(_premarket_plain(), {})
        assert "盘前入场" in " ".join(a.issues), "前置: 非 EXT 盘前单仍带 issue"
        assert a.verdict == TradeVerdict.OBSERVE  # 不再一票 UNREASONABLE
        assert a.needs_debate is True
        assert "净盈利" in a.debate_reason

    def test_premarket_loss_also_debated(self, analyzer):
        a = analyzer._analyze_single_trade(
            _premarket_plain(realized_pnl=-10.0, fees_est=5.0, pnl_net=-15.0,
                             pnl_pct=-0.004), {})
        assert "盘前入场" in " ".join(a.issues)
        assert a.verdict == TradeVerdict.OBSERVE
        assert a.needs_debate is True
        assert "净亏损" in a.debate_reason
        assert "$15.00" in a.debate_reason


def _run_loop(report, monkeypatch):
    sent = []
    captured = {}

    class _Notifier:
        def send_text(self, msg):
            sent.append(msg)

    monkeypatch.setattr("app.core.review_loop.get_issue_detector",
                        lambda: SimpleNamespace(detect=lambda _r: []))
    monkeypatch.setattr("app.core.review_loop.get_action_executor",
                        lambda **_kw: SimpleNamespace(execute=lambda *a, **k: None,
                                                      get_action_log=lambda: []))
    monkeypatch.setattr("app.core.review_loop.get_effect_tracker",
                        lambda: SimpleNamespace(record_action=lambda *a: None,
                                                get_pending_checks=lambda: []))
    monkeypatch.setattr("app.core.issue_registry.get_issue_registry",
                        lambda: SimpleNamespace(record_issue=lambda **k: SimpleNamespace(status="new"),
                                                fingerprint=lambda *a: "fp",
                                                mark_resolved=lambda *a, **k: None,
                                                archive_resolved=lambda **k: None,
                                                get_summary=lambda: {}))
    monkeypatch.setattr(
        "app.review.experience_accumulator.ExperienceAccumulator",
        lambda: SimpleNamespace(accumulate=lambda r: (
            captured.update(r),
            {"lessons_extracted": 0, "lessons_persisted": 0, "lesson_count": 0})[1]),
    )
    from app.core.review_loop import run_review_loop
    res = run_review_loop(report, notifier=_Notifier())
    return res, sent, captured


def _ta(trade_id, net, debate=True, verdict="待定观察"):
    return {
        "trade_id": trade_id, "symbol": f"US.S{trade_id}", "direction": "LONG",
        "realized_pnl": net + 5.0, "net_pnl": net, "verdict": verdict,
        "needs_debate": debate,
        "debate_reason": ("盘前入场但净盈利" if net > 0 else "盘前入场但净亏损") + f" ({net:+.2f})",
    }


def test_review_loop_wires_verdict_and_debate_into_report(monkeypatch):
    report = {"trade_analyses": [
        _ta(1, 10.0), _ta(2, -30.0), _ta(3, 500.0), _ta(4, 20.0), _ta(5, 1.0, debate=False, verdict="合理"),
    ]}
    _res, sent, captured = _run_loop(report, monkeypatch)
    assert captured["verdict_summary"] == {"待定观察": 4, "合理": 1}
    assert [d["trade_id"] for d in captured["debate_trades"]] == [3, 2, 4, 1]
    assert len(captured["debate_trades"]) == 4
    # 推送: 带总数 + 按 |净额| 降序取前 3
    assert sent and sent[0].startswith("🔍 交易辩论触发（共 4 笔，展示前 3）")
    body = sent[0]
    assert body.index("#3 ") < body.index("#2 ") < body.index("#4 ")
    assert "#1 " not in body  # 第 4 位被截断
    assert "展示前 3" in body


def test_review_loop_push_scope_when_exactly_three(monkeypatch):
    report = {"trade_analyses": [_ta(1, 10.0), _ta(2, 20.0), _ta(3, 30.0)]}
    _res, sent, _captured = _run_loop(report, monkeypatch)
    assert sent and sent[0].startswith("🔍 交易辩论触发（共 3 笔）")
    assert "展示前" not in sent[0]
