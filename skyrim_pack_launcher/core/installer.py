"""Orquestador de instalación: preparar, instalar, cancelar."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from .config import PackManifest, SourceArchive, Asset
from .extractor import extract_assets_from_archive
from .hasher import sha256_file, verify_hash
from .journal import Journal, LAUNCHER_DIR
from .safety import (
    validate_data_path, is_safe_target, check_no_symlink,
    is_game_process_running,
)


class InstallError(Exception):
    pass


class GameRunningError(InstallError):
    pass


class CancelledError(InstallError):
    pass


class InstallPlan:
    """Simulación de lo que se va a instalar."""

    def __init__(self) -> None:
        self.to_create: list[Asset] = []
        self.to_replace: list[tuple[Asset, str]] = []  # (asset, existing_sha)
        self.already_ok: list[Asset] = []
        self.conflicts: list[tuple[Asset, str]] = []  # (asset, razón)

    @property
    def total_install(self) -> int:
        return len(self.to_create) + len(self.to_replace)


def simulate_install(
    manifest: PackManifest,
    data_dir: Path,
    journal: Journal | None,
) -> InstallPlan:
    plan = InstallPlan()
    journal_created = journal.created_paths() if journal else set()
    journal_replaced = journal.replaced_paths() if journal else {}

    for asset in manifest.assets:
        valid, norm = validate_data_path(asset.data_path)
        if not valid:
            plan.conflicts.append((asset, f"ruta no válida: {norm}"))
            continue

        safe, target = is_safe_target(data_dir, norm)
        if not safe:
            plan.conflicts.append((asset, "ruta escapa del directorio"))
            continue

        if target.is_file():
            try:
                current_sha = sha256_file(target)
            except OSError:
                plan.conflicts.append((asset, "no se pudo leer archivo existente"))
                continue

            if current_sha.upper() == asset.sha256.upper():
                plan.already_ok.append(asset)
            elif norm in journal_created or norm in journal_replaced:
                plan.to_replace.append((asset, current_sha))
            else:
                plan.to_replace.append((asset, current_sha))
        else:
            plan.to_create.append(asset)

    return plan


def install_pack(
    manifest: PackManifest,
    data_dir: Path,
    archives: dict[tuple[int, int], Path],
    staging_dir: Path,
    *,
    progress_cb: Callable[[str, int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    confirm_replace: Callable[[Asset, str], bool] | None = None,
    unverified: set[tuple[int, int]] | None = None,
) -> tuple[Journal, list[tuple[Asset, str]]]:
    """Instala el pack completo.

    Args:
        archives: {(mod_id, file_id): path_archivo}
        staging_dir: carpeta temporal para extracción
        progress_cb: (fase, actual, total)
        cancel_check: retorna True si el usuario canceló
        confirm_replace: pide confirmación para reemplazar archivo ajeno
        unverified: keys de archivos cuyo hash no coincide (versión diferente)

    Returns:
        (journal, errores)
    """
    if is_game_process_running():
        raise GameRunningError(
            "Skyrim o Together están en ejecución. Ciérralos primero."
        )

    journal = Journal.load(data_dir.parent) or Journal.create(data_dir.parent)
    errors: list[tuple[Asset, str]] = []
    installed = 0
    total = manifest.asset_count

    sources_by_key: dict[tuple[int, int], list[Asset]] = {}
    for asset in manifest.assets:
        sources_by_key.setdefault(asset.source_key, []).append(asset)

    for source in manifest.sources:
        key = source.source_key if hasattr(source, 'source_key') else (source.nexus_mod_id, source.nexus_file_id)
        archive_path = archives.get(key)
        if not archive_path:
            assets = sources_by_key.get(key, [])
            for a in assets:
                errors.append((a, f"archivo no disponible: {source.archive}"))
            continue

        assets_for_source = sources_by_key.get(key, [])
        if not assets_for_source:
            continue

        if cancel_check and cancel_check():
            journal.save()
            raise CancelledError("Instalación cancelada por el usuario")

        if progress_cb:
            progress_cb("extrayendo", installed, total)

        skip_hash = unverified is not None and key in unverified
        ok_extracted, extract_errors = extract_assets_from_archive(
            archive_path, assets_for_source, staging_dir,
            skip_hash_check=skip_hash,
        )
        errors.extend(extract_errors)

        for asset, staged_path in ok_extracted:
            if cancel_check and cancel_check():
                journal.save()
                raise CancelledError("Instalación cancelada por el usuario")

            valid, norm = validate_data_path(asset.data_path)
            if not valid:
                errors.append((asset, f"ruta no válida: {norm}"))
                continue

            safe, target = is_safe_target(data_dir, norm)
            if not safe:
                errors.append((asset, "ruta escapa del directorio"))
                continue

            if target.is_file():
                current_sha = sha256_file(target)
                if current_sha.upper() == asset.sha256.upper():
                    plan_already = True
                else:
                    plan_already = False
                    if confirm_replace and not _is_own_file(journal, norm):
                        if not confirm_replace(asset, current_sha):
                            continue

                    backup_rel = journal.backup_existing(data_dir, norm)
                    journal.record_replaced(
                        norm, asset.sha256.upper(),
                        current_sha.upper(),
                        backup_rel or "",
                    )
            else:
                plan_already = False
                target.parent.mkdir(parents=True, exist_ok=True)
                journal.record_created(norm, asset.sha256.upper())

            if not plan_already:
                shutil.copy2(str(staged_path), str(target))

            installed += 1
            if progress_cb:
                progress_cb("instalando", installed, total)

        journal.save()

    if not errors:
        journal.mark_complete()
    else:
        journal.save()

    return journal, errors


def _is_own_file(journal: Journal, data_path: str) -> bool:
    return data_path in journal.created_paths() or data_path in journal.replaced_paths()
