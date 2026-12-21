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
    base = 0            # archivos de los mods ya terminados
    n_source = 0
    total = manifest.asset_count

    sources_by_key: dict[tuple[int, int], list[Asset]] = {}
    for asset in manifest.assets:
        sources_by_key.setdefault(asset.source_key, []).append(asset)

    n_sources = sum(
        1 for s in manifest.sources
        if (s.nexus_mod_id, s.nexus_file_id) in sources_by_key
        and (s.nexus_mod_id, s.nexus_file_id) in archives)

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

        n_source += 1
        step = f"{source.label} · descomprimiendo"
        head = f"Mod {n_source} de {n_sources} · "
        size = len(assets_for_source)

        def on_extract(c: int, t: int) -> None:
            # La primera mitad de cada mod es descomprimir y la segunda, copiar
            if progress_cb:
                progress_cb(f"{head}{step} {c} de {t}", base + size * c // (2 * max(t, 1)), total)

        if progress_cb:
            progress_cb(f"{head}{step}…", base, total)

        skip_hash = unverified is not None and key in unverified
        ok_extracted, extract_errors = extract_assets_from_archive(
            archive_path, assets_for_source, staging_dir,
            skip_hash_check=skip_hash, progress_cb=on_extract,
        )
        errors.extend(extract_errors)

        for i, (asset, staged_path) in enumerate(ok_extracted, 1):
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

            # Si es otra version del mod se apunta lo que se copia de verdad
            new_sha = sha256_file(staged_path) if skip_hash else asset.sha256.upper()

            if target.is_file():
                current_sha = sha256_file(target)
                if current_sha.upper() == new_sha:
                    plan_already = True
                else:
                    plan_already = False
                    if confirm_replace and not _is_own_file(journal, norm):
                        if not confirm_replace(asset, current_sha):
                            continue

                    backup_rel = journal.backup_existing(data_dir, norm)
                    journal.record_replaced(
                        norm, new_sha,
                        current_sha.upper(),
                        backup_rel or "",
                    )
            else:
                plan_already = False
                target.parent.mkdir(parents=True, exist_ok=True)
                journal.record_created(norm, new_sha)

            if not plan_already:
                shutil.copy2(str(staged_path), str(target))

            installed += 1
            if progress_cb:
                progress_cb(f"{head}{source.label} · copiando {i} de {len(ok_extracted)}",
                            base + size // 2 + size * i // (2 * len(ok_extracted)), total)

        base += size

        journal.save()

    if not errors:
        journal.mark_complete()
    else:
        journal.save()

    return journal, errors


def _is_own_file(journal: Journal, data_path: str) -> bool:
    return data_path in journal.created_paths() or data_path in journal.replaced_paths()
