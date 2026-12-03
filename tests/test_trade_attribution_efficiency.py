"""DEB-20261202: 利润保留率/回吐率口径契约（纯展示，不改交易）。"""

from app.analysis.trade_attribution import compute_attribution


def _efficiency(result):
    return next(d for d in result.dimensions if d.name == "efficiency")


def test_long_profit_giveback_uses_complement_of_lock_ratio():
    """NTAP 实值: 保留 8.4/26.48≈32%，回吐应为约 68% 而非 32%。"""
    result = compute_attribution(
        symbol="US.NTAP", direction="LONG", entry_price=172.76,
        exit_price=173.285, quantity=16,
        entry_time="2026-12-02T09:47:36-05:00",
        exit_time="2026-12-02T09:55:12-05:00",
        peak_price=174.415, trough_price=172.76,
    )
    efficiency = _efficiency(result)
    assert "严重回吐" in efficiency.label
    assert "回吐 68%" in efficiency.label
    assert "保留 32%" in efficiency.label
    assert "严重回吐 (32%)" not in efficiency.label


def test_short_profit_giveback_uses_direction_independent_complement():
    """MRVL SHORT 实值: 保留约 28%，回吐约 72%，方向切换不得改变口径。"""
    result = compute_attribution(
        symbol="US.MRVL", direction="SHORT", entry_price=151.28,
        exit_price=150.62, quantity=38,
        entry_time="2026-12-02T09:45:15-05:00",
        exit_time="2026-12-02T10:05:00-05:00",
        peak_price=148.9293, trough_price=154.72,
    )
    efficiency = _efficiency(result)
    assert "回吐 72%" in efficiency.label
    assert "保留 28%" in efficiency.label
    assert "严重回吐 (28%)" not in efficiency.label


def test_high_lock_ratio_text_remains_unchanged():
    result = compute_attribution(
        symbol="US.TEST", direction="LONG", entry_price=100.0,
        exit_price=108.0, quantity=10,
        entry_time="2026-12-02T10:00:00-05:00",
        exit_time="2026-12-02T11:00:00-05:00",
        peak_price=110.0, trough_price=100.0,
    )
    assert _efficiency(result).label == "锁利优秀 (80%)"
