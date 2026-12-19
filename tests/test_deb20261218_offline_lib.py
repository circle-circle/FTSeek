"""Contracts for DEB-20261218 pure offline helpers; no production data access."""
from __future__ import annotations

from datetime import datetime

import pytest

from scripts import deb20261218_offline_lib as lib


def test_rth_clock_restores_only_same_day_premarket_window():
    entry = "2026-12-08 08:15:00"
    assert lib.early_tight_time_window(entry, "2026-12-08 09:44:59", "rth_open")["reason"] == "rth_open_cooldown"
    at_open_end = lib.early_tight_time_window(entry, "2026-12-08 09:45:00", "rth_open")
    assert at_open_end["eligible"] is True
    assert at_open_end["held_minutes"] == 15
    assert lib.early_tight_time_window(entry, "2026-12-08 10:00:00", "rth_open")["eligible"] is True
    assert lib.early_tight_time_window(entry, "2026-12-08 10:00:01", "rth_open")["reason"] == "outside_early_window"


def test_actual_entry_clock_exposes_original_coverage_gap():
    entry = "2026-12-08 08:15:00"
    current = lib.early_tight_time_window(entry, "2026-12-08 09:45:00", "actual_entry")
    candidate = lib.early_tight_time_window(entry, "2026-12-08 09:45:00", "rth_open")
    assert current["held_minutes"] == 90
    assert current["eligible"] is False
    assert candidate["held_minutes"] == 15
    assert candidate["eligible"] is True


def test_rth_and_overnight_positions_keep_actual_entry_clock():
    rth = lib.management_held_minutes("2026-12-08 09:40:00", "2026-12-08 10:00:00", "rth_open")
    overnight = lib.management_held_minutes("2026-12-07 08:15:00", "2026-12-08 09:45:00", "rth_open")
    actual_overnight = lib.management_held_minutes("2026-12-07 08:15:00", "2026-12-08 09:45:00", "actual_entry")
    assert rth == 20
    assert overnight == actual_overnight == 1530


def test_naive_timestamps_are_et_not_host_timezone_and_dst_is_aware():
    parsed = lib.parse_et("2026-07-08 08:15:00")
    assert parsed.utcoffset().total_seconds() == -4 * 3600
    winter = lib.parse_et("2026-12-08 08:15:00")
    assert winter.utcoffset().total_seconds() == -5 * 3600
    aware = datetime.fromisoformat("2026-12-08T13:15:00+00:00")
    assert lib.parse_et(aware).isoformat() == "2026-12-08T08:15:00-05:00"


def test_invalid_clock_or_reverse_time_fails_closed():
    with pytest.raises(ValueError, match="unknown clock arm"):
        lib.management_held_minutes("2026-12-08 08:15", "2026-12-08 09:45", "production")
    with pytest.raises(ValueError, match="precedes"):
        lib.management_held_minutes("2026-12-08 09:45", "2026-12-08 08:15", "rth_open")


def test_signed_return_and_risk_are_directionally_correct():
    assert lib.signed_return_pct("LONG", 100, 103) == pytest.approx(3)
    assert lib.signed_return_pct("SHORT", 100, 97) == pytest.approx(3)
    assert lib.signed_return_pct("SHORT", 100, 103) == pytest.approx(-3)
    risk = lib.planned_risk_usd(entry_price=100, entry_time_initial_stop_price=97, entry_quantity=50)
    assert risk == 150
    assert lib.net_r(300, risk) == 2
    assert lib.net_r(-300, risk) == -2


def test_missing_or_later_stop_cannot_fabricate_r():
    assert lib.planned_risk_usd(entry_price=100, entry_time_initial_stop_price=None, entry_quantity=50) is None
    assert lib.planned_risk_usd(entry_price=100, entry_time_initial_stop_price=100, entry_quantity=50) is None
    assert lib.net_r(100, None) is None


def test_path_taxonomy_applies_priority_and_profit_reversal_contract():
    common = dict(
        final_return_pct=-3,
        signed_mfe_pct=0.8,
        first_close_return_pct=-2.5,
        worst_overnight_gap_pct=-2,
        post_open_continuation_pct=-2,
    )
    assert lib.classify_path(**common) == "deep_loss_before_first_close"
    assert lib.classify_path(**common, execution_or_identity_gap=True) == "execution_or_identity_gap"
    assert lib.classify_path(**{**common, "first_close_return_pct": 0}) == "adverse_overnight_gap"
    assert lib.classify_path(**{**common, "first_close_return_pct": 0, "worst_overnight_gap_pct": 0}) == "post_open_continuation"
    assert lib.classify_path(
        final_return_pct=-2, signed_mfe_pct=0.1, first_close_return_pct=0,
        worst_overnight_gap_pct=None, post_open_continuation_pct=None,
    ) == "never_effective_mfe"
    assert lib.classify_path(
        final_return_pct=-2, signed_mfe_pct=0.8, first_close_return_pct=0,
        worst_overnight_gap_pct=None, post_open_continuation_pct=None,
    ) == "profit_then_reversal"


def test_path_labels_require_real_measurements_not_defaults():
    assert lib.classify_path(
        final_return_pct=None, signed_mfe_pct=None, first_close_return_pct=None,
        worst_overnight_gap_pct=None, post_open_continuation_pct=None,
    ) == "other"


def test_atomic_report_is_new_only_and_leaves_existing_evidence(tmp_path):
    output = tmp_path / "report.json"
    assert lib.write_new_text_atomic(output, '{"ok":true}') == output
    assert output.read_text() == '{"ok":true}'
    with pytest.raises(FileExistsError):
        lib.write_new_text_atomic(output, '{"ok":false}')
    assert output.read_text() == '{"ok":true}'
    assert not list(tmp_path.glob(".report.json.*"))
