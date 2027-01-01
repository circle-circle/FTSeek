"""ET 交易日「收盘快照」取数 SSOT — capital_state_history (RFC-235/236).

背景: `capital_state` 自 2026-06-21 起是 **1 行/env 的当前态 UPSERT**
(`app/risk/capital_safety.py::_save_state`)。任何「区间 / 多日 / 轨迹 / as-of」
语义去读它都只会拿到 0 行 (历史日) 或 1 行 (最近值) —— 2027-01-01 周报刷屏、
日报历史无快照、复盘资金轨迹恒空都是同一根因。
正确数据源 = `capital_state_history` (`snapshot_time` 为 CST naive ISO 串)。

收盘口径: 每个 ET 交易日取 `[00:00 ET, 收盘+2min]` 内最后一条。
  实测 (2026-12): 收盘回写在 16:00:10~16:00:26 ET 才落盘, 下一 tick ~5min 后
  且价格已转盘后漂移 (12-29 16:00:25=96,798.655 → 16:05:31=96,797.365);
  2 分钟容差既覆盖收盘回写、又不吃盘后价。收盘后值冻结 ⇒ 报告内容 hash 稳定。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional

logger = logging.getLogger("ftseek_us.review.capital_snapshots")

# 收盘回写容差 (依据见模块 docstring)
CLOSE_SNAPSHOT_GRACE = timedelta(minutes=2)

_SQL_CLOSE_SNAPSHOT = (
    "SELECT * FROM capital_state_history "
    "WHERE snapshot_time >= ? AND snapshot_time <= ? "
    "ORDER BY snapshot_time DESC, id DESC LIMIT 1"
)


def _holiday_hooks():
    try:
        from app.utils.holiday_calendar import (
            get_holiday_calendar, get_us_close_minutes_et,
        )
        return get_holiday_calendar().is_us_holiday, get_us_close_minutes_et
    except Exception as e:  # pragma: no cover - 依赖缺失时兜底
        logger.warning(f"[capital_snapshots] 交易日历不可用，按周一至周五 16:00 兜底: {e}", exc_info=True)
        return (lambda _d: False), None


def close_snapshots(query: Callable[[str, tuple], List[Dict]],
                    start_date: str, end_date: str) -> List[Dict]:
    """返回 [start_date, end_date] 内每个 ET 交易日收盘快照 (按日升序; 无数据日跳过)。

    `query(sql, params)` 需返回 list[dict] (dict 行)。
    返回行 = `capital_state_history` 全部列 + `day` (ET 日期 ISO 串)。
    """
    from app.utils.timezone import to_cst

    is_holiday, get_close_minutes = _holiday_hooks()
    try:
        day = datetime.strptime(start_date, "%Y-%m-%d").date()
        end_day = datetime.strptime(end_date, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return []

    points: List[Dict] = []
    while day <= end_day:
        if day.weekday() < 5 and not is_holiday(day):
            close_minutes = 16 * 60
            if get_close_minutes is not None:
                try:
                    candidate = int(get_close_minutes(day))
                    if 0 < candidate <= 24 * 60:
                        close_minutes = candidate
                except Exception as exc:
                    logger.warning(
                        "[capital_snapshots] %s 收盘时刻读取失败，按 16:00 ET 兜底: %s",
                        day, exc, exc_info=True,
                    )
            day_open_et = datetime.combine(day, datetime.min.time())
            # snapshot_time 落库为 CST naive ISO; to_cst(naive)=按 ET 解释换算 CST。
            # 上界补 .999999 使「恰好 close+容差」当秒快照也含入。
            start_cst = to_cst(day_open_et).strftime("%Y-%m-%dT%H:%M:%S")
            cutoff_cst = to_cst(
                day_open_et + timedelta(minutes=close_minutes) + CLOSE_SNAPSHOT_GRACE
            ).strftime("%Y-%m-%dT%H:%M:%S") + ".999999"
            rows = query(_SQL_CLOSE_SNAPSHOT, (start_cst, cutoff_cst)) or []
            if rows:
                row = dict(rows[0])
                row["day"] = day.isoformat()
                points.append(row)
        day += timedelta(days=1)
    return points


def latest_close_snapshot_on_or_before(query: Callable[[str, tuple], List[Dict]],
                                       date_str: str,
                                       lookback_days: int = 21) -> Optional[Dict]:
    """as-of 语义: 不晚于 date_str 的最近一个 ET 交易日收盘快照 (None=窗口内无数据)。"""
    try:
        end_day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    start_day = end_day - timedelta(days=max(1, int(lookback_days)))
    rows = close_snapshots(query, start_day.isoformat(), end_day.isoformat())
    return rows[-1] if rows else None
