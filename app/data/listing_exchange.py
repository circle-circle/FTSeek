#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""美股上市交易所注册表 + OTC "无行情源" 语义 (RFC-234, 2026-12-31)。

病灶 (2026-12-31 21:00 CST 告警复盘, logs/rsshub_us.log:90-124/179-181):
  SEC EDGAR 8-K / 13D-G 覆盖全部 SEC 注册公司, 其中 OTC 场外标的占比高
  (实测 edgar_8k_recent.json 100 条中 15 条 OTC; 当轮 corroboration 74 只中 14 只 OTC)。
  OTC 标的:
    · Futu OpenD 永久不支持: ret=-1 "暂不提供美股 OTC 市场行情 XXX" (不是 outage)
    · 混进 get_market_snapshot 批量请求会把**整批**一起拒掉 (ret=-1, 8/25 先例)
    · TwelveData 404 / Finnhub 价格为 0
  ⇒ clue 层缺"交易所"维度过滤 → OTC 进 clue / 初筛 / 取价链 → 每晚 ERROR 告警
    ("[FutuLV3] ❌ ... 所有数据源均失败" + "[Router] 以下股票获取报价失败" → error_alert),
    还白等日K配额槽 (12-31 21:01 NWSLL 空等 10.6s) + 白花 Finnhub/TwelveData 调用。

本模块是这条链上"该标的是否上市可交易 / 是否有行情源"的单一真源 (只读外部事实,
不写 DB, 不碰交易路径):
  1. exchange_of / is_otc_ticker —— SEC 官方 company_tickers_exchange.json
     (10k+ 注册公司 ticker→exchange; fields=[cik, name, ticker, exchange]) 的本地缓存,
     7 天 TTL; 全程 fail-open (文件缺失/网络失败/解析失败 → {} → None/False,
     **绝不把"查不到"当成"不可交易"**, 绝不阻断任何主链)。
     网络刷新只在生产批处理显式调用 refresh_if_stale() 时发生 (供 sec_8k_provider
     的 10min 缓存刷新节拍顺带触发), 读路径零网络、零阻塞。
  2. is_otc_error_message / otc_error_ticker —— 解析 Futu 的 OTC 拒答文本。
  3. is_otc_unsupported / note_otc_unsupported —— "该标的无行情源(永久)" 判定:
     SEC 注册表 OTC ∪ 运行时 Futu 报错登记 (跨进程 json 文件, 90 天 TTL)。
     供 FutuLV3Provider / MarketDataRouter 把 OTC 当**永久不支持**(WARNING, 不请求),
     而不是"所有数据源均失败"(ERROR → error_alert)。

回滚: 删除本文件 + 回退消费方改动 (无 DB schema 变更; 配置键
universe_expansion.clue_exchange_filter=false 可先关 clue 层过滤)。
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.request import Request
import urllib.request

logger = logging.getLogger("ftseek_us.listing_exchange")

SEC_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
_CACHE_DIR = Path(os.getenv("FTSEEK_CACHE_DIR", "/opt/ftseek/FTSeek-US/data/sec_cache"))
CACHE_FILE = _CACHE_DIR / "company_tickers_exchange.json"
UNSUPPORTED_FILE = _CACHE_DIR / "otc_unsupported_symbols.json"

_REFRESH_SEC = 7 * 86400        # 交易所表刷新周期 (新上市/改名很慢, 一周足够)
_FETCH_RETRY_SEC = 3600         # 刷新失败后 1h 内不重试 (避免卡主链)
_UNSUPPORTED_TTL_SEC = 90 * 86400
_FETCH_TIMEOUT_SEC = 8.0

# 测试/离线可关: False ⇒ refresh_if_stale 直接返回 False, 绝不发网络请求。
ALLOW_NETWORK_FETCH = True

_OTC_ERROR_MARKERS = ("暂不提供美股OTC市场行情",)

_MAP: Optional[Dict[str, str]] = None
_MAP_STAMP: float = -1.0
_MAP_LAST_CHECK: float = 0.0
_LAST_FETCH_AT: float = 0.0

_UNSUP: Dict[str, float] = {}
_UNSUP_STAMP: float = -1.0
_UNSUP_LAST_CHECK: float = 0.0
# 热路径 (get_quote 每标每 tick 调一次) 节流: 文件 stat 最多每 15s 一次。
_CHECK_INTERVAL_SEC = 15.0


# ── 工具 ────────────────────────────────────────────────────────────
def _ticker(symbol: Any) -> str:
    """US.NVDA / nvda / ' NVDA ' → NVDA (去 US. 前缀, 大写, 去空白)."""
    raw = str(symbol or "").strip().upper()
    if raw.startswith("US."):
        raw = raw[3:]
    return raw.strip()


def _file_mtime(path: Path) -> float:
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


