"""Importación de descargas existentes por SHA-256."""
from __future__ import annotations

import logging
from pathlib import Path

from .config import PackManifest, SourceArchive
from .hasher import sha256_cached, sha256_file

log = logging.getLogger("launcher")

_ARCHIVE_EXTS = frozenset((".7z", ".zip", ".rar"))


def scan_downloads(
    folder: Path,
    manifest: PackManifest,
    *,
    progress_cb=None,
    unverified: set[tuple[int, int]] | None = None,
) -> dict[tuple[int, int], Path]:
    """Busca en la carpeta (y subcarpetas) los archivos del pack.

    1. Por contenido: mismo tamaño y mismo SHA-256, se llame como se llame.
    2. Por nombre: otra version del archivo; se acepta y se apunta en `unverified`.
    """
    found: dict[tuple[int, int], Path] = {}
    if not folder.is_dir():
        return found

    by_size: dict[int, list[Path]] = {}
    sizes: dict[Path, int] = {}
    for f in folder.rglob("*"):
        try:
            if f.suffix.lower() in _ARCHIVE_EXTS and f.is_file():
                sizes[f] = f.stat().st_size
                by_size.setdefault(sizes[f], []).append(f)
        except OSError:
            continue

    total = len(manifest.sources)
    pending: list[SourceArchive] = []
    for done, src in enumerate(manifest.sources, 1):
        for f in by_size.get(src.archive_size, []):
            try:
                if sha256_cached(f) == src.archive_sha256.upper():
                    found[(src.nexus_mod_id, src.nexus_file_id)] = f
                    log.info(f"SCAN: encontrado: {f.name}")
                    break
            except OSError:
                continue
        else:
            pending.append(src)
        if progress_cb:
            progress_cb(done, total)

    used = set(found.values())
    for src in pending:
        if src.optional:
            # Los cuerpos se generan con estos archivos: solo vale el exacto
            log.warning(f"SCAN: NO encontrado en {folder}: {src.archive}")
            continue
        base = src.archive.split("-" + str(src.nexus_mod_id))[0].lower()
        min_size = max(src.archive_size * 0.3, 1024 * 100)
        for f, size in sizes.items():
            name = f.name.lower()
            same = name == src.archive.lower() or (
                f.parent == folder and base and name.startswith(base)
            )
            if same and f not in used and size >= min_size:
                key = (src.nexus_mod_id, src.nexus_file_id)
                found[key] = f
                used.add(f)
                if unverified is not None:
                    unverified.add(key)
                log.info(f"SCAN: encontrado por nombre (otra version, {size} bytes): {f.name}")
                break
        else:
            log.warning(f"SCAN: NO encontrado en {folder}: {src.archive}")

    return found


def scan_multiple_folders(
    folders: list[Path],
    manifest: PackManifest,
    *,
    progress_cb=None,
    unverified: set[tuple[int, int]] | None = None,
) -> dict[tuple[int, int], Path]:
    """Busca en varias carpetas: gana el archivo exacto y, si no, el primero por nombre."""
    bad = unverified
    found: dict[tuple[int, int], Path] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        sub_bad: set[tuple[int, int]] = set()
        sub_found = scan_downloads(folder, manifest, progress_cb=progress_cb, unverified=sub_bad)
        for key, path in sub_found.items():
            if key not in found or (bad and key in bad and key not in sub_bad):
                found[key] = path
                if bad is not None:
                    bad.discard(key)
                    if key in sub_bad:
                        bad.add(key)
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
