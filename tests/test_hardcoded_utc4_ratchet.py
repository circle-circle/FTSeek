r"""硬编码 UTC−4/−5 "永久EDT/EST假钟" 棘轮守卫.

历史: 2026-09-20 时钟台账变种1收口批初版; 2026-09-24 扩围固定偏移构造形态 +
注释/docstring 过滤; 2026-12-10 覆盖完备性硬化
(DEB-20261210-utc4-ratchet-coverage-hardening, 修尺子 tests-only)。

病灶: 美东时间被写成固定偏移 —— 假设恒为 EDT(−4) 或恒为 EST(−5)。换季后全程错
1 小时, 实证后果:
  · ue_midday_shadow_eval 盘中守卫: ET 15:00-16:00 被读成 ≥16 ⇒ 当日未成形 bar
    混入评估, 守卫失效 (2026-09 已修);
  · 日期戳/产物归日: ET 23:00-24:00 窗内落次日 (universe_expansion_shadow /
    gen_event_symbols, 后者连累交易日守卫查错日, 2026-09 已修);
  · 测试假钟: now() 取固定偏移在 EST 期快 1h, 与被测载体真实 ET 错配 ⇒ 假红/假绿
    (2026-12-10 本批清零 tests/ 全部 28 处固定偏移构造, 改 ZoneInfo 自适 DST)。

2026-12-10 硬化四点:
  ① 扫描面 app/scripts/ops → + config/tests/data + 根 main.py; 覆盖完备性元测试钉死
     "含 .py 的顶层目录 ⊆ 扫描面 ∪ 显式豁免", 防扫描面外静默生长;
  ② 模式扩 −5 全形态 + kwarg now(tz=...) + 负号构造 + FixedOffset(−240/−300) +
     Etc/GMT+4/+5 (存量全 0, 防变种绕过);
  ③ 双向棘轮: 总计数 ≤ 基线 AND 逐文件命中数 == 白名单钉值 AND 命中文件 ⊆ 白名单
     (堵"拆一处+加一处"总量不变穿透);
  ④ 白名单逐 hit AST 核验须在 except 块内 (3 处文档化链形例外见下), 且主路径
     ZoneInfo/pytz 必须出现在**代码行** (防注释/docstring 假绿)。

纪律: 数值棘轮, 基线只降不升。修掉/移除一处兜底 ⇒ 同步降对应钉值与 BASELINE_UTC4,
并在提交信息说明理由 (改基线=改判据, 须落档 DEB)。tests/ 零固定偏移政策: 测试一律用
ZoneInfo("America/New_York") 构造 ET 时刻 (历史时刻按日期自适 DST, now() 假钟取真实 ET)。

白名单 20 处 (各 1):
  旧形态 (now(utc) 减 4h) — 2 处链末端兜底:
    · scripts/llm_universe_scan.py  (_now_et: ZoneInfo→pytz→此, 链尾 return, 非 except 块)
    · scripts/da_glm_shadow.py      (ZoneInfo→此)
  固定 −4 构造 — 16 处 except 链末端兜底:
    · app/playbook/overnight_hold_shadow.py   (now_et→ZoneInfo→此)
    · scripts/orphan_ext_order_watch.py        (now_et→ZoneInfo→此)
    · scripts/premarket_reprice_shadow.py      (now_et→ZoneInfo→此)
    · scripts/premarket_exit_shadow.py         (now_et→ZoneInfo→此)
    · scripts/settle_eod_depth_gate_shadow.py  (ZoneInfo→此, 反序兜底)
    · scripts/breakeven_shadow_settle.py       (ZoneInfo→此)
    · scripts/overnight_arm_report.py          (先置此→ZoneInfo 覆写, hit 在 try 体非 except)
    · scripts/vol_arm_full_replay.py           (ZoneInfo→此, 回放脚本)
    · scripts/vol_arm_threshold_replay.py      (ZoneInfo→此, 回放脚本)
    · scripts/stall_entry_shadow_tag.py        (ZoneInfo→此; 另一处冻结启发式形态不同不在管辖)
    · ops/hermes/insider_monitor_check.py      (ZoneInfo→此)
    · ops/hermes/intraday_diagnose.py          (ZoneInfo→此)
    · ops/hermes/intraday_diagnose_late.py     (ZoneInfo→此)
    · ops/hermes/premarket_trend_verify.py     (ZoneInfo→此)
    · ops/hermes/open_hour_verify_20260908.py  (ZoneInfo→此)
    · ops/audit/audit_inputs.py                (ZoneInfo→此)
  固定 −5 构造 — 2 处合法兜底:
    · app/playbook/pullback_failure.py         (except 链: ZoneInfo 主路径→此)
    · app/utils/timezone.py                    (if/elif/else 能力链 else 末端: pytz→zoneinfo→此,
                                                import 时 logger.error 显式告警, 非静默假钟)

正例范本: app/utils/timezone.py (带显式告警的最后兜底); business_heartbeat.py 注释拒绝此写法。
"""
import ast
import os
import re
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

