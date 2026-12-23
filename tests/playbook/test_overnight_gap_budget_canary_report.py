"""RFC-225 实臂无回补结算口径。"""
import json
import sqlite3

import pytest

from scripts import overnight_gap_budget_canary_report as report


def event(direction="LONG", fill=99.0, fee=2.0):
    return {
        "plan": {"reference_price": 100.0, "qty_before": 10},
        "remaining_qty": 6, "qty": 4, "filled_price": fill,
        "fee_breakdown": {"exit": {"total": fee}},
    }


def test_long_adverse_gap_actual_remaining_vs_no_trim():
    out = report.settle_event(event(), "LONG", "2026-12-09", 90.0)
    assert out["actual_gap_pnl"] == -60
    assert out["no_trim_gap_pnl"] == -100
    assert out["delta_gross"] == 40
    assert out["trim_slippage_usd"] == 4
    assert out["delta_net"] == 34
    assert out["winner_miss"] is False


def test_favorable_gap_and_cost_mark_winner_miss():
    out = report.settle_event(event(fill=100.0), "LONG", "2026-12-09", 110.0)
    assert out["delta_gross"] == -40
    assert out["delta_net"] == -42
    assert out["winner_miss"] is True


def test_short_direction_and_buyback_slippage():
    out = report.settle_event(event(fill=101.0), "SHORT", "2026-12-09", 110.0)
    # SHORT 遇上涨: actual=-60, no-trim=-100 ⇒ 少亏 40；回补滑点=(101-100)*4=4。
    assert out["actual_gap_pnl"] == -60 and out["delta_gross"] == 40
    assert out["trim_slippage_usd"] == 4 and out["delta_net"] == 34


def test_missing_exit_fee_is_unknown_not_zero():
    out = report.settle_event(event(fee=None), "LONG", "2026-12-09", 90.0)
    assert out["delta_net"] is None and out["winner_miss"] is None


def test_quantity_identity_fail_closed():
    bad = event()
    bad["remaining_qty"] = 5
    with pytest.raises(ValueError, match="quantity identity"):
        report.settle_event(bad, "LONG", "2026-12-09", 90.0)


def test_aggregate_ex_max_and_unknown_excluded():
    good = report.settle_event(event(), "LONG", "d", 90.0)
    bad = report.settle_event(event(fill=100), "LONG", "d", 110.0)
    unknown = report.settle_event(event(fee=None), "LONG", "d", 90.0)
    out = report.aggregate([good, bad, unknown])
    assert out["events"] == 3 and out["settled"] == 2
    assert out["sum_delta_net"] == -8  # 34 - 42
    assert out["winner_miss_n"] == 1
    assert out["sum_delta_net_ex_max_abs_event"] == 34  # 剔 |−42| 最大绝对贡献
    assert out["sum_delta_net_ex_top2_abs_events"] == 0
    assert out["sum_trim_exit_fee_est"] == 4
    assert out["sum_trim_slippage_usd"] == 4
    assert out["sum_trim_total_cost_usd"] == 8
    assert out["trim_cost_known_n"] == 2 and out["trim_cost_unknown_n"] == 1


def test_day_cluster_uses_complete_et_days_and_reports_power():
    rows = [
        {"date_et": "2026-12-08", "delta_net": 10.0},
        {"date_et": "2026-12-08", "delta_net": -2.0},
        {"date_et": "2026-12-09", "delta_net": -4.0},
        {"date_et": "2026-12-10", "delta_net": 2.0},
        {"date_et": "2026-12-11", "delta_net": None},
    ]
    out = report.day_clustered_delta_net(rows)
    assert out["n_days"] == 3 and out["excluded_incomplete_days"] == 1
    assert out["daily_totals"] == [
        {"date_et": "2026-12-08", "delta_net": 8.0},
        {"date_et": "2026-12-09", "delta_net": -4.0},
        {"date_et": "2026-12-10", "delta_net": 2.0},
    ]
    assert out["mean_delta_net_usd_per_day"] == 2.0
    assert out["sd_usd_per_day"] == 6.0
    se = 6.0 / (3 ** 0.5)
    assert out["se_usd_per_day"] == pytest.approx(se, abs=1e-4)
    assert out["t"] == pytest.approx(2.0 / se, abs=1e-4)
    assert out["mde80_usd_per_day"] == pytest.approx(2.8016 * se, abs=1e-4)
    assert out["effect_abs_gt_mde80"] is False
    critical80 = report.student_t.ppf(0.90, 2)
    critical95 = report.student_t.ppf(0.975, 2)
    assert out["ci80"] == pytest.approx([2.0 - critical80 * se, 2.0 + critical80 * se], abs=1e-4)
    assert out["ci95"] == pytest.approx([2.0 - critical95 * se, 2.0 + critical95 * se], abs=1e-4)
    assert out["descriptive_only"] is True


