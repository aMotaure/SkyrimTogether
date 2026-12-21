"""Validación de rutas y seguridad del sistema de archivos."""
from __future__ import annotations

import os
from pathlib import Path

ALLOWED_EXTENSIONS = frozenset((".dds", ".nif", ".tri"))
FORBIDDEN_COMPONENTS = frozenset(("..", ".", "con", "prn", "aux", "nul"))


def normalize_data_path(raw: str) -> str:
    return raw.replace("/", "\\").strip().lstrip("\\")


def validate_data_path(
    data_path: str, extra: frozenset[str] = frozenset(),
) -> tuple[bool, str]:
    """`extra`: rutas exactas (minusculas) que valen aunque no sean .dds, .nif o .tri."""
    norm = normalize_data_path(data_path)
    if not norm:
        return False, "ruta vacía"

    parts = norm.split("\\")

    for part in parts:
        if not part or part.isspace():
            return False, "componente vacío en la ruta"
        if part in ("..", "."):
            return False, f"componente prohibido: {part}"
        base_name = part.split(".")[0].lower()
        if base_name in ("con", "prn", "aux", "nul",
                         "com1", "com2", "com3", "com4",
                         "lpt1", "lpt2", "lpt3", "lpt4"):
            return False, f"nombre reservado de Windows: {part}"

    ext = os.path.splitext(norm)[1].lower()
    if ext not in ALLOWED_EXTENSIONS and norm.lower() not in extra:
        return False, f"extensión no permitida: {ext}"

    if os.path.isabs(norm) or data_path.strip().startswith("\\\\"):
        return False, "ruta absoluta no permitida"

    if ":" in norm:
        return False, "dos-puntos no permitido en ruta"

    return True, norm


def is_safe_target(base: Path, relative: str) -> tuple[bool, Path]:
    target = (base / relative).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError:
        return False, target
    return True, target


def check_no_symlink(path: Path) -> bool:
    current = path
    while current != current.parent:
        if current.is_symlink():
            return False
        current = current.parent
    return True


def is_game_process_running() -> bool:
    import subprocess
    names = ("SkyrimSE.exe", "SkyrimSE_BE.exe", "SkyrimTogether.exe",
             "SkyrimTogetherServer.exe", "SkyrimTogetherButBetter.exe",
             "SkyrimTogetherButBetterServer.exe")
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10
        )
        output_lower = result.stdout.lower()
        for name in names:
            if name.lower() in output_lower:
                return True
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return False


def find_together_exe(game_dir: Path) -> Path | None:
    candidates = [
        game_dir / "Data" / "SkyrimTogetherReborn" / "SkyrimTogether.exe",
        game_dir / "SkyrimTogether.exe",
        game_dir / "Tilted Online" / "SkyrimTogether.exe",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None
