#!/bin/bash
# 2026-10-18 空跑治理: 延长时段退出 cron 的 ET 窗口闸。
#
# 原 crontab 为 `* * * * *` 直接起 Python: 实测 1,465 次/交易日中 895 次
# outside_extended_hours, 周末 1,440 次几乎全是空跑, 单次 Python 启动 ~0.76s。
# 本闸只做时间判定 (不替代脚本内 session/假日守卫):
#   - ET 交易日 04:00-20:05: 每分钟 (覆盖盘前/盘中/盘后守卫窗口)
#   - 其余时段 + 周末 + 假日: 每 5 分钟 (孤儿单/close_key 守卫仍持续)
# 窗口外每 5 分钟一次, 保留 INCIDENT-001/002 的守卫覆盖; 不改变脚本内任何判据。
#
# 2026-12-26 修复 (假日节拍): 原判只认 ET_DOW (只剩周末), 节假日被当工作日 —
#   2026-12-25 周五圣诞仍按 04:00-20:05 每分钟跑; 每轮起 Python 后 holiday_calendar
#   冷缓存要连 Futu 拉日历 (实测当日 ET 04:00-09:30 330 次 + ET 16:00-20:00 240 次
#   OpenQuoteContext 建连), 结果全是 `skip: outside_extended_hours`.
#   现非交易日 (周末 OR 假日) 统一走 5 分钟守卫节拍。
#   假日判定用 holiday_calendar.is_us_holiday (只读缓存/硬编码表, 不发网络), 结果按
#   ET 日期缓存一天 (避免每分钟起 Python 查一次); 判不出来 fail-open 按交易日 (旧节拍)。
#
# 回滚: git revert 本文件改动 (恢复 DOW>=6 单判)。
set -u

ET_NOW="${FTSEEK_ET_NOW_OVERRIDE:-$(TZ=America/New_York date +%H%M)}"
ET_DOW="${FTSEEK_ET_DOW_OVERRIDE:-$(TZ=America/New_York date +%u)}"
ET_DATE="${FTSEEK_ET_DATE_OVERRIDE:-$(TZ=America/New_York date +%F)}"

hhmm=$((10#$ET_NOW))
minute=$((hhmm % 100))

# ── 非交易日 (周末 OR 假日) 判定: 按 ET 日期缓存一天, 一日只起一次 Python ──
DAYTYPE_FILE="${FTSEEK_GATE_DAYTYPE_FILE:-/opt/ftseek/FTSeek-US/logs/.ext_exit_gate_daytype}"
daytype=""
[ -f "$DAYTYPE_FILE" ] && daytype="$(cat "$DAYTYPE_FILE" 2>/dev/null)"
if [ "${daytype%% *}" != "$ET_DATE" ]; then
    kind="TRADING"
    got="$(cd /opt/ftseek/FTSeek-US 2>/dev/null && PYTHONPATH=. venv/bin/python -c '
import sys
from datetime import date
from app.utils.holiday_calendar import get_holiday_calendar
d = date.fromisoformat(sys.argv[1])
print("NON_TRADING" if (d.weekday() >= 5 or get_holiday_calendar().is_us_holiday(d)) else "TRADING")
' "$ET_DATE" 2>/dev/null)"
    [ -n "$got" ] && kind="$got"
    daytype="$ET_DATE $kind"
    if [ "${FTSEEK_GATE_DRYRUN:-0}" != "1" ]; then
        # 原子落盘 (唯一 tmp + mv); 写失败不影响判定 (fail-open 已按 TRADING 走)
        if printf '%s\n' "$daytype" > "${DAYTYPE_FILE}.$$" 2>/dev/null; then
            mv -f "${DAYTYPE_FILE}.$$" "$DAYTYPE_FILE" 2>/dev/null || rm -f "${DAYTYPE_FILE}.$$" 2>/dev/null
        fi
    fi
fi

NON_TRADING=0
if [ "${daytype#* }" = "NON_TRADING" ] || [ "$ET_DOW" -ge 6 ]; then
    NON_TRADING=1
fi

run=0
if [ "$NON_TRADING" -eq 1 ]; then
    # 周末/假日: 只保留 5 分钟守卫节拍
    [ $((minute % 5)) -eq 0 ] && run=1
elif [ "$hhmm" -ge 400 ] && [ "$hhmm" -le 2005 ]; then
    # 交易日 04:00-20:05 ET: 每分钟 (含 RTH 守卫)
    run=1
else
    # 交易日隔夜: 5 分钟守卫节拍
    [ $((minute % 5)) -eq 0 ] && run=1
fi

if [ "${FTSEEK_GATE_DRYRUN:-0}" = "1" ]; then
    if [ "$run" -eq 1 ]; then echo RUN; else echo SKIP; fi
    exit 0
fi

if [ "$run" -eq 1 ]; then
    cd /opt/ftseek/FTSeek-US || exit 1
    exec /opt/ftseek/FTSeek-US/venv/bin/python \
        /opt/ftseek/FTSeek-US/scripts/extended_hours_exit_cron.py "$@"
fi
exit 0
