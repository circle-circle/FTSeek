#!/bin/bash
# FTSeek-US 每日数据库备份
# 临时批次 → 完整性清单 → 原子替换；部分失败不得冒充完整备份。
set -e

PROJECT_DIR="/opt/ftseek/FTSeek-US"
DATA_DIR="$PROJECT_DIR/data"
DAY="$(date +%Y-%m-%d)"
BACKUP_DIR="$DATA_DIR/backups/.$DAY.partial.$$"
FINAL_BACKUP_DIR="$DATA_DIR/backups/$DAY"
STAGING_DIR="$BACKUP_DIR"
OLD_DIR="$DATA_DIR/backups/.$DAY.previous.$$"
LOG_FILE="$PROJECT_DIR/logs/db_backup.log"
BATCH_COMPLETE=0

mkdir -p "$STAGING_DIR"
cleanup() {
    rc=$?
    if [ "$BATCH_COMPLETE" -ne 1 ]; then
        rm -rf -- "$STAGING_DIR"
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup batch incomplete; previous complete backup preserved (rc=$rc)" >> "$LOG_FILE"
    fi
}
trap cleanup EXIT

EXPECTED_FILE="$STAGING_DIR/.expected.txt"
ACTUAL_FILE="$STAGING_DIR/.actual.txt"
: > "$EXPECTED_FILE"
: > "$ACTUAL_FILE"

shopt -s nullglob
for db in "$DATA_DIR"/*.db; do
    [ -f "$db" ] || continue
    [ -s "$db" ] || continue
    basename "$db" >> "$EXPECTED_FILE"
done
if [ ! -s "$EXPECTED_FILE" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup aborted: expected database set is empty" >> "$LOG_FILE"
    exit 1
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting DB backup batch → $STAGING_DIR" >> "$LOG_FILE"

# 备份所有非空 .db 文件
while IFS= read -r name; do
    db="$DATA_DIR/$name"
    target="$STAGING_DIR/$name"

    # 使用 sqlite3 .backup 确保一致性 (WAL-safe)
    if command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "$db" ".backup '$target'" 2>>"$LOG_FILE"
    else
        cp "$db" "$target"
    fi

    # 2026-10-18 减法批: event_stream.db 的 raw_events.raw_artifact 是整篇正文
    # (~257KB/行, 零仓内消费方), 但每日全量备份会把它复制 7 天 → 6GB 级放大。
    # 只对备份副本剥离 artifact, 保留 canonical_events/source_health/raw_id 行
    # (幂等 dedup 基座) — 真库不动。回滚: 删本块。
    if [ "$name" = "event_stream.db" ]; then
        if ! sqlite3 "$target" "UPDATE raw_events SET raw_artifact='' WHERE LENGTH(raw_artifact)>0;" 2>>"$LOG_FILE"; then
            echo "  ⚠️ event_stream raw_artifact strip failed; backup kept as-is" >> "$LOG_FILE"
        elif ! sqlite3 "$target" "VACUUM;" 2>>"$LOG_FILE"; then
            echo "  ⚠️ event_stream VACUUM failed; stripped copy kept" >> "$LOG_FILE"
        fi
    fi

    packed_tmp=$(mktemp "$BACKUP_DIR/.$name.gz.XXXXXX")
    if ! { gzip -n -c -- "$target" > "$packed_tmp" && gzip -t -- "$packed_tmp" &&
           mv -f -- "$packed_tmp" "$target.gz"; }; then
        rm -f -- "$packed_tmp"
        echo "  ERROR: $name compression failed; raw backup retained" >> "$LOG_FILE"
        exit 1
    fi

    size=$(stat -c%s "$target" 2>/dev/null || echo 0)
    if ! sqlite3 "$target" "PRAGMA integrity_check;" 2>>"$LOG_FILE" | grep -qx 'ok'; then
        echo "  ERROR: $name integrity_check failed; batch aborted" >> "$LOG_FILE"
        exit 1
    fi
    basename "$target" >> "$ACTUAL_FILE"
    echo "  ✅ $name → $(numfmt --to=iec $size)" >> "$LOG_FILE"
done < "$EXPECTED_FILE"

# 清单必须同时证明预期集合、实际集合、文件事实、应用版本和完成状态。
export STAGING_DIR EXPECTED_FILE ACTUAL_FILE PROJECT_DIR
"$PROJECT_DIR/venv/bin/python" -I - <<'PY'
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

root = Path(os.environ["STAGING_DIR"])
expected = Path(os.environ["EXPECTED_FILE"]).read_text().splitlines()
actual = Path(os.environ["ACTUAL_FILE"]).read_text().splitlines()
if sorted(expected) != sorted(actual) or not expected:
    raise SystemExit("backup expected/actual database set mismatch")
project = os.environ["PROJECT_DIR"]
try:
    version = subprocess.check_output(["git", "-C", project, "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(
        ["git", "-C", project, "status", "--porcelain", "--", "app/", "scripts/"], text=True).strip())
except (subprocess.CalledProcessError, OSError):
    version, dirty = "unknown", None
files = []
for name in sorted(actual):
    raw = root / name
    packed = root / f"{name}.gz"
    files.append({
        "name": name,
        "size": raw.stat().st_size,
        "gzip_size": packed.stat().st_size,
        "raw_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        "gzip_sha256": hashlib.sha256(packed.read_bytes()).hexdigest(),
        "integrity_check": "ok",
    })
manifest = {
    "schema_version": 1,
    "batch_complete": True,
    "snapshot_time": datetime.now(timezone.utc).isoformat(),
    "app_version": version,
    "app_tree_dirty": dirty,
    "expected_databases": sorted(expected),
    "actual_databases": sorted(actual),
    "files": files,
}
(root / "manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

# 只有完整清单落盘后才替换上一份完整备份；替换失败则恢复旧目录。
if [ -d "$FINAL_BACKUP_DIR" ]; then
    mv -- "$FINAL_BACKUP_DIR" "$OLD_DIR"
fi
if mv -- "$STAGING_DIR" "$FINAL_BACKUP_DIR"; then
    [ ! -d "$OLD_DIR" ] || rm -rf -- "$OLD_DIR"
else
    [ ! -d "$OLD_DIR" ] || mv -- "$OLD_DIR" "$FINAL_BACKUP_DIR"
    exit 1
fi
BATCH_COMPLETE=1

# 清理 7 天前的备份
find "$DATA_DIR/backups/" -maxdepth 1 -type d -mtime +7 -exec rm -rf {} + 2>/dev/null

# 清理 30 天前的散文件 (手动一次性 .bak/.tar.gz 归档也纳入, 防止永久堆积)
find "$DATA_DIR/backups/" -maxdepth 1 -type f -mtime +30 -exec rm -f {} + 2>/dev/null

# 统计
total_size=$(du -sh "$FINAL_BACKUP_DIR" 2>/dev/null | cut -f1)
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup complete with manifest: $total_size" >> "$LOG_FILE"
echo "---" >> "$LOG_FILE"