# 扫描面: 活代码 + 测试 + 数据侧脚本 + 根入口。docs 显式豁免 (见 _EXEMPT_DIRS)。
_SCAN_DIRS = ("app", "scripts", "ops", "config", "tests", "data")
_SCAN_ROOT_FILES = ("main.py",)

# 显式豁免目录 (必须给理由; 元测试钉死"含 .py 的顶层目录 ⊆ 扫描面 ∪ 豁免")。
_EXEMPT_DIRS = {
    "docs": "离线回放/分析材料 (docs/offline, docs/analysis), 非活代码; except-pass 棘轮"
            "家族同款排除有用户裁决先例。若 docs 内脚本被接回生产, 须先移出 docs 或改分类。",
}
_EXEMPT_ROOT_FILES: dict = {}

# 遍历剪枝 (vendored/缓存/隐藏目录); 不排除 archive — 归档复活同样要被拦截。
_WALK_PRUNE = {"venv", "node_modules", ".git", "__pycache__",
               ".qoder", ".mypy_cache", ".pytest_cache", ".ruff_cache"}

_PATTERN = re.compile(
    r"\.now\(timezone\.utc\)\s*-\s*timedelta\(hours\s*=\s*[45]\)"
    r"|\.now\(tz=timezone\.utc\)\s*-\s*timedelta\(hours\s*=\s*[45]\)"
    r"|\.utcnow\(\)\s*-\s*timedelta\(hours\s*=\s*[45]\)"
    r"|timezone\(timedelta\(hours\s*=\s*-[45]\)\)"
    r"|timezone\(-timedelta\(hours\s*=\s*[45]\)\)"
    r"|_dt\.timezone\(_dt\.timedelta\(hours\s*=\s*-[45]\)\)"
    r"|_dt\.timezone\(-_dt\.timedelta\(hours\s*=\s*[45]\)\)"
    r"|datetime\.timezone\(datetime\.timedelta\(hours\s*=\s*-[45]\)\)"
    r"|FixedOffset\(-(240|300)\)"
    r"|Etc/GMT\+[45]"
)

# 2026-12-10: 旧 18 (app/scripts/ops 固定 −4) + 2 (固定 −5 合法兜底) = 20; tests/ 28 处已清零。
BASELINE_UTC4 = 20

# 逐文件钉值 (双向棘轮): 命中文件必须 ⊆ 此表, 且每文件命中数 == 钉值。
_WHITELIST_SITES = {
    # 旧形态 (now(utc) 减 4h) 链末端兜底
    "scripts/llm_universe_scan.py": 1,
    "scripts/da_glm_shadow.py": 1,
    # 固定 −4 构造 except 链末端兜底
    "app/playbook/overnight_hold_shadow.py": 1,
    "scripts/orphan_ext_order_watch.py": 1,
    "scripts/premarket_reprice_shadow.py": 1,
    "scripts/premarket_exit_shadow.py": 1,
    "scripts/settle_eod_depth_gate_shadow.py": 1,
    "scripts/breakeven_shadow_settle.py": 1,
    "scripts/overnight_arm_report.py": 1,
    "scripts/vol_arm_full_replay.py": 1,
    "scripts/vol_arm_threshold_replay.py": 1,
    "scripts/stall_entry_shadow_tag.py": 1,
    "ops/hermes/insider_monitor_check.py": 1,
    "ops/hermes/intraday_diagnose.py": 1,
    "ops/hermes/intraday_diagnose_late.py": 1,
    "ops/hermes/premarket_trend_verify.py": 1,
    "ops/hermes/open_hour_verify_20260908.py": 1,
    "ops/audit/audit_inputs.py": 1,
    # 固定 −5 构造合法兜底
    "app/playbook/pullback_failure.py": 1,
    "app/utils/timezone.py": 1,
}

