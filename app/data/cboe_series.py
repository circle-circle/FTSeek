# -*- coding: utf-8 -*-
"""CBOE 官方指数日线 CSV 的纯解析原语。

生产取数方负责 HTTP、缓存与失败冷却；本模块只负责从响应中找最新有效收盘，
并同时返回观测日。不得用响应写入时刻冒充 as_of，也不得给缺失值编默认值。
"""
import csv
import io
import logging
import math
from datetime import datetime
from typing import Optional, Tuple

logger = logging.getLogger(__name__)


CBOE_VIX_HISTORY_URL = (
    "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
)


def latest_valid_close(text: str) -> Tuple[Optional[str], Optional[float]]:
    """返回 CBOE 日线 CSV 中最新有效 ``(YYYY-MM-DD, close)``。

    坏日期、缺列、非有限值和非正收盘一律跳过；全部无效时返回 ``(None, None)``。
    数值单位为 VIX 指数点，不是百分比。
    """
    for row in reversed(list(csv.reader(io.StringIO(text or "")))):
        if len(row) < 5:
            continue
        try:
            as_of = datetime.strptime(row[0].strip(), "%m/%d/%Y").date().isoformat()
            value = float(row[4])
        except (TypeError, ValueError):
            logger.warning("[cboe_series] 跳过无效日线行: %s", row[:5], exc_info=True)
            continue
        if math.isfinite(value) and value > 0:
            return as_of, value
    return None, None
