"""B1 论点失效退出前瞻攒样结算器契约 (DEB-20261205-thesis-invalidation, 用户 12-08「同意」).

锁死:
  - 预注册常量冻结 (FORWARD_START/滑点/parity/样本门/判据文本);
  - era 分段: FORWARD_START 前的仓不入判据 cohort (12-05 历史配对不混算);
  - 缺费不填零: pnl_net 缺行剔出单列;
  - known_at = bar2 end + 1min, 不时间穿越;
  - FAILED_RECLAIM → 下一根 1m 开盘 +3bps 不利滑点; WAIT → SL 触碰或实际退出先到者;
  - parity > $0.02 计 FIDELITY_FAIL; 小样本 KEEP_SAMPLING;
  - 覆盖审计只读分类 (MAIN/NO_BAR/追价/其它)。
全部夹具走临时 SQLite + 临时 bar 文件, 不触生产数据。
"""
from __future__ import annotations

import json
import sqlite3

import pytest

import scripts.settle_thesis_invalidation_forward as sf
from app.execution.fee_model import estimate_round_trip

DAY = "2026-12-09"  # >= FORWARD_START
SYM = "US.TEST"


def _mk_bars(tmp_path, overrides=None):
    """09:31–10:30 分钟末标签 1m bar; 默认平盘 100.2 (WAIT), overrides 按分钟覆盖."""
    overrides = overrides or {}
    bars = []
    for minute in range(9 * 60 + 31, 10 * 60 + 31):
        hh, mm = divmod(minute, 60)
        o, h, l, c = overrides.get((hh, mm), (100.2, 100.3, 100.1, 100.2))
        bars.append([f"{DAY} {hh:02d}:{mm:02d}", o, h, l, c, 1000])
    d = tmp_path / "bars"
    d.mkdir(exist_ok=True)
    (d / "US_TEST.json").write_text(json.dumps(bars))
    return d


