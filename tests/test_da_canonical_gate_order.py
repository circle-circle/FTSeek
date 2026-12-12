"""DA canonical view 必须先于 Gate（测量完整性，非交易阈值变更）。"""
import json
import sys
from pathlib import Path

SKILL = Path("/root/.hermes/skills/deep-stock-analysis/scripts")


def test_pipeline_builds_canonical_view_once_before_gate():
    source = (SKILL / "pipeline.py").read_text(encoding="utf-8")
    build = source.index('adapter.to_voting_result(analysis)')
    gate = source.index('signal_gate.evaluate_signal(analysis)')
    assert build < gate
    assert source.count('adapter.to_voting_result(analysis)') == 1
    assert "Canonical voting/instruction view（必须在 Gate 前且只构造一次）" in source


def test_gate_consumes_conditions_and_rr_when_view_is_present(monkeypatch):
    import strategy_memory
    monkeypatch.setattr(strategy_memory, "get_strategy_hint", lambda **_kwargs: {})
    sys.path.insert(0, str(SKILL))
    import signal_gate

    monkeypatch.setattr(signal_gate, "_load_claim_ic_for_gate", lambda *_args, **_kwargs: None, raising=False)
    monkeypatch.setattr(signal_gate, "_load_regime_for_gate", lambda *_args, **_kwargs: None, raising=False)
    analysis = {
        "symbol": "US.TEST", "action": "BUY", "score": 7,
        "_llm_output": {"confidence": "中高"},
        "_ftseek": {"voting_result": {
            "conditions": ["price_above_vwap"],
            "entry_price": 100.0, "stop_loss": 95.0, "take_profit": 110.0,
        }},
    }
    result = signal_gate.evaluate_signal(analysis)
    assert result["strategy_hint"]["risk_reward"] == 2.0
    assert not any("无conditions" in reason for reason in result["reasons"])
