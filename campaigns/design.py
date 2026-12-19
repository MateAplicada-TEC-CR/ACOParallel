"""Shared, ordered schedules and verification of the frozen research inputs."""

import csv
import hashlib
import struct
from pathlib import Path

from .storage import ROOT, COMMIT, digest, read_json
from .trial import check_matrices, load_matrix


def verify_sources(original=None):
    source = Path(original).resolve() if original else ROOT / "upstream"
    variant = "upstream" if original else "english"
    spec = read_json(ROOT / "upstream/source.json")
    if spec["commit"] != COMMIT or len(spec["files"]) != 18:
        raise ValueError("Unexpected upstream revision or file count.")
    for entry in spec["files"]:
        file = source / entry["path"]
        if not file.is_file() or digest(file) != entry[variant]:
            raise ValueError(f"Missing or different source module: {file}")
    return source


def table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def inventory():
    result = {}
    for entry in table(ROOT / "data/inventory.csv"):
        name = entry["dataset"]
        item = dict(entry, path=str(ROOT / "data" / (name + ".xlsx")))
        for key in ("n", "d", "k"):
            item[key] = int(item[key])
        if digest(item["path"]) != item["sha256"]:
            raise ValueError(f"Wrong workbook: {name}")
        result[name] = item
    if len(result) != 18:
        raise ValueError("Expected 18 shared datasets.")
    return result


def verify_inputs(source, items):
    check_matrices(source, items)
    for name, item in items.items():
        values = load_matrix(item)
        value_hash = hashlib.sha256()
        for row in values:
            value_hash.update(struct.pack("<" + "d" * len(row), *row))
        if value_hash.hexdigest() != item["values_sha256"]:
            raise ValueError(f"Numeric data mismatch: {name}")


def schedule(campaign, items):
    plan = []
    for line, row in enumerate(table(ROOT / "plans/schedule.csv"), 1):
        if row.pop("campaign") not in (campaign, "both"):
            continue
        for field in ("k", "seed", "p", "order", "repeat"):
            row[field] = int(row[field])
        if items[row["dataset"]]["k"] != row["k"] or row["p"] not in (0, 1, 3, 6, 8, 12, 24):
            raise ValueError(f"Invalid scheduled configuration at row {line}")
        row["mode"] = "parallel" if row["p"] else "sequential"
        row["run_id"] = f"{row['block']}-{line:04d}"
        plan.append(row)
    expected = {"primary": (7368, 18), "replica": (2324, 7)}[campaign]
    if (len(plan), len({r["dataset"] for r in plan})) != expected:
        raise ValueError("Incomplete schedule.")
    return plan


def choose(plan, smoke=False, ht=True):
    chosen = []
    for row in plan:
        block, name, seed, p = (row[f] for f in ("block", "dataset", "seed", "p"))
        if block == "HT" and not ht:
            continue
        if smoke:
            small = name == "A105_K3_cI_dI"
            if not ((block == "V2" and small and ((p == 0 and seed == 5001)
                        or (seed == 1001 and p in (0, 1, 3))))
                    or (block == "R1" and name == "Iris" and seed == 1001 and p == 1)
                    or (block == "H1" and name == "Iris" and seed == 1001)
                    or (block == "HT" and name == "Iris" and seed == 1001)
                    or (block == "Q1" and name == "Glass" and seed == 1001)):
                continue
        chosen.append(row)
    return chosen


def warmups(row):
    if row["block"] not in ("V2", "R1"):
        return
    calibration = row["stage"] == "calibration"
    for slot, p in enumerate((0, 0, 0, 0, 0) if calibration else (0, 1, 3, 6, 8)):
        yield dict(row, run_id=f"warm-{row['run_id']}-{slot+1}", order=0, repeat=0,
                   stage="warmup", mode="parallel" if p else "sequential",
                   p=p, seed=(4999 if calibration else 999)-slot,
                   affinity="free" if p else "p0", profile="base", adaptive_warmup=True)


def warmup_count(ns):
    return 5 if ns < 10_000_000_000 else (2 if ns < 120_000_000_000 else 1)


def verify_release():
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, file = line.split("  ", 1)
        if digest(ROOT / file) != expected:
            raise ValueError(f"Checksum failed: {file}. Use a clean copy.")
