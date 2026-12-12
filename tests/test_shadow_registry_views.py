"""shadow_registry 三视图只读、无自动退役语义。"""
from app.playbook.shadow_registry import REGISTRY, ShadowStatus
from scripts.shadow_registry_views import build_views


def test_views_cover_same_registry_without_automatic_actions():
    views = build_views()
    assert len(views["adjudication"]) == len(REGISTRY)
    assert len(views["collection"]) == len(REGISTRY)
    assert len(views["scheduling"]) == len(REGISTRY)
    assert views["summary"]["registry_items"] == len(REGISTRY)
    assert views["summary"]["automatic_action"].startswith("none")
    for row in views["terminal_mounted_candidates"]:
        assert row["status"] in {
            ShadowStatus.KILLED.value, ShadowStatus.SUPERSEDED.value,
            ShadowStatus.GRADUATED.value,
        }
        assert row["eval_script"]
        assert row["review_reason"] == "requires_active_consumer_or_retirement_evidence"


def test_views_do_not_mutate_registry():
    before = [(item.id, item.status, item.collection_retired) for item in REGISTRY]
    build_views()
    assert [(item.id, item.status, item.collection_retired) for item in REGISTRY] == before
