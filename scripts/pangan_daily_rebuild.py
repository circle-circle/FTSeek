#!/usr/bin/env python3
"""股性卡每日全链重建 (DEB §14.3-Q6 裁决: 每日增量+重建, 成本可忽略).

链路: 分钟K增量(44票×~390根, 秒-分级) → 三族回放 → 卡重建
挂载: 盘后 cron (refresh_daily_bars.py 之后), 幂等。
"""
import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path("/opt/ftseek/FTSeek-US")
PY = str(ROOT / "venv" / "bin" / "python")
DIR = ROOT / "data" / "replay_bars_1m"

# ── Step 1: 分钟K增量 (每票从文件末日拉到今天) ──
def step1_minute_increment():
    from futu import OpenQuoteContext, RET_OK, KLType, AuType
    ctx = OpenQuoteContext(host="127.0.0.1", port=11111)
    end = date.today().strftime("%Y-%m-%d")
    n = 0
    try:
        for fp in sorted(DIR.glob("US_*.json")):
            sym = "US." + fp.stem.replace("US_", "")
            try:
                bars = json.loads(fp.read_text())
            except Exception:
                continue
            start = bars[-1][0][:10] if bars else end
            new_rows, page_key = {}, None
            for _ in range(3):
                ret, df, page_key = ctx.request_history_kline(
                    sym, ktype=KLType.K_1M, start=start, end=end,
                    max_count=1000, page_req_key=page_key, autype=AuType.QFQ)
                if ret != RET_OK or df is None:
                    break
                for _, r in df.iterrows():
                    new_rows[str(r["time_key"])[:19]] = [
                        str(r["time_key"])[:19], float(r["open"]), float(r["high"]),
                        float(r["low"]), float(r["close"]), float(r["volume"])]
                if page_key is None:
                    break
                time.sleep(0.6)
            time.sleep(0.6)
            if new_rows:
                merged = {b[0]: b for b in bars}
                merged.update(new_rows)
                out = [merged[k] for k in sorted(merged)]
                tmp = fp.with_suffix(".tmp")
                tmp.write_text(json.dumps(out))
                tmp.rename(fp)
                n += 1
    finally:
        ctx.close()
    print(f"[step1] 分钟K增量更新 {n} 只")

# ── Step 2: 三族回放 ──
def step2_replays():
    for script in ("symbol_rule_replay.py", "daily_r9r10_replay.py", "minute_rules_replay.py"):
        t0 = time.time()
        r = subprocess.run([PY, str(ROOT / "scripts" / script)], capture_output=True, text=True)
        status = "OK" if r.returncode == 0 else f"FAIL({r.returncode})"
        print(f"[step2] {script}: {status} ({time.time()-t0:.0f}s)")
        if r.returncode != 0:
            print(r.stderr[-500:])

# ── Step 3: 卡重建 ──
def step3_build():
    r = subprocess.run([PY, str(ROOT / "scripts" / "build_symbol_rule_cards.py")],
                       capture_output=True, text=True)
    line = (r.stdout or "").splitlines()
    print(f"[step3] 卡重建: {line[0] if line else 'FAIL'}")


# ── Step 3b: 成交口径股性档案重建 (DEB-20260831 §四, 2026-09-01) ──
def step3b_trading_cards():
    r = subprocess.run([PY, str(ROOT / "scripts" / "build_symbol_trading_cards.py")],
                       capture_output=True, text=True)
    line = (r.stdout or "").splitlines()
    print(f"[step3b] 成交口径卡重建: {line[0] if line else 'FAIL'}")

# ── Step 0: 日K缓存增量 (DEB §十六: 触发判定依赖最新日K; refresh_daily_bars 此前无 cron) ──
# 2026-09-10 (DEB-20260910 §8.9): 摘要行必须从**子进程 stderr** 取, 不是 stdout。
#   病灶: refresh_daily_bars 的 print→logger 后, `logging.basicConfig` 默认 stream=**stderr**
#   (仓内既有约定: main.py:49 的 `StreamHandler()` 同样是 stderr), 而 futu SDK 自己的日志写
#   **stdout** ⇒ 原 `r.stdout` 的最后一行恒为 SDK 的 `on_disconnect: Disconnected`, 摘要被顶掉。
#   实证 (非推断): logs/pangan_rebuild.log-20260827.gz ~ -20260910 **连续五档**的 [step0] 行全部是
#   `on_disconnect`, 即 `完成: 刷新 0 | 已最新跳过 280 | 失败 1` 这类真实读数在本日志里**从未出现过**
#   ⇒ 日K刷新的失败票名单长期不可见 (returncode 仍被核, 故只显示 OK/FAIL, 病灶被"OK"掩盖)。
#   这正是 DEB §8.3「改输出面必须普查下游解析面」漏掉的第七面: **流归属** (stdout vs stderr)。
def step0_daily_increment():
    # 2026-12-09 P0复核：必须复用 refresh_daily_bars 的同一执行门/状态。
    # 裸CLI曾绕开quota_blocked状态，05:50把05:05已确认的quota失败再重试一遍。
    r = subprocess.run([PY, str(ROOT / "scripts" / "refresh_daily_bars.py"), "--cron"],
                       capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(ROOT)})
    print(f"[step0] 日K增量: {'OK' if r.returncode == 0 else 'FAIL'} "
          f"{_pick_refresh_summary(r.stderr, r.stdout)}")


def _pick_refresh_summary(stderr_text: str, stdout_text: str) -> str:
    """从子进程输出里挑日K刷新摘要 (纯函数, 便于钉子直测; 见 tests/test_pangan_step0_summary.py)。

    优先 stderr 的 `[日K刷新] 完成:` / `失败票:` 两行 (后者才是本修复要救回的真实读数);
    一条都没有 ⇒ 退回 stdout 末行 (旧行为, 至少留下 SDK 痕迹证明子进程真跑过),
    再没有 ⇒ 显式 `无摘要输出` 而不是空串 (空串与"摘要为空"不可区分 = 静默失败形态)。
    """
    tagged = [ln.strip() for ln in (stderr_text or "").splitlines() if "[日K刷新]" in ln]
    picked = [ln for ln in tagged if ("完成:" in ln or "失败票:" in ln)] or tagged[-1:]
    if picked:
        return " | ".join(picked)
    fallback = (stdout_text or "").strip().splitlines()[-1:]
    return fallback[0] if fallback else "无摘要输出 (子进程 stderr/stdout 均无 [日K刷新] 行)"


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--skip-minute":
        print("[skip] step1 分钟K增量")
    else:
        step1_minute_increment()
    step0_daily_increment()
    step2_replays()
    step3_build()
    step3b_trading_cards()
    print("[done] 股性卡全链重建完成")
