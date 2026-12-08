#!/usr/bin/env python3
"""DEB-20261204 §7 · H120 被动基准一次性只读配对回放（用户 2026-12-04 批准 B 项）。

研究问题（§7.1 冻结）：对自然 11 月同一批实际 DA 成交，撤销全部主动退出管理，
只保留实际记录的原始终灾 SL，并在实际 entry 后 120 分钟（首个 bar-END ≥ entry+120m
的完整 bar 收盘决策、下一根 1m bar 开盘成交）退出，扣费结果相对实际退出更好还是更差？
这是**替换整个主动退出栈的被动基准对照**，不是单一 TIME_EXIT 参数效果。

只读承诺
--------
- 生产 DB 一律 `file:...?mode=ro`；不写库、不下单、不补拉行情、不换 full/extra 数据源。
- 只读 `data/replay_bars/US_<SYM>_<entry_date>.json` per-day 1m 缓存（bar-END 标签）。
- 不 import 任何生产退出规则（`_check_playbook_exit_rules` / invalidation_replay 等）；
  唯一生产 import = `app.execution.fee_model.estimate_round_trip`（纯函数，§7.3 费用主口径）。
- 本脚本只写两个**新研究产物**：冻结人群清单与回放输出 JSON（data/reports/，均不覆盖既有文件）。
- 不新增 cron/注册项/推送/影子写方；任何结果不自动部署。

协议锚（逐字实现，含 R1 修订与 R2 A1/A2 澄清）
----------------------------------------------
- 人群：R2 A2 物化冻结 159 trade_id（--materialize-population 一次生成，回放只读清单，
  不重评谓词）；谓词=官方判分器 A9+A10 自然 11 月。
- B 臂：入场 bar 标签=(entry+1min) HH:MM；决策 bar=首个 end≥entry+120m（ceil，契约钉死；
  可行性审计用 +121 严格>，对整分入场差一根，本脚本按 DEB「≥」并披露）；
  出场=决策 bar 下一根 bar 开盘价+3bps 不利滑点；越界/缺失→CENSORED，不得用 EOD 价替代。
- SL：metadata.stop_loss（R2 已验=指令原始 SL，未被 BE/trail 改写）；bar 极值穿越
  （LONG low≤SL / SHORT high≥SL）；开盘已穿越→开盘价成交，否则触线价；均+3bps 不利滑点。
  同 bar SL 恒先于 H（H 只在收盘成立）。
- 入场 bar 双边界：主口径保守（穿越假设 fill 后触发）；乐观敏感性整根跳过；
  命中记 ENTRY_BAR_SL_AMBIGUOUS；两边界整体翻号→ORDER_AMBIGUOUS/INCONCLUSIVE。
- B 路径不得在实际 exit_time 截断（旧 A1 `_is_before_exit` 语义禁用）；不到 H 不减仓/不摊平。
- 费用主口径（R1）：Δ=model(B)−model(A)，两侧同用 estimate_round_trip；
  A 日期=落库口径 trade_date=entry_time[:10]、exit_date=exit_time[:10]（close_flow now_iso=exit_time）；
  B 同日出场，两日期均=入场日。费用按落库惯例 round(total,2)，两侧对称。
  R2 A1：11 月出场逐腿台账证据 0/159 → 单订单回退=落库口径；证据源仅限 ledger，
  禁止券商历史补腿；真实两单出场会少计 A 费 → Δ 保守于 B（逐笔披露该边界）。
  落库 fees_est/pnl_net 只作外部对账。
- 保真门：身份/方向/数量/时区 100% 可解释；任一笔 |model(A)费−fees_est|>$0.02 或
  |重建gross−realized_pnl|>$0.02 → 整体 FIDELITY_FAIL；H120 可结算覆盖≥95%；
  一切读数只用 A∩B 可评估子集。入场价对齐=相邻前/同/后一分钟+5bps 预注册容差，
  仍不对齐→CENSORED_PRICE_MISMATCH（已知 BWXT id1911）。
- 执行敏感性：B 主口径 3bps，另报 B=0bps 与毛 Δ；A 实际成交价不重复扣滑点
  （有意非对称保守，披露）；0/3bps 或毛/净翻号→EXECUTION_SENSITIVE/INCONCLUSIVE。
- 统计：按 entry ET 日聚类 Δ_bps=日ΣΔ$/日Σ入场名义×1e4，日等权 t、MDE80=2.8016×se、
  CI80=±1.2816×se（与官方判分器同式）；n<30 不下结论；阈值预注册禁事后改。
- 市场代理：分钟级市场/宇宙基准不可得 → UNMEASURABLE，禁 SPY 事后替代。
- §7.6：ΣΔ$ 是事件研究口径，非组合净值（固定 qty、不模拟并发/购买力/挤出）。

用法
----
    # 0) 契约测试（仪器门的一部分，先跑）
    ./venv/bin/python -m pytest tests/test_h120_passive_benchmark_replay.py -q
    # 1) 一次性物化冻结人群（幂等守卫：已存在则拒绝覆盖）
    ./venv/bin/python scripts/deb20261204_h120_passive_benchmark_replay.py --materialize-population
    # 2) 仪器门＋覆盖（不读 Δ）
    ./venv/bin/python scripts/deb20261204_h120_passive_benchmark_replay.py --gate-only
    # 3) 过门后完整回放（门失败只输出 FIDELITY_FAIL，禁止输出收益）
    ./venv/bin/python scripts/deb20261204_h120_passive_benchmark_replay.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.execution.fee_model import estimate_round_trip  # noqa: E402  唯一生产 import（纯函数）

ET = ZoneInfo("America/New_York")
DB = ROOT / "data" / "ftseek_us.db"
BARS_DIR = ROOT / "data" / "replay_bars"
FROZEN_POP_PATH = ROOT / "data" / "reports" / "deb20261204_h120_frozen_population.json"
DEFAULT_OUT = ROOT / "data" / "reports" / "deb20261204_h120_passive_benchmark_replay.json"

# ── 预注册常量（§7 冻结，禁事后改） ──
H_MINUTES = 120
SLIPPAGE_MAIN = 0.0003          # 3bps 不利滑点，仅 B 臂
PRICE_TOL_BPS = 0.0005          # 入场价相邻分钟 5bps 容差
PARITY_TOL_USD = 0.02           # A 模型费/重建 gross vs 落库
COVERAGE_MIN = 0.95             # H120 可结算覆盖硬门
MDE80_K = 2.8016                # 官方判分器同式
CI80_K = 1.2816
OFFICIAL_N = 159
OFFICIAL_NET_USD = -2149.38     # OFFICIAL credentials.kr1_da_net_usd
OFFICIAL_NOTIONAL = 689431.18   # OFFICIAL scorer_block.kr1.primary.notional

# 官方判分器 A9+A10 谓词（逐字；仅 --materialize-population 使用一次，回放不重评）
POPULATION_WHERE = """
    source_type='PLAYBOOK_SIM' AND decision_id LIKE 'DA-%'
    AND trade_date BETWEEN '2026-11-01' AND '2026-11-30'
    AND exit_price>0 AND COALESCE(pnl_net,realized_pnl) IS NOT NULL
    AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')=''
    AND COALESCE(data_quality,'') IN ('clean','real')
