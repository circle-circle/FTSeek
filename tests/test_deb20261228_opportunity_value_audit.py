"""Unit contracts for RFC-20261228 four-stage opportunity-value math."""
from scripts.deb20261228_opportunity_value_audit import (
    geometry,
    net_geometry,
    stage_summary,
    value_at_price,
)


def test_original_value_consumption_and_risk_expansion_example():
    result = value_at_price("LONG", (100.0, 98.0, 104.0), 102.0)
    assert result["gross_rr"] == 0.5
    assert result["reward_consumption_pct"] == 50.0
    assert result["risk_expansion_pct"] == 100.0


def test_short_geometry_rejects_wrong_sided_prices():
    valid = geometry("SHORT", 100.0, 105.0, 90.0)
    assert valid["gross_rr"] == 2.0
    assert valid["valid"] is True
    invalid = geometry("SHORT", 100.0, 95.0, 90.0)
    assert invalid["valid"] is False
    assert invalid["gross_rr"] is None


def test_net_geometry_accepts_explicit_zero_fees():
    result = net_geometry("LONG", 102.0, 98.0, 104.0, 10, 0)
    assert result == {"net_rr": 0.5, "net_risk_usd": 40.0, "net_reward_usd": 20.0}


def test_confirmed_holdout_is_not_an_executable_reference():
    rows = [
        {"confirmed": {"arm": "treatment", "price": 101.0, "gross_rr": 0.8,
                       "reward_consumption_pct": 20.0, "risk_expansion_pct": 30.0}},
        {"confirmed": {"arm": "holdout", "price": None, "gross_rr": None,
                       "reward_consumption_pct": None, "risk_expansion_pct": None}},
    ]
    result = stage_summary(rows, "confirmed")
    assert result["n"] == 2
    assert result["treatment"] == 1
    assert result["holdout_not_applicable"] == 1
    assert result["reference_only"] == 1
    assert result["price_missing"] == 1
