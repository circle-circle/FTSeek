"""金额/百分比格式化工具 (SSOT)

统一报告/推送模块的金额与百分比输出口径, 替代各处自行拼接字符串。
纯函数、仅标准库; 非法输入 (字符串/bool/NaN/Inf 等) 抛 FormatError。
"""
from __future__ import annotations

import math


class FormatError(ValueError):
    """格式化输入非法 (类型不支持或非有限数值)。"""


def _validate_finite_number(value: float | int, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FormatError(f"{name} 必须是 int/float, 实际为 {type(value).__name__}: {value!r}")
    if not math.isfinite(value):
        raise FormatError(f"{name} 必须是有限数值, 实际为 {value!r}")
    return float(value)


def format_money(amount: float | int) -> str:
    """金额格式化: 千分位分隔 + 保留 2 位小数。

    Usage:
        format_money(1234567.891) -> "1,234,567.89"
        format_money(0)           -> "0.00"
        format_money(-9876.5)     -> "-9,876.50"
    """
    value = _validate_finite_number(amount, "amount")
    return f"{value:,.2f}"


def format_pct(ratio: float | None, digits: int = 2) -> str:
    """比例转百分比字符串; None 表示缺失, 输出 "N/A"。

    Usage:
        format_pct(0.1234)          -> "12.34%"
        format_pct(1)               -> "100.00%"
        format_pct(None)            -> "N/A"
        format_pct(0.001, digits=1) -> "0.1%"
    """
    if ratio is None:
        return "N/A"
    if isinstance(digits, bool) or not isinstance(digits, int) or digits < 0:
        raise FormatError(f"digits 必须是非负整数, 实际为 {digits!r}")
    value = _validate_finite_number(ratio, "ratio")
    return f"{value * 100:.{digits}f}%"