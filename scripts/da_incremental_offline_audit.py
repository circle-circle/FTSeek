#!/usr/bin/env python3
"""DA incremental offline audit: challenger visibility + EventContext freshness.

This is a read-only, zero-LLM diagnostic and an offline-only challenger-view
experiment renderer.  It never changes the production renderer, Gate, orders,
DB, cron, notifier, checkpoints, or the shared event brief.

The control renderer is compiled from the current production function AST with
explicit dependencies.  Missing globals/config attributes fail before execution;
no DA skill config, credentials, or IO is imported.  Raw ``user_prompt`` is first
split at the exact production ``_USER_TAIL_V2`` marker so the renderer receives
production ``data_text``, never the JSON contract prefix.

``evidence_parity`` is an experiment arm only.  It preserves every control-view
section except that the five evidence-bearing sections named below are retained
in full.  It is deliberately not wired into production synthesis.

CLI (stdout by default; --output creates a new JSON file, never overwrites):
  PYTHONPATH=. ./venv/bin/python scripts/da_incremental_offline_audit.py \
    --date 2026-12-16 --output /tmp/da_incremental_offline_20261216.json
"""
from __future__ import annotations

import argparse
import ast
import builtins
import collections
import hashlib
import json
import os
import re
import symtable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SKILL_SCRIPTS = Path("/root/.hermes/skills/deep-stock-analysis/scripts")
LLM_SYNTH = SKILL_SCRIPTS / "llm_synth.py"
DEFAULT_CHECKPOINT_ROOT = ROOT / "data" / "da_checkpoint"
DEFAULT_BRIEF_LATEST = ROOT / "data" / "shadow" / "event_intelligence" / "live" / "latest.json"
ENV_FILE = ROOT / ".env.us"
ET = ZoneInfo("America/New_York")
VIEW_MODES = ("current", "evidence_parity")
FULL_EVIDENCE_TOKENS = (
    "历史负向论据警示",
    "本系统成交档案（背景事实）",
    "最新新闻",
    "研报",
    "社区讨论",
)
Renderer = Callable[[str], str]


def _env_file_value(name: str) -> str | None:
    if not ENV_FILE.is_file():
        return None
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            # Match config._read_env exactly, including its substring/comment behavior.
            if f"{name}=" in line:
                return line.split("=", 1)[1].strip()
    except OSError:
        return None
    return None


def production_fact_consistency() -> bool:
    """Exact config.py semantics: non-empty process > .env.us > "0", then != "0"."""
    raw = os.environ.get("DA_CHALLENGER_FACT_CONSISTENCY", "")
    if not raw:
        raw = _env_file_value("DA_CHALLENGER_FACT_CONSISTENCY") or ""
    return (raw or "0") != "0"


def production_full_data() -> bool:
    """Exact renderer semantics: process env only, and only literal "1" is true."""
    return os.environ.get("DA_CHALLENGER_FULL_DATA", "1") == "1"


def production_control_renderer(*, fact_consistency: bool, full_data: bool) -> Renderer:
    """Compile only _challenger_data_view; missing dependencies fail before execution."""
    source = LLM_SYNTH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(LLM_SYNTH))
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_challenger_data_view"
    ]
    if len(functions) != 1:
        raise ValueError("expected exactly one production _challenger_data_view")
    function = functions[0]
    module = ast.Module(body=[function], type_ignores=[])
    ast.fix_missing_locations(module)
    config_stub = SimpleNamespace(DA_CHALLENGER_FACT_CONSISTENCY=fact_consistency)
    namespace: dict[str, Any] = {"os": os, "config": config_stub}

    tables = [child for child in symtable.symtable(source, str(LLM_SYNTH), "exec").get_children()
              if child.get_name() == "_challenger_data_view"]
    if len(tables) != 1:
        raise ValueError("cannot resolve production renderer symbol table")
    required_globals = set()
    for identifier in tables[0].get_identifiers():
        symbol = tables[0].lookup(identifier)
        if symbol.is_referenced() and symbol.is_global():
            required_globals.add(identifier)
    missing = required_globals - set(namespace) - set(dir(builtins))
    if missing:
        raise ValueError(f"production renderer gained unregistered globals: {sorted(missing)}")
    config_attributes = {
        node.attr for node in ast.walk(function)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
        and node.value.id == "config"
    }
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "getattr" and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "config"):
            continue
        name_node = node.args[1]
        if not (isinstance(name_node, ast.Constant) and isinstance(name_node.value, str)):
            raise ValueError("dynamic getattr(config, ...) name is not auditable")
        config_attributes.add(name_node.value)
    missing_attributes = config_attributes - set(vars(config_stub))
    if missing_attributes:
        raise ValueError(f"production renderer gained config dependencies: {sorted(missing_attributes)}")

    exec(compile(module, str(LLM_SYNTH), "exec"), namespace)
    renderer = namespace["_challenger_data_view"]

    def render(data_text: str) -> str:
        key = "DA_CHALLENGER_FULL_DATA"
        previous = os.environ.get(key)
        os.environ[key] = "1" if full_data else "0"
        try:
            return renderer(data_text)
        finally:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous

    return render


