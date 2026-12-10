"""
FTSeek-US 复盘编排器 (Review Orchestrator v2.0 — 混合架构)

融合: 日/周/月复盘 + EOD辩论 + 记忆注入 + 统一推送 + 深度上下文

架构升级 (2026-05-05):
  - 统一入口: ReviewOrchestrator 协调所有复盘周期
  - 辩论集成: 每个周期都接入 DebatePlanner (CLI Agent + MemoryInjector)
  - 记忆闭环: 复盘结果 → Lessons DB + us.json
  - 统一推送: 标准化报告格式 (Feishu/DingTalk)
  - ★★★ 混合架构 (2026-05-05):
    - Phase 1: RichContextBuilder — 深度上下文 (历史交易/教训/日志/记忆/决策漏斗)
    - Phase 2: MultiModelDebateRunner — 3 模型并行 HTTP 辩论 (保留现有)
    - Phase 3: ValidationAgent — 辩论结论的代码/日志/DB 证据验证

设计原则:
  - 模块化: Collector / Analyst / Renderer / Notifier 四层分离
  - 低耦合: 纯 dict 数据协议, 不直接依赖实现细节
  - 零破坏: 保留现有 DailyReview/WeeklyReview/EODAttribution
  - 降级链: 辩论失败 → 纯统计报告 → 兜底报告
  - 渐进叠加: Phase 1 为 in-process Python, Phase 3 可升级为 delegate_task

Karpathy BEFORE 检查:
  1. 数据采集: 复用现有 DB 查询和 Review 模块 + 新增深度上下文
  2. 辩论注入: DebatePlanner.enrich_with_memory() + RichContextBuilder 提供上下文
  3. 输出格式: JSON dict + 文本报告 (向后兼容)
"""
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any

logger = logging.getLogger("ftseek_us.review.orchestrator")

# P2 修复 (2026-05-03): 路径通过环境变量可配置
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = os.getenv("FTSEEK_DB_PATH", str(PROJECT_ROOT / "data" / "ftseek_us.db"))
DECISIONS_DB = os.getenv("FTSEEK_DECISIONS_DB_PATH", str(PROJECT_ROOT / "data" / "decisions.db"))
MEMORY_FILE = os.getenv("FTSEEK_MEMORY_FILE", str(Path.home() / ".hermes" / "ftseek" / "memory" / "us.json"))


# =====================================================================
#  数据采集层 (Collector)
# =====================================================================

class ReviewDataCollector:
    """
    统一数据采集 — 从所有数据源收集复盘所需数据
    
    低耦合: 纯读取, 零副作用, 输出标准 dict
    """
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or DB_PATH
    
    def _query(self, sql: str, params: tuple = (), db_path: str = None) -> List[Dict]:
        target = db_path or self.db_path
        try:
            conn = sqlite3.connect(target)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.warning(f"[Collector] 查询失败 ({Path(target).name}): {e}")
            return []
    
    def collect_daily(self, date: str) -> Dict:
        """采集日级复盘数据 (P0 修复 2026-05-08: 添加 source_type 分类)
        P0 修复 (2026-07-07): JOIN playbook_instructions 注入 MFE/MAE/conditions/thesis，
        让 LLM 复盘能看到"信号方向正确率"而非只看到 pnl/exit_reason。
        """
        # JOIN trade_records + playbook_instructions
        # playbook_instructions 含 max_favorable_excursion/max_adverse_excursion/
        # conditions_json/thesis/matched_patterns_json/pattern_verdict/fwd_return_t1/t3/t5
        #
        # 2026-10-28 (DEB-20261028-observability-and-ssot-batch): 原按
        # `tr.decision_id = pi.decision_id` 关联。playbook_instructions 有 2,978 条
        # `decision_id=''` 的供给占位行 ⇒ 任一无 decision_id 的成交会与全部占位行做
        # 笛卡尔匹配。实测 2026-08–09 的 390 笔成交在当前 JOIN 下膨胀为 12,282 行
        # (31.5×)，复盘统计/LLM 上下文全部失真。
        # 修复: 权威锚 = trade_records.metadata_json.playbook_instruction_id (= pi.id);
        # 仅当该锚缺失/失效时，才回退到 **全表唯一且非空** 的 decision_id。
        # 两个分支都最多命中 1 行 ⇒ 每笔 trade_record 恒只产 1 行，禁止重新扇出。
        trades = self._query(
            """SELECT
                tr.*,
                pi.max_favorable_excursion  AS mfe,
                pi.max_adverse_excursion   AS mae,
                pi.mfe_analysis            AS mfe_analysis,
                pi.conditions_json         AS pb_conditions,
                pi.thesis                  AS pb_thesis,
                pi.matched_patterns_json   AS pb_patterns,
                pi.pattern_verdict         AS pb_pattern_verdict,
                pi.fwd_return_t1           AS fwd_t1,
                pi.fwd_return_t3           AS fwd_t3,
                pi.fwd_return_t5           AS fwd_t5,
                pi.confidence              AS pb_confidence,
                pi.market_regime           AS pb_market_regime,
                pi.vix_at_generation       AS pb_vix,
                pi.stop_loss               AS pb_stop_loss,
                pi.take_profit             AS pb_take_profit
               FROM trade_records tr
               LEFT JOIN playbook_instructions pi
                 ON pi.id = COALESCE(
                      -- ① 权威锚: metadata_json.playbook_instruction_id
                      (SELECT p1.id FROM playbook_instructions p1
                        WHERE p1.id = CAST(
                          CASE WHEN json_valid(tr.metadata_json)
                               THEN json_extract(tr.metadata_json,
                                                 '$.playbook_instruction_id')
                          END AS INTEGER)),
                      -- ② 回退: decision_id 非空且全表唯一 (多行即放弃, 不猜)
                      (SELECT MIN(p2.id) FROM playbook_instructions p2
                        WHERE p2.decision_id = tr.decision_id
                          AND p2.decision_id IS NOT NULL
                          AND p2.decision_id <> ''
                        GROUP BY p2.decision_id
                       HAVING COUNT(*) = 1)
                 )
               -- DEB-20260903 #131: 原仅按 trade_date(开仓日) 归集, 多日持仓在出场日
               -- 复盘不可见 — 补出场日匹配 (exit_time 为 ET ISO, substr 取前 10 字符避免
               -- SQLite date() 对带时区 ISO 转 UTC 造成日期错位)
               -- DEB-20260904 #213: 补 source 白名单 + 幽灵对账行排除 (NULL 保留式,
               -- 与 daily_review 主查询同口径) — 原无过滤, 幽灵冲销行/非 playbook
               -- 来源交易混入辩论上下文, 与 daily_review 同日数字对不上
               WHERE (tr.trade_date = ? OR substr(tr.exit_time, 1, 10) = ?)
                 AND tr.source_type IN ('PLAYBOOK_SIM', 'PLAYBOOK_LIVE')
                 AND (tr.exit_reason IS NULL OR tr.exit_reason != 'PHANTOM_RECONCILE_VOID')
               ORDER BY tr.created_at""",
            (date, date)
        )
        closed = [t for t in trades if t.get('exit_price') and t.get('exit_price') > 0]
        
        # P0 修复 (2026-05-08): 按来源分类统计
        by_source = {}
        for t in closed:
            src = t.get('source_type', 'MAIN_PIPELINE')
            if src not in by_source:
                by_source[src] = {'trades': 0, 'wins': 0, 'losses': 0, 'pnl': 0.0}
            by_source[src]['trades'] += 1
            # DEB-20260903 #131: 净口径 COALESCE(pnl_net, realized_pnl) —
            # 与同文件 :2012/:2137/:2208 净口径一致 (原 realized_pnl 毛额不一致)
            pnl = t.get('pnl_net') if t.get('pnl_net') is not None else (t.get('realized_pnl', 0) or 0)
            by_source[src]['pnl'] += pnl
            if pnl > 0:
                by_source[src]['wins'] += 1
            elif pnl < 0:
                by_source[src]['losses'] += 1
        
        # 计算胜率
        for src in by_source:
            s = by_source[src]
            s['win_rate'] = s['wins'] / s['trades'] if s['trades'] > 0 else 0
            s['avg_pnl'] = s['pnl'] / s['trades'] if s['trades'] > 0 else 0
        
        # 资金状态 (表名: capital_state, 字段: last_update)
        capital = self._query(
            "SELECT * FROM capital_state ORDER BY last_update DESC LIMIT 1"
        )
        capital_state = capital[0] if capital else {}
        
        # 决策漏斗 (2026-08-01: decisions.db 07-12 停写恒 0 → 改读 playbook_instructions, 与 daily_review 同源)
        total_decisions = 0
        try:
            result = self._query(
                "SELECT COUNT(*) as total FROM playbook_instructions WHERE date = ?",
                (date,)
            )
            total_decisions = result[0]['total'] if result else 0
        except (sqlite3.Error, KeyError, IndexError):
            pass
        
        return {
            "report_type": "daily",
            "date": date,
            "trades": trades,
            "closed_trades": closed,
            "by_source": by_source,  # P0 修复: 来源分类统计
            "capital_state": capital_state,
            "total_decisions": total_decisions,
        }
    
    def collect_weekly(self, week_start: str, week_end: str) -> Dict:
        """采集周级复盘数据"""
        # DEB-20260904 #214: 补出场日匹配 (同 #131 daily 修复, 原仅修 daily 漏修周/月) —
        # 跨日持仓进场日在周区间外、出场日在区间内时, 原口径该笔及其盈亏完全不可见
        trades = self._query(
            "SELECT * FROM trade_records "
            "WHERE trade_date BETWEEN ? AND ? "
            "OR substr(exit_time, 1, 10) BETWEEN ? AND ? "
            "ORDER BY trade_date",
            (week_start, week_end, week_start, week_end)
        )
        closed = [t for t in trades if t.get('exit_price') and t.get('exit_price') > 0]
        
        # 逐日分布
        # DEB-20260904 #214: 改出场日归集 + 净额口径 (同日复盘) — 原按进场日 + 毛额,
        # 与日复盘数字不可加总
        daily_counts = self._query(
            "SELECT substr(exit_time, 1, 10) as trade_date, COUNT(*) as cnt, "
            "SUM(COALESCE(pnl_net, realized_pnl)) as pnl "
            "FROM trade_records WHERE substr(exit_time, 1, 10) BETWEEN ? AND ? "
            "AND exit_price > 0 "
            "GROUP BY substr(exit_time, 1, 10) ORDER BY trade_date",
            (week_start, week_end)
        )
        
        return {
            "report_type": "weekly",
            "week_start": week_start,
            "week_end": week_end,
            "trades": trades,
            "closed_trades": closed,
            "daily_distribution": daily_counts,
        }
    
    def collect_monthly(self, year: int, month: int) -> Dict:
        """采集月级复盘数据"""
        start = f"{year}-{month:02d}-01"
        # P0 修复 (2026-05-03): 统一使用下月1日作为 < 边界, 防止12月31日数据丢失
        if month == 12:
            end = f"{year+1}-01-01"
        else:
            end = f"{year}-{month+1:02d}-01"
        
        # DEB-20260904 #214: 补出场日匹配 (同 #131 daily 修复) — 跨月持仓进场日在
        # 上月、出场日在本月时, 原仅按 trade_date 归集 → 月复盘完全看不到该笔
        trades = self._query(
            "SELECT * FROM trade_records "
            "WHERE (trade_date >= ? AND trade_date < ?) "
            "OR (substr(exit_time, 1, 10) >= ? AND substr(exit_time, 1, 10) < ?) "
            "ORDER BY trade_date",
            (start, end, start, end)
        )
        closed = [t for t in trades if t.get('exit_price') and t.get('exit_price') > 0]
        
        return {
            "report_type": "monthly",
            "year": year,
            "month": month,
            "trades": trades,
            "closed_trades": closed,
        }



# =====================================================================
#  深度上下文构建器 (RichContextBuilder) — Phase 1 of Hybrid Architecture
# =====================================================================

