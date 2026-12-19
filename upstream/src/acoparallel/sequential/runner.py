"""Reference sequential ACO implementation (OE-1 / E-02)."""

from __future__ import annotations

from copy import deepcopy
from math import inf
import random
from typing import Sequence

from acoparallel.core.aco import Colony, PheromoneState, compute_bounds
from acoparallel.core.models import AcoConfig, AcoResult, Partition
from acoparallel.metrics.profiler import ExecutionProfiler, get_git_commit_hash


class SequentialACO:
    """Sequential runner with no global state."""

    def __init__(self, config: AcoConfig | None = None) -> None:
        self.config = config or AcoConfig()

    def run(
        self,
        dataset: Sequence[Sequence[float]],
        k: int,
        seed: int | None = None,
    ) -> AcoResult:
        """Run sequential ACO and return the partition and metrics."""
        m_samples = len(dataset)
        n_features = len(dataset[0])
        bounds = compute_bounds(dataset)

        rng = random.Random(seed) if seed is not None else random.Random()
        profiler = ExecutionProfiler()
        profiler.start()

        pheromones = PheromoneState(m_samples, k)
        colony = Colony(m_samples, n_features, k, bounds, self.config, rng)

        no_improve = 0
        best_so_far = inf
        iterations = 0

        while no_improve < self.config.max_no_improve:
            iterations += 1
            colony.construct_classification_sequential(dataset, pheromones, rng)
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
                    ant.apply_kmeans_full(dataset, tol=self.config.kmeans_tol)
                    if ant.inertia < colony.best_inertia:
                        colony.best_inertia = ant.inertia
                        colony.best_labels = ant.labels.copy()
                        colony.best_centroids = deepcopy(ant.centroids)

        summary = profiler.stop()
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
            n_cores=1,
            seed=seed,
            mode="sequential",
            commit_hash=get_git_commit_hash(),
            pheromone_matrix=pheromones.snapshot(),
        )