def _user_tail_parts() -> tuple[str, str]:
    """Read the production V2 data marker without importing Hermes config/credentials."""
    tree = ast.parse(LLM_SYNTH.read_text(encoding="utf-8"), filename=str(LLM_SYNTH))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "_USER_TAIL_V2" for target in node.targets
        ):
            template = ast.literal_eval(node.value)
            if isinstance(template, str) and template.count("{data}") == 1:
                return tuple(template.split("{data}", 1))  # type: ignore[return-value]
    raise ValueError("production _USER_TAIL_V2 data marker is missing or dynamic")


def wrap_raw_user_prompt(data_text: str, contract_prefix: str = "") -> str:
    """Build a test fixture with the same contract+data shape as production raws."""
    prefix, suffix = _user_tail_parts()
    return contract_prefix + prefix + data_text + suffix


def extract_data_text(user_prompt: str) -> str:
    """Recover production data_text, excluding the contract prefix, with no guessing."""
    prefix, suffix = _user_tail_parts()
    if user_prompt.count(prefix) != 1:
        raise ValueError("raw user_prompt does not contain exactly one production V2 data marker")
    if suffix and not user_prompt.endswith(suffix):
        raise ValueError("raw user_prompt does not end with the production V2 data suffix")
    start = user_prompt.index(prefix) + len(prefix)
    end = len(user_prompt) - len(suffix) if suffix else len(user_prompt)
    data_text = user_prompt[start:end]
    if not data_text.strip():
        raise ValueError("raw user_prompt contains empty data_text")
    return data_text


def split_sections(text: str) -> tuple[str, list[dict[str, str]]]:
    """Split at real Markdown H2 boundaries, preserving exact section bytes."""
    matches = list(re.finditer(r"^##[ \t]+([^\n]+)\n?", text, flags=re.MULTILINE))
    sections = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append({"heading": match.group(1).strip(), "text": text[match.start():end]})
    prefix_end = matches[0].start() if matches else len(text)
    return text[:prefix_end], sections


