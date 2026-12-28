"""
Playbook Factor Analyzer — 双层因子分析 + 贝叶斯估计

核心功能 (spec 6.3):
  1. Layer A: 单因子贡献分析 (每个 condition 的胜率/盈亏)
  2. Layer B: 条件对分析 (两个 condition 组合的胜率)
  3. Layer C: 精确组合 (≥5 次的完整条件组合)
  4. 贝叶斯二项分布估计 (Beta-Binomial, 小样本更可靠)
  5. 因子判定: positive / negative / observing

Usage:
  from app.playbook.factor_analyzer import FactorAnalyzer

  analyzer = FactorAnalyzer(playbook_db)
  analyzer.update_all_stats()
  report = analyzer.generate_factor_report()
"""
import logging
import json
import hashlib
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from collections import defaultdict

from app.playbook.db import PlaybookDB

logger = logging.getLogger(__name__)

# [RFC-112] 有明确盈亏方向的 outcome — 与 horizon_return_model.py:64 同源同口径
#   (那里显式 "只保留真实交易结果，排除 missed / void / skipped 等伪结果")。
#   注意 void 不含: 实测 void 19 笔中 9 笔 pnl≠0 (真实盈亏, 靠 compute_trade_stats 的
#   `or pnl != 0` 兜住进 wins/losses)、10 笔 pnl=0 (非结果行) → 不能整类划入。
_DECIDED_OUTCOMES = {"win", "loss"}


def _is_cross_day(row: Dict) -> bool:
    """跨日持有行: execution_time 与 exit_time 不在同一日历日 (时间戳缺失 → 否)。

    与 PlaybookDB.get_instructions_with_outcome(same_day_only=True) 的 SQL 判据同源
    (两者都只看日期前 10 位, 即带偏移的本地日期)。
    """
    et = str(row.get("execution_time") or "")
    xt = str(row.get("exit_time") or "")
    if len(et) < 10 or len(xt) < 10:
        return False
    return et[:10] != xt[:10]


@dataclass
class BayesianEstimate:
    """贝叶斯二项分布估计结果"""
    mean: float           # 后验均值
    lower_95: float       # 95% 可信区间下界
    upper_95: float       # 95% 可信区间上界


@dataclass
class TradeStats:
    """交易统计汇总

    口径 (2026-09-26 RFC-112 分母污染修复):
      total       = 全部指令数 (含未成交) — 仅作"信号出现次数"与 min-sample 门槛用
      nonoutcome  = 非结果行数 (outcome=missed/already_held/void, 从未成交, pnl=0)
      n_decided   = wins + losses = 真实成交且有盈亏方向的笔数 ← 胜率/贝叶斯/均笔的分母
    旧版 win_rate = wins/total、bayesian(wins, total) 把 nonoutcome 计入分母
    (贝叶斯内部 losses = total - wins ⇒ 未成交被当成亏损), 实测压低 WR 8~24pp,
    令 5 个真实 WR≥50% 的因子被错判 verdict=negative。
    本口径与仓内既有两处一致: app/metrics/unified_trade_metrics.py:116
    (win_rate = wins/(wins+losses)) 与 app/playbook/horizon_return_model.py:64
    (显式排除 missed/void/skipped 伪结果)。
    """
    total: int = 0
    wins: int = 0
    losses: int = 0
    nonoutcome: int = 0
    total_pnl: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    max_win: float = 0.0
    max_loss: float = 0.0
    pnls: List[float] = field(default_factory=list)

    @property
    def n_decided(self) -> int:
        """有真实盈亏方向的笔数 (胜率/贝叶斯/均笔的唯一合法分母)"""
        return self.wins + self.losses

    @property
    def win_rate(self) -> float:
        return self.wins / self.n_decided if self.n_decided > 0 else 0

    @property
    def avg_pnl(self) -> float:
        return self.total_pnl / self.n_decided if self.n_decided > 0 else 0

    @property
    def avg_pnl_pct(self) -> float:
        """平均盈亏百分比 (需要 pnl_pct 数据)"""
        return 0.0  # Computed separately when data available

    @property
    def profit_factor(self) -> float:
        if self.gross_loss <= 0:
            return float('inf') if self.gross_profit > 0 else 0
        return self.gross_profit / abs(self.gross_loss)


