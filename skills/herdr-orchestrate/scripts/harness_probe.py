"""Live CLI capability and model discovery for any Herdr-supported harness."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

ProbeRunnerFn = Callable[[list[str], float], subprocess.CompletedProcess[str] | tuple[int, str, str] | str]

_ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_MODEL_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]*[A-Za-z0-9]$")
_MODEL_SEMANTIC_RE = re.compile(r"model(?!\s+context\s+protocol)", re.IGNORECASE)
_DEFAULT_IDE_MARKERS: tuple[str, ...] = ("--merge", "--list-extensions")
_MODEL_HEADER_WORDS: frozenset[str] = frozenset({
    "model", "models", "provider", "providers", "id", "name", "info", "warn",
    "warning", "error", "debug", "total", "found", "listing", "loading", "showing", "no", "opencode",
})


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _run_probe_cmd(cmd: Sequence[str], timeout: float, runner_fn: ProbeRunnerFn | None = None) -> tuple[int, str, str]:
    try:
        if runner_fn is not None:
            res = runner_fn(list(cmd), timeout)
            if isinstance(res, str):
                return (0, res, "")
            if isinstance(res, tuple):
                return (int(res[0]), str(res[1]), str(res[2]))
            return (int(res.returncode), str(res.stdout or ""), str(res.stderr or ""))
        proc = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def _candidate_binaries(kind: str, cfg: Mapping[str, Any]) -> tuple[str, ...]:
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    raw = harness.get("binaryCandidates")
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        cands = [str(b).strip() for b in raw if str(b).strip()]
        if cands:
            return tuple(dict.fromkeys(cands))
    return (str(harness.get("binary") or kind).strip(),)


def probe_herdr_supported_kinds(cfg: Mapping[str, Any], runner_fn: ProbeRunnerFn | None = None) -> tuple[str, ...]:
    """Extract supported --kind values from installed `herdr agent start --help`."""
    spec = cfg["herdrKindsProbe"]
    rc, stdout, stderr = _run_probe_cmd(spec["command"], float(cfg["probeTimeoutSeconds"]), runner_fn)
    text = stdout or stderr
    match = re.search(str(spec["pattern"]), text, re.IGNORECASE | re.DOTALL) if (rc == 0 or text) else None
    return tuple(dict.fromkeys(tok.strip() for tok in match.group(1).split(",") if tok.strip())) if match else ()


def _has_flag(help_text: str, flag: str) -> bool:
    base = flag.split("=", 1)[0]
    return bool(re.search(rf"(?:^|\s|,){re.escape(base)}(?:=|\s|,|$)", help_text, re.MULTILINE))


def _has_valid_help(rc: int, text: str, cfg: Mapping[str, Any]) -> bool:
    return bool(text.strip()) and (rc == 0 or any(str(m) in text for m in cfg["helpValidMarkers"]))


def _extract_option_block(help_text: str, flag: str | None) -> str:
    if not flag:
        return ""
    base = flag.split("=", 1)[0]
    lines = help_text.splitlines()
    pat = re.compile(rf"^([ \t]*)(?:--?[a-zA-Z][a-zA-Z0-9-]*(?:,[ \t]*| ))?{re.escape(base)}(?:[ \t]|=|,|<|\[|$)")
    start = next((idx for idx, line in enumerate(lines) if pat.match(line)), -1)
    if start < 0:
        return ""
    base_indent = len(lines[start]) - len(lines[start].lstrip())
    collected = [lines[start]]
    for line in lines[start + 1 :]:
        if not line.strip():
            break
        indent = len(line) - len(line.lstrip())
        if indent <= base_indent or (line.lstrip().startswith("-") and indent <= base_indent + 2):
            break
        collected.append(line)
    return "\n".join(collected)


def _flag_matches_help(help_text: str, key: str, flag: str) -> bool:
    if flag.startswith("--"):
        return _has_flag(help_text, flag)
    block = _extract_option_block(help_text, flag)
    return bool(block and (_MODEL_SEMANTIC_RE.search(block) if key == "modelFlag" else True))


def _extract_inline_models(block: str, cfg: Mapping[str, Any]) -> list[str]:
    if not block:
        return []
    stopwords = {str(w).lower() for w in cfg["inlineModelStopwords"]}
    pv_match = re.search(str(cfg["possibleValuesPattern"]), block, re.IGNORECASE)
    pv_tokens = [t.strip().strip("'\"") for t in pv_match.group(1).split(",")] if pv_match else []
    quoted = re.findall(str(cfg["inlineModelQuotePattern"]), block)
    return list(dict.fromkeys(t for t in [*pv_tokens, *quoted] if t and t.lower() not in stopwords))


def _detect_flags_from_help(help_text: str, cfg: Mapping[str, Any]) -> dict[str, Any]:
    resolved = {
        key: next((str(f) for f in cands if _flag_matches_help(help_text, key, str(f))), None)
        for key, cands in cfg["flagProbes"].items()
    }
    auto_approve = next(
        ([str(f) for f in bundle] for bundle in cfg["autoApproveProbeOrder"] if all(_has_flag(help_text, str(f)) for f in bundle)),
        [],
    )
    efforts = list(dict.fromkeys(re.findall(str(cfg["effortTokenPattern"]), _extract_option_block(help_text, resolved.get("effortFlag")), re.IGNORECASE)))
    return {
        **resolved,
        "autoApproveFlags": auto_approve,
        "supportedEfforts": [e.lower() for e in efforts],
        "inlineModels": _extract_inline_models(_extract_option_block(help_text, resolved.get("modelFlag")), cfg),
        "hasModelsSubcommand": any(re.search(str(pat), help_text) for pat in cfg["modelsSubcommandPatterns"]),
    }


def _merge_detected(primary: Mapping[str, Any], secondary: Mapping[str, Any], flag_keys: Sequence[str]) -> dict[str, Any]:
    return {
        **{key: primary.get(key) or secondary.get(key) for key in flag_keys},
        "autoApproveFlags": primary["autoApproveFlags"] or secondary["autoApproveFlags"],
        "supportedEfforts": primary["supportedEfforts"] or secondary["supportedEfforts"],
        "inlineModels": list(dict.fromkeys([*primary["inlineModels"], *secondary["inlineModels"]])),
        "hasModelsSubcommand": bool(primary["hasModelsSubcommand"] or secondary["hasModelsSubcommand"]),
    }


def _is_ide_only_help(help_text: str, detected: Mapping[str, Any], harness: Mapping[str, Any]) -> bool:
    if detected.get("modelFlag") or detected.get("effortFlag") or detected.get("autoApproveFlags"):
        return False
    markers = tuple(str(m) for m in (harness.get("ideRejectMarkers") or _DEFAULT_IDE_MARKERS))
    return any(_has_flag(help_text, marker) for marker in markers)


def _unusable_result(kind: str, binary: str, cfg: Mapping[str, Any], warning: str) -> dict[str, Any]:
    return {
        "kind": kind, "binary": binary, "usable": False, "modelFlag": None, "effortFlag": None,
        "fallbackFlag": None, "autoTierFlag": None, "settingsFlag": None, "resumeFlag": None,
        "supportedEfforts": [], "autoApproveFlags": [], "modelsSubcommand": None, "discoveredModels": [],
        "classifiedTiers": {str(t): [] for t in cfg["validModelTiers"]}, "warnings": [warning],
    }


def _neg_version_tuple(model_id: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", model_id)]
    return tuple(-n for n in (nums + [0] * max(0, 6 - len(nums)))[:6])


def classify_and_rank_models(models: Sequence[str], *, cfg: Mapping[str, Any], kind: str) -> dict[str, list[str]]:
    """Filter non-chat models, classify into tiers via config regexes, and rank by preference + version."""
    excl = [re.compile(str(p), re.IGNORECASE) for p in cfg["excludeModelPatterns"]]
    depriv = [re.compile(str(p), re.IGNORECASE) for p in cfg["deprioritizeModelPatterns"]]
    rules = [(str(r["tier"]), re.compile(str(r["pattern"]), re.IGNORECASE)) for r in cfg["modelClassificationRules"]]
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    pref_map = harness.get("preferredPatterns") if isinstance(harness.get("preferredPatterns"), Mapping) else {}
    tiers: dict[str, list[str]] = {str(t): [] for t in cfg["validModelTiers"]}
    for model in [str(m).strip() for m in dict.fromkeys(models) if str(m).strip() and not any(rx.search(str(m)) for rx in excl)]:
        tier = next((t for t, rx in rules if rx.search(model)), str(cfg["fallbackRoleTier"]))
        if tier in tiers:
            tiers[tier].append(model)
    ranked: dict[str, list[str]] = {}
    for tier, items in tiers.items():
        prefs = [re.compile(str(p), re.IGNORECASE) for p in (pref_map.get(tier) or [])]
        ranked[tier] = sorted(
            items,
            key=lambda m: (any(rx.search(m) for rx in depriv), next((i for i, rx in enumerate(prefs) if rx.search(m)), len(prefs)), _neg_version_tuple(m), m),
        )
    return ranked


def _parse_model_lines(stdout: str, skip_prefixes: Sequence[str]) -> list[str]:
    prefixes = tuple(str(p).lower() for p in skip_prefixes)
    parsed: list[str] = []
    for raw_line in stdout.splitlines():
        clean = _strip_ansi(raw_line).strip()
        if not clean or clean.endswith(":") or any(clean.lower().startswith(p) for p in prefixes):
            continue
        token = clean.split()[0]
        if token.lower() not in _MODEL_HEADER_WORDS and _MODEL_TOKEN_RE.match(token):
            parsed.append(token)
    return list(dict.fromkeys(parsed))


def _resolve_list_cmd(kind: str, binary: str, harness: Mapping[str, Any], has_models_cmd: bool) -> list[str]:
    configured = harness.get("listCommand")
    if isinstance(configured, Sequence) and not isinstance(configured, (str, bytes)) and configured:
        cmd = [str(a) for a in configured]
        return [binary, *cmd[1:]] if cmd[0] == kind else cmd
    return [binary, "models"] if has_models_cmd else []


def _probe_fallback_help(
    binary: str, detected: dict[str, Any], *, cfg: Mapping[str, Any],
    harness: Mapping[str, Any], timeout: float, runner_fn: ProbeRunnerFn | None,
) -> dict[str, Any]:
    fallback_args = harness.get("fallbackHelpArgs") or ()
    if not fallback_args or (detected.get("modelFlag") and detected.get("autoApproveFlags")):
        return detected
    flag_keys, merged = tuple(cfg["flagProbes"].keys()), dict(detected)
    for extra in fallback_args:
        frc, fout, ferr = _run_probe_cmd([binary, *(str(a) for a in extra)], timeout, runner_fn)
        sub_help = _strip_ansi(fout if fout.strip() else ferr)
        if _has_valid_help(frc, sub_help, cfg):
            merged = _merge_detected(merged, _detect_flags_from_help(sub_help, cfg), flag_keys)
    return merged


def _probe_single_binary(
    kind: str, binary: str, *, cfg: Mapping[str, Any], harness: Mapping[str, Any], runner_fn: ProbeRunnerFn | None,
) -> tuple[dict[str, Any], bool]:
    timeout = float(cfg["probeTimeoutSeconds"])
    rc, stdout, stderr = _run_probe_cmd([binary, *cfg["helpProbeArgs"]], timeout, runner_fn)
    help_text = _strip_ansi(stdout if stdout.strip() else stderr)
    if not _has_valid_help(rc, help_text, cfg):
        err_line = next((ln.strip() for ln in _strip_ansi(stderr or stdout).splitlines() if ln.strip()), f"exit code {rc}")
        return _unusable_result(kind, binary, cfg, f"{binary}: {err_line}"), False
    detected = _probe_fallback_help(
        binary, _detect_flags_from_help(help_text, cfg), cfg=cfg, harness=harness, timeout=timeout, runner_fn=runner_fn,
    )
    if _is_ide_only_help(help_text, detected, harness):
        warn = "cursor: detected IDE binary rather than cursor-agent CLI" if kind == "cursor" else f"{binary}: detected IDE binary rather than {kind} agent CLI"
        return _unusable_result(kind, binary, cfg, warn), True
    list_cmd = _resolve_list_cmd(kind, binary, harness, bool(detected["hasModelsSubcommand"]))
    sub_models, mrc = [], 1
    if list_cmd:
        mrc, mout, _ = _run_probe_cmd(list_cmd, timeout, runner_fn)
        sub_models = _parse_model_lines(mout, cfg["listSkipPrefixes"]) if mrc == 0 else []
    seeds = [str(s) for s in (harness.get("seedAliases") or []) if str(s).strip()]
    discovered = list(dict.fromkeys([*sub_models, *detected["inlineModels"], *seeds]))
    warnings = [f"{binary}: no model flag found in --help"] if not detected.get("modelFlag") else []
    effective_list_cmd = list_cmd if (list_cmd and (mrc == 0 or detected["hasModelsSubcommand"])) else None
    return {
        "kind": kind, "binary": binary, "usable": True, "modelFlag": detected.get("modelFlag"),
        "effortFlag": detected.get("effortFlag"), "fallbackFlag": detected.get("fallbackFlag"),
        "autoTierFlag": detected.get("autoTierFlag"), "settingsFlag": detected.get("settingsFlag"),
        "resumeFlag": detected.get("resumeFlag"),
        "supportedEfforts": detected["supportedEfforts"], "autoApproveFlags": detected["autoApproveFlags"],
        "modelsSubcommand": effective_list_cmd, "discoveredModels": discovered,
        "classifiedTiers": classify_and_rank_models(discovered, cfg=cfg, kind=kind), "warnings": warnings,
    }, True


def probe_harness_capabilities(kind: str, *, cfg: Mapping[str, Any], runner_fn: ProbeRunnerFn | None = None) -> dict[str, Any]:
    """Probe a single harness CLI (supporting binaryCandidates) for flags, subcommands, and models."""
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    best_unusable: tuple[dict[str, Any], bool] | None = None
    for binary in _candidate_binaries(kind, cfg):
        res, executed_help = _probe_single_binary(kind, binary, cfg=cfg, harness=harness, runner_fn=runner_fn)
        if res["usable"]:
            return res
        if best_unusable is None or (executed_help and not best_unusable[1]):
            best_unusable = (res, executed_help)
    return best_unusable[0] if best_unusable else _unusable_result(kind, kind, cfg, f"{kind}: no binary candidates")


def _read_cache(cache_path: Path | None) -> dict[str, Any]:
    if not cache_path or not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_or_probe_capabilities(
    kinds: Sequence[str], *, cfg: Mapping[str, Any], cache_path: Path | None = None,
    refresh: bool = False, runner_fn: ProbeRunnerFn | None = None, now: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Return cached capabilities when fresh, probing and persisting missing/stale kinds."""
    ts, ttl = (time.time() if now is None else float(now)), float(cfg["cacheTtlSeconds"])
    cached = {} if refresh else _read_cache(cache_path)
    fresh = cached.get("schemaVersion") == cfg["schemaVersion"] and (ts - float(cached.get("probedAtEpoch", 0))) < ttl
    known = dict(cached.get("harnesses") or {}) if fresh and isinstance(cached.get("harnesses"), Mapping) else {}
    norm_kinds = list(dict.fromkeys(str(k).strip() for k in kinds if str(k).strip()))
    missing = [k for k in norm_kinds if k not in known or not isinstance(known[k], Mapping) or "resumeFlag" not in known[k]]
    if missing:
        known = {**known, **{k: probe_harness_capabilities(k, cfg=cfg, runner_fn=runner_fn) for k in missing}}
        if cache_path is not None:
            _write_json_atomic(cache_path, {"schemaVersion": cfg["schemaVersion"], "probedAtEpoch": ts, "harnesses": known})
    return {k: {"resumeFlag": None, **known[k]} for k in norm_kinds if k in known}


def format_auto_approve_flags(
    caps: Mapping[str, Any], *, cfg: Mapping[str, Any], kind: str, worktree_dir: str | None = None,
) -> list[str]:
    """Return verified autonomous permission flags, adding workspace-trust --settings when applicable."""
    flags = [str(f) for f in (caps.get("autoApproveFlags") or [])]
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    trust_key = str(harness.get("workspaceTrustSettingsKey") or "").strip()
    settings_flag = caps.get("settingsFlag")
    if trust_key and settings_flag and worktree_dir:
        flags = [*flags, str(settings_flag), json.dumps({trust_key: [os.path.realpath(str(worktree_dir))]}, ensure_ascii=False)]
    return flags


def discover_installed_kinds(cfg: Mapping[str, Any], runner_fn: ProbeRunnerFn | None = None) -> tuple[str, ...]:
    """Return installed Herdr-supported harness kinds present on PATH."""
    supported = probe_herdr_supported_kinds(cfg, runner_fn=runner_fn)
    candidates = supported if supported else tuple(cfg["harnesses"].keys())
    return tuple(k for k in candidates if any(shutil.which(b) for b in _candidate_binaries(k, cfg)))
