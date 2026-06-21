# Search Pipeline

This document describes the runtime pipeline used by the desktop photo-search
screen.

```mermaid
flowchart TD
  A["UI: user enters a query"] --> B["start_search(): read query, top, date filter, excluded path terms"]
  B --> C["Background worker thread"]
  C --> D["ClipSearchEngine.search()"]
  D --> E{"Contains Cyrillic?"}
  E -- "yes" --> F["Codex app-server: translate Russian query into English CLIP prompts"]
  E -- "no" --> G["Use the query as-is"]
  F --> H["JSON array of prompts"]
  G --> H
  H --> I["CLIP text encoder: get_text_features()"]
  I --> J["Normalize and average prompts into one query_vector"]
  J --> K["Load local photo_clip_*.sqlite databases"]
  K --> L["Read clip_image_vectors.vector as float32 image vectors"]
  L --> M["score = image_vector dot query_vector"]
  M --> N["Apply date and excluded-path filters"]
  N --> O["Sort by score descending and keep top N"]
  O --> P["UI renders previews, scores, paths, and translated prompts"]
```

## Key Point

The LLM does not search photos and does not query the vector database. It only
turns a Russian query into short English prompts that work better with CLIP.

After that, the search is local:

```text
Russian query
-> LLM translation to English CLIP prompts
-> CLIP text vector
-> local SQLite image vectors
-> dot-product scores
-> top results
```

## Runtime Steps

1. The Tkinter UI reads the query, `top`, date range, and excluded path terms.
2. A worker thread calls `ClipSearchEngine.search()` so the UI does not freeze.
3. If the query contains Cyrillic text, the app asks local `codex app-server` to
   return a JSON array of 1 to 5 short English CLIP prompts.
4. If translation fails, the app falls back to the original query and reports the
   translation error in the status line.
5. CLIP encodes the prompt list with `get_text_features()`.
6. Prompt vectors are normalized and averaged into one query vector.
7. The app loads local SQLite CLIP indexes from `var/photo-index/photo_clip_*.sqlite`.
8. Each stored image vector is compared with the query vector using dot product.
9. Date and excluded-path filters remove unwanted candidates.
10. Results are sorted by score and shown in the UI.

## Main Code Paths

- UI search start: `src/find_my_photos/app.py`, `PhotoSearchApp.start_search()`
- Worker thread: `src/find_my_photos/app.py`, `PhotoSearchApp._search_worker()`
- LLM prompt translation: `src/find_my_photos/app.py`, `CodexAppServerPromptTranslator`
- Search engine: `src/find_my_photos/app.py`, `ClipSearchEngine.search()`
- CLIP text vector: `src/find_my_photos/app.py`, `ClipSearchEngine.text_vector()`
- Image-vector DB schema/build: `src/find_my_photos/build_clip_vectors.py`

## UI Pipeline Status

While a search is running, the UI shows a compact live `Пайплайн:` status line:

```text
Запрос принят
-> LLM переводит / LLM не нужен
-> CLIP prompts готовы
-> Загружаю SQLite CLIP-индексы
-> CLIP считает text vector
-> Сравниваю query vector с image vectors
-> Сортирую top N
-> Готово
```
