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
) -> Path | None:
    """Busca el archivo esperado en la carpeta de descargas.

    Verifica por hash, no solo por nombre (una descarga cancelada
    con nombre final no se da por buena).
    """
    for f in folder.iterdir():
        if not f.is_file():
            continue
        if f.stat().st_size != source.archive_size:
            continue
        try:
            h = sha256_file(f)
            if h.upper() == source.archive_sha256.upper():
                return f
        except OSError:
            continue
    return None
