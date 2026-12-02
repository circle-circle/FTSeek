"""C2 full/light 入场上下文等价比较（纯函数，record-only）。"""
from __future__ import annotations

from app.playbook.entry_band import classify_trigger


def _positive(value):
    try:
        number = float(value or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _vwap_decision(is_short, price, vwap, tolerance):
    price = _positive(price)
    vwap = _positive(vwap)
    if price is None or vwap is None:
        return "missing", None
    deviation = (price - vwap) / vwap
    blocked = deviation > tolerance if is_short else deviation < -tolerance
    return ("wrong_side" if blocked else "aligned"), deviation


def compare_trigger_contexts(full, light, *, is_short, entry_price,
                             vwap_tolerance=0.003, knife_floor=0.03,
                             chase_zone=0.05, near_miss_tolerance=0.01,
                             vol_ok=True):
    """比较真实门输出；字段缺失误差与门分歧分列，不用 0 冒充观测。

    价格/VWAP 为 USD/股；change_percent 与各 delta_pct/pp 分别为百分比/
    百分比/百分点。返回纯 JSON 可序列化 dict，不读写文件、不调用行情。
    """
    full = full if isinstance(full, dict) else {}
    light = light if isinstance(light, dict) else {}
    full_price = _positive(full.get("price"))
    light_price = _positive(light.get("price"))
    full_vwap = _positive(full.get("vwap_intraday") or full.get("vwap"))
    light_vwap = _positive(light.get("vwap_intraday") or light.get("vwap"))

    full_band = classify_trigger(is_short, entry_price, full_price,
                                 knife_floor, chase_zone, vol_ok, near_miss_tolerance)
    light_band = classify_trigger(is_short, entry_price, light_price,
                                  knife_floor, chase_zone, vol_ok, near_miss_tolerance)
    full_decision, full_deviation = _vwap_decision(
        is_short, full_price, full_vwap, vwap_tolerance)
    light_decision, light_deviation = _vwap_decision(
        is_short, light_price, light_vwap, vwap_tolerance)
    entry = _positive(entry_price)
    full_extreme = (abs(full_price - entry) / entry > 0.08
                    if full_price is not None and entry is not None else None)
    light_extreme = (abs(light_price - entry) / entry > 0.08
                     if light_price is not None and entry is not None else None)
    comparisons = {
        "band": full_band == light_band,
        "vwap": full_decision == light_decision,
        "extreme_gap": full_extreme == light_extreme,
    }
    return {
        "schema": "c2_trigger_context_equiv_v1",
        "evaluable": full_price is not None and light_price is not None,
        "full": {"price": full_price, "vwap_intraday": full_vwap,
                 "prev_close": _positive(full.get("prev_close")),
                 "change_percent": full.get("change_percent"),
                 "data_source": full.get("data_source")},
        "light": {"price": light_price, "vwap_intraday": light_vwap,
                  "prev_close": _positive(light.get("prev_close")),
                  "change_percent": light.get("change_percent"),
                  "data_source": light.get("data_source")},
        "price_delta_pct": (round((light_price - full_price) / full_price * 100.0, 6)
                            if full_price is not None and light_price is not None else None),
        "vwap_delta_pct": (round((light_vwap - full_vwap) / full_vwap * 100.0, 6)
                           if full_vwap is not None and light_vwap is not None else None),
        "full_band_triggered": full_band[0], "light_band_triggered": light_band[0],
        "full_band_path": full_band[1], "light_band_path": light_band[1],
        "full_vwap_decision": full_decision, "light_vwap_decision": light_decision,
        "full_vwap_deviation": full_deviation, "light_vwap_deviation": light_deviation,
        "full_extreme_gap": full_extreme, "light_extreme_gap": light_extreme,
        "gate_equal": comparisons,
        "all_gate_decisions_equal": bool(
            full_price is not None and light_price is not None and all(comparisons.values())),
    }
