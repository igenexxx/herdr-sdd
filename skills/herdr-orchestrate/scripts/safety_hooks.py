"""Pre-execution safety hooks, OS sandbox probing, and git/jj/Herdr worktree initialization."""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from branch_guard import DEFAULT_IMMUTABLE_GLOBS, _read_json_optional
from event_log import ensure_private_dir, record_event
from harness_probe import _write_json_atomic
from vcs_adapter import (
    VcsRunnerFn,
    create_vcs_adapter,
    detect_vcs_mode,
    exec_vcs_cmd,
    find_repo_root,
    resolve_git_common_dir,
    resolve_jj_repo_dir,
    validate_vcs_ref,
)

__all__ = [
    "EXCLUDE_ENTRIES", "ensure_git_excludes", "ensure_jj_excludes", "init_worktree",
    "install_safety_hooks", "probe_os_sandbox", "resolve_git_common_dir", "validate_branch_name",
]

CmdRunnerFn = VcsRunnerFn
EXCLUDE_ENTRIES: tuple[str, ...] = (
    ".agents/hooks.json", ".claude/settings.local.json", ".github/hooks/herdr-sdd-guard.json",
    ".orchestrator/", ".evidence/",
)
_HOOK_REL_PATHS: Mapping[str, str] = {
    "agy": ".agents/hooks.json", "claude": ".claude/settings.local.json", "copilot": ".github/hooks/herdr-sdd-guard.json",
}
_SANDBOX_FLAGS: Mapping[str, tuple[str, ...]] = {"agy": ("--sandbox",), "codex": ("--sandbox", "workspace-write")}
_UNIT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SECTION_RE = re.compile(r"^\s*\[(\[?)([^\[\]]+)\1\]\s*(?:#.*)?$")
_AUTO_TRACK_KEY_RE = re.compile(r"^\s*auto-track\s*=")
_DOTTED_SNAP_RE = re.compile(r"^\s*snapshot\s*(?:(\.\s*auto-track\s*=)|(\.)|=)")
_AUTO_TRACK_RE = re.compile(r"""^(\s*(?:snapshot\s*\.\s*)?auto-track\s*=\s*)(?:"(?!"")((?:[^"\\]|\\.)*)"|'(?!'')([^']*)')(\s*(?:#.*)?)$""")
_GUARD_SCRIPT = Path(__file__).resolve().parent / "pre_tool_guard.py"
_find_repo_root = find_repo_root


def validate_branch_name(branch: str, *, runner: CmdRunnerFn | None = None) -> str:
    """Validate git branch name, rejecting leading '-' and invalid ref formats."""
    cleaned = str(branch or "").strip()
    if not cleaned or cleaned.startswith("-"):
        raise ValueError(f"Invalid branch name (must be non-empty and not start with '-'): {branch!r}")
    rc, _, stderr = exec_vcs_cmd(["git", "check-ref-format", "--branch", cleaned], timeout=5.0, runner=runner)
    if rc != 0:
        raise ValueError(f"Invalid git branch name '{cleaned}': {stderr.strip() or f'exit {rc}'}")
    return cleaned


