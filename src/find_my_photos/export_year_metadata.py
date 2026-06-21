#!/usr/bin/env python3
"""Export one indexed year from the full photo metadata SQLite database."""

from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
import time
from pathlib import Path

try:
    from .paths import DEFAULT_METADATA_DB, metadata_db_path
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_METADATA_DB = DATA_DIR / "photo_metadata.sqlite"

    def metadata_db_path(year: int) -> Path:
        return DATA_DIR / f"photo_metadata_{year}.sqlite"


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export per-year photo metadata into a standalone SQLite DB."
    )
    parser.add_argument(
        "--metadata-db",
        default=str(DEFAULT_METADATA_DB),
        help="Source full metadata SQLite database.",
    )
    parser.add_argument("--year", type=int, required=True, help="Indexed year to export.")
    parser.add_argument(
        "--output",
        default=None,
        help="Output SQLite database. Defaults to photo_metadata_YEAR.sqlite.",
    )
    return parser.parse_args()


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def get_create_sql(conn: sqlite3.Connection, object_type: str, name: str) -> str:
    row = conn.execute(
        """
        SELECT sql
        FROM src.sqlite_schema
        WHERE type = ?
          AND name = ?
          AND sql IS NOT NULL
        """,
        (object_type, name),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"Source schema object not found: {object_type} {name}")
    return str(row[0])


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA src.table_info({quote_identifier(table)})").fetchall()
    return [str(row[1]) for row in rows]


def create_schema(conn: sqlite3.Connection) -> None:
    for table in ("runs", "entries", "errors"):
        conn.execute(get_create_sql(conn, "table", table))

    index_rows = conn.execute(
        """
        SELECT name, sql
        FROM src.sqlite_schema
        WHERE type = 'index'
          AND tbl_name IN ('entries', 'errors', 'runs')
          AND sql IS NOT NULL
        ORDER BY name
        """
    ).fetchall()
    for _name, sql in index_rows:
        conn.execute(str(sql))


def insert_export_run(conn: sqlite3.Connection, year: int, output: Path, elapsed: float) -> None:
    source_row = conn.execute(
        """
        SELECT source_root
        FROM src.runs
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    source_root = str(source_row[0]) if source_row else ""
    totals = conn.execute(
        """
        SELECT
          COUNT(*) AS total_entries,
          SUM(CASE WHEN kind = 'file' THEN 1 ELSE 0 END) AS total_files,
          SUM(CASE WHEN kind = 'dir' THEN 1 ELSE 0 END) AS total_dirs
        FROM entries
        """
    ).fetchone()
    error_count = conn.execute("SELECT COUNT(*) FROM errors").fetchone()[0]
    now = utc_now()
    conn.execute(
        """
        INSERT INTO runs (
          source_root, output_dir, started_at, finished_at, status,
          total_entries, total_files, total_dirs, error_count
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            source_root,
            str(output.parent),
            now,
            now,
            f"export_year_{year}_complete_{elapsed:.2f}s",
            int(totals[0] or 0),
            int(totals[1] or 0),
            int(totals[2] or 0),
            int(error_count or 0),
        ),
    )


def export_year(metadata_db: Path, year: int, output: Path) -> tuple[int, int, int]:
    if not metadata_db.exists():
        raise FileNotFoundError(f"metadata DB not found: {metadata_db}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_suffix(output.suffix + ".tmp")
    if temp_output.exists():
        temp_output.unlink()

    start = time.perf_counter()
    conn = sqlite3.connect(temp_output)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("ATTACH DATABASE ? AS src", (str(metadata_db),))
    try:
        create_schema(conn)
        entry_columns = table_columns(conn, "entries")
        quoted_entry_columns = ", ".join(quote_identifier(column) for column in entry_columns)
        conn.execute(
            f"""
            INSERT INTO entries ({quoted_entry_columns})
            SELECT {quoted_entry_columns}
            FROM src.entries
            WHERE year = ?
            ORDER BY id
            """,
            (year,),
        )

        error_columns = table_columns(conn, "errors")
        quoted_error_columns = ", ".join(quote_identifier(column) for column in error_columns)
        conn.execute(
            f"""
            INSERT INTO errors ({quoted_error_columns})
            SELECT {quoted_error_columns}
            FROM src.errors
            WHERE relative_path IN (
              SELECT relative_path
              FROM entries
            )
            ORDER BY id
            """
        )

        insert_export_run(conn, year, output, time.perf_counter() - start)
        conn.commit()
        entry_count = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        image_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM entries
            WHERE kind = 'file'
              AND media_type = 'image'
            """
        ).fetchone()[0]
        error_count = conn.execute("SELECT COUNT(*) FROM errors").fetchone()[0]
    finally:
        conn.close()

    if output.exists():
        output.unlink()
    temp_output.replace(output)
    return int(entry_count), int(image_count), int(error_count)


def main() -> int:
    args = parse_args()
    metadata_db = Path(args.metadata_db)
    output = (
        Path(args.output)
        if args.output
        else metadata_db_path(args.year)
    )
    try:
        entry_count, image_count, error_count = export_year(metadata_db, args.year, output)
    except Exception as exc:
        print(f"Export failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(
        f"Exported {args.year}: {entry_count} entries, {image_count} images, "
        f"{error_count} errors, output={output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
