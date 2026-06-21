#!/usr/bin/env python3
"""Build a read-only SQLite metadata catalog for a photo tree."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

try:
    from PIL import Image, ExifTags
except Exception:  # pragma: no cover - optional dependency
    Image = None
    ExifTags = None

try:
    from .paths import DATA_DIR
except ImportError:
    DATA_DIR = Path(__file__).resolve().parents[2] / "var" / "photo-index"


IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".jpe",
    ".png",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".webp",
    ".bmp",
    ".gif",
    ".cr2",
    ".nef",
    ".arw",
    ".dng",
}

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".mts",
    ".m2ts",
    ".3gp",
    ".wmv",
    ".mpg",
    ".mpeg",
}

EXIF_DATE_TAGS = (
    "DateTimeOriginal",
    "DateTimeDigitized",
    "DateTime",
)
MIN_PATH_YEAR = 1900
MAX_PATH_YEAR = dt.datetime.now().year

PATH_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})[-_. ]?(0[1-9]|1[0-2])[-_. ]?([0-3]\d)(?!\d)"),
    re.compile(r"(?<!\d)([0-3]?\d)[-_. ,](0?[1-9]|1[0-2])[-_. ,](20\d{2}|19\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})[-_. ,](0?[1-9]|1[0-2])(?!\d)"),
    re.compile(r"(?<!\d)(0?[1-9]|1[0-2])[-_. ,](20\d{2}|19\d{2})(?!\d)"),
)
YEAR_COMPONENT_PATTERN = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")


def iso_from_timestamp(value: float) -> str:
    return dt.datetime.fromtimestamp(value).astimezone().isoformat(timespec="seconds")


def parse_exif_datetime(value: object) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip().replace("\x00", "")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            return parsed.isoformat(timespec="seconds")
        except ValueError:
            pass
    return None


def get_exif_date(path: Path) -> tuple[Optional[str], Optional[str], Optional[str]]:
    if Image is None or ExifTags is None:
        return None, None, None
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        return None, None, None
    try:
        with Image.open(path) as image:
            raw_exif = image.getexif()
            if not raw_exif:
                return None, None, None
            named = {
                ExifTags.TAGS.get(tag_id, str(tag_id)): value
                for tag_id, value in raw_exif.items()
            }
            for tag in EXIF_DATE_TAGS:
                parsed = parse_exif_datetime(named.get(tag))
                if parsed:
                    return parsed, tag, None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"
    return None, None, None


def make_datetime(year: int, month: int = 1, day: int = 1) -> Optional[str]:
    if year < MIN_PATH_YEAR or year > MAX_PATH_YEAR:
        return None
    try:
        return dt.datetime(year, month, day).isoformat(timespec="seconds")
    except ValueError:
        return None


def get_path_date(relative_path: str) -> tuple[Optional[str], Optional[str]]:
    text = relative_path.replace("\\", "/")
    for pattern in PATH_DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        groups = match.groups()
        if len(groups) == 3 and len(groups[0]) == 4:
            parsed = make_datetime(int(groups[0]), int(groups[1]), int(groups[2]))
            if parsed:
                return parsed, "path_yyyymmdd"
        if len(groups) == 3:
            parsed = make_datetime(int(groups[2]), int(groups[1]), int(groups[0]))
            if parsed:
                return parsed, "path_ddmmyyyy"
        if len(groups) == 2 and len(groups[0]) == 4:
            parsed = make_datetime(int(groups[0]), int(groups[1]), 1)
            if parsed:
                return parsed, "path_yyyymm"
        if len(groups) == 2:
            parsed = make_datetime(int(groups[1]), int(groups[0]), 1)
            if parsed:
                return parsed, "path_mmyyyy"

    # Bare years are too ambiguous in filenames such as "Image 1900.jpg".
    # Accept them only from folder components, where names like "2008" or
    # "Anapa2013" usually represent an album date.
    components = [part for part in text.split("/") if part and part != "."]
    directory_components = components[:-1] if components and "." in components[-1] else components
    for component in directory_components:
        match = YEAR_COMPONENT_PATTERN.search(component)
        if not match:
            continue
        parsed = make_datetime(int(match.group(1)), 1, 1)
        if parsed:
            return parsed, "path_year"
    return None, None


def date_parts(value: Optional[str]) -> tuple[Optional[int], Optional[int], Optional[int]]:
    if not value:
        return None, None, None
    try:
        parsed = dt.datetime.fromisoformat(value)
        return parsed.year, parsed.month, parsed.day
    except ValueError:
        return None, None, None


def confidence_for_source(source: str) -> int:
    if source.startswith("exif"):
        return 100
    if source.startswith("path_yyyymmdd") or source.startswith("path_ddmmyyyy"):
        return 80
    if source.startswith("path_yyyymm") or source.startswith("path_mmyyyy"):
        return 65
    if source.startswith("path_year"):
        return 50
    if source == "filesystem_modified":
        return 35
    if source == "filesystem_created":
        return 30
    return 0


def is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def connect_database(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.executescript(
        """
        DROP TABLE IF EXISTS entries;
        DROP TABLE IF EXISTS runs;
        DROP TABLE IF EXISTS errors;

        CREATE TABLE runs (
          id INTEGER PRIMARY KEY,
          source_root TEXT NOT NULL,
          output_dir TEXT NOT NULL,
          started_at TEXT NOT NULL,
          finished_at TEXT,
          status TEXT NOT NULL,
          total_entries INTEGER DEFAULT 0,
          total_files INTEGER DEFAULT 0,
          total_dirs INTEGER DEFAULT 0,
          error_count INTEGER DEFAULT 0
        );

        CREATE TABLE entries (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          relative_path TEXT NOT NULL UNIQUE,
          absolute_path TEXT NOT NULL,
          parent_relative TEXT NOT NULL,
          name TEXT NOT NULL,
          extension TEXT NOT NULL,
          media_type TEXT NOT NULL,
          size_bytes INTEGER,
          created_at TEXT,
          modified_at TEXT,
          accessed_at TEXT,
          best_date TEXT,
          best_date_source TEXT NOT NULL,
          best_date_confidence INTEGER NOT NULL,
          year INTEGER,
          month INTEGER,
          day INTEGER,
          exif_date TEXT,
          exif_date_tag TEXT
        );

        CREATE TABLE errors (
          id INTEGER PRIMARY KEY,
          relative_path TEXT,
          phase TEXT NOT NULL,
          message TEXT NOT NULL
        );

        CREATE INDEX idx_entries_kind ON entries(kind);
        CREATE INDEX idx_entries_date ON entries(year, month, day);
        CREATE INDEX idx_entries_ext ON entries(extension);
        CREATE INDEX idx_entries_parent ON entries(parent_relative);
        """
    )
    return conn


def classify_media(extension: str) -> str:
    if extension in IMAGE_EXTENSIONS:
        return "image"
    if extension in VIDEO_EXTENSIONS:
        return "video"
    return "other"


def iter_tree(source: Path) -> Iterable[Path]:
    for root, dirs, files in os.walk(source):
        dirs.sort(key=str.lower)
        files.sort(key=str.lower)
        root_path = Path(root)
        yield root_path
        for name in files:
            yield root_path / name


def insert_entry(conn: sqlite3.Connection, source: Path, path: Path) -> tuple[str, bool]:
    stat = path.stat()
    is_dir = path.is_dir()
    kind = "dir" if is_dir else "file"
    relative = "." if path == source else str(path.relative_to(source))
    parent_relative = "" if path == source else str(path.parent.relative_to(source))
    name = source.name if path == source else path.name
    extension = "" if is_dir else path.suffix.lower()
    media_type = "directory" if is_dir else classify_media(extension)
    size = None if is_dir else stat.st_size
    created_at = iso_from_timestamp(stat.st_ctime)
    modified_at = iso_from_timestamp(stat.st_mtime)
    accessed_at = iso_from_timestamp(stat.st_atime)

    exif_date = None
    exif_tag = None
    exif_error = None
    if not is_dir and media_type == "image":
        exif_date, exif_tag, exif_error = get_exif_date(path)

    path_date, path_source = get_path_date(relative)
    if exif_date:
        best_date = exif_date
        best_source = f"exif:{exif_tag or 'unknown'}"
    elif path_date:
        best_date = path_date
        best_source = path_source or "path"
    else:
        best_date = modified_at or created_at
        best_source = "filesystem_modified" if modified_at else "filesystem_created"

    year, month, day = date_parts(best_date)
    conn.execute(
        """
        INSERT INTO entries (
          kind, relative_path, absolute_path, parent_relative, name, extension,
          media_type, size_bytes, created_at, modified_at, accessed_at, best_date,
          best_date_source, best_date_confidence, year, month, day, exif_date,
          exif_date_tag
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kind,
            relative,
            str(path),
            parent_relative,
            name,
            extension,
            media_type,
            size,
            created_at,
            modified_at,
            accessed_at,
            best_date,
            best_source,
            confidence_for_source(best_source),
            year,
            month,
            day,
            exif_date,
            exif_tag,
        ),
    )
    if exif_error:
        conn.execute(
            "INSERT INTO errors(relative_path, phase, message) VALUES (?, ?, ?)",
            (relative, "exif", exif_error[:1000]),
        )
    return kind, bool(exif_error)


