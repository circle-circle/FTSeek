"""Hermetic contracts for the read-only SIM expansion evidence report.

All fixtures use temporary SQLite schemas; no production DB, broker, network,
cron, env, or write path is touched. Timestamps use America/New_York so DST is
resolved by ZoneInfo rather than a fixed UTC offset.
"""
from __future__ import annotations

import inspect
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import sim_expansion_report as report

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]

SCHEMA = """
CREATE TABLE playbook_instructions (
    id INTEGER PRIMARY KEY,
    date TEXT,
    symbol TEXT,
    direction TEXT,
    skip_reason TEXT,
    entry_price REAL,
    stop_loss REAL,
    take_profit REAL,
    position_size INTEGER,
    risk_amount REAL,
    confidence INTEGER,
    executed INTEGER DEFAULT 0,
    execution_price REAL,
    execution_time TEXT,
    exit_price REAL,
    exit_time TEXT,
    exit_reason TEXT,
    outcome TEXT,
    decision_id TEXT,
    execution_state TEXT DEFAULT 'PENDING',
    row_kind TEXT DEFAULT 'instruction',
    metadata_json TEXT
);
CREATE TABLE trade_records (
    id INTEGER PRIMARY KEY,
    trade_date TEXT,
    symbol TEXT,
    direction TEXT,
    entry_time TEXT,
    exit_time TEXT,
    entry_price REAL,
    exit_price REAL,
    quantity INTEGER,
    realized_pnl REAL,
    pnl_pct REAL,
    exit_reason TEXT,
    fees_est REAL,
    pnl_net REAL,
    mfe_pct REAL,
    mae_pct REAL,
    signal_strength INTEGER,
    signal_confidence REAL,
    futu_order_id TEXT,
    decision_id TEXT,
    metadata_json TEXT,
    source_type TEXT,
    owner_strategy TEXT,
    mode TEXT,
    trade_mode TEXT
);
"""


def _ts(day: str, hour: int, minute: int = 0) -> str:
    year, month, dom = (int(part) for part in day.split("-"))
    return datetime(year, month, dom, hour, minute, tzinfo=ET).isoformat()


def _db(tmp_path):
    path = tmp_path / "report.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)
    return path


def _instruction(
    conn,
    iid,
    *,
    date_="2026-12-21",
    symbol="US.ALPHA",
    direction="BUY",
    skip_reason="",
    entry=100.0,
    stop=95.0,
    qty=10,
    confidence=70,
    executed=0,
    execution_state="PENDING",
    outcome=None,
    decision_id=None,
    execution_time=None,
    row_kind="instruction",
):
    decision_id = decision_id or f"DA-{date_.replace('-', '')}-{symbol}-{iid}"
    conn.execute(
        "INSERT INTO playbook_instructions "
        "(id, date, symbol, direction, skip_reason, entry_price, stop_loss, position_size, "
        " confidence, executed, execution_time, outcome, decision_id, execution_state, "
        " row_kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            iid, date_, symbol, direction, skip_reason, entry, stop, qty,
            confidence, executed, execution_time, outcome, decision_id,
            execution_state, row_kind,
        ),
    )
    return decision_id


def _trade(
    conn,
    tid,
    *,
    date_="2026-12-21",
    symbol="US.ALPHA",
    direction="LONG",
    entry_time=None,
    exit_time=None,
    entry=100.0,
    exit_price=105.0,
    qty=10,
    pnl_net=None,
    realized=None,
    fees=None,
    mfe=1.0,
    mae=0.5,
    decision_id=None,
    metadata=None,
    trade_mode="simulate",
    owner="playbook_sim",
    source_type="PLAYBOOK_SIM",
    confidence=0.75,
):
    meta = dict(metadata or {})
    conn.execute(
        "INSERT INTO trade_records "
        "(id, trade_date, symbol, direction, entry_time, exit_time, entry_price, exit_price, "
        " quantity, realized_pnl, fees_est, pnl_net, mfe_pct, mae_pct, signal_confidence, "
        " decision_id, metadata_json, source_type, owner_strategy, mode, trade_mode) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            tid, date_, symbol, direction,
            entry_time or _ts(date_, 10),
            exit_time if exit_time is not None else _ts(date_, 15, 55),
            entry, exit_price, qty, realized, fees, pnl_net, mfe, mae, confidence,
            decision_id, json.dumps(meta), source_type, owner, "futu_simulate", trade_mode,
        ),
    )


