"""夜间内存观测器：失败可见、进程名单与零样本退出码契约。"""
import json
import subprocess
import sys

from scripts import night_slot_memory_observer as m


def test_proc_failure_is_recorded_not_empty_success():
    errors = []
    out = m._proc_status("99999999", errors, "test")
    assert out == {} and errors and "/proc/99999999/status" in errors[0]


def test_heavy_list_matches_settler_window():
    assert "settle_extended_hours" in m.HEAVY
    assert "settle_eod_depth_gate_shadow" in m.HEAVY
    assert "exit_calibration_refresh" in m.HEAVY
    assert "settle_winner_overnight_shadow" in m.HEAVY
    assert "event_stream_retention" not in m.HEAVY
    assert "run_daily_review" not in m.HEAVY


def test_zero_duration_zero_samples_returns_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "observer.jsonl"
    monkeypatch.setattr(m, "OUT", out)
    monkeypatch.setattr(sys, "argv", ["observer", "--duration", "0"])
    assert m.main() == 1 and not out.exists()


def test_sample_distinguishes_heavy_empty_and_critical_health(monkeypatch):
    def fake_run(cmd, **_kwargs):
        stdout = "Mem: 1000 100 0 0 0 800\n" if cmd[0] == "free" else (
            "123\n" if cmd[-2] == "MainPID" else "")
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    monkeypatch.setattr(m, "_proc_status", lambda pid, errors, label: {"VmRSS": "10 MB"})
    monkeypatch.setattr(m, "_heavy_procs", lambda errors: [])
    rec = m.sample()
    assert rec["sample_ok"] is True and rec["heavy_empty"] is True
    assert rec["mem_available_mb"] == 800
    assert any("MemoryCurrent: empty" in e for e in rec["errors"])
