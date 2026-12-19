#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
capital_flow 日级聚合 (2026-08-22)
==================================
把 futu_capital_flow.jsonl 分钟级数据聚合成日级净流入信号, 攒样到 30 交易日后
触发回放验证 (四关门+安慰剂).

聚合逻辑:
  - 按 symbol+date 分组
  - 日级净流入 = 当日所有分钟级 in_flow 求和
  - 大单方面 = super_in_flow + big_in_flow (超大单+大单)
  - 输出到 data/capital_flow_daily.jsonl

攒样到 30 交易日后, 自动触发回放验证 (调用 scripts/capital_flow_replay.py).
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from collections import defaultdict
from datetime import datetime

BASE = Path("/opt/ftseek/FTSeek-US")
FLOW_IN = BASE / "data" / "futu_capital_flow.jsonl"
FLOW_OUT = BASE / "data" / "capital_flow_daily.jsonl"
FLOW_LATEST = BASE / "data" / "capital_flow_daily_latest.json"
REPLAY_STATE = BASE / "data" / "capital_flow_replay_state.json"
REPLAY_VERDICT = BASE / "data" / "capital_flow_replay_verdict.json"

# 攒样目标: 30 个交易日
TARGET_DAYS = 30


def aggregate_daily():
    """分钟级 → 日级聚合"""
    if not FLOW_IN.exists():
        print(f"[capital_flow] 输入文件不存在: {FLOW_IN}")
        return 0

    # 按 symbol+date 分组
    daily = defaultdict(lambda: defaultdict(lambda: {
        "in_flow": 0.0, "super_in_flow": 0.0, "big_in_flow": 0.0,
        "mid_in_flow": 0.0, "sml_in_flow": 0.0, "bars": 0
    }))

    source_hasher = hashlib.sha256()
    with FLOW_IN.open("rb") as source:
        for line in source:
            source_hasher.update(line)
            try:
                d = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            sym = d.get("symbol", "")
            item_time = d.get("item_time", "")
            if not sym or not item_time:
                continue
            date = item_time[:10]
            daily[sym][date]["in_flow"] += float(d.get("in_flow") or 0)
            daily[sym][date]["super_in_flow"] += float(d.get("super_in_flow") or 0)
            daily[sym][date]["big_in_flow"] += float(d.get("big_in_flow") or 0)
            daily[sym][date]["mid_in_flow"] += float(d.get("mid_in_flow") or 0)
            daily[sym][date]["sml_in_flow"] += float(d.get("sml_in_flow") or 0)
            daily[sym][date]["bars"] += 1

    source_sha256 = source_hasher.hexdigest()

    # 写出日级聚合
    records = []
    for sym, dates in daily.items():
        for date, agg in dates.items():
            records.append({
                "symbol": sym,
                "date": date,
                "in_flow": round(agg["in_flow"], 2),
                "super_in_flow": round(agg["super_in_flow"], 2),
                "big_in_flow": round(agg["big_in_flow"], 2),
                "mid_in_flow": round(agg["mid_in_flow"], 2),
                "sml_in_flow": round(agg["sml_in_flow"], 2),
                "large_in_flow": round(agg["super_in_flow"] + agg["big_in_flow"], 2),  # 大单合计
                "bars": agg["bars"],
                "aggregated_at": datetime.now().isoformat(),
            })

    # 追加写入 (去重: 同 symbol+date 覆盖)
    existing = {}
    if FLOW_OUT.exists():
        for line in open(FLOW_OUT):
            try:
                r = json.loads(line)
                existing[(r["symbol"], r["date"])] = r
            except json.JSONDecodeError:
                continue

    for r in records:
        existing[(r["symbol"], r["date"])] = r

    # 按日期排序写出
    sorted_records = sorted(existing.values(), key=lambda x: (x["date"], x["symbol"]))
    with open(FLOW_OUT, "w") as f:
        for r in sorted_records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 统计
    all_dates = sorted(set(r["date"] for r in sorted_records))
    n_days = len(all_dates)
    print(f"[capital_flow] 聚合完成: {len(sorted_records)} 条日级记录, 覆盖 {n_days} 个交易日")
    print(f"  日期范围: {all_dates[0]} ~ {all_dates[-1]}")
    print(f"  攒样进度: {n_days}/{TARGET_DAYS} 天")

    # 写 latest 摘要
    latest = {
        "generated_at": datetime.now().isoformat(),
        "n_records": len(sorted_records),
        "n_days": n_days,
        "target_days": TARGET_DAYS,
        "date_range": [all_dates[0], all_dates[-1]] if all_dates else [],
        "ready_for_replay": n_days >= TARGET_DAYS,
        "symbols": sorted(set(r["symbol"] for r in sorted_records)),
    }
    FLOW_LATEST.write_text(json.dumps(latest, ensure_ascii=False, indent=2))

    # 攒样到点 → 触发回放验证
    if n_days >= TARGET_DAYS:
        print(f"[capital_flow] ✅ 攒样完成 ({n_days}天 ≥ {TARGET_DAYS}天), 触发回放验证")
        replay_rc = trigger_replay(source_sha256=source_sha256)
        if replay_rc:
            # 回放验证失败 = 本作业失败 (四关门证据不刷新是决策面事件, 不得静默)
            sys.exit(1)
    else:
        print(f"[capital_flow] ⏳ 攒样中 ({n_days}/{TARGET_DAYS}天), 暂不回放")

    return len(sorted_records)


