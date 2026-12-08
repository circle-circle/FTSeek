"""批次3 (2026-12-04) 日历修订撤销 + 平安夜冷/热一致回归钉子 (审计 #08/#09/#09b)。

病灶一 (#08): `_refresh_cache` 用 set.update 并集 — 新回包覆盖某日但不再列出该日
  (临时休市修订) 时, 旧缓存仍判开市, 永不撤销。
病灶二 (#09): 2026-12-24 同时被 US_HOLIDAYS 标整休、被 US_EARLY_CLOSE_DATES 标
  13:00 提前收盘 — 冷缓存 (硬编码层) 判休市, 热缓存 (Futu 回包) 判开市; 主调度
  相位冷=WEEKEND/热=AFTER_HOURS, 退出快环在冷缓存日跳过持仓检查但心跳仍更新。
  NYSE 官方历表: 2026-12-24 周四 13:00 提前收盘交易日 (12-25 圣诞整休)。
修法: 实际覆盖区间内以新回包为权威 (先撤销区间内旧值再并入); 区间外保留
  (截断回包不误删, 2026-08-26 勘误语义不变); 2026-12-24 移出 US_HOLIDAYS。

全部用独立日历实例 + 桩回包, 不碰全局单例、零网络。
回滚: holiday_calendar.py 还原 /tmp/batch3/prefix_holiday_calendar.py + 删本文件。
"""
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))))

import app.utils.holiday_calendar as hc  # noqa: E402
import app.core.scheduler_triggers as st  # noqa: E402

ET = ZoneInfo("America/New_York")
D24 = date(2026, 12, 24)
# 2026-12 权威交易日 (批次3 后含 12-24 半日市; 12-25 圣诞整休)
DEC_TRADING = [f"2026-12-{d:02d}" for d in range(1, 32)
               if date(2026, 12, d).weekday() < 5 and d != 25]


def _fresh_cal(offline=False):
    cal = object.__new__(hc.TradingHolidayCalendar)
    cal._initialized = False
    hc.TradingHolidayCalendar.__init__(cal)
    if offline:
        cal._api_disabled_until = float("inf")
    return cal


class TestCalendarRevisionRevoke:
    def test_revision_revokes_cached_open_day(self, monkeypatch):
        """审计 #08 反例: 修订回包不再列出 12-24 → 必须撤销旧开市缓存。"""
        cal = _fresh_cal()
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        assert cal._refresh_cache("US", date(2026, 12, 20)) is True
        assert cal.is_us_holiday(D24) is False
        revised = [d for d in DEC_TRADING if d != "2026-12-24"]
        monkeypatch.setattr(hc, "_futu_request_trading_days", lambda m, s, e: revised)
        assert cal._refresh_cache("US", date(2026, 12, 20)) is True
        assert cal.is_us_holiday(D24) is True    # 旧实现: 并集保留 → 仍 False

    def test_relisted_day_becomes_trading_again(self, monkeypatch):
        cal = _fresh_cal()
        revised = [d for d in DEC_TRADING if d != "2026-12-24"]
        monkeypatch.setattr(hc, "_futu_request_trading_days", lambda m, s, e: revised)
        cal._refresh_cache("US", date(2026, 12, 20))
        assert cal.is_us_holiday(D24) is True
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        cal._refresh_cache("US", date(2026, 12, 20))
        assert cal.is_us_holiday(D24) is False

    def test_truncated_pack_does_not_revoke_outside_range(self, monkeypatch):
        """截断回包安全性: 实际边界外日期保留旧值/回落硬编码, 不误删。"""
        cal = _fresh_cal()
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        cal._refresh_cache("US", date(2026, 12, 20))
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: ["2026-12-01", "2026-12-02"])
        cal._refresh_cache("US", date(2026, 12, 20))
        assert cal.is_us_holiday(date(2026, 12, 28)) is False   # 区间外旧值保留
        assert cal.is_us_holiday(date(2027, 1, 5)) is False     # 未覆盖→硬编码非假日

    def test_empty_pack_is_failure_not_mass_revoke(self, monkeypatch):
        cal = _fresh_cal()
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        cal._refresh_cache("US", date(2026, 12, 20))
        monkeypatch.setattr(hc, "_futu_request_trading_days", lambda m, s, e: [])
        assert cal._refresh_cache("US", date(2026, 12, 20)) is False
        assert cal.is_us_holiday(D24) is False    # 空回包=失败, 不得清空缓存


class TestChristmasEve2026ColdWarmConsensus:
    def test_table_contract(self):
        assert D24 not in hc.US_HOLIDAYS
        assert D24 in hc.US_EARLY_CLOSE_DATES
        assert hc.get_us_close_minutes_et(D24) == 13 * 60
        assert date(2026, 12, 25) in hc.US_HOLIDAYS
        # 2027-12-24 = 圣诞观察整休日 (落周六→前移周五), 不是半日市
        assert date(2027, 12, 24) in hc.US_HOLIDAYS
        assert date(2027, 12, 24) not in hc.US_EARLY_CLOSE_DATES
        assert hc.get_us_close_minutes_et(date(2026, 11, 27)) == 13 * 60
        assert hc.get_us_close_minutes_et(date(2026, 12, 3)) == 16 * 60

    def test_cold_offline_is_trading_day(self):
        cal = _fresh_cal(offline=True)
        assert cal.is_us_holiday(D24) is False
        assert cal.is_trading_day("US", D24) is True

    def test_cold_equals_warm(self, monkeypatch):
        """审计 #09 反例: 冷缓存 (硬编码) 与热缓存 (Futu 回包) 必须同判开市。"""
        cold = _fresh_cal(offline=True)
        warm = _fresh_cal()
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        warm._refresh_cache("US", date(2026, 12, 20))
        assert cold.is_us_holiday(D24) == warm.is_us_holiday(D24) is False

    def test_scheduler_phase_cold_equals_warm(self, monkeypatch):
        """审计 #09b 反例: 12-24 13:01 ET 主调度相位冷=热=AFTER_HOURS (旧: 冷 WEEKEND)。"""
        fixed = datetime(2026, 12, 24, 13, 1, tzinfo=ET)

        class FakeDT:
            @classmethod
            def now(cls, tz=None):
                return fixed if tz is None else fixed.astimezone(tz)

        monkeypatch.setattr(st, "datetime", FakeDT)
        cold = _fresh_cal(offline=True)
        warm = _fresh_cal()
        monkeypatch.setattr(hc, "_futu_request_trading_days",
                            lambda m, s, e: list(DEC_TRADING))
        warm._refresh_cache("US", date(2026, 12, 20))
        monkeypatch.setattr(hc, "get_holiday_calendar", lambda: cold)
        cold_phase = st.get_market_phase()
        monkeypatch.setattr(hc, "get_holiday_calendar", lambda: warm)
        warm_phase = st.get_market_phase()
        assert cold_phase == warm_phase == st.MarketPhase.AFTER_HOURS

    def test_scheduler_halfday_boundary_1259_trading(self, monkeypatch):
        fixed = datetime(2026, 12, 24, 12, 59, tzinfo=ET)

        class FakeDT:
            @classmethod
            def now(cls, tz=None):
                return fixed if tz is None else fixed.astimezone(tz)

        monkeypatch.setattr(st, "datetime", FakeDT)
        monkeypatch.setattr(hc, "get_holiday_calendar", lambda: _fresh_cal(offline=True))
        assert st.get_market_phase() == st.MarketPhase.TRADING
