"""批次3 (2026-12-04) 退出兜底缓存市场时间戳闸回归钉子 (审计 #06)。

病灶: `_pb_exit_price_cache_update` 只查正价、不比对市场时间戳 — 同一市场时间戳
  (update_time/source_asof) 的报价反复回包会把缓存年龄刷新归零, 120s 超龄闸
  (`_PB_EXIT_PRICE_CACHE_MAX_AGE`) 永不触发, 旧价被当新价喂给 SL/trailing/MFE。
修法: 新旧回包都带可解析市场时间且新包不严格新于缓存 → 保留旧条目与旧取价时刻
  (年龄继续增长, 超龄按无价); 任一侧时间缺失/不可解析 → 维持旧契约接受。
  解析复用入场侧 candidate_eligibility._source_time (epoch/ISO-Z/naive→ET)。

本文件只锁兜底缓存闸; 取价有界化/单飞/收编机制由 test_exit_price_bounded_fetch.py
锁定 (其夹具报价不带市场时间戳 → 走缺失回退, 行为逐字不变)。

回滚: pipeline.py 还原 /tmp/batch3/prefix_pipeline.py + 删本文件。
"""
import os
import sys
import time

import pytest

sys.path.insert(0, str(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))))

from app.playbook import pipeline as pb  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_pb_exit_state():
    pb._PB_EXIT_PRICE_CACHE.clear()
    pb._PB_EXIT_PRICE_CACHE_TS.clear()
    pb._PB_EXIT_FETCH_INFLIGHT.clear()
    pb._PB_EXIT_FETCH_BOX.clear()
    yield
    pb._PB_EXIT_PRICE_CACHE.clear()
    pb._PB_EXIT_PRICE_CACHE_TS.clear()
    pb._PB_EXIT_FETCH_INFLIGHT.clear()
    pb._PB_EXIT_FETCH_BOX.clear()


TS_OLD = "2026-12-04 09:30:00"   # naive → ET (与 _source_time 契约一致)
TS_NEW = "2026-12-04 09:31:00"


def _q(price, ts):
    return {"last": price, "update_time": ts}


class TestDuplicateOrRegressiveMarketTs:
    def test_duplicate_market_ts_does_not_renew_age(self):
        """审计 #06 反例: 300s 前取到的旧价, 同市场时间戳重发不得续期。"""
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now - 300)
        assert "US.X" not in pb._pb_exit_price_cache_view(["US.X"])   # 已超龄
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now)
        assert "US.X" not in pb._pb_exit_price_cache_view(["US.X"])   # 仍超龄, 未续期
        assert pb._PB_EXIT_PRICE_CACHE_TS["US.X"] == pytest.approx(now - 300)

    def test_regressive_market_ts_keeps_cached_entry_and_ts(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_NEW)}, completed_at=now - 10)
        pb._pb_exit_price_cache_update({"US.X": _q(99.0, TS_OLD)}, completed_at=now)
        view = pb._pb_exit_price_cache_view(["US.X"])
        assert view["US.X"]["last"] == 100.0            # 旧条目保留, 不被倒退价覆盖
        assert pb._PB_EXIT_PRICE_CACHE_TS["US.X"] == pytest.approx(now - 10)

    def test_equal_ts_different_price_is_still_duplicate(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now - 300)
        pb._pb_exit_price_cache_update({"US.X": _q(105.0, TS_OLD)}, completed_at=now)
        assert "US.X" not in pb._pb_exit_price_cache_view(["US.X"])
        assert pb._PB_EXIT_PRICE_CACHE["US.X"]["last"] == 100.0

    def test_strictly_newer_market_ts_renews(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now - 300)
        pb._pb_exit_price_cache_update({"US.X": _q(101.0, TS_NEW)}, completed_at=now)
        view = pb._pb_exit_price_cache_view(["US.X"])
        assert view["US.X"]["last"] == 101.0
        assert pb._PB_EXIT_PRICE_CACHE_TS["US.X"] == pytest.approx(now)

    def test_epoch_source_asof_duplicate_and_newer(self):
        now = time.time()
        old = {"last": 100.0, "source_asof": now - 400}
        pb._pb_exit_price_cache_update({"US.X": old}, completed_at=now - 300)
        pb._pb_exit_price_cache_update({"US.X": dict(old)}, completed_at=now)
        assert "US.X" not in pb._pb_exit_price_cache_view(["US.X"])
        newer = {"last": 101.0, "source_asof": now - 5}
        pb._pb_exit_price_cache_update({"US.X": newer}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 101.0

    def test_iso_zulu_newer_renews(self):
        now = time.time()
        pb._pb_exit_price_cache_update(
            {"US.X": _q(100.0, "2026-12-04T14:30:00Z")}, completed_at=now - 300)
        pb._pb_exit_price_cache_update(
            {"US.X": _q(101.0, "2026-12-04T14:31:00Z")}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 101.0


class TestMissingTsFallbackUnchanged:
    def test_incoming_missing_ts_accepts(self):
        """新包无市场时间 → 旧契约"有正价即接受" (不捏造时间戳, 不误拒)。"""
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now - 300)
        pb._pb_exit_price_cache_update({"US.X": {"last": 105.0}}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 105.0

    def test_cached_missing_ts_accepts(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": {"last": 100.0}}, completed_at=now - 300)
        pb._pb_exit_price_cache_update({"US.X": _q(105.0, TS_NEW)}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 105.0

    def test_unparseable_incoming_ts_accepts(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now - 10)
        pb._pb_exit_price_cache_update({"US.X": _q(105.0, "not-a-time")}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 105.0

    def test_first_ever_quote_always_accepted(self):
        now = time.time()
        pb._pb_exit_price_cache_update({"US.X": _q(100.0, TS_OLD)}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X"])["US.X"]["last"] == 100.0

    def test_non_positive_price_still_rejected(self):
        now = time.time()
        pb._pb_exit_price_cache_update(
            {"US.X": {"last": 0, "update_time": TS_NEW},
             "US.Y": {"price": None}, "US.Z": "not-a-dict"}, completed_at=now)
        assert pb._pb_exit_price_cache_view(["US.X", "US.Y", "US.Z"]) == {}
