"""Extracción de archivos comprimidos (7z, zip, rar) a área temporal."""
from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

from .hasher import sha256_bytes, sha256_file
from .safety import validate_data_path, ALLOWED_EXTENSIONS
from .config import Asset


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


def _normalize_member(name: str) -> str:
    return name.replace("/", "\\")


def extract_assets_from_archive(
    archive_path: Path,
    assets: list[Asset],
    staging_dir: Path,
    *,
    progress_cb=None,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    """Extrae los assets seleccionados de un archivo a staging.

    Retorna (éxitos, errores) donde éxitos es [(asset, path_staging)]
    y errores es [(asset, razón)].
    """
    ext = archive_path.suffix.lower()
    staging_dir.mkdir(parents=True, exist_ok=True)

    entry_to_asset: dict[str, Asset] = {}
    for a in assets:
        entry_to_asset[a.archive_entry] = a

    try:
        if ext == ".7z":
            return _extract_7z(archive_path, entry_to_asset, staging_dir, progress_cb)
        elif ext == ".zip":
            return _extract_zip(archive_path, entry_to_asset, staging_dir, progress_cb)
        elif ext == ".rar":
            return _extract_rar(archive_path, entry_to_asset, staging_dir, progress_cb)
        else:
            return [], [(a, f"formato no soportado: {ext}") for a in assets]
    except Exception as exc:
        reason = f"archivo corrupto o incompleto ({type(exc).__name__}: {exc})"
        return [], [(a, reason) for a in assets]


def _extract_7z(
    archive_path: Path,
    entry_to_asset: dict[str, Asset],
    staging_dir: Path,
    progress_cb,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    import py7zr

    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0

    with py7zr.SevenZipFile(str(archive_path), "r") as sz:
        entries = sz.getnames()
        targets = []
        for name in entries:
            norm = _normalize_member(name)
            if norm in entry_to_asset:
                targets.append(name)

        if not targets:
            for a in entry_to_asset.values():
                errors.append((a, "miembro no encontrado en archivo"))
            return ok, errors

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sz.extract(path=tmp, targets=targets)
            for name in targets:
                norm = _normalize_member(name)
                asset = entry_to_asset.get(norm)
                if not asset:
                    continue
                extracted_file = Path(tmp) / name
                if not extracted_file.is_file():
                    errors.append((asset, "no se pudo extraer"))
                    continue
                data = extracted_file.read_bytes()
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
                progress_cb(done, len(entry_to_asset))

    for norm, asset in entry_to_asset.items():
        if asset not in [a for a, _ in ok] and asset not in [a for a, _ in errors]:
            errors.append((asset, "miembro no extraído"))

    return ok, errors


def _extract_zip(
    archive_path: Path,
    entry_to_asset: dict[str, Asset],
    staging_dir: Path,
    progress_cb,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0

    with zipfile.ZipFile(str(archive_path), "r") as zf:
        names = zf.namelist()
        name_map = {_normalize_member(n): n for n in names}

        for norm, asset in entry_to_asset.items():
            original = name_map.get(norm)
            if not original:
                errors.append((asset, "miembro no encontrado en ZIP"))
                continue
            try:
                data = zf.read(original)
            except Exception as exc:
                errors.append((asset, f"error leyendo del ZIP: {exc}"))
                continue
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
                progress_cb(done, len(entry_to_asset))

    return ok, errors


def _extract_rar(
    archive_path: Path,
    entry_to_asset: dict[str, Asset],
    staging_dir: Path,
    progress_cb,
) -> tuple[list[tuple[Asset, Path]], list[tuple[Asset, str]]]:
    try:
        import rarfile
    except ImportError:
        return [], [(a, "rarfile no instalado") for a in entry_to_asset.values()]

    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []
    done = 0

    with rarfile.RarFile(str(archive_path), "r") as rf:
        names = rf.namelist()
        name_map = {_normalize_member(n): n for n in names}

        for norm, asset in entry_to_asset.items():
            original = name_map.get(norm)
            if not original:
                errors.append((asset, "miembro no encontrado en RAR"))
                continue
            try:
                data = rf.read(original)
            except Exception as exc:
                errors.append((asset, f"error leyendo del RAR: {exc}"))
                continue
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
                progress_cb(done, len(entry_to_asset))

    return ok, errors
