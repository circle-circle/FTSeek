"""Contracts for shared instruction-geometry validation and its write gate."""

import json
import sqlite3

import pytest

from app.playbook.db import PlaybookDB
from app.playbook.instruction_geometry import (
    GEOMETRY_INVALID,
    GEOMETRY_NOT_EVALUABLE,
    GEOMETRY_VALID,
    evaluate_instruction_geometry,
)


@pytest.mark.parametrize("direction", ["BUY", "LONG", " buy "])
def test_long_geometry_valid(direction):
    verdict = evaluate_instruction_geometry(direction, "100", "90", "110")
    assert verdict.status == GEOMETRY_VALID
    assert verdict.risk_reward == pytest.approx(1.0)


@pytest.mark.parametrize("direction", ["SELL_SHORT", "SHORT", " short "])
def test_short_geometry_valid(direction):
    verdict = evaluate_instruction_geometry(direction, 100, 110, 90)
    assert verdict.status == GEOMETRY_VALID
    assert verdict.risk_reward == pytest.approx(1.0)


@pytest.mark.parametrize(
    "direction,entry,stop,target",
    [
        ("BUY", 100, 110, 120),
        ("BUY", 100, 90, 80),
        ("BUY", 100, 120, 80),
        ("SELL_SHORT", 100, 90, 80),
        ("SELL_SHORT", 100, 110, 120),
        ("SELL_SHORT", 100, 80, 120),
    ],
)
def test_contradictory_geometry_invalid(direction, entry, stop, target):
    verdict = evaluate_instruction_geometry(direction, entry, stop, target)
    assert verdict.status == GEOMETRY_INVALID
    assert verdict.reason


@pytest.mark.parametrize("direction", ["BUY", "SELL_SHORT"])
@pytest.mark.parametrize("stop,target", [(100, 120), (90, 100), (100, 100)])
def test_equal_price_boundaries_invalid(direction, stop, target):
    assert evaluate_instruction_geometry(direction, 100, stop, target).status == GEOMETRY_INVALID


@pytest.mark.parametrize("field", ["entry_price", "stop_loss", "take_profit"])
@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_nonpositive_or_nonfinite_prices_invalid(field, bad):
    values = {"entry_price": 100, "stop_loss": 90, "take_profit": 110}
    values[field] = bad
    verdict = evaluate_instruction_geometry("BUY", **values)
    assert verdict.status == GEOMETRY_INVALID
    assert verdict.reason == f"{field}_not_finite_positive"


@pytest.mark.parametrize("field", ["entry_price", "stop_loss", "take_profit"])
@pytest.mark.parametrize("missing", [None, "", "   ", "not-a-number", object()])
def test_missing_or_unparseable_prices_not_evaluable(field, missing):
    values = {"entry_price": 100, "stop_loss": 90, "take_profit": 110}
    values[field] = missing
    assert evaluate_instruction_geometry("BUY", **values).status == GEOMETRY_NOT_EVALUABLE


def test_any_missing_peer_disables_even_explicit_zero_interception():
    verdict = evaluate_instruction_geometry("BUY", 0, None, 110)
    assert verdict.status == GEOMETRY_NOT_EVALUABLE


def test_nonfinite_geometric_risk_reward_invalid():
    verdict = evaluate_instruction_geometry("BUY", 1e-300, 5e-301, 1e308)
    assert verdict.status == GEOMETRY_INVALID
    assert verdict.reason == "risk_reward_not_finite_positive"
    assert verdict.risk_reward == float("inf")


@pytest.mark.parametrize("direction", ["SKIP", "SELL", "", None])
def test_other_directions_keep_existing_evaluation_paths(direction):
    verdict = evaluate_instruction_geometry(direction, 100, 110, 80)
    assert verdict.status == GEOMETRY_NOT_EVALUABLE
    assert verdict.reason == "unsupported_direction"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(
        "app.playbook.admission.apply",
        lambda inst: (inst, {"verdict": "PASS", "reasons": [], "enforce": False}),
    )
    monkeypatch.setattr(
        "app.playbook.admission.evaluate",
        lambda inst: {"verdict": "PASS", "reasons": [], "metrics": {}},
    )
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    playbook_db = PlaybookDB(conn=conn)
    playbook_db.ensure_tables()
    yield playbook_db
    conn.close()


def _instruction(direction="BUY", **overrides):
    values = {
        "date": "2027-01-02",
        "symbol": "US.GEOMETRY",
        "direction": direction,
        "entry_price": 100.0,
        "stop_loss": 90.0 if direction in ("BUY", "LONG") else 110.0,
        "take_profit": 110.0 if direction in ("BUY", "LONG") else 90.0,
        "position_size": 100,
        "confidence": 80,
        "decision_id": "DA-20270102-GEOMETRY",
        "raw_instruction": {"source": "geometry-contract"},
    }
    values.update(overrides)
    return values


def _stored_row(db, instruction_id):
    return db._conn().execute(
        "SELECT direction, skip_reason, raw_instruction_json "
        "FROM playbook_instructions WHERE id=?", (instruction_id,)
    ).fetchone()


@pytest.mark.parametrize("direction", ["BUY", "LONG", "SELL_SHORT", "SHORT"])
def test_write_gate_legal_instruction_unchanged(db, direction, caplog):
    with caplog.at_level("WARNING"):
        instruction_id = db.save_instruction(_instruction(direction))
    row = _stored_row(db, instruction_id)
    assert row["direction"] == direction
    assert not row["skip_reason"]
    assert "INSTRUCTION_GEOMETRY" not in caplog.text


@pytest.mark.parametrize(
    "direction,stop,target",
    [("BUY", 110, 120), ("SELL_SHORT", 90, 80)],
)
def test_write_gate_invalid_instruction_uses_existing_skip_shape(
    db, direction, stop, target, caplog
):
    with caplog.at_level("WARNING"):
        instruction_id = db.save_instruction(
            _instruction(direction, stop_loss=stop, take_profit=target)
        )
    row = _stored_row(db, instruction_id)
    assert row["direction"] == "SKIP"
    assert row["skip_reason"].startswith("INVALID_INSTRUCTION_GEOMETRY:")
    raw = json.loads(row["raw_instruction_json"])
    assert raw["original_direction"] == direction
    assert raw["instruction_geometry"]["blocked"] is True
    assert "INSTRUCTION_GEOMETRY" in caplog.text


def test_write_gate_missing_price_does_not_intercept(db):
    instruction_id = db.save_instruction(_instruction(stop_loss=None))
    row = _stored_row(db, instruction_id)
    assert row["direction"] == "BUY"
    assert not row["skip_reason"]


def test_write_gate_existing_skip_row_untouched(db):
    instruction_id = db.save_instruction(_instruction(
        "SKIP", stop_loss=0, take_profit=-1, skip_reason="original skip"
    ))
    row = _stored_row(db, instruction_id)
    assert row["direction"] == "SKIP"
    assert row["skip_reason"] == "original skip"
