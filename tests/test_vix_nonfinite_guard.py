"""VIX 非有限/非法输入必须在数据源与最终拒单门双层 fail-closed。"""
import pytest

from app.data.vix_source import vixy_to_vix
from app.risk.vix_guard import VIXGuard


@pytest.mark.parametrize("value", [None, True, False, "bad", float("nan"),
                                   float("inf"), float("-inf"), 0, -1])
def test_vixy_conversion_rejects_non_positive_and_nonfinite(value):
    assert vixy_to_vix(value) is None


def test_vixy_conversion_keeps_valid_value():
    assert vixy_to_vix(20.0) == 17.0


@pytest.mark.parametrize("value", [None, True, False, "bad", float("nan"),
                                   float("inf"), float("-inf"), 0, -1])
def test_guard_rejects_invalid_without_changing_state(value):
    guard = VIXGuard()
    guard._is_blocked = False
    guard._unblock_candidate_since = 123.0
    guard._last_vix = 22.0
    blocked, reason = guard.should_block(value)
    assert blocked is True
    assert reason in ("vix_data_unavailable", "vix_data_invalid")
    assert guard._is_blocked is False
    assert guard._unblock_candidate_since == 123.0
    assert guard._last_vix == 22.0


def test_guard_nan_cannot_unblock_existing_block():
    guard = VIXGuard()
    guard._is_blocked = True
    guard._unblock_candidate_since = 123.0
    assert guard.should_block(float("nan")) == (True, "vix_data_invalid")
    assert guard._is_blocked is True
    assert guard._unblock_candidate_since == 123.0


def test_guard_normal_thresholds_unchanged():
    guard = VIXGuard()
    guard._is_blocked = False
    assert guard.should_block(29.0)[0] is True
    guard._is_blocked = False
    assert guard.should_block(20.0) == (False, "ok")
