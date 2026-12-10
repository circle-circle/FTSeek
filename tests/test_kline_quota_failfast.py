"""历史K线"额度耗尽"必须 fail-fast —— 不是限频, 重试纯空转.

背景 (2026-12-10 归因, 见 scripts/settle_ext_short_nearmiss.py 头部):
  `settle_ext_short_nearmiss` 自 2026-10-29 起因「失败行也退避重试 + 账本写入在循环之后」
  每轮都撞 cron `timeout 300` 被杀 ⇒ 零产出; 而 12-08 06:10 那一轮额度尚有余量,
  419 次历史K请求一次消耗 258/300 的 7 日额度 (86%), 把生产链的日K打到降级。

本文件守三件事 (每条都在改动前必红):
  1. 额度原文 → 单次调用即抛 _QuotaExhausted, 不再 3/6/9s 退避 (18s/标的的空转源);
  2. 原文落在第二位 (富途实际形态是 (ret=-1, "<错误文本>", None)) 或第三位都必须识别;
  3. 瞬时限频仍保留有界重试 (不能把"频率太高"也当额度杀死);
  4. 结算器撞墙时**中止本轮**且已算出的行照常落盘 (否则又被 timeout 杀成零产出)。
"""
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import scripts.settle_extended_hours as SEH      # noqa: E402
import scripts.settle_ext_short_nearmiss as SET  # noqa: E402

QUOTA_TEXT = ("历史K线额度不足，请求失败（已用正股额度：300/300，期权额度：0/60）。"
              "额度会在7天后全部释放。")
FREQ_TEXT = "获取历史K线频率太高，请求失败，每30秒最多60次。"


