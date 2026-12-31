"""[RFC-234 2026-12-31] 美股 OTC 过滤 + "无行情源" 语义回归钉子。

病灶 (12-31 21:00 CST 告警复盘): SEC EDGAR 8-K/13D-G 里 OTC 场外标的占比高
(实测 edgar_8k_recent 100 条中 15 条 OTC), Futu 对 OTC 永久拒答
("暂不提供美股 OTC 市场行情"), TwelveData 404, Finnhub 价格 0 ⇒ clue → 初筛 →
取价链每环都只剩噪声 (ERROR 告警每晚复发 + 批量快照被毒死 + 白等 K 线配额)。

钉住的五处:
  1. listing_exchange: SEC 交易所表解析 / fail-open / Futu 报错解析 / 跨进程负缓存;
  2. clue 层 OTC 过滤 (_filter_otc_unlisted);
  3. 初筛 OTC → context_only (REJECT + otc_unlisted), 不再落 UNKNOWN 可被 surfaced;
  4. FutuLV3 get_quote/get_batch_quote: OTC 短路 (不打快照/不记 ERROR), 批量剔除;
  5. Router get_batch_quotes: OTC 不进请求、失败只记 WARNING; TwelveData 单票 price<=0 门。
"""
import json
import logging
from datetime import datetime

import pandas as pd
import pytest

from app.data import listing_exchange as le


@pytest.fixture
def exchange_table(tmp_path, monkeypatch):
    """把 SEC 交易所表指到 tmp 文件 (AAPL=Nasdaq / NWSLL·GNVR=OTC / ZZZX=无记录)."""
    path = tmp_path / "company_tickers_exchange.json"
    path.write_text(json.dumps({
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [
            [320193, "Apple Inc.", "AAPL", "Nasdaq"],
            [1564708, "NEWS CORP", "NWSLL", "OTC"],
            [1792941, "Genvor Inc", "GNVR", "OTC"],
            [999999, "No Exchange Co", "ZZZX", None],
        ],
    }))
    monkeypatch.setattr(le, "CACHE_FILE", path)
    monkeypatch.setattr(le, "UNSUPPORTED_FILE", tmp_path / "otc_unsupported_symbols.json")
    monkeypatch.setattr(le, "ALLOW_NETWORK_FETCH", False)
    le._reset_for_tests()
    yield path
    le._reset_for_tests()


class TestListingExchange:
    def test_parse_and_lookup(self, exchange_table):
        assert le.exchange_of("US.AAPL") == "Nasdaq"
        assert le.exchange_of("nvda") is None
        assert le.is_otc_ticker("US.NWSLL") is True
        assert le.is_otc_ticker("nwslL") is True
        assert le.is_otc_ticker("US.AAPL") is False
        # exchange=None / 查不到 ⇒ 不是 OTC (fail-open, 绝不误杀)
        assert le.is_otc_ticker("ZZZX") is False
        assert le.is_otc_ticker("NOTINTABLE") is False

    def test_fail_open_when_table_missing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(le, "CACHE_FILE", tmp_path / "missing.json")
        monkeypatch.setattr(le, "UNSUPPORTED_FILE", tmp_path / "none.json")
        monkeypatch.setattr(le, "ALLOW_NETWORK_FETCH", False)
        le._reset_for_tests()
        assert le.exchange_of("US.NWSLL") is None
        assert le.is_otc_ticker("US.NWSLL") is False
        assert le.is_otc_unsupported("US.NWSLL") is False

    def test_otc_error_message_parsing(self):
        msg = "暂不提供美股 OTC 市场行情 NWSLL"
        assert le.is_otc_error_message(msg) is True
        assert le.is_otc_error_message("暂不提供美股OTC市场行情") is True
        assert le.otc_error_ticker(msg) == "NWSLL"
        assert le.otc_error_ticker("暂不提供美股 OTC 市场行情 GNVR") == "GNVR"
        assert le.is_otc_error_message("历史K线额度耗尽") is False
        assert le.is_otc_error_message(None) is False
        assert le.otc_error_ticker("其他错误 GNVR") is None

    def test_unsupported_negative_cache_is_cross_process(self, exchange_table, tmp_path):
        # 不在 SEC 表里的运行时 OTC (如 OTC ADR TCEHY 系) ⇒ 靠报错登记
        assert le.is_otc_unsupported("US.TCEHY") is False
        assert le.note_otc_unsupported("US.TCEHY", reason="daily_kline") is True
        # 同一进程重复登记 ⇒ False (调用方据此只打一次 WARNING)
        assert le.note_otc_unsupported("US.TCEHY", reason="daily_kline") is False
        assert le.is_otc_unsupported("US.TCEHY") is True
        # 模拟"新进程": 清进程内缓存后仍从文件读回 (跨进程生效)
        le._reset_for_tests()
        assert le.is_otc_unsupported("US.TCEHY") is True
        assert le.is_otc_unsupported("US.AAPL") is False
        raw = json.loads((tmp_path / "otc_unsupported_symbols.json").read_text())
        assert "TCEHY" in raw and raw["TCEHY"]["until"] > 0

    def test_note_skips_symbols_already_in_sec_table(self, exchange_table, tmp_path):
        # SEC 表已判 OTC ⇒ 不落盘 (省一次写)
        assert le.note_otc_unsupported("US.NWSLL", reason="daily_kline") is False
        assert not (tmp_path / "otc_unsupported_symbols.json").exists()
        assert le.is_otc_unsupported("US.NWSLL") is True  # 仍判 True (来自 SEC 表)


