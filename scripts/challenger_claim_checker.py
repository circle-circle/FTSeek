#!/usr/bin/env python3
"""挑战者可核断言的只读核销器 (RFC-233 阶段0, record-only)。

做什么
  读 `data/opportunity_scan_<date>.json` 里 challenger 的 `claim_checks`
  ([{claim_index, metric, operator, value, deadline}])，在 deadline 当日收盘后用
  日线判定成立与否 (hit / miss / unevaluable)，追加一行到
  `data/shadow/challenger_claim_checks.jsonl`。

**不做什么 (硬边界)**
  - 不写 playbook、不改 skip_reason、不下单、不进 gate、不进 IC；
  - 不改任何配置；不新增 LLM 调用；
  - 判不出就记 unevaluable (不猜、不写成 miss)。

语义 (与 tripwire_checker 同词表，但**不能直接调用** evaluate_invalidation_triggers):
  tripwire 的 deadline 语义是"过期跳过"(stale)、收盘价有 ET≥15:50 门、价格阈值还要相对
  entry_price 守卫 —— 三条都是"失效条件"专用，对"判定日"语义会把本该判的样本判成 stale。
  故本文件的取值与比较公式逐字同源，判定时点独立实现:
    收盘价   = 判定日日线 close
    5日涨跌  = (判定日 close − 5 个交易日前 close) / 该 close × 100
    量比     = 判定日 volume / 判定日前 20 个完整交易日平均 volume
    盘前涨跌幅 = da_checkpoint 快照 collected.snapshot.pre_change_rate (缺 → unevaluable)

用法
  venv/bin/python scripts/challenger_claim_checker.py                # 全期重扫 (pending 会重试)
  venv/bin/python scripts/challenger_claim_checker.py --date 2026-12-24
  venv/bin/python scripts/challenger_claim_checker.py --backfill 30  # 回填最近 30 期
  venv/bin/python scripts/challenger_claim_checker.py --summary      # 只看三率
  venv/bin/python scripts/challenger_claim_checker.py --dry          # 只打印不写账
  venv/bin/python scripts/challenger_claim_checker.py --offline-bars DIR  # 离线日线(测试)

挂载: crontab (ET 16:10 后, 判定当日收盘已定价) —— 阶段0 批准后另装。
回滚: 删 crontab 行 + 删本文件 + 删 data/shadow/challenger_claim_checks.jsonl。
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCAN_GLOB = str(ROOT / "data" / "opportunity_scan_*.json")
OUT = ROOT / "data" / "shadow" / "challenger_claim_checks.jsonl"
CKPT = ROOT / "data" / "da_checkpoint"

METRICS = ("收盘价", "量比", "5日涨跌", "盘前涨跌幅")
OPS = ("<", ">")


def _finite_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# ─── 纯函数 (可单测) ────────────────────────────────────────────────

def parse_day(s: Any) -> Optional[date]:
    """宽容解析 'YYYY-MM-DD' / 'YYYY-M-D' / 'YYYY-MM-DDTHH:MM'。不可解析 → None。"""
    if not s:
        return None
    txt = str(s).strip()[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        parsed = None
        try:
            parsed = datetime.strptime(txt, fmt)
        except ValueError:
            parsed = None
        if parsed is not None:
            return parsed.date()
    return None


def normalize_check(raw: Any, n_claims: int) -> Optional[Dict[str, Any]]:
    """校验一条 claim_check; 非法返回 None (宁漏不误判, 与 tripwire 同语义)。"""
    if not isinstance(raw, dict):
        return None
    metric = str(raw.get("metric") or "").strip()
    op = str(raw.get("operator") or "").strip()
    if metric not in METRICS or op not in OPS:
        return None
    value = _finite_float(raw.get("value"))
    idx_number = _finite_float(raw.get("claim_index"))
    if value is None or idx_number is None or not idx_number.is_integer():
        return None
    idx = int(idx_number)
    deadline = str(raw.get("deadline") or "").strip()
    if idx < 0 or idx >= n_claims or (deadline and parse_day(deadline) is None):
        return None
    return {"claim_index": idx, "metric": metric, "operator": op,
            "value": value, "deadline": deadline}


def _sorted_days(bars: List[Dict[str, Any]]) -> List[Tuple[date, Dict[str, Any]]]:
    out: List[Tuple[date, Dict[str, Any]]] = []
    for b in bars or []:
        d = parse_day(b.get("time"))
        if d:
            out.append((d, b))
    out.sort(key=lambda x: x[0])
    return out


def resolve_eval_day(deadline: str, card_day: Optional[date],
                     days: List[date]) -> Optional[date]:
    """判定日 = deadline 当日 (若为交易日且已有bar) 否则其后第一个交易日;
    deadline 为空 → 卡片次日 (card_day 之后第一个交易日)。"""
    want = parse_day(deadline)
    if want is None:
        if card_day is None:
            return None
        nxt = [d for d in days if d > card_day]
        return nxt[0] if nxt else None
    if not days:
        return want
    if want < days[0]:
        # 历史窗口已覆盖不到判定日；不得把数月后的首根可用 bar 冒充顺延交易日。
        return want
    at_or_after = [d for d in days if d >= want]
    # 没有 >= want 的 bar → 原样返回 want, 交由 evaluate_check 判 pending (行情还没到)
    return at_or_after[0] if at_or_after else want


def evaluate_check(check: Dict[str, Any], bars: List[Dict[str, Any]],
                   card_day: Optional[date], today: date,
                   pre_change_rate: Optional[float] = None) -> Dict[str, Any]:
    """返回 {state, observed, eval_date, note}。state ∈ hit/miss/unevaluable/pending。"""
    seq = _sorted_days(bars)
    days = [d for d, _ in seq]
    by_day = {d: b for d, b in seq}
    eval_day = resolve_eval_day(check["deadline"], card_day, days)
    if eval_day is None:
        return {"state": "unevaluable", "observed": None, "eval_date": None, "note": "no_bars"}
    if eval_day > today:
        return {"state": "pending", "observed": None, "eval_date": eval_day.isoformat(), "note": ""}
    bar = by_day.get(eval_day)
    if bar is None:
        latest = days[-1] if days else None
        if latest is None or eval_day > latest:
            # 判定日当天允许等日线落地；次日仍无数据则按 RFC 记 unevaluable，
            # 不得永久 pending 使 M2 分母失真或让无效样本无限重试。
            if today > eval_day:
                return {"state": "unevaluable", "observed": None,
                        "eval_date": eval_day.isoformat(), "note": "no_bar_after_eval_day"}
            return {"state": "pending", "observed": None,
                    "eval_date": eval_day.isoformat(), "note": "bar_not_yet_available"}
        return {"state": "unevaluable", "observed": None, "eval_date": eval_day.isoformat(), "note": "no_bar_on_eval_day"}

    m = check["metric"]
    obs: Optional[float] = None
    note = ""
    if m == "收盘价":
        obs = _finite_float(bar.get("close"))
        if obs is None:
            note = "no_close"
    elif m == "5日涨跌":
        i = days.index(eval_day)
        if i >= 5:
            base = _finite_float(by_day[days[i - 5]].get("close"))
            cur = _finite_float(bar.get("close"))
            if base is not None and cur is not None and base > 0:
                obs = (cur - base) / base * 100.0
            else:
                note = "no_close"
        else:
            note = "insufficient_history_5d"
    elif m == "量比":
        i = days.index(eval_day)
        if i >= 20:
            vols = []
            for d in days[i - 20:i]:
                volume = _finite_float(by_day[d].get("volume"))
                if volume is None:
                    vols = []
                    break
                vols.append(volume)
            cur_v = _finite_float(bar.get("volume"))
            if len(vols) == 20 and cur_v is not None and statistics.mean(vols) > 0:
                obs = cur_v / statistics.mean(vols)
            else:
                note = "no_volume_20d"
        else:
            note = "insufficient_history_20d"
    elif m == "盘前涨跌幅":
        obs = _finite_float(pre_change_rate)
        if obs is None:
            note = "no_premarket_snapshot"

    if obs is None:
        return {"state": "unevaluable", "observed": None,
                "eval_date": eval_day.isoformat(), "note": note or "unevaluable"}
    hit = obs < check["value"] if check["operator"] == "<" else obs > check["value"]
    return {"state": "hit" if hit else "miss", "observed": round(obs, 4),
            "eval_date": eval_day.isoformat(), "note": ""}


# ─── IO ───────────────────────────────────────────────────────────

def select_targets(all_dates: List[str], day: Optional[str] = None,
                   backfill: int = 0, window: int = 0) -> List[str]:
    """选要处理的扫描日；默认全扫，避免远期 deadline 跌出固定窗口后永久 pending。

    已写账的由幂等键跳过，因此全扫只重复读取扫描 JSON，不重复请求已结算断言的行情。
    显式 ``window>0`` 仅用于人工限定最近 N 期；生产无参调用不得依赖该截断。
    """
    if not all_dates:
        return []
    if day:
        return [day]
    if backfill and backfill > 0:
        return all_dates[-backfill:]
    return all_dates[-window:] if window and window > 0 else all_dates


def scan_dates() -> List[str]:
    return sorted({os.path.basename(p)[len("opportunity_scan_"):-len(".json")]
                   for p in glob.glob(SCAN_GLOB)})


def load_scan(day: str) -> Optional[Dict[str, Any]]:
    p = ROOT / "data" / f"opportunity_scan_{day}.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _offline_bars(offline_dir: Optional[str], symbol: str) -> List[Dict[str, Any]]:
    """离线日线 (测试/回放用): DIR/<SYM>.json = [{time, close, volume}, ...]。"""
    if not offline_dir:
        return []
    cand = Path(offline_dir) / f"{symbol.replace('US.', '')}.json"
    if not cand.exists():
        return []
    with open(cand, encoding="utf-8") as f:
        return json.load(f) or []


_ROUTER = None


def _router_bars(symbol: str, count: int = 80) -> List[Dict[str, Any]]:
    global _ROUTER
    if _ROUTER is None:
        from app.data.market_data_router import MarketDataRouter
        _ROUTER = MarketDataRouter(
            twelvedata_api_key=os.getenv("TWELVEDATA_API_KEY"),
            finnhub_api_key=os.getenv("FINNHUB_API_KEY"),
            alphavantage_api_key=os.getenv("ALPHAVANTAGE_API_KEY"),
        )
    try:
        return _ROUTER.get_daily_bars(symbol, count=count) or []
    except Exception as e:  # pragma: no cover - 网络/缺 key 时不崩
        print(f"[warn] daily bars {symbol}: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def _pre_change_rate(symbol: str, day: str) -> Optional[float]:
    p = CKPT / day / f"{symbol}.raw.json"
    if not p.exists():
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        snap = ((d.get("collected") or {}).get("snapshot") or {})
        v = snap.get("pre_change_rate")
        return float(v) if v is not None else None
    except Exception:
        return None


def _read_ledger() -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if not OUT.exists():
        return records
    with open(OUT, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            try:
                record = json.loads(line)
            except (TypeError, ValueError) as exc:
                print(f"[warn] bad ledger line {lineno}: {type(exc).__name__}", file=sys.stderr)
                record = None
            if isinstance(record, dict):
                records.append(record)
    return records


def _seen_keys() -> set:
    return {(r.get("card_date"), r.get("symbol"), r.get("claim_index"),
             r.get("metric"), r.get("operator"), r.get("value"), r.get("deadline"))
            for r in _read_ledger()}


def process_day(day: str, *, today: date, offline_dir: Optional[str],
                dry: bool, seen: Optional[set] = None) -> Tuple[int, int, Dict[str, int]]:
    """返回 (new_rows, pending, counts)。"""
    scan = load_scan(day)
    if not scan:
        return 0, 0, {}
    card_day = parse_day(scan.get("trade_date") or day)
    rows: List[Dict[str, Any]] = []
    pending = 0
    counts: Dict[str, int] = {"cards": 0, "claims": 0, "checks": 0,
                              "hit": 0, "miss": 0, "unevaluable": 0, "pending": 0}
    for c in scan.get("candidates") or []:
        dbt = c.get("debate") or {}
        if not dbt:
            continue
        counts["cards"] += 1
        claims = dbt.get("challenged_claims") or []
        counts["claims"] += len(claims)
        raw_checks = dbt.get("claim_checks") or []
        if not isinstance(raw_checks, list):
            continue
        symbol = c.get("symbol") or ""
        for raw in raw_checks:
            chk = normalize_check(raw, len(claims))
            if not chk:
                continue
            counts["checks"] += 1
            key = (day, symbol, chk["claim_index"], chk["metric"], chk["operator"],
                   chk["value"], chk["deadline"])
            if seen is not None and key in seen:
                continue
            bars = _offline_bars(offline_dir, symbol) if offline_dir else _router_bars(symbol)
            pre_change_rate = None
            if chk["metric"] == "盘前涨跌幅":
                eval_day = resolve_eval_day(
                    chk["deadline"], card_day, [d for d, _ in _sorted_days(bars)])
                pre_change_rate = (_pre_change_rate(symbol, eval_day.isoformat())
                                   if eval_day is not None else None)
            ev = evaluate_check(chk, bars, card_day, today,
                                pre_change_rate=pre_change_rate)
            if ev["state"] == "pending":
                pending += 1
                counts["pending"] += 1
                continue
            counts[ev["state"]] = counts.get(ev["state"], 0) + 1
            rows.append({
                "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                "card_date": day, "symbol": symbol,
                "verdict": dbt.get("challenger_verdict"),
                "tier": dbt.get("challenger_tier"),
                "claim_index": chk["claim_index"], "metric": chk["metric"],
                "operator": chk["operator"], "value": chk["value"],
                "deadline": chk["deadline"], "eval_date": ev["eval_date"],
                "observed": ev["observed"], "state": ev["state"], "note": ev["note"],
            })
            if seen is not None:
                seen.add(key)
    if rows and not dry:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with open(OUT, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows), pending, counts


def summarize(days: int = 30) -> None:
    """打印最近 N 期扫描的三率 (M1 可契约率 / M2 可判率 / M3 命中率)。"""
    ds = scan_dates()[-days:]
    tot_cards = tot_claims = tot_checks = valid_checks = 0
    for d in ds:
        scan = load_scan(d) or {}
        for c in scan.get("candidates") or []:
            dbt = c.get("debate") or {}
            if not dbt:
                continue
            tot_cards += 1
            claims = dbt.get("challenged_claims") or []
            tot_claims += len(claims)
            raw = dbt.get("claim_checks") or []
            if isinstance(raw, list):
                tot_checks += len(raw)
                valid_checks += sum(1 for r in raw if normalize_check(r, len(claims)))
    states = {"hit": 0, "miss": 0, "unevaluable": 0, "pending": 0}
    for r in _read_ledger():
        if r.get("card_date") in ds and r.get("state") in states:
            states[r["state"]] += 1
    print(f"窗口 {ds[0] if ds else '-'} → {ds[-1] if ds else '-'} ({len(ds)} 期)")
    print(f"cards={tot_cards} claims={tot_claims} checks_raw={tot_checks} checks_valid={valid_checks}")
    print(f"M1 可契约率 = checks_valid/claims = "
          f"{(valid_checks / tot_claims if tot_claims else 0):.1%}")
    decided = states["hit"] + states["miss"]
    print(f"ledger: hit={states['hit']} miss={states['miss']} unevaluable={states['unevaluable']} "
          f"pending={states['pending']}")
    print(f"M2 可判率 = decided/(decided+unevaluable) = "
          f"{(decided / (decided + states['unevaluable']) if (decided + states['unevaluable']) else 0):.1%}")
    print(f"M3 命中率 = hit/decided = {(states['hit'] / decided if decided else 0):.1%}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="只处理指定扫描日 YYYY-MM-DD")
    ap.add_argument("--backfill", type=int, default=0, help="回填最近 N 期")
    ap.add_argument("--window", type=int, default=0,
                    help="人工限定时只重扫最近 N 期；默认 0=全期，防远期 deadline 漏核销")
    ap.add_argument("--summary", action="store_true", help="只打印三率")
    ap.add_argument("--dry", action="store_true", help="只报不写账")
    ap.add_argument("--offline-bars", help="离线日线目录 (测试/回放)")
    args = ap.parse_args()

    if args.summary:
        summarize()
        return 0

    ds = scan_dates()
    if not ds:
        print("no opportunity_scan_*.json", file=sys.stderr)
        return 1
    targets = select_targets(ds, day=args.date, backfill=args.backfill, window=args.window)

    # 判定日按 ET (本机是 CST; 用宿主日期会在 ET 收盘后跨日, 使 pending/unevaluable 判错)
    from app.utils.timezone import to_et
    today = to_et(datetime.now()).date()
    seen = _seen_keys()
    total_rows = 0
    for day in targets:
        n, pend, counts = process_day(day, today=today, offline_dir=args.offline_bars,
                                      dry=args.dry, seen=seen)
        total_rows += n
        print(f"[{day}] cards={counts.get('cards', 0)} claims={counts.get('claims', 0)} "
              f"checks={counts.get('checks', 0)} hit={counts.get('hit', 0)} "
              f"miss={counts.get('miss', 0)} unevaluable={counts.get('unevaluable', 0)} "
              f"pending={pend} | 新写 {n} 行{' (dry)' if args.dry else ''}")
    print(f"合计新写 {total_rows} 行 → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
