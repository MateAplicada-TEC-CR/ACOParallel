"""Multicore parallel implementation."""

from acoparallel.parallel.coordinator import ParallelCoordinator
from acoparallel.parallel.worker import evaluate_subcolony, worker_init

__all__ = ["ParallelCoordinator", "evaluate_subcolony", "worker_init"]
