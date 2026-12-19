"""AcoParallel: multicore ant colony optimization for numeric clustering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from acoparallel.core.models import AcoConfig, AcoResult, Partition
from acoparallel.io.loader import load_dataset, validate_k
from acoparallel.parallel.coordinator import ParallelCoordinator
from acoparallel.sequential.runner import SequentialACO
from acoparallel.stats.non_inferiority import NonInferiorityReport, evaluate_non_inferiority

__version__ = "0.1.0"


def run(
    dataset_path: str | Path,
    k: int,
    n_cores: int = 1,
    seed: int | None = None,
    **params: Any,
) -> AcoResult:
    """Run the sequential implementation for one core, otherwise the parallel implementation."""
    dataset = load_dataset(dataset_path)
    validate_k(k, len(dataset))
    config = AcoConfig(**params)
    if n_cores == 1:
        return SequentialACO(config=config).run(dataset, k=k, seed=seed)
    return ParallelCoordinator(config=config).run(dataset, k=k, n_cores=n_cores, seed=seed)


def compare_non_inferiority(
    dataset_path: str | Path,
    k: int,
    n_cores: int,
    repeats: int = 30,
    delta: float | None = None,
    seed: int = 42,
    **params: Any,
) -> NonInferiorityReport:
    """Run both implementations with paired seeds and assess non-inferiority (RF-002)."""
    dataset = load_dataset(dataset_path)
    validate_k(k, len(dataset))
    config = AcoConfig(**params)
    seq_runner = SequentialACO(config=config)
    par_runner = ParallelCoordinator(config=config)

    seq_inertias: list[float] = []
    par_inertias: list[float] = []
    for rep in range(repeats):
        rep_seed = seed + rep
        seq_inertias.append(seq_runner.run(dataset, k=k, seed=rep_seed).inertia)
        par_inertias.append(par_runner.run(dataset, k=k, n_cores=n_cores, seed=rep_seed).inertia)

    return evaluate_non_inferiority(seq_inertias, par_inertias, delta=delta)


__all__ = [
    "AcoConfig",
    "AcoResult",
    "NonInferiorityReport",
    "ParallelCoordinator",
    "Partition",
    "SequentialACO",
    "__version__",
    "compare_non_inferiority",
    "run",
]
