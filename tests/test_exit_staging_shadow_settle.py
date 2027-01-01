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


def test_legacy_archive_plus_hot_read_is_exactly_equivalent_to_single_file(tmp_path):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=7)
    shadow = tmp_path / "exit_staging_shadow.jsonl"
    legacy_rows = [
        _row(trade_id=None, ts="2026-11-07T10:00:00-05:00"),
        _row(trade_id=7, ts="2026-11-08T10:00:00-05:00"),
        {"bad": "legacy-row"},
    ]
    hot_rows = [
        _row(trade_id=7, ts="2026-12-01T10:00:00-05:00", cur=100.3),
        _row(trade_id=None, symbol="US.LEGACY", ts="2026-12-01T10:00:00-05:00"),
    ]
    _write(shadow, legacy_rows + hot_rows)
    original_lines = shadow.read_text(encoding="utf-8").splitlines(keepends=True)
    expected_positions, expected_intake = settle.load_positions(shadow)
    expected_report = settle.build_report(conn, expected_positions, expected_intake, now=NOW)

    archive = tmp_path / "archive"
    archive.mkdir()
    _write(archive / "exit_staging_shadow_legacy-202611.jsonl", legacy_rows)
    _write(shadow, hot_rows)

    # 行级：归档→热段的字节行序列与拆前完全一致（含坏行）。
    assert list(settle._iter_shadow_lines(shadow)) == original_lines
    actual_positions, actual_intake = settle.load_positions(shadow)
    # 解析级与结算级：跨段同仓、legacy 诊断、所有计数和最终报告逐键一致。
    assert actual_positions == expected_positions
    assert actual_intake == expected_intake
    assert settle.build_report(conn, actual_positions, actual_intake, now=NOW) == expected_report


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
    assert "primary.paired_n" in item.graduation_criteria


def test_sample_gate_counts_primary_bucket_not_all_closed(tmp_path, monkeypatch):
    """样本轴修复：130 closed 但主桶仅 10 ⇒ 不得 READY（注册轴 primary.paired_n）。"""
    path, conn = _db(tmp_path)
    rows = []
    for i in range(130):
        tid = 90001 + i
        if i < 10:
            _trade(conn, trade_id=tid, symbol=f"AX{i:03d}", net=10.0,
                   exit_price=100.1, reason="SL_BREAKEVEN", mfe=0.5)
            rows.append(_row(trade_id=tid, symbol=f"AX{i:03d}", cur=100.3,
                             peak=0.5, staged=100.4))
        else:
            _trade(conn, trade_id=tid, symbol=f"OT{i:03d}", net=100.0,
                   exit_price=101.0, reason="TP_TARGET", mfe=1.2)
            rows.append(_row(trade_id=tid, symbol=f"OT{i:03d}", cur=100.3,
                             peak=1.2, staged=100.4))
    report = _report_from_file(conn, tmp_path / "s.jsonl", rows, monkeypatch,
                               n_target=120)
    assert report["summary"]["n_closed"] == 130
    assert report["primary"]["paired_n"] == 10
    assert report["summary"]["sample_gate"] is False
    assert report["criteria_results"]["sample"] is False
    assert report["summary"]["verdict"] == "KEEP_SAMPLING"
    assert report["summary"]["mechanical_result"] is None
    assert report["primary"]["underpowered_n_lt_30"] is True
    # 全部同日 ⇒ 聚类数 k=1 ⇒ 描述统计 fail-close None，不编造。
    assert report["primary"]["delta_bps_day_clustered_ci80"] is None
    assert report["criteria"]["sample_axis"] == "primary.paired_n"


def test_day_clustered_delta_stats_known_value():
    rows = [{"day": "2026-12-01", "delta_bps": 10.0},
            {"day": "2026-12-01", "delta_bps": 20.0},
            {"day": "2026-12-02", "delta_bps": 30.0}]
    stats = settle._day_clustered_delta_stats(rows)
    # mean=20；score_day1=-10、score_day2=+10；var=(2/1)*(100+100)/9=400/9。
    se = 20.0 / 3.0
    assert stats["n_days"] == 2
    assert stats["se"] == pytest.approx(se)
    assert stats["t"] == pytest.approx(3.0)
    assert stats["ci80"][0] == pytest.approx(20.0 - 1.2816 * se)
    assert stats["ci80"][1] == pytest.approx(20.0 + 1.2816 * se)
    assert stats["mde80"] == pytest.approx(2.8016 * se)


def test_day_clustered_delta_stats_fail_closed():
    one_day = [{"day": "2026-12-01", "delta_bps": 10.0},
               {"day": "2026-12-01", "delta_bps": 20.0}]
    assert settle._day_clustered_delta_stats(one_day) is None      # k=1
    assert settle._day_clustered_delta_stats(one_day[:1]) is None  # n=1
    assert settle._day_clustered_delta_stats([]) is None
    assert settle._day_clustered_delta_stats(
        [{"delta_bps": 10.0}, {"day": "2026-12-02", "delta_bps": 20.0}]) is None
    assert settle._day_clustered_delta_stats(
        [{"day": "2026-12-01", "delta_bps": None},
         {"day": "2026-12-02", "delta_bps": 20.0}]) is None
    assert settle._day_clustered_delta_stats(
        [{"day": "2026-12-01", "delta_bps": 10.0},
         {"day": "2026-12-02", "delta_bps": 10.0}]) is None        # se=0


def test_primary_summary_reports_day_clustered_stats_across_days(tmp_path, monkeypatch):
    path, conn = _db(tmp_path)
    _trade(conn, trade_id=1, symbol="US.A", net=0.5,
           entry_time="2026-11-30T09:45:00-05:00",
           exit_time="2026-11-30T11:00:00-05:00")
    _trade(conn, trade_id=2, symbol="US.B", net=0.5)
    rows = [_row(trade_id=1, ts="2026-11-30T10:00:00-05:00", staged=100.4),
            _row(trade_id=2, symbol="US.B", staged=100.1)]
    report = _report_from_file(conn, tmp_path / "s.jsonl", rows, monkeypatch,
                               n_target=2)
    primary = report["primary"]
    # Δ=35/5，跨 2 日：mean=20、score=±15、var=(2/1)*450/4=225 ⇒ se=15。
    assert primary["delta_bps_day_clustered_n_days"] == 2
    assert primary["delta_bps_day_clustered_se"] == pytest.approx(15.0)
    assert primary["delta_bps_day_clustered_t"] == pytest.approx(20.0 / 15.0, abs=1e-3)
    assert primary["delta_bps_day_clustered_ci80"] is not None
    assert primary["delta_bps_day_clustered_mde80"] == pytest.approx(2.8016 * 15.0, abs=1e-2)
    assert primary["underpowered_n_lt_30"] is True
    assert report["summary"]["verdict"] == "READY_TO_ADJUDICATE"
