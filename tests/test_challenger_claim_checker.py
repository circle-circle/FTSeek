"""RFC-233 阶段0: scripts/challenger_claim_checker.py 的纯函数 + 幂等 + 台账测试 (只读, 无网络)。"""
import importlib.util
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    path = ROOT / "scripts" / "challenger_claim_checker.py"
    spec = importlib.util.spec_from_file_location("challenger_claim_checker", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = _load()


def _bars(n=30, start_close=100.0, vol=1000.0, step=1.0):
    """合成 30 个交易日日线 (连续日历日, 足够 20 日均量)。"""
    out = []
    for i in range(n):
        d = date(2026, 11, 1 + i).isoformat()
        out.append({"time": d, "close": start_close + step * i, "volume": vol + i})
    return out


# ── normalize_check ────────────────────────────────────────────────

def test_normalize_accepts_valid_and_rejects_illegal():
    ok = M.normalize_check(
        {"claim_index": 0, "metric": "收盘价", "operator": "<", "value": "13.03",
         "deadline": "2026-12-29"}, 2)
    assert ok == {"claim_index": 0, "metric": "收盘价", "operator": "<",
                  "value": 13.03, "deadline": "2026-12-29"}
    # 非法 metric / operator / value / index 全应丢弃 (宁漏不误判)
    assert M.normalize_check({"claim_index": 0, "metric": "PE", "operator": "<",
                              "value": 20}, 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": ">=",
                              "value": 1}, 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": "<",
                              "value": "abc"}, 2) is None
    assert M.normalize_check({"claim_index": 5, "metric": "收盘价", "operator": "<",
                              "value": 1}, 2) is None
    assert M.normalize_check("garbage", 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": "<",
                              "value": float("nan"), "deadline": ""}, 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": "<",
                              "value": float("inf"), "deadline": ""}, 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": "<",
                              "value": 1, "deadline": "not-a-date"}, 2) is None
    assert M.normalize_check({"claim_index": 0, "metric": "收盘价", "operator": "<",
                              "value": 1, "deadline": ""}, 0) is None
    assert M.normalize_check({"claim_index": 0.5, "metric": "收盘价", "operator": "<",
                              "value": 1, "deadline": ""}, 2) is None


# ── evaluate_check ─────────────────────────────────────────────────

def test_close_price_hit_and_miss():
    bars = _bars()
    # 第 10 天 close = 100 + 10 = 110.0
    day = bars[10]["time"]
    chk = {"metric": "收盘价", "operator": ">", "value": 105.0, "deadline": day}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev["state"] == "hit" and ev["observed"] == 110.0
    chk2 = {"metric": "收盘价", "operator": ">", "value": 200.0, "deadline": day}
    assert M.evaluate_check(chk2, bars, date(2026, 11, 1),
                            date(2026, 12, 31))["state"] == "miss"


def test_nonfinite_bar_is_unevaluable_not_miss():
    bars = [{"time": "2026-12-24", "close": float("nan"), "volume": 1000}]
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": "2026-12-24"}
    ev = M.evaluate_check(chk, bars, date(2026, 12, 24), date(2026, 12, 31))
    assert ev["state"] == "unevaluable" and ev["note"] == "no_close"

def test_pending_when_eval_day_in_future():
    bars = _bars()
    day = bars[-1]["time"]
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": day}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 11, 5))
    assert ev["state"] == "pending"


def test_deadline_empty_uses_next_trading_day():
    bars = _bars()
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": ""}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 5), date(2026, 12, 31))
    assert ev["eval_date"] == bars[5]["time"]  # 11-06 = 第 6 根
    assert ev["state"] == "hit"


