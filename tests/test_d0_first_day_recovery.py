"""Contracts for the real D0 SIM canary and its isolated evaluation."""
import json
import sqlite3
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from app.playbook.first_day_recovery import ARM, allocation_bucket, build_assignment
from app.playbook.pipeline import _check_playbook_exit_rules
from scripts.d0_first_day_recovery_report import load_rows, summarize

ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 28, 11, 0, tzinfo=ET)
ENTRY = "2026-12-28T09:30:00-05:00"
CFG = {
    "d0_first_day_recovery_enabled": True,
    "d0_first_day_recovery_allocation_pct": 50,
    "patient_exit_enabled": True,
    "patient_exit_max_underwater_pct": 1.0,
    "patient_exit_deadline_hhmm": 1550,
}


def meta(trade_id, **overrides):
    result = {
        "_source_type": "PLAYBOOK_SIM", "_entry_session": "regular",
        "_trade_id": trade_id, "decision_id": f"DA-{trade_id}-US.TEST-x",
    }
    result.update(overrides)
    return result


def build(trade_id, **overrides):
    config = dict(CFG)
    config.update(overrides.pop("config", {}))
    return build_assignment(
        meta=meta(trade_id, **overrides), entry_time_str=ENTRY,
        gross_profit_pct=-0.5, net_profit_pct=-0.6, mfe_pct=0.05,
        held_minutes=60.0, pb_cfg=config, now=NOW,
    )


def test_assignment_split_is_deterministic_and_idempotent():
    treatment_id = next(i for i in range(1, 100) if allocation_bucket(i) < 50)
    baseline_id = next(i for i in range(1, 100) if allocation_bucket(i) >= 50)
    treatment = build(treatment_id)
    baseline = build(baseline_id)
    assert treatment["assigned"] is True and treatment["experiment_arm"] == ARM
    assert baseline["assigned"] is False and baseline["experiment_arm"] is None
    assert build(treatment_id, d0_first_day_recovery=treatment) is None
    assert build(baseline_id, d0_first_day_recovery=baseline) is None


@pytest.mark.parametrize("overrides", [
    {"_source_type": "PLAYBOOK_LIVE"},
    {"_entry_session": "premarket"},
    {"decision_id": "EXT-2026-12-28-US.TEST"},
    {"experiment_arm": "EXT_X1"},
    {"patient_exit": {"armed_at": NOW.isoformat()}},
    {"_patient_exit_expired": True},
])
def test_non_baseline_identities_are_excluded(overrides):
    assert build(7, **overrides) is None


def test_time_gross_and_config_boundaries():
    assert build(7, _source_type="PLAYBOOK_SIM") is not None
    assert build(7, config={"d0_first_day_recovery_enabled": False}) is None
    assert build(7, config={"patient_exit_enabled": False}) is None
    assert build(7, config={"d0_first_day_recovery_allocation_pct": 0}) is None
    assert build(7, config={"patient_exit_max_underwater_pct": 0.4}) is None
    overnight = build_assignment(
        meta=meta(7), entry_time_str="2026-12-27T09:30:00-05:00",
        gross_profit_pct=-0.5, net_profit_pct=-0.6, mfe_pct=0.05,
        held_minutes=60, pb_cfg=CFG, now=NOW)
    assert overnight is None


def test_half_day_deadline_is_1250_not_1550():
    entry = "2026-12-24T09:30:00-05:00"
    at_1249 = datetime(2026, 12, 24, 12, 49, tzinfo=ET)
    at_1250 = datetime(2026, 12, 24, 12, 50, tzinfo=ET)
    kwargs = dict(meta=meta(7), entry_time_str=entry, gross_profit_pct=-0.5,
                  net_profit_pct=-0.6, mfe_pct=0.05, held_minutes=60, pb_cfg=CFG)
    assert build_assignment(now=at_1249, **kwargs) is not None
    assert build_assignment(now=at_1250, **kwargs) is None


class _CfgStub(dict):
    def get_horizon_top(self, key, default=None):
        return self.get(key, default if default is not None else {})


def exit_cfg():
    return {
        **CFG,
        "dead_signal_exit_enabled": True, "dead_signal_exit_minutes": 60,
        "dead_signal_exit_mfe_pct": 0.15, "dead_signal_reentry_extension_min": 0,
        "dead_signal_overnight_daily_reset_enabled": True,
        "loser_overnight_enabled": True, "loser_overnight_max_hold_days": 5,
        "loser_overnight_max_depth_pct": 99,
        "overnight_hold_enabled": False,
        "early_dead_signal_shadow_enabled": False,
    }


def run_exit(trade_id):
    metadata = meta(trade_id, cohort="A", horizon="short")
    with patch("app.playbook.config.get_playbook_config", return_value=_CfgStub(exit_cfg())), \
         patch("app.playbook.first_day_recovery._et_now", return_value=NOW):
        return _check_playbook_exit_rules(
            direction="LONG", entry_price=100.0, current_price=99.5,
            initial_sl=95.0, peak_price=100.05, meta=metadata,
            held_minutes=61.0, minutes_to_close=200.0, minutes_from_open=61.0,
            entry_time_str=ENTRY,
        ), metadata


