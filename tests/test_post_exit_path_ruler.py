"""Post-exit 路径尺：次日路径与隔夜出场时点边界回归。"""
from datetime import datetime

from scripts import deb20261211_post_exit_path_ruler as m


def _row():
    return {
        "date": "2026-12-01", "symbol": "US.TEST", "dir": "LONG",
        "reason": "SL_TRAIL_LOCK", "entry": 100.0, "exit": 100.0,
        "sl": 95.0, "qty": 1.0, "fee": 0.0, "overnight": True,
        "entry_dt": datetime.fromisoformat("2026-12-01 10:00:00"),
        "exit_dt": datetime.fromisoformat("2026-12-02 10:00:00"),
    }


def _bar(ts, o=100.0, h=101.0, low=99.0, c=100.0):
    return (ts, o, h, low, c)


def test_l2_includes_next_trading_day():
    day1 = [_bar("2026-12-02 10:01:00", h=100.5)]
    day2 = [_bar("2026-12-03 09:30:00", h=106.0)]
    out = m._scan_exit_day(_row(), day1, "2026-12-02", next_bars=day2)
    assert out["path_days"] == 2 and out["bars_after"] == 2
    assert out["order"] == "R1_FIRST" and out["post_fav_pct"] == 6.0


def test_future_days_unions_full_history_and_per_day_files(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "BARS_DAY", tmp_path)
    monkeypatch.setattr(m, "full_days", lambda sym: {"2026-12-04": []})
    (tmp_path / "US_TEST_2026-12-03.json").write_text("[]")
    (tmp_path / "US_TEST_2026-12-01.json").write_text("[]")
    assert m.future_session_days("US.TEST", "2026-12-02") == ["2026-12-03", "2026-12-04"]


def test_extension_magnitudes_clamp_to_zero():
    r = _row()
    day1 = [_bar("2026-12-02 10:01:00", h=99.0, low=98.0)]
    day2 = [_bar("2026-12-03 09:30:00", h=98.5, low=97.0)]
    out = m._scan_exit_day(r, day1, "2026-12-02", next_bars=day2)
    assert out["post_fav_pct"] == 0.0 and out["post_adv_pct"] == 3.0


def test_l2_skips_half_day_for_next_complete_session():
    sessions = [
        ("2026-11-25", [_bar("2026-11-25 16:00:00")]),
        ("2026-11-27", [_bar("2026-11-27 13:00:00")]),
        ("2026-11-30", [_bar("2026-11-30 16:00:00")]),
    ]
    path = m._sessions_through_first_complete(sessions)
    assert path == sessions  # 半日市保留在连续路径中，不能跳过
    r = _row()
    r["exit_dt"] = datetime.fromisoformat("2026-11-25 12:00:00")
    out = m._scan_exit_day(r, sessions[0][1], "2026-11-25",
                           next_bars=[b for _, bars in path[1:] for b in bars])
    assert out["path_days"] == 3 and out["bars_after"] == 3


def test_overnight_c2_excludes_bars_before_actual_exit():
    r = _row()
    sessions = [
        ("2026-12-02", [
            _bar("2026-12-02 09:30:00", low=94.0),  # 出场前触及 SL，不得使用
            _bar("2026-12-02 10:01:00", low=99.0),
        ]),
        ("2026-12-03", [_bar("2026-12-03 09:30:00")]),
        ("2026-12-04", [_bar("2026-12-04 09:30:00")]),
    ]
    out = m._cf_c2(r, sessions)
    assert out["why"] == "TIMEOUT" and out["sessions"] == 3