def _parse_exchange_payload(payload: Any) -> Dict[str, str]:
    """解析 SEC company_tickers_exchange.json → {TICKER: exchange}。

    官方形态: {"fields": ["cik","name","ticker","exchange"], "data": [[...], ...]}。
    也接受已展开的扁平 {TICKER: exchange} (手工/测试缓存)。任何不认识的形态 → {}。
    """
    if not isinstance(payload, dict):
        return {}
    fields = payload.get("fields")
    rows = payload.get("data")
    if isinstance(fields, list) and isinstance(rows, list):
        try:
            i_t = fields.index("ticker")
            i_e = fields.index("exchange")
        except ValueError:
            return {}
        out: Dict[str, str] = {}
        for row in rows:
            try:
                tk = str(row[i_t] or "").strip().upper()
                ex = row[i_e]
            except (IndexError, TypeError, KeyError):
                logger.warning("[listing_exchange] 跳过畸形 SEC 交易所行", exc_info=True)
                continue
            if tk:
                out[tk] = str(ex).strip() if ex else ""
        return out
    # 扁平形态: 只收 str→str/None 的键值, 其它元数据键忽略
    flat: Dict[str, str] = {}
    for k, v in payload.items():
        if isinstance(k, str) and isinstance(v, (str, type(None))):
            tk = str(k).strip().upper()
            if tk and tk not in ("FIELDS", "DATA"):
                flat[tk] = str(v).strip() if v else ""
    return flat