def test_5d_change_and_insufficient_history():
    bars = _bars()
    i = 12
    base = bars[i - 5]["close"]
    cur = bars[i]["close"]
    expect = (cur - base) / base * 100.0
    chk = {"metric": "5日涨跌", "operator": ">", "value": round(expect - 0.01, 4),
           "deadline": bars[i]["time"]}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev["state"] == "hit" and abs(ev["observed"] - expect) < 1e-4
    # 前 5 根不足 → unevaluable (不猜)
    early = {"metric": "5日涨跌", "operator": ">", "value": 0,
             "deadline": bars[2]["time"]}
    ev2 = M.evaluate_check(early, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev2["state"] == "unevaluable"


def test_volume_ratio_and_20d_requirement():
    bars = _bars()
    i = 25
    prev = bars[i - 20:i]
    avg = sum(b["volume"] for b in prev) / 20
    expect = bars[i]["volume"] / avg
    chk = {"metric": "量比", "operator": ">", "value": round(expect - 0.01, 4),
           "deadline": bars[i]["time"]}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev["state"] == "hit" and abs(ev["observed"] - expect) < 1e-4
    early = {"metric": "量比", "operator": ">", "value": 0, "deadline": bars[5]["time"]}
    assert M.evaluate_check(early, bars, date(2026, 11, 1),
                            date(2026, 12, 31))["state"] == "unevaluable"


def test_premarket_requires_snapshot():
    bars = _bars()
    day = bars[10]["time"]
    chk = {"metric": "盘前涨跌幅", "operator": "<", "value": -5.0, "deadline": day}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev["state"] == "unevaluable" and ev["note"] == "no_premarket_snapshot"
    ev2 = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31),
                           pre_change_rate=-6.2)
    assert ev2["state"] == "hit"


def test_no_bars_waits_on_eval_day_then_becomes_unevaluable():
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": "2026-12-24"}
    same_day = M.evaluate_check(chk, [], date(2026, 12, 24), date(2026, 12, 24))
    assert same_day["state"] == "pending"
    next_day = M.evaluate_check(chk, [], date(2026, 12, 24), date(2026, 12, 25))
    assert next_day["state"] == "unevaluable" and next_day["note"] == "no_bar_after_eval_day"


def test_missing_bar_day_resolves_to_next_available():
    # deadline 那天没有 bar (假日/缺数据) → 顺延到下一个有 bar 的交易日 (与 tripwire 同"宁漏不误杀")
    bars = _bars()
    target = bars[10]["time"]
    bars = [b for b in bars if b["time"] != target]
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": target}
    ev = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 31))
    assert ev["eval_date"] == _bars()[11]["time"] and ev["state"] == "hit"


def test_deadline_before_available_history_does_not_jump_months():
    bars = _bars()
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": "2026-01-04"}
    ev = M.evaluate_check(chk, bars, date(2026, 1, 3), date(2026, 12, 31))
    assert ev["state"] == "unevaluable"
    assert ev["eval_date"] == "2026-01-04"


def test_eval_day_after_latest_bar_waits_only_through_eval_day():
    bars = _bars()
    chk = {"metric": "收盘价", "operator": ">", "value": 1.0, "deadline": "2026-12-20"}
    same_day = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 20))
    assert same_day["state"] == "pending" and same_day["note"] == "bar_not_yet_available"
    next_day = M.evaluate_check(chk, bars, date(2026, 11, 1), date(2026, 12, 21))
    assert next_day["state"] == "unevaluable" and next_day["note"] == "no_bar_after_eval_day"


def test_select_targets_defaults_to_all_dates_not_a_lossy_window():
    ds = [f"2026-12-{d:02d}" for d in range(1, 31)]
    # 无参全扫：远期 deadline 不得因出卡日跌出固定窗口而永久 pending。
    assert M.select_targets(ds) == ds
    assert M.select_targets(ds, window=0) == ds
    assert M.select_targets(ds, window=5) == ds[-5:]
    assert M.select_targets(ds, day="2026-12-24") == ["2026-12-24"]
    assert M.select_targets(ds, backfill=3) == ds[-3:]
    assert M.select_targets([]) == []


# ── process_day 端到端 + 幂等 ──────────────────────────────────────

