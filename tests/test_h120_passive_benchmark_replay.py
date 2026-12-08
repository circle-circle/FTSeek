"""DEB-20261204 §7.3 仪器门契约测试 — H120 被动基准回放（hermetic 合成 bar）。

钉死：bar-END 标签语义、ceil H 决策、下一 bar 开盘成交+3bps、SL 极值/开盘穿越、
同 bar SL 恒先、入场 bar 双边界、半日/右缘 CENSORED（禁 EOD 替代）、价格容差删失、
禁止在实际 exit_time 截断、费用日期口径、日聚类统计式、§7.5 正负同门解释矩阵。
"""

import inspect
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.deb20261204_h120_passive_benchmark_replay import (  # noqa: E402
    ET,
    H_MINUTES,
    SLIPPAGE_MAIN,
    classify_verdict,
    close_anomalies,
    day_cluster_stats,
    entry_alignment,
    model_a_fees,
    model_b_fees,
    simulate_b_arm,
    validate_bars,
)
from app.execution.fee_model import estimate_round_trip  # noqa: E402

DAY = "2026-11-03"


def mkday(start="09:31", end="16:00", price=100.0, spread=0.5):
    bars = []
    t = datetime.strptime(f"{DAY} {start}", "%Y-%m-%d %H:%M")
    stop = datetime.strptime(f"{DAY} {end}", "%Y-%m-%d %H:%M")
    while t <= stop:
        bars.append([t.strftime("%Y-%m-%d %H:%M:%S"),
                     price, price + spread, price - spread, price])
        t += timedelta(minutes=1)
    return bars


def set_bar(bars, label, o, h, l, c):
    for b in bars:
        if b[0][11:16] == label:
            b[1], b[2], b[3], b[4] = o, h, l, c
            return
    raise AssertionError(f"bar {label} not found")


def edt(hhmmss):
    return datetime.strptime(f"{DAY} {hhmmss}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)


class TestBarEndSemantics:
    def test_entry_bar_is_entry_plus_one_minute_label(self):
        # entry 09:41:24 落在 bar-END 09:42（覆盖 [09:41,09:42)）；该 bar 穿越 SL 须触发
        bars = mkday()
        set_bar(bars, "09:42", 100.0, 100.5, 94.0, 100.0)
        r = simulate_b_arm(bars, edt("09:41:24"), 100.0, "LONG", 95.0)
        assert r["status"] == "SETTLED" and r["exit_kind"] == "SL"
        assert r["exit_label"] == "09:42"
        assert r["entry_bar_sl_ambiguous"] is True

    def test_missing_entry_bar_censored(self):
        bars = mkday()  # 首根 09:31；entry 09:29 → 标签 09:30 不存在
        r = simulate_b_arm(bars, edt("09:29:00"), 100.0, "LONG", 95.0)
        assert r["status"] == "CENSORED_MISSING_ENTRY_BAR"

    def test_validate_bars_rejects_non_monotonic(self):
        bars = mkday()
        bars[5][0] = bars[4][0]  # 重复时间戳
        assert validate_bars(bars) is not None

    def test_validate_bars_rejects_invalid_ohlc(self):
        bars = mkday()
        set_bar(bars, "10:00", 100.0, 99.0, 98.0, 100.0)  # high < open
        assert validate_bars(bars) is not None

    def test_validate_bars_ok(self):
        assert validate_bars(mkday()) is None

    def test_close_anomaly_not_consumed_by_b_arm(self):
        # close<low 但 o/h/l 自洽 → 仪器门不失败（B 臂不消费 close），仅披露
        bars = mkday()
        set_bar(bars, "09:31", 117.25, 117.59, 117.25, 117.09)
        assert validate_bars(bars) is None
        ca = close_anomalies(bars)
        assert len(ca) == 1 and ca[0][0][11:16] == "09:31"

    def test_consumed_ohl_defect_fails_instrument(self):
        # high<open 属消费字段缺陷 → 仪器门失败
        bars = mkday()
        set_bar(bars, "10:00", 100.0, 99.0, 98.0, 99.5)
        assert validate_bars(bars) is not None


class TestHorizonCeil:
    def test_exact_minute_entry_decision_bar_end_equals_target(self):
        # DEB「首个 end≥entry+120m」：10:00:00 → 决策 12:00（end==target），出场 12:01 开盘
        bars = mkday()
        set_bar(bars, "12:01", 101.0, 101.5, 100.5, 101.2)
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["status"] == "SETTLED" and r["exit_kind"] == "H120"
        assert r["decision_label"] == "12:00"
        assert r["exit_label"] == "12:01"
        assert r["exit_price"] == pytest.approx(101.0 * (1 - SLIPPAGE_MAIN))

    def test_seconds_entry_ceils_to_next_bar(self):
        # 10:00:30 → target 12:00:30 → 决策 12:01，出场 12:02 开盘
        bars = mkday()
        set_bar(bars, "12:02", 102.0, 102.5, 101.5, 102.2)
        r = simulate_b_arm(bars, edt("10:00:30"), 100.0, "LONG", 95.0)
        assert r["decision_label"] == "12:01"
        assert r["exit_label"] == "12:02"
        assert r["exit_price"] == pytest.approx(102.0 * (1 - SLIPPAGE_MAIN))

    def test_h_exit_uses_next_bar_open_not_close(self):
        bars = mkday()
        set_bar(bars, "12:00", 100.0, 100.5, 99.5, 108.0)   # 决策 bar 收盘 108
        set_bar(bars, "12:01", 99.0, 99.5, 98.5, 107.0)     # 下一根开盘 99
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["exit_price"] == pytest.approx(99.0 * (1 - SLIPPAGE_MAIN))

    def test_short_h_slippage_adverse_direction(self):
        bars = mkday()
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "SHORT", 105.0)
        assert r["exit_kind"] == "H120"
        assert r["exit_price"] == pytest.approx(100.0 * (1 + SLIPPAGE_MAIN))

    def test_zero_slippage_variant_raw_price(self):
        bars = mkday()
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0, slippage=0.0)
        assert r["exit_price"] == pytest.approx(100.0)


