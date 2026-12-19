"""Gestión de descargas desde Nexus Mods — abre URLs para autorización del usuario."""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path

from .config import PackManifest, SourceArchive
from .hasher import sha256_file


class DownloadTracker:
    """Rastrea el estado de las descargas."""

    def __init__(self, tracker_path: Path):
        self._path = tracker_path
        self._state: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if self._path.is_file():
            with open(self._path, "r", encoding="utf-8") as f:
                self._state = json.load(f)

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._state, f, indent=2, ensure_ascii=False)
        tmp.replace(self._path)

    def _key(self, source: SourceArchive) -> str:
        return f"{source.nexus_mod_id}_{source.nexus_file_id}"

    def mark_verified(self, source: SourceArchive, path: Path) -> None:
        self._state[self._key(source)] = {
            "status": "verified",
            "path": str(path),
            "sha256": source.archive_sha256.upper(),
        }
        self.save()

    def mark_pending(self, source: SourceArchive) -> None:
        k = self._key(source)
        if k not in self._state or self._state[k].get("status") != "verified":
            self._state[k] = {"status": "pending"}
            self.save()

    def is_verified(self, source: SourceArchive) -> bool:
        entry = self._state.get(self._key(source))
        return entry is not None and entry.get("status") == "verified"

    def verified_path(self, source: SourceArchive) -> Path | None:
        entry = self._state.get(self._key(source))
        if entry and entry.get("status") == "verified":
            p = Path(entry["path"])
            if p.is_file():
                return p
        return None

    def missing_sources(self, manifest: PackManifest) -> list[SourceArchive]:
        return [s for s in manifest.sources if not self.is_verified(s)]


def open_nexus_page(source: SourceArchive) -> None:
    webbrowser.open(source.nexus_url)


def watch_download_folder(
    folder: Path,
    source: SourceArchive,
    *,
    accept_by_name: bool = False,
    deep_scan: bool = False,
) -> Path | None:
    """Busca el archivo esperado en la carpeta de descargas.

    Comprueba primero por nombre exacto (rapido). Solo recorre toda la
    carpeta calculando hashes si deep_scan=True.
    """
    candidate = folder / source.archive
    if candidate.is_file():
        try:
            size = candidate.stat().st_size
        except OSError:
            size = 0
        if size > 0 and abs(size - source.archive_size) < source.archive_size * 0.1:
            try:
                h = sha256_file(candidate)
                if h.upper() == source.archive_sha256.upper():
                    return candidate
            except OSError:
                pass
        if accept_by_name and size >= max(source.archive_size * 0.5, 1024):
            return candidate
    if not deep_scan:
        return None
    for f in folder.iterdir():
        if not f.is_file() or f.suffix.lower() not in (".7z", ".zip", ".rar"):
            continue
        if f.name == source.archive:
            continue
        try:
            h = sha256_file(f)
            if h.upper() == source.archive_sha256.upper():
                return f
        except OSError:
            continue
    return None


import time
import threading
from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable


class QueueState(Enum):
    IDLE = auto()
    DOWNLOADING = auto()
    PAUSED = auto()
    DONE = auto()
    CANCELLED = auto()


@dataclass
class DownloadProgress:
    current_index: int
    total: int
    current_source: SourceArchive | None
    state: QueueState
    message: str


