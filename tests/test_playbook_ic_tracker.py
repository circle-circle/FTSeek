"""Tests for app.playbook.ic_tracker — 幂等性保障."""
import json
import sqlite3
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from app.playbook.ic_tracker import backfill_forward_returns
from app.playbook.db import PlaybookDB


class TestBackfillForwardReturns:
    """backfill_forward_returns 幂等性测试."""

    @pytest.fixture
    def db(self, tmp_path):
        db_path = tmp_path / "test_ic_tracker.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        db = PlaybookDB(conn=conn)
        db.ensure_tables()
        return db

    def _make_market_data(self, close_price: float):
        """构造返回固定日线的 mock market_data."""
        md = MagicMock()

        def _get_daily_bars(symbol, count=30):
            # 生成从 today-count 到 today-1 的日线 (默认覆盖 30 天, 与 ic_tracker 一致)
            bars = []
            for i in range(count, 0, -1):
                d = date(2026, 6, 27) - timedelta(days=i)
                bars.append({
                    "time": d.isoformat(),
                    "close": close_price,
                    "open": close_price * 0.99,
                    "high": close_price * 1.01,
                    "low": close_price * 0.98,
                    "basis": "NONE", "source": "test_unadjusted",
                })
            return bars

        md.get_daily_bars = _get_daily_bars
        return md

    def _insert_instruction(self, db, symbol="US.TEST", direction="BUY",
                             entry_price=100.0, trade_date="2026-06-20"):
        conn = db._conn()
        conn.execute(
            """
            INSERT INTO playbook_instructions
            (date, symbol, direction, entry_price, stop_loss, take_profit, position_size, confidence, outcome, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (trade_date, symbol, direction, entry_price, 98.0, 104.0, 10, 70, "holding",
             "2026-06-20T10:00:00", "2026-06-20T10:00:00"),
        )
        conn.commit()
        return db.get_instruction(trade_date, symbol)

    def test_backfill_forward_returns_is_idempotent(self, db):
        """同一交易日多次 backfill 应返回相同结果, 不会重复计数或报错."""
        inst = self._insert_instruction(db, trade_date="2026-06-20")
        market_data = self._make_market_data(close_price=105.0)

        # 第一次回填
        updated1 = backfill_forward_returns(db, market_data, trade_date="2026-06-26")
        assert updated1 == 1

        inst_after = db.get_instruction_by_id(inst["id"])
        assert inst_after["fwd_return_t1"] is not None
        assert inst_after["fwd_return_t3"] is not None
        # T+5 可能跨周末无数据, 不强制非空

        # 第二次回填 (幂等性关键)
        updated2 = backfill_forward_returns(db, market_data, trade_date="2026-06-26")
        assert updated2 == 1  # 仍更新 1 条, 不会重复插入

        inst_second = db.get_instruction_by_id(inst["id"])
        assert inst_second["fwd_return_t1"] == inst_after["fwd_return_t1"]
        assert inst_second["fwd_return_t3"] == inst_after["fwd_return_t3"]
        assert inst_second["fwd_return_t5"] == inst_after["fwd_return_t5"]

    def test_backfill_forward_returns_updates_consistently_on_price_change(self, db):
        """价格变化后重新 backfill, 应更新为新值."""
        inst = self._insert_instruction(db, trade_date="2026-06-20")
        md1 = self._make_market_data(close_price=105.0)
        backfill_forward_returns(db, md1, trade_date="2026-06-26")
        r1 = db.get_instruction_by_id(inst["id"])["fwd_return_t1"]

        # 模拟价格变化后重新 backfill
        md2 = self._make_market_data(close_price=110.0)
        backfill_forward_returns(db, md2, trade_date="2026-06-26")
        r2 = db.get_instruction_by_id(inst["id"])["fwd_return_t1"]

        assert r2 != r1
        # BUY 方向, 110 > 105, 收益应更高
        assert r2 > r1

    def test_backfill_forward_returns_skips_skip_direction(self, db):
        """SKIP 方向的指令不应被回填."""
        self._insert_instruction(db, direction="SKIP", trade_date="2026-06-20")
        market_data = self._make_market_data(close_price=105.0)
        updated = backfill_forward_returns(db, market_data, trade_date="2026-06-26")
        assert updated == 0

    def test_backfill_fetches_each_symbol_once(self, db):
        """2026-08-27 ret=-1根因修: 同 symbol 多条指令应只拉一次日线 (按 symbol 去重)."""
        self._insert_instruction(db, symbol="US.AAA", trade_date="2026-06-19")
        self._insert_instruction(db, symbol="US.AAA", trade_date="2026-06-20")
        self._insert_instruction(db, symbol="US.BBB", trade_date="2026-06-20")

        calls = []
        inner = self._make_market_data(close_price=105.0)

        def _counting_get_daily_bars(symbol, count=30):
            calls.append(symbol)
            return inner.get_daily_bars(symbol, count=count)

        market_data = MagicMock()
        market_data.get_daily_bars = _counting_get_daily_bars
        updated = backfill_forward_returns(market_data=market_data, db=db, trade_date="2026-06-26")

        assert updated == 3  # 三条指令都完成回填
        assert sorted(calls) == ["US.AAA", "US.BBB"]  # 但只拉 2 次

    def test_backfill_caches_failed_symbol_within_run(self, db):
        """拉取抛异常的 symbol 在同一轮 backfill 内不重试 (失败也记忆, 下一跑自愈)."""
        self._insert_instruction(db, symbol="US.CCC", trade_date="2026-06-19")
        self._insert_instruction(db, symbol="US.CCC", trade_date="2026-06-20")

        calls = []

        def _raise(symbol, count=30):
            calls.append(symbol)
            raise RuntimeError("all sources failed")

        market_data = MagicMock()
        market_data.get_daily_bars = _raise
        updated = backfill_forward_returns(market_data=market_data, db=db, trade_date="2026-06-26")

        assert updated == 0
        assert calls == ["US.CCC"]  # 只敲一次门

    def test_sndk_split_qfq_raw_entry_is_unknown_and_still_counted(self, db):
        """修复前SHORT会产生+87.5%假收益；修复后NULL=UNKNOWN且行数保留。"""
        inst = self._insert_instruction(
            db, symbol="US.SNDK", direction="SELL_SHORT",
            entry_price=1737.99, trade_date="2026-11-19")
        bars = [
            {"time": "2026-11-19", "open": 217.0, "high": 218.0,
             "low": 216.0, "close": 217.24875,
             "basis": "QFQ", "source": "futu_test"},
            {"time": "2026-11-20", "open": 217.1, "high": 218.0,
             "low": 216.0, "close": 217.24875,
             "basis": "QFQ", "source": "futu_test"},
        ]
        legacy_fake_return = (1737.99 - 217.24875) / 1737.99
        assert legacy_fake_return == pytest.approx(0.875)
        md = MagicMock()
        md.get_daily_bars.return_value = bars

        updated = backfill_forward_returns(db, md, trade_date="2026-11-20")

        assert updated == 1, "UNKNOWN must not silently drop the instruction count"
        row = db.get_instruction_by_id(inst["id"])
        assert row["fwd_return_intraday"] is None
        assert row["fwd_return_t1"] is None
        assert row["fwd_return_t1_adj"] is None
        # Same-series open→close ratio remains valid because adjustment cancels.
        assert row["fwd_return_intraday_open"] is not None
        metadata = row["metadata_json"]
        metadata = json.loads(metadata) if isinstance(metadata, str) else metadata
        assert metadata["fwd_return_basis_status"] == "basis_mismatch"
        assert metadata["fwd_return_status"] == "UNKNOWN"
        assert metadata["fwd_return_basis"]["basis"] == "QFQ"
        assert "fwd_return_intraday" in metadata["fwd_return_unknown_fields"]
