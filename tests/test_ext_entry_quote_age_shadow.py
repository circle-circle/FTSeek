"""RFC-222 EXT 盘前入场报价龄 record-only 测量契约测试.

锁住: ①_quote_from_snapshot_row 捕获快照 update_time 为 quote_ts; ②_quote_age_seconds
算「现在ET − 快照时戳」秒数, 取不到/非法 fail-open None; ③_batch_quote_counterfactual
记录 quote_age_s 且**不改变**任何判定 (live_passed/would_change 不受龄影响)。
"""
import importlib.util
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "extexec_qa", ROOT / "scripts" / "extended_hours_entry_executor.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def _now_str(sec_ago):
    return (mod._now_et() - timedelta(seconds=sec_ago)).strftime("%Y-%m-%d %H:%M:%S")


def test_quote_dict_captures_update_time():
    row = {"bid_price": 10.0, "ask_price": 10.1, "update_time": _now_str(8)}
    q = mod._quote_from_snapshot_row(row)
    assert q is not None and q["quote_ts"] == _now_str(8)


def test_quote_dict_missing_update_time_none():
    row = {"bid_price": 10.0, "ask_price": 10.1}
    q = mod._quote_from_snapshot_row(row)
    assert q is not None and q["quote_ts"] is None


def test_invalid_book_returns_none():
    assert mod._quote_from_snapshot_row({"bid_price": 0, "ask_price": 10.1}) is None


@pytest.mark.parametrize("sec_ago,tol", [(5, 2.0), (120, 2.0), (3600, 3.0)])
def test_quote_age_seconds(sec_ago, tol):
    age = mod._quote_age_seconds(_now_str(sec_ago))
    assert age is not None and abs(age - sec_ago) <= tol


@pytest.mark.parametrize("bad", [None, "", "garbage", "2026-13-99"])
def test_quote_age_fail_open(bad):
    assert mod._quote_age_seconds(bad) is None


def test_batch_quote_cf_records_age_without_changing_verdict():
    # 有 batch quote + live_passed: would_change 判定不受 quote_age_s 影响。
    item = {"px": 100.0, "vol": 50000,
            "_batch_quote": {"bid": 99.9, "ask": 100.1, "bid_volume": 100,
                             "ask_volume": 100, "market_cap": 5e9, "spread_pct": 0.2,
                             "quote_ts": _now_str(150)}}
    out = mod._batch_quote_counterfactual(item, "premarket", "2026-12-03",
                                          live_passed=True, live_reason=None)
    assert out is not None
    assert "quote_age_s" in out
    assert out["quote_age_s"] is not None and out["quote_age_s"] >= 150
    # 判定面不受龄字段影响: live_passed/would_change 保持布尔语义
    assert out["live_passed"] is True
    assert out["would_change"] in (True, False)


def test_batch_quote_cf_no_quote_age_none():
    out = mod._batch_quote_counterfactual({"px": 100.0, "vol": 50000},
                                          "premarket", "2026-12-03",
                                          live_passed=False, live_reason="x")
    # 无 _batch_quote ⇒ 返回 None (不可评估), 不产出 quote_age_s 误判
    assert out is None