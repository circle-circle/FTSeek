"""be_half 结算器提速批 (2026-12-10, DEB-20261210-netcap-speedup §5.1 S1) 缓存等价回归.

kimi 审查反例钉死:
  ① 非字符串 ts ∧ day=None: 原版短路返回全史 (不触 ts 切片), 缓存版不得误走兜底;
  ② 非字符串 ts ∧ day 给定: 原版 any() 抛错→哨兵+兜底, 缓存版逐次调用重放哨兵;
  ③ 不可哈希 symbol (list): match_trade 原版线扫全不命中→None, 分组索引不得 TypeError。
另覆盖: 坏全史 JSON/缺日兜底/<180 根闸/哨兵逐次重放计数。
对拍方式: importlib 同载 HEAD 原版与工作区优化版, 同夹具逐次调用比返回值+BAD_BARS。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "breakeven_shadow_settle.py"
# 提速批前基线钉死 (kimi 复审要求: 用 HEAD 会在提交后退化为自对拍)。
# e33965aad 的该脚本版本 == 提速前原版 (20e17147a 后未再改动)。
ORIG_SHA = "e33965aad020cc80214a330af99240474806b9de"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def orig_mod(tmp_path_factory):
    p = tmp_path_factory.mktemp("orig") / "orig_settle.py"
    p.write_text(subprocess.run(
        ["git", "show", f"{ORIG_SHA}:scripts/breakeven_shadow_settle.py"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    return _load("orig_settle", p)


@pytest.fixture()
def mods(orig_mod, tmp_path, monkeypatch):
    new = _load("new_settle", SCRIPT)
    data = tmp_path / "data"
    (data / "replay_bars_1m").mkdir(parents=True)
    (data / "replay_bars").mkdir(parents=True)
    for m in (orig_mod, new):
        monkeypatch.setattr(m, "BARS_1M", data / "replay_bars_1m")
        monkeypatch.setattr(m, "BARS_DAY", data / "replay_bars")
        m.BAD_BARS.clear()
        m._FULL_CACHE.clear() if hasattr(m, "_FULL_CACHE") else None
        m._DAY_FILE_CACHE.clear() if hasattr(m, "_DAY_FILE_CACHE") else None
    return orig_mod, new, data


def _day_bars(day, close, n=200):
    return [[f"{day} 09:{i // 60:02d}:{i % 60:02d}:00", close, close, close, close, 1000]
            for i in range(n)]


def _call_both(mods, sym, day, times=3):
    orig, new, _ = mods
    o_out = [orig.load_bars(sym, day) for _ in range(times)]
    n_out = [new.load_bars(sym, day) for _ in range(times)]
    assert o_out == n_out
    assert orig.BAD_BARS == new.BAD_BARS
    return o_out[-1]


def test_non_string_ts_day_none_returns_full_history(mods):
    _, _, data = mods
    bars = _day_bars("2026-11-20", 100.0)
    bars[5][0] = 12345  # 非字符串 ts
    (data / "replay_bars_1m" / "US_X.json").write_text(json.dumps(bars))
    (data / "replay_bars" / "US_X_2026-11-20.json").write_text(
        json.dumps(_day_bars("2026-11-20", 200.0)))
    out = _call_both(mods, "US.X", None)
    assert out is not None and out[0][1] == 100.0  # 全史, 非兜底 200


def test_non_string_ts_day_given_replays_sentinel_and_fallback(mods):
    _, _, data = mods
    bars = _day_bars("2026-11-20", 100.0)
    bars[0][0] = 12345  # 首根即坏: 原 any() 无短路 True 可避, 必抛错→哨兵+兜底
    (data / "replay_bars_1m" / "US_X.json").write_text(json.dumps(bars))
    (data / "replay_bars" / "US_X_2026-11-20.json").write_text(
        json.dumps(_day_bars("2026-11-20", 200.0)))
    out = _call_both(mods, "US.X", "2026-11-20", times=3)
    assert out[0][1] == 200.0  # 兜底
    orig, new, _ = mods
    assert len(orig.BAD_BARS) == 3  # 逐次调用重放


def test_non_string_ts_after_matching_day_short_circuits_no_sentinel(mods):
    _, _, data = mods
    bars = _day_bars("2026-11-20", 100.0)
    bars[5][0] = 12345  # 匹配日在坏 ts 之前: 原 any() 短路 True → 全史返回, 不记哨兵
    (data / "replay_bars_1m" / "US_X.json").write_text(json.dumps(bars))
    (data / "replay_bars" / "US_X_2026-11-20.json").write_text(
        json.dumps(_day_bars("2026-11-20", 200.0)))
    out = _call_both(mods, "US.X", "2026-11-20", times=3)
    assert out is not None and out[0][1] == 100.0
    orig, _, _ = mods
    assert orig.BAD_BARS == []


def test_bad_full_history_json_falls_back_with_sentinel(mods):
    _, _, data = mods
    (data / "replay_bars_1m" / "US_X.json").write_text("{bad json")
    (data / "replay_bars" / "US_X_2026-11-20.json").write_text(
        json.dumps(_day_bars("2026-11-20", 200.0)))
    out = _call_both(mods, "US.X", "2026-11-20", times=2)
    assert out[0][1] == 200.0
    orig, _, _ = mods
    assert len(orig.BAD_BARS) == 2


def test_missing_day_falls_back_and_short_day_file_gated(mods):
    _, _, data = mods
    (data / "replay_bars_1m" / "US_X.json").write_text(
        json.dumps(_day_bars("2026-11-19", 100.0)))
    (data / "replay_bars" / "US_X_2026-11-20.json").write_text(
        json.dumps(_day_bars("2026-11-20", 200.0, n=100)))  # <180 根闸
    assert _call_both(mods, "US.X", "2026-11-20") is None
    orig, _, _ = mods
    assert orig.BAD_BARS == []  # 根数闸不记哨兵 (原行为)


def test_unhashable_symbol_match_trade_returns_none_not_typeerror(mods, tmp_path, monkeypatch):
    orig, new, data = mods
    import contextlib, io, sqlite3
    db = tmp_path / "f.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
        exit_price REAL, quantity REAL, realized_pnl REAL, fees_est REAL,
        pnl_net REAL, pnl_pct REAL, exit_reason TEXT, entry_time TEXT,
        exit_time TEXT, mfe_pct REAL, metadata_json TEXT)""")
    conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (1, "US.A", "LONG", 100.0, 101.0, 10, 10.0, 4.0, 6.0, 0.6,
                  "TP", "2026-11-20T09:40:00", "2026-11-20T10:00:00", 0.9, "{}"))
    conn.commit(); conn.close()
    rec_bad = {"variant": "B_buffer_exit", "symbol": ["US.A"], "direction": "LONG",
               "entry_price": 100.0, "ts": "2026-11-20T09:50:00-05:00", "shadow_exit_price": 100.5}
    rec_ok = dict(rec_bad, symbol="US.A")
    (data / "breakeven_shadow.jsonl").write_text(
        json.dumps(rec_bad) + "\n" + json.dumps(rec_ok) + "\n")
    outs = []
    for m in (orig, new):
        monkeypatch.setattr(m, "DB", db)
        monkeypatch.setattr(m, "DATA", data)
        m.BAD_BARS.clear(); m.BAD_META.clear()
        if hasattr(m, "_FULL_CACHE"):
            m._FULL_CACHE.clear(); m._DAY_FILE_CACHE.clear(); m._DAY_INDEX.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            m.main()
        outs.append(json.loads((data / "breakeven_shadow_settlement.json").read_text()))
    assert outs[0]["B"]["n_unmatched"] == outs[1]["B"]["n_unmatched"] == 1
    assert [p["trade_id"] for p in outs[0]["B"]["pairs"]] == \
           [p["trade_id"] for p in outs[1]["B"]["pairs"]] == [1]