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
    assert "ssr_shadow_daily" in m.HEAVY
    assert "exit_disable_cf_shadow" in m.HEAVY
    assert "short_supply_funnel_report" in m.HEAVY
    assert "event_stream_retention" not in m.HEAVY
    assert "run_daily_review" not in m.HEAVY


def test_zero_duration_zero_samples_returns_nonzero(tmp_path, monkeypatch):
    out = tmp_path / "observer.jsonl"
    monkeypatch.setattr(m, "OUT", out)
    monkeypatch.setattr(m, "REPORT", tmp_path / "latest.json")
    monkeypatch.setattr(sys, "argv", ["observer", "--duration", "0"])
    assert m.main() == 1 and not out.exists()
    assert not (tmp_path / "latest.json").exists()


def test_failed_run_does_not_refresh_registry_anchor(tmp_path, monkeypatch):
    out = tmp_path / "observer.jsonl"
    latest = tmp_path / "latest.json"
    latest.write_text('{"observation_days": 7}')
    monkeypatch.setattr(m, "OUT", out)
    monkeypatch.setattr(m, "REPORT", latest)
    monkeypatch.setattr(m, "sample", lambda: {"ts": "2026-12-12T06:28:00+08:00", "sample_ok": False})
    monkeypatch.setattr(sys, "argv", ["observer", "--duration", "1", "--interval", "1"])
    assert m.main() == 1
    assert json.loads(latest.read_text())["observation_days"] == 7


def test_report_counts_natural_days_not_ticks(tmp_path, monkeypatch):
    out = tmp_path / "observer.jsonl"
    rows = [
        {"ts": "2026-12-11T06:28:00+08:00", "sample_ok": True},
        {"ts": "2026-12-11T06:28:30+08:00", "sample_ok": True},
        {"ts": "2026-12-12T06:28:00+08:00", "sample_ok": True},
        {"ts": "2026-12-13T12:00:00+08:00", "sample_ok": True},  # 窗外冒烟不计
        {"ts": "2026-12-14T06:28:00+08:00"},                  # 旧 schema 不计
    ]
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setattr(m, "OUT", out)
    monkeypatch.setattr(m, "REPORT", tmp_path / "latest.json")
    report = m._write_report(samples=5, critical_failures=0)
    assert report["observation_days"] == 2 and report["samples_total"] == 5
    assert json.loads((tmp_path / "latest.json").read_text())["observation_days"] == 2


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
