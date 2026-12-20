"""Schema-validated configuration loader with fail-closed behavior."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class HudConfigurationError(RuntimeError):
    """Raised when required HUD configuration is missing or invalid."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


@dataclass(frozen=True)
class HudDisplayConfig:
    split_ratio: float
    min_split_rows: int
    refresh_interval_sec: float
    renderer_timeout_sec: float
    shell_ready_timeout_sec: float
    runner_start_timeout_sec: float
    pane_label: str
    max_error_preview_chars: int


@dataclass(frozen=True)
class HerdrClientConfig:
    command: str
    command_timeout_sec: float
    metadata_source: str
    metadata_ttl_ms: int


@dataclass(frozen=True)
class SessionPathsConfig:
    base_dir_name: str
    snapshot_filename: str
    state_filename: str
    session_filename: str


@dataclass(frozen=True)
class SidebarTokensConfig:
    workspace_goal_token: str
    workspace_progress_token: str
    agent_task_token: str
    goal_fg: str
    progress_fg: str
    task_fg: str


@dataclass(frozen=True)
class WatchdogConfig:
    poll_interval_sec: float
    stall_timeout_sec: int
    quota_cooldown_sec: int
    max_quota_cooldown_sec: int
    wake_cooldown_sec: int
    pane_tail_lines: int
    quota_patterns: tuple[str, ...]
    billing_patterns: tuple[str, ...]


@dataclass(frozen=True)
class SddConfig:
    state_max_age_sec: int


@dataclass(frozen=True)
class PulseConfig:
    utility_label_prefixes: tuple[str, ...]
    utility_poll_interval_sec: float
    max_utility_panes: int
    lead_bg_poll_interval_sec: float
    lead_bg_tail_lines: int


@dataclass(frozen=True)
class AppConfig:
    hud: HudDisplayConfig
    herdr: HerdrClientConfig
    session: SessionPathsConfig
    sidebar: SidebarTokensConfig
    watchdog: WatchdogConfig
    sdd: SddConfig
    pulse: PulseConfig


def default_config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "defaults.json"


def _require_section(raw: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    section = raw.get(key)
    if not isinstance(section, Mapping):
        raise HudConfigurationError("CONFIG_MISSING_SECTION", f"Missing config section '{key}'")
    return section


def _require_float(section: Mapping[str, Any], key: str, *, lo: float, hi: float) -> float:
    value = section.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected number for '{key}'")
    num = float(value)
    if not (lo <= num <= hi):
        raise HudConfigurationError("CONFIG_OUT_OF_RANGE", f"'{key}'={num} outside [{lo}, {hi}]")
    return num


def _require_int(section: Mapping[str, Any], key: str, *, lo: int, hi: int) -> int:
    value = section.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected int for '{key}'")
    if not (lo <= value <= hi):
        raise HudConfigurationError("CONFIG_OUT_OF_RANGE", f"'{key}'={value} outside [{lo}, {hi}]")
    return value


def _require_str(section: Mapping[str, Any], key: str) -> str:
    value = section.get(key)
    if not isinstance(value, str) or not value.strip():
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected non-empty string for '{key}'")
    return value.strip()


def _require_str_tuple(section: Mapping[str, Any], key: str) -> tuple[str, ...]:
    value = section.get(key)
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value):
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected non-empty string[] for '{key}'")
    return tuple(item.strip() for item in value)


