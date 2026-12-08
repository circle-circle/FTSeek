import json
from datetime import datetime, timedelta

import pytest

from scripts import us_overnight_da_input as shadow


def make_rows(count=84, *, symbol="US.SPY", start=None, session_date="2026-12-06",
              trade_date="2026-12-07", structure="exchange_overnight", window_start="21:00"):
    start = start or datetime(2026, 12, 6, 21, 0, tzinfo=shadow.ET)
    rows = []
    for index in range(count):
        ts = start + timedelta(minutes=5 * index)
        price = 100 + index * 0.1
        rows.append({
            "symbol": symbol,
            "overnight_price": price,
            "overnight_high": price + 1,
            "overnight_low": price - 1,
            "overnight_volume": 1000 + index * 10,
            "overnight_turnover": 100000 + index * 1000,
            "overnight_change_rate": round((price / 100 - 1) * 100, 4),
            "rth_close": 100,
            "snapshot_update_time": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "ts": ts.isoformat(timespec="seconds"),
            "session_date": session_date,
            "trade_date": trade_date,
            "market_structure": structure,
            "window_start": window_start,
        })
    return rows


def test_full_exchange_session_builds_eligible_numeric_summary():
    result = shadow.build_summary(make_rows(), generated_at="2026-12-07T09:07:00+00:00")

    assert result["status"] == "FINAL"
    assert result["trade_date"] == "2026-12-07"
    assert result["market_structure"] == "exchange_overnight"
    assert result["session_quality"]["observed_ticks"] == 84
    assert result["session_quality"]["expected_ticks"] == 84
    assert result["session_quality"]["coverage_ratio"] == 1.0
    assert result["n_da_shadow_eligible"] == 1

    row = result["symbols"][0]
    assert row["status"] == "DA_SHADOW_ELIGIBLE"
    assert row["overnight_close"] == pytest.approx(108.3)
    assert row["overnight_change_pct"] == pytest.approx(8.3)
    assert row["provider_change_delta_pp"] == pytest.approx(0)
    assert row["overnight_high_excursion_pct"] == pytest.approx(9.3)
    assert row["overnight_low_excursion_pct"] == pytest.approx(-1.0)
    assert row["first_observed_to_close_change_pct"] == pytest.approx(8.3)
    assert row["last_hour_change_pct"] == pytest.approx((108.3 / 107.1 - 1) * 100, abs=5e-5)
    assert row["overnight_volume"] == 1830
    assert row["volume_reset_count"] == 0
    assert row["snapshot_timestamp_coverage"] == 1.0
    assert row["premarket_join_status"] == "PENDING_EXPLICIT_PREMARKET_SNAPSHOT"
    assert result["input_use"] == "OFFLINE_DA_SHADOW_ONLY_NO_PRODUCTION_CONSUMER"


def test_partial_session_is_visible_but_not_da_eligible():
    result = shadow.build_summary(make_rows(19))
    assert result["status"] == "PARTIAL"
    assert result["session_quality"]["reached_session_end"] is False
    assert result["n_da_shadow_eligible"] == 0
    assert result["symbols"][0]["status"] == "INSUFFICIENT_COVERAGE"


def test_dynamic_rank_late_entry_is_not_treated_as_full_night():
    rows = make_rows()
    late = make_rows(64, symbol="US.LATE", start=datetime(2026, 12, 7, 0, 40, tzinfo=shadow.ET))
    result = shadow.build_summary(rows + late)
    by_symbol = {row["symbol"]: row for row in result["symbols"]}
    assert result["status"] == "FINAL"
    assert by_symbol["US.SPY"]["status"] == "DA_SHADOW_ELIGIBLE"
    assert by_symbol["US.LATE"]["status"] == "INSUFFICIENT_COVERAGE"
    assert by_symbol["US.LATE"]["covers_session_start"] is False
    assert by_symbol["US.LATE"]["coverage_ratio"] == pytest.approx(64 / 84, abs=1e-6)


