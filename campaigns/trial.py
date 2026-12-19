"Run a single isolated trial using the pinned public API."

from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import sys
from time import perf_counter_ns

import psutil

from .storage import COMMIT, write_csv, write_json, digest, read_json
from .phases import read_events, observe, select_affinity, topology
from .resources import WindowsJob


CONFIG = {
    "n_ants": 48, "alpha": 0.25, "beta": 2.5, "q": 250,
    "rho": 0.5, "max_no_improve": 10, "kmeans_active": False, "kmeans_every": 2,
    "kmeans_tol": 0.001, "min_fero": 1e-6, "min_base": 1e-6,
}


def load_matrix(data):
    from acoparallel.io.loader import load_dataset, validate_k

    path = Path(data["path"])
    if digest(path) != data["sha256"]:
        raise ValueError(f"Input checksum mismatch: {path}")
    matrix = load_dataset(path)
    if len(matrix) != data["n"] or any(len(row) != data["d"] for row in matrix):
        raise ValueError(f"Unexpected matrix dimensions: {path}")
    validate_k(data["k"], len(matrix))
    return matrix


def independent_inertia(matrix, labels, k):
    if len(labels) != len(matrix) or any(not isinstance(x, int) or not 1 <= x <= k for x in labels):
        return None, len(set(labels))
    groups = [[] for _ in range(k)]
    for label, row in zip(labels, matrix):
        groups[label - 1].append(row)
    distances = []
    for group in groups:
        if group:
            center = [math.fsum(column) / len(group) for column in zip(*group)]
            distances.extend(math.fsum((x - c) ** 2 for x, c in zip(row, center)) for row in group)
    return math.fsum(distances) / len(matrix), sum(bool(group) for group in groups)


def write_phases(folder, raw, trace):
    events = read_events(raw)
    with (folder / "phases.jsonl").open("x", encoding="utf-8") as stream:
        for event in events:
            stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
    if trace:
        start = {m["iteration"]: m["t_ns"] for m in events if m["event_type"] == "iteration_start"}
        rows = []
        for event in events:
            if event["event_type"] == "iteration_end":
                number = event["iteration"]
                rows.append({
                    "iteration": number,
                    "construction_ns": event["t_ns"] - start[number],
                    "best_inertia_so_far": event["detail"]["best_inertia_so_far"],
                })
        write_csv(folder / "iterations.csv",
                    ["iteration", "construction_ns", "best_inertia_so_far"], rows)
    return events


def open_job():
    job = None
    job_error = None
    try:
        job = WindowsJob()
    except OSError as error:
        job_error = str(error)
    return job, job_error


def measure(algorithm, parameters, job):
    accounting = {"start": None, "end": None, "error": None}
    if job:
        try:
            accounting["start"] = job.read()
        except OSError as error:
            accounting["error"] = str(error)
    start_time = perf_counter_ns()
    result = algorithm.run(**parameters)
    end_time = perf_counter_ns()
    if job and accounting["start"] is not None:
        try:
            accounting["end"] = job.read()
        except OSError as error:
            accounting["error"] = str(error)
    return result, start_time, end_time, accounting


