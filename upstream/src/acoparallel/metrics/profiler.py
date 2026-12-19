"""Wall time, CPU, memory and Git provenance (RF-004, RC-001)."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
from time import perf_counter
import psutil


def get_git_commit_hash(repo_dir: str | Path | None = None) -> str:
    """Return the short Git revision if available (RC-001)."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_dir) if repo_dir else None,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


@dataclass
class ProfileSummary:
    """System metrics for a single run."""

    wall_time_s: float
    cpu_percent: float
    peak_rss_mb: float


class ExecutionProfiler:
    """Measure wall time, CPU use and peak memory with psutil."""

    def __init__(self) -> None:
        self._proc = psutil.Process(os.getpid())
        self._t0: float = 0.0
        self._cpu_t0: float = 0.0
        self._rss_start: int = 0

    def start(self) -> None:
        """Start measurement."""
        self._rss_start = self._proc.memory_info().rss
        cpu = self._proc.cpu_times()
        self._cpu_t0 = cpu.user + cpu.system
        self._t0 = perf_counter()

    def stop(self) -> ProfileSummary:
        """Finish measurement and summarize the metrics."""
        wall = max(perf_counter() - self._t0, 1e-12)
        cpu = self._proc.cpu_times()
        cpu_used = max((cpu.user + cpu.system) - self._cpu_t0, 0.0)
        rss_end = self._proc.memory_info().rss
        peak_rss_mb = max(self._rss_start, rss_end) / (1024.0 * 1024.0)
        cpu_percent = (cpu_used / wall) * 100.0
        return ProfileSummary(
            wall_time_s=wall,
            cpu_percent=cpu_percent,
            peak_rss_mb=peak_rss_mb,
        )
