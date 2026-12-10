"""契约测试: scripts/sim_daily_risk_briefing.py (DEB-20261208-sim-acceleration §3 记录侧).

覆盖: 开关 fail-closed / 手动 REAL 快照 (最新日+HKD 换算+|浮亏|排序+STALE) /
左尾台账数学与车道拆分 / 隔夜敞口与 B4 同口径 / 催化剂词法 (新鲜窗+多空+SHORT 互换+
CONFLICT+手动别名) / 已知事件窗 / 财报 fail-soft / 缺源 fail-soft / dry 零写 /
零生产写静态扫描 / 声明性常量钉死。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import overnight_gap_budget_shadow as b4
from scripts import sim_daily_risk_briefing as br

NOW_UTC = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)   # 12:00 CST / 12-07 23:00 ET
AS_OF = "2026-12-08T04:00:00+00:00"


def _mk_trade_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, quantity REAL,
            entry_price REAL, entry_time TEXT, exit_time TEXT, exit_price REAL,
            realized_pnl REAL, pnl_net REAL, fees_est REAL, metadata_json TEXT,
            source_type TEXT, decision_id TEXT, futu_order_id TEXT DEFAULT '',
            trade_date TEXT, trade_mode TEXT, exit_reason TEXT)"""
    )
    conn.execute(
        "CREATE TABLE capital_state (id INTEGER PRIMARY KEY, trade_env INTEGER,"
        " current_equity REAL, peak_equity REAL, initial_capital REAL, market_value REAL,"
        " drawdown_pct REAL, last_update TEXT)")
    conn.execute(
        "INSERT INTO capital_state VALUES (1, 1, 95472.749, 99999.496, 77806.99, 10385.77,"
        " 0.0453, '2026-12-08T03:00:00+00:00')")
    conn.commit()
    return conn


def _ins_trade(conn, tid, symbol="US.AMZN", qty=21, direction="LONG", decision_id="DA-t",
               exit_time=None, exit_price=None, pnl_net=None, realized=None, fees=None,
               exit_reason=None, source_type="PLAYBOOK_SIM"):
    conn.execute(
        "INSERT INTO trade_records (id,symbol,direction,quantity,entry_price,entry_time,"
        "exit_time,exit_price,realized_pnl,pnl_net,fees_est,metadata_json,source_type,"
        "decision_id,futu_order_id,trade_date,trade_mode,exit_reason)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, symbol, direction, qty, 100.0, "2026-12-01T10:00:00-05:00",
         exit_time, exit_price, realized, pnl_net, fees, "{}", source_type, decision_id,
         "", "2026-12-01", "SIM", exit_reason),
    )
    conn.commit()


