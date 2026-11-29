"""DEB-20261129 §41 · D2/D3 共享取数惊群 single-flight 契约测试.

被测对象在 skill 仓 (`/root/.hermes/skills/deep-stock-analysis/scripts/`), 不在本仓
→ 全文件以「skill 不可用即 skip」保护.

病灶 (§40 审计, 代码级＋真实数据双证):
  D2 market_context: _MC_LOCK 只护缓存读写不护取数 ⇒ 8 worker 同轮首批集体 miss 各自
    取数 (每次 5 OpenD 子进程). 真实 11-25 35 标的 saved MC 11 变体 / 11-27 32 标的 9
    变体 vs ~2 合法 TTL 窗 ⇒ ~35–45 冗余子进程/轮, 且违背「所有标的同一 MC」注释合同.
  D3 industry_peers: _IP_CACHE 同款, 同行业标的并发各自取 peers API + ≤8×(快照+6日K).

修复 (§41, 用户裁「需要修复，避免重复浪费」):
  DA_MC_SINGLE_FLIGHT=1 ⇒ 持 _MC_LOCK 取数 (全局单键 single-flight);
  DA_IP_SINGLE_FLIGHT=1 ⇒ per-industry key 锁 single-flight (不同行业并行不串行).
  默认 OFF 逐字节旧路径 (惊群保留); 失败不缓存/重试/TTL/成功入缓存纪律两态一致.

本测试只验「去重 + 合同恢复 + 失败重试保留 + OFF 回滚 + 同事实版本字节不变」, 不证收益.
全部 transport/取数体被打桩, 零网络/零 DB/零 LLM/零 OpenD.
"""
import importlib.machinery
import importlib.util
import json
import sys
import threading
import time
import types
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

_SKILL = "/root/.hermes/skills/deep-stock-analysis/scripts"
if _SKILL not in sys.path:
    sys.path.insert(0, _SKILL)
try:
    import data_collector as dc
except Exception as _e:  # pragma: no cover - 环境无 skill 时整体跳过
    dc = None
    _IMPORT_ERR = str(_e)

pytestmark = pytest.mark.skipif(dc is None, reason="deep-stock-analysis skill 不可用")


def _j(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)