def test_day_cluster_zero_variance_and_insufficient_days_stay_explicit():
    out = report.day_clustered_delta_net([
        {"date_et": "d1", "delta_net": 5.0}, {"date_et": "d2", "delta_net": 5.0}])
    assert out["t"] is None and out["mde80_usd_per_day"] == 0
    assert out["effect_abs_gt_mde80"] is True
    assert out["ci80"] == [5.0, 5.0] and out["ci95"] == [5.0, 5.0]
    one = report.day_clustered_delta_net([{"date_et": "d1", "delta_net": -2.0}])
    assert one["n_days"] == 1 and one["mean_delta_net_usd_per_day"] == -2.0
    assert one["ci80"] is None and one["mde80_usd_per_day"] is None
    unknown = report.day_clustered_delta_net([{"date_et": "d1", "delta_net": None}])
    assert unknown["n_days"] == 0 and unknown["excluded_incomplete_days"] == 1


# ── F1-b（2026-12-10 修尺子）：run() 当日即平排除口径 ──────────────────────────

def _canary_event(date_et="2026-12-09"):
    return {
        "date_et": date_et,
        "plan": {"reference_price": 100.0, "qty_before": 10},
        "remaining_qty": 6, "qty": 4, "filled_price": 99.0,
        "fee_breakdown": {"exit": {"total": 2.0}},
    }


def _meta(date_et="2026-12-09"):
    return json.dumps({"overnight_gap_budget_canary": {"events": [_canary_event(date_et)]}})


def _setup(tmp_path, trades, symbols, entry_time="2026-12-09T10:00:00-05:00"):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE trade_records (id INTEGER, symbol TEXT, direction TEXT, "
        "metadata_json TEXT, exit_reason TEXT, exit_time TEXT, realized_pnl REAL, "
        "pnl_net REAL, source_type TEXT, entry_time TEXT)")
    for t in trades:
        con.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (*t, entry_time))
    con.commit()
    con.close()
    kl = tmp_path / "k.json"
    kl.write_text(json.dumps({"symbols": symbols}), encoding="utf-8")
    return db, kl


_NEXT_BAR = {"US.MSFT": {"bars": [{"time": "2026-12-10T09:30:00", "open": 90.0}]}}


def test_defer_cancel_measurement_groups_candidates_and_preserves_unknown():
    out = report.defer_cancel_measurement([
        {"reason": "same_day_exit_no_overnight_exposure", "first_night": True,
         "trim_slippage_usd": -0.13, "trim_fee_est": 1.993, "trim_total_cost_usd": 1.863},
        {"reason": "next_day_premarket_exit_before_open", "first_night": False,
         "trim_slippage_usd": 0.23, "trim_fee_est": 2.1281, "trim_total_cost_usd": 2.3581},
        {"reason": "same_day_exit_no_overnight_exposure", "first_night": None,
         "trim_slippage_usd": None, "trim_fee_est": None, "trim_total_cost_usd": None},
    ])
    assert out["economic_verdict_eligible"] is False and out["candidate_events"] == 3
    assert out["first_night_candidate_events"] == 1
    same_day = out["by_reason"]["same_day_exit_no_overnight_exposure"]
    assert same_day["candidate_action"] == "REVIEW_CANCEL"
    assert same_day["events"] == 2 and same_day["known_cost_n"] == 1 and same_day["unknown_cost_n"] == 1
    assert same_day["first_night_events"] == 1 and same_day["night_unknown_n"] == 1
    assert same_day["observed_trim_total_cost_usd"] == 1.863
    premarket = out["by_reason"]["next_day_premarket_exit_before_open"]
    assert premarket["candidate_action"] == "REVIEW_DEFER_TO_PREMARKET"
    assert premarket["later_night_events"] == 1
    assert premarket["observed_trim_slippage_usd"] == 0.23
    assert premarket["observed_trim_fee_usd"] == 2.1281
    assert premarket["observed_trim_total_cost_usd"] == 2.3581
    assert report.defer_cancel_measurement([{"reason": "unrelated exclusion"}])["candidate_events"] == 0