def test_process_day_writes_ledger_once(tmp_path, monkeypatch):
    day = "2026-12-24"
    scan = {
        "trade_date": day,
        "candidates": [{
            "symbol": "US.TEST",
            "debate": {
                "challenger_verdict": "PARTIAL_AGREE", "challenger_tier": "primary",
                "challenged_claims": [{"original_thesis": "t", "weakness": "w",
                                       "counter_evidence": "c"}],
                "claim_checks": [{"claim_index": 0, "metric": "收盘价",
                                  "operator": "<", "value": 999.0,
                                  "deadline": day}],
            },
        }],
    }
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / f"opportunity_scan_{day}.json").write_text(
        json.dumps(scan, ensure_ascii=False), encoding="utf-8")
    bars_dir = tmp_path / "bars"
    bars_dir.mkdir()
    bars = [{"time": f"2026-12-{d:02d}", "close": 100.0 + d, "volume": 1000.0}
            for d in range(1, 31)]
    (bars_dir / "TEST.json").write_text(json.dumps(bars), encoding="utf-8")

    out = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(M, "ROOT", tmp_path)
    monkeypatch.setattr(M, "OUT", out)
    monkeypatch.setattr(M, "SKIP_REASON", "X", raising=False) if hasattr(M, "SKIP_REASON") else None

    seen = set()
    n1, pend, counts = M.process_day(day, today=date(2026, 12, 31),
                                     offline_dir=str(bars_dir), dry=False, seen=seen)
    assert n1 == 1 and counts["claims"] == 1 and counts["checks"] == 1
    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["state"] == "hit" and rec["symbol"] == "US.TEST"
    assert rec["card_date"] == day and rec["eval_date"] == day

    # 第二次同一天 + 同 seen 集合 → 不重复写
    n2, _, _ = M.process_day(day, today=date(2026, 12, 31),
                             offline_dir=str(bars_dir), dry=False, seen=seen)
    assert n2 == 0 and len(out.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_process_day_skips_cards_without_checks(tmp_path, monkeypatch):
    day = "2026-12-24"
    scan = {"trade_date": day, "candidates": [{
        "symbol": "US.X", "debate": {"challenged_claims": [{"original_thesis": "t"}],
                                     "challenger_verdict": "AGREE"}}]}
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / f"opportunity_scan_{day}.json").write_text(
        json.dumps(scan), encoding="utf-8")
    monkeypatch.setattr(M, "ROOT", tmp_path)
    monkeypatch.setattr(M, "OUT", tmp_path / "l.jsonl")
    n, pend, counts = M.process_day(day, today=date(2026, 12, 31),
                                    offline_dir=None, dry=True, seen=set())
    assert n == 0 and counts["cards"] == 1 and counts["claims"] == 1 and counts["checks"] == 0


def test_process_day_premarket_uses_eval_day_not_card_day(tmp_path, monkeypatch):
    day = "2026-12-24"
    eval_day = "2026-12-25"
    scan = {"trade_date": day, "candidates": [{
        "symbol": "US.TEST",
        "debate": {
            "challenged_claims": [{"original_thesis": "t"}],
            "claim_checks": [{"claim_index": 0, "metric": "盘前涨跌幅",
                              "operator": ">", "value": 0.0, "deadline": eval_day}],
        },
    }]}
    (tmp_path / "data").mkdir(parents=True)
    (tmp_path / "data" / f"opportunity_scan_{day}.json").write_text(
        json.dumps(scan, ensure_ascii=False), encoding="utf-8")
    bars_dir = tmp_path / "bars"
    bars_dir.mkdir()
    (bars_dir / "TEST.json").write_text(json.dumps([
        {"time": day, "close": 100, "volume": 1000},
        {"time": eval_day, "close": 101, "volume": 1100},
    ]), encoding="utf-8")
    for snapshot_day, rate in ((day, 100.0), (eval_day, -5.0)):
        directory = tmp_path / "ckpt" / snapshot_day
        directory.mkdir(parents=True)
        (directory / "US.TEST.raw.json").write_text(json.dumps({
            "collected": {"snapshot": {"pre_change_rate": rate}},
        }), encoding="utf-8")

    out = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(M, "ROOT", tmp_path)
    monkeypatch.setattr(M, "OUT", out)
    monkeypatch.setattr(M, "CKPT", tmp_path / "ckpt")
    n, _, _ = M.process_day(day, today=date(2026, 12, 31),
                            offline_dir=str(bars_dir), dry=False, seen=set())

    assert n == 1
    record = json.loads(out.read_text(encoding="utf-8").strip())
    assert record["eval_date"] == eval_day
    assert record["observed"] == -5.0
    assert record["state"] == "miss", "出卡日 +100 不得污染判定日 -5 的真实快照"
