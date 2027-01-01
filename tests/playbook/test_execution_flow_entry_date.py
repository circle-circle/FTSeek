"""入场 ET 日界修正契约 (2027-01-02)。

历史 entry_time 混存 naive / +08:00 / -04:00 / -05:00；用 substr 截日期会把
其他时区的墙钟算进当日开仓额度。无法解析的行保守计入当日（fail-safe）。
"""
from app.playbook.pipeline_parts.execution_flow import _day_shift, _entry_date_et

TODAY = "2026-12-31"


def test_offset_aware_et_day():
    assert _entry_date_et("2026-12-31T09:45:00-05:00", TODAY) == TODAY
    assert _entry_date_et("2026-12-31T09:45:00-04:00", TODAY) == TODAY
    # 北京时间次日凌晨对应美东当日
    assert _entry_date_et("2027-01-01T05:30:00+08:00", TODAY) == TODAY


def test_naive_uses_repo_cst_convention():
    assert _entry_date_et("2027-01-01T05:30:00", TODAY) == TODAY
    assert _entry_date_et("2026-12-31T09:45:00", TODAY) == "2026-12-30"


def test_unparseable_counts_toward_today_conservatively():
    assert _entry_date_et("not-a-time", TODAY) == TODAY
    assert _entry_date_et(None, TODAY) == TODAY
    assert _entry_date_et("", TODAY) == TODAY


def test_day_shift():
    assert _day_shift(TODAY, -4) == "2026-12-27"
    assert _day_shift("2027-01-01", -1) == TODAY
