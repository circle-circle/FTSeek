"""VIX 取数日志降噪 + CBOE/FRED 日频真值共享槽位契约。

守四件:
  1. 值未变的重复成功取数 → DEBUG; 值变化 → INFO;
  2. 失败全栈按源/时间窗限频, 间歇成功不得重新武装全栈;
  3. CBOE→FRED 主链与实时估计共用 1h 成功槽位/失败冷却, 不拿陈旧值冒充;
  4. CBOE 可独立关闭回滚 FRED; 盘前恒等观测 record-only 不改取值。
"""
import logging
import threading

import pytest

from app.core.scheduler_triggers import MarketPhase
from app.data import vix_source as vs
from app.data.market_data_router import MarketDataRouter
from app.risk import vix_monitor as vm


def _bare_router():
    r = MarketDataRouter.__new__(MarketDataRouter)
    r._vix_log_lock = threading.Lock()
    r._vix_last_logged = None
    r._vix_premarket_stats = None
    return r


@pytest.fixture(autouse=True)
def _reset_opend_log_state(monkeypatch, tmp_path):
    monkeypatch.setattr(vs, "_last_logged_opend_vix", None)
    monkeypatch.setenv(vm.CBOE_DAILY_ENV_FLAG, "0")  # 旧 FRED 契约默认隔离 CBOE
    monkeypatch.setattr(vm, "CACHE_FILE", tmp_path / "vix_cache.json")


# ── 1. 重复成功降噪 ──────────────────────────────────────────────

def test_router_same_value_logs_debug_then_info_on_change(monkeypatch, caplog):
    r = _bare_router()
    monkeypatch.setattr(vs, "resolve_market_phase", lambda: MarketPhase.TRADING)
    with caplog.at_level(logging.DEBUG, logger="app.data.market_data_router"):
        r._log_vix_fetch(18.71, 22.01)
        r._log_vix_fetch(18.71, 22.01)
        r._log_vix_fetch(19.20, 22.59)
    infos = [x for x in caplog.records if x.levelno == logging.INFO]
    debugs = [x for x in caplog.records if x.levelno == logging.DEBUG]
    assert len(infos) == 2          # 首取 + 值变化
    assert len(debugs) == 1         # 重复同值
    assert "18.71" in debugs[0].getMessage()


