"""refresh_daily_bars 历史K线额度分类契约 (2026-12-09, DEB-20261209 P0 批).

病灶 (12-09 实测): 历史K线额度 300/300 (7日窗按 distinct 标的计), 404 票扫描
30 成功/374 失败; 失败票当夜被重试 3 轮 = 无效请求风暴, 错误原文只在 DEBUG 可见。

本文件钉住不可退让的语义:
  ① quota 错误 (「历史K线额度不足」/「已用正股额度」/「7天后全部释放」) 当夜不再重试,
     但**不得中止整扫描循环** —— 窗内票重复请求免费, 中止会让字母序靠后的窗内票
     30→0 回归 (DEB §10.4);
  ② transient (含 provider 60次/30s「K线配额窗口满」瞬时限速) 保留有界重试,
     不得误判为 quota;
  ③ 聚合**一条** WARNING 带原文+计数 (逐票仍 DEBUG, ≤3条/日);
  ④ state 扩展量纲契约: quota_blocked_count=int==len(list), degraded bool, syms 带 US. 前缀;
     无消费方的 transient_failed_syms/ok_total 不落盘；跨日重置;
  ⑤ 旧 state (无 quota 键) 与旧 fake do_refresh (无 quota 键) 向后兼容;
  ⑥ pangan `_pick_refresh_summary` 仍只认「完成:」/「失败票:」两标记。

零网络: futu 模块整体 mock; 零生产写: DAILY_DIR/STATE 指 tmp。
"""
import json
import logging
import sys
import types
from datetime import datetime

import pytest

import scripts.refresh_daily_bars as rdb

QUOTA_RAW_1209 = ("历史K线额度不足，请求失败（已用正股额度300/300，期权0/60）。"
                  "额度会在7天后全部释放。")
QUOTA_RAW_0930 = "历史K线额度不足，请求失败（已用正股额度：1000/1000，期权额度：0/200）"
TRANSIENT_RAW = "K线配额窗口满 等待超时"


# ── ① 错误分类纯函数 ──────────────────────────────────────────────────

@pytest.mark.parametrize("raw", [QUOTA_RAW_1209, QUOTA_RAW_0930,
                                 "额度会在7天后全部释放"])
def test_classifier_quota(raw):
    assert rdb._classify_kline_error(raw) == "quota"


@pytest.mark.parametrize("raw", [TRANSIENT_RAW, "Read timed out", "请求频率过高",
                                 "连接失败", "timeout"])
def test_classifier_transient(raw):
    assert rdb._classify_kline_error(raw) == "transient"


@pytest.mark.parametrize("raw", ["未知股票 US.XXXX", "", None, "<NoneType>"])
def test_classifier_other(raw):
    assert rdb._classify_kline_error(raw) == "other"


def test_rate_limit_window_is_not_quota():
    """「K线配额窗口满」是 60次/30s 瞬时限速, 与 7日历史额度是两堵墙, 不得混淆。"""
    assert rdb._classify_kline_error(TRANSIENT_RAW) != "quota"


# ── do_refresh 扫描级语义 (futu 整体 mock) ─────────────────────────────

class _FakeDF:
    def __init__(self, rows):
        self._rows = rows

    def iterrows(self):
        return iter(list(enumerate(self._rows)))


def _ok_df(day="2026-12-08"):
    return _FakeDF([{"time_key": f"{day} 00:00:00", "open": 1.0, "high": 2.0,
                     "low": 0.5, "close": 1.5}])