def _by_id(report_obj, group, assignment_id):
    for assignment in report_obj["assignments"][group]:
        if assignment["assignment_id"] == assignment_id:
            return assignment
    raise AssertionError(f"missing assignment {assignment_id}")


# ---------------------------------------------------------------------------
# 1. planned risk / directions
# ---------------------------------------------------------------------------


def test_planned_risk_uses_entry_stop_quantity_for_long_and_short(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        _instruction(conn, 1, direction="BUY", entry=100.0, stop=95.0, qty=10,
                     skip_reason="chase_cap")
        _instruction(conn, 2, direction="SELL_SHORT", entry=200.0, stop=210.0, qty=5,
                     skip_reason="stale_quote")
        _instruction(conn, 3, direction="BUY", entry=100.0, stop=0.0, qty=10,
                     skip_reason="bad_stop")
        _instruction(conn, 4, direction="BUY", entry=100.0, stop=95.0, qty=10,
                     skip_reason="", executed=0, execution_state="PENDING")

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)

    long_a = _by_id(result, "DA", "DA:1")
    short_a = _by_id(result, "DA", "DA:2")
    bad_a = _by_id(result, "DA", "DA:3")
    pending_a = _by_id(result, "DA", "DA:4")

    assert long_a["direction"] == "LONG"
    assert short_a["direction"] == "SHORT"
    assert long_a["planned_risk_usd"] == pytest.approx(50.0)
    assert short_a["planned_risk_usd"] == pytest.approx(50.0)
    assert long_a["planned_risk_units"] == "USD"
    assert bad_a["planned_risk_usd"] is None
    assert pending_a["planned_risk_usd"] == pytest.approx(50.0)

    assert long_a["arm"] == "DA_REJECTED_SHADOW"
    assert long_a["outcome_status"] == "rejected"
    assert pending_a["arm"] == "DA_REJECTED_SHADOW"
    assert pending_a["outcome_status"] == "pending"
    assert pending_a["executed"] is False


# ---------------------------------------------------------------------------
# 2. net unknown, coverage, summary
# ---------------------------------------------------------------------------


