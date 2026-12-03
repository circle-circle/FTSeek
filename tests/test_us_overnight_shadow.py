import json
import sqlite3
from datetime import date, datetime

from scripts import us_overnight_shadow as collector
from scripts import us_overnight_shadow_eval as evaluator


def test_window_skips_weekend_and_holiday_without_futu():
    holidays = {date(2026, 11, 26)}
    assert collector.in_window(datetime(2026, 11, 15, 20, 0), "20:00", holidays) is True
    assert collector.in_window(datetime(2026, 11, 13, 20, 0), "20:00", holidays) is False
    assert collector.in_window(datetime(2026, 11, 14, 2, 0), "20:00", holidays) is False
    assert collector.in_window(datetime(2026, 11, 16, 2, 0), "20:00", holidays) is True
    assert collector.in_window(datetime(2026, 11, 25, 20, 0), "20:00", holidays) is False
    assert collector.in_window(datetime(2026, 11, 26, 2, 0), "20:00", holidays) is False


def test_cross_midnight_uses_one_session_date():
    assert collector._session_date(datetime(2026, 11, 25, 21, 0), "20:00") == date(2026, 11, 25)
    assert collector._session_date(datetime(2026, 11, 26, 2, 0), "20:00") == date(2026, 11, 25)


def test_evaluator_dedupes_latest_and_counts_bad_rows(tmp_path):
    path = tmp_path / "2026-11-25.jsonl"
    rows = [
        {"symbol": "US.SPY", "ts": "2026-11-25T21:00:00-05:00", "overnight_price": 100},
        {"symbol": "US.SPY", "ts": "2026-11-25T22:00:00-05:00", "overnight_price": 101},
        {"symbol": "US.QQQ", "ts": "2026-11-25T21:30:00-05:00", "overnight_price": 200},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\nnot-json\n", encoding="utf-8")
    result = evaluator.evaluate_file(path)
    assert result["status"] == "OK" and result["exit_code"] == 0
    assert result["n_rows"] == 3 and result["n_symbols"] == 2 and result["bad_rows"] == 1
    spy = next(row for row in result["latest_by_symbol"] if row["symbol"] == "US.SPY")
    assert spy["overnight_price"] == 101


def test_evaluator_missing_file_is_nonzero(tmp_path, capsys):
    code = evaluator.main(["--dir", str(tmp_path), "--date", "2026-11-25", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert code == 1 and result["status"] == "NO_DATA"


def test_overnight_shadow_is_registered_as_permanent_measure():
    from app.playbook.shadow_registry import REGISTRY
    item = next(row for row in REGISTRY if row.id == "us_overnight_shadow")
    assert item.data_path == "data/shadow/us_overnight"
    assert item.eval_script == "scripts/us_overnight_shadow_eval.py"
    assert item.eval_on_demand is True
    assert "PERMANENT_MEASURE" in item.no_adjudication_reason


def test_exchange_overnight_auto_switch_and_maintenance_window():
    assert collector.default_window_start(datetime(2026, 12, 5, 20, 0)) == "20:00"
    assert collector.default_window_start(datetime(2026, 12, 6, 20, 30)) == "21:00"
    assert collector.default_window_start(datetime(2026, 12, 6, 21, 0)) == "21:00"
    # 午夜后仍属于 12/6 启动的新制度会话。
    assert collector.default_window_start(datetime(2026, 12, 7, 0, 30)) == "21:00"
    assert not collector.in_window(datetime(2026, 12, 6, 20, 30), "21:00", set())
    assert collector.in_window(datetime(2026, 12, 6, 21, 0), "21:00", set())
    assert collector.in_window(datetime(2026, 12, 7, 0, 30), "21:00", set())
    assert not collector.in_window(datetime(2026, 12, 7, 4, 0), "21:00", set())


def test_official_trade_date_uses_next_trading_day_for_evening_session():
    assert collector.official_trade_date(
        datetime(2026, 12, 6, 21, 0), "21:00", set()) == date(2026, 12, 7)
    assert collector.official_trade_date(
        datetime(2026, 12, 7, 2, 0), "21:00", set()) == date(2026, 12, 7)
    # 周五夜盘不属于周六交易日；交易所周末不开新会话。
    assert collector.official_trade_date(
        datetime(2026, 12, 11, 21, 0), "21:00", set()) is None
    assert collector.market_structure_for(datetime(2026, 12, 6, 21, 0)) == "exchange_overnight"
    assert collector.market_structure_for(datetime(2026, 12, 5, 20, 0)) == "ats_overnight"


def test_actual_open_positions_are_added_read_only(tmp_path):
    path = tmp_path / "trades.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE trade_records (symbol TEXT, source_type TEXT, exit_time TEXT)")
    conn.executemany("INSERT INTO trade_records VALUES (?,?,?)", [
        ("US.BABA", "PLAYBOOK_SIM", None),
        ("US.AMZN", "PLAYBOOK_LIVE", ""),
        ("US.BABA", "PLAYBOOK_SIM", None),
        ("US.CLOSED", "PLAYBOOK_SIM", "2026-12-02T16:00:00-05:00"),
        ("US.MANUAL", "MANUAL", None),
        ("HK.00700", "PLAYBOOK_SIM", None),
    ])
    conn.commit()
    conn.close()
    assert collector.load_open_us_symbols([path, path]) == ["US.AMZN", "US.BABA"]
