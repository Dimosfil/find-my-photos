#!/usr/bin/env python3
"""Local desktop UI for CLIP text-to-photo search."""

from __future__ import annotations

import argparse
import calendar
import ctypes
from functools import lru_cache
from collections import deque
import json
import os
import queue
import shutil
import sqlite3
import subprocess
import sys
import threading
import tkinter as tk
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

import numpy as np
import torch
from PIL import Image, ImageOps, ImageTk
from transformers import CLIPModel, CLIPProcessor

try:
    from .paths import DATA_DIR, DEFAULT_MODEL_PATH, PROJECT_ROOT
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    DATA_DIR = PROJECT_ROOT / "var" / "photo-index"
    DEFAULT_MODEL_PATH = DATA_DIR / "models" / "clip-vit-base-patch32"

DEFAULT_THUMB_SIZE = (210, 150)
ALL_YEARS_LABEL = "Все годы"
FILTER_MODE_YEAR = "year"
FILTER_MODE_CALENDAR = "calendar"
SERVICE_THUMBNAIL_DIRS = {".thumb", "thumb", "thumbs", "thumbnail", "thumbnails"}
SERVICE_THUMBNAIL_SUFFIXES = (".jpg.jpg", ".jpeg.jpg", ".png.jpg", ".gif.jpg")


@dataclass(frozen=True)
class PhotoRecord:
    entry_id: int
    year: int
    best_date: str
    best_date_value: date | None
    relative_path: str
    absolute_path: str
    name: str
    size_bytes: int | None
    vector: np.ndarray


@dataclass(frozen=True)
class SearchResult:
    score: float
    record: PhotoRecord


def tensor_from_features(value: object) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        return value
    pooler_output = getattr(value, "pooler_output", None)
    if isinstance(pooler_output, torch.Tensor):
        return pooler_output
    text_embeds = getattr(value, "text_embeds", None)
    if isinstance(text_embeds, torch.Tensor):
        return text_embeds
    raise TypeError(f"Unsupported CLIP text feature output: {type(value)!r}")


def has_cyrillic(text: str) -> bool:
    return any("а" <= char.lower() <= "я" or char.lower() == "ё" for char in text)


def normalize_query_text(query: str) -> str:
    return " ".join(query.strip().split())


def is_service_thumbnail_path(path: str) -> bool:
    normalized = path.replace("\\", "/").casefold()
    parts = [part for part in normalized.split("/") if part]
    if any(part in SERVICE_THUMBNAIL_DIRS for part in parts):
        return True
    return normalized.endswith(SERVICE_THUMBNAIL_SUFFIXES)


@lru_cache(maxsize=26)
def mapped_drive_unc(drive: str) -> str:
    if os.name != "nt":
        return ""
    buffer_size = ctypes.c_ulong(1024)
    buffer = ctypes.create_unicode_buffer(buffer_size.value)
    result = ctypes.windll.mpr.WNetGetConnectionW(  # type: ignore[attr-defined]
        drive,
        buffer,
        ctypes.byref(buffer_size),
    )
    if result != 0:
        return ""
    return buffer.value.rstrip("\\")


def mapped_drive_path(path: str) -> str:
    if os.name != "nt" or not path.startswith("\\\\"):
        return path
    normalized = path.replace("/", "\\")
    normalized_case = normalized.casefold()
    for code in range(ord("A"), ord("Z") + 1):
        drive = f"{chr(code)}:"
        unc = mapped_drive_unc(drive)
        if not unc:
            continue
        unc_case = unc.casefold()
        if normalized_case == unc_case or normalized_case.startswith(unc_case + "\\"):
            return drive + normalized[len(unc) :]
    return path


def display_path(path: str, max_length: int = 52) -> str:
    friendly = mapped_drive_path(path)
    text = friendly.replace("\\", "/")
    if len(text) <= max_length:
        return text
    if len(text) >= 2 and text[1] == ":":
        return text[:3] + "..." + text[-(max_length - 6) :]
    return "..." + text[-(max_length - 3) :]


def resolve_codex_command() -> str:
    configured = os.environ.get("CODEX_COMMAND")
    if configured:
        return configured

    user_bin = Path.home() / ".codex" / "bin"
    if os.name == "nt":
        for name in ("codex.cmd", "codex.exe", "codex"):
            candidate = user_bin / name
            if candidate.exists():
                return str(candidate)
        cmd = shutil.which("codex.cmd")
        if cmd:
            return cmd

    for name in ("codex", "codex.cmd", "codex.exe"):
        candidate = user_bin / name
        if candidate.exists():
            return str(candidate)
    return shutil.which("codex") or "codex"