@pytest.fixture
def scan_env(tmp_path, monkeypatch):
    """tmp 日K目录 + mock futu + sleep  recorder。scripts 返回 {sym: (ret,data,key)}。"""
    daily = tmp_path / "replay_bars_daily"
    daily.mkdir()
    monkeypatch.setattr(rdb, "DAILY_DIR", daily)
    monkeypatch.setattr(rdb, "STATE", tmp_path / "state.json")
    # hermetic: 不得读真实 active pool；默认不存在的临时池 ⇒ 不 bootstrap 额外票。
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", tmp_path / "pool.json")
    sleeps = []
    monkeypatch.setattr(rdb, "time", types.SimpleNamespace(sleep=lambda s: sleeps.append(s)))

    calls = []
    reqs = []
    scripts = {}

    class _Ctx:
        def __init__(self, *a, **k):
            pass

        def request_history_kline(self, sym, **kw):
            calls.append(sym)
            reqs.append({"sym": sym, **kw})
            return scripts.get(sym, (-1, QUOTA_RAW_1209, None))

        def close(self):
            pass

    fake_futu = types.ModuleType("futu")
    fake_futu.KLType = types.SimpleNamespace(K_DAY="K_DAY")
    fake_futu.AuType = types.SimpleNamespace(QFQ="QFQ")
    fake_futu.RET_OK = 0
    fake_futu.OpenQuoteContext = _Ctx
    monkeypatch.setitem(sys.modules, "futu", fake_futu)

    def mk(sym, last="2026-12-07"):
        (daily / f"{sym.replace('.', '_')}.json").write_text(
            json.dumps([[last, 1.0, 2.0, 0.5, 1.0]]), encoding="utf-8")

    return {"daily": daily, "calls": calls, "reqs": reqs, "scripts": scripts,
            "sleeps": sleeps, "mk": mk}


def test_quota_does_not_abort_scan_and_keeps_pacing(scan_env, caplog):
    """①核心: quota 票失败后继续扫描其余票 (窗内票仍刷新), 且每票都节流。"""
    env = scan_env
    env["mk"]("US.AAA")
    env["mk"]("US.MMM")
    env["mk"]("US.ZZZ")
    env["scripts"]["US.MMM"] = (0, _ok_df(), None)
    # AAA/ZZZ 默认 quota 错误
    with caplog.at_level(logging.DEBUG, logger="ftseek.refresh_daily_bars"):
        res = rdb.do_refresh()
    assert env["calls"] == ["US.AAA", "US.MMM", "US.ZZZ"], \
        "quota 失败中止了整循环 ⇒ 字母序靠后的窗内票不再刷新 (30→0 回归)"
    assert res["ok"] == 1 and res["fail"] == 2
    assert res["quota_blocked_syms"] == ["US.AAA", "US.ZZZ"]
    assert res["failed_syms"] == ["US.AAA", "US.ZZZ"]
    assert "300/300" in res["quota_error_raw"]
    assert env["sleeps"] == [rdb.KLINE_PACING_SECONDS] * 3, \
        "quota 命中跳过节流 ⇒ quota 段毫秒级连发越过 OpenD 60次/30s"
    rows = json.loads((env["daily"] / "US_MMM.json").read_text())
    assert rows[-1][0] == "2026-12-08", "窗内票必须正常增量回写"
    warns = [r for r in caplog.records
             if r.levelno == logging.WARNING and "历史K线额度耗尽" in r.getMessage()]
    assert len(warns) == 1, "配额 WARNING 必须聚合恰一条"
    assert "300/300" in warns[0].getMessage() and "2 票" in warns[0].getMessage()


def test_no_two_requests_without_pacing(scan_env):
    """反例: 旧行为 quota 命中后无 sleep, 事件序列会出现 call,call; 现必须 call,sleep 交替。"""
    env = scan_env
    for sym in ("US.AAA", "US.BBB", "US.CCC"):
        env["mk"](sym)  # 全部 quota
    events = []
    orig_sleep = env["sleeps"].append
    rdb.time.sleep = lambda s: (events.append(("sleep", s)), orig_sleep(s))
    fake_ctx = sys.modules["futu"].OpenQuoteContext

    class _RecordingCtx(fake_ctx):
        def request_history_kline(self, sym, **kw):
            events.append(("call", sym))
            return super().request_history_kline(sym, **kw)

    sys.modules["futu"].OpenQuoteContext = _RecordingCtx
    rdb.do_refresh()
    kinds = [e[0] for e in events]
    assert kinds == ["call", "sleep", "call", "sleep", "call", "sleep"], \
        f"出现连续请求未节流: {events}"
    assert all(e[1] == rdb.KLINE_PACING_SECONDS for e in events if e[0] == "sleep")


