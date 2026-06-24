# Technology Stack

Last reviewed: 2026-06-24

## Summary

- Primary stack: Python 3.11+ desktop app and CLI tools.
- Runtime model: local read-only photo indexing and search over SQLite metadata
  and vector databases under `var/photo-index/`.
- UI/search stack: Tkinter UI, local CLIP model through PyTorch and
  Transformers, image handling through Pillow, vector/math work through NumPy.
- Current confidence: high for manifest, README, runbook, docs, and source
  entry points; runtime index counts are local evidence from `docs/DATABASE.md`.

## Components

| Layer | Technology | Evidence | Notes |
| --- | --- | --- | --- |
| Runtime | Python `>=3.11` | `pyproject.toml` | Package name: `find-my-photos`. |
| Packaging/build backend | setuptools | `pyproject.toml` | Uses `setuptools.build_meta` and console scripts. |
| Desktop UI | Tkinter / ttk | `README.md`, `src/find_my_photos/app.py` | Local desktop search UI. |
| Storage | SQLite | `docs/DATABASE.md`, `src/find_my_photos/*.py` | Metadata, local visual vectors, and CLIP vector databases. |
| Image processing | Pillow | `pyproject.toml`, `index_photos.py`, `build_image_vectors.py`, `build_clip_vectors.py` | EXIF/thumbnail/image loading and preprocessing. |
| Vector/math processing | NumPy | `pyproject.toml`, vector/search modules | Local vector arrays and similarity scoring. |
| ML runtime | PyTorch | `pyproject.toml`, `build_clip_vectors.py`, `search_clip.py`, `app.py` | CUDA is used when available; local evidence mentions GTX 1060 with torch 2.6.0+cu124. |
| CLIP model interface | Transformers `CLIPModel` / `CLIPProcessor` | `pyproject.toml`, `build_clip_vectors.py`, `search_clip.py`, `app.py` | Uses local `clip-vit-base-patch32` model files. |
| Query interpretation | Resource file + Python module | `src/find_my_photos/query_interpreter.py`, `src/find_my_photos/visual_query_rules.json`, `pyproject.toml` | Structured visual query rules are package data. |
| Optional prompt translation | Local Codex app-server process | `docs/SEARCH_PIPELINE.md`, `src/find_my_photos/app.py` | Used to turn Cyrillic queries into English CLIP prompts; photo search remains local. |
| GI/project memory | General Instructions kit | `tools/project-memory/instruction-kit.json`, `AGENTS.md` | GI is installed. |

## Commands

| Purpose | Command | Evidence |
| --- | --- | --- |
| Install | `$env:PYTHONPATH = ".\src"; python -m pip install -e .` | `README.md`, `tools/AGENT_RUNBOOK.md` |
| Run desktop UI | `.\scripts\start_photo_search_app.ps1` | `README.md`, `tools/AGENT_RUNBOOK.md` |
| Run module directly | `$env:PYTHONPATH = ".\src"; python -m find_my_photos.app` | `README.md`, `pyproject.toml` |
| Smoke search | `$env:PYTHONPATH = ".\src"; python -m find_my_photos.app --smoke` | `README.md` |
| Compile check | `$env:PYTHONPATH = ".\src"; python -m compileall -q src` | `tools/AGENT_RUNBOOK.md` |
| Build all-years metadata | `$env:PYTHONPATH = ".\src"; python -m find_my_photos.index_photos --source Y:\photo\` | `README.md`, `tools/AGENT_RUNBOOK.md` |
| Export one year | `$env:PYTHONPATH = ".\src"; python -m find_my_photos.export_year_metadata --year 2009` | `README.md`, `pyproject.toml` |
| Build local visual vectors | `$env:PYTHONPATH = ".\src"; python -m find_my_photos.build_image_vectors --year 2008` | `README.md`, `docs/DATABASE.md` |
| Build CLIP vectors | `.\var\photo-index\.venv-clip-gpu\Scripts\python.exe -m find_my_photos.build_clip_vectors --year 2008 --batch-size 64 --device cuda` | `README.md`, `docs/DATABASE.md` |
| Search CLIP vectors | `.\var\photo-index\.venv-clip-gpu\Scripts\python.exe -m find_my_photos.search_clip --db .\var\photo-index\photo_clip_2008.sqlite --device cuda --top 25 --query "..."` | `README.md`, `pyproject.toml` |

## External Services

| Service | Role | Evidence | Boundary |
| --- | --- | --- | --- |
| Codex app-server | Optional Cyrillic query translation into short English CLIP prompts | `docs/SEARCH_PIPELINE.md`, `src/find_my_photos/app.py` | The LLM does not search photos or query SQLite vector databases; if translation fails, the app falls back to the original query. |
| Hugging Face model files | Local CLIP model source/runtime assets | `docs/DATABASE.md`, `README.md` | Runtime uses local `var/photo-index/models/clip-vit-base-patch32`; generated model files stay ignored under `var/photo-index/`. |

## Gaps

- No dedicated test suite is documented beyond compile checks and smoke checks.
- Local runtime databases, model files, reports, logs, and generated indexes are
  private/generated artifacts under ignored `var/photo-index/`.