class _Ctx:
    """按脚本给出的应答序列逐次返回; 记录每次调用, 便于断言"只打了一次"。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def request_history_kline(self, *a, **kw):
        self.calls += 1
        return self.replies[min(self.calls - 1, len(self.replies) - 1)]


def _freeze_interval(monkeypatch):
    """把"距上次调用"设为 0 ⇒ 不因限频间隔 sleep, 只在退避时 sleep (可数)。"""
    monkeypatch.setattr(SEH, "_last_kline_ts", [time.time()])


def _no_sleep(monkeypatch):
    """记录 sleep 秒数。0.6 是限频间隔 (每次都该有), 3/6/9 才是失败退避 —— 断言只看退避。"""
    sleeps = []
    monkeypatch.setattr(SEH.time, "sleep", lambda s: sleeps.append(s))
    return sleeps


def _backoff(sleeps):
    return [s for s in sleeps if s in (3, 6, 9)]


# ── 1/2. 额度: 单次即抛, 不重试 ──────────────────────────────────────────────
def test_quota_in_second_slot_fails_fast(monkeypatch):
    """富途实际形态 (ret=-1, '<错误文本>', None): 原文在第二位。"""
    _freeze_interval(monkeypatch)
    sleeps = _no_sleep(monkeypatch)
    ctx = _Ctx([(-1, QUOTA_TEXT, None)])
    try:
        SEH._kline_call(ctx, "US.X", "K_DAY", "2026-12-01", "2026-12-05", 6)
        assert False, "额度耗尽必须抛 _QuotaExhausted"
    except SEH._QuotaExhausted as exc:
        assert "额度不足" in str(exc)
    assert ctx.calls == 1, "额度耗尽不得重试 (实测 3 次退避 = 18s/标的的空转源)"
    assert _backoff(sleeps) == [], "额度耗尽不得退避 sleep"


def test_quota_in_third_slot_fails_fast(monkeypatch):
    """兼容 (ret=-1, None, '<错误文本>') 形态 —— 两处都看, 不能只认一位。"""
    _freeze_interval(monkeypatch)
    _no_sleep(monkeypatch)
    ctx = _Ctx([(-1, None, QUOTA_TEXT)])
    try:
        SEH._kline_call(ctx, "US.X", "K_DAY", "2026-12-01", "2026-12-05", 6)
        assert False, "额度耗尽必须抛 _QuotaExhausted"
    except SEH._QuotaExhausted:
        pass
    assert ctx.calls == 1


def test_quota_raised_as_exception_from_sdk_also_fails_fast(monkeypatch):
    """SDK 直接抛异常时, 异常文本同样要过分类器。"""
    _freeze_interval(monkeypatch)
    _no_sleep(monkeypatch)

    class _Raising:
        calls = 0

        def request_history_kline(self, *a, **kw):
            self.calls += 1
            raise RuntimeError(QUOTA_TEXT)

    ctx = _Raising()
    try:
        SEH._kline_call(ctx, "US.X", "K_DAY", "2026-12-01", "2026-12-05", 6)
        assert False, "额度耗尽必须抛 _QuotaExhausted"
    except SEH._QuotaExhausted:
        pass
    assert ctx.calls == 1


# ── 3. 瞬时限频: 仍有界重试 ─────────────────────────────────────────────────
def test_transient_frequency_error_still_retries(monkeypatch):
    """「获取历史K线频率太高」是瞬时窗口限频, 必须保留 3 次重试 (不得被额度分类吃掉)。"""
    _freeze_interval(monkeypatch)
    sleeps = _no_sleep(monkeypatch)
    ctx = _Ctx([(-1, FREQ_TEXT, None)])
    try:
        SEH._kline_call(ctx, "US.X", "K_DAY", "2026-12-01", "2026-12-05", 6)
        assert False, "重试用尽必须抛 _KlineUnavailable"
    except SEH._KlineUnavailable:
        pass
    assert ctx.calls == SEH._KLINE_RETRIES
    assert _backoff(sleeps) == [3, 6, 9][:SEH._KLINE_RETRIES], "瞬时限频仍按 3/6/9s 退避"


# ── 4. 结算器: 撞墙中止本轮 + 已完成行落盘 ──────────────────────────────────
def _settler(tmp_path, monkeypatch):
    d = tmp_path / "nm"
    d.mkdir()
    monkeypatch.setattr(SET, "SHADOW_DIR", d)
    monkeypatch.setattr(SET, "SETTLED", tmp_path / "settled.jsonl")
    monkeypatch.setattr(SET, "LATEST", tmp_path / "latest.json")
    monkeypatch.setattr(SET, "_open_ctx", lambda: object())
    monkeypatch.setattr(sys, "argv", ["settle"])
    return d


def _rows(n):
    return {"premarket:US.S%d" % i: {
        "symbol": "US.S%d" % i, "session": "premarket", "chg_pct": 2.4, "px": 100.0,
        "volume": 1, "first_ts": "2026-12-01T05:00:00-05:00", "ticks": 2} for i in range(n)}


def test_nearmiss_settle_row_marks_quota_distinct_from_api_unavailable(monkeypatch):
    """额度耗尽必须与「接口不可用」分开记 —— 否则下轮还会按 api_unavailable 全量重试。"""
    monkeypatch.setattr(SET, "_open_ctx", lambda: object())
    seen = {"calls": 0}

    def _boom(*a, **kw):
        seen["calls"] += 1
        raise SEH._QuotaExhausted("US.S0 2026-12-01: " + QUOTA_TEXT)

    monkeypatch.setattr(SEH, "_day_bars", _boom)
    res = SET._settle_row(list(_rows(1).values())[0])
    assert res == {"settled": False, "reason": "quota_exhausted",
                   "detail": "US.S0 2026-12-01: " + QUOTA_TEXT}
    assert seen["calls"] == 1


def test_nearmiss_main_aborts_and_persists_finished_rows(tmp_path, monkeypatch, capsys):
    """撞额度墙即停: 只跑必要的那几行, 已算出的落账本, 且打印中止原因。"""
    d = _settler(tmp_path, monkeypatch)
    (d / "2026-12-01.json").write_text(json.dumps(
        {"et_date": "2026-12-01", "short_gap_min": 3.0, "band_lo": 2.0, "rows": _rows(4)}))
    calls = []

    def _fake_settle(row):
        calls.append(row["symbol"])
        if len(calls) == 2:                      # 第 2 行撞墙
            return {"settled": False, "reason": "quota_exhausted", "detail": QUOTA_TEXT}
        return {"settled": True, "source": "replay_bars:2026-12-01",
                "mfe_pct": 1.0, "mae_pct": 1.5, "close_pct": 0.5, "verdict": "FADE"}

    monkeypatch.setattr(SET, "_settle_row", _fake_settle)
    SET.main()
    assert len(calls) == 2, "撞墙后必须停止, 不得继续走完剩余标的"
    lines = [json.loads(x) for x in (tmp_path / "settled.jsonl").read_text().splitlines() if x.strip()]
    assert len(lines) == 1 and lines[0]["settled"] is True, "撞墙前算完的行必须落盘 (不是整轮丢弃)"
    out = capsys.readouterr().out
    assert "中止" in out and "额度耗尽" in out


def test_nearmiss_main_without_quota_walks_all_rows(tmp_path, monkeypatch):
    """反向: 没撞墙时必须走完全部行 —— 防止把"中止"写成无条件 break。"""
    d = _settler(tmp_path, monkeypatch)
    (d / "2026-12-01.json").write_text(json.dumps(
        {"et_date": "2026-12-01", "short_gap_min": 3.0, "band_lo": 2.0, "rows": _rows(3)}))
    seen = []
    monkeypatch.setattr(SET, "_settle_row", lambda row: (
        seen.append(row["symbol"]), {"settled": True, "source": "x",
                                     "mfe_pct": 1.0, "mae_pct": 1.0,
                                     "close_pct": 0.0, "verdict": "FADE"})[1])
    SET.main()
    assert len(seen) == 3
    assert len((tmp_path / "settled.jsonl").read_text().splitlines()) == 3


# ── 5. 零额度日K路径 (subscribe K_DAY + get_cur_kline) ──────────────────────
#  活体验证 (2026-12-10, 额度 300/300 已尽, 3 个不在窗口内的新标的):
#  used 不变 = 零历史额度; 1000 根上限; OHLC 与 request_history_kline 缓存逐值一致;
#  代价 = 每标的 1 个订阅槽 (剩 232) + 0.01-0.08s。以下钉子只守接线, 不替代那次实测。
import datetime as _dt      # noqa: E402

import pandas as pd         # noqa: E402


def _kl(bars):
    return pd.DataFrame([{"time_key": d + " 00:00:00", "open": o, "high": h,
                          "low": l, "close": c} for d, o, h, l, c in bars])


class _CurKlineCtx:
    """日K历史接口一律报额度耗尽; 零额度路径按给定 bars 返回。"""

    def __init__(self, bars, subscribe_ret=0, get_ret=0):
        self.bars = bars
        self.subscribe_ret = subscribe_ret
        self.get_ret = get_ret
        self.calls = {"hist": 0, "sub": 0, "get": 0, "unsub": 0}

    def request_history_kline(self, *a, **kw):
        self.calls["hist"] += 1
        return -1, QUOTA_TEXT, None

    def subscribe(self, codes, types):
        self.calls["sub"] += 1
        return self.subscribe_ret, None

    def unsubscribe(self, codes, types):
        self.calls["unsub"] += 1
        return 0, None

    def get_cur_kline(self, code, n, ktype):
        self.calls["get"] += 1
        return self.get_ret, (_kl(self.bars) if self.get_ret == 0 else None)


def _reset_bars(monkeypatch):
    monkeypatch.setattr(SEH, "_day_bars_cache", {})
    monkeypatch.setattr(SEH, "_last_kline_ts", [time.time()])
    monkeypatch.setattr(SEH.time, "sleep", lambda s: None)


def test_drop_partial_date_gates_intraday_only():
    """盘中/盘前的当日 bar 必须丢; 收盘后 (ET≥16:15) 当日 bar 才是终值。"""
    assert SEH._drop_partial_date(_dt.datetime(2026, 12, 10, 10, 0)) == "2026-12-10"
    assert SEH._drop_partial_date(_dt.datetime(2026, 12, 10, 16, 14)) == "2026-12-10"
    assert SEH._drop_partial_date(_dt.datetime(2026, 12, 10, 16, 15)) is None
    assert SEH._drop_partial_date(_dt.datetime(2026, 12, 10, 20, 0)) is None


def test_day_bars_falls_back_to_cur_kline_when_quota_exhausted(monkeypatch):
    """额度耗尽 ⇒ 走 subscribe+get_cur_kline, 返回同一窗口的 bars, 且用完即退订。"""
    _reset_bars(monkeypatch)
    ctx = _CurKlineCtx([("2026-11-30", 10, 11, 9.5, 10.5),
                        ("2026-12-01", 10.5, 11.2, 10.2, 11.0),
                        ("2026-12-02", 11.0, 11.4, 10.8, 11.1)])
    bars = SEH._day_bars(ctx, "US.X", "2026-11-30", 3)
    assert [b["date"] for b in bars] == ["2026-11-30", "2026-12-01", "2026-12-02"]
    assert bars[0]["close"] == 10.5
    assert ctx.calls["hist"] == 1, "先走一次历史接口 (撞额度即可)"
    assert ctx.calls["sub"] == 1 and ctx.calls["get"] == 1
    assert ctx.calls["unsub"] == 1, "退订尽力而为 (富途拒 1min 内退订, 槽位靠服务端回收)"
    # 记忆化: 第二次同参数不再打接口
    SEH._day_bars(ctx, "US.X", "2026-11-30", 3)
    assert ctx.calls["get"] == 1


def test_day_bars_fallback_without_coverage_still_raises_quota(monkeypatch):
    """零额度路径只覆盖最近 N 根: 起点更早 ⇒ 覆盖不足, 仍抛额度错误 (下轮补), 不当无数据。"""
    _reset_bars(monkeypatch)
    ctx = _CurKlineCtx([("2026-11-30", 10, 11, 9.5, 10.5),
                        ("2026-12-01", 10.5, 11.2, 10.2, 11.0)])
    try:
        SEH._day_bars(ctx, "US.X", "2024-01-02", 3)
        assert False, "覆盖不足必须抛 _QuotaExhausted, 不能返回近期 bars 冒充"
    except SEH._QuotaExhausted:
        pass


def test_day_bars_fallback_returns_none_when_subscribe_fails(monkeypatch):
    """订阅失败 (槽位满/权限) ⇒ 同样按额度不可用处理, 不静默当无数据。"""
    _reset_bars(monkeypatch)
    ctx = _CurKlineCtx([("2026-11-30", 10, 11, 9.5, 10.5)], subscribe_ret=-1)
    try:
        SEH._day_bars(ctx, "US.X", "2026-11-30", 3)
        assert False, "订阅失败必须抛 _QuotaExhausted"
    except SEH._QuotaExhausted:
        pass
    assert ctx.calls["get"] == 0


# ── 6. 零额度 5m 路径 (MFE/MAE 用) ─────────────────────────────────────────
class _CurFiveMinCtx:
    """日/5m 历史接口一律报额度耗尽; 5m 零额度路径返回给定 (date, minute) 行。"""

    def __init__(self, rows):
        self.rows = rows
        self.calls = {"hist": 0, "sub": 0, "get": 0}

    def request_history_kline(self, *a, **kw):
        self.calls["hist"] += 1
        return -1, QUOTA_TEXT, None

    def subscribe(self, codes, types):
        self.calls["sub"] += 1
        return 0, None

    def unsubscribe(self, codes, types):
        return -1, "订阅时间过短"

    def get_cur_kline(self, code, n, ktype):
        self.calls["get"] += 1
        return 0, pd.DataFrame([{"time_key": ts, "open": o, "high": h,
                                "low": l, "close": c} for ts, o, h, l, c in self.rows])


def _reset_intraday(monkeypatch):
    monkeypatch.setattr(SEH, "_intraday_cache", {})
    monkeypatch.setattr(SEH, "_last_kline_ts", [time.time()])
    monkeypatch.setattr(SEH.time, "sleep", lambda s: None)


def test_intraday_falls_back_to_cur_kline_5m(monkeypatch):
    """额度耗尽 ⇒ 5m 走零额度路径, 只取目标日那几根 (不得混入其它交易日)。"""
    _reset_intraday(monkeypatch)
    ctx = _CurFiveMinCtx([
        ("2026-12-08 15:55:00", 10, 10.5, 9.9, 10.2),
        ("2026-12-09 09:35:00", 10.2, 10.8, 10.0, 10.6),
        ("2026-12-09 15:55:00", 10.6, 11.0, 10.4, 10.9),
        ("2026-12-10 09:35:00", 11.0, 11.1, 10.7, 10.8),
    ])
    highs, lows, closes = SEH._intraday_path(ctx, "US.X", "2026-12-09")
    assert (highs, lows, closes) == ([10.8, 11.0], [10.0, 10.4], [10.6, 10.9])
    assert ctx.calls["sub"] == 1 and ctx.calls["get"] == 1


def test_intraday_out_of_depth_raises_quota(monkeypatch):
    """目标日不在零额度窗口内 ⇒ 抛额度错误 (下轮补), 不得当成该日无 5m 数据。"""
    _reset_intraday(monkeypatch)
    ctx = _CurFiveMinCtx([("2026-12-09 09:35:00", 10.2, 10.8, 10.0, 10.6)])
    try:
        SEH._intraday_path(ctx, "US.X", "2026-11-02")
        assert False, "深度不够必须抛 _QuotaExhausted"
    except SEH._QuotaExhausted:
        pass


def test_intraday_in_range_but_empty_is_none(monkeypatch):
    """日期在窗口内却没有 bar ⇒ 确实无数据 (返回 None), 与额度不可用分开。"""
    _reset_intraday(monkeypatch)
    ctx = _CurFiveMinCtx([("2026-12-08 15:55:00", 10, 10.5, 9.9, 10.2),
                          ("2026-12-10 09:35:00", 11.0, 11.1, 10.7, 10.8)])
    assert SEH._intraday_path(ctx, "US.X", "2026-12-09") is None