"""Importación de descargas existentes por SHA-256."""
from __future__ import annotations

import logging
from pathlib import Path

from .config import PackManifest, SourceArchive
from .hasher import sha256_file

log = logging.getLogger("launcher")

_ARCHIVE_EXTS = frozenset((".7z", ".zip", ".rar"))


def scan_downloads(
    folder: Path,
    manifest: PackManifest,
    *,
    progress_cb=None,
    unverified: set[tuple[int, int]] | None = None,
) -> dict[tuple[int, int], Path]:
    """Busca archivos en la carpeta que coincidan con los del pack.

    Pasada 1: nombre exacto. Si hash coincide → verificado. Si no → aceptado como versión diferente.
    Pasada 2: si quedan archivos sin encontrar, escanea TODOS los archivos
              con extensión válida y los identifica por SHA-256.

    Si se pasa `unverified` (set), se le añaden las keys de archivos cuyo hash no coincide.
    """
    found: dict[tuple[int, int], Path] = {}
    if not folder.is_dir():
        return found

    by_name: dict[str, SourceArchive] = {}
    by_hash: dict[str, SourceArchive] = {}
    for s in manifest.sources:
        by_name[s.archive.lower()] = s
        by_hash[s.archive_sha256.upper()] = s

    if not by_name:
        return found

    pending_names = dict(by_name)
    pending_hashes = dict(by_hash)
    total = len(pending_names)
    done = 0

    # --- Pasada 1: nombre exacto (busca en raíz y subcarpetas) ---
    for name_lower, src in list(pending_names.items()):
        candidate = folder / src.archive
        if not candidate.is_file():
            matches = list(folder.rglob(src.archive))
            candidate = matches[0] if matches else candidate
        if candidate.is_file():
            try:
                h = sha256_file(candidate)
            except OSError:
                done += 1
                if progress_cb:
                    progress_cb(done, total)
                continue
            key = (src.nexus_mod_id, src.nexus_file_id)
            if h.upper() == src.archive_sha256.upper():
                found[key] = candidate
                del pending_names[name_lower]
                pending_hashes.pop(h.upper(), None)
                log.info(f"SCAN: encontrado por nombre+hash: {src.archive}")
            else:
                min_size = max(src.archive_size * 0.3, 1024 * 100)
                actual_size = candidate.stat().st_size
                if actual_size >= min_size:
                    found[key] = candidate
                    del pending_names[name_lower]
                    if unverified is not None:
                        unverified.add(key)
                    log.info(f"SCAN: encontrado por nombre (version diferente, {actual_size} bytes): {src.archive}")
                else:
                    log.info(f"SCAN: descartado por tamaño ({actual_size} < {min_size:.0f}): {src.archive}")
        done += 1
        if progress_cb:
            progress_cb(done, total)

    if not pending_hashes:
        return found

    # --- Pasada 1b: nombre parcial (sin sufijo -modid-fileid) ---
    if pending_names:
        all_files = [
            f for f in folder.iterdir()
            if f.is_file() and f.suffix.lower() in _ARCHIVE_EXTS
        ]
        for candidate in all_files:
            cname = candidate.name.lower()
            if cname in {p.name.lower() for p in found.values()}:
                continue
            for name_lower, src in list(pending_names.items()):
                base = src.archive.split("-" + str(src.nexus_mod_id))[0].lower()
                if base and cname.startswith(base):
                    key = (src.nexus_mod_id, src.nexus_file_id)
                    found[key] = candidate
                    del pending_names[name_lower]
                    pending_hashes.pop(src.archive_sha256.upper(), None)
                    if unverified is not None:
                        unverified.add(key)
                    log.info(f"SCAN: encontrado por nombre parcial: {candidate.name} → {src.archive}")
                    break

    # --- Pasada 2: buscar por hash en todos los archivos (recursivo) ---
    log.info(f"SCAN: {len(pending_hashes)} archivos no encontrados por nombre, buscando por hash...")
    candidates = [
        f for f in folder.rglob("*")
        if f.is_file() and f.suffix.lower() in _ARCHIVE_EXTS
        and f.name.lower() not in {p.name.lower() for p in found.values()}
    ]
    total2 = len(candidates)
    for i, candidate in enumerate(candidates):
        try:
            h = sha256_file(candidate)
        except OSError:
            continue
        h_upper = h.upper()
        src = pending_hashes.get(h_upper)
        if src:
            found[(src.nexus_mod_id, src.nexus_file_id)] = candidate
            del pending_hashes[h_upper]
            pending_names.pop(src.archive.lower(), None)
            log.info(f"SCAN: encontrado por hash: {candidate.name} → {src.archive}")
            if not pending_hashes:
                break
        if progress_cb:
            progress_cb(done + i + 1, total + total2)

    if pending_hashes:
        for src in pending_hashes.values():
            log.warning(f"SCAN: NO encontrado: {src.archive}")

    return found


def scan_multiple_folders(
    folders: list[Path],
    manifest: PackManifest,
    *,
    progress_cb=None,
    unverified: set[tuple[int, int]] | None = None,
) -> dict[tuple[int, int], Path]:
    """Busca archivos del pack en varias carpetas, prioridad por orden."""
    found: dict[tuple[int, int], Path] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        sub_found = scan_downloads(folder, manifest, progress_cb=progress_cb, unverified=unverified)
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
