"""双源等价日结：时间/覆盖/误差复合门与 record-only 权限边界。"""
from datetime import datetime, timezone

from scripts.settle_data_source_equivalence import summarize, _quote_ts
from app.playbook.shadow_registry import REGISTRY


def _atr_rows(n=30, valid=True):
    rows = []
    for i in range(n):
        rows.append({
            "ts": f"2026-12-{11 + i % 5:02d}T10:00:00-05:00",
            "symbol": "US.TEST", "status": "OK", "diff_bps": 1.0,
            "same_last_bar": valid, "same_bar_count": valid,
            "last_bar_sdk": "2026-12-10", "last_bar_shared": "2026-12-10",
        })
    return rows


def _d2_rows(n=90):
    return [{
        "ts": f"2026-12-{11 + i % 3:02d}T10:00:00-05:00",
        "symbol": "US.TEST", "diff_bps": 2.0,
        "legacy_ts": "2026-12-11T15:00:00+00:00",
        "cheap_ts": "2026-12-11T15:00:05+00:00",
    } for i in range(n)]


def test_atr_full_gate_is_only_eligible_for_user_review():
    out = summarize(_atr_rows(), 0, "atr")
    assert out["verdict"] == "ELIGIBLE_FOR_USER_REVIEW"
    assert out["valid_n"] == 30 and out["et_days"] == 5
    assert "绝不自动切换" in out["authority"]


def test_atr_legacy_or_misaligned_rows_never_count_as_valid():
    legacy = [{"ts": "2026-12-11T10:00:00-05:00", "diff_bps": 0.0}]
    out = summarize(legacy, 0, "atr")
    assert out["valid_n"] == 0 and out["verdict"] == "KEEP_SAMPLING"
    contaminated = summarize(_atr_rows(valid=True) + _atr_rows(valid=False), 0, "atr")
    assert contaminated["valid_n"] == 30 and contaminated["valid_coverage"] == 0.5
    assert contaminated["verdict"] == "FAIL_EQUIVALENCE"
    all_invalid = summarize(_atr_rows(60, valid=False), 0, "atr")
    assert all_invalid["valid_n"] == 0 and all_invalid["et_days_observed"] == 5
    assert all_invalid["verdict"] == "FAIL_EQUIVALENCE"


def test_d2_requires_three_days_ninety_valid_and_timestamp_alignment():
    out = summarize(_d2_rows(), 0, "d2")
    assert out["verdict"] == "ELIGIBLE_FOR_USER_REVIEW"
    assert out["et_days"] == 3 and out["valid_n"] == 90
    bad = _d2_rows()
    for row in bad:
        row["cheap_ts"] = "not-a-time"
    failed = summarize(bad, 0, "d2")
    assert failed["valid_n"] == 0 and failed["verdict"] == "FAIL_EQUIVALENCE"


def test_d2_legacy_naive_timestamp_is_et_not_host_cst():
    legacy = _quote_ts("2026-12-11T10:00:00")
    cheap_epoch = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc).timestamp()
    cheap = _quote_ts(cheap_epoch)
    assert abs((cheap - legacy).total_seconds()) == 0


def test_no_data_is_not_zero_percent_pass():
    out = summarize([], 0, "atr")
    assert out["verdict"] == "NO_DATA" and out["valid_coverage"] == 0.0
    undated = summarize([{"ts": "bad", "symbol": "US.TEST"}], 0, "atr")
    assert undated["rows_total"] == 1 and undated["verdict"] == "FAIL_EQUIVALENCE"


def test_active_instruments_and_daily_settlers_are_registered():
    items = {item.id: item for item in REGISTRY}
    for item_id in ("exit_monitor_atr_source_equivalence", "entry_confirm_quote_path_equivalence"):
        assert items[item_id].eval_script == "scripts/settle_data_source_equivalence.py"
        assert items[item_id].eval_on_demand is False
        assert items[item_id].stale_expected is False
    assert items["ext_revival_forward"].eval_on_demand is False
    assert items["ext_revival_forward"].stale_expected is False
    assert items["night_slot_memory_observer"].eval_on_demand is False
    assert items["night_slot_memory_observer"].no_adjudication_reason.startswith("PERMANENT_MEASURE")
