#!/usr/bin/env python3
"""FTSeek-US 每日告警汇总报告 (Daily Alert Summary Report)

运行时间:
  - 美股: 收盘后 1 小时 (ET 17:00 → CST 次日 05:00); 实跑由 Hermes cron
    `7a40dd7c9e94` (0 4 * * 2-6)「盘后综合复盘」的 Step 3 调起。

功能:
1. 汇总当日所有告警事件 (从 debouncer + 日志分析)
2. 生成 Markdown 格式报告
3. 同时推送到钉钉 + 飞书

港股段退役 (2026-09-11, DEB-20260910-logging §11.15):
  原报告含「### 🇭🇰 港股 (FTSeek)」一段, 其数据源是**仓外已停用项目**的两个文件:
    - `/opt/ftseek/FTSeek/logs/ftseek.log`  末行冻结在 2026-06-14 13:20:48 (89 天零写入)
    - `/opt/ftseek/FTSeek/data/ftseek.db`   signal_outcomes 最新 2026-06-01 / 共 26 行, open 持仓 0
  ⇒ 该段恒渲染「0 笔 | +0.00% | 0 只 | 0 错误 + 0 警告」, 是一个**永不变化的假绿灯**,
    且被 Hermes cron 的 LLM 读走转述进推送正文; 覆盖自检里那条「HK 日志源 1 个 (ftseek.log=0)」
    更像是在声称港股日志仍被监视。
  第二条污染: `sys.path.insert(1, HK_ROOT)` 把已停用仓库挂上导入路径, 而它有同名
  `app/ config/ scripts/` 包 ⇒ 任何 US 侧缺失的模块都会**静默从死仓解析**
  (`scripts/error_alert.py:112` 正是为躲这个副作用才自带 resolve_log_sources 同构实现)。
  退役口径: 只断**本脚本对 HK 文件的读取与渲染**。港股**手动交易**链
  (`app/web_dashboard/routes/hk_trade.py` + `hk_order_service.py`, 富途综合账户实盘直通,
  `app.py:363` 在册) 与 `app/shared/market_hours.py` 的 HK 相位**不在本批范围**, 一律未动。

Karpathy 原则:
- 纯读取, 不修改任何数据
- 独立脚本, 不修改热路径
- 失败不影响主系统 (bare except 保护)
"""

import os
import sys
import re
import math
import argparse
import gzip
import json
import sqlite3
import fcntl
import time
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict
from typing import List, Dict, Any, Tuple
from dotenv import load_dotenv

# ================== 路径配置 ==================
US_ROOT = Path("/opt/ftseek/FTSeek-US")

# 加载 US 环境变量 (DINGTALK/FEISHU webhooks)
load_dotenv(US_ROOT / ".env.us")

# 单一导入根: 只挂本仓。原第二根 `/opt/ftseek/FTSeek` 是港股段的共享模块回退,
# 随港股段一同退役 (死仓有同名 app/config/scripts 包 ⇒ 模块遮蔽面, 见文件头说明)。
sys.path.insert(0, str(US_ROOT))  # US only so app.observability resolves correctly

# 时区 SSOT — 统一使用 app.utils.timezone (必须在 sys.path.insert 之后)
from app.utils.timezone import now_et, now_cst, get_last_trade_date

# ================== 交易时段判断 ==================

def _get_edt_offset(dt: datetime) -> int:
    """判断 CST 日期是否处于美国夏令时 (EDT), 返回 ET→CST 偏移小时数
    
    EDT: 3月第二个周日 02:00 → 11月第一个周日 02:00
    EDT 时 ET→CST 偏移 = +4h; EST 时 = +5h
    """
    year = dt.year
    # 3月第二个周日
    d = datetime(year, 3, 8)
    while d.weekday() != 6:
        d += timedelta(days=1)
    dst_start = d  # ~Mar 8-14

    # 11月第一个周日
    d = datetime(year, 11, 1)
    while d.weekday() != 6:
        d += timedelta(days=1)
    dst_end = d  # ~Nov 1-7

    if dst_start <= dt < dst_end:
        return 4  # EDT: ET + 4 = CST
    return 5  # EST: ET + 5 = CST


def is_us_trading_hours(dt: datetime) -> bool:
    """判断 CST (UTC+8) 时间是否处于美股交易时段(从中国视角)
    
    美股交易会话在中国时间跨越午夜:
    - EDT (夏令时): 21:00-05:00 CST (盘前→收盘后)
    - EST (冬令时): 22:00-06:00 CST
    
    逻辑: 检查 CST 小时是否落在当日 evening 或次日 early morning 的交易窗口内。
    周末以 ET 交易日为准: Mon-Fri evening → 交易; Sat-Sun → 不交易。
    """
    offset = _get_edt_offset(dt)
    
    # 交易窗口: 当日 evening 开始, 次日 early morning 结束
    # EDT (offset=4): evening_start=21, morning_end=5  (04:05 ET + 12h CST buffer)
    # EST (offset=5): evening_start=22, morning_end=6  (04:05 ET + 13h CST buffer)
    evening_start = offset + 17   # EDT: 21, EST: 22
    morning_end = 1 + offset      # EDT: 5, EST: 6
    
    h = dt.hour
    wd = dt.weekday()  # Mon=0 ... Sun=6
    
    # Evening 部分 (21:00+ or 22:00+): 交易日是当天 (Mon-Fri)
    if h >= evening_start:
        if wd < 5:  # Mon-Fri evening
            return True
        return False  # Sat/Sun evening → 不交易
    
    # Early morning 部分 (00:00-05:00 or 00:00-06:00): 交易日是前一天
    if h < morning_end:
        if wd == 0:  # Monday morning → Sunday evening → 不交易
            return False
        if wd <= 5:  # Tue-Sat morning → Mon-Fri evening → 交易
            return True
        return False  # Sunday morning → Saturday evening → 不交易
    
    # 其他时间 (06:00-21:00) → 非交易
    return False


# ================== 噪音过滤 ==================

# 非交易时间的预期性消息 — 不算真正告警
_NOISE_PATTERNS = [
    "初始化",           # 启动消息
    "订阅完成",         # 正常订阅
    "退订完成",         # 正常退订
    "K 线数据不足 (0 条)",  # 非交易时间 K 线为空是预期
    "K线数据不足 (0 条)",   # 同上 (无空格版本)
    "LV3 K 线数据不足 (0 条)",
    "预热",             # 预热阶段
    "无 Watchlist",     # 空 watchlist
]


def _is_noise_alert(content: str, dt: datetime) -> bool:
    """判断是否为噪音告警 (非交易时间的预期消息)

    `market` 形参随港股段退役删除 (2026-09-11): 两个分支的过滤规则本就逐字相同,
    唯一差别是用哪套时段判定, 而本脚本现在只判美股。
    """
    # 非交易时间: 过滤预期性消息
    if not is_us_trading_hours(dt):
        for pat in _NOISE_PATTERNS:
            if pat in content:
                return True
    return False


# ================== 日志解析 ==================

def _open_log(path: str):
    """按扩展名打开日志档: .gz 走 gzip, 否则普通文本。单一真源, 两个读取点共用。

    2026-09-24 修 (静默丢数据): 此前两个读取点都用普通 `open()`, 而
    `resolve_log_sources` 会优先返回 `*-YYYYMMDD.gz`（logrotate compress 产物）
    ⇒ gz 档被当文本读, 二进制头解析不出任何时间戳行, **静默返回 0 条告警**,
    而诊断行只写「xxx.gz=0」, 读者无从判断是「窗外」还是「读不了」。
    影响面: 任何跨 ≥1 次轮转的窗口 (周报/补跑/晚跑) 会丢掉整段归档期的告警;
    日常 21:00→06:00 窗恰好只用未压缩的最近轮转档, 所以一直没暴露。
    """
    if path.endswith(".gz"):
        return gzip.open(path, "rt", errors="ignore")
    return open(path, "r", errors="ignore")