def _mk_live_db(path: Path, synced_at="2026-12-07T09:10:06+00:00") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE live_position_snapshots (snapshot_date TEXT, market TEXT, symbol TEXT,"
        " stock_name TEXT, qty REAL, cost_price REAL, cur_price REAL, market_val REAL,"
        " pl_val REAL, pl_ratio REAL, currency TEXT, synced_at TEXT)")
    rows = [
        ("2026-12-07", "HK", "HK.02513", "智谱", 600, 858.167, 343.6, 206160, -308740, -59.96, "HKD", synced_at),
        ("2026-12-07", "US", "US.MU", "美光", 10, 958.5, 704.5, 7045, -2540, -26.5, "USD", synced_at),
        ("2026-12-07", "HK", "HK.00700", "腾讯", 200, 403.9, 339.2, 67840, -12940, -16.02, "HKD", synced_at),
        ("2026-12-06", "HK", "HK.00700", "腾讯", 200, 403.9, 350.0, 70000, -10780, -13.3, "HKD", synced_at),
    ]
    conn.executemany("INSERT INTO live_position_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return conn


def _mk_news_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE us_news (id INTEGER PRIMARY KEY, title TEXT, summary TEXT,"
        " source_name TEXT, published_at TEXT, fetched_at TEXT, symbols TEXT)")
    conn.commit()
    return conn


def _ins_news(conn, nid, title, fetched_at="2026-12-08T07:00:00", symbols="[]",
              source_name="reuters"):
    conn.execute(
        "INSERT INTO us_news VALUES (?,?,?,?,?,?,?)",
        (nid, title, "", source_name, "2026-12-08T06:00:00+00:00", fetched_at, symbols),
    )
    conn.commit()


def _bars(n=61, end_date="2026-12-07", close=255.26, gap=0.05538):
    end = date.fromisoformat(end_date)
    return [{"time": f"{(end - timedelta(days=n - 1 - i)).isoformat()} 00:00:00",
             "open": close * (1 + gap) if i else close, "close": close} for i in range(n)]


def _setup(tmp_path, monkeypatch, *, event_latest=True, earnings=False):
    """全源 fixture; 返回 main() argv。"""
    monkeypatch.setenv(br.ENV_FLAG, "1")
    tc = _mk_trade_db(tmp_path / "t.db")
    _ins_trade(tc, 1, symbol="US.AMZN", qty=21)
    if earnings:
        tc.execute("CREATE TABLE earnings_calendar (symbol TEXT, earnings_date TEXT, source TEXT)")
        tc.execute("INSERT INTO earnings_calendar VALUES ('US.AMZN', '2026-12-10', 'test')")
        tc.commit()
    tc.close()
    lc = _mk_live_db(tmp_path / "live.db"); lc.close()
    nc = _mk_news_db(tmp_path / "n.db")
    _ins_news(nc, 1, "Amazon downgraded by Bernstein on cloud spending concerns",
              symbols='["US.AMZN"]')
    nc.close()
    kline = tmp_path / "k.json"
    kline.write_text(json.dumps({"symbols": {"US.AMZN": {"bars": _bars()}}}))
    ev_path = tmp_path / "event_latest.json"
    if event_latest:
        ev_path.write_text(json.dumps({
            "as_of": AS_OF, "status": "observing",
            "positions": [{"symbol": "US.AMZN", "verdict": "REVIEW"}],
            "metrics": {"pairs_total": 2},
            "sample_gate": {"pairs_progress": "2/30", "et_days_progress": "1/10"}}))
    b4_path = tmp_path / "b4_latest.json"
    b4_path.write_text(json.dumps({
        "status": "OK",
        "sample_gate": {"nights": 2, "nights_required": 30, "et_days": 1, "et_days_required": 10}}))
    return ["--trade-db", str(tmp_path / "t.db"), "--live-db", str(tmp_path / "live.db"),
            "--news-db", str(tmp_path / "n.db"), "--kline", str(kline),
            "--event-latest", str(ev_path), "--b4-latest", str(b4_path),
            "--output-dir", str(tmp_path / "out"), "--as-of", AS_OF]


# --- 开关 fail-closed ---

def test_flag_off_disabled_zero_access(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(br.ENV_FLAG, "0")
    out = tmp_path / "out"
    assert br.main(["--output-dir", str(out), "--trade-db", str(tmp_path / "missing.db")]) == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not out.exists()


def test_flag_unknown_value_fail_closed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(br.ENV_FLAG, "banana")
    out = tmp_path / "out"
    assert br.main(["--output-dir", str(out)]) == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not out.exists()


def test_dynamic_sim_peak_drawdown_10pct(tmp_path, monkeypatch, capsys):
    """§2 停新线必须现读 SSOT (10% 放宽后不得仍印 5%)。"""
    monkeypatch.setattr(br, "sim_peak_drawdown_threshold", lambda: 0.10)
    assert br.main(_setup(tmp_path, monkeypatch) + ["--dry"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if "ACB SIM" in l)
    assert "10%" in line and "5%" not in line, line


def test_unknown_sim_peak_drawdown_prints_unknown(tmp_path, monkeypatch, capsys):
    """阈值读取失败 ⇒ 显示未知, 不回落到硬编码 5%。"""
    monkeypatch.setattr(br, "sim_peak_drawdown_threshold", lambda: None)
    assert br.main(_setup(tmp_path, monkeypatch) + ["--dry"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if "ACB SIM" in l)
    assert "未知" in line and "5%" not in line, line


def test_negative_drawdown_over_10pct_marks_triggered(tmp_path, monkeypatch, capsys):
    """生产 drawdown_pct 为负数 (-0.12 → -12%); 必须取绝对值判 10% 触线。"""
    monkeypatch.setattr(br, "sim_peak_drawdown_threshold", lambda: 0.10)
    argv = _setup(tmp_path, monkeypatch)
    db = sqlite3.connect(tmp_path / "t.db")
    db.execute("UPDATE capital_state SET drawdown_pct=-0.12")
    db.commit(); db.close()
    assert br.main(argv + ["--dry"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if "ACB SIM" in l)
    assert "已触/超过 10%" in line, line


def test_sim_peak_drawdown_read_failure_returns_none(monkeypatch):
    import app.risk.account_circuit_breaker as acb
    def boom(_env):
        raise RuntimeError("config unavailable")
    monkeypatch.setattr(acb, "get_peak_drawdown_threshold", boom)
    assert br.sim_peak_drawdown_threshold() is None


# --- §1 手动 REAL ---

def test_manual_latest_snapshot_hkd_conversion_and_sort(tmp_path):
    conn = _mk_live_db(tmp_path / "live.db")
    man = br.load_manual_positions(conn)
    conn.close()
    assert man["snapshot_date"] == "2026-12-07"
    assert len(man["positions"]) == 3  # 12-06 旧快照不入
    assert [p["symbol"] for p in man["positions"]] == ["HK.02513", "US.MU", "HK.00700"]
    zhipu = man["positions"][0]
    assert zhipu["pl_usd"] == pytest.approx(-308740 / 7.8, abs=0.01)
    assert zhipu["fx_to_usd"] == 7.8
    assert man["positions"][1]["pl_usd"] == -2540.0  # USD 不换算
    assert man["total_pl_usd"] == pytest.approx(-308740 / 7.8 - 2540 - 12940 / 7.8, abs=0.02)


def test_staleness_hours_and_stale_flag():
    age = br.staleness_hours("2026-12-07T09:10:06+00:00", NOW_UTC)
    assert age == pytest.approx(18.83, abs=0.01)  # <24h
    old = br.staleness_hours("2026-12-06T00:00:00+00:00", NOW_UTC)
    assert old > br.STALE_HOURS
    assert br.staleness_hours(None, NOW_UTC) is None
    assert br.staleness_hours("not-a-date", NOW_UTC) is None


# --- §2 左尾台账 ---

def test_left_tail_stats_math_and_lanes(tmp_path):
    conn = _mk_trade_db(tmp_path / "t.db")
    _ins_trade(conn, 1, exit_time="2026-12-02T10:00:00-05:00", exit_price=90.0,
               pnl_net=-100.0, realized=-95.0, fees=5.0, exit_reason="OVERNIGHT_GAP_STOP",
               decision_id="DA-a")
    _ins_trade(conn, 2, exit_time="2026-12-03T10:00:00-05:00", exit_price=88.0,
               pnl_net=-200.0, realized=-195.0, fees=5.0, exit_reason="OVERNIGHT_GAP_STOP",
               decision_id="EXT-b")
    _ins_trade(conn, 3, exit_time="2026-12-04T10:00:00-05:00", exit_price=110.0,
               pnl_net=50.0, realized=55.0, fees=5.0, exit_reason="SL_TRAIL_LOCK",
               decision_id="DA-c")
    _ins_trade(conn, 4, exit_time="2026-11-01T10:00:00-05:00", exit_price=80.0,
               pnl_net=-500.0, realized=-495.0, fees=5.0, exit_reason="SL_INITIAL",
               decision_id="DA-old")
    _ins_trade(conn, 5)  # 未平 ⇒ 不入台账
    lt = br.left_tail_stats(conn, "2026-11-24")
    conn.close()
    tw = lt["two_week"]
    assert tw["n"] == 3 and tw["net"] == -250.0 and tw["fees"] == 15.0 and tw["wins"] == 1
    gap = next(r for r in tw["by_reason"] if r["exit_reason"] == "OVERNIGHT_GAP_STOP")
    assert gap["n"] == 2 and gap["net"] == -300.0
    assert tw["by_reason"][0]["exit_reason"] == "OVERNIGHT_GAP_STOP"  # 按净升序, 出血族在前
    lanes = {r["lane"]: r for r in tw["by_lane"]}
    assert lanes["DA"]["n"] == 2 and lanes["DA"]["gap_stop_n"] == 1
    assert lanes["EXT"]["n"] == 1 and lanes["EXT"]["gap_stop_net"] == -200.0
    assert lt["cumulative"]["n"] == 4 and lt["cumulative"]["net"] == -750.0


# --- §3 隔夜敞口 (B4 同口径) ---

def test_exposure_table_matches_b4_math_and_stale_flag():
    symbols = {"US.AMZN": {"bars": _bars()}}
    pos = [{"id": 1, "symbol": "US.AMZN", "direction": "LONG", "quantity": 21}]
    equity = 95472.749
    rows = br.exposure_table(pos, symbols, equity, None, "2026-12-07")
    r = rows[0]
    assert r["kline_stale"] is False
    assert r["gap_q99"] == pytest.approx(0.05538, abs=1e-6)
    assert r["tail_risk_usd"] == pytest.approx(296.86, abs=0.01)
    for arm in b4.ARMS:
        key = b4._arm_key(arm)
        assert r["arms"][key] == b4.budget_trim(21, 255.26, r["gap_q99"], arm * equity)
    assert r["arms"]["0.0015"]["allowed_qty"] == 10  # 12-08 活体口径
    stale_rows = br.exposure_table(pos, symbols, equity, None, "2026-12-08")
    assert stale_rows[0]["kline_stale"] is True


def test_known_macro_events_window(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch)
    import argparse
    ns = argparse.Namespace(dry=False, **{k.lstrip("-").replace("-", "_"): v
                                          for k, v in zip(argv[::2], argv[1::2])})
    payload = br.build_payload(ns, NOW_UTC)
    events = payload["sections"]["overnight_exposure"]["known_events"]
    assert any(e["date_et"] == "2026-12-09" for e in events)  # FOMC 在 7 日窗内
    # as-of 远离事件日 ⇒ 窗外不显示
    far = br.build_payload(ns, datetime(2026, 12, 20, 4, 0, tzinfo=timezone.utc))
    assert far["sections"]["overnight_exposure"]["known_events"] == []


# --- §4 催化剂 ---

def _catalyst(tmp_path, rows, sim_pos, manual_pos=(), now_cst=None, event_latest=None):
    nc = _mk_news_db(tmp_path / "n.db")
    for i, (title, fetched, symbols) in enumerate(rows, 1):
        _ins_news(nc, i, title, fetched_at=fetched, symbols=symbols)
    now_cst = now_cst or datetime(2026, 12, 8, 12, 0, tzinfo=br.CST)
    out = br.catalyst_scan(nc, sim_pos, list(manual_pos), now_cst, event_latest or {})
    nc.close()
    return out


def test_catalyst_tones_and_freshness(tmp_path):
    sim = [{"symbol": "US.MU", "direction": "LONG"}]
    out = _catalyst(tmp_path, [
        ("Micron downgraded by Bernstein on DRAM pricing peak", "2026-12-08T07:00:00", '["US.MU"]'),
        ("Micron upgraded on pricing power", "2026-12-08T08:00:00", '["US.MU"]'),
        ("Micron: what investors should watch", "2026-12-08T09:00:00", '["US.MU"]'),
        ("Micron downgraded last week", "2026-12-07T08:00:00", '["US.MU"]'),  # >24h 排除
    ], sim)
    assert out["news_rows_scanned"] == 3
    hits = out["per_symbol"][0]["hits"]
    tones = {h["title"]: h["tone"] for h in hits}
    assert tones["Micron downgraded by Bernstein on DRAM pricing peak"] == "adverse"
    assert tones["Micron upgraded on pricing power"] == "supportive"
    assert tones["Micron: what investors should watch"] == "neutral"


def test_catalyst_short_swap_and_conflict(tmp_path):
    sim = [{"symbol": "US.MU", "direction": "SHORT"}]
    out = _catalyst(tmp_path, [
        ("Micron downgraded by Bernstein", "2026-12-08T07:00:00", '["US.MU"]'),
        ("Micron downgraded then upgraded intraday", "2026-12-08T08:00:00", '["US.MU"]'),
    ], sim)
    hits = out["per_symbol"][0]["hits"]
    # fetched_at DESC ⇒ 08:00 的 CONFLICT 行在前
    assert hits[0]["tone"] == "CONFLICT"
    assert hits[1]["tone"] == "supportive"  # SHORT 逢利空=利多


def test_catalyst_manual_alias_and_verdict(tmp_path):
    manual = [{"symbol": "HK.02513", "stock_name": "智谱", "direction": "LONG"}]
    out = _catalyst(tmp_path, [
        ("Zhipu AI warns on model pricing competition", "2026-12-08T07:00:00", "[]"),
    ], [], manual, event_latest={"positions": [{"symbol": "HK.02513", "verdict": "REVIEW"}]})
    row = out["per_symbol"][0]
    assert row["origin"] == "MANUAL_REAL" and row["event_shadow_verdict"] == "REVIEW"
    assert len(row["hits"]) == 1 and row["hits"][0]["tone"] == "adverse"
    assert row["hits"][0]["match"] == "title"


def test_catalyst_title_alias_match_for_sim(tmp_path):
    sim = [{"symbol": "US.AMZN", "direction": "LONG"}]
    out = _catalyst(tmp_path, [
        ("Amazon cuts its price target at major broker", "2026-12-08T07:00:00", "[]"),
    ], sim)
    hits = out["per_symbol"][0]["hits"]
    assert len(hits) == 1 and hits[0]["match"] == "title" and hits[0]["tone"] == "adverse"


# --- 集成: run / dry / fail-soft ---

def test_run_writes_latest_and_markdown(tmp_path, monkeypatch, capsys):
    argv = _setup(tmp_path, monkeypatch)
    assert br.main(argv) == 0
    out = tmp_path / "out"
    latest = json.loads((out / "latest.json").read_text())
    assert latest["production_write"] is False and latest["orders_placed"] == 0
    assert latest["status"] == "OK" and latest["counts"]["positions_sim"] == 1
    assert latest["counts"]["positions_manual"] == 3
    md_path = out / "briefing_20261208.md"  # CST 日期
    assert md_path.exists()
    md = md_path.read_text()
    for token in ("智谱", "§1", "§2", "§3", "§4", "§5", "FOMC", "OVERNIGHT_GAP_STOP"):
        assert token in md, token
    # synced_at 12-07T09:10 vs now 12-08T04:00 ≈18.8h ⇒ ≤24h, 不打 STALE 旗标
    assert "(≤24h)" in md and "⚠️ STALE" not in md


def test_run_stale_snapshot_flagged(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch)
    lc = sqlite3.connect(str(tmp_path / "live.db"))
    lc.execute("UPDATE live_position_snapshots SET synced_at='2026-12-06T00:00:00+00:00'")
    lc.commit(); lc.close()
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    man = latest["sections"]["manual_real"]
    assert man["stale"] is True and man["staleness_hours"] > 24
    assert "⚠️ STALE" in (tmp_path / "out" / "briefing_20261208.md").read_text()


def test_dry_run_zero_write(tmp_path, monkeypatch, capsys):
    argv = _setup(tmp_path, monkeypatch) + ["--dry"]
    assert br.main(argv) == 0
    assert "# SIM 每日风险简报" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_missing_event_latest_fail_soft(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch, event_latest=False)
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["status"] == "PARTIAL"
    assert any("event shadow latest" in e for e in latest["errors"])
    assert latest["sections"]["manual_real"]["positions"]  # 其余段照常
    assert latest["sections"]["sim_left_tail"]["capital"]["current_equity"] == 95472.749


def test_missing_trade_db_fail_soft_other_sections_alive(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch)
    argv[argv.index("--trade-db") + 1] = str(tmp_path / "missing.db")
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["status"] == "PARTIAL"
    assert any("trade_db" in e for e in latest["errors"])
    assert latest["counts"]["positions_manual"] == 3  # §1 不受 §2 缺源影响


def test_earnings_flags_present_and_fail_soft(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch, earnings=True)
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    flags = latest["sections"]["overnight_exposure"]["earnings_flags"]
    assert flags == [{"symbol": "US.AMZN", "earnings_date": "2026-12-10", "source": "test"}]
    # 表缺失 ⇒ fail-soft 空列表 (不造数据)
    tc = _mk_trade_db(tmp_path / "t_noearn.db")  # 无 earnings_calendar 表
    flags2 = br.earnings_flags(tc, ["US.AMZN"], "2026-12-08")
    tc.close()
    assert flags2 == []


def test_closure_live_progress_from_shadows(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch)
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    points = {b["id"]: b for b in latest["sections"]["closure"]["bleeding_points"]}
    assert "2/30" in points["overnight_gap_stop"]["live_progress"]
    assert "pairs_total=2" in points["catalyst_coverage"]["live_progress"]
    assert points["manual_real_blindspot"]["owner"].startswith("用户自决")


# --- 静态纪律与常量 ---

def test_zero_production_write_static():
    src = Path(br.__file__).read_text(encoding="utf-8")
    upper = src.upper()
    for forbidden in ("INSERT INTO", "UPDATE TRADE_RECORDS", "DELETE FROM", "PLACE_ORDER",
                      "NOTIFIER", "WEBHOOK"):
        assert forbidden not in upper, forbidden
    assert "sqlite3.connect(" not in src
    assert "from futu" not in src and "import futu" not in src  # 零券商调用


def test_declarative_constants_frozen():
    assert br.HKD_PER_USD == 7.8
    assert br.STALE_HOURS == 24.0 and br.FRESH_NEWS_HOURS == 24.0
    assert br.TWO_WEEK_ET_DAYS == 14
    assert br.ARMS == (0.0015, 0.0030)  # 与 B4 预注册同口径
    assert br.MANUAL_ALIASES["HK.02513"] == ("Zhipu", "智谱")
    ids = {b["id"] for b in br.BLEEDING_POINTS}
    assert ids == {"overnight_gap_stop", "sl_initial", "fees", "manual_real_blindspot",
                   "catalyst_coverage"}
    assert any(e["date_et"] == "2026-12-09" for e in br.KNOWN_MACRO_EVENTS)


# --- 12-08 勘误: 族名口径 + 财报日历诚实性 (DEB-20261208-sim-acceleration §9) ---

def test_gap_stop_family_erratum_wording():
    """OVERNIGHT_GAP_STOP 名不副实 (无 gap 校验) 必须在台账标题/证据中可见, 防再按跳空误读。"""
    b = next(x for x in br.BLEEDING_POINTS if x["id"] == "overnight_gap_stop")
    assert "无 gap 校验" in b["title"]
    assert "15 笔 −$5,237.70" in b["evidence"]   # 真跳空段
    assert "16 笔 −$3,529.94" in b["evidence"]  # 盘中漂移段
    assert "entry-confirm/RFC-213" in b["next"]  # 漂移段归属另一轴, B4 不覆盖


def test_earnings_calendar_empty_state_honest(tmp_path, monkeypatch):
    """整表为空 = 已知接线缺口 (D1), 不得再写「日历稀疏」误导; 表缺失/有数分别区分。"""
    argv = _setup(tmp_path, monkeypatch)
    tc = sqlite3.connect(str(tmp_path / "t.db"))
    tc.execute("CREATE TABLE earnings_calendar (symbol TEXT, earnings_date TEXT, source TEXT)")
    tc.commit(); tc.close()
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["sections"]["overnight_exposure"]["earnings_calendar_state"] == "empty"
    md = next((tmp_path / "out").glob("briefing_*.md")).read_text()
    assert "整表为空" in md and "接线缺口" in md
    assert "日历稀疏" not in md


def test_earnings_calendar_missing_and_ok_states(tmp_path, monkeypatch):
    argv = _setup(tmp_path, monkeypatch)  # 默认不建 earnings_calendar 表
    assert br.main(argv) == 0
    latest = json.loads((tmp_path / "out" / "latest.json").read_text())
    assert latest["sections"]["overnight_exposure"]["earnings_calendar_state"] == "missing"
    (tmp_path / "ok").mkdir()
    argv2 = _setup(tmp_path / "ok", monkeypatch, earnings=True)
    assert br.main(argv2) == 0
    latest2 = json.loads((tmp_path / "ok" / "out" / "latest.json").read_text())
    assert latest2["sections"]["overnight_exposure"]["earnings_calendar_state"] == "ok"