def bayesian_binomial(
    wins: int,
    total: int,
    prior_alpha: float = 1.0,
    prior_beta: float = 1.0,
) -> BayesianEstimate:
    """
    贝叶斯二项分布估计 (Beta-Binomial)

    先验: Beta(prior_alpha, prior_beta) = 均匀分布 Beta(1,1) (无信息先验)
    后验: Beta(prior_alpha + wins, prior_beta + losses)

    小样本示例:
      20笔16胜 → 后验均值 = (1+16)/(2+20) = 77.3%
      CI = [55%, 92%] (宽区间反映不确定性)

    大样本示例:
      100笔72胜 → 后验均值 = (1+72)/(2+100) = 71.6%
      CI = [62%, 80%] (窄区间, 高确定性)
    """
    if total <= 0:
        return BayesianEstimate(mean=0.5, lower_95=0.0, upper_95=1.0)

    losses = total - wins
    alpha = prior_alpha + wins
    beta = prior_beta + losses

    mean = alpha / (alpha + beta)

    try:
        from scipy.stats import beta as beta_dist
        lower = beta_dist.ppf(0.025, alpha, beta)
        upper = beta_dist.ppf(0.975, alpha, beta)
    except ImportError:
        # Fallback: normal approximation for large samples
        import math
        std = math.sqrt(mean * (1 - mean) / (alpha + beta))
        lower = max(0, mean - 1.96 * std)
        upper = min(1, mean + 1.96 * std)

    return BayesianEstimate(
        mean=round(mean, 4),
        lower_95=round(lower, 4),
        upper_95=round(upper, 4),
    )


def classify_factor(bayesian: BayesianEstimate, stats: TradeStats) -> str:
    """
    因子判定规则 (使用贝叶斯区间而非 naive 胜率):

    | 条件 | 判定 |
    |------|------|
    | 贝叶斯下界 > 55% 且 profit_factor > 1.2 | positive |
    | 贝叶斯上界 < 45% 或 profit_factor < 0.8 | negative |
    | 其他 | observing |
    """
    pf = stats.profit_factor

    if bayesian.lower_95 > 0.55 and pf > 1.2:
        return "positive"
    elif bayesian.upper_95 < 0.45 or (pf < 0.8 and pf > 0):
        return "negative"
    else:
        return "observing"


def compute_trade_stats(trades: List[Dict]) -> TradeStats:
    """从交易记录列表计算统计数据

    [RFC-112] 分母污染修复: 非结果行 (outcome=missed/already_held 等从未成交、pnl=0)
      计入 stats.total (信号出现次数) 但计入 nonoutcome, 不进 wins/losses ⇒
      win_rate / avg_pnl / 贝叶斯分母只用 n_decided。
      pnl≠0 的行即使 outcome 非 win/loss (实测 void 8 笔有真实盈亏) 仍计入 wins/losses,
      口径修复不得丢真实盈亏。
    """
    stats = TradeStats()

    for t in trades:
        pnl = t.get("pnl", 0) or 0
        outcome = t.get("outcome", "")

        stats.total += 1
        stats.total_pnl += pnl

        if outcome in _DECIDED_OUTCOMES or pnl != 0:
            if outcome == "win" or pnl > 0:
                stats.wins += 1
                stats.gross_profit += pnl
                stats.max_win = max(stats.max_win, pnl)
            else:
                stats.losses += 1
                stats.gross_loss += abs(pnl)
                stats.max_loss = min(stats.max_loss, pnl)
            stats.pnls.append(pnl)
        else:
            # 从未成交 / 无盈亏方向 → 不得进入胜率分母 (旧版把它当亏损算)
            stats.nonoutcome += 1

    return stats


def hash_conditions(conditions: List[str]) -> str:
    """对条件列表生成确定性 hash"""
    sorted_conds = sorted(conditions)
    key = "|".join(sorted_conds)
    return hashlib.md5(key.encode()).hexdigest()[:12]


