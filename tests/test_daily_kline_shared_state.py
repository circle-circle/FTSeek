"""进程内日 K 磁盘快照共享/单飞/自写与防污染契约（2026-11-30）。"""
import json
import os
import threading
import time
from datetime import timedelta

import pytest

import app.data.futu_lv3_provider as fp
from app.data.futu_lv3_provider import FutuLV3Provider
from app.data.market_data_router import MarketDataRouter
from app.utils.timezone import now_et


@pytest.fixture
def provider():
    return FutuLV3Provider(host="127.0.0.1", port=1)


def _bars(close=10.0):
    day = now_et().date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return [{"time": f"{day.isoformat()} 00:00:00", "open": close,
             "high": close + 1, "low": close - 1, "close": close,
             "volume": 1000, "turnover": close * 1000} for _ in range(40)]


def _write(disk, close, fetched):
    disk.write_text(json.dumps({"version": 1, "symbols": {
        "US.PAL": {"bars": _bars(close), "fetched_at": fetched}}}))


def _provider():
    return FutuLV3Provider(host="127.0.0.1", port=1)


def test_same_file_version_is_parsed_once_and_shared(provider, tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    fetched = time.time()
    _write(disk, 10.0, fetched)
    second = _provider()
    calls = []
    original = json.load

    def counted(fh):
        calls.append(1)
        return original(fh)

    monkeypatch.setattr(json, "load", counted)
    provider._daily_disk_load()
    second._daily_disk_load()
    assert len(calls) == 1
    assert provider._daily_kline_cache is second._daily_kline_cache
    assert provider._daily_kline_cache["US.PAL"][-1]["close"] == 10.0
    assert provider._daily_disk_mtime_ns == disk.stat().st_mtime_ns


def test_mtime_change_reloads_once_across_instances(provider, tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    fetched = time.time()
    _write(disk, 10.0, fetched)
    second = _provider()
    provider._daily_disk_load()
    _write(disk, 20.0, fetched + 60)
    newer = disk.stat().st_mtime_ns + 1_000_000_000
    os.utime(disk, ns=(newer, newer))
    provider._daily_disk_next_probe = 0.0
    second._daily_disk_load()
    assert provider._daily_kline_cache["US.PAL"][-1]["close"] == 20.0
    assert second._daily_kline_cache["US.PAL"][-1]["close"] == 20.0


def test_older_fetched_at_never_overwrites_shared_newer_bar(provider, tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    fetched = time.time()
    _write(disk, 20.0, fetched)
    provider._daily_disk_load()
    _write(disk, 5.0, fetched - 60)
    newer = disk.stat().st_mtime_ns + 1_000_000_000
    os.utime(disk, ns=(newer, newer))
    provider._daily_disk_next_probe = 0.0
    provider._daily_disk_load()
    assert provider._daily_kline_cache["US.PAL"][-1]["close"] == 20.0


def test_concurrent_instances_single_flight_json_load(provider, tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    _write(disk, 10.0, time.time())
    second = _provider()
    original = json.load
    lock = threading.Lock()
    calls = []

    def slow_load(fh):
        with lock:
            calls.append(1)
        time.sleep(0.05)
        return original(fh)

    monkeypatch.setattr(json, "load", slow_load)
    errors = []

    def load(instance):
        try:
            instance._daily_disk_load()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=load, args=(x,)) for x in (provider, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    assert errors == []
    assert len(calls) == 1
    assert provider._daily_kline_cache is second._daily_kline_cache


@pytest.mark.parametrize("symbols", [
    ["US.PAL"],
    {"US.PAL": []},
    {"US.PAL": {"bars": [1, 2], "fetched_at": 100}},
])
def test_structurally_invalid_snapshot_is_skipped_without_escaping(provider, tmp_path, monkeypatch, symbols):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    disk.write_text(json.dumps({"version": 1, "symbols": symbols}))
    provider._daily_disk_load()
    assert provider._daily_kline_cache == {}


def test_parse_failure_does_not_poison_next_valid_version(provider, tmp_path, monkeypatch, caplog):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    disk.write_text("{broken")
    provider._daily_disk_load()
    assert provider._daily_disk_mtime_ns is None
    assert provider._daily_kline_cache == {}
    _write(disk, 10.0, time.time())
    provider._daily_disk_next_probe = 0.0
    provider._daily_disk_load()
    assert provider._daily_kline_cache["US.PAL"][-1]["close"] == 10.0
    assert provider._daily_disk_mtime_ns == disk.stat().st_mtime_ns


def test_self_write_syncs_mtime_and_does_not_reparse(provider, tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    provider._daily_kline_cache = {"US.PAL": _bars(10.0)}
    provider._daily_kline_cache_time = {"US.PAL": time.time()}
    provider._daily_disk_dirty = True
    provider._daily_disk_save(force=True)
    assert provider._daily_disk_mtime_ns == disk.stat().st_mtime_ns
    assert provider._daily_disk_dirty is False
    calls = []
    monkeypatch.setattr(json, "load", lambda fh: calls.append(1) or json.loads(fh.read()))
    provider._daily_disk_next_probe = 0.0  # 强制经过探测；同 mtime 仍不得整读
    provider._daily_disk_load()
    assert calls == []


def test_router_time_normalization_does_not_mutate_shared_bars():
    router = MarketDataRouter(enable_futu_lv3=False)
    original = [{"time": "2026-11-27 00:00:00", "open": 1, "high": 2,
                 "low": 0.5, "close": 1.5, "volume": 1000, "turnover": 1500}]

    class _Futu:
        def get_daily_kline(self, symbol, count):
            return original

    router.futu = _Futu()
    out = router.get_daily_bars("US.PAL", count=1)
    assert out[0]["time"] == "2026-11-27"
    assert original[0]["time"] == "2026-11-27 00:00:00"
    assert out[0] is not original[0]
    router.close()