def parse_log_alerts(log_path: str, since: datetime, until: datetime = None) -> List[Dict]:
    """从日志文件中提取告警类事件 (美股单一市场)

    匹配的日志模式:
    - ERROR / WARNING / CRITICAL
    - 熔断 / 拦截 / 拒绝 / 失败
    
    改进:
    - 支持 until 截止边界, 防止跨日污染
    - 非交易时间的噪音消息自动过滤

    `market` 形参随港股段退役删除 (2026-09-11): 它只用于在 US/HK 两套时段判定间二选一,
    而 HK 数据源已断 ⇒ 留着就是一个只能传 "US" 的摆设形参。
    """
    alerts = []
    try:
        if not os.path.exists(log_path):
            return alerts

        with _open_log(log_path) as f:
            for line in f:
                # 只取目标日期范围内的行
                try:
                    ts_str = line[:19]
                    line_time = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                    if line_time < since:
                        continue
                    if until and line_time >= until:
                        break  # 超过截止时间, 日志是按时间排序的, 可以提前退出
                except (ValueError, IndexError):
                    continue

                # 提取告警
                level = "INFO"
                if "ERROR" in line or "CRITICAL" in line or "异常" in line:
                    level = "ERROR"
                elif "WARN" in line or "告警" in line or "拦截" in line or "拒绝" in line:
                    level = "WARN"
                elif "熔断" in line or "失败" in line:
                    level = "WARN"
                else:
                    continue

                # 截断过长行
                content = line.strip()
                if len(content) > 200:
                    content = content[:200] + "..."

                # 过滤非交易时间的噪音
                if _is_noise_alert(content, line_time):
                    continue

                alerts.append({
                    "market": "US",
                    "time": ts_str,
                    "level": level,
                    "content": content,
                    "is_trading_hours": is_us_trading_hours(line_time),
                })
    except Exception as e:
        print(f"[汇总报告] 解析 {log_path} 失败: {e}")

    return alerts


# ================== 日志轮转档覆盖 (2026-09-09) ==================

def resolve_log_sources(log_path: str, since: datetime, until: datetime) -> List[str]:
    """返回覆盖 [since, until) 的日志文件序列, 按时间升序 (轮转档在前, 当前档最后)。

    根因: /etc/logrotate.d/ftseek-us 用 daily + copytruncate + dateext(-%Y%m%d),
    轮转由 /etc/cron.daily/logrotate 触发, 近 7 个交易日实测落在 **03:12-03:48 CST**
    —— 正好在美股会话 (21:30-04:00 CST) 内部 ⇒ 只读当前档 logs/ftseek_us.log 会丢掉
    会话前 ~5.5 小时。实证: 9/8 chase_cap拦截 轮转档 145 条 / 当前档 3 条, 汇总报
    「0 错误 + 6 警告」= 真相的 4%; 9/4 同病 (轮转档 142 条 WARNING|ERROR / 报告 2 条,
    且两条时间戳都是轮转后的 03:52)。

    copytruncate 语义: 轮转档 = 截断前的副本(内容至轮转时刻), 当前档 = 截断后继续写,
    两档内容不重叠 ⇒ 按日期升序拼接即完整时间线。dateext 用**轮转当日**日期命名
    (实测 ftseek_us.log-20260909 首行 2026-09-08 12:00 / 末行 2026-09-09 03:48),
    故候选日期取 since.date()..until.date() 全覆盖, 窗口外的档由 parse 的时间戳过滤兜掉。
    未轮转时 (cron.daily 晚于本脚本, 如 9/6-9/7 的 06:28/06:44) 候选档不存在 ⇒ 只返回当前档。
    """
    p = Path(log_path)
    sources: List[str] = []
    day = since.date()
    while day <= until.date():
        stamp = day.strftime("%Y%m%d")
        for cand in (p.parent / f"{p.name}-{stamp}.gz", p.parent / f"{p.name}-{stamp}"):
            if cand.exists():
                sources.append(str(cand))
                break
        day += timedelta(days=1)
    if p.exists():
        sources.append(str(p))
    return sources


def _file_time_range(path: str) -> Tuple[str, str]:
    """读日志档**自身**的首/末时间戳 (gzip 感知)。观测用, 不参与判级。

    2026-09-24 增: 覆盖诊断此前只报「逐档条数」, 一个**完全在窗外的档**会被读成
    「该档 0 条 ⇒ 归档文件无告警 ⇒ 覆盖不全」的假告警 —— 9/23 报告实证:
    ftseek_us.log-20260923.gz 自身范围 09-22 03:29→09-23 03:26, 而窗口是 09-23 21:00→09-24 06:00,
    两者**根本不相交**, 0 条是必然、不是缺口。同时「告警跨度」是告警时间戳的 min/max,
    也不等于档的覆盖范围, 二者混读会继续误判。故此处把档自身范围与窗内/窗外属性一并读出。
    返回 (首, 末) 原始字符串; 解析不到返回 ("", "")。
    """
    import re as _re
    pat = _re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
    first = last = ""
    try:
        with _open_log(path) as fh:
            for line in fh:
                m = pat.match(line)
                if m:
                    if not first:
                        first = m.group(1)
                    last = m.group(1)
    except OSError:
        return "", ""
    return first, last


def _to_dt(s: str):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def parse_log_alerts_window(log_path: str, since: datetime,
                            until: datetime = None) -> Tuple[List[Dict], List[str]]:
    """跨轮转档解析一个会话窗的告警; 返回 (告警列表, 覆盖诊断行)。

    只读, 不改 parse_log_alerts 的判级/噪音过滤逻辑 (单一真源, 逐档复用)。
    跨档按 (time, level, content) 去重: copytruncate 本身不重叠, 此举只防
    「本脚本运行途中正好轮转」的读写竞态把同一行计两次。
    覆盖诊断行随 stdout 落盘 ⇒ 盲区若复发 (只剩当前档 / 覆盖起点远晚于 since)
    在读数上直接可见, 不靠人事后对账。
    同一批诊断行还由 main() 传进 build_summary_report(log_coverage=…) 渲染到
    **推送正文的总结区** (紧邻「✅ 盘中系统运行正常」那句) —— 只进 stdout 的话,
    读者看到的推送正文里那句「无异常告警」仍可能在覆盖不全时说谎 (9/8 实证)。
    纯观测行, 不进任何判据、不改判级。

    2026-09-24 增: 逐档补报**档自身时间范围**与「窗内/窗外」属性, 并给出**盲区定论**
    (窗内档最早起点是否 ≤ 窗起) —— 直接把「某档 0 条」与「真盲区」区分开, 让读者/LLM
    不必自己推断 (9/23 报告据「归档档 0 条」写了一条假告警, 见 _file_time_range docstring)。
    """
    sources = resolve_log_sources(log_path, since, until or (since + timedelta(days=1)))
    alerts: List[Dict] = []
    seen = set()
    per_source: List[str] = []
    in_window_starts: List[datetime] = []
    for src in sources:
        got = parse_log_alerts(src, since, until)
        added = 0
        for a in got:
            key = (a["time"], a["level"], a["content"])
            if key in seen:
                continue
            seen.add(key)
            alerts.append(a)
            added += 1
        f, l = _file_time_range(src)
        df, dl = _to_dt(f), _to_dt(l)
        inside = bool(df and dl and df < until and dl >= since)
        if inside and df:
            in_window_starts.append(df)
        tag = "" if inside else f"[窗外 {f[5:16] or '?'}→{l[5:16] or '?'}]"
        if inside and not added:
            tag = f"[窗内无告警 {f[5:16]}→{l[5:16]}]"
        per_source.append(f"{Path(src).name}={added}{tag}")
    alerts.sort(key=lambda a: a["time"])
    span = f"{alerts[0]['time'][11:19]}→{alerts[-1]['time'][11:19]}" if alerts else "无告警"
    # 盲区定论: 窗内档最早起点必须 ≤ 窗起 (容差 5min: copytruncate 轮转瞬间的空隙)
    if in_window_starts:
        earliest = min(in_window_starts)
        if earliest <= since + timedelta(minutes=5):
            verdict = f"窗内档 {len(in_window_starts)} 个, 最早档起 {earliest.strftime('%m-%d %H:%M')} ≤ 窗起 ⇒ 无盲区"
        else:
            verdict = (f"⚠️ 覆盖盲区: 窗内档最早起点 {earliest.strftime('%m-%d %H:%M')} "
                       f"晚于窗起 {since.strftime('%m-%d %H:%M')} (缺口 "
                       f"{(earliest - since).total_seconds() / 3600:.1f}h)")
    else:
        verdict = "⚠️ 覆盖盲区: 窗口内无任何日志档"
    diag = (f"US 日志源 {len(sources)} 个 ({', '.join(per_source) or '无'}) "
            f"| 告警时间跨度(非覆盖) {span} | 窗 {since.strftime('%m-%d %H:%M')}→"
            f"{(until or since).strftime('%m-%d %H:%M')} | {verdict}")
    return alerts, [diag]


