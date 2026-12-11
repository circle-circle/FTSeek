#!/usr/bin/env python3
"""夜间 settler 并发窗内存观测器 (2026-12-11, DEB-20261211-arch-batch §5 H-A3-3).

record-only: 06:28–06:46 CST 每 30s 采样宿主可用内存/交易服务 MemoryCurrent/
VmSwap/重型 settler 进程 RSS, 落 data/shadow/night_slot_memory_observer.jsonl。
为 A1-P5 并发闸与内存帽决策提供自然窗证据 (连续 ≥3 日)。零推送零交易写。
cron: 28 6 * * 2-6 (settler 簇 06:30–06:44 同工作日窗); 回滚=删 cron 行。
自终止: 窗口结束或 --duration 上限; 采样失败单行留痕不中断。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "shadow" / "night_slot_memory_observer.jsonl"
HEAVY = ("breakeven_shadow_settle", "exit_staging_shadow_settle",
         "settle_entry_confirm_forward", "cutover_preflight",
         "event_stream_retention", "run_daily_review")


def _main_pid() -> str:
    try:
        return subprocess.run(["systemctl", "show", "ftseek-us", "-p", "MainPID", "--value"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def _proc_status(pid: str) -> dict:
    out = {}
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmSwap:", "VmHWM:")):
                k, v = line.split(":", 1)
                out[k] = v.strip()
    except Exception:
        pass
    return out


def _heavy_procs() -> list:
    found = []
    try:
        for p in Path("/proc").iterdir():
            if not p.name.isdigit():
                continue
            try:
                cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except Exception:
                continue
            for name in HEAVY:
                if name in cmd:
                    st = _proc_status(p.name)
                    found.append({"pid": p.name, "name": name, "rss": st.get("VmRSS", "?")})
                    break
    except Exception:
        pass
    return found


def sample() -> dict:
    rec = {"ts": datetime.now().isoformat()}
    try:
        free = subprocess.run(["free", "-m"], capture_output=True, text=True, timeout=10).stdout
        for line in free.splitlines():
            if line.startswith("Mem:"):
                parts = line.split()
                rec["mem_total_mb"], rec["mem_available_mb"] = int(parts[1]), int(parts[6])
    except Exception as e:
        rec["free_err"] = str(e)
    pid = _main_pid()
    rec["service_pid"] = pid
    if pid:
        rec["service"] = _proc_status(pid)
    try:
        mc = subprocess.run(["systemctl", "show", "ftseek-us", "-p", "MemoryCurrent", "--value"],
                            capture_output=True, text=True, timeout=10).stdout.strip()
        rec["service_memory_current"] = mc
    except Exception:
        pass
    rec["heavy"] = _heavy_procs()
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=int, default=18 * 60, help="采样秒数上限 (默认18min)")
    ap.add_argument("--interval", type=int, default=30)
    args = ap.parse_args()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n = 0
    while time.time() - t0 < args.duration:
        rec = sample()
        try:
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
        except Exception as e:
            print(f"观测器写入失败: {e}", flush=True)
        time.sleep(args.interval)
    print(json.dumps({"samples": n, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())