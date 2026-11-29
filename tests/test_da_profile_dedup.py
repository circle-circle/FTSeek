"""DEB-20261129 §40 三项收敛第3项 · company_profile 去重契约测试.

被测对象在 skill 仓 (`/root/.hermes/skills/deep-stock-analysis/scripts/data_collector.py`),
不在本仓 → 全文件以「skill 不可用即 skip」保护, 不让 CI 因外部依赖缺失而红.

病灶: collect_all 把 company_profile 与 industry_peers 作为两个并发任务提交, 而
collect_industry_peers 内部第一步又调 collect_company_profile(同标的) ⇒ 每标的每轮
2 次 Finnhub stock/profile2 (同一静态公司事实). market_scanner 亦对每个 scored 标的
调一次 ⇒ 扫描+深析同标的最高 3 次.

修复: 按 bare symbol memoize + per-key 锁 single-flight, 仅成功入缓存, TTL 默认 600s
(DA_PROFILE_CACHE_TTL, <=0 旁路回退旧双取). 本测试只验「去重 + 输入字节不变 + 失败重试
保留 + 回滚旁路」, 不证收益. 全部 transport 被打桩, 零网络/零 DB/零 LLM/零 OpenD.
"""
import importlib.machinery
import importlib.util
import json
import sys
import threading
import time
import types
import zlib
from collections import Counter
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


def _off(sym):
    return zlib.crc32(sym.encode()) % 100


class _Recorder:
    def __init__(self):
        self.calls = Counter()
        self.lock = threading.Lock()
        self.profile_error_once = False
        self.profile_slow = 0.0

    def rec(self, kind, key, sym):
        with self.lock:
            self.calls[(kind, key, sym)] += 1

    def profile2(self):
        return sum(v for (k, e, s), v in self.calls.items()
                   if k == "finnhub" and e == "stock/profile2")


