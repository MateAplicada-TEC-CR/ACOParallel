"""Run one of the two frozen schedules. Each measurement uses a fresh interpreter."""

import argparse
import ctypes
import json
import os
import platform
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psutil

from campaigns.design import (choose, inventory, schedule, verify_inputs,
                              verify_release, verify_sources, warmup_count, warmups)
from campaigns.phases import machine, topology
from campaigns.resources import monitor, summarize
from campaigns.storage import (ROOT, COMMIT, digest, exclusive, read_json,
                               write_csv, write_json)
from campaigns.trial import CONFIG, run_attempt


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def stay_awake():
    request = ctypes.windll.kernel32.SetThreadExecutionState
    request.argtypes = [ctypes.c_uint]
    request.restype = ctypes.c_uint
    continuous, system_required = 0x80000000, 1
    accepted = bool(request(continuous | system_required))
    if not accepted:
        print("Warning: Windows declined the request to prevent idle sleep.")
    try:
        yield accepted
    finally:
        if accepted:
            request(continuous)


def power_state():
    battery = psutil.sensors_battery()
    try:
        result = subprocess.run(["powercfg", "/getactivescheme"], check=True, capture_output=True,
                                timeout=10, text=True, encoding="oem", errors="replace")
        scheme = result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        scheme = None
    return {"power_scheme": scheme, "battery": battery._asdict() if battery else None}


def stop_child(process):
    try:
        children = psutil.Process(process.pid).children(recursive=True)
    except psutil.Error:
        children = []
    process.kill()
    for child in children:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    process.wait()


def launch(folder, source, resources):
    env = os.environ.copy()
    env.update({name: "1" for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                       "NUMEXPR_NUM_THREADS", "OMP_NUM_THREADS")})
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    stop = threading.Event()
    sampler = None
    cmd = [sys.executable, "-B", str(ROOT / "run.py"), "--trial", str(folder / "request.json")]
    with (folder / "stdout.log").open("xb") as stdout, (folder / "stderr.log").open("xb") as stderr:
        with subprocess.Popen(cmd, env=env, cwd=source, stdout=stdout, stderr=stderr) as child:
            if resources:
                sampler = threading.Thread(target=monitor,
                    args=(child.pid, folder / "resources.jsonl", stop, 0.05), daemon=True)
                sampler.start()
            try:
                code = child.wait(timeout=1800)
            except (KeyboardInterrupt, subprocess.TimeoutExpired):
                stop_child(child)
                raise
            finally:
                stop.set()
                if sampler:
                    sampler.join()
    if code:
        print((folder / "stderr.log").read_text(encoding="utf-8", errors="replace")[-2500:])
        raise RuntimeError(f"Trial exited with status {code}. See {folder}")


def measure(row, root, source, data, records, session):
    folder = root / row["run_id"] / uuid4().hex[:10]
    folder.mkdir(parents=True)
    write_json(folder / "request.json", {"row": row, "data": data, "source": str(source),
                                        "topology": records, "session": session})
    resources = row["profile"] == "resources"
    launch(folder, source, resources)
    m = read_json(folder / "measurement.json")
    if resources:
        usage = summarize(folder / "resources.jsonl", m["start_ns"], m["end_ns"],
                          0.05, m["job_measurement"], m["coordinator_pid"], m["coordinator_created"])
        write_json(folder / "usage.json", usage)
        m.update(usage)
    if not m["valid_partition"] or m["data_sha256"] != data["sha256"]:
        raise ValueError(f"Invalid run in {folder}")
    record = dict(**row, **m, session=session, attempt=folder.name,
                  labels_sha256=digest(folder / "labels.csv"))
    write_json(folder / "result.json", record)
    write_json(folder.parent / "complete.json",
               {"attempt": folder.name, "sha256": digest(folder / "result.json")})
    return record


def completed(root, plan):
    results = {}
    for row in plan:
        key = row["run_id"]
        path = root / key / "complete.json"
        if not path.exists():
            continue
        entry = read_json(path)
        file = path.parent / entry["attempt"] / "result.json"
        if not file.is_relative_to(root) or digest(file) != entry["sha256"]:
            raise ValueError(f"Damaged result for {key}. Use another output folder.")
        result = read_json(file)
        if (any(result.get(field) != value for field, value in row.items())
                or not result.get("valid_partition")
                or digest(file.parent / "labels.csv") != result["labels_sha256"]):
            raise ValueError(f"Invalid checkpoint for {key}.")
        results[key] = result
    return results


