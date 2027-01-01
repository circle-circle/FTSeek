"""盘后 DA 覆盖车道记录仪契约测试 (DEB-20261205 §14/§15 S0)。纯函数 + 内存库装配。"""
import json
import sqlite3

import pytest

from scripts.afterhours_da_lane_shadow import (
    build_rows,
    classify_lane,
    close_trigger_hits,
    confirmation_state,
    expected_direction,
    implied_direction,
    paper_returns,
    stop_breached_at_close,
    summarize,
    window_quality,
)


def _da(direction="BUY", thesis="t", skip_reason="", created="2026-12-03T13:30:00+00:00",
        stop_loss=470.0, raw=None):
    return {"direction": direction, "thesis": thesis, "skip_reason": skip_reason,
            "created_at": created, "stop_loss": stop_loss, "raw": raw or {}}


def test_implied_direction_mirrors_rfc099():
    assert implied_direction(2.9) == "LONG"
    assert implied_direction(3.0) == "SHORT"
    assert implied_direction(-5.0) == "LONG"
    assert implied_direction(9.0, short_allow=False) == "LONG"


def test_expected_direction_research_arm_is_long_by_code():
    assert expected_direction("research_momentum", 7.18) == ("LONG", "research_arm_default_long")
    assert expected_direction("strict", 7.18) == ("SHORT", "strict_arm_mirror")
    assert expected_direction("strict", 1.0) == ("LONG", "strict_arm_mirror")
    assert expected_direction(None, None, "SELL_SHORT") == ("SHORT", "recorded_side")
    assert expected_direction(None, None) == ("LONG", "unknown_change_default_long")


def test_lane_a_and_b():
    assert classify_lane([_da("BUY")], "LONG")[0] == "A"
    assert classify_lane([_da("SELL_SHORT")], "LONG")[0] == "B"
    assert classify_lane([_da("SELL_SHORT")], "SHORT")[0] == "A"


def test_lane_c1_vs_d_not_nominated():
    assert classify_lane([_da("SKIP", thesis="", skip_reason="entry_confirm_reversed")], "LONG")[0] == "C1"
    assert classify_lane([_da("SKIP", thesis="", skip_reason="非当前通道候选(bridge未提名/无方向)")], "LONG")[0] == "D"
    assert classify_lane([], "LONG")[0] == "D"


def test_lane_uses_latest_live_row():
    rows = [_da("BUY"), _da("SELL_SHORT", created="2026-12-03T13:40:00+00:00")]
    assert classify_lane(rows, "LONG")[0] == "B"


def test_close_trigger_hits_and_deadline():
    trig = [{"metric": "收盘价", "operator": ">", "value": "469.64", "deadline": "2026-12-03"},
            {"metric": "收盘价", "operator": "<", "value": "400", "deadline": "2026-12-05"},
            {"metric": "量比", "operator": ">", "value": "2.0", "deadline": "2026-12-03"},
            {"metric": "收盘价", "operator": ">", "value": "100", "deadline": "2026-12-01"}]
    hits = close_trigger_hits(trig, 490.43, "2026-12-03")
    assert hits == ["收盘价>469.64(deadline 2026-12-03)"]
    assert close_trigger_hits(trig, None, "2026-12-03") == []
    assert close_trigger_hits([], 490.0, "2026-12-03") == []


def test_stop_breached_direction_aware():
    assert stop_breached_at_close("SELL_SHORT", 490.43, 472.5) is True
    assert stop_breached_at_close("SELL_SHORT", 460.0, 472.5) is False
    assert stop_breached_at_close("BUY", 460.0, 472.5) is True
    assert stop_breached_at_close("BUY", None, 472.5) is None


def test_confirmation_ttl_and_distance():
    st = confirmation_state({"ttl_min": 120, "price_level": 461.5},
                            "2026-12-03T13:39:00+00:00", "2026-12-03T22:47:00+00:00", 490.99)
    assert st["ttl_expired"] is True
    assert st["age_min"] == pytest.approx(548.0)
    assert st["dist_pct"] == pytest.approx(6.39, abs=0.01)
    fresh = confirmation_state({"ttl_min": 120, "price_level": 100.0},
                               "2026-12-03T13:39:00+00:00", "2026-12-03T14:00:00+00:00", 101.0)
    assert fresh["ttl_expired"] is False


def test_paper_returns_sign_and_missing():
    bar = {"open": 110.0, "close": 90.0, "basis": "NONE"}
    assert paper_returns("LONG", 100.0, bar)["paper_open_pct"] == pytest.approx(10.0)
    assert paper_returns("SHORT", 100.0, bar)["paper_open_pct"] == pytest.approx(-10.0)
    assert paper_returns("LONG", 100.0, None) == {"paper_open_pct": None, "paper_close_pct": None}


