"""Variant B: Native Herdr sidebar metadata pusher & safe config.toml setup."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .config import AppConfig, SidebarTokensConfig
from .herdr_client import HerdrCommandError, HerdrPort

_DEFAULT_AGENTS_SECTION = """[ui.sidebar.agents]
row_gap = 0
rows = [
  ["state_icon", "machine", "workspace", "tab"],
  ["agent"],
  [{ token = "$TASK_TOKEN", fg = "$TASK_FG" }],
]
"""

_DEFAULT_SPACES_SECTION = """[ui.sidebar.spaces]
row_gap = 0
rows = [
  ["state_icon", "workspace"],
  ["branch", "git_status"],
  [{ token = "$GOAL_TOKEN", fg = "$GOAL_FG", bold = true }],
  [{ token = "$PROGRESS_TOKEN", fg = "$PROGRESS_FG" }],
]
"""


def sync_sidebar_metadata(
    herdr: HerdrPort,
    cfg: AppConfig,
    *,
    workspace_id: str,
    state: Mapping[str, Any],
) -> list[str]:
    """Push workspace $goal/$progress and worker $task + working state label to Herdr sidebar."""
    warnings: list[str] = []
    tokens_cfg = cfg.sidebar
    ws_tokens: dict[str, str] = {}
    ws_clear: list[str] = []

    goal = str(state.get("goal", "")).strip()
    progress = str(state.get("progress", "")).strip()
    if goal:
        ws_tokens[tokens_cfg.workspace_goal_token] = goal[:80]
    else:
        ws_clear.append(tokens_cfg.workspace_goal_token)

    if progress:
        ws_tokens[tokens_cfg.workspace_progress_token] = progress[:80]
    else:
        ws_clear.append(tokens_cfg.workspace_progress_token)

    try:
        herdr.report_workspace_metadata(workspace_id, tokens=ws_tokens, clear_tokens=ws_clear)
    except HerdrCommandError as exc:
        warnings.append(f"workspace metadata: {exc}")

    workers = state.get("workers") if isinstance(state.get("workers"), Mapping) else {}
    for pane_id, meta in workers.items():
        if not isinstance(meta, Mapping):
            continue
        task = str(meta.get("task", "")).strip()
        try:
            if task:
                herdr.report_pane_metadata(
                    str(pane_id),
                    tokens={tokens_cfg.agent_task_token: task[:80]},
                    state_labels={"working": task[:48]},
                )
            else:
                herdr.report_pane_metadata(
                    str(pane_id),
                    clear_tokens=[tokens_cfg.agent_task_token],
                    clear_state_labels=True,
                )
        except HerdrCommandError as exc:
            warnings.append(f"pane {pane_id} metadata: {exc}")
    return warnings


def clear_sidebar_metadata(
    herdr: HerdrPort,
    cfg: AppConfig,
    *,
    workspace_id: str,
    worker_panes: Sequence[str],
) -> list[str]:
    """Clear all herdr-hud sidebar tokens so native sidebar rows disappear cleanly."""
    warnings: list[str] = []
    tokens_cfg = cfg.sidebar
    try:
        herdr.report_workspace_metadata(
            workspace_id,
            clear_tokens=[tokens_cfg.workspace_goal_token, tokens_cfg.workspace_progress_token],
        )
    except HerdrCommandError as exc:
        warnings.append(f"clear workspace metadata: {exc}")

    for pane_id in worker_panes:
        try:
            herdr.report_pane_metadata(
                pane_id,
                clear_tokens=[tokens_cfg.agent_task_token],
                clear_state_labels=True,
            )
        except HerdrCommandError as exc:
            warnings.append(f"clear pane {pane_id} metadata: {exc}")
    return warnings


def render_sidebar_toml_snippet(tokens_cfg: SidebarTokensConfig) -> str:
    """Render the Herdr config.toml blocks needed for Variant B sidebar tokens."""
    agents_block = (
        _DEFAULT_AGENTS_SECTION
        .replace("$TASK_TOKEN", f"${tokens_cfg.agent_task_token}")
        .replace("$TASK_FG", tokens_cfg.task_fg)
    )
    spaces_block = (
        _DEFAULT_SPACES_SECTION
        .replace("$GOAL_TOKEN", f"${tokens_cfg.workspace_goal_token}")
        .replace("$GOAL_FG", tokens_cfg.goal_fg)
        .replace("$PROGRESS_TOKEN", f"${tokens_cfg.workspace_progress_token}")
        .replace("$PROGRESS_FG", tokens_cfg.progress_fg)
    )
    return f"{agents_block}\n{spaces_block}"


def apply_sidebar_config(
    config_path: Path,
    cfg: AppConfig,
    *,
    dry_run: bool = False,
    verify_cmd: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Idempotently append [ui.sidebar.agents] and [ui.sidebar.spaces] blocks to Herdr config.toml."""
    existing = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    has_agents = "[ui.sidebar.agents]" in existing
    has_spaces = "[ui.sidebar.spaces]" in existing

    snippet_parts: list[str] = []
    tokens_cfg = cfg.sidebar
    if not has_agents:
        snippet_parts.append(
            _DEFAULT_AGENTS_SECTION
            .replace("$TASK_TOKEN", f"${tokens_cfg.agent_task_token}")
            .replace("$TASK_FG", tokens_cfg.task_fg)
        )
    if not has_spaces:
        snippet_parts.append(
            _DEFAULT_SPACES_SECTION
            .replace("$GOAL_TOKEN", f"${tokens_cfg.workspace_goal_token}")
            .replace("$GOAL_FG", tokens_cfg.goal_fg)
            .replace("$PROGRESS_TOKEN", f"${tokens_cfg.workspace_progress_token}")
            .replace("$PROGRESS_FG", tokens_cfg.progress_fg)
        )

    if not snippet_parts:
        return {
            "status": "already_configured",
            "config_path": str(config_path),
            "note": "Both [ui.sidebar.agents] and [ui.sidebar.spaces] already exist in config.toml.",
        }

    addition = "\n# Added by herdr-hud (unused $tokens auto-hide when no HUD session is active)\n" + "\n".join(snippet_parts)
    updated = (existing.rstrip() + "\n" + addition) if existing.strip() else addition.lstrip()

    if dry_run:
        return {
            "status": "dry_run",
            "config_path": str(config_path),
            "addition": addition,
        }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    if config_path.is_file():
        backup_path = config_path.with_name(f"{config_path.name}.bak.{int(time.time())}")
        shutil.copy2(config_path, backup_path)

    config_path.write_text(updated, encoding="utf-8")

    check_args = list(verify_cmd) if verify_cmd is not None else [cfg.herdr.command, "config", "check"]
    proc = subprocess.run(check_args, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        if backup_path and backup_path.is_file():
            shutil.copy2(backup_path, config_path)
        return {
            "status": "reverted_invalid_config",
            "config_path": str(config_path),
            "error": (proc.stderr or proc.stdout).strip(),
        }

    return {
        "status": "updated",
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "validation": proc.stdout.strip() or "ok",
    }
