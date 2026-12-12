"""历史K线错误分类的唯一策略（provider与刷新脚本共用）。

分类只依赖错误文本，不依赖当前账户额度数字。quota=按账户/标的/7日窗口的
历史额度耗尽；transient=瞬时频率/连接/超时；other=其余票级或未知错误。
"""
from __future__ import annotations

import logging
import os
import threading
import time

_log = logging.getLogger(__name__)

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


class _DailyKQuotaGuard:
    """进程内、账户级日 K 冷却状态；代际防旧请求晚成功误清冷却。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.blocked = False
        self.blocked_until = 0.0
        self.probe_inflight = False
        self.generation = 0
        self.last_error = ""
        self.open_count = 0
        self.fallback_count = 0
        self.probe_count = 0
        # 自最近一次 quota_breaker_open 起的 episode 计数（成功解除不清零，留作收尾核对；
        # 再次 open 时重置）。单位：调用次数（计数），非标的数。
        self.episode_fallback_count = 0
        self.last_fallback_log_at = 0.0


_GUARDS = {}
_GUARDS_LOCK = threading.Lock()
_QUOTA_COOLDOWN_SEC = 300.0
_PROBE_FAILURE_COOLDOWN_SEC = 30.0
# B3（DEB-20261212 §15.4）：fallback 聚合 INFO 节流窗——episode 首笔立即落日志，
# 其后同账户至多每 60s 一条聚合摘要，避免 806 标的冷却期逐调用刷屏。
_FALLBACK_AGG_LOG_SEC = 60.0


def _guard_enabled() -> bool:
    return os.environ.get("FUTU_DAILY_K_QUOTA_BREAKER", "1") != "0"


def _guard_for(host: str, port: int):
    key = (str(host), int(port))
    with _GUARDS_LOCK:
        return _GUARDS.setdefault(key, _DailyKQuotaGuard())


def daily_kline_before(host: str, port: int, now=None) -> dict:
    """返回 allow/probe/fallback token；只有 probe 需要恢复结果回写。"""
    if not _guard_enabled():
        return {"action": "allow", "generation": 0}
    state = _guard_for(host, port)
    now = time.time() if now is None else float(now)
    with state.lock:
        token = {"host": str(host), "port": int(port), "generation": state.generation}
        if not state.blocked:
            return {**token, "action": "allow"}
        if now < state.blocked_until or state.probe_inflight:
            state.fallback_count += 1
            state.episode_fallback_count += 1
            if now - state.last_fallback_log_at >= _FALLBACK_AGG_LOG_SEC:
                state.last_fallback_log_at = now
                _log.info(
                    "[DailyKQuota] quota_breaker_fallback account=%s:%s generation=%s "
                    "remaining=%ss episode_fallback=%s total_fallback=%s total_open=%s total_probe=%s",
                    host, port, state.generation, int(max(0.0, state.blocked_until - now)),
                    state.episode_fallback_count, state.fallback_count,
                    state.open_count, state.probe_count)
            return {**token, "action": "fallback"}
        state.probe_inflight = True
        state.probe_count += 1
        _log.info("[DailyKQuota] quota_breaker_probe 冷却到期，允许 single-flight 恢复探测 account=%s:%s generation=%s",
                  host, port, state.generation)
        return {**token, "action": "probe"}


def record_daily_kline_quota(host: str, port: int, error: object, now=None) -> None:
    """明确账户额度错误：全账户日 K 冷却 5min，并作废较早探测代际。"""
    if not _guard_enabled():
        return
    state = _guard_for(host, port)
    now = time.time() if now is None else float(now)
    with state.lock:
        state.blocked = True
        state.blocked_until = now + _QUOTA_COOLDOWN_SEC
        state.probe_inflight = False
        state.generation += 1
        state.last_error = str(error or "")[:500]
        state.open_count += 1
        state.episode_fallback_count = 0
        state.last_fallback_log_at = 0.0
        _log.warning("[DailyKQuota] quota_breaker_open account=%s:%s cooldown=%ss: %s",
                     host, port, int(_QUOTA_COOLDOWN_SEC), state.last_error)


def daily_kline_after(token: dict, outcome: str, error: object = None, now=None) -> None:
    """回写探测结果；allow 无需处理，旧代际 success 不得清掉新冷却。"""
    if not _guard_enabled() or not token:
        return
    host, port = token["host"], token["port"]
    if outcome == "quota":
        record_daily_kline_quota(host, port, error, now=now)
        return
    if token.get("action") == "allow":
        return
    if token.get("action") != "probe":
        return
    state = _guard_for(host, port)
    now = time.time() if now is None else float(now)
    with state.lock:
        if state.generation != token.get("generation") or not state.probe_inflight:
            return
        state.probe_inflight = False
        if outcome == "success":
            state.blocked = False
            state.blocked_until = 0.0
            state.last_error = ""
            state.generation += 1
            _log.info("[DailyKQuota] 恢复探测成功，解除账户日 K 冷却 account=%s:%s "
                      "episode_fallback=%s total_open=%s total_fallback=%s total_probe=%s",
                      host, port, state.episode_fallback_count,
                      state.open_count, state.fallback_count, state.probe_count)
        else:
            # 非额度失败也限制重试频率；绝不能因此向所有等待者放行。
            state.blocked = True
            state.blocked_until = now + _PROBE_FAILURE_COOLDOWN_SEC
            state.last_error = str(error or outcome)[:500]
            _log.warning("[DailyKQuota] 恢复探测失败，保持冷却并短退避 30s account=%s:%s "
                         "episode_fallback=%s: %s",
                         host, port, state.episode_fallback_count, state.last_error)


def daily_kline_quota_snapshot(host: str, port: int, now=None) -> dict:
    """轻量遥测，供契约测试/健康检查，不暴露任何交易决策。"""
    state = _guard_for(host, port)
    now = time.time() if now is None else float(now)
    with state.lock:
        return {
            "blocked": state.blocked,
            "remaining_sec": max(0.0, state.blocked_until - now) if state.blocked else 0.0,
            "probe_inflight": state.probe_inflight,
            "generation": state.generation,
            "open_count": state.open_count,
            "fallback_count": state.fallback_count,
            "probe_count": state.probe_count,
            "episode_fallback_count": state.episode_fallback_count,
            "last_error": state.last_error,
        }


def _reset_daily_kline_quota_guards_for_tests() -> None:
    with _GUARDS_LOCK:
        _GUARDS.clear()
