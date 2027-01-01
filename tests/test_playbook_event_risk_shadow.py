"""契约测试: scripts/playbook_event_risk_shadow.py (DEB-20261208-catalyst... §5 预注册).

覆盖: 开关 fail-closed / SSOT 口径 (仅 SIM+closed-twin) / mode=ro / 新鲜度闸 /
内存同业传播 / CONFLICT 仲裁 / SHORT 方向互换 / 幂等 / 结算数学 / 零生产写 / 预注册常量。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from scripts import playbook_event_risk_shadow as per
from scripts.ext_event_risk_shadow import EVENT_COLUMNS, _alias_terms, _open_ro, _relevance


def _mk_trade_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.execute(
        """CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, quantity REAL,
            entry_price REAL, entry_time TEXT, exit_time TEXT, exit_price REAL,
            realized_pnl REAL, pnl_net REAL, fees_est REAL, metadata_json TEXT,
            source_type TEXT, decision_id TEXT, futu_order_id TEXT DEFAULT '',
            trade_date TEXT, trade_mode TEXT, exit_reason TEXT)"""
    )
    conn.commit()
    return conn


def _ins_trade(conn, tid, symbol="US.SNDK", source_type="PLAYBOOK_SIM", decision_id="DA-test",
               exit_time=None, exit_price=None, direction="LONG", qty=10, entry=100.0,
               entry_time="2026-12-02T10:00:00-05:00", futu_order_id="", trade_date="2026-12-02",
               trade_mode="SIM", exit_reason=None):
    conn.execute(
        "INSERT INTO trade_records (id,symbol,direction,quantity,entry_price,entry_time,exit_time,"
        "exit_price,realized_pnl,pnl_net,fees_est,metadata_json,source_type,decision_id,futu_order_id,"
        "trade_date,trade_mode,exit_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, symbol, direction, qty, entry, entry_time, exit_time, exit_price, None, None, None,
         "{}", source_type, decision_id, futu_order_id, trade_date, trade_mode, exit_reason),
    )
    conn.commit()


def _mk_event_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    cols = ", ".join(f"{c} TEXT" for c in EVENT_COLUMNS if c != "published_to_seen_ms")
    conn.execute(f"CREATE TABLE canonical_events ({cols}, published_to_seen_ms INTEGER)")
    conn.commit()
    return conn


def _ins_event(conn, event_id="ev-mu-1", headline="Micron downgraded by Bernstein on expected DRAM chip pricing peak",
               symbols=("US.MU",), first_seen="2026-12-07T13:15:00+00:00",
               event_time="2026-12-07T11:48:22+00:00", lag_ms=5224000):
    conn.execute(
        "INSERT INTO canonical_events (event_id,source_id,source_tier,source_url,event_type,event_time,"
        "headline,summary,facts_json,status,confidence,reasoning_version,first_seen_at,published_to_seen_ms,"
        "event_meta_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (event_id, "GOOGLE_NEWS_RSS", "T2", None, "NEWS_DISCOVERY", event_time, headline, "",
         "{}", "UNVERIFIED", None, None, first_seen, lag_ms,
         json.dumps({"entities": {"symbols": list(symbols)}})),
    )
    conn.commit()


def _mk_news_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE us_news (id INTEGER PRIMARY KEY, title TEXT, summary TEXT, source_name TEXT,"
        " published_at TEXT, fetched_at TEXT, symbols TEXT)"
    )
    conn.commit()
    return conn


def _event(headline, symbols=("US.MU",), first_seen="2026-12-07T13:15:00+00:00",
           event_time="2026-12-07T11:48:22+00:00", lag_ms=5224000, event_id="ev-1"):
    seen = datetime.fromisoformat(first_seen)
    pub = datetime.fromisoformat(event_time) if event_time else None
    return {
        "event_id": event_id, "source_id": "GOOGLE_NEWS_RSS", "source_tier": "T2",
        "event_type": "NEWS_DISCOVERY", "headline": headline, "summary": "",
        "facts": {}, "facts_raw": "", "event_meta": {"entities": {"symbols": list(symbols)}},
        "first_seen_at": first_seen, "published_to_seen_ms": lag_ms,
        "_first_seen_dt": seen.astimezone(timezone.utc),
        "_event_time_dt": pub.astimezone(timezone.utc) if pub else None,
    }


def _base(verdict="NO_CHANGE"):
    return {"verdict": verdict, "material_event_count": 0,
            "contradiction_check": {"invalidation_candidates": []}}


def _pos(symbol="US.SNDK", direction="LONG"):
    return {"id": 1, "symbol": symbol, "direction": direction, "quantity": 10,
            "entry_price": 100.0, "entry_time": "2026-12-02T10:00:00-05:00",
            "decision_id": "DA-test"}


AS_OF = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


def test_flag_off_disabled_zero_access(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(per.ENV_FLAG, "0")
    out = tmp_path / "out"
    rc = per.main(["--output-dir", str(out), "--trade-db", str(tmp_path / "missing.db")])
    assert rc == 0
    assert "DISABLED" in capsys.readouterr().out
    assert not out.exists()


@pytest.mark.parametrize("minute,expected", [(7, False), (14, False), (22, True), (37, True), (52, True)])
def test_non_trading_hourly_slot(monkeypatch, minute, expected):
    monkeypatch.setattr(per, "is_trading_day", lambda _day: False)
    now = datetime(2027, 1, 1, 13, minute, tzinfo=timezone.utc)
    assert per._non_trading_hourly_skip(now) is expected


def test_trading_day_keeps_every_cron_slot(monkeypatch):
    monkeypatch.setattr(per, "is_trading_day", lambda _day: True)
    for minute in (7, 22, 37, 52):
        now = datetime(2026, 12, 31, 13, minute, tzinfo=timezone.utc)
        assert per._non_trading_hourly_skip(now) is False


def test_non_trading_off_slot_zero_db_or_artifact_access(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(per.ENV_FLAG, "1")
    monkeypatch.setattr(per, "is_trading_day", lambda _day: False)
    out = tmp_path / "out"
    rc = per.main([
        "--non-trading-hourly", "--as-of", "2027-01-01T13:22:00+00:00",
        "--trade-db", str(tmp_path / "missing.db"), "--output-dir", str(out),
    ])
    assert rc == 0
    assert "NON_TRADING_CADENCE_SKIP" in capsys.readouterr().out
    assert not out.exists()


def test_open_sim_sql_ssot_semantics(tmp_path):
    conn = _mk_trade_db(tmp_path / "t.db")
    _ins_trade(conn, 1)                                        # ✓ PB_SIM open + decision_id
    _ins_trade(conn, 2, decision_id="")                        # ✗ 无身份
    _ins_trade(conn, 3, source_type="PLAYBOOK_LIVE")           # ✗ LIVE 不在本影子
    _ins_trade(conn, 4, source_type="MANUAL")                  # ✗ 手动仓
    _ins_trade(conn, 5, exit_time="2026-12-03T10:00:00-05:00", exit_price=105.0)  # ✗ 已平
    _ins_trade(conn, 6, symbol="US.MU", trade_date="2026-12-02")  # ✗ closed-twin
    _ins_trade(conn, 7, symbol="US.MU", source_type="POSITION_SYNC", decision_id="",
               exit_time="2026-12-02T12:00:00-05:00", exit_price=99.0,
               exit_reason="external_close", trade_date="2026-12-02")
    rows = per.load_open_sim_positions(conn)
    assert [r["id"] for r in rows] == [1]
    conn.close()


def test_readonly_enforcement(tmp_path):
    conn = _mk_trade_db(tmp_path / "t.db")
    conn.close()
    ro = _open_ro(tmp_path / "t.db")
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO trade_records (id) VALUES (99)")
    ro.close()


def test_freshness_gate():
    assert per._is_fresh(_event("x", lag_ms=2 * 3600 * 1000))
    assert not per._is_fresh(_event("x", lag_ms=25 * 3600 * 1000))
    assert not per._is_fresh(_event("x", lag_ms=None, event_time=None))


def test_memory_peer_propagation_mu_to_sndk():
    ev = _event("Micron downgraded by Bernstein on expected DRAM chip pricing peak")
    result = per.classify_position(_pos("US.SNDK"), _base(), [ev], [], AS_OF)
    assert result["verdict"] == "SHADOW_EXIT_CANDIDATE"
    assert result["via_peer"] is True
    assert result["primary"]["via_peer"] == "MU"


def test_no_peer_propagation_outside_memory_group():
    ev = _event("Nvidia downgraded by Bernstein", symbols=("US.NVDA",))
    result = per.classify_position(_pos("US.AMD"), _base(), [ev], [], AS_OF)
    assert result["verdict"] == "NO_CHANGE"


def test_conflict_suppresses_candidate():
    adverse = _event("Micron downgraded by Bernstein on expected DRAM chip pricing peak", event_id="ev-neg")
    supportive = _event("Sandisk: The Market Is Getting The NAND Cycle Wrong (Rating Upgrade)",
                        symbols=("US.SNDK",), first_seen="2026-12-07T19:15:00+00:00",
                        event_time="2026-12-07T18:52:36+00:00", lag_ms=1344000, event_id="ev-pos")
    late_as_of = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    result = per.classify_position(_pos("US.SNDK"), _base(), [adverse, supportive], [], late_as_of)
    assert result["verdict"] == "CONFLICT"
    assert result["conflict_et_dates"] == ["2026-12-07"]


def test_short_direction_roles_swap():
    downgrade = _event("Micron downgraded by Bernstein", symbols=("US.MU",))
    upgrade = _event("Micron upgraded on pricing power", symbols=("US.MU",), event_id="ev-up")
    short = _pos("US.MU", direction="SHORT")
    assert per.classify_position(short, _base(), [downgrade], [], AS_OF)["verdict"] == "NO_CHANGE"
    assert per.classify_position(short, _base(), [upgrade], [], AS_OF)["verdict"] == "SHADOW_EXIT_CANDIDATE"


def test_summary_only_adverse_is_review_not_candidate():
    ev = _event("Micron: what investors should watch", lag_ms=3600000)
    ev["summary"] = "Analysts downgrade the stock on pricing peak concerns."
    result = per.classify_position(_pos("US.MU"), _base(), [ev], [], AS_OF)
    assert result["verdict"] == "REVIEW"


def test_run_idempotent_and_record_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(per.ENV_FLAG, "1")
    trade_db, event_db, news_db = tmp_path / "t.db", tmp_path / "e.db", tmp_path / "n.db"
    tc = _mk_trade_db(trade_db); _ins_trade(tc, 1); tc.close()
    ec = _mk_event_db(event_db); _ins_event(ec); ec.close()
    nc = _mk_news_db(news_db); nc.close()
    kline = tmp_path / "k.json"
    kline.write_text(json.dumps({"symbols": {"US.SNDK": {
        "autype": "NONE", "source": "test_unadjusted", "bars": [
        {"time": "2026-12-07 00:00:00", "open": 90.0, "close": 92.0}]}}}))
    out = tmp_path / "out"
    argv = ["--trade-db", str(trade_db), "--event-db", str(event_db), "--news-db", str(news_db),
            "--kline", str(kline), "--overnight-dir", str(tmp_path / "ov"),
            "--output-dir", str(out), "--as-of", "2026-12-07T14:00:00+00:00"]
    assert per.main(argv) == 0
    first = (out / "pairs.jsonl").read_text().strip().splitlines()
    assert per.main(argv) == 0
    second = (out / "pairs.jsonl").read_text().strip().splitlines()
    assert len(first) == len(second) == 1
    pair = json.loads(first[0])
    assert pair["verdict"] == "SHADOW_EXIT_CANDIDATE" and pair["via_peer"] is True
    latest = json.loads((out / "latest.json").read_text())
    assert latest["production_write"] is False and latest["orders_placed"] == 0
    assert latest["metrics"]["pairs_total"] == 1
    # 交易库未被写入 (仍只有 fixture 1 行, 无 exit)
    check = sqlite3.connect(str(trade_db))
    assert check.execute("SELECT COUNT(*) FROM trade_records").fetchone()[0] == 1
    assert check.execute("SELECT exit_time FROM trade_records WHERE id=1").fetchone()[0] is None
    check.close()


def test_settlement_math_long():
    pair = {"identity": "x", "trade_id": 1, "verdict_ts_utc": "2026-12-07T13:15:00+00:00"}
    trade = {"symbol": "US.SNDK", "direction": "LONG", "quantity": 10, "entry_price": 100.0,
             "exit_time": "2026-12-07T14:30:00+00:00", "exit_price": 85.0, "fees_est": 1.99}
    kline = {"US.SNDK": {"autype": "NONE", "source": "test_unadjusted",
                         "bars": [{"time": "2026-12-07 00:00:00", "open": 90.0, "close": 92.0}]}}
    s = per.settle_candidate(pair, trade, kline, {})
    assert s["status"] == "settled" and s["price_source"] == "rth_open_proxy"
    # shadow=(90-100)*10-1.99-0.9=-102.89; actual=(85-100)*10-1.99=-151.99; delta=+49.10
    assert s["delta_usd"] == pytest.approx(49.10, abs=1e-6)
    assert s["winner_miss"] is False


def test_settlement_qfq_daily_leg_is_unknown_and_candidate_survives():
    pair = {"identity": "split", "trade_id": 1,
            "verdict_ts_utc": "2026-12-07T13:15:00+00:00"}
    trade = {"symbol": "US.SNDK", "direction": "SHORT", "quantity": 10,
             "entry_price": 800.0, "exit_time": "2026-12-07T14:30:00+00:00",
             "exit_price": 790.0, "fees_est": 1.99}
    kline = {"US.SNDK": {"autype": "QFQ", "source": "futu_test", "bars": [
        {"time": "2026-12-07 00:00:00", "open": 100.0, "close": 98.0}]}}

    result = per.settle_candidate(pair, trade, kline, {})

    assert result["trade_id"] == 1
    assert result["status"] == "basis_mismatch"
    assert result["pnl_status"] == "UNKNOWN"
    assert result["delta_usd"] is None
    assert result["daily_bar_basis"]["basis"] == "QFQ"


def test_settlement_awaiting_data_no_fabrication():
    pair = {"identity": "x", "trade_id": 1, "verdict_ts_utc": "2026-12-07T13:15:00+00:00"}
    trade = {"symbol": "US.ASML", "direction": "LONG", "quantity": 1, "entry_price": 1373.55,
             "exit_time": None, "exit_price": None, "fees_est": None}
    s = per.settle_candidate(pair, trade, {}, {})
    assert s["status"] == "awaiting_data" and s["delta_usd"] is None


def test_next_open_target():
    mk = lambda s: datetime.fromisoformat(s)
    assert per._next_open_target(mk("2026-12-07T08:15:00-05:00")) == date(2026, 12, 7)
    assert per._next_open_target(mk("2026-12-07T10:00:00-05:00")) == date(2026, 12, 8)
    assert per._next_open_target(mk("2026-12-04T20:00:00-05:00")) == date(2026, 12, 7)  # Fri→Mon


def test_zero_production_write_static():
    src = Path(per.__file__).read_text(encoding="utf-8")
    upper = src.upper()
    for forbidden in ("INSERT INTO", "UPDATE TRADE_RECORDS", "DELETE FROM", "PLACE_ORDER",
                      "NOTIFIER", "WEBHOOK"):
        assert forbidden not in upper, forbidden
    assert "sqlite3.connect(" not in src  # 只允许 _open_ro (mode=ro) 开库


def test_prereg_constants():
    assert per.DEADLINE_ET == date(2027, 1, 31)
    assert per.SAMPLE_GATE_PAIRS == 30 and per.SAMPLE_GATE_ET_DAYS == 10
    assert per.MEMORY_GROUP == ("MU", "SNDK", "WDC", "STX")
    assert per.FRESH_MAX_LAG_MS == 86400000
    assert per.FEE_FLOOR_USD == 1.99 and per.SLIPPAGE_BPS_RTH_OPEN == 10


# --- 输入卫生回归 (2026-12-08 激活前修复: news.google.com 跳转 URL → GOOG 全 feed 假阳性) ---

def _goog_terms():
    return _alias_terms("GOOG", per.EXTRA_ALIASES.get("GOOG", ()))


def _rss_row(headline, summary):
    return {
        "event_id": "ev-url-fp", "source_id": "GOOGLE_NEWS_RSS", "source_tier": "T2",
        "source_url": "https://news.google.com/rss/articles/XYZ", "event_type": "NEWS_DISCOVERY",
        "event_time": "2026-12-07T14:42:19+00:00", "headline": headline, "summary": summary,
        "facts_json": "{}", "status": "UNVERIFIED", "confidence": None,
        "reasoning_version": None, "first_seen_at": "2026-12-07T15:29:10+00:00",
        "published_to_seen_ms": 2811793, "event_meta_json": "{}",
    }


def test_google_news_redirect_url_not_relevant_to_goog():
    title = "FCC proposes to fine another provider for Lifeline fraud - Light Reading"
    row = _rss_row(title, f'<a href="https://news.google.com/rss/articles/XYZ?oc=5">{title}</a>')
    # 原始转换器会因 summary 里的 news.google.com 域名假阳性 (回归锁)
    raw = per._ORIG_EVENT_FROM_ROW(row)
    assert _relevance(raw, "GOOG", _goog_terms())["direct"] is True
    # 本进程咽喉净化后必须不再相关
    clean = per._ers._event_from_row(row)
    rel = _relevance(clean, "GOOG", _goog_terms())
    assert rel["direct"] is False, rel
    assert "news.google.com" not in clean["summary"]


def test_genuine_google_headline_still_relevant():
    row = _rss_row("Google raises AI capex guidance after earnings beat", "")
    clean = per._ers._event_from_row(row)
    rel = _relevance(clean, "GOOG", _goog_terms())
    assert rel["direct"] is True
    assert "Google" in rel["matched_terms"]


def test_sanitize_text_strips_tags_urls_entities():
    text = '<a href="https://news.google.com/x">Google &amp; FCC</a> see https://t.co/abc now'
    assert per._sanitize_text(text) == "Google & FCC see now"
    assert per._sanitize_text(None) == "" and per._sanitize_text("") == ""


def test_hygiene_patch_process_local_shared_file_untouched():
    assert per._ers._event_from_row is per._sanitized_event_from_row
    assert per._ORIG_EVENT_FROM_ROW is not per._sanitized_event_from_row
    shared = Path(per._ers.__file__).read_text(encoding="utf-8")
    assert "_sanitize_text" not in shared  # 共享引擎文件零改动, EXT 独立进程不受影响


def test_dry_run_zero_write_and_no_double_count(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(per.ENV_FLAG, "1")
    trade_db, event_db, news_db = tmp_path / "t.db", tmp_path / "e.db", tmp_path / "n.db"
    tc = _mk_trade_db(trade_db); _ins_trade(tc, 1); tc.close()
    ec = _mk_event_db(event_db); _ins_event(ec); ec.close()
    nc = _mk_news_db(news_db); nc.close()
    out = tmp_path / "out"
    argv = ["--trade-db", str(trade_db), "--event-db", str(event_db), "--news-db", str(news_db),
            "--kline", str(tmp_path / "k.json"), "--overnight-dir", str(tmp_path / "ov"),
            "--output-dir", str(out), "--as-of", "2026-12-07T14:00:00+00:00", "--dry"]
    assert per.main(argv) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["preview"]["metrics"]["pairs_total"] == 1  # 0 存量 + 1 新, 非 2
    assert preview["preview"]["counts"]["pairs_new"] == 1
    assert not out.exists()  # dry 零写
