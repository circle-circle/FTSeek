"""历史K线错误分类的唯一策略（provider与刷新脚本共用）。

分类只依赖错误文本，不依赖当前账户额度数字。quota=按账户/标的/7日窗口的
历史额度耗尽；transient=瞬时频率/连接/超时；other=其余票级或未知错误。
"""
from __future__ import annotations

_QUOTA_ERROR_MARKERS = (
    "历史K线额度不足",
    "已用正股额度",
    "额度会在7天后全部释放",
)
_TRANSIENT_ERROR_MARKERS = (
    "K线配额窗口满",
    "获取历史K线频率太高",
    "请求频率",
    "超时",
    "timeout",
    "timed out",
    "连接失败",
    "连接断开",
)


def classify_kline_error(error: object) -> str:
    """返回 quota | transient | other；None/非字符串安全转文本。"""
    text = str(error or "")
    if any(marker in text for marker in _QUOTA_ERROR_MARKERS):
        return "quota"
    if any(marker in text for marker in _TRANSIENT_ERROR_MARKERS):
        return "transient"
    return "other"