def test_unknown_net_stays_null_and_summary_reports_coverage(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        d1 = _instruction(conn, 1, symbol="US.WIN", executed=1, execution_state="BOOKED",
                          outcome="win")
        d2 = _instruction(conn, 2, symbol="US.LOSS", executed=1, execution_state="BOOKED",
                          outcome="loss", direction="SELL_SHORT")
        d3 = _instruction(conn, 3, symbol="US.UNKNOWN", executed=1, execution_state="BOOKED",
                          outcome="win")
        _instruction(conn, 4, symbol="US.REJ", skip_reason="entry_confirm_reversed",
                     outcome="skipped")
        _trade(conn, 101, symbol="US.WIN", decision_id=d1, pnl_net=8.0, mfe=2.0, mae=0.5,
               metadata={"playbook_instruction_id": 1})
        _trade(conn, 102, symbol="US.LOSS", direction="SHORT", decision_id=d2,
               pnl_net=-5.0, mfe=1.0, mae=1.5,
               metadata={"playbook_instruction_id": 2})
        # gross known, fee unknown => net must stay NULL, never 0 and never gross.
        _trade(conn, 103, symbol="US.UNKNOWN", decision_id=d3, realized=10.0, fees=None,
               pnl_net=None, mfe=0.5, mae=0.2,
               metadata={"playbook_instruction_id": 3})

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)

    unknown = _by_id(result, "DA", "DA:3")
    assert unknown["actual_net_usd"] is None
    assert unknown["actual_net_known"] is False
    assert unknown["actual_net_usd"] != 0
    assert unknown["net_status"] == "UNKNOWN_INCOMPLETE_TRADE_NET"
    assert unknown["net_unknown_trade_ids"] == [103]

    summary = result["summary"]["DA"]
    assert summary["assignment_count"] == 4
    assert summary["executed_count"] == 3
    assert summary["resolved_count"] == 3
    assert summary["rejected_count"] == 1
    assert summary["known_net_assignment_count"] == 2
    assert summary["known_net_coverage"] == pytest.approx(2 / 3, abs=1e-6)
    assert summary["known_net_coverage_over_resolved"] == pytest.approx(2 / 3, abs=1e-6)
    assert summary["actual_net_sum_usd"] == pytest.approx(3.0)
    assert summary["avg_win_usd"] == pytest.approx(8.0)
    assert summary["avg_loss_usd"] == pytest.approx(-5.0)
    assert summary["mfe_known_count"] == 3
    assert summary["mfe_coverage"] == pytest.approx(1.0)
    assert summary["mfe_mean_pct"] == pytest.approx((2.0 + 1.0 + 0.5) / 3)
    assert summary["mae_known_count"] == 3
    assert summary["mae_mean_pct"] == pytest.approx((0.5 + 1.5 + 0.2) / 3)
    assert summary["rejection_reason_counts"] == {"entry_confirm_reversed": 1}

    rejected = _by_id(result, "DA", "DA:4")
    assert rejected["actual_net_usd"] is None
    assert rejected["counterfactual_net_usd"] is None
    assert rejected["counterfactual_owner"] == "RFC-158"

    by_arm = result["summary_by_arm"]
    assert set(by_arm) == {"DA_BASELINE", "DA_REJECTED_SHADOW", "EXT_X1", "ALL"}
    baseline_arm = by_arm["DA_BASELINE"]
    assert baseline_arm["assignment_count"] == 3
    assert baseline_arm["known_net_assignment_count"] == 2
    assert baseline_arm["actual_net_sum_usd"] == pytest.approx(3.0)
    assert baseline_arm["avg_win_usd"] == pytest.approx(8.0)
    assert baseline_arm["avg_loss_usd"] == pytest.approx(-5.0)
    rejected_arm = by_arm["DA_REJECTED_SHADOW"]
    assert rejected_arm["assignment_count"] == 1
    assert rejected_arm["actual_net_sum_usd"] is None
    assert rejected_arm["known_net_assignment_count"] == 0
    assert rejected_arm["known_net_coverage"] is None
    assert rejected_arm["mfe_coverage"] is None
    assert rejected_arm["mae_coverage"] is None

    separation = result["separation"]
    assert separation["actual_sim_net_usd"]["included"] is True
    assert separation["counterfactual_net_usd"]["included"] is False
    assert separation["counterfactual_net_usd"]["value"] is None
    assert separation["counterfactual_net_usd"]["owner"] == "RFC-158"


def test_open_trade_provisional_net_is_not_counted_as_realized(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        decision = _instruction(conn, 1, symbol="US.OPEN", executed=1,
                                execution_state="BOOKED", outcome="holding")
        _trade(conn, 151, symbol="US.OPEN", decision_id=decision, pnl_net=999.0,
               exit_time="", metadata={"playbook_instruction_id": 1})
        _trade(conn, 152, symbol="US.OPENX", decision_id="EXT-2026-12-21-US.OPENX-premarket",
               pnl_net=888.0, exit_time="", metadata={"experiment_arm": "EXT_X1"},
               owner="extended_hours_entry")

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)

    da = _by_id(result, "DA", "DA:1")
    assert da["outcome_status"] == "pending"
    assert da["actual_net_usd"] is None
    assert da["net_status"] == "PENDING_OPEN_TRADE"
    ext = _by_id(result, "EXT_X1", "EXT_X1:152")
    assert ext["outcome_status"] == "pending"
    assert ext["actual_net_usd"] is None
    assert ext["net_status"] == "PENDING_OPEN_TRADE"
    assert result["summary"]["DA"]["actual_net_sum_usd"] is None
    assert result["summary"]["EXT_X1"]["actual_net_sum_usd"] is None


