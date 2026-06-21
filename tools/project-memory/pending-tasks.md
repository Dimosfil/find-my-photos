# Pending Tasks

Use this file for active project-wide plans and multi-step work.

Keep entries concise and task-relevant. Do not store full diffs, large logs,
generated outputs, secrets, credentials, or private production data.

## Status Markers

- `[ ]` not started
- `[~]` in progress
- `[x]` done
- `[!]` blocked or needs attention

## Tasks

### Photo Search Pipeline Progress UI

Goal: show the current LLM/CLIP/index/scoring pipeline step inside the desktop
photo search UI while a search is running.

Planned changes:

- [x] Add a compact pipeline status line to the Tkinter UI.
- [x] Emit pipeline progress from the search engine without touching Tk from
  the worker thread.
- [x] Verify the app compiles after the UI/search signature change.

### Productize Photo Search App For Git

Goal: move the photo-search application out of `tools/` and into a normal
product layout before the first Git commit.

Planned changes:

- [x] Move application source from `tools/photo-index/` to `src/find_my_photos/`.
- [x] Move user/run scripts to `scripts/` and docs to `docs/`.
- [x] Move local generated runtime artifacts to ignored `var/photo-index/`.
- [x] Update default paths, README/run docs, project memory, and Git ignore
  rules to match the new layout.
- [x] Verify imports/CLI help, instruction-kit update status, Git staging, and
  ignored generated artifacts.

### Photo Search Russian Vehicle Query Quality (Superseded)

Goal: improve CLIP search quality for Russian vehicle queries such as
"автомобили".

Superseded by the Codex app-server query translation task below. Do not restore
the hard-coded Russian phrase map.

Planned changes:

- [x] Add Russian vehicle terms to CLIP prompt expansion.
- [x] Avoid mixing translated English prompts with raw Cyrillic prompts.
- [x] Verify query expansion and a smoke search.
- [x] Update project memory/docs for the search behavior.

### Photo Search Codex App-Server Query Translation

Goal: replace hard-coded Russian CLIP prompt mappings with LLM query translation
through local Codex app-server.

Planned changes:

- [x] Inspect mini-orchestrator Codex app-server transport pattern.
- [x] Remove the local Russian phrase map from `photo_search_app.py`.
- [x] Add a small Codex app-server translator for Cyrillic queries.
- [x] Cache translated prompts and fall back safely when translation fails.
- [x] Verify syntax and prompt expansion behavior.
- [x] Update project memory/docs.

### Photo Search Filter Mode Selector

Goal: support two date filtering modes in the local photo search UI: year
dropdown and calendar range.

Planned changes:

- [x] Read available years from metadata SQLite databases.
- [x] Add a year dropdown filter mode alongside the calendar filter mode.
- [x] Keep CLIP search filtering consistent for both modes.
- [x] Restart the desktop UI after verification.

Verification:

- [x] Confirm the app compiles.
- [x] Confirm smoke search and year-range filtering still work.

### Photo Search Date Range Calendar

Goal: replace year checkbox filtering in the local photo search UI with a
calendar-based date range selector.

Planned changes:

- [x] Remove per-year checkbox controls from the Tkinter search UI.
- [x] Add "from" and "to" date fields with calendar pickers.
- [x] Filter CLIP search results by `best_date` inside the selected range.
- [x] Run syntax and smoke checks.

Verification:

- [x] Confirm the app compiles.
- [x] Confirm a smoke search can run with the new search signature.

### 2008 Photo Vector Database

Goal: build a read-only local vector database for 2008 photo files from the
existing photo metadata catalog.

Planned changes:

- [x] Add a reproducible vector-build script under `src/find_my_photos/`.
- [x] Generate `var/photo-index/photo_vectors_2008.sqlite` from source photos.
- [x] Record the generated artifact and verification notes in project memory/docs.

Execution order:

- [x] Estimate read/vectorization speed on a small 2008 sample.
- [x] Create the vector builder.
- [x] Run the full 2008 vector build.
- [x] Verify row counts and errors.

Risks or dependencies:

- [x] Source files are read from the NAS and runtime depends mostly on network
  read speed.
- [x] The local vector model is visual-similarity oriented, not semantic CLIP
  search.

Verification:

- [x] Confirm the vector SQLite database exists.
- [x] Confirm vector count matches readable 2008 image files.
- [x] Confirm errors are captured without modifying source photos.

