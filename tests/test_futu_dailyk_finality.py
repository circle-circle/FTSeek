"""批次3 (2026-12-04) 日K半截 bar 定稿闸回归钉子 (审计 #07)。

病灶: `_session_final_bar` 只比"bar 日期 < 评估日今天" — D 日 15:00 拉的半截
  日K (close=盘中价) 跨到 D+1 即被判定稿; `daily_cache_acceptable` 盘前/盘中分支
  只要求 last>=上一交易日 ⇒ 长驻进程内存命中路径 (get_daily_kline) 把半截 bar
  当正式昨收 (样例: 现价 100/真昨收 106 应 −5.66%, 用半截 close=100 算成 0%,
  多头保护门不触发)。收盘后 15min 宽限也会放行"收盘前拉的当日半截 bar"。
修法: 定稿锚定 bar 自身日期+拉取时刻 (拉取晚于 bar 日, 或当日 >=16:15 ET);
  daily_cache_acceptable 对 last<today 增加定稿闸, 收盘后宽限只豁免 last<today。

既有契约 (test_futu_dailyk_quota.py TestSessionFinalBar 等) 原样保留仍过。
回滚: futu_lv3_provider.py 还原 /tmp/batch3/prefix_futu_lv3_provider.py + 删本文件。
"""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))))

import app.data.futu_lv3_provider as lv3  # noqa: E402
import app.utils.timezone as tzmod  # noqa: E402

ET = ZoneInfo("America/New_York")
D_HALF_FETCH = datetime(2026, 12, 3, 15, 0, tzinfo=ET)    # 周四盘中拉到半截 bar
D_FINAL_FETCH = datetime(2026, 12, 3, 16, 30, tzinfo=ET)  # 周四收盘定稿后拉
D1_MORNING = datetime(2026, 12, 4, 9, 0, tzinfo=ET)       # 周五盘前评估


class TestSessionFinalBarAnchoredToBarDate:
    def test_half_bar_not_final_even_next_day(self):
        """审计 #07 核心反例: 跨日评估不得把半截 bar 判定稿 (旧实现 True)。"""
        assert lv3._session_final_bar(
            "2026-12-03", D_HALF_FETCH.timestamp(), D1_MORNING) is False

    def test_final_bar_fetched_postclose_is_final_next_day(self):
        assert lv3._session_final_bar(
            "2026-12-03", D_FINAL_FETCH.timestamp(), D1_MORNING) is True

    def test_bar_fetched_on_later_date_is_final(self):
        fetch = datetime(2026, 12, 4, 8, 0, tzinfo=ET)
        assert lv3._session_final_bar("2026-12-03", fetch.timestamp(), D1_MORNING) is True

    def test_same_day_contracts_unchanged(self):
        now = datetime(2026, 12, 3, 18, 0, tzinfo=ET)
        close = now.replace(hour=16, minute=15).timestamp()
        assert lv3._session_final_bar("2026-12-03", close + 60, now) is True
        assert lv3._session_final_bar("2026-12-03", close - 3600, now) is False

    def test_future_bar_and_bad_inputs_not_final(self):
        assert lv3._session_final_bar("2026-12-04", D1_MORNING.timestamp(), D1_MORNING) is False
        assert lv3._session_final_bar("not-a-date", D_FINAL_FETCH.timestamp(), D1_MORNING) is False
        # 拉取时刻早于 bar 自身日期 = 异常数据, 保守不定稿
        early = datetime(2026, 12, 2, 10, 0, tzinfo=ET)
        assert lv3._session_final_bar("2026-12-03", early.timestamp(), D1_MORNING) is False