# ---------------------------------------------------------------------------
# 3. identity fanout
# ---------------------------------------------------------------------------


def test_identity_conflict_marks_unknown_and_never_double_counts(tmp_path):
    db = _db(tmp_path)
    shared = "DA-20261221-US.ALPHA-SHARED"
    with sqlite3.connect(db) as conn:
        _instruction(conn, 1, symbol="US.ALPHA", decision_id=shared, executed=1,
                     execution_state="BOOKED", outcome="win")
        _instruction(conn, 2, symbol="US.ALPHA", decision_id=shared, executed=1,
                     execution_state="BOOKED", outcome="win")
        # metadata points at #1, decision_id is shared by #1 and #2 => ambiguous.
        _trade(conn, 201, symbol="US.ALPHA", decision_id=shared, pnl_net=10.0,
               metadata={"playbook_instruction_id": 1})

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)
    first = _by_id(result, "DA", "DA:1")
    second = _by_id(result, "DA", "DA:2")

    for assignment in (first, second):
        assert assignment["link_status"] == "AMBIGUOUS_IDENTITY"
        assert assignment["outcome_status"] == "unknown"
        assert assignment["actual_net_usd"] is None
        assert assignment["linked_trade_ids"] == []
        assert assignment["net_status"] == "UNKNOWN_IDENTITY_CONFLICT"

    assert result["scope"]["da_identity_conflict_assignments"] == 2
    assert result["summary"]["DA"]["known_net_assignment_count"] == 0
    assert result["summary"]["DA"]["actual_net_sum_usd"] is None


def test_cross_arm_tagged_trade_is_not_claimed_by_da_baseline(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        decision = _instruction(conn, 1, symbol="US.ALPHA", executed=1,
                                execution_state="BOOKED", outcome="win")
        _trade(conn, 301, symbol="US.ALPHA", decision_id=decision, pnl_net=10.0,
               metadata={"playbook_instruction_id": 1, "experiment_arm": "EXT_X1"},
               owner="extended_hours_entry")

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)
    assignment = _by_id(result, "DA", "DA:1")
    assert assignment["link_status"] == "CROSS_ARM_CONFLICT"
    assert assignment["actual_net_usd"] is None
    assert assignment["outcome_status"] == "unknown"
    # The same trade belongs to EXT_X1 only; net counted once, not twice.
    assert result["summary"]["DA"]["actual_net_sum_usd"] is None
    assert result["summary"]["EXT_X1"]["actual_net_sum_usd"] == pytest.approx(10.0)
    assert result["summary"]["ALL"]["actual_net_sum_usd"] == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# 4. rejected assignments never get a fabricated net
# ---------------------------------------------------------------------------


def test_rejected_assignment_has_no_actual_or_counterfactual_net(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        decision = _instruction(conn, 1, symbol="US.ALPHA", skip_reason="admission: FEE_BPS",
                                outcome="missed", executed=0)
        # Same symbol but no identity signal => must not link.
        _trade(conn, 401, symbol="US.ALPHA", decision_id="DA-OTHER", pnl_net=99.0,
               metadata={})

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)
    assignment = _by_id(result, "DA", "DA:1")
    assert assignment["decision_id"] == decision
    assert assignment["outcome_status"] == "rejected"
    assert assignment["actual_net_usd"] is None
    assert assignment["linked_trade_ids"] == []
    assert assignment["counterfactual_net_usd"] is None
    assert assignment["counterfactual_owner"] == "RFC-158"
    assert assignment["counterfactual_status"] == "RFC158_ARTIFACT_ABSENT"

    assert result["summary"]["DA"]["actual_net_sum_usd"] is None
    assert result["summary"]["DA"]["known_net_assignment_count"] == 0
    assert result["separation"]["counterfactual_net_usd"]["value"] is None


