"""Data models and ACO configuration (IEEE 1016, section 5.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import numpy as np


@dataclass
class AcoConfig:
    """Clustering hyperparameters."""

    n_ants: int = 10
    alpha: float = 1.0
    beta: float = 1.0
    rho: float = 0.5
    q: float = 1.0
    max_no_improve: int = 20
    kmeans_active: bool = False
    kmeans_every: int = 5
    kmeans_tol: float = 0.001
    min_fero: float = 1e-6
    min_base: float = 1e-6

    def __post_init__(self) -> None:
        if self.n_ants < 1:
            raise ValueError("n_ants must be >= 1.")
        if self.max_no_improve < 1:
            raise ValueError("max_no_improve must be >= 1.")
        if not (0.0 < self.rho <= 1.0):
            raise ValueError("rho must be in (0, 1].")
        if self.q <= 0.0:
            raise ValueError("q must be > 0.")


@dataclass
class Partition:
    """Partition of M observations into K clusters."""

    labels: list[int]
    centroids: list[list[float]]
    w_p: float

    def to_record(self) -> dict[str, Any]:
        """Return a plain dictionary describing the partition."""
        return {
            "w_p": self.w_p,
            "n_samples": len(self.labels),
            "n_clusters": len(self.centroids),
            "labels": list(self.labels),
        }


@dataclass
class AcoResult:
    """ACO solution with performance metrics (RF-004)."""

    partition: Partition
    inertia: float
    iterations: int
    wall_time_s: float
    time_per_iter_s: float
    cpu_percent: float
    peak_rss_mb: float
    n_cores: int
    seed: int | None
    mode: str
    commit_hash: str
    pheromone_matrix: np.ndarray | None = field(default=None, repr=False)

    def to_csv_row(self, dataset_name: str, k: int, run_id: int = 1) -> dict[str, Any]:
        """Return a flat CSV record (RQ-002)."""
        return {
            "run_id": run_id,
            "dataset": dataset_name,
            "k": k,
            "mode": self.mode,
            "n_cores": self.n_cores,
            "seed": "" if self.seed is None else self.seed,
            "inertia_wp": self.inertia,
            "iterations": self.iterations,
            "wall_time_s": self.wall_time_s,
            "time_per_iter_s": self.time_per_iter_s,
            "cpu_percent": self.cpu_percent,
            "peak_rss_mb": self.peak_rss_mb,
            "commit_hash": self.commit_hash,
        }