class TestStopLoss:
    def test_long_touch_fill_at_sl(self):
        bars = mkday()
        set_bar(bars, "10:30", 100.0, 100.5, 94.8, 100.0)  # open>SL, low≤SL
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["exit_kind"] == "SL" and r["exit_label"] == "10:30"
        assert r["exit_price"] == pytest.approx(95.0 * (1 - SLIPPAGE_MAIN))
        assert r["sl_open_gap"] is False

    def test_long_gap_open_fill_at_open(self):
        bars = mkday()
        set_bar(bars, "10:30", 94.0, 94.5, 93.0, 94.2)     # open≤SL
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["exit_price"] == pytest.approx(94.0 * (1 - SLIPPAGE_MAIN))
        assert r["sl_open_gap"] is True

    def test_short_touch_fill_at_sl(self):
        bars = mkday()
        set_bar(bars, "10:30", 100.0, 105.2, 99.5, 100.0)  # open<SL, high≥SL
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "SHORT", 105.0)
        assert r["exit_kind"] == "SL"
        assert r["exit_price"] == pytest.approx(105.0 * (1 + SLIPPAGE_MAIN))

    def test_short_gap_open_fill_at_open(self):
        bars = mkday()
        set_bar(bars, "10:30", 106.0, 106.5, 105.5, 106.2)  # open≥SL
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "SHORT", 105.0)
        assert r["exit_price"] == pytest.approx(106.0 * (1 + SLIPPAGE_MAIN))

    def test_same_bar_sl_precedes_h(self):
        # 决策 bar 12:00 同时穿越 SL → 必须 SL 出场，不得 H
        bars = mkday()
        set_bar(bars, "12:00", 100.0, 100.5, 94.0, 100.0)
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["exit_kind"] == "SL" and r["exit_label"] == "12:00"

    def test_invalid_sl_geometry_censored(self):
        bars = mkday()
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 105.0)  # LONG SL 在上方
        assert r["status"] == "CENSORED_SL_INVALID"
        r2 = simulate_b_arm(bars, edt("10:00:00"), 100.0, "SHORT", 95.0)
        assert r2["status"] == "CENSORED_SL_INVALID"