def load_config(
    config_path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """Load and validate configuration from JSON file with optional env overrides."""
    environ = os.environ if env is None else env
    resolved = Path(environ["HERDR_HUD_CONFIG"]) if config_path is None and "HERDR_HUD_CONFIG" in environ else (config_path or default_config_path())
    if not resolved.is_file():
        raise HudConfigurationError("CONFIG_FILE_NOT_FOUND", f"Config file not found: {resolved}")
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HudConfigurationError("CONFIG_PARSE_ERROR", f"Failed to parse {resolved}: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise HudConfigurationError("CONFIG_INVALID_ROOT", "Root config must be a JSON object")

    hud_raw = _require_section(raw, "hud")
    herdr_raw = _require_section(raw, "herdr")
    session_raw = _require_section(raw, "session")
    sidebar_raw = _require_section(raw, "sidebar")
    watchdog_raw = _require_section(raw, "watchdog")
    sdd_raw = _require_section(raw, "sdd")
    pulse_raw = _require_section(raw, "pulse")

    herdr_bin = environ.get("HERDR_BIN_PATH") or _require_str(herdr_raw, "command")
    quota_cooldown_sec = _require_int(watchdog_raw, "quota_cooldown_sec", lo=30, hi=86400)
    max_quota_cooldown_sec = _require_int(
        watchdog_raw, "max_quota_cooldown_sec", lo=quota_cooldown_sec, hi=86400
    )

    return AppConfig(
        hud=HudDisplayConfig(
            split_ratio=_require_float(hud_raw, "split_ratio", lo=0.10, hi=0.50),
            min_split_rows=_require_int(hud_raw, "min_split_rows", lo=10, hi=200),
            refresh_interval_sec=_require_float(hud_raw, "refresh_interval_sec", lo=0.2, hi=60.0),
            renderer_timeout_sec=_require_float(hud_raw, "renderer_timeout_sec", lo=0.2, hi=30.0),
            shell_ready_timeout_sec=_require_float(hud_raw, "shell_ready_timeout_sec", lo=0.5, hi=30.0),
            runner_start_timeout_sec=_require_float(hud_raw, "runner_start_timeout_sec", lo=0.5, hi=15.0),
            pane_label=_require_str(hud_raw, "pane_label"),
            max_error_preview_chars=_require_int(hud_raw, "max_error_preview_chars", lo=20, hi=500),
        ),
        herdr=HerdrClientConfig(
            command=herdr_bin,
            command_timeout_sec=_require_float(herdr_raw, "command_timeout_sec", lo=0.5, hi=120.0),
            metadata_source=_require_str(herdr_raw, "metadata_source"),
            metadata_ttl_ms=_require_int(herdr_raw, "metadata_ttl_ms", lo=1000, hi=86400000),
        ),
        session=SessionPathsConfig(
            base_dir_name=_require_str(session_raw, "base_dir_name"),
            snapshot_filename=_require_str(session_raw, "snapshot_filename"),
            state_filename=_require_str(session_raw, "state_filename"),
            session_filename=_require_str(session_raw, "session_filename"),
        ),
        sidebar=SidebarTokensConfig(
            workspace_goal_token=_require_str(sidebar_raw, "workspace_goal_token"),
            workspace_progress_token=_require_str(sidebar_raw, "workspace_progress_token"),
            agent_task_token=_require_str(sidebar_raw, "agent_task_token"),
            goal_fg=_require_str(sidebar_raw, "goal_fg"),
            progress_fg=_require_str(sidebar_raw, "progress_fg"),
            task_fg=_require_str(sidebar_raw, "task_fg"),
        ),
        watchdog=WatchdogConfig(
            poll_interval_sec=_require_float(watchdog_raw, "poll_interval_sec", lo=0.5, hi=300.0),
            stall_timeout_sec=_require_int(watchdog_raw, "stall_timeout_sec", lo=30, hi=86400),
            quota_cooldown_sec=quota_cooldown_sec,
            max_quota_cooldown_sec=max_quota_cooldown_sec,
            wake_cooldown_sec=_require_int(watchdog_raw, "wake_cooldown_sec", lo=10, hi=3600),
            pane_tail_lines=_require_int(watchdog_raw, "pane_tail_lines", lo=5, hi=200),
            quota_patterns=_require_str_tuple(watchdog_raw, "quota_patterns"),
            billing_patterns=_require_str_tuple(watchdog_raw, "billing_patterns"),
        ),
        sdd=SddConfig(
            state_max_age_sec=_require_int(sdd_raw, "state_max_age_sec", lo=60, hi=604800),
        ),
        pulse=PulseConfig(
            utility_label_prefixes=_require_str_tuple(pulse_raw, "utility_label_prefixes"),
            utility_poll_interval_sec=_require_float(pulse_raw, "utility_poll_interval_sec", lo=0.5, hi=60.0),
            max_utility_panes=_require_int(pulse_raw, "max_utility_panes", lo=0, hi=16),
            lead_bg_poll_interval_sec=_require_float(pulse_raw, "lead_bg_poll_interval_sec", lo=1.0, hi=60.0),
            lead_bg_tail_lines=_require_int(pulse_raw, "lead_bg_tail_lines", lo=5, hi=100),
        ),
    )
