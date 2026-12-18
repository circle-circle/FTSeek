"""数据库备份批次清单：完整才替换，部分失败保留上一份完整批次。"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _project(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "logs").mkdir()
    (tmp_path / "venv/bin").mkdir(parents=True)
    os.symlink(sys.executable, tmp_path / "venv/bin/python")
    for name in ("a.db", "b.db"):
        with sqlite3.connect(tmp_path / "data" / name) as conn:
            conn.execute("CREATE TABLE proof(value TEXT)")
            conn.execute("INSERT INTO proof VALUES (?)", (name,))
    source = (ROOT / "scripts/db_backup.sh").read_text()
    source = source.replace('/opt/ftseek/FTSeek-US', str(tmp_path))
    script = tmp_path / "db_backup.sh"
    script.write_text(source)
    return script


def _run(script, tmp_path):
    return subprocess.run(["bash", str(script)], cwd=tmp_path,
                          text=True, capture_output=True, timeout=60)


def _manifest(tmp_path):
    path = tmp_path / "data/backups" / date.today().isoformat() / "manifest.json"
    return json.loads(path.read_text())


def test_complete_manifest_replaces_previous_batch(tmp_path):
    script = _project(tmp_path)
    result = _run(script, tmp_path)
    assert result.returncode == 0, result.stderr
    manifest = _manifest(tmp_path)
    assert manifest["batch_complete"] is True
    assert manifest["expected_databases"] == ["a.db", "b.db"]
    assert manifest["actual_databases"] == ["a.db", "b.db"]
    assert manifest["app_version"]
    assert len(manifest["files"]) == 2
    for item in manifest["files"]:
        assert item["integrity_check"] == "ok"
        assert item["size"] > 0 and item["gzip_size"] > 0


def test_incomplete_new_batch_preserves_previous_complete_manifest(tmp_path):
    script = _project(tmp_path)
    assert _run(script, tmp_path).returncode == 0
    before = _manifest(tmp_path)
    with sqlite3.connect(tmp_path / "data/c.db") as conn:
        conn.execute("CREATE TABLE proof(value TEXT)")
    assert _run(script, tmp_path).returncode == 0
    baseline = _manifest(tmp_path)
    assert baseline["expected_databases"] == ["a.db", "b.db", "c.db"]

    # 用确定的 gzip 失败注入制造“预期集合完整、实际批次失败”，不依赖测试环境对损坏 DB 的处理。
    failbin = tmp_path / "failbin"
    failbin.mkdir()
    (failbin / "gzip").write_text("#!/bin/sh\nexit 1\n")
    (failbin / "gzip").chmod(0o755)
    result = subprocess.run(
        ["bash", str(script)], cwd=tmp_path, text=True, capture_output=True, timeout=60,
        env=dict(os.environ, PATH=f"{failbin}:{os.environ['PATH']}"),
    )

    assert result.returncode != 0, (result.stdout, result.stderr,
                                    (tmp_path / "logs/db_backup.log").read_text())
    assert _manifest(tmp_path) == baseline
    assert not list((tmp_path / "data/backups").glob(".*.partial.*"))
    assert "previous complete backup preserved" in (tmp_path / "logs/db_backup.log").read_text()
