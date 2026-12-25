"""[RFC-230 2026-12-25] 半日市 (2026-12-24 13:00 ET 收盘) 三处收盘时刻消费方回归钉子。

背景: 12-24 半日市当晚主路径 (主调度相位/隔夜预算/EOD 追踪/EXT 保护) 全部按 13:00
切换正确, 但审计查出 3 个非主路径消费方仍硬编码 16:00 (960):
  1. app/data/futu_lv3_provider.py::_is_us_market_open — 13:00–16:00 仍判"开市"
     (7/3 同类节假日误判曾致 287 次重连风暴)
  2. app/core/position_sync.py::_get_market_phase — 13:00–16:00 仍按 30s 轮询
  3. app/core/trade_identity.py::phase_from_time — 13:00–16:00 成交被标 regular
修法: 三处统一用 get_us_close_minutes_et (SSOT), 取值失败兜底 960。

全部离线: datetime 冻在指定 ET 时刻, 不碰网络、不写库。
回滚: 三文件还原 / 删本文件 (一行: git revert 本提交)。
"""
import datetime as dtmod
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

ET = ZoneInfo("America/New_York")
HALFDAY = (2026, 12, 24)   # NYSE 13:00 提前收盘 (周四)
REGULAR = (2026, 12, 23)   # 常规 16:00 收盘 (周三)


class _FrozenDateTime(datetime):
    """替换 datetime.datetime: now(tz) 返回指定 ET 时刻 (naive 分支返回本地墙钟,
    与 position_sync._get_market_phase 的 datetime.now() 口径一致)。"""

    _fixed_et: datetime = None

    @classmethod
    def now(cls, tz=None):
        if tz is not None:
            return cls._fixed_et.astimezone(tz)
        return cls._fixed_et.astimezone().replace(tzinfo=None)


def _freeze(monkeypatch, y, m, d, hh, mm):
    _FrozenDateTime._fixed_et = datetime(y, m, d, hh, mm, tzinfo=ET)
    monkeypatch.setattr(dtmod, "datetime", _FrozenDateTime)


# ─── 1. futu_lv3_provider._is_us_market_open ───────────────────────────────

class TestLv3MarketOpen:
    @staticmethod
    def _open_at(monkeypatch, y, m, d, hh, mm):
        from app.data.futu_lv3_provider import FutuLV3Provider
        _freeze(monkeypatch, y, m, d, hh, mm)
        # 该方法不读 self 属性 → 空壳实例即可, 不起 Futu 连接
        return FutuLV3Provider._is_us_market_open(object.__new__(FutuLV3Provider))

    def test_regular_day_1530_is_open(self, monkeypatch):
        assert self._open_at(monkeypatch, *REGULAR, 15, 30) is True

    def test_regular_day_1600_is_closed(self, monkeypatch):
        assert self._open_at(monkeypatch, *REGULAR, 16, 0) is False

    def test_halfday_before_close_is_open(self, monkeypatch):
        assert self._open_at(monkeypatch, *HALFDAY, 12, 59) is True

    def test_halfday_at_1300_is_closed(self, monkeypatch):
        """12-24 13:00 ET 起必须判 False (旧实现 570<=t<960 → True)。"""
        assert self._open_at(monkeypatch, *HALFDAY, 13, 0) is False
        assert self._open_at(monkeypatch, *HALFDAY, 15, 30) is False

    def test_holiday_is_closed(self, monkeypatch):
        assert self._open_at(monkeypatch, 2026, 12, 25, 10, 0) is False

    def test_calendar_failure_falls_back_to_1600(self, monkeypatch):
        import app.utils.holiday_calendar as hc
        def _boom(_d=None):
            raise RuntimeError("calendar down")
        monkeypatch.setattr(hc, "get_us_close_minutes_et", _boom)
        # 兜底 16:00: 半日市 15:30 在兜底口径下仍算开市 (fail-open 到常规时钟)
        assert self._open_at(monkeypatch, *HALFDAY, 15, 30) is True


# ─── 2. position_sync._get_market_phase ────────────────────────────────────

class TestPositionSyncPhase:
    @staticmethod
    def _phase_at(monkeypatch, y, m, d, hh, mm):
        from app.core.position_sync import USPositionSync
        import app.utils.holiday_calendar as hc
        _freeze(monkeypatch, y, m, d, hh, mm)

        class _Cal:
            def is_trading_day(self, market, dd):  # 2026-12-24 已确认是交易日
                return dd.weekday() < 5

        monkeypatch.setattr(hc, "get_holiday_calendar", lambda: _Cal())
        sync = USPositionSync(position_store=None)
        return sync._get_market_phase()

    def test_halfday_1300_becomes_after_market(self, monkeypatch):
        """旧实现 13:00-16:00 返回 TRADING/30s; 修后 13:00 切 AFTER_MARKET/300s。"""
        assert self._phase_at(monkeypatch, *HALFDAY, 13, 0) == ("AFTER_MARKET", 300)
        assert self._phase_at(monkeypatch, *HALFDAY, 15, 30) == ("AFTER_MARKET", 300)

    def test_halfday_1259_still_trading(self, monkeypatch):
        assert self._phase_at(monkeypatch, *HALFDAY, 12, 59) == ("TRADING", 30)

    def test_regular_day_1500_still_trading(self, monkeypatch):
        assert self._phase_at(monkeypatch, *REGULAR, 15, 0) == ("TRADING", 30)

    def test_regular_day_1600_after_market(self, monkeypatch):
        assert self._phase_at(monkeypatch, *REGULAR, 16, 0) == ("AFTER_MARKET", 300)


# ─── 3. trade_identity.phase_from_time ─────────────────────────────────────

class TestPhaseFromTime:
    @staticmethod
    def _p(y, m, d, hh, mm):
        from app.core.trade_identity import phase_from_time
        return phase_from_time(datetime(y, m, d, hh, mm, tzinfo=ET))

    def test_halfday_1259_regular(self):
        assert self._p(*HALFDAY, 12, 59) == "regular"

    def test_halfday_1300_afterhours(self):
        """旧实现 13:00-16:00 返回 regular; 修后按 afterhours 标注。"""
        assert self._p(*HALFDAY, 13, 0) == "afterhours"
        assert self._p(*HALFDAY, 15, 30) == "afterhours"

    def test_halfday_2000_empty(self):
        assert self._p(*HALFDAY, 20, 0) == ""

    def test_regular_day_windows_unchanged(self):
        assert self._p(*REGULAR, 9, 29) == "premarket"
        assert self._p(*REGULAR, 9, 30) == "regular"
        assert self._p(*REGULAR, 15, 59) == "regular"
        assert self._p(*REGULAR, 16, 0) == "afterhours"
        assert self._p(*REGULAR, 19, 59) == "afterhours"
        assert self._p(*REGULAR, 20, 0) == ""

    def test_thanksgiving_next_day_halfday(self):
        """2026-11-27 (感恩节次日) 同为 13:00 半日市。"""
        assert self._p(2026, 11, 27, 12, 59) == "regular"
        assert self._p(2026, 11, 27, 13, 0) == "afterhours"
