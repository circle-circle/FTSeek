"""P1 (DEB-20261227): loss_exit_recovery_check.session_of 分桶测试 (只读, 无网络)。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    p = ROOT / "scripts" / "loss_exit_recovery_check.py"
    spec = importlib.util.spec_from_file_location("loss_exit_recovery_check", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


M = _load()


def test_session_buckets_et_offsets():
    # 09:36 ET (-04:00) → open
    assert M.session_of("2026-08-21T09:36:06-04:00") == "open(09:30-10:00)"
    # 10:16 ET → mid
    assert M.session_of("2026-08-14T10:16:03-04:00") == "mid(10:00-11:00)"
    # 12:00 ET → late
    assert M.session_of("2026-08-14T12:00:00-04:00") == "late(11:00-16:00)"
    # 08:00 ET (盘前) → premarket
    assert M.session_of("2026-08-14T08:00:00-04:00") == "premarket(<09:30)"
    # 16:05 ET → afterhours
    assert M.session_of("2026-08-14T16:05:00-04:00") == "afterhours(>=16:00)"


def test_naive_treated_as_cst_and_converted():
    # naive 08:00 视为 CST = 20:00 ET(前一天) → afterhours
    assert M.session_of("2026-08-15 08:00:00") == "afterhours(>=16:00)"


def test_bad_input_returns_unknown():
    assert M.session_of("") == "?"
    assert M.session_of(None) == "?"
    assert M.session_of("not-a-date") == "?"


def test_scheme_is_contiguous_non_overlapping():
    sch = M.SESSION_SCHEME
    assert sch[0][1] == 0 and sch[-1][2] == 1440
    for a, b in zip(sch, sch[1:]):
        assert a[2] == b[1], (a, b)