def _locked_update_lines(target: Path, lock_path: Path, transform: Callable[[list[str]], list[str] | None]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            updated = transform(target.read_text(encoding="utf-8").splitlines() if target.is_file() else [])
            if updated is not None:
                fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as out:
                        out.write("\n".join(updated) + "\n")
                    os.replace(tmp_name, target)
                except Exception:
                    Path(tmp_name).unlink(missing_ok=True)
                    raise
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    return target


def ensure_git_excludes(git_common_dir: Path, entries: Sequence[str] = EXCLUDE_ENTRIES) -> Path:
    """Atomically add missing safety exclude patterns to <git-common-dir>/info/exclude under flock."""
    info_dir = git_common_dir / "info"
    return _locked_update_lines(
        info_dir / "exclude", info_dir / ".exclude.lock",
        lambda lines: [*lines, *m] if (m := [e for e in entries if e not in {ln.strip() for ln in lines if ln.strip()}]) else None,
    )


def _merge_auto_track_line(line: str, norm: Sequence[str], neg_expr: str) -> str | None:
    if not (m := _AUTO_TRACK_RE.match(line)):
        return None
    val = m.group(2).replace('\\"', '"').replace("\\\\", "\\") if m.group(2) is not None else m.group(3)
    if not (missing := [e for e in norm if f'"{e}"' not in val and f"'{e}'" not in val]):
        return None
    add_u = " | ".join(f'"{e}"' for e in missing)
    new_val = neg_expr if not val.strip() else (f"~({val[2:-1]} | {add_u})" if (val.startswith("~(") and val.endswith(")")) else f"({val}) & ~({add_u})")
    lit = json.dumps(new_val) if "'" in new_val else f"'{new_val}'"
    return f"{m.group(1)}{lit}{m.group(4)}"


def ensure_jj_excludes(jj_repo_dir: Path, entries: Sequence[str] = EXCLUDE_ENTRIES) -> Path:
    """Atomically write snapshot.auto-track exclusions to <primary>/.jj/repo/config.toml under flock."""
    norm = list(dict.fromkeys(e.strip().rstrip("/") for e in entries if e and e.strip()))
    neg_expr = "~(" + " | ".join(f'"{e}"' for e in norm) + ")"

    def _merge(lines: list[str]) -> list[str] | None:
        first_sec, last_dotted = next((i for i, ln in enumerate(lines) if _SECTION_RE.match(ln)), len(lines)), -1
        for i in range(first_sec):
            if dm := _DOTTED_SNAP_RE.match(lines[i]):
                if dm.group(1):
                    return [*lines[:i], upd, *lines[i + 1 :]] if (upd := _merge_auto_track_line(lines[i], norm, neg_expr)) else None
                if not dm.group(2):
                    return None
                last_dotted = i
        snap = next((i for i, ln in enumerate(lines) if (m := _SECTION_RE.match(ln)) and not m.group(1) and m.group(2).strip() == "snapshot"), -1)
        if snap < 0:
            if last_dotted >= 0:
                return [*lines[: last_dotted + 1], f"snapshot.auto-track = '{neg_expr}'", *lines[last_dotted + 1 :]]
            return [*(lines if not lines or not lines[-1].strip() else [*lines, ""]), "[snapshot]", f"auto-track = '{neg_expr}'"]
        end = next((i for i in range(snap + 1, len(lines)) if _SECTION_RE.match(lines[i])), len(lines))
        for i in range(snap + 1, end):
            if _AUTO_TRACK_KEY_RE.match(lines[i]):
                return [*lines[:i], upd, *lines[i + 1 :]] if (upd := _merge_auto_track_line(lines[i], norm, neg_expr)) else None
        return [*lines[: snap + 1], f"auto-track = '{neg_expr}'", *lines[snap + 1 :]]

    return _locked_update_lines(jj_repo_dir / "config.toml", jj_repo_dir / ".config.lock", _merge)


def probe_os_sandbox(
    *, platform_name: str | None = None, runner: CmdRunnerFn | None = None,
    sandbox_exec_exists: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Run live functional OS sandbox check (bwrap on Linux/WSL, /usr/bin/sandbox-exec on macOS)."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("linux"):
        rc, _, stderr = exec_vcs_cmd(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "/bin/true"], timeout=2.0, runner=runner)
        return {"available": rc == 0, "backend": "bwrap", "reason": "bwrap operational" if rc == 0 else (stderr.strip() or f"bwrap exit {rc}")}
    if plat == "darwin":
        ok = bool((sandbox_exec_exists or (lambda p: os.path.isfile(p) and os.access(p, os.X_OK)))("/usr/bin/sandbox-exec"))
        return {"available": ok, "backend": "sandbox-exec", "reason": "/usr/bin/sandbox-exec available" if ok else "/usr/bin/sandbox-exec not found"}
    return {"available": False, "backend": "none", "reason": f"unsupported platform: {plat}"}


def _guard_cmd(policy_path: Path, dialect: str) -> str:
    return f"python3 {shlex.quote(str(_GUARD_SCRIPT))} --policy {shlex.quote(str(policy_path))} --dialect {dialect}"


def _is_our_hook(item: Any) -> bool:
    return isinstance(item, Mapping) and "pre_tool_guard.py" in json.dumps(item, ensure_ascii=False)


def _load_existing_json_dict(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _merge_hook_config(kind: str, target_path: Path, policy_path: Path, *, sandbox_enabled: bool, no_sandbox: bool) -> dict[str, Any]:
    existing, cmd = _load_existing_json_dict(target_path), _guard_cmd(policy_path, kind)
    if kind == "agy":
        existing["herdr-sdd-guard"] = {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd, "timeout": 10}]}]}
        return existing
    hooks = dict(existing.get("hooks")) if isinstance(existing.get("hooks"), Mapping) else {}
    if kind == "claude":
        prev = [e for e in (hooks.get("PreToolUse") or []) if not _is_our_hook(e)] if isinstance(hooks.get("PreToolUse"), list) else []
        hooks["PreToolUse"] = [*prev, {"matcher": "*", "hooks": [{"type": "command", "command": cmd}]}]
        existing["hooks"] = hooks
        if sandbox_enabled:
            existing["sandbox"] = {**(dict(existing["sandbox"]) if isinstance(existing.get("sandbox"), Mapping) else {}), "enabled": True}
        elif no_sandbox and existing.get("sandbox") == {"enabled": True}:
            existing.pop("sandbox", None)
        return existing
    prev = [e for e in (hooks.get("preToolUse") or []) if not _is_our_hook(e)] if isinstance(hooks.get("preToolUse"), list) else []
    hooks["preToolUse"] = [*prev, {"type": "command", "bash": cmd, "timeoutSec": 10}]
    return {**existing, "version": int(existing.get("version", 1)), "hooks": hooks}