class TestEntryBarDualBoundary:
    def test_conservative_triggers_on_entry_bar(self):
        bars = mkday()
        set_bar(bars, "10:01", 100.0, 100.5, 94.0, 100.0)
        r = simulate_b_arm(bars, edt("10:00:30"), 100.0, "LONG", 95.0)
        assert r["exit_kind"] == "SL" and r["exit_label"] == "10:01"
        assert r["entry_bar_sl_ambiguous"] is True

    def test_optimistic_skips_entry_bar(self):
        bars = mkday()
        set_bar(bars, "10:01", 100.0, 100.5, 94.0, 100.0)
        r = simulate_b_arm(bars, edt("10:00:30"), 100.0, "LONG", 95.0,
                           skip_entry_bar=True)
        assert r["exit_kind"] == "H120"
        assert r["entry_bar_sl_ambiguous"] is False

    def test_no_entry_bar_cross_both_boundaries_identical(self):
        bars = mkday()
        a = simulate_b_arm(bars, edt("10:00:30"), 100.0, "LONG", 95.0)
        b = simulate_b_arm(bars, edt("10:00:30"), 100.0, "LONG", 95.0,
                           skip_entry_bar=True)
        assert a["exit_price"] == b["exit_price"]
        assert a["entry_bar_sl_ambiguous"] is False


class TestCensoring:
    def test_half_day_early_close_no_eod_substitute(self):
        bars = mkday(end="13:00")                 # 半日市
        r = simulate_b_arm(bars, edt("12:20:00"), 100.0, "LONG", 95.0)
        assert r["status"] == "CENSORED_EARLY_CLOSE"
        assert "exit_price" not in r              # 不得拿 13:00 价替代

    def test_decision_bar_last_no_exit_bar(self):
        bars = mkday()                            # 末根 16:00
        r = simulate_b_arm(bars, edt("14:00:00"), 100.0, "LONG", 95.0)
        assert r["status"] == "CENSORED_NO_EXIT_BAR"

    def test_price_alignment_exact_and_tolerance(self):
        bars = mkday()                            # [99.5, 100.5]
        a = entry_alignment(bars, edt("10:00:30"), 100.0)
        assert a["ok"] and "next" in a["exact"]
        b = entry_alignment(bars, edt("10:00:30"), 100.54)   # 超精确范围 hi=100.5、5bps 内
        assert b["ok"] and not b["exact"] and b["within_5bps"]
        c = entry_alignment(bars, edt("10:00:30"), 101.0)    # 超 5bps → CENSORED
        assert not c["ok"]


class TestNoTruncationAtActualExit:
    def test_api_has_no_exit_time_parameter(self):
        params = inspect.signature(simulate_b_arm).parameters
        assert "exit_time" not in params          # 旧 A1 截断语义禁用

    def test_path_continues_past_early_actual_exit(self):
        # 实际 10:15 已平（ hypothetical），B 路径仍持有到 11:30 SL
        bars = mkday()
        set_bar(bars, "11:30", 100.0, 100.5, 94.0, 100.0)
        r = simulate_b_arm(bars, edt("10:00:00"), 100.0, "LONG", 95.0)
        assert r["exit_kind"] == "SL" and r["exit_label"] == "11:30"


class TestFeeCaliber:
    def test_model_a_dates_match_close_flow(self):
        # trade_date=entry_time[:10], exit_date=exit_time[:10]（跨日出场用实际出场日）
        got = model_a_fees(100, 100.0, 101.0, "LONG",
                           "2026-11-03T09:41:24-05:00", "2026-11-04T10:00:00-05:00")
        want = estimate_round_trip(100, 100.0, 101.0, "LONG",
                                   trade_date="2026-11-03", exit_date="2026-11-04")
        assert got == want

    def test_model_b_same_day_dates(self):
        got = model_b_fees(100, 100.0, 99.0, "SHORT", "2026-11-03")
        want = estimate_round_trip(100, 100.0, 99.0, "SHORT",
                                   trade_date="2026-11-03", exit_date="2026-11-03")
        assert got == want


