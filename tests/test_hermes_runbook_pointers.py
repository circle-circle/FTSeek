"""Hermes agent 只保留 runbook 指针，不复制过期治理规则。"""
import json
from pathlib import Path

import pytest

JOBS = Path("/root/.hermes/cron/jobs.json")
RUNBOOKS = Path("/opt/ftseek/FTSeek-US/ops/hermes/runbooks")


@pytest.mark.skipif(not JOBS.exists(), reason="Hermes jobs 不可用")
def test_enabled_agent_jobs_use_repo_runbooks_without_stale_okr():
    payload = json.loads(JOBS.read_text())
    jobs = payload if isinstance(payload, list) else payload.get("jobs", [])
    enabled_agents = [j for j in jobs if j.get("enabled") and j.get("no_agent") is False]
    assert enabled_agents
    for job in enabled_agents:
        prompt = job.get("prompt") or ""
        assert "/opt/ftseek/FTSeek-US/ops/hermes/runbooks/" in prompt
        assert "11 月判分块尚未建设" not in prompt
        assert "当前阶段（2026-11）" not in prompt
        filename = prompt.split("/runbooks/", 1)[1].split("`", 1)[0]
        text = (RUNBOOKS / filename).read_text(encoding="utf-8")
        assert "handoff.md` 顶部现役队列" in text
        assert "11 月判分块尚未建设" not in text
        assert "当前阶段（2026-11）" not in text