# ================== 交易数据汇总 ==================

def get_us_trade_summary(trade_date: str) -> Dict:
    """获取美股当日交易数据；全平与未平仓部分减仓分账，未知净额不用毛额顶替。"""
    summary = {"trades": 0, "pnl": 0.0, "positions": 0, "errors": 0}
    conn = None
    try:
        from app.review.net_basis import resolve_net_pnl, summarize_open_partial_reductions

        db_path = US_ROOT / "data" / "ftseek_us.db"
        if not db_path.exists():
            return summary
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        # 归集日=出场 ET 日。净额统一 resolve_net_pnl：已知净保留；毛费双已知回算；
        # 其余保持未知，不再 COALESCE 成毛额。部分减仓按 events[].date_et 归集，
        # 且只取仍未全平交易；全平后的最终账本已合并这些腿，禁止双算。
        closed = [dict(row) for row in conn.execute(
            "SELECT realized_pnl,pnl_net,fees_est FROM trade_records "
            "WHERE substr(exit_time, 1, 10) = ? AND exit_price > 0",
            (trade_date,),
        ).fetchall()]
        open_rows = [dict(row) for row in conn.execute(
            "SELECT exit_time,exit_price,metadata_json FROM trade_records "
            "WHERE (exit_time IS NULL OR exit_time = '') AND (exit_price IS NULL OR exit_price <= 0)"
        ).fetchall()]
        nets = [resolve_net_pnl(row) for row in closed]
        known_nets = [value for value in nets if value is not None]
        partial = summarize_open_partial_reductions(open_rows, trade_date)
        closed_net = math.fsum(known_nets)
        summary.update({
            "trades": len(closed),
            "closed_net": round(closed_net, 2),
            "partial_net": round(partial["net"], 2),
            "partial_reductions": partial["event_n"],
            "pnl": round(closed_net + partial["net"], 2),
            "net_unknown": sum(value is None for value in nets) + partial["net_unknown_n"]
                           + partial["metadata_errors"],
        })
        row2 = conn.execute("SELECT COUNT(*) FROM open_positions WHERE is_filled = 1").fetchone()
        summary["positions"] = row2[0]
    except Exception as e:
        print(f"[汇总报告] US 交易数据获取失败: {e}")
        summary["errors"] = 1
    finally:
        if conn is not None:
            conn.close()
    return summary


# ================== 账户权益对账 (观测层, 不进任何判据) ==================
# 背景 (2026-08-29 用户拷问"富途显示今日盈亏5百多, 与你统计 −338.76 有出入"):
#   日报值是"机器人当日已了结净额", 富途 App 是"账户全口径" — 后者含未平仓仓的当日
#   市值变动, 且富途模拟盘的 pl_val/today_pl_val 是**毛额** (NTES 富途 6.24 == 我方毛利,
#   我方净额 1.84)。两数本就不该相等, 但差异必须每晚摊开而不是等人问。
# 桥接恒等式: 权益变动 C ≈ 当日权益归属毛额 G + 未平仓当日市值变动 U
#   G 对当日开平=生命周期 realized_pnl；对跨日全平=生命周期毛额−昨收前 carry-in。
#   realized_net 仍保留出场日生命周期净额，两种口径并列、不得互相替换。
#   残差 R = C − (G + U) 的成分 = 富途实际费用 vs 我方 fees_est 模型 + 成交价 vs 撮合价
#   + U 按**调用时刻**读 (盘后重跑几小时后再跑, 券商侧已是盘后共价 → R 会真变大;
#   调度窗口恰在 16:00 ET, 该项≈0)。R 只在超容差时标 ⚠️ (观测, 不触发任何风控)。
# 关键纪律: 任一输入取不到 → verdict=not_judgeable 并写明原因, 严禁用 0 冒充"已对账"
#   (本日已三次踩到"只能报健康的守卫": journalctl 数 ERROR / /proc mtime / '/ ERROR ' 模式)。
EQUITY_RECON_TOLERANCE_USD = float(os.getenv("EQUITY_RECON_TOLERANCE_USD", "50"))
# 收盘样本容许偏移 15min — 只用作"没样本就报不可判"的守卫, 不是安全边际。近 20 个交易日
# 收盘后首样本 19 个都在 +35s 内 (唯一例外 8/20 重启段 +11min), 所以正常路径下这个宽度
# 不参与任何取值; 真出问题时 (采样断流/重启) 它把"静默拿一个错时刻的样本"换成 not_judgeable。
# 8/28 首次实测残差 $57.06 的来源已定位并修掉: 旧"取最接近 boundary 的样本"选中了收盘前
# 13.5s 的盘中共价 (见 _equity_at), 单项偏差 $40.75。改收盘印后同一交易日残差降到 $4~22
# (随读表时刻浮动 — U 是盘后实时字段: 16:41/16:49/16:59 三次读分别给 −300.17/−288.08/
#  −282.64, 对应残差 21.60/9.51/4.07; 调度恰在 16:00 ET, 取到的是收盘值)。
_EQUITY_SAMPLE_WINDOW_MIN = 15


def _cst_close_boundary(trade_date: str) -> str:
    """ET 收盘 16:00 → 服务器本地 (CST) 时间戳字符串.

    capital_state.last_update 落的是 CST naive ISO (带 'T'), 零填充 ⇒ 字符串序==时间序。
    注: 不可再 +1 天 —— 16:00 加 12/13h 本身就跨过 CST 午夜 (实测 8/28 16:00 ET →
    8/29 04:00 CST); 首版多算一天把边界推到未来, 判据立即退化成"样本缺失"。
    """
    et_dt = datetime.strptime(trade_date, "%Y-%m-%d").replace(hour=16)
    cst_dt = et_dt + timedelta(hours=8 + _get_edt_offset(et_dt))
    return cst_dt.strftime("%Y-%m-%dT%H:%M:%S")


