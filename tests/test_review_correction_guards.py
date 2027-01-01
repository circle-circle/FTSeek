"""RFC-236: 日报/月报订正版限流 + 失败方向默认值对齐 yaml + 配置清理守卫。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import app.core.scheduler_triggers as triggers
from app.push.reporting import report_content_sha256


class _FakeDT(datetime):
    fixed = None

    @classmethod
    def now(cls, tz=None):
        return cls.fixed


def _use_fake_now(monkeypatch, et_text: str):
    fixed = triggers.ET.localize(datetime.fromisoformat(et_text))
    _FakeDT.fixed = fixed
    monkeypatch.setattr(triggers, "datetime", _FakeDT)
    return fixed


def test_generic_correction_block_reason_cap_and_cooldown():
    now = triggers.ET.localize(datetime(2027, 1, 10, 12, 0))
    receipt = {"pushed_at": now.isoformat(timespec="seconds"), "correction_count": 0}
    assert triggers._review_correction_block_reason(
        receipt, now=now + timedelta(minutes=10)) == "cooldown"
    assert triggers._review_correction_block_reason(
        receipt, now=now + timedelta(minutes=31)) is None
    assert triggers._review_correction_block_reason(
        {"pushed_at": now.isoformat(timespec="seconds"),
         "correction_count": triggers._REVIEW_MAX_CORRECTIONS},
        now=now + timedelta(days=2)) == "cap"


def test_monthly_mark_sent_counts_corrections(tmp_path, monkeypatch):
    monkeypatch.setattr(triggers, "_MONTHLY_REVIEW_PUSH_STATE", tmp_path / "m.json")
    monkeypatch.setattr(triggers, "_LEGACY_MONTHLY_REVIEW_SENTINEL", tmp_path / "legacy")
    triggers._monthly_review_mark_sent("2026-11", "v1")
    assert json.loads((tmp_path / "m.json").read_text())["correction_count"] == 0
    triggers._monthly_review_mark_sent("2026-11", "v2")
    saved = json.loads((tmp_path / "m.json").read_text())
    assert saved["correction_count"] == 1 and saved["supersedes_sha256"] == "v1"


def test_monthly_corrections_are_capped(monkeypatch, tmp_path):
    state = tmp_path / "monthly.json"
    monkeypatch.setattr(triggers, "_MONTHLY_REVIEW_PUSH_STATE", state)
    monkeypatch.setattr(triggers, "_LEGACY_MONTHLY_REVIEW_SENTINEL", tmp_path / "legacy")
    monkeypatch.setattr(triggers, "_REVIEW_CORRECTION_COOLDOWN", timedelta(0))
    current = {"text": "m1"}
    pushes = []
    monkeypatch.setattr("app.review.monthly_review.generate_monthly_review",
                        lambda y, m: {"x": current["text"]})
    monkeypatch.setattr(triggers, "_format_monthly_review", lambda report: report["x"])
    monkeypatch.setattr(triggers, "_push_review_text",
                        lambda scheduler, text, label, **kw: pushes.append(text) or True)
    _use_fake_now(monkeypatch, "2026-11-01T11:00:00")
    triggers.check_monthly_review(SimpleNamespace())      # 首次投递
    for text in ("m2", "m3", "m4", "m5"):
        current["text"] = text
        # 进程内内存标记会跳过同 review_key 的重算; 用新 scheduler 模拟重启后的重检
        triggers.check_monthly_review(SimpleNamespace())
    assert pushes == ["m1", "m2", "m3", "m4"]
    saved = json.loads(state.read_text())
    assert saved["correction_count"] == triggers._REVIEW_MAX_CORRECTIONS
    assert saved["content_sha256"] == report_content_sha256("m4")


def test_daily_correction_waits_for_cooldown_and_counts(monkeypatch, tmp_path):
    state = tmp_path / "daily.json"
    monkeypatch.setattr(triggers, "_DAILY_REVIEW_PUSH_STATE", state)
    current = {"text": "d1"}
    pushes = []

    class _FakeGen:
        def __init__(self):
            pass

        def get_report(self, _date):
            return {"x": current["text"]}

    monkeypatch.setattr("app.review.daily_review.DailyReviewGenerator", _FakeGen)
    monkeypatch.setattr(triggers, "_format_daily_review", lambda report: report["x"])
    monkeypatch.setattr(triggers, "_push_review_text",
                        lambda scheduler, text, label, **kw: pushes.append(text) or True)
    _use_fake_now(monkeypatch, "2027-01-02T16:30:00")
    scheduler = SimpleNamespace()
    triggers.check_daily_review(scheduler)                # 首次投递 d1
    current["text"] = "d2"
    triggers.check_daily_review(scheduler)                # 冷却期内不推
    assert pushes == ["d1"]
    saved = json.loads(state.read_text())
    assert saved["content_sha256"] == report_content_sha256("d1")
    monkeypatch.setattr(triggers, "_REVIEW_CORRECTION_COOLDOWN", timedelta(0))
    triggers.check_daily_review(scheduler)                # 冷却结束 → 推订正版
    assert pushes == ["d1", "d2"]
    saved = json.loads(state.read_text())
    assert saved["correction_count"] == 1
    assert saved["supersedes_sha256"] == report_content_sha256("d1")


def test_chase_cap_default_matches_yaml_when_config_unavailable(monkeypatch):
    import app.core.config_container as cc
    from app.playbook.entry_routing import chase_cap_enforce_enabled

    def _boom():
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(cc, "get_config", _boom)
    assert chase_cap_enforce_enabled() is True
    assert chase_cap_enforce_enabled(SimpleNamespace()) is True


def test_unified_config_has_no_duplicate_keys_and_dead_cost_key_removed():
    import yaml

    dups = []

    class _UniqueLoader(yaml.SafeLoader):
        pass

    def _cm(loader, node, deep=False):
        mapping = {}
        for k_node, v_node in node.value:
            k = loader.construct_object(k_node, deep=deep)
            if k in mapping:
                dups.append((k, k_node.start_mark.line + 1))
            mapping[k] = loader.construct_object(v_node, deep=deep)
        return mapping

    _UniqueLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _cm)
    cfg = yaml.load(open("config/unified_config.yaml", encoding="utf-8"),
                    Loader=_UniqueLoader)
    assert dups == []
    assert "commission_per_share" not in cfg["COST_MODEL"]
    assert cfg["broker"]["futu_us"]["commission_per_share"] == 0.01
