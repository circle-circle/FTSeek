"""VIX 级别告警 per-level 冷却契约 (2026-12-12 防抖批重写)。

旧契约 (2026-11 版) 钉的是"跳变即时, 同级每日一次, NORMAL 后重新武装" ——
"NORMAL 后重新武装"在源抖动下被实证为病灶: FRED 真值 26.23 (WARNING) 与
VIXY 代理 18.13 (NORMAL) 因 FRED 间歇超时交替胜出, 每次翻转都算"级别跳变"
绕过冷却 ⇒ 12-12 夜 05:04–09:19 推 8 条轰炸 (DEB-20261212-vix-alert-flap-dedup)。

新契约守五件:
  1. 同级 24h 一次, 跨重启 (状态落盘);
  2. 短暂反向级别 (NORMAL) 不重置 WARNING 冷却 —— 防抖核心;
  3. 真正的新级别 (HIGH/CRITICAL 首现) 仍立即推, per-level 互不挤占;
  4. NORMAL 不落盘 (delivered=False 不记账);
  5. v1 单级别旧格式兼容读; 状态损坏 fail-open。
"""
import json
import time

from app.core import scheduler_core as sc
from app.risk import vix_monitor as vm


def test_same_level_survives_restart_and_expires_after_one_day(tmp_path, monkeypatch):
    state = tmp_path / "vix.json"
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    now = 1_800_000_000.0
    assert sc._should_send_vix_level_alert("WARNING", now) is True
    sc._mark_vix_level_alert("WARNING", delivered=True, now_ts=now)
    assert sc._should_send_vix_level_alert("WARNING", now + 300) is False
    assert sc._should_send_vix_level_alert("WARNING", now + 86400) is True


def test_flap_does_not_rearm_warning(tmp_path, monkeypatch):
    """防抖核心: WARNING→NORMAL→WARNING 抖动, 24h 内不得重推。"""
    state = tmp_path / "vix.json"
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    now = 1_800_000_000.0
    sc._mark_vix_level_alert("WARNING", delivered=True, now_ts=now)
    sc._mark_vix_level_alert("NORMAL", delivered=False, now_ts=now + 120)
    assert sc._should_send_vix_level_alert("WARNING", now + 180) is False
    assert sc._should_send_vix_level_alert("WARNING", now + 3600) is False


def test_genuinely_new_level_pushes_immediately(tmp_path, monkeypatch):
    state = tmp_path / "vix.json"
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    now = 1_800_000_000.0
    sc._mark_vix_level_alert("WARNING", delivered=True, now_ts=now)
    assert sc._should_send_vix_level_alert("HIGH", now + 60) is True
    sc._mark_vix_level_alert("HIGH", delivered=True, now_ts=now + 60)
    assert sc._should_send_vix_level_alert("CRITICAL", now + 120) is True
    # per-level 互不挤占: HIGH 推送不重置 WARNING 冷却
    assert sc._should_send_vix_level_alert("WARNING", now + 180) is False


def test_normal_not_persisted(tmp_path, monkeypatch):
    state = tmp_path / "vix.json"
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    now = 1_800_000_000.0
    sc._mark_vix_level_alert("NORMAL", delivered=False, now_ts=now)
    assert not state.exists()
    sc._mark_vix_level_alert("WARNING", delivered=True, now_ts=now)
    before = state.read_text()
    sc._mark_vix_level_alert("NORMAL", delivered=False, now_ts=now + 999)
    assert state.read_text() == before


def test_v1_single_level_format_compat(tmp_path, monkeypatch):
    state = tmp_path / "vix.json"
    now = 1_800_000_000.0
    state.write_text(json.dumps({"level": "WARNING", "pushed_at_epoch": now}),
                     encoding="utf-8")
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    assert sc._should_send_vix_level_alert("WARNING", now + 300) is False
    assert sc._should_send_vix_level_alert("HIGH", now + 300) is True
    sc._mark_vix_level_alert("HIGH", delivered=True, now_ts=now + 300)
    assert sc._should_send_vix_level_alert("WARNING", now + 600) is False


def test_corrupt_state_fails_open(tmp_path, monkeypatch):
    state = tmp_path / "vix.json"
    state.write_text("not-json", encoding="utf-8")
    monkeypatch.setattr(sc, "_VIX_ALERT_STATE", state)
    assert sc._should_send_vix_level_alert("WARNING", 1_800_000_000.0) is True


def test_check_vix_level_attaches_source_and_as_of(tmp_path, monkeypatch):
    """D 项: 告警口径透传 (纯加法, level/message 语义不变)。"""
    m = vm.VIXMonitor()
    monkeypatch.setattr(m, "get_vix", lambda: 26.23)
    monkeypatch.setattr(m, "_live_estimate", lambda: {"est": None})
    monkeypatch.setattr(vm, "CACHE_FILE", tmp_path / "vix_data.json")
    monkeypatch.setattr(vm, "VIX_JUMP_STATE_PATH", tmp_path / "jump.json")
    with m._cache_lock:
        m._cache = {"vix": 26.23, "source": "fred", "as_of": "2026-12-10",
                    "timestamp": time.time()}
    r = m.check_vix_level()
    assert r["level"] == "WARNING"
    assert r["source"] == "fred"
    assert r["as_of"] == "2026-12-10"