def _prev_us_trade_date(trade_date: str) -> str:
    """前一交易日 (跳周末+假日; 复用离线 get_last_trade_date, 不触网).

    [RFC-171 §8 hotfix 2026-11-27] 与 §6/§7 同源缺陷: 原 `while d.weekday()>=5` 只跳
    周末 → 感恩节次日 11-27 的 prev=11-26 (休市) 收盘窗恒无样本 (休市日采样停摆, 实证
    11-26 全天 726 样本末条 22:53 CST=09:53 ET) → prev_close=None → 权益桥接恒
    not_judgeable。旧 docstring 理由「跳假日内权益不变, 取最近样本即正确前收」本意正是
    假日感知: 权益在休市日不变, 故真正前收=上一**交易日**收盘印 (11-25), 而非休市日
    (11-26, 无样本)。改用 timezone.get_last_trade_date (DEB-20260904 #135 已假日感知:
    离线 is_us_holiday, 周末→热缓存→硬编码 US_HOLIDAYS, 10 次防死循环, 不触网; 对 naive
    输入直接当 ET naive 不做 CST→ET 转换, 无跨日错位), 传 today-1 得严格上一交易日。
    **_equity_at「只取真实收盘印、窗内无样本即 None、不兜底盘中样本」纪律逐字不变** ——
    本修复只把查找边界从休市日 (恒无样本) 移到真上一交易日 (有真实收盘印), 不放宽采样窗。
    """
    from app.utils.timezone import get_last_trade_date
    d = datetime.strptime(trade_date, "%Y-%m-%d") - timedelta(days=1)
    return get_last_trade_date(d)


def _equity_at(conn, boundary_cst: str, trade_env=None):
    """取收盘后第一个权益样本 (收盘印) — boundary 起 +_EQUITY_SAMPLE_WINDOW_MIN 内, 无 → None.

    只取 boundary **之后**的样本: ET 收盘 16:00:00 的收盘价才是当日权益的定价基准, 边界前
    十几秒的样本还是盘中共价。实测 8/28 边界: 03:59:46 → 98377.696 与 04:00:17 → 98336.941
    相差 $40.75 — 旧实现"取最接近 boundary 的样本"会选中边界前那个, 偏差直接灌进残差。
    窗内无样本一律 None (→ not_judgeable), 不做"再往前找个最近的"兜底: 放宽到盘中样本
    量级的漂移远大于费用模型误差, 宁可报不可判也不给一个看着闭合、实则假数拼出来的桥。
    """
    window_end = (datetime.strptime(boundary_cst, "%Y-%m-%dT%H:%M:%S")
                  + timedelta(minutes=_EQUITY_SAMPLE_WINDOW_MIN)).strftime("%Y-%m-%dT%H:%M:%S")
    if trade_env is not None:
        has_history = conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='capital_state_history'"
        ).fetchone()
        if has_history:
            row = conn.execute(
                "SELECT current_equity FROM capital_state_history "
                "WHERE trade_env = ? AND snapshot_time >= ? AND snapshot_time <= ? "
                "ORDER BY snapshot_time, id LIMIT 1",
                (trade_env, boundary_cst, window_end),
            ).fetchone()
            return None if row is None else float(row[0])
    row = conn.execute(
        "SELECT last_update, current_equity FROM capital_state "
        "WHERE last_update >= ? AND last_update <= ? ORDER BY last_update LIMIT 1",
        (boundary_cst, window_end),
    ).fetchone()
    return None if row is None else float(row[1])


def _fetch_broker_open_mv_change():
    """只读拉富途持仓, 返回 (未平仓仓当日市值变动合计[毛], None) 或 (None, 不可判原因).

    qty==0 的行是"当日已平"的剩余列表项, 其 today_pl_val 属已实现部分, 已由 trade_records
    侧计入 G ⇒ 这里必须排除, 否则与 G 双计 (桥接会假闭合)。
    账户/环境解析与 scripts/live_reconcile_check.py::_broker_positions 同源 (含 8/11 教训:
    解析错环境 ⇒ 拿真实账户持仓补模拟盘账, 有仓日必假漂移), 故同样走 _read_env_file 实时读
    .env.us 而非 os.environ (cron 无 EnvironmentFile 也能工作), 并同样尊重
    ALLOW_REAL_TRADING 安全闸。今日盈亏 today_pl_val 为富途 App 同源字段 (毛额, 见上注)。
    """
    try:
        from futu import OpenSecTradeContext, TrdEnv, TrdMarket
    except Exception as e:
        return None, f"futu SDK 不可用 ({type(e).__name__})"
    ctx = None
    try:
        from app.core.trading_mode import _read_env_file
        account = _read_env_file("AUTO_TRADE_ACCOUNT", "sim").strip().lower()
        if account == "real" and _read_env_file("ALLOW_REAL_TRADING", "").strip().lower() != "true":
            account = "sim"  # 与 di_container/对账脚本一致的安全闸: 强制降级
        trd_env = TrdEnv.REAL if account == "real" else TrdEnv.SIMULATE
        acc_id = int(_read_env_file("REAL_ACCOUNT_ID" if account == "real" else "SIMULATE_ACCOUNT_ID", "0"))
        if not acc_id:
            return None, f"缺 {account} 账户 ID 配置"
        ctx = OpenSecTradeContext(
            filter_trdmarket=TrdMarket.US,
            host=_read_env_file("FUTU_OPEND_HOST", "127.0.0.1"),
            port=int(_read_env_file("FUTU_OPEND_PORT", "11111")),
            is_encrypt=False,
        )
        ret, pos = ctx.position_list_query(trd_env=trd_env, acc_id=acc_id)
        if ret != 0:
            return None, f"position_list_query 失败 (acc={acc_id} env={trd_env}): {pos}"
        total = 0.0
        for _, p in pos.iterrows():
            if abs(float(p.get("qty") or 0)) < 1e-9:
                continue  # 当日已平行 → 计入 G, 不在此双计
            v = p.get("today_pl_val")
            try:
                total += float(v)
            except (TypeError, ValueError):
                return None, f"{p.get('code')} today_pl_val 非数值 ({v!r}) → 拒绝部分求和"
        return round(total, 2), None
    except Exception as e:
        return None, f"券商查询异常 {type(e).__name__}: {e}"
    finally:
        try:
            if ctx is not None:
                ctx.close()
        except Exception:
            pass