def _classify_safety_tier(kind: str, hook_support: str, sandbox_enabled: bool) -> str:
    has_hook = hook_support == "pre-tool-use"
    if kind in {"agy", "claude"}:
        return "hook+sandbox" if (has_hook and sandbox_enabled) else ("hook-only" if has_hook else ("sandbox-only" if sandbox_enabled else "post-hoc-only"))
    if kind == "copilot":
        return "hook-only" if has_hook else "post-hoc-only"
    return "sandbox-only" if (kind == "codex" and sandbox_enabled) else "post-hoc-only"


def _write_policy(policy_dir: Path, unit: Mapping[str, Any], plan: Mapping[str, Any], worktree: Path) -> Path:
    uid = str(unit.get("id") or "").strip()
    if not _UNIT_ID_RE.match(uid):
        raise ValueError(f"Invalid unitId for policy file: {uid!r}")
    ensure_private_dir(policy_dir.parent)
    ensure_private_dir(policy_dir)
    policy_path = policy_dir / f"unit-policy-{uid}.json"
    _write_json_atomic(policy_path, {
        "schemaVersion": "1.0", "unitId": uid, "mode": str(unit.get("mode") or "write"),
        "worktreeRoot": os.path.realpath(str(worktree)),
        "ownedPaths": [str(g) for g in (unit.get("ownedPaths") or [])],
        "immutablePaths": [str(g) for g in (plan.get("immutablePaths") or DEFAULT_IMMUTABLE_GLOBS)],
        "allowImmutableEdits": bool(unit.get("allowImmutableEdits", False)),
    })
    os.chmod(policy_path, 0o600)
    return policy_path


def _is_hook_tracked(worktree: Path, rel_hook: str, vcs_mode: str, vcs_runner: CmdRunnerFn | None) -> bool:
    if vcs_mode == "jj":
        rc, out, _ = exec_vcs_cmd(["jj", "-R", str(worktree), "file", "list", "--", rel_hook], timeout=5.0, runner=vcs_runner)
        return rc == 0 and any(ln.strip() == rel_hook for ln in out.splitlines())
    return exec_vcs_cmd(["git", "-C", str(worktree), "ls-files", "--error-unmatch", "--", rel_hook], timeout=5.0, runner=vcs_runner)[0] == 0


def _prepare_vcs_layout(
    worktree: Path, vcs_mode: str, vcs_runner: CmdRunnerFn | None,
) -> tuple[str, Path, Path | None, Path | None, bool, list[str], str]:
    resolved = detect_vcs_mode(worktree, vcs_mode)
    if resolved == "jj":
        primary, jj_dir, linked = resolve_jj_repo_dir(worktree)
        ensure_jj_excludes(jj_dir)
        git_dir = resolve_git_common_dir(primary, runner=vcs_runner) if (primary / ".git").exists() else None
        if git_dir is not None:
            ensure_git_excludes(git_dir)
        extra = [str(jj_dir), *([str(git_dir)] if git_dir else [])] if linked else []
        return (resolved, primary, git_dir, jj_dir, linked, extra, "Secondary jj workspaces require write access to primary .jj/repo (and colocated .git)." if linked else "")
    git_dir = resolve_git_common_dir(worktree, runner=vcs_runner)
    ensure_git_excludes(git_dir)
    linked = (worktree / ".git").is_file()
    return (resolved, git_dir.parent, git_dir, None, linked, [str(git_dir)] if linked else [], "Linked git worktrees require write access to gitCommonDir for git operations." if linked else "")