def run_attempt(path):
    request = read_json(path)
    row = request["row"]
    data = request["data"]
    folder = Path(path).parent
    source = Path(request["source"]).resolve()
    sys.path.insert(0, str(source / "src"))
    import acoparallel
    from acoparallel import AcoConfig, ParallelCoordinator, SequentialACO

    if acoparallel.__version__ != "0.1.0" or not Path(acoparallel.__file__).resolve().is_relative_to(source / "src"):
        raise RuntimeError("Unexpected package path or AcoParallel version.")
    matrix = load_matrix(data)
    warmup_start = perf_counter_ns() if row.get("adaptive_warmup") else None
    configuration = AcoConfig(**CONFIG)
    arguments = {"dataset": matrix, "k": row["k"], "seed": row["seed"]}
    if row["mode"] == "sequential":
        algorithm = SequentialACO(configuration)
    else:
        algorithm = ParallelCoordinator(configuration, mp_context="spawn")
        arguments["n_cores"] = row["p"]
    affinity, workers = select_affinity(row["affinity"], request["topology"], row["seed"])
    process = psutil.Process()
    if sorted(process.cpu_affinity()) != affinity:
        process.cpu_affinity(affinity)
    if sorted(process.cpu_affinity()) != affinity:
        raise RuntimeError(f"Could not set coordinator affinity: {affinity}")

    profile = row["profile"]
    trace = profile == "phases"
    watch_pool = trace or bool(workers)
    raw = folder / "events"
    if watch_pool:
        raw.mkdir()
    job, job_error = open_job() if profile == "resources" else (None, None)
    context = observe(str(raw), workers, trace) if watch_pool else nullcontext()
    try:
        with context:
            result, start_time, end_time, accounting = measure(algorithm, arguments, job)
    finally:
        if job:
            job.close()

    events = write_phases(folder, raw, trace) if watch_pool else []
    if workers and (
        any(event["event_type"] == "worker_error" for event in events)
        or sum(event["event_type"] == "worker_ready" for event in events) != len(workers)
    ):
        raise RuntimeError("The H1 worker check failed.")
    labels = result.partition.labels
    w, groups_used = independent_inertia(matrix, labels, row["k"])
    inertia = float(result.inertia)
    consistent = w is not None and abs(inertia - w) <= 1e-12 * max(1, abs(w))
    warmup_time = {}
    if warmup_start is not None:
        warmup_time["warmup_ns"] = perf_counter_ns() - warmup_start
    if trace and sum(event["event_type"] == "iteration_end" for event in events) != result.iterations:
        raise RuntimeError("Traced iterations differ from the returned count.")
    if not consistent or groups_used != row["k"] or result.n_cores != max(1, row["p"]):
        raise RuntimeError("Invalid partition, inconsistent inertia or incorrect process count.")
    write_csv(folder / "labels.csv", ["observation", "label"], (
        {"observation": i, "label": label} for i, label in enumerate(labels, 1)
    ))
    write_json(folder / "partition.json", {
        "centroids": result.partition.centroids, "w_p": float(result.partition.w_p),
        "labels_sha256": digest(folder / "labels.csv"),
    })
    wall = end_time - start_time
    write_json(folder / "measurement.json", {
        **warmup_time,
        "wall_ns": wall, "wall_s": wall / 1e9, "start_ns": start_time, "end_ns": end_time,
        "iterations": result.iterations,
        "wall_per_iteration_s": wall / 1e9 / result.iterations,
        "native_s": result.wall_time_s,
        "native_per_iteration_s": result.time_per_iter_s,
        "native_cpu_pct": result.cpu_percent, "native_rss_mib": result.peak_rss_mb,
        "inertia": inertia, "recomputed_inertia": w, "groups_used": groups_used,
        "consistent_inertia": consistent, "valid_partition": consistent and groups_used == row["k"],
        "requested_workers": row["p"], "effective_workers": result.n_cores,
        "public_mode": result.mode, "commit": COMMIT, "native_commit": result.commit_hash,
        "version": acoparallel.__version__, "data_sha256": data["sha256"],
        "coordinator_affinity": affinity, "requested_worker_affinity": workers,
        "coordinator_pid": process.pid, "coordinator_created": process.create_time(),
        "start_method": "spawn", "configuration": CONFIG,
        "shm_nominal_bytes": (1 + result.n_cores) * len(matrix) * row["k"] * 8
        if row["mode"] == "parallel" else 0,
        "job_measurement": dict(accounting, error=job_error or accounting["error"]),
    })


def check_matrices(source, inventory):
    from openpyxl import load_workbook

    sys.path.insert(0, str(Path(source) / "src"))
    comparisons = []
    for dataset, data in inventory.items():
        matrix = load_matrix(data)
        workbook = load_workbook(data["path"], data_only=True, read_only=True)
        try:
            rows = [row for row in workbook.active.values if any(value is not None for value in row)]
        finally:
            workbook.close()
        rows = [row[:data["d"]] for row in rows]
        if rows and any(isinstance(value, str) for value in rows[0]):
            try:
                [float(value) for value in rows[0]]
            except (TypeError, ValueError):
                rows = rows[1:]
        independent = [[float(v) for v in row] for row in rows]
        if matrix != independent:
            raise ValueError(f"Loaders disagree on input: {dataset}")
        comparisons.append({"dataset": dataset, "n": data["n"], "d": data["d"],
                              "k": data["k"], "sha256": data["sha256"], "equal": True})
    return comparisons

