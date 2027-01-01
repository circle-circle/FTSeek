"""Daily-K basis labels, legacy compatibility, and zero-extra-request contracts."""
import json
import time
from datetime import date
from types import SimpleNamespace

import pandas as pd

import app.data.futu_lv3_provider as fp
from app.data.futu_lv3_provider import FutuLV3Provider
from app.data.market_data_router import MarketDataRouter


def _bars(n=60, close=10.0):
    return [{
        "time": f"2026-12-{i % 20 + 1:02d}", "open": close,
        "high": close + 1, "low": close - 1, "close": close,
        "volume": 1000, "turnover": close * 1000,
    } for i in range(n)]


def _router(futu=None, td=None):
    router = MarketDataRouter.__new__(MarketDataRouter)
    router.futu = futu
    router.td = td
    router.av = router.fh = None
    router._daily_bars_cache = {}
    router._daily_bars_cache_meta = {}
    router._daily_bars_active_key = {}
    router._daily_bars_cache_ttl = 300
    return router


def test_fresh_futu_request_default_stays_implicit_qfq(monkeypatch):
    provider = FutuLV3Provider(host="127.0.0.1", port=1)
    provider._daily_kline_cache = {}
    provider._daily_kline_cache_time = {}
    provider._daily_kline_cache_meta = {}
    provider._daily_disk_load = lambda: None
    provider._connected = True
    provider._verify_connection_alive = lambda: True
    provider._daily_quota_before = lambda: {"action": "ok"}
    provider._daily_quota_after = lambda *args: None
    provider._acquire_daily_kline_quota = lambda *_args: True
    monkeypatch.setattr(fp, "DATA_CACHE_PUBLICATION_ALLOWED",
                        SimpleNamespace(get=lambda: False))
    calls = []

    class Context:
        def request_history_kline(self, **kwargs):
            calls.append(kwargs)
            day = date.today().isoformat()
            return 0, pd.DataFrame([{
                "time_key": day, "open": 217.0, "high": 218.0,
                "low": 216.0, "close": 217.24875,
                "volume": 100, "turnover": 21724.875,
            }]), None

    provider._quote_ctx = Context()
    bars, basis = provider.get_daily_kline_with_basis("US.SNDK", count=1)

    assert len(calls) == 1
    assert "autype" not in calls[0], "SDK default/request behavior must not change"
    assert basis == {
        "basis": "QFQ", "autype": "QFQ",
        "source": "futu_lv3.request_history_kline",
        "as_of": date.today().isoformat(),
        "fetched_at": basis["fetched_at"], "price_unit": "USD/share",
    }
    assert basis["fetched_at"] > 0
    assert bars[-1]["close"] == 217.24875


def test_legacy_disk_entry_without_autype_is_unknown(monkeypatch):
    provider = FutuLV3Provider(host="127.0.0.1", port=1)
    provider._daily_kline_cache = {}
    provider._daily_kline_cache_time = {}
    provider._daily_kline_cache_meta = {}
    monkeypatch.setattr(fp, "_session_final_bar", lambda *_args: True)
    loaded = provider._merge_daily_disk_entries({
        "US.OLD": {"bars": _bars(1), "fetched_at": 100.0},
    })
    assert loaded == 1
    assert provider._daily_kline_cache_meta["US.OLD"]["basis"] == "UNKNOWN"
    assert provider._daily_kline_cache_meta["US.OLD"]["source"] == "unknown"


def test_disk_write_has_units_and_none_namespace_is_separate(tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    monkeypatch.setattr(fp, "_session_final_bar", lambda *_args: True)
    monkeypatch.setenv("DAILY_KLINE_DELTA_SIDECAR", "0")
    provider = FutuLV3Provider(host="127.0.0.1", port=1)
    provider._daily_kline_cache = {"US.Q": _bars(1)}
    provider._daily_kline_cache_time = {"US.Q": 100.0}
    provider._daily_kline_cache_meta = {"US.Q": {
        "autype": "QFQ", "source": "futu_lv3.request_history_kline",
        "as_of": "2026-12-01", "fetched_at": 100.0,
    }}
    provider._daily_disk_dirty = True
    provider._daily_disk_save(force=True)
    entry = json.loads(disk.read_text())["symbols"]["US.Q"]
    assert entry["autype"] == "QFQ"  # enum
    assert entry["source"] == "futu_lv3.request_history_kline"
    assert entry["as_of"] == "2026-12-01"  # ET calendar date
    assert entry["fetched_at"] == 100.0  # Unix epoch seconds
    assert fp.daily_kline_cache_path("NONE") != fp.daily_kline_cache_path("QFQ")
    assert not (tmp_path / "daily_kline_none_v1.json").exists()


def test_router_basis_query_reuses_one_fetch_and_legacy_api_is_unchanged():
    class Futu:
        def __init__(self):
            self.calls = 0

        def get_daily_kline_with_basis(self, symbol, count=60):
            self.calls += 1
            return _bars(), {
                "autype": "QFQ", "source": "futu_test",
                "as_of": "2026-12-20", "fetched_at": 100.0,
            }

    futu = Futu()
    router = _router(futu=futu)
    bars, basis = router.get_daily_bars_with_basis("US.SNDK", count=30)
    assert basis["basis"] == "QFQ" and basis["price_unit"] == "USD/share"
    assert router.get_daily_bars("US.SNDK", count=30) == bars
    assert futu.calls == 1
    assert "US.SNDK|QFQ" in router._daily_bars_cache
    assert "US.SNDK|NONE" not in router._daily_bars_cache


def test_router_legacy_and_twelvedata_are_unknown_not_none():
    class LegacyFutu:
        def get_daily_kline(self, symbol, count=60):
            return _bars()

    router = _router(futu=LegacyFutu())
    _bars_out, basis = router.get_daily_bars_with_basis("US.LEGACY")
    assert basis["basis"] == "UNKNOWN"
    assert "US.LEGACY|UNKNOWN" in router._daily_bars_cache

    class TD:
        enabled = True

        def get_daily_bars(self, symbol, count=60):
            return _bars()

    fallback = _router(futu=None, td=TD())
    _bars_out, basis = fallback.get_daily_bars_with_basis("US.TD")
    assert basis["basis"] == "UNKNOWN"
    assert basis["source"] == "twelvedata"
    assert "US.TD|UNKNOWN" in fallback._daily_bars_cache
