# Find My Photos

Desktop photo search application for a local read-only photo archive.

The app builds local SQLite metadata and vector indexes, then searches photos
with a Tkinter UI backed by a local CLIP model. It does not move, edit, rename,
delete, or create files in the source photo folder.

## Audience And Workflows

The project is for a local user searching a private photo archive without
changing the original files. Common workflows are: build the metadata catalog,
export or build per-year indexes, build CLIP vectors, search from the desktop
UI, and run a non-GUI smoke search. Russian search queries can be translated
into short English CLIP prompts before local vector search; see
`docs/SEARCH_PIPELINE.md`.

## Layout

- `src/find_my_photos/`: application package and command modules.
- `scripts/start_photo_search_app.ps1`: Windows launcher for the desktop UI.
- `docs/DATABASE.md`: generated database schema and current index notes.
- `var/photo-index/`: ignored local runtime data, including SQLite indexes,
  model files, virtual environments, logs, and generated reports.
- `tools/`: agent/GI support files only.

## Local Runtime Data

Generated artifacts stay under `var/photo-index/`:

- `photo_metadata.sqlite`
- `photo_metadata_YYYY.sqlite`
- `photo_vectors_YYYY.sqlite`
- `photo_clip_YYYY.sqlite`
- `reports/structure-by-date.md`
- `reports/summary.json`
- `models/clip-vit-base-patch32/`
- `.venv-clip-gpu/`

These files can contain private local paths, derived metadata, thumbnails, or
large binary assets, so they are ignored by Git.

## Run

Launch the desktop search UI:

```powershell
.\scripts\start_photo_search_app.ps1
```

Run the UI module directly from an activated Python environment:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.app
```

Run a non-GUI smoke search:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.app --smoke
```

## Build Indexes

Build the all-years metadata catalog:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.index_photos --source Y:\photo\
```

Export metadata for one indexed year:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.export_year_metadata --year 2009
```

Build local visual vectors for one year:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.build_image_vectors --year 2008
```

Build CLIP text-search vectors:

```powershell
$env:PYTHONPATH = ".\src"
$env:TRANSFORMERS_OFFLINE = "1"
$env:HF_HUB_OFFLINE = "1"
.\var\photo-index\.venv-clip-gpu\Scripts\python.exe -m find_my_photos.build_clip_vectors --year 2008 --batch-size 64 --device cuda
```

Search CLIP vectors from the command line:

```powershell
$env:PYTHONPATH = ".\src"
.\var\photo-index\.venv-clip-gpu\Scripts\python.exe -m find_my_photos.search_clip --db .\var\photo-index\photo_clip_2008.sqlite --device cuda --top 25 --query "man drinking beer" --query "man holding a beer bottle" --query "beer bottle in hand"
```

See `docs/DATABASE.md` for schema and current local index notes.
