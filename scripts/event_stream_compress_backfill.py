#!/usr/bin/env python3
"""A3-E2 event_stream raw_artifact 存量回填压缩/解压 (2026-12-11, DEB-20261211 §3.1).

写侧已中央压缩 (store.encode_artifact); 本脚本处理存量窗内行:
  默认: 未压缩行 → z64:base64(zlib), 逐行 roundtrip + payload_hash 校验才 UPDATE
  --decompress: z64: 行 → 原文 (回滚), 同样逐行校验
行全保留 (raw_id dedup 基座不动); 只动 raw_artifact 列。幂等可重跑。
失败纪律: 校验不过的行跳过并计数 (不写坏数据); 异常 exit 1 + stderr。

用法:
  venv/bin/python scripts/event_stream_compress_backfill.py --dry-run
  venv/bin/python scripts/event_stream_compress_backfill.py
  venv/bin/python scripts/event_stream_compress_backfill.py --decompress
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
DB = REPO / "data" / "event_stream.db"
PREFIX = "z64:"


def _hash_ok(original: str, stored_hash: str) -> bool:
    if not stored_hash:
        return True  # 无哈希行只做 roundtrip 校验
    digest = hashlib.sha256(original.encode("utf-8")).hexdigest()
    if digest.startswith(stored_hash):
        return True
    # kimi 修复: 部分源对 bytes 哈希而 raw_artifact 是 response.text —
    # requests 非 UTF-8 回退 ISO-8859-1, 补 latin-1 编码校验防误跳
    try:
        return hashlib.sha256(original.encode("latin-1")).hexdigest().startswith(stored_hash)
    except UnicodeEncodeError:
        return False


def run(decompress: bool, dry_run: bool, limit: int, batch_size: int) -> dict:
    from app.event_stream.store import decode_artifact, encode_artifact

    conn = sqlite3.connect(str(DB), timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    if decompress:
        where = f"raw_artifact LIKE '{PREFIX}%' AND LENGTH(raw_artifact) > 0"
    else:
        where = f"raw_artifact NOT LIKE '{PREFIX}%' AND LENGTH(raw_artifact) > 0"
    total = conn.execute(f"SELECT COUNT(*) FROM raw_events WHERE {where}").fetchone()[0]
    out = {"mode": "decompress" if decompress else "compress", "dry_run": dry_run,
           "candidates": total, "converted": 0, "skipped_hash": 0, "skipped_roundtrip": 0,
           "skipped_noop": 0, "bytes_before": 0, "bytes_after": 0}
    done = 0
    last_id = ""
    while True:
        # keyset 分页: 校验失败被跳过的行仍匹配 WHERE, OFFSET/LIMIT 重取会死循环
        # kimi 修复: limit 精确到行 (原按批计数, limit=1 实转整批)
        fetch_n = min(batch_size, limit - done) if limit else batch_size
        if fetch_n <= 0:
            break
        rows = conn.execute(
            f"SELECT raw_id, raw_artifact, payload_hash FROM raw_events "
            f"WHERE {where} AND raw_id > ? ORDER BY raw_id LIMIT ?",
            (last_id, fetch_n)).fetchall()
        if not rows:
            break
        last_id = rows[-1][0]
        updates = []
        for raw_id, stored, phash in rows:
            out["bytes_before"] += len(stored)
            try:
                if decompress:
                    original = decode_artifact(stored)
                    new = original
                else:
                    original = stored
                    new = encode_artifact(stored)
                if new == stored:
                    # kimi 修复: kill-switch/已压缩 no-op 不得计 converted 不得 UPDATE
                    out["skipped_noop"] += 1
                    continue
                # roundtrip: 新值解码后必须 == 原文
                back = decode_artifact(new) if not decompress else new
                if back != original:
                    out["skipped_roundtrip"] += 1
                    continue
                if not _hash_ok(original, phash):
                    out["skipped_hash"] += 1
                    continue
            except Exception:
                out["skipped_roundtrip"] += 1
                continue
            out["bytes_after"] += len(new)
            updates.append((new, raw_id))
        if not dry_run and updates:
            conn.executemany("UPDATE raw_events SET raw_artifact=? WHERE raw_id=?", updates)
            conn.commit()
        out["converted"] += len(updates)
        done += len(rows)
        if limit and done >= limit:
            break
        if dry_run:
            break  # dry-run 只估首批, 不全量扫
    conn.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="event_stream raw_artifact 回填压缩/解压")
    ap.add_argument("--decompress", action="store_true", help="回滚: z64: 行还原原文")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="最多处理 N 行 (0=全量)")
    ap.add_argument("--batch-size", type=int, default=200)
    args = ap.parse_args()
    try:
        out = run(args.decompress, args.dry_run, args.limit, args.batch_size)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception:
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())