class RichContextBuilder:
    """
    构建辩论用的深度上下文 — 超越基础交易数据
    
    混合架构 Phase 1 (2026-05-05):
      - 历史交易模式 (30天趋势, 逐标的表现, 退出原因分布)
      - 活跃教训 (lessons DB 中高 impact_score 条目)
      - 近期异常 (日志 ERROR/WARNING 模式)
      - 记忆上下文 (us.json 中的 known_issues, strategy_adjustments)
      - 决策漏斗深度 (按方向/强度/共识分布)
      - 性能趋势 (逐日胜率/盈亏)
    
    这些上下文让多模型辩论能够:
      - 结合历史教训推理 (避免重复犯错)
      - 识别系统性模式 (而非孤立分析单笔交易)
      - 基于已知问题做假设验证
    """
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or DB_PATH
        self._lock = threading.Lock()
    
    def _query(self, sql: str, params: tuple = (), db_path: str = None) -> List[Dict]:
        target = db_path or self.db_path
        try:
            conn = sqlite3.connect(target)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.warning(f"[RichContext] 查询失败 ({Path(target).name}): {e}")
            return []
    
    def build(self, date: str = None) -> Dict:
        """
        构建完整的深度上下文
        
        Args:
            date: 复盘日期 (默认今天)
        
        Returns:
            {
                "historical_patterns": {...},      # 30天趋势
                "active_lessons": [...],           # 高影响教训
                "recent_anomalies": [...],         # 近期异常
                "memory_context": {...},           # 记忆关键数据
                "decision_funnel": {...},          # 决策漏斗深度
                "performance_trend": [...],        # 逐日表现
                "capital_trajectory": [...],       # 资金轨迹
            }
        """
        # 2026-07-28 修复 (CST 残留家族): datetime.now()=CST, ET 晚间跑会生成"明日"空数据
        #   复盘 (实锤 daily_review_2026-07-28.json 于 ET 07-27 生成) — 统一 ET 口径。
        from app.utils.timezone import now_et as _r_now_et
        target_date = date or _r_now_et().strftime("%Y-%m-%d")
        
        return {
            "historical_patterns": self._build_historical_patterns(target_date),
            "active_lessons": self._build_active_lessons(),
            "recent_anomalies": self._build_recent_anomalies(),
            "memory_context": self._build_memory_context(),
            "decision_funnel": self._build_decision_funnel(target_date),
            "performance_trend": self._build_performance_trend(target_date),
            "capital_trajectory": self._build_capital_trajectory(target_date),
        }
    
    def _build_historical_patterns(self, date: str) -> Dict:
        """构建 30 天历史交易模式"""
        # DEB-20260904 #215: 改净额 COALESCE(pnl_net, realized_pnl) + 出场日口径
        # (同文件 :117/:2012 已声明净/出场日口径) — 原毛额 realized_pnl + 进场日
        # trade_date, 毛赢净亏单在此计胜、collector 处计负, 辩论统计自相矛盾
        trades = self._query(
            "SELECT symbol, direction, realized_pnl, pnl_net, pnl_pct, exit_reason, "
            "signal_strength, strategy_id, holding_hours "
            "FROM trade_records WHERE exit_reason IS NOT NULL "
            "AND substr(exit_time, 1, 10) >= date(?, '-30 days') "
            "AND substr(exit_time, 1, 10) <= ? "
            "ORDER BY substr(exit_time, 1, 10) DESC",
            (date, date)
        )

        if not trades:
            return {"total_trades": 0, "message": "无历史数据"}

        # 净口径取值 (旧行无 pnl_net → 回退 realized_pnl)
        def _net(t):
            return t.get("pnl_net") if t.get("pnl_net") is not None else (t.get("realized_pnl") or 0)

        total = len(trades)
        wins = sum(1 for t in trades if _net(t) > 0)
        total_pnl = sum(_net(t) for t in trades)
        
        # 退出原因分布
        exit_reasons = {}
        for t in trades:
            reason = t.get("exit_reason") or "unknown"
            exit_reasons[reason] = exit_reasons.get(reason, 0) + 1
        
        # 逐标的表现
        symbol_stats = {}
        for t in trades:
            sym = t.get("symbol", "unknown")
            if sym not in symbol_stats:
                symbol_stats[sym] = {"trades": 0, "wins": 0, "pnl": 0}
            symbol_stats[sym]["trades"] += 1
            if _net(t) > 0:
                symbol_stats[sym]["wins"] += 1
            symbol_stats[sym]["pnl"] += _net(t)
        
        # 胜率最差的标的 (至少 3 笔交易)
        worst_symbols = sorted(
            [(k, v["pnl"], v["wins"]/v["trades"] if v["trades"] > 0 else 0, v["trades"])
             for k, v in symbol_stats.items() if v["trades"] >= 3],
            key=lambda x: x[1]
        )[:5]
        
        return {
            "period_days": 30,
            "total_trades": total,
            "wins": wins,
            "losses": total - wins,
            "win_rate": round(wins / total, 3) if total > 0 else 0,
            "total_pnl": round(total_pnl, 2),
            "exit_reasons": dict(sorted(exit_reasons.items(), key=lambda x: -x[1])[:10]),
            "worst_symbols": [
                {"symbol": s[0], "pnl": round(s[1], 2), "win_rate": round(s[2], 2), "trades": s[3]}
                for s in worst_symbols
            ],
            "best_symbols": [
                {"symbol": s[0], "pnl": round(s[1], 2), "win_rate": round(s[2], 2), "trades": s[3]}
                for s in sorted(
                    [(k, v["pnl"], v["wins"]/v["trades"] if v["trades"] > 0 else 0, v["trades"])
                     for k, v in symbol_stats.items() if v["trades"] >= 3],
                    key=lambda x: -x[1]
                )[:5]
            ],
        }
    
    def _build_active_lessons(self) -> List[Dict]:
        """提取活跃的高影响教训"""
        # 2026-07-27 (时区批同款扫尾): date('now')=UTC → ET 日期参数 (过期边界差 1 天)
        from app.utils.timezone import now_et
        lessons = self._query(
            "SELECT lesson_text, lesson_category, impact_score, confidence, "
            "symbols, expiry_date, validation_count "
            "FROM lessons WHERE status = 'active' "
            "AND (expiry_date = '' OR expiry_date >= ?) "
            "AND impact_score >= 0.5 "
            "ORDER BY impact_score DESC, confidence DESC "
            "LIMIT 15",
            (now_et().strftime("%Y-%m-%d"),)
        )
        return lessons
    
    def _build_recent_anomalies(self) -> Dict:
        """分析近期日志异常模式"""
        log_path = PROJECT_ROOT / "logs" / "ftseek_us.log"
        anomalies = {"errors": [], "warnings": [], "patterns": []}
        
        try:
            if log_path.exists():
                # 读取最近 2000 行日志
                with open(log_path, "r") as f:
                    lines = f.readlines()[-2000:]
                
                from app.utils.timezone import now_et as _lg_now_et
                today = _lg_now_et().strftime("%Y-%m-%d")  # 2026-07-28: CST→ET (日期切片口径)
                
                error_patterns = {}
                warning_patterns = {}
                
                for line in lines:
                    if not line.startswith(today):
                        continue
                    if "ERROR" in line or "CRITICAL" in line:
                        # 提取关键部分 (去掉时间戳和模块名)
                        key = line.split("] ", 1)[-1].strip()[:120] if "] " in line else line.strip()[:120]
                        error_patterns[key] = error_patterns.get(key, 0) + 1
                    elif "WARNING" in line:
                        key = line.split("] ", 1)[-1].strip()[:120] if "] " in line else line.strip()[:120]
                        warning_patterns[key] = warning_patterns.get(key, 0) + 1
                
                anomalies["errors"] = [
                    {"pattern": k, "count": v}
                    for k, v in sorted(error_patterns.items(), key=lambda x: -x[1])[:10]
                ]
                anomalies["warnings"] = [
                    {"pattern": k, "count": v}
                    for k, v in sorted(warning_patterns.items(), key=lambda x: -x[1])[:10]
                ]
                anomalies["summary"] = {
                    "total_errors": sum(error_patterns.values()),
                    "total_warnings": sum(warning_patterns.values()),
                    "unique_errors": len(error_patterns),
                    "unique_warnings": len(warning_patterns),
                }
        except Exception as e:
            logger.warning(f"[RichContext] 日志分析失败: {e}")
            anomalies["error"] = str(e)
        
        return anomalies
    
    def _build_memory_context(self) -> Dict:
        """提取记忆文件中的关键上下文"""
        try:
            with open(MEMORY_FILE, "r") as f:
                mem = json.load(f)
            
            return {
                "known_issues": [
                    {"id": i.get("id", ""), "summary": (i.get("summary", ""))[:150]}
                    for i in mem.get("known_issues", [])[:5]
                ],
                "strategy_adjustments": mem.get("strategy_adjustments", [])[:5],
                "core_principles": mem.get("core_principles", [])[:5],
                "performance": mem.get("performance", {}),
                "capital_state": mem.get("capital_state", {}),
            }
        except Exception as e:
            logger.warning(f"[RichContext] 记忆加载失败: {e}")
            return {"error": str(e)}
    
    def _build_decision_funnel(self, date: str) -> Dict:
        """构建决策漏斗深度分析
        2026-08-01: decisions.db 07-12 停写 → 改读 playbook_instructions。
        字段口径: direction/executed 分布 + confidence 分桶 (0-100 量纲)。
        """
        try:
            by_direction = self._query(
                "SELECT direction, "
                "  CASE WHEN COALESCE(executed, 0) = 1 AND NOT "
                "    (COALESCE(execution_price, 0) <= 0 "
                "     AND COALESCE(outcome, '') = 'already_held') "
                "  THEN 1 ELSE 0 END as executed, "
                "  COUNT(*) as cnt "
                "FROM playbook_instructions WHERE date = ? "
                "GROUP BY direction, executed ORDER BY cnt DESC",
                (date,)
            )
            
            by_confidence = self._query(
                "SELECT "
                "  CASE WHEN confidence >= 85 THEN 'high(>=85)' "
                "       WHEN confidence >= 70 THEN 'mid(70-85)' "
                "       ELSE 'low(<70)' END as conf_bucket, "
                "  COUNT(*) as cnt "
                "FROM playbook_instructions WHERE date = ? "
                "GROUP BY conf_bucket",
                (date,)
            )
            
            total = self._query(
                "SELECT COUNT(*) as total, "
                "SUM(CASE WHEN executed = 1 THEN 1 ELSE 0 END) as executed "
                "FROM playbook_instructions WHERE date = ?",
                (date,)
            )
            # 2026-11-03 台账口径: 幻影行 (broker 已有持仓 → 未下单) 从 "已执行" 剔除,
            #   与 db.count_executed_by_direction / get_summary_stats / Push 同口径。
            _phantom = self._query(
                "SELECT COUNT(*) as cnt FROM playbook_instructions "
                "WHERE date = ? AND COALESCE(executed, 0) = 1 "
                "AND COALESCE(execution_price, 0) <= 0 "
                "AND COALESCE(outcome, '') = 'already_held'",
                (date,)
            )
            
            t = total[0] if total else {}
            _phantom_cnt = int((_phantom[0] or {}).get("cnt") or 0) if _phantom else 0
            _executed_real = int(t.get("executed") or 0) - _phantom_cnt
            return {
                "source": "playbook_instructions",
                "total_decisions": t.get("total") or 0,
                "executed": max(_executed_real, 0),
                "by_direction_executed": by_direction,
                "by_confidence": by_confidence,
            }
        except Exception as e:
            logger.warning(f"[RichContext] 决策漏斗分析失败: {e}")
            return {"error": str(e)}
    
    def _build_performance_trend(self, date: str) -> List[Dict]:
        """构建逐日性能趋势 (最近 14 天)"""
        # DEB-20260904 #215: 改出场日归集 + 净额口径 (同文件已声明净/出场日口径) —
        # 原按进场日 trade_date 分组 + 毛额 realized_pnl, 与 collector/复盘净额对不上
        # A2 批0 点3 (2026-12-11, DEB-20261211-arch-batch §2.4/§7.4): era+A9 谓词。
        # 生产日参数零差 (120 个复盘日核验: 2026-10-02 起逐值全等); 09-16..10-01
        # 历史重跑会剔 A9 测试批 (预期口径修正, 非当前窗变更)。
        from app.core.db_utils import perf_where
        _pw = ""
        _pc = None
        try:
            _pc = sqlite3.connect(self.db_path)
            _pw = perf_where(_pc)
        except Exception:
            _pw = ""  # fail-open 同 a9/era 子谓词取舍
        finally:
            if _pc is not None:
                _pc.close()
        daily = self._query(
            "SELECT substr(exit_time, 1, 10) as trade_date, COUNT(*) as trades, "
            "SUM(CASE WHEN COALESCE(pnl_net, realized_pnl) > 0 THEN 1 ELSE 0 END) as wins, "
            "ROUND(SUM(COALESCE(pnl_net, realized_pnl)), 2) as total_pnl, "
            "ROUND(AVG(pnl_pct), 2) as avg_pnl_pct "
            "FROM trade_records WHERE exit_reason IS NOT NULL "
            "AND substr(exit_time, 1, 10) >= date(?, '-14 days') "
            "AND substr(exit_time, 1, 10) <= ? "
            + _pw +
            " GROUP BY substr(exit_time, 1, 10) ORDER BY trade_date",
            (date, date)
        )
        
        result = []
        for d in daily:
            trades = d["trades"]
            wins = d["wins"]
            result.append({
                "date": d["trade_date"],
                "trades": trades,
                "win_rate": round(wins / trades, 3) if trades > 0 else 0,
                "total_pnl": d["total_pnl"],
                "avg_pnl_pct": d["avg_pnl_pct"],
            })
        return result
    
    def _build_capital_trajectory(self, date: str) -> List[Dict]:
        """构建资金轨迹 (最近 14 次记录, 截至复盘日)"""
        # DEB-20260904 #216: 按复盘日截断 — 原 ORDER BY last_update DESC LIMIT 14 无日期
        # 过滤, 历史复盘引入该日之后的资金状态 (前视)。last_update 为 CST 裸时间戳
        # (同 #130): SQL 侧用 CST 截止取超集 (ET D 23:59:59 ≤ CST D+1 13:00),
        # Python 侧再按 ET 日精确过滤。
        from datetime import timezone as _tz, timedelta as _td
        from app.utils.timezone import ET as _ET
        _cst = _tz(_td(hours=8))
        _cst_cutoff = (datetime.strptime(date, "%Y-%m-%d") + _td(days=1)
                       ).strftime("%Y-%m-%dT13:00:00")
        capital = self._query(
            "SELECT current_equity, peak_equity, drawdown_pct, water_level, "
            "cash, market_value, last_update "
            "FROM capital_state WHERE last_update <= ? "
            "ORDER BY last_update DESC LIMIT 100",
            (_cst_cutoff,)
        )
        kept = []
        for _r in capital:
            try:
                _dt = datetime.fromisoformat(str(_r.get('last_update', '')).replace('Z', ''))
                if _dt.tzinfo is None:
                    _dt = _dt.replace(tzinfo=_cst)  # CST 裸时间戳
                if _dt.astimezone(_ET).strftime("%Y-%m-%d") > date:
                    continue  # CST 截止超集中落入复盘日之后的行
            except Exception as _e:
                logger.debug(f"[RichContext] 资金轨迹行时间戳解析失败, 跳过: {_e}")
                continue
            kept.append(_r)
            if len(kept) >= 14:
                break
        return list(reversed(kept))  # 旧→新