class CodexAppServerPromptTranslator:
    def __init__(
        self,
        root: Path,
        request_timeout_seconds: float = 30,
        turn_timeout_seconds: float = 90,
    ) -> None:
        self.root = root.resolve()
        self.request_timeout_seconds = request_timeout_seconds
        self.turn_timeout_seconds = turn_timeout_seconds
        self.cache: dict[str, list[str]] = {}

    def translate(self, query: str) -> list[str]:
        text = normalize_query_text(query)
        if not text:
            return []
        if not has_cyrillic(text):
            return [text]
        cached = self.cache.get(text)
        if cached is not None:
            return cached

        prompts = self._translate_with_codex(text)
        self.cache[text] = prompts
        return prompts

    def _translate_with_codex(self, text: str) -> list[str]:
        with _CodexAppServerSession(
            self.root,
            request_timeout_seconds=self.request_timeout_seconds,
            turn_timeout_seconds=self.turn_timeout_seconds,
        ) as server:
            thread_id = server.start_thread()
            raw = server.run_turn(thread_id, self._translation_prompt(text))
        prompts = self._parse_prompts(raw)
        if not prompts:
            raise RuntimeError("Codex app-server returned no CLIP prompts.")
        return prompts

    def _translation_prompt(self, text: str) -> str:
        return (
            "Translate a Russian photo-search query into English prompts for CLIP text-to-image search.\n"
            "Return only a JSON array of 1 to 5 short English strings.\n"
            "Do not add Markdown, labels, explanations, or code fences.\n"
            "Keep visual nouns and attributes useful for finding photos. Do not identify private people.\n\n"
            f"Query: {text}"
        )

    def _parse_prompts(self, raw: str) -> list[str]:
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        payload: Any
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("[")
            end = text.rfind("]")
            if start == -1 or end <= start:
                return []
            try:
                payload = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return []

        if isinstance(payload, dict):
            payload = payload.get("prompts")
        if not isinstance(payload, list):
            return []

        prompts: list[str] = []
        for value in payload:
            prompt = normalize_query_text(str(value))
            if prompt and prompt not in prompts:
                prompts.append(prompt)
            if len(prompts) >= 5:
                break
        return prompts


