#!/bin/bash
# FTSeek-US 业务心跳推送壳 (2026-08-24, 复查A6②)
# 调 scripts/business_heartbeat.py 判"交易日盘中指令数=0", 非空输出=异常 →
# 记日志 + 30min 冷却 + 钉钉推送。镜像 health_check.sh 同款模式。
# crontab (宽 CST 窗口, ET 窗口由 py 脚本自判, DST 免改):
#   */30 21-23 * * 1-5 /bin/bash /opt/ftseek/FTSeek-US/scripts/business_heartbeat.sh 2>/dev/null
#   */30 0-5  * * 2-6 /bin/bash /opt/ftseek/FTSeek-US/scripts/business_heartbeat.sh 2>/dev/null

PROJECT_DIR="/opt/ftseek/FTSeek-US"
STATE_FILE="$PROJECT_DIR/data/.heartbeat_state"
LOG_FILE="$PROJECT_DIR/logs/healthcheck.log"

OUT=$("$PROJECT_DIR/venv/bin/python3" "$PROJECT_DIR/scripts/business_heartbeat.py" 2>&1)
RC=$?

if [ "$RC" -ne 0 ] && [ -n "$OUT" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ⚠️ 业务心跳异常: $(echo "$OUT" | head -1)" >> "$LOG_FILE"

    # 冷却: 30 分钟内只推送一次 (与 health_check 共用节奏)
    LAST_ALERT=$(cat "$STATE_FILE" 2>/dev/null || echo "0")
    NOW=$(date +%s)
    DIFF=$((NOW - LAST_ALERT))

    if [ "$DIFF" -ge 1800 ]; then
        MSG="[FTSeek-US] 💓 业务心跳告警\n\n$OUT\n时间: $(date '+%Y-%m-%d %H:%M')"
        export MSG="$(printf '%b' "$MSG")"
        if PYTHONPATH="$PROJECT_DIR" "$PROJECT_DIR/venv/bin/python3" - <<'PY'
import os
from app.push import push_text_safe
from app.push.message import Category, Level
raise SystemExit(0 if push_text_safe(
    os.environ["MSG"], level=Level.HIGH, category=Category.HEALTH, sync=True) else 1)
PY
        then
            echo "$NOW" > "$STATE_FILE"
        else
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] ⚠️ 业务心跳未确认送达，不写冷却，下轮重试" >> "$LOG_FILE"
        fi
    fi
fi