def _fetch_sec_exchange_bytes(timeout: float = _FETCH_TIMEOUT_SEC) -> Optional[bytes]:
    if not ALLOW_NETWORK_FETCH:
        return None
    try:
        from app.data.sec_form4_provider import SEC_USER_AGENT
    except Exception:
        SEC_USER_AGENT = "FTSeek-US contact@ftseek.ai"
    req = Request(SEC_EXCHANGE_URL, headers={"User-Agent": SEC_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _atomic_write_bytes(path: Path, raw: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def _ensure_map() -> Dict[str, str]:
    """读路径: 只读本地缓存 (stat + 解析, 15s 节流), 零网络。缺失/损坏 → {} (fail-open)。"""
    global _MAP, _MAP_STAMP, _MAP_LAST_CHECK
    if _MAP is not None:
        now = time.monotonic()
        if (now - _MAP_LAST_CHECK) < _CHECK_INTERVAL_SEC:
            return _MAP
        _MAP_LAST_CHECK = now
    mtime = _file_mtime(CACHE_FILE)
    if _MAP is not None and _MAP_STAMP == mtime:
        return _MAP
    if mtime > 0:
        try:
            _MAP = _parse_exchange_payload(json.loads(Path(CACHE_FILE).read_text()))
        except Exception as exc:
            logger.warning("[listing_exchange] 交易所表解析失败 (fail-open): %s", exc, exc_info=True)
            _MAP = {}
    else:
        _MAP = {}
    _MAP_STAMP = mtime
    return _MAP


def refresh_if_stale(timeout: float = _FETCH_TIMEOUT_SEC) -> bool:
    """显式刷新交易所表 (供生产批处理调用; 测试/离线可用 ALLOW_NETWORK_FETCH=False 关掉)。

    仅当本地文件缺失或超过 7 天 TTL 才打 SEC; 失败 1h 内不重试。
    返回 True = 本次写入了新表。任何异常都被吞掉 (fail-open)。
    """
    global _MAP, _MAP_STAMP, _LAST_FETCH_AT
    if not ALLOW_NETWORK_FETCH:
        return False
    now = time.time()
    mtime = _file_mtime(CACHE_FILE)
    if mtime > 0 and (now - mtime) < _REFRESH_SEC:
        return False
    if (now - _LAST_FETCH_AT) < _FETCH_RETRY_SEC:
        return False
    _LAST_FETCH_AT = now
    try:
        raw = _fetch_sec_exchange_bytes(timeout=timeout)
        if not raw:
            return False
        payload = json.loads(raw)
        if not (isinstance(payload, dict) and isinstance(payload.get("data"), list)
                and payload.get("data")):
            return False
        _atomic_write_bytes(CACHE_FILE, raw)
        _MAP = _parse_exchange_payload(payload)
        _MAP_STAMP = _file_mtime(CACHE_FILE)
        logger.info("[listing_exchange] SEC 交易所表已刷新: %d 只 ticker", len(_MAP))
        return True
    except Exception as exc:
        logger.warning("[listing_exchange] SEC 交易所表刷新失败 (用本地缓存/fail-open): %s", exc, exc_info=True)
        return False


# ── 公开查询: 交易所 ────────────────────────────────────────────────
def exchange_of(symbol: Any) -> Optional[str]:
    """该 ticker 的上市交易所 (SEC 口径: Nasdaq/NYSE/OTC/CBOE/TXSE/...); 查不到 → None。"""
    tk = _ticker(symbol)
    if not tk:
        return None
    ex = _ensure_map().get(tk)
    return ex or None


def is_otc_ticker(symbol: Any) -> bool:
    """True = SEC 注册表明确标为 OTC (场外市场, 非交易所上市)。查不到 → False (fail-open)."""
    return str(exchange_of(symbol) or "").upper() == "OTC"


# ── 公开查询: Futu OTC 拒答文本 ────────────────────────────────────
def is_otc_error_message(message: Any) -> bool:
    """True = Futu 报错文本是"暂不提供美股 OTC 市场行情"(永久不支持, 非故障)."""
    if not message:
        return False
    text = str(message).replace(" ", "").replace("\u3000", "")
    return any(m in text for m in _OTC_ERROR_MARKERS)


_TICKER_AFTER_HANGQING = re.compile(r"行情\s*([A-Za-z]{1,6}(?:[.\-][A-Za-z])?)\b")
_TICKER_SHAPE = re.compile(r"[A-Z]{1,6}(?:[.\-][A-Z])?")


def otc_error_ticker(message: Any) -> Optional[str]:
    """从 Futu OTC 拒答文本里抠出被拒的 ticker (如 '暂不提供美股 OTC 市场行情 GNVR' → GNVR)."""
    if not is_otc_error_message(message):
        return None
    m = _TICKER_AFTER_HANGQING.search(str(message))
    if not m:
        return None
    tk = m.group(1).upper().strip(".-")
    return tk if _TICKER_SHAPE.fullmatch(tk) else None


# ── 公开查询: "无行情源(永久)" 跨进程负缓存 ─────────────────────────
def _read_unsupported_file() -> Dict[str, float]:
    if not UNSUPPORTED_FILE.exists():
        return {}
    try:
        raw = json.loads(Path(UNSUPPORTED_FILE).read_text())
    except Exception:
        return {}
    out: Dict[str, float] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        try:
            until = float(v.get("until") if isinstance(v, dict) else v)
        except (TypeError, ValueError):
            logger.warning("[listing_exchange] 跳过畸形 OTC 负缓存项", exc_info=True)
            continue
        key = _ticker(k)
        if key:
            out[key] = until
    return out


def _load_unsupported() -> Dict[str, float]:
    global _UNSUP, _UNSUP_STAMP, _UNSUP_LAST_CHECK
    if _UNSUP_STAMP >= 0:
        now = time.monotonic()
        if (now - _UNSUP_LAST_CHECK) < _CHECK_INTERVAL_SEC:
            return _UNSUP
        _UNSUP_LAST_CHECK = now
    mtime = _file_mtime(UNSUPPORTED_FILE)
    if _UNSUP_STAMP != mtime:
        _UNSUP = _read_unsupported_file()
        _UNSUP_STAMP = mtime
    return _UNSUP


def is_otc_unsupported(symbol: Any) -> bool:
    """True = 该标的无行情源 (永久): SEC 注册表 OTC ∪ 运行时 Futu OTC 拒答登记。"""
    tk = _ticker(symbol)
    if not tk:
        return False
    if is_otc_ticker(tk):
        return True
    return float(_load_unsupported().get(tk, 0.0) or 0.0) > time.time()


def note_otc_unsupported(symbol: Any, reason: str = "") -> bool:
    """登记"该标的无行情源(永久)"到跨进程负缓存 (90 天 TTL)。

    返回 True = 本次新增登记 (调用方据此只打一条 WARNING; 已登记/已在 SEC 表 → False)。
    任何 IO 异常都被吞掉 (fail-open, 不得影响取价主链)。
    """
    global _UNSUP_STAMP
    tk = _ticker(symbol)
    if not tk:
        return False
    if is_otc_ticker(tk):
        return False  # 已在 SEC 注册表判 OTC, 无需落盘
    now = time.time()
    if float(_load_unsupported().get(tk, 0.0) or 0.0) > now:
        return False
    entry = {"until": now + _UNSUPPORTED_TTL_SEC, "noted_at": now,
             "reason": str(reason or "")[:80]}
    try:
        path = Path(UNSUPPORTED_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(path.name + ".lock")
        with open(str(lock_path), "w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                cur = _read_unsupported_file()
                cur = {k: v for k, v in cur.items() if v > now}
                cur[tk] = entry["until"]
                payload = {k: {"until": v} for k, v in cur.items()}
                payload[tk]["reason"] = entry["reason"]
                payload[tk]["noted_at"] = entry["noted_at"]
                tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
                tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))
                os.replace(tmp, path)
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
        _UNSUP_STAMP = -1.0  # 下次读强制重载
        return True
    except Exception as exc:
        logger.warning("[listing_exchange] OTC 负缓存写入失败 (fail-open): %s", exc, exc_info=True)
        return False


def _reset_for_tests() -> None:
    """清进程内缓存 (测试用)."""
    global _MAP, _MAP_STAMP, _MAP_LAST_CHECK, _LAST_FETCH_AT, _UNSUP, _UNSUP_STAMP
    global _UNSUP_LAST_CHECK
    _MAP, _MAP_STAMP, _LAST_FETCH_AT = None, -1.0, 0.0
    _UNSUP, _UNSUP_STAMP = {}, -1.0
    _MAP_LAST_CHECK, _UNSUP_LAST_CHECK = 0.0, 0.0
