"""Hermes agent 只保留 runbook 指针，不复制过期治理规则。"""
import json
import re
from pathlib import Path

import pytest

JOBS = Path("/root/.hermes/cron/jobs.json")
RUNBOOKS = Path("/opt/ftseek/FTSeek-US/ops/hermes/runbooks")
_RUNBOOK_POINTER = re.compile(
    r"/opt/ftseek/FTSeek-US/ops/hermes/runbooks/([A-Za-z0-9._-]+\.md)")
_STALE_OKR_PATTERNS = (
    ("nov_scoring_missing", re.compile(r"11\s*月判分块尚未建设")),
    ("nov_current_stage", re.compile(
        r"当前阶段\s*[（(]\s*(?:OKR\s*[-–—]?\s*)?2026\s*[-年/]\s*11")),
    ("copy_nov_block", re.compile(r"全部原样抄\s*Step\s*2\s*的\s*11\s*月块")),
    ("kill_pivot_rollover", re.compile(r"Kill\s*/\s*Pivot\s*顺延日", re.I)),
    ("nov_settlement_relative_today", re.compile(
        r"§5\s*结算日[^\n]*当前\s*ET\s*日期")),
)


def _stale_okr_hits(text: str) -> list[str]:
    return [name for name, pattern in _STALE_OKR_PATTERNS if pattern.search(text)]


@pytest.mark.parametrize("text", [
    "11 月判分块尚未建设",
    "当前阶段（2026-11）",
    "当前阶段 (OKR-2026-11)",
    "全部原样抄 Step 2 的 11 月块",
    "Kill/Pivot 顺延日: 外推随 as-of 移动",
    "§5 结算日: 按**当前 ET 日期**说今日/明日/已到期",
])
def test_stale_okr_semantic_variants_are_rejected(text):
    assert _stale_okr_hits(text)


@pytest.mark.skipif(not JOBS.exists(), reason="Hermes jobs 不可用")
def test_enabled_agent_jobs_use_repo_runbooks_without_stale_okr():
    payload = json.loads(JOBS.read_text())
    jobs = payload if isinstance(payload, list) else payload.get("jobs", [])
    enabled_agents = [j for j in jobs if j.get("enabled") and j.get("no_agent") is False]
    assert enabled_agents
    for job in enabled_agents:
        prompt = job.get("prompt") or ""
        match = _RUNBOOK_POINTER.search(prompt)
        assert match, f"{job['id']} 缺有效仓内 runbook 指针"
        path = RUNBOOKS / match.group(1)
        assert path.is_file(), f"{job['id']} runbook 不存在: {path}"
        text = path.read_text(encoding="utf-8")
        assert not _stale_okr_hits(prompt), f"{job['id']} prompt 含过期 OKR 语义"
        assert not _stale_okr_hits(text), f"{path} 含过期 OKR 语义"
        assert "handoff.md` 顶部现役队列" in text
        assert "docs/ADJUDICATED-CRITERIA.md" in text
        if path.name == "weekly-comprehensive-review.md":
            assert "已届期" in text and "OFFICIAL" in text