# 3 处文档化链形例外: hit 不在 except 块内, 但仍是带主路径的末端兜底 (各有结构核验)。
_CHAIN_FORM_EXCEPTIONS = {
    "scripts/llm_universe_scan.py":
        "_now_et 链尾 return 兜底 (try ZoneInfo→except pass→try pytz→except pass→此); "
        "核验: hit 在 _now_et 函数内, 函数含 ≥2 except, 且 ZoneInfo/pytz 均在代码行",
    "scripts/overnight_arm_report.py":
        "先置固定 EDT 近似→内层 try ZoneInfo 覆写 (hit 在 try 体非 except); "
        "核验: 文件含 try 结构 + ZoneInfo 代码行",
    "app/utils/timezone.py":
        "if/elif/else 能力链 else 末端 (pytz→zoneinfo→固定 −5), import 时 logger.error 告警; "
        "核验: hit 在某 if 的 orelse 内 + logger.error 代码行",
}


def _walk_py_files():
    for d in _SCAN_DIRS:
        root = _ROOT / d
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [x for x in dirnames
                           if x not in _WALK_PRUNE and not x.startswith(".")]
            for fn in filenames:
                if fn.endswith(".py"):
                    yield Path(dirpath) / fn
    for rel in _SCAN_ROOT_FILES:
        p = _ROOT / rel
        if p.is_file():
            yield p


def _docstring_lines(text: str) -> set:
    lines: set = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return lines  # AST 失败 → 仅靠 # 注释过滤
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            if node.body and isinstance(node.body[0], ast.Expr) \
                    and isinstance(node.body[0].value, ast.Constant) \
                    and isinstance(node.body[0].value.value, str):
                doc = node.body[0]
                for ln in range(doc.lineno, (doc.end_lineno or doc.lineno) + 1):
                    lines.add(ln)
    return lines


def _code_lines(text: str):
    doc = _docstring_lines(text)
    for i, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith("#") or i in doc:
            continue
        yield i, line


def _hits() -> list:
    """返回 [(relpath, lineno)] — 仅代码行 (排除 # 注释 + docstring 内文本)。"""
    found = []
    for path in _walk_py_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(_ROOT).as_posix()
        for ln, line in _code_lines(text):
            if _PATTERN.search(line):
                found.append((rel, ln))
    return found


def _in_ranges(ln: int, ranges) -> bool:
    return any(a <= ln <= b for a, b in ranges)


def _except_ranges(tree):
    return [(n.lineno, n.end_lineno or n.lineno)
            for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]


def test_hardcoded_utc4_not_growing():
    hits = _hits()
    assert len(hits) <= BASELINE_UTC4, (
        f"硬编码 UTC−4/−5 假钟增长: {BASELINE_UTC4} → {len(hits)}\n"
        f"新增点: {sorted(set(hits))}\n"
        "固定偏移在换季后全程错 1 小时且日期戳跨日错位 — 用 "
        "app.utils.timezone.now_et 或 ZoneInfo('America/New_York')。"
        "若确属 ZoneInfo/pytz 链末端兜底, 须同步登记白名单钉值并在提交信息说明理由。"
    )


def test_hits_are_exactly_whitelisted():
    """双向棘轮: 命中文件 ⊆ 白名单 AND 逐文件命中数 == 钉值 (堵总量不变穿透)。"""
    counts = Counter(rel for rel, _ in _hits())
    unexpected = {rel: n for rel, n in counts.items() if rel not in _WHITELIST_SITES}
    assert not unexpected, (
        f"白名单外新增固定偏移假钟: {unexpected}\n"
        "tests/ 零固定偏移政策; 生产兜底须先登记白名单钉值 + 落档 DEB 再改基线。"
    )
    for rel, pin in _WHITELIST_SITES.items():
        got = counts.get(rel, 0)
        assert got == pin, (
            f"{rel}: 固定偏移命中数 {got} != 钉值 {pin}\n"
            "修掉/移除兜底 ⇒ 同步降钉值与 BASELINE_UTC4 并提交信息说明; 新增 ⇒ 先落档登记。"
        )
    assert sum(_WHITELIST_SITES.values()) == BASELINE_UTC4, "白名单钉值总和与基线漂移"


