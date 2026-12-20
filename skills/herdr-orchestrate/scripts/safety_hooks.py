"""Pre-execution safety hooks, OS sandbox probing, and git/Herdr worktree initialization."""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from branch_guard import DEFAULT_IMMUTABLE_GLOBS, _read_json_optional, _run_git
from event_log import ensure_private_dir, record_event
from harness_probe import _write_json_atomic

__all__ = [
    "EXCLUDE_ENTRIES", "ensure_git_excludes", "init_worktree", "install_safety_hooks",
    "probe_os_sandbox", "resolve_git_common_dir", "validate_branch_name",
]

CmdRunnerFn = Callable[[list[str], float, str | None], tuple[int, str, str]]

EXCLUDE_ENTRIES: tuple[str, ...] = (
    ".agents/hooks.json", ".claude/settings.local.json", ".github/hooks/herdr-sdd-guard.json",
    ".orchestrator/", ".evidence/",
)
_HOOK_REL_PATHS: Mapping[str, str] = {
    "agy": ".agents/hooks.json",
    "claude": ".claude/settings.local.json",
    "copilot": ".github/hooks/herdr-sdd-guard.json",
}
_SANDBOX_FLAGS: Mapping[str, tuple[str, ...]] = {"agy": ("--sandbox",), "codex": ("--sandbox", "workspace-write")}
_UNIT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_GUARD_SCRIPT = Path(__file__).resolve().parent / "pre_tool_guard.py"


def _exec_cmd(cmd: Sequence[str], *, timeout: float = 10.0, cwd: str | None = None, runner: CmdRunnerFn | None = None) -> tuple[int, str, str]:
    try:
        if runner is not None:
            return runner(list(cmd), timeout, cwd)
        proc = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def validate_branch_name(branch: str, *, runner: CmdRunnerFn | None = None) -> str:
    """Validate git branch name, rejecting leading '-' and invalid ref formats."""
    cleaned = str(branch or "").strip()
    if not cleaned or cleaned.startswith("-"):
        raise ValueError(f"Invalid branch name (must be non-empty and not start with '-'): {branch!r}")
    rc, _, stderr = _exec_cmd(["git", "check-ref-format", "--branch", cleaned], timeout=5.0, runner=runner)
    if rc != 0:
        raise ValueError(f"Invalid git branch name '{cleaned}': {stderr.strip() or f'exit {rc}'}")
    return cleaned


def resolve_git_common_dir(worktree: Path) -> Path:
    """Return canonicalized <git-common-dir> for worktree."""
    res = _run_git(worktree, ["rev-parse", "--git-common-dir"])
    if res.returncode != 0 or not res.stdout.strip():
        raise ValueError(f"Failed to resolve git-common-dir for {worktree}: {res.stderr.strip()}")
    raw = Path(res.stdout.strip())
    return Path(os.path.realpath(str(raw if raw.is_absolute() else (worktree / raw))))


def ensure_git_excludes(git_common_dir: Path, entries: Sequence[str] = EXCLUDE_ENTRIES) -> Path:
    """Atomically add missing safety exclude patterns to <git-common-dir>/info/exclude under flock."""
    info_dir = git_common_dir / "info"
    info_dir.mkdir(parents=True, exist_ok=True)
    exclude_path, lock_path = info_dir / "exclude", info_dir / ".exclude.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            lines = exclude_path.read_text(encoding="utf-8").splitlines() if exclude_path.is_file() else []
            present = {ln.strip() for ln in lines if ln.strip()}
            missing = [item for item in entries if item not in present]
            if missing:
                fd, tmp_name = tempfile.mkstemp(prefix=".exclude.", suffix=".tmp", dir=str(info_dir))
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as out:
                        out.write("\n".join([*lines, *missing]) + "\n")
                    os.replace(tmp_path, exclude_path)
                except Exception:
                    tmp_path.unlink(missing_ok=True)
                    raise
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    return exclude_path


