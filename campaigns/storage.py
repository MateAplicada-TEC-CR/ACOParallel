"""File integrity, durable reports and a single writer per output directory."""

import csv
import json
import hashlib
import os
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


COMMIT = "cd13ddc3ed3bccad21b05f38aab75912d4379f93"
ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@contextmanager
def atomic(path):
    path = Path(path)
    pending = path.with_name("." + uuid4().hex + ".tmp")
    try:
        with pending.open("x", encoding="utf-8", newline="") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        for retry in range(10):
            try:
                os.replace(pending, path)
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or retry == 9:
                    raise
                time.sleep(min(1.5, 0.05 * 2**retry))
    finally:
        try:
            pending.unlink(missing_ok=True)
        except PermissionError:
            pass


def write_csv(path, fields, rows):
    with atomic(path) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, obj):
    with atomic(path) as stream:
        json.dump(obj, stream, indent=2, allow_nan=False, ensure_ascii=False)
        stream.write("\n")


@contextmanager
def exclusive(folder):
    import msvcrt
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("Another session is using this output folder.") from error
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
