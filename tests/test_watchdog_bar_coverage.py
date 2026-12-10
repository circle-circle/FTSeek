"""data_freshness_watchdog D5 逐票覆盖契约 (2026-12-09, DEB-20261209 P0 批).

病灶: 目录 mtime 判 replay_bars_daily OK —— 12-09 额度 300/300 致 30 成功/374 失败,
30 只成功掩盖 374 只陈旧 (监控盲区)。D5 钉住:
  ① 期望会话按交易日历相位 (周末/假日/半日市/盘中不误报), 复用 holiday_calendar SSOT;
  ② required cohort = 活池 POSITION, 双日K存储 (replay + provider cache) 均新鲜才 OK;
  ③ 冷票陈旧 / 分钟K缺口只报告不告警 (额度约束已知态, 逐票告 = 风暴);
  ④ 当日配额拦截 → DEGRADED; 陈旧 refresh state (日期≠期望会话) 不得误标今日;
  ⑤ 活池缺失/损坏 → DEGRADED + detector_error (fail-loud, 不静默 OK);
  ⑥ 推送走 app/push hub、状态变化才推、独立去重; 首次 OK 无料不推; 恢复推一次;
  ⑦ D5 不进 D1-D4 基线棘轮 (collect_liveness 不含 D5 键)。

零网络 / 零生产写: 全部路径指 tmp; push hub 整体 mock。
"""
import importlib.util
import json
import sys
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

REPO = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "data_freshness_watchdog_d5", REPO / "scripts" / "data_freshness_watchdog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _et(y, m, d, hh=17, mm=25):
    return datetime(y, m, d, hh, mm, tzinfo=ET)


# ── ① 期望会话: 日历相位 ──────────────────────────────────────────────

@pytest.mark.parametrize("now,expected", [
    (_et(2026, 12, 8, 17, 25), "2026-12-08"),   # 交易日盘后 (EST 17:25 > 17:20)
    (_et(2026, 12, 8, 10, 0), "2026-12-07"),    # 盘中 → 上一交易日
    (_et(2026, 12, 12, 17, 25), "2026-12-11"),  # 周六 → 周五
    (_et(2026, 12, 13, 17, 25), "2026-12-11"),  # 周日 → 周五
    (_et(2026, 12, 25, 17, 25), "2026-12-24"),  # 圣诞假日 → 平安夜 (半日市)
    (_et(2026, 12, 24, 17, 25), "2026-12-24"),  # 半日市当日盘后仍期望当日
    (_et(2026, 12, 24, 13, 30), "2026-12-23"),  # 半日市 13:30: cron 16:05 未发车 → 上一会话
    (_et(2026, 11, 30, 10, 0), "2026-11-27"),   # 周一盘前跨周末 → 上周五半日市
])
def test_expected_session_calendar_phase(now, expected):
    wf = _load_module()
    assert wf._expected_daily_session(now) == expected


# ── 采集夹具 ──────────────────────────────────────────────────────────

@pytest.fixture
def env(tmp_path, monkeypatch):
    wf = _load_module()
    daily = tmp_path / "replay_bars_daily"
    daily.mkdir()
    minute = tmp_path / "replay_bars_1m"
    minute.mkdir()
    cache = tmp_path / "cache" / "daily_kline_v1.json"
    cache.parent.mkdir()
    pool = tmp_path / "daily_active_pool.json"
    rstate = tmp_path / "refresh_daily_bars_state.json"
    latest = tmp_path / "watchdog_bar_coverage_latest.json"
    pushstate = tmp_path / "watchdog_bar_coverage_push.json"
    for name, val in [("BAR_DAILY_DIR", daily), ("BAR_MINUTE_DIR", minute),
                      ("BAR_PROVIDER_CACHE", cache), ("BAR_ACTIVE_POOL", pool),
                      ("BAR_REFRESH_STATE", rstate), ("BAR_COVERAGE_LATEST", latest),
                      ("BAR_COVERAGE_PUSH_STATE", pushstate)]:
        monkeypatch.setattr(wf, name, val)

    def mk_daily(sym, last):
        (daily / f"{sym.replace('.', '_')}.json").write_text(
            json.dumps([[last, 1.0, 2.0, 0.5, 1.0]]), encoding="utf-8")

    def mk_minute(sym, last):
        (minute / f"{sym.replace('.', '_')}.json").write_text(
            json.dumps([[f"{last} 16:00:00", 1.0, 2.0, 0.5, 1.0, 100]]),
            encoding="utf-8")

    def set_cache(mapping):
        cache.write_text(json.dumps({"version": 1, "symbols": {
            s: {"bars": [{"time": f"{d} 00:00:00"}], "fetched_at": 1796765485.0}
            for s, d in mapping.items()}}), encoding="utf-8")

    def set_pool(positions, ts="2026-12-09T02:32:22+00:00"):
        pool.write_text(json.dumps({"timestamp": ts,
                                    "entries": [{"code": s, "source": "POSITION"}
                                                for s in positions]}), encoding="utf-8")

    def set_rstate(date, quota_syms, raw="历史K线额度不足…已用正股额度300/300…"):
        rstate.write_text(json.dumps(
            {"date": date, "done": True, "quota_blocked_syms": quota_syms,
             "quota_error_raw": raw, "degraded": bool(quota_syms)}), encoding="utf-8")

    return types.SimpleNamespace(
        wf=wf, daily=daily, minute=minute, cache=cache, pool=pool, rstate=rstate,
        latest=latest, pushstate=pushstate, now=_et(2026, 12, 8, 17, 25),
        mk_daily=mk_daily, mk_minute=mk_minute, set_cache=set_cache,
        set_pool=set_pool, set_rstate=set_rstate)