def test_whitelisted_sites_are_fallback_only():
    """白名单逐 hit 须在 except 块内 (或文档化链形例外), 主路径 ZoneInfo/pytz 须在代码行。"""
    by_file: dict = {}
    for rel, ln in _hits():
        by_file.setdefault(rel, []).append(ln)
    for rel in _WHITELIST_SITES:
        text = (_ROOT / rel).read_text(encoding="utf-8")
        code = [l for _, l in _code_lines(text)]
        assert any(("ZoneInfo" in l or "pytz" in l) for l in code), (
            f"{rel}: 主路径 ZoneInfo/pytz 消失 (或只在注释/docstring 里), 兜底白名单前提不再成立"
        )
        tree = ast.parse(text)
        exc = _except_ranges(tree)
        for ln in by_file.get(rel, []):
            if _in_ranges(ln, exc):
                continue
            assert rel in _CHAIN_FORM_EXCEPTIONS, (
                f"{rel}:{ln}: 命中不在 except 块内且非文档化链形例外 ⇒ 疑似主路径假钟"
            )
        # 链形例外的结构核验 (防例外被滥用成静默假钟)
        if rel == "scripts/llm_universe_scan.py":
            fns = [n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "_now_et"]
            assert fns, "llm_universe_scan: _now_et 函数消失, 链形例外前提不成立"
            f = fns[0]
            assert any(f.lineno <= ln <= (f.end_lineno or f.lineno)
                       for ln in by_file.get(rel, [])), "hit 不在 _now_et 内"
            assert sum(1 for n in ast.walk(f) if isinstance(n, ast.ExceptHandler)) >= 2
            assert any("ZoneInfo" in l for l in code) and any("pytz" in l for l in code)
        elif rel == "scripts/overnight_arm_report.py":
            assert any(isinstance(n, ast.Try) for n in ast.walk(tree)), "覆写 try 结构消失"
            assert any("ZoneInfo" in l for l in code)
        elif rel == "app/utils/timezone.py":
            orelse = []
            for n in ast.walk(tree):
                if isinstance(n, ast.If) and n.orelse:
                    a = n.orelse[0].lineno
                    b = max((getattr(x, "end_lineno", x.lineno) or x.lineno) for x in n.orelse)
                    orelse.append((a, b))
            assert any(_in_ranges(ln, orelse) for ln in by_file.get(rel, [])), \
                "hit 不在能力链 else 末端"
            assert any("logger.error" in l for l in code), "显式告警 logger.error 消失"


def _top_level_py_dirs() -> set:
    """发现所有含 .py 的顶层目录 (剪枝 + 早退, 防 venv/大目录拖慢)。"""
    out = set()
    for entry in _ROOT.iterdir():
        if not entry.is_dir() or entry.name.startswith(".") or entry.name in _WALK_PRUNE:
            continue
        for dirpath, dirnames, filenames in os.walk(entry):
            dirnames[:] = [x for x in dirnames
                           if x not in _WALK_PRUNE and not x.startswith(".")]
            if any(f.endswith(".py") for f in filenames):
                out.add(entry.name)
                break
    return out


def test_scan_surface_covers_all_python():
    """覆盖完备性元测试: 含 .py 的顶层目录/根 .py 必须显式分类 (扫描或豁免)。"""
    classified = set(_SCAN_DIRS) | set(_EXEMPT_DIRS)
    unclassified = _top_level_py_dirs() - classified
    assert not unclassified, (
        f"含 .py 的顶层目录未分类: {sorted(unclassified)}\n"
        "须加入 _SCAN_DIRS (活代码) 或 _EXEMPT_DIRS (带理由), 防扫描面外静默生长。"
    )
    assert not (set(_SCAN_DIRS) & set(_EXEMPT_DIRS)), "扫描面与豁免重叠"
    for d, reason in _EXEMPT_DIRS.items():
        assert reason.strip(), f"豁免目录 {d} 缺理由"
    for d in _SCAN_DIRS:
        assert (_ROOT / d).is_dir(), f"扫描面目录 {d} 不存在 — 覆盖静默丢失"
    root_classified = set(_SCAN_ROOT_FILES) | set(_EXEMPT_ROOT_FILES)
    unclassified_root = {p.name for p in _ROOT.glob("*.py")} - root_classified
    assert not unclassified_root, f"根 .py 未分类: {sorted(unclassified_root)}"
    for rel in _SCAN_ROOT_FILES:
        assert (_ROOT / rel).is_file(), f"扫描面根文件 {rel} 不存在"
