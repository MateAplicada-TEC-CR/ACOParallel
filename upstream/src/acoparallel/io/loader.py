"""Validate quantitative CSV and XLSX data (RF-006, RC-002)."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd


def load_dataset(path: str | Path) -> list[list[float]]:
    """Read an M by N numeric matrix. Reject missing files, unsupported formats, missing cells, nonnumeric or nonfinite values and invalid dimensions."""
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        raise FileNotFoundError(f"Data file not found: '{file_path}'.")

    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(file_path, header=None)
        # Retry with header=0 when the first row contains text headers.
        if not df.empty and any(isinstance(val, str) for val in df.iloc[0]):
            try:
                df.iloc[0].astype(float)
            except (ValueError, TypeError):
                df = pd.read_csv(file_path, header=0)
    elif suffix == ".xlsx":
        df = pd.read_excel(file_path, header=None, engine="openpyxl")
        if not df.empty and any(isinstance(val, str) for val in df.iloc[0]):
            try:
                df.iloc[0].astype(float)
            except (ValueError, TypeError):
                df = pd.read_excel(file_path, header=0, engine="openpyxl")
    else:
        raise ValueError(
            f"Unsupported file type '{suffix}'. Use CSV or XLSX."
        )

    if df.empty or df.shape[0] < 2 or df.shape[1] < 1:
        raise ValueError(f"'{file_path}' is empty or too small.")

    if df.isna().any().any():
        raise ValueError(f"'{file_path}' contains empty cells or NaN values.")

    try:
        numeric_df = df.astype(np.float64)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            f"'{file_path}' contains nonnumeric values."
        ) from exc

    arr = numeric_df.to_numpy(dtype=np.float64)
    if not np.isfinite(arr).all():
        raise ValueError(f"'{file_path}' contains nonfinite values.")

    return arr.tolist()


def validate_k(k: int, n_samples: int) -> None:
    """Check the cluster count relative to the sample size."""
    if k < 2 or k >= n_samples:
        raise ValueError(
            f"Invalid K={k} for M={n_samples} observations "
            f"(expected 2 <= K < M)."
        )
