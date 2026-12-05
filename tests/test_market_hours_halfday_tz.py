"""批次3 (2026-12-04) market_hours US 半日市 + aware 时区换算回归钉子 (审计 #10)。

病灶一: `_us_phase_from_time` 无 US 半日市检查 (只有 HK 有) — 半日市 13:01 ET
  主调度判 AFTER_HOURS, 订阅模块 (MarketHoursCompat) 仍判 TRADING。
病灶二: `get_market_phase` 对 aware 输入不做时区换算 (只 localize naive) —
  同一瞬间传 ET (13:01-05:00) 判 TRADING, 传 UTC (18:01+00:00) 判 AFTER_HOURS。
修法: ①US 相位按 get_us_close_minutes_et(d) 动态收盘 (取值失败 fail-open 16:00,
  与 HK 半日分支同约定); ②aware 输入先 astimezone(市场 tz) 再取 date/time。

naive 入参契约不变 (仍按市场时区解释, test_market_hours_tz.py 原样保留)。
回滚: market_hours.py 还原 /tmp/batch3/prefix_market_hours.py + 删本文件。
"""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))))

import app.shared.market_hours as mh  # noqa: E402
import app.utils.holiday_calendar as hc  # noqa: E402
import app.core.scheduler_triggers as st  # noqa: E402

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
CST = ZoneInfo("Asia/Shanghai")
HALFDAY = datetime(2026, 12, 24, tzinfo=ET)     # 平安夜 13:00 提前收盘 (批次3 后冷/热一致)
NORMALDAY = datetime(2026, 12, 3, tzinfo=ET)    # 常规周四


@pytest.fixture(autouse=True)
def _trading_day_true(monkeypatch):
    """隔离日历层: 相位测试只锁时段逻辑 (日历一致性由 test_calendar_revoke_and_dec24 锁)。"""
    monkeypatch.setattr(mh, "is_trading_day", lambda m, d=None: True)


def _at(base, h, m):
    return base.replace(hour=h, minute=m)


class TestUSHalfDayPhase:
    @pytest.mark.parametrize("h,m,expected", [
        (8, 0, mh.MarketPhase.PRE_MARKET),
        (9, 29, mh.MarketPhase.PRE_MARKET),
        (9, 30, mh.MarketPhase.TRADING),
        (12, 59, mh.MarketPhase.TRADING),
        (13, 0, mh.MarketPhase.AFTER_HOURS),    # 收盘边界含等号, 与主调度对齐
        (13, 1, mh.MarketPhase.AFTER_HOURS),    # 审计 #10 反例: 旧实现 TRADING
        (15, 0, mh.MarketPhase.AFTER_HOURS),
        (19, 59, mh.MarketPhase.AFTER_HOURS),
        (20, 0, mh.MarketPhase.OVERNIGHT),
    ])
    def test_halfday_grid(self, h, m, expected):
        assert mh.get_market_phase(mh.MarketType.US, at=_at(HALFDAY, h, m)) == expected

    @pytest.mark.parametrize("h,m,expected", [
        (13, 1, mh.MarketPhase.TRADING),        # 常规日 13:01 仍盘中 (不误伤)
        (15, 59, mh.MarketPhase.TRADING),
        (16, 0, mh.MarketPhase.AFTER_HOURS),
        (20, 0, mh.MarketPhase.OVERNIGHT),
        (3, 0, mh.MarketPhase.OVERNIGHT),
    ])
    def test_normal_day_grid_unchanged(self, h, m, expected):
        assert mh.get_market_phase(mh.MarketType.US, at=_at(NORMALDAY, h, m)) == expected

    def test_compat_subscription_view_halfday(self):
        """订阅模块视角: 半日市 13:01 不再判盘中; 盘后仍保留订阅 (EXT 盘后窗合法)。"""
        at1301 = _at(HALFDAY, 13, 1)
        assert mh.MarketHoursCompat.is_us_trading_hours(at1301) is False
        assert mh.MarketHoursCompat.is_us_active(at1301) is True     # AFTER_HOURS 保留订阅
        assert mh.MarketHoursCompat.is_us_trading_hours(_at(HALFDAY, 12, 59)) is True

    def test_calendar_failure_fail_open_normal_close(self, monkeypatch):
        def _boom(d=None):
            raise RuntimeError("calendar down")
        monkeypatch.setattr(hc, "get_us_close_minutes_et", _boom)
        assert mh.get_market_phase(
            mh.MarketType.US, at=_at(HALFDAY, 13, 1)) == mh.MarketPhase.TRADING

    def test_weekend_still_weekend(self):
        sat = datetime(2026, 12, 26, 13, 1, tzinfo=ET)
        assert mh.get_market_phase(mh.MarketType.US, at=sat) == mh.MarketPhase.WEEKEND