def _fresh_config(tmp_path, monkeypatch, name, env=None):
    """与生产 .env.us 解耦的 config 副本 (§39 隔离模式): 验真实默认/显式 env."""
    for k in ("DA_MC_SINGLE_FLIGHT", "DA_IP_SINGLE_FLIGHT"):
        monkeypatch.delenv(k, raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("")
    src = (Path(_SKILL) / "config.py").read_text()
    src = src.replace('FTSEEK_ENV = "/opt/ftseek/FTSeek-US/.env.us"',
                      f'FTSEEK_ENV = "{empty_env}"')
    cfg = tmp_path / f"config_{name}.py"
    cfg.write_text(src)
    loader = importlib.machinery.SourceFileLoader(f"config_{name}", str(cfg))
    spec = importlib.util.spec_from_loader(f"config_{name}", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# ── 1. 开关形态 ─────────────────────────────────────────────────────

def test_flags_are_bool():
    C = dc.config  # 不依赖可能被其他测试替换的顶层 config 名称。
    assert isinstance(getattr(C, "DA_MC_SINGLE_FLIGHT", None), bool)
    assert isinstance(getattr(C, "DA_IP_SINGLE_FLIGHT", None), bool)


def test_flags_default_off_fresh_import(tmp_path, monkeypatch):
    mod = _fresh_config(tmp_path, monkeypatch, "s41_off")
    assert mod.DA_MC_SINGLE_FLIGHT is False
    assert mod.DA_IP_SINGLE_FLIGHT is False


def test_flags_on_via_env(tmp_path, monkeypatch):
    mod = _fresh_config(tmp_path, monkeypatch, "s41_on",
                        {"DA_MC_SINGLE_FLIGHT": "1", "DA_IP_SINGLE_FLIGHT": "1"})
    assert mod.DA_MC_SINGLE_FLIGHT is True
    assert mod.DA_IP_SINGLE_FLIGHT is True


# ── 2. market_context (D2) ──────────────────────────────────────────

class _MCStub:
    """替代 _market_context_fetch 的可控取数体: 计数/可变事实版本/失败模式/慢取数."""

    def __init__(self, mode="ok", variable=True, delay=0.0, barrier=None):
        self.n = 0
        self.mode = mode
        self.variable = variable
        self.delay = delay
        self.barrier = barrier
        self.lock = threading.Lock()
        self.inflight = 0
        self.max_inflight = 0

    def __call__(self):
        with self.lock:
            self.n += 1
            seq = self.n
            self.inflight += 1
            self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            if self.barrier is not None:
                self.barrier.wait(timeout=10)
            if self.delay:
                time.sleep(self.delay)
            tag = seq if self.variable else 0
            spy = {"current": 100.0 + tag, "trend": "UP", "seq": tag}
            qqq = {"current": 200.0 + tag, "trend": "UP", "seq": tag}
            if self.mode == "fail":
                spy = {"_error": "no kline for US.SPY"}
                qqq = {"_error": "no kline for US.QQQ"}
            elif self.mode == "partial":
                qqq = {"_error": "no kline for US.QQQ"}
            return {"_source": "market_context_v041", "spy": spy, "qqq": qqq,
                    "vix": {"current": 15.0}, "market_trend": {"daily": {"trend": "UP"}}}
        finally:
            with self.lock:
                self.inflight -= 1


@pytest.fixture
def mc(monkeypatch):
    dc._MC_CACHE.update(ts=0.0, val=None)
    if hasattr(dc, "_MC_IN_FLIGHT"):
        dc._MC_IN_FLIGHT = None
    yield monkeypatch
    dc._MC_CACHE.update(ts=0.0, val=None)
    if hasattr(dc, "_MC_IN_FLIGHT"):
        dc._MC_IN_FLIGHT = None


def _run_mc(n=8):
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(lambda _: dc.collect_market_context(), range(n)))


def test_mc_off_herd_preserved(mc):
    """OFF (默认/回滚态): 8 并发集体 miss → 8 次取数, 各自事实版本 (旧行为逐字节保留)."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", False)
    stub = _MCStub(barrier=threading.Barrier(8))
    mc.setattr(dc, "_market_context_fetch", stub)
    out = _run_mc(8)
    assert stub.n == 8
    assert len({_j(r) for r in out}) == 8  # 惊群 ⇒ 不同标的看到不同事实版本 (合同违背)


def test_mc_on_single_flight_contract_restored(mc):
    """ON: 8 并发 → 1 次取数, 8 份结果逐字节相同 ⇒ 恢复「所有标的同一 MC」合同."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub(delay=0.05)
    mc.setattr(dc, "_market_context_fetch", stub)
    out = _run_mc(8)
    assert stub.n == 1
    assert len({_j(r) for r in out}) == 1


def test_mc_on_ttl_expiry_single_refresh(mc):
    """ON: TTL 过期后 8 并发 → 恰 1 次刷新 (非 8 次), 全体共享新值."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub(delay=0.05)
    mc.setattr(dc, "_market_context_fetch", stub)
    dc.collect_market_context()
    assert stub.n == 1
    dc._MC_CACHE["ts"] = time.time() - dc._MC_CACHE_TTL - 1  # 模拟过期
    out = _run_mc(8)
    assert stub.n == 2
    assert len({_j(r) for r in out}) == 1
    assert out[0]["spy"]["seq"] == 2


def test_mc_on_total_failure_not_cached_retry(mc):
    """ON: 核心全失败不缓存 ⇒ 下一调用重试 (重试语义保留, 同旧纪律)."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub(mode="fail")
    mc.setattr(dc, "_market_context_fetch", stub)
    r1 = dc.collect_market_context()
    assert "_error" in r1["spy"] and "_error" in r1["qqq"]
    assert dc._MC_CACHE["val"] is None
    dc.collect_market_context()
    assert stub.n == 2


def test_mc_on_concurrent_failure_shared_then_later_call_retries(mc):
    """同一批等待者共享失败；失败不入缓存，稍后的独立调用仍重试."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub(mode="fail", delay=0.05)
    mc.setattr(dc, "_market_context_fetch", stub)
    out = _run_mc(8)
    assert stub.n == 1
    assert all("_error" in r["spy"] and "_error" in r["qqq"] for r in out)
    assert dc._MC_CACHE["val"] is None
    dc.collect_market_context()
    assert stub.n == 2


def test_mc_on_partial_success_cached(mc):
    """ON: SPY 成功 QQQ 失败 ⇒ 仍入缓存 (核心至少一个成功纪律两态一致)."""
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub(mode="partial")
    mc.setattr(dc, "_market_context_fetch", stub)
    dc.collect_market_context()
    assert dc._MC_CACHE["val"] is not None
    dc.collect_market_context()
    assert stub.n == 1


def test_mc_off_on_byte_identical_same_fact(mc):
    """同一事实版本 (确定性取数体) 下 OFF vs ON 全 payload 逐字节一致 ⇒ 去重输入中性."""
    stub = _MCStub(variable=False)
    mc.setattr(dc, "_market_context_fetch", stub)
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", False)
    off = dc.collect_market_context()
    dc._MC_CACHE.update(ts=0.0, val=None)
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    on = dc.collect_market_context()
    assert _j(off) == _j(on)


def test_mc_on_hit_returns_copy(mc):
    """ON: 命中返回浅拷贝, 顶层污染不回流缓存 (同 _MC_CACHE 既有「浅拷贝+下游只读」纪律).

    注: 嵌套 dict 按原设计共享 (dict(result) 浅拷贝), 下游只读 ⇒ 本例只验顶层隔离,
    不主张嵌套深拷贝 (那会超出本批范围并改变既有语义).
    """
    mc.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    stub = _MCStub()
    mc.setattr(dc, "_market_context_fetch", stub)
    r1 = dc.collect_market_context()
    r1["polluted"] = True
    r2 = dc.collect_market_context()
    assert "polluted" not in r2
    assert stub.n == 1


# ── 3. industry_peers (D3) ──────────────────────────────────────────

_IND = {"A1": "Semiconductors", "A2": "Semiconductors", "A3": "Semiconductors",
        "A4": "Semiconductors", "A5": "Semiconductors", "A6": "Semiconductors",
        "B1": "Retail", "B2": "Retail", "B3": "Retail"}


class _IPStub:
    def __init__(self, mode="ok", variable=True, delay=0.0, barrier=None):
        self.n = 0
        self.per_ind = {}
        self.mode = mode
        self.variable = variable
        self.delay = delay
        self.barrier = barrier
        self.lock = threading.Lock()
        self.inflight = 0
        self.max_inflight = 0

    def __call__(self, bare, industry):
        with self.lock:
            self.n += 1
            self.per_ind[industry] = self.per_ind.get(industry, 0) + 1
            seq = self.n
            self.inflight += 1
            self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            if self.barrier is not None:
                self.barrier.wait(timeout=10)
            if self.delay:
                time.sleep(self.delay)
            if self.mode == "fail":
                return {"_error": "peers API failed", "_detail": "stub 429"}
            tag = seq if self.variable else 0
            # 走真实 _ip_done 收尾 (排序/均值/成功入缓存纪律), 只打桩 peers 取数本身.
            return dc._ip_done(industry, [
                {"symbol": "P1", "price": 10.0, "chg_pct": 0.5, "chg_5d_pct": 1.0 + tag},
                {"symbol": "P2", "price": 20.0, "chg_pct": -0.2, "chg_5d_pct": 0.5 + tag},
            ])
        finally:
            with self.lock:
                self.inflight -= 1


@pytest.fixture
def ip(monkeypatch):
    dc._IP_CACHE.clear()
    if hasattr(dc, "_IP_KEY_LOCKS"):
        dc._IP_KEY_LOCKS.clear()
    if hasattr(dc, "_IP_IN_FLIGHT"):
        dc._IP_IN_FLIGHT.clear()
    monkeypatch.setattr(dc, "collect_company_profile",
                        lambda sym: {"industry": _IND[sym.split(".")[-1]],
                                     "_source": "finnhub/profile2"})
    yield monkeypatch
    dc._IP_CACHE.clear()
    if hasattr(dc, "_IP_KEY_LOCKS"):
        dc._IP_KEY_LOCKS.clear()
    if hasattr(dc, "_IP_IN_FLIGHT"):
        dc._IP_IN_FLIGHT.clear()


def _run_ip(syms):
    with ThreadPoolExecutor(max_workers=len(syms)) as ex:
        return list(ex.map(lambda s: dc.collect_industry_peers(f"US.{s}"), syms))


def test_ip_off_herd_preserved(ip):
    """OFF: 同行业 6 并发集体 miss → 6 次取数 (旧行为保留)."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", False)
    stub = _IPStub(barrier=threading.Barrier(6))
    ip.setattr(dc, "_industry_peers_fetch", stub)
    out = _run_ip(["A1", "A2", "A3", "A4", "A5", "A6"])
    assert stub.n == 6
    assert len({_j(r) for r in out}) == 6


