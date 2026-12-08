"""批次4c (2026-12-04) 审计 #15: 保本减半影子 D 节方法学修复回归.

修前反例 (/tmp/recheck_20261204/repro15_breakeven_d.py, bug_reproduced=True):
  ① 事后筛选: D 只收最终 exit_reason==SL_BREAKEVEN 的仓, 排除同样武装过、
     后来锁盈退出的仓 (其 delta 可能为负) → 系统性高估减半增益;
  ② 时间穿越: 武装扫描无 exit_dt 上界, 10:05 已平仓却用 10:10 报价算 +37.5.

修后契约:
  - 候选 = era 内全部有效仓 (不按最终退出原因挑仓);
  - 武装点必须落在 [entry_dt, exit_dt] 持仓区间内;
  - n_candidates/n_armed 一起呈报武装覆盖率;
  - D 翻正判据 (prospective n>=30 ∧ cons mean>0 ∧ day_t>2 ∧ excl_top3>0) 冻结不变.

全部夹具走临时 SQLite + 临时 bar 文件, 不触生产数据.
"""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3

import pytest

import scripts.breakeven_shadow_settle as bs

DAY = "2026-11-20"  # > BE04_ERA_START(2026-08-18), era 内


def _mk_bars(tmp_path, day, switch_hhmm, low_px, high_px):
    """09:30–10:25 每分钟一根; switch 时刻起 close 从 low_px 切到 high_px."""
    bars = []
    sw_h, sw_m = switch_hhmm
    for minute in range(9 * 60 + 30, 10 * 60 + 26):
        hh, mm = divmod(minute, 60)
        ts = f"{day} {hh:02d}:{mm:02d}:00"
        close = low_px if (hh, mm) < (sw_h, sw_m) else high_px
        bars.append([ts, close, close, close, close, 1000])
    p = tmp_path / "data" / "replay_bars_1m" / "US_BEKO.json"
    p.write_text(json.dumps(bars))