def test_same_day_exit_excluded_even_if_next_bar_exists(tmp_path):
    # MSFT2007 形态：减仓 ET 日 == 退出 ET 日（PRE_CLOSE_EXIT），从未隔夜。
    trades = [(2007, "US.MSFT", "SHORT", _meta(), "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["events"] == [] and out["pending"] == []
    assert out["aggregate"]["events"] == 0
    assert len(out["intraday_exit_excluded"]) == 1
    ex = out["intraday_exit_excluded"][0]
    assert ex["trade_id"] == 2007 and ex["exit_reason"] == "PRE_CLOSE_EXIT"
    assert ex["reason"] == "same_day_exit_no_overnight_exposure"
    # F1-a 前置测量: 冗余腿代价描述 (费用与 settle_event 同源 fee_breakdown.exit.total)
    assert ex["trim_qty"] == 4 and ex["trim_price"] == 99.0 and ex["trim_fee_est"] == 2.0
    # F1-a FULL 代价 (DEB-20261208 §10.10): SHORT 回补 fill99<ref100 ⇒ 滑点(99-100)*4=-4;
    # total=滑点+费用=-4+2=-2 (与 settle_event cost 同口径)。
    assert ex["trim_slippage_usd"] == -4.0 and ex["trim_total_cost_usd"] == -2.0
    measurement = out["defer_cancel_measurement"]["by_reason"][ex["reason"]]
    assert measurement["candidate_action"] == "REVIEW_CANCEL"
    assert measurement["first_night_events"] == 1
    assert measurement["observed_trim_total_cost_usd"] == -2.0
    coverage = out["measurement_coverage"]
    assert coverage["event_nights_observed"] == 1
    assert coverage["first_night_events"] == 1
    assert coverage["later_night_events"] == 0 and coverage["night_unknown_n"] == 0
    assert out["day_clustered_delta_net"]["n_days"] == 0


def test_defer_cancel_measurement_distinguishes_later_night(tmp_path):
    trades = [(2007, "US.MSFT", "SHORT", _meta(), "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR, entry_time="2026-12-08T10:00:00-05:00")
    measurement = report.run(db, kl)["defer_cancel_measurement"]
    assert measurement["first_night_candidate_events"] == 0
    group = measurement["by_reason"]["same_day_exit_no_overnight_exposure"]
    assert group["later_night_events"] == 1 and group["night_unknown_n"] == 0


def test_next_day_premarket_exit_is_excluded_with_precise_time(tmp_path):
    # 12-09 减仓, 12-10 08:00 ET 盘前已退 ⇒ 未持有到 12-10 开盘。
    trades = [(2001, "US.MSFT", "LONG", _meta(), "PREMARKET_EXIT",
               "2026-12-10T08:00:00-05:00", 5.0, 3.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["events"] == [] and out["pending"] == []
    assert len(out["intraday_exit_excluded"]) == 1
    ex = out["intraday_exit_excluded"][0]
    assert ex["reason"] == "next_day_premarket_exit_before_open"
    assert ex["exit_time"] == "2026-12-10T08:00:00-05:00"
    assert ex["next_bar_date"] == "2026-12-10"


def test_next_day_rth_exit_still_settles(tmp_path):
    # 12-10 10:00 ET 退出: 已跨过 09:30 开盘, 是合法 RTH 隔夜样本。
    trades = [(2001, "US.MSFT", "LONG", _meta(), "RTH_EXIT",
               "2026-12-10T10:00:00-05:00", 5.0, 3.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["intraday_exit_excluded"] == []
    assert len(out["events"]) == 1 and out["events"][0]["trade_id"] == 2001


def test_next_day_date_only_exit_is_not_guessed(tmp_path):
    # date-only 无时刻 ⇒ 不判"开盘前", 保持原结算口径 (不排除)。
    trades = [(2001, "US.MSFT", "LONG", _meta(), "RTH_EXIT",
               "2026-12-10", 5.0, 3.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["intraday_exit_excluded"] == []
    assert len(out["events"]) == 1


def test_next_day_exit_still_settles_as_overnight(tmp_path):
    trades = [(2001, "US.MSFT", "LONG", _meta(), "SL_TRAIL_LOCK",
               "2026-12-10T10:00:00-05:00", 5.0, 3.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["intraday_exit_excluded"] == []
    assert len(out["events"]) == 1 and out["aggregate"]["settled"] == 1


def test_open_position_no_next_bar_is_pending_not_excluded(tmp_path):
    trades = [(2014, "US.PDD", "LONG", _meta(), "", None, None, None, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, {"US.PDD": {"bars": []}})
    out = report.run(db, kl)
    assert out["intraday_exit_excluded"] == [] and out["events"] == []
    assert out["pending"] == [{"trade_id": 2014, "date_et": "2026-12-09"}]


def test_open_position_with_next_bar_settles(tmp_path):
    trades = [(2014, "US.MSFT", "LONG", _meta(), "", "", None, None, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["intraday_exit_excluded"] == []
    assert len(out["events"]) == 1


def test_mixed_cohort_aggregate_counts_only_overnight(tmp_path):
    trades = [
        (2007, "US.MSFT", "SHORT", _meta(), "PRE_CLOSE_EXIT",
         "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM"),
        (2001, "US.MSFT", "LONG", _meta(), "SL_TRAIL_LOCK",
         "2026-12-10T10:00:00-05:00", 5.0, 3.0, "PLAYBOOK_SIM"),
    ]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert len(out["intraday_exit_excluded"]) == 1
    assert out["aggregate"]["events"] == 1 and out["aggregate"]["settled"] == 1


def test_non_playbook_sim_ignored(tmp_path):
    trades = [(9, "US.MSFT", "SHORT", _meta(), "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 1.0, 1.0, "PLAYBOOK_REAL")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["events"] == [] and out["intraday_exit_excluded"] == []


# ── F1-a FULL 代价（2026-12-10 修尺子，DEB-20261208 §10.10）：冗余腿滑点+总成本 ──────

def test_excluded_long_slippage_and_total_cost(tmp_path):
    # LONG 减仓 fill99<ref100 ⇒ 卖低不利 ⇒ 滑点(100-99)*4=+4; total=4+2=6。
    trades = [(2007, "US.MSFT", "LONG", _meta(), "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    ex = report.run(db, kl)["intraday_exit_excluded"][0]
    assert ex["trim_slippage_usd"] == 4.0 and ex["trim_total_cost_usd"] == 6.0


def test_excluded_invalid_price_fail_soft_none(tmp_path):
    # plan.reference_price 缺失 ⇒ 滑点不可算 ⇒ None（描述测量 fail-soft，不崩溃）；
    # 费用仍如实落，total 因滑点缺 ⇒ None（不猜补）。
    ev = _canary_event()
    ev["plan"] = {"qty_before": 10}  # 无 reference_price
    meta = json.dumps({"overnight_gap_budget_canary": {"events": [ev]}})
    trades = [(2007, "US.MSFT", "SHORT", meta, "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    ex = report.run(db, kl)["intraday_exit_excluded"][0]
    assert ex["trim_slippage_usd"] is None and ex["trim_total_cost_usd"] is None
    assert ex["trim_fee_est"] == 2.0


def test_excluded_missing_fee_total_none_but_slippage_present(tmp_path):
    ev = _canary_event()
    ev["fee_breakdown"] = {"exit": {}}  # 无 total
    meta = json.dumps({"overnight_gap_budget_canary": {"events": [ev]}})
    trades = [(2007, "US.MSFT", "SHORT", meta, "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    ex = report.run(db, kl)["intraday_exit_excluded"][0]
    assert ex["trim_slippage_usd"] == -4.0 and ex["trim_total_cost_usd"] is None


@pytest.mark.parametrize("direction,fill,expected", [
    ("LONG", 99.0, 4.0), ("LONG", 101.0, -4.0),
    ("SHORT", 101.0, 4.0), ("SHORT", 99.0, -4.0),
])
def test_slippage_helper_matches_settle_event(direction, fill, expected):
    # 共用口径不变量：helper 与 settle_event 对同一 (ref100,fill,qty4) 必同值。
    assert report._trim_slippage_usd(100.0, fill, 4, direction) == expected
    out = report.settle_event(event(direction=direction, fill=fill), direction, "d", 90.0)
    assert out["trim_slippage_usd"] == expected


def test_closed_trade_outcome_uses_combined_values_once(tmp_path):
    meta = json.loads(_meta())
    meta["exit_telemetry"] = {"partial_reductions_combined": True}
    meta["overnight_gap_budget_canary"]["events"] *= 2
    trades = [(2001, "US.MSFT", "LONG", json.dumps(meta), "RTH_EXIT",
               "2026-12-10T10:00:00-05:00", 5.0, 0.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert len(out["trade_outcomes"]) == 1
    result = out["trade_outcomes"][0]
    assert result["closed"] is True
    assert result["realized_pnl"] == 5.0 and result["pnl_net"] == 0.0
    assert result["partial_reductions_combined"] is True
    assert out["aggregate"]["sum_delta_net"] == 68.0
    assert out["measurement_coverage"]["position_nights"] == 1


def test_open_trade_outcome_is_not_final_even_with_partial_values(tmp_path):
    trades = [(2038, "US.MSFT", "LONG", _meta(), "", None,
               -100.0, -102.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    result = report.run(db, kl)["trade_outcomes"][0]
    assert result["closed"] is False
    assert result["realized_pnl"] is None and result["pnl_net"] is None


def test_missing_closed_trade_net_is_unknown(tmp_path):
    trades = [(2001, "US.MSFT", "LONG", _meta(), "RTH_EXIT",
               "2026-12-10T10:00:00-05:00", 5.0, None, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    result = report.run(db, kl)["trade_outcomes"][0]
    assert result["closed"] is True and result["pnl_net"] is None


def test_intraday_excluded_trade_still_has_actual_outcome(tmp_path):
    meta = json.loads(_meta())
    meta["exit_telemetry"] = {"partial_reductions_combined": True}
    trades = [(2007, "US.MSFT", "SHORT", json.dumps(meta), "PRE_CLOSE_EXIT",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["events"] == []
    assert out["trade_outcomes"][0]["pnl_net"] == 66.0
    assert out["trade_outcomes"][0]["net_basis"] == "combined_final_ledger"


def test_uncombined_external_close_net_is_unknown(tmp_path):
    trades = [(2007, "US.MSFT", "SHORT", _meta(), "external_close",
               "2026-12-09T15:52:38-05:00", 70.14, 66.0, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    result = report.run(db, kl)["trade_outcomes"][0]
    assert result["realized_pnl"] == 70.14
    assert result["pnl_net"] is None
    assert result["net_basis"] == "unknown_partial_legs_not_combined"


def test_malformed_event_date_degrades_only_calendar_diagnosis(tmp_path):
    meta = json.loads(_meta())
    meta["overnight_gap_budget_canary"]["events"][0]["date_et"] = ""
    trades = [(2038, "US.MSFT", "LONG", json.dumps(meta), "", "", None, None, "PLAYBOOK_SIM")]
    db, kl = _setup(tmp_path, trades, _NEXT_BAR)
    out = report.run(db, kl)
    assert out["events"][0]["expected_next_session"] is None
    assert out["events"][0]["next_session_match"] is None
    assert out["measurement_coverage"]["calendar_unknown"] == 1


@pytest.mark.parametrize("day,next_day", [
    ("2026-12-09", "2026-12-10"),
    ("2026-12-11", "2026-12-14"),
    ("2026-12-24", "2026-12-28"),
])
def test_next_session_check_is_offline_and_preserves_settlement(tmp_path, monkeypatch, day, next_day):
    from app.utils import holiday_calendar

    def no_network(*args, **kwargs):
        pytest.fail("read-only report must not request calendar API")

    monkeypatch.setattr(holiday_calendar, "_futu_request_trading_days", no_network)
    trades = [(2038, "US.MSFT", "LONG", _meta(day), "", "", None, None, "PLAYBOOK_SIM")]
    symbols = {"US.MSFT": {"bars": [{"time": next_day, "open": 90.0}]}}
    db, kl = _setup(tmp_path, trades, symbols)
    out = report.run(db, kl)
    assert out["events"][0]["expected_next_session"] == next_day
    assert out["events"][0]["next_session_match"] is True
    assert out["measurement_coverage"]["next_session_matched"] == 1
    assert out["aggregate"]["sum_delta_net"] == 34.0


def test_missing_next_session_bar_is_visible_without_changing_legacy_cohort(tmp_path):
    trades = [(2038, "US.MSFT", "LONG", _meta(), "", "", None, None, "PLAYBOOK_SIM")]
    symbols = {"US.MSFT": {"bars": [{"time": "2026-12-11", "open": 90.0}]}}
    db, kl = _setup(tmp_path, trades, symbols)
    out = report.run(db, kl)
    assert out["events"][0]["expected_next_session"] == "2026-12-10"
    assert out["events"][0]["next_session_match"] is False
    assert out["measurement_coverage"]["next_session_mismatch"] == 1
    assert out["aggregate"]["sum_delta_net"] == 34.0


def test_unsupported_offline_calendar_year_is_unknown():
    assert report._next_session_date("2028-12-31") is None
