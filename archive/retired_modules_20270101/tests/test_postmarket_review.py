"""Archived from tests/test_review_exit_day_date_fn.py; not collected by active pytest."""
import importlib.util
import sqlite3
from pathlib import Path

from app.utils.timezone import get_trade_date

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_TODAY = get_trade_date()
_LATE = f"{_TODAY}T21:30:00-04:00"


def test_postmarket_actual_return_found_for_late_exit(tmp_path, monkeypatch):
    """盘后催化剂评审: 晚出场 (20:00 ET 后) 的实际收益必须取到, 不能静默跳过。"""
    spec = importlib.util.spec_from_file_location(
        "postmarket_review_probe",
        PROJECT_ROOT / "app" / "catalyst" / "postmarket_review.py",
    )
    pmr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pmr)

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "ftseek_us.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, symbol TEXT, "
        "trade_date TEXT, exit_time TEXT, exit_price REAL, pnl_pct REAL)"
    )
    conn.execute(
        "INSERT INTO trade_records (symbol, trade_date, exit_time, exit_price, pnl_pct) "
        "VALUES ('US.BABA', ?, ?, 100.0, 0.037)", (_TODAY, _LATE))
    conn.commit()
    conn.close()
    monkeypatch.setattr(pmr, "PROJECT_ROOT", tmp_path)
    assert pmr._get_actual_returns([{"symbol": "US.BABA"}]) == {"US.BABA": 0.037}
