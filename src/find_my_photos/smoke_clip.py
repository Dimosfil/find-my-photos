#!/usr/bin/env python3
"""Smoke-test local CLIP model loading and one image/text embedding."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import torch
from PIL import Image
from transformers import CLIPModel, CLIPProcessor

try:
    from .paths import DEFAULT_METADATA_DB, DEFAULT_MODEL_PATH
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_METADATA_DB = DATA_DIR / "photo_metadata.sqlite"
    DEFAULT_MODEL_PATH = DATA_DIR / "models" / "clip-vit-base-patch32"


def tensor_from_features(value: object) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        return value
    pooler_output = getattr(value, "pooler_output", None)
    if isinstance(pooler_output, torch.Tensor):
        return pooler_output
    text_embeds = getattr(value, "text_embeds", None)
    if isinstance(text_embeds, torch.Tensor):
        return text_embeds
    image_embeds = getattr(value, "image_embeds", None)
    if isinstance(image_embeds, torch.Tensor):
        return image_embeds
    raise TypeError(f"Unsupported CLIP feature output: {type(value)!r}")


def move_inputs_to_device(inputs: dict[str, object], device: torch.device) -> dict[str, object]:
    moved: dict[str, object] = {}
    for key, value in inputs.items():
        moved[key] = value.to(device) if isinstance(value, torch.Tensor) else value
    return moved


def main() -> int:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    print(f"torch={torch.__version__}", flush=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    device_label = torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu"
    print(f"device={device_label}", flush=True)
    print(f"loading model: {DEFAULT_MODEL_PATH}", flush=True)
    model = CLIPModel.from_pretrained(DEFAULT_MODEL_PATH, local_files_only=True)
    processor = CLIPProcessor.from_pretrained(DEFAULT_MODEL_PATH, local_files_only=True)
    model.to(device)
    model.eval()

    con = sqlite3.connect(DEFAULT_METADATA_DB)
    row = con.execute(
        """
        SELECT absolute_path, relative_path
        FROM entries
        WHERE kind = 'file'
          AND year = 2008
          AND media_type = 'image'
        ORDER BY id
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        print("no sample image found")
        return 1
    print(f"sample={row[1]}", flush=True)

    with Image.open(row[0]) as image:
        image_inputs = move_inputs_to_device(
            processor(images=image.convert("RGB"), return_tensors="pt"),
            device,
        )
    text_inputs = move_inputs_to_device(
        processor(text=["drinking beer"], return_tensors="pt", padding=True),
        device,
    )
    with torch.no_grad():
        image_features = tensor_from_features(model.get_image_features(**image_inputs))
        text_features = tensor_from_features(model.get_text_features(**text_inputs))
        image_features = image_features / image_features.norm(dim=-1, keepdim=True)
        text_features = text_features / text_features.norm(dim=-1, keepdim=True)
        score = float((image_features @ text_features.T)[0, 0])
    print(f"image_shape={tuple(image_features.shape)}", flush=True)
    print(f"text_shape={tuple(text_features.shape)}", flush=True)
    print(f"score={score:.6f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
