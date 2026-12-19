"""Ant colony optimization for quantitative clustering."""

from __future__ import annotations

from copy import deepcopy
from math import inf
import random
from typing import Sequence
import numpy as np

from acoparallel.core.models import AcoConfig


def compute_bounds(dataset: Sequence[Sequence[float]]) -> list[list[float]]:
    """Compute each feature's lower and upper bounds."""
    if not dataset:
        raise ValueError("The dataset is empty.")
    n_cols = len(dataset[0])
    mins = [min(row[j] for row in dataset) for j in range(n_cols)]
    maxs = [max(row[j] for row in dataset) for j in range(n_cols)]
    return [mins, maxs]


class PheromoneState:
    """Maintain the global M by R pheromone matrix."""

    def __init__(self, m_samples: int, k_clusters: int, buffer: np.ndarray | None = None) -> None:
        self.m = m_samples
        self.k = k_clusters
        if buffer is not None:
            self.trail = buffer
            self.trail[:] = 0.0
        else:
            self.trail = np.zeros((m_samples, k_clusters), dtype=np.float64)

    def snapshot(self) -> np.ndarray:
        """Copy the current pheromone trail."""
        return self.trail.copy()

    def update(self, deltas: np.ndarray, rho: float) -> None:
        """Evaporate and add deposits accumulated in this iteration."""
        self.trail[:] = (1.0 - rho) * self.trail + rho * deltas

    def intensify(self, best_labels: Sequence[int], best_inertia: float, q: float) -> None:
        """Reinforce the best partition seen so far."""
        if not best_labels or best_inertia <= 0.0 or best_inertia == inf:
            return
        deposit = q / best_inertia
        for idx, cluster_1based in enumerate(best_labels):
            self.trail[idx, cluster_1based - 1] = deposit