def _dead_overrides():
    ov = {}
    for m in range(9 * 60 + 41, 9 * 60 + 46):  # bar1: close 99 < pivot 100
        ov[(m // 60, m % 60)] = (99.2, 99.5, 98.8, 99.0)
    for m in range(9 * 60 + 46, 9 * 60 + 51):  # bar2: high 98.5 < 100, low 98 < bar1.low
        ov[(m // 60, m % 60)] = (98.4, 98.5, 98.0, 98.0)
    for m in range(9 * 60 + 51, 10 * 60 + 31):
        ov[(m // 60, m % 60)] = (98.0, 98.2, 97.8, 98.0)
    return ov


def _mk_db(tmp_path, trades, instr_pivot=100.0, psl=95.0):
    db = tmp_path / "fixture.db"
    if db.exists():
        db.unlink()
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE playbook_instructions (
        id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT,
        raw_instruction_json TEXT)""")
    conn.execute("INSERT INTO playbook_instructions VALUES (1,?,?,?,?)",
                 (DAY, SYM, "LONG", json.dumps({
                     "entry_archetype": "PULLBACK_LIMIT",
                     "confirmation": {"price_level": instr_pivot},
                     "planned_stop_loss": psl})))
    conn.execute("""CREATE TABLE trade_records (
        id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
        entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
        quantity REAL, pnl_net REAL, realized_pnl REAL, fees_est REAL,
        exit_reason TEXT, metadata_json TEXT, data_quality TEXT, source_type TEXT)""")
    for t in trades:
        conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", t)
    conn.commit()
    conn.close()
    return db


def _trade(tid=1, day=DAY, exit_px=97.0, exit_hhmm="10:20", qty=100.0,
           fill=100.0, net="auto", archetype_pid=1):
    fees = estimate_round_trip(qty, fill, exit_px, "LONG", day, day)["total"]
    gross = (exit_px - fill) * qty
    pnl_net = (gross - fees) if net == "auto" else net
    md = json.dumps({"playbook_instruction_id": archetype_pid})
    return (tid, day, SYM, "LONG", f"{day}T09:36:00", f"{day}T{exit_hhmm}:00",
            fill, exit_px, qty, pnl_net, gross, fees, "SL_STOP", md, "clean", "PLAYBOOK_SIM")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    bars = _mk_bars(tmp_path)
    monkeypatch.setattr(sf, "BARS_DIR", bars)
    monkeypatch.setattr(sf, "OUT", tmp_path / "out")
    sf._bars_cache.clear()
    return tmp_path


def _settle(env, trades, **kw):
    db = _mk_db(env, trades, **kw)
    import scripts.settle_thesis_invalidation_forward as m
    m.DB = db
    sf._bars_cache.clear()
    conn = m._connect()
    try:
        cohort, net_unknown, open_n = m._load_cohort(conn, m.FORWARD_START)
    finally:
        conn.close()
    rep = m.settle(cohort)
    rep["net_unknown_excluded"] = {"n": len(net_unknown), "trades": net_unknown}
    return rep


def test_prereg_constants_frozen():
    assert sf.FORWARD_START == "2026-12-09"
    assert sf.SLIP_BPS == 3.0 / 10000.0
    assert sf.PARITY_TOL == 0.02
    assert (sf.MIN_N, sf.MIN_DAYS) == (30, 10)
    assert "independent forward n>=120/>=20 ET days" in sf.FLIP_CRITERIA


def test_failed_reclaim_early_exit_next_bar_with_slip(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    assert rep["summary"]["n_pairs"] == 1
    p = rep["pairs"][0]
    assert p["decision"] == "FAILED_RECLAIM"
    assert p["path"] == "EARLY_NEXT_BAR"
    # known_at = bar2 end 09:50 + 1min; 下一根 09:52 开盘 98.0 − 3bps
    assert p["known_at"] == f"{DAY}T09:51:00-05:00"
    assert p["bar2_end"] == f"{DAY} 09:50:00"
    assert p["exit_px_B"] == pytest.approx(98.0 * (1 - 0.0003), abs=1e-6)
    assert p["delta_net"] > 0  # 97.97 早退优于 97.0 实际


def test_no_time_travel_known_at_after_bar2(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    p = rep["pairs"][0]
    assert p["known_at"] > p["bar2_end"].replace(" ", "T")


def test_wait_holds_to_actual_when_no_sl_touch(env):
    rep = _settle(env, [_trade()])  # 平盘 100.2 > pivot ⇒ WAIT; psl 95 未触
    p = rep["pairs"][0]
    assert p["decision"] == "WAIT"
    assert p["path"] == "WAIT_HOLD_TO_ACTUAL"
    assert p["delta_net"] == pytest.approx(0.0, abs=0.01)


def test_wait_sl_touched_before_actual_exit(env):
    ov = {(10, 0): (99.6, 99.7, 99.0, 99.4)}  # 10:00 触 psl 99.5
    _mk_bars(env, ov)
    rep = _settle(env, [_trade()], psl=99.5)
    p = rep["pairs"][0]
    assert p["decision"] == "WAIT"
    assert p["path"] == "WAIT_SL_TOUCHED"
    assert p["exit_time_B"] == f"{DAY} 10:00:00"
    assert p["exit_px_B"] == pytest.approx(99.0 * (1 - 0.0003), abs=1e-6)
    assert p["delta_net"] > 0


def test_pre_forward_start_excluded(env):
    rep = _settle(env, [_trade(day="2026-12-08")])
    assert rep["summary"]["n_cohort"] == 0
    assert rep["verdict"] == "KEEP_SAMPLING"


def test_net_unknown_excluded_not_gross_as_net(env):
    rep = _settle(env, [_trade(net=None)])
    assert rep["summary"]["n_pairs"] == 0
    assert rep["net_unknown_excluded"]["n"] == 1
    assert rep["net_unknown_excluded"]["trades"][0]["trade_id"] == 1


def test_parity_breach_counted(env):
    rep = _settle(env, [_trade(net=-999.0)])  # 与模型A净差 >$0.02
    assert rep["summary"]["n_fidelity_fail"] == 1


def test_no_bar_coverage_tagged(env):
    db = _mk_db(env, [_trade()])
    sf.DB = db
    sf._bars_cache.clear()
    (env / "bars" / "US_TEST.json").unlink()
    conn = sf._connect()
    try:
        cohort, _, _ = sf._load_cohort(conn, sf.FORWARD_START)
    finally:
        conn.close()
    rep = sf.settle(cohort)
    assert rep["summary"]["cohort_tags"].get("NO_BAR_COVERAGE") == 1
    assert rep["summary"]["n_pairs"] == 0


def test_small_sample_keep_sampling_and_guard(env):
    _mk_bars(env, _dead_overrides())
    rep = _settle(env, [_trade()])
    assert rep["verdict"] == "KEEP_SAMPLING"
    assert rep["gates"]["g5_sample"]["pass"] is False
    assert "非可成交净值" in rep["interpretation_guard"]


def test_coverage_audit_readonly_classification(env):
    _mk_bars(env, _dead_overrides())
    db = _mk_db(env, [_trade(), _trade(tid=2, net=None)])
    sf.DB = db
    sf._bars_cache.clear()
    conn = sf._connect()
    try:
        out = sf.coverage_audit(conn, days=45)
    finally:
        conn.close()
    assert out["n_pullback_closed"] == 1
    assert out["judgeable_main"] == 1
    assert out["n_net_unknown_excluded"] == 1
    assert out["judgeable_pct"] == 100.0


def test_idempotent_settle(env):
    _mk_bars(env, _dead_overrides())
    r1 = _settle(env, [_trade()])
    r2 = _settle(env, [_trade()])
    assert r1["pairs"] == r2["pairs"]
    assert r1["verdict"] == r2["verdict"]