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
    """Busca archivos en la carpeta que coincidan por hash con los del pack.

    Retorna {(mod_id, file_id): path} para los encontrados.
    """
    found: dict[tuple[int, int], Path] = {}
    if not folder.is_dir():
        return found

    expected: dict[str, SourceArchive] = {}
    for s in manifest.sources:
        expected[s.archive_sha256.upper()] = s

    if not expected:
        return found

    files = [f for f in folder.iterdir() if f.is_file()]
    total = len(files)

    for i, f in enumerate(files):
        if not expected:
            break
        try:
            h = sha256_file(f)
        except OSError:
            continue
        if h in expected:
            src = expected.pop(h)
            found[(src.nexus_mod_id, src.nexus_file_id)] = f

        if progress_cb:
            progress_cb(i + 1, total)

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
