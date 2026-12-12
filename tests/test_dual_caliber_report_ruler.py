# -*- coding: utf-8 -*-
"""dc双口径周报「修尺子」契约测试 (DEB-20261212-dc-dual-caliber-ruler-fix)。

钉死: ①Δ=T+1收盘−策略净 的按日聚类 t/MDE80 数学 (与 da_expectancy_report 同约定);
②对称剔|Δ|top3 (非剔 close top3); ③费齐Δ与生产库失败降级; ④周报Δ块+新标签+
表脚注; ⑤同日重跑静默且 state 零写; ⑥agg() 口径不变 (state/Δ上期语义兼容)。
全部用合成夹具 + tmp state, 不读真实样本/生产库 (真实数据复现见 DEB 凭据)。
"""
import importlib.util
import json
import pathlib
import sqlite3

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "dual_caliber_report_ruler", ROOT / "ops" / "hermes" / "dual_caliber_report.py")
R = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(R)


def _row(date, sym, strat, close, direction="BUY", did=None):
    """close 以 % 传, 内部换算 fwd_ret_t1_entry (小数)。"""
    return {"key": f"{date}|{sym}", "trade_date": date, "symbol": sym,
            "direction": direction, "strategy_net_pct": strat,
            "fwd_ret_t1_entry": close / 100.0, "exit_reason": "SL_BREAKEVEN",
            "decision_id": did}


# 夹具: 11-30 AAA Δ+10 (窗外); 12-02 BBB Δ+2 / CCC Δ+4; 12-03 DDD Δ−1 / EEE Δ−3
# 本周(>12-01): n4 k2, Δ笔均 0.5, 日均值[3,−2] → day_mean 0.5, t 0.2, MDE80 7.00396
# 累计: n5 k3, Δ笔均 2.4, 日均值[10,3,−2] → t 1.05361, MDE80 9.74980
ROWS = [_row("2026-11-30", "AAA", 1.0, 11.0),
        _row("2026-12-02", "BBB", 1.0, 3.0, did="D-BBB"),
        _row("2026-12-02", "CCC", -1.0, 3.0, did="D-CCC"),
        _row("2026-12-03", "DDD", 1.0, 0.0, did="D-DDD"),
        _row("2026-12-03", "EEE", 2.0, -1.0, direction="SELL_SHORT", did="D-EEE")]
PREV_WEEK = {"week_end": "2026-12-01", "n": 3, "close_mean": 1.0,
             "strat_mean": 0.5, "agree_pct": 50.0}


def _seed(tmp_path, monkeypatch, rows=ROWS, weekly=None, daily=None):
    samples = tmp_path / "samples.jsonl"
    samples.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"seen": {}, "daily": daily or {},
                                 "weekly": weekly if weekly is not None else [PREV_WEEK]}),
                     encoding="utf-8")
    monkeypatch.setattr(R, "SAMPLES", samples)
    monkeypatch.setattr(R, "STATE", state)
    return state


def _fake_fee(fee=0.1, only=None):
    def _map(pairs):
        out = {}
        for p in pairs:
            if only is not None and p["symbol"] not in only:
                continue
            p["live_gross_pct"] = p["strat_pct"] + fee
            if p.get("decision_id"):
                out[p["decision_id"]] = fee
        return out
    return _map


def test_delta_stats_day_clustered_math():
    ps = R.complete_pairs([r for r in ROWS if r["trade_date"] > "2026-12-01"])
    s = R._delta_stats(ps)
    assert s["n"] == 4 and s["days"] == 2
    assert s["mean"] == pytest.approx(0.5)
    assert s["day_mean"] == pytest.approx(0.5)
    # 日均值[3,−2]: sd=√12.5, se=2.5 → t=0.2; MDE80=2.801585×2.5
    assert s["t"] == pytest.approx(0.2, abs=1e-9)
    assert s["mde80"] == pytest.approx(7.003963045282421, abs=1e-9)
    cum = R._delta_stats(R.complete_pairs(ROWS))
    assert cum["n"] == 5 and cum["days"] == 3
    assert cum["mean"] == pytest.approx(2.4)
    assert cum["t"] == pytest.approx(1.0536089137432665, abs=1e-9)
    assert cum["mde80"] == pytest.approx(9.74980279597747, abs=1e-9)


def test_delta_stats_single_day_or_zero_sd_gives_none():
    one_day = R.complete_pairs([_row("2026-12-02", "BBB", 1.0, 3.0),
                                _row("2026-12-02", "CCC", -1.0, 3.0)])
    s = R._delta_stats(one_day)
    assert s["days"] == 1 and s["t"] is None and s["mde80"] is None
    # 两日但日均值相同 → sd=0 → t/MDE80 None
    flat = R.complete_pairs([_row("2026-12-02", "BBB", 1.0, 3.0),
                             _row("2026-12-02", "CCC", 1.0, 5.0),
                             _row("2026-12-03", "DDD", 1.0, 4.0)])
    s2 = R._delta_stats(flat)
    assert s2["days"] == 2 and s2["t"] is None and s2["mde80"] is None


def test_trim_top3_is_symmetric_on_abs_delta_not_close():
    ps = R.complete_pairs(ROWS)
    ex = R._delta_trim_top3(ps)
    # |Δ| top3 = AAA+10, CCC+4, EEE−3 (EEE close=−1 最小仍被剔 ⇒ 非 close 口径)
    assert [p["symbol"] for p in ex] == ["BBB", "DDD"]
    week = [p for p in ps if p["trade_date"] > "2026-12-01"]
    exw = R._delta_trim_top3(week)
    # 本周 |Δ| top3 = CCC+4, EEE−3, BBB+2 → 只剩 DDD (Δ−1)
    assert [p["symbol"] for p in exw] == ["DDD"]
    assert R._delta_trim_top3(ps[:3]) == []