class _CodexAppServerSession:
    def __init__(
        self,
        root: Path,
        request_timeout_seconds: float,
        turn_timeout_seconds: float,
    ) -> None:
        self.root = root
        self.request_timeout_seconds = request_timeout_seconds
        self.turn_timeout_seconds = turn_timeout_seconds
        self.proc: subprocess.Popen[str] | None = None
        self.next_id = 1
        self.stdout_lines: queue.Queue[str] = queue.Queue()
        self.stderr_lines: deque[str] = deque(maxlen=40)

    def __enter__(self) -> "_CodexAppServerSession":
        creationflags = 0
        startupinfo = None
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        self.proc = subprocess.Popen(
            [resolve_codex_command(), "app-server"],
            cwd=str(self.root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            creationflags=creationflags,
            startupinfo=startupinfo,
        )
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "myphotos_clip_prompt_translator",
                    "title": "MyPhotos CLIP Prompt Translator",
                    "version": "0.1.0",
                },
                "capabilities": {
                    "experimentalApi": True,
                    "requestAttestation": False,
                    "optOutNotificationMethods": [
                        "command/exec/outputDelta",
                        "item/plan/delta",
                        "item/fileChange/outputDelta",
                        "item/reasoning/summaryTextDelta",
                        "item/reasoning/textDelta",
                    ],
                },
            },
        )
        self.notify("initialized", {})
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def _read_stdout(self) -> None:
        if not self.proc or not self.proc.stdout:
            return
        for line in self.proc.stdout:
            self.stdout_lines.put(line)

    def _read_stderr(self) -> None:
        if not self.proc or not self.proc.stderr:
            return
        for line in self.proc.stderr:
            self.stderr_lines.append(line.rstrip())

    def send(self, message: dict[str, Any]) -> None:
        if not self.proc or not self.proc.stdin:
            raise RuntimeError("Codex app-server is not running.")
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.send({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self.send({"method": method, "id": request_id, "params": params})
        return self.wait_for_response(request_id)

    def read_message(self, timeout_seconds: float, context: str) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out after {timeout_seconds:.0f}s while waiting for {context}.")
            try:
                line = self.stdout_lines.get(timeout=min(0.25, remaining))
            except queue.Empty:
                if self.proc and self.proc.poll() is not None:
                    stderr = "\n".join(self.stderr_lines)
                    detail = f" Stderr: {stderr}" if stderr else ""
                    raise RuntimeError(f"Codex app-server exited while waiting for {context}.{detail}")
                continue
            return json.loads(line)

    def wait_for_response(self, request_id: int) -> dict[str, Any]:
        while True:
            message = self.read_message(self.request_timeout_seconds, f"response {request_id}")
            if "method" in message:
                continue
            if message.get("id") == request_id:
                if "error" in message:
                    raise RuntimeError(f"Codex request failed: {message['error']}")
                return message["result"]

    def start_thread(self) -> str:
        result = self.request(
            "thread/start",
            {
                "model": None,
                "modelProvider": None,
                "cwd": str(self.root),
                "runtimeWorkspaceRoots": [str(self.root)],
                "approvalPolicy": "on-request",
                "approvalsReviewer": "user",
                "sandbox": "read-only",
                "permissions": None,
                "config": None,
                "serviceName": None,
                "baseInstructions": None,
                "developerInstructions": (
                    "You are a terse translation helper for a local photo search UI. "
                    "Return exactly the requested JSON and do not call tools."
                ),
                "personality": None,
                "ephemeral": True,
                "sessionStartSource": None,
                "threadSource": None,
                "environments": None,
                "dynamicTools": None,
                "selectedCapabilityRoots": None,
                "mockExperimentalField": None,
            },
        )
        return str(result["thread"]["id"])

    def run_turn(self, thread_id: str, prompt: str) -> str:
        result = self.request(
            "turn/start",
            {
                "threadId": thread_id,
                "clientUserMessageId": None,
                "input": [{"type": "text", "text": prompt, "text_elements": []}],
                "responsesapiClientMetadata": None,
                "additionalContext": None,
                "environments": None,
                "cwd": str(self.root),
                "runtimeWorkspaceRoots": [str(self.root)],
                "approvalPolicy": "on-request",
                "approvalsReviewer": "user",
                "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
                "permissions": None,
                "model": None,
                "effort": "medium",
                "summary": None,
                "personality": None,
                "outputSchema": None,
                "collaborationMode": None,
            },
        )
        return self.collect_final_response(result.get("turn", {}).get("id"))

    def collect_final_response(self, turn_id: str | None) -> str:
        chunks: list[str] = []
        final_text = ""
        while True:
            message = self.read_message(self.turn_timeout_seconds, "turn completion")
            method = message.get("method")
            params = message.get("params", {})
            if method == "item/agentMessage/delta":
                delta = params.get("delta") or params.get("text") or ""
                if isinstance(delta, str):
                    chunks.append(delta)
            if method == "item/completed":
                item = params.get("item", {})
                if item.get("type") == "agentMessage":
                    text = item.get("text", "")
                    if isinstance(text, str) and text:
                        final_text = text
                    for part in item.get("content", []):
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            final_text += part["text"]
            if method == "turn/completed":
                if not turn_id or params.get("turn", {}).get("id") == turn_id:
                    turn = params.get("turn", {})
                    if turn.get("status") == "failed":
                        error = turn.get("error", {})
                        message = error.get("message") if isinstance(error, dict) else ""
                        raise RuntimeError(f"Codex app-server turn failed: {message}")
                    return (final_text or "".join(chunks)).strip()


def expand_query(
    query: str,
    translator: CodexAppServerPromptTranslator | None = None,
) -> list[str]:
    text = " ".join(query.strip().split())
    if not text:
        return []

    variants = translator.translate(text) if translator and has_cyrillic(text) else [text]
    deduped: list[str] = []
    for variant in variants:
        if variant and variant not in deduped:
            deduped.append(variant)
    return deduped


def parse_record_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_date_input(value: str) -> date | None:
    text = value.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError("Use YYYY-MM-DD or DD.MM.YYYY")


class ClipSearchEngine:
    def __init__(
        self,
        base_dir: Path = DATA_DIR,
        model_path: Path = DEFAULT_MODEL_PATH,
        device_name: str = "auto",
    ) -> None:
        self.base_dir = base_dir
        self.model_path = model_path
        self.device = self._resolve_device(device_name)
        self.records: list[PhotoRecord] = []
        self.model: CLIPModel | None = None
        self.processor: CLIPProcessor | None = None
        self._records_loaded = False
        self.filtered_thumbnail_count = 0
        self.prompt_translator = CodexAppServerPromptTranslator(PROJECT_ROOT)
        self.last_prompt_translation_error = ""

    def _resolve_device(self, value: str) -> torch.device:
        if value == "auto":
            return torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if value == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but torch.cuda.is_available() is false")
        return torch.device(value)

    def available_years(self) -> list[int]:
        metadata_years = self._metadata_years()
        if metadata_years:
            return metadata_years

        years = set()
        for path in sorted(self.base_dir.glob("photo_clip_*.sqlite")):
            try:
                years.add(int(path.stem.rsplit("_", 1)[-1]))
            except ValueError:
                continue
        return sorted(years)

    def _metadata_years(self) -> list[int]:
        years: set[int] = set()
        paths = [self.base_dir / "photo_metadata.sqlite"]
        paths.extend(sorted(self.base_dir.glob("photo_metadata_*.sqlite")))
        for path in paths:
            if not path.exists():
                continue
            try:
                conn = sqlite3.connect(path)
                rows = conn.execute(
                    """
                    SELECT DISTINCT year
                    FROM entries
                    WHERE year IS NOT NULL
                    ORDER BY year
                    """
                ).fetchall()
            except sqlite3.Error:
                continue
            finally:
                try:
                    conn.close()
                except UnboundLocalError:
                    pass
            for (year_value,) in rows:
                try:
                    years.add(int(year_value))
                except (TypeError, ValueError):
                    continue
        return sorted(years)

    def load_records(self) -> None:
        if self._records_loaded:
            return
        records: list[PhotoRecord] = []
        filtered_thumbnail_count = 0
        for db_path in sorted(self.base_dir.glob("photo_clip_*.sqlite")):
            fallback_year = int(db_path.stem.rsplit("_", 1)[-1])
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT entry_id, relative_path, absolute_path, name, size_bytes,
                           best_date, year, vector
                    FROM clip_image_vectors
                    """
                ).fetchall()
            finally:
                conn.close()
            for row in rows:
                relative_path = str(row["relative_path"] or "")
                absolute_path = str(row["absolute_path"] or "")
                if is_service_thumbnail_path(relative_path) or is_service_thumbnail_path(
                    absolute_path
                ):
                    filtered_thumbnail_count += 1
                    continue
                records.append(
                    PhotoRecord(
                        entry_id=int(row["entry_id"]),
                        year=int(row["year"] or fallback_year),
                        best_date=str(row["best_date"] or ""),
                        best_date_value=parse_record_date(str(row["best_date"] or "")),
                        relative_path=relative_path,
                        absolute_path=absolute_path,
                        name=str(row["name"] or ""),
                        size_bytes=row["size_bytes"],
                        vector=np.frombuffer(row["vector"], dtype=np.float32),
                    )
                )
        self.records = records
        self.filtered_thumbnail_count = filtered_thumbnail_count
        self._records_loaded = True

    def load_model(self) -> None:
        if self.model is not None and self.processor is not None:
            return
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        torch.set_grad_enabled(False)
        model = CLIPModel.from_pretrained(self.model_path, local_files_only=True)
        processor = CLIPProcessor.from_pretrained(self.model_path, local_files_only=True)
        model.to(self.device)
        model.eval()
        self.model = model
        self.processor = processor

    def text_vector(self, prompts: list[str]) -> np.ndarray:
        self.load_model()
        assert self.model is not None
        assert self.processor is not None
        inputs = self.processor(text=prompts, return_tensors="pt", padding=True)
        moved = {
            key: value.to(self.device) if isinstance(value, torch.Tensor) else value
            for key, value in inputs.items()
        }
        with torch.no_grad():
            features = tensor_from_features(self.model.get_text_features(**moved))
            features = features / features.norm(dim=-1, keepdim=True)
            averaged = features.mean(dim=0, keepdim=True)
            averaged = averaged / averaged.norm(dim=-1, keepdim=True)
        return averaged.detach().cpu().numpy().astype(np.float32)[0]

    def search(
        self,
        query: str,
        top: int,
        date_from: date | None,
        date_to: date | None,
        exclude_terms: list[str],
        progress: Callable[[str], None] | None = None,
    ) -> tuple[list[str], list[SearchResult], int]:
        def report(message: str) -> None:
            if progress is not None:
                progress(message)

        self.last_prompt_translation_error = ""
        report("1/6 Запрос принят: проверяю язык и готовлю CLIP prompts")
        try:
            if has_cyrillic(query):
                report("2/6 LLM переводит русский запрос в короткие English CLIP prompts")
            else:
                report("2/6 LLM не нужен: запрос уже можно отдать в CLIP")
            prompts = expand_query(query, self.prompt_translator)
        except Exception as exc:
            self.last_prompt_translation_error = f"{type(exc).__name__}: {exc}"
            prompts = [normalize_query_text(query)]
            report("2/6 Перевод не сработал: ищу по исходному запросу")
        else:
            report(f"2/6 CLIP prompts готовы: {' | '.join(prompts)}")
        if not prompts:
            report("Остановлено: пустой запрос")
            return [], [], 0

        report("3/6 Загружаю SQLite CLIP-индексы фотографий")
        self.load_records()
        report(f"3/6 Загружено векторов фотографий: {len(self.records)}")
        report("4/6 CLIP считает text vector для запроса")
        query_vector = self.text_vector(prompts)
        report(f"4/6 Text vector готов: {query_vector.shape[0]} измерений")
        excludes = [term.casefold() for term in exclude_terms if term.strip()]
        scored: list[SearchResult] = []
        searched = 0

        report("5/6 Сравниваю query vector с image vectors и применяю фильтры")
        for record in self.records:
            if date_from is not None and (
                record.best_date_value is None or record.best_date_value < date_from
            ):
                continue
            if date_to is not None and (
                record.best_date_value is None or record.best_date_value > date_to
            ):
                continue
            haystack = (record.relative_path + "\n" + record.absolute_path).casefold()
            if any(term in haystack for term in excludes):
                continue
            searched += 1
            score = float(record.vector @ query_vector)
            scored.append(SearchResult(score=score, record=record))

        report(f"5/6 Сравнение завершено: проверено {searched} кандидатов")
        report(f"6/6 Сортирую результаты и беру top {top}")
        scored.sort(key=lambda item: item.score, reverse=True)
        report(f"Готово: найдено {min(len(scored), top)} из {searched}")
        return prompts, scored[:top], searched


def make_thumbnail(path: str, size: tuple[int, int]) -> ImageTk.PhotoImage:
    image = make_thumbnail_image(path, size)
    return ImageTk.PhotoImage(image)


def make_thumbnail_image(path: str, size: tuple[int, int]) -> Image.Image:
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", size, (245, 245, 245))
        x = (size[0] - image.width) // 2
        y = (size[1] - image.height) // 2
        canvas.paste(image, (x, y))
    return canvas


def open_containing_folder(path: str) -> None:
    folder = str(Path(path).parent)
    try:
        os.startfile(folder)  # type: ignore[attr-defined]
    except OSError:
        subprocess.Popen(f'explorer.exe "{folder}"')


def open_original_file(path: str) -> None:
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
        return

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, path])


def reveal_file(path: str) -> None:
    if path.startswith("\\\\"):
        open_containing_folder(path)
        return

    # Explorer is picky about /select with spaces and UNC paths; the comma and
    # quoted filename must reach it as one command-line expression.
    safe_path = path.replace('"', '\\"')
    subprocess.Popen(f'explorer.exe /select,"{safe_path}"')


class CalendarPopup(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Widget,
        initial_date: date,
        on_select: Callable[[date], None],
    ) -> None:
        super().__init__(parent)
        self.on_select = on_select
        self.display_year = initial_date.year
        self.display_month = initial_date.month

        self.title("Calendar")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        header = ttk.Frame(self, padding=(8, 8, 8, 2))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Button(header, text="<", width=3, command=lambda: self._shift_month(-1)).grid(
            row=0, column=0, sticky="w"
        )
        self.month_label = ttk.Label(header, anchor="center", width=18)
        self.month_label.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(header, text=">", width=3, command=lambda: self._shift_month(1)).grid(
            row=0, column=2, sticky="e"
        )

        self.days_frame = ttk.Frame(self, padding=(8, 2, 8, 8))
        self.days_frame.grid(row=1, column=0, sticky="nsew")
        self.bind("<Escape>", lambda _event: self.destroy())
        self._render_month()
        self.update_idletasks()
        self.geometry(f"+{parent.winfo_rootx()}+{parent.winfo_rooty() + parent.winfo_height()}")

    def _shift_month(self, delta: int) -> None:
        month = self.display_month + delta
        year = self.display_year
        if month < 1:
            month = 12
            year -= 1
        elif month > 12:
            month = 1
            year += 1
        self.display_year = year
        self.display_month = month
        self._render_month()

    def _render_month(self) -> None:
        for child in self.days_frame.winfo_children():
            child.destroy()

        self.month_label.configure(
            text=f"{calendar.month_name[self.display_month]} {self.display_year}"
        )
        for column, label in enumerate(("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")):
            ttk.Label(self.days_frame, text=label, anchor="center", width=4).grid(
                row=0, column=column, padx=1, pady=1
            )

        month_dates = calendar.Calendar(firstweekday=0).monthdatescalendar(
            self.display_year,
            self.display_month,
        )
        for row_index, week in enumerate(month_dates, start=1):
            for column, day_value in enumerate(week):
                state = "normal" if day_value.month == self.display_month else "disabled"
                ttk.Button(
                    self.days_frame,
                    text=str(day_value.day),
                    width=4,
                    state=state,
                    command=lambda selected=day_value: self._select(selected),
                ).grid(row=row_index, column=column, padx=1, pady=1)

    def _select(self, selected: date) -> None:
        self.on_select(selected)
        self.destroy()


class PhotoSearchApp(ttk.Frame):
    def __init__(self, root: tk.Tk, engine: ClipSearchEngine) -> None:
        super().__init__(root, padding=10)
        self.root = root
        self.engine = engine
        self.result_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.thumbnail_refs: list[ImageTk.PhotoImage] = []
        self.thumbnail_executor = ThreadPoolExecutor(max_workers=6)
        self.search_generation = 0
        self.context_result: SearchResult | None = None
        self.available_years = self.engine.available_years()
        self.filter_mode_var = tk.StringVar(value=FILTER_MODE_YEAR)
        self.year_var = tk.StringVar(value=ALL_YEARS_LABEL)
        self.translated_prompt_var = tk.StringVar(value="Перевод: -")
        self.pipeline_var = tk.StringVar(value="Пайплайн: готов")
        if self.available_years:
            default_from = date(min(self.available_years), 1, 1)
            default_to = date(max(self.available_years), 12, 31)
        else:
            default_from = date.today()
            default_to = date.today()
        self.date_from_var = tk.StringVar(value=default_from.isoformat())
        self.date_to_var = tk.StringVar(value=default_to.isoformat())

        self.root.title("MyPhotos CLIP Search")
        self.root.geometry("1280x820")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)

        self._build_controls()
        self._build_results()
        self._build_context_menu()
        self.after(100, self._poll_queue)

    def _build_controls(self) -> None:
        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Запрос").grid(row=0, column=0, sticky="w")
        self.query_var = tk.StringVar(value="парень с длинными волосами пьет пиво голый торс в штанах")
        entry = ttk.Entry(top, textvariable=self.query_var)
        entry.grid(row=0, column=1, sticky="ew", padx=(8, 8))
        entry.bind("<Return>", lambda _event: self.start_search())

        self.search_button = ttk.Button(top, text="Искать", command=self.start_search)
        self.search_button.grid(row=0, column=2, sticky="e")

        ttk.Label(top, text="Перевод").grid(row=1, column=0, sticky="nw", pady=(5, 0))
        ttk.Label(
            top,
            textvariable=self.translated_prompt_var,
            wraplength=980,
            justify="left",
        ).grid(row=1, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=(5, 0))

        opts = ttk.Frame(self)
        opts.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        opts.columnconfigure(10, weight=1)

        ttk.Label(opts, text="Top").grid(row=0, column=0, sticky="w")
        self.top_var = tk.IntVar(value=60)
        ttk.Spinbox(opts, from_=5, to=200, increment=5, width=6, textvariable=self.top_var).grid(
            row=0, column=1, sticky="w", padx=(6, 16)
        )

        ttk.Label(opts, text="Фильтр").grid(row=0, column=2, sticky="w")
        ttk.Radiobutton(
            opts,
            text="Год",
            value=FILTER_MODE_YEAR,
            variable=self.filter_mode_var,
            command=self.update_filter_controls,
        ).grid(row=0, column=3, sticky="w", padx=(8, 3))
        year_values = [ALL_YEARS_LABEL] + [str(year) for year in self.available_years]
        self.year_combo = ttk.Combobox(
            opts,
            textvariable=self.year_var,
            values=year_values,
            width=12,
            state="readonly",
        )
        self.year_combo.grid(row=0, column=4, sticky="w", padx=(0, 14))

        ttk.Radiobutton(
            opts,
            text="Календарь",
            value=FILTER_MODE_CALENDAR,
            variable=self.filter_mode_var,
            command=self.update_filter_controls,
        ).grid(row=0, column=5, sticky="w", padx=(0, 3))
        ttk.Label(opts, text="от").grid(row=0, column=6, sticky="w", padx=(8, 3))
        self.date_from_entry = ttk.Entry(opts, textvariable=self.date_from_var, width=12)
        self.date_from_entry.grid(row=0, column=7, sticky="w")
        self.date_from_button = ttk.Button(
            opts,
            text="...",
            width=3,
            command=lambda: self.open_calendar(self.date_from_var, self.date_from_entry),
        )
        self.date_from_button.grid(row=0, column=8, sticky="w", padx=(3, 10))

        ttk.Label(opts, text="до").grid(row=0, column=9, sticky="w", padx=(0, 3))
        self.date_to_entry = ttk.Entry(opts, textvariable=self.date_to_var, width=12)
        self.date_to_entry.grid(row=0, column=10, sticky="w")
        self.date_to_button = ttk.Button(
            opts,
            text="...",
            width=3,
            command=lambda: self.open_calendar(self.date_to_var, self.date_to_entry),
        )
        self.date_to_button.grid(row=0, column=11, sticky="w", padx=(3, 16))

        ttk.Label(opts, text="Исключить путь содержит").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.exclude_var = tk.StringVar(value="Воронежские-найди знакомую")
        ttk.Entry(opts, textvariable=self.exclude_var, width=34).grid(
            row=1, column=1, columnspan=4, sticky="w", padx=(6, 0), pady=(8, 0)
        )
        self.update_filter_controls()

        ttk.Label(self, textvariable=self.pipeline_var).grid(row=2, column=0, sticky="w", pady=(0, 2))
        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(self, textvariable=self.status_var).grid(row=3, column=0, sticky="w", pady=(0, 6))

    def _build_results(self) -> None:
        outer = ttk.Frame(self)
        outer.grid(row=4, column=0, sticky="nsew")
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(outer, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.results_frame = ttk.Frame(self.canvas)
        self.results_frame.bind(
            "<Configure>",
            lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas_window = self.canvas.create_window((0, 0), window=self.results_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.bind("<Configure>", self._resize_canvas_window)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _build_context_menu(self) -> None:
        self.menu = tk.Menu(self.root, tearoff=False)
        self.menu.add_command(label="Открыть оригинал", command=self.open_original_for_context)
        self.menu.add_separator()
        self.menu.add_command(label="Открыть папку", command=self.open_folder_for_context)
        self.menu.add_command(label="Показать файл в папке", command=self.reveal_context_file)
        self.menu.add_separator()
        self.menu.add_command(label="Скопировать путь", command=self.copy_context_path)

    def _resize_canvas_window(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self.canvas_window, width=event.width)

    def _on_mousewheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def open_calendar(self, variable: tk.StringVar, anchor: tk.Widget) -> None:
        try:
            initial = parse_date_input(variable.get()) or date.today()
        except ValueError:
            initial = date.today()
        CalendarPopup(anchor, initial, lambda selected: variable.set(selected.isoformat()))

    def update_filter_controls(self) -> None:
        calendar_enabled = self.filter_mode_var.get() == FILTER_MODE_CALENDAR
        date_state = "normal" if calendar_enabled else "disabled"
        year_state = "disabled" if calendar_enabled else "readonly"
        self.year_combo.configure(state=year_state)
        self.date_from_entry.configure(state=date_state)
        self.date_to_entry.configure(state=date_state)
        self.date_from_button.configure(state=date_state)
        self.date_to_button.configure(state=date_state)

    def selected_filter_range(self) -> tuple[date | None, date | None]:
        if self.filter_mode_var.get() == FILTER_MODE_YEAR:
            selected_year = self.year_var.get()
            if selected_year == ALL_YEARS_LABEL or not selected_year:
                return None, None
            try:
                year = int(selected_year)
            except ValueError as exc:
                raise ValueError("Выберите год из списка") from exc
            return date(year, 1, 1), date(year, 12, 31)
        return self.selected_date_range()

    def selected_date_range(self) -> tuple[date | None, date | None]:
        date_from = parse_date_input(self.date_from_var.get())
        date_to = parse_date_input(self.date_to_var.get())
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValueError("Дата от не может быть позже даты до")
        return date_from, date_to

    def exclude_terms(self) -> list[str]:
        return [term.strip() for term in self.exclude_var.get().split(";") if term.strip()]

    def start_search(self) -> None:
        query = self.query_var.get().strip()
        if not query:
            messagebox.showinfo("MyPhotos", "Введите запрос.")
            return
        try:
            date_from, date_to = self.selected_filter_range()
        except ValueError as exc:
            messagebox.showinfo("MyPhotos", f"Некорректный фильтр дат: {exc}")
            return
        self.search_generation += 1
        self.search_button.configure(state="disabled")
        self.status_var.set("Загружаю CLIP/индексы и ищу...")
        self.translated_prompt_var.set("Перевод: ...")
        self.pipeline_var.set("Пайплайн: 1/6 Запрос принят")
        self.clear_results()
        thread = threading.Thread(
            target=self._search_worker,
            args=(
                self.search_generation,
                query,
                int(self.top_var.get()),
                date_from,
                date_to,
                self.exclude_terms(),
            ),
            daemon=True,
        )
        thread.start()

    def _search_worker(
        self,
        generation: int,
        query: str,
        top: int,
        date_from: date | None,
        date_to: date | None,
        excludes: list[str],
    ) -> None:
        try:
            prompts, results, searched = self.engine.search(
                query,
                top,
                date_from,
                date_to,
                excludes,
                progress=lambda message: self.result_queue.put(
                    ("pipeline", (generation, message))
                ),
            )
            self.result_queue.put(("results", (generation, prompts, results, searched)))
        except Exception as exc:
            self.result_queue.put(("error", (generation, exc)))

    def _poll_queue(self) -> None:
        try:
            kind, payload = self.result_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_queue)
            return

        if kind == "error":
            generation, exc = payload
            if generation != self.search_generation:
                self.after(100, self._poll_queue)
                return
            self.search_button.configure(state="normal")
            self.pipeline_var.set("Пайплайн: ошибка")
            self.status_var.set("Ошибка")
            messagebox.showerror("MyPhotos", str(exc))
        elif kind == "pipeline":
            generation, message = payload
            if generation == self.search_generation:
                self.pipeline_var.set(f"Пайплайн: {message}")
        elif kind == "results":
            generation, prompts, results, searched = payload
            if generation != self.search_generation:
                self.after(100, self._poll_queue)
                return
            self.render_results(prompts, results, searched)
            self.search_button.configure(state="normal")
        elif kind == "thumbnail":
            generation, label, image, error = payload
            if generation == self.search_generation and label.winfo_exists():
                if image is not None:
                    photo = ImageTk.PhotoImage(image)
                    self.thumbnail_refs.append(photo)
                    label.configure(image=photo, text="")
                elif error:
                    label.configure(text=error)
        self.after(100, self._poll_queue)

    def clear_results(self) -> None:
        for child in self.results_frame.winfo_children():
            child.destroy()
        self.thumbnail_refs.clear()

    def render_results(
        self,
        prompts: list[str],
        results: list[SearchResult],
        searched: int,
    ) -> None:
        self.clear_results()
        status = f"Найдено кандидатов: {len(results)} из {searched}. CLIP prompts: {' | '.join(prompts)}"
        if self.engine.filtered_thumbnail_count:
            status += f". Скрыто служебных превью: {self.engine.filtered_thumbnail_count}"
        if self.engine.last_prompt_translation_error:
            status += f". Перевод через Codex app-server не сработал: {self.engine.last_prompt_translation_error}"
        self.status_var.set(status)
        self.translated_prompt_var.set(f"Перевод: {' | '.join(prompts)}")
        if not results:
            ttk.Label(self.results_frame, text="Нет результатов").grid(row=0, column=0, sticky="w")
            return

        columns = 4
        for index, result in enumerate(results, start=1):
            row = (index - 1) // columns
            column = (index - 1) % columns
            card = ttk.Frame(self.results_frame, padding=6, relief="ridge")
            card.grid(row=row, column=column, sticky="nsew", padx=5, pady=5)
            self.results_frame.columnconfigure(column, weight=1)
            self._render_card(card, index, result)

    def _render_card(self, card: ttk.Frame, index: int, result: SearchResult) -> None:
        record = result.record
        image_label = ttk.Label(card, text="Загрузка превью...", width=28, anchor="center")
        image_label.configure(cursor="hand2")
        image_label.grid(row=0, column=0, sticky="nsew")
        self._start_thumbnail_worker(image_label, record.absolute_path, self.search_generation)

        ttk.Label(card, text=f"#{index}  {record.year}  score={result.score:.3f}").grid(
            row=1, column=0, sticky="w", pady=(6, 0)
        )
        ttk.Label(card, text=record.best_date).grid(row=2, column=0, sticky="w")
        path_text = display_path(record.absolute_path)
        ttk.Label(card, text=path_text, wraplength=DEFAULT_THUMB_SIZE[0]).grid(
            row=3, column=0, sticky="w"
        )

        for widget in (card, image_label):
            widget.bind("<Button-3>", lambda event, res=result: self.show_context_menu(event, res))
        image_label.bind("<Button-1>", lambda _event, res=result: self.open_result_original(res))
        card.bind("<Double-Button-1>", lambda _event, res=result: reveal_file(res.record.absolute_path))

    def _start_thumbnail_worker(self, label: ttk.Label, path: str, generation: int) -> None:
        self.thumbnail_executor.submit(
            self._thumbnail_worker,
            label,
            path,
            generation,
        )

    def _thumbnail_worker(self, label: ttk.Label, path: str, generation: int) -> None:
        try:
            image = make_thumbnail_image(path, DEFAULT_THUMB_SIZE)
            self.result_queue.put(("thumbnail", (generation, label, image, None)))
        except Exception as exc:
            message = f"thumbnail error\n{type(exc).__name__}"
            self.result_queue.put(("thumbnail", (generation, label, None, message)))

    def show_context_menu(self, event: tk.Event, result: SearchResult) -> None:
        self.context_result = result
        self.menu.tk_popup(event.x_root, event.y_root)

    def open_result_original(self, result: SearchResult) -> None:
        try:
            open_original_file(result.record.absolute_path)
        except OSError as exc:
            messagebox.showerror("MyPhotos", f"Не удалось открыть оригинал:\n{exc}")

    def open_original_for_context(self) -> None:
        if self.context_result is not None:
            self.open_result_original(self.context_result)

    def open_folder_for_context(self) -> None:
        if self.context_result is not None:
            open_containing_folder(self.context_result.record.absolute_path)

    def reveal_context_file(self) -> None:
        if self.context_result is not None:
            reveal_file(self.context_result.record.absolute_path)

    def copy_context_path(self) -> None:
        if self.context_result is None:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(mapped_drive_path(self.context_result.record.absolute_path))
        self.status_var.set("Путь скопирован")

    def close(self) -> None:
        self.thumbnail_executor.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def run_smoke(query: str) -> int:
    engine = ClipSearchEngine()
    prompts, results, searched = engine.search(
        query=query,
        top=3,
        date_from=None,
        date_to=None,
        exclude_terms=["Воронежские-найди знакомую"],
    )
    print(f"device={engine.device}")
    print(f"prompts={prompts}")
    print(f"searched={searched}")
    for index, result in enumerate(results, start=1):
        print(
            f"{index}. score={result.score:.6f} "
            f"year={result.record.year} path={result.record.absolute_path}"
        )
    return 0 if results else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch the local MyPhotos CLIP search UI.")
    parser.add_argument("--smoke", action="store_true", help="Run a non-GUI smoke search.")
    parser.add_argument(
        "--query",
        default="парень с длинными волосами пьет пиво голый торс в штанах",
        help="Smoke-test query.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.smoke:
        return run_smoke(args.query)

    root = tk.Tk()
    engine = ClipSearchEngine()
    PhotoSearchApp(root, engine)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
