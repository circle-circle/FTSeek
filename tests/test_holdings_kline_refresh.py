#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 持仓日K刷新契约测试 (DEB-20261208-sim-acceleration §9.3/§9.7, 用户 12-08「批准」).

钉住:
  1. 静态安全面: 零交易DB写/零下单/零推送/零 futu 直连 (router 间接路径除外)。
  2. 开关缺省 false ⇒ DISABLED 零访问; dry ⇒ 零 router/零 API。
  3. 刷新主路径: 逐标的 get_daily_bars + 末尾 force flush (短命进程尾部落盘根因修复)。
  4. 单票失败隔离 / router 初始化失败可见 / force flush 缺失降级可见。
  5. 持仓 SSOT = OPEN_SIM_SQL (含 closed-twin 排除), 标的去重。
  6. 产物 latest.json 原子覆盖; production_write=false / orders_placed=0 不变量。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts import holdings_kline_refresh as hkr  # noqa: E402


# ── 1. 静态安全面 ──────────────────────────────────────────────

def test_no_forbidden_tokens():
    src = (REPO / "scripts" / "holdings_kline_refresh.py").read_text(encoding="utf-8")
    for token in (
        "sqlite3.connect(", "INSERT INTO", "UPDATE trade_records", "DELETE FROM",
        "PLACE_ORDER", "NOTIFIER", "WEBHOOK", "import futu", "from futu",
        "OpenQuoteContext", "place_order", "submit_order",
    ):
        assert token not in src, f"违禁 token: {token}"


def test_trade_db_access_is_readonly_helper():
    """交易库唯一入口 = _open_ro (mode=ro + query_only), 不自建连接。"""
    src = (REPO / "scripts" / "holdings_kline_refresh.py").read_text(encoding="utf-8")
    assert "_open_ro" in src
    assert "sqlite3.connect(" not in src  # ro 语义由 _open_ro 统一持有, 本文件不自建连接


# ── 夹具 ──────────────────────────────────────────────────────