def test_profile_ttl_zero_in_env_file_is_loaded(tmp_path, monkeypatch):
    """文件-only 回滚必须生效: config 的进程环境 > .env.us 语义不能漏掉新 TTL."""
    monkeypatch.delenv("DA_PROFILE_CACHE_TTL", raising=False)
    env_file = tmp_path / "profile.env"
    env_file.write_text("DA_PROFILE_CACHE_TTL=0\n")
    src = (Path(_SKILL) / "config.py").read_text()
    old = 'FTSEEK_ENV = "/opt/ftseek/FTSeek-US/.env.us"'
    assert old in src
    cfg = tmp_path / "config_profile_ttl.py"
    cfg.write_text(src.replace(old, f"FTSEEK_ENV = {str(env_file)!r}", 1))
    loader = importlib.machinery.SourceFileLoader("config_profile_ttl_fresh", str(cfg))
    spec = importlib.util.spec_from_loader("config_profile_ttl_fresh", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    assert mod.DA_PROFILE_CACHE_TTL == 0.0


@pytest.fixture
def rec(monkeypatch):
    r = _Recorder()

    def fake_finnhub(endpoint, params=None):
        params = params or {}
        sym = params.get("symbol", "")
        r.rec("finnhub", endpoint, sym)
        if endpoint == "stock/profile2":
            if r.profile_slow:
                time.sleep(r.profile_slow)
            if r.profile_error_once:
                r.profile_error_once = False
                return {"_error": "HTTP 429"}
            return {"name": f"Co-{sym}", "finnhubIndustry": "Semiconductors",
                    "country": "US", "exchange": "NASDAQ",
                    "marketCapitalization": 1000.0 + _off(sym), "shareOutstanding": 100.0}
        if endpoint == "stock/peers":
            return ["US.P1", "US.P2", "US.P3"]
        if endpoint == "stock/metric":
            return {"metric": {"peTTM": 10.0}}
        if endpoint == "stock/recommendation":
            return [{"period": "2026-11", "strongBuy": 1, "buy": 2, "hold": 3, "sell": 0, "strongSell": 0}]
        if endpoint in ("stock/insider-transactions", "stock/insider-sentiment"):
            return {"data": []}
        if endpoint == "calendar/earnings":
            return {"earningsCalendar": []}
        if endpoint == "company-news":
            return []
        return {}

    def fake_futu(script_name, *args, **kw):
        sym = args[0] if args else ""
        r.rec("futu", script_name, sym)
        if script_name == "get_kline.py":
            base = 100.0 + (zlib.crc32(sym.encode()) % 50)
            return {"data": [{"close": base + i, "time": "2026-11-25"} for i in range(60)]}
        return {}

    def fake_anomaly(anomaly_type, symbol, time_range=7):
        r.rec("anomaly", anomaly_type, symbol)
        return {"items": []}

    def fake_opend(cmd, timeout):
        sym = cmd[3] if len(cmd) > 3 and cmd[1] == "-c" else "?"
        r.rec("opend", "snapshot", sym)
        o = _off(sym) / 10.0
        snap = {"last_price": 100.0 + o, "prev_close": 99.0, "pre_price": 100.5 + o,
                "pre_change_rate": round((100.5 + o - 99.0) / 99.0 * 100, 3),
                "update_time": "2026-11-25 08:00:00", "session": "PRE",
                "pe_ttm_ratio": 10.0, "total_market_val": 1e9}
        return types.SimpleNamespace(stdout=json.dumps(snap) + "\n")

    def fake_curl(url, params, timeout=15):
        r.rec("curl", url.rsplit("/", 1)[-1], params.get("keyword", params.get("symbol", "")))
        return {"data": []}

    monkeypatch.setattr(dc, "_finnhub_get", fake_finnhub)
    monkeypatch.setattr(dc, "_run_futu_script", fake_futu)
    monkeypatch.setattr(dc, "_run_anomaly_script", fake_anomaly)
    monkeypatch.setattr(dc, "_opend_subprocess_run", fake_opend)
    monkeypatch.setattr(dc, "_curl_json", fake_curl)
    monkeypatch.setattr(dc, "_internal_earnings_fallback", lambda bare: None)
    # 清缓存, 防跨用例污染
    dc._MC_CACHE.update(ts=0.0, val=None)
    dc._IP_CACHE.clear()
    if hasattr(dc, "_MC_IN_FLIGHT"):
        dc._MC_IN_FLIGHT = None
    if hasattr(dc, "_IP_IN_FLIGHT"):
        dc._IP_IN_FLIGHT.clear()
    if hasattr(dc, "_PROFILE_CACHE"):
        dc._PROFILE_CACHE.clear()
    if hasattr(dc, "_PROFILE_KEY_LOCKS"):
        dc._PROFILE_KEY_LOCKS.clear()
    yield r
    # transport monkeypatch 拆除前同步清掉打桩数据，避免缓存跨测试文件泄漏。
    dc._MC_CACHE.update(ts=0.0, val=None)
    dc._IP_CACHE.clear()
    if hasattr(dc, "_MC_IN_FLIGHT"):
        dc._MC_IN_FLIGHT = None
    if hasattr(dc, "_IP_IN_FLIGHT"):
        dc._IP_IN_FLIGHT.clear()
    if hasattr(dc, "_PROFILE_CACHE"):
        dc._PROFILE_CACHE.clear()
    if hasattr(dc, "_PROFILE_KEY_LOCKS"):
        dc._PROFILE_KEY_LOCKS.clear()


def test_collect_all_fetches_profile_once(rec):
    """collect_all 内 company_profile + industry_peers 两并发任务收敛为 1 次 profile2."""
    res = dc.collect_all("US.TEST")
    assert rec.profile2() == 1, f"期望 1 次 profile2, 实得 {rec.profile2()}"
    assert res["company_profile"]["industry"] == "Semiconductors"
    assert res["industry_peers"]["industry"] == "Semiconductors"


def test_payload_identical_cache_vs_bypass(rec, monkeypatch):
    """成功路径下, 缓存态与旁路态 (TTL=0) 的 collect_all 全 payload 逐字节一致."""
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(dc, "_PROFILE_CACHE_TTL", 600.0)
    dc._PROFILE_CACHE.clear()
    cached = dc.collect_all("US.TEST")
    monkeypatch.setattr(dc, "_PROFILE_CACHE_TTL", 0.0)
    dc._PROFILE_CACHE.clear()
    bypass = dc.collect_all("US.TEST")
    assert json.dumps(cached, sort_keys=True, ensure_ascii=False, default=str) == \
        json.dumps(bypass, sort_keys=True, ensure_ascii=False, default=str)


def test_ttl_zero_bypass_restores_double_fetch(rec, monkeypatch):
    """回滚开关: TTL<=0 旁路缓存, 恢复旧双取行为 (每标的 2 次)."""
    monkeypatch.setattr(dc, "_PROFILE_CACHE_TTL", 0.0)
    dc.collect_all("US.TEST")
    assert rec.profile2() == 2


def test_failure_not_cached_retry_preserved(rec, monkeypatch):
    """首次 profile2 失败不缓存 ⇒ 第二次仍重试 (保留旧失败语义), 最终成功."""
    rec.profile_error_once = True
    first = dc.collect_company_profile("US.TEST")
    assert "_error" in first
    second = dc.collect_company_profile("US.TEST")
    assert "_error" not in second
    assert rec.profile2() == 2  # 失败未入缓存, 两次都真实取数


def test_concurrent_same_symbol_single_flight(rec):
    """同标的两并发调用经 per-key 锁收敛为 1 次取数 (single-flight)."""
    rec.profile_slow = 0.1
    results = []

    def worker():
        results.append(dc.collect_company_profile("US.TEST"))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert rec.profile2() == 1
    assert all(r.get("industry") == "Semiconductors" for r in results)


def test_cross_symbol_independent_fetches(rec):
    """不同标的各自取数, 不误共享 (按 bare symbol 键)."""
    dc.collect_company_profile("US.AAA")
    dc.collect_company_profile("US.BBB")
    assert rec.profile2() == 2


def test_cache_hit_returns_copy_not_reference(rec):
    """命中缓存返回浅拷贝, 下游改顶层键不污染缓存."""
    first = dc.collect_company_profile("US.TEST")
    first["industry"] = "MUTATED"
    second = dc.collect_company_profile("US.TEST")
    assert second["industry"] == "Semiconductors"
    assert rec.profile2() == 1


def test_scanner_then_deep_reuses_within_ttl(rec):
    """扫描阶段取过的 profile, 深析阶段 TTL 内复用 (跨阶段去重)."""
    dc.collect_company_profile("US.TEST")   # scanner
    assert rec.profile2() == 1
    dc.collect_all("US.TEST")               # deep (同进程 TTL 内)
    assert rec.profile2() == 1              # 深析零新增 profile2
