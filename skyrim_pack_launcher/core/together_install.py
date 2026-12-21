"""Instala el paquete de Together (SKSE, Address Library, Reborn y But Better)."""
from __future__ import annotations

import logging
import shutil
import zipfile
from pathlib import Path
from typing import Callable

from .extractor import extract_all

log = logging.getLogger("launcher")

Progress = Callable[[int, int, str], None]


def _find(archives: list[Path], *words: str) -> Path | None:
    for a in archives:
        name = a.name.lower().replace(" ", "")
        if all(w in name for w in words):
            return a
    return None


def _extract_to_data(archive: Path, game_dir: Path, data_dir: Path, only: str = "") -> None:
    """Descomprime en Data, o en la carpeta del juego si el zip ya trae 'Data/'."""
    with zipfile.ZipFile(archive) as z:
        names = [n for n in z.namelist() if n.startswith(only)]
        if not names:
            raise RuntimeError(f"{archive.name} no trae lo esperado")
        in_game = any(n.lower().startswith("data/") for n in names)
        z.extractall(game_dir if in_game else data_dir, names)


def _install_skse(archive: Path, tmp: Path, game_dir: Path, data_dir: Path) -> None:
    extract_all(archive, tmp)
    loader = next(tmp.rglob("skse64_loader.exe"), None)
    if loader is None:
        raise RuntimeError("El archivo de SKSE no trae skse64_loader.exe")
    root = loader.parent
    for f in list(root.glob("*.exe")) + list(root.glob("*.dll")):
        shutil.copy2(f, game_dir / f.name)
    scripts = root / "Data" / "Scripts"
    (data_dir / "Scripts").mkdir(parents=True, exist_ok=True)
    for f in scripts.glob("*.pex"):
        shutil.copy2(f, data_dir / "Scripts" / f.name)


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
         lambda a: _extract_to_data(a, game_dir, data_dir)),
        ("Together Reborn", reborn, lambda a: _extract_to_data(a, game_dir, data_dir)),
        # Sin la parte opcional (SkyBuild): solo lo que pide el servidor
        ("Together But Better", better,
         lambda a: _extract_to_data(a, game_dir, data_dir, "SkyrimTogetherReborn/")),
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
