"""Instala el paquete de Together (SKSE, Address Library, Reborn y But Better)."""
from __future__ import annotations

import logging
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Callable

from .extractor import extract_all
from .journal import LAUNCHER_DIR

log = logging.getLogger("launcher")

Progress = Callable[[int, int, str], None]
HALF_DONE = "together-a-medias-"       # una marca por parte, mientras se cambian sus archivos


def is_half_done(game_dir: Path) -> bool:
    """¿Se corto una instalacion de Together mientras cambiaba archivos?"""
    return any((game_dir / LAUNCHER_DIR).glob(HALF_DONE + "*"))


def clear_half_done(game_dir: Path, part: str) -> None:
    """Quita la marca de una parte cuando otra via ha comprobado sus archivos."""
    (game_dir / LAUNCHER_DIR / (HALF_DONE + part)).unlink(missing_ok=True)


def _place(files: list[tuple[Path, Path]], game_dir: Path, part: str) -> None:
    """Pone cada archivo entero o nada, y deja una marca hasta terminar con todos."""
    mark = game_dir / LAUNCHER_DIR / (HALF_DONE + part)
    was_half = mark.exists()
    mark.parent.mkdir(exist_ok=True)
    mark.touch()
    placed = 0
    try:
        for src, dst in files:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".sw-nuevo")
            try:
                shutil.copy2(src, tmp)
                for i in range(6):      # el antivirus puede tener cogido el archivo
                    try:
                        os.replace(tmp, dst)
                        break
                    except PermissionError:
                        if i == 5:
                            raise
                        time.sleep(0.5)
            finally:
                tmp.unlink(missing_ok=True)
            placed += 1
    except Exception:
        if not placed and not was_half:
            mark.unlink(missing_ok=True)    # no se ha llegado a cambiar nada
        raise
    mark.unlink(missing_ok=True)


def _find(archives: list[Path], *words: str) -> Path | None:
    for a in archives:
        name = a.name.lower().replace(" ", "")
        if all(w in name for w in words):
            return a
    return None


def _extract_to_data(
    archive: Path, tmp: Path, game_dir: Path, data_dir: Path, only: str = "",
) -> None:
    """Descomprime en Data, o en la carpeta del juego si el zip ya trae 'Data/'."""
    with zipfile.ZipFile(archive) as z:
        names = [n for n in z.namelist() if n.startswith(only)]
        if not names:
            raise RuntimeError(f"{archive.name} no trae lo esperado")
        in_game = any(n.lower().startswith("data/") for n in names)
        z.extractall(tmp, names)
    base = game_dir if in_game else data_dir
    _place([(f, base / f.relative_to(tmp)) for f in sorted(tmp.rglob("*")) if f.is_file()],
           game_dir, tmp.name)


def _install_skse(archive: Path, tmp: Path, game_dir: Path, data_dir: Path) -> None:
    extract_all(archive, tmp)
    loader = next(tmp.rglob("skse64_loader.exe"), None)
    if loader is None:
        raise RuntimeError("El archivo de SKSE no trae skse64_loader.exe")
    root = loader.parent
    files = [(f, game_dir / f.name) for f in [*root.glob("*.exe"), *root.glob("*.dll")]]
    files += [(f, data_dir / "Scripts" / f.name)
              for f in (root / "Data" / "Scripts").glob("*.pex")]
    _place(files, game_dir, tmp.name)


def install_package(
    package: Path, work: Path, game_dir: Path, data_dir: Path, progress: Progress,
) -> tuple[list[str], list[str]]:
    """Devuelve (instalados, errores). `work` es una carpeta temporal."""
    progress(55, 100, "Descomprimiendo el paquete…")
    extract_all(package, work / "paquete")
    archives = [f for f in (work / "paquete").rglob("*") if f.suffix.lower() in (".zip", ".7z")]
    skse = _find(archives, "skse") or _find(archives, "scriptextender")
    better = _find(archives, "together", "butbetter")
    reborn = _find(archives, "together", "reborn")
    steps: list[tuple[str, Path | None, Callable[[Path], None]]] = [
        ("SKSE64", skse, lambda a: _install_skse(a, work / "skse", game_dir, data_dir)),
        ("Address Library", _find(archives, "addresslibrary"),
         lambda a: _extract_to_data(a, work / "address", game_dir, data_dir)),
        ("Together Reborn", reborn,
         lambda a: _extract_to_data(a, work / "reborn", game_dir, data_dir)),
        # Sin la parte opcional (SkyBuild): solo lo que pide el servidor
        ("Together But Better", better,
         lambda a: _extract_to_data(
             a, work / "better", game_dir, data_dir, "SkyrimTogetherReborn/")),
    ]
    installed: list[str] = []
    errors: list[str] = []
    for i, (name, archive, run) in enumerate(steps):
        progress(65 + i * 8, 100, f"Instalando {name}…")
        try:
            if archive is None:
                raise RuntimeError("no viene en el paquete")
            run(archive)
            installed.append(name)
            log.info(f"TOGETHER: {name} instalado desde {archive.name}")
        except Exception as e:
            log.exception(f"TOGETHER: error con {name}")
            errors.append(f"{name}: {e}")
    return installed, errors
