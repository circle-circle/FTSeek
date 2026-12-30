"""app/utils/formatting.py 契约测试 (工单 76210)

覆盖验收断言、边界 (负数/零/超大数/None) 与非法输入的 FormatError 行为。
"""
import math

import pytest

from app.utils.formatting import FormatError, format_money, format_pct


class TestFormatMoney:
    @pytest.mark.parametrize("amount,expected", [
        (1234567.891, "1,234,567.89"),   # 验收 1
        (0, "0.00"),                     # 验收 1: 零
        (-9876.5, "-9,876.50"),          # 验收 1: 负数
    ])
    def test_acceptance(self, amount, expected):
        assert format_money(amount) == expected

    @pytest.mark.parametrize("amount,expected", [
        (0.0, "0.00"),
        (-0.0, "-0.00"),
        (999.999, "1,000.00"),           # 进位跨千分位
        (1000, "1,000.00"),
        (10**12, "1,000,000,000,000.00"),  # 超大数 10^12
        (-10**12, "-1,000,000,000,000.00"),
        (0.005, "0.01"),
        (1234567, "1,234,567.00"),       # int 输入
    ])
    def test_boundaries(self, amount, expected):
        assert format_money(amount) == expected

    @pytest.mark.parametrize("bad", [
        "1234.5",        # 字符串
        "",
        float("nan"),    # NaN
        float("inf"),
        float("-inf"),
        True,            # bool 不算数值
        None,
        [1],
        {"a": 1},
    ])
    def test_invalid_input_raises_format_error(self, bad):
        with pytest.raises(FormatError):
            format_money(bad)


class TestFormatPct:
    @pytest.mark.parametrize("ratio,kwargs,expected", [
        (0.1234, {}, "12.34%"),          # 验收 2
        (1, {}, "100.00%"),              # 验收 2
        (None, {}, "N/A"),               # 验收 2: None
        (0.001, {"digits": 1}, "0.1%"),  # 验收 2: digits=1
    ])
    def test_acceptance(self, ratio, kwargs, expected):
        assert format_pct(ratio, **kwargs) == expected

    @pytest.mark.parametrize("ratio,kwargs,expected", [
        (0, {}, "0.00%"),
        (-0.1234, {}, "-12.34%"),        # 负数
        (10**12, {}, "100000000000000.00%"),  # 超大数不做千分位, 仅定点
        (None, {"digits": 4}, "N/A"),    # None 优先于 digits
        (0.123456, {"digits": 0}, "12%"),
        (0.123456, {"digits": 4}, "12.3456%"),
        (1.0, {"digits": 1}, "100.0%"),
    ])
    def test_boundaries(self, ratio, kwargs, expected):
        assert format_pct(ratio, **kwargs) == expected

    @pytest.mark.parametrize("bad", [
        "0.12",          # 字符串
        "",
        float("nan"),    # NaN
        float("inf"),
        float("-inf"),
        True,
        [0.1],
    ])
    def test_invalid_input_raises_format_error(self, bad):
        with pytest.raises(FormatError):
            format_pct(bad)

    @pytest.mark.parametrize("bad_digits", [-1, 2.0, "2", True, None])
    def test_invalid_digits_raises_format_error(self, bad_digits):
        with pytest.raises(FormatError):
            format_pct(0.1234, digits=bad_digits)


def test_format_error_is_value_error():
    assert issubclass(FormatError, ValueError)
    with pytest.raises(ValueError):
        format_money(math.nan)