def query_one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    value = conn.execute(sql, params).fetchone()[0]
    return int(value or 0)


def build_reports(conn: sqlite3.Connection, output: Path, source: Path, started_at: str) -> None:
    reports = output / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    total_entries = query_one(conn, "SELECT COUNT(*) FROM entries")
    total_files = query_one(conn, "SELECT COUNT(*) FROM entries WHERE kind = 'file'")
    total_dirs = query_one(conn, "SELECT COUNT(*) FROM entries WHERE kind = 'dir'")
    total_bytes = query_one(conn, "SELECT COALESCE(SUM(size_bytes), 0) FROM entries")
    error_count = query_one(conn, "SELECT COUNT(*) FROM errors")

    by_year = conn.execute(
        """
        SELECT year, COUNT(*) AS entries, SUM(kind = 'file') AS files,
               COALESCE(SUM(size_bytes), 0) AS bytes
        FROM entries
        WHERE year IS NOT NULL
        GROUP BY year
        ORDER BY year
        """
    ).fetchall()
    by_month = conn.execute(
        """
        SELECT year, month, COUNT(*) AS entries, SUM(kind = 'file') AS files,
               COALESCE(SUM(size_bytes), 0) AS bytes
        FROM entries
        WHERE year IS NOT NULL AND month IS NOT NULL
        GROUP BY year, month
        ORDER BY year, month
        """
    ).fetchall()
    by_source = conn.execute(
        """
        SELECT best_date_source, COUNT(*) AS entries
        FROM entries
        GROUP BY best_date_source
        ORDER BY entries DESC, best_date_source
        """
    ).fetchall()
    by_extension = conn.execute(
        """
        SELECT extension, COUNT(*) AS files, COALESCE(SUM(size_bytes), 0) AS bytes
        FROM entries
        WHERE kind = 'file'
        GROUP BY extension
        ORDER BY files DESC, extension
        LIMIT 50
        """
    ).fetchall()

    summary = {
        "source_root": str(source),
        "started_at": started_at,
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "total_entries": total_entries,
        "total_files": total_files,
        "total_dirs": total_dirs,
        "total_bytes": total_bytes,
        "error_count": error_count,
        "by_year": [
            {"year": row[0], "entries": row[1], "files": row[2], "bytes": row[3]}
            for row in by_year
        ],
        "date_sources": [
            {"source": row[0], "entries": row[1]}
            for row in by_source
        ],
    }
    (reports / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = [
        "# Photo Structure By Date",
        "",
        f"Source: `{source}`",
        f"Generated: `{summary['generated_at']}`",
        "",
        "This report is generated from read-only metadata indexing. It does not",
        "represent a physical folder move plan.",
        "",
        "## Totals",
        "",
        f"- Entries: {total_entries}",
        f"- Files: {total_files}",
        f"- Directories: {total_dirs}",
        f"- Bytes: {total_bytes}",
        f"- Metadata warnings/errors: {error_count}",
        "",
        "## Date Sources",
        "",
    ]
    for source_name, count in by_source:
        lines.append(f"- `{source_name}`: {count}")
    lines.extend(["", "## Years", ""])
    for year, entries, files, bytes_count in by_year:
        lines.append(f"- `{year}`: {files} files, {entries} entries, {bytes_count} bytes")
    lines.extend(["", "## Months", ""])
    for year, month, entries, files, bytes_count in by_month:
        lines.append(
            f"- `{year}-{month:02d}`: {files} files, {entries} entries, {bytes_count} bytes"
        )
    lines.extend(["", "## Top Extensions", ""])
    for extension, files, bytes_count in by_extension:
        label = extension or "[no extension]"
        lines.append(f"- `{label}`: {files} files, {bytes_count} bytes")
    lines.append("")
    (reports / "structure-by-date.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="Read-only source photo root")
    parser.add_argument(
        "--output",
        default=str(DATA_DIR),
        help="Local output directory. Defaults to var/photo-index.",
    )
    parser.add_argument("--db-name", default="photo_metadata.sqlite")
    parser.add_argument("--progress-every", type=int, default=1000)
    args = parser.parse_args(argv)

    source = Path(args.source).resolve()
    output = Path(args.output).resolve()
    if not source.exists() or not source.is_dir():
        raise SystemExit(f"Source folder does not exist or is not a directory: {source}")
    output.mkdir(parents=True, exist_ok=True)
    if is_relative_to(output, source):
        raise SystemExit("Refusing to write output inside the source photo folder.")

    db_path = output / args.db_name
    started_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    conn = connect_database(db_path)
    run_id = conn.execute(
        "INSERT INTO runs(source_root, output_dir, started_at, status) VALUES (?, ?, ?, ?)",
        (str(source), str(output), started_at, "running"),
    ).lastrowid
    conn.commit()

    total_entries = 0
    total_files = 0
    total_dirs = 0
    error_count = 0
    last_commit = time.monotonic()
    try:
        for path in iter_tree(source):
            try:
                kind, had_error = insert_entry(conn, source, path)
                total_entries += 1
                total_files += 1 if kind == "file" else 0
                total_dirs += 1 if kind == "dir" else 0
                error_count += 1 if had_error else 0
            except Exception as exc:
                relative = str(path.relative_to(source)) if path != source else "."
                conn.execute(
                    "INSERT INTO errors(relative_path, phase, message) VALUES (?, ?, ?)",
                    (relative, "walk", f"{type(exc).__name__}: {exc}"[:1000]),
                )
                error_count += 1
            if total_entries % args.progress_every == 0:
                elapsed = int(time.monotonic() - last_commit)
                print(f"indexed {total_entries} entries ({total_files} files, {total_dirs} dirs)")
                conn.commit()
                last_commit = time.monotonic()
        finished_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        conn.execute(
            """
            UPDATE runs
            SET finished_at = ?, status = ?, total_entries = ?, total_files = ?,
                total_dirs = ?, error_count = ?
            WHERE id = ?
            """,
            (
                finished_at,
                "completed",
                total_entries,
                total_files,
                total_dirs,
                query_one(conn, "SELECT COUNT(*) FROM errors"),
                run_id,
            ),
        )
        conn.commit()
        build_reports(conn, output, source, started_at)
        conn.commit()
    except KeyboardInterrupt:
        conn.execute("UPDATE runs SET status = ? WHERE id = ?", ("interrupted", run_id))
        conn.commit()
        raise
    finally:
        conn.close()

    print(f"database: {db_path}")
    print(f"entries: {total_entries}; files: {total_files}; dirs: {total_dirs}; errors: {error_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