class TestDailyCacheAcceptableFinalityGate:
    def test_half_bar_rejected_next_morning(self):
        """审计 #07 反例: 内存命中路径的相位判据必须拒绝半截昨收。"""
        assert lv3.daily_cache_acceptable(
            "2026-12-03", D_HALF_FETCH.timestamp(), D1_MORNING,
            D1_MORNING.timestamp()) is False

    def test_final_bar_accepted_next_morning(self):
        assert lv3.daily_cache_acceptable(
            "2026-12-03", D_FINAL_FETCH.timestamp(), D1_MORNING,
            D1_MORNING.timestamp()) is True

    def test_intraday_today_partial_still_accepted(self):
        """盘中当日半截 bar 是预期形态 (只用于当日指标), 不受新闸影响。"""
        fetch = datetime(2026, 12, 4, 10, 0, tzinfo=ET)
        now = datetime(2026, 12, 4, 10, 5, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-12-04", fetch.timestamp(), now, now.timestamp()) is True

    def test_intraday_prev_bar_fetched_this_morning_accepted(self):
        fetch = datetime(2026, 12, 4, 8, 0, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-12-03", fetch.timestamp(), D1_MORNING, D1_MORNING.timestamp()) is True

    def test_postclose_grace_rejects_preclose_fetched_today_bar(self):
        """16:10 拉的当日 bar 是半截 (16:15 定稿约定前), 15min 宽限不得放行。"""
        fetch = datetime(2026, 12, 4, 16, 10, tzinfo=ET)
        now = datetime(2026, 12, 4, 16, 20, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-12-04", fetch.timestamp(), now, now.timestamp()) is False

    def test_postclose_grace_still_covers_unpublished_today_bar(self):
        """宽限本义保留: 收盘后刚拉过但当日 bar 尚未发布 (last<today) → 不重拉风暴。"""
        fetch = datetime(2026, 12, 4, 16, 18, tzinfo=ET)
        now = datetime(2026, 12, 4, 16, 20, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-12-03", fetch.timestamp(), now, now.timestamp()) is True

    def test_postclose_final_today_bar_accepted(self):
        fetch = datetime(2026, 12, 4, 16, 16, tzinfo=ET)
        now = datetime(2026, 12, 4, 16, 20, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-12-04", fetch.timestamp(), now, now.timestamp()) is True

    def test_ten_day_floor_unchanged(self):
        fetch = datetime(2026, 11, 20, 16, 30, tzinfo=ET)
        now = datetime(2026, 12, 4, 9, 0, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-11-20", fetch.timestamp(), now, now.timestamp()) is False

    def test_holiday_skip_prev_final_bar_accepted(self):
        """感恩节次日 (11-27) 上一交易日=11-25: 定稿 bar 命中, 半截 bar 拒绝。"""
        now = datetime(2026, 11, 27, 9, 0, tzinfo=ET)
        final = datetime(2026, 11, 25, 16, 30, tzinfo=ET)
        half = datetime(2026, 11, 25, 15, 0, tzinfo=ET)
        assert lv3.daily_cache_acceptable(
            "2026-11-25", final.timestamp(), now, now.timestamp()) is True
        assert lv3.daily_cache_acceptable(
            "2026-11-25", half.timestamp(), now, now.timestamp()) is False


class TestDailyKlineFallbackFinalityGate:
    def _provider(self, monkeypatch, fetched_at, mode):
        monkeypatch.setattr(tzmod, "now_et", lambda: D1_MORNING)
        monkeypatch.setattr(lv3.time, "time", lambda: D1_MORNING.timestamp())
        provider = object.__new__(lv3.FutuLV3Provider)
        bars = [{"time": "2026-12-03 00:00:00", "close": 100.0} for _ in range(5)]
        provider._daily_kline_cache = {"US.HALF": bars}
        provider._daily_kline_cache_time = {"US.HALF": fetched_at.timestamp()}
        provider._daily_kline_nodata_until = {}
        provider._daily_disk_load = lambda: None
        if mode == "quota":
            provider._connected = True
            provider._quote_ctx = object()
            provider._verify_connection_alive = lambda: True
            provider._daily_quota_before = lambda: {"action": "fallback"}
        else:
            provider._connected = False
            provider._quote_ctx = None
            provider._connect_for_historical = lambda: None
        return provider

    @pytest.mark.parametrize("mode", ["quota", "offline"])
    def test_rejected_half_bar_never_revives_on_fallback(self, monkeypatch, mode):
        provider = self._provider(monkeypatch, D_HALF_FETCH, mode)
        assert provider.get_daily_kline("US.HALF", count=5) is None

    def test_final_cache_still_saves_quota(self, monkeypatch):
        provider = self._provider(monkeypatch, D_FINAL_FETCH, "quota")
        result = provider.get_daily_kline("US.HALF", count=5)
        assert result is not None and len(result) == 5


class TestDiskMergeFinalityGate:
    def test_half_bar_entry_not_loaded_final_entry_loaded(self, monkeypatch):
        """磁盘装载 (_merge_daily_disk_entries) 与内存命中共用同一定稿判据。"""
        monkeypatch.setattr(tzmod, "now_et", lambda: D1_MORNING)
        provider = object.__new__(lv3.FutuLV3Provider)
        provider._daily_kline_cache = {}
        provider._daily_kline_cache_time = {}
        symbols = {
            "US.HALF": {"bars": [{"time": "2026-12-03 00:00:00", "close": 100}],
                        "fetched_at": D_HALF_FETCH.timestamp()},
            "US.FINAL": {"bars": [{"time": "2026-12-03 00:00:00", "close": 106}],
                         "fetched_at": D_FINAL_FETCH.timestamp()},
        }
        loaded = provider._merge_daily_disk_entries(symbols)
        assert loaded == 1
        assert "US.HALF" not in provider._daily_kline_cache
        assert provider._daily_kline_cache["US.FINAL"][-1]["close"] == 106