def _healthy(env):
    env.mk_daily("US.AMZN", "2026-12-08")
    env.set_cache({"US.AMZN": "2026-12-08"})
    env.set_pool(["US.AMZN"])


# ── ② required cohort 双存储 ──────────────────────────────────────────

def test_required_fresh_both_stores_ok(env):
    _healthy(env)
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "OK"
    assert cov["required_stale"] == []
    assert cov["expected_session"] == "2026-12-08"
    assert cov["universe_daily"]["fresh"] == 1
    assert cov["required_detail"][0]["replay_ok"] and cov["required_detail"][0]["cache_ok"]


def test_required_replay_stale_degraded(env):
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")  # 陈旧
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert "US.AMZN:replay_daily" in cov["required_stale"]
    assert "US.AMZN:provider_cache" not in cov["required_stale"]


def test_required_cache_missing_degraded(env):
    _healthy(env)
    env.set_cache({})  # provider cache 无此票
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert "US.AMZN:provider_cache" in cov["required_stale"]


def test_weekend_expects_friday_no_false_alarm(env):
    _healthy(env)  # 数据停在周五 12-04? 用真实周五 12-11
    env.mk_daily("US.AMZN", "2026-12-11")
    env.set_cache({"US.AMZN": "2026-12-11"})
    # 池时间戳也按周六相位给新鲜值, 否则会被活池陈旧检测单独标 DEGRADED。
    env.set_pool(["US.AMZN"], ts="2026-12-12T22:25:00+00:00")
    cov = env.wf.collect_bar_coverage(now=_et(2026, 12, 12, 17, 25))  # 周六
    assert cov["expected_session"] == "2026-12-11"
    assert cov["status"] == "OK", "周末不得要求周六 bar (假日误报注记覆辙)"
    assert cov["active_pool_timestamp_error"] is None


# ── ③ 冷票 / 分钟K 只报告 ─────────────────────────────────────────────

def test_cold_symbol_stale_report_only(env):
    _healthy(env)
    env.mk_daily("US.COLD", "2026-11-20")  # 冷票陈旧
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "OK", "冷票陈旧是额度约束已知态, 不得逐票告警"
    assert cov["universe_daily"]["fresh"] == 1
    assert cov["universe_daily"]["total"] == 2


def test_minute_gap_report_only(env):
    _healthy(env)  # required 无 1m 文件
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "OK", "分钟K缺口本批只报告 (裁定边界)"
    assert cov["required_detail"][0]["minute_1m"] is None
    assert cov["minute_coverage"]["total"] == 0


# ── ④ 配额拦截日 ──────────────────────────────────────────────────────

def test_quota_today_degraded_even_required_fresh(env):
    _healthy(env)
    env.set_rstate("2026-12-08", ["US.COLD1", "US.COLD2"])
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert cov["quota"]["today"] is True and cov["quota"]["blocked_count"] == 2
    assert "300/300" in cov["quota"]["error_raw"]


def test_stale_refresh_state_not_counted_today(env):
    _healthy(env)
    env.set_rstate("2026-12-07", ["US.COLD1"])  # 昨日 state
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["quota"]["today"] is False
    assert cov["status"] == "OK", "陈旧 state 不得误标今日 DEGRADED"


# ── ⑤ 检测器异常 fail-loud ────────────────────────────────────────────

def test_pool_corrupt_degraded_not_silent_ok(env):
    _healthy(env)
    env.pool.write_text("{ 不是 JSON", encoding="utf-8")
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert cov["required_cohort"] is None
    assert any("active_pool_unreadable" in e for e in cov["detector_errors"])


def test_pool_missing_degraded(env):
    _healthy(env)
    env.pool.unlink()
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert cov["detector_errors"]


def test_daily_dir_empty_degraded(env):
    _healthy(env)
    (env.daily / "US_AMZN.json").unlink()
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert "replay_daily_dir_empty_or_missing" in cov["detector_errors"]


