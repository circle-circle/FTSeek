"""VIX 取数日志降噪 + FRED 锚 1h 槽位的契约 (2026-12-11)。

背景 (DEB-20261211-vix-fetch-frequency-and-log-dedup):
  实测 VIX 相关行占全天日志 ~18% (2183/12046), 其中 prewarm 60s 一腿在盘前
  反复打同一个昨收死值 (单日 363 行同值); _live_estimate 每 5min 直打日频
  FRED (本机不可达 ⇒ 每轮 2×10s 超时+全栈)。

守四件:
  1. 值未变的重复成功取数 → DEBUG; 值变化 → INFO (router 与 vix_source 两腿);
  2. 首次失败 WARNING 带栈；连续失败 INFO+streak 保持可见且不重复全栈（W6 同轴）;
  3. FRED T-1 锚 1h 槽位: TTL 内不重取, 失败冷却 1h, 不拿陈旧/兜底值冒充;
  4. 盘前恒等观测 record-only: 只计数打汇总, 不改取数频率/取值。

回滚: 删本文件 + 还原四处日志行与 _get_fred_anchor (见 DEB §回滚)。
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
def _reset_opend_log_state(monkeypatch):
    monkeypatch.setattr(vs, "_last_logged_opend_vix", None)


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
    assert m._fred_fail_streak == 0


# ── 3. FRED 锚 1h 槽位 ───────────────────────────────────────────

def test_anchor_cached_within_ttl(monkeypatch):
    m = vm.VIXMonitor()
    calls = []

    def _fetch():
        calls.append(1)
        m._last_as_of = "2026-12-10"
        return 16.0

    monkeypatch.setattr(m, "_fetch_vix_fred", _fetch)
    assert m._get_fred_anchor() == 16.0
    m._last_as_of = None                        # 模拟 get_vix 主链重置
    assert m._get_fred_anchor() == 16.0         # TTL 内命中槽位
    assert m._last_as_of == "2026-12-10"        # as_of 随锚传播, 不冒充
    assert len(calls) == 1


def test_anchor_refetches_after_ttl(monkeypatch):
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    calls = []
    monkeypatch.setattr(m, "_fetch_vix_fred",
                        lambda: (calls.append(1), 16.0)[1])
    m._get_fred_anchor()
    clock[0] += vm.FRED_ANCHOR_TTL_S + 1
    m._get_fred_anchor()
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
    assert m._get_fred_anchor() is None         # 失败如实 None
    clock[0] += 300                             # 5min 后 (原频率) 不再打
    assert m._get_fred_anchor() is None
    assert len(calls) == 1
    clock[0] += vm.FRED_ANCHOR_RETRY_S          # 冷却期满才重试
    assert m._get_fred_anchor() is None
    assert len(calls) == 2


def test_anchor_never_returns_expired_stale_value(monkeypatch):
    m = vm.VIXMonitor()
    clock = [1000.0]
    monkeypatch.setattr(vm.time, "time", lambda: clock[0])
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: 16.0)
    m._get_fred_anchor()
    clock[0] += vm.FRED_ANCHOR_TTL_S + 1
    monkeypatch.setattr(m, "_fetch_vix_fred", lambda: None)
    assert m._get_fred_anchor() is None         # 过期锚不得冒充新值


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