def probe_os_sandbox(
    *, platform_name: str | None = None, runner: CmdRunnerFn | None = None,
    sandbox_exec_exists: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Run live functional OS sandbox check (bwrap on Linux/WSL, /usr/bin/sandbox-exec on macOS)."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("linux"):
        rc, _, stderr = _exec_cmd(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "/bin/true"], timeout=2.0, runner=runner)
        return {"available": rc == 0, "backend": "bwrap", "reason": "bwrap operational" if rc == 0 else (stderr.strip() or f"bwrap exit {rc}")}
    if plat == "darwin":
        checker = sandbox_exec_exists or (lambda p: os.path.isfile(p) and os.access(p, os.X_OK))
        ok = bool(checker("/usr/bin/sandbox-exec"))
        return {"available": ok, "backend": "sandbox-exec", "reason": "/usr/bin/sandbox-exec available" if ok else "/usr/bin/sandbox-exec not found"}
    return {"available": False, "backend": "none", "reason": f"unsupported platform: {plat}"}


def _guard_cmd(policy_path: Path, dialect: str) -> str:
    return f"python3 {shlex.quote(str(_GUARD_SCRIPT))} --policy {shlex.quote(str(policy_path))} --dialect {dialect}"


def _is_our_hook(item: Any) -> bool:
    return isinstance(item, Mapping) and "pre_tool_guard.py" in json.dumps(item, ensure_ascii=False)


def _load_existing_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _merge_hook_config(kind: str, target_path: Path, policy_path: Path, *, sandbox_enabled: bool, no_sandbox: bool) -> dict[str, Any]:
    existing = _load_existing_json_dict(target_path)
    cmd = _guard_cmd(policy_path, kind)
    if kind == "agy":
        existing["herdr-sdd-guard"] = {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd, "timeout": 10}]}]}
        return existing
    if kind == "claude":
        hooks = dict(existing.get("hooks")) if isinstance(existing.get("hooks"), Mapping) else {}
        prev = [e for e in (hooks.get("PreToolUse") or []) if not _is_our_hook(e)] if isinstance(hooks.get("PreToolUse"), list) else []
        hooks["PreToolUse"] = [*prev, {"matcher": "*", "hooks": [{"type": "command", "command": cmd}]}]
        existing["hooks"] = hooks
        if sandbox_enabled:
            sb = dict(existing.get("sandbox")) if isinstance(existing.get("sandbox"), Mapping) else {}
            existing["sandbox"] = {**sb, "enabled": True}
        elif no_sandbox and existing.get("sandbox") == {"enabled": True}:
            existing.pop("sandbox", None)
        return existing
    hooks = dict(existing.get("hooks")) if isinstance(existing.get("hooks"), Mapping) else {}
    prev = [e for e in (hooks.get("preToolUse") or []) if not _is_our_hook(e)] if isinstance(hooks.get("preToolUse"), list) else []
    hooks["preToolUse"] = [*prev, {"type": "command", "bash": cmd, "timeoutSec": 10}]
    return {**existing, "version": int(existing.get("version", 1)), "hooks": hooks}


def _classify_safety_tier(kind: str, hook_support: str, sandbox_enabled: bool) -> str:
    has_hook = hook_support == "pre-tool-use"
    if kind in {"agy", "claude"}:
        return "hook+sandbox" if (has_hook and sandbox_enabled) else ("hook-only" if has_hook else ("sandbox-only" if sandbox_enabled else "post-hoc-only"))
    if kind == "copilot":
        return "hook-only" if has_hook else "post-hoc-only"
    if kind == "codex":
        return "sandbox-only" if sandbox_enabled else "post-hoc-only"
    return "post-hoc-only"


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