def test_active_pool_priority_precedes_alphabetical_cold_symbols(scan_env, monkeypatch):
    """持仓→MANUAL→有效计划→其他；冷票仍扫描，不因额度而删除。"""
    env = scan_env
    for sym in ("US.ZZZ", "US.MMM", "US.PPP", "US.AAA", "US.OLD"):
        env["mk"](sym)
    pool = env["daily"].parent / "pool.json"
    pool.write_text(json.dumps({"entries": [
        {"code": "US.ZZZ", "source": "POSITION", "expires_at": None},
        {"code": "US.MMM", "source": "MANUAL", "expires_at": None},
        {"code": "US.PPP", "source": "SCAN", "expires_at": "2027-01-01T00:00:00+00:00"},
        {"code": "US.OLD", "source": "SCAN", "expires_at": None},
    ]}))
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", pool)
    rdb.do_refresh()
    assert env["calls"] == ["US.ZZZ", "US.MMM", "US.PPP", "US.AAA", "US.OLD"]


def _write_pool(env, entries):
    pool = env["daily"].parent / "pool.json"
    pool.write_text(json.dumps({"entries": entries}))
    return pool


def test_required_symbol_without_replay_file_is_bootstrapped(scan_env, monkeypatch):
    """②bootstrap: 活池 required 票缺 replay 文件时, 空 rows 拉初始历史并建文件。"""
    env = scan_env
    env["mk"]("US.OLD")
    env["scripts"]["US.OLD"] = (0, _ok_df("2026-12-08"), None)
    env["scripts"]["US.NEW"] = (0, _ok_df("2026-12-08"), None)
    pool = _write_pool(env, [{"code": "US.NEW", "source": "POSITION", "expires_at": None}])
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", pool)
    res = rdb.do_refresh()
    assert "US.NEW" in env["calls"]
    req = [r for r in env["reqs"] if r["sym"] == "US.NEW"][0]
    assert req["start"] < "2022-01-01", f"bootstrap 必须拉初始历史而不是当日: {req['start']}"
    new_file = env["daily"] / "US_NEW.json"
    assert new_file.exists(), "bootstrap 后必须建 replay 文件"
    rows = json.loads(new_file.read_text())
    assert rows[-1][0] == "2026-12-08"
    assert res["ok"] == 2, "旧票 + bootstrap 新票都应计入刷新"


def test_only_syms_bootstrap_does_not_expand_to_other_missing(scan_env, monkeypatch):
    """only_syms 重试路径: 只 bootstrap 集合内缺文件票, 不得扩围到池内其它缺文件票。"""
    env = scan_env
    env["mk"]("US.OLD")
    env["scripts"]["US.NEW1"] = (0, _ok_df("2026-12-08"), None)
    env["scripts"]["US.NEW2"] = (0, _ok_df("2026-12-08"), None)
    pool = _write_pool(env, [
        {"code": "US.NEW1", "source": "POSITION", "expires_at": None},
        {"code": "US.NEW2", "source": "POSITION", "expires_at": None},
    ])
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", pool)
    rdb.do_refresh(only_syms={"US.NEW1"})
    assert env["calls"] == ["US.NEW1"], "only_syms 不得扩围到 US.NEW2"
    assert (env["daily"] / "US_NEW1.json").exists()
    assert not (env["daily"] / "US_NEW2.json").exists()


