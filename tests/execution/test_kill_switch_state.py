"""Kill Switch 三态读取契约：只有明确不存在才允许新增风险。"""
from datetime import datetime, timedelta

import pytest

import app.us_pipeline.emergency_interceptor as emergency


@pytest.fixture
def flag(tmp_path, monkeypatch):
    path = tmp_path / "KILL_SWITCH.flag"
    monkeypatch.setattr(emergency, "_KILL_SWITCH_FLAG", str(path))
    return path


def test_absent_is_running(flag):
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_RUNNING
    assert emergency.check_kill_switch() is False


def test_empty_is_unknown_and_blocks(flag):
    flag.write_text("")
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_UNKNOWN
    assert emergency.check_kill_switch() is True


def test_nonempty_without_timestamp_remains_halted(flag):
    flag.write_text("manual emergency")
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_HALTED


def test_read_error_is_unknown(flag, monkeypatch):
    monkeypatch.setattr(emergency.os, "stat", lambda path: (_ for _ in ()).throw(PermissionError("denied")))
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_UNKNOWN


def test_mtime_change_is_unknown(flag, monkeypatch):
    flag.write_text(datetime.now().isoformat() + " | test")
    stats = iter([type("Stat", (), {"st_mtime_ns": 1})(),
                  type("Stat", (), {"st_mtime_ns": 2})()])
    monkeypatch.setattr(emergency.os, "stat", lambda path: next(stats))
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_UNKNOWN


def test_expired_delete_success_restores_running(flag):
    flag.write_text((datetime.now() - timedelta(minutes=120)).isoformat() + " | test")
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_RUNNING
    assert not flag.exists()


def test_expired_delete_failure_stays_unknown(flag, monkeypatch):
    flag.write_text((datetime.now() - timedelta(minutes=120)).isoformat() + " | test")
    monkeypatch.setattr(emergency, "deactivate_kill_switch_result",
                        lambda: {"persisted": False, "error": "read-only"})
    assert emergency.read_kill_switch_state() == emergency.KILL_SWITCH_UNKNOWN
    assert flag.exists()
