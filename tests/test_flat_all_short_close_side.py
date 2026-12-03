"""FLAT_ALL/conflict-resolution 平仓方向 bug 修复契约测试 (DEB-20261203-flat-all-short-side).

根因: 平空(SHORT)路径用 trd_side="BUY_BACK" → broker_adapter 映射 TrdSide.BUY_BACK,
富途下单只接受 BUY/SELL ⇒ 平空被拒 (NVDA 2026-12-03 FLAT_ALL 实证)。
修复: 平空用 "BUY" (→ TrdSide.BUY), 对齐 broker_adapter 正常工作路径 (:738 TrdSide.BUY)。
本测试锁住: 平空路径不再用 BUY_BACK, 且 broker_adapter 对 "BUY"/"SELL" 映射正确。
"""
import inspect
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _src(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_no_buy_back_in_close_paths():
    """平空路径不得再用 BUY_BACK (富途拒收)."""
    oe = _src("app/pipeline/order_executor.py")
    pm = _src("app/pipeline/position_monitor.py")
    # trd_side 赋值里不应出现 BUY_BACK (平空应 BUY)
    assert 'trd_side="BUY_BACK"' not in oe
    assert 'else "BUY_BACK"' not in oe
    assert 'trd_side="SELL" if position.direction == Direction.LONG else "BUY_BACK"' not in pm


def test_close_long_uses_sell_close_short_uses_buy():
    """平多=SELL / 平空=BUY (方向几何)."""
    oe = _src("app/pipeline/order_executor.py")
    assert 'trd_side="SELL" if position.direction == Direction.LONG else "BUY"' in oe


def test_broker_adapter_maps_buy_sell():
    """broker_adapter 对 BUY/SELL 映射到 TrdSide.BUY/SELL (富途接受的提交方向)."""
    import app.execution.broker_adapter as ba
    src = inspect.getsource(ba)
    assert '"BUY": TrdSide.BUY' in src
    assert '"SELL": TrdSide.SELL' in src


def test_playbook_guard_still_present():
    """R-7b/R-7c playbook 护栏 (is_playbook_open_position) 仍在 _close_position (不被本修复移除)."""
    oe = _src("app/pipeline/order_executor.py")
    assert "is_playbook_open_position" in oe