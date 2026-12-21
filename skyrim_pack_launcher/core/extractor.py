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


def _run_extract_tool(cmd: list[str]) -> str | None:
    """Ejecuta un extractor externo. Devuelve None si fue bien, o el error."""
    import subprocess
    try:
        r = subprocess.run(
            cmd, capture_output=True, timeout=900,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode == 0:
        return None
    return (r.stderr or r.stdout).decode(errors="replace").strip()[-300:] or f"codigo {r.returncode}"


def extract_all(archive_path: Path, dest: Path) -> None:
    """Extrae un archivo entero (zip/7z/rar).

    py7zr no soporta el filtro BCJ2 (lo usa el 7z de SKSE): si falla se usa
    el tar.exe que trae Windows 10/11 (libarchive) y, si no, 7-Zip instalado.
    """
    dest.mkdir(parents=True, exist_ok=True)
    ext = archive_path.suffix.lower()
    if ext == ".zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            zf.extractall(dest)
        return
    first_error = ""
    if ext == ".7z":
        try:
            import py7zr
            with py7zr.SevenZipFile(str(archive_path), "r") as sz:
                sz.extractall(str(dest))
            return
        except Exception as e:
            first_error = str(e)
            log.info(f"EXTRACT: py7zr no puede con {archive_path.name} ({e}); probando tar.exe")
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    tools = [
        [os.path.join(windir, "System32", "tar.exe"), "-xf", str(archive_path), "-C", str(dest)],
    ]
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            tools.append([os.path.join(pf, "7-Zip", "7z.exe"), "x", "-y", f"-o{dest}", str(archive_path)])
    errors = [first_error] if first_error else []
    for cmd in tools:
        if not os.path.isfile(cmd[0]):
            continue
        err = _run_extract_tool(cmd)
        if err is None:
            log.info(f"EXTRACT: {archive_path.name} extraido con {os.path.basename(cmd[0])}")
            return
        errors.append(f"{os.path.basename(cmd[0])}: {err}")
    raise RuntimeError(
        f"No se pudo extraer {archive_path.name}. " + " | ".join(errors)
    )


def extract_tree(archive_path: Path, dest: Path, prefix: str) -> None:
    """Extrae solo la carpeta `prefix` de un .7z."""
    dest.mkdir(parents=True, exist_ok=True)
    tar = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe")
    if os.path.isfile(tar):
        err = _run_extract_tool([tar, "-xf", str(archive_path), "-C", str(dest), f"{prefix}/*"])
        if err is None and (dest / prefix).is_dir():
            return
        log.info(f"EXTRACT: tar.exe no puede con {archive_path.name} ({err}); probando py7zr")
    import py7zr
    with py7zr.SevenZipFile(str(archive_path), "r") as sz:
        low = prefix.lower() + "/"
        names = [n for n in sz.getnames() if n.replace("\\", "/").lower().startswith(low)]
        sz.extract(path=str(dest), targets=names)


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
    from py7zr.callbacks import ExtractCallback

    class Counter(ExtractCallback):
        """Avisa de cada archivo pedido segun se descomprime."""

        def __init__(self) -> None:
            self.done = 0

        def report_end(self, processing_file_path: str, wrote_bytes: str) -> None:
            if processing_file_path in wanted:
                self.done += 1
                progress_cb(self.done, len(targets))

        def report_start_preparation(self) -> None: ...
        def report_start(self, processing_file_path: str, processing_bytes: str) -> None: ...
        def report_update(self, decompressed_bytes: str) -> None: ...
        def report_postprocess(self) -> None: ...
        def report_warning(self, message: str) -> None: ...

    ok: list[tuple[Asset, Path]] = []
    errors: list[tuple[Asset, str]] = []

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
            wanted = set(targets)
            sz.extract(path=tmp, targets=targets, callback=Counter() if progress_cb else None)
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
    total = len(entry_to_asset)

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
                progress_cb(done, total)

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
    total = len(entry_to_asset)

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
                progress_cb(done, total)

    return ok, errors
