"""Synthetic contracts for EXT clock-only replay; no production data writes."""
from __future__ import annotations

import json

import pytest

from scripts.deb20261218_offline_lib import parse_et
from scripts import deb20261218_ext_early_tight_clock_replay as replay


def _cfg():
    return {
        "early_tight_sl_enabled": True, "early_tight_sl_minutes": 30,
        "early_tight_sl_pct": 1.0, "early_tight_sl_mfe_gate": 0.3,
        "early_tight_sl_atr_enabled": True, "early_tight_sl_atr_mult": 0.5,
        "early_tight_sl_pct_max": 2.5,
        "factor_exit_rules": {"default": {"breakeven_at_pct": 0.4}},
    }


def _trade(**overrides):
    row = {
        "id": 1, "symbol": "US.TEST", "side": "LONG", "direction": "LONG",
        "entry_time": "2026-12-08T08:15:00-05:00",
        "exit_time": "2026-12-08T11:00:00-05:00",
        "entry_price": 100.0, "exit_price": 102.0, "quantity": 10,
        "realized_pnl": 20.0, "fees_est": 4.0, "pnl_net": 16.0,
        "net_pnl_usd": 16.0, "metadata": {"stop_loss": 95.0, "atr": None},
    }
    row.update(overrides)
    return row


def _state(**overrides):
    state = {"state_status": "OK", "peak_price": 100.0, "breakeven_triggered": False,
             "update_time": "2026-12-08 09:29:00"}
    state.update(overrides)
    return state


def _bar(stamp, o, h, l, c):
    return {"t": parse_et(stamp), "o": o, "h": h, "l": l, "c": c}


def test_main_clock_triggers_at_0946_not_during_cooldown():
    bars = [
        _bar("2026-12-08 09:45", 100, 100.2, 90, 100),
        _bar("2026-12-08 09:46", 99.4, 99.5, 98.9, 99),
    ]
    result = replay.replay_trade_clock(_trade(), bars, _state(), _cfg())
    assert result["status"] == "NEW_TRIGGER_BAR_PROXY"
    assert result["candidate_exit_time_et"] == "2026-12-08T09:46:00-05:00"
    assert result["time_eligible_bars_actual_entry"] == 0
    assert result["time_eligible_bars_rth_open"] == 1
    assert result["tight_sl"] == 99
    assert result["candidate_exit_price_gap_aware_proxy"] == 99
    assert result["price_kind"] == "BAR_PROXY_NON_EXECUTABLE"


def test_0945_is_separate_sensitivity_not_main_trigger():
    bars = [_bar("2026-12-08 09:45", 100, 100, 98, 99)]
    main = replay.replay_trade_clock(_trade(), bars, _state(), _cfg())
    sensitivity = replay.replay_trade_clock(_trade(), bars, _state(), _cfg(), include_0945=True)
    assert main["status"] == "NO_CANDIDATE_WINDOW"
    assert main["admissible_counterfactual"] is True
    assert sensitivity["status"] == "NEW_TRIGGER_BAR_PROXY"
    assert sensitivity["admissible_counterfactual"] is False
    assert sensitivity["candidate_exit_time_et"].endswith("09:45:00-05:00")


def test_previous_bar_peak_and_same_bar_peak_are_explicitly_different():
    bars = [_bar("2026-12-08 09:46", 100, 100.5, 98.5, 100)]
    previous = replay.replay_trade_clock(_trade(), bars, _state(), _cfg(), peak_lag=1)
    same = replay.replay_trade_clock(_trade(), bars, _state(), _cfg(), peak_lag=0)
    assert previous["status"] == "NEW_TRIGGER_BAR_PROXY"
    assert same["status"] == "NO_TRIGGER"


def test_inherited_breakeven_state_disables_early_tight():
    bars = [_bar("2026-12-08 09:46", 100, 100, 90, 95)]
    result = replay.replay_trade_clock(
        _trade(), bars, _state(peak_price=100.5, breakeven_triggered=True), _cfg())
    assert result["status"] == "NO_TRIGGER"


def test_short_uses_reverse_tight_line_and_gap_fill():
    trade = _trade(side="SHORT", direction="SHORT", metadata={"stop_loss": 105.0, "atr": None})
    bars = [_bar("2026-12-08 09:46", 100.8, 101.2, 100, 101)]
    result = replay.replay_trade_clock(trade, bars, _state(), _cfg())
    assert result["status"] == "NEW_TRIGGER_BAR_PROXY"
    assert result["tight_sl"] == 101
    assert result["candidate_exit_price_gap_aware_proxy"] == 101