def install_safety_hooks(
    *, worktree: Path, unit: Mapping[str, Any], plan: Mapping[str, Any], kind: str, no_sandbox: bool = False,
    platform_name: str | None = None, runner: CmdRunnerFn | None = None,
    sandbox_exec_exists: Callable[[str], bool] | None = None, vcs_mode: str = "auto", vcs_runner: CmdRunnerFn | None = None,
) -> dict[str, Any]:
    """Install policy outside worktree, configure dialect hook, update excludes, and probe OS sandbox."""
    resolved_vcs, primary_repo, git_dir, jj_dir, linked, extra_paths, note = _prepare_vcs_layout(worktree, vcs_mode, vcs_runner)
    policy_path = _write_policy(primary_repo / ".orchestrator" / "policies", unit, plan, worktree)
    probe = probe_os_sandbox(platform_name=platform_name, runner=runner, sandbox_exec_exists=sandbox_exec_exists)
    sandbox_enabled = bool(probe["available"]) and not no_sandbox
    sandbox_flags = list(_SANDBOX_FLAGS.get(kind, ())) if sandbox_enabled else []
    warnings = [f"OS sandbox unavailable ({probe['backend']}: {probe['reason']}); degrading cleanly"] if (not no_sandbox and not probe["available"]) else []

    rel_hook, hook_path = _HOOK_REL_PATHS.get(kind), None
    if rel_hook is None:
        hook_support = "post-hoc-only"
    elif _is_hook_tracked(worktree, rel_hook, resolved_vcs, vcs_runner):
        hook_support = "conflict-tracked-hook"
        warnings.append(f"Skipped installing {kind} hook at '{rel_hook}': file is tracked by {resolved_vcs}")
    else:
        target = worktree / rel_hook
        _write_json_atomic(target, _merge_hook_config(kind, target, policy_path, sandbox_enabled=sandbox_enabled, no_sandbox=no_sandbox))
        hook_support, hook_path = "pre-tool-use", str(target)

    git_str, jj_str = (str(git_dir) if git_dir else None), (str(jj_dir) if jj_dir else None)
    return {
        "vcsMode": resolved_vcs, "primaryRepo": str(primary_repo), "gitCommonDir": git_str, "jjRepoDir": jj_str,
        "policyPath": str(policy_path), "hookPath": hook_path, "hookSupport": hook_support,
        "safetyTier": _classify_safety_tier(kind, hook_support, sandbox_enabled),
        "sandbox": {
            "enabled": sandbox_enabled, "available": bool(probe["available"]), "backend": probe["backend"],
            "noSandbox": bool(no_sandbox), "flags": sandbox_flags, "reason": probe["reason"],
            "gitCommonDir": git_str, "jjRepoDir": jj_str, "linkedWorktree": linked,
            "writableExtraPaths": extra_paths, "note": note,
        },
        "warnings": warnings,
    }


def _create_worktree(
    *, repo_root: Path, worktree: Path, branch: str, base_branch: str, vcs_mode: str,
    use_herdr: bool, env_map: Mapping[str, str], herdr_runner: CmdRunnerFn | None, vcs_runner: CmdRunnerFn | None,
) -> tuple[str, list[str]]:
    if vcs_mode == "jj":
        if (worktree / ".jj").is_dir():
            return ("existing", [])
        create_vcs_adapter(repo_root, "jj", runner=vcs_runner).create_workspace(repo_root, worktree, branch, base_branch)
        return ("jj", [])
    if (worktree / ".git").exists():
        return ("existing", [])
    warnings: list[str] = []
    want_herdr = use_herdr and str(env_map.get("HERDR_ENV", "")) == "1"
    if want_herdr:
        cmd = ["herdr", "worktree", "create", "--branch", branch, "--base", base_branch, "--path", str(worktree), "--no-focus", "--trust-repository"]
        hrc, _, herr = exec_vcs_cmd(cmd, timeout=20.0, cwd=str(repo_root), runner=herdr_runner)
        if hrc == 0:
            return ("herdr", warnings)
        warnings.append(f"herdr worktree create failed ({herr.strip() or f'exit {hrc}'}); fell back to git worktree add")
    create_vcs_adapter(repo_root, "git", runner=vcs_runner).create_workspace(repo_root, worktree, branch, base_branch)
    return ("git-fallback" if want_herdr else "git", warnings)