class NexusDownloadQueue:
    """Cola de descargas desde Nexus: abre página, monitoriza carpeta, valida SHA-256."""

    def __init__(
        self,
        sources: list[SourceArchive],
        download_folder: Path,
        tracker: DownloadTracker,
        on_progress: Callable[[DownloadProgress], None] | None = None,
        on_file_ready: Callable[[SourceArchive, Path], None] | None = None,
        on_done: Callable[[list[SourceArchive], list[SourceArchive]], None] | None = None,
        on_login_needed: Callable[[], bool] | None = None,
        poll_interval: float = 2.0,
        auto_click: bool = True,
        extra_watch_folders: list[Path] | None = None,
    ):
        self._sources = sources
        self._folder = download_folder
        self._tracker = tracker
        self._on_progress = on_progress
        self._on_file_ready = on_file_ready
        self._on_done = on_done
        self._on_login_needed = on_login_needed
        self._poll = poll_interval
        self._auto_click = auto_click
        self._watch_folders = [download_folder]
        if extra_watch_folders:
            for f in extra_watch_folders:
                if f.is_dir() and str(f).lower() not in {str(download_folder).lower()}:
                    self._watch_folders.append(f)
        self._state = QueueState.IDLE
        self._cancelled = False
        self._paused = False
        self._thread: threading.Thread | None = None
        self._completed: list[SourceArchive] = []
        self._failed: list[SourceArchive] = []
        self._browser = None

    @property
    def state(self) -> QueueState:
        return self._state

    def start(self) -> None:
        self._cancelled = False
        self._paused = False
        self._state = QueueState.DOWNLOADING
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancelled = True

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def _emit(self, idx: int, src: SourceArchive | None, msg: str) -> None:
        if self._on_progress:
            self._on_progress(DownloadProgress(
                current_index=idx,
                total=len(self._sources),
                current_source=src,
                state=self._state,
                message=msg,
            ))

    def _init_browser(self) -> None:
        if not self._auto_click:
            return
        try:
            from .nexus_browser import NexusBrowser, is_available
            if not is_available():
                self._emit(0, None, "Selenium no disponible — descargas manuales")
                return
            self._browser = NexusBrowser(
                download_dir=self._folder,
                on_status=lambda msg: self._emit(0, None, msg),
                on_login_needed=self._on_login_needed,
            )
            if not self._browser.start():
                self._emit(0, None, "Cierra Chrome para auto-descarga. Modo manual activado.")
                self._browser = None
        except Exception:
            self._browser = None

    def _run(self) -> None:
        self._init_browser()

        try:
            for i, source in enumerate(self._sources):
                if self._cancelled:
                    self._state = QueueState.CANCELLED
                    self._emit(i, source, "Cancelado por el usuario")
                    break

                if self._tracker.is_verified(source):
                    self._completed.append(source)
                    continue

                existing = None
                for wf in self._watch_folders:
                    existing = watch_download_folder(wf, source)
                    if existing:
                        break
                if existing:
                    self._tracker.mark_verified(source, existing)
                    self._completed.append(source)
                    if self._on_file_ready:
                        self._on_file_ready(source, existing)
                    self._emit(i + 1, source, f"Ya descargado: {source.label}")
                    continue

                self._tracker.mark_pending(source)
                size_mb = source.archive_size / 1024 / 1024

                auto_ok = False
                if self._browser:
                    self._emit(i, source, f"[{i+1}/{len(self._sources)}] Auto-descarga: {source.label}")
                    auto_ok = self._browser.download_file(source.nexus_url, source.label)

                if not auto_ok:
                    self._emit(i, source, f"Abriendo Nexus: {source.label}")
                    open_nexus_page(source)
                    self._emit(
                        i, source,
                        f"[{i+1}/{len(self._sources)}] Pulsa Slow Download: {source.label} ({size_mb:.1f} MB)",
                    )

                found = self._wait_for_file(source, i)

                if self._cancelled:
                    self._state = QueueState.CANCELLED
                    self._emit(i, source, "Cancelado por el usuario")
                    break

                if found:
                    self._tracker.mark_verified(source, found)
                    self._completed.append(source)
                    if self._on_file_ready:
                        self._on_file_ready(source, found)
                    self._emit(i + 1, source, f"Verificado: {source.label}")
                else:
                    self._failed.append(source)
                    self._emit(i, source, f"No se encontro: {source.label}")

            if not self._cancelled:
                self._state = QueueState.DONE
                self._emit(len(self._sources), None, "Cola completada")

            if self._on_done:
                self._on_done(self._completed, self._failed)
        finally:
            if self._browser:
                self._browser.close()
                self._browser = None

    def _wait_for_file(self, source: SourceArchive, idx: int) -> Path | None:
        max_wait = 1800
        elapsed = 0.0
        fast_poll = 0.5
        checks = 0
        while elapsed < max_wait:
            if self._cancelled:
                return None

            while self._paused and not self._cancelled:
                self._state = QueueState.PAUSED
                self._emit(idx, source, f"Pausado — {source.label}")
                time.sleep(1)
            if self._cancelled:
                return None
            self._state = QueueState.DOWNLOADING

            checks += 1
            lenient = elapsed > 8
            deep = checks % 15 == 0
            for folder in self._watch_folders:
                result = watch_download_folder(
                    folder, source,
                    accept_by_name=lenient, deep_scan=deep,
                )
                if result:
                    return result

            if checks % 4 == 0:
                partial = self._check_partial(source)
                if partial:
                    pct = partial * 100 / source.archive_size
                    self._emit(
                        idx, source,
                        f"[{idx+1}/{len(self._sources)}] Descargando {source.label}: {pct:.0f}%",
                    )

            time.sleep(fast_poll)
            elapsed += fast_poll

        return None

    def _check_partial(self, source: SourceArchive) -> int | None:
        """Detecta descarga parcial por nombre similar y tamaño creciente."""
        stem = Path(source.archive).stem.lower()
        for folder in self._watch_folders:
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for f in entries:
                if not f.is_file():
                    continue
                fname = f.name.lower()
                if stem[:20] in fname or fname.endswith(".part") or fname.endswith(".crdownload"):
                    try:
                        size = f.stat().st_size
                        if 0 < size < source.archive_size:
                            return size
                    except OSError:
                        pass
        return None