# ---------------------------------------------------------------------------
# 5. EXT_X1 separation and field pass-through
# ---------------------------------------------------------------------------


def test_ext_x1_is_separate_from_baseline_ext_and_other_arms(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        _trade(
            conn, 100, date_="2026-12-21", symbol="US.XONE", direction="LONG",
            decision_id="EXT-2026-12-21-US.XONE-premarket", pnl_net=12.5,
            mfe=1.2, mae=0.3, exit_time=_ts("2026-12-21", 11),
            metadata={
                "experiment_arm": "EXT_X1",
                "gate_mode": "research_momentum",
                "research_source": "research_beat",
                "stop_loss": 95.0,
            },
            owner="extended_hours_entry",
        )
        _trade(
            conn, 101, date_="2026-12-21", symbol="US.BASE", direction="LONG",
            decision_id="EXT-2026-12-21-US.BASE-premarket", pnl_net=99.0,
            metadata={"gate_mode": "research_momentum"},
            owner="extended_hours_entry",
        )
        _trade(
            conn, 102, date_="2026-12-21", symbol="US.OTHER", direction="SHORT",
            decision_id="EXT-2026-12-21-US.OTHER-premarket", pnl_net=50.0,
            metadata={"experiment_arm": "EXT_OTHER"},
            owner="extended_hours_entry",
        )
        _trade(
            conn, 103, date_="2026-12-21", symbol="US.REAL", direction="LONG",
            decision_id="EXT-2026-12-21-US.REAL-premarket", pnl_net=1000.0,
            metadata={"experiment_arm": "EXT_X1"}, trade_mode="real",
            owner="extended_hours_entry",
        )

    result = report.build_report(db, "2026-12-21", "2026-12-21", entry_confirm_artifact=None)

    assert result["scope"]["ext_x1_sim_trades"] == 1
    assert result["scope"]["ext_x1_non_sim_excluded"] == 1
    assert result["scope"]["ext_trades_without_experiment_arm"] == 1
    assert result["scope"]["other_experiment_arm_counts"] == {"EXT_OTHER": 1}
    assert [a["assignment_id"] for a in result["assignments"]["EXT_X1"]] == ["EXT_X1:100"]

    ext = result["assignments"]["EXT_X1"][0]
    assert ext["arm"] == "EXT_X1"
    assert ext["actual_net_usd"] == pytest.approx(12.5)
    assert ext["planned_risk_usd"] == pytest.approx(abs(100.0 - 95.0) * 10)
    assert ext["gate_mode"] == "research_momentum"
    assert ext["research_source"] == "research_beat"
    assert ext["experiment_arm"] == "EXT_X1"
    assert ext["direction"] == "LONG"
    assert ext["mfe_pct"] == pytest.approx(1.2)
    assert ext["mae_pct"] == pytest.approx(0.3)
    assert ext["outcome_status"] == "resolved"

    ext_summary = result["summary"]["EXT_X1"]
    assert ext_summary["assignment_count"] == 1
    assert ext_summary["actual_net_sum_usd"] == pytest.approx(12.5)
    assert ext_summary["arm_counts"] == {"EXT_X1": 1}
    assert result["summary_by_arm"]["EXT_X1"]["actual_net_sum_usd"] == pytest.approx(12.5)
    assert result["summary_by_arm"]["DA_BASELINE"]["assignment_count"] == 0
    # Baseline EXT and other arms must not leak into the X1 net sum.
    assert 99.0 not in [a["actual_net_usd"] for a in result["assignments"]["EXT_X1"]]
    assert 50.0 not in [a["actual_net_usd"] for a in result["assignments"]["EXT_X1"]]
    assert result["summary"]["EXT_X1"]["actual_net_sum_usd"] != 1111.5


# ---------------------------------------------------------------------------
# 6. cardinality rules and exemptions
# ---------------------------------------------------------------------------


def test_cardinality_warns_on_multi_day_degenerate_arm_and_reason(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        for index in range(12):
            day = "2026-12-21" if index < 6 else "2026-12-22"
            _instruction(conn, index + 1, date_=day, symbol=f"US.S{index}",
                         skip_reason="same_gate", outcome="missed", executed=0)

    result = report.build_report(db, "2026-12-21", "2026-12-22", entry_confirm_artifact=None)
    summary = result["summary"]["DA"]
    warnings = summary["field_cardinality_warnings"]
    fields = {w["field"] for w in warnings}
    assert fields == {"arm", "skip_reason"}
    assert summary["independent_et_days"] == 2
    for warning in warnings:
        assert warning["n"] >= 10
        assert warning["distinct"] < 2

    # Per-arm summaries are single-arm by construction: arm is exempt, reason is not.
    arm_fields = {w["field"] for w in result["summary_by_arm"]["DA_REJECTED_SHADOW"]["field_cardinality_warnings"]}
    assert arm_fields == {"skip_reason"}


def test_cardinality_exempts_single_day_and_single_arm_x1(tmp_path):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        # Single-day degenerate DA reasons: no warning.
        for index in range(12):
            _instruction(conn, index + 1, date_="2026-12-21", symbol=f"US.S{index}",
                         skip_reason="same_gate", outcome="missed", executed=0)
        # Single-arm EXT_X1 over two days: no arm warning.
        for index in range(10):
            day = "2026-12-21" if index < 5 else "2026-12-22"
            _trade(
                conn, 500 + index, date_=day, symbol=f"US.X{index}",
                decision_id=f"EXT-{day}-US.X{index}-premarket", pnl_net=1.0,
                metadata={"experiment_arm": "EXT_X1"},
                owner="extended_hours_entry",
            )

    result = report.build_report(db, "2026-12-21", "2026-12-22", entry_confirm_artifact=None)
    assert result["summary"]["DA"]["field_cardinality_warnings"] == []
    assert result["summary"]["EXT_X1"]["field_cardinality_warnings"] == []
    assert result["summary"]["EXT_X1"]["arm_counts"] == {"EXT_X1": 10}
    assert result["cardinality_warnings"] == []


# ---------------------------------------------------------------------------
# 7. read-only connection
# ---------------------------------------------------------------------------


def test_readonly_connection_rejects_writes(tmp_path):
    db = _db(tmp_path)
    conn = report.connect_readonly(db)
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO trade_records (id) VALUES (999)")
    finally:
        conn.close()

    source = inspect.getsource(report.connect_readonly)
    assert "mode=ro" in source
    assert "query_only=ON" in source


def test_module_load_does_not_import_global_app_db_layers():
    code = (
        "import scripts.sim_expansion_report, sys; "
        "print(','.join(sorted(m for m in sys.modules if m.startswith('app'))))"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "", f"unexpected app imports: {proc.stdout}"


# ---------------------------------------------------------------------------
# 8. output publication
# ---------------------------------------------------------------------------


def test_cli_refuses_overwrite_and_writes_new_pair(tmp_path, capsys):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        _instruction(conn, 1, symbol="US.ALPHA", skip_reason="gate", outcome="missed")

    json_path = tmp_path / "out.json"
    md_path = tmp_path / "out.md"
    json_path.write_text("OLD EVIDENCE", encoding="utf-8")

    args = [
        "--from", "2026-12-21", "--to", "2026-12-21",
        "--db", str(db),
        "--entry-confirm-artifact", str(tmp_path / "absent.json"),
        "--output-json", str(json_path),
        "--output-md", str(md_path),
    ]
    with pytest.raises(SystemExit):
        report.main(args)
    assert json_path.read_text(encoding="utf-8") == "OLD EVIDENCE"
    assert not md_path.exists()

    json_path.unlink()
    assert report.main(args) == 0
    assert json_path.exists() and md_path.exists()

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == report.SCHEMA_VERSION
    assert payload["record_only"] is True
    assert payload["production_behavior_changed"] is False
    assert payload["units"]["money"] == "USD"
    assert payload["units"]["return"] == "percent"
    assert payload["window"]["from"] == "2026-12-21"
    assert payload["scope"]["assignment_counts"]["DA"] == 1
    assert payload["assignments"]["DA"][0]["actual_net_usd"] is None
    assert payload["assignments"]["DA"][0]["counterfactual_net_usd"] is None

    markdown = md_path.read_text(encoding="utf-8")
    assert "SIM 扩展证据报告" in markdown
    assert "record_only" in markdown
    assert "RFC-158" in markdown
    captured = capsys.readouterr()
    assert "wrote" in captured.out


def test_daily_mode_archives_immutably_and_refreshes_latest(tmp_path, monkeypatch):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        _instruction(conn, 1, symbol="US.ALPHA", skip_reason="gate", outcome="missed")
    archive_dir = tmp_path / "archive"
    monkeypatch.setattr(report, "DAILY_ARCHIVE_DIR", archive_dir)
    latest_json = tmp_path / "latest.json"
    latest_md = tmp_path / "latest.md"
    latest_json.write_text("OLD DERIVED", encoding="utf-8")
    latest_md.write_text("OLD DERIVED", encoding="utf-8")
    args = [
        "--daily", "--from", "2026-12-21", "--to", "2026-12-21",
        "--db", str(db), "--entry-confirm-artifact", str(tmp_path / "absent.json"),
        "--output-json", str(latest_json), "--output-md", str(latest_md),
    ]
    assert report.main(args) == 0
    archive_json = archive_dir / "2026-12-21.json"
    archive_md = archive_dir / "2026-12-21.md"
    assert archive_json.exists() and archive_md.exists()
    archive_before = archive_json.read_text(encoding="utf-8")
    latest_before = latest_json.read_text(encoding="utf-8")
    assert latest_before != "OLD DERIVED"
    assert latest_md.read_text(encoding="utf-8") != "OLD DERIVED"
    assert report.main(args) == 0
    assert (archive_dir / "2026-12-21_v2.json").exists()
    assert (archive_dir / "2026-12-21_v2.md").exists()
    assert archive_json.read_text(encoding="utf-8") == archive_before
    assert report.main(args) == 0
    assert (archive_dir / "2026-12-21_v3.json").exists()


def test_daily_mode_rejects_latest_archive_alias_before_writing(tmp_path, monkeypatch):
    db = _db(tmp_path)
    with sqlite3.connect(db) as conn:
        _instruction(conn, 1, symbol="US.ALPHA", skip_reason="gate", outcome="missed")
    archive_dir = tmp_path / "archive"
    monkeypatch.setattr(report, "DAILY_ARCHIVE_DIR", archive_dir)
    archive_json = archive_dir / "2026-12-21.json"
    latest_md = tmp_path / "latest.md"
    latest_md.write_text("OLD DERIVED", encoding="utf-8")
    args = [
        "--daily", "--from", "2026-12-21", "--to", "2026-12-21",
        "--db", str(db), "--entry-confirm-artifact", str(tmp_path / "absent.json"),
        "--output-json", str(archive_json), "--output-md", str(latest_md),
    ]

    with pytest.raises(SystemExit, match="distinct paths"):
        report.main(args)

    assert not archive_json.exists()
    assert latest_md.read_text(encoding="utf-8") == "OLD DERIVED"
