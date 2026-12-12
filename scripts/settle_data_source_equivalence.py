#!/usr/bin/env python3
"""D1 ATR / D2 quote-path 双源等价日结（record-only）。

预注册门（2026-12-11 用户授权整改；过门也只允许呈裁，不自动切换）：
- ATR：>=5 ET 日、>=30 有效行、有效覆盖>=95%、同 last bar 且同 bar count、
  |diff_bps| p95<=5。旧行缺 last_bar_sdk/status 永远不作有效等价样本。
- D2：>=3 ET 日、>=90 有效行、有效覆盖>=95%、双报价时间可解析且相差<=30s、
  |diff_bps| p95<=5。
缺文件/无候选=NO_DATA；仅旧schema且无合格主线仓位=NO_ELIGIBLE_POSITION；
观察天数或原始总量未到=KEEP_SAMPLING；到期后任一质量/误差门失败=
FAIL_EQUIVALENCE（包括 RTH partial-bar、全坏行/不可解析行，不得剔除差异凑 PASS）；
全过=ELIGIBLE_FOR_USER_REVIEW。零 DB/订单/配置写。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
ATR = ROOT / "data/shadow/exit_monitor_atr_source_shadow.jsonl"
D2 = ROOT / "data/shadow/entry_confirm_quote_path_shadow.jsonl"
OUT = ROOT / "data/shadow/data_source_equivalence_latest.json"
START = "2026-12-10"  # 激活=CST 2026-12-11 08:02，对应 ET 2026-12-10


def _read_jsonl(path: Path):
    rows, bad = [], 0
    if not path.exists():
        return rows, bad
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("not object")
            rows.append(row)
        except Exception as exc:
            bad += 1
            print(f"{path}:{lineno} 坏行: {type(exc).__name__}: {exc}", file=sys.stderr)
    return rows, bad


def _et_day(row):
    value = row.get("ts")
    try:
        if isinstance(value, (int, float)) or str(value).replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(value), ET).date().isoformat()
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()  # 现有 D2 写方为宿主本地 naive 时间
        return parsed.astimezone(ET).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _p95(values):
    if not values:
        return None
    ordered = sorted(abs(float(v)) for v in values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def _quote_ts(value):
    try:
        if isinstance(value, (int, float)) or str(value).replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(value), timezone.utc)
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            # legacy_ts 来自 market_data_router.now_et().replace(tzinfo=None)，是 ET naive，
            # 不是宿主 CST naive；直接 replace 保留钟点，再转 UTC。
            parsed = parsed.replace(tzinfo=ET)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def summarize(rows, bad_lines: int, kind: str, start: str = START):
    is_atr = kind == "atr"
    min_days, min_n, max_gap_s = (5, 30, None) if is_atr else (3, 90, 30.0)
    usable, undated, legacy_excluded = [], 0, 0
    for row in rows:
        if is_atr and ("status" not in row or "last_bar_sdk" not in row):
            # 修复前旧 schema 无对齐证据：留档但完全退出有效窗分母。
            legacy_excluded += 1
            continue
        day = _et_day(row)
        if day is None:
            undated += 1
            continue
        if start <= day:
            usable.append((day, row))

    valid, invalid = [], []
    for day, row in usable:
        diff = row.get("diff_bps")
        ok = diff is not None
        if is_atr:
            ok = bool(ok and row.get("status") == "OK" and row.get("same_last_bar") is True
                      and row.get("same_bar_count") is True)
        else:
            legacy_ts, cheap_ts = _quote_ts(row.get("legacy_ts")), _quote_ts(row.get("cheap_ts"))
            ok = bool(ok and legacy_ts and cheap_ts
                      and abs((cheap_ts - legacy_ts).total_seconds()) <= max_gap_s)
        (valid if ok else invalid).append((day, row))

    total = len(usable) + bad_lines + undated
    observed_days = sorted({day for day, _ in usable})
    days = sorted({day for day, _ in valid})
    coverage = len(valid) / total if total else 0.0
    p95 = _p95([row["diff_bps"] for _, row in valid])
    gates = {
        "days": len(days) >= min_days,
        "valid_n": len(valid) >= min_n,
        "coverage": bool(total) and coverage >= 0.95,
        "p95_abs_diff_bps": p95 is not None and p95 <= 5.0,
    }
    if not total and legacy_excluded:
        verdict = "NO_ELIGIBLE_POSITION"
    elif not total:
        verdict = "NO_DATA"
    elif not usable and (undated or bad_lines):
        verdict = "FAIL_EQUIVALENCE"  # 全为不可解析/损坏行 ≠ 无数据
    elif len(observed_days) < min_days or total < min_n:
        verdict = "KEEP_SAMPLING"
    elif all(gates.values()):
        verdict = "ELIGIBLE_FOR_USER_REVIEW"
    else:
        # 观察窗/总量已到而有效样本不足，也是 FAIL；不得被 partial-bar/坏时间戳
        # 造成的永久 valid_n=0 掩盖成 KEEP_SAMPLING。
        verdict = "FAIL_EQUIVALENCE"
    return {
        "kind": kind, "window_start": start, "rows_total": total,
        "bad_lines": bad_lines, "undated_rows": undated,
        "legacy_excluded_n": legacy_excluded,
        "valid_n": len(valid), "invalid_n": len(invalid) + undated + bad_lines,
        "et_days_observed": len(observed_days), "days_observed": observed_days,
        "et_days": len(days), "days": days,
        "symbols": sorted({row.get("symbol") for _, row in valid if row.get("symbol")}),
        "valid_coverage": round(coverage, 4), "p95_abs_diff_bps": p95,
        "gates": gates, "verdict": verdict,
        "thresholds": {"min_days": min_days, "min_valid_n": min_n,
                       "min_coverage": 0.95, "p95_abs_diff_bps_max": 5.0,
                       "quote_max_gap_s": max_gap_s},
        "authority": "RECORD_ONLY; ELIGIBLE 仅供用户另裁，绝不自动切换数据源",
    }


def _atomic_write(path: Path, report: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            print("临时文件已不存在，继续抛出主异常", file=sys.stderr)
        raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=START)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    atr_rows, atr_bad = _read_jsonl(ATR)
    d2_rows, d2_bad = _read_jsonl(D2)
    report = {
        "schema": "data_source_equivalence_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "atr": summarize(atr_rows, atr_bad, "atr", args.start),
        "quote_path": summarize(d2_rows, d2_bad, "d2", args.start),
    }
    _atomic_write(Path(args.out), report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"report -> {args.out}")


if __name__ == "__main__":
    main()
