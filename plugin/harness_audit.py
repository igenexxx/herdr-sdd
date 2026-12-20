"""24-harness binary discovery, 9 skill-root symlinks, 18 Herdr integrations, and 4-tier safety audit."""

from __future__ import annotations

import json
import os
import re
import socket
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

CmdRunner = Callable[[Sequence[str], float], tuple[int, str, str]]

ALL_HARNESSES: tuple[str, ...] = (
    "pi", "claude", "codex", "gemini", "cursor", "devin", "agy", "cline",
    "omp", "mastracode", "opencode", "copilot", "kimi", "kiro", "droid",
    "amp", "grok", "hermes", "kilo", "qodercli", "qwen", "letta", "maki", "muse",
)
SKILL_ROOTS: Mapping[str, str] = {
    "claude": ".claude/skills",
    "agy": ".gemini/config/skills",
    "codex": ".codex/skills",
    "copilot": ".copilot/skills",
    "cursor": ".cursor/skills",
    "opencode": ".config/opencode/skills",
    "hermes": ".hermes/skills",
    "kiro": ".kiro/skills",
    "pi": ".pi/agent/skills",
}
CORE_SKILLS: tuple[str, ...] = (
    "herdr-hud", "herdr-orchestrate", "repo-context", "interactive-architecture-guide",
)
NO_INTEGRATION_HARNESSES: frozenset[str] = frozenset({"gemini", "cline", "kiro", "amp", "maki", "muse"})
INTEGRATION_TARGET_OVERRIDES: Mapping[str, str] = {"agy": "antigravity-cli"}
INTEGRATION_TARGETS: tuple[str, ...] = tuple(
    INTEGRATION_TARGET_OVERRIDES.get(k, k) for k in ALL_HARNESSES if k not in NO_INTEGRATION_HARNESSES
)

_INT_LINE_RE = re.compile(
    r"^([a-z0-9-]+)(?:\s+\([^)]*\))?:\s+(current|outdated|not installed)"
    r"(?:\s+\((v[^)]+)\))?(?:\s+\(([^)]+)\))?"
)
_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_IDE_MARKERS: tuple[str, ...] = ("--merge", "--list-extensions")
_CLI_MARKERS: tuple[str, ...] = ("--model", "--yolo", "--force", "--print")
_REACHABLE_STATUSES: frozenset[str] = frozenset({"reachable", "online", "connected", "running", "ok", "ready"})


def is_win_mount(path_str: str, win_mount: str = "/mnt") -> bool:
    """Return True when path_str resides under a WSL Windows drive mount (e.g. /mnt/c/...)."""
    prefix = win_mount.rstrip("/")
    return bool(re.match(rf"^{re.escape(prefix)}/[a-zA-Z](?:/|$)", path_str))


def find_native_binary(
    cmd: str,
    *,
    env: Mapping[str, str],
    platform_name: str,
    is_executable: Callable[[Path], bool],
) -> tuple[str | None, str | None]:
    """Find native executable on PATH while ignoring WSL /mnt/<drive> entries and reporting Windows shadows."""
    win_mount = str(env.get("HERDR_SDD_WIN_MOUNT_PREFIX") or "/mnt")
    native_hit: str | None = None
    win_hit: str | None = None
    for raw_dir in str(env.get("PATH") or "").split(os.pathsep):
        if not raw_dir:
            continue
        if platform_name == "wsl" and is_win_mount(raw_dir, win_mount):
            if win_hit is None:
                for cand in (Path(raw_dir) / f"{cmd}.exe", Path(raw_dir) / cmd):
                    if cand.is_file():
                        win_hit = str(cand)
                        break
            continue
        candidate = Path(raw_dir) / cmd
        if native_hit is None and is_executable(candidate):
            native_hit = str(candidate)
    return (native_hit, win_hit)


def parse_integration_status(output: str) -> dict[str, dict[str, Any]]:
    """Parse `herdr integration status` stdout lines into target -> status metadata."""
    parsed: dict[str, dict[str, Any]] = {}
    for line in output.splitlines():
        match = _INT_LINE_RE.match(line.strip())
        if match:
            parsed[match.group(1)] = {
                "status": match.group(2),
                "version": match.group(3),
                "path": match.group(4),
            }
    return parsed


def classify_safety_tier(kind: str, sandbox_available: bool) -> str:
    """Return the frozen 4-tier Slice 2 safety classification for a Herdr harness kind."""
    if kind in ("agy", "claude"):
        return "hook+sandbox" if sandbox_available else "hook-only"
    if kind == "copilot":
        return "hook-only"
    if kind == "codex":
        return "sandbox-only" if sandbox_available else "post-hoc-only"
    return "post-hoc-only"


