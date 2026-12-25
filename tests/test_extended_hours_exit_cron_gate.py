"""ET 窗口闸: 交易日 04:00-20:05 每分钟, 其余/周末/假日 5 分钟.

2026-10-18 建; 2026-12-26 补假日节拍 (2026-12-25 圣诞周五原按工作日节拍每分钟空跑).
"""
import os
import subprocess
import tempfile
from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / "scripts" / "extended_hours_exit_cron_gate.sh"


def _run(now, dow, date="2026-12-22"):
    # 2026-12-22 = 周二交易日; 2026-12-25 = 周五圣诞假日; 2026-11-27 = 周五半日市 (交易日)
    daytype_file = os.path.join(tempfile.gettempdir(), f"ext_gate_daytype_{date}")
    try:
        os.remove(daytype_file)
    except OSError:
        pass
    env = {
        **os.environ,
        "FTSEEK_ET_NOW_OVERRIDE": now,
        "FTSEEK_ET_DOW_OVERRIDE": str(dow),
        "FTSEEK_ET_DATE_OVERRIDE": date,
        "FTSEEK_GATE_DAYTYPE_FILE": daytype_file,
        "FTSEEK_GATE_DRYRUN": "1",
    }
    proc = subprocess.run(["bash", str(GATE)], env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_weekday_intraday_runs_every_minute():
    assert _run("1000", 1) == "RUN"
    assert _run("2005", 5) == "RUN"


def test_weekday_edge_minutes_are_gated_outside_window():
    assert _run("0400", 1) == "RUN"
    assert _run("2006", 1) == "SKIP"
    assert _run("2105", 1) == "RUN"
    assert _run("2101", 1) == "SKIP"


def test_weekend_is_five_minute_cadence():
    assert _run("1001", 6) == "SKIP"
    assert _run("1005", 6) == "RUN"


def test_holiday_is_five_minute_cadence_not_weekday_minute():
    # 2026-12-25 圣诞 (周五): 原实现按工作日每分钟跑 (1001/1002 都 RUN) — 现应 5 分钟节拍
    assert _run("1001", 5, date="2026-12-25") == "SKIP"
    assert _run("1002", 5, date="2026-12-25") == "SKIP"
    assert _run("1000", 5, date="2026-12-25") == "RUN"
    assert _run("1005", 5, date="2026-12-25") == "RUN"
    assert _run("2105", 5, date="2026-12-25") == "RUN"


def test_half_day_trading_friday_keeps_weekday_minute_cadence():
    # 2026-11-27 感恩节次日 (周五, 13:00 收) 是交易日 → 不得被假日短路误伤
    assert _run("1001", 5, date="2026-11-27") == "RUN"
    assert _run("2004", 5, date="2026-11-27") == "RUN"