# ── ⑥ 推送: hub + 状态变化才推 + 独立去重 ─────────────────────────────

@pytest.fixture
def push_spy(monkeypatch):
    sent = []
    fake_hub = types.ModuleType("app.push.hub")

    def push_text_safe(text, level=None, category=None, title=None, sync=False):
        sent.append({"text": text, "level": level, "title": title, "sync": sync})
        return True

    fake_hub.push_text_safe = push_text_safe
    fake_msg = types.ModuleType("app.push.message")
    fake_msg.Level = types.SimpleNamespace(HIGH="high", NORMAL="normal")
    fake_msg.Category = types.SimpleNamespace(SYSTEM="system")
    monkeypatch.setitem(sys.modules, "app.push.hub", fake_hub)
    monkeypatch.setitem(sys.modules, "app.push.message", fake_msg)
    return sent


def test_signature_ignores_coverage_drift(env):
    _healthy(env)
    cov1 = env.wf.collect_bar_coverage(now=env.now)
    env.mk_daily("US.COLD", "2026-11-20")  # 覆盖率数字漂移
    cov2 = env.wf.collect_bar_coverage(now=env.now)
    assert env.wf._bar_coverage_signature(cov1) == env.wf._bar_coverage_signature(cov2)
    env.mk_daily("US.AMZN", "2026-12-04")  # required 状态变化
    cov3 = env.wf.collect_bar_coverage(now=env.now)
    assert env.wf._bar_coverage_signature(cov1) != env.wf._bar_coverage_signature(cov3)


def test_push_degraded_once_then_silent_then_recovery(env, push_spy):
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")
    cov = env.wf.collect_bar_coverage(now=env.now)
    env.wf._maybe_push_bar_coverage(cov, push=True, dry=False)
    assert len(push_spy) == 1 and push_spy[0]["sync"] is True
    assert "DEGRADED" in push_spy[0]["text"]
    # 同状态再跑 → 静默
    env.wf._maybe_push_bar_coverage(cov, push=True, dry=False)
    assert len(push_spy) == 1
    # 恢复 OK → 推一次
    env.mk_daily("US.AMZN", "2026-12-08")
    cov_ok = env.wf.collect_bar_coverage(now=env.now)
    env.wf._maybe_push_bar_coverage(cov_ok, push=True, dry=False)
    assert len(push_spy) == 2 and "恢复 OK" in push_spy[1]["text"]
    # 恢复后同状态 → 静默
    env.wf._maybe_push_bar_coverage(cov_ok, push=True, dry=False)
    assert len(push_spy) == 2


def test_first_ever_ok_silent_but_baseline_written(env, push_spy):
    _healthy(env)
    cov = env.wf.collect_bar_coverage(now=env.now)
    env.wf._maybe_push_bar_coverage(cov, push=True, dry=False)
    assert push_spy == [], "首次运行且 OK = 无料不推"
    assert env.pushstate.exists(), "须建立去重基线供后续状态变化判定"


def test_push_failure_does_not_write_dedup_state(env, monkeypatch):
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")
    fake_hub = types.ModuleType("app.push.hub")
    fake_hub.push_text_safe = lambda *a, **k: False
    fake_msg = types.ModuleType("app.push.message")
    fake_msg.Level = types.SimpleNamespace(HIGH="high", NORMAL="normal")
    fake_msg.Category = types.SimpleNamespace(SYSTEM="system")
    monkeypatch.setitem(sys.modules, "app.push.hub", fake_hub)
    monkeypatch.setitem(sys.modules, "app.push.message", fake_msg)
    cov = env.wf.collect_bar_coverage(now=env.now)
    env.wf._maybe_push_bar_coverage(cov, push=True, dry=False)
    assert not env.pushstate.exists(), "推送失败不得写去重状态 (下轮须重试)"


def test_dry_or_no_push_never_pushes(env, push_spy):
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")
    cov = env.wf.collect_bar_coverage(now=env.now)
    env.wf._maybe_push_bar_coverage(cov, push=True, dry=True)
    env.wf._maybe_push_bar_coverage(cov, push=False, dry=False)
    assert push_spy == []


# ── ⑦ 登记与棘轮隔离 ──────────────────────────────────────────────────

def test_watchlist_registers_provider_cache_and_minute():
    wf = _load_module()
    rels = {item[0] for item in wf.WATCHLIST}
    assert "data/cache/daily_kline_v1.json" in rels
    assert "data/replay_bars_1m" in rels


def test_d5_not_in_liveness_ratchet(env, monkeypatch):
    """D5 findings 不得并入 collect_liveness (防 --update-liveness-baseline 静默真故障)。"""
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")
    for name in ["_check_table_liveness", "_check_hermes_jobs",
                 "_check_hermes_failures", "_check_orphan_processes"]:
        monkeypatch.setattr(env.wf, name, lambda baseline: ([], [], 0))
    live = env.wf.collect_liveness()
    assert "bar_coverage" not in live and "required_stale" not in live
    assert live["alarms"] == []


