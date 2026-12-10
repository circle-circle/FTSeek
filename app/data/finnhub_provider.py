"""
Finnhub 行情 & 新闻情绪提供商

免费计划限速：60 次/分钟（约 1 次/s）
优势：实时报价（0 延迟）、公司新闻、情绪分析
文档：https://finnhub.io/docs/api

调用策略：
  - 令牌桶：60 令牌/分钟，每 1s 补充 1 个
  - 实时 quote：每只消耗 1 次
  - company_news：每只消耗 1 次（24h 内缓存）
  - VIX 用 TwelveData，Finnhub 不提供
"""
import os
import time
import logging
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
import requests

from app.utils.timezone import now_utc
from app.data.quote_cache_policy import DATA_CACHE_PUBLICATION_ALLOWED
# 2026-10-28: Finnhub 配额 SSOT — 进程级共享令牌桶（按 key，不按实例）。
#   原实现每 new 一个 FinnhubProvider 就多一份 60/min 的额度视图, 而 fundamental_provider
#   与 premarket_enrichment 的 SDK 客户端各自另一份/无限速 ⇒ 盘前 76 只批次打出 ~96 次 429。
from app.data import finnhub_limiter as fh_quota

# P1 (2026-05-02): 抑制 urllib3 TLS 警告 (verify=False 是 Finnhub 免费 API 的已知问题)
# C3 (2026-08-24): 已切 verify=True 收口 (实测握手正常), 本抑制保留为无害兜底.
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env.us")

logger = logging.getLogger(__name__)

# 导入 API 限流监控
try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    from scripts.api_limit_monitor import record_finnhub_call
    API_LIMIT_MONITOR_ENABLED = True
except Exception as e:
    logger.warning(f"[Finnhub] API 限流监控导入失败：{e}", exc_info=True)
    API_LIMIT_MONITOR_ENABLED = False


BASE_URL = "https://finnhub.io/api/v1"
# 2026-10-28: 限速器已上收到 `app/data/finnhub_limiter.py`（进程级共享桶，按 key 而非按实例）。
#   原处每实例 `_RateLimiter` 已删除 —— 它让同一个 API key 在进程里出现多份 60/min 额度视图。


# 预设股票情绪关键词（用于新闻评分）
_SYMBOL_KEYWORDS: Dict[str, List[str]] = {
    "US.AAPL":  ["Apple", "AAPL", "iPhone", "Tim Cook", "Mac"],
    "US.MSFT":  ["Microsoft", "MSFT", "Azure", "Satya Nadella"],
    "US.GOOGL": ["Google", "Alphabet", "GOOGL", "YouTube"],
    "US.AMZN":  ["Amazon", "AMZN", "AWS", "Andy Jassy"],
    "US.NVDA":  ["Nvidia", "NVDA", "GPU", "Jensen Huang", "AI chip"],
    "US.META":  ["Meta", "Facebook", "Instagram", "Zuckerberg"],
    "US.TSLA":  ["Tesla", "TSLA", "Elon Musk", "EV"],
    "US.BABA":  ["Alibaba", "BABA", "Taobao", "阿里"],
    "US.PDD":   ["PDD", "Pinduoduo", "Temu", "拼多多"],
    "US.JD":    ["JD.com", "JD", "京东"],
    "US.BIDU":  ["Baidu", "BIDU", "百度"],
    "US.NIO":   ["NIO", "蔚来"],
    "US.XPEV":  ["Xpeng", "小鹏"],
    "US.LI":    ["Li Auto", "理想汽车"],
}

# 情绪关键词词典（正负各20词）
_BULLISH_WORDS = [
    "beat", "surpass", "exceed", "record", "strong", "growth",
    "upgrade", "bullish", "rally", "surge", "outperform", "gain",
    "profit", "revenue", "expand", "breakthrough", "positive",
    "partnership", "acquisition", "innovation",
]
_BEARISH_WORDS = [
    "miss", "disappoint", "decline", "fall", "loss", "cut",
    "downgrade", "bearish", "plunge", "drop", "underperform",
    "warning", "risk", "layoff", "lawsuit", "fraud", "concern",
    "weak", "negative", "recall",
]


