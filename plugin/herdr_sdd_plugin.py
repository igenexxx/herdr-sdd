#!/usr/bin/env python3
"""Native Herdr 0.9.5+ plugin entrypoint for Herdr SDD Stack actions, panes, and link handlers."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

CmdRunner = Callable[[Sequence[str], str | None, float], tuple[int, str, str]]

PLUGIN_ID = "herdr-sdd"
MAX_ARTIFACT_LINES = 400
MAX_ARTIFACT_BYTES = 262_144
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_SAFE_ID_RE = re.compile(r"[A-Za-z0-9_%][A-Za-z0-9_%:./-]{0,127}")
_SECRET_DIRS: frozenset[str] = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
_SECRET_SUBPATHS: tuple[tuple[str, str], ...] = ((".config", "gh"), (".config", "gcloud"), (".docker", "config.json"))
_SECRET_NAMES: frozenset[str] = frozenset({".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml"})
_SECRET_EXTS: tuple[str, ...] = (".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx")
_SAFE_ENV_NAMES: frozenset[str] = frozenset({".env.example", ".env.sample"})


def _safe_id(raw: Any) -> str | None:
    val = str(raw or "").strip(" ")
    return val if val and ".." not in val and _SAFE_ID_RE.fullmatch(val) else None


@dataclass(frozen=True)
class PluginDeps:
    """Injectable runtime boundary for deterministic plugin command execution and tests."""

    env: Mapping[str, str]
    cwd: str
    run_cmd: CmdRunner
    stdout: TextIO
    stderr: TextIO


def _default_run_cmd(cmd: Sequence[str], cwd: str | None, timeout: float) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def default_deps() -> PluginDeps:
    """Construct production PluginDeps bound to live env, cwd, and stdio streams."""
    return PluginDeps(env=dict(os.environ), cwd=os.getcwd(), run_cmd=_default_run_cmd, stdout=sys.stdout, stderr=sys.stderr)


def parse_plugin_context(env: Mapping[str, str]) -> dict[str, Any]:
    """Decode HERDR_PLUGIN_CONTEXT_JSON safely, returning {} on absent/invalid JSON."""
    raw = str(env.get("HERDR_PLUGIN_CONTEXT_JSON") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def resolve_runtime_paths(deps: PluginDeps) -> tuple[Path, Path, str, dict[str, Any]]:
    """Resolve (workspace_dir, plugin_root, herdr_bin, context) from Herdr plugin env."""
    ctx = parse_plugin_context(deps.env)
    ws_raw = str(ctx.get("focused_pane_cwd") or ctx.get("workspace_cwd") or deps.cwd or os.getcwd())
    root_raw = str(deps.env.get("HERDR_PLUGIN_ROOT") or "").strip()
    plugin_root = Path(root_raw).expanduser().resolve() if root_raw else Path(__file__).resolve().parent.parent
    herdr_bin = str(deps.env.get("HERDR_BIN_PATH") or "herdr").strip() or "herdr"
    return (Path(ws_raw).expanduser(), plugin_root, herdr_bin, ctx)


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _render_dashboard_text(ws: Path, plugin_root: Path, cols: int, rows: int, plan_path: str = "") -> str:
    hud_src = str(plugin_root / "skills" / "herdr-hud" / "src")
    if hud_src not in sys.path:
        sys.path.insert(0, hud_src)
    from herdr_hud.sdd import render_sdd_dashboard

    lines = render_sdd_dashboard(str(ws), {}, cols, rows, plan_path=plan_path)
    if lines:
        return "\n".join(lines)
    return f"Herdr SDD Dashboard — {ws}\nNo active SDD change pack or .orchestrator/state.json found in this workspace."


def _open_plugin_pane(deps: PluginDeps, herdr_bin: str, entrypoint: str, ws: Path) -> bool:
    cmd = [herdr_bin, "plugin", "pane", "open", "--plugin", PLUGIN_ID, "--entrypoint", entrypoint, "--focus", "--cwd", str(ws)]
    rc, out, _ = deps.run_cmd(cmd, str(ws), 5.0)
    if rc == 0:
        if out.strip():
            print(out.rstrip(), file=deps.stdout)
        return True
    return False


def _emit_streams(deps: PluginDeps, out: str, err: str) -> None:
    if out:
        deps.stdout.write(out)
    if err:
        deps.stderr.write(err)


def _cmd_dashboard(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, plugin_root, herdr_bin, _ = resolve_runtime_paths(deps)
    if not args.no_herdr and _open_plugin_pane(deps, herdr_bin, "sdd-dashboard", ws):
        return 0
    cols = args.cols or shutil.get_terminal_size((110, 30)).columns
    print(_render_dashboard_text(ws, plugin_root, cols, args.rows or 24, args.plan or ""), file=deps.stdout)
    return 0


def _cmd_pane_dashboard(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, plugin_root, _, _ = resolve_runtime_paths(deps)
    cols = args.cols or shutil.get_terminal_size((110, 30)).columns
    print(_render_dashboard_text(ws, plugin_root, cols, args.rows or 24, args.plan or ""), file=deps.stdout)
    return 0


def _match_unit_for_worktree(state: Mapping[str, Any], worktree: Path) -> Mapping[str, Any] | None:
    real_wt = os.path.realpath(str(worktree))
    for unit in state.get("units") or []:
        if isinstance(unit, Mapping):
            u_wt = str(unit.get("worktree") or "").strip()
            if u_wt and os.path.realpath(u_wt) == real_wt:
                return unit
    return None


def _cmd_verify_branch(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, plugin_root, _, _ = resolve_runtime_paths(deps)
    state = _read_json_dict(ws / ".orchestrator" / "state.json")
    wt = Path(args.worktree).expanduser() if args.worktree else ws
    matched = _match_unit_for_worktree(state, wt)
    raw_base = args.base or str(state.get("baseBranch") or "main")
    raw_unit = args.unit or (str(matched.get("id") or "") if matched else "")
    base, unit_id = _safe_id(raw_base), (_safe_id(raw_unit) if raw_unit else None)
    if not base or (raw_unit and not unit_id):
        print(f"ERROR: Rejected unsafe verify-branch argument (base={raw_base!r}, unit={raw_unit!r})", file=deps.stderr)
        return 2
    plan = args.plan or str(state.get("planPath") or "").strip()
    allow_imm = bool(args.allow_immutable or (matched and matched.get("allowImmutableEdits")))
    orch_guard = plugin_root / "skills" / "herdr-orchestrate" / "scripts" / "orch-guard.py"
    cmd = [sys.executable, str(orch_guard), "verify-branch", "--base", base, "--worktree", str(wt)]
    if plan:
        plan_p = Path(plan)
        cmd.extend(["--plan", str(plan_p if plan_p.is_absolute() else (ws / plan_p))])
    if unit_id:
        cmd.extend(["--unit", unit_id])
    if allow_imm:
        cmd.append("--allow-immutable")
    rc, out, err = deps.run_cmd(cmd, str(ws), 30.0)
    _emit_streams(deps, out, err)
    return rc


def _find_blocked_in_state(state: Mapping[str, Any]) -> tuple[str | None, str | None, str]:
    for unit in state.get("units") or []:
        if not isinstance(unit, Mapping) or str(unit.get("status") or "").lower() not in ("blocked", "failed"):
            continue
        pane_id = _safe_id(unit.get("paneId") or unit.get("pane_id"))
        tab_id = _safe_id(unit.get("tabId") or unit.get("tab_id"))
        if pane_id or tab_id:
            return (pane_id, tab_id, f"unit {unit.get('id', '?')} ({unit.get('status')})")
    return (None, None, "")


def _find_blocked_in_snapshot(
    deps: PluginDeps, herdr_bin: str, ws: Path, ctx: Mapping[str, Any],
) -> tuple[str | None, str | None, str]:
    rc, out, _ = deps.run_cmd([herdr_bin, "api", "snapshot"], str(ws), 4.0)
    if rc != 0 or not out.strip():
        return (None, None, "")
    try:
        data = json.loads(out)
    except ValueError:
        return (None, None, "")
    snap = data.get("result", {}).get("snapshot", data.get("snapshot", data))
    agents = snap.get("agents") if isinstance(snap, Mapping) else []
    ws_id = str(ctx.get("workspace_id") or "")
    blocked = [a for a in (agents if isinstance(agents, list) else []) if isinstance(a, Mapping) and str(a.get("agent_status") or "").lower() == "blocked"]
    blocked.sort(key=lambda a: (0 if ws_id and a.get("workspace_id") == ws_id else 1))
    for agent in blocked:
        pane_id, tab_id = _safe_id(agent.get("pane_id")), _safe_id(agent.get("tab_id"))
        if pane_id or tab_id:
            return (pane_id, tab_id, f"agent {agent.get('agent', '?')} ({pane_id or tab_id})")
    return (None, None, "")


def _cmd_jump_blocked(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, _, herdr_bin, ctx = resolve_runtime_paths(deps)
    pane_id, tab_id, label = _find_blocked_in_state(_read_json_dict(ws / ".orchestrator" / "state.json"))
    if not pane_id and not tab_id:
        pane_id, tab_id, label = _find_blocked_in_snapshot(deps, herdr_bin, ws, ctx)
    if not pane_id and not tab_id:
        msg = "No blocked or failed SDD unit pane found."
        print(json.dumps({"ok": False, "error": msg}) if args.json else msg, file=deps.stdout if args.json else deps.stderr)
        return 1
    focused, detail = False, ""
    if pane_id:
        rc, out, err = deps.run_cmd([herdr_bin, "agent", "focus", pane_id], str(ws), 4.0)
        focused, detail = (rc == 0), (out or err).strip()
    if not focused and tab_id:
        rc, out, err = deps.run_cmd([herdr_bin, "tab", "focus", tab_id], str(ws), 4.0)
        focused, detail = (rc == 0), (out or err).strip()
    payload = {"ok": focused, "paneId": pane_id, "tabId": tab_id, "target": label, "detail": detail}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False), file=deps.stdout)
    elif focused:
        print(f"Focused {label} ({pane_id or tab_id})", file=deps.stdout)
    else:
        print(f"Failed to focus {label}: {detail}", file=deps.stderr)
    return 0 if focused else 1


def _cmd_doctor(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, plugin_root, _, _ = resolve_runtime_paths(deps)
    flags = [f for f, on in (("--json", args.json), ("--fix-integrations", args.fix_integrations), ("--install-missing", args.install_missing), ("--strict", args.strict)) if on]
    rc, out, err = deps.run_cmd([sys.executable, str(plugin_root / "plugin" / "doctor.py"), *flags], str(ws), 20.0)
    _emit_streams(deps, out, err)
    return rc


def _cmd_pane_doctor(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, plugin_root, herdr_bin, _ = resolve_runtime_paths(deps)
    if not args.no_herdr and _open_plugin_pane(deps, herdr_bin, "sdd-doctor", ws):
        return 0
    rc, out, err = deps.run_cmd([sys.executable, str(plugin_root / "plugin" / "doctor.py"), *(["--json"] if args.json else [])], str(ws), 20.0)
    _emit_streams(deps, out, err)
    return rc


def _is_secret_relpath(rel_parts: tuple[str, ...]) -> bool:
    low = tuple(p.lower() for p in rel_parts)
    if any(part in _SECRET_DIRS for part in low):
        return True
    if any(low[i : i + len(sub)] == sub for sub in _SECRET_SUBPATHS for i in range(len(low) - len(sub) + 1)):
        return True
    name = low[-1] if low else ""
    if name in _SECRET_NAMES or any(name.endswith(ext) for ext in _SECRET_EXTS):
        return True
    return name == ".env" or (name.startswith(".env.") and name not in _SAFE_ENV_NAMES)


def validate_artifact_path(workspace_dir: Path, raw_target: str) -> Path:
    """Validate that raw_target resolves to a safe regular non-secret file inside workspace_dir."""
    cleaned = raw_target.strip()
    if not cleaned or "\x00" in cleaned or _SCHEME_RE.match(cleaned):
        raise ValueError("Invalid artifact path")
    raw_name = Path(cleaned).name
    if not raw_name or raw_name in (".", "..") or raw_name.startswith(("-", "+")):
        raise ValueError(f"Rejected unsafe artifact basename: {raw_name!r}")
    real_ws = os.path.realpath(str(workspace_dir))
    cand = Path(cleaned) if Path(cleaned).is_absolute() else (Path(real_ws) / cleaned)
    real_target = os.path.realpath(str(cand))
    try:
        inside = os.path.commonpath([real_ws, real_target]) == real_ws and real_target != real_ws
    except ValueError:
        inside = False
    if not inside:
        raise ValueError(f"Path escapes workspace root: {raw_target!r}")
    resolved_path = Path(real_target)
    if resolved_path.name.startswith(("-", "+")):
        raise ValueError(f"Rejected unsafe resolved basename: {resolved_path.name!r}")
    if not os.path.isfile(real_target) or not stat.S_ISREG(os.stat(real_target).st_mode):
        raise ValueError(f"Artifact is not a regular file: {raw_target!r}")
    if _is_secret_relpath(resolved_path.relative_to(Path(real_ws)).parts):
        raise ValueError(f"Blocked secret artifact path: {raw_target!r}")
    return resolved_path


def _cmd_open_artifact(args: argparse.Namespace, deps: PluginDeps) -> int:
    ws, _, _, ctx = resolve_runtime_paths(deps)
    raw = args.path or str(ctx.get("clicked_url") or ctx.get("selected_text") or ctx.get("selection") or "")
    try:
        target = validate_artifact_path(ws, raw)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=deps.stderr)
        return 1
    limit = min(max(1, int(args.max_lines)), MAX_ARTIFACT_LINES)
    with target.open("r", encoding="utf-8", errors="replace") as handle:
        chunk = handle.read(MAX_ARTIFACT_BYTES + 1)
    lines = chunk[:MAX_ARTIFACT_BYTES].splitlines()
    if lines[:limit]:
        print("\n".join(lines[:limit]), file=deps.stdout)
    if len(lines) > limit or len(chunk) > MAX_ARTIFACT_BYTES:
        print(f"\n... [truncated at {limit} lines]", file=deps.stdout)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herdr-sdd-plugin", description="Native Herdr SDD Stack plugin CLI.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_txt in (("dashboard", "Open SDD dashboard popup (or print fallback)."), ("pane-dashboard", "Render SDD dashboard inside popup pane.")):
        p = sub.add_parser(name, help=help_txt)
        if name == "dashboard":
            p.add_argument("--no-herdr", action="store_true", help="Render text dashboard without invoking herdr.")
        p.add_argument("--cols", type=int, default=0)
        p.add_argument("--rows", type=int, default=24)
        p.add_argument("--plan", default="")
    p_ver = sub.add_parser("verify-branch", help="Run orch-guard verify-branch for current workspace.")
    for opt, kw in (("--base", {}), ("--plan", {}), ("--unit", {}), ("--worktree", {}), ("--allow-immutable", {"action": "store_true"})):
        p_ver.add_argument(opt, **kw)
    sub.add_parser("jump-blocked", help="Focus first blocked or failed SDD worker pane.").add_argument("--json", action="store_true")
    p_doc = sub.add_parser("doctor", help="Run 24-harness SDD doctor.")
    for opt in ("--json", "--fix-integrations", "--install-missing", "--strict"):
        p_doc.add_argument(opt, action="store_true")
    p_pdoc = sub.add_parser("pane-doctor", help="Open SDD doctor split pane (or run fallback).")
    p_pdoc.add_argument("--no-herdr", action="store_true")
    p_pdoc.add_argument("--json", action="store_true")
    p_art = sub.add_parser("open-artifact", help="Safely display a workspace SDD artifact read-only.")
    p_art.add_argument("path", nargs="?", default="")
    p_art.add_argument("--max-lines", type=int, default=MAX_ARTIFACT_LINES)
    return parser


_HANDLERS: Mapping[str, Callable[[argparse.Namespace, PluginDeps], int]] = {
    "dashboard": _cmd_dashboard, "pane-dashboard": _cmd_pane_dashboard, "verify-branch": _cmd_verify_branch,
    "jump-blocked": _cmd_jump_blocked, "doctor": _cmd_doctor, "pane-doctor": _cmd_pane_doctor, "open-artifact": _cmd_open_artifact,
}


def main(argv: Sequence[str] | None = None, *, deps: PluginDeps | None = None) -> int:
    args = _build_parser().parse_args(argv)
    return _HANDLERS[args.command](args, deps or default_deps())


if __name__ == "__main__":
    raise SystemExit(main())
