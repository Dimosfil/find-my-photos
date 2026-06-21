# Photo Index Plan

Goal: build a read-only metadata catalog for `Y:\photo\` and store all generated
artifacts inside this project.

Source safety:

- Do not edit, move, rename, delete, or create files under `Y:\photo\`.
- Treat `Y:\photo\` as read-only input.
- Store SQLite databases, reports, and logs under `var/photo-index/`.

Indexing approach:

- Record every discovered directory and file with relative path, name, type,
  extension, size, and filesystem timestamps.
- For supported images, read EXIF date tags with Pillow when available.
- If EXIF date is absent, infer a date from path or filename patterns.
- If no embedded or path date is available, fall back to filesystem modified or
  created time and mark the source clearly.
- Create date-oriented summary reports without changing the source tree.

Verification:

- Confirm the SQLite database exists and contains path counts.
- Confirm summary reports exist.
- Check that no files under `Y:\photo\` were written by this workflow.

## Current Implementation Layout

- Product code lives in `src/find_my_photos/`.
- User launch scripts live in `scripts/`.
- Product documentation lives in `README.md` and `docs/`.
- Agent/GI support stays in `tools/`.
- Rebuildable or private local runtime artifacts live in ignored
  `var/photo-index/`, including SQLite databases, reports, model files, local
  Python runtimes, virtual environments, caches, and logs.

## Run Results

Generated on 2026-06-20:

- SQLite database: `var/photo-index/photo_metadata.sqlite`
- Date report: `var/photo-index/reports/structure-by-date.md`
- Summary JSON: `var/photo-index/reports/summary.json`
- Indexed entries: 112866
- Indexed files: 111544
- Indexed directories: 1322
- Images: 107793
- Videos: 2041
- Other files: 1710
- Metadata warnings: 42, mostly thumbnail files with image-like extensions that
  Pillow could not identify as valid image files.

Date source counts:

- `filesystem_modified`: 46730
- `exif:DateTime`: 44178
- `path_ddmmyyyy`: 11125
- `path_yyyymmdd`: 8743
- `path_year`: 2090

The first report pass exposed false `path_year` matches from numbered thumbnail
filenames. The parser now accepts bare years only from folder components and
rejects path-derived future years. The existing SQLite records and reports were
refreshed with that stricter rule.

## 2008 Local Vector Run

Generated on 2026-06-20:

- Vector builder: `src/find_my_photos/build_image_vectors.py`
- Vector database: `var/photo-index/photo_vectors_2008.sqlite`
- Source metadata database: `var/photo-index/photo_metadata.sqlite`
- Year: 2008
- Vector model: `local-thumbhist-v1`
- Dimensions: 1536 `float32` values per image
- Image vectors: 8359
- Vectorization errors: 0
- Runtime: 1259.84 seconds, about 21 minutes
- Database size: 70062080 bytes

The 2008 vector database is a local visual-similarity index, not semantic CLIP
search. It stores normalized 32x32 grayscale thumbnail vectors, normalized RGB
color histograms, and `dhash64` values for duplicate-candidate workflows. Source
photos remain read-only; generated SQLite artifacts stay under
`var/photo-index/`.

## 2008 CLIP Text Search Run

Generated on 2026-06-20:

- CLIP builder: `src/find_my_photos/build_clip_vectors.py`
- Search script: `src/find_my_photos/search_clip.py`
- CLIP database: `var/photo-index/photo_clip_2008.sqlite`
- Local model path: `var/photo-index/models/clip-vit-base-patch32`
- Model: `openai/clip-vit-base-patch32`
- Local Python: `var/photo-index/python311`
- GPU environment: `var/photo-index/.venv-clip-gpu`
- GPU: NVIDIA GeForce GTX 1060 6GB
- Torch: `2.6.0+cu124`
- Year: 2008
- Dimensions: 512 `float32` values per image
- Image vectors: 8359
- Vectorization errors: 0
- Runtime: 1484.86 seconds, about 24.7 minutes
- Database size: 35590144 bytes

The CLIP database supports text-to-image candidate search, especially with
English prompt variants such as "man drinking beer" or "beer bottle in hand".
It does not identify a private person such as Dima by name; that requires a
separate person or face-recognition layer.

## 2006/2007/2009 Metadata and CLIP Text Search Runs

Generated on 2026-06-20:

- Metadata exporter: `src/find_my_photos/export_year_metadata.py`
- CLIP builder: `src/find_my_photos/build_clip_vectors.py`
- Local model path: `var/photo-index/models/clip-vit-base-patch32`
- Model: `openai/clip-vit-base-patch32`
- GPU environment: `var/photo-index/.venv-clip-gpu`
- GPU: NVIDIA GeForce GTX 1060 6GB
- Torch: `2.6.0+cu124`

Generated metadata databases:

- 2006: `var/photo-index/photo_metadata_2006.sqlite`, 3315 entries, 3257
  images, 0 metadata errors.
- 2007: `var/photo-index/photo_metadata_2007.sqlite`, 3111 entries, 3085
  images, 0 metadata errors.
- 2009: `var/photo-index/photo_metadata_2009.sqlite`, 21979 entries, 21737
  images, 2 metadata errors.

Generated CLIP databases:

- 2006: `var/photo-index/photo_clip_2006.sqlite`, 3255 vectors, 2 load
  errors, runtime 412.62 seconds.
- 2007: `var/photo-index/photo_clip_2007.sqlite`, 3085 vectors, 0 errors,
  runtime 287.09 seconds.
- 2009: `var/photo-index/photo_clip_2009.sqlite`, 21735 vectors, 2 load
  errors, runtime 4091.4 seconds.

Verification confirmed that each per-year metadata database contains only the
target year, and each CLIP database has one run record whose vector and error
counts match the indexed image candidates. Source photos remained read-only;
generated SQLite artifacts stayed under `var/photo-index/`.

## Local CLIP Search UI

`src/find_my_photos/app.py` provides a Tkinter desktop search UI over
all available `photo_clip_*.sqlite` indexes. The UI has two date filter modes:
a year dropdown and a calendar-based date range. Dropdown years come from
metadata SQLite `entries.year` values, preferring `photo_metadata.sqlite` and
falling back to per-year metadata databases when needed. Calendar mode filters
by each record's `best_date`; empty date fields mean an open-ended range. Results
remain read-only previews with right-click actions for opening, revealing, or
copying the source photo path. Left-clicking a photo preview opens the original
file through the operating system's default viewer without modifying the source
photo.

Russian UI queries are translated into short English CLIP prompts through the
local Codex app-server transport before CLIP scoring. The UI does not maintain a
hard-coded Russian phrase map. Translated prompts are cached in the running
process by original query text; if app-server translation fails, the search falls
back to the original query and reports the translation error in the status line.
The top query area shows the exact translated prompt list that was used for the
current search. The UI also shows a compact live pipeline status line while searching:
query accepted, LLM translation decision/result, SQLite CLIP-index loading,
CLIP text-vector creation, image-vector scoring/filtering, and final sorting.

When a source photo path is a UNC path and Windows has a mapped drive for the
same network share, result cards and copied paths use the mapped-drive form for
readability. The SQLite records keep the original absolute source path, and
open/reveal actions continue to use the stored path.

The UI filters generated thumbnail artifacts at record-load time across all
existing `photo_clip_*.sqlite` databases. Paths with service thumbnail
directories such as `.thumb`, `thumb`, `thumbs`, `thumbnail`, or `thumbnails`,
and generated preview filenames such as `*.jpg.jpg`, are hidden from search
ranking and result counts without mutating SQLite. This is the fast runtime fix;
full cleanup still requires rebuilding affected metadata and CLIP databases
with the same exclusion rule during indexing.
