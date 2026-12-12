"""early_dead 可逆隔离：保留证据、原子写入与并发中止契约。"""
import json
from pathlib import Path

import pytest

from scripts.quarantine_early_dead_empty_symbols import run


def _lines():
    return (
        b'{"symbol":"","checkpoint":15}\n'
        b'{"symbol":"US.GS","checkpoint":15}\n'
        b'{"symbol":"US.TEST","checkpoint":30}\n'
        b'{"symbol":"US.MU","checkpoint":30}\n'
    )


def test_dry_run_has_no_writes(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_bytes(_lines())
    dest = tmp_path / "quarantine"
    report = run(source, dest, apply=False)
    assert report["rows_total"] == 4 and report["rows_valid"] == 2
    assert report["rows_polluted"] == 2 and not dest.exists()
    assert source.read_bytes() == _lines()


def test_apply_preserves_original_and_valid_rows(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_bytes(_lines())
    dest = tmp_path / "quarantine"
    report = run(source, dest, apply=True)
    assert source.read_bytes() == (
        b'{"symbol":"US.GS","checkpoint":15}\n{"symbol":"US.MU","checkpoint":30}\n'
    )
    assert (dest / "original.jsonl").read_bytes() == _lines()
    assert (dest / "polluted_rows.jsonl").read_bytes() == (
        b'{"symbol":"","checkpoint":15}\n{"symbol":"US.TEST","checkpoint":30}\n'
    )
    manifest = json.loads((dest / "manifest.json").read_text())
    assert manifest["original_sha256"] == report["original_sha256"]
    assert manifest["rows_valid"] == 2 and manifest["rows_polluted"] == 2


def test_invalid_json_aborts_before_any_write(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text("not-json\n")
    dest = tmp_path / "quarantine"
    with pytest.raises(ValueError, match="拒绝隔离"):
        run(source, dest, apply=True)
    assert not dest.exists() and source.read_text() == "not-json\n"


def test_existing_destination_never_overwritten(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_bytes(_lines())
    dest = tmp_path / "quarantine"
    dest.mkdir()
    (dest / "keep.txt").write_text("keep")
    with pytest.raises(FileExistsError):
        run(source, dest, apply=True)
    assert (dest / "keep.txt").read_text() == "keep"
    assert source.read_bytes() == _lines()
