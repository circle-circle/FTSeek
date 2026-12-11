# tests/risk/test_pre_trade_check.py
import pytest
from app.risk.pre_trade_check import PreTradeChecker
from app.core.models import SignalScore, Direction
from tests.helpers.prod_db_seal import prod_db_seal  # noqa: F401 (fixture)

# 模块级密封: checker.check 深层触达 capital_safety/earnings 单例直写生产库
# (2026-12-11 归因), 一致性副本读语义不变、写落副本。
pytestmark = pytest.mark.usefixtures("prod_db_seal")


@pytest.fixture(autouse=True)
def _stub_pdt_guard(monkeypatch):
    """密封 PDT 保护 (P0 2026-04-21 新增): get_pdt_guard 是全局单例,
    读真实日内交易计数 — 实盘状态会让测试随机 PDT_BLOCKED. 测试放行."""
    class _StubPDT:
        def update_equity(self, equity):
            pass

        def check_trade_permission(self, is_overnight=False):
            return True, "", "low"

    monkeypatch.setattr("app.risk.pre_trade_check.get_pdt_guard", lambda: _StubPDT())


@pytest.fixture(autouse=True)
def _stub_market_state(monkeypatch):
    """密封 P1 Regime Gate 活市况 (2026-12-11 既存失败归因修复):
    MarketStateChecker 读真实 SPY MA200/VIX — SPY<MA200 时 LONG 被 P1_SPY_BEAR
    拦截, 测试随行情红绿 (与 PDT 同型病灶). 密封为多头友好市况, 只测信号层逻辑."""
    class _StubMSC:
        def vix_below_25(self):
            return True

        def spy_above_ma200(self):
            return True

        def _fetch_vix(self):
            return 15.0  # <20 ⇒ 不触发 HIGH_VOL 警戒

    monkeypatch.setattr("app.analysis.market_state.MarketStateChecker", _StubMSC)


def test_pre_trade_check_allows_good_signal():
    """测试预交易检查：好信号应该通过"""
    checker = PreTradeChecker()

    signal = SignalScore(
        symbol="AAPL",
        direction=Direction.LONG,
        strength=75,
        confidence=0.8,
    )

    result = checker.check(signal)
    assert result.allowed == True
    assert result.reason is None


def test_pre_trade_check_rejects_low_confidence():
    """测试预交易检查：低置信度应该拒绝"""
    checker = PreTradeChecker(min_confidence=0.60)

    signal = SignalScore(
        symbol="AAPL",
        direction=Direction.LONG,
        strength=75,  # 需过 RFC058 strength 硬地板 (50 会先被 SIGNAL_TOO_WEAK 拒)
        confidence=0.40,  # 低于阈值
    )

    result = checker.check(signal)
    assert result.allowed == False
    assert "LOW_CONFIDENCE" in result.reason


def test_p1_spy_bear_blocks_long_only(monkeypatch):
    """P1 Regime Gate 负向契约 (kimi 审查补覆盖): SPY<MA200 拦 LONG 不拦 SHORT.

    显式覆盖 autouse 密封为熊市市况, 钉死方向感知门本体 (此前全仓无 P1_SPY_BEAR 用例)."""
    class _BearMSC:
        def vix_below_25(self):
            return True

        def spy_above_ma200(self):
            return False

        def _fetch_vix(self):
            return 15.0
    monkeypatch.setattr("app.analysis.market_state.MarketStateChecker", _BearMSC)
    checker = PreTradeChecker()
    long_sig = SignalScore(symbol="AAPL", direction=Direction.LONG,
                           strength=75, confidence=0.8)
    short_sig = SignalScore(symbol="AAPL", direction=Direction.SHORT,
                            strength=75, confidence=0.8)
    long_res = checker.check(long_sig)
    assert long_res.allowed is False
    assert "P1_SPY_BEAR" in long_res.reason
    short_res = checker.check(short_sig)
    assert "P1_SPY_BEAR" not in (short_res.reason or "")