def test_paper_returns_qfq_raw_decision_price_is_unknown():
    result = paper_returns("SHORT", 800.0,
                           {"open": 100.0, "close": 90.0, "basis": "QFQ"})
    assert result["paper_open_pct"] is None
    assert result["paper_close_pct"] is None
    assert result["paper_status"] == "UNKNOWN"
    assert result["basis_status"] == "basis_mismatch"


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE playbook_instructions (id INTEGER PRIMARY KEY, symbol TEXT, date TEXT, "
              "direction TEXT, skip_reason TEXT, thesis TEXT, created_at TEXT, stop_loss REAL, "
              "raw_instruction_json TEXT)")
    c.execute("CREATE TABLE trade_records (symbol TEXT, trade_date TEXT, entry_session TEXT, "
              "decision_id TEXT, direction TEXT, entry_time TEXT, exit_time TEXT, entry_price REAL, "
              "pnl_net REAL, exit_reason TEXT)")
    return c


def _funnel_row(sym="US.AMD", ts="2026-12-03T22:47:00+00:00", price=490.99, chg=7.18, stage="ordered"):
    return {"symbol": sym, "ts": ts, "price": price, "change_pct": chg, "volume": 1000,
            "source": "research_watchlist", "gate_mode": "research_momentum", "stage": stage}


def test_build_rows_actual_outcome_and_b_lane():
    c = _conn()
    c.execute("INSERT INTO playbook_instructions VALUES (1,'US.AMD','2026-12-03','SELL_SHORT','','t',"
              "'2026-12-03T13:39:00+00:00',472.5,'{\"confirmation\":{\"ttl_min\":180,\"price_level\":461.5},"
              "\"invalidation_triggers\":[{\"metric\":\"收盘价\",\"operator\":\">\",\"value\":\"469.64\",\"deadline\":\"2026-12-03\"}]}')")
    c.execute("INSERT INTO trade_records VALUES ('US.AMD','2026-12-03','afterhours','EXT-1','LONG',"
              "'2026-12-03T17:47:00-05:00','2026-12-04T09:31:00-05:00',490.99,-276.2,'OVERNIGHT_GAP_STOP')")
    cache = {"US.AMD": {"autype": "NONE", "source": "test_unadjusted",
                        "bars": [{"time": "2026-12-03 00:00:00", "open": 460, "close": 490.43},
                                 {"time": "2026-12-04 00:00:00", "open": 465.19, "close": 451.14}]}}
    rows = build_rows(c, {"2026-12-03": {"US.AMD": _funnel_row()}}, cache)
    r = rows["2026-12-03"]["US.AMD"]
    assert r["lane"] == "B" and r["would_block_under_s1"] is True
    assert r["outcome_kind"] == "actual" and r["actual_pnl_net"] == -276.2
    assert r["stop_breached_at_close"] is True
    assert r["close_trigger_hits"] == ["收盘价>469.64(deadline 2026-12-03)"]
    assert r["confirmation"]["ttl_expired"] is True


def test_build_rows_paper_and_pending():
    c = _conn()
    cache = {"US.XOM": {"autype": "NONE", "source": "test_unadjusted",
                        "bars": [{"time": "2026-12-03 00:00:00", "open": 160, "close": 162.0},
                                 {"time": "2026-12-04 00:00:00", "open": 165.0, "close": 160.0}]},
             "US.YYY": {"autype": "NONE", "source": "test_unadjusted",
                        "bars": [{"time": "2026-12-03 00:00:00", "open": 10, "close": 10.0}]}}
    days = {"2026-12-03": {"US.XOM": _funnel_row("US.XOM", price=162.59, chg=0.76, stage="selected"),
                           "US.YYY": _funnel_row("US.YYY", price=10.0, chg=1.0, stage="selected")}}
    rows = build_rows(c, days, cache)
    x = rows["2026-12-03"]["US.XOM"]
    assert x["lane"] == "D" and x["outcome_kind"] == "paper"
    assert x["paper_open_pct"] == pytest.approx(1.482, abs=0.01)
    assert rows["2026-12-03"]["US.YYY"]["outcome_kind"] == "pending_next_bar"


def test_summarize_splits_blocked_vs_kept():
    rows = {"2026-12-03": {
        "US.AMD": {"lane": "B", "would_block_under_s1": True, "outcome_kind": "actual", "actual_pnl_net": -276.2},
        "US.AVGO": {"lane": "A", "would_block_under_s1": False, "outcome_kind": "actual", "actual_pnl_net": 17.0},
        "US.XOM": {"lane": "D", "would_block_under_s1": True, "outcome_kind": "paper", "paper_open_pct": 1.5},
    }}
    s = summarize(rows)
    assert s["n_days"] == 1 and s["n_candidates"] == 3
    assert s["lanes"] == {"B": 1, "A": 1, "D": 1}
    assert s["actual_blocked"] == {"n": 1, "sum": -276.2, "mean": -276.2}
    assert s["actual_kept"]["sum"] == 17.0
    assert s["paper_open_blocked_pct"]["n"] == 1


