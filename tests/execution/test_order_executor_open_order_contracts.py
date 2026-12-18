import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from futu import RET_OK, TrdEnv

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.pipeline.order_executor import _query_broker_open_orders


class FakeDataFrame:
    def __init__(self, empty=True):
        self.empty = empty


class FakeTradeContext:
    def __init__(self, ret, data):
        self.ret = ret
        self.data = data
        self.captured = None

    def order_list_query(self, **kwargs):
        self.captured = kwargs
        return self.ret, self.data


def _scheduler_with_adapter(adapter):
    return SimpleNamespace(
        execution_engine=SimpleNamespace(broker_adapter=adapter)
    )


def test_open_order_query_failure_returns_unknown():
    trade_context = FakeTradeContext(-1, None)
    adapter = SimpleNamespace(trade_ctx=trade_context, trade_env=1, account_id=123)

    result = _query_broker_open_orders(_scheduler_with_adapter(adapter), "US.AAPL")

    assert result is None


def test_open_order_query_success_empty_returns_empty_list():
    trade_context = FakeTradeContext(RET_OK, FakeDataFrame(empty=True))
    adapter = SimpleNamespace(trade_ctx=trade_context, trade_env=1, account_id=123)

    result = _query_broker_open_orders(_scheduler_with_adapter(adapter), "US.AAPL")

    assert result == []


def test_open_order_query_uses_shared_environment_resolver():
    trade_context = FakeTradeContext(RET_OK, FakeDataFrame(empty=True))
    adapter = SimpleNamespace(
        trade_ctx=trade_context, trade_env="1", account_id="123"
    )

    result = _query_broker_open_orders(_scheduler_with_adapter(adapter), "US.AAPL")

    assert result == []
    assert trade_context.captured["trd_env"] == TrdEnv.SIMULATE


@pytest.mark.parametrize("status,expected", [
    ("SUBMITTED", 1), ("FILLED_PART", 1), ("CANCELLING_ALL", 1),
    ("CANCELLING_PART", 1), ("CANCELLED_ALL", 0), ("CANCELLED_PART", 0),
    ("FILLED_ALL", 0), ("FAILED", 0), ("SOME_NEW_STATE", 1),
])
def test_open_order_query_uses_exact_active_status_contract(status, expected):
    data = pd.DataFrame([{"order_id": "OID-1", "order_status": status,
                          "qty": 100.0, "dealt_qty": 30.0}])
    trade_context = FakeTradeContext(RET_OK, data)
    adapter = SimpleNamespace(trade_ctx=trade_context, trade_env=1, account_id=123)

    result = _query_broker_open_orders(_scheduler_with_adapter(adapter), "US.AAPL")

    assert len(result) == expected
    if expected:
        assert result[0]["dealt_qty"] == 30.0