class FactorAnalyzer:
    """双层因子分析器"""

    def __init__(self, playbook_db: PlaybookDB = None):
        self.db = playbook_db or PlaybookDB()

    def update_all_stats(self, days_back: int = 90) -> Dict[str, int]:
        """
        更新所有因子统计 (主入口)

        流程:
        1. 获取有结果的指令 (非 SKIP, 非 holding) —— verdict 口径只取**同日平仓**行
        2. Layer A: 单因子分析
        3. Layer B: 条件对分析
        4. Layer C: 精确组合 (≥5 次)
        5. 跨日持有行 (隔夜臂) 另写 analysis_level='single_overnight' —— 只记录, 不入 verdict

        [RFC-232] 为什么分层: 跨日行 = 「收盘时仍水下」才获豁免的隔夜臂 (W_WEEK /
        再入场首夜, 见 app/playbook/overnight_decision.py), 按浮亏选样 ⇒ 与同日平仓行
        混池会把豁免臂的亏损记到触发因子头上 (实测 900 行窗: 日内 412 笔 +$3,098/PF 1.82,
        跨日 73 笔 −$5,863/PF 0.19; 分层后 6 个因子 verdict 由 negative 翻 positive)。

        Returns:
            {"single": N, "pair": N, "combo": N, "single_overnight": N} 更新数量
        """
        # 两池必须是同一 LIMIT 窗口的完整分区。若分别查询并在 SQL 过滤后再 LIMIT，
        # 同日池会越过原窗口补进更旧记录，且两次查询之间的新写入也会破坏一致性。
        all_results = self.db.get_instructions_with_outcome(days_back=days_back)
        overnight = [r for r in all_results if _is_cross_day(r)]
        results = [r for r in all_results if not _is_cross_day(r)]
        if not results and not overnight:
            logger.info("No results to analyze")
            return {"single": 0, "pair": 0, "combo": 0, "single_overnight": 0}

        logger.info(f"Analyzing {len(results)} intraday instructions (+{len(overnight)} cross-day)")

        single_count = self._update_single_factors(results)
        pair_count = self._update_pair_factors(results)
        combo_count = self._update_exact_combos(results)
        overnight_count = (self._update_single_factors(overnight, analysis_level="single_overnight")
                           if overnight else 0)

        logger.info(f"Factor stats updated: single={single_count}, pair={pair_count}, "
                    f"combo={combo_count}, single_overnight={overnight_count}")
        return {"single": single_count, "pair": pair_count, "combo": combo_count,
                "single_overnight": overnight_count}

    def _update_single_factors(self, results: List[Dict],
                               analysis_level: str = "single") -> int:
        """Layer A: 单因子贡献分析 (analysis_level='single_overnight' = 跨日臂, 只记录)"""
        factor_trades = defaultdict(list)

        for r in results:
            conditions = self._parse_conditions(r.get("conditions_json"))
            for condition in conditions:
                factor_trades[condition].append(r)

        count = 0
        for factor_key, trades in factor_trades.items():
            stats = compute_trade_stats(trades)
            bayesian = bayesian_binomial(stats.wins, stats.n_decided)
            verdict = classify_factor(bayesian, stats)

            self.db.upsert_factor_stat({
                "factor_key": factor_key,
                "analysis_level": analysis_level,
                "total_trades": stats.total,
                "wins": stats.wins,
                "losses": stats.losses,
                "win_rate": round(stats.win_rate, 4),
                "avg_pnl": round(stats.avg_pnl, 2),
                "total_pnl": round(stats.total_pnl, 2),
                "profit_factor": round(stats.profit_factor, 2) if stats.profit_factor != float('inf') else 999.0,
                "max_win": round(stats.max_win, 2),
                "max_loss": round(stats.max_loss, 2),
                "bayesian_win_rate": bayesian.mean,
                "bayesian_lower": bayesian.lower_95,
                "bayesian_upper": bayesian.upper_95,
                "effective_sample_size": stats.n_decided,
                "verdict": verdict,
            })
            count += 1

        return count

    def _update_pair_factors(self, results: List[Dict]) -> int:
        """Layer B: 条件对分析"""
        pair_trades = defaultdict(list)

        for r in results:
            conditions = sorted(self._parse_conditions(r.get("conditions_json")))
            # 生成所有两两组合
            for i in range(len(conditions)):
                for j in range(i + 1, len(conditions)):
                    pair_key = f"{conditions[i]}|{conditions[j]}"
                    pair_trades[pair_key].append(r)

        count = 0
        for pair_key, trades in pair_trades.items():
            if len(trades) < 3:
                continue  # 样本太少, 跳过

            stats = compute_trade_stats(trades)
            bayesian = bayesian_binomial(stats.wins, stats.n_decided)
            verdict = classify_factor(bayesian, stats)

            co_factors = pair_key.split("|")

            self.db.upsert_factor_stat({
                "factor_key": pair_key,
                "analysis_level": "pair",
                "co_factors": co_factors,
                "total_trades": stats.total,
                "wins": stats.wins,
                "losses": stats.losses,
                "win_rate": round(stats.win_rate, 4),
                "avg_pnl": round(stats.avg_pnl, 2),
                "total_pnl": round(stats.total_pnl, 2),
                "profit_factor": round(stats.profit_factor, 2) if stats.profit_factor != float('inf') else 999.0,
                "max_win": round(stats.max_win, 2),
                "max_loss": round(stats.max_loss, 2),
                "bayesian_win_rate": bayesian.mean,
                "bayesian_lower": bayesian.lower_95,
                "bayesian_upper": bayesian.upper_95,
                "effective_sample_size": stats.n_decided,
                "verdict": verdict,
            })
            count += 1

        return count

    def _update_exact_combos(self, results: List[Dict]) -> int:
        """Layer C: 精确组合 (≥5 次)"""
        combo_trades = defaultdict(list)

        for r in results:
            conditions = sorted(self._parse_conditions(r.get("conditions_json")))
            if len(conditions) < 2:
                continue
            combo_key = hash_conditions(conditions)
            combo_trades[combo_key].append({
                "conditions": conditions,
                "trades": [r],
            })

        count = 0
        for combo_key, entries in combo_trades.items():
            # 收集所有交易
            all_trades = []
            conditions = entries[0]["conditions"]
            for entry in entries:
                all_trades.extend(entry["trades"])

            if len(all_trades) < 5:
                continue  # 样本不足

            stats = compute_trade_stats(all_trades)
            bayesian = bayesian_binomial(stats.wins, stats.n_decided)

            # 判定状态
            pf = stats.profit_factor
            if bayesian.lower_95 > 0.55 and pf > 1.2:
                status = "active"
            elif bayesian.upper_95 < 0.45 or (pf < 0.8 and pf > 0):
                status = "retired"
            else:
                status = "observing"

            from app.utils.timezone import now_utc
            now = now_utc().isoformat()

            self.db.upsert_pattern({
                "pattern_key": combo_key,
                "conditions": conditions,
                "total_trades": stats.total,
                "wins": stats.wins,
                "losses": stats.losses,
                "win_rate": round(stats.win_rate, 4),
                "avg_pnl": round(stats.avg_pnl, 2),
                "max_win": round(stats.max_win, 2),
                "max_loss": round(stats.max_loss, 2),
                "profit_factor": round(pf, 2) if pf != float('inf') else 999.0,
                "bayesian_win_rate": bayesian.mean,
                "bayesian_lower": bayesian.lower_95,
                "bayesian_upper": bayesian.upper_95,
                "status": status,
                "last_seen": now,
            })
            count += 1

        return count

    def update_horizon_stats(self, days_back: int = 90) -> Dict[str, int]:
        """
        更新 horizon 收益统计 (供 HorizonSelector 使用)

        Args:
            days_back: 回溯天数

        Returns:
            {\"updated\": int}
        """
        from app.playbook.horizon_return_model import HorizonReturnModel
        model = HorizonReturnModel(self.db)
        return model.update(days_back=days_back)

    def generate_factor_report(self) -> Dict[str, Any]:
        """
        生成因子分析报告 (用于周报 + LLM prompt)

        Returns:
            {
                \"positive_singles\": [...],
                \"negative_singles\": [...],
                \"positive_pairs\": [...],
                \"negative_pairs\": [...],
                \"observing_singles\": [...],
                \"active_patterns\": [...],
                \"retired_patterns\": [...],
                \"summary\": {...},
            }
        """
        single_stats = self.db.get_factor_stats(level="single")
        pair_stats = self.db.get_factor_stats(level="pair")

        positive_singles = [s for s in single_stats if s.get("verdict") == "positive"]
        negative_singles = [s for s in single_stats if s.get("verdict") == "negative"]
        observing_singles = [s for s in single_stats if s.get("verdict") == "observing"]

        positive_pairs = [s for s in pair_stats if s.get("verdict") == "positive"]
        negative_pairs = [s for s in pair_stats if s.get("verdict") == "negative"]

        active_patterns = self.db.get_patterns(status="active")
        retired_patterns = self.db.get_patterns(status="retired")

        # 排序: 按 total_trades 降序
        for lst in [positive_singles, negative_singles, positive_pairs, negative_pairs]:
            lst.sort(key=lambda x: x.get("total_trades", 0), reverse=True)

        # 汇总
        total_single_trades = sum(s.get("total_trades", 0) for s in single_stats)
        total_pair_trades = sum(s.get("total_trades", 0) for s in pair_stats)

        return {
            "positive_singles": positive_singles,
            "negative_singles": negative_singles,
            "observing_singles": observing_singles,
            "positive_pairs": positive_pairs,
            "negative_pairs": negative_pairs,
            "active_patterns": active_patterns,
            "retired_patterns": retired_patterns,
            "summary": {
                "total_factors_analyzed": len(single_stats) + len(pair_stats),
                "total_single_trades": total_single_trades,
                "total_pair_trades": total_pair_trades,
                "positive_count": len(positive_singles) + len(positive_pairs),
                "negative_count": len(negative_singles) + len(negative_pairs),
                "observing_count": len(observing_singles),
            },
        }

    # 2026-09-21 退役 get_patterns_for_prompt (DEB-20260921 局限9, 用户裁「请修复」):
    #   生产路径零调用方 (app/scripts/ops 全仓 grep 实证), 唯一引用是其契约测试 (同批删);
    #   其输出面 (active/retired pattern 文本注入 LLM prompt) 从未接线。回滚: git revert 本段。

    @staticmethod
    def _parse_conditions(val) -> List[str]:
        """解析 conditions_json"""
        if not val:
            return []
        if isinstance(val, list):
            return val
        try:
            return json.loads(val)
        except (ValueError, TypeError):
            return []
