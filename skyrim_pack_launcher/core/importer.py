"""Importación de descargas existentes por SHA-256."""
from __future__ import annotations

from pathlib import Path

from .config import PackManifest, SourceArchive
from .hasher import sha256_file


def scan_downloads(
    folder: Path,
    manifest: PackManifest,
    *,
    progress_cb=None,
) -> dict[tuple[int, int], Path]:
    """Busca archivos en la carpeta que coincidan con los del pack.

    Primero busca por nombre exacto + tamaño, luego verifica SHA-256.
    Retorna {(mod_id, file_id): path} para los encontrados.
    """
    found: dict[tuple[int, int], Path] = {}
    if not folder.is_dir():
        return found

    by_name: dict[str, SourceArchive] = {}
    for s in manifest.sources:
        by_name[s.archive.lower()] = s

    if not by_name:
        return found

    pending = dict(by_name)
    total = len(pending)

    for i, (name_lower, src) in enumerate(list(pending.items())):
        candidate = folder / src.archive
        if not candidate.is_file():
            if progress_cb:
                progress_cb(i + 1, total)
            continue
        if candidate.stat().st_size != src.archive_size:
            if progress_cb:
                progress_cb(i + 1, total)
            continue
        try:
            h = sha256_file(candidate)
        except OSError:
            if progress_cb:
                progress_cb(i + 1, total)
            continue
        if h.upper() == src.archive_sha256.upper():
            found[(src.nexus_mod_id, src.nexus_file_id)] = candidate
            del pending[name_lower]

        if progress_cb:
            progress_cb(i + 1, total)

    return found


def scan_multiple_folders(
    folders: list[Path],
    manifest: PackManifest,
    *,
    progress_cb=None,
) -> dict[tuple[int, int], Path]:
    """Busca archivos del pack en varias carpetas, prioridad por orden."""
    found: dict[tuple[int, int], Path] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        sub_found = scan_downloads(folder, manifest, progress_cb=progress_cb)
        for key, path in sub_found.items():
            if key not in found:
                found[key] = path
    return found


def find_archive_by_name(
    folder: Path,
    source: SourceArchive,
) -> Path | None:
    """Busca un archivo por nombre exacto en la carpeta."""
    candidate = folder / source.archive
    if candidate.is_file():
        return candidate
    return None


def verify_archive(path: Path, source: SourceArchive) -> bool:
    """Verifica que un archivo coincida con el SHA-256 esperado."""
    try:
        h = sha256_file(path)
        return h.upper() == source.archive_sha256.upper()
    except OSError:
        return False
