"""Archived from tests/coordinator/test_smart_relevance.py; not collected by active pytest."""


def test_embedding_matcher_lazy_load_no_dep():
    from app.news_v2.quality.embedding_matcher import EmbeddingMatcher
    em = EmbeddingMatcher()
    available = em.is_available()
    assert available in (True, False)


def test_embedding_matcher_match_when_unavailable_returns_empty():
    from app.news_v2.quality.embedding_matcher import EmbeddingMatcher
    em = EmbeddingMatcher()
    em._available = False
    result = em.match_news_to_tickers("Some news")
    assert result == []
