#!/usr/bin/env python3
"""early_dead 测试污染可逆隔离（默认 dry-run）。

只隔离与 tests/test_production_data_write_isolation 同判据的伪造行：
symbol in _TEST_SYMBOLS 或不是 US. 前缀。原件、污染行、有效行和 manifest 全部留档。
目标目录必须不存在；写生产文件前再次校验源哈希，防止覆盖并发新增证据。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "early_dead_signal_shadow.jsonl"
DEST = ROOT / "data" / "_quarantine" / "20261212_early_dead_empty_symbol"
_TEST_SYMBOLS = {"TEST", "US.TEST", "US.LOSS", "US.AUDIT", "ZZTEST_VWAPAB"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_bad(row: dict) -> bool:
    symbol = str(row.get("symbol"))
    return symbol in _TEST_SYMBOLS or not symbol.startswith("US.")


def _partition(data: bytes):
    valid, polluted = [], []
    for lineno, raw in enumerate(data.splitlines(keepends=True), 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError("row is not an object")
        except Exception as exc:
            raise ValueError(f"第 {lineno} 行不是有效 JSON，拒绝隔离: {exc}") from exc
        (polluted if _is_bad(row) else valid).append(raw)
    return valid, polluted


def run(source: Path, destination: Path, apply: bool = False) -> dict:
    original = source.read_bytes()
    valid, polluted = _partition(original)
    valid_bytes, polluted_bytes = b"".join(valid), b"".join(polluted)
    report = {
        "source": str(source), "quarantine_dir": str(destination), "apply": apply,
        "rows_total": len(valid) + len(polluted), "rows_valid": len(valid),
        "rows_polluted": len(polluted), "original_sha256": _sha256(original),
        "valid_sha256": _sha256(valid_bytes),
    }
    if not apply:
        return report
    if destination.exists():
        raise FileExistsError(f"隔离目录已存在，拒绝覆盖: {destination}")

    destination.mkdir(parents=True)
    (destination / "original.jsonl").write_bytes(original)
    (destination / "polluted_rows.jsonl").write_bytes(polluted_bytes)
    (destination / "valid_rows.jsonl").write_bytes(valid_bytes)
    # 备份后再核源文件：有并发 append/rewrite 时中止，绝不覆盖新证据。
    if _sha256(source.read_bytes()) != report["original_sha256"]:
        raise RuntimeError("源文件在隔离期间发生变化，已中止；生产文件未改写")

    mode = stat.S_IMODE(source.stat().st_mode)
    fd, tmp = tempfile.mkstemp(prefix=source.name + ".", dir=str(source.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(valid_bytes)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, source)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise

    current = source.read_bytes()
    if current != valid_bytes:
        if not current.startswith(valid_bytes):
            raise RuntimeError("写后校验失败：生产文件不是有效子集；原件在 quarantine")
        extra = current[len(valid_bytes):]
        # 写后追加只允许新的有效行；其它情况必须人工复核，不能静默吞掉。
        _partition(extra)
        for raw in extra.splitlines(keepends=True):
            if raw.strip() and _is_bad(json.loads(raw)):
                raise RuntimeError("写后发现新的污染行，须人工复核；原件在 quarantine")
        report["rows_valid_after_append"] = len(valid) + len(extra.splitlines())

    manifest = dict(report)
    manifest.update({
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "original_file": str(destination / "original.jsonl"),
        "polluted_file": str(destination / "polluted_rows.jsonl"),
        "valid_file": str(destination / "valid_rows.jsonl"),
        "production_file": str(source),
        "guard": "symbol in TEST_SYMBOLS or not symbol.startswith('US.')",
        "verification": "write hash + before-replace source hash + post-write valid-prefix/row validation",
    })
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--quarantine-dir", type=Path, default=DEST)
    parser.add_argument("--apply", action="store_true", help="实际隔离；默认 dry-run 零写入")
    args = parser.parse_args()
    report = run(args.source, args.quarantine_dir, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
