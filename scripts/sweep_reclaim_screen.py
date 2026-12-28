#!/usr/bin/env python3
"""P2 筛查 (DEB-20261227-smc-killzone, 预注册后单次跑): sweep/reclaim 事件的方向性。

预注册 (先写死, 过后不得改):
  · 规则 = scripts/sweep_reclaim_power.py 同一写死定义:
    前日 RTH 最高 H / 最低 L;[09:35, 11:30] 内某根 1m bar high>H 且 close<H → 上侧事件(预期跌);
    low<L 且 close>L → 下侧事件(预期涨);每票每日每侧取首次。
  · 主指标: 事件 bar close → +60min close 的**方向调整**收益 (bps):
    上侧事件 signed = −ret, 下侧事件 signed = +ret。
  · 判据 (全过才可用): ① signed 均值 > +10 bps (费用线) ② 日簇 t ≥ 2
    ③ 上下半场同号 (时间外) ④ 安慰剂 (同票同日窗口内随机时点, 1000 次) 95 分位被超过
  · 任一不满足 → 判「无效」关闭 P2; 不得事后改窗口/期限/阈值重跑。
  · 仅 45 只票 (1m 宇宙) → 即使过也只能"探索性", 不得直接上线。

只读: 不写 DB/不写配置。结果打印到 stdout。
"""
from __future__ import annotations

import glob
import json
import os
import random
import statistics as st
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BARS = os.path.join(ROOT, "data", "replay_bars_1m")
WIN_START, WIN_END, FWD_MIN = "09:35", "11:30", 60
SPLIT = "2026-07-01"          # 上下半场分界 (时间外检验)
FEE_BPS = 10.0                # 费用线 (毛利须盖过的门槛, 与仓内既有口径量级一致)


def _scan(placebo: bool = False, seed: int = 11):
    """返回 (events, placebo_pool) —— events: [(date, sym, side, signed_bps)];
    placebo_pool: {day: [signed_bps, ...]} 同票同日窗口内随机时点+随机符号 (每事件日 K 个)。"""
    rng = random.Random(seed)
    events = []
    placebo_pool = defaultdict(list)
    for f in sorted(glob.glob(os.path.join(BARS, "*.json"))):
        sym = os.path.basename(f)[:-5]
        rows = json.load(open(f))
        byday = defaultdict(list)
        for r in rows:
            byday[r[0][:10]].append(r)
        days = sorted(byday)
        for i in range(1, len(days)):
            prev, cur = byday[days[i - 1]], byday[days[i]]
            if len(prev) < 60 or len(cur) < 60:
                continue
            # 前日必须是完整 RTH 场次 (半日市 11-27/12-24 的截断高/低不是 RTH 高低)
            if len(prev) < 350 or prev[-1][0][11:16] < "15:59":
                continue
            H, L = max(b[2] for b in prev), min(b[3] for b in prev)
            up_done = dn_done = False
            for j, b in enumerate(cur):
                hm = b[0][11:16]
                if not (WIN_START <= hm <= WIN_END):
                    continue
                k = j + FWD_MIN
                if k >= len(cur):
                    break
                ret_bps = (cur[k][4] - b[4]) / b[4] * 10_000
                if not up_done and b[2] > H and b[4] < H:
                    up_done = True
                    events.append((days[i], sym, "up", -ret_bps))
                elif not dn_done and b[3] < L and b[4] > L:
                    dn_done = True
                    events.append((days[i], sym, "dn", +ret_bps))
            if placebo:
                # 安慰剂: 同票同日窗口内随机时点 + 随机方向符号 (每票日 K 个, 进池)
                idxs = [j for j, b in enumerate(cur)
                        if WIN_START <= b[0][11:16] <= WIN_END and j + FWD_MIN < len(cur)]
                for _ in range(placebo_k := 10):
                    if not idxs:
                        break
                    j = rng.choice(idxs)
                    ret_bps = (cur[j + FWD_MIN][4] - cur[j][4]) / cur[j][4] * 10_000
                    placebo_pool[days[i]].append(rng.choice([1, -1]) * ret_bps)
    return events, placebo_pool


def _day_cluster_t(events):
    byday = defaultdict(list)
    for d, _, _, v in events:
        byday[d].append(v)
    daily = [st.mean(v) for v in byday.values()]
    if len(daily) < 2:
        return 0.0, 0.0, len(daily)
    m = st.mean(daily)
    sd = st.stdev(daily)
    return m, m / (sd / len(daily) ** 0.5), len(daily)


def main() -> int:
    events, placebo = _scan(placebo=True)
    n = len(events)
    mean_all = st.mean(v for *_, v in events) if n else 0.0
    daily_mean, t, ndays = _day_cluster_t(events)
    hits = sum(1 for *_, v in events if v > 0) / n if n else 0
    print(f"事件 n={n} (up={sum(1 for e in events if e[2]=='up')} dn={sum(1 for e in events if e[2]=='dn')})")
    print(f"方向调整 +60min 收益: 逐笔均值={mean_all:+.2f}bps 中位={st.median([e[3] for e in events]):+.2f}bps "
          f"命中率={hits:.1%}")
    print(f"日簇: 日均={daily_mean:+.2f}bps t={t:+.2f} (days={ndays})")

    h1 = [e for e in events if e[0] < SPLIT]
    h2 = [e for e in events if e[0] >= SPLIT]
    for tag, grp in (("上半场(<2026-07-01)", h1), ("下半场(>=2026-07-01)", h2)):
        m, tt, dd = _day_cluster_t(grp)
        print(f"  {tag}: n={len(grp)} 逐笔均值={st.mean([e[3] for e in grp]) if grp else 0:+.2f}bps "
              f"日均={m:+.2f} t={tt:+.2f} days={dd}")

    # 安慰剂: 每天从 placebo_pool[day] 抽 1 个 → 算日均 → 重复 1000 次 → 95 分位
    rng2 = random.Random(2026)
    pm = []
    for _ in range(1000):
        daily = [rng2.choice(v) for v in placebo.values() if v]
        if daily:
            pm.append(st.mean(daily))
    pm.sort()
    p95 = pm[int(0.95 * len(pm)) - 1] if pm else float("nan")
    print(f"安慰剂 (同窗口随机时点/随机符号, 1000 seeds): 日均 均值={st.mean(pm):+.2f}bps "
          f"95分位={p95:+.2f}bps; 主指标日均={daily_mean:+.2f}bps")

    pass_all = (mean_all > FEE_BPS and t >= 2.0
                and (st.mean([e[3] for e in h1]) > 0) == (st.mean([e[3] for e in h2]) > 0)
                and daily_mean > p95)
    print(f"\n预注册判据: ①均值>{FEE_BPS}bps {'PASS' if mean_all > FEE_BPS else 'FAIL'} "
          f"②t>=2 {'PASS' if t >= 2 else 'FAIL'} "
          f"③上下半场同号 {'PASS' if (st.mean([e[3] for e in h1]) > 0) == (st.mean([e[3] for e in h2]) > 0) else 'FAIL'} "
          f"④超过安慰剂95分位 {'PASS' if daily_mean > p95 else 'FAIL'}")
    print(f"→ 结论: {'PASS (仅探索性, 需另立 RFC 才能谈上线)' if pass_all else 'FAIL — 按预注册关闭 P2, 不得改口径重跑'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