def _daily_equity_gross(row: Dict, trade_date: str) -> tuple[float, float]:
    """返回 (当日权益归属毛额, 昨收前累计 carry-in)，单位均为 USD。

    跨日全平仓的 realized_pnl 是整个生命周期毛额，不能全记到退出日。
    carry-in = 此前减仓毛额 + 昨收剩余仓浮动毛额；prev_close 只接受退出时
    已落账的 metadata.exit_gap.prev_close，缺失即 fail-closed，不拿入场价冒充。
    """
    realized = float(row["realized_pnl"])
    entry_day = str(row.get("entry_time") or "")[:10]
    if not entry_day or entry_day == trade_date:
        return realized, 0.0
    if entry_day > trade_date:
        raise ValueError(f"跨日时间倒挂 (trade_id={row.get('id')}, entry={entry_day}, exit={trade_date})")
    try:
        meta = json.loads(row.get("metadata_json") or "{}")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"跨日持仓 metadata 不可读 (trade_id={row.get('id')})") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"跨日持仓 metadata 非对象 (trade_id={row.get('id')})")
    prev_close = (meta.get("exit_gap") or {}).get("prev_close")
    try:
        prev_close = float(prev_close)
        quantity = float(row.get("quantity"))
        entry_price = float(row.get("entry_price"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"跨日持仓缺昨收结转基准 (trade_id={row.get('id')})") from exc
    if (not all(math.isfinite(v) for v in (prev_close, quantity, entry_price))
            or min(prev_close, quantity, entry_price) <= 0):
        raise ValueError(f"跨日持仓缺昨收结转基准 (trade_id={row.get('id')})")
    direction = str(row.get("direction") or "").upper()
    if direction not in ("LONG", "SHORT", "BUY", "SELL_SHORT"):
        raise ValueError(f"跨日持仓方向未知 (trade_id={row.get('id')})")
    sign = 1.0 if direction in ("LONG", "BUY") else -1.0
    events = ((meta.get("overnight_gap_budget_canary") or {}).get("events") or [])
    prior_gross = 0.0
    prior_trim_qty = 0.0
    for event in events:
        day = str(event.get("date_et") or "")
        if not day:
            raise ValueError(f"跨日减仓事件缺 date_et (trade_id={row.get('id')})")
        if day >= trade_date:
            continue
        try:
            gross = float(event["gross_pnl"])
            trim_qty = float(event["qty"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"跨日减仓事件数量/毛额缺失 (trade_id={row.get('id')})") from exc
        if not math.isfinite(gross) or not math.isfinite(trim_qty) or trim_qty <= 0:
            raise ValueError(f"跨日减仓事件数量/毛额非法 (trade_id={row.get('id')})")
        prior_gross += gross
        prior_trim_qty += trim_qty
    remaining_qty = quantity - prior_trim_qty
    if remaining_qty <= 0:
        raise ValueError(f"跨日减仓数量恒等异常 (trade_id={row.get('id')})")
    carry_in = prior_gross + sign * remaining_qty * (prev_close - entry_price)
    return realized - carry_in, carry_in


def get_us_equity_reconciliation(trade_date: str, db_path: Path = None, broker_fetch=None,
                                 session_date: str = None) -> Dict:
    """桥接当日: 权益变动 vs (已了结毛利 + 未平仓当日波动). 观测用, 失败即声明不可判."""
    out = {"verdict": "not_judgeable", "reason": None, "trade_date": trade_date,
           "realized_net": None, "realized_gross": None, "fees": None, "net_unknown": 0,
           "partial_reductions": 0, "partial_realized_gross": 0.0,
           "carry_in_pnl": 0.0, "gross_basis": "exit_day_lifecycle_legacy",
           "equity_change": None, "open_mv_change": None,
           "residual": None, "within_tolerance": None}
    # 会话守卫: 券商 today_pl_val 只描述"当前会话"的当日波动, 无法回填历史日 —— 拿今天的
    # 未平仓波动去补前天的账, 桥接会"闭合得更好看"而全是假的。回填场景一律不判。
    _sess = session_date or get_last_trade_date(now_et())
    if trade_date != _sess:
        out["reason"] = f"非当前会话 (券商当日波动只对 {_sess} 有效, 请求 {trade_date}) → 不判"
        return out
    db_path = Path(db_path) if db_path else US_ROOT / "data" / "ftseek_us.db"
    fetch = broker_fetch or _fetch_broker_open_mv_change
    conn = None
    try:
        if not db_path.exists():
            out["reason"] = f"库不可读 ({db_path.name})"
            return out
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        from app.review.net_basis import resolve_net_pnl, summarize_open_partial_reductions

        closed = [dict(row) for row in conn.execute(
            "SELECT id,symbol,direction,quantity,entry_time,entry_price,"
            "realized_pnl,pnl_net,fees_est,metadata_json FROM trade_records "
            "WHERE substr(exit_time, 1, 10) = ? AND exit_price > 0",
            (trade_date,),
        ).fetchall()]
        open_rows = [dict(row) for row in conn.execute(
            "SELECT exit_time,exit_price,metadata_json FROM trade_records "
            "WHERE (exit_time IS NULL OR exit_time = '') AND (exit_price IS NULL OR exit_price <= 0)"
        ).fetchall()]
        nets = [resolve_net_pnl(row) for row in closed]
        partial = summarize_open_partial_reductions(open_rows, trade_date)
        gross_missing = sum(row.get("realized_pnl") is None for row in closed)
        # 权益桥的 U=券商 today_pl_val 已包含原仓当日变动（含已减部分），
        # 因此 G 只加全平毛额；部分减仓仅进日报净额分账，不能再加进桥接 G。
        # G 是当日权益归属毛额，不改 realized_net 的出场日生命周期口径。
        # 跨日仓先扣昨收前 carry-in；缺 prev_close/减仓数量恒等时 fail-closed。
        gross_parts = [_daily_equity_gross(row, trade_date) for row in closed
                       if row.get("realized_pnl") is not None]
        gross = math.fsum(part[0] for part in gross_parts)
        carry_in = math.fsum(part[1] for part in gross_parts)
        fees = math.fsum(float(row["fees_est"]) for row in closed
                         if row.get("fees_est") is not None) + partial["fees"]
        net = math.fsum(value for value in nets if value is not None) + partial["net"]
        net_unknown = (sum(value is None for value in nets)
                       + partial["net_unknown_n"] + partial["metadata_errors"])
        out.update(realized_net=round(net, 2), realized_gross=round(gross, 2),
                   fees=round(fees, 2), net_unknown=net_unknown,
                   carry_in_pnl=round(carry_in, 6),
                   gross_basis=("daily_equity_attribution_with_carry_in" if carry_in
                                else "same_day_lifecycle"),
                   partial_reductions=partial["event_n"],
                   partial_realized_gross=round(partial["gross"], 2))
        if gross_missing:
            out["reason"] = f"全平毛额缺失 {gross_missing} 笔 → 不做权益桥"
            return out
        try:
            has_table = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='capital_state'").fetchone()[0]
        except Exception:
            has_table = 0
        if not has_table:
            out["reason"] = "capital_state 表不存在 → 权益侧无载体"
            return out
        # 账户归属守卫: 权益载体带 trade_env 标签 (CapitalSafety._save_state 写入), 券商侧
        # 则按 .env.us 解析账户。AUTO_TRADE_ACCOUNT 一旦翻 real 而库里仍有 sim 历史行,
        # 权益序列就是两个账户混在一起 — C 与 U 不同源, 桥接必然假闭合/假超差 (8/11 对账
        # 拿错账户的同一课)。多于一个 env → 不判, 不去猜哪个是"当前"。
        trade_envs = conn.execute(
            "SELECT trade_env FROM capital_state "
            "WHERE trade_env IS NOT NULL GROUP BY trade_env ORDER BY trade_env"
        ).fetchall()
        if not trade_envs:
            out["reason"] = "capital_state 无可判定 trade_env → 权益序列账户归属不明"
            return out
        if len(trade_envs) > 1:
            out["reason"] = "capital_state 含多个 trade_env → 权益序列跨账户, 不可归因"
            return out
        trade_env = trade_envs[0][0]
        # capital_state 已收敛为 1 行/env SSOT; 收盘桥接读 append-only 的
        # capital_state_history。无历史表的旧库仍回退到 legacy capital_state 时间序列。
        today_close = _equity_at(conn, _cst_close_boundary(trade_date), trade_env)
        prev_close = _equity_at(conn, _cst_close_boundary(_prev_us_trade_date(trade_date)), trade_env)
        if today_close is None or prev_close is None:
            miss = []
            if prev_close is None:
                # [RFC-171 §8] prev 已假日感知, 假日后前收=真上一交易日收盘印, 正常必命中;
                # 此分支现仅属真采样断流/重启 (历史实证 7/3 独立日观察日休市采样停摆末条
                # 22:44 CST)。reason 文案保留「休市/预期」措辞 (契约钉死), 非假日预期。
                miss.append("前收 (休市/采样停摆时属预期)")
            if today_close is None:
                miss.append("今收")
            out["reason"] = f"权益样本缺失 ({'/'.join(miss)}, 收盘后 {_EQUITY_SAMPLE_WINDOW_MIN}min 窗内无 capital_state)"
            return out
        equity_change = round(today_close - prev_close, 2)
        out["equity_change"] = equity_change
        open_mv, why = fetch()
        if open_mv is None:
            out["reason"] = f"未平仓当日波动不可得 ({why})"
            return out
        out["open_mv_change"] = open_mv
        residual = round(equity_change - (gross + open_mv), 2)
        out.update(residual=residual,
                   within_tolerance=abs(residual) <= EQUITY_RECON_TOLERANCE_USD,
                   verdict="ok")
        return out
    except Exception as e:
        # 检测器自身异常不得读成"已对账/无差异" (§6 规则5 同课)
        out["reason"] = f"对账异常 {type(e).__name__}: {e}"
        return out
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _format_equity_recon_line(r: Dict) -> str:
    if r.get("verdict") != "ok":
        return f"- **权益对账**: 不可判 — {r.get('reason')} (不以 0 冒充已对账)"
    flag = "" if r.get("within_tolerance") else f" ⚠️超容差 ${EQUITY_RECON_TOLERANCE_USD:.0f}"
    unknown = r.get("net_unknown") or 0
    if unknown:
        net_text = f"已实现可核净额 ${r['realized_net']:+.2f} | 净额待核 {unknown}"
    elif abs(r.get("carry_in_pnl") or 0) > 1e-9:
        net_text = (f"出场日生命周期净额 ${r['realized_net']:+.2f} | 估算费 ${r['fees']:.2f}"
                    "（与权益归属毛额不同口径）")
    elif r.get("partial_reductions"):
        net_text = f"含减仓已实现可核净额 ${r['realized_net']:+.2f}"
    else:
        net_text = f"日报净额 ${r['realized_net']:+.2f} = 毛利 − 费用 ${r['fees']:.2f}"
    carry_text = (f" | 已扣跨日结转 ${r['carry_in_pnl']:+.2f}"
                  if abs(r.get("carry_in_pnl") or 0) > 1e-9 else "")
    return (f"- **权益对账** (观测, 不进判据): 账户权益 ${r['equity_change']:+.2f} ≈ "
            f"权益归属毛额 ${r['realized_gross']:+.2f} + 未平仓当日 ${r['open_mv_change']:+.2f}"
            f" | 残差 ${r['residual']:+.2f}{flag}{carry_text} ({net_text})")


# ================== 告警防抖器状态 ==================

def get_debouncer_status() -> List[Dict]:
    """获取当前活跃的防抖告警 (内存态, 仅在进程运行时可用)"""
    try:
        from app.observability.alert_debouncer import AlertDebouncer
        # 尝试从运行的进程中获取 (通过共享文件或进程通信)
        # 简化方案: 读取最近日志中的观察记录
        return []
    except Exception:
        return []


# ================== 告警去重 ==================

# 日志行前缀 = 时间戳 + 0..n 个前置 [字段] (线程名等) + `[logger] LEVEL:` 正文。
# 此前 _normalize 与两处展示各自写死 `content[50:]` 剥前缀 —— 那个 50 只在 `[线程名]`
# 恰好 22 字符 (如 `[ThreadPoolExecutor-0_1]`) 时对齐; 实测四种真实格式里**三种被切坏**:
#   `[LLMStrategyLoop]`(15) → `ybook.pipeline] WARNING: …`  (logger 名残缺)
#   `[MainThread]`(10)      → `eduler_core] INFO: …`        (logger 名残缺)
#   无线程字段的旧格式        → `RNING: …`                   (连级别字符串都被拦腰截断)
# 9/10 夜日报 **8 条 bullet 全部畸形** (实测对照 data/reports/daily_alert_summary_2026-09-10.md):
#   7 条 logger 名被截断 (`ybook.pipeline]` / `ybook.intraday_reentry]` ⇒ 照着 grep 不到),
#   1 条只差左括号 (`app.data.finnhub_provider]`) —— 它正是唯一"碰巧对齐"的那种线程名;
# 且 _normalize 用同一切片当**去重键** ⇒ 同一模板换个线程名就裂成多组
# (与 §11.11「69 轮炸成 69 组」同一病族)。改为正则剥前缀, 键与展示同源同函数。
_LOG_PREFIX_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[,.]\d+)?\s+"          # 时间戳 (毫秒可选)
    r"(?:\[[^\]]*\]\s+)*?"                                             # 惰性吃掉 0..n 个前置字段
    r"(?=\[[^\]]*\]\s+(?:DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\s*:)"  # 停在 [logger] LEVEL: 之前
)


