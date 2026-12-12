#!/usr/bin/env python3
"""shadow_registry 的裁决/采集/调度只读视图；不创建第二 SSOT、不自动停采。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.playbook.shadow_registry import ADJUDICATED, REGISTRY, ShadowStatus


def build_views() -> dict:
    adjudication = []
    collection = []
    scheduling = []
    terminal_mounted = []
    for item in REGISTRY:
        read = ADJUDICATED.get(item.id) or {}
        adjudication.append({
            "id": item.id, "status": item.status.value,
            "read_at": read.get("read_at"), "recheck_after": read.get("recheck_after"),
            "needs_user": read.get("needs_user", False),
            "no_adjudication_reason": item.no_adjudication_reason,
        })
        collection.append({
            "id": item.id, "collection_retired": item.collection_retired,
            "data_path": item.data_path, "raw_data_path": item.raw_data_path,
            "stale_expected": item.stale_expected,
            "dormant_reason": item.dormant_reason,
        })
        row = {
            "id": item.id, "status": item.status.value,
            "eval_script": item.eval_script, "eval_on_demand": item.eval_on_demand,
            "data_path": item.data_path,
        }
        scheduling.append(row)
        if (item.status in (ShadowStatus.KILLED, ShadowStatus.SUPERSEDED,
                            ShadowStatus.GRADUATED)
                and item.eval_script and not item.collection_retired):
            terminal_mounted.append({
                **row,
                "review_reason": "requires_active_consumer_or_retirement_evidence",
            })
    return {
        "adjudication": adjudication,
        "collection": collection,
        "scheduling": scheduling,
        "terminal_mounted_candidates": terminal_mounted,
        "summary": {
            "registry_items": len(REGISTRY),
            "terminal_mounted_candidates": len(terminal_mounted),
            "automatic_action": "none; every candidate requires consumer review",
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="输出全部视图")
    ap.add_argument("--out", default="", help="可选原子写入路径；默认只打印摘要")
    args = ap.parse_args(argv)
    views = build_views()
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(views, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    if args.json:
        print(json.dumps(views, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(views["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
