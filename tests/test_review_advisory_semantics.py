"""EOD 死队列退役与 review advisory-only 语义契约。"""
from types import SimpleNamespace

from app.core.scheduler_triggers import _trigger_eod_agent_review
from app.core.review_loop import ActionExecutor, DetectedIssue, IssueSeverity, run_review_loop


def test_eod_queue_entry_does_not_touch_bridge():
    scheduler = SimpleNamespace(agent_bridge=SimpleNamespace(
        generate_eod_review=lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("retired EOD producer must not be called"))))
    assert _trigger_eod_agent_review(scheduler, {}) is None


def _llm_issue(action="说明风险"):
    return DetectedIssue(
        category="llm_debate_quality", title="测试建议", description=action,
        issue_id="llm_test", severity=IssueSeverity.P0,
        suggested_action=action, auto_fix_available=True,
    )


def test_notification_only_is_not_success_or_action_log(monkeypatch):
    pushed = []
    monkeypatch.setattr("app.push.push_text_safe", lambda msg, **kwargs: pushed.append(msg) or True)
    executor = ActionExecutor(notifier=object())
    result = executor.execute(_llm_issue())
    assert result.success is False
    assert "未执行修复" in result.action_taken
    assert executor.get_action_log() == []
    assert len(pushed) == 1


def test_bypass_and_restricted_notifications_are_not_success(monkeypatch):
    monkeypatch.setattr("app.push.push_text_safe", lambda *args, **kwargs: True)
    executor = ActionExecutor(notifier=object())
    bypass = DetectedIssue(category="execution", title="计划外交易", description="x",
                           issue_id="unplanned_test", severity=IssueSeverity.P1,
                           auto_fix_available=True)
    assert executor.execute(bypass).success is False
    restricted = _llm_issue("暂停 US.AAA")
    assert executor.execute(restricted).success is False
    assert executor.get_action_log() == []


def test_review_loop_does_not_resolve_notification_only(monkeypatch):
    issue = _llm_issue()
    registry = SimpleNamespace(
        record_issue=lambda **_kwargs: SimpleNamespace(status="new"),
        fingerprint=lambda *_args: "fp",
        mark_resolved=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("notification-only must not resolve")),
        archive_resolved=lambda **_kwargs: None,
        get_summary=lambda: {},
    )
    tracker = SimpleNamespace(record_action=lambda *_args: None,
                              get_pending_checks=lambda: [])
    executor = ActionExecutor(notifier=object())
    monkeypatch.setattr("app.core.review_loop.get_issue_detector",
                        lambda: SimpleNamespace(detect=lambda _report: [issue]))
    monkeypatch.setattr("app.core.review_loop.get_action_executor", lambda **_kwargs: executor)
    monkeypatch.setattr("app.core.review_loop.get_effect_tracker", lambda: tracker)
    monkeypatch.setattr("app.core.issue_registry.get_issue_registry", lambda: registry)
    monkeypatch.setattr("app.push.push_text_safe", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.review.experience_accumulator.ExperienceAccumulator",
                        lambda: SimpleNamespace(accumulate=lambda _report: {
                            "lessons_extracted": 0, "lessons_persisted": 0, "lesson_count": 0}))
    result = run_review_loop({}, notifier=object())
    assert result["actions_taken"] == 0
    assert result["actions"][0]["success"] is False
