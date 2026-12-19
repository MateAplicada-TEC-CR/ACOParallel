"""Wilcoxon-Mann-Whitney non-inferiority analysis (RF-002)."""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from typing import Sequence
import numpy as np
from scipy.stats import mannwhitneyu, norm


@dataclass
class NonInferiorityReport:
    """One-sided comparison of parallel and sequential runs."""

    n_runs: int
    median_sequential: float
    median_parallel: float
    hodges_lehmann_diff: float
    upper_ci_95: float
    delta_margin: float
    p_value_one_sided: float
    is_non_inferior: bool
    verdict: str


def evaluate_non_inferiority(
    sequential_inertias: Sequence[float],
    parallel_inertias: Sequence[float],
    delta: float | None = None,
    alpha: float = 0.05,
) -> NonInferiorityReport:
    """Test the median difference against delta using a Hodges-Lehmann estimate and a shifted Mann-Whitney test."""
    seq = np.asarray(sequential_inertias, dtype=np.float64)
    par = np.asarray(parallel_inertias, dtype=np.float64)
    if seq.size < 2 or par.size < 2:
        raise ValueError("At least two runs per group are required.")

    med_seq = float(np.median(seq))
    med_par = float(np.median(par))

    # All pairwise differences (parallel minus sequential). Lower is better.
    pairwise_diffs = np.sort((par[:, None] - seq[None, :]).ravel())
    hl_diff = float(np.median(pairwise_diffs))

    # If delta is unspecified, estimate it using half the robust baseline scale and a floor.
    if delta is None:
        iqr_seq = float(np.percentile(seq, 75) - np.percentile(seq, 25))
        sigma_rob = iqr_seq / 1.349 if iqr_seq > 0 else float(np.std(seq, ddof=1))
        delta_margin = max(0.5 * sigma_rob, 0.001 * abs(med_seq), 1e-9)
    else:
        delta_margin = float(delta)

    n1, n2 = par.size, seq.size
    total_pairs = n1 * n2
    z_crit = float(norm.ppf(1.0 - alpha))
    se_u = sqrt(n1 * n2 * (n1 + n2 + 1) / 12.0)
    upper_rank = int(min(total_pairs - 1, max(0, np.ceil(total_pairs / 2.0 + z_crit * se_u) - 1)))
    upper_ci = float(pairwise_diffs[upper_rank])

    # Shifted one-sided U test: W_par - delta < W_seq.
    _, p_val = mannwhitneyu(par - delta_margin, seq, alternative="less")
    p_value = float(p_val)

    non_inferior = bool(upper_ci < delta_margin and p_value < alpha)
    verdict = "Non-inferior" if non_inferior else "Inconclusive"

    return NonInferiorityReport(
        n_runs=int(min(n1, n2)),
        median_sequential=med_seq,
        median_parallel=med_par,
        hodges_lehmann_diff=hl_diff,
        upper_ci_95=upper_ci,
        delta_margin=delta_margin,
        p_value_one_sided=p_value,
        is_non_inferior=non_inferior,
        verdict=verdict,
    )
