"""日 K delta-sidecar：parent 快进、全量回退与坏分片重试契约。"""
import json

import app.data.daily_kline_delta as delta
import app.data.futu_lv3_provider as fp
from app.data.daily_kline_shared import reset_daily_disk_states
from app.data.futu_lv3_provider import FutuLV3Provider


def _bars(close):
    return [{"time": "2026-12-11 00:00:00", "open": close, "high": close + 1,
             "low": close - 1, "close": close, "volume": 1000, "turnover": close * 1000}]


def _setup(tmp_path, monkeypatch):
    disk = tmp_path / "daily.json"
    monkeypatch.setattr(fp, "_DAILY_DISK_PATH", str(disk))
    monkeypatch.setattr(fp, "_session_final_bar", lambda *_args: True)
    monkeypatch.setenv("DAILY_KLINE_DELTA_SIDECAR", "1")
    provider = FutuLV3Provider(host="127.0.0.1", port=1)
    provider._daily_kline_cache = {"US.A": _bars(10), "US.B": _bars(30)}
    provider._daily_kline_cache_time = {"US.A": 100.0, "US.B": 300.0}
    provider._daily_disk_dirty = True
    provider._daily_disk_save(force=True)
    return disk, provider


def test_parent_fast_forward_reads_only_delta_shards(tmp_path, monkeypatch):
    disk, provider = _setup(tmp_path, monkeypatch)
    state = provider._daily_state()
    old_base = state.delta_base_mtime_ns
    old_v1_mtime = provider._daily_disk_mtime_ns

    provider._daily_kline_cache["US.A"] = _bars(20)
    provider._daily_kline_cache["US.C"] = _bars(50)
    provider._daily_kline_cache_time.update({"US.A": 200.0, "US.C": 400.0})
    provider._daily_disk_dirty = True
    provider._daily_disk_save(force=True)
    new_base = state.delta_base_mtime_ns
    assert new_base != old_base

    # 模拟另一个仍停在旧基线的进程，而非复用写者刚更新的对象图。
    state.delta_base_mtime_ns = old_base
    provider._daily_disk_mtime_ns = old_v1_mtime
    state.delta_hashes = {}
    provider._daily_kline_cache["US.A"] = _bars(10)
    provider._daily_kline_cache_time["US.A"] = 100.0
    provider._daily_kline_cache.pop("US.C")
    provider._daily_kline_cache_time.pop("US.C", None)
    provider._daily_disk_next_probe = 0.0

    def forbidden_full_load(_fh):
        raise AssertionError("parent fast-forward must not parse full v1")

    monkeypatch.setattr(json, "load", forbidden_full_load)
    provider._daily_disk_load()
    assert provider._daily_kline_cache["US.A"][-1]["close"] == 20
    assert provider._daily_kline_cache["US.C"][-1]["close"] == 50
    assert state.delta_base_mtime_ns == new_base
    assert 0 < state.delta_parsed_bytes < disk.stat().st_size

    # v1 本身仍包含全部最新标的，旧读者不需要理解 delta。
    payload = json.loads(disk.read_text())
    assert set(payload["symbols"]) == {"US.A", "US.B", "US.C"}
    assert payload["symbols"]["US.C"]["bars"][-1]["close"] == 50


def test_restart_or_missed_generation_falls_back_to_full_v1(tmp_path, monkeypatch):
    disk, provider = _setup(tmp_path, monkeypatch)
    reset_daily_disk_states()
    fresh = FutuLV3Provider(host="127.0.0.1", port=1)
    calls = []
    original = json.load
    monkeypatch.setattr(json, "load", lambda fh: calls.append(1) or original(fh))
    fresh._daily_disk_load()
    assert len(calls) == 1
    assert fresh._daily_kline_cache["US.A"][-1]["close"] == 10
    assert fresh._daily_state().delta_base_mtime_ns == delta.current_manifest(str(disk))["base"]["mtime_ns"]


def test_bad_shard_is_retried_without_advancing_hash(tmp_path, monkeypatch):
    disk, provider = _setup(tmp_path, monkeypatch)
    provider._daily_kline_cache["US.A"] = _bars(20)
    provider._daily_kline_cache_time["US.A"] = 200.0
    provider._daily_disk_dirty = True
    provider._daily_disk_save(force=True)
    manifest = delta.current_manifest(str(disk))
    shard = disk.with_name(disk.name + ".delta") / manifest["symbols"]["US.A"]["file"]
    raw = shard.read_bytes()
    shard.unlink()

    entries, hashes, _ = delta.read_changed(str(disk), manifest, {})
    assert "US.A" not in entries and "US.A" not in hashes
    shard.write_bytes(raw)
    entries, hashes, _ = delta.read_changed(str(disk), manifest, {})
    assert entries["US.A"]["bars"][-1]["close"] == 20
    assert hashes["US.A"] == manifest["symbols"]["US.A"]["sha256"]
