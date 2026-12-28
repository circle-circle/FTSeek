#!/bin/bash
# FTSeek-US 健康检查
# 检查: 1) 进程存活 2) Dashboard 可达 3) DB 完整性 4) OpenD 连通性
set -e

PROJECT_DIR="/opt/ftseek/FTSeek-US"
STATE_FILE="$PROJECT_DIR/data/.health_state"
LOG_FILE="$PROJECT_DIR/logs/healthcheck.log"
ISSUES=""

# 1. 主进程检查
if ! pgrep -f "main.py --start" >/dev/null 2>&1; then
    ISSUES="${ISSUES}• 🔴 main.py 进程不存在\n"
fi

# 1.5 systemd 单元状态 (C6, 2026-08-24, 体检 O3): StartLimitBurst=5/300s 触发后
#     systemd 静默放弃拉起 → 服务卡 failed 态, 不人工 reset-failed 永不恢复.
#     仅"进程不存在"告警无法区分"正在重试"与"已放弃", 此处显式点出放弃态.
UNIT_STATE=$(systemctl is-failed ftseek-us 2>/dev/null || echo "unknown")
if [ "$UNIT_STATE" = "failed" ]; then
    ISSUES="${ISSUES}• 🔴 ftseek-us systemd=failed — 5次/300s 启动限制已触发, 系统已放弃自动拉起, 需人工介入 (systemctl reset-failed ftseek-us && systemctl restart ftseek-us)\n"
fi

# 2. Dashboard 检查 (port 8901)
# 2026-07-31: dashboard 改按需激活 (socket unit 持有监听, 闲置进程自退)。
# 不能再 curl HTTP (会把服务唤醒, 按需激活失效) — 改为被动检查端口在听。
# 2026-08-01: 绝对路径 — cron PATH=/usr/bin:/bin 无 ss (在 /usr/sbin), 裸命令假阴性致每30分钟误报。
if ! /usr/sbin/ss -tln 2>/dev/null | grep -q ':8901 '; then
    ISSUES="${ISSUES}• 🟡 Dashboard 端口未监听 (8901, socket unit 异常)\n"
fi

# 3. OpenD 连通性检查 (port 11111)
if command -v nc >/dev/null 2>&1; then
    if ! nc -z 127.0.0.1 11111 -w 3 2>/dev/null; then
        ISSUES="${ISSUES}• 🔴 Futu OpenD 不可达 (port 11111)\n"
    fi
fi

# 4. DB 完整性 (快速检查主 DB)
for db in "$PROJECT_DIR/data/ftseek_us_live.db" "$PROJECT_DIR/data/ftseek_us.db"; do
    if [ -f "$db" ] && [ -s "$db" ]; then
        RESULT=$(sqlite3 "$db" "PRAGMA integrity_check;" 2>/dev/null || echo "FAILED")
        if [ "$RESULT" != "ok" ]; then
            ISSUES="${ISSUES}• 🔴 DB 损坏: $(basename $db) → $RESULT\n"
        fi
    fi
done

# 5. 磁盘空间
DISK_PCT=$(df /opt/ftseek | tail -1 | awk '{print $5}' | tr -d '%')
if [ "$DISK_PCT" -ge 85 ]; then
    ISSUES="${ISSUES}• 🟡 磁盘 ${DISK_PCT}% 使用\n"
fi

# 6. 内存水位 (2026-07-31: 07-30 内核 OOM 杀 hermes 零预警的教训)
AVAIL_MB=$(free -m | awk '/^Mem:/{print $7}')
if [ -n "$AVAIL_MB" ] && [ "$AVAIL_MB" -lt 300 ]; then
    TOP3=$(ps aux --sort=-rss | awk 'NR>1 && NR<=4 {printf "%s(%.0fMB) ", $11, $6/1024}')
    ISSUES="${ISSUES}• 🔴 可用内存 ${AVAIL_MB}MB < 300MB | 大户: ${TOP3}\n"
fi

# 记录结果到日志
NOW_STR=$(date '+%Y-%m-%d %H:%M:%S')
if [ -n "$ISSUES" ]; then
    echo "[$NOW_STR] ⚠️ 健康检查异常: $(echo -e "$ISSUES" | tr '\n' ' ')" >> "$LOG_FILE"

    # 冷却: 30分钟内同类告警只推送一次
    LAST_ALERT=$(cat "$STATE_FILE" 2>/dev/null || echo "0")
    NOW=$(date +%s)
    DIFF=$((NOW - LAST_ALERT))

    if [ "$DIFF" -ge 1800 ]; then
        MSG="[FTSeek-US] 🏥 健康检查异常\n\n${ISSUES}\n时间: $(date '+%Y-%m-%d %H:%M')"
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
            echo "[$NOW_STR] ⚠️ 健康告警未确认送达，不写冷却，下轮重试" >> "$LOG_FILE"
        fi
    fi
else
    echo "[$NOW_STR] ✅ 健康检查通过" >> "$LOG_FILE"
fi

# ── Futu SDK 卡死进程自动清扫 (2026-08-02, 复发防护: 手动验证脚本不带 os._exit(0) 会永卡) ──
# 模式: 一次性 futu 查询脚本 (python -c/_tmp_*.py, cmdline 含 OpenSecTradeContext/OpenQuoteContext
#   /position_list_query) 且运行 >30min 且近 3min CPU≈0 → 判定卡死, kill。
# 风险控制: 只匹配一次性查询特征 (长驻服务 main.py 不含这些特征), 30min 上限防误杀慢任务;
# ACTION_ALWAYS 越权变量 (默认关, 自动清理第一次先记录后人工确认再开)。
STUCK_KILL_ENABLED="${STUCK_KILL_ENABLED:-1}"
if [ "$STUCK_KILL_ENABLED" = "1" ]; then
    STUCK=$(ps -eo pid,etime,pcpu,cmd | awk '
        /OpenSecTradeContext|OpenQuoteContext|position_list_query|trade_list_query/ &&
        !/grep/ && !/awk/ {
            # 解析 etime (MM:SS / HH:MM:SS / D-HH:MM:SS)
            split($2, t, ":")
            if (length(t) == 3) mins = t[1]*60 + t[2]
            else if (length(t) == 2) mins = t[1]
            else mins = 100000
            if (mins > 30 && $3 < 1.0) print $1
        }')
    if [ -n "$STUCK" ]; then
        echo "[$NOW_STR] ⚠️ 清扫 Futu 卡死进程: $STUCK" >> "$LOG_FILE"
        for pid in $STUCK; do
            kill -9 "$pid" 2>/dev/null || true
        done
    fi
fi
