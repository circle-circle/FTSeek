"""QuoteSnapshot 纯适配契约 + entry-confirm 双源影子逐键黄金对拍。"""
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.data.quote_snapshot import QuoteSnapshot
from app.playbook import entry_confirm_gate as ecg


def test_field_mapping_units_and_caller_owned_degradation():
    quote = {
        "symbol": "US.IGNORED",
        "price": 101.25,
        "last": 999.0,  # router.get_quote 原口径优先 price
        "lv3_bid": 101.0,
        "bid": 1.0,
        "lv3_ask": 101.5,
        "ask": 2.0,
        "timestamp": 1000.0,
        "update_time": 999.0,
        "quote_age_ms": 1250,
        "data_source": "futu_lv3_push",
    }
    snap = QuoteSnapshot.from_quote(
        quote, "US.TEST", received_ts=1000.0,
        stale_after_seconds=1.0, degraded_reason="caller_policy")
    assert snap.symbol == "US.TEST"
    assert (snap.bid, snap.ask, snap.last, snap.mid) == (101.0, 101.5, 101.25, 101.25)
    assert snap.quote_ts == 1000.0  # 原 provider timestamp，Unix 秒
    assert snap.received_ts == 1000.0
    assert snap.age_seconds == 1.25  # quote_age_ms / 1000，严格秒口径
    assert snap.source == "futu_lv3_push"
    assert snap.is_stale is True
    assert snap.degraded_reason == "caller_policy"


def test_age_uses_injected_clock_and_stale_is_strictly_greater():
    quote_ts = "2026-12-11T15:00:00+00:00"
    received = datetime(2026, 12, 11, 15, 0, 12, 500000,
                        tzinfo=timezone.utc).timestamp()
    snap = QuoteSnapshot.from_quote(
        {"price": 100, "timestamp": quote_ts}, "US.TEST",
        stale_after_seconds=12.5, clock=lambda: received)
    assert snap.received_ts == received
    assert snap.age_seconds == 12.5
    assert snap.is_stale is False  # 与既有新鲜度门一致：等于阈值不判 stale


def test_exchange_update_time_naive_is_et_and_quote_ts_remains_original():
    received = datetime(2027, 1, 1, 14, 30, 7, tzinfo=timezone.utc).timestamp()
    snap = QuoteSnapshot.from_quote(
        {"price": 100, "timestamp": "provider-raw",
         "update_time": "2027-01-01 09:30:00"},
        "US.TEST", received_ts=received, stale_after_seconds=5)
    assert snap.quote_ts == "provider-raw"
    assert snap.age_seconds == 7.0
    assert snap.is_stale is True


@pytest.mark.parametrize("quote", [
    {},
    {"timestamp": "not-a-time"},
    {"timestamp": "2027-01-01T09:30:00"},  # 普通 naive timestamp 不猜时区
    {"timestamp": 100.0, "quote_age_ms": "bad"},
    {"timestamp": 100.0, "lv3_quote_age_ms": float("nan")},
])
def test_unknown_or_invalid_age_is_not_rewritten_or_gated(quote):
    snap = QuoteSnapshot.from_quote(
        quote, "US.TEST", received_ts=105.0, stale_after_seconds=1)
    assert snap.age_seconds is None
    assert snap.is_stale is None
    assert snap.degraded_reason is None  # 适配器不自行发明降级策略


def test_invalid_book_is_described_without_a_new_quality_gate():
    snap = QuoteSnapshot.from_quote(
        {"price": "100.05", "bid": "bad", "ask": None,
         "timestamp": "bad", "source": "finnhub"},
        "US.TEST", received_ts="bad", stale_after_seconds="bad")
    assert snap.last == "100.05"  # 保留 legacy JSON 类型，影子值不漂移
    assert snap.bid == "bad" and snap.ask is None and snap.mid is None
    assert snap.received_ts is None and snap.age_seconds is None
    assert snap.is_stale is None and snap.degraded_reason is None
    assert snap.source == "finnhub"


def _legacy_shadow_record(cheap, legacy, record_ts):
    """本批接线前的原字段算法，作为黄金 oracle；不调用新适配器。"""
    rec = {"ts": record_ts, "symbol": "US.TEST", "status": "ERROR",
           "legacy_last": legacy.get("last"),
           "legacy_book_status": legacy.get("book_status"),
           "legacy_ts": legacy.get("ts")}
    try:
        cp, lp = cheap.get("price"), legacy.get("last")
        if cp is None or lp is None or float(cp) <= 0 or float(lp) <= 0:
            raise ValueError(f"双报价无效: cheap={cp} legacy={lp}")
        rec.update({
            "status": "OK", "cheap_price": cp,
            "diff_bps": round((float(cp) - float(lp)) / float(lp) * 10000, 3),
            "cheap_ts": cheap.get("timestamp"),
        })
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
    return rec


@pytest.mark.parametrize("cheap", [
    {"price": 100.05, "timestamp": "t2"},
    {"price": 100.05, "last": 999.0, "bid": 100.0, "ask": 100.1,
     "timestamp": 1766000000.0, "update_time": "2026-12-11 10:00:00",
     "quote_age_ms": 25, "data_source": "futu_lv3"},
    {"price": "100.05", "timestamp": None},
    {"price": 0, "timestamp": "t2"},
    {"price": "bad", "timestamp": "t2"},
    {"price": 100.05, "bid": object(), "timestamp": "bad-ts"},
])
def test_entry_confirm_shadow_record_is_key_for_key_identical(
        tmp_path, monkeypatch, cheap):
    monkeypatch.setenv("ENTRY_CONFIRM_QUOTE_PATH_SHADOW", "1")
    ecg._QUOTE_SHADOW_LAST.clear()
    scheduler = MagicMock()
    scheduler.data_router.get_quote.return_value = cheap
    legacy = {"last": 100.0, "book_status": "ok", "ts": "t1"}
    out = tmp_path / "shadow.jsonl"

    ecg._quote_path_shadow(scheduler, "US.TEST", legacy, _out_path=out)

    actual = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    expected = _legacy_shadow_record(cheap, legacy, actual["ts"])
    assert actual == expected  # 全键、值及 JSON 数值/字符串类型一致
    scheduler.data_router.get_quote.assert_called_once_with("US.TEST")
    scheduler.data_router.get_full_market_context.assert_not_called()


def test_current_quotes_decision_projection_unchanged_with_adapter_shadow(
        tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_CONFIRM_QUOTE_PATH_SHADOW", "1")
    ecg._QUOTE_SHADOW_LAST.clear()
    scheduler = MagicMock()
    scheduler.data_router.get_full_market_context.return_value = {
        "price": 100.0, "lv3_bid": 99.9, "lv3_ask": 100.1,
        "timestamp": "2026-12-11T10:00:00",
    }
    scheduler.data_router.get_quote.return_value = {
        "price": 100.05, "timestamp": "t2"}

    result = ecg._current_quotes(scheduler, "US.TEST")

    assert result == {"last": 100.0, "bid": 99.9, "ask": 100.1,
                      "mid": 100.0, "ts": "2026-12-11T10:00:00",
                      "book_status": "ok"}
    scheduler.data_router.get_full_market_context.assert_called_once_with("US.TEST")
    scheduler.data_router.get_quote.assert_called_once_with("US.TEST")
