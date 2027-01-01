"""Process-wide ownership for the on-disk daily-K snapshot.

The JSON file is shared by all FutuLV3Provider instances, so parsing and hydration
must also be single-flight per file version.  State is keyed by absolute path to
keep tests and any alternate data roots isolated.  This module owns state only;
freshness and session-final validation remain in ``futu_lv3_provider``.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional


@dataclass
class DailyDiskState:
    cache: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    cache_time: Dict[str, float] = field(default_factory=dict)
    # symbol -> {autype, source, as_of, fetched_at}; legacy misses stay UNKNOWN.
    cache_meta: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    loaded: bool = False
    dirty: bool = False
    last_flush: float = 0.0
    next_probe: float = 0.0
    mtime_ns: Optional[int] = None
    delta_base_mtime_ns: Optional[int] = None
    delta_generation: int = -1
    delta_manifest_mtime_ns: Optional[int] = None
    delta_hashes: Dict[str, str] = field(default_factory=dict)
    delta_parsed_bytes: int = 0
    lock: Any = field(default_factory=threading.RLock)


_STATES: Dict[str, DailyDiskState] = {}
_STATES_LOCK = threading.Lock()


def get_daily_disk_state(path: str) -> DailyDiskState:
    """Return the one state object for an absolute on-disk snapshot path."""
    key = os.path.abspath(os.fspath(path))
    with _STATES_LOCK:
        state = _STATES.get(key)
        if state is None:
            state = DailyDiskState()
            _STATES[key] = state
        return state


def reset_daily_disk_states() -> None:
    """Clear process-wide states; intended for isolated contract tests only."""
    with _STATES_LOCK:
        _STATES.clear()
