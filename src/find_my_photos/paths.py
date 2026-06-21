"""Project path helpers for local photo-search runtime data."""

from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
DEFAULT_MODEL_PATH = DATA_DIR / "models" / "clip-vit-base-patch32"
DEFAULT_METADATA_DB = DATA_DIR / "photo_metadata.sqlite"


def clip_db_path(year: int) -> Path:
    return DATA_DIR / f"photo_clip_{year}.sqlite"


def metadata_db_path(year: int) -> Path:
    return DATA_DIR / f"photo_metadata_{year}.sqlite"


def image_vector_db_path(year: int) -> Path:
    return DATA_DIR / f"photo_vectors_{year}.sqlite"
