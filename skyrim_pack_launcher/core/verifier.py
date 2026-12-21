"""Verificación, reparación y reversión del pack instalado."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Callable, Literal

from .config import PackManifest, Asset
from .hasher import sha256_file
from .journal import Journal, JournalEntry
from .safety import validate_data_path, is_safe_target, is_game_process_running


class VerifyResult:
    def __init__(self) -> None:
        self.ok: list[Asset] = []
        self.missing: list[Asset] = []
        self.corrupted: list[tuple[Asset, str]] = []  # (asset, hash_actual)
        self.errors: list[tuple[Asset, str]] = []

    @property
    def total_checked(self) -> int:
        return len(self.ok) + len(self.missing) + len(self.corrupted) + len(self.errors)

    @property
    def is_clean(self) -> bool:
        return not self.missing and not self.corrupted and not self.errors


def verify_pack(
    manifest: PackManifest,
    data_dir: Path,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
) -> VerifyResult:
    result = VerifyResult()
    total = len(manifest.assets)

    for i, asset in enumerate(manifest.assets):
        valid, norm = validate_data_path(asset.data_path)
        if not valid:
            result.errors.append((asset, f"ruta no válida: {norm}"))
            continue

        safe, target = is_safe_target(data_dir, norm)
        if not safe:
            result.errors.append((asset, "ruta escapa del directorio"))
            continue

        if not target.is_file():
            result.missing.append(asset)
        else:
            try:
                actual = sha256_file(target)
                if actual.upper() == asset.sha256.upper():
                    result.ok.append(asset)
                else:
                    result.corrupted.append((asset, actual))
            except OSError as e:
                result.errors.append((asset, str(e)))

        if progress_cb:
            progress_cb(i + 1, total)

    return result


def repair_pack(
    manifest: PackManifest,
    data_dir: Path,
    archives: dict[tuple[int, int], Path],
    staging_dir: Path,
    verify_result: VerifyResult,
    journal: Journal | None,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    unverified: set[tuple[int, int]] | None = None,
) -> tuple[list[Asset], list[tuple[Asset, str]]]:
    """Repara archivos faltantes o dañados del pack.

    Solo repara archivos que el pack debería tener. No toca otros.
    """
    if is_game_process_running():
        from .installer import GameRunningError
        raise GameRunningError("Skyrim o Together están en ejecución")

    to_repair = list(verify_result.missing)
    to_repair.extend([a for a, _ in verify_result.corrupted])

    if not to_repair:
        return [], []

    from .extractor import extract_assets_from_archive

    repaired: list[Asset] = []
    errors: list[tuple[Asset, str]] = []

    by_source: dict[tuple[int, int], list[Asset]] = {}
    for a in to_repair:
        by_source.setdefault(a.source_key, []).append(a)

    done = 0
    total = len(to_repair)
    journal = journal or Journal.load(data_dir.parent) or Journal.create(data_dir.parent)
    last = journal.last_by_path()

    for key, assets in by_source.items():
        archive_path = archives.get(key)
        if not archive_path:
            for a in assets:
                errors.append((a, "archivo fuente no disponible para reparar"))
            continue

        skip_hash = unverified is not None and key in unverified
        ok_extracted, extract_errors = extract_assets_from_archive(
            archive_path, assets, staging_dir, skip_hash_check=skip_hash,
        )
        errors.extend(extract_errors)

        for asset, staged_path in ok_extracted:
            valid, norm = validate_data_path(asset.data_path)
            if not valid:
                errors.append((asset, f"ruta no válida"))
                continue

            safe, target = is_safe_target(data_dir, norm)
            if not safe:
                errors.append((asset, "ruta escapa del directorio"))
                continue

            # Se apunta como al instalar: lo que no fuera nuestro se guarda y se puede devolver
            new_sha = sha256_file(staged_path)
            current = sha256_file(target) if target.is_file() else None
            own = last.get(norm.lower())
            target.parent.mkdir(parents=True, exist_ok=True)
            if own and current in (None, own.installed_sha256.upper()):
                own.installed_sha256, own.exact = new_sha, True
            elif current:
                journal.record_replaced(
                    norm, new_sha, current, journal.backup_existing(data_dir, norm) or "")
            else:
                journal.record_created(norm, new_sha)
            shutil.copy2(str(staged_path), str(target))
            repaired.append(asset)
            done += 1
            if progress_cb:
                progress_cb(done, total)

    journal.save()
    return repaired, errors


class RevertResult:
    def __init__(self) -> None:
        self.restored: list[str] = []
        self.removed: list[str] = []
        self.skipped: list[tuple[str, str]] = []  # (path, razón)
        self.errors: list[tuple[str, str]] = []


def _is_ours(target: Path, current_sha: str, entry: JournalEntry) -> bool:
    """¿El archivo lo puso el launcher en esta operacion?

    Hasta la v1.6.1 se apuntaba el hash esperado aunque la descarga fuera otra
    version del mod; esos archivos se reconocen porque se escribieron en ese momento.
    """
    if current_sha.upper() in (entry.installed_sha256.upper(), entry.previous_sha256):
        return True
    if entry.exact:
        return False
    age = entry.timestamp - target.stat().st_mtime
    return -60 <= age <= 1800


def revert_pack(
    data_dir: Path,
    journal: Journal,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    extra: frozenset[str] = frozenset(),
) -> RevertResult:
    """Revierte la instalación del pack usando el diario."""
    if is_game_process_running():
        from .installer import GameRunningError
        raise GameRunningError("Skyrim o Together están en ejecución")

    result = RevertResult()
    total = len(journal.entries)
    keep: set[str] = set()      # rutas que ya no son nuestras: tampoco sus apuntes anteriores

    for i, entry in enumerate(reversed(journal.entries)):
        if entry.data_path.lower() in keep:
            continue
        valid, norm = validate_data_path(entry.data_path, extra)
        if not valid:
            result.errors.append((entry.data_path, "ruta no válida"))
            continue

        safe, target = is_safe_target(data_dir, norm)
        if not safe:
            result.errors.append((entry.data_path, "ruta escapa"))
            continue

        if entry.op == "created":
            if target.is_file():
                try:
                    current_sha = sha256_file(target)
                except OSError:
                    result.errors.append((entry.data_path, "no se pudo leer"))
                    continue

                if _is_ours(target, current_sha, entry):
                    target.unlink()
                    result.removed.append(entry.data_path)
                    _cleanup_empty_parents(target, data_dir)
                else:
                    keep.add(entry.data_path.lower())
                    result.skipped.append((
                        entry.data_path,
                        "modificado después de instalar"
                    ))
            else:
                result.skipped.append((entry.data_path, "ya no existe"))

        elif entry.op == "replaced":
            try:
                current_sha = sha256_file(target) if target.is_file() else None
            except OSError:
                result.errors.append((entry.data_path, "no se pudo leer"))
                continue

            if current_sha and current_sha.upper() == (entry.original_sha256 or "").upper():
                continue  # ya esta el original
            # Si el archivo ya no existe tambien se devuelve el original
            if current_sha and not _is_ours(target, current_sha, entry):
                keep.add(entry.data_path.lower())
                result.skipped.append((
                    entry.data_path,
                    "modificado después de instalar"
                ))
                continue

            if entry.backup_rel:
                backup_path = journal.backup_dir / entry.backup_rel
                if backup_path.is_file() and sha256_file(backup_path) == (
                        entry.original_sha256 or "").upper():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_name(target.name + ".sw-nuevo")
                    try:
                        shutil.copy2(str(backup_path), str(tmp))
                        os.replace(tmp, target)
                    finally:
                        tmp.unlink(missing_ok=True)
                    result.restored.append(entry.data_path)
                else:
                    keep.add(entry.data_path.lower())
                    result.errors.append((
                        entry.data_path,
                        "la copia del original falta o está dañada"
                    ))
            else:
                result.errors.append((entry.data_path, "sin backup registrado"))

        if progress_cb:
            progress_cb(i + 1, total)

    return result


def _cleanup_empty_parents(path: Path, stop_at: Path) -> None:
    parent = path.parent
    while parent != stop_at and parent != stop_at.parent:
        try:
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
            else:
                break
        except OSError:
            break
        parent = parent.parent