def _strip_log_prefix(content: str) -> str:
    """剥掉「时间戳 + 线程名」前缀, 返回 `[logger] LEVEL: 正文`。

    解析不出来 (traceback 续行 / 非标准格式) 就**原样返回** —— 宁可多显示, 不可少显示。
    刻意不保留线程名: 它若进归一化键, 同一模板会按线程名裂组。
    """
    m = _LOG_PREFIX_RE.match(content)
    return content[m.end():] if m else content


def _dedup_alerts(alerts: List[Dict]) -> List[Dict]:
    """将告警按归一化内容去重, 返回唯一告警 + 出现次数 + 首次时间
    
    归一化策略: 去掉时间戳和具体数值, 保留告警模板特征。
    例: "🚫 [仓位扫描] US.SNDK 占比 40.5% 超限..." 和 
         "🚫 [仓位扫描] US.SNDK 占比 38.2% 超限..." → 合并为一条
    """
    import re as _re
    
    def _normalize(content: str) -> str:
        """提取告警模板: 去掉百分比、金额、股数等变化数值"""
        s = _strip_log_prefix(content)  # 与展示逻辑同源同函数 (原 content[50:] 硬切片见上方注释)
        # 替换数字+单位 (40.5%, $12,769, 7/20.0股) 为占位符
        s = _re.sub(r'\d+\.?\d*%', 'N%', s)
        s = _re.sub(r'\$[\d,]+\.?\d*', '$N', s)
        s = _re.sub(r'\d+/\d+\.?\d*股', 'N/N股', s)
        # 2026-09-11 (DEB-20260910-logging §11.8-3): chase_cap 新增的 `同指令累计第69轮` 是
        #   "具体数值"但**不带 %/$/股 单位** ⇒ 上面三条归一不到它。不补这条, 同一模板的 69 轮
        #   会被拆成 69 组, 日报从 1 行炸成 69 行 —— 与本函数文档口径("去掉…具体数值,
        #   保留告警模板特征")一致, 属补齐而非改判据。
        s = _re.sub(r'第\s*\d+\s*轮', '第N轮', s)
        return s
    
    groups = {}  # normalized_key -> {level, content, first_time, count}
    for a in alerts:
        key = (a["level"], _normalize(a["content"]))
        if key not in groups:
            groups[key] = {
                "level": a["level"],
                "content": a["content"],
                "first_time": a["time"],
                "count": 1,
            }
        else:
            groups[key]["count"] += 1
    
    # 按出现次数降序
    result = sorted(groups.values(), key=lambda x: x["count"], reverse=True)
    return result


# ================== 报告生成 ==================

# 港股段退役后的口径声明 (2026-09-11, DEB-20260910-logging §11.15)。
# 刻意显式写进口径, 而不是让港股段"静默消失": 本报告由 Hermes cron `7a40dd7c9e94`
# 的 LLM 读走并转述进推送, 少了这句它会把"没有港股数据"读成"港股数据缺失", 反而
# 造出一条新的假告警 —— 那就等于把旧污染换成新污染。
_REPORT_SCOPE_NOTE = ("仅美股 (港股系统已于 2026-06-14 停用, 原港股段恒为零, "
                      "2026-09-11 随死数据源一同退役)")

