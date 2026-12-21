"""Schema-validated configuration loader with fail-closed behavior."""

from __future__ import annotations

import json
import math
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
class FinOpsConfig:
    bind_host: str
    max_payload_bytes: int
    finops_filename: str
    trace_filename: str
    max_trace_bytes: int
    pricing_per_mtok: Mapping[str, Mapping[str, float]]


@dataclass(frozen=True)
class ResourcesConfig:
    max_live_workers: int
    max_global_agents: int
    min_available_mem_mb: int
    auto_reap_merged: bool
    reap_merged_after_sec: int
    ps_probe_timeout_sec: float


@dataclass(frozen=True)
class AppConfig:
    hud: HudDisplayConfig
    herdr: HerdrClientConfig
    session: SessionPathsConfig
    sidebar: SidebarTokensConfig
    watchdog: WatchdogConfig
    sdd: SddConfig
    pulse: PulseConfig
    finops: FinOpsConfig
    resources: ResourcesConfig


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
    if not math.isfinite(num) or not (lo <= num <= hi):
        raise HudConfigurationError("CONFIG_OUT_OF_RANGE", f"'{key}'={num} outside [{lo}, {hi}]")
    return num


def _require_int(section: Mapping[str, Any], key: str, *, lo: int, hi: int) -> int:
    value = section.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected int for '{key}'")
    if not (lo <= value <= hi):
        raise HudConfigurationError("CONFIG_OUT_OF_RANGE", f"'{key}'={value} outside [{lo}, {hi}]")
    return value


def _require_bool(section: Mapping[str, Any], key: str) -> bool:
    value = section.get(key)
    if not isinstance(value, bool):
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected bool for '{key}'")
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


def _require_filename(section: Mapping[str, Any], key: str) -> str:
    name = _require_str(section, key)
    if "/" in name or "\\" in name or ".." in name:
        raise HudConfigurationError("CONFIG_INVALID_FILENAME", f"Unsafe filename for '{key}': {name!r}")
    return name


def _require_pricing_table(section: Mapping[str, Any], key: str) -> dict[str, dict[str, float]]:
    raw_table = section.get(key)
    if not isinstance(raw_table, Mapping) or "default" not in raw_table:
        raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Expected pricing map with 'default' for '{key}'")
    table: dict[str, dict[str, float]] = {}
    for model_key, rates in raw_table.items():
        if not isinstance(model_key, str) or not model_key.strip() or not isinstance(rates, Mapping):
            raise HudConfigurationError("CONFIG_INVALID_TYPE", f"Invalid pricing entry '{model_key}'")
        table[model_key.strip().lower()] = {
            rate_k: _require_float(rates, rate_k, lo=0.0, hi=10000.0)
            for rate_k in ("input", "output", "cache_read", "cache_creation")
        }
    return table


def _parse_finops_config(raw: Mapping[str, Any]) -> FinOpsConfig:
    finops_raw = _require_section(raw, "finops")
    bind_host = _require_str(finops_raw, "bind_host")
    if bind_host != "127.0.0.1":
        raise HudConfigurationError("CONFIG_INVALID_HOST", f"finops.bind_host must be '127.0.0.1', got {bind_host!r}")
    return FinOpsConfig(
        bind_host=bind_host,
        max_payload_bytes=_require_int(finops_raw, "max_payload_bytes", lo=1024, hi=2_097_152),
        finops_filename=_require_filename(finops_raw, "finops_filename"),
        trace_filename=_require_filename(finops_raw, "trace_filename"),
        max_trace_bytes=_require_int(finops_raw, "max_trace_bytes", lo=1024, hi=104_857_600),
        pricing_per_mtok=_require_pricing_table(finops_raw, "pricing_per_mtok"),
    )


def _parse_resources_config(raw: Mapping[str, Any]) -> ResourcesConfig:
    res_raw = _require_section(raw, "resources")
    return ResourcesConfig(
        max_live_workers=_require_int(res_raw, "max_live_workers", lo=1, hi=32),
        max_global_agents=_require_int(res_raw, "max_global_agents", lo=1, hi=64),
        min_available_mem_mb=_require_int(res_raw, "min_available_mem_mb", lo=128, hi=65536),
        auto_reap_merged=_require_bool(res_raw, "auto_reap_merged"),
        reap_merged_after_sec=_require_int(res_raw, "reap_merged_after_sec", lo=10, hi=3600),
        ps_probe_timeout_sec=_require_float(res_raw, "ps_probe_timeout_sec", lo=0.2, hi=5.0),
    )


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
        finops=_parse_finops_config(raw),
        resources=_parse_resources_config(raw),
    )
