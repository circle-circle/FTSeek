"""Archived news LLM tests from tests/coordinator; not collected by active pytest."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def test_l1_news_classifier_disabled_returns_none(monkeypatch):
    import app.news_v2.processor.llm_classifier as lc
    monkeypatch.setattr(lc, "is_enabled", lambda *a, **k: False)
    result = lc.classify_news("test-id", "Test title", "Body", "test_source")
    assert result is None


def test_l1_news_classifier_lang_detection():
    from app.news_v2.processor.llm_classifier import _detect_lang
    assert _detect_lang("Apple beats Q4 earnings", "Strong revenue growth") == "en"
    assert _detect_lang("苹果公司发布Q4财报超预期", "营收强劲增长") == "zh"
    assert _detect_lang("ホンダの第4四半期決算が予想を上回る", "売上高は強力に成長") == "ja"


def test_l9_news_signal_disabled():
    from app.news_v2.processor.event_signal_generator import generate_signals_from_classification
    from app.news_v2.processor.llm_classifier import NewsClassification
    cls = NewsClassification(
        news_id="x", event_type="earnings",
        primary_tickers=["NVDA"], impacted_tickers=[],
        sentiment=0.8, time_horizon_minutes=60,
        credibility=0.9, action_hint="BUY", rationale=""
    )
    sigs = generate_signals_from_classification(cls)
    assert sigs == []


def test_l1_news_classifier_uses_model_call():
    """Original source contract from tests/coordinator/test_llm_chain_fixes.py."""
    src = (PROJECT_ROOT / "app/news_v2/processor/llm_classifier.py").read_text()
    assert "from app.llm.model_call import call_llm" in src
    assert "schema_required=" in src
    direct_old_import = "from app.llm.features.llm_helper import call_llm"
    matching_lines = [
        line for line in src.split("\n")
        if direct_old_import in line and not line.strip().startswith("#")
    ]
    assert not matching_lines
