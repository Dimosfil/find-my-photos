#!/usr/bin/env python3
"""Build a local CLIP image-vector database for indexed photos."""

from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from transformers import CLIPModel, CLIPProcessor

try:
    from .paths import DEFAULT_METADATA_DB, DEFAULT_MODEL_PATH, clip_db_path
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_METADATA_DB = DATA_DIR / "photo_metadata.sqlite"
    DEFAULT_MODEL_PATH = DATA_DIR / "models" / "clip-vit-base-patch32"

    def clip_db_path(year: int) -> Path:
        return DATA_DIR / f"photo_clip_{year}.sqlite"

CLIP_MODEL_NAME = "openai/clip-vit-base-patch32"
CLIP_DIMS = 512


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a local CLIP SQLite image-vector DB for one indexed year."
    )
    parser.add_argument(
        "--metadata-db",
        default=str(DEFAULT_METADATA_DB),
        help="Existing photo metadata SQLite database.",
    )
    parser.add_argument(
        "--model-path",
        default=str(DEFAULT_MODEL_PATH),
        help="Local CLIP model directory.",
    )
    parser.add_argument("--year", type=int, required=True, help="Indexed year to vectorize.")
    parser.add_argument(
        "--output",
        default=None,
        help="Output SQLite database. Defaults to photo_clip_YEAR.sqlite.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Optional smoke-test limit.")
    parser.add_argument("--batch-size", type=int, default=16, help="Image batch size.")
    parser.add_argument(
        "--device",
        default="auto",
        choices=("auto", "cpu", "cuda"),
        help="Torch device. auto uses CUDA when available.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=200,
        help="Print progress every N attempted images.",
    )
    return parser.parse_args()


def tensor_from_features(value: object) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        return value
    pooler_output = getattr(value, "pooler_output", None)
    if isinstance(pooler_output, torch.Tensor):
        return pooler_output
    image_embeds = getattr(value, "image_embeds", None)
    if isinstance(image_embeds, torch.Tensor):
        return image_embeds
    raise TypeError(f"Unsupported CLIP feature output: {type(value)!r}")


def resolve_device(value: str) -> torch.device:
    if value == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if value == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but torch.cuda.is_available() is false")
    return torch.device(value)


def move_inputs_to_device(inputs: dict[str, object], device: torch.device) -> dict[str, object]:
    moved: dict[str, object] = {}
    for key, value in inputs.items():
        moved[key] = value.to(device) if isinstance(value, torch.Tensor) else value
    return moved


