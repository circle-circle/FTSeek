"""D2/D3 影子仪器契约 (2026-12-11, DEB-20261210-netcap-speedup §5.2, record-only).

默认关=零变更 (无文件/无额外取数/主判定不变); 开=只写对照 jsonl, 主判定仍走原路径;
节流与异常隔离钉死。切换生产路径须等价窗结算后另批 (本测试不授权切换)。
测试一律 tmp 路径 (_out_path), 不触生产 shadow 目录。
"""
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.playbook import entry_confirm_gate as ecg
from app.data.market_data_router import MarketDataRouter


@pytest.fixture()
def scheduler():
    s = MagicMock()
    s.data_router.get_full_market_context.return_value = {
        "price": 100.0, "lv3_bid": 99.9, "lv3_ask": 100.1,
        "timestamp": "2026-12-11T10:00:00",
    }
    s.data_router.get_quote.return_value = {"price": 100.05, "timestamp": "t2"}
    return s


def test_d2_flag_off_zero_side_effects(monkeypatch, scheduler):
    monkeypatch.delenv("ENTRY_CONFIRM_QUOTE_PATH_SHADOW", raising=False)
    ecg._QUOTE_SHADOW_LAST.clear()
    q = ecg._current_quotes(scheduler, "US.TEST")
    assert q["last"] == 100.0 and q["book_status"] == "ok"
    scheduler.data_router.get_quote.assert_not_called()


def test_d2_wired_into_current_quotes(monkeypatch, scheduler):
    calls = []
    monkeypatch.setattr(ecg, "_quote_path_shadow",
                        lambda s, sym, legacy: calls.append((sym, legacy)))
    q = ecg._current_quotes(scheduler, "US.TEST")
    assert calls and calls[0][0] == "US.TEST" and calls[0][1]["last"] == q["last"]


def test_d2_flag_on_record_only_and_throttled(tmp_path, monkeypatch, scheduler):
    monkeypatch.setenv("ENTRY_CONFIRM_QUOTE_PATH_SHADOW", "1")
    ecg._QUOTE_SHADOW_LAST.clear()
    out = tmp_path / "d2.jsonl"
    legacy = {"last": 100.0, "book_status": "ok", "ts": "t1"}
    ecg._quote_path_shadow(scheduler, "US.TEST", legacy, _out_path=out)
    ecg._quote_path_shadow(scheduler, "US.TEST", legacy, _out_path=out)  # 30s 节流
    assert scheduler.data_router.get_quote.call_count == 1
    lines = out.read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["symbol"] == "US.TEST"
    assert rec["legacy_last"] == 100.0 and rec["cheap_price"] == 100.05
    assert rec["diff_bps"] == pytest.approx(5.0, abs=0.01)


def test_d2_instrument_exception_isolated(tmp_path, monkeypatch, scheduler):
    monkeypatch.setenv("ENTRY_CONFIRM_QUOTE_PATH_SHADOW", "1")
    ecg._QUOTE_SHADOW_LAST.clear()
    scheduler.data_router.get_quote.side_effect = RuntimeError("boom")
    out = tmp_path / "d2.jsonl"
    ecg._quote_path_shadow(scheduler, "US.TEST", {"last": 100.0},
                           _out_path=out)  # 不得抛出
    rec = json.loads(out.read_text().splitlines()[0])
    assert rec["status"] == "ERROR" and "RuntimeError" in rec["error"]
    q = ecg._current_quotes(scheduler, "US.TEST")
    assert q["last"] == 100.0


def test_d3_flag_off_zero_side_effects(tmp_path, monkeypatch):
    monkeypatch.delenv("FULL_CONTEXT_REUSE_SHADOW", raising=False)
    r = MarketDataRouter.__new__(MarketDataRouter)
    out = tmp_path / "d3.jsonl"
    r._ctx_reuse_shadow("US.TEST", _out_path=out)
    r._ctx_reuse_shadow("US.TEST", _out_path=out)
    assert not out.exists()


def test_d3_flag_on_logs_duplicate_within_window(tmp_path, monkeypatch):
    monkeypatch.setenv("FULL_CONTEXT_REUSE_SHADOW", "1")
    r = MarketDataRouter.__new__(MarketDataRouter)
    out = tmp_path / "d3.jsonl"
    r._ctx_reuse_shadow("US.D3TEST", _out_path=out)
    r._ctx_reuse_shadow("US.D3TEST", _out_path=out)  # 15s 窗内重复 → 记 1 条
    r._ctx_reuse_shadow("US.D3OTHER", _out_path=out)  # 首见不记
    lines = out.read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["symbol"] == "US.D3TEST" and rec["gap_s"] < 15.0


def test_d3_callsite_wired_in_full_context():
    import app.data.market_data_router as m
    text = Path(m.__file__).read_text(encoding="utf-8")
    assert "self._ctx_reuse_shadow(symbol)" in text