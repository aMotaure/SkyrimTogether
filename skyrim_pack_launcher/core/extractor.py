"""Extracción de archivos comprimidos (7z, zip, rar) a área temporal."""
from __future__ import annotations

import logging
import os
import sys
import zipfile
from pathlib import Path

from .hasher import sha256_bytes, sha256_file
from .safety import validate_data_path, ALLOWED_EXTENSIONS
from .config import Asset

log = logging.getLogger("launcher")


def _setup_unrar():
    """Configura rarfile para usar el UnRAR.exe bundleado con PyInstaller."""
    try:
        import rarfile
    except ImportError:
        return
    if getattr(sys, '_MEIPASS', None):
        bundled = os.path.join(sys._MEIPASS, 'UnRAR.exe')
        if os.path.isfile(bundled):
            rarfile.UNRAR_TOOL = bundled

_setup_unrar()


def _normalize(name: str) -> str:
    return name.replace("/", "\\")


def _match_entry(norm_key: str, name_map: dict[str, str], name_map_lower: dict[str, str]) -> str | None:
    """Busca una entrada del archivo por nombre normalizado, case-insensitive."""
    original = name_map.get(norm_key)
    if original:
        return original
    return name_map_lower.get(norm_key.lower())


def _build_maps(names: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Construye mapas exact y case-insensitive de entries de archivo."""
    exact = {_normalize(n): n for n in names}
    lower = {_normalize(n).lower(): n for n in names}
    return exact, lower


def extract_assets_from_archive(
    archive_path: Path,
    assets: list[Asset],
    staging_dir: Path,
    *,
    progress_cb=None,
    skip_hash_check: bool = False,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    ext = archive_path.suffix.lower()
    staging_dir.mkdir(parents=True, exist_ok=True)

    entry_to_asset: dict[str, list[Asset]] = {}
    for a in assets:
        entry_to_asset.setdefault(a.archive_entry, []).append(a)

    try:
        if ext == ".7z":
            return _extract_7z(archive_path, entry_to_asset, staging_dir, progress_cb, skip_hash_check)
        elif ext == ".zip":
            return _extract_zip(archive_path, entry_to_asset, staging_dir, progress_cb, skip_hash_check)
        elif ext == ".rar":
            return _extract_rar(archive_path, entry_to_asset, staging_dir, progress_cb, skip_hash_check)
        else:
            return [], [(a, f"formato no soportado: {ext}") for a in assets]
    except Exception as exc:
        log.exception(f"EXTRACT: error abriendo {archive_path.name}")
        reason = f"archivo corrupto o incompleto ({type(exc).__name__}: {exc})"
        return [], [(a, reason) for a in assets]


def _extract_7z(
    archive_path: Path,
    entry_to_asset: dict[str, list[Asset]],
    staging_dir: Path,
    progress_cb,
    skip_hash_check: bool = False,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    import py7zr

    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0
    total_assets = sum(len(v) for v in entry_to_asset.values())

    with py7zr.SevenZipFile(str(archive_path), "r") as sz:
        entries = sz.getnames()
        exact_map, lower_map = _build_maps(entries)

        targets = []
        entry_remap: dict[str, str] = {}
        for csv_entry in entry_to_asset:
            norm = _normalize(csv_entry)
            original = _match_entry(norm, exact_map, lower_map)
            if original:
                if original not in targets:
                    targets.append(original)
                entry_remap[original] = csv_entry

        if not targets:
            log.warning(f"EXTRACT 7z: 0 entries matched in {archive_path.name} "
                        f"(archive has {len(entries)} entries, expected {len(entry_to_asset)})")
            if entries and entry_to_asset:
                log.warning(f"  archive sample: {entries[0]}")
                log.warning(f"  expected sample: {next(iter(entry_to_asset))}")
            for asset_list in entry_to_asset.values():
                for a in asset_list:
                    errors.append((a, "miembro no encontrado en archivo"))
            return ok, errors

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sz.extract(path=tmp, targets=targets)
            for name in targets:
                csv_entry = entry_remap.get(name)
                if not csv_entry:
                    continue
                asset_list = entry_to_asset.get(csv_entry, [])
                if not asset_list:
                    continue
                extracted_file = Path(tmp) / name
                if not extracted_file.is_file():
                    for asset in asset_list:
                        errors.append((asset, "no se pudo extraer"))
                    continue
                data = extracted_file.read_bytes()
                for asset in asset_list:
                    if not skip_hash_check:
                        actual_sha = sha256_bytes(data)
                        if actual_sha.upper() != asset.sha256.upper():
                            errors.append((asset, f"hash no coincide: esperado {asset.sha256[:12]}…, obtenido {actual_sha[:12]}…"))
                            continue
                    valid, norm_path = validate_data_path(asset.data_path)
                    if not valid:
                        errors.append((asset, f"ruta no válida: {norm_path}"))
                        continue
                    dst = staging_dir / norm_path
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    with open(dst, "wb") as f:
                        f.write(data)
                    ok.append((asset, dst))
                done += 1
                if progress_cb:
                    progress_cb(done, total_assets)

    all_assets = [a for al in entry_to_asset.values() for a in al]
    ok_set = {id(a) for a, _ in ok}
    err_set = {id(a) for a, _ in errors}
    for a in all_assets:
        if id(a) not in ok_set and id(a) not in err_set:
            errors.append((a, "miembro no extraído"))

    return ok, errors


def _extract_zip(
    archive_path: Path,
    entry_to_asset: dict[str, list[Asset]],
    staging_dir: Path,
    progress_cb,
    skip_hash_check: bool = False,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0
    total_assets = sum(len(v) for v in entry_to_asset.values())

    with zipfile.ZipFile(str(archive_path), "r") as zf:
        names = zf.namelist()
        exact_map, lower_map = _build_maps(names)

        for csv_entry, asset_list in entry_to_asset.items():
            norm = _normalize(csv_entry)
            original = _match_entry(norm, exact_map, lower_map)
            if not original:
                for asset in asset_list:
                    errors.append((asset, "miembro no encontrado en ZIP"))
                continue
            try:
                data = zf.read(original)
            except Exception as exc:
                for asset in asset_list:
                    errors.append((asset, f"error leyendo del ZIP: {exc}"))
                continue
            for asset in asset_list:
                if not skip_hash_check:
                    actual_sha = sha256_bytes(data)
                    if actual_sha.upper() != asset.sha256.upper():
                        errors.append((asset, f"hash no coincide"))
                        continue
                valid, norm_path = validate_data_path(asset.data_path)
                if not valid:
                    errors.append((asset, f"ruta no válida: {norm_path}"))
                    continue
                dst = staging_dir / norm_path
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(data)
                ok.append((asset, dst))
            done += 1
            if progress_cb:
                progress_cb(done, total_assets)

    return ok, errors


def _extract_rar(
    archive_path: Path,
    entry_to_asset: dict[str, list[Asset]],
    staging_dir: Path,
    progress_cb,
    skip_hash_check: bool = False,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    try:
        import rarfile
    except ImportError:
        return [], [(a, "rarfile no instalado") for al in entry_to_asset.values() for a in al]

    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0
    total_assets = sum(len(v) for v in entry_to_asset.values())

    with rarfile.RarFile(str(archive_path), "r") as rf:
        names = rf.namelist()
        exact_map, lower_map = _build_maps(names)

        for csv_entry, asset_list in entry_to_asset.items():
            norm = _normalize(csv_entry)
            original = _match_entry(norm, exact_map, lower_map)
            if not original:
                for asset in asset_list:
                    errors.append((asset, "miembro no encontrado en RAR"))
                continue
            try:
                data = rf.read(original)
            except Exception as exc:
                for asset in asset_list:
                    errors.append((asset, f"error leyendo del RAR: {exc}"))
                continue
            for asset in asset_list:
                if not skip_hash_check:
                    actual_sha = sha256_bytes(data)
                    if actual_sha.upper() != asset.sha256.upper():
                        errors.append((asset, f"hash no coincide"))
                        continue
                valid, norm_path = validate_data_path(asset.data_path)
                if not valid:
                    errors.append((asset, f"ruta no válida: {norm_path}"))
                    continue
                dst = staging_dir / norm_path
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(data)
                ok.append((asset, dst))
            done += 1
            if progress_cb:
                progress_cb(done, total_assets)

    return ok, errors
