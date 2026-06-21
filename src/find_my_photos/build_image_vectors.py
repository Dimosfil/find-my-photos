#!/usr/bin/env python3
"""Build local visual vectors for images recorded in the photo metadata DB."""

from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
import time
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageOps

try:
    from .paths import DEFAULT_METADATA_DB, image_vector_db_path
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_METADATA_DB = DATA_DIR / "photo_metadata.sqlite"

    def image_vector_db_path(year: int) -> Path:
        return DATA_DIR / f"photo_vectors_{year}.sqlite"


VECTOR_MODEL = "local-thumbhist-v1"
THUMB_SIZE = 32
HIST_BINS = 8
VECTOR_DIMS = THUMB_SIZE * THUMB_SIZE + HIST_BINS**3


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a read-only local SQLite vector DB for indexed photos."
    )
    parser.add_argument(
        "--metadata-db",
        default=str(DEFAULT_METADATA_DB),
        help="Existing photo metadata SQLite database.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output vector SQLite database. Defaults to photo_vectors_YEAR.sqlite.",
    )
    parser.add_argument("--year", type=int, required=True, help="Indexed year to vectorize.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit for smoke tests.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=200,
        help="Print progress every N attempted images.",
    )
    return parser.parse_args()


def connect_output(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.executescript(
        """
        CREATE TABLE vector_runs (
          id INTEGER PRIMARY KEY,
          metadata_db TEXT NOT NULL,
          year INTEGER NOT NULL,
          vector_model TEXT NOT NULL,
          dims INTEGER NOT NULL,
          started_at TEXT NOT NULL,
          finished_at TEXT,
          status TEXT NOT NULL,
          total_candidates INTEGER DEFAULT 0,
          vector_count INTEGER DEFAULT 0,
          error_count INTEGER DEFAULT 0,
          elapsed_seconds REAL
        );

        CREATE TABLE image_vectors (
          entry_id INTEGER PRIMARY KEY,
          relative_path TEXT NOT NULL UNIQUE,
          absolute_path TEXT NOT NULL,
          name TEXT NOT NULL,
          extension TEXT NOT NULL,
          size_bytes INTEGER,
          best_date TEXT,
          year INTEGER NOT NULL,
          vector_model TEXT NOT NULL,
          dims INTEGER NOT NULL,
          dhash64 TEXT NOT NULL,
          vector BLOB NOT NULL,
          indexed_at TEXT NOT NULL
        );

        CREATE TABLE vector_errors (
          id INTEGER PRIMARY KEY,
          entry_id INTEGER,
          relative_path TEXT,
          phase TEXT NOT NULL,
          message TEXT NOT NULL
        );

        CREATE INDEX idx_image_vectors_year ON image_vectors(year);
        CREATE INDEX idx_image_vectors_name_size ON image_vectors(name, size_bytes);
        CREATE INDEX idx_image_vectors_dhash ON image_vectors(dhash64);
        """
    )
    return conn


def iter_metadata_rows(
    metadata_db: Path, year: int, limit: int | None
) -> tuple[int, Iterable[sqlite3.Row]]:
    conn = sqlite3.connect(metadata_db)
    conn.row_factory = sqlite3.Row
    total = conn.execute(
        """
        SELECT COUNT(*)
        FROM entries
        WHERE kind = 'file'
          AND year = ?
          AND media_type = 'image'
        """,
        (year,),
    ).fetchone()[0]
    query = """
        SELECT id, relative_path, absolute_path, name, extension, size_bytes, best_date, year
        FROM entries
        WHERE kind = 'file'
          AND year = ?
          AND media_type = 'image'
        ORDER BY id
    """
    if limit is not None:
        query += " LIMIT ?"
        rows = conn.execute(query, (year, limit)).fetchall()
    else:
        rows = conn.execute(query, (year,)).fetchall()
    conn.close()
    return total if limit is None else min(total, limit), rows


def dhash64(image: Image.Image) -> str:
    gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = np.asarray(gray, dtype=np.uint8)
    bits = pixels[:, 1:] > pixels[:, :-1]
    value = 0
    for bit in bits.reshape(-1):
        value = (value << 1) | int(bit)
    return f"{value:016x}"


def image_vector(image: Image.Image) -> np.ndarray:
    rgb = image.convert("RGB").resize(
        (THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS
    )
    arr = np.asarray(rgb, dtype=np.float32) / 255.0

    gray = (
        0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    ).reshape(-1)
    gray_norm = float(np.linalg.norm(gray))
    if gray_norm:
        gray = gray / gray_norm

    quantized = np.minimum((arr * HIST_BINS).astype(np.int16), HIST_BINS - 1)
    hist_index = (
        quantized[:, :, 0] * HIST_BINS * HIST_BINS
        + quantized[:, :, 1] * HIST_BINS
        + quantized[:, :, 2]
    )
    hist = np.bincount(hist_index.reshape(-1), minlength=HIST_BINS**3).astype(
        np.float32
    )
    hist_sum = float(hist.sum())
    if hist_sum:
        hist = hist / hist_sum

    vector = np.concatenate([gray.astype(np.float32), hist.astype(np.float32)])
    return np.ascontiguousarray(vector, dtype=np.float32)


def build_vectors(args: argparse.Namespace) -> int:
    metadata_db = Path(args.metadata_db)
    if not metadata_db.exists():
        print(f"metadata DB not found: {metadata_db}", file=sys.stderr)
        return 2

    output = (
        Path(args.output)
        if args.output
        else image_vector_db_path(args.year)
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_suffix(output.suffix + ".tmp")
    if temp_output.exists():
        temp_output.unlink()

    total_candidates, rows = iter_metadata_rows(metadata_db, args.year, args.limit)
    conn = connect_output(temp_output)
    started_at = utc_now()
    run_id = conn.execute(
        """
        INSERT INTO vector_runs (
          metadata_db, year, vector_model, dims, started_at, status, total_candidates
        )
        VALUES (?, ?, ?, ?, ?, 'running', ?)
        """,
        (str(metadata_db), args.year, VECTOR_MODEL, VECTOR_DIMS, started_at, total_candidates),
    ).lastrowid
    conn.commit()

    print(
        f"Building {VECTOR_MODEL} vectors for year {args.year}: "
        f"{len(rows)} image files"
    )
    start = time.perf_counter()
    ok = 0
    errors = 0

    for index, row in enumerate(rows, start=1):
        try:
            with Image.open(row["absolute_path"]) as raw_image:
                image = ImageOps.exif_transpose(raw_image)
                hash_value = dhash64(image)
                vector = image_vector(image)
            conn.execute(
                """
                INSERT INTO image_vectors (
                  entry_id, relative_path, absolute_path, name, extension,
                  size_bytes, best_date, year, vector_model, dims, dhash64,
                  vector, indexed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["relative_path"],
                    row["absolute_path"],
                    row["name"],
                    row["extension"],
                    row["size_bytes"],
                    row["best_date"],
                    row["year"],
                    VECTOR_MODEL,
                    VECTOR_DIMS,
                    hash_value,
                    vector.tobytes(),
                    utc_now(),
                ),
            )
            ok += 1
        except Exception as exc:  # Keep going; unreadable files are expected.
            conn.execute(
                """
                INSERT INTO vector_errors (entry_id, relative_path, phase, message)
                VALUES (?, ?, 'vectorize', ?)
                """,
                (row["id"], row["relative_path"], f"{type(exc).__name__}: {exc}"),
            )
            errors += 1

        if index % args.progress_every == 0:
            elapsed = time.perf_counter() - start
            rate = index / elapsed if elapsed else 0.0
            remaining = (len(rows) - index) / rate if rate else 0.0
            print(
                f"{index}/{len(rows)} attempted, {ok} vectors, {errors} errors, "
                f"~{remaining / 60:.1f} min remaining"
            )
            conn.commit()

    elapsed = time.perf_counter() - start
    conn.execute(
        """
        UPDATE vector_runs
        SET finished_at = ?,
            status = 'complete',
            vector_count = ?,
            error_count = ?,
            elapsed_seconds = ?
        WHERE id = ?
        """,
        (utc_now(), ok, errors, elapsed, run_id),
    )
    conn.commit()
    conn.close()

    if output.exists():
        output.unlink()
    temp_output.replace(output)
    print(
        f"Complete: {ok} vectors, {errors} errors, "
        f"{elapsed / 60:.1f} min, output={output}"
    )
    return 0 if ok else 1


def main() -> int:
    return build_vectors(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
