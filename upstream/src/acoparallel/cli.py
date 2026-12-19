"""AcoParallel command-line interface (RU-001, RF-005, RF-008)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import warnings

from acoparallel.core.models import AcoConfig
from acoparallel.io.exporter import export_csv
from acoparallel.io.loader import load_dataset, validate_k
from acoparallel.parallel.coordinator import ParallelCoordinator
from acoparallel.sequential.runner import SequentialACO
from acoparallel.stats.non_inferiority import evaluate_non_inferiority


def clamp_cores(requested_cores: int) -> int:
    """Validate worker count and limit it to the available CPUs (RF-008)."""
    max_cores = os.cpu_count() or 1
    if requested_cores < 1:
        raise ValueError("--cores must be at least 1.")
    if requested_cores > max_cores:
        warnings.warn(
            f"Requested {requested_cores} processes but only {max_cores} "
            f"cores are available. Adjusting to {max_cores}.",
            RuntimeWarning,
            stacklevel=2,
        )
        return max_cores
    return requested_cores


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="acoparallel",
        description="AcoParallel: sequential and multicore ACO.",
        epilog=(
            "Examples:\n"
            "  acoparallel run --dataset data.csv --k 3 --cores 4 --mode simple --seed 42\n"
            "  acoparallel run --dataset data.csv --k 3 --mode comparative --repeats 3\n"
            "  acoparallel run --dataset data.csv --k 3 --cores 4 --mode verify --repeats 30"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command")

    run_p = subparsers.add_parser(
        "run",
        help="Run ACO in simple, comparative or verification mode.",
    )
    run_p.add_argument("--dataset", required=True, help="CSV or XLSX input file.")
    run_p.add_argument("--k", type=int, required=True, help="Number of clusters (K).")
    run_p.add_argument(
        "--cores", type=int, default=1, help="Worker count (default: 1)."
    )
    run_p.add_argument(
        "--mode",
        choices=["simple", "comparative", "verify"],
        default="simple",
        help="Execution mode: simple, comparative or verify (default: simple).",
    )
    run_p.add_argument(
        "--seed", type=int, default=42, help="Base seed (default: 42)."
    )
    run_p.add_argument(
        "--repeats", type=int, default=30, help="Comparative or verification repeats (default: 30)."
    )
    run_p.add_argument(
        "--delta", type=float, default=None, help="Non-inferiority margin (RF-002)."
    )
    run_p.add_argument("--ants", type=int, default=10, help="Ants per colony (default: 10).")
    run_p.add_argument("--alpha", type=float, default=1.0, help="Pheromone weight (default: 1.0).")
    run_p.add_argument("--beta", type=float, default=1.0, help="Visibility weight (default: 1.0).")
    run_p.add_argument("--rho", type=float, default=0.5, help="Evaporation rate (default: 0.5).")
    run_p.add_argument("--q", type=float, default=1.0, help="Constant Q (default: 1.0).")
    run_p.add_argument(
        "--max-no-improve", type=int, default=20, help="Iterations without improvement (default: 20)."
    )
    run_p.add_argument("--kmeans", action="store_true", help="Enable k-means refinement.")
    run_p.add_argument(
        "--kmeans-every", type=int, default=5, help="K-means frequency (default: 5)."
    )
    run_p.add_argument(
        "--output-dir", default="results", help="CSV output directory (default: results)."
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    try:
        cores = clamp_cores(args.cores)
        dataset = load_dataset(args.dataset)
        validate_k(args.k, len(dataset))
        config = AcoConfig(
            n_ants=args.ants,
            alpha=args.alpha,
            beta=args.beta,
            rho=args.rho,
            q=args.q,
            max_no_improve=args.max_no_improve,
            kmeans_active=args.kmeans,
            kmeans_every=args.kmeans_every,
        )
    except Exception as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 1

    dataset_name = Path(args.dataset).name
    out_dir = Path(args.output_dir)

    if args.mode == "simple":
        if cores == 1:
            res = SequentialACO(config=config).run(dataset, k=args.k, seed=args.seed)
        else:
            res = ParallelCoordinator(config=config).run(
                dataset, k=args.k, n_cores=cores, seed=args.seed
            )
        row = res.to_csv_row(dataset_name=dataset_name, k=args.k, run_id=1)
        row["speedup"] = 1.0
        csv_path = export_csv([row], out_dir / "simple_results.csv")
        print(
            f"[simple] W(P)={res.inertia:.6f} | iters={res.iterations} | "
            f"wall={res.wall_time_s:.4f}s | cores={res.n_cores} | CSV={csv_path}"
        )
        return 0

    if args.mode == "comparative":
        max_cores = os.cpu_count() or 1
        core_configs = sorted({c for c in (1, 2, 4, 8, max_cores, cores) if c <= max_cores})
        rows = []
        ref_time_per_iter = None
        for n_c in core_configs:
            for rep in range(1, args.repeats + 1):
                rep_seed = args.seed + rep - 1
                if n_c == 1:
                    res = SequentialACO(config=config).run(dataset, k=args.k, seed=rep_seed)
                else:
                    res = ParallelCoordinator(config=config).run(
                        dataset, k=args.k, n_cores=n_c, seed=rep_seed
                    )
                if n_c == 1 and ref_time_per_iter is None:
                    ref_time_per_iter = res.time_per_iter_s
                speedup = (ref_time_per_iter / res.time_per_iter_s) if ref_time_per_iter else 1.0
                row = res.to_csv_row(dataset_name=dataset_name, k=args.k, run_id=rep)
                row["speedup"] = speedup
                rows.append(row)
        csv_path = export_csv(rows, out_dir / "comparative_results.csv")
        print(
            f"[comparative] Completed {len(rows)} runs on {core_configs} cores | "
            f"CSV={csv_path}"
        )
        return 0

    if args.mode == "verify":
        seq_runner = SequentialACO(config=config)
        par_runner = ParallelCoordinator(config=config)
        seq_inertias: list[float] = []
        par_inertias: list[float] = []
        rows = []
        for rep in range(1, args.repeats + 1):
            rep_seed = args.seed + rep - 1
            r_seq = seq_runner.run(dataset, k=args.k, seed=rep_seed)
            r_par = par_runner.run(dataset, k=args.k, n_cores=cores, seed=rep_seed)
            seq_inertias.append(r_seq.inertia)
            par_inertias.append(r_par.inertia)
            row_s = r_seq.to_csv_row(dataset_name=dataset_name, k=args.k, run_id=rep)
            row_s["speedup"] = 1.0
            rows.append(row_s)
            row_p = r_par.to_csv_row(dataset_name=dataset_name, k=args.k, run_id=rep)
            row_p["speedup"] = r_seq.time_per_iter_s / r_par.time_per_iter_s
            rows.append(row_p)

        report = evaluate_non_inferiority(seq_inertias, par_inertias, delta=args.delta)
        csv_path = export_csv(rows, out_dir / "verify_results.csv")
        print(
            f"[verify] Decision={report.verdict} | Median Seq={report.median_sequential:.6f} | "
            f"Median Par={report.median_parallel:.6f} | HL={report.hodges_lehmann_diff:.6f} | "
            f"upper_95_CI={report.upper_ci_95:.6f} < delta={report.delta_margin:.6f} "
            f"(p={report.p_value_one_sided:.4g}) | CSV={csv_path}"
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
