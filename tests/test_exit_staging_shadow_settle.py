"""RFC-188 v2 结算器：身份、censoring、净额与预注册主桶契约。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from scripts import exit_staging_shadow_settle as settle

ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=ET)


def _db(tmp_path):
    path = tmp_path / "trades.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, source_type TEXT,
        quantity REAL, entry_price REAL, exit_price REAL, exit_reason TEXT,
        realized_pnl REAL, pnl_net REAL, fees_est REAL,
        entry_time TEXT, exit_time TEXT, mfe_pct REAL, mae_pct REAL)""")
    return path, conn


def _trade(conn, trade_id=1, symbol="US.A", direction="LONG", entry=100.0,
           exit_price=100.05, reason="SL_BREAKEVEN", mfe=0.5, mae=0.1,
           quantity=10, net=0.5, realized=None, fees=None,
           entry_time="2026-12-01T09:45:00-05:00",
           exit_time="2026-12-01T11:00:00-05:00"):
    values = (
        trade_id, symbol, direction, "PLAYBOOK_SIM", quantity, entry, exit_price,
        reason, realized, net, fees, entry_time, exit_time, mfe, mae)
    conn.execute(
        "INSERT INTO trade_records VALUES (" + ",".join(["?"] * len(values)) + ")",
        values)


def _row(trade_id=1, symbol="US.A", direction="LONG", entry=100.0,
         ts="2026-12-01T10:00:00-05:00", cur=100.4, peak=0.5,
         initial=95.0, staged=100.2, mae=0.1):
    return {"trade_id": trade_id, "decision_id": f"DA-{trade_id}",
            "symbol": symbol, "direction": direction, "entry": entry,
            "ts": ts, "cur": cur, "peak_pct": peak, "initial_sl": initial,
            "staged_sl": staged, "stage": "S1" if staged != initial else "S0",
            "mae_pct": mae}


def _write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _report_from_file(conn, path, rows, monkeypatch, n_target=1):
    _write(path, rows)
    positions, intake = settle.load_positions(path)
    monkeypatch.setattr(settle, "N_TARGET", n_target)
    return settle.build_report(conn, positions, intake, now=NOW)