class FinnhubProvider:
    """
    Finnhub 行情 & 新闻情绪提供商（免费计划限速适配版）

    主要接口：
      get_quote(symbol)           → 实时报价（<1s 延迟）
      get_sentiment_score(symbol) → 新闻情绪分 [-1, 1]
      get_company_news(symbol)    → 最近 24h 新闻列表
      get_market_news_sentiment() → 大盘整体情绪
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_ttl_seconds: int = 60,
    ):
        """初始化 Finnhub 提供商
        
        Args:
            api_key: Finnhub API Key
            cache_ttl_seconds: 默认缓存TTL (秒), 默认60秒 (1分钟)
        """
        self.api_key = api_key or os.getenv("FINNHUB_API_KEY", "")
        self.cache_ttl = cache_ttl_seconds
        # 2026-04-20: 检测 *** 占位符, 视为无效 Key
        self.enabled = bool(self.api_key) and self.api_key != "***"
        
        if not self.enabled:
            logger.debug("[Finnhub] API Key 未配置或无效 (***), 服务已禁用")
        else:
            logger.info(f"[Finnhub] 初始化完成 | API Key=✅ | Cache TTL={cache_ttl_seconds}s")
        self._cache: Dict[str, Any] = {}
        self._cache_time: Dict[str, datetime] = {}
        # 市场日历同实例 single-flight；空/失败也短暂复用，不吞掉逐标 fallback。
        self._earnings_calendar_lock = threading.Lock()

        # 2026-10-28: 改用进程级共享桶（配额按 key 算，原 per-instance 桶等于额度 × 实例数）
        self._limiter = fh_quota.get_limiter()

    # ── 内部工具 ──────────────────────────────────────────────────

    def _is_cache_valid(self, key: str, ttl_override: Optional[int] = None) -> bool:
        if key not in self._cache:
            return False
        age = (datetime.now() - self._cache_time.get(key, datetime.min)).total_seconds()
        return age < (ttl_override if ttl_override is not None else self.cache_ttl)

    def _set_cache(self, key: str, value: Any):
        self._cache[key] = value
        self._cache_time[key] = datetime.now()

    def _to_ticker(self, symbol: str) -> str:
        """US.NVDA → NVDA"""
        return symbol.replace("US.", "").replace("HK.", "")

    def _get(self, endpoint: str, params: Dict) -> Optional[Any]:
        """GET 请求（含限速，Header-based auth 防止 token 泄露）

        2026-10-28: 限速改为**进程级共享桶**（`app/data/finnhub_limiter.py`）。
        原来这里是每实例桶 + 撞 429 后本线程 sleep(5)：前者让 3 个客户端各算一份额度，
        后者只让撞墙的线程等、其余线程继续轰 ⇒ 盘前批次稳定 429。
        现在撞 429 → 全局冻结补令牌（所有客户端一起退避），并**逐请求记账**（含 429）。
        """
        if not self.api_key:
            return None
        if not self._limiter.acquire(n=1, timeout=45.0):
            return None
        # P1-8 修复 (2026-05-03): 使用 Header 传递 API Key，避免 token 出现在 URL 日志中
        headers = {"X-Finnhub-Token": self.api_key}
        try:
            # C3 (2026-08-24, 体检 E2): verify=True 收口 — 2026-08-24 实测
            # finnhub.io TLS 握手 verify=True 正常 (原 5/2 "免费 API 已知问题" 已不成立).
            resp = requests.get(f"{BASE_URL}/{endpoint}", params=params, headers=headers, timeout=30, verify=True)
            # 校准: 服务端自报剩余额度（跨进程共用 key 时唯一可见的真值）
            self._limiter.observe(getattr(resp, "headers", None))
            # 记账: 真实请求数（原实现只记 get_quote 的成功调用 ⇒ 新闻/指标/429 全漏记, 计数假低）
            if API_LIMIT_MONITOR_ENABLED:
                record_finnhub_call(1)
            if resp.status_code == 429:
                self._limiter.on_429(endpoint)
                return None
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            # 日志脱敏：不输出完整的 URL（可能包含 query params）
            logger.error(f"[Finnhub] 请求失败 {endpoint}: {type(e).__name__} {resp.status_code if hasattr(e, 'response') and e.response else ''}")
            return None

    # ── 公开接口 ──────────────────────────────────────────────────

    def get_quote(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        获取实时报价（消耗 1 call，缓存 TTL 自适应）。

        Finnhub /quote 返回：
          c = current price, o = open, h = high, l = low,
          pc = previous close, d = change, dp = change%

        缓存策略 (基于市场阶段):
          - 交易中 (09:30-16:00 ET):  缓存 60s
          - 盘前/盘后 (工作日非交易): 缓存 30min
          - 深夜/周末: 缓存 24h (完全不请求)
        """
        if not self.enabled:
            return None  # API Key 无效, 静默跳过
        
        cache_key = f"fh_quote_{symbol}"

        # 基于市场阶段的自适应 TTL
        # P0 修复 (2026-04-17): 修复跨项目 import 失败时 MarketPhase 未定义导致的 NameError
        phase_str = "OVERNIGHT"  # 默认值
        try:
            from app.core.scheduler_triggers import get_market_phase, MarketPhase
            phase = get_market_phase()
            phase_str = phase.value if hasattr(phase, 'value') else str(phase)
        except Exception:
            pass  # 使用默认 phase_str = "OVERNIGHT"

        if phase_str in ("WEEKEND",):
            effective_ttl = 86400  # 24h - 周末完全不休市，价格不变
        elif phase_str in ("OVERNIGHT",):
            effective_ttl = 86400  # 24h - 深夜也基本不变
        elif phase_str in ("PRE_MARKET", "AFTER_HOURS"):
            effective_ttl = 1800   # 30min - 盘前/盘后有波动可能
        else:
            effective_ttl = 60     # 60s - 交易中实时

        if self._is_cache_valid(cache_key, ttl_override=effective_ttl):
            return self._cache[cache_key]

        ticker = self._to_ticker(symbol)
        data = self._get("quote", {"symbol": ticker})
        if not data:
            return None

        # 2026-10-28: 记账已下沉到 _get()（逐请求，含 429），此处不再重复计数

        try:
            price = float(data.get("c") or 0)
            if price <= 0:
                logger.warning(f"[Finnhub] {symbol} 价格为 0")
                return None

            prev_close = float(data.get("pc") or price)
            change_pct = float(data.get("dp") or 0) / 100

            quote = {
                "symbol": symbol,
                "price": price,
                "open": float(data.get("o") or price),
                "high": float(data.get("h") or price),
                "low": float(data.get("l") or price),
                "previous_close": prev_close,
                "change_percent": change_pct,
                "volume": 0,   # /quote 不含成交量
                # C3 修复 (2026-07-19): 用上游报价时间 (Unix float), 对齐 futu_lv3_provider 契约.
                # 此前用 datetime.now().isoformat() → check_quote_health 的 float(ts) 抛异常被吞 → 过期门失效.
                # Finnhub /quote 返回 t = 最后成交 Unix 时间戳; 无 t 时退取 fetch 时间.
                "timestamp": float(data.get("t") or 0) or time.time(),
                "source": "finnhub",
            }
            if DATA_CACHE_PUBLICATION_ALLOWED.get():
                self._set_cache(cache_key, quote)
            # P1 (2026-05-02): 非交易时段降级日志级别，避免 INFO 刷屏
            if phase_str in ("WEEKEND", "OVERNIGHT"):
                logger.debug(f"[Finnhub] {symbol} ${price:.2f} ({change_pct:+.2%})")
            else:
                logger.info(f"[Finnhub] {symbol} ${price:.2f} ({change_pct:+.2%})")
            return quote
        except Exception as e:
            logger.error(f"[Finnhub] 解析报价失败 {symbol}: {e}")
            return None

    def get_company_news(self, symbol: str, days: int = 1) -> List[Dict]:
        """获取公司新闻"""
        if not self.enabled:
            return []
        """
        获取近 N 天公司新闻（消耗 1 call，缓存 2h）。
        """
        cache_key = f"fh_news_{symbol}_{days}"
        if self._is_cache_valid(cache_key, ttl_override=7200):
            return self._cache[cache_key]

        ticker = self._to_ticker(symbol)
        end_date   = now_utc().strftime("%Y-%m-%d")
        start_date = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%d")

        data = self._get("company-news", {
            "symbol": ticker,
            "from": start_date,
            "to": end_date,
        })
        if data and isinstance(data, list):
            self._set_cache(cache_key, data)
            logger.debug(f"[Finnhub] {symbol} 获取到 {len(data)} 条新闻")
            return data
        return []

    def get_sentiment_score(self, symbol: str) -> float:
        """基于近期公司新闻的情绪评分 [-1, 1]"""
        if not self.enabled:
            return 0.0
        """
        基于近期公司新闻的情绪评分，范围 [-1, 1]。
        复用 company_news 缓存，不额外消耗 credits。
        """
        cache_key = f"fh_sentiment_{symbol}"
        if self._is_cache_valid(cache_key, ttl_override=3600):
            return self._cache.get(cache_key, 0.0)

        news_list = self.get_company_news(symbol, days=3)
        if not news_list:
            return 0.0
        # [RFC-171] 复用 days=3 的新闻载荷并本地截回 2 日窗 (原实现 days=2 另发一次
        #   company-news 请求 = 每标的每天多 1 次 Finnhub 调用; 60/min 免费档下
        #   69 只候选 ⇒ 多出 69 次, 直接贡献 429 停顿)。语义按发布时刻过滤后等价。
        try:
            _cutoff = (datetime.now() - timedelta(days=2)).timestamp()
            news_list = [a for a in news_list
                         if not a.get("datetime") or float(a.get("datetime")) >= _cutoff]
        except Exception as _cut_e:
            # 2026-10-28 except:pass 清剿: 时间过滤失败 ⇒ 新闻不过滤(噪声进 sentiment), 留痕即可。
            logger.info("[Finnhub] %s 新闻时间过滤失败, 保留全量: %s", symbol, _cut_e)

        keywords = _SYMBOL_KEYWORDS.get(symbol, [self._to_ticker(symbol)])
        score = 0.0
        count = 0

        for article in news_list[:20]:  # 最多分析最新20条
            text = (
                (article.get("headline") or "") + " " +
                (article.get("summary") or "")
            ).lower()

            # 过滤与标的无关的文章
            relevant = any(k.lower() in text for k in keywords)
            if not relevant:
                continue

            bull = sum(1 for w in _BULLISH_WORDS if w in text)
            bear = sum(1 for w in _BEARISH_WORDS if w in text)
            if bull + bear > 0:
                score += (bull - bear) / (bull + bear)
                count += 1

        result = max(-1.0, min(1.0, score / count)) if count > 0 else 0.0
        self._set_cache(cache_key, result)
        logger.debug(f"[Finnhub] {symbol} 情绪分={result:.2f} (分析{count}条新闻)")
        return result

    def get_market_news_summary(self, hours: int = 6) -> Dict[str, Any]:
        """
        获取大盘市场整体新闻情绪（消耗 1 call，缓存 2h）。
        """
        if not self.enabled:
            return {"sentiment": 0.0, "count": 0}
        cache_key = f"fh_market_news_{hours}"
        if self._is_cache_valid(cache_key, ttl_override=7200):
            return self._cache.get(cache_key, {"sentiment": 0.0, "count": 0})

        data = self._get("news", {"category": "general"})
        if not data or not isinstance(data, list):
            return {"sentiment": 0.0, "count": 0}

        score = 0.0
        count = 0
        cutoff = now_utc().replace(tzinfo=None) - timedelta(hours=hours)

        for article in data[:30]:
            ts = article.get("datetime", 0)
            if ts and datetime.utcfromtimestamp(ts) < cutoff:
                continue
            text = (
                (article.get("headline") or "") + " " +
                (article.get("summary") or "")
            ).lower()
            bull = sum(1 for w in _BULLISH_WORDS if w in text)
            bear = sum(1 for w in _BEARISH_WORDS if w in text)
            if bull + bear > 0:
                score += (bull - bear) / (bull + bear)
                count += 1

        result = {
            "sentiment": max(-1.0, min(1.0, score / count)) if count > 0 else 0.0,
            "count": count,
        }
        self._set_cache(cache_key, result)
        logger.info(f"[Finnhub] 大盘情绪={result['sentiment']:.2f} ({count}条新闻)")
        return result

    def get_vix_estimate(self) -> float:
        """
        Finnhub 不提供 VIX，返回默认 20.0。
        建议由 TwelveDataProvider.get_vix() 提供。
        """
        return 20.0

    def get_kline(self, symbol: str, resolution: str = "1", count: int = 100) -> Optional[List[Dict]]:
        """
        获取 K 线数据 — Futu K-line 断连时的降级数据源 (P0 2026-06-04)

        使用 Finnhub /stock/candle 端点:
          - 免费计划支持 1, 5, 15, 30, 60, D, W, M 分辨率
          - 返回 OHLCV 数组, 转换为与 Futu K 线兼容的格式

        Args:
            symbol: US.NVDA 格式
            resolution: K线分辨率 ("1"=1min, "5"=5min, "D"=日线)
            count: 返回的K线条数

        Returns:
            K 线列表 [{"time": ..., "open": ..., "high": ..., "low": ..., "close": ..., "volume": ...}]
            或 None (失败/无数据)
        """
        if not self.enabled:
            return None

        ticker = self._to_ticker(symbol)
        cache_key = f"kline_{ticker}_{resolution}_{count}"

        # 缓存 120s (K线变化较慢)
        if self._is_cache_valid(cache_key, ttl_override=120):
            return self._cache.get(cache_key)

        import time as _time
        now_ts = int(_time.time())
        # 1min K线: count 条 × 60s
        interval_sec = {"1": 60, "5": 300, "15": 900, "30": 1800, "60": 3600, "D": 86400}.get(resolution, 60)
        from_ts = now_ts - (count * interval_sec) - 3600  # 多取 1h buffer

        data = self._get("stock/candle", {
            "symbol": ticker,
            "resolution": resolution,
            "from": from_ts,
            "to": now_ts,
        })

        if not data or data.get("s") != "ok":
            logger.debug(f"[Finnhub] {ticker} K线无数据: status={data.get('s', 'none') if data else 'no_response'}")
            return None

        # 转换为 Futu K线兼容格式
        timestamps = data.get("t", [])
        opens = data.get("o", [])
        highs = data.get("h", [])
        lows = data.get("l", [])
        closes = data.get("c", [])
        volumes = data.get("v", [])

        if not timestamps:
            return None

        klines = []
        for i in range(len(timestamps)):
            klines.append({
                "time": str(timestamps[i]),
                "open": float(opens[i]) if i < len(opens) else 0,
                "high": float(highs[i]) if i < len(highs) else 0,
                "low": float(lows[i]) if i < len(lows) else 0,
                "close": float(closes[i]) if i < len(closes) else 0,
                "volume": float(volumes[i]) if i < len(volumes) else 0,
            })

        # 只取最后 count 条
        klines = klines[-count:]
        self._set_cache(cache_key, klines)
        logger.info(f"[Finnhub] {ticker} K线获取成功: {len(klines)} 条 (resolution={resolution})")
        return klines

    def get_market_news(self, limit: int = 20) -> List[Dict[str, Any]]:
        """获取通用市场新闻"""
        if not self.enabled:
            return []
        """
        P0 新增 (2026-04-17): 获取原始市场新闻列表（用于 RSSHub 降级）
        
        Args:
            limit: 返回新闻数量限制
        
        Returns:
            新闻列表
        """
        cache_key = f"fh_market_news_raw"
        if self._is_cache_valid(cache_key, ttl_override=3600):
            return self._cache.get(cache_key, [])

        data = self._get("news", {"category": "general"})
        if not data or not isinstance(data, list):
            return []

        news = []
        for article in data[:limit]:
            news.append({
                "headline": article.get("headline", ""),
                "summary": article.get("summary", ""),
                "url": article.get("url", ""),
                "datetime": article.get("datetime", 0),
                "source": article.get("source", ""),
                "relatedSymbols": article.get("relatedSymbols", []),
            })
        
        self._set_cache(cache_key, news)
        return news

    # ── 扩展接口 (2026-06-21 融合设计) ─────────────────────────────

    def get_earnings_calendar(self, days_ahead: int = 7) -> List[Dict[str, Any]]:
        """
        获取未来 N 天的财报日历（消耗 1 call，缓存 6h）。
        返回所有公司的财报日期，可用于检查 watchlist 标的是否有即将发布的财报。
        """
        if not self.enabled:
            return []
        cache_key = "fh_earnings_cal"
        if self._is_cache_valid(cache_key, ttl_override=21600):
            return self._cache.get(cache_key, [])

        import datetime as _dt
        today = _dt.date.today()
        week_later = today + _dt.timedelta(days=days_ahead)
        data = self._get("calendar/earnings", {
            "from": today.isoformat(),
            "to": week_later.isoformat(),
        })
        if not data or not isinstance(data, dict):
            return []
        earnings = data.get("earningsCalendar", [])
        self._set_cache(cache_key, earnings)
        logger.debug(f"[Finnhub] 财报日历: {len(earnings)} 家公司 ({days_ahead}天内)")
        return earnings

    def get_company_earnings(self, symbol: str, quarters: int = 4) -> List[Dict[str, Any]]:
        """
        获取最近 N 季度财报结果（消耗 1 call，缓存 24h）。
        包含 actual/estimate/surprise 字段。
        """
        if not self.enabled:
            return []
        cache_key = f"fh_earnings_{symbol}"
        if self._is_cache_valid(cache_key, ttl_override=86400):
            return self._cache.get(cache_key, [])

        ticker = self._to_ticker(symbol)
        data = self._get("stock/earnings", {"symbol": ticker, "limit": quarters})
        if not data or not isinstance(data, list):
            return []
        self._set_cache(cache_key, data)
        logger.debug(f"[Finnhub] {symbol} 财报: {len(data)} 季度")
        return data

    def get_earnings_calendar_index(self, days_ahead: int = 90) -> Dict[str, List[Dict[str, Any]]]:
        """[RFC-171] 市场级财报日历一次拉全 (symbol → 未来财报行)。

        原实现每标的发一次 `calendar/earnings?symbol=` (69 只 = 69 calls)。该端点
        不传 symbol 时返回全市场日历 ⇒ 1 call/日, 调用方按 ticker 查表。
        取回空/异常时返回 {} — 调用方须回退逐标查询 (保守, 不静默丢维度)。
        成功缓存 6h；空/失败负缓存 60s。同实例并发只拉一次，{} 仍要求逐标回退。
        """
        if not self.enabled:
            return {}
        from datetime import timedelta as _td
        from app.utils.timezone import now_et as _now_et
        _today = _now_et().date()
        _end = _today + _td(days=days_ahead)
        cache_key = f"fh_earncal_{_today.isoformat()}_{days_ahead}"
        # 锁覆盖检查、请求与发布；等待者醒来先查缓存，不重复失败请求。
        with self._earnings_calendar_lock:
            ttl = 21600 if self._cache.get(cache_key) else 60
            if self._is_cache_valid(cache_key, ttl_override=ttl):
                return self._cache.get(cache_key, {})
            idx: Dict[str, List[Dict[str, Any]]] = {}
            try:
                data = self._get("calendar/earnings", {
                    "from": _today.isoformat(), "to": _end.isoformat(),
                })
                if isinstance(data, dict):
                    rows = data.get("earningsCalendar") or []
                    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                        raise ValueError("invalid earningsCalendar rows")
                    for row in rows:
                        sym = str(row.get("symbol") or "").upper()
                        if sym:
                            idx.setdefault(sym, []).append(row)
            except Exception as exc:
                # 异常也复用失败结果，绝不把半截索引当作成功日历。
                idx = {}
                logger.warning("[Finnhub] 财报日历市场级拉取失败: %s", type(exc).__name__)
            self._set_cache(cache_key, idx)
            if idx:
                logger.info(f"[Finnhub] 财报日历市场级拉取: {len(idx)} 只 "
                            f"({_today}~{_end}, 省去逐标查询)")
            else:
                logger.warning("[Finnhub] 财报日历市场级返回空 → 调用方回退逐标查询")
            return idx

    def get_recommendation_trends(self, symbol: str) -> List[Dict[str, Any]]:
        """
        获取分析师推荐趋势（消耗 1 call，缓存 24h）。
        返回近几个月的 strongBuy/buy/hold/sell/strongSell 分布。
        """
        if not self.enabled:
            return []
        cache_key = f"fh_recom_{symbol}"
        if self._is_cache_valid(cache_key, ttl_override=86400):
            return self._cache.get(cache_key, [])

        ticker = self._to_ticker(symbol)
        data = self._get("stock/recommendation", {"symbol": ticker})
        if not data or not isinstance(data, list):
            return []
        self._set_cache(cache_key, data)
        logger.debug(f"[Finnhub] {symbol} 推荐: {len(data)} 期")
        return data

    def get_company_peers(self, symbol: str) -> List[str]:
        """获取同行业公司列表（消耗 1 call，缓存 24h）"""
        if not self.enabled:
            return []
        cache_key = f"fh_peers_{symbol}"
        if self._is_cache_valid(cache_key, ttl_override=86400):
            return self._cache.get(cache_key, [])

        ticker = self._to_ticker(symbol)
        data = self._get("stock/peers", {"symbol": ticker})
        if not data or not isinstance(data, list):
            return []
        self._set_cache(cache_key, data)
        return data

    def get_basic_financials(self, symbol: str) -> Dict[str, Any]:
        """
        获取公司基本面指标（消耗 1 call，缓存 24h）。
        包含 PE/PB/ROE/EPS/beta/52周高低等 80+ 指标。
        """
        if not self.enabled:
            return {}
        cache_key = f"fh_bf_{symbol}"
        if self._is_cache_valid(cache_key, ttl_override=86400):
            return self._cache.get(cache_key, {})

        ticker = self._to_ticker(symbol)
        data = self._get("stock/metric", {"symbol": ticker, "metric": "all"})
        if not data or not isinstance(data, dict):
            return {}
        metric = data.get("metric", {})
        series = data.get("series", {})
        result = {"metric": metric, "series": series}
        self._set_cache(cache_key, result)
        logger.debug(f"[Finnhub] {symbol} 基本面: {len(metric)} 指标")
        return result

