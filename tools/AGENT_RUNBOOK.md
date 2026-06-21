# Agent Runbook

Every command should be copy-pasteable from the project root.

## Install

```powershell
$env:PYTHONPATH = ".\src"
python -m pip install -e .
```

## Run

```powershell
.\scripts\start_photo_search_app.ps1
```

## Test

```powershell
$env:PYTHONPATH = ".\src"
python -m compileall -q src
```

## Build

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.index_photos --source Y:\photo\
```

## Smoke Check

```powershell
$env:PYTHONPATH = ".\src"
$env:TRANSFORMERS_OFFLINE = "1"
$env:HF_HUB_OFFLINE = "1"
.\var\photo-index\.venv-clip-gpu\Scripts\python.exe -m find_my_photos.app --smoke --query "beer"
```

Expected result:

```text
The command prints the selected device, prompt list, searched image count, and
at least one ranked result. It must not write to Y:\photo.
```

## Logs

```powershell
Get-ChildItem .\var\photo-index\logs -ErrorAction SilentlyContinue
```

## Environment Notes

- Product code lives in `src/find_my_photos/`.
- Local generated runtime data lives in ignored `var/photo-index/`.
- `tools/` is reserved for agent/GI support files, not application runtime code.