def test_opend_same_value_logs_debug_then_info_on_change(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.data.vix_source"):
        vs._log_opend_vix_read(18.71, 22.01)
        vs._log_opend_vix_read(18.71, 22.01)
        vs._log_opend_vix_read(19.20, 22.59)
    infos = [x for x in caplog.records if x.levelno == logging.INFO]
    debugs = [x for x in caplog.records if x.levelno == logging.DEBUG]
    assert len(infos) == 2
    assert len(debugs) == 1


# ── 2. 首警 WARNING 带栈，重复 INFO 可见且不重复全栈 ──────────────────────────

def test_fred_failure_stack_first_repeat_info(monkeypatch, caplog):
    monkeypatch.setattr(vm.VIXMonitor, "_load_cache", lambda self: {})
    m = vm.VIXMonitor()

    def _boom(*a, **k):
        raise RuntimeError("fred unreachable")

    monkeypatch.setattr(vm.requests, "get", _boom)
    with caplog.at_level(logging.INFO, logger="ftseek_us.risk.vix_monitor"):
        assert m._fetch_vix_fred() is None
        assert m._fetch_vix_fred() is None
    warns = [x for x in caplog.records if x.levelno == logging.WARNING]
    infos = [x for x in caplog.records if x.levelno == logging.INFO]
    assert len(warns) == 1 and len(infos) == 1
    assert warns[0].exc_info is not None        # 首次带栈
    assert infos[0].exc_info is None            # 连续重复 INFO 单行
    assert "连续第2次" in infos[0].getMessage()


def test_fred_success_resets_fail_streak(monkeypatch, caplog):
    m = vm.VIXMonitor()

    class _Resp:
        text = "DATE,VIXCLS\n2026-12-10,16.0\n"

        def raise_for_status(self):
            pass

    monkeypatch.setattr(vm.requests, "get", lambda *a, **k: _Resp())
    assert m._fetch_vix_fred() == 16.0
    assert m._daily_fail_streaks["fred"] == 0


# ── 3. FRED 锚 1h 槽位 ───────────────────────────────────────────

def test_anchor_cached_within_ttl(monkeypatch):
    m = vm.VIXMonitor()
    calls = []

    def _fetch():
        calls.append(1)
        m._last_as_of = "2026-12-10"
        return 16.0

    monkeypatch.setattr(m, "_fetch_vix_fred", _fetch)
    assert m._get_daily_truth_anchor() == 16.0
    m._last_as_of = None                        # 模拟 get_vix 主链重置
    assert m._get_daily_truth_anchor() == 16.0         # TTL 内命中槽位
    assert m._last_as_of == "2026-12-10"        # as_of 随锚传播, 不冒充
    assert len(calls) == 1


def test_anchor_refetches_after_ttl(monkeypatch):
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    calls = []
    monkeypatch.setattr(m, "_fetch_vix_fred",
                        lambda: (calls.append(1), 16.0)[1])
    m._get_daily_truth_anchor()
    clock[0] += vm.DAILY_TRUTH_TTL_S + 1
    m._get_daily_truth_anchor()
    assert len(calls) == 2


def test_anchor_failure_cooldown_no_stale_fallback(monkeypatch):
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    calls = []

    def _fail():
        calls.append(1)
        return None

    monkeypatch.setattr(m, "_fetch_vix_fred", _fail)
    assert m._get_daily_truth_anchor() is None         # 失败如实 None
    clock[0] += 300                             # 5min 后 (原频率) 不再打
    assert m._get_daily_truth_anchor() is None
    assert len(calls) == 1
    clock[0] += vm.DAILY_TRUTH_RETRY_S          # 冷却期满才重试
    assert m._get_daily_truth_anchor() is None
    assert len(calls) == 2


def test_anchor_never_returns_expired_stale_value(monkeypatch):
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: 16.0)
    m._get_daily_truth_anchor()
    clock[0] += vm.DAILY_TRUTH_TTL_S + 1
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: None)
    assert m._get_daily_truth_anchor() is None         # 过期锚不得冒充新值


# ── 3B. CBOE 首选 / FRED 备用 / 主链共享（2026-12-16） ─────────────────────

def test_cboe_primary_is_shared_and_skips_fred(monkeypatch, tmp_path):
    monkeypatch.setenv(vm.CBOE_DAILY_ENV_FLAG, "1")
    monkeypatch.setattr(vm, "CACHE_FILE", tmp_path / "vix.json")
    monkeypatch.setattr(vm.VIXMonitor, "_load_cache", lambda self: {})
    m = vm.VIXMonitor()
    calls = []

    def _cboe():
        calls.append("cboe")
        m._last_as_of = "2026-12-14"
        return 24.61

    monkeypatch.setattr(m, "_fetch_vix_cboe", _cboe)
    monkeypatch.setattr(m, "_fetch_vix_fred",
                        lambda: (_ for _ in ()).throw(AssertionError("CBOE 成功不得打 FRED")))
    monkeypatch.setattr("app.core.scheduler_triggers.get_market_phase", lambda: "OVERNIGHT")

    assert m.get_vix() == 24.61
    assert m._get_daily_truth_anchor() == 24.61  # 实时估计复用主链, 不再取数
    assert calls == ["cboe"]
    assert m._cache["source"] == "cboe_daily"
    assert m._cache["as_of"] == "2026-12-14"
    assert m._cache["source_chain"] == "daily_truth_first"


def test_daily_truth_falls_back_to_fred_with_actual_source(monkeypatch):
    monkeypatch.setenv(vm.CBOE_DAILY_ENV_FLAG, "1")
    m = vm.VIXMonitor()
    monkeypatch.setattr(m, "_fetch_vix_cboe", lambda: None)

    def _fred():
        m._last_as_of = "2026-12-14"
        return 24.61

    monkeypatch.setattr(m, "_fetch_vix_fred", _fred)
    assert m._get_daily_truth_anchor() == 24.61
    assert m._last_daily_truth_source == "fred"
    assert m._daily_truth_anchor[1] == "2026-12-14"


