"""Lanzador del ejecutable de Skyrim Together."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .self_update import popen_clean

TOGETHER_GUIDE = "https://wiki.tiltedphoques.com/tilted-online/guides/getting-started"


def find_together_exe(game_dir: Path) -> Path | None:
    locations = (game_dir / "Data" / "SkyrimTogetherReborn", game_dir,
                 game_dir / "Tilted Online")
    for name in ("SkyrimTogetherButBetter.exe", "SkyrimTogether.exe"):
        for folder in locations:
            candidate = folder / name
            if candidate.is_file():
                return candidate
    return None


def validate_together_exe(path: Path) -> tuple[bool, str]:
    if not path.is_file():
        return False, f"No se encontró: {path}"
    if path.suffix.lower() != ".exe":
        return False, "El archivo no es un ejecutable"
    if path.name.lower() not in ("skyrimtogetherbutbetter.exe", "skyrimtogether.exe"):
        return False, f"Nombre inesperado: {path.name}"
    return True, "OK"


def launch_together(exe_path: Path) -> bool:
    ok, msg = validate_together_exe(exe_path)
    if not ok:
        raise FileNotFoundError(msg)
    try:
        # Sin las DLL del _MEI: si Together las carga, el launcher no puede
        # borrar su carpeta temporal al cerrarse ("Failed to remove ...").
        popen_clean(
            [str(exe_path)],
            exe_path.parent,
            creationflags=subprocess.DETACHED_PROCESS,
        )
        return True
    except OSError as e:
        raise OSError(f"No se pudo lanzar Together: {e}") from e