def test_same_bar_initial_hard_stop_is_not_attributed_to_new_clock():
    bars = [_bar("2026-12-08 09:46", 100, 100, 94, 95)]
    result = replay.replay_trade_clock(_trade(), bars, _state(), _cfg())
    assert result["status"] == "AMBIGUOUS_HARD_OVERLAP"
    assert result["hard_initial_stop_same_bar"] is True


def test_actual_exit_excludes_later_bars():
    trade = _trade(exit_time="2026-12-08T09:45:07-05:00")
    bars = [_bar("2026-12-08 09:46", 100, 100, 90, 95)]
    result = replay.replay_trade_clock(trade, bars, _state(), _cfg())
    assert result["status"] == "NO_CANDIDATE_WINDOW"


def test_same_day_afternoon_canary_is_future_and_cannot_reduce_morning_quantity():
    trade = _trade(
        quantity=17, entry_price=287.47, realized_pnl=-158.4,
        fees_est=6.1895, pnl_net=-164.59, net_pnl_usd=-164.59,
        metadata={"stop_loss": 273.1, "overnight_gap_budget_canary": {"events": [{
            "date_et": "2026-12-08", "qty": 10, "gross_pnl": -57.95, "exit_fees_est": 2.088,
        }]}},
    )
    result = replay._counterfactual_net(trade, 284.5953, "2026-12-08")
    assert result["remaining_qty"] == 17
    assert result["prior_partial_gross"] == 0
    assert result["candidate_fees"] >= trade["fees_est"]
    assert result["fee_savings_allowed"] is False
    assert result["delta_net"] == pytest.approx(109.5306)


def test_only_prior_day_canary_can_be_preserved():
    trade = _trade(
        quantity=17, entry_price=287.47, realized_pnl=-158.4,
        fees_est=6.1895, pnl_net=-164.59, net_pnl_usd=-164.59,
        metadata={"stop_loss": 273.1, "overnight_gap_budget_canary": {"events": [{
            "date_et": "2026-12-07", "qty": 10, "gross_pnl": -57.95, "exit_fees_est": 2.088,
        }]}},
    )
    result = replay._counterfactual_net(trade, 286.14, "2026-12-08")
    assert result["remaining_qty"] == 7
    assert result["prior_partial_gross"] == -57.95
    assert result["candidate_net"] == pytest.approx(result["candidate_gross"] - result["candidate_fees"])


def test_state_loader_never_uses_later_day_or_final_mfe(tmp_path):
    trade = _trade()
    path = tmp_path / "states.jsonl"
    rows = [
        {"symbol": "US.TEST", "entry_time": trade["entry_time"], "trade_date": "2026-12-08",
         "hhmm_et": 929, "update_time": "2026-12-08 09:29:00", "recorded_at": "1",
         "peak_price": 100.1, "breakeven_triggered": False},
        {"symbol": "US.TEST", "entry_time": trade["entry_time"], "trade_date": "2026-12-09",
         "hhmm_et": 929, "update_time": "2026-12-09 09:29:00", "recorded_at": "2",
         "peak_price": 999, "breakeven_triggered": True},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    states = replay.load_entry_day_states(path, [trade])
    assert states[1]["peak_price"] == 100.1
    assert states[1]["breakeven_triggered"] is False


def test_summary_includes_unchanged_zero_delta_and_winner_miss():
    triggered = replay.replay_trade_clock(
        _trade(), [_bar("2026-12-08 09:46", 99.4, 99.5, 98.9, 99)], _state(), _cfg())
    unchanged = dict(triggered, trade_id=2, status="NO_TRIGGER", delta_net=0)
    summary = replay._variant_summary([triggered, unchanged])
    assert summary["paired_replayable_n"] == 2
    assert summary["new_trigger_n"] == 1
    assert summary["actual_winner_miss_n"] == 1
    assert summary["delta_net_bar_proxy"] == pytest.approx(triggered["delta_net"])
    assert summary["economic_verdict"] == "INSUFFICIENT_EXECUTABLE_DATA"


def test_both_arms_trigger_is_paired_zero_delta_not_dropped():
    both = replay.replay_trade_clock(
        _trade(entry_time="2026-12-08T09:15:30-05:00"),
        [_bar("2026-12-08 09:46", 99.4, 99.5, 98.9, 99)], _state(), _cfg())
    assert both["status"] == "TRIGGER_TIME_ELIGIBLE_IN_BOTH"
    assert both["actual_arm_intrabar_boundary"] is True
    assert both["new_time_window"] is False
    summary = replay._variant_summary([both])
    assert summary["paired_replayable_n"] == 1
    assert summary["both_time_eligible_zero_delta_n"] == 1
    assert summary["new_trigger_n"] == 0
    assert summary["delta_net_bar_proxy"] == 0