"""

SNAPSHOT_FIELDS = (
    "id", "symbol", "direction", "quantity", "entry_price", "entry_time",
    "exit_price", "exit_time", "trade_date", "exit_reason",
    "realized_pnl", "fees_est", "pnl_net", "decision_id", "data_quality", "source_type",
)


def parse_et(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    return dt.astimezone(ET)


def sign_of(direction: str) -> int:
    d = str(direction or "").upper()
    if d == "LONG":
        return 1
    if d == "SHORT":
        return -1
    raise ValueError(f"illegal direction: {direction!r}")


def bar_end_dt(bar: List[Any]) -> datetime:
    """缓存行 b[0]='YYYY-MM-DD HH:MM:SS' 为 bar-END 标签（ET naive）。"""
    return datetime.strptime(str(bar[0]), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)


def bar_label(bar: List[Any]) -> str:
    return str(bar[0])[11:16]


def load_day_bars(symbol: str, day: str) -> List[List[Any]]:
    """只读 per-day 缓存；不补拉、不回退 full/extra 源（§7.3 规则 1）。"""
    path = BARS_DIR / f"{symbol.replace('.', '_')}_{day}.json"
    if not path.exists():
        return []
    bars = json.loads(path.read_text())
    return [b for b in bars if str(b[0])[:10] == day]


def validate_bars(bars: List[List[Any]]) -> Optional[str]:
    """仪器自检（仅 B 臂实际消费的字段）：时间严格递增、open/high/low 正且自洽。

    B 臂消费 bar-END 时间戳（H 决策）、open（H 出场/SL 开盘穿越）、high/low（SL 极值穿越）；
    **不消费 close**（H 出场=下一根 open，SL=open/触线价，A 臂用 DB 实际 exit_price）。
    故 close 越界单独走 close_anomalies() 披露，不作仪器门失败。返回错误描述或 None。
    """
    prev = None
    for b in bars:
        if len(b) < 5:
            return f"short row: {b!r}"
        end = bar_end_dt(b)
        if prev is not None and end <= prev:
            return f"non-monotonic bar ends at {b[0]}"
        prev = end
        o, h, l = (float(b[1]), float(b[2]), float(b[3]))
        if min(o, h, l) <= 0 or h < max(o, l) or l > min(o, h):
            return f"invalid consumed OHLC at {b[0]}"
    return None


def close_anomalies(bars: List[List[Any]]) -> List[List[Any]]:
    """close 越界/非正的 bar（B 臂不消费 close）→ 数据质量披露，非仪器门失败。"""
    out = []
    for b in bars:
        h, l, c = float(b[2]), float(b[3]), float(b[4])
        if c <= 0 or c < l - 1e-9 or c > h + 1e-9:
            out.append(b)
    return out


def entry_alignment(bars: List[List[Any]], entry_dt: datetime,
                    entry_price: float) -> Dict[str, Any]:
    """预注册容差：相邻前/同/后一分钟标签，[low−5bps, high+5bps]。"""
    tol = entry_price * PRICE_TOL_BPS
    detail: Dict[str, Any] = {"exact": [], "within_5bps": []}
    for name, offset in (("prev", -1), ("same", 0), ("next", 1)):
        hhmm = (entry_dt + timedelta(minutes=offset)).strftime("%H:%M")
        bar = next((b for b in bars if bar_label(b) == hhmm), None)
        if bar is None:
            continue
        lo, hi = float(bar[3]), float(bar[2])
        if lo - 1e-9 <= entry_price <= hi + 1e-9:
            detail["exact"].append(name)
        if lo - tol <= entry_price <= hi + tol:
            detail["within_5bps"].append(name)
    detail["ok"] = bool(detail["within_5bps"])
    return detail


def simulate_b_arm(bars: List[List[Any]], entry_dt: datetime, entry_price: float,
                   direction: str, sl: float, slippage: float = SLIPPAGE_MAIN,
                   skip_entry_bar: bool = False) -> Dict[str, Any]:
    """B 臂纯函数路径回放。不接收实际 exit_time —— 禁止在实际出场截断（§7.3 规则 7）。

    返回 status=SETTLED 时带 exit_price/exit_kind(SL|H120)/exit_label/decision_label；
    否则 status=CENSORED_*。入场 bar 双边界由 skip_entry_bar 控制。
    """
    sgn = sign_of(direction)
    out: Dict[str, Any] = {"entry_bar_sl_ambiguous": False, "skip_entry_bar": skip_entry_bar,
                           "slippage": slippage}
    # SL 几何（R2 已验 159/159 正确；此处仪器自检）
    if not (sl > 0) or (sgn == 1 and not sl < entry_price) or (sgn == -1 and not sl > entry_price):
        out["status"] = "CENSORED_SL_INVALID"
        return out
    entry_label = (entry_dt + timedelta(minutes=1)).strftime("%H:%M")
    entry_idx = next((i for i, b in enumerate(bars) if bar_label(b) == entry_label), None)
    if entry_idx is None:
        out["status"] = "CENSORED_MISSING_ENTRY_BAR"
        return out
    target = entry_dt + timedelta(minutes=H_MINUTES)
    decision_idx = next((i for i in range(entry_idx, len(bars))
                         if bar_end_dt(bars[i]) >= target), None)
    if decision_idx is None:
        out["status"] = "CENSORED_EARLY_CLOSE"   # 半日/右缘：不得用 EOD 价替代
        out["h_target"] = target.isoformat()
        out["last_bar"] = bar_label(bars[-1]) if bars else None
        return out
    if decision_idx + 1 >= len(bars):
        out["status"] = "CENSORED_NO_EXIT_BAR"
        return out
    out["decision_label"] = bar_label(bars[decision_idx])
    out["h_target"] = target.isoformat()

    def adverse(raw: float) -> float:
        return raw * (1.0 - slippage) if sgn == 1 else raw * (1.0 + slippage)

    for i in range(entry_idx, decision_idx + 1):
        if i == entry_idx and skip_entry_bar:
            continue                              # 乐观边界：整根跳过入场 bar
        b = bars[i]
        o, h, l = float(b[1]), float(b[2]), float(b[3])
        crossed = (l <= sl) if sgn == 1 else (h >= sl)
        if crossed:
            open_crossed = (o <= sl) if sgn == 1 else (o >= sl)
            raw = o if open_crossed else sl         # 开盘已穿越→开盘价，否则触线价
            out.update(status="SETTLED", exit_kind="SL", exit_label=bar_label(b),
                       exit_price=adverse(raw), exit_raw=raw,
                       sl_open_gap=bool(open_crossed))
            if i == entry_idx:
                out["entry_bar_sl_ambiguous"] = True   # 保守边界命中入场 bar
            return out
        # 同 bar SL 恒先于 H：循环先查 SL，决策 bar 未穿越才轮到 H（收盘成立）
    nxt = bars[decision_idx + 1]
    raw = float(nxt[1])                             # 下一根 bar 开盘价
    out.update(status="SETTLED", exit_kind="H120", exit_label=bar_label(nxt),
               exit_price=adverse(raw), exit_raw=raw, sl_open_gap=False)
    return out


def model_a_fees(qty: float, entry_price: float, exit_price: float, direction: str,
                 entry_time: str, exit_time: str) -> Dict[str, Any]:
    """A 臂费用=落库口径（close_flow:334-352）：trade_date=entry_time[:10]、
    exit_date=now_iso[:10]=exit_time[:10]（now_iso 在 exit_time 提供时=exit_time）。
    R2 A1：本人群 exit_ledger 逐腿证据 0/159 → 单订单回退；禁止券商历史补腿。"""
    return estimate_round_trip(qty, entry_price, exit_price, direction,
                               trade_date=str(entry_time)[:10],
                               exit_date=str(exit_time)[:10])


def model_b_fees(qty: float, entry_price: float, exit_price: float, direction: str,
                 entry_day: str) -> Dict[str, Any]:
    """B 臂同日出场：两日期均=入场 ET 日。"""
    return estimate_round_trip(qty, entry_price, exit_price, direction,
                               trade_date=entry_day, exit_date=entry_day)


def day_cluster_stats(values: List[float], notionals: List[float],
                      days: List[str]) -> Dict[str, Any]:
    """官方判分器同式日聚类：日 bps=日Σ值/日Σ名义×1e4，日等权 mean/sd/se/t/MDE80/CI80。
    日数<2 ⇒ 全部 None（不可算，不写 0）。"""
    agg: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0])
    for v, n, d in zip(values, notionals, days):
        agg[d][0] += v
        agg[d][1] += n
    daily = [v[0] / v[1] * 1e4 for v in agg.values() if v[1] > 0]
    out: Dict[str, Any] = {"n_days": len(daily), "day_clustered_mean_bps": None,
                           "day_clustered_sd_bps": None, "day_clustered_t": None,
                           "mde80_bps": None, "ci80_lower_bps": None,
                           "ci80_upper_bps": None, "ci80_contains_zero": None}
    if len(daily) >= 2:
        mean = statistics.mean(daily)
        sd = statistics.stdev(daily)
        se = sd / math.sqrt(len(daily))
        out["day_clustered_mean_bps"] = round(mean, 4)
        out["day_clustered_sd_bps"] = round(sd, 4)
        if se > 0:
            out["day_clustered_t"] = round(mean / se, 4)
            out["mde80_bps"] = round(MDE80_K * se, 4)
            lo, hi = mean - CI80_K * se, mean + CI80_K * se
            out["ci80_lower_bps"] = round(lo, 4)
            out["ci80_upper_bps"] = round(hi, 4)
            out["ci80_contains_zero"] = bool(lo <= 0.0 <= hi)
    return out


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def classify_verdict(stats: Dict[str, Any], sum_main: float, sum_b0: float,
                     sum_gross: float, sum_opt: float, sum_drop_trade: float,
                     sum_drop_day: float, half1_sum: float, half2_sum: float,
                     b_net_sum: float, b_gross_sum: float) -> Dict[str, Any]:
    """§7.5 解释矩阵（正负同门；任何结果不自动部署）。纯函数，契约测试钉死。"""
    reasons: List[str] = []
    sm = _sign(sum_main)
    if _sign(sum_b0) != sm or _sign(sum_gross) != sm:
        reasons.append("EXECUTION_SENSITIVE")
    if _sign(sum_opt) != sm:
        reasons.append("ORDER_AMBIGUOUS")
    if _sign(sum_drop_trade) != sm or _sign(sum_drop_day) != sm:
        reasons.append("EXTREME_SENSITIVE")
    if _sign(half1_sum) != sm or _sign(half2_sum) != sm:
        reasons.append("HALFWINDOW_SPLIT")
    mean = stats.get("day_clustered_mean_bps")
    mde = stats.get("mde80_bps")
    if mean is None or mde is None or stats.get("ci80_contains_zero") is None:
        reasons.append("UNMEASURABLE_STATS")
    else:
        if stats["ci80_contains_zero"] or abs(mean) <= mde:
            reasons.append("UNDERPOWERED")
        if _sign(mean) != sm:
            reasons.append("WEIGHTING_SPLIT")
    if reasons:
        return {"verdict": "INCONCLUSIVE", "reasons": sorted(set(reasons)),
                "allowed_interpretation": "不得写已证伪/已有效/停止路线；不改生产，不换 H/阈值救参",
                "auto_deploy": False}
    if mean < 0 and stats["ci80_upper_bps"] < 0 and abs(mean) > mde:
        return {"verdict": "PROTECTIVE_CANDIDATE", "reasons": [],
                "allowed_interpretation": "主动栈相对 H120 有保护价值的候选证据；只否决『当前主动栈整体净毁值』这一具体命题；不宣称永久关闭其他退出诊断",
                "auto_deploy": False}
    if mean > 0 and stats["ci80_lower_bps"] > 0 and mean > mde:
        if b_net_sum > 0:
            return {"verdict": "VALUE_DESTRUCTION_CANDIDATE", "reasons": [],
                    "allowed_interpretation": "仅构成『主动退出可能毁值』的候选证据；后续 RFC-213 record-only 前瞻须用户另裁（n≥120/≥20日/CI下界>0/mean>MDE）",
                    "auto_deploy": False}
        sub = "B毛>0但净≤0：弱毛迹象不足覆盖成本" if b_gross_sum > 0 else "B毛/净均≤0"
        return {"verdict": "B_NONPOSITIVE_ABSOLUTE", "reasons": [],
                "allowed_interpretation": f"H120 被动基准自身无正绝对收益（{sub}）；实际主动栈相对它更差；不能据此定位唯一病因，不支持上线 H120",
                "auto_deploy": False}
    return {"verdict": "INCONCLUSIVE", "reasons": ["MATRIX_FALLTHROUGH"],
            "allowed_interpretation": "未落入任何允许分支", "auto_deploy": False}


# ── 人群物化（R2 A2，一次性） ──

def materialize_population() -> Dict[str, Any]:
    if FROZEN_POP_PATH.exists():
        raise SystemExit(f"frozen population already exists (幂等守卫，拒绝覆盖): {FROZEN_POP_PATH}")
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        f"SELECT * FROM trade_records WHERE {POPULATION_WHERE} ORDER BY id")]
    con.close()
    if len(rows) != OFFICIAL_N:
        raise SystemExit(F"FIDELITY_FAIL: population drift n={len(rows)} != {OFFICIAL_N}")
    net = round(sum(float(r["pnl_net"]) for r in rows), 2)
    notional = round(sum(float(r["entry_price"]) * float(r["quantity"]) for r in rows), 2)
    if abs(net - OFFICIAL_NET_USD) > 0.01 or abs(notional - OFFICIAL_NOTIONAL) > 0.01:
        raise SystemExit(f"FIDELITY_FAIL: fingerprint drift net={net} notional={notional}")
    snap = []
    for r in rows:
        meta = json.loads(r["metadata_json"] or "{}")
        item = {k: r[k] for k in SNAPSHOT_FIELDS}
        item["stop_loss"] = float(meta["stop_loss"])
        item["playbook_instruction_id"] = meta.get("playbook_instruction_id")
        snap.append(item)
    payload = {
        "schema": "deb20261204_h120_frozen_population_v1",
        "frozen_at_cst": datetime.now().isoformat(),
        "predicate": " ".join(POPULATION_WHERE.split()),
        "n": len(snap),
        "fingerprint": {"net_usd": net, "notional_usd": notional,
                        "official_net_usd": OFFICIAL_NET_USD,
                        "official_notional_usd": OFFICIAL_NOTIONAL},
        "trades": snap,
    }
    canonical = json.dumps(payload["trades"], sort_keys=True, ensure_ascii=False)
    payload["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    FROZEN_POP_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    return {"frozen": str(FROZEN_POP_PATH), "n": len(snap), "sha256": payload["sha256"]}


def load_frozen_population() -> Dict[str, Any]:
    payload = json.loads(FROZEN_POP_PATH.read_text())
    canonical = json.dumps(payload["trades"], sort_keys=True, ensure_ascii=False)
    if hashlib.sha256(canonical.encode()).hexdigest() != payload["sha256"]:
        raise SystemExit("FIDELITY_FAIL: frozen population sha256 mismatch")
    if payload["n"] != OFFICIAL_N:
        raise SystemExit("FIDELITY_FAIL: frozen population n != 159")
    return payload


def _bps(amount: Optional[float], notional: Optional[float]) -> Optional[float]:
    if amount is None or notional is None or notional <= 0:
        return None
    return round(amount / notional * 1e4, 4)


def run_replay(gate_only: bool, out_path: Path) -> int:
    frozen = load_frozen_population()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    failures: List[str] = []
    identity_failures: List[str] = []
    parity_failures: List[str] = []
    records: List[Dict[str, Any]] = []
    bars_cache: Dict[Tuple[str, str], List[List[Any]]] = {}
    close_anomaly_files: Dict[str, List[List[Any]]] = {}

    for item in frozen["trades"]:
        tid = item["id"]
        row = con.execute("SELECT * FROM trade_records WHERE id=?", (tid,)).fetchone()
        if row is None:
            identity_failures.append(f"id{tid}: missing")
            continue
        row = dict(row)
        # 身份 100% 可解释：核心列与冻结快照逐字一致（metadata 只核 stop_loss/instruction_id）
        for k in SNAPSHOT_FIELDS:
            if row[k] != item[k]:
                identity_failures.append(f"id{tid}: field {k} drift {row[k]!r} != {item[k]!r}")
        meta = json.loads(row["metadata_json"] or "{}")
        sl = float(meta.get("stop_loss") or 0)
        if abs(sl - item["stop_loss"]) > 1e-9:
            identity_failures.append(f"id{tid}: stop_loss drift")
        if meta.get("playbook_instruction_id") != item["playbook_instruction_id"]:
            identity_failures.append(f"id{tid}: instruction_id drift")
        try:
            sgn = sign_of(row["direction"])
        except ValueError as e:
            identity_failures.append(f"id{tid}: {e}")
            continue
        qty = float(row["quantity"])
        entry_price = float(row["entry_price"])
        exit_price = float(row["exit_price"])
        if qty <= 0 or entry_price <= 0 or exit_price <= 0:
            identity_failures.append(f"id{tid}: illegal qty/price")
            continue
        entry_dt = parse_et(row["entry_time"])
        exit_dt = parse_et(row["exit_time"])
        if str(entry_dt.utcoffset()) not in ("-1 day, 19:00:00", "-1 day, 20:00:00"):
            identity_failures.append(f"id{tid}: unexplained entry offset {entry_dt.utcoffset()}")
        if row["entry_time"][:10] != row["trade_date"]:
            identity_failures.append(f"id{tid}: entry_time[:10] != trade_date")
        day = entry_dt.date().isoformat()

        # A 臂：重建 gross + 模型费（落库口径日期），parity 门
        gross_a = sgn * (exit_price - entry_price) * qty
        rt_a = model_a_fees(qty, entry_price, exit_price, row["direction"],
                            row["entry_time"], row["exit_time"])
        fees_a = round(rt_a["total"], 2)          # 落库惯例 round(total,2)，两侧对称
        net_a = gross_a - fees_a
        fee_err = abs(fees_a - float(row["fees_est"]))
        gross_err = abs(gross_a - float(row["realized_pnl"]))
        if fee_err > PARITY_TOL_USD:
            parity_failures.append(f"id{tid}: fee parity {fee_err:.4f} > {PARITY_TOL_USD}")
        if gross_err > PARITY_TOL_USD:
            parity_failures.append(f"id{tid}: gross parity {gross_err:.4f} > {PARITY_TOL_USD}")

        # B 臂：per-day 缓存 + 三变体（主 3bps / 0bps / 乐观入场 bar）
        key = (row["symbol"], day)
        if key not in bars_cache:
            bars_cache[key] = load_day_bars(*key)
        bars = bars_cache[key]
        rec: Dict[str, Any] = {
            "id": tid, "symbol": row["symbol"], "direction": row["direction"],
            "quantity": qty, "entry_price": entry_price, "entry_time": row["entry_time"],
            "exit_time": row["exit_time"], "trade_date": row["trade_date"],
            "exit_reason_actual": row["exit_reason"], "stop_loss": sl,
            "notional": entry_price * qty,
            "gross_a": gross_a, "fees_a": fees_a, "net_a": net_a,
            "fees_est_booked": float(row["fees_est"]), "pnl_net_booked": float(row["pnl_net"]),
            "realized_pnl_booked": float(row["realized_pnl"]),
            "fee_parity_err": round(fee_err, 6), "gross_parity_err": round(gross_err, 6),
            "net_vs_booked_err": round(abs(net_a - float(row["pnl_net"])), 6),
            "overnight_actual": exit_dt.date().isoformat() != day,
            "entry_alignment": None, "b_variants": {},
        }
        if not bars:
            rec["b_status"] = "CENSORED_MISSING_DAY"
            records.append(rec)
            continue
        bars_err = validate_bars(bars)
        if bars_err:
            failures.append(f"id{tid}: bars instrument {bars_err}")
            rec["b_status"] = "FIDELITY_FAIL_BARS"
            records.append(rec)
            continue
        ca = close_anomalies(bars)
        if ca:
            close_anomaly_files[f"{row['symbol']}_{day}"] = ca
        align = entry_alignment(bars, entry_dt, entry_price)
        rec["entry_alignment"] = align
        if not align["ok"]:
            rec["b_status"] = "CENSORED_PRICE_MISMATCH"
            records.append(rec)
            continue
        variants = {}
        for name, slip, skip in (("main_3bps", SLIPPAGE_MAIN, False),
                                 ("b0_0bps", 0.0, False),
                                 ("opt_skip_entry_3bps", SLIPPAGE_MAIN, True)):
            sim = simulate_b_arm(bars, entry_dt, entry_price, row["direction"], sl,
                                 slippage=slip, skip_entry_bar=skip)
            if sim["status"] == "SETTLED":
                rt_b = model_b_fees(qty, entry_price, sim["exit_price"], row["direction"], day)
                fees_b = round(rt_b["total"], 2)
                gross_b = sgn * (sim["exit_price"] - entry_price) * qty
                sim.update(gross_b=gross_b, fees_b=fees_b, net_b=gross_b - fees_b)
            variants[name] = sim
        rec["b_variants"] = variants
        rec["b_status"] = variants["main_3bps"]["status"]
        # 三变体可结算性必须一致（删失条件与变体无关）
        if len({v["status"] for v in variants.values()}) != 1:
            failures.append(f"id{tid}: variant status divergence")
        records.append(rec)
    con.close()

    if identity_failures:
        failures.extend(identity_failures)
    if parity_failures:
        failures.extend(parity_failures)

    censored = Counter(r["b_status"] for r in records if r["b_status"] != "SETTLED")
    paired = [r for r in records if r["b_status"] == "SETTLED"]
    coverage = len(paired) / OFFICIAL_N
    gate = {
        "identity_ok": not identity_failures,
        "identity_failures": identity_failures,
        "fee_gross_parity_ok": not parity_failures,
        "parity_failures": parity_failures,
        "bars_instrument_ok": not [f for f in failures if "bars instrument" in f or "divergence" in f],
        "coverage_paired_n": len(paired),
        "coverage_pct": round(coverage * 100, 4),
        "coverage_gate_ok": coverage >= COVERAGE_MIN,
        "censored_classes": dict(censored),
        "contract_tests": "先跑 pytest tests/test_h120_passive_benchmark_replay.py（仪器门组成部分，见 DEB §13 凭据）",
    }
    gate["pass"] = (gate["identity_ok"] and gate["fee_gross_parity_ok"]
                    and gate["bars_instrument_ok"] and gate["coverage_gate_ok"] and not failures)

    result: Dict[str, Any] = {
        "schema": "deb20261204_h120_passive_benchmark_replay_v1",
        "protocol": "DEB-20261204 §7 (R1 修订 + R2 A1/A2 澄清)",
        "generated_at_cst": datetime.now().isoformat(),
        "frozen_population_sha256": frozen["sha256"],
        "mode": "gate-only" if gate_only else "full",
        "gate": gate,
        "censored_trades": [
            {"id": r["id"], "symbol": r["symbol"], "class": r["b_status"],
             "entry_time": r["entry_time"],
             "detail": r["b_variants"].get("main_3bps", {})}
            for r in records if r["b_status"] != "SETTLED"],
        "data_quality": {
            "close_anomalies_not_consumed_by_b_arm": {
                k: [{"bar": b[0], "open": b[1], "high": b[2], "low": b[3], "close": b[4]}
                    for b in v]
                for k, v in close_anomaly_files.items()},
            "note": "B 臂不消费 close（H 出场=下一根 open，SL=open/极值，A 用 DB 实际价）；"
                    "close 越界仅披露，消费字段 o/h/l+时间戳全 159 文件 0 缺陷。",
        },
        "disclosures": [
            "R2 A1: 11月出场逐腿台账证据 0/159 → model(A) 单订单回退=落库口径；若存在真实两单出场，A 费少计 → Δ=B−A 保守于 B。证据源仅限 ledger，未用券商历史补腿。",
            "A 实际成交价不重复扣滑点；B 加 3bps 不利滑点 —— 有意非对称保守，不宣称两边执行完全同质。",
            "H 决策 bar 按 DEB『首个 end≥entry+120m』ceil 语义；可行性审计 +121 对整分入场差一根（本人群仅 TSM id1962 13:46:00，决策 15:46/出场 15:47，两 bar 均覆盖）。",
            "费用两侧对称 round(total,2)（落库惯例）；落库 fees_est/pnl_net 仅外部对账。",
            "A 隔夜 SHORT 的实际借券成本未入 fees_est/模型费（B 不跨日=0）→ A 净偏高、Δ 保守于 B；单列边界。",
            "分钟级市场/宇宙基准不可得 → UNMEASURABLE；禁 SPY 事后替代。",
            "§7.6: ΣΔ$ 为事件研究口径（固定 qty、逐笔独立），非组合净值；不模拟并发/购买力/挤出。",
            "1m 缓存非 tick/quote 级真值；未做第二行情源对账。",
        ],
    }
    if not gate["pass"]:
        result["verdict"] = {"verdict": "FIDELITY_FAIL", "failures": failures}
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        print(json.dumps({"verdict": "FIDELITY_FAIL", "gate": gate,
                          "failures": failures[:20]}, ensure_ascii=False, indent=1))
        return 1
    if gate_only:
        result["note"] = "仪器门通过；未读 Δ（--gate-only）。"
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        print(json.dumps({"gate": "PASS", "coverage_pct": gate["coverage_pct"],
                          "paired_n": gate["coverage_paired_n"],
                          "censored_classes": gate["censored_classes"]},
                         ensure_ascii=False, indent=1))
        return 0

    # ── 过门后才读 Δ（A∩B 同一可评估子集） ──
    for r in paired:
        m = r["b_variants"]["main_3bps"]
        b0 = r["b_variants"]["b0_0bps"]
        opt = r["b_variants"]["opt_skip_entry_3bps"]
        r["delta_net"] = m["net_b"] - r["net_a"]
        r["delta_gross"] = m["gross_b"] - r["gross_a"]
        r["delta_b0"] = b0["net_b"] - r["net_a"]
        r["delta_opt"] = opt["net_b"] - r["net_a"]
        r["b_exit_kind"] = m["exit_kind"]
        r["b_exit_label"] = m["exit_label"]
        r["entry_bar_sl_ambiguous"] = m["entry_bar_sl_ambiguous"]

    days = [r["trade_date"] for r in paired]
    nots = [r["notional"] for r in paired]
    d_net = [r["delta_net"] for r in paired]
    stats = day_cluster_stats(d_net, nots, days)
    sum_main = sum(d_net)
    sum_b0 = sum(r["delta_b0"] for r in paired)
    sum_gross = sum(r["delta_gross"] for r in paired)
    sum_opt = sum(r["delta_opt"] for r in paired)
    # 剔极值：最大 |Δ$| 单笔；最大 |日ΣΔ| 单日
    worst_trade = max(paired, key=lambda r: abs(r["delta_net"]))
    sum_drop_trade = sum_main - worst_trade["delta_net"]
    day_sums: Dict[str, float] = defaultdict(float)
    for r in paired:
        day_sums[r["trade_date"]] += r["delta_net"]
    worst_day = max(day_sums, key=lambda d: abs(day_sums[d]))
    sum_drop_day = sum_main - day_sums[worst_day]
    half1 = sum(r["delta_net"] for r in paired if r["trade_date"] <= "2026-11-15")
    half2 = sum(r["delta_net"] for r in paired if r["trade_date"] >= "2026-11-16")
    pre = sum(r["delta_net"] for r in paired if r["trade_date"] <= "2026-11-16")
    post = sum(r["delta_net"] for r in paired if r["trade_date"] >= "2026-11-17")
    notional = sum(nots)
    gross_a_sum = sum(r["gross_a"] for r in paired)
    fees_a_sum = sum(r["fees_a"] for r in paired)
    net_a_sum = sum(r["net_a"] for r in paired)
    gross_b_sum = sum(r["b_variants"]["main_3bps"]["gross_b"] for r in paired)
    fees_b_sum = sum(r["b_variants"]["main_3bps"]["fees_b"] for r in paired)
    net_b_sum = sum(r["b_variants"]["main_3bps"]["net_b"] for r in paired)

    def stratum(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not rows:
            return {"n": 0}
        s = sum(r["delta_net"] for r in rows)
        st = day_cluster_stats([r["delta_net"] for r in rows],
                               [r["notional"] for r in rows],
                               [r["trade_date"] for r in rows])
        return {"n": len(rows), "sum_delta_usd": round(s, 2),
                "day_mean_bps": st["day_clustered_mean_bps"], "n_days": st["n_days"]}

    migration = Counter((r["exit_reason_actual"], r["b_exit_kind"]) for r in paired)
    verdict = classify_verdict(stats, sum_main, sum_b0, sum_gross, sum_opt,
                               sum_drop_trade, sum_drop_day, half1, half2,
                               net_b_sum, gross_b_sum)
    result.update({
        "paired_n": len(paired),
        "primary": {
            "sum_delta_net_usd": round(sum_main, 2),
            "sum_delta_gross_usd": round(sum_gross, 2),
            "sum_delta_b0_usd": round(sum_b0, 2),
            "sum_delta_opt_usd": round(sum_opt, 2),
            "delta_net_bps_notional_weighted": _bps(sum_main, notional),
            "day_cluster": stats,
            "drop_worst_trade": {"id": worst_trade["id"], "delta_usd": round(worst_trade["delta_net"], 2),
                                 "sum_after_drop_usd": round(sum_drop_trade, 2)},
            "drop_worst_day": {"day": worst_day, "day_sum_usd": round(day_sums[worst_day], 2),
                               "sum_after_drop_usd": round(sum_drop_day, 2)},
        },
        "absolute_arms_on_paired_subset": {
            "notional": round(notional, 2),
            "A_actual": {"gross": round(gross_a_sum, 2), "fees": round(fees_a_sum, 2),
                         "net": round(net_a_sum, 2), "gross_bps": _bps(gross_a_sum, notional),
                         "fee_bps": _bps(fees_a_sum, notional), "net_bps": _bps(net_a_sum, notional),
                         "booked_pnl_net_sum": round(sum(r["pnl_net_booked"] for r in paired), 2)},
            "B_h120_main": {"gross": round(gross_b_sum, 2), "fees": round(fees_b_sum, 2),
                            "net": round(net_b_sum, 2), "gross_bps": _bps(gross_b_sum, notional),
                            "fee_bps": _bps(fees_b_sum, notional), "net_bps": _bps(net_b_sum, notional)},
        },
        "strata": {
            "half1_nov01_15": stratum([r for r in paired if r["trade_date"] <= "2026-11-15"]),
            "half2_nov16_30": stratum([r for r in paired if r["trade_date"] >= "2026-11-16"]),
            "pre_through_nov16": stratum([r for r in paired if r["trade_date"] <= "2026-11-16"]),
            "post_from_nov17": stratum([r for r in paired if r["trade_date"] >= "2026-11-17"]),
            "long": stratum([r for r in paired if r["direction"] == "LONG"]),
            "short": stratum([r for r in paired if r["direction"] == "SHORT"]),
            "intraday_actual": stratum([r for r in paired if not r["overnight_actual"]]),
            "overnight_actual": stratum([r for r in paired if r["overnight_actual"]]),
        },
        "distribution_shift": {
            "winner_to_loser": [{"id": r["id"], "net_a": round(r["net_a"], 2),
                                 "net_b": round(r["b_variants"]["main_3bps"]["net_b"], 2)}
                                for r in paired
                                if r["net_a"] > 0 and r["b_variants"]["main_3bps"]["net_b"] < 0],
            "loser_repaired": [{"id": r["id"], "net_a": round(r["net_a"], 2),
                                "net_b": round(r["b_variants"]["main_3bps"]["net_b"], 2)}
                               for r in paired
                               if r["net_a"] < 0 and r["b_variants"]["main_3bps"]["net_b"] > 0],
            "left_tail": {"a_n_below_minus100": sum(r["net_a"] < -100 for r in paired),
                          "b_n_below_minus100": sum(r["b_variants"]["main_3bps"]["net_b"] < -100 for r in paired),
                          "a_min": round(min(r["net_a"] for r in paired), 2),
                          "b_min": round(min(r["b_variants"]["main_3bps"]["net_b"] for r in paired), 2),
                          "a_worst5_sum": round(sum(sorted(r["net_a"] for r in paired)[:5]), 2),
                          "b_worst5_sum": round(sum(sorted(r["b_variants"]["main_3bps"]["net_b"] for r in paired)[:5]), 2)},
            "right_tail": {"a_n_above_plus50": sum(r["net_a"] > 50 for r in paired),
                           "b_n_above_plus50": sum(r["b_variants"]["main_3bps"]["net_b"] > 50 for r in paired),
                           "a_max": round(max(r["net_a"] for r in paired), 2),
                           "b_max": round(max(r["b_variants"]["main_3bps"]["net_b"] for r in paired), 2),
                           "a_top5_sum": round(sum(sorted((r["net_a"] for r in paired), reverse=True)[:5]), 2),
                           "b_top5_sum": round(sum(sorted((r["b_variants"]["main_3bps"]["net_b"] for r in paired), reverse=True)[:5]), 2)},
            "exit_reason_migration": {f"{a} -> B_{b}": n for (a, b), n in sorted(migration.items())},
            "entry_bar_sl_ambiguous_n": sum(r["entry_bar_sl_ambiguous"] for r in paired),
            "b_exit_kind_counts": dict(Counter(r["b_exit_kind"] for r in paired)),
        },
        "market_proxy": "UNMEASURABLE（分钟市场代理不可得；禁 SPY 事后替代）",
        "verdict": verdict,
        "per_trade": [
            {k: r[k] for k in ("id", "symbol", "direction", "quantity", "entry_price",
                               "entry_time", "trade_date", "exit_reason_actual", "stop_loss",
                               "notional", "gross_a", "fees_a", "net_a",
                               "fees_est_booked", "pnl_net_booked",
                               "fee_parity_err", "gross_parity_err", "net_vs_booked_err",
                               "overnight_actual", "entry_alignment", "b_status",
                               "delta_net", "delta_gross", "delta_b0", "delta_opt",
                               "b_exit_kind", "b_exit_label", "entry_bar_sl_ambiguous")}
            | {"b_main": r["b_variants"]["main_3bps"],
               "b0": r["b_variants"]["b0_0bps"],
               "opt": r["b_variants"]["opt_skip_entry_3bps"]}
            for r in paired
        ],
    })
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({
        "gate": "PASS", "paired_n": len(paired), "coverage_pct": gate["coverage_pct"],
        "censored_classes": gate["censored_classes"],
        "sum_delta_net_usd": result["primary"]["sum_delta_net_usd"],
        "delta_net_bps": result["primary"]["delta_net_bps_notional_weighted"],
        "day_cluster": stats,
        "A_net": result["absolute_arms_on_paired_subset"]["A_actual"]["net"],
        "B_net": result["absolute_arms_on_paired_subset"]["B_h120_main"]["net"],
        "sensitivity_sums": {"b0": round(sum_b0, 2), "gross": round(sum_gross, 2),
                             "opt": round(sum_opt, 2), "drop_trade": round(sum_drop_trade, 2),
                             "drop_day": round(sum_drop_day, 2),
                             "half1": round(half1, 2), "half2": round(half2, 2)},
        "verdict": verdict, "out": str(out_path),
    }, ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--materialize-population", action="store_true",
                    help="一次性物化冻结 159 人群（R2 A2；已存在则拒绝覆盖）")
    ap.add_argument("--gate-only", action="store_true", help="只跑仪器门＋覆盖，不读 Δ")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if args.materialize_population:
        print(json.dumps(materialize_population(), ensure_ascii=False, indent=1))
        return 0
    if args.out.exists():
        raise SystemExit(f"输出已存在（幂等守卫，拒绝覆盖）: {args.out}")
    return run_replay(args.gate_only, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
