"""Contracts for the read-only RFC-20261228 B0 readiness audit."""
import json
import sqlite3
from datetime import date

from scripts.deb20261228_sim_payoff_independent_review import (
    analysis_checkpoint_coverage,
    capacity_competition,
    jsonl_window,
    patient_deadline_minutes,
    trading_days,
)


def test_calendar_ssot_counts_and_half_day_deadline():
    assert len(trading_days("2026-12-01", "2026-12-24")) == 18
    assert len(trading_days("2026-12-29", "2027-03-31")) == 63
    assert patient_deadline_minutes(date(2026, 12, 24)) == 12 * 60 + 50
    assert patient_deadline_minutes(date(2026, 12, 23)) == 15 * 60 + 50


def test_jsonl_without_top_level_timestamp_is_not_dropped(tmp_path):
    path = tmp_path / "funnel.jsonl"
    path.write_text('{"candidates": []}\nnot-json\n{"candidates": []}\n')
    rows, errors = jsonl_window(path, "0000-01-01", "9999-12-31", ())
    assert len(rows) == 2
    assert errors == 1


def test_capacity_competition_uses_candidate_observed_at():
    batches = [
        {"source": "DA", "candidates": [
            {"observed_at": "2026-12-02T10:00:00-05:00", "selection_status": "selected"},
            {"observed_at": "2026-12-02T10:00:00-05:00", "selection_status": "selected"},
            {"observed_at": "2026-12-02T10:00:00-05:00", "selection_status": "budget_cut"},
        ]},
        {"source": "DA", "candidates": [
            {"observed_at": "2026-12-03T10:00:00-05:00", "selection_status": "selected"},
        ]},
        {"source": "DA", "candidates": [
            {"observed_at": "2026-11-30T10:00:00-05:00", "selection_status": "budget_cut"},
        ]},
    ]
    result = capacity_competition(batches, "2026-12-01", "2026-12-24")
    assert result["batches_in_window"] == 2
    assert result["with_budget_cut"] == 1
    assert result["with_cut_and_ge2_selected"] == 1
    assert result["selected_total"] == 3
    assert result["budget_cut_total"] == 1


def test_analysis_checkpoint_unique_join_timestamp_and_plan_hash(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE playbook_instructions (id INTEGER, date TEXT, decision_id TEXT, raw_instruction_json TEXT)"
    )
    plan = {"planned_entry": 100, "planned_stop_loss": 95, "planned_take_profit": 110}
    rows = [
        (1, "2026-12-01", "DA-1", json.dumps(plan)),
        (2, "2026-12-02", "DA-2", json.dumps(plan)),
    ]
    conn.executemany("INSERT INTO playbook_instructions VALUES (?,?,?,?)", rows)
    day = tmp_path / "2026-12-01"
    day.mkdir()
    (day / "US.A.json").write_text(json.dumps({
        "timestamp": 1796000000.0,
        "_ic_decision_id": "DA-1",
        "_llm_output": {"execution_plan": {
            "entry_price": 100, "stop_loss_price": 95, "take_profit_price": 110,
        }},
    }))
    # Raw research files are inputs, not analysis checkpoint decisions.
    (day / "US.A.raw.json").write_text("not-an-analysis")

    result = analysis_checkpoint_coverage(conn, tmp_path, "2026-12-01", "2026-12-24")
    assert result["da_instructions"] == 2
    assert result["raw_plan_complete"] == 2
    assert result["plan_hash_computable"] == 2
    assert result["checkpoint_decision_join"] == 1
    assert result["checkpoint_timestamp_join"] == 1
    assert result["checkpoint_plan_match"] == 1
    assert result["checkpoint_missing_or_nonunique"] == 1
    assert result["checkpoint_parse_errors"] == 0
    assert result["duplicate_checkpoint_keys"] == 0
