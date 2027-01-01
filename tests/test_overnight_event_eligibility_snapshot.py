"""RFC-240 EOD 快照字段、单位、复现边界与只写影子产物契约。"""
import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import scripts.overnight_event_eligibility_snapshot as mod

ET = ZoneInfo("America/New_York")
AS_OF = datetime(2026, 12, 31, 15, 45, tzinfo=ET)


def _position(**overrides):
    row = {
        "id": 1, "symbol": "US.A", "direction": "LONG", "quantity": 10,
        "entry_price": 100.0, "entry_time": "2026-12-31T10:00:00-05:00",
        "decision_id": "DA-1", "metadata_json": json.dumps({
            "cohort": "B", "playbook_instruction_id": 77, "stop_loss": 95.0,
        }),
    }
    row.update(overrides)
    return row


def _quote(**overrides):
    row = {"last_price": 102.0, "bid_price": 101.9, "ask_price": 102.1,
           "update_time": "2026-12-31 15:44:45"}
    row.update(overrides)
    return row


def _eod(position, quote=None, **kwargs):
    return mod.evaluate_eod(
        position, _quote() if quote is None else quote, AS_OF,
        {"gap_q99": 0.02, "gap_q95": 0.01, "gap_n_obs": 60, "gap_source": "fixture"},
        config={"breakeven_fee_aware_enabled": True},
        is_reentry=lambda symbol, day: False,
        decision_fn=kwargs.pop("decision_fn", lambda *a, **k: (False, None)),
        master_switch_fn=kwargs.pop("master_switch_fn", lambda: True),
        **kwargs,
    )


def test_snapshot_fields_units_offsets_and_authoritative_eod_result():
    eod = _eod(_position())
    assert eod["decision_reproducible"] is True
    assert eod["would_hold_overnight"] is True  # cohort B + gross profit
    assert eod["unrealized_gross_pct"] == 2.0
    assert eod["unrealized_gross_usd"] == 20.0
    assert eod["unrealized_net_pct"] < 2.0
    assert eod["decision_inputs"]["instruction_id"] == 77
    assert eod["decision_inputs"]["gap_q99_pct"] == 2.0
    row = mod.build_snapshot(_position(), {"verdict": "NO_CHANGE"}, eod, AS_OF)
    assert row["snapshot_ts_utc"] == "2026-12-31T20:45:00+00:00"
    assert row["snapshot_ts_et"] == "2026-12-31T15:45:00-05:00"
    assert row["decision_ts_et"] == "2026-12-31T15:52:00-05:00"
    assert row["entry_price_usd"] == 100.0
    assert row["current_price_usd"] == 102.0
    assert row["quote_age_seconds"] == 15.0
    assert row["units"]["current_price_usd"] == "USD/share"
    assert row["units"]["quote_age_seconds"] == "seconds"
    assert row["production_write"] is False and row["auto_action"] is False


def test_master_switch_does_not_rewrite_authoritative_loser_exemption():
    # 与 exit_engine 分支一致：总开关门控 cohort-B 盈利跳过，豁免器结果不被脚本改写。
    eod = _eod(_position(metadata_json=json.dumps({"cohort": "A"})),
               decision_fn=lambda *a, **k: (True, "w_week"),
               master_switch_fn=lambda: False)
    assert eod["decision_reproducible"] is True
    assert eod["would_hold_overnight"] is True
    assert eod["eod_track"] == "w_week"


def test_patient_state_and_stale_quote_are_honestly_not_reproducible():
    patient = _position(metadata_json=json.dumps({"patient_exit": {"armed_day": "2026-12-31"}}))
    out = _eod(patient)
    assert out["decision_reproducible"] is False
    assert out["would_hold_overnight"] == "UNKNOWN"
    assert out["decision_reason"] == "patient_exit_runtime_state_requires_sequential_evaluation"
    stale = _eod(_position(), quote=_quote(update_time="2026-12-31 15:40:00"))
    assert stale["decision_reproducible"] is False
    assert stale["decision_reason"] == "quote_age_unknown_future_or_above_30s"


def _db(path: Path, with_position=False):
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, quantity REAL,
            entry_price REAL, entry_time TEXT, decision_id TEXT, exit_time TEXT,
            exit_price REAL, realized_pnl REAL, pnl_net REAL, fees_est REAL,
            metadata_json TEXT, source_type TEXT, futu_order_id TEXT,
            trade_date TEXT, trade_mode TEXT, exit_reason TEXT
        )
    """)
    if with_position:
        p = _position()
        conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            p["id"], p["symbol"], p["direction"], p["quantity"], p["entry_price"],
            p["entry_time"], p["decision_id"], None, 0, None, None, None,
            p["metadata_json"], "PLAYBOOK_SIM", "", "2026-12-31", "SIM", None,
        ))
    conn.commit()
    conn.close()


def _args(tmp_path, dry=False):
    return argparse.Namespace(
        as_of=AS_OF.isoformat(), output_dir=str(tmp_path / "out"),
        trade_db=str(tmp_path / "trade.db"), event_db=str(tmp_path / "missing-event.db"),
        news_db=str(tmp_path / "missing-news.db"), kline=str(tmp_path / "missing-kline.json"),
        dry_run=dry,
    )


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_empty_open_positions_write_no_rows_and_do_not_fetch_quotes(tmp_path, monkeypatch):
    _db(tmp_path / "trade.db")
    monkeypatch.setattr(mod, "in_capture_window", lambda now: True)
    monkeypatch.setattr(mod, "fetch_quotes", lambda symbols: (_ for _ in ()).throw(AssertionError("quote called")))
    args = _args(tmp_path)
    assert mod.collect(args, quote_fetcher=lambda symbols: (_ for _ in ()).throw(AssertionError("quote called"))) == 0
    assert not (tmp_path / "out" / "snapshots.jsonl").exists()


def test_collect_leaves_trade_db_byte_identical_and_dry_run_has_no_file_writes(tmp_path, monkeypatch):
    _db(tmp_path / "trade.db", with_position=True)
    before = _digest(tmp_path / "trade.db")
    monkeypatch.setattr(mod, "in_capture_window", lambda now: True)
    args = _args(tmp_path, dry=True)
    assert mod.collect(args, quote_fetcher=lambda symbols: {"US.A": _quote()}) == 0
    assert _digest(tmp_path / "trade.db") == before
    assert not (tmp_path / "out").exists()
    args.dry_run = False
    assert mod.collect(args, quote_fetcher=lambda symbols: {"US.A": _quote()}) == 0
    assert _digest(tmp_path / "trade.db") == before
    rows = [json.loads(line) for line in (tmp_path / "out" / "snapshots.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["event_verdict"] == "UNKNOWN"  # 缺事件库不得伪造 NO_CHANGE
    assert rows[0]["production_write"] is False