def export(folder, results):
    if not results:
        return
    fields = [*next(iter(results.values())).keys()]
    fields = list(dict.fromkeys(fields + [k for row in results.values() for k in row]))
    def clean(row):
        return {k: json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else v
                for k, v in row.items()}
    write_csv(folder / "runs.csv", fields, (clean(r) for r in results.values()))


def report(count, total):
    print(f"{count / total:6.1%}  {count}/{total} complete", flush=True)


def execute(args, folder, profile, source, items, plan, records, hardware):
    seal = dict(campaign=args.campaign, profile=profile, commit=COMMIT,
                release=digest(ROOT / "SHA256SUMS"), configuration=CONFIG,
                python=platform.python_version(), platform=platform.platform(),
                hardware=hardware, total=len(plan), original=bool(args.original))
    checkpoint = folder / "protocol.json"
    if checkpoint.exists():
        if read_json(checkpoint) != seal:
            raise ValueError("Protocol, computer or environment changed. Select a fresh output directory.")
    else:
        if any(p.name != ".lock" for p in folder.iterdir()):
            raise ValueError("Nonempty destination without a matching protocol.")
        write_json(checkpoint, seal)
    trials = folder / "runs"
    done = completed(trials, plan)
    previous = len(done)
    report(len(done), len(plan))
    pause = folder / "PAUSE"
    pause.unlink(missing_ok=True)
    if len(done) == len(plan):
        export(folder, done)
        return
    session = uuid4().hex[:10]
    (folder / "sessions").mkdir(exist_ok=True)
    heated = set()
    with stay_awake() as awake:
        write_json(folder / "sessions" / (session + ".json"),
                   dict(started_utc=now(), topology=records, idle_sleep_request=awake,
                        ram_bytes=psutil.virtual_memory().total, **power_state()))
        try:
            for row in plan:
                key = row["run_id"]
                if key in done:
                    continue
                data = items[row["dataset"]]
                group = (row["block"], "resources" if row["block"] == "R1" else row["stage"],
                         row["dataset"])
                if group not in heated:
                    count = 1
                    for i, warm in enumerate(warmups(row)):
                        if i >= count or pause.exists():
                            break
                        print(f"Warm-up {i+1}  {group[0]} {group[2]}  p={warm['p']}", flush=True)
                        record = measure(warm, folder / "warmups" / session,
                                         source, data, records, session)
                        if i == 0:
                            count = warmup_count(record["warmup_ns"])
                    heated.add(group)
                if pause.exists():
                    print("Paused. Repeat the same command to resume.")
                    break
                print(f"{key}  {row['dataset']}  p={row['p']}  seed={row['seed']}", flush=True)
                done[key] = measure(row, trials, source, data, records, session)
                report(len(done), len(plan))
                if args.limit and len(done) - previous >= args.limit:
                    break
        finally:
            export(folder, done)
            print(f"Output: {folder}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", choices=("primary", "replica"))
    parser.add_argument("action", choices=("check", "smoke", "run", "pause", "pause-smoke"))
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    parser.add_argument("--original", type=Path, help="Root of the pinned upstream checkout")
    parser.add_argument("--limit", type=int, help="Stop after this many new scheduled records")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    profile = "smoke" if args.action in ("smoke", "pause-smoke") else "formal"
    folder = args.output.resolve() / args.campaign / profile
    if args.action.startswith("pause"):
        if not folder.is_dir():
            parser.error("No output folder to pause")
        (folder / "PAUSE").touch()
        print("Pause requested. The running trial will finish.")
        return
    verify_release()
    source = verify_sources(args.original)
    items = inventory()
    full = schedule(args.campaign, items)
    if args.action == "check":
        verify_inputs(source, items)
        print(f"Verified 18 shared matrices and {len(full)} scheduled runs.")
    records = topology()
    hardware = machine(records)
    print(f"{hardware['model']} / {len(hardware['P'])} P, {len(hardware['E'])} E")
    if args.campaign == "replica" and not hardware["ht"]:
        print("HT unavailable: the 80 sibling-thread runs will be skipped.")
    plan = choose(full, profile == "smoke", hardware["ht"])
    if args.action == "check":
        print(f"Eligible formal runs on this computer: {len(plan)}")
        return
    with exclusive(folder):
        execute(args, folder, profile, source, items, plan, records, hardware)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--trial":
        run_attempt(Path(sys.argv[2]))
    else:
        main()