# =====================================================================
#  多模型辩论器 (Multi-Model Debate Runner)
# =====================================================================

class MultiModelDebateRunner:
    """
    结构化辩论引擎 — 3 轮辩论: 独立分析 → 交叉反驳 → 仲裁收敛
    
    架构升级 (2026-05-05 v2.0 — Level 1: Structured Debate):
      - Round 1: 3 模型独立分析 (原有)
      - Round 2: 交叉反驳 — 每个模型看到其他 2 个观点，必须回应/反驳/修正
      - Round 3: Arbiter — 综合收敛，提取共识/分歧/最终结论
      - 新增收敛度指标: 衡量辩论质量
    
    架构升级 (2026-05-05 v1.0):
      - 替代 claude -p subprocess (失败率 100%: error_max_turns)
      - 使用 agent_bridge._call_llm_direct() 并行 HTTP 调用
      - 3 模型并行: qwen3.6-plus (多头) / deepseek-v4-pro (空头) / MiniMax-M2.5 (审计)
      - 同一 dashscope API, 不同模型, 无需 subprocess
      - 实测: 20s 返回 3 模型结果 (vs subprocess 90s 超时)
    """
    
    # 模型角色配置
    # 2026-07-28 诚实化注记: model 字段自 2026-05-21 迁移 UnifiedLLMService 后不再生效 —
    #   _call_llm_direct 忽略 model, 恒走 YAML agent_bridge 路由 (primary=deepseek)。
    #   llm_audit 实锤: 全部调用同一模型, "三模型辩论"实为单模型分饰三角 (仅角色 prompt 差异)。
    #   model 字段保留作设计意图存照; 恢复真三模型属成本/provider 变更, 待裁决。
    MODEL_ROLES = [
        {"model": "qwen3.6-plus",    "role": "bull",     "label": "多头分析师"},
        {"model": "deepseek-v4-pro", "role": "bear",     "label": "空头审计师"},
        {"model": "MiniMax-M2.5",    "role": "auditor",  "label": "独立风险评估师"},
    ]
    
    # 角色名称映射 (用于 Round 2 prompt)
    ROLE_LABELS = {"bull": "多头分析师", "bear": "空头审计师", "auditor": "独立风险评估师"}
    
    def __init__(self, agent_bridge, max_rounds: int = 2):
        self.agent_bridge = agent_bridge
        self.max_rounds = max_rounds  # 最大辩论轮次 (1=仅独立分析, 2=交叉反驳)
        self._lock = threading.Lock()
    
    def run_debate(self, prompt: str, system_prompt: str, timeout: int = 120) -> Dict:
        """
        结构化辩论: Round 1 (独立) → Round 2 (交叉反驳) → Round 3 (Arbiter)
        
        Returns:
            {
                "mode": "debate" | "partial" | "fallback",
                "rounds": 2,                          # 实际辩论轮次
                "round1_results": {...},              # Round 1 原始结果
                "round2_results": {...},              # Round 2 交叉反驳结果
                "arbiter_conclusion": {...},          # Arbiter 综合结论
                "convergence_metrics": {              # 收敛度指标
                    "view_change_ratio": float,       # Round 2 vs Round 1 观点变化率
                    "consensus_count": int,           # 共识项数量
                    "divergence_count": int,          # 分歧项数量
                },
                "results": {...},                     # 最终结果 (Round 2 或 Round 1 fallback)
                "consensus": [...],
                "divergences": [...],
                "success_count": int,
                "total_models": int,
            }
        """
        # ── Round 1: 独立分析 ──
        round1_results, r1_success = self._run_round(
            prompt, system_prompt, timeout, round_num=1
        )
        
        if r1_success == 0:
            return self._fallback_result("所有模型 Round 1 失败")
        
        logger.info(f"[DebateRunner] Round 1 完成: {r1_success}/{len(self.MODEL_ROLES)} 成功")
        
        # ── Round 2: 交叉反驳 (可选，如果 max_rounds >= 2) ──
        round2_results = {}
        r2_success = 0
        arbiter_conclusion = {}
        
        if self.max_rounds >= 2 and r1_success >= 2:
            round2_results, r2_success = self._run_round2(
                prompt, system_prompt, round1_results, timeout
            )
            logger.info(f"[DebateRunner] Round 2 完成: {r2_success}/{len(self.MODEL_ROLES)} 成功")
            
            # ── Round 3: Arbiter 综合收敛 ──
            if r2_success >= 2:
                arbiter_conclusion = self._run_arbiter(
                    round1_results, round2_results, system_prompt, timeout
                )
                logger.info(f"[DebateRunner] Arbiter 完成: 收敛度 {arbiter_conclusion.get('convergence_score', 'N/A')}")
        
        # 确定最终结果 (优先 Round 2, fallback Round 1)
        final_results = round2_results if r2_success > 0 else round1_results
        final_success = r2_success if r2_success > 0 else r1_success
        
        # 确定模式
        if final_success == 0:
            mode = "fallback"
        elif final_success < len(self.MODEL_ROLES):
            mode = "partial"
        else:
            mode = "debate"
        
        # 分析共识与分歧
        consensus, divergences = self._analyze_convergence(final_results)
        
        # 计算收敛度指标
        convergence = self._compute_convergence_metrics(
            round1_results, final_results, consensus, divergences
        )
        
        return {
            "mode": mode,
            "rounds": 2 if r2_success > 0 else 1,
            "round1_results": round1_results,
            "round2_results": round2_results,
            "arbiter_conclusion": arbiter_conclusion,
            "convergence_metrics": convergence,
            "results": final_results,
            "consensus": consensus,
            "divergences": divergences,
            "success_count": final_success,
            "total_models": len(self.MODEL_ROLES),
        }
    
    def _run_round(self, prompt: str, system_prompt: str, timeout: int, round_num: int) -> tuple:
        """执行一轮并行模型调用"""
        results = {}
        success_count = 0
        # DEB-20260904 #217: join 超时后 daemon 线程未取消, 仍可写入已返回的
        # results/success_count (调用方已在消费 → 结果不确定)。每轮一个 closed 事件:
        # 返回前在同一把锁内置位, 迟到线程写入前检测到 closed 即丢弃 (锁内检查+写入
        # 原子, 无检查-写入竞态)。
        closed = threading.Event()

        def call_one(cfg):
            nonlocal success_count
            role_prompt = self._build_role_prompt(system_prompt, cfg["role"], cfg["label"])
            try:
                result = self.agent_bridge._call_llm_direct(
                    prompt=prompt,
                    system_prompt=role_prompt,
                    model=cfg["model"],
                    round_num=f"review_r{round_num}_{cfg['role']}",
                    timeout=timeout,
                )
                if result:
                    with self._lock:
                        if closed.is_set():
                            logger.debug(f"[DebateRunner] R{round_num} {cfg['label']} 超时后迟到, 结果丢弃")
                            return
                        results[cfg["role"]] = result
                        # 2026-07-28 诚实化: 落真实路由 (agent_bridge 恒走 YAML primary),
                        #   不再把未生效的意图模型名当事实写进产出/日志
                        results[f"{cfg['role']}_model"] = "agent_bridge_routed"
                        success_count += 1
                    logger.info(f"[DebateRunner] R{round_num} {cfg['label']} (via agent_bridge 路由) 成功")
                else:
                    logger.warning(f"[DebateRunner] R{round_num} {cfg['label']} (via agent_bridge 路由) 返回空")
            except Exception as e:
                logger.warning(f"[DebateRunner] R{round_num} {cfg['label']} (via agent_bridge 路由) 失败: {e}")
        
        threads = []
        for cfg in self.MODEL_ROLES:
            t = threading.Thread(target=call_one, args=(cfg,), daemon=True, name=f"debate-r{round_num}-{cfg['role']}")
            t.start()
            threads.append(t)
        
        deadline = time.time() + timeout
        for t in threads:
            remaining = max(0, deadline - time.time())
            if remaining > 0:
                t.join(timeout=remaining)
        
        with self._lock:
            closed.set()  # DEB-20260904 #217: 冻结本轮结果, 迟到写入此后一律丢弃
        return results, success_count
    
    def _run_round2(self, original_prompt: str, system_prompt: str, round1_results: Dict, timeout: int) -> tuple:
        """
        Round 2: 交叉反驳
        每个模型看到其他 2 个的观点，必须:
        - 同意哪些点 (共识)
        - 反驳哪些点 (分歧 + 理由)
        - 修正自己的观点 (收敛)
        """
        results = {}
        success_count = 0
        # DEB-20260904 #217: 同 _run_round — join 超时后迟到线程写入已返回 results 的
        # 竞态, 用每轮 closed 事件 + 锁内检查丢弃迟到写入
        closed = threading.Event()

        def refute_one(cfg):
            nonlocal success_count
            role = cfg["role"]
            
            # 构建其他模型的观点摘要
            others = {}
            for other_cfg in self.MODEL_ROLES:
                if other_cfg["role"] != role:
                    other_result = round1_results.get(other_cfg["role"], {})
                    if isinstance(other_result, dict):
                        summary = {}
                        for key in ["insights", "root_causes", "suggestions", "fixes", "risks"]:
                            val = other_result.get(key)
                            if isinstance(val, list):
                                summary[key] = val[:3]  # 最多 3 条
                            elif isinstance(val, str):
                                summary[key] = [val[:200]]
                        others[self.ROLE_LABELS[other_cfg["role"]]] = summary
            
            # ★★★ Level 2: 构建交叉反驳 prompt — 强制证据驱动反驳
            refute_prompt = f"""{original_prompt}

## Round 2: 交叉反驳 (Level 2: 证据驱动)

其他模型的观点:
{json.dumps(others, ensure_ascii=False, indent=2)}

## 你的任务
1. **回应质疑**: 其他模型对你的观点有哪些质疑？请逐一回应 (必须有证据)
2. **反驳不同意见**: 你不同意其他模型的哪些判断？为什么？(提供数据/逻辑依据)
3. **修正观点**: 基于其他模型的反馈，你是否有需要修正或补充的观点？
4. **达成共识**: 你和哪些模型在哪些点上达成一致？
5. **保留分歧**: 哪些点上你仍然坚持不同意见？为什么？

## 输出格式 (严格 JSON)
{{
  "responses_to_others": [
    {{
      "to_model": "模型名称",
      "response": "回应内容",
      "evidence_type": "db_query|log_pattern|config_check|memory|trend",
      "evidence_hint": "如何验证",
      "confidence": 0.0-1.0
    }}
  ],
  "rebuttals": [
    {{
      "against": "反驳的观点",
      "reason": "反驳理由",
      "evidence_type": "db_query|log_pattern|config_check|memory|trend",
      "evidence_hint": "如何验证",
      "confidence": 0.0-1.0
    }}
  ],
  "revised_insights": [
    {{
      "claim": "修正后的洞察",
      "evidence_type": "db_query|log_pattern|config_check|memory|trend",
      "evidence_hint": "如何验证",
      "confidence": 0.0-1.0,
      "changed_from_round1": "与 Round 1 的变化"
    }}
  ],
  "consensus_points": ["达成共识的点 1"],
  "remaining_disagreements": ["保留分歧的点 1"],
  "final_confidence": 0.0-1.0,
  "key_changes_from_round1": ["变化 1", "变化 2"]
}}

⚠️ 禁止空谈: 每个回应/反驳必须有 evidence_type 和 evidence_hint
⚠️ 置信度标准: 0.9=有直接数据支撑, 0.7=有间接证据, 0.5=推理推测"""
            
            role_prompt = self._build_role_prompt(system_prompt, role, cfg["label"])
            try:
                result = self.agent_bridge._call_llm_direct(
                    prompt=refute_prompt,
                    system_prompt=role_prompt,
                    model=cfg["model"],
                    round_num=f"review_r2_{role}",
                    timeout=timeout,
                )
                if result:
                    with self._lock:
                        if closed.is_set():
                            logger.debug(f"[DebateRunner] R2 {cfg['label']} 超时后迟到, 结果丢弃")
                            return
                        results[role] = result
                        results[f"{role}_model"] = "agent_bridge_routed"  # 2026-07-28 诚实化
                        success_count += 1
                    logger.info(f"[DebateRunner] R2 {cfg['label']} 交叉反驳成功")
            except Exception as e:
                logger.warning(f"[DebateRunner] R2 {cfg['label']} 交叉反驳失败: {e}")
        
        threads = []
        for cfg in self.MODEL_ROLES:
            t = threading.Thread(target=refute_one, args=(cfg,), daemon=True, name=f"debate-r2-{cfg['role']}")
            t.start()
            threads.append(t)
        
        deadline = time.time() + timeout
        for t in threads:
            remaining = max(0, deadline - time.time())
            if remaining > 0:
                t.join(timeout=remaining)
        
        with self._lock:
            closed.set()  # DEB-20260904 #217: 冻结本轮结果
        return results, success_count
    
    def _run_arbiter(self, round1_results: Dict, round2_results: Dict, system_prompt: str, timeout: int) -> Dict:
        """
        Round 3: Arbiter 综合收敛
        读取 Round 1 + Round 2 的所有结果，综合给出最终结论
        """
        # 提取所有观点
        all_views = {}
        for round_data, round_label in [(round1_results, "Round 1"), (round2_results, "Round 2")]:
            for role in ["bull", "bear", "auditor"]:
                r = round_data.get(role, {})
                if isinstance(r, dict):
                    key = f"{self.ROLE_LABELS[role]} ({round_label})"
                    view = {}
                    for k in ["insights", "root_causes", "suggestions", "fixes", "risks",
                             "responses_to_others", "rebuttals", "revised_insights",
                             "consensus_points", "remaining_disagreements"]:
                        if k in r:
                            view[k] = r[k]
                    all_views[key] = view
        
        # ★★★ Level 2: Arbiter prompt — 评估证据质量
        arbiter_prompt = f"""你是 FTSeek-US 辩论仲裁者。请综合以下 3 个模型在 2 轮辩论中的观点，给出最终结论。

## 所有观点
{json.dumps(all_views, ensure_ascii=False, indent=2)[:3000]}

## 你的任务 (Level 2: 证据质量评估)
1. **共识提取**: 提取 2+ 模型都认同的观点 (必须评估证据质量)
2. **分歧分析**: 分析分歧点的根本原因 (数据差异？视角不同？假设不同？)
3. **证据评估**: 对每个观点的证据质量进行评估:
   - excellent: 有直接 DB/日志数据支撑
   - good: 有间接证据或强逻辑推理
   - weak: 仅有推理或猜测
4. **最终结论**: 综合给出 3-5 条最关键的结论 (按重要性排序)
5. **修复建议**: 给出 2-3 条具体的、可执行的修复建议
6. **置信度评估**: 综合模型置信度和证据质量给出最终置信度

## 输出格式 (严格 JSON)
{{
  "consensus": [
    {{
      "point": "共识观点",
      "supported_by": ["多头", "空头"],
      "evidence_quality": "excellent|good|weak",
      "evidence_summary": "证据摘要",
      "confidence": 0.0-1.0
    }}
  ],
  "divergences": [
    {{
      "point": "分歧观点",
      "bull_view": "...",
      "bear_view": "...",
      "root_cause": "分歧原因 (数据/视角/假设)",
      "resolution_hint": "如何验证谁对谁错"
    }}
  ],
  "final_conclusions": [
    {{
      "conclusion": "结论",
      "priority": "P0/P1/P2",
      "evidence_quality": "excellent|good|weak",
      "confidence": 0.0-1.0,
      "reasoning": "推理链"
    }}
  ],
  "actionable_fixes": [
    {{
      "fix": "修复建议",
      "target": "config|code|process|data",
      "effort": "low|medium|high",
      "expected_impact": "预期效果",
      "confidence": 0.0-1.0
    }}
  ],
  "convergence_score": 0.0-1.0,
  "debate_quality": "high|medium|low",
  "evidence_summary": {{
    "excellent_count": 0,
    "good_count": 0,
    "weak_count": 0,
    "overall_quality": "excellent|good|weak"
  }}
}}"""
        
        try:
            result = self.agent_bridge._call_llm_direct(
                prompt=arbiter_prompt,
                system_prompt="你是 FTSeek-US 辩论仲裁者。中立、客观、基于证据。输出严格 JSON。",
                model="qwen3.6-plus",
                round_num="review_arbiter",
                timeout=timeout,
            )
            if result:
                logger.info("[DebateRunner] Arbiter 综合收敛成功")
                return result
            else:
                logger.warning("[DebateRunner] Arbiter 返回空")
                return {}
        except Exception as e:
            logger.warning(f"[DebateRunner] Arbiter 失败: {e}")
            return {}
    
    def _fallback_result(self, reason: str) -> Dict:
        """辩论失败时的降级结果"""
        return {
            "mode": "fallback",
            "rounds": 0,
            "round1_results": {},
            "round2_results": {},
            "arbiter_conclusion": {},
            "convergence_metrics": {"view_change_ratio": 0, "consensus_count": 0, "divergence_count": 0},
            "results": {},
            "consensus": [],
            "divergences": [],
            "success_count": 0,
            "total_models": len(self.MODEL_ROLES),
            "error": reason,
        }
    
    def _build_role_prompt(self, base_system: str, role: str, label: str) -> str:
        """构建角色特定的 system prompt — Level 2: 强制证据驱动输出"""
        # ★★★ Level 2: 结构化证据输出要求
        evidence_format = """

## 证据驱动输出要求 (Level 2)
每个洞察/建议/风险必须附带证据:
{
  "insights": [
    {
      "claim": "观点描述",
      "evidence_type": "db_query|log_pattern|config_check|memory|trend",
      "evidence_hint": "如何验证 (SQL关键词/日志关键词/配置路径)",
      "confidence": 0.0-1.0,
      "alternative_explanation": "其他可能的解释 (可选)"
    }
  ],
  "root_causes": [...],
  "fixes": [
    {
      "claim": "修复建议",
      "target": "config|code|process|data",
      "effort": "low|medium|high",
      "confidence": 0.0-1.0
    }
  ],
  "risks": [...]
}

⚠️ 禁止空谈: 每个 claim 必须有 evidence_type 和 evidence_hint
⚠️ 置信度标准: 0.9=有直接数据支撑, 0.7=有间接证据, 0.5=推理推测, <0.5=猜测"""
        
        role_addons = {
            "bull": f"""**你的角色**: 多头分析师。识别交易中的积极信号和机会。
找出被低估的机会和有效的策略。{evidence_format}""",
            "bear": f"""**你的角色**: 空头审计师（红队）。从风险、挑战和系统漏洞角度审查。
找出被忽视的问题和潜在的系统性风险。{evidence_format}""",
            "auditor": f"""**你的角色**: 独立风险评估师。中立审查所有数据，评估策略有效性和系统性风险。
提供客观的第三方视角。{evidence_format}""",
        }
        return base_system + role_addons.get(role, "")
    
    def _analyze_convergence(self, results: Dict) -> tuple:
        """分析多模型结果的共识与分歧"""
        consensus = []
        divergences = []
        
        # 提取各模型的核心洞察
        insights = {}
        for role in ["bull", "bear", "auditor"]:
            r = results.get(role, {})
            if isinstance(r, dict):
                for key in ["insights", "root_causes", "suggestions", "fixes", "risks"]:
                    val = r.get(key)
                    if isinstance(val, list):
                        insights.setdefault(key, {})[role] = val
                    elif isinstance(val, str):
                        insights.setdefault(key, {})[role] = [val]
        
        # 简单共识分析: 如果 2+ 模型提到相似内容
        for key, role_data in insights.items():
            all_items = []
            for role, items in role_data.items():
                all_items.extend([(item, role) for item in items])
            
            # 统计出现次数 (基于关键词相似度)
            from collections import Counter
            keywords = []
            for item, _ in all_items:
                words = str(item).lower()
                keywords.append(words)
            
            # 简化: 如果某个关键词在 2+ 角色中出现
            role_sets = {role: set(str(x).lower() for x in items) for role, items in role_data.items()}
            all_keys = set()
            for s in role_sets.values():
                all_keys |= s
            
            for k in all_keys:
                roles_mentioned = [r for r, s in role_sets.items() if any(k in x or x in k for x in s)]
                if len(roles_mentioned) >= 2:
                    consensus.append({"topic": k[:100], "roles": roles_mentioned})
                elif len(role_sets) > 1:
                    divergences.append({"topic": k[:100], "only_in": roles_mentioned})
        
        return consensus, divergences
    
    def _compute_convergence_metrics(self, round1_results: Dict, final_results: Dict, consensus: list, divergences: list) -> Dict:
        """
        计算辩论收敛度指标
        
        衡量辩论质量:
        - view_change_ratio: Round 2 vs Round 1 观点变化率
        - consensus_count: 共识项数量
        - divergence_count: 分歧项数量
        - convergence_score: 综合收敛度 (0-1)
        """
        # 计算观点变化率
        r1_insights = set()
        r2_insights = set()
        
        for role in ["bull", "bear", "auditor"]:
            r1 = round1_results.get(role, {})
            r2 = final_results.get(role, {})
            
            for data, target in [(r1, r1_insights), (r2, r2_insights)]:
                if isinstance(data, dict):
                    for key in ["insights", "root_causes", "suggestions", "fixes", "risks",
                               "revised_insights", "consensus_points"]:
                        val = data.get(key)
                        if isinstance(val, list):
                            for item in val:
                                if isinstance(item, str):
                                    target.add(item[:100])  # 截断避免过长
            
        total_r1 = len(r1_insights) if r1_insights else 1
        changed = len(r2_insights.difference(r1_insights)) if r2_insights else 0
        view_change_ratio = min(changed / total_r1, 1.0)
        
        # 综合收敛度
        total_items = len(consensus) + len(divergences)
        consensus_ratio = len(consensus) / total_items if total_items > 0 else 0.5
        
        # 收敛度 = 共识占比 × 0.6 + 观点变化率 × 0.4 (变化率太高说明没收敛，太低说明没交锋)
        optimal_change = 0.3  # 理想变化率 30% (有交锋但不完全推翻)
        change_score = 1.0 - abs(view_change_ratio - optimal_change) / optimal_change
        change_score = max(0, min(1, change_score))
        
        convergence_score = round(consensus_ratio * 0.6 + change_score * 0.4, 2)
        
        return {
            "view_change_ratio": round(view_change_ratio, 2),
            "consensus_count": len(consensus),
            "divergence_count": len(divergences),
            "convergence_score": convergence_score,
            "debate_quality": "high" if convergence_score > 0.7 else "medium" if convergence_score > 0.4 else "low",
        }