def _probe_harness_binary(
    kind: str,
    *,
    env: Mapping[str, str],
    platform_name: str,
    is_executable: Callable[[Path], bool],
    run_cmd: CmdRunner,
    warnings: list[str],
) -> tuple[bool, str | None, str | None, bool, str | None]:
    cands = ("cursor-agent", "cursor") if kind == "cursor" else (kind,)
    win_shadow: str | None = None
    for cand in cands:
        native, win_hit = find_native_binary(
            cand, env=env, platform_name=platform_name, is_executable=is_executable,
        )
        win_shadow = win_shadow or win_hit
        if not native:
            continue
        if kind == "cursor" and cand == "cursor":
            _, h_out, h_err = run_cmd([native, "--help"], 2.0)
            help_txt = h_out if h_out.strip() else h_err
            if any(m in help_txt for m in _IDE_MARKERS) and not any(m in help_txt for m in _CLI_MARKERS):
                warnings.append("cursor: rejected IDE binary (--merge); install cursor-agent CLI.")
                return (False, cand, native, True, win_shadow)
        return (True, cand, native, False, win_shadow)
    if win_shadow:
        warnings.append(f"WSL hazard: {kind} only found on Windows mount ({win_shadow}); ignored.")
    return (False, None, None, False, win_shadow)


def audit_harnesses(
    *,
    env: Mapping[str, str],
    home: Path,
    platform_name: str,
    is_executable: Callable[[Path], bool],
    run_cmd: CmdRunner,
    sandbox_ok: bool,
    int_map: Mapping[str, Mapping[str, Any]],
    warnings: list[str],
) -> dict[str, dict[str, Any]]:
    """Audit all 24 Herdr-supported harnesses for binary, skills, integrations, and safety tier."""
    result: dict[str, dict[str, Any]] = {}
    for kind in ALL_HARNESSES:
        installed, binary, path, ide_rej, win_shadow = _probe_harness_binary(
            kind, env=env, platform_name=platform_name, is_executable=is_executable,
            run_cmd=run_cmd, warnings=warnings,
        )
        rel_root = SKILL_ROOTS.get(kind)
        skill_root = str(home / rel_root) if rel_root else None
        missing_skills: list[str] = []
        skills_linked: bool | None = None
        if rel_root:
            base = home / rel_root
            missing_skills = [s for s in CORE_SKILLS if not (base / s).exists()]
            skills_linked = len(missing_skills) == 0
        target = None if kind in NO_INTEGRATION_HARNESSES else INTEGRATION_TARGET_OVERRIDES.get(kind, kind)
        info = int_map.get(target, {}) if target else {}
        int_status = "n/a" if target is None else str(info.get("status") or "unknown")
        result[kind] = {
            "kind": kind,
            "installed": installed,
            "binary": binary,
            "path": path,
            "ideRejected": ide_rej,
            "wslWindowsPath": win_shadow,
            "skillRoot": skill_root,
            "skillsLinked": skills_linked,
            "missingSkills": missing_skills,
            "integrationTarget": target,
            "integrationStatus": int_status,
            "integrationVersion": info.get("version"),
            "safetyTier": classify_safety_tier(kind, sandbox_ok),
        }
    return result


def query_integrations(run_cmd: CmdRunner, herdr_bin: str | None) -> dict[str, dict[str, Any]]:
    """Query live `herdr integration status` when native herdr is available."""
    if not herdr_bin:
        return {}
    rc, out, _ = run_cmd([herdr_bin, "integration", "status"], 3.0)
    return parse_integration_status(out) if rc == 0 else {}