def connect_output(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.executescript(
        """
        CREATE TABLE clip_runs (
          id INTEGER PRIMARY KEY,
          metadata_db TEXT NOT NULL,
          model_name TEXT NOT NULL,
          model_path TEXT NOT NULL,
          year INTEGER NOT NULL,
          dims INTEGER NOT NULL,
          started_at TEXT NOT NULL,
          finished_at TEXT,
          status TEXT NOT NULL,
          total_candidates INTEGER DEFAULT 0,
          vector_count INTEGER DEFAULT 0,
          error_count INTEGER DEFAULT 0,
          elapsed_seconds REAL
        );

        CREATE TABLE clip_image_vectors (
          entry_id INTEGER PRIMARY KEY,
          relative_path TEXT NOT NULL UNIQUE,
          absolute_path TEXT NOT NULL,
          name TEXT NOT NULL,
          extension TEXT NOT NULL,
          size_bytes INTEGER,
          best_date TEXT,
          year INTEGER NOT NULL,
          model_name TEXT NOT NULL,
          dims INTEGER NOT NULL,
          vector BLOB NOT NULL,
          indexed_at TEXT NOT NULL
        );

        CREATE TABLE clip_errors (
          id INTEGER PRIMARY KEY,
          entry_id INTEGER,
          relative_path TEXT,
          phase TEXT NOT NULL,
          message TEXT NOT NULL
        );

        CREATE INDEX idx_clip_image_vectors_year ON clip_image_vectors(year);
        CREATE INDEX idx_clip_image_vectors_name_size ON clip_image_vectors(name, size_bytes);
        """
    )
    return conn


def metadata_rows(
    metadata_db: Path, year: int, limit: int | None
) -> tuple[int, list[sqlite3.Row]]:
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
    if limit is None:
        rows = conn.execute(query, (year,)).fetchall()
    else:
        query += " LIMIT ?"
        rows = conn.execute(query, (year, limit)).fetchall()
    conn.close()
    return (total if limit is None else min(total, limit)), rows


def load_rgb_image(path: str) -> Image.Image:
    with Image.open(path) as image:
        fixed = ImageOps.exif_transpose(image)
        return fixed.convert("RGB").copy()


def iter_batches(rows: list[sqlite3.Row], batch_size: int):
    for start in range(0, len(rows), batch_size):
        yield rows[start : start + batch_size]


def main() -> int:
    args = parse_args()
    metadata_db = Path(args.metadata_db)
    model_path = Path(args.model_path)
    if not metadata_db.exists():
        print(f"metadata DB not found: {metadata_db}", file=sys.stderr)
        return 2
    if not model_path.exists():
        print(f"model path not found: {model_path}", file=sys.stderr)
        return 2

    output = (
        Path(args.output)
        if args.output
        else clip_db_path(args.year)
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_suffix(output.suffix + ".tmp")
    if temp_output.exists():
        temp_output.unlink()

    total_candidates, rows = metadata_rows(metadata_db, args.year, args.limit)
    conn = connect_output(temp_output)
    run_id = conn.execute(
        """
        INSERT INTO clip_runs (
          metadata_db, model_name, model_path, year, dims, started_at, status,
          total_candidates
        )
        VALUES (?, ?, ?, ?, ?, ?, 'running', ?)
        """,
        (
            str(metadata_db),
            CLIP_MODEL_NAME,
            str(model_path),
            args.year,
            CLIP_DIMS,
            utc_now(),
            total_candidates,
        ),
    ).lastrowid
    conn.commit()

    device = resolve_device(args.device)
    device_label = torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu"
    print(
        f"Loading CLIP model from {model_path} and building {len(rows)} vectors "
        f"for year {args.year} on {device_label}"
    )
    torch.set_grad_enabled(False)
    model = CLIPModel.from_pretrained(model_path, local_files_only=True)
    processor = CLIPProcessor.from_pretrained(model_path, local_files_only=True)
    model.to(device)
    model.eval()

    start_time = time.perf_counter()
    attempted = 0
    ok = 0
    errors = 0

    for batch_rows in iter_batches(rows, args.batch_size):
        images: list[Image.Image] = []
        loaded_rows: list[sqlite3.Row] = []
        for row in batch_rows:
            attempted += 1
            try:
                images.append(load_rgb_image(row["absolute_path"]))
                loaded_rows.append(row)
            except Exception as exc:
                conn.execute(
                    """
                    INSERT INTO clip_errors (entry_id, relative_path, phase, message)
                    VALUES (?, ?, 'load_image', ?)
                    """,
                    (row["id"], row["relative_path"], f"{type(exc).__name__}: {exc}"),
                )
                errors += 1

        if images:
            try:
                inputs = move_inputs_to_device(
                    processor(images=images, return_tensors="pt", padding=True),
                    device,
                )
                features = tensor_from_features(model.get_image_features(**inputs))
                features = features / features.norm(dim=-1, keepdim=True)
                vectors = features.detach().cpu().numpy().astype(np.float32)
                for row, vector in zip(loaded_rows, vectors):
                    conn.execute(
                        """
                        INSERT INTO clip_image_vectors (
                          entry_id, relative_path, absolute_path, name, extension,
                          size_bytes, best_date, year, model_name, dims, vector,
                          indexed_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                            CLIP_MODEL_NAME,
                            CLIP_DIMS,
                            np.ascontiguousarray(vector).tobytes(),
                            utc_now(),
                        ),
                    )
                    ok += 1
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                for row in loaded_rows:
                    conn.execute(
                        """
                        INSERT INTO clip_errors (entry_id, relative_path, phase, message)
                        VALUES (?, ?, 'clip_vectorize_batch', ?)
                        """,
                        (row["id"], row["relative_path"], message),
                    )
                    errors += 1

        for image in images:
            image.close()

        if attempted % args.progress_every < args.batch_size:
            elapsed = time.perf_counter() - start_time
            rate = attempted / elapsed if elapsed else 0.0
            remaining = (len(rows) - attempted) / rate if rate else 0.0
            print(
                f"{attempted}/{len(rows)} attempted, {ok} vectors, {errors} errors, "
                f"~{remaining / 60:.1f} min remaining"
            )
            conn.commit()

    elapsed = time.perf_counter() - start_time
    conn.execute(
        """
        UPDATE clip_runs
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
        f"Complete: {ok} CLIP vectors, {errors} errors, "
        f"{elapsed / 60:.1f} min, output={output}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