def build_summary_report(
    us_alerts: List[Dict],
    us_summary: Dict,
    report_date: str,
    us_equity_recon: Dict = None,
    log_coverage: List[str] = None,
) -> str:
    """构建 Markdown 格式汇总报告 (美股单市场)
    
    区分盘中/非盘中告警, 非交易时段告警默认静默(仅展示盘中告警)。

    `hk_alerts` / `hk_summary` 两个形参与「### 🇭🇰 港股 (FTSeek)」整段于 2026-09-11 退役
    (DEB-20260910-logging §11.15): 数据源是已停用项目的冻结文件, 该段恒为零。
    """

    # 盘中告警 vs 非盘中
    us_trading = [a for a in us_alerts if a.get("is_trading_hours")]
    us_offhours = [a for a in us_alerts if not a.get("is_trading_hours")]

    # 统计 (仅计盘中告警)
    us_error = sum(1 for a in us_trading if a["level"] == "ERROR")
    us_warn = sum(1 for a in us_trading if a["level"] == "WARN")

    # 非盘中被过滤的数量
    us_offhours_count = len(us_offhours)

    _closed_net = float(us_summary.get('closed_net', us_summary.get('pnl', 0.0)) or 0.0)
    _trade_line = (f"- **交易**: {us_summary['trades']} 笔 | "
                   f"全平已知净额: ${_closed_net:+.2f}")
    if us_summary.get('partial_reductions'):
        _trade_line += (f" | 部分减仓已实现: ${float(us_summary.get('partial_net', 0.0)):+.2f}"
                        f" | 合计已实现可核: ${float(us_summary.get('pnl', 0.0)):+.2f}")
    if us_summary.get('net_unknown'):
        _trade_line += f" | 净额待核: {us_summary['net_unknown']}"

    lines = [
        f"## 📊 FTSeek 每日告警汇总 — {report_date}",
        "",
        "---",
        "",
        "### 🇺🇸 美股 (FTSeek-US)",
        "",
        _trade_line,
        f"- **持仓**: {us_summary['positions']} 只",
        f"- **盘中告警**: {us_error} 错误 + {us_warn} 警告 (共 {len(us_trading)} 条)",
    ]

    if us_equity_recon is not None:
        lines.append(_format_equity_recon_line(us_equity_recon))

    if us_offhours_count > 0:
        lines.append(f"- 🔇 非盘中静默: {us_offhours_count} 条 (已过滤)")

    # 美股盘中告警去重: 按内容归并, 展示唯一告警 + 出现次数
    if us_trading:
        lines.append("")
        lines.append("**盘中告警**:")
        _deduped = _dedup_alerts(us_trading)
        for item in _deduped[:8]:  # Top 8 unique
            emoji = "🔴" if item["level"] == "ERROR" else "🟡"
            count_suffix = f" (×{item['count']})" if item["count"] > 1 else ""
            lines.append(f"- {emoji} {item['first_time']} [{item['level']}] "
                         f"{_strip_log_prefix(item['content'])}{count_suffix}")

    # 总结 (港股段退役后 "全系统" == 美股; 变量名保留以维持本节口径可读)
    total_errors = us_error
    total_warns = us_warn
    total_offhours = us_offhours_count
    lines += [
        "",
        "---",
        "",
        "### 📋 总结",
        "",
        f"- ℹ️ 口径: {_REPORT_SCOPE_NOTE}",
        f"- 盘中告警: {total_errors} 错误 + {total_warns} 警告",
    ]

    if total_offhours > 0:
        lines.append(f"- 🔇 非盘中静默: {total_offhours} 条")

    if total_errors == 0 and total_warns == 0:
        lines.append("- ✅ 盘中系统运行正常，无异常告警")
    elif total_errors > 5:
        lines.append("- 🔴 盘中告警较多，建议排查")
    else:
        lines.append("- 🟡 盘中有少量告警，已观察")

    # 日志覆盖自检 (2026-09-09): 告警计数的可信度前提, 必须与计数同屏。
    # 纯观测, 不参与上面的判级 —— 判级改了就是改判据, 须另立案。
    if log_coverage:
        lines.append("")
        lines.append("**🗂 日志覆盖自检** (logrotate 跨档拼接; 档数=1 且跨度远短于窗口 ⇒ 覆盖不全, 上面的告警计数不可信):")
        for cover_line in log_coverage:
            lines.append(f"- {cover_line}")

    return "\n".join(lines)


# ================== 推送 ==================

def _push_to_channel(channel: str, title: str, content: str) -> bool:
    """经 Push Hub 向指定通道同步投递，失败不得改投另一通道。"""
    try:
        from app.push import get_push_hub, PushMessage, Level, Category
        from app.push.reporting import report_content_sha256

        fingerprint = report_content_sha256(f"{title}\n{content}")
        message = PushMessage(
            title=title,
            body=content,
            level=Level.NORMAL,
            category=Category.REVIEW_DAILY,
            dedup_key=f"daily_alert:{channel}:{fingerprint[:16]}",
        )
        return bool(get_push_hub().push(
            message, sync=True, target_channels=(channel,)))
    except Exception as e:
        print(f"[汇总报告] {channel} 推送异常: {type(e).__name__}: {e}")
        return False


def push_to_dingtalk(title: str, content: str) -> bool:
    """推送到钉钉（保留原调用入口，内部统一走 Hub）。"""
    return _push_to_channel("dingtalk", title, content)


def push_to_feishu(title: str, content: str) -> bool:
    """推送到飞书（保留原调用入口，内部统一走 Hub）。"""
    return _push_to_channel("feishu", title, content)


# ================== 主流程 ==================

def _last_us_trade_date(et_now: datetime) -> str:
    """获取最近一个美股交易日 — 代理到 app.utils.timezone.get_last_trade_date"""
    return get_last_trade_date(et_now)


def push_report(title: str, content: str, *, dingtalk: bool = True,
                feishu: bool = True):
    """推送汇总报告 (可逐通道关闭 — Hermes 场景避免同通道重复)。

    2026-10-18 推送治理 P0: Hermes job `7a40dd7c9e94` 的最终回复本身投递飞书,
    脚本内再推一次飞书 = 同通道双推。综合复盘 Step 3 改用 --no-feishu,
    只保留钉钉 (跨通道) + Hermes 飞书正文。
    """
    dt_ok = push_to_dingtalk(title, content) if dingtalk else False
    fs_ok = push_to_feishu(title, content) if feishu else False
    return dt_ok, fs_ok


def _delivery_succeeded(value) -> bool:
    """stale/conflict 都不是本次送达成功，不能打印假绿或返回 0。"""
    return value is True or value == "already"


def _delivery_status_label(value) -> str:
    if value == "already":
        return "already"
    if value in ("stale", "conflict"):
        return f"⏭️ {value}"
    return "✅" if _delivery_succeeded(value) else "❌"