def apply_integration_fixes(
    run_cmd: CmdRunner,
    herdr_bin: str | None,
    harnesses: Mapping[str, Mapping[str, Any]],
    *,
    fix_integrations: bool,
    install_missing: bool,
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Upgrade outdated (and optionally install missing) integrations for installed native binaries."""
    if not (fix_integrations or install_missing):
        return []
    if not herdr_bin:
        warnings.append("Cannot fix integrations: native herdr binary not found.")
        return []
    actions: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    for kind, info in harnesses.items():
        target = info.get("integrationTarget")
        status = info.get("integrationStatus")
        if not info.get("installed") or not target or target in seen_targets:
            continue
        should_upgrade = fix_integrations and status == "outdated"
        should_install = install_missing and status == "not installed"
        if not (should_upgrade or should_install):
            continue
        seen_targets.add(str(target))
        rc, out, err = run_cmd([herdr_bin, "integration", "install", str(target)], 10.0)
        actions.append({
            "kind": kind,
            "target": target,
            "action": "upgraded" if should_upgrade else "installed",
            "ok": rc == 0,
            "detail": (out or err).strip(),
        })
    return actions


def _probe_loopback_bind(host: str = "127.0.0.1") -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, 0))
            return True
    except OSError:
        return False


def audit_optional_prereqs(
    *,
    env: Mapping[str, str],
    platform_name: str,
    is_executable: Callable[[Path], bool],
    run_cmd: CmdRunner,
    repo_root: Path,
    warnings: list[str],
    probe_bind: Callable[[str], bool] | None = None,
) -> dict[str, dict[str, Any]]:
    """Probe optional Jujutsu (`jj`) VCS and local OTLP 127.0.0.1 bind readiness."""
    jj_path, _ = find_native_binary("jj", env=env, platform_name=platform_name, is_executable=is_executable)
    jj_ver: str | None = None
    if jj_path:
        _, out, err = run_cmd([jj_path, "--version"], 2.0)
        match = _VER_RE.search(out or err)
        if match:
            jj_ver = f"{int(match.group(1))}.{int(match.group(2))}.{int(match.group(3) or 0)}"
    colocated = (repo_root / ".jj").is_dir() and (repo_root / ".git").exists()
    otlp_avail = bool((probe_bind or _probe_loopback_bind)("127.0.0.1"))
    if not otlp_avail:
        warnings.append("OTLP loopback bind probe failed on 127.0.0.1:0; local FinOps collector unavailable.")
    return {
        "jj": {
            "ok": True,
            "optional": True,
            "available": bool(jj_path),
            "path": jj_path,
            "version": jj_ver,
            "colocatedRepo": colocated,
        },
        "otlp": {
            "ok": otlp_avail,
            "available": otlp_avail,
            "bindHost": "127.0.0.1",
        },
    }


def _parse_machine_records(rc: int, out: str) -> list[Mapping[str, Any]]:
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    if isinstance(data, Mapping):
        inner = data.get("result", data)
        data = (inner.get("machines") or inner.get("items") or []) if isinstance(inner, Mapping) else inner
    return [item for item in data if isinstance(item, Mapping)] if isinstance(data, list) else []


def audit_mcp_and_machines(
    repo_root: Path,
    *,
    herdr_available: bool = False,
    herdr_bin: str | None = None,
    run_cmd: CmdRunner | None = None,
    bind_probe: Callable[[str], bool] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Audit optional local MCP server readiness and saved Herdr remote machines."""
    script_exists = (repo_root / "mcp_server" / "herdr_sdd_mcp.py").is_file()
    launcher_exists = (repo_root / "mcp_server" / "herdr-sdd-mcp").is_file()
    bind_ok = bool((bind_probe or _probe_loopback_bind)("127.0.0.1"))
    mcp = {
        "ok": True, "optional": True, "available": bool(script_exists and bind_ok),
        "entrypoint": "mcp_server/herdr_sdd_mcp.py", "launcherPresent": launcher_exists, "bindHost": "127.0.0.1",
    }
    if not herdr_available or run_cmd is None:
        return (mcp, {"savedCount": 0, "reachableCount": 0, "items": []})
    cmd_bin = herdr_bin or "herdr"
    listed = _parse_machine_records(*run_cmd([cmd_bin, "machine", "list", "--json"], 2.0)[:2])
    statuses = _parse_machine_records(*run_cmd([cmd_bin, "machine", "status", "--json"], 2.0)[:2])
    by_label: dict[str, dict[str, Any]] = {}
    for rec in listed + statuses:
        label = str(rec.get("label") or rec.get("name") or rec.get("id") or "").strip()
        if label:
            by_label.setdefault(label, {}).update(rec)
    items: list[dict[str, Any]] = []
    for label, rec in by_label.items():
        enabled = bool(rec.get("enabled", True))
        raw_reach = rec.get("reachable") if isinstance(rec.get("reachable"), bool) else rec.get("connected")
        status_str = str(rec.get("status") or "").strip().lower()
        reachable = bool(raw_reach) if isinstance(raw_reach, bool) else status_str in _REACHABLE_STATUSES
        items.append({"label": label, "enabled": enabled, "reachable": reachable, "status": status_str or ("reachable" if reachable else "offline")})
    return (mcp, {"savedCount": len(items), "reachableCount": sum(1 for i in items if i["enabled"] and i["reachable"]), "items": items})


def format_prereq_line(name: str, info: Mapping[str, Any]) -> str:
    """Format a single prerequisite row for human-readable doctor output."""
    mark = "✓" if info.get("ok") else "✗"
    if info.get("optional"):
        if info.get("available"):
            detail = str(info.get("version") or info.get("path") or info.get("bindHost") or "available")
            if info.get("colocatedRepo"):
                detail = f"{detail}, colocated"
            return f"  {mark} {name}: optional ({detail})"
        return f"  {mark} {name}: optional (not available)" if "entrypoint" in info else f"  {mark} {name}: optional (not installed)"
    if "bindHost" in info:
        host = str(info.get("bindHost") or "127.0.0.1")
        suffix = "" if info.get("available") else " (bind failed)"
        return f"  {mark} {name}: {host}{suffix}"
    return f"  {mark} {name}: {info.get('version') or info.get('path') or 'missing'}"
