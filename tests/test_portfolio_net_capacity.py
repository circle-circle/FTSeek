"""DEB-20261209：组合实现账、容量缺口与缺费不填零契约。"""
import json
import sqlite3

import pytest

from scripts.deb20261209_portfolio_net_capacity import (
    audit_capacity,
    audit_identity,
    exit_ledger_coverage,
    load_trades,
    summarize,
    trading_days,
)


def _row(row_id=1, *, arm="DA", day="2026-11-02", net=120.0,
         gross=124.0, fee=4.0, direction="LONG", symbol="US.A"):
    entry = 100.0
    exit_price = 112.4 if direction == "LONG" else 87.6
    return {
        "id": row_id, "decision_id": f"{arm}-20261102-US.A-x", "arm": arm,
        "symbol": symbol, "direction": direction, "quantity": 10,
        "entry_price": entry, "exit_price": exit_price,
        "futu_order_id": f"entry-{row_id}", "close_futu_order_id": f"exit-{row_id}",
        "entry_time": f"{day}T09:40:00-05:00", "exit_time": f"{day}T15:00:00-05:00",
        "exit_day": day, "entry_dt_et": None, "notional_usd": 1000.0,
        "gross_usd": gross, "fees_usd": fee, "net_usd": net,
        "stored_net_usd": net,
    }


def test_november_local_calendar_has_20_days_without_market_connection():
    days = trading_days("2026-11-01", "2026-11-30")
    assert len(days) == 20
    assert "2026-11-26" not in days  # Thanksgiving
    assert days[0] == "2026-11-02" and days[-1] == "2026-11-30"


def test_daily_stats_include_zero_days_and_report_tail_and_concentration():
    rows = [_row(1, net=120.0), _row(2, arm="EXT", net=-40.0, gross=-36.0)]
    days = ["2026-11-02", "2026-11-03"]
    actual = summarize(rows, days)
    da = summarize([rows[0]], days)
    oracle = summarize([row for row in rows if row["net_usd"] > 0], days)
    assert actual["daily_mean_net_usd"] == 40.0  # (120-40+0)/2
    assert actual["daily_net_usd"]["2026-11-03"] == 0.0
    assert actual["worst_day"] == {"date": "2026-11-03", "net_usd": 0.0}
    assert da["daily_mean_net_usd"] == 60.0
    assert oracle["days_net_ge_100"] == 1
    assert oracle["closed_day_max_drawdown_usd"] == 0.0
    assert actual["ex_best_day_daily_mean_net_usd"] == 0.0


def test_identity_audit_rebuilds_short_and_long_and_fails_on_duplicate_ids():
    long = _row(1, net=120.0, gross=124.0, fee=4.0, direction="LONG")
    short = _row(2, net=120.0, gross=124.0, fee=4.0, direction="SHORT")
    audit = audit_identity([long, short])
    assert audit["passed"] is True
    assert audit["max_gross_rebuild_error_usd"] == pytest.approx(0.0)
    duplicate = dict(short, close_futu_order_id=long["close_futu_order_id"])
    assert audit_identity([long, duplicate])["status"] == "FIDELITY_FAIL"
    bad_gross = dict(short, gross_usd=999.0)
    assert audit_identity([long, bad_gross])["passed"] is False


def test_load_trades_never_treats_missing_fee_as_zero(tmp_path):
    path = tmp_path / "trades.db"
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE trade_records (
        id INTEGER, source_type TEXT, trade_date TEXT, symbol TEXT, direction TEXT,
        entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
        quantity REAL, realized_pnl REAL, pnl_net REAL, fees_est REAL,
        data_quality TEXT, metadata_json TEXT, decision_id TEXT,
        futu_order_id TEXT, close_futu_order_id TEXT)""")
    base = (1, "PLAYBOOK_SIM", "2026-11-02", "US.A", "LONG",
            "2026-11-02T09:40:00-05:00", "2026-11-02T15:00:00-05:00",
            100.0, 101.0, 10, 10.0)
    con.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                base + (None, None, "clean", "{}", "DA-x", "e1", "x1"))
    con.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (2,) + base[1:] + (6.0, 4.0, "clean", "{}", "DA-y", "e2", "x2"))
    con.commit()
    con.close()
    rows, excluded = load_trades(path)
    assert len(rows) == 1
    assert rows[0]["net_usd"] == 6.0
    assert excluded == {"net_unknown": 1}


def test_capacity_events_deduplicate_but_never_fill_counterfactual_pnl(tmp_path):
    path = tmp_path / "audit.jsonl"
    event = {
        "ts": "2026-11-09T10:41:14-05:00", "date": "2026-11-09",
        "decision_id": "DA-20261109-US.AMZN-x", "symbol": "US.AMZN",
        "direction": "BUY", "action": "skipped_max_positions", "notional": 3700.0,
    }
    path.write_text(json.dumps(event) + "\n" + json.dumps(event) + "\n")
    ext = _row(3, arm="EXT", day="2026-11-09")
    from scripts.deb20261209_portfolio_net_capacity import parse_et
    ext["entry_dt_et"] = parse_et("2026-11-09T08:00:00-05:00")
    report = audit_capacity(path, [ext])
    assert report["unique_da_capacity_rejected_n"] == 1
    assert report["ext_crowdout_possible_n"] == 1
    candidate = report["candidates"][0]
    assert candidate["event_n"] == 2
    assert candidate["counterfactual_net_usd"] is None
    assert report["crowdout_adjusted_net_usd"] is None


def test_capacity_prefilter_has_no_false_negative_on_unicode_escaped_action(tmp_path):
    event = {
        "ts": "2026-11-09T10:41:14-05:00", "date": "2026-11-09",
        "decision_id": "DA-20261109-US.AMZN-x", "symbol": "US.AMZN",
        "direction": "BUY", "action": "skipped_max_positions", "notional": 3700.0,
    }
    escaped = json.dumps(event).replace(
        '"skipped_max_positions"', '"\\u0073kipped_max_positions"')
    assert "skipped_max_positions" not in escaped
    path = tmp_path / "audit.jsonl"
    path.write_text(escaped + "\n" + '{"action": "skipped_max_positions", "date": "2026-11-09", broken\n')
    report = audit_capacity(path, [])
    assert report["unique_da_capacity_rejected_n"] == 1
    assert report["malformed_jsonl_n"] == 1


def test_exit_ledger_without_matching_legs_is_not_claimed_as_verified(tmp_path):
    path = tmp_path / "exit.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE exit_legs (order_id TEXT)")
    con.execute("INSERT INTO exit_legs VALUES ('unrelated')")
    con.commit()
    con.close()
    report = exit_ledger_coverage(path, [_row(1)])
    assert report["status"] == "NO_LEG_COVERAGE_SINGLE_ORDER_FALLBACK"
    assert report["coverage_pct"] == 0.0
    assert report["exit_leg_rows_n"] == 1
