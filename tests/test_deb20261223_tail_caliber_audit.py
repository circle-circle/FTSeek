import json
import sqlite3

import pytest

from scripts import deb20261223_tail_caliber_audit as audit


def _db(tmp_path):
    path = tmp_path / "t.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE trade_records (id INTEGER PRIMARY KEY,trade_date TEXT,symbol TEXT,"
        "direction TEXT,entry_time TEXT,exit_time TEXT,holding_hours REAL,pnl_net REAL,quantity REAL DEFAULT 1,"
        "exit_reason TEXT,source_type TEXT,owner_strategy TEXT,metadata_json TEXT,data_quality TEXT)"
    )
    con.execute(
        "CREATE TABLE playbook_instructions (id INTEGER PRIMARY KEY,"
        "raw_instruction_json TEXT,metadata_json TEXT,exit_time TEXT,quantity REAL)"
    )
    con.execute(
        "INSERT INTO playbook_instructions (id,raw_instruction_json,metadata_json) VALUES (1,?,?)",
        (json.dumps({"planned_entry": 100}), json.dumps({"quality_shadow": {}})),
    )
    rows = [
        (1, "2026-12-20", "US.AAA", "SHORT", "2026-12-20T09:45:00-05:00",
         "2026-12-21T12:00:00-05:00", 26.25, -100, "SL_INITIAL", "PLAYBOOK_SIM", "DA",
         json.dumps({"playbook_instruction_id": 1, "config_version": "exit-v1",
                     "_tight_sl_killed": True,
                     "exit_telemetry": {"partial_reductions_combined": True}}), "clean"),
        (2, "2026-12-21", "US.BBB", "LONG", "2026-12-21T08:00:00-05:00",
         "2026-12-21T15:00:00-05:00", 7.0, 50, "SL_TRAIL_LOCK", "PLAYBOOK_SIM", "EXT",
         json.dumps({"config_version": "exit-v1"}), "real"),
        (3, "2026-12-21", "US.CCC", "SHORT", "2026-12-21T10:00:00-05:00",
         "2026-12-21T11:00:00-05:00", 1.0, -20, "SL_INITIAL", "PLAYBOOK_SIM", "DA",
         json.dumps({"config_version": "exit-v2"}), "clean"),
        (4, "2026-12-21", "US.SYNC", "LONG", None, "2026-12-21T11:00:00-05:00",
         1.0, 1000, "SYNC", "POSITION_SYNC", None, "{}", "clean"),
        (5, "2026-12-21", "US.TEST", "LONG", None, "2026-12-21T11:00:00-05:00",
         1.0, 500, "TEST", "PLAYBOOK_SIM", "DA",
         json.dumps({"exclusion_reason": "first_run_test_2026-09-17"}), "clean"),
        (6, "2026-06-30", "US.OLD", "LONG", None, "2026-06-30T11:00:00-04:00",
         1.0, 5000, "OLD", "PLAYBOOK_SIM", "DA", "{}", "clean"),
    ]
    con.executemany(
        "INSERT INTO trade_records (id,trade_date,symbol,direction,entry_time,exit_time,"
        "holding_hours,pnl_net,exit_reason,source_type,owner_strategy,metadata_json,data_quality) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    return path


def test_clean_cohort_and_tail_dimensions(tmp_path):
    result = audit.run(_db(tmp_path))
    assert result["cohorts"]["legacy_document"]["n"] == 5
    assert result["cohorts"]["a9_a10_clean"]["n"] == 3
    assert result["cohorts"]["a9_a10_clean"]["net"] == -70
    assert result["overnight"]["true_cross_day"]["net"] == -100
    assert result["overnight"]["same_day_ge_6h"]["net"] == 50
    assert result["overnight"]["other_intraday"]["net"] == -20
    assert result["sl_initial"]["n"] == 2
    assert result["sl_initial"]["early_tight_n"] == 1
    assert result["sl_initial"]["early_tight_net"] == -100
    assert result["sl_initial"]["base_or_other_n"] == 1
    assert result["multi_leg_combined"]["n"] == 1
    assert result["planned_entry_coverage"] == {
        "joined_playbook_sim_n": 1, "raw_planned_entry_n": 1,
        "quality_shadow_planned_entry_n": 0,
        "note": "raw 与 quality_shadow 是不同覆盖载体；不得用后者代表全窗。",
    }
    assert set(result["by_exit_config_version"]) == {"exit-v1", "exit-v2"}
    assert result["economic_verdict_eligible"] is False


def test_missing_clean_columns_fails_instead_of_falling_back(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE trade_records (id INTEGER,trade_date TEXT)")
    con.close()
    with pytest.raises(RuntimeError, match="A9/A10"):
        audit.run(path)
