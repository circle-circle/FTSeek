"""Archived from tests/coordinator/test_p0_p1_p2_fixes.py; not collected by active pytest."""


def test_p1_4_symbol_lock_independent_symbols():
    from app.utils.symbol_lock_registry import get_symbol_lock_registry
    reg = get_symbol_lock_registry()
    with reg.lock("NVDA", timeout=1.0) as got1:
        assert got1
        with reg.lock("AMD", timeout=1.0) as got2:
            assert got2


def test_p1_4_symbol_lock_same_symbol_blocks():
    import threading
    from app.utils.symbol_lock_registry import get_symbol_lock_registry
    reg = get_symbol_lock_registry()
    holding = threading.Event()
    release = threading.Event()

    def hold():
        with reg.lock("TSLA", timeout=-1):
            holding.set()
            release.wait(2)

    t = threading.Thread(target=hold, daemon=True)
    t.start()
    holding.wait(1)
    with reg.lock("TSLA", timeout=0) as got:
        assert not got
    release.set()
    t.join()
