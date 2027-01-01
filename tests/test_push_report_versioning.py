"""内容版本化推送：同版不重复、失败可补、订正不冒充新日报。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from app.push.reporting import report_content_sha256


class _Hub:
    def __init__(self, results=None):
        self.messages = []
        self.calls = []
        self.results = list(results or [])

    def push(self, message, sync=False, target_channels=None):
        assert sync is True
        self.messages.append(message)
        self.calls.append(target_channels)
        return self.results.pop(0) if self.results else True


def test_fingerprint_ignores_generation_time_but_not_business_change():
    first = "日报\n净额 +1\n⏰ 生成时间：2026-12-23 16:00 ET"
    rerendered = "日报\n净额 +1\n⏰ 生成时间：2026-12-23 16:10 ET"
    corrected = "日报\n净额 +2\n⏰ 生成时间：2026-12-23 16:10 ET"
    assert report_content_sha256(first) == report_content_sha256(rerendered)
    assert report_content_sha256(first) != report_content_sha256(corrected)


def test_daily_alert_retries_only_failed_channel_then_suppresses_duplicates(tmp_path, monkeypatch):
    import scripts.daily_alert_summary as das

    calls = []
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title, body)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title, body)) or False)
    state = tmp_path / "daily.push.json"
    args = dict(report_date="2026-12-22", state_path=state)

    first = das._push_report_versioned("日报", "净 +1", **args)
    assert first[:2] == (True, False)
    assert [x[0] for x in calls] == ["dt", "fs"]

    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title, body)) or True)
    second = das._push_report_versioned("日报", "净 +1", **args)
    assert second[:2] == ("already", True)
    assert [x[0] for x in calls] == ["dt", "fs", "fs"]

    third = das._push_report_versioned("日报", "净 +1", **args)
    assert third[:2] == ("already", "already")
    assert len(calls) == 3, "双通道均确认后不得再次调用 sender"

    corrected = das._push_report_versioned("日报", "净 +2", **args)
    assert corrected[:2] == (True, True)
    assert len(calls) == 5
    assert all("订正版" in call[1] for call in calls[-2:])
    assert all("替代" in call[2] for call in calls[-2:])
    receipt = json.loads(state.read_text())
    assert receipt["content_sha256"] == corrected[2]
    assert receipt["supersedes_sha256"] == third[2]
    assert {k: v["status"] for k, v in receipt["delivery"].items()} == {
        "dingtalk": "sent", "feishu": "sent"}


def test_bundle_identity_ignores_one_off_reminder_and_marks_real_correction(tmp_path):
    from scripts.review_bundle import _push_once

    hub = _Hub()
    state, lock = tmp_path / "bundle.push.json", tmp_path / "bundle.lock"
    args = ("2026-12-22", state, lock, lambda: hub)
    assert _push_once(*args[:1], "日报正文\n⏰ 催办", *args[1:],
                      content_identity="business-v1") is True
    assert _push_once(*args[:1], "日报正文（催办已消费）", *args[1:],
                      content_identity="business-v1") == "already"
    assert len(hub.messages) == 1

    assert _push_once(*args[:1], "日报正文：费用已订正", *args[1:],
                      content_identity="business-v2") is True
    assert len(hub.messages) == 2
    assert "订正版" in hub.messages[-1].title
    assert "替代" in hub.messages[-1].body


def test_legacy_bundle_receipt_is_adopted_without_repush(tmp_path):
    from scripts.review_bundle import _push_once

    state = tmp_path / "bundle.push.json"
    state.write_text(json.dumps({"report_date": "2026-12-22", "pushed_at": "old"}))
    hub = _Hub()
    assert _push_once("2026-12-22", "正文", state, tmp_path / "lock",
                      lambda: hub, content_identity="business-v1") == "already"
    assert hub.messages == []
    assert json.loads(state.read_text())["legacy_receipt_adopted"] is True


def test_shadow_board_false_is_not_success_and_next_tick_retries(tmp_path, monkeypatch, capsys):
    import scripts.shadow_board as board
    import app.review.criteria_status as criteria

    monkeypatch.setattr(board, "build_board", lambda: "⚠️ 生产者停摆 data/x")
    monkeypatch.setattr(board, "_PUSH_STATE", tmp_path / "shadow.json")
    monkeypatch.setattr(criteria, "pending_adjudications", lambda: [])
    hub = _Hub(results=[False, True, True])
    monkeypatch.setattr("app.push.get_push_hub", lambda: hub)

    board.main(push=True)
    assert not (tmp_path / "shadow.json").exists(), "False 不得写已推送回执"
    board.main(push=True)
    board.main(push=True)
    assert len(hub.messages) == 2, "第一次失败补一次；确认后的第三轮必须静默"
    assert all(call == ("feishu",) for call in hub.calls)
    assert "已确认推送" in capsys.readouterr().out


def test_scheduler_same_content_skips_and_changed_content_is_correction(tmp_path, monkeypatch):
    from datetime import datetime as RealDatetime
    from app.core import scheduler_triggers as triggers

    current_day = {"day": 22}

    class _Datetime(RealDatetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, current_day["day"], 17, 0, tzinfo=tz)

    current = {"text": "净 +1", "time": "16:00"}

    class _Generator:
        def get_report(self, _date):
            return dict(current)

        def generate(self, _date):
            raise AssertionError("已存报告补发/订正不得重新生成")

    hub = _Hub()
    monkeypatch.setattr(triggers, "datetime", _Datetime)
    monkeypatch.setattr(triggers, "_DAILY_REVIEW_PUSH_STATE", tmp_path / "daily.json")
    # RFC-236: 订正版限流有独立用例; 本用例只钉版本/回执语义, 冷却置 0 保持原时序
    from datetime import timedelta as _td
    monkeypatch.setattr(triggers, "_REVIEW_CORRECTION_COOLDOWN", _td(0))
    monkeypatch.setattr(triggers, "_check_recommendation_accuracy", lambda _s: None)
    monkeypatch.setattr("app.review.daily_review.DailyReviewGenerator", _Generator)
    monkeypatch.setattr("app.push.get_push_hub", lambda: hub)
    monkeypatch.setattr(triggers, "_format_daily_review",
                        lambda report: f"日报\n{report['text']}\n⏰ 生成时间：{report['time']}")
    scheduler = SimpleNamespace(_last_review_date=None, notifier=None)

    triggers.check_daily_review(scheduler)
    current["time"] = "16:10"
    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 1, "只改变渲染时间不得重推"

    current["text"] = "净 +2（费用补录）"
    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 2
    assert "订正版" in hub.messages[-1].title
    assert "替代" in hub.messages[-1].body

    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 2, "订正版确认后相同内容也不得重复"

    current_day["day"] = 23
    current["text"] = "次日独立日报"
    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 3
    assert "订正版" not in hub.messages[-1].title, "昨日哈希不得让次日首报伪装成同日订正"
    assert "替代" not in hub.messages[-1].body


def test_daily_alert_stale_snapshot_cannot_override_newer_version(tmp_path, monkeypatch):
    import scripts.daily_alert_summary as das

    calls = []
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title)) or True)
    state = tmp_path / "daily.push.json"
    latest = []
    args = dict(report_date="2026-12-22", state_path=state,
                on_latest=lambda: latest.append("updated"))

    assert das._push_report_versioned("日报", "新版", snapshot_seq=200, **args)[:2] == (True, True)
    assert latest == ["updated"]
    assert das._push_report_versioned("日报", "旧版", snapshot_seq=100, **args)[:2] == (
        "stale", "stale")
    assert latest == ["updated"], "stale 不得更新 canonical 文件"
    assert das._push_report_versioned("日报", "旧版", snapshot_seq=100, **args)[:2] == (
        "stale", "stale")
    assert len(calls) == 2, "慢生成的旧快照不得再次发送"
    assert json.loads(state.read_text())["snapshot_seq"] == 200
    assert das._delivery_succeeded("stale") is False
    assert das._delivery_succeeded("conflict") is False
    assert das._delivery_succeeded("already") is True
    assert "✅" not in das._delivery_status_label("stale")
    assert "✅" not in das._delivery_status_label("conflict")

    assert das._push_report_versioned("日报", "同序冲突", snapshot_seq=200, **args)[:2] == (
        "conflict", "conflict")
    assert len(calls) == 2, "同序但不同内容无法判断新旧，必须 fail-closed"


def test_failed_or_unseen_previous_version_is_not_called_delivered_correction(tmp_path, monkeypatch):
    import scripts.daily_alert_summary as das

    monkeypatch.setattr(das, "push_to_dingtalk", lambda title, body: False)
    monkeypatch.setattr(das, "push_to_feishu", lambda title, body: False)
    state = tmp_path / "daily.push.json"
    args = dict(report_date="2026-12-22", state_path=state)
    das._push_report_versioned("日报", "v1 未送达", snapshot_seq=100, **args)

    calls = []
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title)) or False)
    das._push_report_versioned("日报", "v2", snapshot_seq=200, **args)
    assert all("订正版" not in title for _, title in calls), "v1 未送达就不能声称替代"

    calls.clear()
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title)) or True)
    das._push_report_versioned("日报", "v3", snapshot_seq=300, **args)
    by_channel = {channel: title for channel, title in calls}
    assert "订正版" in by_channel["dt"], "钉钉确实收到过 v2，才应看到替代关系"
    assert "订正版" not in by_channel["fs"], "飞书未收到 v2，不应看到虚假的旧版替代"


def test_bundle_stale_and_same_sequence_conflicts_fail_closed(tmp_path):
    from scripts.review_bundle import _push_once

    hub = _Hub()
    latest = []
    state, lock = tmp_path / "bundle.push.json", tmp_path / "bundle.lock"
    args = ("2026-12-22", state, lock, lambda: hub)
    assert _push_once(*args[:1], "新版", *args[1:], content_identity="v2",
                      snapshot_seq=200, on_latest=lambda: latest.append("updated")) is True
    assert latest == ["updated"]
    assert _push_once(*args[:1], "旧版", *args[1:], content_identity="v1",
                      snapshot_seq=100, on_latest=lambda: latest.append("stale")) == "stale"
    assert _push_once(*args[:1], "同序冲突", *args[1:], content_identity="vx",
                      snapshot_seq=200, on_latest=lambda: latest.append("conflict")) == "conflict"
    assert latest == ["updated"], "stale/conflict 不得覆盖 canonical 证据"
    assert len(hub.messages) == 1


def test_failed_revision_preserves_each_channels_last_delivered_version(tmp_path, monkeypatch):
    import scripts.daily_alert_summary as das

    calls = []
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title)) or True)
    state = tmp_path / "daily.push.json"
    args = dict(report_date="2026-12-22", state_path=state)
    v1 = das._push_report_versioned("日报", "v1", snapshot_seq=100, **args)

    monkeypatch.setattr(das, "push_to_dingtalk", lambda title, body: False)
    monkeypatch.setattr(das, "push_to_feishu", lambda title, body: False)
    das._push_report_versioned("日报", "v2 失败", snapshot_seq=200, **args)
    calls.clear()
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title)) or True)
    das._push_report_versioned("日报", "v3", snapshot_seq=300, **args)
    assert all("订正版" in title for _, title in calls), "失败 v2 不能抹掉已送达的 v1"
    receipt = json.loads(state.read_text())
    assert receipt["supersedes_sha256"] == v1[2]

    # v4 只在钉钉成功；v5 应让钉钉替代 v4、飞书替代其最后收到的 v3。
    monkeypatch.setattr(das, "push_to_feishu", lambda title, body: False)
    das._push_report_versioned("日报", "v4", snapshot_seq=400, **args)
    calls.clear()
    monkeypatch.setattr(das, "push_to_dingtalk",
                        lambda title, body: calls.append(("dt", title, body)) or True)
    monkeypatch.setattr(das, "push_to_feishu",
                        lambda title, body: calls.append(("fs", title, body)) or True)
    das._push_report_versioned("日报", "v5", snapshot_seq=500, **args)
    by_channel = {channel: (title, body) for channel, title, body in calls}
    assert receipt["content_sha256"] != ""
    assert "订正版" in by_channel["dt"][0] and "订正版" in by_channel["fs"][0]
    final = json.loads(state.read_text())
    v4_sha = final["delivery"]["dingtalk"]["supersedes_sha256"]
    v3_sha = final["delivery"]["feishu"]["supersedes_sha256"]
    assert v4_sha != v3_sha, "各通道必须沿用各自最后成功版本，而非最近尝试版本"


def test_scheduler_receipt_write_failure_does_not_repush_in_process(tmp_path, monkeypatch):
    from datetime import datetime as RealDatetime
    from app.core import scheduler_triggers as triggers

    class _Datetime(RealDatetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 17, 0, tzinfo=tz)

    current = {"text": "净 +1", "time": "16:00"}

    class _Generator:
        def get_report(self, _date):
            return dict(current)

    hub = _Hub()
    monkeypatch.setattr(triggers, "datetime", _Datetime)
    monkeypatch.setattr(triggers, "_DAILY_REVIEW_PUSH_STATE", tmp_path / "daily.json")
    # RFC-236: 订正版限流有独立用例; 本用例只钉版本/回执语义, 冷却置 0 保持原时序
    from datetime import timedelta as _td
    monkeypatch.setattr(triggers, "_REVIEW_CORRECTION_COOLDOWN", _td(0))
    monkeypatch.setattr(triggers, "_check_recommendation_accuracy", lambda _s: None)
    monkeypatch.setattr("app.review.daily_review.DailyReviewGenerator", _Generator)
    monkeypatch.setattr("app.push.get_push_hub", lambda: hub)
    monkeypatch.setattr(triggers, "_format_daily_review",
                        lambda report: f"日报\n{report['text']}\n⏰ 生成时间：{report['time']}")
    monkeypatch.setattr(triggers, "_daily_review_mark_sent",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")))
    scheduler = SimpleNamespace(_last_review_date=None, notifier=None)

    triggers.check_daily_review(scheduler)
    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 1, "回执写盘失败也不能在下一扫描轮重复发送"

    current["text"] = "净 +2（费用补录）"
    triggers.check_daily_review(scheduler)
    assert len(hub.messages) == 2
    assert "订正版" in hub.messages[-1].title, "回执丢失时仍须以进程内最后成功版订正"


def test_review_fallback_preserves_correction_marker(monkeypatch):
    from app.core import scheduler_triggers as triggers

    class _BrokenHub:
        def push(self, *_args, **_kwargs):
            raise RuntimeError("hub unavailable")

    sent = []
    scheduler = SimpleNamespace(
        notifier=SimpleNamespace(send_text=lambda text: sent.append(text) or True))
    monkeypatch.setattr("app.push.get_push_hub", lambda: _BrokenHub())
    assert triggers._push_review_text(
        scheduler, "日报\n净 +2", "日报", content_sha256="a" * 64,
        supersedes_sha256="b" * 64) is True
    assert len(sent) == 1 and "订正版" in sent[0] and "替代" in sent[0]


def test_shadow_board_concurrent_runs_send_episode_once(tmp_path, monkeypatch):
    import threading
    import scripts.shadow_board as board
    import app.review.criteria_status as criteria

    monkeypatch.setattr(board, "build_board", lambda: "⚠️ 生产者停摆 data/x")
    monkeypatch.setattr(board, "_PUSH_STATE", tmp_path / "shadow.json")
    monkeypatch.setattr(criteria, "pending_adjudications", lambda: [])
    hub = _Hub()
    monkeypatch.setattr("app.push.get_push_hub", lambda: hub)
    barrier = threading.Barrier(2)

    def run():
        barrier.wait()
        board.main(push=True)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert all(not thread.is_alive() for thread in threads)
    assert len(hub.messages) == 1, "检查—发送—回执必须同锁，并发 episode 只能发一次"
