"""Archived from tests/regression/test_trade_storage.py; not collected by active pytest."""


class TestExitReasonRegistry:
    """测试exit_reason注册表"""

    def test_all_standard_reasons_valid(self):
        from app.risk.exit_reason_registry import validate_exit_reason, EXIT_REASON_REGISTRY
        for reason in EXIT_REASON_REGISTRY:
            assert validate_exit_reason(reason), f"{reason} should be valid"

    def test_suffix_format_valid(self):
        from app.risk.exit_reason_registry import validate_exit_reason
        assert validate_exit_reason("DAY_TRADE_TP@trail_suppressed")

    def test_unknown_reason_invalid(self):
        from app.risk.exit_reason_registry import validate_exit_reason
        assert not validate_exit_reason("TOTALLY_UNKNOWN_REASON")

    def test_normalize_legacy_reasons(self):
        from app.risk.exit_reason_registry import normalize_exit_reason
        assert normalize_exit_reason("tp1") == "TP1_PRICE_ACTION"
        assert normalize_exit_reason("stop_loss") == "SL_ATR_STOP"