def test_load_candidates_includes_paused_executions(tmp_path, monkeypatch):
    """R1 暂停期: 被拦的下单须仍进 S0 人群 (含严格臂, 研究漏斗看不到它们)。"""
    from scripts import afterhours_da_lane_shadow as lane

    monkeypatch.setattr(lane, "FUNNEL", tmp_path / "none_funnel.jsonl")
    monkeypatch.setattr(lane, "RISK_SHADOW", tmp_path / "none_risk.jsonl")
    audit = tmp_path / "exec.jsonl"
    audit.write_text(
        json.dumps({"ts": "2026-12-08T02:00:00Z", "skip": "afterhours_new_entry_paused",
                    "symbol": "US.ORCL", "session": "afterhours", "side": "LONG",
                    "gate_mode": "strict", "price": 108.09}) + "\n"
        + json.dumps({"ts": "2026-12-08T02:00:00Z", "skip": "other", "symbol": "US.XXX"}) + "\n"
    )
    monkeypatch.setattr(lane, "EXECUTIONS", audit)
    days = lane._load_candidates("2026-12-01")
    # 2026-12-08T02:00Z = 2026-12-07 21:00 ET
    assert list(days) == ["2026-12-07"]
    item = days["2026-12-07"]["US.ORCL"]
    assert item["stage"] == "paused" and item["recorded_side"] == "LONG"
    assert item["gate_mode"] == "strict" and item["price"] == 108.09
    assert item["sources"] == ["paused_execution"] and item["paused_execution"] is True


def test_load_candidates_merges_pause_into_existing_funnel_in_both_orders(tmp_path, monkeypatch):
    from scripts import afterhours_da_lane_shadow as lane

    funnel = tmp_path / "funnel.jsonl"
    funnel.write_text(
        json.dumps({"trade_date": "2026-12-07", "symbol": "US.MSFT", "session": "afterhours",
                    "stage": "ordered", "ts": "2026-12-07T21:55:00Z", "price": 459.7,
                    "source": "research_watchlist", "gate_mode": "research_momentum"}) + "\n"
        + json.dumps({"trade_date": "2026-12-07", "symbol": "US.PDD", "session": "afterhours",
                      "stage": "ordered", "ts": "2026-12-07T22:05:00Z", "price": 87.0,
                      "source": "research_watchlist", "gate_mode": "research_momentum"}) + "\n",
        encoding="utf-8")
    audit = tmp_path / "exec.jsonl"
    audit.write_text(
        json.dumps({"ts": "2026-12-07T22:02:09Z", "skip": "afterhours_new_entry_paused",
                    "symbol": "US.MSFT", "side": "LONG", "price": 459.7}) + "\n"
        + json.dumps({"ts": "2026-12-07T22:02:09Z", "skip": "afterhours_new_entry_paused",
                      "symbol": "US.PDD", "side": "LONG", "price": 87.0}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr(lane, "FUNNEL", funnel)
    monkeypatch.setattr(lane, "RISK_SHADOW", tmp_path / "none_risk.jsonl")
    monkeypatch.setattr(lane, "EXECUTIONS", audit)

    items = lane._load_candidates("2026-12-01")["2026-12-07"]
    for sym in ("US.MSFT", "US.PDD"):
        assert items[sym]["sources"] == ["paused_execution", "research_watchlist"]
        assert items[sym]["paused_execution"] is True
        assert items[sym]["recorded_side"] == "LONG"
    assert items["US.MSFT"]["ts"] == "2026-12-07T21:55:00+00:00"
    assert items["US.PDD"]["ts"] == "2026-12-07T22:02:09+00:00"


def test_window_quality_marks_current_afterhours_partial_until_20_et():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    days = {"2026-12-04": {}, "2026-12-07": {}}
    et = ZoneInfo("America/New_York")
    result = window_quality(days, datetime(2026, 12, 7, 19, 45, tzinfo=et))
    assert result["all_complete"] is False
    assert result["complete_dates"] == ["2026-12-04"]
    assert result["partial_dates"] == ["2026-12-07"]
    assert window_quality(days, datetime(2026, 12, 7, 20, 5, tzinfo=et))["all_complete"] is True


def test_summarize_counts_paused_execution():
    rows = {"2026-12-07": {"US.MSFT": {
        "lane": "D", "would_block_under_s1": True, "outcome_kind": "pending_next_bar",
        "paused_execution": True,
    }}}
    assert summarize(rows)["n_paused_execution"] == 1
