"""Declarative CLI entrypoint for herdr-hud."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .config import AppConfig, HudConfigurationError, load_config
from .herdr_client import HerdrCommandError
from .lifecycle import HudEnvironmentError, HudLifecycleService, read_caller_context
from .runner import HudRunner
from .sidebar import apply_sidebar_config
from .socket_client import create_herdr_client
from .state import resolve_session_dir
from .watchdog import MarathonWatchdog


def _default_herdr_config_path() -> str:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return str(base / "herdr" / "config.toml")


def _print_json(data: Mapping[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="herdr-hud",
        description="Generative Top Horizontal HUD + Native Sidebar metadata for Herdr.",
    )
    parser.add_argument("--version", action="version", version=f"herdr-hud {__version__}")
    parser.add_argument(
        "--transport",
        choices=("auto", "socket", "subprocess"),
        default=None,
        help="Herdr IPC transport mode (default: $HERDR_HUD_TRANSPORT or auto).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Start (or reuse) adaptive Top HUD + Sidebar session.")
    p_start.add_argument("--goal", default="", help="Short task goal shown in Pulse Bar & sidebar.")
    p_start.add_argument("--ratio", type=float, default=None, help="Top HUD split ratio (default from config).")
    p_start.add_argument("--min-rows", type=int, default=None, help="Min caller rows for Top HUD split.")
    p_start.add_argument("--sidebar-only", action="store_true", help="Force Variant B sidebar-only mode.")
    p_start.add_argument("--sdd", action="store_true", default=False, help="Enable built-in SDD dashboard fallback canvas.")
    p_start.add_argument("--plan", default=None, help="Explicit path to SDD plan.json.")
    p_start.add_argument("--session-dir", default=None, help="Explicit session directory path.")

    p_update = sub.add_parser("update", help="Update semantic HUD state and native sidebar tokens.")
    p_update.add_argument("--goal", default=None, help="Update task goal.")
    p_update.add_argument("--progress", default=None, help="Update progress badge (e.g. '14/20 70%%').")
    p_update.add_argument("--phase", default=None, help="Update current phase label.")
    p_update.add_argument("--worker", action="append", default=[], help="Assign worker task: PANE_ID=TASK")
    p_update.add_argument("--clear-worker", action="append", default=[], help="Clear worker metadata for PANE_ID.")
    p_update.add_argument("--track-tab", action="append", default=[], help="Track a created worker tab ID for stop --close-workers.")
    p_update.add_argument("--state-json", default=None, help="Merge arbitrary JSON object into state.json.")
    p_update.add_argument("--session-dir", default=None, help="Explicit session directory path.")

    p_status = sub.add_parser("status", help="Show current HUD session and workspace agents.")
    p_status.add_argument("--session-dir", default=None, help="Explicit session directory path.")

    p_stop = sub.add_parser("stop", help="Close HUD pane and clear sidebar metadata.")
    p_stop.add_argument("--close-workers", action="store_true", help="Also close tracked worker tabs.")
    p_stop.add_argument("--session-dir", default=None, help="Explicit session directory path.")

    p_run = sub.add_parser("run", help="Run the flicker-free HUD loop inside the top pane.")
    p_run.add_argument("--session-dir", required=True, help="Session directory path.")
    p_run.add_argument("--interval", type=float, default=None, help="Refresh interval in seconds.")

    p_setup = sub.add_parser("setup-sidebar", help="Add $goal/$progress/$task tokens to Herdr config.toml.")
    p_setup.add_argument(
        "--config",
        default=_default_herdr_config_path(),
        help="Path to Herdr config.toml.",
    )
    p_setup.add_argument("--dry-run", action="store_true", help="Preview changes without modifying config.toml.")

    p_watch = sub.add_parser("watch", help="Run Zero-LLM Marathon Watchdog (quota cooldown, stall, idle wakeup).")
    p_watch.add_argument("--session-dir", default=None, help="Explicit session directory path.")
    p_watch.add_argument("--interval", type=float, default=None, help="Polling interval in seconds.")
    p_watch.add_argument("--once", action="store_true", help="Run a single watchdog evaluation tick and exit.")
    return parser


def _cmd_start(args: argparse.Namespace, cfg: AppConfig, service: HudLifecycleService) -> int:
    caller = read_caller_context()
    result = service.start(
        caller=caller,
        goal=args.goal,
        ratio=args.ratio,
        min_rows=args.min_rows,
        sidebar_only=args.sidebar_only,
        sdd=args.sdd,
        plan_path=args.plan,
        explicit_session_dir=args.session_dir,
    )
    _print_json(result)
    return 0


def _cmd_update(args: argparse.Namespace, cfg: AppConfig, service: HudLifecycleService) -> int:
    caller = read_caller_context()
    patch = json.loads(args.state_json) if args.state_json else None
    if patch is not None and not isinstance(patch, dict):
        raise ValueError("--state-json must decode to a JSON object")
    result = service.update(
        caller=caller,
        goal=args.goal,
        progress=args.progress,
        phase=args.phase,
        worker_updates=args.worker,
        clear_workers=args.clear_worker,
        track_tabs=args.track_tab,
        state_patch=patch,
        explicit_session_dir=args.session_dir,
    )
    _print_json(result)
    return 0


def _cmd_status(args: argparse.Namespace, cfg: AppConfig, service: HudLifecycleService) -> int:
    caller = read_caller_context()
    _print_json(service.status(caller=caller, explicit_session_dir=args.session_dir))
    return 0


def _cmd_stop(args: argparse.Namespace, cfg: AppConfig, service: HudLifecycleService) -> int:
    caller = read_caller_context()
    _print_json(
        service.stop(
            caller=caller,
            close_workers=args.close_workers,
            explicit_session_dir=args.session_dir,
        )
    )
    return 0


def _cmd_run(args: argparse.Namespace, cfg: AppConfig, _service: HudLifecycleService) -> int:
    herdr = create_herdr_client(cfg.herdr, transport=getattr(args, "transport", None))
    runner = HudRunner(
        cfg=cfg,
        herdr=herdr,
        session_dir=Path(args.session_dir).expanduser().resolve(),
        interval_sec=args.interval,
    )
    return runner.run_forever()


def _cmd_setup_sidebar(args: argparse.Namespace, cfg: AppConfig, _service: HudLifecycleService) -> int:
    result = apply_sidebar_config(Path(args.config).expanduser(), cfg, dry_run=args.dry_run)
    _print_json(result)
    return 0 if result["status"] != "reverted_invalid_config" else 1


def _cmd_watch(args: argparse.Namespace, cfg: AppConfig, _service: HudLifecycleService) -> int:
    caller = read_caller_context()
    session_dir = resolve_session_dir(
        cfg.session,
        workspace_id=caller.workspace_id,
        lead_pane_id=caller.pane_id,
        explicit_dir=args.session_dir,
    )
    herdr = create_herdr_client(cfg.herdr, transport=getattr(args, "transport", None))
    dog = MarathonWatchdog(cfg=cfg, herdr=herdr, session_dir=session_dir, interval_sec=args.interval)
    return dog.run_forever(once=args.once)


_HANDLERS: Mapping[str, Callable[[argparse.Namespace, AppConfig, HudLifecycleService], int]] = {
    "start": _cmd_start,
    "update": _cmd_update,
    "status": _cmd_status,
    "stop": _cmd_stop,
    "run": _cmd_run,
    "setup-sidebar": _cmd_setup_sidebar,
    "watch": _cmd_watch,
}


def main(argv: Sequence[str] | None = None, *, executable_path: Path | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.transport:
            os.environ["HERDR_HUD_TRANSPORT"] = args.transport
        cfg = load_config()
        herdr = create_herdr_client(cfg.herdr, transport=args.transport)
        exe = executable_path or Path(sys.argv[0]).resolve()
        service = HudLifecycleService(cfg=cfg, herdr=herdr, executable_path=exe)
        return _HANDLERS[args.command](args, cfg, service)
    except (HudConfigurationError, HudEnvironmentError, HerdrCommandError, ValueError, json.JSONDecodeError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
