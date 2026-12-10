"""T1 交易日历年界收口 (2026-12-11, DEB-20261210-netcap-speedup §5.4, 用户授权).

shadow_tracker.is_trading_day 原只查 US_MARKET_HOLIDAYS_2026 → 2027-01-01 (周五,
元旦休市) 误判交易日。修后委托 SSOT holiday_calendar (热缓存只读, 不发网络),
覆盖 2026-2028, 年界外 fail-closed 抛错。本测试钉死:
  ① 2026 全年逐日与旧逻辑 (周末+2026表) 全等 (冷缓存降级层);
  ② 2027/2028 关键假日/勘误日正确;
  ③ 2029+ ValueError (不得猜测);
  ④ US_MARKET_HOLIDAYS_2026 常量保留 (pilot_policy/netcap AST 既定入口)。
"""
from datetime import date, timedelta

import pytest

from app.playbook.shadow_tracker import US_MARKET_HOLIDAYS_2026, is_trading_day
from app.utils.holiday_calendar import get_holiday_calendar


@pytest.fixture(autouse=True)
def _cold_calendar_cache():
    cal = get_holiday_calendar()
    with cal._lock:
        saved_days = dict(cal._trading_days_cache)
        saved_ranges = dict(cal._cache_ranges)
        cal._trading_days_cache.clear()
        cal._cache_ranges.clear()
    yield
    with cal._lock:
        cal._trading_days_cache.update(saved_days)
        cal._cache_ranges.update(saved_ranges)


def test_2026_full_year_equivalent_to_legacy_logic():
    d = date(2026, 1, 1)
    while d <= date(2026, 12, 31):
        legacy = d.weekday() < 5 and d.isoformat() not in US_MARKET_HOLIDAYS_2026
        assert is_trading_day(d) is legacy, d.isoformat()
        d += timedelta(days=1)


def test_2027_new_year_is_not_trading_day():
    assert is_trading_day(date(2027, 1, 1)) is False  # 周五元旦, 旧实现误判 True
    assert is_trading_day(date(2027, 1, 4)) is True   # 周一正常开市


def test_2027_2028_key_holidays_and_corrected_dates():
    assert is_trading_day(date(2027, 11, 25)) is False  # 感恩节
    assert is_trading_day(date(2027, 12, 24)) is False  # 圣诞观察日(周五整休)
    assert is_trading_day(date(2027, 12, 27)) is True   # 勘误日: 周一正常开市
    assert is_trading_day(date(2027, 3, 26)) is False   # 耶稣受难日(勘误后)
    assert is_trading_day(date(2028, 1, 17)) is False   # MLK
    assert is_trading_day(date(2028, 12, 25)) is False  # 圣诞
    assert is_trading_day(date(2028, 1, 3)) is True     # 元旦2028周六不观察


def test_out_of_coverage_fail_closed():
    with pytest.raises(ValueError, match="续编"):
        is_trading_day(date(2029, 1, 2))
    with pytest.raises(ValueError, match="续编"):
        is_trading_day(date(2025, 12, 31))


def test_2026_constant_preserved_for_local_consumers():
    assert len(US_MARKET_HOLIDAYS_2026) == 10
    assert "2026-11-26" in US_MARKET_HOLIDAYS_2026
    assert all(isinstance(x, str) for x in US_MARKET_HOLIDAYS_2026)


def test_weekend_still_excluded():
    assert is_trading_day(date(2027, 1, 2)) is False  # 周六
    assert is_trading_day(date(2027, 1, 3)) is False  # 周日