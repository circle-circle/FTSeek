"""DA 链契约只读审计的纯函数与 SQLite 契约测试 (2026-10-23)."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "da_chain_contract_audit", ROOT / "scripts" / "da_chain_contract_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = _load_module()


def test_debate_state_priority_analyst_skip_wins_even_if_unavailable():
    r = M.classify_debate("SKIP", None, None, challenger_available=False)
    assert r["state"] == "ANALYST_SKIP"
    assert r["priority"] == 1


def test_debate_state_unavailable_is_not_abstain():
    assert M.classify_debate("BUY", None, None, False)["state"] == "UNAVAILABLE"
    assert M.classify_debate("BUY", "SKIP", "DISAGREE", True)["state"] == "ABSTAIN"


def test_debate_partial_is_not_upgraded_by_agreed_boolean():
    r = M.classify_debate("BUY", "BUY", "PARTIAL_AGREE", True)
    assert r["state"] == "PARTIAL_AGREE"
    assert r["priority"] == 6


def test_debate_verdict_direction_mismatch_is_conflict():
    assert M.classify_debate("BUY", "BUY", "DISAGREE", True)["state"] == "CONFLICT"
    assert M.classify_debate("BUY", "SELL_SHORT", "AGREE", True)["state"] == "CONFLICT"


def test_debate_invalid_enum_is_conflict_not_abstain():
    assert M.classify_debate("BUY", None, "AGREE", True)["state"] == "CONFLICT"
    assert M.classify_debate("INVALID", "BUY", "AGREE", True)["state"] == "CONFLICT"


def _kline(*rows):
    return [{"time": d + " 00:00:00", "open": c, "high": c, "low": c,
             "close": c, "volume": 1} for d, c in rows]


def test_price_basis_detects_prior_day_close_mislabeled_as_prev_close():
    # TSCO: 快照 prev_close=32.91 实为 10/20 收盘; 真昨收 32.69.
    snap = {"session": "premarket", "prev_close_price": 32.91,
            "pre_price": 30.82, "pre_change_rate": -5.72}
    r = M.classify_price_basis(snap, _kline(("2026-10-20", 32.91),
                                            ("2026-10-21", 32.69)), "2026-10-22")
    assert r["status"] == "prev_close_mismatch"
    assert r["bar_date"] == "2026-10-21"
    assert r["bar_close"] == 32.69
    assert abs(r["mismatch_pct"] - 0.673) < 1e-6
    assert r["implied_vs_bar_pct"] is not None and abs(r["implied_vs_bar_pct"]) < 0.01


def test_price_basis_correct_close_is_ok():
    snap = {"session": "premarket", "prev_close_price": 135.11,
            "pre_price": 132.34, "pre_change_rate": -2.05}
    r = M.classify_price_basis(snap, _kline(("2026-10-21", 135.11)), "2026-10-22")
    assert r["status"] == "ok"


def test_price_basis_snapshot_error_is_not_silently_ok():
    r = M.classify_price_basis({"_error": "timeout"}, _kline(("2026-10-21", 1.0)),
                               "2026-10-22")
    assert r["status"] == "snapshot_error"


def test_price_basis_afterhours_not_checked():
    r = M.classify_price_basis({"session": "afterhours", "prev_close_price": 1.0},
                               _kline(("2026-10-21", 1.0)), "2026-10-22")
    assert r["status"] == "not_checked"


def test_finnhub_url_ids_do_not_collapse_into_one_duplicate():
    a = {"section": "news_v2", "url": "https://finnhub.io/api/news?id=aaa"}
    b = {"section": "news_v2", "url": "https://finnhub.io/api/news?id=bbb"}
    assert M._dedupe_key(a) != M._dedupe_key(b)


def test_source_stats_detects_cross_section_same_story_and_research_time():
    collected = {
        "news": [{"news_id": "1", "title": "same", "publish_time": "1792669312"}],
        "research": [{"news_id": "1", "title": "same", "publish_time": "1792669312"}],
        "news_v2": [],
        "sentiment": [],
    }
    s = M.source_stats(collected, "2026-10-22")
    assert s["duplicate_extra_items"] == 1
    assert s["cross_section_extra_items"] == 1
    assert s["render_time_missing"].get("research", 0) == 0
    collected["research"][0].pop("publish_time")
    assert M.source_stats(collected, "2026-10-22")["render_time_missing"].get("research") == 1


def test_compute_rr_direction_aware_and_invalid_geometry():
    assert M.compute_rr("BUY", 100, 90, 120) == 2.0
    assert M.compute_rr("SELL_SHORT", 100, 110, 80) == 2.0
    assert M.compute_rr("BUY", 100, 110, 120) is None
    assert M.compute_rr("SKIP", 100, 90, 120) is None


def test_compare_memory_flags_pseudo_window_gross_net_and_old_era():
    patterns = [{
        "direction": "LONG", "exit_reason": "SL_TRAIL_LOCK",
        "strength_bucket": "70-80", "total_trades": 60, "total_pnl": 1000.0,
        "last_trade_date": "2026-10-21",
    }]
    trades = [
        # 全史 3 笔; 窗口内仅 1 笔; 净额与毛额不同
        {"trade_date": "2026-06-25", "direction": "LONG",
         "exit_reason": "SL_TRAIL_LOCK", "signal_strength": 75,
         "realized_pnl": 500.0, "pnl_net": 480.0},
        {"trade_date": "2026-06-26", "direction": "LONG",
         "exit_reason": "SL_TRAIL_LOCK", "signal_strength": 75,
         "realized_pnl": 400.0, "pnl_net": 390.0},
        {"trade_date": "2026-10-20", "direction": "LONG",
         "exit_reason": "SL_TRAIL_LOCK", "signal_strength": 75,
         "realized_pnl": 100.0, "pnl_net": 90.0},
    ]
    r = M.compare_memory_patterns(patterns, trades, "2026-09-22")
    assert r["displayed_groups"] == 1
    assert r["window_n_mismatch_groups"] == 1
    assert r["gross_vs_net_mismatch_groups"] == 1
    assert r["old_era_rows"] == 2
    assert r["true_window_n_sum"] == 1
    assert r["production_rolling_window"]["n_trades"] == 1
    assert r["production_rolling_window"]["by_exit"]["SL_TRAIL_LOCK"] == {"n": 1, "net": 90.0}

    r["status"] = "ok"
    findings = M.summarize({}, {}, {}, r)
    assert not any(f["area"] in ("memory_window", "memory_net", "memory_era") for f in findings)
    legacy = [f for f in findings if f["area"] == "legacy_pattern_cache"]
    assert len(legacy) == 1
    assert legacy[0]["severity"] == "info"
    assert "生产prompt已绕开" in legacy[0]["message"]


def test_checkpoint_audit_preserves_model_prompt_and_as_of_lineage(tmp_path):
    (tmp_path / "US.AMD.raw.json").write_text(json.dumps({
        "symbol": "US.AMD", "user_prompt": "frozen prompt",
        "saved_at": "2026-11-17T08:00:00-05:00",
        "input_version": "full-v1",
        "event_context": {"as_of": "2026-11-17T12:30:00+00:00",
                          "injection_hash": "event123"},
        "collected": {"snapshot": {}, "kline": []},
    }), encoding="utf-8")
    (tmp_path / "US.AMD.json").write_text(json.dumps({
        "symbol": "US.AMD", "_ckpt_model": "qwen4-max",
        "_ic_decision_id": "DA-amd",
        "_llm_output": {"direction": "SKIP", "_model_reported": "qwen4-max",
                        "_prompt_hash": "prompt-v3"},
    }), encoding="utf-8")
    result = M.audit_checkpoints(tmp_path, "2026-11-17")
    row = result["analyses"]["US.AMD"]
    assert row["checkpoint_model"] == "qwen4-max"
    assert row["reported_model"] == "qwen4-max"
    assert row["prompt_hash"] == "prompt-v3"
    assert row["input_version"] == "full-v1"
    assert row["event_as_of"] == "2026-11-17T12:30:00+00:00"
    assert row["user_prompt_chars"] == len("frozen prompt")
    assert len(row["user_prompt_sha256"]) == 64


def _capital_payload():
    return {"code": "US.AMD", **{
        f"capital_{side}_{size}": 0.0
        for side in ("in", "out") for size in ("super", "big", "mid", "small")
    }}


def test_source_counts_are_explicitly_collected_not_rendered():
    stats = M.source_stats({"news": [{"id": "1"}], "research": [{"id": "1"}]},
                           "2026-11-20")
    assert stats["basis"] == "collected_before_render"
    aggregate = M.aggregate_source_stats({"US.AMD": stats})
    assert aggregate["basis"] == "collected_before_render"
    assert aggregate["rendered_items"] is None
    findings = M.summarize({}, {"source_aggregate": aggregate}, {}, {})
    duplicate = next(f for f in findings if f["area"] == "source_duplicate")
    assert duplicate["basis"] == "collected_before_render"
    assert "未证明" in duplicate["message"]


def test_input_visibility_detects_collected_distribution_but_intraday_only():
    collected = {"capital_distribution": _capital_payload()}
    original = json.dumps(collected, sort_keys=True)
    prompt = "## 资金面 (分时)\n- 最新主力流入: N/A\n- 大单流入: -10\n"
    result = M.input_visibility(collected, prompt, {})
    assert result["basis"] == "saved_user_prompt_sections"
    assert result["capital"]["numeric_field_count"] == 8
    assert result["capital"]["prompt_mode"] == "intraday"
    assert result["capital"]["distribution_not_rendered"] is True
    assert result["capital"]["intraday_main_missing"] is True
    assert json.dumps(collected, sort_keys=True) == original


def test_distribution_words_in_other_sections_do_not_prove_rendering():
    prompt = "## 最新新闻\n资金面 主力净流入 超大单净 大单净 主力占比\n"
    result = M.input_visibility({"capital_distribution": _capital_payload()}, prompt, {})
    assert result["capital"]["prompt_mode"] == "missing"
    assert result["capital"]["distribution_not_rendered"] is True


def test_visible_distribution_and_healthy_empty_calendar_have_no_gap():
    collected = {
        "capital_distribution": _capital_payload(),
        "earnings_calendar": {"_quality": "ok", "next_earnings": None,
                              "all_upcoming": [], "lookahead_days": 7},
    }
    prompt = ("## 资金面\n- 主力净流入: 0.00亿\n- 超大单净: 0\n"
              "- 大单净: 0\n- 主力占比: 0.00%\n"
              "## 财报日历\n- 未来7日无财报\n")
    result = M.input_visibility(collected, prompt, {})
    assert result["capital"]["prompt_mode"] == "distribution"
    assert result["capital"]["distribution_not_rendered"] is False
    assert result["earnings"]["collected_state"] == "healthy_empty"
    assert result["earnings"]["healthy_empty_not_rendered"] is False


def test_distribution_labels_without_values_do_not_prove_rendering():
    prompt = ("## 资金面\n- 主力净流入: N/A\n- 超大单净: N/A\n"
              "- 大单净: N/A\n- 主力占比: N/A\n")
    view = M.input_visibility({"capital_distribution": _capital_payload()}, prompt, {})
    assert view["capital"]["prompt_mode"] == "unrecognized"
    assert view["capital"]["distribution_not_rendered"] is True


def test_distribution_prompt_accepts_saved_crlf_line_endings():
    prompt = ("## 资金面\r\n- 主力净流入: +0.30亿\r\n- 超大单净: -10\r\n"
              "- 大单净: 100\r\n- 主力占比: 0.25%\r\n")
    view = M.input_visibility({"capital_distribution": _capital_payload()}, prompt, {})
    assert view["capital"]["prompt_mode"] == "distribution"
    assert view["capital"]["distribution_not_rendered"] is False


def test_partial_or_failed_capital_is_not_labeled_complete():
    partial = _capital_payload()
    partial["capital_in_super"] = float("nan")
    for payload in (partial, {**_capital_payload(), "_error": "timeout"}, {}):
        result = M.input_visibility({"capital_distribution": payload}, "## 最新新闻\n", {})
        assert result["capital"]["collected_state"] != "complete"
        assert result["capital"]["distribution_not_rendered"] is False


def test_missing_prompt_is_unknown_not_a_proven_rendering_gap():
    result = M.input_visibility({"capital_distribution": _capital_payload()}, "", {})
    assert result["prompt_available"] is False
    assert result["capital"]["prompt_mode"] == "unknown"
    assert result["capital"]["distribution_not_rendered"] is False


def test_calendar_empty_requires_explicit_healthy_status():
    for payload, state in (({}, "unknown"), ({"_error": "timeout"}, "failed"),
                           ({"next_earnings": {"date": "2026-11-23"}}, "upcoming")):
        result = M.input_visibility({"earnings_calendar": payload}, "## 最新新闻\n", {})
        assert result["earnings"]["collected_state"] == state
        assert result["earnings"]["healthy_empty_not_rendered"] is False
    result = M.input_visibility({"earnings_calendar": {
        "_quality": "ok", "next_earnings": None, "all_upcoming": [], "lookahead_days": 7,
    }}, "## 最新新闻\n", {})
    assert result["earnings"]["healthy_empty_not_rendered"] is True
    assert result["earnings"]["lookahead_days"] == 7


def test_full_task_quality_is_not_full_source_status_or_render_coverage():
    collected = {"_quality": {"total": 19, "ok": 19},
                 "_source_status": {"news": "ok", "news_v2": "ok", "research": "empty",
                                    "sentiment": "failed", "snapshot": "unknown"}}
    result = M.input_visibility(collected, "## 最新新闻\n", {})
    coverage = result["coverage"]
    assert coverage["reported_task_total"] == 19
    assert coverage["explicit_status_count"] == 4
    assert coverage["reported_full_with_untracked_sources"] is True
    assert coverage["rendered_coverage_pct"] is None
    complete = {"_quality": {"total": 1, "ok": 1}, "_source_status": {"news": "ok"}}
    assert M.input_visibility(complete, "## 最新新闻\n", {})["coverage"][
        "reported_full_with_untracked_sources"] is False


def test_visibility_checkpoint_and_findings_keep_date_rejection_not_injection(tmp_path):
    raw = {"symbol": "US.AMD", "collected": {
        "capital_distribution": _capital_payload(),
        "earnings_calendar": {"_quality": "ok", "next_earnings": None, "all_upcoming": []},
        "_quality": {"total": 19, "ok": 19}, "_source_status": {"news": "ok"},
    }, "user_prompt": "## 资金面 (分时)\n- 最新主力流入: N/A\n",
        "event_context": {"injected": False, "reason": "brief_date_mismatch"}}
    path = tmp_path / "US.AMD.raw.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    before = path.read_bytes()
    result = M.audit_checkpoints(tmp_path, "2026-11-20")
    view = result["input_visibility"]["US.AMD"]
    assert view["event"]["injected"] is False
    assert view["event"]["reason"] == "brief_date_mismatch"
    findings = M.summarize(result["price"], result, {}, {})
    areas = {f["area"] for f in findings}
    assert {"capital_render_gap", "earnings_render_gap", "source_status_gap",
            "event_not_injected"} <= areas
    event_finding = next(f for f in findings if f["area"] == "event_not_injected")
    assert event_finding["severity"] == "info"
    assert event_finding["reasons"] == {"brief_date_mismatch": 1}
    assert path.read_bytes() == before


def _make_stage_db(path: Path):
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE playbook_instructions (
            id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT,
            entry_price REAL, stop_loss REAL, take_profit REAL, risk_reward REAL,
            decision_id TEXT, execution_state TEXT, execution_price REAL,
            model_used TEXT, skip_reason TEXT)
    """)
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
            entry_price REAL, quantity REAL, realized_pnl REAL, pnl_net REAL,
            fees_est REAL, fees_source TEXT, exit_time TEXT, exit_price REAL,
            exit_reason TEXT, metadata_json TEXT, decision_id TEXT)
    """)
    conn.execute(
        "INSERT INTO playbook_instructions VALUES "
        "(1,'2026-10-22','US.SNDK','BUY',1330.64,1264.11,1430.44,2.45,"
        "'DA-x','BOOKED',1331.673,'qwen4-max',NULL)")
    meta = {"playbook_instruction_id": 1, "stop_loss": 1264.11,
            "take_profit": 1430.44,
            "_tp_rr_gate": {"initial_sl": 1264.11, "tp": 1430.44,
                            "rr_at_execution": 1.46185, "swallowed": True}}
    conn.execute(
        "INSERT INTO trade_records VALUES "
        "(2,'2026-10-22','US.SNDK','LONG',1331.673,2,15.07,11.01,4.06,'est',"
        "'2026-10-22T15:00:00-04:00',1430.0,'SL_TRAIL_LOCK',?,'DA-x')",
        (json.dumps(meta),))
    conn.commit()
    conn.close()


def _add_intent_clocks(conn):
    conn.execute("ALTER TABLE playbook_instructions ADD COLUMN created_at TEXT")
    conn.execute("ALTER TABLE trade_records ADD COLUMN entry_time TEXT")
    conn.execute("UPDATE playbook_instructions SET created_at='2026-10-22T13:00:00Z'")
    conn.execute("UPDATE trade_records SET entry_time='2026-10-22T09:45:10-04:00'")


def test_stage_audit_keeps_plan_submitted_filled_distinct(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    analyses = {"US.SNDK": {
        "decision_id": "DA-x", "direction": "BUY", "score": 8,
        "plan": {"entry_price": 1315.0, "stop_loss_price": 1260.0,
                 "take_profit_price": 1450.0},
        "gate": {"decision": "PASS", "reasons": ["test"]},
        "checkpoint_model": "qwen4-max", "reported_model": "qwen4-max",
        "prompt_hash": "prompt-v3", "user_prompt_sha256": "abc123",
        "raw_saved_at": "2026-10-22T08:00:00-04:00",
        "event_as_of": "2026-10-22T12:00:00+00:00",
    }}
    r = M.stage_audit(analyses, db, "2026-10-22")
    assert r["status"] == "ok"
    row = r["rows"][0]
    assert row["plan"]["rr"] == round(135 / 55, 6)
    assert row["submitted"]["rr"] == round(99.8 / 66.53, 6)
    assert row["filled"]["rr"] == round(98.767 / 67.563, 6)
    assert row["filled"]["tp_swallowed"] is True
    assert row["model_mismatch"] is False
    assert row["prompt"]["production_hash"] == "prompt-v3"
    assert row["as_of"]["event_as_of"] == "2026-10-22T12:00:00+00:00"
    assert row["gate"]["decision"] == "PASS"
    assert row["outcome"] == {
        "fill_count": 1, "closed_count": 1, "open_count": 0,
        "realized_pnl": 15.07, "pnl_net": 11.01, "fees_est": 4.06,
        "fees_sources": ["est"], "exit_reasons": ["SL_TRAIL_LOCK"],
        "attribution_sources": ["metadata"], "trade_ids": [2],
    }
    assert r["trade_attribution"]["metadata"] == 1
    assert r["plan_vs_filled_rr_mismatch_gt_0_05"] == 1
    assert r["tp_swallowed"] == 1


def test_intent_report_keeps_three_price_stages_and_rejects_loose_identity(tmp_path):
    day = "2026-10-22"
    db = tmp_path / "t.db"
    _make_stage_db(db)
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE trade_records ADD COLUMN source_type TEXT DEFAULT 'PLAYBOOK_SIM'")
    conn.execute("INSERT INTO trade_records SELECT 3,trade_date,symbol,direction,entry_price,"
                 "quantity,realized_pnl,pnl_net,fees_est,fees_source,exit_time,exit_price,"
                 "exit_reason,metadata_json,'EXT-x',source_type FROM trade_records WHERE id=2")
    _add_intent_clocks(conn)
    conn.commit()
    conn.close()
    analyses = {"US.SNDK": {"decision_id": "DA-x", "direction": "BUY", "analysis_price": 1380,
                            "plan": {"entry_price": 1315, "stop_loss_price": 1260,
                                     "take_profit_price": 1450, "chase_cap_price": 1400}}}
    trigger = {"type": "trigger", "date": day, "inst_id": 1, "decision_id": "DA-x",
               "symbol": "US.SNDK", "entry_path": "chase", "trigger_price": 1340}
    trigger_log = tmp_path / "triggers.jsonl"
    trigger_log.write_text("broken\n" + "\n".join(map(json.dumps, [
        trigger, dict(trigger, decision_id="OTHER"), dict(trigger, date="2026-10-21"),
    ])), encoding="utf-8")

    stages = M.stage_audit(analyses, db, day, strict_intent=True)
    report = M.intent_report({"analyses": analyses}, stages, trigger_log, day,
                             confirm_log=tmp_path / "absent.jsonl")
    row = stages["rows"][0]
    assert report["runtime_confirmation_log"] == {"status": "missing_log"}
    assert stages["identity_conflicts_excluded"] == 1
    assert report["triggers"] == {"path_counts_in_source": {"chase": 2},
                                  "unmatched": 1, "malformed_lines": 1}
    assert report["economic_verdict_eligible"] is False
    assert report["geometry"]["analysis_quote_rr_below_one_n"] == 1
    assert row["plan"]["entry"] == 1315
    assert row["triggers"][0]["quote"] == 1340
    assert row["instruction_parameters"]["entry"] == 1330.64
    assert row["filled"]["entry"] == 1331.673
    assert row["filled"]["adverse_entry_drift_pct_vs_plan"] == round((1331.673 - 1315) / 1315 * 100, 6)
    assert row["filled"]["rr_at_original_bounds"] == M.compute_rr("BUY", 1331.673, 1260, 1450)
    assert row["outcome"]["trade_ids"] == [2]

    analyses["US.SNDK"]["decision_id"] = "DA-missing"
    row = M.stage_audit(analyses, db, day, strict_intent=True)["rows"][0]
    assert row["match"] == "no_instruction"
    assert row["fills"] == []


def test_tca_stage_drift_and_plan_path_coverage_stay_non_economic(tmp_path):
    day = "2026-12-22"
    row = {
        "instruction_id": 6095, "decision_id": "DA-x", "symbol": "US.ORCL",
        "analyst_direction": "SELL_SHORT", "submitted": {"direction": "SELL_SHORT"},
        "archived_entry_archetype": "FADE_SHORT", "archived_chase_cap": 117.0,
        "plan": {"entry": 120.6, "sl": 124.6, "tp": 112.42},
        "sampled_plan_confirmation": {
            "level": 120.6, "side": "above", "ttl_min": 90,
            "window_start": f"{day}T13:37:12+00:00", "status": "level_not_observed_in_samples",
        },
        "triggers": [{"at": f"{day}T09:45:59-05:00"}],
        "runtime_confirmations": [], "execution_tca": [],
    }
    matched = {(6095, "DA-x", "US.ORCL"): row}
    good = {
        "schema": "execution_tca_v1", "date": day, "inst_id": 6095,
        "decision_id": "DA-x", "symbol": "US.ORCL", "direction": "SHORT",
        "ts_et": f"{day}T10:00:38-05:00", "planned_entry": 120.6,
        "db_entry_price": 117.59, "execution_entry": 117.42,
        "bid": 117.42, "ask": 117.48, "mid": 117.45, "fill_price": 117.50,
        "book_is_proxy": False, "quote_age_ms": 347, "spread_bps": 5.1086,
        "executed": True, "success": True,
    }
    log = tmp_path / "tca.jsonl"
    log.write_text("\n".join((
        "broken", json.dumps(good),
        json.dumps(dict(good, decision_id="OTHER")),
        json.dumps(dict(good, book_is_proxy=True)),
    )), encoding="utf-8")
    counts = M._load_tca_events(log, matched, day)
    assert counts == {"status": "available", "unmatched": 1, "malformed_lines": 1,
                      "matched_events": 2, "valid_discrete_bid_ask_events": 1}
    tca = row["execution_tca"][0]
    assert tca["valid_discrete_bid_ask"] is True
    assert tca["planned_to_effective_bps"] == pytest.approx((1 - 117.42 / 120.6) * 10000, abs=1e-6)
    assert tca["effective_to_fill_bps"] == pytest.approx((1 - 117.50 / 117.42) * 10000, abs=1e-6)
    assert tca["mid_to_fill_bps"] == pytest.approx((1 - 117.50 / 117.45) * 10000, abs=1e-6)
    assert tca["planned_to_fill_bps"] == pytest.approx((1 - 117.50 / 120.6) * 10000, abs=1e-6)
    assert row["execution_tca"][1]["valid_discrete_bid_ask"] is False

    coverage = M.plan_path_coverage([row])
    item = coverage["rows"][0]
    assert item["structure_eligible"] is True and item["structure_exclusions"] == []
    assert item["discrete_tca_n"] == 2 and item["valid_discrete_tca_book_n"] == 1
    assert item["continuous_executable_path"] == "UNKNOWN_NOT_PROVEN_FROM_FROZEN_INPUTS"
    assert item["complete_minute_reaction"] == "UNKNOWN_NOT_PROVEN_FROM_FROZEN_INPUTS"
    assert item["would_submit"] is None and item["would_fill"] is None
    assert item["economic_evaluable"] is False
    assert coverage["structure_eligible_n"] == 1
    assert coverage["economic_evaluable_pairs"] == 0
    assert coverage["continuous_executable_path_n"] == 0
    assert coverage["economic_verdict_eligible"] is False

    bad = dict(row, plan={"entry": 120.6, "sl": 110.0, "tp": 112.42})
    bad_item = M.plan_path_coverage([bad])["rows"][0]
    assert bad_item["structure_eligible"] is False
    assert "invalid_plan_geometry" in bad_item["structure_exclusions"]
    assert bad_item["economic_evaluable"] is False

    assert M._adverse_bps("BUY", 100, 101) == 100.0
    assert M._adverse_bps("SHORT", 100, 99) == 100.0
    assert M._adverse_bps("LONG", None, 101) is None
    assert M._adverse_bps("UNKNOWN", 100, 101) is None


def test_intraday_news_uses_processed_clock_and_observed_visibility(tmp_path):
    day = "2026-10-22"

    def ref(eid, published, *, story=None, visible=True, status="PARSED"):
        return {"evidence_id": eid, "story_id": story or eid, "source": "WIRE", "title": eid,
                "prompt_visible": visible, "published": {"utc": published, "status": status}}

    obj = {"timestamp": M.datetime.fromisoformat(f"{day}T13:00:00+00:00").timestamp(),
           "_llm_output": {"direction": "BUY"}, "recommendation_evidence": {
               "event_references": {"visibility_basis": "OBSERVED_USER_PROMPT", "references": [
                   ref("a", f"{day}T11:00:00Z", story="same"), ref("b", f"{day}T12:00:00Z", story="same"),
                   ref("old", f"{day}T02:00:00Z"), ref("ahead", f"{day}T13:10:00Z"),
                   ref("hidden", f"{day}T08:30:00Z", visible=False), ref("naive", f"{day}T12:00:00"),
               ]}, "claim_lineage": {"claims": [
                   {"link_status": "EXACT_SOURCE_MATCH", "evidence_ids": ["b", "ahead", "old", "hidden"]},
                   {"link_status": "UNLINKED", "evidence_ids": []},
               ]}}}
    (tmp_path / "US.SNDK.json").write_text(json.dumps(obj), encoding="utf-8")
    (tmp_path / "US.SNDK.raw.json").write_text(json.dumps({"saved_at": f"{day}T14:00:00Z"}), encoding="utf-8")
    analysis = M.audit_checkpoints(tmp_path, day)["analyses"]["US.SNDK"]
    news = M._intraday_news(analysis, day)
    assert len(news["same_day_prompt_stories"]) == 1
    assert [ref["evidence_id"] for ref in news["same_day_prompt_stories"][0]["references"]] == ["a", "b"]
    assert news["claims"][0]["same_day_evidence_ids"] == ["b"]
    assert news["claims"][1]["same_day_evidence_ids"] == []
    assert news["excluded_references"] == {"prior_et_day": 1, "after_archive_cutoff": 1,
                                           "not_observed_in_prompt": 1, "unknown_time": 1}
    analysis["analysis_started_epoch"] = None
    assert M._intraday_news(analysis, day)["excluded_references"]["unknown_time"] == 5
    events = analysis["recommendation_evidence"]["event_references"]
    events["visibility_basis"] = "CURRENT_RENDER_VIEW_NOT_HISTORICAL_PROOF"
    assert M._intraday_news(analysis, day)["excluded_references"] == {"not_observed_in_prompt": 6}


def test_raw_research_requires_exact_render_clock_identity_and_provenance(tmp_path):
    day, symbol = "2026-10-22", "US.COIN"

    def item(title, at, source_id):
        return {"title": title, "publish_time": at, "news_id": source_id}

    good = item("Exact <em>COIN</em> report", f"{day}T11:35:12Z", "1")
    raw = {"symbol": symbol, "trade_date": day, "saved_at": f"{day}T13:09:00Z",
           "user_prompt": (f"## 研报 (共9条)\n  [10-22 07:35ET] {good['title']}\n"
                           f"  [10-22 07:36ET] repeat{M._RESEARCH_REPOST}\n"
                           "  [10-22 07:37ET] ambiguous\n  [10-22 09:00ET] future\n"
                           "  [10-21 22:00ET] prior\n  [10-22 07:40ET] no source\n"
                           "  [10-22 07:00ET] wrong minute\n## 新闻\n  [10-22 07:38ET] wrong section\n"),
           "collected": {"symbol": symbol, "_timestamp": M._aware_time(f"{day}T12:00:00Z").timestamp(),
                         "research": [good, good.copy(), item("repeat", f"{day}T11:36:00Z", "2"),
                                      item("ambiguous", f"{day}T11:37:03Z", "3"),
                                      item("ambiguous", f"{day}T11:37:29Z", "4"),
                                      item("future", f"{day}T13:00:00Z", "5"),
                                      item("prior", f"{day}T02:00:00Z", "6"),
                                      item("wrong section", f"{day}T11:38:00Z", "7"),
                                      item("wrong minute", f"{day}T11:39:00Z", "8"),
                                      item("no source", f"{day}T11:40:00Z", None),
                                      item("naive time", f"{day}T11:41:00", "9")]}}
    path = tmp_path / f"{symbol}.raw.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    assert "raw_research" not in M.audit_checkpoints(tmp_path, day)
    view = M.audit_checkpoints(tmp_path, day, include_raw_research=True)["raw_research"][symbol]
    assert path.read_bytes() == before
    assert [r["source_id"] for r in view["same_day_references"]] == ["1"]
    assert [r["source_id"] for r in view["possible_reposts"]] == ["2"]
    assert view["exclusions"] == {"ambiguous_rendered_reference": 1, "after_collection_start": 1,
                                  "prior_et_day": 1, "not_rendered_exactly": 2,
                                  "unknown_publication_time": 1, "incomplete_provenance": 1}
    assert M._raw_research_evidence(raw, "US.META", day)["status"] == "unknown_archive_identity"
    assert M._raw_research_evidence(dict(raw, saved_at=None), symbol, day)["status"] == "unknown_collection_clock"
    assert M._raw_research_evidence(dict(raw, user_prompt=raw["user_prompt"] * 2), symbol, day)["status"] == (
        "research_section_missing_or_ambiguous")


def test_intent_confirmation_uses_only_exact_timed_quotes_and_fill_geometry(tmp_path):
    day = "2026-10-22"
    db = tmp_path / "t.db"
    _make_stage_db(db)
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE trade_records ADD COLUMN source_type TEXT DEFAULT 'PLAYBOOK_SIM'")
        _add_intent_clocks(conn)
        conn.execute("UPDATE trade_records SET direction='SHORT',entry_price=99 WHERE id=2")
        conn.execute("UPDATE playbook_instructions SET direction='SELL_SHORT' WHERE id=1")
    analyses = {"US.SNDK": {"decision_id": "DA-x", "direction": "SHORT", "plan": {
        "entry_price": 100, "stop_loss_price": 105, "take_profit_price": 90,
        "confirmation": {"price_level": 100, "side": "above", "ttl_min": 46},
    }}}
    trigger = {"type": "trigger", "date": day, "inst_id": 1, "decision_id": "DA-x",
               "symbol": "US.SNDK", "direction": "SHORT", "entry_path": "chase",
               "ts": f"{day}T09:45:00-04:00", "trigger_price": 99.5}
    confirm = dict(trigger, type="entry_confirm", arm="holdout", status="ok",
                   anchor=101, still_triggers=True, px_at_confirm=None)
    trigger_log, confirm_log = tmp_path / "triggers.jsonl", tmp_path / "confirm.jsonl"
    trigger_log.write_text(json.dumps(trigger), encoding="utf-8")

    def run(observations):
        confirm_log.write_text("\n".join(map(json.dumps, observations)), encoding="utf-8")
        stages = M.stage_audit(analyses, db, day, strict_intent=True)
        return M.intent_report({"analyses": analyses}, stages, trigger_log, day, confirm_log=confirm_log)

    report = run([confirm, dict(confirm, type="entry_confirm_post", px_at_confirm=101),
                  dict(confirm, px_at_confirm=101, ts=f"{day}T13:45:10Z"),
                  dict(confirm, px_at_confirm=101, ts=f"{day}T09:47:00-04:00"),
                  dict(confirm, px_at_confirm=101, ts=f"{day}T08:59:59-04:00"),
                  dict(confirm, px_at_confirm=101, ts=f"{day}T09:45:05"),
                  dict(confirm, px_at_confirm=101, direction="BUY"),
                  dict(confirm, px_at_confirm=101, inst_id=99)])
    row = report["stages"]["rows"][0]
    sampled = row["sampled_plan_confirmation"]
    assert report["runtime_confirmation_log"]["unmatched"] == 2
    assert sampled["status"] == "level_not_observed_in_samples"
    assert sampled["samples"] == [{"source": "trigger", "at": trigger["ts"], "quote": 99.5,
                                   "level_observed": False}]
    assert sampled["excluded_samples"] == {"missing_quote_or_clock": 2,
                                          "at_or_after_first_fill": 1, "outside_instruction_ttl_window": 2}
    assert row["filled"]["adverse_entry_drift_pct_vs_plan"] == 1.0
    assert row["filled"]["rr_at_original_bounds"] == 1.5
    assert row["filled"]["rr_change_at_original_bounds"] == -0.5

    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE trade_records SET entry_time=NULL WHERE id=2")
    report = run([dict(confirm, px_at_confirm=100)])
    assert report["intraday_checks"]["sampled_level_filled_status"] == {"unknown_window": 1}
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE playbook_instructions SET direction='SKIP' WHERE id=1")
    report = run([dict(confirm, px_at_confirm=100), dict(confirm, px_at_confirm=101, direction=None)])
    assert report["runtime_confirmation_log"]["unmatched"] == 1
    assert report["intraday_checks"]["sampled_level_actionable_status"] == {"level_observed_in_samples": 1}
    assert report["intraday_checks"]["ledger_fills"] == 0


def test_intent_net_requires_fees_or_net_and_confirmed_lifecycle_booking(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    analyses = {"US.SNDK": {"decision_id": "DA-x", "direction": "BUY"}}
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE trade_records ADD COLUMN source_type TEXT DEFAULT 'PLAYBOOK_SIM'")
    _add_intent_clocks(conn)

    def measure(meta, raw_net, fee):
        conn.execute("UPDATE trade_records SET pnl_net=?, fees_est=?, metadata_json=? WHERE id=2",
                     (raw_net, fee, json.dumps(meta)))
        conn.commit()
        return M.stage_audit(analyses, db, "2026-10-22", strict_intent=True)["rows"][0]["outcome"]["pnl_net"]

    meta = {"playbook_instruction_id": 1}
    assert measure(meta, None, None) is None
    assert measure(meta, None, 4.06) == 11.01
    meta["overnight_gap_budget_canary"] = {"events": [{"qty": 1}]}
    assert measure(meta, 11.01, 4.06) is None
    meta["exit_telemetry"] = {"partial_reductions_combined": True}
    assert measure(meta, 11.01, 4.06) == 11.01
    conn.close()
    assert M.compute_rr("SHORT", 120, 130, 0) is None


def test_intent_fill_and_outcome_share_net_basis_and_provisional_exclusion(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    analyses = {"US.SNDK": {"decision_id": "DA-x", "direction": "BUY"}}
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE trade_records ADD COLUMN source_type TEXT DEFAULT 'PLAYBOOK_SIM'")
    _add_intent_clocks(conn)

    def measure(meta, raw_net, strict=True):
        conn.execute("UPDATE trade_records SET pnl_net=?, fees_est=4.06, metadata_json=? WHERE id=2",
                     (raw_net, json.dumps(meta)))
        conn.commit()
        return M.stage_audit(analyses, db, "2026-10-22", strict_intent=strict)

    base_meta = {"playbook_instruction_id": 1, "stop_loss": 1264.11, "take_profit": 1430.44}
    resolved = measure(base_meta, None)
    fill = resolved["rows"][0]["fills"][0]
    assert resolved["rows"][0]["outcome"]["pnl_net"] == 11.01
    assert fill["pnl_net"] == pytest.approx(11.01)
    assert fill["net_basis_status"] == "RESOLVED"
    assert fill["risk_metrics"]["realized_r"] is not None

    canary = {**base_meta, "overnight_gap_budget_canary": {"events": [{"qty": 1}]}}
    provisional = measure(canary, 11.01)
    fill = provisional["rows"][0]["fills"][0]
    assert provisional["rows"][0]["outcome"]["pnl_net"] is None
    assert fill["net_basis_status"] == "PROVISIONAL"
    assert provisional["net_risk"]["provisional_n"] == 1
    assert provisional["net_risk"]["valid_n"] == 0
    assert provisional["net_risk"]["realized_r_median"] is None
    assert provisional["net_risk"]["geometry_valid_n"] == 1

    canary["exit_telemetry"] = {"partial_reductions_combined": True}
    combined = measure(canary, 11.01)
    assert combined["rows"][0]["outcome"]["pnl_net"] == 11.01
    assert combined["net_risk"]["provisional_n"] == 0
    assert combined["net_risk"]["valid_n"] == 1

    canary.pop("exit_telemetry")
    default = measure(canary, 11.01, strict=False)
    assert default["rows"][0]["fills"][0]["net_basis_status"] == "PROVISIONAL"
    assert default["rows"][0]["outcome"]["pnl_net"] is None
    assert default["net_risk"]["provisional_n"] == 1
    assert default["net_risk"]["valid_n"] == 0
    conn.close()


def test_stage_audit_marks_duplicate_decision_ambiguous_but_keeps_exact_fill_outcome(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO playbook_instructions VALUES "
        "(2,'2026-10-22','US.SNDK','BUY',1330.64,1264.11,1430.44,2.45,"
        "'DA-x','BOOKED',1331.673,'qwen4-max',NULL)")
    conn.commit()
    conn.close()
    analyses = {"US.SNDK": {
        "decision_id": "DA-x", "direction": "BUY",
        "plan": {"entry_price": 1315.0, "stop_loss_price": 1260.0,
                 "take_profit_price": 1450.0},
        "checkpoint_model": "qwen4-max", "reported_model": "qwen3.7-max",
    }}
    result = M.stage_audit(analyses, db, "2026-10-22")
    row = result["rows"][0]
    assert row["match"] == "ambiguous"
    assert row["candidate_instruction_ids"] == [1, 2]
    assert row["model_mismatch"] is True
    assert row["outcome"]["pnl_net"] == 11.01
    assert row["outcome"]["attribution_sources"] == ["metadata"]
    assert result["ambiguous"] == 1
    assert result["model_mismatch"] == 1


def test_stage_audit_duplicate_decision_id_is_narrowed_by_symbol(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO playbook_instructions VALUES "
        "(2,'2026-10-22','US.AMD','BUY',100,95,110,2.0,"
        "'DA-x','BOOKED',101,'qwen4-max',NULL)")
    meta = {"playbook_instruction_id": 2, "stop_loss": 95, "take_profit": 110}
    conn.execute(
        "INSERT INTO trade_records VALUES "
        "(3,'2026-10-22','US.AMD','LONG',101,1,3.0,2.0,1.0,'est',"
        "'2026-10-22T15:00:00-04:00',105,'SL_TRAIL_LOCK',?,'DA-x')",
        (json.dumps(meta),))
    conn.commit()
    conn.close()
    analyses = {
        "US.SNDK": {"decision_id": "DA-x", "direction": "BUY", "plan": {}},
        "US.AMD": {"decision_id": "DA-x", "direction": "BUY", "plan": {}},
    }
    result = M.stage_audit(analyses, db, "2026-10-22")
    rows = {row["symbol"]: row for row in result["rows"]}
    assert rows["US.SNDK"]["outcome"]["pnl_net"] == 11.01
    assert rows["US.AMD"]["outcome"]["pnl_net"] == 2.0
    assert rows["US.SNDK"]["outcome"]["trade_ids"] == [2]
    assert rows["US.AMD"]["outcome"]["trade_ids"] == [3]
    assert result["matched"] == 2
    assert result["ambiguous"] == 0


def test_stage_audit_multi_fill_summaries_cover_every_fill(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    conn = sqlite3.connect(db)
    original = conn.execute("SELECT metadata_json FROM trade_records WHERE id=2").fetchone()[0]
    meta = json.loads(original)
    meta["_tp_rr_gate"]["swallowed"] = False
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=2", (json.dumps(meta),))
    second = {
        "playbook_instruction_id": 1, "stop_loss": 1264.11, "take_profit": 1430.44,
        "_tp_rr_gate": {"initial_sl": 1264.11, "tp": 1430.44,
                        "rr_at_execution": 1.1, "swallowed": True},
    }
    conn.execute(
        "INSERT INTO trade_records VALUES "
        "(3,'2026-10-22','US.SNDK','LONG',1340,1,3.0,2.0,1.0,'est',"
        "'2026-10-22T15:30:00-04:00',1430,'SL_TRAIL_LOCK',?,'DA-x')",
        (json.dumps(second),))
    conn.commit()
    conn.close()
    analyses = {"US.SNDK": {
        "decision_id": "DA-x", "direction": "BUY",
        "plan": {"entry_price": 1315.0, "stop_loss_price": 1260.0,
                 "take_profit_price": 1450.0},
    }}
    result = M.stage_audit(analyses, db, "2026-10-22")
    row = result["rows"][0]
    assert row["outcome"]["fill_count"] == 2
    assert row["outcome"]["pnl_net"] == 13.01
    assert len(row["fills"]) == 2
    assert row["fills"][1]["entry_gap_pct"] is not None
    assert result["fill_events"] == 2
    assert result["tp_swallowed"] == 1
    assert result["plan_vs_filled_rr_mismatch_gt_0_05"] == 2


def test_stage_audit_zero_exit_price_remains_open_not_closed(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE trade_records SET exit_time=NULL,exit_price=0,"
                 "realized_pnl=NULL,pnl_net=NULL,fees_est=NULL,exit_reason=NULL WHERE id=2")
    conn.commit()
    conn.close()
    result = M.stage_audit({"US.SNDK": {
        "decision_id": "DA-x", "direction": "BUY", "plan": {},
    }}, db, "2026-10-22")
    outcome = result["rows"][0]["outcome"]
    assert outcome["open_count"] == 1
    assert outcome["closed_count"] == 0
    assert outcome["pnl_net"] is None


def test_stage_audit_symbol_unique_fallback_has_explicit_count(tmp_path):
    db = tmp_path / "t.db"
    _make_stage_db(db)
    result = M.stage_audit({"US.SNDK": {
        "decision_id": "DA-missing", "direction": "BUY", "plan": {},
    }}, db, "2026-10-22")
    assert result["matched"] == 0
    assert result["symbol_unique"] == 1
    assert result["ambiguous"] == 0
    assert result["no_instruction"] == 0


def _feedback_row(rid=1, **changes):
    row = {
        "id": rid, "trade_date": "2026-10-26", "exit_time": "2026-10-26T12:00:00-04:00",
        "exit_price": 10.0, "realized_pnl": 1.0, "pnl_net": 0.9,
        "fees_est": 0.1, "fees_source": "est", "data_quality": "real",
        "source_type": "PLAYBOOK_SIM", "decision_id": "DA-test", "metadata_json": "{}",
    }
    row.update(changes)
    return row


def test_feedback_clock_distinguishes_sqlite_utc_day_from_et_day():
    row = _feedback_row(trade_date="2026-07-02", exit_time="2026-07-02T23:27:40-04:00")
    result = M.compare_feedback_clocks([row], "2026-07-03")
    assert result["views"]["live_exit_day_ids"] == [1]
    assert result["views"]["exit_et_day_ids"] == []
    assert result["live_day_not_observed_et_ids"] == [1]
    assert result["views"]["exit_et_window_ids"] == [1]
    assert result["views"]["exit_utc_et_date_mismatch_ids"] == [1]


def test_feedback_clock_marks_naive_time_unknown_and_splits_source():
    row = _feedback_row(exit_time="2026-10-26T23:00:00", decision_id="EXT-test")
    result = M.compare_feedback_clocks([row], "2026-10-26")
    assert result["views"]["live_exit_day_ids"] == [1]
    assert result["views"]["exit_time_unknown_ids"] == [1]
    assert result["source_ids"] == {"EXT": [1]}


def test_feedback_a9_unknown_is_not_counted_as_clean():
    rows = [_feedback_row(1), _feedback_row(2, metadata_json="{invalid"),
            _feedback_row(3, metadata_json="")]
    result = M.compare_feedback_clocks(rows, "2026-10-26")
    assert result["a9_including_count"] == 3
    assert result["a9_excluding_count"] == 1
    assert result["a9_unknown_count"] == 2


def test_feedback_missing_metadata_column_is_unknown(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE trade_records (id INTEGER, trade_date TEXT, exit_time TEXT, "
                 "realized_pnl REAL, strategy_id TEXT, source_type TEXT)")
    conn.execute("INSERT INTO trade_records VALUES "
                 "(1,'2026-10-26','2026-10-26T12:00:00-04:00',1,'deep_analysis','PLAYBOOK_SIM')")
    conn.commit()
    conn.close()
    result = M.feedback_clock_audit(db, "2026-10-26")
    assert result["status"] == "ok"
    assert result["a9_unknown_count"] == 1
    assert result["a9_excluding_count"] == 0
    assert "metadata_json" in result["missing_columns"]


def test_main_includes_feedback_clock_in_readonly_report(tmp_path, monkeypatch, capsys):
    day = "2026-10-26"
    (tmp_path / day).mkdir()
    base = {"analyses": {}, "price": {}, "source_aggregate": {}, "sources": {},
            "debate_states": {}, "partial_agreed_true": [], "debates": {},
            "artifact_status": "OK", "artifact_issues": [], "artifact_manifest": [],
            "raw_files": 0, "analysis_files": 0}
    monkeypatch.setattr(M, "audit_checkpoints", lambda *_: base)
    monkeypatch.setattr(M, "stage_audit", lambda *_: {"status": "ok"})
    monkeypatch.setattr(M, "memory_audit", lambda *_: {"status": "ok"})
    monkeypatch.setattr(M, "feedback_clock_audit", lambda *_: {"status": "sentinel"})
    monkeypatch.setattr(M, "summarize", lambda *_: [])
    assert M.main(["--date", day, "--checkpoint-root", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["feedback_clock"] == {"status": "sentinel"}
    assert report["read_only"] is True


def test_main_reports_real_checkpoint_visibility_without_mutating_inputs(tmp_path, capsys):
    day = "2026-11-20"
    checkpoint = tmp_path / day
    checkpoint.mkdir()
    path = checkpoint / "US.AMD.raw.json"
    path.write_text(json.dumps({
        "symbol": "US.AMD", "collected": {
            "capital_distribution": _capital_payload(),
            "earnings_calendar": {"_quality": "ok", "next_earnings": None, "all_upcoming": []},
            "_quality": {"total": 19, "ok": 19}, "_source_status": {"news": "ok"},
        }, "user_prompt": "## 资金面 (分时)\n- 最新主力流入: N/A\n",
        "event_context": {"injected": False, "reason": "brief_date_mismatch"},
    }), encoding="utf-8")
    before = path.read_bytes()
    before_entries = set(tmp_path.iterdir())
    before_files = {item: item.read_bytes() for item in tmp_path.rglob("*") if item.is_file()}
    args = ["--date", day, "--checkpoint-root", str(tmp_path),
            "--db", str(tmp_path / "missing.db"),
            "--memory-db", str(tmp_path / "missing-memory.db")]
    assert M.main([*args, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["input_visibility"]["US.AMD"]["capital"]["prompt_mode"] == "intraday"
    summary = report["input_visibility_summary"]
    assert summary["symbols"] == summary["prompt_available"] == 1
    assert summary["distribution_not_rendered"] == summary["intraday_main_missing"] == 1
    assert summary["healthy_empty_calendar_not_rendered"] == 1
    assert summary["reported_full_with_untracked_sources"] == 1
    assert summary["event_not_injected_reasons"] == {"brief_date_mismatch": 1}
    assert summary["rendered_coverage_pct"] is None
    assert report["sources"]["basis"] == "collected_before_render"
    assert {f["area"] for f in report["findings"]} >= {
        "capital_render_gap", "earnings_render_gap", "source_status_gap", "event_not_injected",
    }
    assert M.main(args) == 0
    text = capsys.readouterr().out
    assert "sources (collected, not rendered):" in text
    assert "input_visibility:" in text
    assert path.read_bytes() == before
    assert set(tmp_path.iterdir()) == before_entries
    assert {item: item.read_bytes() for item in tmp_path.rglob("*")
            if item.is_file()} == before_files
