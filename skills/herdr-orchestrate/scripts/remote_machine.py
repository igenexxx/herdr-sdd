"""Remote SSH machine discovery, validation, and dry-run placement planner for herdr --machine."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from vcs_adapter import validate_vcs_ref

__all__ = [
    "REMOTE_ALLOWED_SUBCOMMANDS", "MachineRunnerFn", "RemoteMachineError",
    "build_remote_herdr_argv", "plan_remote_placement", "probe_machines",
    "register_remote_subcommands", "run_remote_plan",
    "validate_machine_label", "validate_remote_cwd", "validate_unit_remote_fields",
]

REMOTE_ALLOWED_SUBCOMMANDS: frozenset[str] = frozenset({"workspace", "tab", "pane", "agent", "worktree", "api"})
_MACHINE_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z", re.ASCII)
_REMOTE_CWD_RE = re.compile(r"^(?:~/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}\Z", re.ASCII)
_UNIT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z", re.ASCII)
_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}\Z", re.ASCII)
_SAFE_ROLE_RE = re.compile(r"[^A-Za-z0-9_-]+")
_FORBIDDEN_HOME_DOTDIRS: frozenset[str] = frozenset({".gemini", ".claude", ".cursor", ".ssh", ".aws"})
_REACHABLE_STATUSES: frozenset[str] = frozenset({"reachable", "connected", "online", "ready", "ok", "up"})
_BOOL_REACH: tuple[tuple[str, str, str], ...] = (
    ("reachable", "reachable", "unreachable"), ("connected", "connected", "disconnected"), ("ok", "ok", "unreachable"),
)
MachineRunnerFn = Callable[[list[str], float], Any]


class RemoteMachineError(ValueError):
    """Raised when remote machine identifiers, paths, commands, or plans fail validation."""


def validate_machine_label(label: Any) -> str:
    """Validate a saved Herdr machine label or ID fail-closed."""
    if not isinstance(label, str) or not _MACHINE_LABEL_RE.fullmatch(label) or ".." in label:
        raise RemoteMachineError(f"Invalid machine label: {label!r}")
    return label


def validate_remote_cwd(path: Any) -> str:
    """Validate a portable remote working directory (rejecting traversal, meta, and dot-configs)."""
    if not isinstance(path, str) or not _REMOTE_CWD_RE.fullmatch(path):
        raise RemoteMachineError(f"Invalid remoteCwd: {path!r}")
    if any(part == ".." for part in path.split("/")):
        raise RemoteMachineError(f"Invalid remoteCwd (parent traversal rejected): {path!r}")
    if path.startswith("~/"):
        rel = [part for part in path[2:].split("/") if part and part != "."]
        if rel and (rel[0].lower() in _FORBIDDEN_HOME_DOTDIRS or rel[0].startswith(".")):
            raise RemoteMachineError(f"Invalid remoteCwd (forbidden user dot-config prefix): {path!r}")
    return path


def validate_unit_remote_fields(unit: Mapping[str, Any]) -> None:
    """Validate optional machine and remoteCwd fields on a plan unit if present."""
    if "machine" in unit:
        validate_machine_label(unit["machine"])
    if "remoteCwd" in unit:
        validate_remote_cwd(unit["remoteCwd"])


def build_remote_herdr_argv(machine: str, subcommand_args: Sequence[str]) -> list[str]:
    """Build allowlisted `herdr --machine <label> <subcommand...>` argv fail-closed."""
    valid_machine = validate_machine_label(machine)
    if isinstance(subcommand_args, (str, bytes)) or not isinstance(subcommand_args, Sequence):
        raise RemoteMachineError("subcommand_args must be a non-empty sequence of strings")
    args_list = list(subcommand_args)
    if not args_list or any(not isinstance(item, str) or "\x00" in item for item in args_list):
        raise RemoteMachineError("subcommand_args must be a non-empty sequence of NUL-free strings")
    head = args_list[0]
    if head.startswith("-"):
        raise RemoteMachineError(f"Leading option in remote subcommand rejected: {head!r}")
    if head not in REMOTE_ALLOWED_SUBCOMMANDS:
        raise RemoteMachineError(f"Remote subcommand {head!r} not in allowlist ({', '.join(sorted(REMOTE_ALLOWED_SUBCOMMANDS))})")
    return ["herdr", "--machine", valid_machine, *args_list]


def _exec_herdr(cmd: list[str], *, timeout: float = 10.0, runner: MachineRunnerFn | None = None) -> tuple[int, str, str]:
    try:
        if runner is not None:
            res = runner(list(cmd), timeout)
            if isinstance(res, tuple) and len(res) == 3:
                return (int(res[0]), str(res[1] or ""), str(res[2] or ""))
            if hasattr(res, "returncode"):
                return (int(res.returncode), str(getattr(res, "stdout", "") or ""), str(getattr(res, "stderr", "") or ""))
            raise RemoteMachineError(f"Unexpected machine runner return value: {type(res).__name__}")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def _extract_entries(raw: Any, source: str, warnings: list[str]) -> list[Mapping[str, Any]] | None:
    items = raw if isinstance(raw, list) else (
        next((raw[k] for k in ("machines", "items") if isinstance(raw.get(k), list)), None) if isinstance(raw, Mapping) else None
    )
    if items is None:
        warnings.append(f"Unexpected JSON payload from herdr machine {source}")
        return None
    valid = [item for item in items if isinstance(item, Mapping)]
    warnings.extend(f"Ignored non-object entry in herdr machine {source}" for _ in range(len(items) - len(valid)))
    return valid


def _parse_machine_json(source: str, rc: int, stdout: str, stderr: str, warnings: list[str]) -> tuple[bool, list[Mapping[str, Any]]]:
    if rc != 0:
        warnings.append(f"herdr machine {source} failed (rc={rc}): {stderr.strip() or stdout.strip() or f'exit {rc}'}")
        return (False, [])
    if not stdout.strip():
        return (True, [])
    try:
        entries = _extract_entries(json.loads(stdout), source, warnings)
        return (entries is not None, entries or [])
    except json.JSONDecodeError as exc:
        warnings.append(f"Invalid JSON from herdr machine {source}: {exc.msg}")
        return (False, [])


def _entry_keys(entry: Mapping[str, Any]) -> tuple[str, str, tuple[str, ...]]:
    raw_lbl = entry.get("label") or entry.get("name") or entry.get("id")
    raw_id = entry.get("id") or raw_lbl
    keys = tuple(dict.fromkeys(v.strip() for v in (entry.get("id"), entry.get("label"), entry.get("name")) if isinstance(v, str) and v.strip()))
    return (raw_lbl.strip() if isinstance(raw_lbl, str) else "", raw_id.strip() if isinstance(raw_id, str) else "", keys)


def _extract_enabled(entry: Mapping[str, Any], *, default: bool) -> bool:
    return (entry["enabled"] is True) if "enabled" in entry else ((entry["disabled"] is False) if "disabled" in entry else default)


def _extract_reachability(entry: Mapping[str, Any], *, prev_reachable: bool, prev_status: str) -> tuple[bool, str]:
    raw_status = entry.get("status")
    status_str = raw_status.strip() if isinstance(raw_status, str) and raw_status.strip() else prev_status
    for field, t_lbl, f_lbl in _BOOL_REACH:
        if isinstance(entry.get(field), bool):
            val = entry[field]
            return (val, status_str if status_str != "unknown" else (t_lbl if val else f_lbl))
    if isinstance(raw_status, str) and raw_status.strip():
        return (raw_status.strip().lower() in _REACHABLE_STATUSES, status_str)
    return (prev_reachable, status_str)


def _merge_machine_entry(
    target: dict[str, Any] | None, entry: Mapping[str, Any], *, from_status: bool,
) -> dict[str, Any] | None:
    label, mid, _ = _entry_keys(entry)
    if not label and not mid:
        return target
    if target is None:
        reachable, status_str = _extract_reachability(entry, prev_reachable=False, prev_status="unknown")
        return {
            "label": label or mid, "id": mid or label,
            "enabled": _extract_enabled(entry, default=True), "reachable": reachable, "status": status_str,
        }
    if not from_status and label:
        target["label"] = label
    if mid and target["id"] == target["label"]:
        target["id"] = mid
    if "enabled" in entry or "disabled" in entry:
        target["enabled"] = _extract_enabled(entry, default=bool(target["enabled"]))
    target["reachable"], target["status"] = _extract_reachability(
        entry, prev_reachable=bool(target["reachable"]), prev_status=str(target["status"]),
    )
    return target


def probe_machines(runner: MachineRunnerFn | None = None, *, timeout: float = 10.0) -> dict[str, Any]:
    """Discover saved Herdr SSH machines and connectivity via `herdr machine list/status --json`."""
    warnings: list[str] = []
    rc_list, out_list, err_list = _exec_herdr(["herdr", "machine", "list", "--json"], timeout=timeout, runner=runner)
    list_ok, list_entries = _parse_machine_json("list", rc_list, out_list, err_list, warnings)
    if not list_ok and rc_list == 127:
        return {"available": False, "machines": [], "warnings": warnings}
    rc_stat, out_stat, err_stat = _exec_herdr(["herdr", "machine", "status", "--json"], timeout=timeout, runner=runner)
    stat_ok, stat_entries = _parse_machine_json("status", rc_stat, out_stat, err_stat, warnings)

    records: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for from_status, entries in ((False, list_entries), (True, stat_entries)):
        for entry in entries:
            _, _, keys = _entry_keys(entry)
            existing = next((index[k] for k in keys if k in index), None)
            merged = _merge_machine_entry(existing, entry, from_status=from_status)
            if merged is None:
                warnings.append("Ignored machine entry without label/name/id")
                continue
            if existing is None:
                records.append(merged)
            for key in (*keys, merged["label"], merged["id"]):
                index[key] = merged
    return {"available": bool(list_ok or stat_ok), "machines": records, "warnings": warnings}


def _validate_ref(raw: Any, label: str) -> str:
    if not isinstance(raw, str) or "\n" in raw or "\r" in raw:
        raise RemoteMachineError(f"Invalid {label}: {raw!r}")
    try:
        return validate_vcs_ref(raw, label=label)
    except ValueError as exc:
        raise RemoteMachineError(str(exc)) from exc


def _resolve_branch_name(uid: str, change_slug: str, branch: str | None) -> str:
    if branch is not None:
        return _validate_ref(branch, "branch")
    slug = change_slug.strip() if isinstance(change_slug, str) else ""
    return f"sdd/{slug}/{uid}" if (slug and _MACHINE_LABEL_RE.fullmatch(slug) and ".." not in slug) else f"sdd/{uid}"


def _find_machine(machines: Sequence[Mapping[str, Any]], target: str) -> dict[str, Any] | None:
    return next(
        (_merge_machine_entry(None, item, from_status=False) for item in machines if isinstance(item, Mapping) and target in _entry_keys(item)[2]),
        None,
    )


def _not_ready(uid: str, machine: str | None, remote_cwd: str | None, reason: str) -> dict[str, Any]:
    return {
        "ok": False, "ready": False, "dryRun": True, "unitId": uid,
        "machine": machine, "remoteCwd": remote_cwd, "reason": reason, "commands": [],
    }


def plan_remote_placement(
    unit: Mapping[str, Any], machines: Sequence[Mapping[str, Any]], base_branch: str = "main", *,
    machine_override: str | None = None, change_slug: str = "", default_kind: str = "agy",
    branch: str | None = None,
) -> dict[str, Any]:
    """Plan dry-run `herdr --machine` argv commands for a unit without mutating remote hosts."""
    if not isinstance(unit, Mapping):
        raise RemoteMachineError("unit must be a mapping")
    raw_uid = unit.get("id")
    if not isinstance(raw_uid, str) or not _UNIT_ID_RE.fullmatch(raw_uid):
        raise RemoteMachineError(f"Invalid unit id: {raw_uid!r}")
    clean_base = _validate_ref(base_branch, "base branch")
    remote_cwd = validate_remote_cwd(unit["remoteCwd"]) if unit.get("remoteCwd") is not None else None
    raw_machine = machine_override if machine_override is not None else unit.get("machine")
    if raw_machine is None:
        return _not_ready(raw_uid, None, remote_cwd, "No remote machine specified on unit or --machine override")
    target = validate_machine_label(raw_machine)
    raw_kind = unit.get("kind") if unit.get("kind") is not None else default_kind
    if not isinstance(raw_kind, str) or not _KIND_RE.fullmatch(raw_kind):
        raise RemoteMachineError(f"Invalid agent kind: {raw_kind!r}")

    found = _find_machine(machines, target)
    if found is None:
        return _not_ready(raw_uid, target, remote_cwd, f"Machine {target!r} is not saved in Herdr")
    if not found["enabled"]:
        return _not_ready(raw_uid, target, remote_cwd, f"Machine {target!r} is disabled")
    if not found["reachable"]:
        return _not_ready(raw_uid, target, remote_cwd, f"Machine {target!r} is unreachable (status: {found['status']})")

    branch_name, label_tag = _resolve_branch_name(raw_uid, change_slug, branch), f"{raw_uid}@{target}"
    safe_role = _SAFE_ROLE_RE.sub("-", str(unit.get("role") or "").strip()).strip("-")
    agent_name, cwd_flags = (f"{raw_uid}-{safe_role}" if safe_role else raw_uid), (["--cwd", remote_cwd] if remote_cwd else [])
    commands = [
        build_remote_herdr_argv(target, ["worktree", "create", *cwd_flags, "--branch", branch_name, "--base", clean_base, "--label", label_tag, "--no-focus", "--trust-repository"]),
        build_remote_herdr_argv(target, ["tab", "create", *cwd_flags, "--label", label_tag, "--no-focus"]),
        build_remote_herdr_argv(target, ["agent", "start", agent_name, "--kind", raw_kind, "--pane", "<REMOTE_PANE_ID>"]),
    ]
    return {
        "ok": True, "ready": True, "dryRun": True, "unitId": raw_uid, "machine": target,
        "remoteCwd": remote_cwd, "branch": branch_name, "baseBranch": clean_base, "kind": raw_kind,
        "reason": None, "commands": commands,
    }


def run_remote_plan(
    plan_path: Path, unit_id: str, *, machine_override: str | None = None,
    runner: MachineRunnerFn | None = None, timeout: float = 10.0,
) -> dict[str, Any]:
    """Load plan.json, probe Herdr machines, and produce a dry-run remote placement plan."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RemoteMachineError(f"Failed to read plan.json at {plan_path}: {exc}") from exc
    if not isinstance(plan, Mapping) or not isinstance(plan.get("units"), list):
        raise RemoteMachineError(f"Invalid plan.json structure at {plan_path}")
    unit = next((u for u in plan["units"] if isinstance(u, Mapping) and str(u.get("id", "")) == unit_id), None)
    if unit is None:
        raise RemoteMachineError(f"Unit {unit_id!r} not found in {plan_path}")
    probe = probe_machines(runner=runner, timeout=timeout)
    result = plan_remote_placement(
        unit, probe["machines"], base_branch=str(plan.get("baseBranch") or "main"),
        machine_override=machine_override, change_slug=str(plan.get("changeSlug") or ""),
        default_kind=str(plan.get("defaultKind") or "agy"),
    )
    return {**result, "probeAvailable": probe["available"], "warnings": probe["warnings"]}