### 2008 CLIP Text Search

Goal: build a local CLIP image-vector database for 2008 photos so text queries
such as "drinking beer" can return candidate photo paths.

Planned changes:

- [x] Create an isolated CLIP Python environment under `var/photo-index/`.
- [x] Add a reproducible CLIP vector builder.
- [x] Add a text-query search script.
- [x] Generate `var/photo-index/photo_clip_2008.sqlite`.
- [x] Record verification notes and usage in docs/project memory.

Execution order:

- [x] Check whether Python 3.14 can install CPU PyTorch/Transformers wheels.
- [x] Install local CLIP dependencies.
- [x] Smoke-test CLIP model loading.
- [x] Build image embeddings for 2008.
- [x] Run a text-search smoke query.

Risks or dependencies:

- [x] Runtime depends on CPU/GPU speed, NAS read speed, and first-time model
  download/cache.
- [x] CLIP can find semantic visual concepts, but it does not identify "Dima"
  without a separate face/person layer.

Verification:

- [x] Confirm CLIP SQLite database exists.
- [x] Confirm image-vector count and error count.
- [x] Confirm a text query returns ranked photo paths.

### 2006/2007/2009 Metadata and CLIP Indexes

Goal: build per-year metadata SQLite databases and GPU CLIP text-search indexes
for 2006, 2007, and 2009 from the existing read-only photo metadata catalog.

Planned changes:

- [x] Add a reproducible per-year metadata export script.
- [x] Generate `photo_metadata_2006.sqlite`, `photo_metadata_2007.sqlite`, and
  `photo_metadata_2009.sqlite`.
- [x] Generate `photo_clip_2006.sqlite`, `photo_clip_2007.sqlite`, and
  `photo_clip_2009.sqlite` with CUDA.
- [x] Record verification notes in docs/project memory.

Execution order:

- [x] Inspect current metadata and CLIP build scripts.
- [x] Export per-year metadata databases.
- [x] Build each CLIP database through the GPU environment.
- [x] Verify row counts and CLIP error counts.

Risks or dependencies:

- [x] Runtime depends on NAS read speed and GPU throughput.
- [x] Source files under `Y:\photo\` stay read-only.

Verification:

- [x] Confirm each metadata SQLite database exists and contains one target year.
- [x] Confirm each CLIP SQLite database exists, has vectors, and records errors.

### Local CLIP Photo Search UI

Goal: provide a local desktop UI for text-to-photo CLIP search over generated
SQLite indexes, with previews and a right-click action to open the file folder.

Planned changes:

- [x] Add a Tkinter/Pillow desktop app under `src/find_my_photos/`.
- [x] Search all available `photo_clip_*.sqlite` indexes with the local CLIP
  model and CUDA when available.
- [x] Show preview cards with score, year, date, and path.
- [x] Add right-click actions to open the containing folder, reveal the file,
  and copy the path.
- [x] Load search results and thumbnails without blocking the Tk UI thread.

Execution order:

- [x] Check available dependencies and local service constraints.
- [x] Implement the desktop UI.
- [x] Run syntax/smoke checks.
- [x] Launch the UI for interactive use.

Risks or dependencies:

- [x] Search quality depends on CLIP; results are candidates, not manual
  verification.
- [x] Opening folders depends on Windows Explorer and NAS path availability.

Verification:

- [x] Confirm the app imports in the GPU environment.
- [x] Confirm a smoke search returns results.
- [x] Confirm thumbnail loading works for at least one result.

### Thumbnail Noise Filter

Goal: hide generated thumbnail artifacts from CLIP search results across all
existing yearly indexes without requiring an immediate CLIP DB rebuild.

Planned changes:

- [x] Add a runtime filter for service thumbnail paths.
- [x] Keep original SQLite records unchanged.
- [x] Document that full index cleanup still requires rebuilding affected
  metadata and CLIP databases.

Execution order:

- [x] Implement the UI/runtime record filter.
- [x] Run syntax and smoke checks.
- [x] Restart the desktop UI.

Risks or dependencies:

- [x] Heuristics must avoid hiding normal user folders that merely contain a
  similar word.

Verification:

- [x] Confirm `.thumb` records no longer load into search memory.
- [x] Confirm smoke search still returns results.
