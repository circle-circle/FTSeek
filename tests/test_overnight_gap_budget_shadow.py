"""契约测试: scripts/overnight_gap_budget_shadow.py (B4, DEB-20261208-sim-acceleration §4 预注册).

覆盖: 开关 fail-closed / 分位与跳空度量 / 地板与兜底来源 / 预算减仓数学 /
逐夜结算 (多空方向+双腿成本+winner_miss) / 仅前瞻不回填 / 幂等 / 死线停采不停结算 /
权益缺失 fail-closed / dry 零写 / 零生产写静态扫描 / 预注册常量钉死。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from scripts import overnight_gap_budget_shadow as b4
from scripts.ext_event_risk_shadow import _open_ro


def _mk_trade_db(path: Path, equity: float | None = 10000.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.execute(
        """CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, quantity REAL,
            entry_price REAL, entry_time TEXT, exit_time TEXT, exit_price REAL,
            realized_pnl REAL, pnl_net REAL, fees_est REAL, metadata_json TEXT,
            source_type TEXT, decision_id TEXT, futu_order_id TEXT DEFAULT '',
            trade_date TEXT, trade_mode TEXT, exit_reason TEXT)"""
    )
    conn.execute(
        "CREATE TABLE capital_state (id INTEGER PRIMARY KEY, trade_env INTEGER, current_equity REAL)")
    if equity is not None:
        conn.execute("INSERT INTO capital_state (id, trade_env, current_equity) VALUES (1, 1, ?)",
                     (equity,))
    conn.commit()
    return conn


def _ins_open(conn, tid=1, symbol="US.AMZN", qty=10, direction="LONG", entry=100.0,
              decision_id="DA-test"):
    conn.execute(
        "INSERT INTO trade_records (id,symbol,direction,quantity,entry_price,entry_time,"
        "exit_time,exit_price,realized_pnl,pnl_net,fees_est,metadata_json,source_type,"
        "decision_id,futu_order_id,trade_date,trade_mode,exit_reason)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, symbol, direction, qty, entry, "2026-12-02T10:00:00-05:00",
         None, None, None, None, None, "{}", "PLAYBOOK_SIM", decision_id, "",
         "2026-12-02", "SIM", None),
    )
    conn.commit()


def _bars(n: int, end_date: str = "2026-12-07", close: float = 100.0, gap: float = 0.05):
    """n 根日K, 相邻 |open/prev_close−1| 恒为 gap (首根无 gap)。"""
    end = date.fromisoformat(end_date)
    out = []
    for i in range(n):
        d = (end - timedelta(days=n - 1 - i)).isoformat()
        out.append({"time": f"{d} 00:00:00",
                    "open": close * (1 + gap) if i else close, "close": close})
    return out


def _kline(tmp_path: Path, symbols: dict) -> Path:
    p = tmp_path / "k.json"
    p.write_text(json.dumps({"symbols": symbols}), encoding="utf-8")
    return p


def _argv(tmp_path: Path, trade_db: Path, kline: Path, as_of: str, *extra) -> list:
    return ["--trade-db", str(trade_db), "--kline", str(kline),
            "--output-dir", str(tmp_path / "out"), "--as-of", as_of, *extra]


# --- 开关 fail-closed ---

def test_flag_off_disabled_zero_access(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(b4.ENV_FLAG, "0")
    out = tmp_path / "out"
    rc = b4.main(["--output-dir", str(out), "--trade-db", str(tmp_path / "missing.db")])
    assert rc == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not out.exists()


def test_flag_unknown_value_fail_closed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(b4.ENV_FLAG, "banana")
    out = tmp_path / "out"
    assert b4.main(["--output-dir", str(out), "--trade-db", str(tmp_path / "missing.db")]) == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not out.exists()


# --- 度量纯函数 ---

def test_percentile_linear_interpolation():
    assert b4._percentile([], 0.99) is None
    assert b4._percentile([7.0], 0.99) == 7.0
    assert b4._percentile([1, 2, 3, 4], 0.5) == pytest.approx(2.5)
    assert b4._percentile([0.0, 0.1], 0.99) == pytest.approx(0.099)


def test_overnight_gaps_skip_bad_prices():
    bars = [
        {"time": "d1", "open": 100.0, "close": 100.0},
        {"time": "d2", "open": 105.0, "close": 100.0},   # gap 5%
        {"time": "d3", "open": None, "close": 100.0},     # 坏 open ⇒ 跳过且重置链
        {"time": "d4", "open": 90.0, "close": 100.0},     # prev_close 被重置 ⇒ 无 gap
        {"time": "d5", "open": 95.0, "close": 100.0},     # gap 5%
        {"time": "d6", "open": 95.0, "close": 0.0},       # open 对 d5 close 仍有效 ⇒ gap 5%; 坏 close 重置链
        {"time": "d7", "open": 95.0, "close": 100.0},     # prev_close 被重置 ⇒ 无 gap
    ]
    gaps = b4.overnight_gaps(bars)
    assert len(gaps) == 3 and all(abs(g - 0.05) < 1e-9 for g in gaps)


def test_resolve_gap_own_bars_and_floor():
    symbols = {"US.X": {"bars": _bars(61, gap=0.05)},
               "US.T": {"bars": _bars(61, gap=0.001)}}
    own = b4.resolve_gap(symbols, "US.X", None)
    assert own["gap_source"] == "own_bars" and own["gap_n_obs"] == 60
    assert own["gap_q99"] == pytest.approx(0.05)
    assert own["gap_q95"] == pytest.approx(0.05)
    floored = b4.resolve_gap(symbols, "US.T", None)
    assert floored["gap_source"] == "own_bars"
    assert floored["gap_q99"] == b4.GAP_FLOOR  # 0.1% 历史尾被 2% 地板抬升


def test_resolve_gap_lane_median_and_floor_only():
    symbols = {"US.A": {"bars": _bars(61, gap=0.01)},
               "US.B": {"bars": _bars(61, gap=0.03)},
               "US.NEW": {"bars": _bars(10, gap=0.04)}}
    med = b4.lane_median_q99(symbols)
    assert med == pytest.approx(0.02)  # median(0.01, 0.03); US.NEW n=9 不合格
    r = b4.resolve_gap(symbols, "US.NEW", med)
    assert r["gap_source"] == "lane_median" and r["gap_q99"] == pytest.approx(0.02)
    assert r["gap_q95"] == pytest.approx(0.04)  # q95 描述性, 不被地板抬升
    r2 = b4.resolve_gap(symbols, "US.NEW", None)
    assert r2["gap_source"] == "floor_only" and r2["gap_q99"] == b4.GAP_FLOOR
    assert b4.lane_median_q99({"US.NEW": {"bars": _bars(10)}}) is None


def test_budget_trim_math_real_numbers():
    # 12-08 活体口径: AMZN 21@255.26, q99=5.538%, 0.15%臂预算 $143.21 ⇒ 允许 10 减 11
    r = b4.budget_trim(21, 255.26, 0.05538, 143.21)
    assert r["allowed_qty"] == 10 and r["trim_qty"] == 11
    assert r["tail_risk_usd"] == pytest.approx(296.86, abs=0.01)
    r2 = b4.budget_trim(21, 255.26, 0.05538, 286.42)
    assert r2["allowed_qty"] == 20 and r2["trim_qty"] == 1


def test_budget_trim_zero_budget_or_price_keeps_all():
    for budget in (0.0, None, -5.0):
        r = b4.budget_trim(10, 100.0, 0.05, budget)
        assert r["allowed_qty"] == 10 and r["trim_qty"] == 0
    r = b4.budget_trim(10, 0.0, 0.05, 100.0)
    assert r["allowed_qty"] == 10 and r["trim_qty"] == 0


# --- 逐夜结算数学 ---

def _night(direction="LONG", qty=10, close=100.0, allowed=5, trim=5):
    return {"identity": "n1", "trade_id": 1, "symbol": "US.X", "direction": direction,
            "qty_actual": qty, "close_date": "2026-12-07", "close_price": close,
            "arms": {"0.0015": {"allowed_qty": allowed, "trim_qty": trim}}}


def test_settle_long_adverse_gap_delta_positive():
    s = b4.settle_night(_night(), "2026-12-08", 90.0)
    assert s["adverse_gap"] is True and s["actual_gap_pnl_usd"] == -100.0
    arm = s["arms"]["0.0015"]
    # delta_gross=(90-100)*(5-10)=+50; cost=5*100*10bps+5*90*10bps+2*1.99=4.93
    assert arm["delta_gross_usd"] == 50.0
    assert arm["cost_est_usd"] == pytest.approx(4.93)
    assert arm["delta_net_usd"] == pytest.approx(45.07)
    assert arm["winner_miss"] is False


def test_settle_long_favorable_gap_winner_miss():
    s = b4.settle_night(_night(), "2026-12-08", 110.0)
    arm = s["arms"]["0.0015"]
    assert s["adverse_gap"] is False
    assert arm["delta_gross_usd"] == -50.0
    assert arm["cost_est_usd"] == pytest.approx(5.03)
    assert arm["delta_net_usd"] == pytest.approx(-55.03)
    assert arm["winner_miss"] is True


def test_settle_short_sign_flips():
    s = b4.settle_night(_night(direction="SHORT"), "2026-12-08", 110.0)
    # SHORT 逢上涨为 adverse: actual=(110-100)*(-10)=-100; trimmed=-50 ⇒ delta +50
    assert s["adverse_gap"] is True and s["actual_gap_pnl_usd"] == -100.0
    assert s["arms"]["0.0015"]["delta_gross_usd"] == 50.0


def test_settle_no_trim_zero_cost_zero_delta():
    s = b4.settle_night(_night(allowed=10, trim=0), "2026-12-08", 90.0)
    arm = s["arms"]["0.0015"]
    assert arm["cost_est_usd"] == 0.0 and arm["delta_net_usd"] == 0.0
    assert arm["winner_miss"] is False


# --- run 集成: 仅前瞻 / 幂等 / 结算 / 死线 / fail-closed ---

def test_run_stale_cache_coverage_gap_no_backfill(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db"); _ins_open(tc); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-04")}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["counts"]["nights_new"] == 0
    assert latest["coverage_gaps"][0]["reason"] == "stale_cache"
    assert latest["coverage_gaps"][0]["last_bar_date"] == "2026-12-04"


def test_run_records_forward_only_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db"); _ins_open(tc); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-07")}})
    argv = _argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")
    assert b4.main(argv) == 0
    nights = (tmp_path / "out" / "nights.jsonl").read_text().strip().splitlines()
    assert len(nights) == 1
    night = json.loads(nights[0])
    assert night["close_date"] == "2026-12-07" and night["gap_source"] == "own_bars"
    # equity=10000: 0.15%臂=$15 ⇒ floor(15/5)=3 减 7; 0.30%臂=$30 ⇒ 6 减 4
    assert night["arms"]["0.0015"]["allowed_qty"] == 3
    assert night["arms"]["0.0015"]["trim_qty"] == 7
    assert night["arms"]["0.0030"]["allowed_qty"] == 6
    assert b4.main(argv) == 0  # 幂等
    assert len((tmp_path / "out" / "nights.jsonl").read_text().strip().splitlines()) == 1
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["production_write"] is False and latest["orders_placed"] == 0
    assert latest["counts"]["nights_total"] == 1 and latest["counts"]["nights_new"] == 0
    check = sqlite3.connect(str(tmp_path / "t.db"))
    assert check.execute("SELECT COUNT(*) FROM trade_records").fetchone()[0] == 1
    assert check.execute("SELECT exit_time FROM trade_records WHERE id=1").fetchone()[0] is None
    check.close()


def test_run_settlement_needs_next_bar_then_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db"); _ins_open(tc); tc.close()
    bars = _bars(61, end_date="2026-12-07")
    kline = _kline(tmp_path, {"US.AMZN": {"bars": bars}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")) == 0
    # 次日但缓存仍停在 12-07 ⇒ 不结算 (无 next bar), 也不回填新夜
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-08T21:40:00+00:00")) == 0
    assert not (tmp_path / "out" / "settlements.jsonl").exists()
    # 缓存出现 12-08 日K (open 90) ⇒ 结算
    bars.append({"time": "2026-12-08 00:00:00", "open": 90.0, "close": 88.0})
    kline = _kline(tmp_path, {"US.AMZN": {"bars": bars}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-08T21:40:00+00:00")) == 0
    settles = (tmp_path / "out" / "settlements.jsonl").read_text().strip().splitlines()
    assert len(settles) == 1
    s = json.loads(settles[0])
    assert s["next_bar_date"] == "2026-12-08" and s["adverse_gap"] is True
    # arm1: actual -100, trimmed -30 ⇒ gross +70; cost=7*100*.001+7*90*.001+3.98=5.31
    assert s["arms"]["0.0015"]["delta_net_usd"] == pytest.approx(64.69)
    assert s["arms"]["0.0030"]["delta_net_usd"] == pytest.approx(35.26)
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-08T21:40:00+00:00")) == 0
    assert len((tmp_path / "out" / "settlements.jsonl").read_text().strip().splitlines()) == 1
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["metrics"]["0.0015"]["settled_n"] == 1
    assert latest["metrics"]["0.0015"]["winner_miss_n"] == 0


def test_deadline_stops_new_nights_but_not_settlements(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db"); _ins_open(tc); tc.close()
    bars = _bars(61, end_date="2026-12-07")
    kline = _kline(tmp_path, {"US.AMZN": {"bars": bars}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")) == 0
    # 死线后: 即便缓存新鲜 (last bar == 今日 ET) 也不记新夜; 已记录夜照常结算
    bars.append({"time": "2026-12-08 00:00:00", "open": 90.0, "close": 88.0})
    bars.append({"time": "2027-02-01 00:00:00", "open": 90.0, "close": 88.0})
    kline = _kline(tmp_path, {"US.AMZN": {"bars": bars}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2027-02-01T21:40:00+00:00")) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["status"] == "DEADLINE_REACHED"
    assert latest["counts"]["nights_new"] == 0 and latest["counts"]["nights_total"] == 1
    assert latest["counts"]["settlements_new"] == 1  # 防右删失


def test_equity_missing_fail_closed_no_nights(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db", equity=None); _ins_open(tc); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-07")}})
    assert b4.main(_argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["status"] == "ERROR" and latest["counts"]["nights_new"] == 0
    assert any("current_equity" in e for e in latest["errors"])


def test_dry_run_zero_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db"); _ins_open(tc); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-07")}})
    argv = _argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00", "--dry")
    assert b4.main(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "dry" and payload["counts"]["nights_new"] == 1
    assert not (tmp_path / "out").exists()


def test_report_descriptive_exposure(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db", equity=95472.749); _ins_open(tc, qty=21); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-07",
                                                          close=255.26, gap=0.05538)}})
    argv = _argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00", "--report")
    assert b4.main(argv) == 0
    report = json.loads((tmp_path / "out" / "report.json").read_text())
    row = report["current_exposure_descriptive"][0]
    assert row["symbol"] == "US.AMZN" and row["gap_source"] == "own_bars"
    assert row["arms"]["0.0015"]["allowed_qty"] == 10
    assert report["production_write"] is False and report["orders_placed"] == 0
    assert not (tmp_path / "out" / "nights.jsonl").exists()  # report 不记夜


# --- 静态纪律与预注册常量 ---

def test_zero_production_write_static():
    src = Path(b4.__file__).read_text(encoding="utf-8")
    upper = src.upper()
    for forbidden in ("INSERT INTO", "UPDATE TRADE_RECORDS", "DELETE FROM", "PLACE_ORDER",
                      "NOTIFIER", "WEBHOOK"):
        assert forbidden not in upper, forbidden
    assert "sqlite3.connect(" not in src  # 只允许 _open_ro (mode=ro) 开库
    # 零券商调用: 不 import futu (缺数即 coverage_gap, 不请求历史K线; docstring 提及不算)
    assert "from futu" not in src and "import futu" not in src


def test_readonly_enforcement(tmp_path):
    conn = _mk_trade_db(tmp_path / "t.db")
    conn.close()
    ro = _open_ro(tmp_path / "t.db")
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO trade_records (id) VALUES (99)")
    ro.close()


def test_prereg_constants_frozen():
    assert b4.RULE_VERSION == "prereg-20261208-v1"
    assert b4.ARMS == (0.0015, 0.0030)
    assert b4.GAP_QUANTILE == 0.99 and b4.GAP_DESC_QUANTILE == 0.95
    assert b4.GAP_WINDOW_MAX == 252 and b4.GAP_MIN_BARS == 60
    assert b4.GAP_FLOOR == 0.02
    assert b4.SLIPPAGE_BPS == 10 and b4.FEE_FLOOR_USD == 1.99
    assert b4.SAMPLE_GATE_NIGHTS == 30 and b4.SAMPLE_GATE_ET_DAYS == 10
    assert b4.DEADLINE_ET == date(2027, 1, 31)
    assert b4.WINNER_MISS_MAX_RATE == pytest.approx(1.0 / 3.0)


def test_interpretation_guard_family_erratum():
    """12-08 勘误: 族名不副实 (无 gap 校验) + 本轴射程只覆盖真跳空段, 须随读数落盘可见。"""
    assert "无 gap 校验" in b4.INTERPRETATION_GUARD
    assert "entry-confirm/RFC-213" in b4.INTERPRETATION_GUARD
    assert "12-08 勘误" in (b4.__doc__ or "")
    # 勘误只改描述, 预注册判据常量由 test_prereg_constants_frozen 逐字锁死


def test_rfc225_canary_positions_do_not_contaminate_original_shadow(tmp_path, monkeypatch):
    monkeypatch.setenv(b4.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db")
    _ins_open(tc)
    tc.execute("UPDATE trade_records SET metadata_json=? WHERE id=1", (json.dumps({
        "overnight_gap_budget_canary": {"events": [{"intent_id": "partial-1"}]}
    }),))
    tc.commit(); tc.close()
    kline = _kline(tmp_path, {"US.AMZN": {"bars": _bars(61, end_date="2026-12-07")}})
    argv = _argv(tmp_path, tmp_path / "t.db", kline, "2026-12-07T21:40:00+00:00")
    assert b4.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["counts"]["nights_new"] == 0
    assert latest["coverage_gaps"][0]["reason"] == "sim_canary_separate_ledger_rfc225"
    assert b4.main([*argv, "--report"]) == 0
    report = json.loads((tmp_path / "out" / "report.json").read_text())
    row = report["current_exposure_descriptive"][0]
    assert row["canary_separate_rfc225"] is True and "arms" not in row