def test_non_quota_errors_aggregated_with_bounded_raw(scan_env, caplog):
    """非 quota 失败聚合成恰一条 WARNING (计数+有界原文), 仍不进 quota 名单。"""
    env = scan_env
    env["mk"]("US.AAA"); env["mk"]("US.BBB")
    long_err = "未知股票 " + "X" * 500
    env["scripts"]["US.AAA"] = (-1, long_err, None)
    env["scripts"]["US.BBB"] = (-1, "timeout after 30s", None)
    with caplog.at_level(logging.WARNING, logger="ftseek.refresh_daily_bars"):
        res = rdb.do_refresh()
    warns = [r for r in caplog.records
             if r.levelno == logging.WARNING and "非配额失败" in r.getMessage()]
    assert len(warns) == 1
    msg = warns[0].getMessage()
    assert "2 票" in msg and "未知股票" in msg
    assert len(res["other_error_raw"]) <= 200
    assert res["other_failed_syms"] == ["US.AAA", "US.BBB"]
    assert res["quota_blocked_syms"] == []


def test_bad_pool_falls_back_to_alphabetical_with_warning(scan_env, monkeypatch, caplog):
    env = scan_env
    env["mk"]("US.AAA"); env["mk"]("US.ZZZ")
    pool = env["daily"].parent / "pool.json"
    pool.write_text("{bad")
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", pool)
    with caplog.at_level(logging.WARNING, logger="ftseek.refresh_daily_bars"):
        rdb.do_refresh()
    assert env["calls"] == ["US.AAA", "US.ZZZ"]
    assert "活跃池不可读" in caplog.text


def test_transient_failure_keeps_sleep_and_not_quota(scan_env):
    """②transient 票: 计入 fail 但不进 quota 名单, sleep 保留 (限速保护)。"""
    env = scan_env
    env["mk"]("US.AAA")
    env["scripts"]["US.AAA"] = (-1, TRANSIENT_RAW, None)
    res = rdb.do_refresh()
    assert res["fail"] == 1 and res["quota_blocked_syms"] == []
    assert res["failed_syms"] == ["US.AAA"]
    assert env["sleeps"] == [1.2]


def test_clean_scan_no_quota_warning(scan_env, caplog):
    env = scan_env
    env["mk"]("US.MMM")
    env["scripts"]["US.MMM"] = (0, _ok_df(), None)
    with caplog.at_level(logging.DEBUG, logger="ftseek.refresh_daily_bars"):
        res = rdb.do_refresh()
    assert res["ok"] == 1 and res["fail"] == 0 and res["quota_blocked_syms"] == []
    assert not [r for r in caplog.records
                if r.levelno == logging.WARNING and "历史K线额度耗尽" in r.getMessage()]


# ── run_check 执行门级语义 ─────────────────────────────────────────────

@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setattr(rdb, "STATE", tmp_path / "state.json")
    calls = []
    box = {"date": "2026-12-08", "result": {}}
    monkeypatch.setattr(rdb, "_today_et", lambda: box["date"])

    def fake(limit=0, dry_run=False, only_syms=None):
        calls.append(set(only_syms) if only_syms else None)
        return dict(box["result"])

    monkeypatch.setattr(rdb, "do_refresh", fake)
    return {"calls": calls, "box": box, "state_path": rdb.STATE}


def _quota_result():
    return {"ok": 30, "skip": 0, "fail": 2, "failed_syms": ["US.AAA", "US.ZZZ"],
            "quota_blocked_syms": ["US.AAA", "US.ZZZ"], "quota_error_raw": QUOTA_RAW_1209}


def test_quota_only_night_stops_tonight(gate):
    """①quota-only 夜: 首轮即 done (DEGRADED), 后续轮零调用; 次日重新全量。"""
    gate["box"]["result"] = _quota_result()
    for _ in range(5):
        rdb.run_check(None)
    assert len(gate["calls"]) == 1, "quota 票当夜被重试 = 无效请求风暴回归"
    st = json.loads(gate["state_path"].read_text())
    assert st["done"] is True and st["degraded"] is True
    assert st["quota_blocked_syms"] == ["US.AAA", "US.ZZZ"]
    assert st["quota_blocked_count"] == 2
    assert st["quota_error_raw"] == QUOTA_RAW_1209
    assert "transient_failed_syms" not in st
    # 次日重置: quota 名单清空, 重新全量 (额度 7日窗释放后重新尝试)
    gate["box"]["date"] = "2026-12-09"
    gate["box"]["result"] = {"ok": 404, "skip": 0, "fail": 0, "failed_syms": [],
                             "quota_blocked_syms": [], "quota_error_raw": ""}
    rdb.run_check(None)
    assert len(gate["calls"]) == 2 and gate["calls"][1] is None
    st = json.loads(gate["state_path"].read_text())
    assert st["quota_blocked_syms"] == [] and st["degraded"] is False


