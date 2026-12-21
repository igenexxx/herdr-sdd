"""Pure-stdlib host memory and worker-capacity diagnostics for Herdr SDD Doctor."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

CmdRunner = Callable[[Sequence[str], float], tuple[int, str, str]]

_VM_PAGE_SIZE_RE = re.compile(r"page size of (\d+) bytes", re.IGNORECASE)
_VM_STAT_LINE_RE = re.compile(r"^Pages\s+(free|inactive|purgeable):\s+(\d+)\.", re.IGNORECASE)
_RECOMMENDED_MEM_PER_WORKER_MB = 1200


def _unavailable_result() -> dict[str, Any]:
    return {
        "memAvailableMb": None,
        "memTotalMb": None,
        "swapUsedMb": None,
        "swapTotalMb": None,
        "source": "unavailable",
        "recommendedMaxWorkers": None,
    }


def _recommended_workers(avail_mb: int | None) -> int | None:
    if avail_mb is None:
        return None
    return max(1, min(4, avail_mb // _RECOMMENDED_MEM_PER_WORKER_MB))


def _default_run_cmd(cmd: Sequence[str], timeout: float) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, check=False, shell=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return (127, "", str(exc))


def _probe_linux_meminfo(proc_meminfo: Path) -> dict[str, Any]:
    try:
        text = proc_meminfo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _unavailable_result()
    parsed: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        tokens = rest.strip().split()
        if tokens and tokens[0].isdigit():
            parsed[key.strip()] = int(tokens[0])
    if "MemAvailable" not in parsed:
        return _unavailable_result()
    avail_mb = parsed["MemAvailable"] // 1024
    total_mb = (parsed["MemTotal"] // 1024) if "MemTotal" in parsed else None
    swap_total_mb = (parsed["SwapTotal"] // 1024) if "SwapTotal" in parsed else None
    swap_used_mb = (
        max(0, (parsed["SwapTotal"] - parsed["SwapFree"]) // 1024)
        if ("SwapTotal" in parsed and "SwapFree" in parsed)
        else None
    )
    return {
        "memAvailableMb": avail_mb,
        "memTotalMb": total_mb,
        "swapUsedMb": swap_used_mb,
        "swapTotalMb": swap_total_mb,
        "source": "proc_meminfo",
        "recommendedMaxWorkers": _recommended_workers(avail_mb),
    }


def _probe_macos_vm_stat(run_cmd: CmdRunner, timeout_sec: float) -> dict[str, Any]:
    rc, vm_out, _ = run_cmd(["vm_stat"], timeout_sec)
    if rc != 0 or not vm_out:
        return _unavailable_result()
    page_m = _VM_PAGE_SIZE_RE.search(vm_out)
    page_size = int(page_m.group(1)) if page_m else 4096
    pages = {
        m.group(1).lower(): int(m.group(2))
        for line in vm_out.splitlines()
        if (m := _VM_STAT_LINE_RE.match(line.strip()))
    }
    if not pages or page_size <= 0:
        return _unavailable_result()
    avail_mb = (pages.get("free", 0) + pages.get("inactive", 0) + pages.get("purgeable", 0)) * page_size // 1_048_576
    sc_rc, sc_out, _ = run_cmd(["sysctl", "-n", "hw.memsize"], timeout_sec)
    total_mb = (int(sc_out.strip()) // 1_048_576) if (sc_rc == 0 and sc_out.strip().isdigit()) else None
    return {
        "memAvailableMb": avail_mb,
        "memTotalMb": total_mb,
        "swapUsedMb": None,
        "swapTotalMb": None,
        "source": "vm_stat",
        "recommendedMaxWorkers": _recommended_workers(avail_mb),
    }


def probe_system_resources(
    *,
    platform_name: str | None = None,
    proc_meminfo: Path = Path("/proc/meminfo"),
    run_cmd: CmdRunner | None = None,
    timeout_sec: float = 1.0,
) -> dict[str, Any]:
    """Probe available/total host memory and recommended max workers using stdlib only."""
    plat = (sys.platform if platform_name is None else platform_name).strip().lower()
    if plat in ("linux", "wsl") or plat.startswith("linux"):
        return _probe_linux_meminfo(proc_meminfo)
    if plat in ("macos", "darwin"):
        return _probe_macos_vm_stat(run_cmd or _default_run_cmd, timeout_sec)
    return _unavailable_result()
