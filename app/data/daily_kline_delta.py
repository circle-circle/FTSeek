"""Daily-K v1 full snapshot + per-symbol delta publication metadata.

v1 always remains a complete, current snapshot for legacy readers.  Each write
also publishes changed-symbol shards and a parent→child manifest.  A process
that followed the previous baseline can fast-forward by reading only those
shards; restart, missed generations, or a legacy write falls back to full v1.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from urllib.parse import quote

_LOG = logging.getLogger(__name__)
_VERSION = 1


def enabled() -> bool:
    return os.environ.get("DAILY_KLINE_DELTA_SIDECAR", "1") != "0"


def _dir(v1_path: str) -> Path:
    return Path(v1_path + ".delta")


def _manifest_path(v1_path: str) -> Path:
    return _dir(v1_path) / "manifest.json"


def _entry_bytes(entry: dict) -> bytes:
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f"{path.name}.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _write_manifest(v1_path: str, manifest: dict) -> dict:
    path = _manifest_path(v1_path)
    _atomic_write(path, json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return {
        "base_mtime_ns": manifest["base"]["mtime_ns"],
        "parent_base_mtime_ns": manifest.get("parent_base_mtime_ns"),
        "generation": manifest["generation"],
        "manifest_mtime_ns": path.stat().st_mtime_ns,
    }


def current_manifest(v1_path: str) -> dict | None:
    """Return a valid manifest only while its v1 base is current."""
    try:
        base_mtime = os.stat(v1_path).st_mtime_ns
        manifest = json.loads(_manifest_path(v1_path).read_text(encoding="utf-8"))
        if manifest.get("version") != _VERSION:
            return None
        if int(manifest["base"]["mtime_ns"]) != int(base_mtime):
            return None
        if not isinstance(manifest.get("symbols"), dict):
            return None
        if not isinstance(manifest.get("generation"), int) or manifest["generation"] < 1:
            return None
        return manifest
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def publish(v1_path: str, previous_manifest: dict | None, merged: dict) -> dict:
    """Publish changed shards then parent→child manifest after v1 was replaced."""
    root = _dir(v1_path)
    root.mkdir(parents=True, exist_ok=True)
    previous_symbols = (previous_manifest or {}).get("symbols") or {}
    symbols = {}
    changed_hashes = {}
    for symbol, entry in merged.items():
        fetched_at = float(entry.get("fetched_at") or 0.0)
        symbols[symbol] = {"file": None, "fetched_at": fetched_at, "sha256": None}
        if previous_manifest is None:
            continue
        previous = previous_symbols.get(symbol)
        if not previous:
            previous = {}
        previous_ts = float(previous.get("fetched_at") or 0.0)
        if previous_ts > fetched_at:
            continue
        raw = _entry_bytes(entry)
        digest = _sha(raw)
        if previous_ts == fetched_at:
            if previous.get("file") is None:
                continue
            if previous.get("sha256") == digest:
                continue
        filename = quote(str(symbol), safe="") + ".json"
        _atomic_write(root / filename, raw)
        symbols[symbol] = {"file": filename, "fetched_at": fetched_at, "sha256": digest}
        changed_hashes[symbol] = digest

    raw_v1 = Path(v1_path).read_bytes()
    manifest = {
        "version": _VERSION,
        "generation": int((previous_manifest or {}).get("generation", 0)) + 1,
        "base": {"mtime_ns": os.stat(v1_path).st_mtime_ns, "sha256": _sha(raw_v1)},
        "parent_base_mtime_ns": (previous_manifest or {}).get("base", {}).get("mtime_ns"),
        "symbols": symbols,
        "created_at": time.time(),
    }
    status = _write_manifest(v1_path, manifest)
    return {**status, "changed": len(changed_hashes), "hashes": changed_hashes,
            "manifest": manifest}


def read_changed(v1_path: str, manifest: dict, known_hashes: dict) -> tuple[dict, dict, int]:
    """Read only new/changed shards; invalid shards remain pending for next probe."""
    entries = {}
    hashes = dict(known_hashes)
    parsed_bytes = 0
    root = _dir(v1_path)
    for symbol, meta in manifest["symbols"].items():
        try:
            filename_value = meta.get("file")
            if filename_value is None:
                continue  # unchanged v1 baseline entry
            digest = str(meta["sha256"])
            if known_hashes.get(symbol) == digest:
                continue
            filename = str(meta["file"])
            if Path(filename).name != filename:
                raise ValueError("delta shard path escapes sidecar")
            raw = (root / filename).read_bytes()
            if _sha(raw) != digest:
                raise ValueError("delta shard hash mismatch")
            entry = json.loads(raw)
            if not isinstance(entry, dict):
                raise ValueError("delta shard is not an object")
            entries[symbol] = entry
            hashes[symbol] = digest
            parsed_bytes += len(raw)
        except Exception as exc:
            _LOG.warning("[DailyKDelta] 分片读取失败，保留下轮重试 %s: %s", symbol, exc,
                         exc_info=True)
    return entries, hashes, parsed_bytes