# =====================================================================
#  辩论分析层 (Analyst)
# =====================================================================



# =====================================================================
#  辩论 Issue 提取器 (Debate Issue Extractor)
# =====================================================================

class DebateIssueExtractor:
    """
    将多模型辩论结果 (JSON) 转为 DetectedIssue 对象, 注入 review dict
    使 IssueDetector 能检测 LLM 提取的 Issue, ActionExecutor 能自动修复
    
    架构升级 (2026-05-05):
      - 桥接 LLM 辩论 (自由文本) → IssueDetector (结构化 Issue)
      - 解析 3 模型的 {root_causes, fixes, risks, strategy_adjustments}
      - 转为 DetectedIssue(category='llm_debate', severity='P0/P1/P2')
      - 注入 review['llm_issues'] 供 IssueDetector 检测
    """
    
    # LLM 建议到 Issue 类别的映射
    KEYWORD_CATEGORY_MAP = {
        # 信号/策略质量
        ("信号", "策略", "voting_llm", "胜率", "期望值", "模型", "入场", "阈值"): "signal_quality",
        # 风控
        ("止损", "回撤", "风控", "仓位", "资金", "破产"): "risk",
        # 执行
        ("滑点", "重复", "ghost", "幽灵", "持仓", "对账", "同步"): "execution",
        # 漏斗/过滤
        ("过滤", "漏斗", "波动率", "趋势", "ATR", "成交量", "VIX"): "funnel",
        # 数据完整性
        ("快照", "延迟", "数据", "API", "心跳", "Futu"): "data_integrity",
    }
    
    # LLM 建议到严重程度的映射
    SEVERITY_KEYWORDS = {
        "P0": ["暂停", "立即", "禁止", "停止", "critical", "fatal", "重复开平", "ghost", "幽灵持仓", "数据漂移"],
        "P1": ["收紧", "提高", "修复", "增加", "优化", "重要", "建议"],
        "P2": ["关注", "观察", "考虑", "建议关注"],
    }
    
    def __init__(self):
        self._lock = threading.Lock()
    
    def extract(self, debate_results: Dict, trade_data: Dict = None) -> List[Dict]:
        """
        从辩论结果提取结构化 Issue
        
        Args:
            debate_results: {"bull": {...}, "bear": {...}, "auditor": {...}}
            trade_data: 当日交易数据 (用于严重性判断)
        
        Returns:
            List[Dict] — 每条符合 DetectedIssue 协议
        """
        issues = []
        
        for role, result in debate_results.items():
            if role.endswith("_model") or not isinstance(result, dict):
                continue
            
            # ★★★ 新增: 提取 ChangeProposal 结构化提案
            proposals = result.get("proposals", [])
            if isinstance(proposals, list):
                for p in proposals:
                    if isinstance(p, dict):
                        issue = {
                            "issue_id": f"llm_proposal_{p.get('id', hash(str(p)) % 10000)}_{datetime.now().strftime('%Y%m%d')}",
                            "category": f"llm_debate_proposal",
                            "title": f"[{p.get('component', 'unknown')}] {p.get('change_type', 'change')}",
                            "description": p.get("rationale", ""),
                            "severity": self._assess_severity(p.get("rationale", ""), trade_data),
                            "evidence": {
                                "source_model": result.get("source_model", "unknown"), 
                                "role": role,
                                "proposal": p  # 完整提案供 ActionExecutor 使用
                            },
                            "suggested_action": json.dumps(p, ensure_ascii=False),
                            "auto_fix_available": p.get("change_type") == "config_tweak",
                            "detected_at": datetime.now().isoformat(),
                        }
                        issues.append(issue)
            
            # 提取各类建议/洞察
            for key in ["root_causes", "insights", "core_insights", "fixes", 
                        "suggestions", "strategy_adjustments", "risks", "risk_warnings"]:
                items = result.get(key, [])
                if isinstance(items, str):
                    items = [items]
                if not isinstance(items, list):
                    continue
                
                for item in items:
                    if not isinstance(item, str) or len(item) < 10:
                        continue
                    
                    category = self._classify(item)
                    severity = self._assess_severity(item, trade_data)
                    
                    issue = {
                        "issue_id": f"llm_{role}_{category}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{hash(item) % 10000:04d}",
                        "category": f"llm_debate_{category}",
                        "title": item[:80],
                        "description": item,
                        "severity": severity,
                        "evidence": {"source_model": result.get("source_model", "unknown"), "role": role},
                        "suggested_action": item,
                        "auto_fix_available": severity in ("P0", "P1"),
                        "detected_at": datetime.now().isoformat(),
                    }
                    issues.append(issue)
        
        logger.info(f"[DebateExtractor] 提取 {len(issues)} 个 LLM Issue")
        return issues
    
    def _classify(self, text: str) -> str:
        """基于关键词分类 Issue 类别"""
        text_lower = text.lower()
        for keywords, category in self.KEYWORD_CATEGORY_MAP.items():
            if any(kw.lower() in text_lower for kw in keywords):
                return category
        return "general"
    
    def _assess_severity(self, text: str, trade_data: Dict = None) -> str:
        """评估 Issue 严重程度"""
        text_lower = text.lower()
        for severity, keywords in self.SEVERITY_KEYWORDS.items():
            if any(kw.lower() in text_lower for kw in keywords):
                return severity
        return "P2"


