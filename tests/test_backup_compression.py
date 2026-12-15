import gzip
import os
import sqlite3
import subprocess
from datetime import date
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _compress(target, log, prelude=""):
    source = (ROOT / "scripts/db_backup.sh").read_text()
    block = source[source.index("    packed_tmp="):source.index("    size=$(stat")]
    env = dict(os.environ, BACKUP_DIR=str(target.parent), name=target.name,
               target=str(target), LOG_FILE=str(log))
    return subprocess.run(["bash", "-e", "-c", prelude + block], env=env,
                          text=True, capture_output=True, timeout=30)


def _snapshot(tmp_path, prelude=""):
    source = (ROOT / "scripts/git_backup_push.sh").read_text()
    block = source[source.index("TODAY_BAK="):source.index("# ── 2.6")]
    script = ('set -u\nLOG_PREFIX="test"\n'
              'git() { printf "%s\\n" "$@" >> staged_args; }\n' + prelude + block)
    return subprocess.run(["bash", "-c", script], cwd=tmp_path,
                          text=True, capture_output=True, timeout=30)


def _backup_dir(tmp_path):
    path = tmp_path / "data/backups" / date.today().isoformat()
    path.mkdir(parents=True)
    return path


def test_compressed_database_restores_exactly_and_is_sqlite_readable(tmp_path):
    target = tmp_path / "ftseek_us.db"
    with sqlite3.connect(target) as conn:
        conn.execute("CREATE TABLE proof(value TEXT)")
        conn.execute("INSERT INTO proof VALUES ('durable backup')")
    conn.close()
    result = _compress(target, tmp_path / "backup.log")
    assert result.returncode == 0, result.stderr
    packed = Path(f"{target}.gz")
    restored = tmp_path / "restored.db"
    restored.write_bytes(gzip.decompress(packed.read_bytes()))
    assert restored.read_bytes() == target.read_bytes()
    with sqlite3.connect(f"file:{restored}?mode=ro", uri=True) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT value FROM proof").fetchone()[0] == "durable backup"
    assert not list(tmp_path.glob(".ftseek_us.db.gz.*"))


@pytest.mark.parametrize("failure", ['gzip() { return 1; }\n', 'mv() { return 1; }\n'])
def test_compression_failure_keeps_raw_and_previous_archive(tmp_path, failure):
    target = tmp_path / "ftseek_us.db"
    target.write_bytes(b"retained raw copy")
    packed = Path(f"{target}.gz")
    packed.write_bytes(gzip.compress(b"previous"))
    before = packed.read_bytes()
    result = _compress(target, tmp_path / "backup.log", failure)
    assert result.returncode != 0
    assert target.read_bytes() == b"retained raw copy" and packed.read_bytes() == before
    assert "compression failed" in (tmp_path / "backup.log").read_text()
    assert not list(tmp_path.glob(".ftseek_us.db.gz.*"))


def test_snapshot_only_stages_verified_gzip_not_raw_database(tmp_path):
    backup = _backup_dir(tmp_path)
    for name in ("ftseek_us.db", "event_stream.db"):
        target = backup / name
        target.write_bytes(b"consistent sqlite copy" * 100)
        assert _compress(target, tmp_path / "backup.log").returncode == 0
    result = _snapshot(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    args = (tmp_path / "staged_args").read_text().splitlines()
    paths = [arg for arg in args if arg.startswith("data/")]
    assert len(paths) == 2 and all(path.endswith(".db.gz") for path in paths)


@pytest.mark.parametrize("archive", [None, b"broken gzip", gzip.compress(b"wrong copy")])
def test_snapshot_refuses_missing_corrupt_or_mismatched_archive(tmp_path, archive):
    backup = _backup_dir(tmp_path)
    (backup / "ftseek_us.db").write_bytes(b"authoritative backup")
    if archive is not None:
        (backup / "ftseek_us.db.gz").write_bytes(archive)
    result = _snapshot(tmp_path)
    assert result.returncode != 0 and "ERROR" in result.stdout
    assert not (tmp_path / "staged_args").exists()


def test_snapshot_refuses_oversized_compressed_blob(tmp_path):
    backup = _backup_dir(tmp_path)
    target = backup / "ftseek_us.db"
    target.write_bytes(b"consistent copy")
    assert _compress(target, tmp_path / "backup.log").returncode == 0
    result = _snapshot(tmp_path, 'stat() { printf "100000000\\n"; }\n')
    assert result.returncode != 0 and "大小闸" in result.stdout
    assert not (tmp_path / "staged_args").exists()


def test_snapshot_unmeasurable_blob_size_fails_closed(tmp_path):
    backup = _backup_dir(tmp_path)
    target = backup / "ftseek_us.db"
    target.write_bytes(b"consistent copy")
    assert _compress(target, tmp_path / "backup.log").returncode == 0
    result = _snapshot(tmp_path, 'stat() { return 1; }\n')
    assert result.returncode != 0 and "无法测量" in result.stdout
    assert not (tmp_path / "staged_args").exists()


def test_snapshot_missing_daily_database_is_not_silent_success(tmp_path):
    _backup_dir(tmp_path)
    result = _snapshot(tmp_path)
    assert result.returncode != 0 and "当日 DB 备份缺失" in result.stdout
    assert not (tmp_path / "staged_args").exists()
