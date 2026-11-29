#!/usr/bin/env python3
"""DEB-20261129-another-agent-proposal-review §5 · MAT-ETF-SIM-V1 数据覆盖审计 (只读).

背景: 另一 agent 提出四 ETF (SPY/EFA/TLT/GLD) 跨资产趋势+现金方案, 用户认可的是
  「作为 12-21 候选命题独立验证」而非立即实施。命题包见
  docs/proposals/PROPOSAL-20261129-mat-etf-sim-v1.md (draft/待裁, 非 RFC, 未注册)。
  本脚本兑现「数据合同先行」: 只读盘点本地日线/盘中缓存对四票的覆盖, 给出
  「能否在现有数据上做可信历史研究」的裁决, 并读出 SIM 预算包络现实。

量的是 **数据可得性与预算包络**, 不是收益。覆盖不足 ⇒ 历史研究不可执行,
  不输出伪精确净额; 本脚本不下「方案成立/盈利」结论, 不拉新数据, 不连 OpenD。

口径 (命题包冻结规则):
  - 合格 = 前一已收盘交易日 126 日收益率>0 ∧ 收盘>MA200。
    126 日收益率 = close[t]/close[t-126]−1 (需≥127 根); MA200 需≥200 根。
    首个可评估日 = 第 200 根 (0-based idx 199); 可评估天数 = n−199。
  - 信号用总回报序列须另核分红/拆股复权 (本脚本只读 raw 缓存, 复权状态如实披露)。
  - 正式经济评价须匹配 09:50 ET 执行报价; 本脚本只查盘中源存在性, 不做匹配。
  - 预算包络 = equity − (1−threshold)×peak, threshold=risk.account.sim.max_peak_drawdown
    =0.05 (config/unified_config.yaml:2212), 公式 app/risk/sim_entry_budget.py:368。
    这是全局 SIM 包络 (DA 在仓风险先占), 不是 MAT 专属本金。

复现: PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
        scripts/deb20261129_mat_etf_data_coverage.py
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DB = os.path.join(DATA, "ftseek_us.db")
SLOTS = {"权益槽": ["SPY", "EFA"], "非权益槽": ["TLT", "GLD"]}
REFERENCE = ["QQQ"]  # 现有 MOM 票, 仅作覆盖参照, 不属 MAT 票池


def load_daily(sym):
    path = os.path.join(DATA, "replay_bars_daily", f"US_{sym}.json")
    if not os.path.exists(path):
        return None, path
    with open(path) as f:
        d = json.load(f)
    bars = d if isinstance(d, list) else (d.get("bars") or d.get("data") or [])
    norm = []
    for b in bars:
        if isinstance(b, (list, tuple)) and len(b) >= 5:
            norm.append((str(b[0])[:10], float(b[4])))
        elif isinstance(b, dict):
            day = str(b.get("time_key") or b.get("date") or "")[:10]
            if day and b.get("close") is not None:
                norm.append((day, float(b["close"])))
    norm.sort(key=lambda x: x[0])
    return norm, path


def audit(sym):
    bars, path = load_daily(sym)
    if bars is None:
        alt = []
        for sub in ("replay_bars", "replay_bars_1m", "replay_bars_1m_extra", "replay_bars_daily"):
            alt += glob.glob(os.path.join(DATA, sub, f"US_{sym}*"))
        print(f"  {sym}: 日线缺失 ({os.path.relpath(path, ROOT)}); 其他本地源命中: "
              f"{[os.path.relpath(a, ROOT) for a in alt] or '无'}")
        return False
    dates = [d for d, _ in bars]
    closes = [c for _, c in bars]
    n = len(bars)
    dups = n - len(set(dates))
    gaps = []
    for a, b in zip(dates, dates[1:]):
        da = dt.date.fromisoformat(a)
        db = dt.date.fromisoformat(b)
        gaps.append((db - da).days)
    max_gap = max(gaps) if gaps else 0
    print(f"  {sym}: n={n} {dates[0]} → {dates[-1]} 重复日={dups} 最大日历间隔={max_gap}天")
    if n < 200:
        print(f"    MA200 热身不足 (需≥200, 缺 {200 - n}) ⇒ 不可评估")
        return False
    ma200 = sum(closes[-200:]) / 200.0
    ret126 = closes[-1] / closes[-127] - 1.0
    eligible = ret126 > 0 and closes[-1] > ma200
    print(f"    可评估天数={n - 199} (首日 {dates[199]}); 最新收盘 {closes[-1]:.2f} "
          f"vs MA200 {ma200:.2f} ({'上方' if closes[-1] > ma200 else '下方'}), "
          f"126日收益 {ret126:+.2%} ⇒ 当前合格={eligible}")
    intraday = []
    for sub in ("replay_bars", "replay_bars_1m", "replay_bars_1m_extra"):
        intraday += glob.glob(os.path.join(DATA, sub, f"US_{sym}*"))
    if intraday:
        days = sorted(os.path.basename(a).replace(f"US_{sym}_", "").replace(".json", "")
                      for a in intraday)
        print(f"    盘中源存在性 (09:50 匹配未做): {len(intraday)} 个日文件 "
              f"({days[0]} → {days[-1]}, 非连续全窗)")
    else:
        print("    盘中源存在性 (09:50 匹配未做): 无")
    return True


def main():
    print("== MAT-ETF-SIM-V1 数据覆盖审计 (只读, 非收益评估) ==")
    ok = {}
    for slot, syms in SLOTS.items():
        print(f"\n[{slot}]")
        for s in syms:
            ok[s] = audit(s)
    print("\n[参照票 (非 MAT 票池)]")
    for s in REFERENCE:
        audit(s)

    missing = [s for s, v in ok.items() if not v]
    print("\n== 裁决 ==")
    if missing:
        print(f"BLOCKED: {missing} 本地日线缺失/热身不足 ⇒ 四票历史研究在现有数据上不可执行。")
        print("按命题包数据合同: 缺关键数据该次选择暂缓, 不得降格成剩余票池跑另一套策略;")
        print("补齐须另批数据采购/回补 (配额墙见 DEB-20261128-ext-premarket-revival §10), 本批不拉数据。")
    else:
        print("四票日线覆盖达标 (仍须复权/分红合同与 09:50 执行匹配审计后才可做正式经济评价)。")
    print("复权披露: replay_bars_daily 为 raw 缓存, 分红/拆股复权状态未验证;")
    print("信号若用总回报序列须另建对应合同, 成交/估值用真实价格, 现金分红单列。")

    print("\n== SIM 预算包络现实 (全局, 非 MAT 专属) ==")
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    r = con.execute("SELECT current_equity,peak_equity,drawdown_pct,last_update "
                    "FROM capital_state WHERE trade_env=1 ORDER BY id DESC LIMIT 1").fetchone()
    con.close()
    if r:
        eq, pk = float(r["current_equity"]), float(r["peak_equity"])
        env = eq - 0.95 * pk
        print(f"equity={eq:.2f} peak={pk:.2f} dd={r['drawdown_pct']:.2%} "
              f"(last_update={r['last_update']})")
        print(f"包络 remaining = equity − 0.95×peak = {env:.2f} USD "
              f"(threshold=0.05, config:2212 / sim_entry_budget.py:368)")
        print(f"命题包 $10,000 独立本金诉求 vs 包络现实 ≈${env:.0f} ⇒ 预算须用户裁,")
        print("DA 在仓风险先占; 独立账本≠新增现金≠账户隔离; 原账户更严规则始终优先。")
    else:
        print("capital_state trade_env=1 无行 ⇒ 包络不可读 (如实报告, 不猜数)。")


if __name__ == "__main__":
    main()
