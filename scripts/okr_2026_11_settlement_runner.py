#!/opt/ftseek/FTSeek-US/venv/bin/python3
# -*- coding: utf-8 -*-
"""DEB-20261129 §35 — KR1 11-30 官方结算守卫式 runner（只读判分＋显式冻结产物）。

为什么要有这个文件（§34 实证两个陷阱）：
  · 陷阱A（时点）：11-30 22:30 CST ＝ 09:30 ET 周一开盘那一刻，此刻跑「官方结算」
    会周一 0 笔入库却冒充官方；
  · 陷阱B（漂移）：trade_records 入场创建/平仓更新、取数无上界 ⇒ 官方读数重跑即变，
    必须是**带运行时刻的冻结产物**，不是可重跑查询。
  · §34.8：官方结算无 cron／无指定执行人。本 runner 把 §34.4 runbook 钉成机器门，
    供获批窗口（用户 2026-11-29「同意，确认，继续」＝12-01 周二 09:10–09:30 CST）
    内的执行人一键复核/冻结，**不挂 cron**（挂 cron＝变异须另批）。

门（fail-close，全部只读判定）：
  G1 时间硬底：now_et ≥ 结算日 16:00 ET（周一 RTH 收盘）。**不可用 ack 绕过**——
     收盘前任何「官方」都是陷阱A。
  G1b 安全带：[结算日 20:05 ET, 次日 08:00 ET)（EXT 出场闸结束 crontab:315 之后、
     周二盘前入场 ~08:40 ET 之前）。带外须 --ack-window-caveat（记录在案，降级可免）。
     用户精确批准槽 09:10–09:30 CST 落在带内；带内但槽外只记 caveat 不降级
     （实质条件由 G2/污染门客观核验）。
  G2 周一活动证据（软门）：结算日已平笔数>0 或 结算日入场笔数>0 或
     data/da_checkpoint/2026-11-30 存在；三者皆无须 --ack-no-monday-activity
     （周一真可能零交易，ack＝执行人 attestation，记录在案）。
  G2b 次日污染（硬门）：trade_date=2026-12-01 的 PLAYBOOK_SIM 行 >0 ⇒ 永远 PREVIEW。
     取数无上界，12-01 行会混入「11-30 官方」⇒ 客观可验的污染，**不可 ack 绕过**。
  G3 冻结：目标产物已存在 ⇒ rc4 拒绝（绝不覆盖）；--version N≥2 ⇒ …_official_vN.json。
     PREVIEW 产物默认名带 preview＋时刻，**永不占用 official 名**；显式 --out 指向
     official 名而 label=PREVIEW ⇒ rc4。
  G4 漂移：判分前后各取一次主口径行集，指纹 (n, Σ净额) 不一致 ⇒ rc5 不写。
     读库/判分/注册表加载失败 ⇒ rc2 fail-close（绝不以 0 笔冒充）。

标签：OFFICIAL / PREVIEW_NOT_OFFICIAL。默认 **check-only 零写入**；--write 才冻结。
rc：0＝OFFICIAL 就绪/已冻结；2＝读失败 fail-close；3＝PREVIEW（门未过且无 ack）；
    4＝冻结拒绝；5＝漂移。

口径（量纲，承 scripts/okr_2026_11_scoring.py，判分本体零改动）：
  · 金额 USD；bps＝金额/名义额×1e4；名义额＝entry_price×quantity；
  · mfe_pct 百分数（A11 死单 <0.3）；日等权 CI80/MDE80 描述日均值，非名义加权严格区间；
  · fees_est＝模型估计（fees_source='est'），非逐笔对账；
  · KR4 curated 块**只报事实不定性**（超编算违规还是 staged 过渡态＝用户裁决，承 §34.6）；
    DORMANT 是 curated 覆盖层（写方调用点条件门⇒sim 永不写），不是注册表字段；core7≠KEEP5。

三件凭据（§34.4）：运行时刻 CST/UTC ＋ KR1 DA n ＋ Σ净额，落产物 credentials 块，
执行人须再抄进 DEB/handoff。

回滚：删本文件＋对应测试即可。零交易行为、零退出参数、零四锁、不写生产库、
不被服务 import（无需重启）；唯一写面＝--write 显式研究报告（data/reports/）。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]

# ── 常量：结算日钉死（改这里＝改结算口径＝须先落档＋用户裁） ──
SETTLEMENT_DATE = "2026-11-30"
NEXT_TRADING_DATE = "2026-12-01"
LABEL_OFFICIAL = "OFFICIAL"
LABEL_PREVIEW = "PREVIEW_NOT_OFFICIAL"

ET = ZoneInfo("America/New_York")
CST = ZoneInfo("Asia/Shanghai")

# 用户批准（2026-11-29「同意，确认，继续」）：12-01 周二 09:10–09:30 CST。
APPROVED_SLOT_CST = ("2026-12-01T09:10:00+08:00", "2026-12-01T09:30:00+08:00")
# G1 硬底＝周一 RTH 收盘 16:00 ET；安全带＝EXT 出场闸结束 20:05 ET → 次日 08:00 ET。
RTH_CLOSE_ET = datetime(2026, 11, 30, 16, 0, tzinfo=ET)
BAND_START_ET = datetime(2026, 11, 30, 20, 5, tzinfo=ET)
BAND_END_ET = datetime(2026, 12, 1, 8, 0, tzinfo=ET)

DEFAULT_DB = ROOT / "data" / "ftseek_us.db"
REPORTS_DIR = ROOT / "data" / "reports"
OFFICIAL_STEM = "okr_2026_11_settlement_1130_official"
CHECKPOINT_DIR = ROOT / "data" / "da_checkpoint" / SETTLEMENT_DATE

# KR4 curated 覆盖层（§12.7/§34.6 同口径）：DORMANT 非注册表字段。
DORMANT_IDS = frozenset({
    "broker_capacity_shadow", "broker_stop_drift_shadow", "exit_intent_reaper_shadow",
})
KEEP5 = ["da_frequency_cap_pivot_shadow", "fee_gate_shadow", "execution_tca_spread_shadow",
         "risk_size_tier_forward", "budget_p3_sizing"]
OVER5 = ["entry_confirm_forward", "be_half_at_arm_d", "s1_short_after_open",
         "thesis_management_shadow", "exit_session_window"]
CORE7 = ["da_frequency_cap_pivot_shadow", "risk_size_tier_shadow", "budget_p3_sizing",
         "fee_gate_shadow", "execution_tca_spread_shadow", "entry_confirm_forward",
         "be_half_at_arm_d"]


class FreezeError(Exception):
    """G3：产物名冲突/preview 占用 official 名。"""


# ── 纯函数门（可单测钉死，不碰 DB/时钟） ─────────────────────────────────────


def time_gates(now_et: datetime) -> Dict[str, bool]:
    """G1/G1b。now_et 必须带 ET 时区（调用方负责换算）。"""
    slot_start = datetime.fromisoformat(APPROVED_SLOT_CST[0]).astimezone(ET)
    slot_end = datetime.fromisoformat(APPROVED_SLOT_CST[1]).astimezone(ET)
    return {
        "time_floor_ok": now_et >= RTH_CLOSE_ET,
        "band_ok": BAND_START_ET <= now_et < BAND_END_ET,
        "in_approved_slot_cst": slot_start <= now_et < slot_end,
    }


def monday_evidence_ok(pre: Dict[str, Any]) -> bool:
    """G2 软门：任一客观证据即可。"""
    return bool(pre.get("settled_on_date_n", 0) > 0
                or pre.get("entries_on_date_n", 0) > 0
                or pre.get("checkpoint_dir_exists"))


def decide_label(now_et: datetime, pre: Dict[str, Any],
                 ack_window: bool, ack_no_monday: bool) -> Tuple[str, Dict[str, Any], List[str]]:
    """标签判定。硬门（时间底/次日污染）不可 ack；软门 ack 须留 caveat。"""
    tg = time_gates(now_et)
    evidence = monday_evidence_ok(pre)
    contamination = pre.get("next_day_entries_n", 0) > 0
    gates = {
        **tg,
        "monday_evidence_ok": evidence,
        "no_next_day_contamination": not contamination,
        "ack_window_caveat": bool(ack_window),
        "ack_no_monday_activity": bool(ack_no_monday),
    }
    caveats: List[str] = []
    official = (tg["time_floor_ok"] and not contamination
                and (tg["band_ok"] or ack_window)
                and (evidence or ack_no_monday))
    if not tg["time_floor_ok"]:
        caveats.append("G1 硬底未过：now_et < 结算日 16:00 ET（周一未收盘）⇒ 只能 PREVIEW（陷阱A）")
    if contamination:
        caveats.append(f"G2b 硬门：trade_date={NEXT_TRADING_DATE} 已有 PLAYBOOK_SIM 行 "
                       f"{pre.get('next_day_entries_n')} 笔 ⇒ 取数无上界会混入官方读数，只能 PREVIEW")
    if not tg["band_ok"]:
        if ack_window:
            caveats.append("G1b 带外运行（--ack-window-caveat 已记录）：不在 [20:05 ET, 次日 08:00 ET) "
                           "安全带内，执行人须自行确认周一 EXT 出场已落库/周二盘前未入场")
        else:
            caveats.append("G1b 安全带未过且无 --ack-window-caveat ⇒ PREVIEW")
    if not evidence:
        if ack_no_monday:
            caveats.append("G2 周一零活动证据（--ack-no-monday-activity 已记录）：执行人 attestation "
                           "周一确无交易/落库，n 不含结算日自身交易属真实状态")
        else:
            caveats.append("G2 无周一活动证据且无 --ack-no-monday-activity ⇒ PREVIEW")
    if official and not tg["in_approved_slot_cst"]:
        caveats.append("运行时刻在安全带内但不在用户精确批准槽 09:10–09:30 CST "
                       "（实质条件已由 G2/G2b 客观核验；偏差记录在案）")
    return (LABEL_OFFICIAL if official else LABEL_PREVIEW), gates, caveats


def rows_fingerprint(rows: Sequence[Dict[str, Any]], net_getter) -> Optional[Tuple[int, float]]:
    """G4 指纹＝(n, Σ净额 USD)。任一行净额不可算 ⇒ None（fail-close，不以 0 冒充）。"""
    total = 0.0
    for row in rows:
        net = net_getter(row)
        if net is None:
            return None
        total += net
    return len(rows), round(total, 2)


def resolve_out_path(label: str, version: int, explicit_out: Optional[str],
                     now_et: datetime) -> Path:
    """G3 命名。OFFICIAL 默认名冻结槽；PREVIEW 永不占用 official 名。"""
    if explicit_out:
        out = Path(explicit_out)
        if label == LABEL_PREVIEW and out.name.startswith(OFFICIAL_STEM):
            raise FreezeError(f"PREVIEW 产物不得占用 official 名: {out}")
        return out
    if label == LABEL_OFFICIAL:
        suffix = f"_v{version}" if version >= 2 else ""
        return REPORTS_DIR / f"{OFFICIAL_STEM}{suffix}.json"
    stamp = now_et.strftime("%Y%m%dT%H%M%SET")
    return REPORTS_DIR / f"okr_2026_11_settlement_1130_preview_{stamp}.json"


def kr4_classify(sid: str, status_value: str, nar: str) -> str:
    """curated 分桶（§12.7/§34.6 同口径）。nar=no_adjudication_reason。"""
    if (nar or "").startswith("PERMANENT_MEASURE"):
        return "PERM"
    if sid in DORMANT_IDS:
        return "DORMANT"
    if nar:
        return "OTHER_HOLD"
    return "EXPERIMENT"


def kr4_curated_block(registry: Sequence[Any]) -> Dict[str, Any]:
    """KR4 curated 盘点（只报事实，合规定性属用户裁决）。registry＝注册表对象序列。"""
    def st(s: Any) -> str:
        return s.status.value if hasattr(s.status, "value") else str(s.status)

    status_counts: Dict[str, int] = {}
    for s in registry:
        status_counts[st(s)] = status_counts.get(st(s), 0) + 1
    live = [s for s in registry if st(s) in ("OBSERVING", "READY_TO_EVALUATE")]
    buckets: Dict[str, int] = {}
    other_hold_reasons: Dict[str, int] = {}
    for s in live:
        nar = s.no_adjudication_reason or ""
        bucket = kr4_classify(s.id, st(s), nar)
        buckets[bucket] = buckets.get(bucket, 0) + 1
        if bucket == "OTHER_HOLD":
            key = nar.split(":")[0]
            other_hold_reasons[key] = other_hold_reasons.get(key, 0) + 1
    by_id = {s.id: s for s in registry}

    def membership(names: Sequence[str]) -> Tuple[List[Dict[str, Any]], int]:
        items, in_exp = [], 0
        for name in names:
            s = by_id.get(name)
            if s is None:
                items.append({"id": name, "status": "MISSING", "bucket": None,
                              "in_experiment": False})
                continue
            bucket = kr4_classify(s.id, st(s), s.no_adjudication_reason or "")
            hit = st(s) == "OBSERVING" and bucket == "EXPERIMENT"
            in_exp += int(hit)
            items.append({"id": name, "status": st(s), "bucket": bucket,
                          "in_experiment": hit})
        return items, in_exp

    keep5_items, keep5_n = membership(KEEP5)
    over5_items, over5_n = membership(OVER5)
    core7_items, _ = membership(CORE7)
    return {
        "caliber_note": ("curated 覆盖层口径（§12.7/§34.6）：DORMANT＝写方调用点条件门⇒sim 永不写，"
                         "非注册表字段；core7≠KEEP5 成员不可混称；「超编待路由」算违规还是"
                         "已批 staged 过渡态＝用户裁决，本块只报事实不定性"),
        "total": len(registry),
        "status_counts": status_counts,
        "live_n": len(live),
        "live_buckets": buckets,
        "other_hold_reasons": other_hold_reasons,
        "keep5": keep5_items,
        "keep5_in_experiment_n": keep5_n,
        "over5": over5_items,
        "over5_in_experiment_n": over5_n,
        "keep5_plus_over5_in_experiment_n": keep5_n + over5_n,
        "exceeds_parallel_5": (keep5_n + over5_n) > 5,
        "experiment_total_n": buckets.get("EXPERIMENT", 0),
        "core7_membership_only": core7_items,
    }


def credentials_block(scorer_block: Dict[str, Any], run_at: datetime,
                      fp_before: Tuple[int, float], fp_after: Tuple[int, float],
                      git_head: Optional[str]) -> Dict[str, Any]:
    """三件凭据（§34.4）：运行时刻 CST/UTC ＋ n ＋ Σ净额（USD），附 bps/指纹/git_head。"""
    primary = (scorer_block.get("kr1") or {}).get("primary") or {}
    return {
        "run_at_cst": run_at.astimezone(CST).isoformat(timespec="seconds"),
        "run_at_utc": run_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "run_at_et": run_at.astimezone(ET).isoformat(timespec="seconds"),
        "kr1_da_n": primary.get("n"),
        "kr1_da_net_usd": primary.get("net"),
        "kr1_da_net_bps": primary.get("net_bps"),
        "rows_fingerprint_before": list(fp_before),
        "rows_fingerprint_after": list(fp_after),
        "git_head": git_head,
    }


# ── 只读 IO ─────────────────────────────────────────────────────────────────

_SCORER = None
_REGISTRY_CACHE = None


def _load_scorer():
    """importlib 加载判分本体（纯函数模块，零副作用）；判分逻辑零改动复用。"""
    global _SCORER
    if _SCORER is None:
        spec = importlib.util.spec_from_file_location(
            "okr_2026_11_scoring_runner", ROOT / "scripts" / "okr_2026_11_scoring.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _SCORER = mod
    return _SCORER


def _load_registry() -> Sequence[Any]:
    """只读加载 shadow_registry（data 模块）；失败上抛由 main fail-close rc2。"""
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is None:
        spec = importlib.util.spec_from_file_location(
            "shadow_registry_settlement_runner", ROOT / "app" / "playbook" / "shadow_registry.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _REGISTRY_CACHE = mod.REGISTRY
    return _REGISTRY_CACHE


def _git_head() -> Optional[str]:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None


def read_preconditions(db_path: Path) -> Dict[str, Any]:
    """G2/G2b 客观证据（全程 mode=ro）。读失败上抛 ⇒ main rc2。"""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        settled = conn.execute(
            "SELECT COUNT(*) FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND trade_date=? AND exit_price>0 "
            "AND COALESCE(pnl_net, realized_pnl) IS NOT NULL", (SETTLEMENT_DATE,)).fetchone()[0]
        entries = conn.execute(
            "SELECT COUNT(*) FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND trade_date=?", (SETTLEMENT_DATE,)).fetchone()[0]
        next_day = conn.execute(
            "SELECT COUNT(*) FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND trade_date=?", (NEXT_TRADING_DATE,)).fetchone()[0]
    finally:
        conn.close()
    return {
        "settled_on_date_n": int(settled),
        "entries_on_date_n": int(entries),
        "next_day_entries_n": int(next_day),
        "checkpoint_dir_exists": CHECKPOINT_DIR.is_dir(),
        "checkpoint_dir": str(CHECKPOINT_DIR),
        "db_mtime": db_path.stat().st_mtime,
    }


# ── 主流程 ──────────────────────────────────────────────────────────────────


def main(argv: Optional[Sequence[str]] = None, now_et: Optional[datetime] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--write", action="store_true",
                        help="显式冻结产物（默认 check-only 零写入）")
    parser.add_argument("--out", default=None, help="显式产物路径（默认按 label/version 命名）")
    parser.add_argument("--version", type=int, default=1,
                        help="N≥2 ⇒ …_official_vN.json（绝不覆盖既有产物）")
    parser.add_argument("--ack-window-caveat", action="store_true",
                        help="安全带外运行 attestation（记录在案；硬底/污染门不可绕）")
    parser.add_argument("--ack-no-monday-activity", action="store_true",
                        help="周一零活动 attestation（记录在案）")
    parser.add_argument("--json", action="store_true", help="check-only 输出完整 JSON")
    args = parser.parse_args(argv)
    if args.version < 1:
        print("[settlement-runner] --version 须 ≥1")
        return 2

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"[settlement-runner] DB 不存在: {db_path} (fail-close rc2)")
        return 2
    if now_et is None:
        now_et = datetime.now(timezone.utc).astimezone(ET)
    run_at = now_et

    try:
        pre = read_preconditions(db_path)
    except Exception as error:
        print(f"[settlement-runner] 前置证据读失败 (fail-close rc2): "
              f"{type(error).__name__}: {error}")
        return 2

    label, gates, caveats = decide_label(now_et, pre, args.ack_window_caveat,
                                        args.ack_no_monday_activity)

    out_path: Optional[Path] = None
    if args.write:
        try:
            out_path = resolve_out_path(label, args.version, args.out, now_et)
        except FreezeError as error:
            print(f"[settlement-runner] G3 冻结拒绝 rc4: {error}")
            return 4
        if out_path.exists():
            print(f"[settlement-runner] G3 拒绝覆盖已存在产物 rc4: {out_path} "
                  f"(改 --version 或 --out；官方读数永不覆盖)")
            return 4
    elif (REPORTS_DIR / f"{OFFICIAL_STEM}.json").exists():
        caveats.append(f"官方产物已冻结于 {REPORTS_DIR / (OFFICIAL_STEM + '.json')} "
                       f"(check-only 不触碰；重跑须 --version)")

    scorer = _load_scorer()
    try:
        era = scorer.resolve_era_where(db_path)
        rows_a9 = scorer.fetch_rows(db_path, a9=True, a10=True, era_where=era)
        rows_no_a9 = scorer.fetch_rows(db_path, a9=False, a10=True, era_where=era)
        rows_no_a10 = scorer.fetch_rows(db_path, a9=True, a10=False, era_where="")
    except Exception as error:
        print(f"[settlement-runner] 取数失败 (fail-close rc2, 不以 0 笔冒充): "
              f"{type(error).__name__}: {error}")
        return 2

    fp_before = rows_fingerprint(rows_a9, scorer._row_net)
    if fp_before is None:
        print("[settlement-runner] 主口径存在净额不可算行 (fail-close rc2)")
        return 2
    block = scorer.collect_and_score(rows_a9, rows_no_a9, rows_no_a10,
                                     as_of=SETTLEMENT_DATE, era_where=era)
    try:
        rows_after = scorer.fetch_rows(db_path, a9=True, a10=True, era_where=era)
    except Exception as error:
        print(f"[settlement-runner] 漂移复核取数失败 (fail-close rc2): "
              f"{type(error).__name__}: {error}")
        return 2
    fp_after = rows_fingerprint(rows_after, scorer._row_net)
    if fp_after is None or fp_after != fp_before:
        print(f"[settlement-runner] G4 漂移 rc5: 判分期间行集变化 "
              f"before={fp_before} after={fp_after} ⇒ 不冻结，须重跑")
        return 5

    try:
        kr4 = kr4_curated_block(_load_registry())
    except Exception as error:
        print(f"[settlement-runner] KR4 注册表加载失败 (fail-close rc2, 官方产物须附完整披露): "
              f"{type(error).__name__}: {error}")
        return 2

    git_head = _git_head()
    db_mtime_after = db_path.stat().st_mtime
    if db_mtime_after != pre["db_mtime"]:
        caveats.append("db_mtime 判分期间变化但行集指纹稳定（仅情报；指纹是 G4 权威判据）")
    creds = credentials_block(block, run_at, fp_before, fp_after, git_head)
    artifact = {
        "schema": "okr_2026_11_settlement_runner_v1",
        "label": label,
        "settlement_date": SETTLEMENT_DATE,
        "as_of": SETTLEMENT_DATE,
        "approved_slot_cst": list(APPROVED_SLOT_CST),
        "run_at_utc": creds["run_at_utc"],
        "run_at_cst": creds["run_at_cst"],
        "run_at_et": creds["run_at_et"],
        "git_head": git_head,
        "db_path": str(db_path),
        "db_mtime_before": pre["db_mtime"],
        "db_mtime_after": db_mtime_after,
        "gates": gates,
        "acks": {"window_caveat": bool(args.ack_window_caveat),
                 "no_monday_activity": bool(args.ack_no_monday_activity)},
        "preconditions": pre,
        "credentials": creds,
        "caveats": caveats,
        "scorer_block": block,
        "kr4_curated": kr4,
    }

    if args.write:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=1, default=str),
                            encoding="utf-8")
        print(f"[settlement-runner] 已冻结 {label} 产物: {out_path}")
        print(f"[settlement-runner] 三件凭据: run_at_cst={creds['run_at_cst']} "
              f"run_at_utc={creds['run_at_utc']} n={creds['kr1_da_n']} "
              f"Σ净={creds['kr1_da_net_usd']}USD ({creds['kr1_da_net_bps']}bps)")
        print("[settlement-runner] 执行人须把三件凭据＋产物路径抄进 DEB/handoff（§34.4）")
        return 0 if label == LABEL_OFFICIAL else 3

    if args.json:
        print(json.dumps(artifact, ensure_ascii=False, indent=1, default=str))
    else:
        print(f"[settlement-runner] label={label} (check-only, 零写入)")
        print(f"  now_et={creds['run_at_et']} now_cst={creds['run_at_cst']}")
        print(f"  gates: {json.dumps(gates, ensure_ascii=False)}")
        for caveat in caveats:
            print(f"  caveat: {caveat}")
        print(f"  凭据(预览): n={creds['kr1_da_n']} Σ净={creds['kr1_da_net_usd']}USD "
              f"({creds['kr1_da_net_bps']}bps) fp={fp_before}")
        for line in scorer.render_lines(block):
            print("  " + line)
        print(f"  KR4 curated: live={kr4['live_n']} buckets={kr4['live_buckets']} "
              f"KEEP5在桶{kr4['keep5_in_experiment_n']}+超编5在桶{kr4['over5_in_experiment_n']}"
              f"={kr4['keep5_plus_over5_in_experiment_n']} "
              f"exceeds5={kr4['exceeds_parallel_5']} (定性属用户裁决)")
        if label == LABEL_OFFICIAL:
            print("  ⇒ 门全过：--write 可冻结 OFFICIAL 产物（默认名 "
                  f"{OFFICIAL_STEM}.json，已存在则 rc4）")
        else:
            print("  ⇒ PREVIEW：不得称官方结算；--write 只落 preview 名（永不占 official 槽）")
    return 0 if label == LABEL_OFFICIAL else 3


if __name__ == "__main__":
    raise SystemExit(main())