def init_worktree(
    *, plan_path: Path, unit_id: str, worktree: Path, branch: str, base: str | None = None,
    kind: str | None = None, use_herdr_worktree: bool = False, no_sandbox: bool = False,
    decisions_path: Path | None = None, state_path: Path | None = None, env: Mapping[str, str] | None = None,
    platform_name: str | None = None, herdr_runner: CmdRunnerFn | None = None, sandbox_runner: CmdRunnerFn | None = None,
    sandbox_exec_exists: Callable[[str], bool] | None = None, vcs_mode: str = "auto", vcs_runner: CmdRunnerFn | None = None,
) -> dict[str, Any]:
    """Create workspace (git/jj/Herdr), install Safety 2.0 hooks/sandbox, and log audit events."""
    env_map, plan = (os.environ if env is None else env), _read_json_optional(plan_path)
    if not plan or not isinstance(plan.get("units"), list):
        raise ValueError(f"Invalid or missing plan.json at {plan_path}")
    unit = next((u for u in plan["units"] if isinstance(u, Mapping) and str(u.get("id", "")) == unit_id), None)
    if unit is None:
        raise ValueError(f"Unknown unit '{unit_id}' in {plan_path}")
    repo_root = find_repo_root(plan_path.resolve().parent)
    resolved_vcs = detect_vcs_mode(repo_root, vcs_mode if vcs_mode != "auto" else str(plan.get("vcsMode") or "auto"))
    clean_branch = validate_vcs_ref(branch, label="workspace name") if resolved_vcs == "jj" else validate_branch_name(branch)
    base_branch = validate_vcs_ref(str(base or plan.get("baseBranch") or "main").strip(), label="base branch")
    resolved_kind = str(kind or unit.get("kind") or plan.get("defaultKind") or "agy").strip()

    wt_method, warnings = _create_worktree(
        repo_root=repo_root, worktree=worktree, branch=clean_branch, base_branch=base_branch, vcs_mode=resolved_vcs,
        use_herdr=use_herdr_worktree, env_map=env_map, herdr_runner=herdr_runner, vcs_runner=vcs_runner,
    )
    safety = install_safety_hooks(
        worktree=worktree, unit=unit, plan=plan, kind=resolved_kind, no_sandbox=no_sandbox, platform_name=platform_name,
        runner=sandbox_runner, sandbox_exec_exists=sandbox_exec_exists, vcs_mode=resolved_vcs, vcs_runner=vcs_runner,
    )
    warnings.extend(safety["warnings"])
    wt_real, orch_root = os.path.realpath(str(worktree)), Path(safety["primaryRepo"]) / ".orchestrator"
    resolved_state = state_path if state_path is not None else orch_root / "state.json"
    resolved_decisions = decisions_path if decisions_path is not None else resolved_state.parent / "decisions.md"

    if no_sandbox:
        ensure_private_dir(resolved_decisions.parent)
        with resolved_decisions.open("a", encoding="utf-8") as handle:
            handle.write(f"- [{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] SANDBOX_DISABLED unit={unit_id} kind={resolved_kind} branch={clean_branch}: explicit --no-sandbox opt-out\n")
        record_event(resolved_state, event_type="sandbox.disabled", actor="lead", unit_id=unit_id, payload={"kind": resolved_kind, "branch": clean_branch, "decisionsPath": str(resolved_decisions)})

    unit_patch = {"worktree": wt_real, "branch": clean_branch, "hookSupport": safety["hookSupport"], "safetyTier": safety["safetyTier"], "sandboxFlags": safety["sandbox"]["flags"]} if resolved_state.is_file() else None
    record_event(
        resolved_state, event_type="worktree.init", actor="lead", unit_id=unit_id, unit_patch=unit_patch,
        payload={"worktree": wt_real, "branch": clean_branch, "baseBranch": base_branch, "kind": resolved_kind, "vcsMode": resolved_vcs, "worktreeMethod": wt_method, "policyPath": safety["policyPath"], "hookPath": safety["hookPath"], "hookSupport": safety["hookSupport"], "safetyTier": safety["safetyTier"], "noSandbox": bool(no_sandbox)},
    )
    return {
        "ok": True, "unitId": unit_id, "kind": resolved_kind, "vcsMode": resolved_vcs, "branch": clean_branch,
        "baseBranch": base_branch, "worktree": wt_real, "worktreeMethod": wt_method, "gitCommonDir": safety["gitCommonDir"],
        "jjRepoDir": safety["jjRepoDir"], "policyPath": safety["policyPath"], "hookPath": safety["hookPath"],
        "hookSupport": safety["hookSupport"], "safetyTier": safety["safetyTier"], "sandbox": safety["sandbox"], "warnings": warnings,
    }