def _push_report_versioned(title: str, content: str, *, report_date: str,
                           state_path: Path, dingtalk: bool = True,
                           feishu: bool = True, snapshot_seq: int = 0,
                           on_latest=None):
    """按业务内容版本投递；旧快照不得覆盖新快照，订正关系按通道判定。"""
    from app.push.reporting import report_content_sha256, versioned_report_text
    from app.utils.atomic_write import atomic_write_json

    content_sha256 = report_content_sha256(f"{title}\n{content}")
    snapshot_seq = int(snapshot_seq or time.time_ns())
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            try:
                state = json.loads(state_path.read_text(encoding="utf-8")) \
                    if state_path.exists() else {}
            except (OSError, ValueError):
                state = {}
            previous_sha256 = state.get("content_sha256")
            previous_seq = int(state.get("snapshot_seq") or 0)
            if previous_seq and snapshot_seq < previous_seq:
                return "stale", "stale", content_sha256
            if previous_seq and snapshot_seq == previous_seq and previous_sha256 != content_sha256:
                return "conflict", "conflict", content_sha256

            # 最近尝试版本与每通道最后成功版本必须分开：失败不能抹掉用户最后看到的内容。
            previous_delivery = state.get("delivery") or {}
            last_delivered = dict(state.get("last_delivered") or {})
            if not last_delivered and previous_sha256:
                for channel, row in previous_delivery.items():
                    if (row or {}).get("status") == "sent":
                        last_delivered[channel] = {
                            "content_sha256": previous_sha256,
                            "snapshot_seq": previous_seq,
                            "pushed_at": row.get("pushed_at"),
                        }
            if on_latest is not None:
                on_latest()
            delivery = previous_delivery if previous_sha256 == content_sha256 else {}
            seen_before = dict(last_delivered)
            results = {}
            for channel, enabled, sender in (
                ("dingtalk", dingtalk, push_to_dingtalk),
                ("feishu", feishu, push_to_feishu),
            ):
                if not enabled:
                    results[channel] = False
                    continue
                seen = last_delivered.get(channel) or {}
                if seen.get("content_sha256") == content_sha256:
                    results[channel] = "already"
                    delivery[channel] = {
                        "status": "sent",
                        "content_sha256": content_sha256,
                        "pushed_at": seen.get("pushed_at"),
                        "last_error": None,
                        "supersedes_sha256": None,
                    }
                    continue
                channel_supersedes = seen.get("content_sha256") or None
                versioned_title, versioned_content = versioned_report_text(
                    title, content, content_sha256, channel_supersedes)
                ok = bool(sender(versioned_title, versioned_content))
                results[channel] = ok
                delivery[channel] = {
                    "status": "sent" if ok else "failed",
                    "content_sha256": content_sha256,
                    "pushed_at": now_et().isoformat(timespec="seconds") if ok else None,
                    "last_error": None if ok else "channel returned false",
                    "supersedes_sha256": channel_supersedes,
                }
                if ok:
                    last_delivered[channel] = {
                        "content_sha256": content_sha256,
                        "snapshot_seq": snapshot_seq,
                        "pushed_at": delivery[channel]["pushed_at"],
                    }
            superseding = [row for row in seen_before.values()
                           if row.get("content_sha256") != content_sha256]
            superseded_by = max(superseding, key=lambda row: int(row.get("snapshot_seq") or 0)) \
                if superseding else None
            sent_times = [r.get("pushed_at") for r in last_delivered.values()
                          if r.get("pushed_at")]
            atomic_write_json(state_path, {
                "schema_version": "report_delivery/2",
                "report_date": report_date,
                "category": "REVIEW_DAILY",
                "content_sha256": content_sha256,
                "snapshot_seq": snapshot_seq,
                "supersedes_sha256": (
                    superseded_by.get("content_sha256") if superseded_by else None),
                "delivery": delivery,
                "last_delivered": last_delivered,
                "pushed_at": max(sent_times) if sent_times else None,
            })
            return results["dingtalk"], results["feishu"], content_sha256
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def main(push_dingtalk: bool = True, push_feishu: bool = True):
    """每日告警汇总报告主入口

    时区策略 (SSOT):
    ─────────────────────────────────────────────────────
    | 用途               | 时区基准            | 说明          |
    ├────────────────────┼────────────────────┼───────────────┤
    | 报告标题 & 文件名  | CST (Asia/Shanghai) | 用户日历视角  |
    | 日志扫描范围       | CST                 | 服务器本地时间 |
    | 美股交易数据查询   | ET (美东)           | DB 存储基准    |
    ─────────────────────────────────────────────────────

    美股交易日跨 CST 午夜:
    - 盘中 21:30 CST (Day N-1) → 04:00 CST (Day N)
    - 报告日期 = CST Day N, 扫描范围 = Day N-1 21:00 → Day N 06:00
    """

    # ── 时区统一: ET 交易日期为主, CST 为辅 ──
    snapshot_seq = time.time_ns()
    cst_now = now_cst()
    cst_date = cst_now.strftime("%Y-%m-%d")  # CST 日历日期 (仅用于文件名)

    et_now = now_et()
    us_trade_date = _last_us_trade_date(et_now)  # ET 最后交易日 (DB 查询 + 报告标题)

    # 报告标题用 US 交易日期 (核心数据源)
    report_date = us_trade_date

    # 日志扫描范围: 覆盖美股跨午夜的交易会话
    # since = US交易日前一天 21:00 CST (覆盖盘前)
    # until = US交易日 06:00 CST (覆盖盘后收尾)
    # US交易日对应的CST日期 = ET日期 + 1天 (因为跨午夜)
    report_dt = datetime.strptime(report_date, "%Y-%m-%d")
    cst_trade_day = report_dt + timedelta(days=1)  # ET周一交易 → CST周二凌晨
    since = report_dt.replace(hour=21, minute=0)  # US交易日 21:00 CST (盘前)
    until = cst_trade_day.replace(hour=6, minute=0)  # US交易日次日 06:00 CST (盘后收尾)

    print(f"[汇总报告] 生成 {report_date} 告警汇总...")
    print(f"  时区: CST={cst_now.strftime('%H:%M')} | ET={et_now.strftime('%H:%M')}")
    print(f"  US 交易日: {us_trade_date}")
    print(f"  扫描范围: {since} → {until}")

    # 1. 解析日志 (带截止边界 + 噪音过滤 + 跨轮转档覆盖, 2026-09-09)
    us_log = str(US_ROOT / "logs" / "ftseek_us.log")

    us_alerts, us_cover = parse_log_alerts_window(us_log, since, until)
    for line in us_cover:
        print(f"  [覆盖] {line}")

    # 分类统计: 盘中 vs 非盘中
    us_trading = [a for a in us_alerts if a.get("is_trading_hours")]
    us_offhours = [a for a in us_alerts if not a.get("is_trading_hours")]

    print(f"  US: {len(us_alerts)} 条 (盘中 {len(us_trading)}, 非盘中 {len(us_offhours)})")

    # 2. 交易数据 (US 用 ET 交易日)
    us_summary = get_us_trade_summary(us_trade_date)
    us_equity_recon = get_us_equity_reconciliation(us_trade_date)

    # 3. 构建报告
    report = build_summary_report(us_alerts, us_summary, report_date,
                                  us_equity_recon=us_equity_recon,
                                  log_coverage=us_cover)

    # 4. 先保存证据，再按内容版本推送。文件存在不代表已送达，回执独立记录。
    from app.push.reporting import report_content_sha256
    from app.utils.atomic_write import atomic_write_text

    output_dir = US_ROOT / "data" / "reports"
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / f"daily_alert_summary_{report_date}.md"
    title = f"📊 FTSeek 每日告警汇总 — {report_date}"
    content_sha256 = report_content_sha256(f"{title}\n{report}")
    versioned_path = output_dir / (
        f"daily_alert_summary_{report_date}_{content_sha256[:12]}.md")
    atomic_write_text(versioned_path, report)
    print(f"  本地版本证据: {versioned_path}")
    print(f"  内容版本: {content_sha256[:12]}")

    dt_ok = fs_ok = False
    if push_dingtalk or push_feishu:
        dt_ok, fs_ok, _ = _push_report_versioned(
            title, report,
            report_date=report_date,
            state_path=output_dir / f"daily_alert_summary_{report_date}.push.json",
            dingtalk=push_dingtalk,
            feishu=push_feishu,
            snapshot_seq=snapshot_seq,
            on_latest=lambda: atomic_write_text(report_path, report),
        )
    else:
        atomic_write_text(report_path, report)
        print("  [skip-push] 已关闭脚本内推送 (由调用方交付)")
    if push_dingtalk:
        print(f"  钉钉推送: {_delivery_status_label(dt_ok)}")
    if push_feishu:
        print(f"  飞书推送: {_delivery_status_label(fs_ok)}")

    return _delivery_succeeded(dt_ok) or _delivery_succeeded(fs_ok)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="每日告警汇总报告")
    ap.add_argument("--no-dingtalk", action="store_true", help="不推钉钉")
    ap.add_argument("--no-feishu", action="store_true",
                    help="不推飞书 (Hermes 最终回复已投递飞书时用)")
    ap.add_argument("--no-push", action="store_true", help="不推任何通道 (只落盘)")
    _a = ap.parse_args()
    success = main(
        push_dingtalk=not (_a.no_push or _a.no_dingtalk),
        push_feishu=not (_a.no_push or _a.no_feishu),
    )
    sys.exit(0 if success else 1)
