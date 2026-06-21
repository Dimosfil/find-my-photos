#!/usr/bin/env python3
"""Search a local CLIP image-vector database with text prompts."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import CLIPModel, CLIPProcessor

try:
    from .paths import DEFAULT_MODEL_PATH, clip_db_path
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_MODEL_PATH = DATA_DIR / "models" / "clip-vit-base-patch32"

    def clip_db_path(year: int) -> Path:
        return DATA_DIR / f"photo_clip_{year}.sqlite"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search local CLIP image vectors.")
    parser.add_argument(
        "--db",
        default=str(clip_db_path(2008)),
        help="CLIP vector SQLite database.",
    )
    parser.add_argument(
        "--model-path",
        default=str(DEFAULT_MODEL_PATH),
        help="Local CLIP model directory.",
    )
    parser.add_argument(
        "--query",
        action="append",
        required=True,
        help="Text query. Pass multiple times to average prompt variants.",
    )
    parser.add_argument("--top", type=int, default=20, help="Number of results.")
    parser.add_argument(
        "--device",
        default="auto",
        choices=("auto", "cpu", "cuda"),
        help="Torch device. auto uses CUDA when available.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=None,
        help="Optional minimum cosine score.",
    )
    return parser.parse_args()


def tensor_from_features(value: object) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        return value
    pooler_output = getattr(value, "pooler_output", None)
    if isinstance(pooler_output, torch.Tensor):
        return pooler_output
    text_embeds = getattr(value, "text_embeds", None)
    if isinstance(text_embeds, torch.Tensor):
        return text_embeds
    raise TypeError(f"Unsupported CLIP text feature output: {type(value)!r}")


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


def text_vector(model_path: Path, queries: list[str], device: torch.device) -> np.ndarray:
    model = CLIPModel.from_pretrained(model_path, local_files_only=True)
    processor = CLIPProcessor.from_pretrained(model_path, local_files_only=True)
    model.to(device)
    model.eval()
    inputs = move_inputs_to_device(
        processor(text=queries, return_tensors="pt", padding=True),
        device,
    )
    with torch.no_grad():
        features = tensor_from_features(model.get_text_features(**inputs))
        features = features / features.norm(dim=-1, keepdim=True)
        averaged = features.mean(dim=0, keepdim=True)
        averaged = averaged / averaged.norm(dim=-1, keepdim=True)
    return averaged.detach().cpu().numpy().astype(np.float32)[0]


def main() -> int:
    args = parse_args()
    db_path = Path(args.db)
    model_path = Path(args.model_path)
    if not db_path.exists():
        print(f"CLIP DB not found: {db_path}", file=sys.stderr)
        return 2
    if not model_path.exists():
        print(f"model path not found: {model_path}", file=sys.stderr)
        return 2

    device = resolve_device(args.device)
    query_vector = text_vector(model_path, args.query, device)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT entry_id, relative_path, absolute_path, name, size_bytes, best_date, vector
        FROM clip_image_vectors
        """
    ).fetchall()
    if not rows:
        print("no vectors found")
        return 1

    scores: list[tuple[float, sqlite3.Row]] = []
    for row in rows:
        vector = np.frombuffer(row["vector"], dtype=np.float32)
        score = float(vector @ query_vector)
        if args.min_score is None or score >= args.min_score:
            scores.append((score, row))
    scores.sort(key=lambda item: item[0], reverse=True)

    print(f"queries: {args.query}")
    print(f"searched: {len(rows)} images")
    for rank, (score, row) in enumerate(scores[: args.top], start=1):
        print(
            f"{rank:02d}. score={score:.6f} "
            f"date={row['best_date']} path={row['absolute_path']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