def install_safety_hooks(
    *, worktree: Path, unit: Mapping[str, Any], plan: Mapping[str, Any], kind: str,
    no_sandbox: bool = False, platform_name: str | None = None,
    runner: CmdRunnerFn | None = None, sandbox_exec_exists: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Install policy outside worktree, configure dialect hook, update excludes, and probe OS sandbox."""
    git_common_dir = resolve_git_common_dir(worktree)
    ensure_git_excludes(git_common_dir)
    policy_path = _write_policy(git_common_dir.parent / ".orchestrator" / "policies", unit, plan, worktree)

    probe = probe_os_sandbox(platform_name=platform_name, runner=runner, sandbox_exec_exists=sandbox_exec_exists)
    sandbox_enabled = bool(probe["available"]) and not no_sandbox
    sandbox_flags = list(_SANDBOX_FLAGS.get(kind, ())) if sandbox_enabled else []
    warnings: list[str] = []
    if not no_sandbox and not probe["available"]:
        warnings.append(f"OS sandbox unavailable ({probe['backend']}: {probe['reason']}); degrading cleanly")

    rel_hook, hook_path = _HOOK_REL_PATHS.get(kind), None
    if rel_hook is None:
        hook_support = "post-hoc-only"
    elif _run_git(worktree, ["ls-files", "--error-unmatch", "--", rel_hook]).returncode == 0:
        hook_support = "conflict-tracked-hook"
        warnings.append(f"Skipped installing {kind} hook at '{rel_hook}': file is tracked by git")
    else:
        target = worktree / rel_hook
        _write_json_atomic(target, _merge_hook_config(kind, target, policy_path, sandbox_enabled=sandbox_enabled, no_sandbox=no_sandbox))
        hook_support, hook_path = "pre-tool-use", str(target)

    linked = (worktree / ".git").is_file()
    return {
        "gitCommonDir": str(git_common_dir), "policyPath": str(policy_path), "hookPath": hook_path,
        "hookSupport": hook_support, "safetyTier": _classify_safety_tier(kind, hook_support, sandbox_enabled),
        "sandbox": {
            "enabled": sandbox_enabled, "available": bool(probe["available"]), "backend": probe["backend"],
            "noSandbox": bool(no_sandbox), "flags": sandbox_flags, "reason": probe["reason"],
            "gitCommonDir": str(git_common_dir), "linkedWorktree": linked,
            "writableExtraPaths": [str(git_common_dir)] if linked else [],
            "note": "Linked git worktrees require write access to gitCommonDir for git operations." if linked else "",
        },
        "warnings": warnings,
    }


def _find_repo_root(start: Path) -> Path:
    for cand in (start, Path.cwd()):
        res = _run_git(cand, ["rev-parse", "--show-toplevel"])
        if res.returncode == 0 and res.stdout.strip():
            return Path(os.path.realpath(res.stdout.strip()))
    return Path(os.path.realpath(str(start)))


def _create_worktree(
    *, repo_root: Path, worktree: Path, branch: str, base_branch: str,
    use_herdr: bool, env_map: Mapping[str, str], herdr_runner: CmdRunnerFn | None,
) -> tuple[str, list[str]]:
    if (worktree / ".git").exists():
        return ("existing", [])
    warnings: list[str] = []
    want_herdr = use_herdr and str(env_map.get("HERDR_ENV", "")) == "1"
    if want_herdr:
        cmd = ["herdr", "worktree", "create", "--branch", branch, "--base", base_branch, "--path", str(worktree), "--no-focus", "--trust-repository"]
        hrc, _, herr = _exec_cmd(cmd, timeout=20.0, cwd=str(repo_root), runner=herdr_runner)
        if hrc == 0:
            return ("herdr", warnings)
        warnings.append(f"herdr worktree create failed ({herr.strip() or f'exit {hrc}'}); fell back to git worktree add")
    grc, _, gerr = _exec_cmd(["git", "-C", str(repo_root), "worktree", "add", "-b", branch, str(worktree), base_branch], timeout=20.0)
    if grc != 0:
        raise ValueError(f"git worktree add failed: {gerr.strip() or f'exit {grc}'}")
    return ("git-fallback" if want_herdr else "git", warnings)


def init_worktree(
    *, plan_path: Path, unit_id: str, worktree: Path, branch: str,
    base: str | None = None, kind: str | None = None, use_herdr_worktree: bool = False,
    no_sandbox: bool = False, decisions_path: Path | None = None, state_path: Path | None = None,
    env: Mapping[str, str] | None = None, platform_name: str | None = None,
    herdr_runner: CmdRunnerFn | None = None, sandbox_runner: CmdRunnerFn | None = None,
    sandbox_exec_exists: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Create worktree (Herdr native or git fallback), install Safety 2.0 hooks/sandbox, and log events."""
    env_map = os.environ if env is None else env
    clean_branch = validate_branch_name(branch)
    plan = _read_json_optional(plan_path)
    if not plan or not isinstance(plan.get("units"), list):
        raise ValueError(f"Invalid or missing plan.json at {plan_path}")
    unit = next((u for u in plan["units"] if isinstance(u, Mapping) and str(u.get("id", "")) == unit_id), None)
    if unit is None:
        raise ValueError(f"Unknown unit '{unit_id}' in {plan_path}")
    base_branch = str(base or plan.get("baseBranch") or "main").strip()
    if not base_branch or base_branch.startswith("-"):
        raise ValueError(f"Invalid base branch: {base_branch!r}")
    resolved_kind = str(kind or unit.get("kind") or plan.get("defaultKind") or "agy").strip()

    wt_method, warnings = _create_worktree(
        repo_root=_find_repo_root(plan_path.resolve().parent), worktree=worktree,
        branch=clean_branch, base_branch=base_branch, use_herdr=use_herdr_worktree,
        env_map=env_map, herdr_runner=herdr_runner,
    )
    safety = install_safety_hooks(
        worktree=worktree, unit=unit, plan=plan, kind=resolved_kind, no_sandbox=no_sandbox,
        platform_name=platform_name, runner=sandbox_runner, sandbox_exec_exists=sandbox_exec_exists,
    )
    warnings.extend(safety["warnings"])
    wt_real = os.path.realpath(str(worktree))
    orch_root = Path(safety["gitCommonDir"]).parent / ".orchestrator"
    resolved_state = state_path if state_path is not None else orch_root / "state.json"
    resolved_decisions = decisions_path if decisions_path is not None else resolved_state.parent / "decisions.md"

    if no_sandbox:
        ensure_private_dir(resolved_decisions.parent)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with resolved_decisions.open("a", encoding="utf-8") as handle:
            handle.write(f"- [{ts}] SANDBOX_DISABLED unit={unit_id} kind={resolved_kind} branch={clean_branch}: explicit --no-sandbox opt-out\n")
        record_event(
            resolved_state, event_type="sandbox.disabled", actor="lead", unit_id=unit_id,
            payload={"kind": resolved_kind, "branch": clean_branch, "decisionsPath": str(resolved_decisions)},
        )

    unit_patch = {
        "worktree": wt_real, "branch": clean_branch, "hookSupport": safety["hookSupport"],
        "safetyTier": safety["safetyTier"], "sandboxFlags": safety["sandbox"]["flags"],
    } if resolved_state.is_file() else None
    record_event(
        resolved_state, event_type="worktree.init", actor="lead", unit_id=unit_id, unit_patch=unit_patch,
        payload={
            "worktree": wt_real, "branch": clean_branch, "baseBranch": base_branch, "kind": resolved_kind,
            "worktreeMethod": wt_method, "policyPath": safety["policyPath"], "hookPath": safety["hookPath"],
            "hookSupport": safety["hookSupport"], "safetyTier": safety["safetyTier"], "noSandbox": bool(no_sandbox),
        },
    )
    return {
        "ok": True, "unitId": unit_id, "kind": resolved_kind, "branch": clean_branch, "baseBranch": base_branch,
        "worktree": wt_real, "worktreeMethod": wt_method, "gitCommonDir": safety["gitCommonDir"],
        "policyPath": safety["policyPath"], "hookPath": safety["hookPath"], "hookSupport": safety["hookSupport"],
        "safetyTier": safety["safetyTier"], "sandbox": safety["sandbox"], "warnings": warnings,
    }
