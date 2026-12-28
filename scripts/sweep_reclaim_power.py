#!/usr/bin/env python3
"""P2 功效预估 (DEB-20261227-smc-killzone P2): sweep/reclaim 事件频次 + 检出下限。

**只算「样本量 / 检出下限」，不读结果 (不碰事件后的收益方向)** —— 预注册纪律:
  先写死规则 → 估功效 → 合资格才开跑; 本轮只做前两步。
规则 (写死, 禁事后改):
  · 宇宙: data/replay_bars_1m 的 45 只票; RTH 09:30–16:00
  · 水平: 前一交易日 RTH 最高 H / 最低 L
  · 事件 (上侧拒绝): [09:35, 11:30] 内某根 1m bar 的 high > H 且 close < H (扫过又收回到内侧)
  · 事件 (下侧拒绝): 同窗 low < L 且 close > L
  · 每日每侧至多记 1 次 (取首次)
  · 标签 (仅用于估方差): 事件 bar close → +60 分钟 close 的收益
输出: 事件数、事件/日、标签 std、AUC 的 Hanley-McNeil 标准误与 80% 功效可检出的 AUC

用法: PYTHONPATH=. venv/bin/python scripts/sweep_reclaim_power.py
"""
from __future__ import annotations

import glob
import json
import math
import os
import statistics as st
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BARS = os.path.join(ROOT, "data", "replay_bars_1m")
WIN_START = "09:35"
WIN_END = "11:30"
FWD_MIN = 60


def _hm(ts: str) -> str:
    return ts[11:16]


def main() -> int:
    files = sorted(glob.glob(os.path.join(BARS, "*.json")))
    n_events_up = n_events_dn = 0
    n_days_with_prior = 0
    fwd_rets = []
    per_symbol = {}
    for f in files:
        rows = json.load(open(f))
        byday = defaultdict(list)
        for r in rows:
            byday[r[0][:10]].append(r)
        days = sorted(byday)
        ev_up = ev_dn = 0
        for i in range(1, len(days)):
            prev = byday[days[i - 1]]
            cur = byday[days[i]]
            if len(prev) < 60 or len(cur) < 60:      # 半日市/缺数据跳过
                continue
            # 前日必须是完整 RTH 场次 (半日市 11-27/12-24 的截断高/低不是 RTH 高低)
            if len(prev) < 350 or prev[-1][0][11:16] < "15:59":
                continue
            H = max(b[2] for b in prev)
            L = min(b[3] for b in prev)
            n_days_with_prior += 1
            up_done = dn_done = False
            for j, b in enumerate(cur):
                hm = _hm(b[0])
                if not (WIN_START <= hm <= WIN_END):
                    continue
                if not up_done and b[2] > H and b[4] < H:
                    up_done = True
                    ev_up += 1
                    k = j + FWD_MIN
                    if k < len(cur):
                        fwd_rets.append((cur[k][4] - b[4]) / b[4] * 100)
                if not dn_done and b[3] < L and b[4] > L:
                    dn_done = True
                    ev_dn += 1
                    k = j + FWD_MIN
                    if k < len(cur):
                        fwd_rets.append((cur[k][4] - b[4]) / b[4] * 100)
            # 宇宙基线: 全日逐 bar 的 +60min 收益 (估方差用; 不区分事件与否的抽样)
            if len(cur) > 120:
                step = max(1, len(cur) // 60)
                for j in range(0, len(cur) - FWD_MIN, step):
                    fwd_rets.append((cur[j + FWD_MIN][4] - cur[j][4]) / cur[j][4] * 100)
        per_symbol[os.path.basename(f)[:-5]] = (len(days), ev_up, ev_dn)
        n_events_up += ev_up
        n_events_dn += ev_dn

    n_ev = n_events_up + n_events_dn
    sd = st.stdev(fwd_rets) if len(fwd_rets) > 1 else float("nan")
    print(f"symbols={len(files)} 有前日可比的票日={n_days_with_prior} "
          f"事件 上={n_events_up} 下={n_events_dn} 合计={n_ev} "
          f"({n_ev / max(n_days_with_prior, 1):.3f}/票日)")
    print(f"标签(+{FWD_MIN}min 收益%) n={len(fwd_rets)} sd={sd:.3f} "
          f"中位={st.median(fwd_rets) if fwd_rets else float('nan'):+.3f}")
    if n_ev:
        # Hanley-McNeil: SE(AUC) ≈ sqrt((n1+n0+1)/(12 n1 n0)), n1=事件, n0=基线
        n1, n0 = n_ev, max(len(fwd_rets) - n_ev, 1)
        se = math.sqrt((n1 + n0 + 1) / (12 * n1 * n0))
        mde80 = 0.5 + 2.8 * se
        print(f"AUC SE≈{se:.4f}; 80% 功效可检出 AUC≈{mde80:.3f} (单特征, 双侧 α=0.05 近似)")
        # 若要检出 0.55: 需要多少事件 (反解)
        for target in (0.55, 0.60, 0.65):
            need_n1 = math.ceil((2.8 / (target - 0.5)) ** 2 * (1 / 12))
            print(f"  检出 AUC={target}: 需事件数 ≈{need_n1} (n0≫n1 近似)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