def test_mixed_night_retries_only_transient(gate):
    """①②混合夜: 第2轮只重试 transient 票, quota 名单跨轮累计且保持 DEGRADED。"""
    gate["box"]["result"] = {"ok": 1, "skip": 0, "fail": 3,
                             "failed_syms": ["US.AAA", "US.BBB", "US.TTT"],
                             "quota_blocked_syms": ["US.AAA", "US.BBB"],
                             "quota_error_raw": QUOTA_RAW_1209}
    rdb.run_check(None)
    gate["box"]["result"] = {"ok": 1, "skip": 0, "fail": 0, "failed_syms": [],
                             "quota_blocked_syms": [], "quota_error_raw": ""}
    rdb.run_check(None)
    assert gate["calls"][0] is None
    assert gate["calls"][1] == {"US.TTT"}, "第2轮必须排除 quota 票只重试 transient"
    st = json.loads(gate["state_path"].read_text())
    assert st["done"] is True and st["degraded"] is True
    assert st["quota_blocked_syms"] == ["US.AAA", "US.BBB"]
    assert st["failed_syms"] == [] and "ok_total" not in st


def test_transient_only_night_keeps_bounded_retry(gate):
    """②纯 transient 夜: 既有 3 轮封顶语义不变, degraded=False。"""
    gate["box"]["result"] = {"ok": 403, "skip": 0, "fail": 1,
                             "failed_syms": ["US.TTT"],
                             "quota_blocked_syms": [], "quota_error_raw": ""}
    for _ in range(10):
        rdb.run_check(None)
    assert len(gate["calls"]) == rdb.MAX_ATTEMPTS_ON_FAIL
    st = json.loads(gate["state_path"].read_text())
    assert st["done"] is True and st["degraded"] is False
    assert st["failed_syms"] == ["US.TTT"]


def test_old_state_without_quota_keys_compat(gate):
    """⑤生产存量 state (12-08 形态, 无 quota 键) 过渡: 重试一轮即分类停止。"""
    gate["state_path"].write_text(json.dumps(
        {"date": "2026-12-08", "done": False, "attempts": 1,
         "failed_syms": ["US.AAA", "US.ZZZ"]}), encoding="utf-8")
    gate["box"]["result"] = _quota_result()
    rdb.run_check(None)
    rdb.run_check(None)
    assert len(gate["calls"]) == 1
    st = json.loads(gate["state_path"].read_text())
    assert st["done"] is True and st["quota_blocked_count"] == 2


def test_state_field_units_contract(gate):
    """④新落盘字段量纲契约 (军规 2026-09-02): 计数=int, 名单=list[str US.], 旗标=bool。"""
    gate["box"]["result"] = _quota_result()
    rdb.run_check(None)
    st = json.loads(gate["state_path"].read_text())
    assert isinstance(st["quota_blocked_count"], int)
    assert st["quota_blocked_count"] == len(st["quota_blocked_syms"])
    assert "ok_total" not in st
    assert isinstance(st["degraded"], bool)
    assert isinstance(st["quota_error_raw"], str)
    # 不把无生产消费方的 transient_failed_syms/ok_total 写成write-only字段。
    assert "transient_failed_syms" not in st and "ok_total" not in st
    assert all(isinstance(s, str) and s.startswith("US.")
               for s in st["quota_blocked_syms"])


