"""Archived from tests/test_recommendations.py; not collected by active pytest."""


class TestPriceCalibrator:
    """测试价格校准器"""

    def test_calibrate_with_market_data(self):
        """测试带行情数据的校准"""
        from app.recommendations.price_calibrator import PriceCalibrator

        calibrator = PriceCalibrator(config={"enabled": True})
        recommendations = {
            "recommendations": [
                {"symbol": "NVDA", "entry_zone": "145.00-147.00", "action": "BUY"}
            ]
        }
        market_data = {"NVDA": {"price": 146.5, "change_pct": 1.2}}
        result = calibrator.calibrate(recommendations, market_data)
        assert isinstance(result, dict)

    def test_calibrate_missing_price(self):
        """测试行情缺失时的容错"""
        from unittest.mock import patch
        from app.recommendations.price_calibrator import PriceCalibrator

        calibrator = PriceCalibrator(config={"enabled": True})
        recommendations = {
            "recommendations": [
                {
                    "symbol": "UNKNOWN_TICKER",
                    "entry_zone": "100.00-102.00",
                    "action": "BUY",
                }
            ]
        }
        with patch.object(PriceCalibrator, "_fetch_quote", return_value=None):
            result = calibrator.calibrate(recommendations, market_data={})
        assert result is not None
        item = result["recommendations"][0]
        assert item.get("entry_zone_calibrated", {}).get("calibration_failed") is True

    def test_calibrate_disabled(self):
        """测试禁用状态"""
        from app.recommendations.price_calibrator import PriceCalibrator

        calibrator = PriceCalibrator(config={"enabled": False})
        recommendations = {
            "recommendations": [
                {"symbol": "AAPL", "entry_zone": "180.00-185.00", "action": "BUY"}
            ]
        }
        result = calibrator.calibrate(recommendations)
        assert result == recommendations
