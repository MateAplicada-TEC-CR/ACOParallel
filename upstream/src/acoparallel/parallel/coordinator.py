"""Multicore process coordinator (RF-001, RF-003)."""

from __future__ import annotations

from copy import deepcopy
from math import inf
import multiprocessing as mp
from multiprocessing import shared_memory
from multiprocessing.pool import Pool as PoolType
import os
import random
from typing import Sequence
import numpy as np

from acoparallel.core.aco import Colony, PheromoneState, compute_bounds
from acoparallel.core.models import AcoConfig, AcoResult, Partition
from acoparallel.metrics.profiler import ExecutionProfiler, get_git_commit_hash
from acoparallel.parallel.worker import evaluate_subcolony, worker_init


class ParallelCoordinator:
    """Coordinate workers with shared memory."""

    def __init__(self, config: AcoConfig | None = None, mp_context: str | None = None) -> None:
        self.config = config or AcoConfig()
        self.mp_context = mp_context

    def _construct_iteration(
        self,
        colony: Colony,
        pool: PoolType,
        n_workers: int,
        iteration: int,
        pheromones: PheromoneState,
        delta_views: list[np.ndarray],
    ) -> None:
        """Split ants among workers and consolidate deposits."""
        indices_by_slot: list[list[int]] = [[] for _ in range(n_workers)]
        centroids_by_slot: list[list[list[list[float]]]] = [[] for _ in range(n_workers)]

        for idx, ant in enumerate(colony.ants):
            slot = idx % n_workers
            indices_by_slot[slot].append(idx)
            centroids_by_slot[slot].append(ant.centroids)

        active_slots = [slot for slot in range(n_workers) if centroids_by_slot[slot]]
        tasks = [(centroids_by_slot[slot], slot, iteration) for slot in active_slots]

        group_results = pool.map(evaluate_subcolony, tasks)

        total_deltas = np.zeros((colony.m, colony.k), dtype=np.float64)
        for slot in active_slots:
            total_deltas += delta_views[slot]

        for slot, results in zip(active_slots, group_results):
            for ant_idx, (cg, labels, cards, inertia) in zip(indices_by_slot[slot], results):
                ant = colony.ants[ant_idx]
                ant.centroids = cg
                ant.labels = labels
                ant.cardinalities = cards
                ant.inertia = inertia

        best_ant = min(colony.ants, key=lambda a: a.inertia)
        for ant in colony.ants:
            ant.cardinalities = [0] * colony.k

        pheromones.update(total_deltas, self.config.rho)
        if best_ant.inertia < colony.best_inertia:
            colony.best_inertia = best_ant.inertia
            colony.best_labels = best_ant.labels.copy()
            colony.best_centroids = deepcopy(best_ant.centroids)
        pheromones.intensify(colony.best_labels, colony.best_inertia, self.config.q)

    def run(
        self,
        dataset: Sequence[Sequence[float]],
        k: int,
        n_cores: int | None = None,
        seed: int | None = None,
    ) -> AcoResult:
        """Run parallel ACO with n_cores processes and release shared memory."""
        dataset_list = [list(row) for row in dataset]
        m_samples = len(dataset_list)
        n_features = len(dataset_list[0])
        bounds = compute_bounds(dataset_list)

        requested_cores = n_cores if n_cores is not None else (os.cpu_count() or 1)
        if requested_cores < 1:
            raise ValueError("n_cores must be >= 1.")
        effective_workers = min(requested_cores, self.config.n_ants)

        byte_size = m_samples * k * 8
        shm_pher = shared_memory.SharedMemory(create=True, size=byte_size)
        shm_deltas = [
            shared_memory.SharedMemory(create=True, size=byte_size)
            for _ in range(effective_workers)
        ]
        all_shm = [shm_pher, *shm_deltas]

        pher_view: np.ndarray | None = None
        delta_views: list[np.ndarray] = []
        pheromones: PheromoneState | None = None

        profiler = ExecutionProfiler()
        profiler.start()

        try:
            pher_view = np.ndarray((m_samples, k), dtype=np.float64, buffer=shm_pher.buf)
            pheromones = PheromoneState(m_samples, k, buffer=pher_view)
            delta_views = [
                np.ndarray((m_samples, k), dtype=np.float64, buffer=shm.buf)
                for shm in shm_deltas
            ]

            rng = random.Random(seed) if seed is not None else random.Random()
            colony = Colony(m_samples, n_features, k, bounds, self.config, rng)

            ctx = mp.get_context(self.mp_context) if self.mp_context else mp.get_context()
            no_improve = 0
            best_so_far = inf
            iterations = 0

            with ctx.Pool(
                processes=effective_workers,
                initializer=worker_init,
                initargs=(
                    dataset_list,
                    m_samples,
                    k,
                    self.config,
                    shm_pher.name,
                    [shm.name for shm in shm_deltas],
                    seed,
                ),
            ) as pool:
                while no_improve < self.config.max_no_improve:
                    iterations += 1
                    self._construct_iteration(
                        colony, pool, effective_workers, iterations, pheromones, delta_views
                    )
                    no_improve += 1

                    if colony.best_inertia < best_so_far:
                        best_so_far = colony.best_inertia
                        no_improve = 0

                    if (
                        self.config.kmeans_active
                        and self.config.kmeans_every > 0
                        and iterations % self.config.kmeans_every == 0
                    ):
                        for ant in colony.ants:
                            ant.apply_kmeans_full(dataset_list, tol=self.config.kmeans_tol)
                            if ant.inertia < colony.best_inertia:
                                colony.best_inertia = ant.inertia
                                colony.best_labels = ant.labels.copy()
                                colony.best_centroids = deepcopy(ant.centroids)

            summary = profiler.stop()
            final_pher = pheromones.snapshot()
            partition = Partition(
                labels=colony.best_labels,
                centroids=colony.best_centroids,
                w_p=colony.best_inertia,
            )
            return AcoResult(
                partition=partition,
                inertia=colony.best_inertia,
                iterations=iterations,
                wall_time_s=summary.wall_time_s,
                time_per_iter_s=summary.wall_time_s / max(iterations, 1),
                cpu_percent=summary.cpu_percent,
                peak_rss_mb=summary.peak_rss_mb,
                n_cores=effective_workers,
                seed=seed,
                mode="parallel",
                commit_hash=get_git_commit_hash(),
                pheromone_matrix=final_pher,
            )
        finally:
            # Release NumPy views before close() to avoid BufferError or segmentation faults.
            if pheromones is not None:
                pheromones.trail = np.empty((0, 0), dtype=np.float64)
            pher_view = None
            delta_views.clear()
            for shm in all_shm:
                try:
                    shm.close()
                except BufferError:
                    pass
                try:
                    shm.unlink()
                except FileNotFoundError:
                    pass