def test_old_fake_result_without_quota_keys_compat(gate):
    """⑤既有 gate 测试的 fake do_refresh 无 quota 键 → 默认空, 干净夜语义不变。"""
    gate["box"]["result"] = {"ok": 0, "skip": 404, "fail": 0, "failed_syms": []}
    for _ in range(31):
        rdb.run_check(None)
    assert len(gate["calls"]) == 1
    st = json.loads(gate["state_path"].read_text())
    assert st["done"] is True and st["degraded"] is False
    assert st["quota_blocked_syms"] == [] and st["quota_blocked_count"] == 0


# ── ⑥ pangan 摘要兼容 + CLI 失败票标记 ─────────────────────────────────

def test_pangan_picker_ignores_quota_warning_line():
    import scripts.pangan_daily_rebuild as pdb
    stderr = (
        "2026-12-09 05:05:11,002 [ftseek.refresh_daily_bars] INFO: [日K刷新] 扫描 404 个日K缓存文件\n"
        "2026-12-09 05:06:00,000 [ftseek.refresh_daily_bars] WARNING: [日K刷新] 历史K线额度耗尽: "
        "374 票被拦截 (当夜不再重试, 次日重新尝试); 原文: 历史K线额度不足…已用正股额度300/300…\n"
        "2026-12-09 05:06:00,100 [ftseek.refresh_daily_bars] INFO: [日K刷新] 完成: 刷新 30 | 已最新跳过 0 | 失败 374\n"
        "2026-12-09 05:06:00,200 [ftseek.refresh_daily_bars] WARNING: [日K刷新] 失败票: US.AAOI, US.ABBV\n"
    )
    got = pdb._pick_refresh_summary(stderr, "on_disconnect: Disconnected")
    assert "完成: 刷新 30 | 已最新跳过 0 | 失败 374" in got
    assert "失败票: US.AAOI" in got
    assert "历史K线额度耗尽" not in got, "quota WARNING 不得顶掉既有两标记摘要"


def test_cli_failure_marker_preserved(gate, monkeypatch, caplog):
    gate["box"]["result"] = _quota_result()
    monkeypatch.setattr(sys, "argv", ["refresh_daily_bars.py"])
    with caplog.at_level(logging.WARNING, logger="ftseek.refresh_daily_bars"):
        assert rdb.main() == 0
    assert any("失败票:" in r.getMessage() for r in caplog.records), \
        "CLI 失败票标记是 pangan 摘要拾取器的认据, 不得移除"
    assert not gate["state_path"].exists(), "CLI 手工跑不得写执行门状态"


# ── 日K按内容判变 + 加锁重读原子合并 (全程临时目录、零真实 API) ───────────

@pytest.mark.parametrize("corrected_day", ["2026-12-07", "2026-12-06"])
def test_existing_day_ohlc_correction_is_saved(scan_env, corrected_day):
    """末日不变且无新增日期时，同日/较旧日 OHLC 订正仍算成功刷新。"""
    env = scan_env
    fp = env["daily"] / "US_MMM.json"
    old = [["2020-01-02", 10, 12, 9, 11],
           ["2026-12-06", 1.0, 2.0, 0.5, 1.0],
           ["2026-12-07", 1.0, 2.0, 0.5, 1.0]]
    fp.write_text(json.dumps(old))
    env["scripts"]["US.MMM"] = (0, _ok_df(corrected_day), None)
    res = rdb.do_refresh()
    assert res["ok"] == 1 and res["skip"] == 0 and res["fail"] == 0
    rows = json.loads(fp.read_text())
    assert len(rows) == len(old) and rows[-1][0] == old[-1][0]
    assert rows[0] == old[0], "旧历史不得截短或覆盖"
    assert next(r for r in rows if r[0] == corrected_day)[4] == 1.5
    assert env["reqs"][0]["autype"] == "QFQ", "不得切换数据源或复权口径"


