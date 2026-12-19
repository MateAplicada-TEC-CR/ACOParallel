"""Export performance measures as CSV (RQ-002)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Sequence


def export_csv(rows: Sequence[dict[str, Any]], output_path: str | Path) -> Path:
    """Write records with a common schema to a CSV file."""
    if not rows:
        raise ValueError("There are no CSV records to export.")
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with out_file.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return out_file