def _make_trade_db(path: Path, rows):
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE IF EXISTS trade_records")
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, quantity REAL,
            entry_price REAL, entry_time TEXT, decision_id TEXT,
            exit_time TEXT, exit_price REAL, realized_pnl REAL, pnl_net REAL,
            fees_est REAL, metadata_json TEXT, source_type TEXT,
            futu_order_id TEXT DEFAULT '', exit_reason TEXT DEFAULT '',
            trade_date TEXT DEFAULT '', trade_mode TEXT DEFAULT ''
        )
    """)
    for r in rows:
        conn.execute(
            "INSERT INTO trade_records (id,symbol,direction,quantity,entry_price,entry_time,"
            "decision_id,exit_time,exit_price,source_type,futu_order_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            r,
        )
    conn.commit()
    conn.close()


def _open_row(tid, sym, futu_id=""):
    return (tid, sym, "LONG", 10, 100.0, "2026-12-01T10:00:00-05:00",
            f"DA-{tid}", None, None, "PLAYBOOK_SIM", futu_id)


def _make_kline(path: Path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "symbols": entries}), encoding="utf-8")


class _FakeFutu:
    def __init__(self, on_flush=None):
        self.flush_calls = []
        self.on_flush = on_flush

    def _daily_disk_save(self, force=False):
        self.flush_calls.append(force)
        if self.on_flush:
            self.on_flush()


class _FakeRouter:
    def __init__(self, bars_by_sym=None, raise_for=(), with_futu=True, on_flush=None):
        self.bars_by_sym = bars_by_sym or {}
        self.raise_for = set(raise_for)
        self.calls = []
        self.closed = False
        self.futu = _FakeFutu(on_flush) if with_futu else None

    def get_daily_bars(self, symbol, count=30):
        self.calls.append((symbol, count))
        if symbol in self.raise_for:
            raise RuntimeError(f"boom {symbol}")
        return self.bars_by_sym.get(symbol)

    def close(self):
        self.closed = True


@pytest.fixture()
def env(tmp_path, monkeypatch):
    trade_db = tmp_path / "ftseek_us.db"
    kline = tmp_path / "cache" / "daily_kline_v1.json"
    out = tmp_path / "shadow" / "holdings_kline_refresh"
    _make_trade_db(trade_db, [_open_row(1, "US.AMZN"), _open_row(2, "US.ASML")])
    _make_kline(kline, {
        "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                    "fetched_at": 1796679044.0},
        "US.ASML": {"bars": [{"time": "2026-11-25 00:00:00", "close": 1300.0}],
                    "fetched_at": 1795784533.0},
    })
    monkeypatch.setenv(hkr.ENV_FLAG, "1")
    return {"trade_db": trade_db, "kline": kline, "out": out}


# ── 2. 开关与 dry ─────────────────────────────────────────────

def test_disabled_by_default_zero_access(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(hkr.ENV_FLAG, raising=False)
    monkeypatch.setattr(hkr.shadow_runtime, "env_flag", lambda name, **kw: False)
    monkeypatch.setattr(hkr, "_open_symbols", lambda *a: pytest.fail("DISABLED 不得读库"))
    rc = hkr.main(["--trade-db", str(tmp_path / "x.db"), "--output-dir", str(tmp_path / "o")])
    assert rc == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()


def test_dry_never_builds_router(env, monkeypatch):
    monkeypatch.setattr(hkr, "_build_router", lambda: pytest.fail("dry 不得建 router"))
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"], dry=True)
    assert report["status"] == "DRY"
    assert report["symbols"] == ["US.AMZN", "US.ASML"]
    assert report["cache_before"]["US.ASML"]["last_bar"] == "2026-11-25"
    assert report["cache_after"] == report["cache_before"]
    assert report["fetched"] == [] and report["flushed"] is False


def test_no_holdings_no_router(env, monkeypatch):
    _make_trade_db(env["trade_db"], [])
    monkeypatch.setattr(hkr, "_build_router", lambda: pytest.fail("无持仓不得建 router"))
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "NO_HOLDINGS"
    assert report["symbols_total"] == 0


# ── 3. 刷新主路径 ─────────────────────────────────────────────

def test_refresh_success_force_flushes_and_reads_back(env, monkeypatch):
    router = _FakeRouter(bars_by_sym={
        "US.AMZN": [{"time": "2026-12-07", "close": 255.0}] * 60,
        "US.ASML": [{"time": "2026-12-07", "close": 1350.0}] * 60,
    })
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    # 模拟 provider 落盘后的缓存 (force flush 的磁盘效果由 provider 既有路径负责,
    # 这里在 flush 钩子处把 ASML 写新, 验证脚本回读的是磁盘真值而非内存 bars)。
    orig_flush = router.futu._daily_disk_save

    def _flush_and_update(force=False):
        orig_flush(force=force)
        _make_kline(env["kline"], {
            "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                        "fetched_at": 1796700001.0},
            "US.ASML": {"bars": [{"time": "2026-12-07 00:00:00", "close": 1350.0}],
                        "fetched_at": 1796700000.0},
        })

    router.futu._daily_disk_save = _flush_and_update
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "OK"
    assert [c[0] for c in router.calls] == ["US.AMZN", "US.ASML"]
    assert all(c[1] == hkr.FETCH_COUNT for c in router.calls)
    assert router.futu.flush_calls == [True]  # force=True 一次, 非节流 inline
    assert report["flushed"] is True
    assert report["cache_before"]["US.ASML"]["last_bar"] == "2026-11-25"
    assert report["cache_after"]["US.ASML"]["last_bar"] == "2026-12-07"
    assert report["production_write"] is False and report["orders_placed"] == 0
    assert router.closed is True


def test_single_symbol_failure_isolated(env, monkeypatch):
    router = _FakeRouter(
        bars_by_sym={"US.AMZN": [{"time": "2026-12-07", "close": 255.0}]},
        raise_for=("US.ASML",),
        on_flush=lambda: _make_kline(env["kline"], {
            "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                        "fetched_at": 1796700001.0},
            "US.ASML": {"bars": [{"time": "2026-11-25 00:00:00", "close": 1300.0}],
                        "fetched_at": 1795784533.0},
        }),
    )
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "PARTIAL"
    assert len(report["fetched"]) == 1
    assert report["fetch_failed"][0]["symbol"] == "US.ASML"
    assert router.futu.flush_calls == [True]  # 部分失败仍 force flush 已成功部分
    assert router.closed is True


def test_all_fetch_failed_status_error(env, monkeypatch):
    router = _FakeRouter(raise_for=("US.AMZN", "US.ASML"))
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "ERROR"
    assert len(report["fetch_failed"]) == 2


def test_router_init_failure_visible(env, monkeypatch):
    def _boom():
        raise RuntimeError("opend down")
    monkeypatch.setattr(hkr, "_build_router", _boom)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "ERROR"
    assert any("router_init_failed" in e for e in report["errors"])


def test_force_flush_unavailable_degrades_visibly(env, monkeypatch):
    router = _FakeRouter(
        bars_by_sym={"US.AMZN": [{"time": "2026-12-07", "close": 255.0}],
                     "US.ASML": [{"time": "2026-12-07", "close": 1350.0}]},
        with_futu=False,
    )
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["flushed"] is False
    assert any("force_flush_unavailable" in e for e in report["errors"])
    # 无 flush ⇒ 回读无新增证据 ⇒ stale_cache_fallback, 不得计 fetched/OK。
    assert report["fetched"] == []
    assert len(report["stale_cache_fallback"]) == 2
    assert report["status"] == "ERROR"


# ── 4. 持仓 SSOT 与去重 ───────────────────────────────────────

def test_symbols_deduped(env, monkeypatch):
    _make_trade_db(env["trade_db"], [
        _open_row(1, "US.AMZN", "f1"), _open_row(2, "US.AMZN", "f2"),
        _open_row(3, "US.ASML", "f3"),
    ])
    router = _FakeRouter(bars_by_sym={
        "US.AMZN": [{"time": "2026-12-07", "close": 255.0}],
        "US.ASML": [{"time": "2026-12-07", "close": 1350.0}],
    })
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["symbols"] == ["US.AMZN", "US.ASML"]
    assert len(router.calls) == 2


def test_closed_twin_excluded_via_ssot(env):
    """closed-twin (同 futu_order_id 已平仓行) 的 open 壳不计入持仓 —— SSOT 语义钉死。"""
    _make_trade_db(env["trade_db"], [
        _open_row(1, "US.AMZN", "dup"),
        (2, "US.AMZN", "LONG", 10, 100.0, "2026-12-01T10:00:00-05:00",
         "DA-2", "2026-12-02T10:00:00-05:00", 105.0, "PLAYBOOK_SIM", "dup"),
        _open_row(3, "US.GOOG", "f3"),
    ])
    assert hkr._open_symbols(env["trade_db"]) == ["US.GOOG"]


def test_non_sim_source_excluded(env):
    _make_trade_db(env["trade_db"], [
        (1, "US.MU", "LONG", 10, 958.5, "2026-11-20T10:00:00-05:00",
         "", None, None, "MANUAL", ""),
        _open_row(2, "US.ASML"),
    ])
    assert hkr._open_symbols(env["trade_db"]) == ["US.ASML"]


# ── 5. 缓存回读健壮性 ─────────────────────────────────────────

def test_cache_state_missing_file(tmp_path):
    state = hkr._cache_state(tmp_path / "nope.json", ["US.ASML"])
    assert state["US.ASML"] == {"last_bar": None, "fetched_at": None,
                                "fetched_at_iso": None, "n_bars": 0}


def test_cache_state_corrupt_json(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json", encoding="utf-8")
    state = hkr._cache_state(p, ["US.ASML"])
    assert state["US.ASML"]["last_bar"] is None


def test_cache_state_missing_symbol(env):
    state = hkr._cache_state(env["kline"], ["US.NVDA"])
    assert state["US.NVDA"]["n_bars"] == 0


# ── 6. 产物与 main ────────────────────────────────────────────

def test_main_writes_latest_json_atomically(env, monkeypatch, capsys):
    state = {"n": 0}

    def _flush():
        state["n"] += 1
        _make_kline(env["kline"], {
            "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                        "fetched_at": 1796700000.0 + state["n"]},
            "US.ASML": {"bars": [{"time": "2026-12-07 00:00:00", "close": 1350.0}],
                        "fetched_at": 1796700000.0 + state["n"]},
        })

    router = _FakeRouter(bars_by_sym={
        "US.AMZN": [{"time": "2026-12-07", "close": 255.0}],
        "US.ASML": [{"time": "2026-12-07", "close": 1350.0}],
    }, on_flush=_flush)
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    pool = env["out"].parent / "pool.json"
    pool.parent.mkdir(parents=True, exist_ok=True)
    pool.write_text(json.dumps({"timestamp": "2026-12-10T00:00:00+00:00", "entries": [
        {"code": "US.AMZN", "source": "POSITION", "expires_at": None},
        {"code": "US.ASML", "source": "POSITION", "expires_at": None},
    ]}), encoding="utf-8")
    rc = hkr.main(["--trade-db", str(env["trade_db"]), "--kline", str(env["kline"]),
                   "--output-dir", str(env["out"]), "--active-pool", str(pool)])
    assert rc == 0
    latest = json.loads((env["out"] / "latest.json").read_text(encoding="utf-8"))
    assert latest["schema"] == hkr.SCHEMA
    assert latest["status"] == "OK"
    assert latest["production_write"] is False and latest["orders_placed"] == 0
    assert "OK" in capsys.readouterr().out
    # 幂等: 复跑覆盖同一路径, 不产生第二份产物
    rc = hkr.main(["--trade-db", str(env["trade_db"]), "--kline", str(env["kline"]),
                   "--output-dir", str(env["out"]), "--active-pool", str(pool)])
    assert rc == 0
    assert sorted(p.name for p in env["out"].iterdir()) == ["latest.json"]


def test_main_dry_writes_nothing(env, monkeypatch, capsys):
    monkeypatch.setattr(hkr, "_build_router", lambda: pytest.fail("dry 不得建 router"))
    rc = hkr.main(["--dry", "--trade-db", str(env["trade_db"]), "--kline", str(env["kline"]),
                   "--output-dir", str(env["out"]),
                   "--active-pool", str(env["out"].parent / "missing_pool.json")])
    assert rc == 0
    assert "DRY" in capsys.readouterr().out
    assert not env["out"].exists()


def test_unreadable_active_pool_is_not_ok(env, monkeypatch):
    """POSITION/MANUAL 扩围源坏掉时，即使持仓刷新成功也必须 PARTIAL。"""
    router = _FakeRouter(
        bars_by_sym={"US.AMZN": [{"time": "2026-12-07", "close": 255.0}]},
        on_flush=lambda: _make_kline(env["kline"], {
            "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                        "fetched_at": 1796700001.0}}),
    )
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(
        env["trade_db"], env["kline"],
        pool_path=env["out"].parent / "missing_pool.json")
    assert report["status"] == "PARTIAL"
    assert any("active_pool_unreadable" in e for e in report["errors"])


# ── 7. 回读证据 / stale cache fallback / 活池 cohort (2026-12-10) ──

def test_stale_cache_fallback_is_not_fetched_or_ok(env, monkeypatch):
    """provider quota 回退旧缓存 (磁盘无新证据) 不得计 fetched/OK (PDD 12-07 复现)。"""
    _make_trade_db(env["trade_db"], [_open_row(1, "US.AMZN")])
    router = _FakeRouter(bars_by_sym={
        "US.AMZN": [{"time": "2026-12-07", "close": 255.0}]})  # 无 flush 更新
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["fetched"] == []
    assert [x["symbol"] for x in report["stale_cache_fallback"]] == ["US.AMZN"]
    assert report["stale_cache_fallback"][0]["evidence"] == "no_new_evidence"
    assert report["status"] == "ERROR"


def test_fetched_at_advance_counts_as_evidence(env, monkeypatch):
    """last_bar 未变但 fetched_at 前进 ⇒ 有新增证据, 计 fetched/OK。"""
    _make_trade_db(env["trade_db"], [_open_row(1, "US.AMZN")])
    router = _FakeRouter(
        bars_by_sym={"US.AMZN": [{"time": "2026-12-07", "close": 255.0}]},
        on_flush=lambda: _make_kline(env["kline"], {
            "US.AMZN": {"bars": [{"time": "2026-12-07 00:00:00", "close": 255.0}],
                        "fetched_at": 1796700001.0}}),
    )
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["status"] == "OK"
    assert report["stale_cache_fallback"] == []
    assert report["fetched"][0]["evidence"] == "advanced_fetched_at"


def test_active_pool_position_manual_refreshed_scan_excluded(env, monkeypatch):
    """活池 POSITION+MANUAL 纳入 provider cache 刷新; SCAN 不纳入 (隔离临时池)。"""
    pool = env["out"].parent / "pool.json"
    pool.parent.mkdir(parents=True, exist_ok=True)
    pool.write_text(json.dumps({"timestamp": "2026-12-10T00:00:00+00:00", "entries": [
        {"code": "US.AMZN", "source": "POSITION", "expires_at": None},
        {"code": "US.NVDA", "source": "MANUAL", "expires_at": None},
        {"code": "US.SCN1", "source": "SCAN", "expires_at": "2099-01-01T00:00:00+00:00"},
    ]}), encoding="utf-8")
    syms = ("US.AMZN", "US.ASML", "US.NVDA")
    router = _FakeRouter(
        bars_by_sym={s: [{"time": "2026-12-07", "close": 1.0}] for s in syms},
        on_flush=lambda: _make_kline(env["kline"], {
            s: {"bars": [{"time": "2026-12-07 00:00:00", "close": 1.0}],
                "fetched_at": 1796700001.0} for s in syms}),
    )
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"], pool_path=pool)
    assert report["symbols_active_pool"] == ["US.AMZN", "US.NVDA"]  # SCAN 被 rank 过滤
    assert [c[0] for c in router.calls] == ["US.AMZN", "US.ASML", "US.NVDA"]
    assert "US.SCN1" not in [c[0] for c in router.calls]
    assert report["status"] == "OK"


def test_active_pool_none_is_isolated(env, monkeypatch):
    """函数直调默认 pool_path=None ⇒ 不读真实活池 (hermetic)。"""
    router = _FakeRouter(bars_by_sym={
        "US.AMZN": [{"time": "2026-12-07", "close": 255.0}]})
    monkeypatch.setattr(hkr, "_build_router", lambda: router)
    report = hkr.refresh_holdings_kline(env["trade_db"], env["kline"])
    assert report["symbols_active_pool"] == []
    assert report["active_pool_error"] is None
    assert [c[0] for c in router.calls] == ["US.AMZN", "US.ASML"]
