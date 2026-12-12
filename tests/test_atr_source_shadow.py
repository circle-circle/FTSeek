"""D1 后半 ATR 双源影子仪器契约 (2026-12-11, DEB-20261210-netcap-speedup §5.2 D1).

默认关=零变更 (无 router 调用/无文件); 开=record-only 对照落 jsonl, 主 ATR 不变;
节流与异常隔离钉死。数据源切换须等价窗结算后另批 (本测试不授权切换)。
"""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.risk.position_exit_monitor import ExitMonitor


@pytest.fixture()
def monitor():
    m = ExitMonitor.__new__(ExitMonitor)
    m._quote_ctx = MagicMock()
    m._cached_exit_policy = {"progressive_trailing": {"atr_floor_coef": 0.85}}
    m._atr_fail_warn_ts = {}
    return m


def _bars(n=60, px=100.0):
    return [{"time": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
             "open": px, "high": px + 1.0, "low": px - 1.0, "close": px,
             "volume": 1000} for i in range(n)]


def test_flag_off_zero_side_effects(tmp_path, monkeypatch, monitor):
    monkeypatch.delenv("EXIT_MONITOR_ATR_SOURCE_SHADOW", raising=False)
    out = tmp_path / "atr_src.jsonl"
    with patch("app.data.market_data_router.get_market_data_router") as gr:
        monitor._atr_source_shadow("US.TEST", 2.0, 60, _out_path=out)
        gr.assert_not_called()
    assert not out.exists()


def test_flag_on_record_only_diff_and_throttle(tmp_path, monkeypatch, monitor):
    monkeypatch.setenv("EXIT_MONITOR_ATR_SOURCE_SHADOW", "1")
    out = tmp_path / "atr_src.jsonl"
    router = MagicMock()
    router.get_daily_bars.return_value = _bars()
    with patch("app.data.market_data_router.get_market_data_router", return_value=router):
        monitor._atr_source_shadow("US.TEST", 2.0, 60, _out_path=out,
                                   sdk_last_bar=_bars()[-1]["time"])
        monitor._atr_source_shadow("US.TEST", 2.0, 60, _out_path=out,
                                   sdk_last_bar=_bars()[-1]["time"])  # 300s 节流
    assert router.get_daily_bars.call_count == 1
    lines = out.read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["symbol"] == "US.TEST" and rec["atr_sdk"] == 2.0
    assert rec["n_shared"] == 60 and rec["diff_bps"] is not None
    # bars 恒幅 TR=2 → ATR14=2.0, median 2×0.85=1.7 → atr_shared=2.0 → diff 0
    assert rec["atr_shared"] == pytest.approx(2.0, abs=1e-6)
    assert rec["diff_bps"] == pytest.approx(0.0, abs=0.01)
    assert rec["status"] == "OK" and rec["same_last_bar"] is True
    assert rec["same_bar_count"] is True and rec["last_bar_sdk"] == _bars()[-1]["time"]


def test_instrument_exception_isolated(tmp_path, monkeypatch, monitor):
    monkeypatch.setenv("EXIT_MONITOR_ATR_SOURCE_SHADOW", "1")
    out = tmp_path / "x.jsonl"
    with patch("app.data.market_data_router.get_market_data_router",
               side_effect=RuntimeError("boom")):
        monitor._atr_source_shadow("US.TEST", 2.0, 60,
                                   _out_path=out)  # 不得抛出
    rec = json.loads(out.read_text().splitlines()[0])
    assert rec["status"] == "ERROR" and "RuntimeError" in rec["error"]


def test_short_bars_skipped(tmp_path, monkeypatch, monitor):
    monkeypatch.setenv("EXIT_MONITOR_ATR_SOURCE_SHADOW", "1")
    out = tmp_path / "atr_src.jsonl"
    router = MagicMock()
    router.get_daily_bars.return_value = _bars(n=10)
    with patch("app.data.market_data_router.get_market_data_router", return_value=router):
        monitor._atr_source_shadow("US.TEST", 2.0, 60, _out_path=out)
    rec = json.loads(out.read_text().splitlines()[0])
    assert rec["status"] == "ERROR" and "共享日K不足" in rec["error"]


def test_default_output_uses_repo_data_dir(tmp_path, monkeypatch, monitor):
    monkeypatch.setenv("EXIT_MONITOR_ATR_SOURCE_SHADOW", "1")
    router = MagicMock()
    router.get_daily_bars.return_value = _bars()
    with patch("app.data.market_data_router.get_market_data_router", return_value=router), \
         patch("app.core.paths.get_data_dir", return_value=tmp_path):
        monitor._atr_source_shadow("US.TEST", 2.0, 60)
    assert (tmp_path / "shadow" / "exit_monitor_atr_source_shadow.jsonl").exists()


def test_failed_sdk_also_invokes_instrument(monkeypatch, monitor):
    calls = []
    monkeypatch.setattr(monitor, "_atr_source_shadow",
                        lambda *args, **kwargs: calls.append((args, kwargs)))
    monitor._quote_ctx.request_history_kline.return_value = (1, None, None)
    assert monitor._calc_atr_from_kline("US.TEST") == 0.0
    assert calls and calls[0][0][:3] == ("US.TEST", 0.0, 0)


def test_wired_into_calc_atr(monkeypatch, monitor):
    calls = []
    monkeypatch.setattr(monitor, "_atr_source_shadow",
                        lambda s, a, n, **kwargs: calls.append((s, a, n, kwargs)))
    import pandas as pd
    frame = pd.DataFrame(_bars())
    frame = frame.rename(columns={"time": "time_key"})
    monitor._quote_ctx.request_history_kline.return_value = (0, frame, None)
    atr = monitor._calc_atr_from_kline("US.TEST")
    assert atr > 0 and calls and calls[0][0] == "US.TEST"
    assert calls[0][3]["sdk_last_bar"] == _bars()[-1]["time"]