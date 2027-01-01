"""共享报价读模型：只适配调用方已有的报价字典，不取数、不裁决。

价格字段保留源值的 JSON 类型，避免遥测接入时把数字字符串等 legacy 形态改写；
单位均为 USD/股。``quote_ts`` 是源字典原样的 ``timestamp``（兼容 ``ts``），
``received_ts`` 是 Unix 秒。``age_seconds`` 优先复用源已测得的报价龄，其次用
``source_asof/update_time``，最后才用 ``quote_ts``；无法确定时返回 None，不猜值。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo


_ET = ZoneInfo("America/New_York")


def _finite_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _epoch_seconds(value: Any, *, naive_is_et: bool) -> Optional[float]:
    """解析 Unix 秒/ISO 时间；普通 timestamp 的 naive 串不擅自猜时区。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _finite_float(value)
    if isinstance(value, datetime):
        stamp = value
    elif isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    else:
        return None
    if stamp.tzinfo is None:
        if not naive_is_et:
            return None
        stamp = stamp.replace(tzinfo=_ET)
    try:
        return _finite_float(stamp.timestamp())
    except (OSError, OverflowError, ValueError):
        return None


def _measured_age_seconds(quote: Any) -> Optional[float]:
    # 与既有 reprice_quote_age_ms 同序、同单位；非法高优先级值不洗成另一口径。
    for key in ("lv3_quote_age_ms", "quote_age_ms"):
        raw = quote.get(key)
        if raw is None:
            continue
        value = _finite_float(raw)
        return None if value is None else value / 1000.0
    return None


def _has_measured_age(quote: Any) -> bool:
    return any(quote.get(key) is not None
               for key in ("lv3_quote_age_ms", "quote_age_ms"))


@dataclass(frozen=True)
class QuoteSnapshot:
    """一次报价观察的不可变描述；``is_stale=None`` 表示未评估或年龄未知。"""

    symbol: str
    bid: Any
    ask: Any
    last: Any
    mid: Any
    quote_ts: Any
    received_ts: Optional[float]
    age_seconds: Optional[float]
    source: str
    is_stale: Optional[bool]
    degraded_reason: Optional[str]

    @classmethod
    def from_quote(
        cls,
        quote: Any,
        symbol: str,
        *,
        received_ts: Any = None,
        stale_after_seconds: Any = None,
        degraded_reason: Optional[str] = None,
        clock: Callable[[], float] = time.time,
    ) -> "QuoteSnapshot":
        """复用现有 quote/context 字典；不做网络调用、盘口门或降级源判定。"""
        bid = quote.get("lv3_bid") or quote.get("bid")
        ask = quote.get("lv3_ask") or quote.get("ask")
        # Router/provider 契约以 price 为主；仅缺失/None 才用 last 别名，0 原样保留。
        price = quote.get("price")
        last = price if price is not None else quote.get("last")
        mid = quote.get("mid")
        bid_number = _finite_float(bid)
        ask_number = _finite_float(ask)
        if mid is None and bid_number is not None and ask_number is not None:
            mid = (bid_number + ask_number) / 2.0

        quote_ts = (quote.get("timestamp") if "timestamp" in quote
                    else quote.get("ts"))
        if received_ts is None:
            received_ts = clock()
        received_seconds = _finite_float(received_ts)

        age_seconds = _measured_age_seconds(quote)
        if age_seconds is None and not _has_measured_age(quote):
            source_stamp = quote.get("source_asof") or quote.get("update_time")
            if source_stamp:
                source_seconds = _epoch_seconds(source_stamp, naive_is_et=True)
            else:
                source_seconds = _epoch_seconds(quote_ts, naive_is_et=False)
            if source_seconds is not None and received_seconds is not None:
                age_seconds = received_seconds - source_seconds

        threshold = _finite_float(stale_after_seconds)
        is_stale = (age_seconds > threshold
                    if age_seconds is not None and threshold is not None else None)
        source = str(quote.get("data_source") or quote.get("source") or "unknown")
        return cls(
            symbol=str(symbol or quote.get("symbol") or ""),
            bid=bid,
            ask=ask,
            last=last,
            mid=mid,
            quote_ts=quote_ts,
            received_ts=received_seconds,
            age_seconds=age_seconds,
            source=source,
            is_stale=is_stale,
            degraded_reason=degraded_reason,
        )
