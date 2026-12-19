"""AcoParallel level 2 workers with multiprocessing.shared_memory."""

from __future__ import annotations

from copy import deepcopy
from math import inf
from multiprocessing import shared_memory
import random
import numpy as np

from acoparallel.core.aco import Ant
from acoparallel.core.models import AcoConfig

# Worker-local state, compatible with fork and spawn.
_worker_dataset: list[list[float]] = []
_worker_m: int = 0
_worker_k: int = 0
_worker_config: AcoConfig | None = None
_worker_shm_pher: shared_memory.SharedMemory | None = None
_worker_pher_view: np.ndarray | None = None
_worker_shm_deltas: list[shared_memory.SharedMemory] = []
_worker_delta_views: list[np.ndarray] = []
_worker_base_seed: int | None = None


def worker_init(
    dataset: list[list[float]],
    m_samples: int,
    k_clusters: int,
    config: AcoConfig,
    shm_pher_name: str,
    shm_delta_names: list[str],
    base_seed: int | None,
) -> None:
    """Initialize a worker once at pool creation."""
    global _worker_dataset, _worker_m, _worker_k, _worker_config
    global _worker_shm_pher, _worker_pher_view
    global _worker_shm_deltas, _worker_delta_views, _worker_base_seed

    _worker_dataset = dataset
    _worker_m = m_samples
    _worker_k = k_clusters
    _worker_config = config
    _worker_base_seed = base_seed

    _worker_shm_pher = shared_memory.SharedMemory(name=shm_pher_name)
    _worker_pher_view = np.ndarray(
        (m_samples, k_clusters), dtype=np.float64, buffer=_worker_shm_pher.buf
    )

    _worker_shm_deltas = [shared_memory.SharedMemory(name=name) for name in shm_delta_names]
    _worker_delta_views = [
        np.ndarray((m_samples, k_clusters), dtype=np.float64, buffer=shm.buf)
        for shm in _worker_shm_deltas
    ]


def evaluate_subcolony(
    task: tuple[list[list[list[float]]], int, int],
) -> list[tuple[list[list[float]], list[int], list[int], float]]:
    """Evaluate a subcolony for one iteration using shared memory."""
    centroids_list, group_idx, iteration = task
    assert _worker_config is not None
    assert _worker_pher_view is not None

    if _worker_base_seed is not None:
        rng = random.Random(f"{_worker_base_seed}-{group_idx}-{iteration}")
    else:
        rng = random.Random()

    delta_arr = _worker_delta_views[group_idx]
    delta_arr[:] = 0.0

    results: list[tuple[list[list[float]], list[int], list[int], float]] = []
    for initial_cg in centroids_list:
        ant = Ant()
        ant.centroids = deepcopy(initial_cg)
        ant.unassigned_nodes = list(range(1, _worker_m + 1))
        ant.cardinalities = [0] * _worker_k
        ant.labels = [0] * _worker_m
        ant.inertia = inf

        for step in range(_worker_m):
            ant.walk_and_classify(
                _worker_m - step,
                _worker_dataset,
                _worker_pher_view,
                delta_arr,
                _worker_config,
                rng,
            )
        ant.compute_inertia_given_cg(_worker_dataset)
        results.append((ant.centroids, ant.labels, ant.cardinalities, ant.inertia))

    return results
