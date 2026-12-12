#!/usr/bin/env python3
"""夜间 settler 并发窗内存观测器 (2026-12-11, DEB-20261211-arch-batch §5 H-A3-3).

record-only: 06:28–06:46 CST 每 30s 采样宿主可用内存/交易服务 MemoryCurrent/
VmSwap/重型 settler 进程 RSS, 落 data/shadow/night_slot_memory_observer.jsonl。
为 A1-P5 并发闸与内存帽决策提供自然窗证据 (连续 ≥3 日)。零推送零交易写。
cron: 28 6 * * 2-6；回滚=删 cron 行。
自终止: 窗口结束或 --duration 上限。任何关键采集失败均写入 errors；零成功样本/
关键样本失败返回非零，禁止把失明当成「无重型进程」。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "shadow" / "night_slot_memory_observer.jsonl"
REPORT = REPO / "data" / "shadow" / "night_slot_memory_observer_latest.json"
# 与系统 crontab 06:25–06:44 实际 settler 簇对齐；窗外 retention 不再混入。
HEAVY = (
    "breakeven_shadow_settle", "exit_staging_shadow_settle",
    "settle_entry_confirm_forward", "cutover_preflight",
    "settle_extended_hours", "settle_eod_depth_gate_shadow",
    "exit_calibration_refresh", "settle_winner_overnight_shadow",
    "exit_geometry_postfix_watch", "trend_state_recorder",
    "ssr_shadow_daily", "exit_disable_cf_shadow", "short_supply_funnel_report",
)


def _run(cmd: list[str], errors: list[str], label: str) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            raise RuntimeError(f"rc={proc.returncode} stderr={proc.stderr.strip()}")
        return proc.stdout
    except Exception as exc:
        errors.append(f"{label}: {type(exc).__name__}: {exc}")
        return ""


def _main_pid(errors: list[str]) -> str:
    return _run(
        ["systemctl", "show", "ftseek-us", "-p", "MainPID", "--value"],
        errors, "MainPID",
    ).strip()


def _proc_status(pid: str, errors: list[str], label: str) -> dict:
    out = {}
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmSwap:", "VmHWM:")):
                k, v = line.split(":", 1)
                out[k] = v.strip()
    except Exception as exc:
        errors.append(f"{label}:/proc/{pid}/status: {type(exc).__name__}: {exc}")
    return out


def _heavy_procs(errors: list[str]) -> list:
    found = []
    try:
        procs = list(Path("/proc").iterdir())
    except Exception as exc:
        errors.append(f"heavy_scan: {type(exc).__name__}: {exc}")
        return found
    for p in procs:
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except Exception as exc:
            # 进程退出也留类型；不得静默变成 heavy=[]。
            errors.append(f"heavy_cmdline:{p.name}: {type(exc).__name__}: {exc}")
            continue
        for name in HEAVY:
            if name in cmd:
                st = _proc_status(p.name, errors, f"heavy:{name}")
                found.append({"pid": p.name, "name": name, "rss": st.get("VmRSS", "?")})
                break
    return found


def sample() -> dict:
    rec = {"ts": datetime.now().astimezone().isoformat()}
    errors: list[str] = []
    free = _run(["free", "-m"], errors, "free")
    try:
        for line in free.splitlines():
            if line.startswith("Mem:"):
                parts = line.split()
                rec["mem_total_mb"], rec["mem_available_mb"] = int(parts[1]), int(parts[6])
        if "mem_available_mb" not in rec:
            raise ValueError("free 输出缺 Mem.available")
    except Exception as exc:
        errors.append(f"free_parse: {type(exc).__name__}: {exc}")

    pid = _main_pid(errors)
    rec["service_pid"] = pid
    rec["service"] = _proc_status(pid, errors, "service") if pid else {}
    mc = _run(
        ["systemctl", "show", "ftseek-us", "-p", "MemoryCurrent", "--value"],
        errors, "MemoryCurrent",
    ).strip()
    rec["service_memory_current"] = mc
    if not mc:
        errors.append("MemoryCurrent: empty (cgroup v1 可能不支持；不得冒充 0)")

    rec["heavy"] = _heavy_procs(errors)
    rec["heavy_empty"] = not rec["heavy"]
    rec["errors"] = errors
    # MemoryCurrent 在 cgroup v1 可空，不纳入关键门；宿主内存+服务 VmRSS 必须有。
    rec["sample_ok"] = bool(
        "mem_available_mb" in rec and pid and rec["service"].get("VmRSS")
    )
    return rec


def _write_report(samples: int, critical_failures: int) -> dict:
    """按自然采集日生成注册表计数锚；tick 行数不得冒充观察日数。"""
    days, total, bad = set(), 0, 0
    if OUT.exists():
        for lineno, line in enumerate(OUT.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                parsed = datetime.fromisoformat(str(rec["ts"]))
                total += 1
                # 只有窗口内成功样本才算自然观察日；旧 schema/手动窗外冒烟不计。
                if rec.get("sample_ok") is True and "06:28:00" <= parsed.strftime("%H:%M:%S") <= "06:46:00":
                    days.add(parsed.date().isoformat())
            except Exception as exc:
                bad += 1
                print(f"观测历史坏行 {OUT}:{lineno}: {exc}", flush=True)
    report = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "observation_days": len(days), "days": sorted(days),
        "samples_total": total, "samples_this_run": samples,
        "critical_failures_this_run": critical_failures, "bad_lines": bad,
        "status": "OK" if samples and not critical_failures else "DEGRADED",
        "authority": "PERMANENT_MEASURE; 不自动设置内存帽/并发闸",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=REPORT.name + ".", dir=str(REPORT.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, REPORT)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=int, default=18 * 60, help="采样秒数上限 (默认18min)")
    ap.add_argument("--interval", type=int, default=30)
    args = ap.parse_args()
    if args.duration < 0 or args.interval <= 0:
        ap.error("--duration 须>=0 且 --interval 须>0")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n = 0
    critical_failures = 0
    while time.time() - t0 < args.duration:
        rec = sample()
        critical_failures += int(not rec["sample_ok"])
        try:
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
        except Exception as exc:
            print(f"观测器写入失败: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(args.interval)
    if n == 0 or critical_failures:
        # 失败运行不得刷新 latest/推进自然日锚，避免新鲜报告掩盖采集失明。
        print(json.dumps({
            "samples": n, "critical_failures": critical_failures,
            "report_skipped": True, "out": str(OUT),
        }, ensure_ascii=False))
        return 1
    report = _write_report(n, critical_failures)
    print(json.dumps({
        "samples": n, "critical_failures": critical_failures, "out": str(OUT),
        "report": str(REPORT), "observation_days": report["observation_days"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