def _section_queues(sections: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    for section in sections:
        result[section["heading"]].append(section)
    return result


def _take_control(
    original: dict[str, str], queues: dict[str, list[dict[str, str]]],
) -> dict[str, str] | None:
    """Pair positionally, using content to disambiguate duplicate headings/drops."""
    queue = queues.get(original["heading"], [])
    original_text = original["text"]
    for index, candidate in enumerate(queue):
        candidate_text = candidate["text"]
        truncated_prefix = candidate_text.split("\n…(原文截断", 1)[0]
        if (candidate_text == original_text
                or (len(candidate_text) < len(original_text)
                    and original_text.startswith(candidate_text))
                or (truncated_prefix != candidate_text
                    and original_text.startswith(truncated_prefix))):
            return queue.pop(index)
    return None


def _full_evidence_section(heading: str) -> bool:
    return any(token in heading for token in FULL_EVIDENCE_TOKENS)


def challenger_view(data_text: str, mode: str, control_renderer: Renderer) -> str:
    """Return control or the offline evidence-parity view; never mutate inputs."""
    if mode not in VIEW_MODES:
        raise ValueError(f"unknown challenger view mode: {mode}")
    control = control_renderer(data_text)
    if mode == "current":
        return control
    _, original_sections = split_sections(data_text)
    _, control_sections = split_sections(control)
    if original_sections and not control_sections:
        raise ValueError("control view lost all H2 boundaries; refusing parity reconstruction")
    control_by_heading = _section_queues(control_sections)
    rendered = []
    for section in original_sections:
        heading = section["heading"]
        if _full_evidence_section(heading):
            rendered.append(section["text"])
        else:
            control_section = _take_control(section, control_by_heading)
            if control_section is not None:
                rendered.append(control_section["text"])
        # Unrecognized/dropped non-experiment sections stay dropped.
    return "".join(rendered)


def audit_sections(data_text: str, control_renderer: Renderer) -> list[dict[str, Any]]:
    """Classify each analyst-visible H2 as FULL/TRUNCATED/DROPPED in both arms."""
    _, analyst_sections = split_sections(data_text)
    control = challenger_view(data_text, "current", control_renderer)
    treatment = challenger_view(data_text, "evidence_parity", control_renderer)
    control_by_heading = _section_queues(split_sections(control)[1])
    treatment_by_heading = _section_queues(split_sections(treatment)[1])
    rows = []
    for section in analyst_sections:
        heading = section["heading"]
        original = section["text"]
        control_section = _take_control(section, control_by_heading)
        treatment_section = _take_control(section, treatment_by_heading)
        control_text = control_section["text"] if control_section is not None else None
        treatment_text = treatment_section["text"] if treatment_section is not None else None

        def status(rendered: str | None) -> str:
            if rendered is None:
                return "DROPPED"
            if rendered == original:
                return "FULL"
            if len(rendered) < len(original):
                return "TRUNCATED"
            return "DIFFERENT"

        tail = original[600:]
        numeric_samples = re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?%?", tail)[:12]
        rows.append({
            "heading": heading,
            "analyst_chars": len(original),
            "control_chars": len(control_text or ""),
            "treatment_chars": len(treatment_text or ""),
            "control_status": status(control_text),
            "evidence_parity_status": status(treatment_text),
            "experiment_full_section": _full_evidence_section(heading),
            "content_beyond_600_chars": bool(tail),
            "numeric_samples_beyond_600_chars": numeric_samples,
        })
    return rows


def _status_counts(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    return dict(sorted(collections.Counter(row[key] for row in rows).items()))


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _aware_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def brief_diagnosis(
    path: Path, session_date: str, *, observation_date: str | None = None,
) -> dict[str, Any]:
    """Compare a live brief only when it was observed for that same ET session."""
    observed = observation_date or datetime.now(ET).date().isoformat()
    datetime.strptime(session_date, "%Y-%m-%d")
    datetime.strptime(observed, "%Y-%m-%d")
    same_session_observation = observed == session_date
    result: dict[str, Any] = {
        "path": str(path), "available": path.is_file(), "session_date": session_date,
        "observation_date": observed, "same_session_observation": same_session_observation,
        "brief_id": None, "as_of": None, "as_of_et_date": None,
        "matches_session_et_date": None,
        "diagnosis": "BRIEF_UNAVAILABLE" if same_session_observation
        else "HISTORICAL_BRIEF_STATE_UNAVAILABLE",
    }
    if not path.is_file():
        return result
    payload = path.read_bytes()
    result["brief_sha256"] = _sha256_bytes(payload)
    try:
        doc = json.loads(payload)
    except (OSError, json.JSONDecodeError) as exc:
        result["diagnosis"] = f"BRIEF_UNREADABLE:{type(exc).__name__}"
        return result
    brief = doc.get("brief") if isinstance(doc, dict) else None
    if not isinstance(brief, dict):
        result["diagnosis"] = "BRIEF_MISSING"
        return result
    as_of = brief.get("as_of") or doc.get("as_of")
    parsed = _aware_datetime(as_of)
    result.update({
        "brief_id": brief.get("brief_id"), "as_of": as_of,
        "status": doc.get("status"), "record_only": doc.get("record_only"),
    })
    if parsed is None:
        result["diagnosis"] = "BRIEF_AS_OF_INVALID"
        return result
    et_date = parsed.astimezone(ET).date().isoformat()
    result["as_of_et_date"] = et_date
    if not same_session_observation:
        return result
    matches = et_date == session_date
    result.update({
        "matches_session_et_date": matches,
        "diagnosis": "BRIEF_CURRENT_ET_DAY" if matches else "BRIEF_ET_DATE_MISMATCH_CONFIRMED",
    })
    return result


def build_report(
    date_et: str,
    *,
    checkpoint_root: Path = DEFAULT_CHECKPOINT_ROOT,
    brief_latest: Path | None = None,
    include_sections: bool = False,
    max_symbols: int = 0,
    fact_consistency: bool | None = None,
    full_data: bool | None = None,
    observation_date: str | None = None,
) -> dict[str, Any]:
    datetime.strptime(date_et, "%Y-%m-%d")
    fact = production_fact_consistency() if fact_consistency is None else fact_consistency
    full = production_full_data() if full_data is None else full_data
    renderer = production_control_renderer(fact_consistency=fact, full_data=full)
    paths = sorted((checkpoint_root / date_et).glob("US.*.raw.json"))
    if max_symbols > 0:
        paths = paths[:max_symbols]
    if not paths:
        raise ValueError(f"no raw DA checkpoints for {date_et} under {checkpoint_root}")

    symbols = []
    reasons: collections.Counter[str] = collections.Counter()
    input_hashes = []
    for path in paths:
        payload = path.read_bytes()
        raw = json.loads(payload)
        prompt = raw.get("user_prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"missing user_prompt: {path}")
        data_text = extract_data_text(prompt)
        rows = audit_sections(data_text, renderer)
        context = raw.get("event_context") if isinstance(raw.get("event_context"), dict) else {}
        reason = str(context.get("reason") or "event_context_missing")
        reasons[reason] += 1
        input_hashes.append(_sha256_bytes(payload))
        item = {
            "symbol": raw.get("symbol") or path.name.removesuffix(".raw.json"),
            "trade_date": raw.get("trade_date"),
            "raw_path": str(path),
            "raw_sha256": input_hashes[-1],
            "data_text_sha256": _sha256_bytes(data_text.encode("utf-8")),
            "data_text_chars": len(data_text),
            "section_count": len(rows),
            "control_status_counts": _status_counts(rows, "control_status"),
            "evidence_parity_status_counts": _status_counts(rows, "evidence_parity_status"),
            "event_context": {
                "injected": bool(context.get("injected")),
                "reason": reason,
                "brief_id": context.get("brief_id"),
                "as_of": context.get("as_of"),
                "valid_until": context.get("valid_until"),
                "latest_path": context.get("latest_path"),
            },
        }
        if include_sections:
            item["sections"] = rows
        symbols.append(item)

    selected_brief = brief_latest
    if selected_brief is None:
        context_paths = {
            str(item["event_context"].get("latest_path") or "")
            for item in symbols if item["event_context"].get("latest_path")
        }
        selected_brief = Path(context_paths.pop()) if len(context_paths) == 1 else DEFAULT_BRIEF_LATEST
    brief = brief_diagnosis(selected_brief, date_et, observation_date=observation_date)
    mismatch_reason_count = reasons.get("brief_date_mismatch", 0)
    if not brief["same_session_observation"]:
        brief["checkpoint_reason_consistent"] = None
    elif brief["diagnosis"] == "BRIEF_ET_DATE_MISMATCH_CONFIRMED" and mismatch_reason_count:
        brief["checkpoint_reason_consistent"] = mismatch_reason_count == len(symbols)
    elif mismatch_reason_count:
        brief["checkpoint_reason_consistent"] = False
    else:
        brief["checkpoint_reason_consistent"] = None

    return {
        "schema": "da_incremental_offline_audit_v1",
        "date": date_et,
        "mode": "offline_read_only_zero_llm",
        "checkpoint_root": str(checkpoint_root),
        "input_sha256": _sha256_bytes("\n".join(input_hashes).encode("utf-8")),
        "symbol_count": len(symbols),
        "control_renderer": {
            "source": str(LLM_SYNTH), "source_sha256": _sha256_bytes(LLM_SYNTH.read_bytes()),
            "fact_consistency": fact, "full_data": full,
        },
        "experiment": {
            "name": "challenger_evidence_parity",
            "production_active": False,
            "full_section_tokens": list(FULL_EVIDENCE_TOKENS),
            "economic_verdict_eligible": False,
        },
        "event_injection": {
            "reason_counts": dict(sorted(reasons.items())),
            "injected_count": sum(item["event_context"]["injected"] for item in symbols),
            "brief": brief,
        },
        "symbols": symbols,
        "units": {
            "*_chars": "unicode_character_count",
            "*_count": "count",
            "*_status": "enum_FULL_TRUNCATED_DROPPED_DIFFERENT",
        },
        "llm_calls": 0,
        "paid_calls": 0,
        "production_write": False,
        "economic_value_claimed": False,
        "status": "AUDIT_ONLY",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True)
    parser.add_argument("--checkpoint-root", type=Path, default=DEFAULT_CHECKPOINT_ROOT)
    parser.add_argument("--brief-latest", type=Path)
    parser.add_argument("--include-sections", action="store_true")
    parser.add_argument("--max-symbols", type=int, default=0)
    parser.add_argument("--observation-date",
                        help="ET date when this brief was actually observed; defaults to today ET. "
                             "Must equal --date for a live freshness diagnosis.")
    parser.add_argument("--output", type=Path, help="new JSON path; existing files are never overwritten")
    args = parser.parse_args(argv)
    if args.max_symbols < 0:
        parser.error("--max-symbols must be >= 0")
    report = build_report(
        args.date, checkpoint_root=args.checkpoint_root, brief_latest=args.brief_latest,
        include_sections=args.include_sections, max_symbols=args.max_symbols,
        observation_date=args.observation_date,
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(payload)
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
