#!/usr/bin/env python3.11
"""人门面 (`scripts/decision_gate.py`) 的 Hermes no_agent 载体 (2026-11-30).

为什么设: 本仓「要人拍板」的事项散在三处互不相通的面 (meta_audit findings 只按变化推、
影子裁决只覆盖影子、不变量只报红不排序), 没有一块可排序的待办面 ⇒ 实测 2 条
owner=用户(裁决) 的项逾期 2-56 天仍 OPEN、15 条影子待裁无人抬出。缺的是**人门**,
不是探测器; 故本载体只跑聚合器, 不新增探测器、不碰交易。

stdout 契约 (静默类, 与 pending_adjudication_carrier 逐字同型):
  · rc == 0 且 stdout 为空 → 静默 (待办面与逾期档位均未变), 不产生推送
  · rc == 0 且有 stdout  → 原样投递 (整块板只在变化时出现)
  · rc != 0  → 先输出一行载体级异常 (含尾部证据), 再投递子进程输出, 以同 rc 退出
               ⇒ 通知链自己坏了与「今天无待办」必须可区分
  · 超时 → 杀子进程, rc 2; 子脚本缺失 → rc 3
取证面: 子进程输出**追加**到 `logs/decision_gate.log`, 另加 `[carrier …] rc= dur=` 头。
回滚: 删 Hermes job + 删本文件与线上副本 (无 crontab 行依赖, 删除即静默)。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(os.environ.get("FTSEEK_REPO", "/opt/ftseek/FTSeek-US"))
CHILD = REPO / "scripts" / "decision_gate.py"
PYTHON = REPO / "venv" / "bin" / "python"
CHILD_LOG = REPO / "logs" / "decision_gate.log"
TIMEOUT = int(os.environ.get("CARRIER_TIMEOUT_S", "300"))


def _append_log(path: Path, text: str) -> None:
    try:
        with path.open("a", encoding="utf-8", errors="replace") as f:
            f.write(text if text.endswith("\n") else text + "\n")
    except Exception as e:                                          # noqa: BLE001
        print(f"[decision_gate_carrier] 取证日志写入失败 ({type(e).__name__}: {e})")


def main() -> int:
    if not CHILD.exists():
        print(f"[decision_gate_carrier] 载体级异常: 子脚本不存在 {CHILD} ⇒ 待办面失明 "
              f"(不得读成'今天无待办')")
        return 3
    py = str(PYTHON) if PYTHON.exists() else sys.executable
    env = dict(os.environ, PYTHONPATH=str(REPO), PYTHONUNBUFFERED="1")
    t0 = time.time()
    try:
        p = subprocess.run([py, str(CHILD)], cwd=str(REPO), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=TIMEOUT)
        out, rc = p.stdout or "", p.returncode
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else ""
        _append_log(CHILD_LOG, f"[carrier {datetime.now():%Y-%m-%d %H:%M:%S}] "
                               f"TIMEOUT >{TIMEOUT}s (已杀)\n{out}")
        print(f"[decision_gate_carrier] 载体级异常: 生成超时 >{TIMEOUT}s (已杀) ⇒ 本期待办面未知")
        return 2

    _append_log(CHILD_LOG, f"[carrier {datetime.now():%Y-%m-%d %H:%M:%S}] "
                           f"rc={rc} dur={time.time() - t0:.1f}s lines={len(out.splitlines())}\n{out}")
    if rc != 0:
        tail = " ¶ ".join(ln.strip() for ln in out.splitlines() if ln.strip())[-400:]
        print(f"[decision_gate_carrier] 载体级异常: 聚合器 rc={rc} ⇒ 待办面不可信 | 尾部: {tail}")
    if out.strip():
        print(out.rstrip())
    return rc


if __name__ == "__main__":
    sys.exit(main())