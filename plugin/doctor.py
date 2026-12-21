#!/usr/bin/env python3
"""24-harness, sandbox, integration, and native plugin diagnostics for Herdr SDD Stack."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CmdRunner = Callable[[Sequence[str], float], tuple[int, str, str]]

_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_PROTO_RE = re.compile(r"private_protocol:\s*(\d+)")
_MIN_PYTHON = (3, 10, 0)
_MIN_NODE = 20
_MIN_HERDR = (0, 9, 5)
_MIN_PROTOCOL = 22


def _load_sibling(module_name: str) -> Any:
    cache_key = f"_herdr_sdd_plugin_{module_name}"
    if cache_key in sys.modules:
        return sys.modules[cache_key]
    path = Path(__file__).resolve().parent / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(cache_key, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load sibling module {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[cache_key] = mod
    spec.loader.exec_module(mod)
    return mod


_TOML = _load_sibling("toml_subset")
_HARNESS = _load_sibling("harness_audit")
_RESOURCES = _load_sibling("resource_audit")

load_toml_file = _TOML.load_toml_file
parse_toml_subset = _TOML.parse_toml_subset
ALL_HARNESSES: tuple[str, ...] = _HARNESS.ALL_HARNESSES
INTEGRATION_TARGETS: tuple[str, ...] = _HARNESS.INTEGRATION_TARGETS
SKILL_ROOTS: Mapping[str, str] = _HARNESS.SKILL_ROOTS
classify_safety_tier = _HARNESS.classify_safety_tier
parse_integration_status = _HARNESS.parse_integration_status


@dataclass(frozen=True)
class DoctorDeps:
    """Injectable OS/process boundary for deterministic diagnostics and testing."""

    run_cmd: CmdRunner
    env: Mapping[str, str]
    home: Path
    repo_root: Path
    platform_name: str
    is_executable: Callable[[Path], bool]


def _default_run_cmd(cmd: Sequence[str], timeout: float) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def _detect_wsl_proc() -> bool:
    if Path("/proc/sys/fs/binfmt_misc/WSLInterop").is_file():
        return True
    try:
        ver = Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
        return "microsoft" in ver or "wsl" in ver
    except OSError:
        return False


def detect_platform(env: Mapping[str, str] | None = None) -> str:
    """Detect runtime platform ('macos', 'wsl', 'linux', or sys.platform)."""
    active_env = os.environ if env is None else env
    override = str(active_env.get("HERDR_SDD_PLATFORM") or "").strip().lower()
    if override:
        return override
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "wsl" if (active_env.get("WSL_DISTRO_NAME") or active_env.get("WSL_INTEROP") or _detect_wsl_proc()) else "linux"
    return sys.platform


def default_deps(repo_root: Path | None = None) -> DoctorDeps:
    """Construct production DoctorDeps bound to the live host environment."""
    env = dict(os.environ)
    root = repo_root or Path(__file__).resolve().parent.parent
    return DoctorDeps(
        run_cmd=_default_run_cmd, env=env, home=Path.home(), repo_root=root,
        platform_name=detect_platform(env), is_executable=lambda p: p.is_file() and os.access(p, os.X_OK),
    )


def _find_bin(cmd: str, deps: DoctorDeps) -> tuple[str | None, str | None]:
    return _HARNESS.find_native_binary(cmd, env=deps.env, platform_name=deps.platform_name, is_executable=deps.is_executable)


def _parse_ver(text: str) -> tuple[int, int, int] | None:
    match = _VER_RE.search(text)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)) if match else None


def _probe_egm(home: Path) -> str | None:
    for cand in (home / ".gemini" / "config" / "plugins" / "egm", home / ".codex" / "plugins" / "egm"):
        if cand.is_dir():
            return str(cand)
    claude_plugins = home / ".claude" / "plugins"
    if claude_plugins.is_dir():
        for hit in claude_plugins.rglob("egm"):
            if hit.is_dir() and len(hit.relative_to(claude_plugins).parts) <= 3:
                return str(hit)
    return None


def _audit_herdr(deps: DoctorDeps, warnings: list[str]) -> dict[str, Any]:
    path, win_hit = _find_bin("herdr", deps)
    if not path:
        warnings.append(
            f"WSL hazard: only Windows herdr found ({win_hit}); install native Linux herdr."
            if win_hit else "Native herdr >= 0.9.5 not found on PATH."
        )
        return {"ok": False, "path": None, "version": None, "protocol": None, "serverRunning": False, "wslWindowsPath": win_hit}
    _, v_out, v_err = deps.run_cmd([path, "--version"], 2.0)
    ver = _parse_ver(v_out or v_err)
    ver_str = ".".join(map(str, ver)) if ver else None
    proto, running = _probe_herdr_protocol(path, deps)
    ok = bool(ver and ver >= _MIN_HERDR and (proto is None or proto >= _MIN_PROTOCOL))
    if not ok:
        warnings.append(f"herdr >= 0.9.5 (protocol >= 22) required; found version={ver_str}, protocol={proto}.")
    return {"ok": ok, "path": path, "version": ver_str, "protocol": proto, "serverRunning": running, "wslWindowsPath": win_hit}


def _probe_herdr_protocol(path: str, deps: DoctorDeps) -> tuple[int | None, bool]:
    rc_s, s_out, _ = deps.run_cmd([path, "status", "--json"], 2.0)
    proto: int | None = None
    running = False
    if rc_s == 0 and s_out.strip():
        try:
            payload = json.loads(s_out)
            srv = payload.get("server") if isinstance(payload.get("server"), Mapping) else {}
            cli = payload.get("client") if isinstance(payload.get("client"), Mapping) else {}
            running = bool(srv.get("running") or srv.get("status") == "running")
            raw_proto = srv.get("protocol") if srv.get("protocol") is not None else cli.get("protocol")
            proto = int(raw_proto) if raw_proto is not None else None
        except (ValueError, TypeError):
            pass
    if proto is None:
        _, srv_out, _ = deps.run_cmd([path, "status", "server"], 2.0)
        pm = _PROTO_RE.search(srv_out)
        proto = int(pm.group(1)) if pm else None
        running = running or ("status: running" in srv_out)
    return (proto, running)


def _probe_tool_ver(cmd: str, flag: str, deps: DoctorDeps, warnings: list[str], label: str) -> tuple[str | None, tuple[int, int, int] | None, str | None]:
    path, win_hit = _find_bin(cmd, deps)
    ver: tuple[int, int, int] | None = None
    if path:
        _, out, err = deps.run_cmd([path, flag], 2.0)
        ver = _parse_ver(out or err)
    elif win_hit:
        warnings.append(f"WSL hazard: only Windows {label} found ({win_hit}); install native {cmd}.")
    return (path, ver, win_hit)


def _audit_prereqs(deps: DoctorDeps, warnings: list[str]) -> dict[str, Any]:
    win_mount = str(deps.env.get("HERDR_SDD_WIN_MOUNT_PREFIX") or "/mnt")
    if deps.platform_name == "wsl" and _HARNESS.is_win_mount(str(deps.repo_root), win_mount):
        warnings.append(f"WSL hazard: repository {deps.repo_root} is under {win_mount}/; move under ~/ inside WSL ext4.")
    py_p, py_v, py_w = _probe_tool_ver("python3", "--version", deps, warnings, "python")
    nd_p, nd_v, nd_w = _probe_tool_ver("node", "-v", deps, warnings, "node")
    gt_p, gt_v, gt_w = _probe_tool_ver("git", "--version", deps, warnings, "git")
    hud_p, _ = _find_bin("herdr-hud", deps)
    if not hud_p:
        for cand in (deps.home / ".local" / "bin" / "herdr-hud", deps.repo_root / "skills" / "herdr-hud" / "bin" / "herdr-hud"):
            if deps.is_executable(cand):
                hud_p = str(cand)
                break
    egm_p = _probe_egm(deps.home)
    if not egm_p:
        warnings.append("egm plugin not detected (required for Tier M/L spec reviews).")
    return {
        "python3": {"ok": bool(py_v and py_v >= _MIN_PYTHON), "path": py_p, "version": ".".join(map(str, py_v)) if py_v else None, "wslWindowsPath": py_w},
        "node": {"ok": bool(nd_v and nd_v[0] >= _MIN_NODE), "path": nd_p, "version": ".".join(map(str, nd_v)) if nd_v else None, "wslWindowsPath": nd_w},
        "git": {"ok": bool(gt_p), "path": gt_p, "version": ".".join(map(str, gt_v)) if gt_v else None, "wslWindowsPath": gt_w},
        "herdr": _audit_herdr(deps, warnings),
        "herdr-hud": {"ok": bool(hud_p), "path": hud_p},
        "egm": {"ok": bool(egm_p), "path": egm_p},
        **_HARNESS.audit_optional_prereqs(
            env=deps.env, platform_name=deps.platform_name, is_executable=deps.is_executable,
            run_cmd=deps.run_cmd, repo_root=deps.repo_root, warnings=warnings,
        ),
    }


def _audit_sandbox(deps: DoctorDeps, warnings: list[str]) -> dict[str, Any]:
    if deps.platform_name == "macos":
        seatbelt = Path("/usr/bin/sandbox-exec")
        avail = deps.is_executable(seatbelt)
        if not avail:
            warnings.append("macOS /usr/bin/sandbox-exec unavailable; workers degrade to hook-only/post-hoc-only.")
        return {"available": avail, "backend": "seatbelt" if avail else "none", "binary": str(seatbelt) if avail else None, "detail": "ok" if avail else "missing"}
    bwrap, _ = _find_bin("bwrap", deps)
    if not bwrap:
        warnings.append("bubblewrap (bwrap) not found; OS sandboxing unavailable.")
        return {"available": False, "backend": "none", "binary": None, "detail": "bwrap not found"}
    rc, _, err = deps.run_cmd([bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "/bin/true"], 2.0)
    if rc == 0:
        return {"available": True, "backend": "bwrap", "binary": bwrap, "detail": "live userns probe passed"}
    detail = err.strip().splitlines()[0] if err.strip() else f"exit code {rc}"
    warnings.append(f"bwrap found at {bwrap} but live userns probe failed ({detail}); degrading from sandbox.")
    return {"available": False, "backend": "bwrap", "binary": bwrap, "detail": detail}


def _audit_plugin(deps: DoctorDeps, herdr_bin: str | None, warnings: list[str]) -> dict[str, Any]:
    manifest = deps.repo_root / "herdr-plugin.toml"
    valid, m_ver = False, None
    if manifest.is_file():
        try:
            parsed = load_toml_file(manifest)
            valid = parsed.get("id") == "herdr-sdd" and isinstance(parsed.get("version"), str)
            m_ver = str(parsed.get("version")) if parsed.get("version") is not None else None
        except (OSError, ValueError) as exc:
            warnings.append(f"herdr-plugin.toml parse error: {exc}")
    else:
        warnings.append(f"Missing {manifest}")
    linked, enabled, l_ver, p_warns = False, False, None, []
    if herdr_bin:
        rc, out, _ = deps.run_cmd([herdr_bin, "plugin", "list", "--json"], 2.0)
        if rc == 0 and out.strip():
            try:
                data = json.loads(out)
                plugins = data.get("result", {}).get("plugins", data.get("plugins", []))
                for item in plugins if isinstance(plugins, list) else []:
                    if isinstance(item, Mapping) and (item.get("plugin_id") == "herdr-sdd" or item.get("id") == "herdr-sdd"):
                        linked, enabled = True, bool(item.get("enabled", True))
                        l_ver = str(item.get("version")) if item.get("version") is not None else None
                        p_warns = [str(w) for w in (item.get("warnings") or [])]
                        break
            except (ValueError, TypeError):
                pass
    for pw in p_warns:
        warnings.append(f"herdr-sdd plugin warning: {pw}")
    if herdr_bin and not linked:
        warnings.append("herdr-sdd plugin not linked in Herdr; run: herdr plugin link .")
    return {
        "id": "herdr-sdd", "manifestPath": str(manifest), "manifestValid": valid, "manifestVersion": m_ver,
        "linked": linked, "enabled": enabled, "version": l_ver, "warnings": p_warns,
        "ok": bool(valid and linked and enabled and not p_warns),
    }


def _refresh_harness_integrations(harnesses: Mapping[str, dict[str, Any]], int_map: Mapping[str, Mapping[str, Any]]) -> None:
    for info in harnesses.values():
        target = info.get("integrationTarget")
        if target and target in int_map:
            info["integrationStatus"] = int_map[target]["status"]
            info["integrationVersion"] = int_map[target]["version"]


def run_doctor(deps: DoctorDeps | None = None, *, fix_integrations: bool = False, install_missing: bool = False) -> dict[str, Any]:
    """Run complete Herdr SDD Stack diagnostics and optional integration upgrades."""
    ctx = deps or default_deps()
    warnings: list[str] = []
    prereqs = _audit_prereqs(ctx, warnings)
    herdr_bin = prereqs["herdr"].get("path")
    prereqs["mcp"], machines = _HARNESS.audit_mcp_and_machines(ctx.repo_root, herdr_available=bool(herdr_bin), herdr_bin=herdr_bin, run_cmd=ctx.run_cmd)
    resources = _RESOURCES.probe_system_resources(platform_name=ctx.platform_name, run_cmd=ctx.run_cmd)
    sandbox = _audit_sandbox(ctx, warnings)
    plugin = _audit_plugin(ctx, herdr_bin, warnings)
    int_map = _HARNESS.query_integrations(ctx.run_cmd, herdr_bin)
    harnesses = _HARNESS.audit_harnesses(
        env=ctx.env, home=ctx.home, platform_name=ctx.platform_name, is_executable=ctx.is_executable,
        run_cmd=ctx.run_cmd, sandbox_ok=bool(sandbox["available"]), int_map=int_map, warnings=warnings,
    )
    actions = _HARNESS.apply_integration_fixes(
        ctx.run_cmd, herdr_bin, harnesses, fix_integrations=fix_integrations, install_missing=install_missing, warnings=warnings,
    )
    if actions:
        int_map = _HARNESS.query_integrations(ctx.run_cmd, herdr_bin)
        _refresh_harness_integrations(harnesses, int_map)
    targets = {t: {"status": int_map.get(t, {}).get("status", "unknown"), "version": int_map.get(t, {}).get("version"), "path": int_map.get(t, {}).get("path")} for t in INTEGRATION_TARGETS}
    outdated = [t for t, meta in targets.items() if meta["status"] == "outdated"]
    ok = bool(all(prereqs[k]["ok"] for k in ("python3", "node", "git", "herdr")) and plugin["manifestValid"] and not plugin["warnings"] and all(a["ok"] for a in actions))
    return {
        "ok": ok, "platform": ctx.platform_name, "prereqs": prereqs, "resources": resources, "machines": machines, "sandbox": sandbox, "plugin": plugin, "harnesses": harnesses,
        "integrations": {"totalTargets": len(INTEGRATION_TARGETS), "targets": targets, "outdated": outdated, "actions": actions}, "warnings": warnings,
    }


def format_doctor_text(report: Mapping[str, Any]) -> str:
    """Format doctor report as a concise English terminal summary."""
    lines = [f"Herdr SDD Doctor — platform: {report['platform']} | status: {'OK' if report['ok'] else 'WARN'}", "", "Prereqs:"]
    lines.extend(_HARNESS.format_prereq_line(name, info) for name, info in report["prereqs"].items())
    sb, pl, mc, res = report["sandbox"], report["plugin"], report.get("machines") or {}, report.get("resources") or {}
    if res.get("memAvailableMb") is not None:
        lines.append(f"Resources: {res['memAvailableMb']}MB available (recommended max workers: {res.get('recommendedMaxWorkers')})")
    lines.append(f"Machines: {mc.get('reachableCount', 0)}/{mc.get('savedCount', 0)} reachable")
    lines.append(f"Sandbox: {'✓' if sb['available'] else '✗'} {sb['backend']} ({sb['detail']})")
    lines.append(f"Plugin:  herdr-sdd linked={pl['linked']} enabled={pl['enabled']} warnings={len(pl['warnings'])}")
    installed = [h for h in report["harnesses"].values() if h["installed"]]
    lines.append(f"\nHarnesses ({len(installed)}/{len(report['harnesses'])} installed):")
    for h in installed:
        lines.append(f"  ✓ {h['kind']:<11} bin={h['binary']:<12} safety={h['safetyTier']:<13} integration={h['integrationStatus']}")
    if report["integrations"]["actions"]:
        lines.append("\nIntegration actions:")
        lines.extend(f"  {'✓' if a['ok'] else '✗'} {a['target']}: {a['action']}" for a in report["integrations"]["actions"])
    if report["warnings"]:
        lines.append("\nWarnings:")
        lines.extend(f"  ! {w}" for w in report["warnings"])
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herdr-sdd-doctor", description="Herdr SDD Stack environment & 24-harness doctor.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report.")
    parser.add_argument("--fix-integrations", action="store_true", help="Upgrade outdated integrations for installed native harnesses.")
    parser.add_argument("--install-missing", action="store_true", help="Also install missing integrations for installed native harnesses.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when report.ok is false.")
    return parser


def main(argv: Sequence[str] | None = None, *, deps: DoctorDeps | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = run_doctor(deps, fix_integrations=args.fix_integrations, install_missing=args.install_missing)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_doctor_text(report))
    if any(not a["ok"] for a in report["integrations"]["actions"]):
        return 1
    return 1 if (args.strict and not report["ok"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