def test_unchanged_rows_are_idempotent_without_temp_write(scan_env, monkeypatch):
    env = scan_env
    env["mk"]("US.MMM")
    env["scripts"]["US.MMM"] = (0, _ok_df("2026-12-07"), None)
    assert rdb.do_refresh()["ok"] == 1
    fp = env["daily"] / "US_MMM.json"
    before = fp.read_bytes(), fp.stat().st_mtime_ns, fp.stat().st_ino

    def unexpected_temp(*args, **kwargs):
        pytest.fail("内容未变不得创建临时文件")

    monkeypatch.setattr(rdb.tempfile, "NamedTemporaryFile", unexpected_temp)
    res = rdb.do_refresh()
    assert res["ok"] == 0 and res["skip"] == 1 and res["fail"] == 0
    assert (fp.read_bytes(), fp.stat().st_mtime_ns, fp.stat().st_ino) == before


def test_merge_rereads_after_request_and_preserves_concurrent_append(scan_env):
    env = scan_env
    fp = env["daily"] / "US_MMM.json"
    old = [["2020-01-02", 10, 12, 9, 11], ["2026-12-07", 1, 2, 0.5, 1]]
    appended = ["2026-12-09", 3, 4, 2, 3.5]
    fp.write_text(json.dumps(old))
    env["scripts"]["US.MMM"] = (0, _ok_df("2026-12-08"), None)
    fake_ctx = sys.modules["futu"].OpenQuoteContext

    class _AppendingCtx(fake_ctx):
        def request_history_kline(self, sym, **kw):
            # 请求过程中另一 writer 完成追加；初始 rows 已经陈旧。
            fp.write_text(json.dumps(old + [appended]))
            return super().request_history_kline(sym, **kw)

    sys.modules["futu"].OpenQuoteContext = _AppendingCtx
    assert rdb.do_refresh()["ok"] == 1
    rows = json.loads(fp.read_text())
    assert [r[0] for r in rows] == ["2020-01-02", "2026-12-07", "2026-12-08", "2026-12-09"]
    assert rows[:2] == old and rows[-1] == appended


def test_merge_sorts_deduplicates_and_preserves_full_history(scan_env):
    fp = scan_env["daily"] / "US_MMM.json"
    history = ["2020-01-02", 10, 12, 9, 11]
    fp.write_text(json.dumps([["2026-12-07", 1, 2, 0.5, 1], history,
                              ["2026-12-07", 2, 3, 1, 2.5]]))
    corrected = ["2026-12-08", 4, 5, 3, 4.5]
    incoming = [corrected, ["2026-12-06", 1, 2, 0.5, 1],
                ["2026-12-08", 5, 6, 4, 5.5]]
    assert rdb._merge_daily_rows(fp, incoming) is True
    rows = json.loads(fp.read_text())
    assert [r[0] for r in rows] == ["2020-01-02", "2026-12-06", "2026-12-07", "2026-12-08"]
    assert rows[0] == history and rows[2][4] == 2.5 and rows[-1][4] == 5.5
    assert rdb._merge_daily_rows(fp, incoming) is False


def test_dry_run_creates_no_lock_temp_or_cache(scan_env, monkeypatch):
    env = scan_env
    env["mk"]("US.OLD")
    before = {fp.name: fp.read_bytes() for fp in env["daily"].iterdir()}

    def unexpected_write(*args, **kwargs):
        pytest.fail("dry-run 不得加锁或写临时文件")

    monkeypatch.setattr(rdb.fcntl, "flock", unexpected_write)
    monkeypatch.setattr(rdb.tempfile, "NamedTemporaryFile", unexpected_write)
    res = rdb.do_refresh(dry_run=True, only_syms={"US.OLD", "US.NEW"})
    assert res["ok"] == res["skip"] == res["fail"] == 0
    assert env["calls"] == [] and env["sleeps"] == []
    assert {fp.name: fp.read_bytes() for fp in env["daily"].iterdir()} == before
    assert not rdb.STATE.exists()
    # helper 自身也必须在任何文件操作前短路，包括不存在的父目录。
    missing = env["daily"] / "absent" / "US_NEW.json"
    assert rdb._merge_daily_rows(missing, [["2026-12-08", 1, 2, 0.5, 1]], dry_run=True) is False
    assert not missing.parent.exists()