class TestClueFilter:
    def test_filter_drops_otc_and_keeps_listed_and_unknown(self, exchange_table,
                                                           monkeypatch):
        from scripts import llm_universe_scan as ue
        monkeypatch.setattr(ue, "_clue_exchange_filter_enabled", lambda: True)
        rows = [
            {"ticker": "NWSLL", "company": "NEWS CORP"},
            {"ticker": "GNVR", "company": "Genvor Inc"},
            {"ticker": "AAPL", "company": "Apple Inc."},
            {"ticker": "ZZZX", "company": "No Exchange Co"},
        ]
        kept = ue._filter_otc_unlisted(rows)
        assert [r["ticker"] for r in kept] == ["AAPL", "ZZZX"]
        assert len(rows) == 4  # 不修改入参

    def test_filter_disabled_by_config(self, exchange_table, monkeypatch):
        from scripts import llm_universe_scan as ue
        monkeypatch.setattr(ue, "_clue_exchange_filter_enabled", lambda: False)
        rows = [{"ticker": "NWSLL"}, {"ticker": "AAPL"}]
        assert ue._filter_otc_unlisted(rows) == rows


class TestPrescreenOtc:
    def test_otc_goes_to_context_only_not_unknown(self, monkeypatch):
        from scripts import llm_universe_scan as ue

        class _Router:
            def get_batch_quotes(self, symbols):
                return {}

            def get_daily_bars(self, symbol, count=40):
                return []

        monkeypatch.setattr(ue, "_is_otc_symbol", lambda t: str(t).upper() == "NWSLL")
        policy = {"version": "da_ue_v1", "min_price": 5.0, "low_atr_enabled": False,
                  "min_atr_ratio": 0.03, "max_quote_age_sec": 1e12,
                  "quote_gate_enabled": False, "borrow_gate_enabled": False}
        got = ue._prescreen_input_symbols(
            ["NWSLL", "AAPL"], router=_Router(), now=datetime.now().astimezone(),
            policy=policy)
        assert got["status"] == "ok"
        co = {e["symbol"]: e for e in got["context_only"]}
        assert "NWSLL" in co and "otc_unlisted" in co["NWSLL"]["reasons"]
        assert co["NWSLL"]["status"] == "REJECT"
        assert [e["symbol"] for e in got["unknown"]] == ["AAPL"]
        assert got["tradeable"] == []