def _run_d(tmp_path, monkeypatch, rows, day=DAY, switch=(10, 10),
           low_px=100.2, high_px=100.8):
    data = tmp_path / "data"
    for sub in ("", "replay_bars_1m", "replay_bars"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    db = tmp_path / "fixture.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
        exit_price REAL, quantity REAL, realized_pnl REAL, fees_est REAL,
        pnl_net REAL, pnl_pct REAL, exit_reason TEXT, entry_time TEXT,
        exit_time TEXT, mfe_pct REAL, metadata_json TEXT)""")
    for r in rows:
        conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    (data / "breakeven_shadow.jsonl").write_text("")  # B/C 节无条件打开
    _mk_bars(tmp_path, day, switch, low_px, high_px)
    monkeypatch.setattr(bs, "DB", db)
    monkeypatch.setattr(bs, "DATA", data)
    monkeypatch.setattr(bs, "BARS_1M", data / "replay_bars_1m")
    monkeypatch.setattr(bs, "BARS_DAY", data / "replay_bars")
    bs.BAD_BARS.clear()
    bs.BAD_META.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        bs.main()
    out = json.loads((data / "breakeven_shadow_settlement.json").read_text())
    return out["D"]


def _trade(tid, reason, exit_hhmm, exit_px, direction="LONG", day=DAY,
           entry=100.0, qty=100, realized=5.0, fees=4.0, net=1.0):
    net_pct = (net / (entry * qty) * 100
               if net is not None and entry > 0 and qty > 0 else None)
    return (tid, "US.BEKO", direction, entry, exit_px, qty, realized, fees, net,
            net_pct, reason, f"{day}T09:35:00", f"{day}T{exit_hhmm}:00", 0.9, "{}")


@pytest.fixture()
def repro15_rows():
    """repro15 原夹具: trade1 10:05 保本平; trade2 10:20 锁盈平; 10:10 才武装."""
    return [
        _trade(1, "SL_BREAKEVEN", "10:05", 100.05, realized=5.0, net=1.0),
        _trade(2, "SL_TRAIL_LOCK", "10:20", 100.9, realized=90.0, net=86.0),
    ]


def test_no_time_travel_post_exit_bar_not_used(tmp_path, monkeypatch, repro15_rows):
    """10:05 已平的 trade1 不得用 10:10 报价武装 → 不产生配对."""
    d = _run_d(tmp_path, monkeypatch, repro15_rows)
    assert all(p["trade_id"] != 1 for p in d["pairs"])
    for p in d["pairs"]:
        assert p["arm_ts"] <= f"{DAY} 10:20:00"  # 不得晚于该仓平仓时刻


def test_no_post_hoc_selection_lock_exit_included(tmp_path, monkeypatch, repro15_rows):
    """同样武装过但锁盈退出的 trade2 必须纳入, delta=(100.8-100.9)*50=-5.0."""
    d = _run_d(tmp_path, monkeypatch, repro15_rows)
    p2 = next(p for p in d["pairs"] if p["trade_id"] == 2)
    assert p2["arm_ts"] == f"{DAY} 10:10:00"
    assert p2["delta_usd"] == pytest.approx(-5.0)
    assert d["n_pairs"] == 1


def test_candidates_count_all_era_trades_and_armed(tmp_path, monkeypatch, repro15_rows):
    """n_candidates=era 内全部有效仓(2), n_armed=持仓期内武装过的仓(1)."""
    d = _run_d(tmp_path, monkeypatch, repro15_rows)
    assert d["n_candidates"] == 2
    assert d["n_armed"] == 1
    assert d["n_armed"] == d["n_pairs"]


def test_legit_be_arm_within_window_still_positive(tmp_path, monkeypatch):
    """合法 BE 案例不受影响: 09:50 武装(持仓内), 10:05 保本平 → +37.5."""
    rows = [_trade(1, "SL_BREAKEVEN", "10:05", 100.05)]
    d = _run_d(tmp_path, monkeypatch, rows, switch=(9, 50))
    p1 = next(p for p in d["pairs"] if p["trade_id"] == 1)
    assert p1["arm_ts"] == f"{DAY} 09:50:00"
    assert p1["delta_usd"] == pytest.approx(37.5)
    assert p1["delta_cons_usd"] < p1["delta_usd"]  # 保守口径扣滑点+二次费


def test_pre_era_trades_excluded(tmp_path, monkeypatch):
    """era(2026-08-18) 前的仓不进候选 (旧 0.5 基线时期, 不可混入)."""
    old_day = "2026-08-17"
    rows = [_trade(1, "SL_BREAKEVEN", "10:05", 100.05, day=old_day)]
    d = _run_d(tmp_path, monkeypatch, rows, day=old_day, switch=(9, 50))
    assert d["n_candidates"] == 0
    assert d["n_pairs"] == 0


def test_invalid_trades_excluded_from_candidates(tmp_path, monkeypatch):
    """entry/qty/exit 非正值的仓不计入候选."""
    rows = [
        _trade(1, "SL_BREAKEVEN", "10:05", 100.05, entry=0.0),
        _trade(2, "SL_TRAIL_LOCK", "10:20", 100.9, qty=0),
    ]
    d = _run_d(tmp_path, monkeypatch, rows)
    assert d["n_candidates"] == 0
    assert d["n_pairs"] == 0


def test_short_direction_arm_and_delta_sign(tmp_path, monkeypatch):
    """SHORT: 价格下穿 0.4% 武装; 武装后回升出场 → 减半为正增益."""
    rows = [_trade(1, "SL_TRAIL_LOCK", "10:20", 99.5, direction="SHORT",
                   realized=50.0, net=46.0)]
    d = _run_d(tmp_path, monkeypatch, rows, low_px=100.2, high_px=99.2)
    p1 = next(p for p in d["pairs"] if p["trade_id"] == 1)
    assert p1["arm_ts"] == f"{DAY} 10:10:00"
    # (99.2-99.5)*50*(-1) = +15.0
    assert p1["delta_usd"] == pytest.approx(15.0)


def test_flip_criteria_frozen_and_keep_sampling(tmp_path, monkeypatch, repro15_rows):
    """D 翻正判据冻结不变; 小样本只报 KEEP_SAMPLING (设计-only, 不自动翻)."""
    d = _run_d(tmp_path, monkeypatch, repro15_rows)
    assert d["flip_criteria"] == (
        "prospective n>=30 AND conservative mean_delta>0 AND day_clustered_t>2 "
        "AND mean_excl_top3>0; historical sample only hypothesis-generating")
    assert d["flip_verdict"] == "KEEP_SAMPLING"
    assert "no post-hoc SL_BREAKEVEN selection" in d["caveats"]


# ── 2026-12-08 复查批: 缺费不填零 (对齐 EXT 结算器审计 #12 口径) ──────────────

def test_net_unknown_excluded_not_gross_as_net(tmp_path, monkeypatch):
    """pnl_net 与 fees_est 双缺 ⇒ 剔出判据单列, 不得以毛额(realized)冒净额."""
    rows = [_trade(1, "SL_TRAIL_LOCK", "10:20", 100.9, realized=90.0,
                   fees=None, net=None)]
    d = _run_d(tmp_path, monkeypatch, rows)
    assert d["n_pairs"] == 0
    assert d["n_candidates"] == 1  # 候选计数仍含, 覆盖缺口可见
    assert d["net_unknown_excluded"]["n"] == 1
    assert d["net_unknown_excluded"]["trades"][0]["trade_id"] == 1
    assert "net-unknown rows" in d["caveats"]


def test_pnl_net_present_fees_missing_still_included(tmp_path, monkeypatch):
    """pnl_net 已知 ⇒ 净额可算, fees_est 缺不影响入判据."""
    rows = [_trade(1, "SL_TRAIL_LOCK", "10:20", 100.9, realized=90.0,
                   fees=None, net=86.0)]
    d = _run_d(tmp_path, monkeypatch, rows)
    assert d["n_pairs"] == 1
    assert d["net_unknown_excluded"]["n"] == 0
    p1 = d["pairs"][0]
    assert p1["actual_net_usd"] == pytest.approx(86.0)


def test_fees_present_pnl_net_missing_still_included(tmp_path, monkeypatch):
    """pnl_net 缺但 fees_est 已知 ⇒ realized−fees 可算, 入判据."""
    rows = [_trade(1, "SL_TRAIL_LOCK", "10:20", 100.9, realized=90.0,
                   fees=4.0, net=None)]
    d = _run_d(tmp_path, monkeypatch, rows)
    assert d["n_pairs"] == 1
    assert d["net_unknown_excluded"]["n"] == 0
    assert d["pairs"][0]["actual_net_usd"] == pytest.approx(86.0)