def _cmd_probe_machines(args: argparse.Namespace) -> int:
    report = probe_machines()
    if args.json:
        print(json.dumps({"ok": True, **report}, ensure_ascii=False, indent=2))
        return 0
    lines = [
        f"Herdr remote machines (available={report['available']}, count={len(report['machines'])})",
        *(f"  - {m['label']} (id={m['id']}, enabled={m['enabled']}, reachable={m['reachable']}, status={m['status']})" for m in report["machines"]),
        *(f"  warning: {w}" for w in report["warnings"]),
    ]
    print("\n".join(lines))
    return 0


def _cmd_remote_plan(args: argparse.Namespace) -> int:
    res = run_remote_plan(Path(args.plan), args.unit, machine_override=args.machine)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        lines = [
            f"Unit: {res['unitId']} | Machine: {res['machine'] or 'none'} | Ready: {res['ready']} | Dry-Run: {res['dryRun']}",
            *([f"Reason: {res['reason']}"] if res.get("reason") else []),
            *(f"  {shlex.join(cmd)}" for cmd in res["commands"]),
            *(f"  warning: {w}" for w in (res.get("warnings") or ())),
        ]
        print("\n".join(lines))
    return 0 if res["ready"] else 1


def register_remote_subcommands(sub: Any) -> None:
    """Register `probe-machines` and `remote-plan` subcommands onto orch-guard's subparsers."""
    for name, help_text, handler, opts in (
        ("probe-machines", "Probe saved Herdr SSH machines and connectivity.", _cmd_probe_machines, (
            ("--json", {"action": "store_true", "help": "Emit machine-readable JSON output."}),
        )),
        ("remote-plan", "Plan dry-run herdr --machine placement for a unit.", _cmd_remote_plan, (
            ("--plan", {"required": True, "help": "Path to context/changes/<slug>/plan.json."}),
            ("--unit", {"required": True, "help": "Target unit ID from plan.json."}),
            ("--machine", {"help": "Override target saved Herdr machine label or ID."}),
            ("--dry-run", {"action": "store_true", "default": True, "help": "Emit dry-run argv without remote mutations."}),
            ("--json", {"action": "store_true", "help": "Emit machine-readable JSON output."}),
        )),
    ):
        parser = sub.add_parser(name, help=help_text)
        for opt, kw in opts:
            parser.add_argument(opt, **kw)
        parser.set_defaults(handler=handler)