class _LogCollector(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _collect_logs(monkeypatch, logger_name):
    lg = logging.getLogger(logger_name)
    h = _LogCollector()
    lg.addHandler(h)
    old = lg.level
    lg.setLevel(logging.DEBUG)
    monkeypatch.setattr(lg, "level", old, raising=False)  # 标记回滚用
    return h, lg, old


class TestFutuLv3Otc:
    def test_get_quote_short_circuits_otc_without_error(self, monkeypatch):
        from app.data import futu_lv3_provider as fmod
        from app.data.futu_lv3_provider import FutuLV3Provider

        monkeypatch.setattr(fmod, "is_otc_unsupported", lambda s: True)
        h, lg, old = _collect_logs(monkeypatch, "ftseek_us.futu_lv3")
        try:
            p = FutuLV3Provider.__new__(FutuLV3Provider)
            assert p.get_quote("US.NWSLL") is None
            assert not [r for r in h.records if r.levelno >= logging.ERROR]
        finally:
            lg.removeHandler(h)
            lg.setLevel(old)

    def test_batch_quote_excludes_otc_before_snapshot(self, monkeypatch):
        from app.data import futu_lv3_provider as fmod
        from app.data.futu_lv3_provider import FutuLV3Provider

        monkeypatch.setattr(fmod, "is_otc_unsupported",
                            lambda s: str(s).upper() in ("US.NWSLL", "US.GNVR"))
        p = FutuLV3Provider.__new__(FutuLV3Provider)
        p._success_count = 0
        p._fail_count = 0
        p._last_error = ""
        p.get_push_quote = lambda s: None
        p._ensure_connected = lambda: True
        seen = []

        class _Ctx:
            def get_market_snapshot(self, symbols):
                seen.append(list(symbols))
                return 0, pd.DataFrame([{
                    "code": "US.AAPL", "last_price": 100.0, "prev_close_price": 99.0,
                    "open_price": 99.5, "high_price": 101.0, "low_price": 99.0,
                    "volume": 1000, "turnover": 100000.0, "pre_price": 0.0,
                    "pre_change_rate": 0.0, "update_time": "2026-12-31 09:30:00",
                }])

        p._quote_ctx = _Ctx()
        out = p.get_batch_quote(["US.AAPL", "US.NWSLL", "US.GNVR"])
        assert seen == [["US.AAPL"]]
        assert list(out.keys()) == ["US.AAPL"]


class TestRouterOtc:
    def _router(self):
        from app.data.market_data_router import MarketDataRouter

        class _F:
            def __init__(self):
                self.calls = []

            def get_batch_quote(self, syms):
                self.calls.append(list(syms))
                return {}

        r = MarketDataRouter.__new__(MarketDataRouter)
        r.futu = _F()
        r.fh = None
        r.td = None
        return r

    def test_batch_quotes_prefilters_otc_no_error_log(self, monkeypatch):
        from app.data import market_data_router as rmod
        monkeypatch.setattr(rmod, "is_otc_unsupported",
                            lambda s: str(s).upper() == "US.NWSLL")
        h, lg, old = _collect_logs(monkeypatch, rmod.logger.name)
        try:
            r = self._router()
            out = r.get_batch_quotes(["US.NWSLL"])
            assert out == {}
            assert r.futu.calls == [[]]  # OTC 未进 Futu 批量请求
            assert not [rec for rec in h.records if rec.levelno >= logging.ERROR]
        finally:
            lg.removeHandler(h)
            lg.setLevel(old)

    def test_failed_otc_logged_as_warning_not_error(self, monkeypatch):
        from app.data import market_data_router as rmod
        calls = {"n": 0}

        def _otc_after_first(sym):
            # 预筛时不认 (等价于该票刚被登记), 失败归类时认
            calls["n"] += 1
            return calls["n"] > 1

        monkeypatch.setattr(rmod, "is_otc_unsupported", _otc_after_first)
        h, lg, old = _collect_logs(monkeypatch, rmod.logger.name)
        try:
            r = self._router()
            out = r.get_batch_quotes(["US.OTCX"])
            assert out == {}
            levels = [rec.levelno for rec in h.records if "获取报价失败" in rec.getMessage()]
            warns = [rec for rec in h.records if rec.levelno == logging.WARNING
                     and "OTC" in rec.getMessage()]
            assert not [lv for lv in levels if lv >= logging.ERROR]
            assert warns
        finally:
            lg.removeHandler(h)
            lg.setLevel(old)


class TestTwelveDataPriceGate:
    def test_single_quote_rejects_nonpositive_price(self, monkeypatch):
        from app.data import twelvedata_provider as tdmod
        from app.data.twelvedata_provider import TwelveDataProvider

        monkeypatch.setattr(tdmod, "API_LIMIT_MONITOR_ENABLED", False)

        class _Lim:
            def acquire(self, n=1):
                return True

        p = TwelveDataProvider.__new__(TwelveDataProvider)
        p._cache = {}
        p._cache_time = {}
        p._limiter = _Lim()
        p._invalid_symbols = {}
        p._rate_limited_until = 0
        p.api_key = "test"
        p.enabled = True
        p._get = lambda endpoint, params: {"close": 0, "previous_close": 0}
        assert p.get_quote("US.OTCX") is None
        assert "quote_US.OTCX" not in p._cache
        # 正价仍正常返回 (钉子: 门只拦非正价)
        p._get = lambda endpoint, params: {"close": 12.5, "previous_close": 12.0}
        q = p.get_quote("US.AAPL")
        assert q and q["price"] == 12.5