def test_legacy_invalid_and_empty_symbol_rows_never_enter_adjudication(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    shadow = tmp_path / "shadow.jsonl"
    _write(shadow, [
        _row(trade_id=None), _row(trade_id=0), _row(trade_id="bad"),
        _row(trade_id=99, symbol=""), {"bad": "row"},
    ])
    positions, intake = settle.load_positions(shadow)
    report = settle.build_report(conn, positions, intake, now=NOW)
    assert positions == {}
    assert intake["rows_legacy_no_trade_id"] == 3
    assert intake["rows_invalid"] == 2
    assert report["summary"]["verdict"] == "INSTRUMENT_RESET"
    assert report["summary"]["n_closed"] == 0


def test_actual_crossing_uses_net_pair_and_pre_registered_target_bucket(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1, symbol="US.A", net=0.5)
    _trade(conn, trade_id=2, symbol="US.B", net=0.5)
    # 非主桶也必须进入全样本 MAE 护栏，但不能抬主桶 n。
    _trade(conn, trade_id=3, symbol="US.C", reason="SL_TRAIL_LOCK", mfe=1.5,
           exit_price=101.0, net=5.0)
    rows = [_row(trade_id=1), _row(trade_id=2, symbol="US.B"),
            _row(trade_id=3, symbol="US.C", cur=100.2, peak=1.2,
                 staged=100.4, mae=0.2)]
    report = _report_from_file(conn, tmp_path / "s.jsonl", rows, monkeypatch, n_target=2)
    assert report["primary"]["target_n"] == 2
    assert report["primary"]["paired_n"] == 2
    assert report["primary"]["actual_net_bps_mean"] == pytest.approx(5.0)
    assert report["primary"]["cf_net_bps_mean"] == pytest.approx(20.0)
    assert report["primary"]["delta_bps_mean"] == pytest.approx(15.0)
    assert report["primary"]["actual_net_usd"] == pytest.approx(1.0)
    assert report["primary"]["cf_net_usd"] == pytest.approx(4.0)
    assert report["summary"]["top1_share"] == pytest.approx(0.5)
    assert report["summary"]["verdict"] == "READY_TO_ADJUDICATE"
    assert report["summary"]["mechanical_result"] == "PASS"
    assert report["mae_guardrail"]["evaluable_n"] == 3


def test_censored_post_actual_path_is_not_fake_zero_delta(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1)
    # 新线更松，真实 BE 出场时价格仍高于该线：真实平仓后的结局未知。
    report = _report_from_file(
        conn, tmp_path / "s.jsonl",
        [_row(staged=99.0, cur=100.4)], monkeypatch, n_target=0)
    row = report["positions"][0]
    assert row["cf_status"] == "censored"
    assert row["delta_bps"] is None and row["delta_net_usd"] is None
    assert report["primary"]["target_n"] == 1
    assert report["primary"]["paired_n"] == 0
    assert report["summary"]["verdict"] == "INSTRUMENT_INCOMPLETE"
    assert report["summary"]["mechanical_result"] is None


def test_missing_mae_blocks_graduation_instead_of_assuming_zero(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1)
    row = _row(cur=100.1)  # 影子先于真实 BE 破线，MAE 必须来自影子而非真实全程值
    row["mae_pct"] = None
    report = _report_from_file(conn, tmp_path / "s.jsonl", [row], monkeypatch)
    assert report["mae_guardrail"]["evaluable_n"] == 0
    assert report["summary"]["instrument_complete"] is False
    assert report["summary"]["verdict"] == "INSTRUMENT_INCOMPLETE"


def test_multiday_trade_is_one_position_and_net_fallback_is_supported(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=7, net=None, realized=1.0, fees=0.5,
           exit_time="2026-12-02T11:00:00-05:00")
    rows = [_row(trade_id=7), _row(trade_id=7, ts="2026-12-02T10:00:00-05:00")]
    report = _report_from_file(conn, tmp_path / "s.jsonl", rows, monkeypatch)
    assert report["summary"]["n_positions"] == 1
    assert report["summary"]["n_closed"] == 1
    assert report["positions"][0]["actual_net_usd"] == pytest.approx(0.5)
    assert report["positions"][0]["cf_net_usd"] == pytest.approx(2.0)


def test_symbol_concentration_uses_net_usd_not_signed_bps_ratio(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1, symbol="US.A", net=0.5)
    _trade(conn, trade_id=2, symbol="US.B", net=0.5)
    rows = [_row(trade_id=1, staged=100.4),  # A: +35bps, +$3.5
            _row(trade_id=2, symbol="US.B", staged=100.1)]  # B: +5bps, +$0.5
    report = _report_from_file(conn, tmp_path / "s.jsonl", rows, monkeypatch, n_target=2)
    assert report["primary"]["delta_net_usd"] == pytest.approx(4.0)
    assert report["summary"]["top1_symbol"] == "US.A"
    assert report["summary"]["top1_share"] == pytest.approx(0.875)
    assert report["summary"]["mechanical_result"] == "KILLED"


def test_identity_conflict_and_source_mismatch_fail_closed(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1, symbol="US.A")
    conn.execute("UPDATE trade_records SET source_type='MANUAL' WHERE id=1")
    report = _report_from_file(conn, tmp_path / "s.jsonl", [_row()], monkeypatch, n_target=0)
    assert report["summary"]["identity_errors"] == {"unexpected_source_type": 1}
    assert report["summary"]["verdict"] == "INSTRUMENT_INCOMPLETE"

    conn.execute("UPDATE trade_records SET source_type='PLAYBOOK_SIM' WHERE id=1")
    conflict = [_row(), _row(symbol="US.OTHER")]
    report = _report_from_file(conn, tmp_path / "conflict.jsonl", conflict, monkeypatch)
    assert report["summary"]["identity_errors"] == {"intra_position_identity_conflict": 1}
    assert report["summary"]["n_closed"] == 0


def test_two_weeks_with_no_closed_target_is_not_ready(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1, exit_price=None, reason=None, mfe=None, net=None,
           exit_time=None)
    shadow = tmp_path / "s.jsonl"
    _write(shadow, [_row()])
    positions, intake = settle.load_positions(shadow)
    report = settle.build_report(conn, positions, intake, now=NOW + timedelta(days=14))
    assert report["summary"]["sample_gate"] is True
    assert report["summary"]["n_closed"] == 0
    assert report["summary"]["instrument_complete"] is False
    assert report["summary"]["verdict"] == "INSTRUMENT_INCOMPLETE"


def test_staged_lock_is_registered_on_the_same_primary_sample_axis():
    from app.playbook.shadow_registry import REGISTRY, ShadowStatus
    item = next(row for row in REGISTRY if row.id == "staged_lock")
    assert item.status == ShadowStatus.OBSERVING
    assert item.data_path == "data/shadow/exit_staging_shadow_settle.json"
    assert item.count_mode == "json_key:primary.paired_n"
    assert item.eval_script == "scripts/exit_staging_shadow_settle.py"
    assert item.config_key == "playbook.exit_staging_shadow.enabled"
    assert item.min_n == 120 and not item.eval_on_demand
    assert not item.stale_expected
    assert "censored" in item.graduation_criteria