def test_delta_block_fee_aligned_and_degraded(monkeypatch):
    def _fresh():
        ps = R.complete_pairs(ROWS)
        return [p for p in ps if p["trade_date"] > "2026-12-01"], ps

    week, ps = _fresh()
    monkeypatch.setattr(R, "_live_gross_map", _fake_fee(0.1))
    out = R.delta_block(week, ps)
    assert "**Δ = T+1收盘 − 策略净**" in out
    assert "| 本周 | 4 | +0.50 | +0.20(2日) | 7.00 | -1.00/— | +0.40 |" in out
    assert "| 累计 | 5 | +2.40 | +1.05(3日) | 9.75 | +0.50/+0.33 | +2.30 |" in out
    assert "≠方向判对" not in out  # 表脚注属于逐笔表, 不属于Δ块
    assert "不据本表直接改参" in out
    # 费读取失败 → 降级 —, 不抛异常不阻断
    week, ps = _fresh()
    monkeypatch.setattr(R, "_live_gross_map", lambda pairs: {})
    out2 = R.delta_block(week, ps)
    assert out2.count("—(费读取失败)") == 2
    assert "| 本周 | 4 | +0.50 |" in out2
    # 部分覆盖 → 标 n
    week, ps = _fresh()
    monkeypatch.setattr(R, "_live_gross_map", _fake_fee(0.1, only={"BBB"}))
    out3 = R.delta_block(week, ps)
    assert "+1.90(n1)" in out3  # BBB: close 3.0 − (strat 1.0 + fee 0.1)


def test_live_gross_map_reads_fee_readonly_and_missing_db_degrades(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE trade_records (decision_id TEXT, fees_est REAL,"
                " entry_price REAL, quantity REAL)")
    con.execute("INSERT INTO trade_records VALUES (?,?,?,?)", ("D1", 4.1, 823.495, 5))
    con.commit()
    con.close()
    monkeypatch.setattr(R, "TRADE_DB", str(db))
    ps = R.complete_pairs([_row("2026-12-02", "BBB", 0.674, 3.0, did="D1")])
    out = R._live_gross_map(ps)
    assert out["D1"] == pytest.approx(4.1 / (823.495 * 5) * 100, abs=1e-9)
    assert ps[0]["live_gross_pct"] == pytest.approx(0.674 + out["D1"], abs=1e-9)
    monkeypatch.setattr(R, "TRADE_DB", str(tmp_path / "nope.db"))
    assert R._live_gross_map(ps) == {}


def test_weekly_renders_delta_block_new_labels_and_silent_rerun(tmp_path, monkeypatch):
    state = _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(R, "_live_gross_map", _fake_fee(0.1))
    out = R.weekly()
    assert "窗口 2026-12-01<日期≤2026-12-03 · 2 个交易日 · 接上期" in out
    assert "本周 n=4 | T+1收盘 +1.25%/WR50% vs 策略退出 +0.75%/WR75%" in out
    assert "**Δ = T+1收盘 − 策略净**" in out
    assert "| 本周 | 4 | +0.50 | +0.20(2日) | 7.00 | -1.00/— | +0.40 |" in out
    assert "| 累计 | 5 | +2.40 | +1.05(3日) | 9.75 | +0.50/+0.33 | +2.30 |" in out
    assert "|日期|标的|方向|退出|策略净|T+1收盘|同号|" in out
    assert "T+1收盘=entry→次日收盘(方向化·毛·含隔夜)" in out
    assert "同号=两口径盈亏同号，≠方向判对" in out
    assert "收盘口径" not in out
    assert "Δ上期: 配对+1 | T+1收盘 +0.25pp" in out
    st = json.loads(state.read_text())
    assert st["weekly"][-1]["week_end"] == "2026-12-03"
    assert st["weekly"][-1]["n"] == 4
    # 同日重跑: 窗空 → 静默, state 逐字节不变
    before = state.read_bytes()
    assert R.weekly() == ""
    assert state.read_bytes() == before


def test_daily_new_labels_no_delta_block_and_non_trading_day_silent(tmp_path, monkeypatch):
    state = _seed(tmp_path, monkeypatch,
                  daily={"2026-12-11": {"n": 3, "close_mean": 1.0,
                                        "strat_mean": 0.5, "agree_pct": 50.0}})
    monkeypatch.setattr(R, "trading_day", lambda: True)
    out = R.daily()
    assert "T+1收盘" in out and "收盘口径" not in out
    assert "≠方向判对" in out
    assert "**Δ = T+1收盘 − 策略净**" not in out  # Δ块仅周报
    assert "Δ昨日: 配对+2 | T+1收盘 +2.20pp" in out
    assert "**新增/更新记录 (5)**" in out
    monkeypatch.setattr(R, "trading_day", lambda: False)
    before = state.read_bytes()
    assert R.daily() == ""
    assert state.read_bytes() == before


def test_agg_contract_unchanged():
    week = R.complete_pairs([r for r in ROWS if r["trade_date"] > "2026-12-01"])
    assert R.agg(week) == {
        "n": 4, "close_mean": 1.25, "strat_mean": 0.75,
        "close_wr": 0.5, "strat_wr": 0.75, "agree_pct": 25.0,
        "capture": 0.0, "capture_med": 0.0, "capture_n": 2,
    }