@pytest.mark.parametrize("failure_phase", ["dump", "fsync", "replace"])
def test_atomic_merge_failure_cleans_only_own_temp(scan_env, monkeypatch, failure_phase):
    env = scan_env
    env["mk"]("US.MMM")
    fp = env["daily"] / "US_MMM.json"
    before = fp.read_bytes()
    foreign_tmp = env["daily"] / ".US_MMM.json.foreign.tmp"
    foreign_tmp.write_text("another writer's temp")
    temps = []
    real_temp = rdb.tempfile.NamedTemporaryFile

    def track_temp(*args, **kwargs):
        stream = real_temp(*args, **kwargs)
        temps.append(rdb.Path(stream.name))
        return stream

    def fail_write(*args, **kwargs):
        raise OSError("injected atomic merge failure")

    with monkeypatch.context() as patch:
        patch.setattr(rdb.tempfile, "NamedTemporaryFile", track_temp)
        target, attr = ((rdb.json, "dump") if failure_phase == "dump" else
                        (rdb.os, failure_phase))
        patch.setattr(target, attr, fail_write)
        with pytest.raises(OSError, match="injected atomic merge failure"):
            rdb._merge_daily_rows(fp, [["2026-12-08", 1, 2, 0.5, 1.5]])
    assert fp.read_bytes() == before, "失败时旧文件必须保持完整"
    assert len(temps) == 1 and temps[0].parent == fp.parent
    assert not temps[0].exists() and foreign_tmp.read_text() == "another writer's temp"
    assert rdb._merge_daily_rows(fp, [["2026-12-08", 1, 2, 0.5, 1.5]]) is True


def test_limit_still_applies_after_bootstrap_priority(scan_env, monkeypatch):
    env = scan_env
    env["mk"]("US.OLD")
    pool = _write_pool(env, [{"code": "US.NEW", "source": "POSITION", "expires_at": None}])
    monkeypatch.setattr(rdb, "BAR_ACTIVE_POOL", pool)
    env["scripts"]["US.NEW"] = (0, _ok_df(), None)
    assert rdb.do_refresh(limit=1)["ok"] == 1
    assert env["calls"] == ["US.NEW"]
    assert json.loads((env["daily"] / "US_OLD.json").read_text())[-1][0] == "2026-12-07"


def test_independent_process_merges_keep_both_appends(scan_env):
    """两个独立进程等待同一旁锁，释放后各自重读合并，不能互相丢更新。"""
    import select
    import subprocess

    env = scan_env
    env["mk"]("US.MMM")
    fp = env["daily"] / "US_MMM.json"
    worker = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from scripts.refresh_daily_bars import _merge_daily_rows\n"
        "print('ready', flush=True)\n"
        "assert _merge_daily_rows(Path(sys.argv[1]), json.loads(sys.argv[2]))\n"
    )
    processes = []
    try:
        with fp.with_name(fp.name + ".lock").open("a") as lock:
            rdb.fcntl.flock(lock.fileno(), rdb.fcntl.LOCK_EX)
            for day in ("2026-12-08", "2026-12-09"):
                processes.append(subprocess.Popen(
                    [sys.executable, "-c", worker, str(fp), json.dumps([[day, 1, 2, 0.5, 1.5]])],
                    cwd=str(rdb.REPO), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            for process in processes:
                assert select.select([process.stdout], [], [], 15)[0], "子进程启动超时"
                assert process.stdout.readline().strip() == "ready"
                assert process.poll() is None
            history = ["2020-01-02", 10, 12, 9, 11]
            fp.write_text(json.dumps([history] + json.loads(fp.read_text())))
            rdb.fcntl.flock(lock.fileno(), rdb.fcntl.LOCK_UN)
        for process in processes:
            _, stderr = process.communicate(timeout=15)
            assert process.returncode == 0, stderr
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=15)
    rows = json.loads(fp.read_text())
    assert [r[0] for r in rows] == ["2020-01-02", "2026-12-07", "2026-12-08", "2026-12-09"]
    assert rows[0] == history
    assert not list(env["daily"].glob("*.tmp")), "独立临时文件必须清理"