def test_exit_engine_treatment_enters_dead_signal_and_baseline_keeps_w_week():
    treatment_id = next(i for i in range(1, 100) if allocation_bucket(i) < 50)
    baseline_id = next(i for i in range(1, 100) if allocation_bucket(i) >= 50)
    (reason, _, _, _), treatment_meta = run_exit(treatment_id)
    assert reason == "DEAD_SIGNAL_EXIT"
    assert treatment_meta["experiment_arm"] == ARM
    assert treatment_meta["d0_first_day_recovery"]["assigned"] is True
    assert treatment_meta["_d0_record_dirty"] is True

    (reason, _, _, _), baseline_meta = run_exit(baseline_id)
    assert reason == ""
    assert "experiment_arm" not in baseline_meta
    assert baseline_meta["d0_first_day_recovery"]["assigned"] is False


def test_overnight_canary_skips_d0_before_any_broker_call():
    from app.playbook import overnight_gap_budget as og
    row = {"source_type": "PLAYBOOK_SIM", "decision_id": "DA-x", "id": 1}
    with patch.object(og, "enabled", return_value=True):
        result = og.request_trim(
            dual=None, db_path="unused.db", row=row,
            meta={"experiment_arm": ARM}, current_price=100.0,
            now_et=NOW, minutes_to_close=15)
    assert result is None


def test_report_separates_arms_and_never_fills_unknown_with_zero():
    rows = [
        {"trade_id": 1, "date": "2026-12-28", "symbol": "US.A", "direction": "LONG",
         "assigned": True, "closed": True, "net": -10.0, "resolved": True,
         "exit_reason": "PATIENT_EXIT_STOP", "patient_mode": "stop"},
        {"trade_id": 2, "date": "2026-12-28", "symbol": "US.B", "direction": "LONG",
         "assigned": False, "closed": True, "net": -20.0, "resolved": True,
         "exit_reason": "SL_INITIAL", "patient_mode": None},
        {"trade_id": 3, "date": "2026-12-29", "symbol": "US.C", "direction": "LONG",
         "assigned": True, "closed": False, "net": None, "resolved": False,
         "exit_reason": "", "patient_mode": None},
    ]
    result = summarize(rows, "/tmp/test-d0.db", "2026-12-28")
    assert result["treatment"]["assigned_n"] == 2
    assert result["baseline"]["assigned_n"] == 1
    assert result["treatment"]["unresolved_n"] == 1
    assert result["treatment"]["net_sum_usd"] == -10.0
    assert result["baseline"]["net_sum_usd"] == -20.0
    assert result["verdict"] == "INSUFFICIENT"


def test_empty_report_still_pins_actual_database_file(tmp_path):
    db = tmp_path / "empty.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER, trade_date TEXT, symbol TEXT, direction TEXT,"
        "entry_time TEXT, exit_time TEXT, exit_reason TEXT, pnl_net REAL, realized_pnl REAL,"
        "fees_est REAL, metadata_json TEXT, source_type TEXT)")
    conn.close()
    rows, actual_db = load_rows(db, "2026-12-28")
    assert rows == []
    assert actual_db == str(db.resolve())


def test_load_rows_supports_sqlite_row_and_computes_net(tmp_path):
    db = tmp_path / "eligible.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER, trade_date TEXT, symbol TEXT, direction TEXT,"
        "entry_time TEXT, exit_time TEXT, exit_reason TEXT, pnl_net REAL, realized_pnl REAL,"
        "fees_est REAL, metadata_json TEXT, source_type TEXT)")
    treatment_meta = json.dumps({"d0_first_day_recovery": {"eligible": True, "assigned": True}})
    baseline_meta = json.dumps({"d0_first_day_recovery": {"eligible": True, "assigned": False}})
    conn.executemany(
        "INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "2026-12-28", "US.A", "LONG", "2026-12-28T09:30:00-05:00",
             "2026-12-28T10:30:00-05:00", "TP", 5.0, 7.0, 2.0, treatment_meta, "PLAYBOOK_SIM"),
            (2, "2026-12-28", "US.B", "LONG", "2026-12-28T09:30:00-05:00",
             "2026-12-28T10:30:00-05:00", "TP", None, 7.0, 2.0, baseline_meta, "PLAYBOOK_SIM"),
        ],
    )
    conn.commit()
    conn.close()
    rows, actual_db = load_rows(db, "2026-12-28")
    assert [row["net"] for row in rows] == [5.0, 5.0]
    assert [row["assigned"] for row in rows] == [True, False]
    assert actual_db == str(db.resolve())


def test_d0_assignment_cardinality_uses_only_eligible_records(tmp_path, monkeypatch):
    from scripts import shadow_field_cardinality as cardinality
    db = tmp_path / "cardinality.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE trade_records (source_type TEXT, trade_date TEXT, metadata_json TEXT)")
    rows = [
        ("PLAYBOOK_SIM", "2026-12-28", json.dumps({"d0_first_day_recovery": {"eligible": True, "assigned": True}})),
        ("PLAYBOOK_SIM", "2026-12-28", json.dumps({"d0_first_day_recovery": {"eligible": True, "assigned": False}})),
        ("PLAYBOOK_SIM", "2026-12-28", json.dumps({"other": 1})),
        ("PLAYBOOK_LIVE", "2026-12-28", json.dumps({"d0_first_day_recovery": {"eligible": True, "assigned": True}})),
    ]
    conn.executemany("INSERT INTO trade_records VALUES (?,?,?)", rows)
    conn.commit()
    conn.close()
    monkeypatch.setattr(cardinality, "_DB", db)
    assert sorted(cardinality._load_d0_assignments("2026-12-01")) == ["false", "true"]