def test_ip_on_same_industry_single_flight(ip):
    """ON: 同行业 6 并发 → 1 次取数, 6 份结果逐字节相同."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    stub = _IPStub(delay=0.05)
    ip.setattr(dc, "_industry_peers_fetch", stub)
    out = _run_ip(["A1", "A2", "A3", "A4", "A5", "A6"])
    assert stub.n == 1
    assert stub.per_ind == {"Semiconductors": 1}
    assert len({_j(r) for r in out}) == 1


def test_ip_on_different_industries_parallel(ip):
    """ON: 不同行业各 1 次取数且并行在飞 (max_inflight≥2) ⇒ 未被全局串行化."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    stub = _IPStub(delay=0.1)
    ip.setattr(dc, "_industry_peers_fetch", stub)
    out = _run_ip(["A1", "A2", "A3", "B1", "B2", "B3"])
    assert stub.per_ind == {"Semiconductors": 1, "Retail": 1}
    assert stub.max_inflight >= 2
    a = {_j(r) for r in out[:3]}
    b = {_j(r) for r in out[3:]}
    assert len(a) == 1 and len(b) == 1 and a != b


def test_ip_on_failure_not_cached_retry(ip):
    """ON: peers API 失败不缓存 ⇒ 下一调用重试."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    stub = _IPStub(mode="fail")
    ip.setattr(dc, "_industry_peers_fetch", stub)
    r1 = dc.collect_industry_peers("US.A1")
    assert "_error" in r1
    assert "semiconductors" not in dc._IP_CACHE
    dc.collect_industry_peers("US.A2")
    assert stub.n == 2


def test_ip_on_concurrent_failure_shared_then_later_call_retries(ip):
    """同行业同批等待者共享失败；独立后续调用仍重试，不缓存故障."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    stub = _IPStub(mode="fail", delay=0.05)
    ip.setattr(dc, "_industry_peers_fetch", stub)
    out = _run_ip(["A1", "A2", "A3", "A4", "A5", "A6"])
    assert stub.n == 1
    assert all("_error" in r for r in out)
    assert "semiconductors" not in dc._IP_CACHE
    dc.collect_industry_peers("US.A1")
    assert stub.n == 2


