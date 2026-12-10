"""D1 ExitMonitor 同参双拉日K去重 (2026-12-11, DEB-20261210-netcap-speedup §5.2 D1, 用户授权).

原 _calc_atr_from_kline 对同一 (symbol, K_DAY, 320, start, end) 请求两次, 第二次只为
算 median TR 底限 ⇒ 每持仓每轮烧 2 个历史额度槽。修后复用首次原始数据:
  ① API 调用 2→1 (额度止血);
  ② ATR 值与原双拉逻辑逐值相等 (同参同窗返回等价, mock 同帧钉死);
  ③ 失败路径 (rows<15 / ret!=0 / 异常) 行为不变。
不切换数据源 (router 共享缓存切换须复权等价验证, 另批影子)。
"""
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from app.risk.position_exit_monitor import ExitMonitor


def _kline_frame(n=60, seed=7):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    high = close + rng.uniform(0.2, 1.5, n)
    low = close - rng.uniform(0.2, 1.5, n)
    return pd.DataFrame({
        "time_key": [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(n)],
        "open": close, "close": close, "high": high, "low": low,
        "volume": [1000] * n,
    })


def _legacy_atr(frame, floor_coef=0.85):
    """原双拉逻辑的独立参考实现 (两次同帧 = 同参同窗等价假设)."""
    d = frame.copy()
    d["prev_close"] = d["close"].shift(1)
    d["tr1"] = d["high"] - d["low"]
    d["tr2"] = abs(d["high"] - d["prev_close"])
    d["tr3"] = abs(d["low"] - d["prev_close"])
    d["tr"] = d[["tr1", "tr2", "tr3"]].max(axis=1)
    atr = float(d["tr"].rolling(window=14).mean().iloc[-1])
    d2 = frame.copy()
    d2["prev_close"] = d2["close"].shift(1)
    d2["tr"] = d2[["high", "low", "prev_close"]].apply(
        lambda r: max(r["high"] - r["low"],
                      abs(r["high"] - r["prev_close"]),
                      abs(r["low"] - r["prev_close"])), axis=1)
    median_tr = float(d2["tr"].dropna().median())
    return max(atr, median_tr * floor_coef)


@pytest.fixture()
def monitor():
    m = ExitMonitor.__new__(ExitMonitor)  # 跳过 __init__ 重依赖, 只装本测试所需字段
    m._quote_ctx = MagicMock()
    m._cached_exit_policy = {"progressive_trailing": {"atr_floor_coef": 0.85}}
    m._atr_fail_warn_ts = {}
    return m


def test_single_api_call_and_value_equals_legacy(monitor):
    frame = _kline_frame()
    monitor._quote_ctx.request_history_kline.return_value = (0, frame, None)
    atr = monitor._calc_atr_from_kline("US.TEST")
    assert monitor._quote_ctx.request_history_kline.call_count == 1  # 原为 2
    assert atr == pytest.approx(_legacy_atr(frame), abs=1e-9)
    assert atr > 0


def test_floor_actually_binds(monitor):
    # 构造近 14 日极窄幅 (ATR14 很小) 而历史宽幅 ⇒ 底限必须生效, 证明 median 腿仍在算
    frame = _kline_frame(n=60)
    frame.loc[46:, "high"] = frame.loc[46:, "close"] + 0.01
    frame.loc[46:, "low"] = frame.loc[46:, "close"] - 0.01
    monitor._quote_ctx.request_history_kline.return_value = (0, frame, None)
    atr = monitor._calc_atr_from_kline("US.TEST")
    d = frame.copy()
    d["prev_close"] = d["close"].shift(1)
    tr = pd.concat([d["high"] - d["low"],
                    (d["high"] - d["prev_close"]).abs(),
                    (d["low"] - d["prev_close"]).abs()], axis=1).max(axis=1)
    atr14 = float(tr.rolling(14).mean().iloc[-1])
    assert atr > atr14  # 底限抬升生效
    assert atr == pytest.approx(_legacy_atr(frame), abs=1e-9)


def test_short_rows_failure_path_unchanged(monitor):
    frame = _kline_frame(n=10)
    monitor._quote_ctx.request_history_kline.return_value = (0, frame, None)
    assert monitor._calc_atr_from_kline("US.TEST") == 0.0
    assert monitor._quote_ctx.request_history_kline.call_count == 1


def test_api_error_path_unchanged(monitor):
    monitor._quote_ctx.request_history_kline.return_value = (-1, None, "err")
    assert monitor._calc_atr_from_kline("US.TEST") == 0.0


def test_no_quote_ctx_path_unchanged(monitor):
    monitor._quote_ctx = None
    assert monitor._calc_atr_from_kline("US.TEST") == 0.0