class Ant:
    """Construct and refine a partition of M observations into K clusters."""

    def __init__(self) -> None:
        self.unassigned_nodes: list[int] = []
        self.centroids: list[list[float]] = []
        self.cardinalities: list[int] = []
        self.labels: list[int] = []
        self.inertia: float = inf

    def squared_distance(
        self,
        dataset: Sequence[Sequence[float]],
        individual_1based: int,
        cluster_1based: int,
    ) -> float:
        """Squared Euclidean distance between a point and centroid using one-based indices."""
        point = dataset[individual_1based - 1]
        cg = self.centroids[cluster_1based - 1]
        return sum((p - c) ** 2 for p, c in zip(point, cg))

    def initialize(
        self,
        m_samples: int,
        n_features: int,
        k_clusters: int,
        bounds: Sequence[Sequence[float]],
        rng: random.Random,
    ) -> None:
        """Sample initial centroids within each feature's bounds."""
        self.centroids = [
            [rng.uniform(bounds[0][j], bounds[1][j]) for j in range(n_features)]
            for _ in range(k_clusters)
        ]
        self.unassigned_nodes = list(range(1, m_samples + 1))
        self.cardinalities = [0] * k_clusters
        self.labels = [0] * m_samples
        self.inertia = inf

    def walk_and_classify(
        self,
        remaining_nodes: int,
        dataset: Sequence[Sequence[float]],
        pheromone_trail: Sequence[Sequence[float]] | np.ndarray,
        delta_accum: Sequence[list[float]] | np.ndarray,
        config: AcoConfig,
        rng: random.Random,
    ) -> None:
        """Sample a pending point, assign it probabilistically and update its centroid."""
        k_clusters = len(self.centroids)
        n_features = len(dataset[0])

        pick_idx = rng.randrange(remaining_nodes)
        node_id = self.unassigned_nodes[pick_idx]
        self.unassigned_nodes[pick_idx], self.unassigned_nodes[remaining_nodes - 1] = (
            self.unassigned_nodes[remaining_nodes - 1],
            self.unassigned_nodes[pick_idx],
        )

        weights: list[float] = []
        pher_row = pheromone_trail[node_id - 1]
        for c in range(1, k_clusters + 1):
            dist_term = self.squared_distance(dataset, node_id, c) + config.min_base
            weights.append(
                ((float(pher_row[c - 1]) + config.min_fero) ** config.alpha)
                * (dist_term ** (-config.beta))
            )

        total_weight = sum(weights)
        if not total_weight or total_weight == inf:
            assigned_cluster = rng.randrange(1, k_clusters + 1)
        else:
            r_val = rng.random()
            acc = 0.0
            assigned_cluster = k_clusters
            for c, w in enumerate(weights, start=1):
                acc += w / total_weight
                if r_val <= acc:
                    assigned_cluster = c
                    break

        dist = self.squared_distance(dataset, node_id, assigned_cluster)
        delta_accum[node_id - 1][assigned_cluster - 1] += config.q / (dist + config.min_base)

        card = self.cardinalities[assigned_cluster - 1]
        point = dataset[node_id - 1]
        if card == 0:
            self.centroids[assigned_cluster - 1] = list(point)
        else:
            old_cg = self.centroids[assigned_cluster - 1]
            self.centroids[assigned_cluster - 1] = [
                (card * old_cg[j] + point[j]) / (card + 1) for j in range(n_features)
            ]

        self.cardinalities[assigned_cluster - 1] += 1
        self.labels[node_id - 1] = assigned_cluster

    def compute_inertia_given_cg(self, dataset: Sequence[Sequence[float]]) -> float:
        """Compute mean within-cluster inertia W(P)/M given labels and centroids."""
        m_samples = len(dataset)
        if not m_samples:
            self.inertia = inf
            return self.inertia
        self.inertia = (
            sum(
                self.squared_distance(dataset, i, cluster_id)
                for i, cluster_id in enumerate(self.labels, start=1)
            )
            / m_samples
        )
        return self.inertia

    def determine_classification_and_inertia(self, dataset: Sequence[Sequence[float]]) -> None:
        """Assign points to their nearest centroids and recompute inertia."""
        m_samples = len(dataset)
        k_clusters = len(self.centroids)
        self.labels = [0] * m_samples
        self.cardinalities = [0] * k_clusters
        total_dist = 0.0
        for i in range(1, m_samples + 1):
            dists = [self.squared_distance(dataset, i, j) for j in range(1, k_clusters + 1)]
            min_d = min(dists)
            cls_id = dists.index(min_d) + 1
            self.labels[i - 1] = cls_id
            self.cardinalities[cls_id - 1] += 1
            total_dist += min_d
        self.inertia = total_dist / m_samples if m_samples else inf

    def compute_cg_given_classification(self, dataset: Sequence[Sequence[float]]) -> None:
        """Recompute cluster centroids from their members."""
        k_clusters = len(self.centroids)
        n_features = len(dataset[0])
        prev_centroids = deepcopy(self.centroids)
        self.centroids = [[0.0] * n_features for _ in range(k_clusters)]
        for i, cls_id in enumerate(self.labels):
            row = dataset[i]
            cg = self.centroids[cls_id - 1]
            for j in range(n_features):
                cg[j] += row[j]
        for c in range(k_clusters):
            if self.cardinalities[c]:
                self.centroids[c] = [x / self.cardinalities[c] for x in self.centroids[c]]
            elif prev_centroids:
                self.centroids[c] = prev_centroids[c]

    def apply_kmeans_full(self, dataset: Sequence[Sequence[float]], tol: float = 0.001) -> None:
        """Apply iterative k-means until inertia stabilizes."""
        prev_inertia = inf
        while abs(prev_inertia - self.inertia) > tol:
            prev_inertia = self.inertia
            self.determine_classification_and_inertia(dataset)
            self.compute_cg_given_classification(dataset)
        self.determine_classification_and_inertia(dataset)


class Colony:
    """Coordinate solution construction across a colony."""

    def __init__(
        self,
        m_samples: int,
        n_features: int,
        k_clusters: int,
        bounds: Sequence[Sequence[float]],
        config: AcoConfig,
        rng: random.Random,
    ) -> None:
        self.config = config
        self.m = m_samples
        self.n = n_features
        self.k = k_clusters
        self.ants = [Ant() for _ in range(config.n_ants)]
        for ant in self.ants:
            ant.initialize(m_samples, n_features, k_clusters, bounds, rng)
        self.best_inertia: float = inf
        self.best_labels: list[int] = []
        self.best_centroids: list[list[float]] = []

    def construct_classification_sequential(
        self,
        dataset: Sequence[Sequence[float]],
        pheromones: PheromoneState,
        rng: random.Random,
    ) -> None:
        """Run one sequential iteration over the entire colony."""
        delta_accum = np.zeros((self.m, self.k), dtype=np.float64)
        for step in range(self.m):
            remaining = self.m - step
            for ant in self.ants:
                ant.walk_and_classify(
                    remaining, dataset, pheromones.trail, delta_accum, self.config, rng
                )

        best_ant = min(
            self.ants,
            key=lambda a: a.compute_inertia_given_cg(dataset),
        )
        for ant in self.ants:
            ant.cardinalities = [0] * self.k

        pheromones.update(delta_accum, self.config.rho)
        if best_ant.inertia < self.best_inertia:
            self.best_inertia = best_ant.inertia
            self.best_labels = best_ant.labels.copy()
            self.best_centroids = deepcopy(best_ant.centroids)
        pheromones.intensify(self.best_labels, self.best_inertia, self.config.q)