def test_ip_on_hit_returns_copy(ip):
    """ON: 命中返回浅拷贝, 顶层污染不回流缓存 (嵌套共享同 MC, 下游只读)."""
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    stub = _IPStub()
    ip.setattr(dc, "_industry_peers_fetch", stub)
    r1 = dc.collect_industry_peers("US.A1")
    r1["polluted"] = True
    r2 = dc.collect_industry_peers("US.A2")
    assert "polluted" not in r2
    assert stub.n == 1


def test_ip_off_on_byte_identical_same_fact(ip):
    stub = _IPStub(variable=False)
    ip.setattr(dc, "_industry_peers_fetch", stub)
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", False)
    off = dc.collect_industry_peers("US.A1")
    dc._IP_CACHE.clear()
    ip.setattr(dc.config, "DA_IP_SINGLE_FLIGHT", True)
    on = dc.collect_industry_peers("US.A1")
    assert _j(off) == _j(on)


# ── 4. 真实取数体完整性 (transport 打桩, 不 stub 取数体本身) ─────────

def test_real_mc_fetch_body_off_on_identical(monkeypatch):
    """拆出 _market_context_fetch 后真实取数体仍完整: OFF vs ON 全 payload 逐字节一致.

    只打桩 transport (futu kline / OpenD 快照), 走真实 _get_index_kline/_get_vix/
    classify_market_trend 路径 ⇒ 证明 §41 的代码搬移未改取数语义.
    """
    dc._MC_CACHE.update(ts=0.0, val=None)

    def fake_futu(script_name, *args, **kw):
        sym = args[0] if args else ""
        if script_name == "get_kline.py":
            base = 100.0 + (zlib.crc32(sym.encode()) % 50)
            return {"data": [{"close": base + i, "time": "2026-11-25"} for i in range(60)]}
        return {}

    def fake_opend(cmd, timeout):
        sym = cmd[3] if len(cmd) > 3 and cmd[1] == "-c" else "?"
        o = (zlib.crc32(sym.encode()) % 100) / 10.0
        snap = {"last_price": 100.0 + o, "prev_close": 99.0, "pre_price": 100.5 + o,
                "pre_change_rate": round((100.5 + o - 99.0) / 99.0 * 100, 3),
                "update_time": "2026-11-25 08:00:00", "session": "PRE"}
        return types.SimpleNamespace(stdout=json.dumps(snap) + "\n")

    monkeypatch.setattr(dc, "_run_futu_script", fake_futu)
    monkeypatch.setattr(dc, "_opend_subprocess_run", fake_opend)
    monkeypatch.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", False)
    off = dc.collect_market_context()
    assert "spy" in off and "qqq" in off and "vix" in off and "market_trend" in off
    assert "_error" not in off["spy"] and "_error" not in off["qqq"]
    dc._MC_CACHE.update(ts=0.0, val=None)
    monkeypatch.setattr(dc.config, "DA_MC_SINGLE_FLIGHT", True)
    on = dc.collect_market_context()
    assert _j(off) == _j(on)
    dc._MC_CACHE.update(ts=0.0, val=None)
