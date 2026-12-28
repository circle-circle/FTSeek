"""DA source-quality summary contracts."""
import json

from scripts.da_chain_contract_audit import audit_checkpoints, source_quality_summary, summarize_net_risk


def _quality(setup, mode, status, *, timestamp="AVAILABLE", fresh=0):
    return {
        "schema": "da_source_quality_v1",
        "record_only": True,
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


def test_source_quality_malformed_cards_are_errors_not_legacy_or_crashes():
    analyses = {
        "US.OLD": {"recommendation_evidence": {}},
        "US.BADSHAPE": {"recommendation_evidence": {"source_quality": "bad"}},
        "US.VERSION": {"recommendation_evidence": {"source_quality": {
            "schema": "da_source_quality_v2", "record_only": True,
        }}},
        "US.BADCOUNT": {"recommendation_evidence": {"source_quality": {
            **_quality("EVENT", "EVENT_WITH_FRESH_LINK", "AUDITABLE"), "claim_count": "N/A",
        }}},
        "US.BADSUM": {"recommendation_evidence": {"source_quality": {
            **_quality("EVENT", "EVENT_WITH_FRESH_LINK", "AUDITABLE"), "linked_claim_count": 0,
        }}},
        "US.BADSTATUS": {"recommendation_evidence": {"source_quality": {
            **_quality("EVENT", "EVENT_WITH_FRESH_LINK", "AUDITABLE"), "quality_status": ["AUDITABLE"],
        }}},
        "US.BADERRORS": {"recommendation_evidence": {"source_quality": {
            "schema": "da_source_quality_v1", "quality_status": "AUDIT_ERROR", "contract_errors": 123,
        }}},
        "US.PIPELINE": {"recommendation_evidence": {
            "schema_version": "recommendation_evidence_v1", "status": "ERROR", "error": "builder failed",
        }},
    }
    summary = source_quality_summary(analyses)
    assert summary["quality_status_counts"] == {
        "UNAVAILABLE": 1, "CONTRACT_ERROR": 4, "UNSUPPORTED_VERSION": 1, "AUDIT_ERROR": 2,
    }
    assert summary["verification_status"] == "UNVERIFIED"
    assert summary["by_symbol"]["US.BADSHAPE"]["status"] == "CONTRACT_ERROR"
    assert summary["by_symbol"]["US.BADSHAPE"]["quality_status"] == "CONTRACT_ERROR"
    assert summary["by_symbol"]["US.VERSION"]["status"] == "UNSUPPORTED_VERSION"
    assert summary["by_symbol"]["US.BADCOUNT"]["contract_errors"]
    assert summary["totals"] == {}


def test_source_quality_unknown_industry_does_not_create_concentration():
    analyses = {
        f"US.{i}": {
            "direction": "LONG" if i == 0 else "BUY", "industry": "UNKNOWN",
            "recommendation_evidence": {"source_quality": _quality(
                "TECHNICAL", "TECHNICAL_WITH_MARKET_TIMESTAMP", "AUDITABLE")},
        } for i in range(3)
    }
    summary = source_quality_summary(analyses)
    assert summary["actionable_n"] == 3
    assert summary["actionable_industry_classified_n"] == 0
    assert summary["top_actionable_industry"] is None
    assert summary["top_actionable_industry_share"] is None


def test_checkpoint_artifact_identity_mismatch_and_rerun_conflict(tmp_path):
    raw = {
        "symbol": "US.X", "saved_at": "2026-12-28T08:00:00-05:00",
        "user_prompt": "old-run", "_ckpt_identity": "da_checkpoint_identity_v1",
        "_ckpt_policy": "old-policy", "prompt_hash": "old-prompt",
        "event_context": {"injection_hash": "old-event"}, "collected": {},
    }
    analysis = {
        "symbol": "US.X", "timestamp": 2, "_ckpt_policy": "new-policy",
        "event_context": {"injection_hash": "new-event"},
        "_llm_output": {"direction": "BUY", "_prompt_hash": "new-prompt"},
    }
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    (ckpt / "US.X.raw.json").write_text(json.dumps(raw))
    (ckpt / "US.X.json").write_text(json.dumps(analysis))
    (ckpt / "ZZ_DUPLICATE.json").write_text(json.dumps(analysis))
    base = audit_checkpoints(ckpt, "2026-12-28")
    kinds = {issue["code"] for issue in base["artifact_issues"]}
    assert "SYMBOL_MISMATCH" in kinds
    assert "RUN_IDENTITY_MISMATCH" in kinds
    assert base["artifact_status"] == "UNVERIFIED"
    assert base["analysis_files"] == 2
    assert len(base["analyses"]) == 1
    assert len(base["artifact_manifest"]) == 3
    assert all(item["sha256"] for item in base["artifact_manifest"])


def test_checkpoint_invalid_json_is_explicit(tmp_path):
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    (ckpt / "US.BAD.json").write_text("{broken")
    base = audit_checkpoints(ckpt, "2026-12-28")
    assert base["artifact_status"] == "UNVERIFIED"
    assert base["artifact_issues"][0]["code"] == "INVALID_JSON"


def test_checkpoint_malformed_nested_types_do_not_crash(tmp_path):
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    (ckpt / "US.X.raw.json").write_text(json.dumps({"symbol": "US.X", "collected": [1]}))
    (ckpt / "US.S.raw.json").write_text(json.dumps({
        "symbol": "US.S", "collected": {"snapshot": {}, "sentiment": 1},
    }))
    (ckpt / "US.Y.json").write_text(json.dumps({"symbol": "US.Y", "_llm_output": ["bad"]}))
    (ckpt / "US.Z.json").write_text(json.dumps({
        "symbol": "US.Z", "_llm_output": {"direction": "BUY"}, "snapshot": [1],
    }))
    base = audit_checkpoints(ckpt, "2026-12-28", include_raw_research=True)
    assert base["artifact_status"] == "UNVERIFIED"
    assert {issue["code"] for issue in base["artifact_issues"]} == {"INVALID_NESTED_TYPE"}
    assert base["analyses"] == {}


def test_net_risk_summary_reports_median_capture_coverage_and_outliers():
    fills = [
        {"pnl_net": 20, "risk_metrics": {
            "status": "OK", "planned_net_rr": 2.0, "realized_r": 0.5, "planned_net_risk_usd": 40,
        }},
        {"pnl_net": -60, "risk_metrics": {
            "status": "OK", "planned_net_rr": 1.0, "realized_r": -1.5, "planned_net_risk_usd": 40,
        }},
        {"pnl_net": 0, "risk_metrics": {"status": "INVALID_GEOMETRY"}},
        {"pnl_net": 1, "risk_metrics": {
            "status": "FEES_MISSING_ASSUMED_ZERO", "planned_net_rr": 1.5,
            "realized_r": 0.1, "planned_net_risk_usd": 20,
        }},
        {"pnl_net": 0, "risk_metrics": {"status": "INVALID_QUANTITY"}},
    ]
    summary = summarize_net_risk(fills)
    assert summary["schema"] == "da_net_risk_summary_v1"
    assert summary["fills"] == 5
    assert summary["valid_n"] == 2, "费用未知的 provisional 行不得计入净统计有效样本"
    assert summary["geometry_valid_n"] == 3
    assert summary["coverage"] == 0.4
    assert summary["geometry_invalid_n"] == 1
    assert summary["quantity_invalid_n"] == 1
    assert summary["fees_missing_n"] == 1
    assert summary["planned_net_rr_median"] == 1.5
    assert summary["realized_r_median"] == -0.5
    assert summary["winner_capture_r_median"] == 0.5
    assert summary["realized_r_lt_minus_1_n"] == 1
    assert summary["planned_net_risk_usd_sum"] == 80


def test_net_risk_geometry_count_includes_invalid_fees_but_not_net_coverage():
    summary = summarize_net_risk([
        {"risk_metrics": {"status": "INVALID_FEES"}},
    ])
    assert summary["valid_n"] == 0
    assert summary["geometry_valid_n"] == 1
    assert summary["invalid_fees_n"] == 1
    assert summary["coverage"] == 0