class TestAwareTimezoneConversion:
    @pytest.mark.parametrize("base,h,m", [
        (HALFDAY, 13, 1), (HALFDAY, 12, 59), (HALFDAY, 8, 0),
        (NORMALDAY, 15, 0), (NORMALDAY, 21, 0), (NORMALDAY, 9, 30),
    ])
    def test_same_instant_et_utc_cst_equal_phase(self, base, h, m):
        """审计 #10 反例: 同一瞬间无论传 ET/UTC/CST 必须同相位。"""
        at_et = _at(base, h, m)
        p_et = mh.get_market_phase(mh.MarketType.US, at=at_et)
        p_utc = mh.get_market_phase(mh.MarketType.US, at=at_et.astimezone(UTC))
        p_cst = mh.get_market_phase(mh.MarketType.US, at=at_et.astimezone(CST))
        assert p_et == p_utc == p_cst

    def test_naive_input_contract_unchanged(self):
        """naive 入参仍按市场时区 (ET) 解释 — 2026-08-10 修复契约不变。"""
        assert mh.get_market_phase(
            mh.MarketType.US, at=datetime(2026, 12, 24, 13, 1)) == mh.MarketPhase.AFTER_HOURS
        assert mh.get_market_phase(
            mh.MarketType.US, at=datetime(2026, 12, 24, 12, 59)) == mh.MarketPhase.TRADING

    def test_utc_date_boundary_uses_et_date(self):
        """UTC 周六 00:30 = ET 周五 19:30 → 盘后, 不得按 UTC 日期判 WEEKEND。"""
        at_utc = datetime(2026, 12, 5, 0, 30, tzinfo=UTC)   # 周六 UTC
        assert mh.get_market_phase(
            mh.MarketType.US, at=at_utc) == mh.MarketPhase.AFTER_HOURS


class TestSchedulerAlignment:
    @pytest.mark.parametrize("base,h,m", [
        (HALFDAY, 8, 0), (HALFDAY, 9, 30), (HALFDAY, 12, 59),
        (HALFDAY, 13, 0), (HALFDAY, 13, 1), (HALFDAY, 15, 0),
        (HALFDAY, 19, 59), (HALFDAY, 20, 0),
        (NORMALDAY, 13, 1), (NORMALDAY, 15, 59), (NORMALDAY, 16, 0),
    ])
    def test_market_hours_matches_scheduler_ssot(self, monkeypatch, base, h, m):
        """跨模块同一瞬间同相位 (主调度 = 时段 SSOT; 冷日历离线层, 零网络)。"""
        fixed = _at(base, h, m)

        class FakeDT:
            @classmethod
            def now(cls, tz=None):
                return fixed if tz is None else fixed.astimezone(tz)

        monkeypatch.setattr(st, "datetime", FakeDT)
        cold = object.__new__(hc.TradingHolidayCalendar)
        cold._initialized = False
        hc.TradingHolidayCalendar.__init__(cold)
        cold._api_disabled_until = float("inf")
        monkeypatch.setattr(hc, "get_holiday_calendar", lambda: cold)
        st_phase = st.get_market_phase()
        mh_phase = mh.get_market_phase(mh.MarketType.US, at=fixed)
        assert mh_phase.value == st_phase.value