class ReviewAnalyst:
    """
    辩论分析 — 将采集的数据注入 DebatePlanner, 运行双 Agent 辩论
    
    混合架构升级 (2026-05-05):
      - 集成 RichContextBuilder 提供深度上下文 (历史/教训/异常/记忆)
      - 辩论 prompt 包含丰富的历史模式和已知问题
      - 低耦合: 仅依赖 DebatePlanner 和 MemoryInjector 的公共接口
    """
    
    def __init__(self, agent_bridge=None):
        self.agent_bridge = agent_bridge
        self._debate_planner = None
        self._rich_context = RichContextBuilder()
        self._lock = threading.Lock()
    
    @property
    def debate_planner(self):
        if self._debate_planner is None:
            from app.agents.debate.debate_planner import get_debate_planner
            self._debate_planner = get_debate_planner(agent_bridge=self.agent_bridge)
        return self._debate_planner
    
    def analyze(self, data: Dict) -> Dict:
        """
        运行辩论分析
        
        Args:
            data: Collector 输出的标准 dict
        
        Returns:
            {
                "debate_result": dict,  # 辩论收敛结果
                "mode": str,            # "debate" / "hermes_only" / "cli_only" / "fallback"
                "lessons_extracted": int,
            }
        """
        report_type = data.get("report_type", "daily")
        
        # 构建辩论上下文
        context = self._build_debate_context(data)
        
        # 通过 DebatePlanner 运行
        # 注意: 这里复用 DebatePlanner 的记忆注入和辩论流程
        # 但不走完整的 generate_premarket_plan (那是盘前的)
        enriched = self.debate_planner.enrich_with_memory(context)
        
        logger.info(
            f"[Analyst] {report_type} 辩论上下文构建完成 | "
            f"memory={len(enriched.get('memory_section', ''))} chars"
        )
        
        # 构建分析 prompt (根据报告类型)
        prompt = self._build_analysis_prompt(data, enriched)
        system_prompt = self._build_system_prompt(report_type)
        
        # 运行双 Agent 辩论
        result = self._run_debate(prompt, system_prompt, context)
        
        return result
    
    def _build_debate_context(self, data: Dict) -> Dict:
        """构建辩论上下文 — 混合架构: 基础数据 + 深度上下文"""
        trades = data.get("closed_trades", [])
        total_pnl = sum(t.get("realized_pnl", 0) or 0 for t in trades)
        wins = sum(1 for t in trades if (t.get("realized_pnl", 0) or 0) > 0)
        win_rate = wins / len(trades) if trades else 0
        
        capital = data.get("capital_state", {})
        date = data.get("date", data.get("week_end", ""))
        
        # ★★★ Phase 1: 构建深度上下文
        rich_ctx = self._rich_context.build(date) if date else {}
        
        return {
            "report_type": data.get("report_type", "daily"),
            "date": date,
            "trades_summary": {
                "total": len(trades),
                "wins": wins,
                "losses": len(trades) - wins,
                "win_rate": round(win_rate, 4),
                "total_pnl": round(total_pnl, 2),
            },
            "trades_detail": json.dumps(trades[:10], ensure_ascii=False, indent=2),
            "capital": {
                "equity": capital.get("current_equity", "N/A"),
                "drawdown": capital.get("drawdown_pct", "N/A"),
            },
            # ★★★ 混合架构: 注入深度上下文
            "rich_context": rich_ctx,
        }
    
    def _build_analysis_prompt(self, data: Dict, enriched: Dict) -> str:
        """构建分析 prompt — 混合架构: 注入深度上下文"""
        report_type = data.get("report_type", "daily")
        trades = data.get("closed_trades", [])
        rich_ctx = data.get("rich_context", {})
        
        lines = [
            f"你是 FTSeek-US {report_type}复盘分析师。请对以下数据进行深度分析。",
            "",
            enriched.get("memory_section", ""),
            "",
            # ★★★ Phase 1: 深度上下文注入
            "【历史交易模式 (30天)】",
            json.dumps(rich_ctx.get("historical_patterns", {}), ensure_ascii=False, indent=2),
            "",
            "【活跃教训 (高影响)】",
            json.dumps(rich_ctx.get("active_lessons", [])[:5], ensure_ascii=False, indent=2),
            "",
            "【记忆上下文】",
            json.dumps({
                "known_issues": rich_ctx.get("memory_context", {}).get("known_issues", [])[:3],
                "strategy_adjustments": rich_ctx.get("memory_context", {}).get("strategy_adjustments", [])[:3],
            }, ensure_ascii=False, indent=2),
            "",
            "【近期异常】",
            json.dumps(rich_ctx.get("recent_anomalies", {}).get("summary", {}), ensure_ascii=False, indent=2),
            "",
            "【性能趋势 (14天)】",
            json.dumps(rich_ctx.get("performance_trend", [])[-7:], ensure_ascii=False, indent=2),
            "",
            f"【今日交易数据】共 {len(trades)} 笔:",
            json.dumps([
                {
                    "symbol": t.get("symbol"),
                    "direction": t.get("direction"),
                    "pnl": t.get("realized_pnl"),
                    "pnl_pct": t.get("pnl_pct"),
                    "exit_reason": t.get("exit_reason"),
                    "holding_hours": t.get("holding_hours"),
                    # ★ P0 修复 (2026-07-07): 注入信号质量数据
                    "mfe": t.get("mfe"),          # 最大有利波动 — 判断方向是否正确
                    "mae": t.get("mae"),          # 最大不利波动 — 判断止损是否合理
                    "conditions": t.get("pb_conditions"),   # 选股条件 JSON
                    "thesis": t.get("pb_thesis"),           # 入场逻辑
                    "pattern_verdict": t.get("pb_pattern_verdict"),
                    "fwd_t1": t.get("fwd_t1"),    # T+1 前瞻收益
                    "fwd_t3": t.get("fwd_t3"),
                    "fwd_t5": t.get("fwd_t5"),
                    "pb_confidence": t.get("pb_confidence"),
                    "pb_vix": t.get("pb_vix"),
                    "pb_stop_loss": t.get("pb_stop_loss"),
                }
                for t in trades[:10]
            ], ensure_ascii=False, indent=2),
            "",
            "【分析要求】",
            "1. 结合历史交易模式, 识别系统性问题 (不是单笔交易的表面原因)",
            "2. 对比活跃教训, 判断今日是否重复犯错",
            "3. 结合已知问题 (known_issues), 验证问题是否仍在恶化",
            "4. 根据性能趋势, 判断策略是否在退化",
            "5. ★ 信号质量分析: 对比 mfe 和 pnl — 若 mfe>0 但 pnl<0, 说明方向正确但退出策略失败 (非信号问题), 建议'优化退出'而非'更换信号'",
            "6. ★ 前瞻收益验证: 对比 fwd_t1/t3/t5 与实际 pnl — 若 fwd>0 但 pnl<0, 说明入场时机正确但持有时间不足",
            "7. 给出 2-3 条具体的策略调整建议 (必须有代码/配置变更)",
            "8. 指出需要重点关注的标的和风险点",
            "9. 输出严格 JSON: {\"insights\": [...], \"root_causes\": [...], \"fixes\": [...], \"warnings\": [...], \"next_focus\": [...]}",
        ]
        
        return "\n".join(lines)
    
    def _build_system_prompt(self, report_type: str) -> str:
        """构建系统 prompt — 增加 Karpathy 原则与 SSOT 强制约束"""
        role_map = {
            "daily": "盘后复盘分析师",
            "weekly": "周度复盘分析师",
            "monthly": "月度复盘分析师",
        }
        return (
            f"你是 FTSeek-US {role_map.get(report_type, '复盘分析师')}。核心目标：稳定赚钱。\n"
            "【强制规范】\n"
            "1. Karpathy 原则：严禁过度设计，只改必要参数，修改前必须验证影响面。\n"
            "2. 编码 SSOT：所有参数变更必须指向 `config/unified_config.yaml`，严禁在代码中硬编码。\n"
            "3. 结构化输出：必须在 `proposals` 字段输出 `ChangeProposal` JSON，格式见下方。\n"
            "4. 验证闭环：每个变更必须包含 `expected_impact` 和 `verification_method`。\n"
            "【ChangeProposal 格式】\n"
            "{\n"
            "  \"id\": \"PROP-{date}-{seq}\",\n"
            "  \"component\": \"组件名\",\n"
            "  \"change_type\": \"config_tweak | code_fix | strategy_change\",\n"
            "  \"config_path\": \"unified_config.yaml 中的 Key 路径\",\n"
            "  \"current_value\": \"当前值\",\n"
            "  \"target_value\": \"目标值\",\n"
            "  \"expected_impact\": \"预期效果指标\",\n"
            "  \"verification_method\": \"如何验证（对比 X 天数据）\",\n"
            "  \"rationale\": \"变更依据\"\n"
            "}\n"
            "输出必须包含：{\"insights\": [], \"root_causes\": [], \"proposals\": [ChangeProposal], \"warnings\": []}"
        )
    
    def _run_debate(self, prompt: str, system_prompt: str, context: Dict) -> Dict:
        """运行多模型辩论分析 (v3: 结构化辩论 — 独立分析 → 交叉反驳 → 仲裁收敛)"""
        result = {
            "debate_result": None,
            "mode": "fallback",
            "lessons_extracted": 0,
        }
        
        if not self.agent_bridge:
            logger.warning("[Analyst] agent_bridge 不可用, 跳过辩论")
            return result
        
        # ★★★ Level 1: 结构化辩论 (max_rounds=2 启用交叉反驳)
        runner = MultiModelDebateRunner(self.agent_bridge, max_rounds=2)
        debate_result = runner.run_debate(prompt, system_prompt, timeout=120)
        
        result["debate_result"] = debate_result["results"]
        result["mode"] = debate_result["mode"]
        result["success_count"] = debate_result["success_count"]
        result["total_models"] = debate_result["total_models"]
        result["consensus"] = debate_result["consensus"]
        result["divergences"] = debate_result["divergences"]
        # ★★★ 结构化辩论新增字段
        result["rounds"] = debate_result.get("rounds", 1)
        result["arbiter_conclusion"] = debate_result.get("arbiter_conclusion", {})
        result["convergence_metrics"] = debate_result.get("convergence_metrics", {})
        result["round1_results"] = debate_result.get("round1_results", {})
        result["round2_results"] = debate_result.get("round2_results", {})
        
        metrics = debate_result.get("convergence_metrics", {})
        logger.info(
            f"[Analyst] 结构化辩论完成: {debate_result['rounds']} 轮 | "
            f"mode={debate_result['mode']} | "
            f"收敛度={metrics.get('convergence_score', 'N/A')} | "
            f"质量={metrics.get('debate_quality', 'N/A')} | "
            f"({debate_result['success_count']}/{debate_result['total_models']} 成功)"
        )
        
        return result


# =====================================================================
#  报告渲染层 (Renderer)
# =====================================================================