class TestDayClusterStats:
    def test_formula_matches_official_scorer(self):
        st = day_cluster_stats([10.0, -5.0], [10000.0, 10000.0], ["d1", "d2"])
        # daily bps [10, -5] → mean 2.5, se 7.5
        assert st["n_days"] == 2
        assert st["day_clustered_mean_bps"] == 2.5
        assert st["day_clustered_t"] == pytest.approx(2.5 / 7.5, abs=1e-4)
        assert st["mde80_bps"] == pytest.approx(2.8016 * 7.5, abs=1e-4)
        assert st["ci80_lower_bps"] == pytest.approx(2.5 - 1.2816 * 7.5, abs=1e-4)
        assert st["ci80_upper_bps"] == pytest.approx(2.5 + 1.2816 * 7.5, abs=1e-4)
        assert st["ci80_contains_zero"] is True

    def test_single_day_not_computable(self):
        st = day_cluster_stats([10.0], [10000.0], ["d1"])
        assert st["day_clustered_mean_bps"] is None
        assert st["mde80_bps"] is None


def _stats(mean, mde, lo, hi, contains):
    return {"day_clustered_mean_bps": mean, "mde80_bps": mde,
            "ci80_lower_bps": lo, "ci80_upper_bps": hi,
            "ci80_contains_zero": contains}


class TestVerdictMatrix:
    NEG = dict(sum_main=-100, sum_b0=-90, sum_gross=-110, sum_opt=-95,
               sum_drop_trade=-80, sum_drop_day=-70, half1_sum=-40, half2_sum=-60)
    POS = dict(sum_main=100, sum_b0=90, sum_gross=110, sum_opt=95,
               sum_drop_trade=80, sum_drop_day=70, half1_sum=40, half2_sum=60)

    def test_ci_contains_zero_inconclusive(self):
        v = classify_verdict(_stats(-50, 10, -70, 30, True), **self.NEG,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "UNDERPOWERED" in v["reasons"]

    def test_mean_within_mde_inconclusive(self):
        v = classify_verdict(_stats(5, 10, 1, 9, False), **self.POS,
                             b_net_sum=500, b_gross_sum=600)
        assert v["verdict"] == "INCONCLUSIVE" and "UNDERPOWERED" in v["reasons"]

    def test_execution_sign_flip_inconclusive(self):
        args = dict(self.NEG, sum_b0=10)
        v = classify_verdict(_stats(-50, 10, -70, -30, False), **args,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "EXECUTION_SENSITIVE" in v["reasons"]

    def test_entry_bar_boundary_flip_order_ambiguous(self):
        args = dict(self.NEG, sum_opt=10)
        v = classify_verdict(_stats(-50, 10, -70, -30, False), **args,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "ORDER_AMBIGUOUS" in v["reasons"]

    def test_extreme_drop_flip_inconclusive(self):
        args = dict(self.NEG, sum_drop_trade=10)
        v = classify_verdict(_stats(-50, 10, -70, -30, False), **args,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "EXTREME_SENSITIVE" in v["reasons"]

    def test_halfwindow_split_inconclusive(self):
        args = dict(self.NEG, half1_sum=10)
        v = classify_verdict(_stats(-50, 10, -70, -30, False), **args,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "HALFWINDOW_SPLIT" in v["reasons"]

    def test_protective_candidate_negative_all_gates(self):
        v = classify_verdict(_stats(-50, 10, -70, -30, False), **self.NEG,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "PROTECTIVE_CANDIDATE"
        assert v["auto_deploy"] is False

    def test_value_destruction_candidate_positive_b_net_positive(self):
        v = classify_verdict(_stats(50, 10, 30, 70, False), **self.POS,
                             b_net_sum=500, b_gross_sum=600)
        assert v["verdict"] == "VALUE_DESTRUCTION_CANDIDATE"
        assert v["auto_deploy"] is False

    def test_positive_delta_but_b_nonpositive_absolute(self):
        v = classify_verdict(_stats(50, 10, 30, 70, False), **self.POS,
                             b_net_sum=-100, b_gross_sum=50)
        assert v["verdict"] == "B_NONPOSITIVE_ABSOLUTE"
        assert v["auto_deploy"] is False

    def test_weighting_split_inconclusive(self):
        # 日等权 mean 与名义加权 ΣΔ 方向不一致 → 保守 INCONCLUSIVE
        v = classify_verdict(_stats(50, 10, 30, 70, False), **self.NEG,
                             b_net_sum=-500, b_gross_sum=-400)
        assert v["verdict"] == "INCONCLUSIVE" and "WEIGHTING_SPLIT" in v["reasons"]