def _replay_input_fingerprint():
    spec = importlib.util.spec_from_file_location(
        "capital_flow_replay_inputs", BASE / "scripts" / "capital_flow_replay.py")
    replay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(replay)
    return replay.input_fingerprint()


def trigger_replay(source_sha256=None):
    """完整回放输入变化才重放；手工无参调用仍每次执行。"""
    inputs_sha256 = None
    if source_sha256:
        try:
            inputs_sha256 = _replay_input_fingerprint()
        except Exception as exc:
            print(f"[capital_flow] 回放输入指纹读取失败: {exc}", file=sys.stderr)
            return 1
    if source_sha256 and REPLAY_VERDICT.exists():
        try:
            state = json.loads(REPLAY_STATE.read_text(encoding="utf-8")) if REPLAY_STATE.exists() else {}
            if (state.get("source_sha256") == source_sha256
                    and state.get("replay_inputs_sha256") == inputs_sha256
                    and state.get("returncode") == 0):
                print(f"[capital_flow] 完整回放输入未变化 (sha256={inputs_sha256[:12]}), 跳过重复回放")
                return 0
        except Exception as exc:
            # 状态不可信时重跑，不能把状态文件损坏当成“已验证”。
            print(f"[capital_flow] 回放状态读取失败，按需重跑: {exc}", file=sys.stderr)

    import subprocess
    # 2026-10-15 修复: 子进程原用裸 "python3" — cron 父进程是 venv 但子进程落到系统
    # python3 (无 numpy) ⇒ 自 2026-09-24 起每跑必崩且父进程 rc=0 静默 (静默失败形态)。
    # sys.executable 继承本进程解释器 (venv), 同 10-08 pre_market_check 修复同缺陷类。
    result = subprocess.run(
        [sys.executable, str(BASE / "scripts" / "capital_flow_replay.py")],
        capture_output=True, text=True, cwd=str(BASE)
    )
    print(result.stdout)
    if result.returncode != 0:
        # 子进程失败必须让本作业**失败可见** (stderr + exit 1), 不再 print 后照常 rc=0。
        print(f"[capital_flow] 回放脚本错误 (rc={result.returncode}): {result.stderr}",
              file=sys.stderr)
        return result.returncode or 1
    if source_sha256:
        try:
            if _replay_input_fingerprint() != inputs_sha256:
                print("[capital_flow] 回放期间输入已变化，下轮重跑，不记录已完成状态", file=sys.stderr)
                return 1
            tmp = REPLAY_STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps({
                "source_sha256": source_sha256,
                "replay_inputs_sha256": inputs_sha256, "returncode": 0,
                "recorded_at": datetime.now().isoformat(),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(REPLAY_STATE)
        except Exception as exc:
            # 回放已成功但状态未落盘会致下轮重跑；必须显式可见，不伪报已去重。
            print(f"[capital_flow] 回放成功但状态落盘失败 (下轮将重跑): {exc}", file=sys.stderr)
            return 1
    return 0





if __name__ == "__main__":
    aggregate_daily()
