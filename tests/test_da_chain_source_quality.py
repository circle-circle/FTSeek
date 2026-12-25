"""DA source-quality summary contracts."""
from scripts.da_chain_contract_audit import source_quality_summary


def _quality(setup, mode, status, *, timestamp="AVAILABLE", fresh=0):
    return {
        "setup_type": setup,
        "evidence_mode": mode,
        "quality_status": status,
        "market_timestamp_status": timestamp,
        "claim_count": 2,
        "linked_claim_count": 1,
        "unlinked_claim_count": 1,
        "declared_event_claim_count": 1 if setup == "EVENT" else 0,
        "fresh_linked_event_claim_count": fresh,
        "fresh_reference_count": fresh,
        "old_background_reference_count": 3,
    }


def test_source_quality_summary_counts_modes_industries_and_unavailable():
    analyses = {
        "US.EVENT": {
            "direction": "BUY", "industry": "Technology",
            "recommendation_evidence": {
                "source_quality": _quality("EVENT", "EVENT_WITH_FRESH_LINK", "AUDITABLE", fresh=1),
            },
        },
        "US.STALE": {
            "direction": "SELL_SHORT", "industry": "Technology",
            "recommendation_evidence": {
                "source_quality": _quality("EVENT", "EVENT_UNLINKED_OR_STALE", "NEEDS_REVIEW"),
            },
        },
        "US.TECH": {
            "direction": "BUY", "industry": "Retail",
            "recommendation_evidence": {
                "source_quality": _quality("TECHNICAL", "TECHNICAL_WITH_MARKET_TIMESTAMP", "AUDITABLE"),
            },
        },
        "US.OLD": {"direction": "SKIP", "industry": "UNKNOWN", "recommendation_evidence": {}},
    }
    summary = source_quality_summary(analyses)
    assert summary["analyses"] == 4
    assert summary["actionable_n"] == 3
    assert summary["setup_type_counts"] == {"EVENT": 2, "TECHNICAL": 1}
    assert summary["evidence_mode_counts"]["EVENT_WITH_FRESH_LINK"] == 1
    assert summary["quality_status_counts"] == {"AUDITABLE": 2, "NEEDS_REVIEW": 1, "UNAVAILABLE": 1}
    assert summary["actionable_industry_counts"] == {"Technology": 2, "Retail": 1}
    assert summary["top_actionable_industry"] == "Technology"
    assert summary["top_actionable_industry_share"] == 0.6667
    assert summary["totals"]["fresh_linked_event_claim_count"] == 1
    assert summary["totals"]["old_background_reference_count"] == 9
    assert summary["by_symbol"]["US.OLD"]["status"] == "UNAVAILABLE"


def test_source_quality_summary_missing_timestamp_and_no_actionable_are_explicit():
    analyses = {
        "US.SKIP": {
            "direction": "SKIP", "industry": "UNKNOWN",
            "recommendation_evidence": {
                "source_quality": _quality("NOT_APPLICABLE", "NOT_APPLICABLE", "NOT_APPLICABLE", timestamp="MISSING"),
            },
        },
    }
    summary = source_quality_summary(analyses)
    assert summary["actionable_n"] == 0
    assert summary["top_actionable_industry"] is None
    assert summary["top_actionable_industry_share"] is None
    assert summary["totals"]["market_timestamp_missing"] == 1
