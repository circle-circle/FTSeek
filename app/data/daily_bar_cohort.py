"""日K活跃cohort/刷新优先级的单一判定（无副作用，纯JSON读）。

优先级：POSITION=0（持仓）→ MANUAL=1（核心池）→ 未过期PLAN/SCAN/
INTRADAY_ALERT=2（当日计划/异动）。无expires_at的历史SCAN不冒充当日计划。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional


def active_bar_cohort(path: Path, now: Optional[datetime] = None) -> Dict[str, int]:
    """返回 symbol→priority。输入错形/空池/坏entry均抛错，由调用方显式降级。"""
    blob = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = blob.get("entries") or []
    if not isinstance(entries, list) or not entries:
        raise ValueError("active_pool_empty_or_entries_not_list")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result: Dict[str, int] = {}
    for entry in entries:
        if (not isinstance(entry, dict) or not isinstance(entry.get("code"), str)
                or not entry["code"].strip()):
            raise ValueError("active_pool_entry_invalid")
        source = entry.get("source")
        rank = None
        if source == "POSITION":
            rank = 0
        elif source == "MANUAL":
            rank = 1
        elif source in ("PLAN", "SCAN", "INTRADAY_ALERT"):
            expires = entry.get("expires_at")
            if expires:
                try:
                    dt = datetime.fromisoformat(str(expires))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt > now:
                        rank = 2
                except (TypeError, ValueError):
                    # 坏expiry宁可进入待核cohort，不静默漏检。
                    rank = 2
        if rank is not None:
            symbol = entry["code"].strip()
            result[symbol] = min(rank, result.get(symbol, rank))
    return result