def test_premarket_join_uses_night_close_not_rth_close():
    assert shadow.overnight_to_premarket_change_pct(100, 103) == 3.0
    assert shadow.overnight_to_premarket_change_pct(100, 97) == -3.0
    assert shadow.overnight_to_premarket_change_pct(0, 103) is None
    assert shadow.overnight_to_premarket_change_pct(100, None) is None


def test_missing_high_low_and_numeric_values_stay_null_not_zero():
    rows = make_rows(2)
    for row in rows:
        row["overnight_high"] = 0
        row["overnight_low"] = None
        row["overnight_volume"] = "bad"
    row = shadow.build_summary(rows)["symbols"][0]
    assert row["overnight_high"] is None
    assert row["overnight_low"] is None
    assert row["overnight_high_excursion_pct"] is None
    assert row["overnight_low_excursion_pct"] is None
    assert row["overnight_volume"] is None


def test_bad_rows_fail_data_quality_without_blocking_read_of_valid_rows(tmp_path):
    path = tmp_path / "2026-12-06.jsonl"
    valid = make_rows(84)
    path.write_text("\n".join(json.dumps(row) for row in valid)
                    + "\nnot-json\n" + json.dumps({"symbol": "US.BAD", "overnight_price": 0}) + "\n",
                    encoding="utf-8")
    result = shadow.evaluate_file(path)
    assert result["status"] == "DATA_QUALITY_FAIL"
    assert result["session_quality"]["valid_rows"] == 84
    assert result["session_quality"]["bad_rows"] == 2
    assert result["n_da_shadow_eligible"] == 0


def test_mixed_regimes_or_trade_dates_are_rejected():
    rows = make_rows()
    rows[-1]["market_structure"] = "ats_overnight"
    with pytest.raises(ValueError, match="single-valued"):
        shadow.build_summary(rows)
    rows = make_rows()
    rows[-1]["trade_date"] = "2026-12-08"
    with pytest.raises(ValueError, match="single-valued"):
        shadow.build_summary(rows)


def test_legacy_ats_session_has_96_expected_ticks_and_stays_separate():
    rows = make_rows(96, session_date="2026-12-03", trade_date="2026-12-04",
                     structure="ats_overnight", window_start="20:00",
                     start=datetime(2026, 12, 3, 20, 0, tzinfo=shadow.ET))
    result = shadow.build_summary(rows)
    assert result["status"] == "FINAL"
    assert result["session_quality"]["expected_ticks"] == 96
    assert result["market_structure"] == "ats_overnight"


def test_volume_reset_is_explicitly_counted():
    rows = make_rows(10)
    rows[5]["overnight_volume"] = 1
    row = shadow.build_summary(rows)["symbols"][0]
    assert row["volume_reset_count"] == 1


def test_cli_writes_atomic_shadow_artifact_and_require_final(tmp_path, capsys):
    raw = tmp_path / "raw"
    out = tmp_path / "out"
    raw.mkdir()
    (raw / "2026-12-06.jsonl").write_text(
        "\n".join(json.dumps(row) for row in make_rows()) + "\n", encoding="utf-8")
    code = shadow.main(["--dir", str(raw), "--out-dir", str(out), "--require-final"])
    assert code == 0
    result = json.loads((out / "2026-12-06.json").read_text())
    assert result["status"] == "FINAL"
    assert result["n_da_shadow_eligible"] == 1
    assert "output=NONE" not in capsys.readouterr().out


def test_cli_partial_require_final_returns_two_and_no_write(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "2026-12-06.jsonl").write_text(
        "\n".join(json.dumps(row) for row in make_rows(19)) + "\n", encoding="utf-8")
    code = shadow.main(["--dir", str(raw), "--out-dir", str(tmp_path / "out"),
                        "--no-write", "--require-final"])
    assert code == 2
    assert not (tmp_path / "out").exists()


def test_missing_file_is_no_data(tmp_path):
    result = shadow.evaluate_file(tmp_path / "missing.jsonl")
    assert result["status"] == "NO_DATA"
    assert shadow.main(["--dir", str(tmp_path), "--date", "missing", "--no-write"]) == 1