def test_cboe_disable_flag_rolls_back_to_fred_only(monkeypatch):
    monkeypatch.setenv(vm.CBOE_DAILY_ENV_FLAG, "0")
    m = vm.VIXMonitor()
    monkeypatch.setattr(m, "_fetch_vix_cboe",
                        lambda: (_ for _ in ()).throw(AssertionError("回滚后不得打 CBOE")))
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: 16.0)
    assert m._get_daily_truth_anchor() == 16.0
    assert m._last_daily_truth_source == "fred"


def test_dual_daily_failure_has_one_shared_cooldown(monkeypatch):
    monkeypatch.setenv(vm.CBOE_DAILY_ENV_FLAG, "1")
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    calls = []
    monkeypatch.setattr(m, "_fetch_vix_cboe", lambda: (calls.append("cboe"), None)[1])
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: (calls.append("fred"), None)[1])

    assert m._get_daily_truth_anchor() is None
    clock[0] += 300
    assert m._get_daily_truth_anchor() is None
    assert calls == ["cboe", "fred"]           # 主链/估计不会再各打一轮
    clock[0] += vm.DAILY_TRUTH_RETRY_S
    assert m._get_daily_truth_anchor() is None
    assert calls == ["cboe", "fred", "cboe", "fred"]


def test_full_stack_interval_survives_intermittent_success(monkeypatch, caplog):
    m = vm.VIXMonitor()
    clock = [10_000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    responses = iter([RuntimeError("down-1"), "ok", RuntimeError("down-2"), RuntimeError("down-3")])

    class _Resp:
        text = "DATE,VIXCLS\n2026-12-10,16.0\n"

        def raise_for_status(self):
            return None

    def _get(*a, **k):
        outcome = next(responses)
        if isinstance(outcome, Exception):
            raise outcome
        return _Resp()

    monkeypatch.setattr(vm.requests, "get", _get)
    with caplog.at_level(logging.INFO, logger="ftseek_us.risk.vix_monitor"):
        assert m._fetch_vix_fred() is None       # 全栈 1
        assert m._fetch_vix_fred() == 16.0      # 成功只清零 streak
        assert m._fetch_vix_fred() is None       # 1h 内不再全栈
        clock[0] += vm.DAILY_FETCH_STACK_INTERVAL_S + 1
        assert m._fetch_vix_fred() is None       # 时间窗后全栈 2
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(warnings) == 2 and all(r.exc_info is not None for r in warnings)
    assert len(infos) == 1 and "down-2" in infos[0].getMessage()


# ── 4. 盘前恒等观测 record-only ──────────────────────────────────

def test_premarket_constancy_summary_and_session_end(monkeypatch, caplog):
    r = _bare_router()
    phase = [MarketPhase.PRE_MARKET]
    monkeypatch.setattr(vs, "resolve_market_phase", lambda: phase[0])
    with caplog.at_level(logging.INFO, logger="app.data.market_data_router"):
        for _ in range(60):
            r._log_vix_fetch(18.71, 22.01)      # 盘前恒等昨收
    summaries = [x for x in caplog.records
                 if "盘前恒等观测" in x.getMessage() and "n=60" in x.getMessage()]
    assert len(summaries) == 1
    assert "distinct=1" in summaries[0].getMessage()
    caplog.clear()
    phase[0] = MarketPhase.TRADING
    with caplog.at_level(logging.INFO, logger="app.data.market_data_router"):
        r._log_vix_fetch(18.90, 22.24)
    ends = [x for x in caplog.records if "窗结束" in x.getMessage()]
    assert len(ends) == 1
    assert "n=60" in ends[0].getMessage() and "distinct=1" in ends[0].getMessage()
    assert r._vix_premarket_stats is None


def test_premarket_stats_do_not_change_value(monkeypatch):
    r = _bare_router()
    monkeypatch.setattr(vs, "resolve_market_phase", lambda: MarketPhase.PRE_MARKET)
    for _ in range(5):
        r._log_vix_fetch(18.71, 22.01)
    assert r._vix_last_logged == 18.71          # 观测只计数, 不改取值
    assert r._vix_premarket_stats["n"] == 5