def test_manual_core_symbol_is_required_not_cold(env):
    """复核修正：SPY/QQQ等MANUAL核心票不得因只读POSITION而静默漏检。"""
    _healthy(env)
    blob = json.loads(env.pool.read_text())
    blob["entries"].append({"code": "US.SPY", "source": "MANUAL", "expires_at": None})
    env.pool.write_text(json.dumps(blob))
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert "US.SPY:replay_daily" in cov["required_stale"]
    assert "US.SPY:provider_cache" in cov["required_stale"]


def test_plan_expiry_filter_and_legacy_scan_residue(env):
    """有效PLAN/SCAN纳入；过期与无expiry的历史SCAN残留不冒充当日计划。"""
    _healthy(env)
    blob = json.loads(env.pool.read_text())
    blob["entries"].extend([
        {"code": "US.ACTIVE", "source": "SCAN", "expires_at": "2026-12-09T00:00:00+00:00"},
        {"code": "US.EXPIRED", "source": "SCAN", "expires_at": "2026-12-08T00:00:00+00:00"},
        {"code": "US.LEGACY", "source": "SCAN", "expires_at": None},
        {"code": "US.PLAN", "source": "PLAN", "expires_at": "2026-12-09T00:00:00+00:00"},
    ])
    env.pool.write_text(json.dumps(blob))
    required, err = env.wf._required_cohort(env.pool, now=env.now)
    assert err is None
    assert "US.ACTIVE" in required and "US.PLAN" in required
    assert "US.EXPIRED" not in required and "US.LEGACY" not in required


def test_pool_empty_or_wrong_entries_type_is_degraded(env):
    _healthy(env)
    for payload in ({"entries": []}, {"entries": {"US.AMZN": {}}}):
        env.pool.write_text(json.dumps(payload))
        cov = env.wf.collect_bar_coverage(now=env.now)
        assert cov["status"] == "DEGRADED"
        assert any("active_pool_empty_or_entries_not_list" in e
                   for e in cov["detector_errors"])


def test_pool_invalid_entry_is_degraded(env):
    _healthy(env)
    env.pool.write_text(json.dumps({"entries": [{"source": "POSITION", "code": 7}]}))
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert any("active_pool_entry_invalid" in e for e in cov["detector_errors"])


def test_entire_store_unparseable_is_detector_error(env):
    _healthy(env)
    (env.daily / "US_AMZN.json").write_text("not-json")
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert "replay_daily_all_unparseable" in cov["detector_errors"]


def test_latest_atomic_write_and_dry_does_not_overwrite(env):
    env.wf._write_bar_coverage({"status": "DRY"}, dry=True)
    assert not env.latest.exists()
    env.wf._write_bar_coverage({"status": "OK", "marker": 1}, dry=False)
    assert json.loads(env.latest.read_text())["marker"] == 1
    env.wf._write_bar_coverage({"status": "DRY"}, dry=True)
    assert json.loads(env.latest.read_text())["marker"] == 1


# ── ⑧ 2026-12-10: 活池 timestamp / 签名去 cohort 抖动 ─────────────────

def test_active_pool_timestamp_stale_degrades(env):
    _healthy(env)
    env.set_pool(["US.AMZN"], ts="2026-12-01T00:00:00+00:00")  # 7 天前
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert cov["active_pool_timestamp_error"].startswith("active_pool_timestamp_stale")
    assert any(e.startswith("active_pool_timestamp_stale")
               for e in cov["detector_errors"])


def test_active_pool_timestamp_missing_degrades(env):
    _healthy(env)
    env.pool.write_text(json.dumps({"entries": [
        {"code": "US.AMZN", "source": "POSITION"}]}), encoding="utf-8")
    cov = env.wf.collect_bar_coverage(now=env.now)
    assert cov["status"] == "DEGRADED"
    assert cov["active_pool_timestamp_error"] == "active_pool_timestamp_missing"


def test_signature_ignores_stale_cohort_churn(env):
    """同一 DEGRADED 状态下, required_stale 名单轮换不得改变推送签名。"""
    _healthy(env)
    env.mk_daily("US.AMZN", "2026-12-04")  # STALE → DEGRADED
    cov1 = env.wf.collect_bar_coverage(now=env.now)
    cov2 = json.loads(json.dumps(cov1))
    cov2["required_stale"] = list(cov2["required_stale"]) + ["US.SCAN1:replay_daily"]
    cov2["required_cohort"] = list(cov2.get("required_cohort") or []) + ["US.SCAN1"]
    assert cov1["status"] == cov2["status"] == "DEGRADED"
    assert env.wf._bar_coverage_signature(cov1) == env.wf._bar_coverage_signature(cov2)