class ReviewRenderer:
    """
    报告渲染 — 将辩论结果格式化为 Feishu/DingTalk 通知
    
    低耦合: 输入 dict, 输出文本
    """
    
    @staticmethod
    @staticmethod
    def _stage_section(trades: List) -> str:
        """阶段统计段 (唯一口径 app/review/stage_stats) — 失败即返回空串, 绝不阻断报告。

        窗口 = 报告自己的成交列表; 库路径取项目内 data/ftseek_us.db (报告本就读它)。
        """
        try:
            import os as _os
            from app.review.stage_stats import rows_for_closed_trades, render_stage_section
            _db = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.dirname(
                _os.path.abspath(__file__)))), "data", "ftseek_us.db")
            _rows = rows_for_closed_trades(trades, _db)
            return render_stage_section(_rows) if _rows else ""
        except Exception:
            return ""

    @staticmethod
    def render_daily(data: Dict, analysis: Dict) -> str:
        """渲染日报 — 支持结构化提案的人类可读展示"""
        trades = data.get("closed_trades", [])
        total_pnl = sum(t.get("realized_pnl", 0) or 0 for t in trades)
        wins = sum(1 for t in trades if (t.get("realized_pnl", 0) or 0) > 0)
        win_rate = wins / len(trades) if trades else 0
        
        lines = [
            f"📊 FTSeek-US 盘后复盘报告 ({data.get('date', '今日')})",
            f"{'='*40}",
            f"📈 交易数: {len(trades)} | 胜率: {win_rate:.0%} | 盈亏: ${total_pnl:.0f}",
            f"🤖 分析模式: {analysis.get('mode', 'N/A')}",
        ]
        
        # 辩论洞察 (支持从仲裁结论提取)
        debate = analysis.get("debate_result", {})
        arbiter = analysis.get("arbiter_conclusion", {})
        final_result = arbiter if arbiter else debate
        
        if isinstance(final_result, dict):
            insights = final_result.get("insights", debate.get("insights", []))
            if insights:
                lines.append("\n💡 核心洞察:")
                for i, insight in enumerate(insights[:3], 1):
                    lines.append(f"  {i}. {insight}")
            
            adjustments = final_result.get("adjustments", debate.get("adjustments", []))
            if adjustments:
                lines.append("\n🔧 策略调整:")
                for i, adj in enumerate(adjustments[:3], 1):
                    lines.append(f"  {i}. {adj}")
            
            # ★★★ 结构化变更提案 (人类可读展示)
            proposals = final_result.get("proposals", [])
            if proposals:
                lines.append("\n📝 优化提案:")
                for i, p in enumerate(proposals[:3], 1):
                    if isinstance(p, dict):
                        comp = p.get("component", "未知")
                        change = p.get("change_type", "调整")
                        impact = p.get("expected_impact", "")
                        lines.append(f"  {i}. [{comp}] {change}")
                        if impact:
                            lines.append(f"     → 预期: {impact}")
                    else:
                        lines.append(f"  {i}. {str(p)[:100]}")
            
            warnings = final_result.get("warnings", debate.get("warnings", []))
            if warnings:
                lines.append("\n⚠️  风险警告:")
                for i, w in enumerate(warnings[:3], 1):
                    lines.append(f"  {i}. {w}")
        
        # CLI 审计补充
        cli = analysis.get("cli_audit", {})
        if cli:
            cli_insights = cli.get("insights", [])
            if cli_insights:
                lines.append("\n🔍 空头审计补充:")
                for i, ci in enumerate(cli_insights[:2], 1):
                    lines.append(f"  {i}. {ci}")

        # 2026-09-18 (用户裁「日报/周报加阶段×方向×出场原因 + 延长时段单列」):
        #   阶段差异会被混算稀释 (实测盘中 329 笔 +$340 掩盖盘前 4 笔 −$649)。
        _stage = ReviewRenderer._stage_section(trades)
        if _stage:
            lines.append("")
            lines.append(_stage)

        return "\n".join(lines)
    
    @staticmethod
    def render_weekly(data: Dict, analysis: Dict) -> str:
        """渲染周报"""
        trades = data.get("closed_trades", [])
        total_pnl = sum(t.get("realized_pnl", 0) or 0 for t in trades)
        wins = sum(1 for t in trades if (t.get("realized_pnl", 0) or 0) > 0)
        win_rate = wins / len(trades) if trades else 0  # P0: 防止 ZeroDivisionError
        
        lines = [
            f"📊 FTSeek-US 周报 ({data.get('week_start', '')} ~ {data.get('week_end', '')})",
            f"{'='*40}",
            f"📈 本周交易: {len(trades)} | 胜率: {win_rate:.0%} | 盈亏: ${total_pnl:.0f}",
            f"🤖 分析模式: {analysis.get('mode', 'N/A')}",
        ]
        
        debate = analysis.get("debate_result", {})
        if isinstance(debate, dict):
            insights = debate.get("insights", [])
            if insights:
                lines.append("\n💡 周度洞察:")
                for i, insight in enumerate(insights[:3], 1):
                    lines.append(f"  {i}. {insight}")

        # 2026-09-18 (用户裁「日报/周报加阶段×方向×出场原因 + 延长时段单列」)
        _stage = ReviewRenderer._stage_section(trades)
        if _stage:
            lines.append("")
            lines.append(_stage)

        return "\n".join(lines)
    
    @staticmethod
    def render_monthly(data: Dict, analysis: Dict) -> str:
        """渲染月报"""
        trades = data.get("closed_trades", [])
        total_pnl = sum(t.get("realized_pnl", 0) or 0 for t in trades)
        wins = sum(1 for t in trades if (t.get("realized_pnl", 0) or 0) > 0)
        win_rate = wins / len(trades) if trades else 0  # P0: 防止 ZeroDivisionError
        
        lines = [
            f"📊 FTSeek-US 月报 ({data.get('year', '')}年{data.get('month', '')}月)",
            f"{'='*40}",
            f"📈 本月交易: {len(trades)} | 胜率: {win_rate:.0%} | 盈亏: ${total_pnl:.0f}",
        ]
        
        return "\n".join(lines)


# =====================================================================
#  编排器 (Orchestrator)
# =====================================================================

class ReviewOrchestrator:
    """
    复盘编排器 — 统一入口, 协调所有复盘周期
    
    使用方式:
        orchestrator = ReviewOrchestrator(notifier, agent_bridge)
        
        # 日复盘
        orchestrator.run_daily("2026-05-03")
        
        # 周复盘
        orchestrator.run_weekly("2026-05-01", "2026-05-05")
        
        # 月复盘
        orchestrator.run_monthly(2026, 4)
    """
    
    def __init__(self, notifier=None, agent_bridge=None):
        self.notifier = notifier
        self.agent_bridge = agent_bridge
        self.collector = ReviewDataCollector()
        self.analyst = ReviewAnalyst(agent_bridge=agent_bridge)
        self.issue_extractor = DebateIssueExtractor()
        self.validator = ValidationAgent()  # ★★★ Phase 3
        self.renderer = ReviewRenderer()
        self._lock = threading.Lock()
    
    def run_daily(self, date: str = None, push_report: bool = True) -> Dict:
        """运行日复盘 — 混合架构: Phase 1+2+3

        push_report=False: 只生成/返回 report_text, 不推送。调度器已先推一份
        `_format_daily_review` 日报 (2026-10-18 推送治理 P0: 原先同一复盘集群
        连推日报+Orchestrator 报告+次日提示+教训验证+指令效果 5 条)。
        """
        if date is None:
            # 2026-07-28 修复 (07-28.json 脏文件真凶): CST 缺省日期在 ET 晚间生成"明日"空复盘
            from app.utils.timezone import now_et as _rd_now_et
            date = _rd_now_et().strftime("%Y-%m-%d")
        
        logger.info(f"[Orchestrator] 开始日复盘: {date}")
        
        # 1. 数据采集 (基础)
        data = self.collector.collect_daily(date)
        logger.info(f"[Orchestrator] 采集完成: {len(data['closed_trades'])} 笔交易")
        
        # 2. 辩论分析 (Phase 1+2: RichContext + Multi-Model Debate)
        analysis = self.analyst.analyze(data)
        
        # ★★★ Phase 3: 验证辩论结论
        validation_result = None
        debate_results = analysis.get("debate_result", {})
        if isinstance(debate_results, dict) and debate_results:
            logger.info("[Orchestrator] 开始 Phase 3 验证辩论结论")
            validation_result = self.validator.validate_debate_results(debate_results, date)
            logger.info(
                f"[Orchestrator] 验证完成: {validation_result.get('validation_summary', 'N/A')}"
            )
        
        # 3. 渲染报告
        report_text = self.renderer.render_daily(data, analysis)
        
        # 4. 推送通知 (2026-10-18: push_report=False 时由调度器统一推送)
        if push_report and self.notifier and report_text:
            try:
                self.notifier.send_text(report_text)
                logger.info("[Orchestrator] 日报已推送")
            except Exception as e:
                logger.error(f"[Orchestrator] 推送失败: {e}")
        elif report_text:
            logger.info("[Orchestrator] 日报已生成, 推送由调度器统一发送 (push_report=False)")
        
        # 5. 提取教训 (复用 EOD 的逻辑)
        lessons_count = self._extract_lessons(analysis, data)

        # 5b. 2026-07-31 议题⑦ H1 简装 (DEB-cleanup-remaining, 用户裁"整体执行"):
        #   us.json 记忆恢复更新 — update_from_attribution 此前全仓零调用, us.json
        #   冻结 16 天而 debate memory_injector 每日活读 (喂过期经验)。
        #   结构映射: closed_trades → trade_attribution 条目 (lesson 留空, tagged_lessons
        #   以 pnl 权重记录); arbiter memory_updates 有则透传。失败不阻断复盘。
        try:
            from app.core.memory_manager import get_memory_manager as _gmm_h1
            _arb = analysis.get("arbiter_conclusion") or {}
            _attr_doc = {
                "date": date,
                "memory_updates": _arb.get("memory_updates", {}) if isinstance(_arb, dict) else {},
                "trade_attribution": [
                    {"symbol": t.get("symbol"), "pnl_pct": float(t.get("pnl_pct") or 0),
                     "lesson": "", "plan_aligned": None}
                    for t in (data.get("closed_trades") or []) if isinstance(t, dict)
                ],
            }
            _gmm_h1().update_from_attribution(_attr_doc)
            logger.info(f"[Orchestrator] us.json 记忆已更新 (H1: {len(_attr_doc['trade_attribution'])} 笔归因)")
        except Exception as _mm_e:
            logger.warning(f"[Orchestrator] 记忆更新失败 (不阻断复盘): {_mm_e}")
        
        # 从辩论结果提取结构化 Issue
        llm_issues = []
        if isinstance(debate_results, dict):
            llm_issues = self.issue_extractor.extract(debate_results, data)
        
        return {
            "date": date,
            "type": "daily",
            "trades": len(data["closed_trades"]),
            "analysis_mode": analysis.get("mode"),
            "lessons_extracted": lessons_count,
            "report_text": report_text,
            "llm_issues": llm_issues,
            # ★★★ 混合架构: 验证结果
            "validation_result": validation_result,
        }
    
    def run_weekly(self, week_start: str, week_end: str, push_report: bool = True) -> Dict:
        """运行周复盘 (push_report=False 时由调度器统一推送)"""
        logger.info(f"[Orchestrator] 开始周复盘: {week_start} ~ {week_end}")
        
        data = self.collector.collect_weekly(week_start, week_end)
        analysis = self.analyst.analyze(data)
        report_text = self.renderer.render_weekly(data, analysis)
        
        if push_report and self.notifier and report_text:
            try:
                self.notifier.send_text(report_text)
                logger.info("[Orchestrator] 周报已推送")
            except Exception as e:
                logger.error(f"[Orchestrator] 推送失败: {e}")
        elif report_text:
            logger.info("[Orchestrator] 周报已生成, 推送由调度器统一发送 (push_report=False)")
        
        return {
            "week_start": week_start,
            "week_end": week_end,
            "type": "weekly",
            "trades": len(data["closed_trades"]),
            "analysis_mode": analysis.get("mode"),
        }
    
    def run_monthly(self, year: int, month: int) -> Dict:
        """运行月复盘"""
        logger.info(f"[Orchestrator] 开始月复盘: {year}-{month}")
        
        data = self.collector.collect_monthly(year, month)
        analysis = self.analyst.analyze(data)
        report_text = self.renderer.render_monthly(data, analysis)
        
        if self.notifier and report_text:
            try:
                self.notifier.send_text(report_text)
                logger.info("[Orchestrator] 月报已推送")
            except Exception as e:
                logger.error(f"[Orchestrator] 推送失败: {e}")
        
        return {
            "year": year,
            "month": month,
            "type": "monthly",
            "trades": len(data["closed_trades"]),
        }
    
    def _extract_lessons(self, analysis: Dict, data: Dict) -> int:
        """从分析结果提取教训 → lessons DB"""
        # 2026-07-31 (DEB-feedback-loop A4②): 修读错字典 — actionable_fixes /
        #   final_conclusions 由 arbiter 产出, 落在 result["arbiter_conclusion"]
        #   (L1402); debate_result 是按角色 (bull/bear/auditor) 的字典, 恒无此二键
        #   → 07-07 P0 修字段名后 lessons 仍恒=0 的结构性根因. 优先读 arbiter_conclusion.
        debate = analysis.get("arbiter_conclusion") or analysis.get("debate_result", {})
        if not isinstance(debate, dict):
            return 0
        
        lessons = []

        # P0 修复 (2026-07-07): arbiter prompt 输出 actionable_fixes / final_conclusions，
        # 但旧代码读 adjustments / warnings → 字段名不匹配 → lessons 永远 = 0。
        # 现在对齐到实际 prompt schema (review_orchestrator.py L813-830)。

        # 从 actionable_fixes 提取（替代旧 adjustments）
        for fix in debate.get("actionable_fixes", [])[:5]:
            if not fix or not isinstance(fix, dict):
                continue
            fix_text = fix.get("fix", "")
            if not fix_text or len(fix_text) < 10:
                continue
            target = fix.get("target", "process")
            expected_impact = fix.get("expected_impact", "")
            conf = fix.get("confidence", 0.7)
            lessons.append({
                "lesson_text": f"[{target}] {fix_text[:180]}{f' → {expected_impact[:80]}' if expected_impact else ''}",
                "lesson_category": "trading",
                "lesson_subcategory": f"review_fix_{target}",
                "impact_score": min(0.9, max(0.5, conf)),
                "confidence": conf,
                "source_type": "review_orchestrator",
                "expiry_date": (datetime.now() + timedelta(days=14)).strftime("%Y-%m-%d"),
            })

        # 从 final_conclusions 提取（替代旧 warnings，含 priority 分级）
        for fc in debate.get("final_conclusions", [])[:5]:
            if not fc or not isinstance(fc, dict):
                continue
            conclusion = fc.get("conclusion", "")
            if not conclusion or len(conclusion) < 10:
                continue
            priority = fc.get("priority", "P2")
            eq = fc.get("evidence_quality", "weak")
            conf = fc.get("confidence", 0.6)
            reasoning = fc.get("reasoning", "")
            # P0/P1 作为高优教训，P2 作为一般教训
            impact = 0.8 if priority in ("P0", "P1") else 0.5
            lessons.append({
                "lesson_text": f"[{priority}|{eq}] {conclusion[:180]}{f' ({reasoning[:100]})' if reasoning else ''}",
                "lesson_category": "risk" if priority == "P0" else "trading",
                "lesson_subcategory": f"review_conclusion_{priority}",
                "impact_score": min(0.9, max(0.3, conf, impact)),
                "confidence": conf,
                "source_type": "review_orchestrator",
                "expiry_date": (datetime.now() + timedelta(days=14)).strftime("%Y-%m-%d"),
            })
        
        if not lessons:
            return 0
        
        # 写入 DB
        try:
            conn = sqlite3.connect(self.collector.db_path)
            persisted = 0
            for l in lessons:
                existing = conn.execute(
                    "SELECT id FROM lessons WHERE lesson_text = ? AND source_type = ?",
                    (l["lesson_text"], l["source_type"])
                ).fetchone()
                if existing:
                    continue
                conn.execute(
                    "INSERT INTO lessons "
                    "(lesson_text, lesson_category, lesson_subcategory, impact_score, confidence, "
                    " symbols, source_type, expiry_date, evidence) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        l["lesson_text"], l["lesson_category"], l["lesson_subcategory"],
                        l["impact_score"], l["confidence"],
                        json.dumps(l.get("symbols", [])), l["source_type"],
                        l["expiry_date"], "{}",
                    )
                )
                persisted += 1
            conn.commit()
            conn.close()
            logger.info(f"[Orchestrator] 教训提取: {len(lessons)} 候选, {persisted} 写入")
            return persisted
        except Exception as e:
            logger.warning(f"[Orchestrator] 教训写入失败: {e}")
            return 0


# =====================================================================
#  辩论结论验证器 (ValidationAgent) — Phase 3 of Hybrid Architecture
# =====================================================================

class ValidationAgent:
    """
    验证辩论结论的真实性 — 用代码/日志/DB 证据交叉验证
    
    Level 2 升级 (2026-05-05):
      - 支持结构化证据验证 (evidence_type + evidence_hint)
      - 自动执行证据提示中的验证操作
      - 区分: 模型自证证据 vs 独立验证证据
      - 评估证据质量: excellent/good/weak
    
    混合架构 Phase 3 (2026-05-05):
      - 读取辩论结果 (从 review response 或 debate file)
      - 对每个 claim 进行证据验证
      - 区分: 真实问题 (有证据) vs 幻觉 (无证据)
      - 评估修复建议的可行性
    """
    
    # 验证规则: 将辩论中的 claim 类型映射到验证方法
    VALIDATION_RULES = {
        "signal_quality": "_validate_signal_quality",
        "risk": "_validate_risk",
        "execution": "_validate_execution",
        "funnel": "_validate_funnel",
        "data_integrity": "_validate_data_integrity",
        "general": "_validate_general",
    }
    
    # 证据类型到验证方法的映射
    EVIDENCE_TYPE_HANDLERS = {
        "db_query": "_verify_db_evidence",
        "log_pattern": "_verify_log_evidence",
        "config_check": "_verify_config_evidence",
        "memory": "_verify_memory_evidence",
        "trend": "_verify_trend_evidence",
    }
    
    def __init__(self, db_path: str = None, decisions_db: str = None):
        self.db_path = db_path or DB_PATH
        self.decisions_db = decisions_db or DECISIONS_DB
        self._lock = threading.Lock()
    
    def _query(self, sql: str, params: tuple = (), db_path: str = None) -> List[Dict]:
        target = db_path or self.db_path
        try:
            conn = sqlite3.connect(target)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.warning(f"[ValidationAgent] 查询失败: {e}")
            return []
    
    def validate_debate_results(self, debate_results: Dict, date: str = None) -> Dict:
        """
        验证辩论结果中的每个 claim — Level 2: 支持结构化证据
        
        Args:
            debate_results: {
                "bull": {
                    "insights": [
                        {"claim": "...", "evidence_type": "db_query", "evidence_hint": "...", "confidence": 0.8},
                        "简单字符串 (兼容旧格式)",
                    ],
                    ...
                },
                ...
            }
            date: 复盘日期
        
        Returns:
            {
                "verified_issues": [...],     # 有证据支持的真实问题
                "unverified_claims": [...],   # 无证据的 claim (可能是幻觉)
                "evidence_quality_summary": { # Level 2: 证据质量统计
                    "excellent": 0,
                    "good": 0,
                    "weak": 0,
                },
                "confidence_score": float,    # 整体可信度 0-1
                "validation_summary": str,    # 人类可读的验证摘要
            }
        """
        verified = []
        unverified = []
        evidence_quality = {"excellent": 0, "good": 0, "weak": 0}
        
        for role in ["bull", "bear", "auditor"]:
            result = debate_results.get(role, {})
            if not isinstance(result, dict):
                continue
            
            # 验证 insights (兼容 Level 2 结构化格式和旧格式)
            for item in result.get("insights", []):
                v = self._validate_item(item, date, role)
                if v["verified"]:
                    verified.append(v)
                else:
                    unverified.append(v)
                # 统计证据质量
                eq = v.get("evidence_quality", "weak")
                if eq in evidence_quality:
                    evidence_quality[eq] += 1
            
            # 验证 root_causes
            for item in result.get("root_causes", []):
                v = self._validate_item(item, date, role, category="root_cause")
                if v["verified"]:
                    verified.append(v)
                else:
                    unverified.append(v)
                eq = v.get("evidence_quality", "weak")
                if eq in evidence_quality:
                    evidence_quality[eq] += 1
            
            # 验证 fixes/suggestions
            for item in result.get("fixes", result.get("suggestions", [])):
                v = self._validate_fix(item)
                if v.get("feasible"):
                    verified.append(v)
                else:
                    unverified.append(v)
        
        total = len(verified) + len(unverified)
        confidence = len(verified) / total if total > 0 else 0
        
        # Level 2: 证据质量评估
        total_evidence = sum(evidence_quality.values())
        if total_evidence > 0:
            quality_score = (evidence_quality["excellent"] * 1.0 + evidence_quality["good"] * 0.7 + evidence_quality["weak"] * 0.3) / total_evidence
        else:
            quality_score = 0
        
        overall_quality = "excellent" if quality_score > 0.8 else "good" if quality_score > 0.5 else "weak"
        
        return {
            "verified_issues": verified,
            "unverified_claims": unverified,
            "total_claims": total,
            "verified_count": len(verified),
            "evidence_quality_summary": evidence_quality,
            "evidence_quality_overall": overall_quality,
            "confidence_score": round(confidence, 2),
            "validation_summary": (
                f"验证完成: {len(verified)}/{total} 个 claim 有证据支持 "
                f"(可信度 {confidence:.0%}, 证据质量: {overall_quality})"
            ),
        }
    
    def _validate_item(self, item, date: str, role: str, category: str = "insight") -> Dict:
        """
        验证单个 item — Level 2: 兼容结构化证据和旧格式
        """
        # Level 2: 结构化证据格式
        if isinstance(item, dict):
            claim = item.get("claim", item.get("response", item.get("reason", "")))
            evidence_type = item.get("evidence_type", "")
            evidence_hint = item.get("evidence_hint", "")
            model_confidence = item.get("confidence", 0.5)
            
            if not claim or len(claim) < 5:
                return {"claim": str(item), "verified": False, "reason": "claim too short"}
            
            # 如果有证据提示, 尝试自动验证
            if evidence_type and evidence_hint:
                handler_name = self.EVIDENCE_TYPE_HANDLERS.get(evidence_type)
                if handler_name:
                    handler = getattr(self, handler_name, None)
                    if handler:
                        try:
                            evidence_result = handler(evidence_hint, claim, date)
                            if evidence_result.get("verified"):
                                return {
                                    "claim": claim,
                                    "category": category,
                                    "verified": True,
                                    "evidence_quality": "excellent" if evidence_result.get("direct") else "good",
                                    "evidence": evidence_result.get("evidence", evidence_hint),
                                    "model_confidence": model_confidence,
                                    "independent_verification": True,
                                    "severity": self._assess_severity_from_confidence(model_confidence),
                                }
                        except Exception as e:
                            logger.warning(f"[ValidationAgent] 证据验证失败: {e}")
            
            # 如果没有证据提示或验证失败, 使用旧方法验证
            cat = self._classify_claim(claim)
            validator_name = self.VALIDATION_RULES.get(cat, "_validate_general")
            validator = getattr(self, validator_name, self._validate_general)
            result = validator(claim, date, category)
            result["model_confidence"] = model_confidence
            result["evidence_quality"] = "good" if result.get("verified") else "weak"
            return result
        
        # 旧格式: 简单字符串
        if not isinstance(item, str) or len(item) < 10:
            return {"claim": str(item), "verified": False, "reason": "claim too short"}
        
        cat = self._classify_claim(item)
        validator_name = self.VALIDATION_RULES.get(cat, "_validate_general")
        validator = getattr(self, validator_name, self._validate_general)
        return validator(item, date, category)
    
    def _validate_claim(self, claim: str, date: str = None, category: str = "insight") -> Dict:
        """验证单个 claim 的真实性"""
        if not isinstance(claim, str) or len(claim) < 10:
            return {"claim": claim, "verified": False, "reason": "claim too short"}
        
        # 根据 claim 内容自动分类并选择验证方法
        cat = self._classify_claim(claim)
        validator_name = self.VALIDATION_RULES.get(cat, "_validate_general")
        validator = getattr(self, validator_name, self._validate_general)
        
        return validator(claim, date, category)
    
    def _classify_claim(self, claim: str) -> str:
        """自动分类 claim"""
        text = claim.lower()
        for keywords, category in DebateIssueExtractor.KEYWORD_CATEGORY_MAP.items():
            if any(kw.lower() in text for kw in keywords):
                return category
        return "general"
    
    def _validate_signal_quality(self, claim: str, date: str, category: str) -> Dict:
        """验证信号质量相关 claim — 检查 DB 中信号命中率"""
        if date:
            # 2026-08-28 出场日记账 (同 _validate_general 口径): 按出场日归集 +
            # 净额 — 隔夜仓当日出场不计入会错判胜率 → severity 错判。
            hits = self._query(
                "SELECT COUNT(*) as total, "
                "SUM(CASE WHEN COALESCE(pnl_net, realized_pnl) > 0 THEN 1 ELSE 0 END) as wins "
                "FROM trade_records WHERE substr(exit_time, 1, 10) = ? AND exit_price > 0",
                (date,)
            )
            if hits and hits[0]["total"] > 0:
                wr = hits[0]["wins"] / hits[0]["total"]
                return {
                    "claim": claim,
                    "category": "signal_quality",
                    "verified": True,
                    "evidence": f"当日 {hits[0]['total']} 笔交易, 胜率 {wr:.0%}",
                    "severity": "P0" if wr < 0.2 else "P1" if wr < 0.35 else "P2",
                }
        
        return {"claim": claim, "category": "signal_quality", "verified": False, "reason": "no trade data"}
    
    def _validate_risk(self, claim: str, date: str, category: str) -> Dict:
        """验证风控相关 claim — 检查资金状态和回撤"""
        capital = self._query(
            "SELECT current_equity, peak_equity, drawdown_pct, water_level "
            "FROM capital_state ORDER BY last_update DESC LIMIT 1"
        )
        if capital:
            c = capital[0]
            # DEB-20260904 #218: drawdown_pct 为 NULL 时 dict.get default 不生效,
            # 下方 dd < -0.1 比较会 TypeError — 显式回退 0.0
            dd = c.get("drawdown_pct") or 0.0
            return {
                "claim": claim,
                "category": "risk",
                "verified": True,
                "evidence": f"equity={c.get('current_equity', 'N/A')}, drawdown={dd:.1%}, level={c.get('water_level', 'N/A')}",
                "severity": "P0" if dd < -0.1 else "P1" if dd < -0.05 else "P2",
            }
        
        return {"claim": claim, "category": "risk", "verified": False, "reason": "no capital data"}
    
    def _validate_execution(self, claim: str, date: str, category: str) -> Dict:
        """验证执行相关 claim — 检查日志中的执行异常"""
        log_path = PROJECT_ROOT / "logs" / "ftseek_us.log"
        evidence_found = False
        error_count = 0
        
        try:
            if log_path.exists() and date:
                with open(log_path, "r") as f:
                    lines = f.readlines()[-2000:]
                
                from app.utils.timezone import now_et as _lg_now_et
                # DEB-20260903 #132: 用传入复盘 date 而非当日 — 原 now_et() 当日使
                # 历史复盘日志匹配永远落空, 验证结果必然错误
                today = date or _lg_now_et().strftime("%Y-%m-%d")
                keywords = ["滑点", "重复", "ghost", "幽灵", "持仓", "对账", "同步",
                           "slippage", "duplicate", "ghost", "reconcil", "sync"]

                for line in lines:
                    if today in line and any(kw in line.lower() for kw in keywords):
                        evidence_found = True
                        error_count += 1
                        # DEB-20260903 #132: 移除 break — 原使 error_count 恒 ≤1 失去计数意义
        except Exception:
            pass
        
        return {
            "claim": claim,
            "category": "execution",
            "verified": evidence_found,
            "evidence": f"日志中发现 {error_count} 条相关异常" if evidence_found else "日志中未发现相关异常",
            "severity": "P1" if evidence_found else "P2",
        }
    
    def _validate_funnel(self, claim: str, date: str, category: str) -> Dict:
        """验证漏斗相关 claim — 检查决策漏斗数据"""
        if date:
            # DEB-20260904 #219: decisions.db 07-12 停写恒 0 → 漏斗 claim 验证恒
            # 'no decision data'。采集层 (collect_daily:138 / _build_decision_funnel)
            # 已于 2026-08-01 迁 playbook_instructions, 验证层同步迁移 (主库同源);
            # 方向域为 BUY/SELL_SHORT/SKIP, actionable = 非 SKIP。
            decisions = self._query(
                "SELECT COUNT(*) as total, "
                "SUM(CASE WHEN direction != 'SKIP' THEN 1 ELSE 0 END) as actionable "
                "FROM playbook_instructions WHERE date = ?",
                (date,)
            )
            if decisions and decisions[0]["total"] > 0:
                d = decisions[0]
                actionable_pct = d["actionable"] / d["total"]
                return {
                    "claim": claim,
                    "category": "funnel",
                    "verified": True,
                    "evidence": f"当日 {d['total']} 个决策, {d['actionable']} 个 actionable ({actionable_pct:.0%})",
                    "severity": "P1" if actionable_pct < 0.3 else "P2",
                }
        
        return {"claim": claim, "category": "funnel", "verified": False, "reason": "no decision data"}
    
    def _validate_data_integrity(self, claim: str, date: str, category: str) -> Dict:
        """验证数据完整性 claim — 检查心跳/连接状态"""
        log_path = PROJECT_ROOT / "logs" / "ftseek_us.log"
        evidence_found = False
        
        try:
            if log_path.exists():
                with open(log_path, "r") as f:
                    lines = f.readlines()[-500:]
                
                # DEB-20260904 #219 补充: 原按 now_et() 当日过滤 — 历史日期复盘
                # 扫错天; 且日志行日期为 CST, ET 复盘日 D 落在 CST [D 12:00, D+1 13:00)
                # → 候选 CST 日期 {D, D+1} 一并匹配
                from datetime import datetime as _dt_lg, timedelta as _td_lg
                _d0 = _dt_lg.strptime(date, "%Y-%m-%d").date()
                _date_candidates = {
                    _d0.strftime("%Y-%m-%d"), (_d0 + _td_lg(days=1)).strftime("%Y-%m-%d"),
                }
                keywords = ["timeout", "connection", "refused", "failed", "error",
                           "断流", "降级", "不可用", "熔断"]
                
                for line in lines:
                    if any(ds in line for ds in _date_candidates) and any(kw in line.lower() for kw in keywords):
                        evidence_found = True
                        break
        except Exception:
            pass
        
        return {
            "claim": claim,
            "category": "data_integrity",
            "verified": evidence_found,
            "evidence": "日志中发现数据异常迹象" if evidence_found else "日志中未发现数据异常",
            "severity": "P1" if evidence_found else "P2",
        }
    
    def _validate_general(self, claim: str, date: str, category: str) -> Dict:
        """通用验证 — 检查交易数据是否支持 claim"""
        if date:
            # 2026-08-27 出场日记账 (同 AccountCircuitBreaker 口径): 当日总盈亏须按
            # 出场日归集, 否则隔夜仓当日出场盈亏漏记会错判 claim 真伪。
            trades = self._query(
                "SELECT COUNT(*) as total, SUM(COALESCE(pnl_net, realized_pnl)) as pnl "
                "FROM trade_records WHERE substr(exit_time, 1, 10) = ? AND exit_price > 0",
                (date,)
            )
            if trades and trades[0]["total"] > 0:
                return {
                    "claim": claim,
                    "category": category,
                    "verified": True,
                    "evidence": f"当日 {trades[0]['total']} 笔交易, 总盈亏 ${trades[0]['pnl']:.0f}",
                    "severity": "P1" if trades[0]["pnl"] < 0 else "P2",
                }
        
        return {"claim": claim, "category": category, "verified": False, "reason": "no supporting data"}
    
    def _validate_fix(self, fix_claim) -> Dict:
        """评估修复建议的可行性 — Level 2: 兼容结构化格式"""
        # Level 2: 结构化格式
        if isinstance(fix_claim, dict):
            claim = fix_claim.get("claim", fix_claim.get("fix", ""))
            target = fix_claim.get("target", "")
            effort = fix_claim.get("effort", "high")
            confidence = fix_claim.get("confidence", 0.5)
            
            has_code_ref = any(kw in claim.lower() for kw in [
                "config", "yaml", "参数", "threshold", "阈值", "修改", "调整",
                "engine", "pipeline", "代码", "module"
            ]) if claim else False
            
            return {
                "claim": claim,
                "category": "fix",
                "feasible": has_code_ref or target in ["config", "code"],
                "reason": "包含代码/配置变更" if has_code_ref else "缺乏具体实现细节",
                "estimated_effort": effort if effort in ["low", "medium", "high"] else ("low" if has_code_ref else "high"),
                "model_confidence": confidence,
            }
        
        # 旧格式: 简单字符串
        if not isinstance(fix_claim, str):
            return {"claim": str(fix_claim), "category": "fix", "feasible": False, "reason": "invalid format"}
        
        has_code_ref = any(kw in fix_claim.lower() for kw in [
            "config", "yaml", "参数", "threshold", "阈值", "修改", "调整",
            "engine", "pipeline", "代码", "module"
        ])
        
        return {
            "claim": fix_claim,
            "category": "fix",
            "feasible": has_code_ref,
            "reason": "包含代码/配置变更" if has_code_ref else "缺乏具体实现细节",
            "estimated_effort": "low" if has_code_ref else "high",
        }
    
    # =====================================================================
    # Level 2: 证据验证方法
    # =====================================================================
    
    def _verify_db_evidence(self, hint: str, claim: str, date: str) -> Dict:
        """验证 DB 类型证据 — 执行 SQL 查询"""
        # 从 hint 中提取关键词并构建简单查询
        # 支持的 hint 格式: "trade_records WHERE exit_reason IS NOT NULL", "胜率", "PRE_CLOSE_EXIT" 等
        try:
            if "trade_records" in hint.lower() or "trade" in hint.lower():
                # 通用交易查询
                if date:
                    # 2026-08-28 出场日记账 (同 _validate_general 口径): 按出场日
                    # 归集 + 净额 + exit_price>0 (原缺, 未出场行也进 COUNT/SUM)。
                    result = self._query(
                        "SELECT COUNT(*) as total, "
                        "SUM(CASE WHEN COALESCE(pnl_net, realized_pnl) > 0 THEN 1 ELSE 0 END) as wins, "
                        "COALESCE(SUM(COALESCE(pnl_net, realized_pnl)), 0) as total_pnl "
                        "FROM trade_records WHERE substr(exit_time, 1, 10) = ? AND exit_price > 0",
                        (date,)
                    )
                    if result and result[0]["total"] > 0:
                        return {
                            "verified": True,
                            "direct": True,
                            "evidence": f"{result[0]['total']}笔交易, 胜率{result[0]['wins']/result[0]['total']:.0%}, 盈亏${result[0]['total_pnl']:.0f}",
                        }
            elif "decision" in hint.lower():
                if date:
                    # DEB-20260904 #219: decisions.db 停写 → 同 _validate_funnel
                    # 改读 playbook_instructions (主库, 采集层同源)
                    result = self._query(
                        "SELECT COUNT(*) as total FROM playbook_instructions WHERE date = ?",
                        (date,)
                    )
                    if result:
                        return {
                            "verified": True,
                            "direct": True,
                            "evidence": f"{result[0]['total']}个决策",
                        }
            
            # Fallback: 通用计数查询
            return {"verified": False, "direct": False, "evidence": "DB 查询未匹配"}
        except Exception as e:
            return {"verified": False, "direct": False, "evidence": f"DB 查询失败: {str(e)[:100]}"}
    
    def _verify_log_evidence(self, hint: str, claim: str, date: str) -> Dict:
        """验证日志类型证据 — 搜索日志模式"""
        log_path = PROJECT_ROOT / "logs" / "ftseek_us.log"
        try:
            if log_path.exists():
                with open(log_path, "r") as f:
                    lines = f.readlines()[-2000:]
                
                from app.utils.timezone import now_et as _lg_now_et
                today = _lg_now_et().strftime("%Y-%m-%d")  # 2026-07-28: CST→ET (日期切片口径)
                # 提取 hint 中的关键词
                keywords = [k for k in hint.split() if len(k) > 2]
                match_count = 0
                for line in lines:
                    if today in line and any(kw.lower() in line.lower() for kw in keywords):
                        match_count += 1
                
                if match_count > 0:
                    return {
                        "verified": True,
                        "direct": True,
                        "evidence": f"日志中发现 {match_count} 条匹配记录",
                    }
            
            return {"verified": False, "direct": False, "evidence": "日志中未发现匹配"}
        except Exception as e:
            return {"verified": False, "direct": False, "evidence": f"日志搜索失败: {str(e)[:100]}"}
    
    def _verify_config_evidence(self, hint: str, claim: str, date: str) -> Dict:
        """验证配置类型证据 — 检查 unified_config.yaml"""
        config_path = PROJECT_ROOT / "config" / "unified_config.yaml"
        try:
            if config_path.exists():
                with open(config_path, "r") as f:
                    config_content = f.read()
                
                # 提取 hint 中的关键词
                keywords = [k for k in hint.split() if len(k) > 2]
                found = any(kw.lower() in config_content.lower() for kw in keywords)
                
                if found:
                    return {
                        "verified": True,
                        "direct": True,
                        "evidence": f"配置中存在关键词: {', '.join(keywords[:3])}",
                    }
            
            return {"verified": False, "direct": False, "evidence": "配置中未找到关键词"}
        except Exception as e:
            return {"verified": False, "direct": False, "evidence": f"配置检查失败: {str(e)[:100]}"}
    
    def _verify_memory_evidence(self, hint: str, claim: str, date: str) -> Dict:
        """验证记忆类型证据 — 检查 us.json"""
        try:
            with open(MEMORY_FILE, "r") as f:
                mem = json.load(f)
            
            # 提取 hint 中的关键词
            keywords = [k for k in hint.split() if len(k) > 2]
            mem_text = json.dumps(mem, ensure_ascii=False).lower()
            found = any(kw.lower() in mem_text for kw in keywords)
            
            if found:
                return {
                    "verified": True,
                    "direct": True,
                    "evidence": f"记忆中存在相关记录",
                }
            
            return {"verified": False, "direct": False, "evidence": "记忆中未找到相关记录"}
        except Exception as e:
            return {"verified": False, "direct": False, "evidence": f"记忆检查失败: {str(e)[:100]}"}
    
    def _verify_trend_evidence(self, hint: str, claim: str, date: str) -> Dict:
        """验证趋势类型证据 — 检查近期性能趋势"""
        try:
            if date:
                # DEB-20260904 #215: 改出场日归集 + 净额口径 (同 _validate_general /
                #   _verify_db_evidence) — 原按进场日 + 毛额, 趋势证据与验证链口径分裂
                trend = self._query(
                    "SELECT substr(exit_time, 1, 10) as trade_date, COUNT(*) as trades, "
                    "SUM(CASE WHEN COALESCE(pnl_net, realized_pnl) > 0 THEN 1 ELSE 0 END) as wins "
                    "FROM trade_records WHERE exit_reason IS NOT NULL "
                    "AND substr(exit_time, 1, 10) >= date(?, '-7 days') "
                    "AND substr(exit_time, 1, 10) <= ? "
                    "GROUP BY substr(exit_time, 1, 10) ORDER BY trade_date",
                    (date, date)
                )
                if trend and len(trend) >= 3:
                    win_rates = [t["wins"]/t["trades"] if t["trades"] > 0 else 0 for t in trend]
                    return {
                        "verified": True,
                        "direct": True,
                        "evidence": f"7天趋势: {[f'{wr:.0%}' for wr in win_rates]}",
                    }
            
            return {"verified": False, "direct": False, "evidence": "趋势数据不足"}
        except Exception as e:
            return {"verified": False, "direct": False, "evidence": f"趋势验证失败: {str(e)[:100]}"}
    
    def _assess_severity_from_confidence(self, confidence: float) -> str:
        """根据模型置信度评估严重性"""
        if confidence >= 0.85:
            return "P0"
        elif confidence >= 0.7:
            return "P1"
        else:
            return "P2"


# =====================================================================
#  模块级单例
# =====================================================================

_orchestrator: Optional[ReviewOrchestrator] = None
_orchestrator_lock = threading.Lock()


def get_review_orchestrator(notifier=None, agent_bridge=None) -> ReviewOrchestrator:
    global _orchestrator
    # P0 修复 (2026-05-03): 加锁防止并发初始化竞态
    with _orchestrator_lock:
        if _orchestrator is None:
            _orchestrator = ReviewOrchestrator(notifier=notifier, agent_bridge=agent_bridge)
        else:
            # DEB-20260904 #220: 单例已建时允许晚绑定依赖 —
            # 原实现静默忽略后续传入的 notifier/agent_bridge
            if notifier is not None and getattr(_orchestrator, "notifier", None) is None:
                _orchestrator.notifier = notifier
            if agent_bridge is not None and getattr(_orchestrator, "agent_bridge", None) is None:
                _orchestrator.agent_bridge = agent_bridge
    return _orchestrator


def reset_review_orchestrator():
    global _orchestrator
    with _orchestrator_lock:
        _orchestrator = None
