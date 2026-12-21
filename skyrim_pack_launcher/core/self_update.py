"""Auto-actualizacion del exe sin .bat y sin dejar archivos junto al launcher.

Windows permite renombrar un exe en ejecucion: el viejo se aparta a la carpeta
de datos del usuario, el nuevo ocupa su sitio y se relanza. Todo lo temporal
vive en ~/.skyrim_together_launcher/update.
"""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("launcher")

UPDATE_DIR = Path.home() / ".skyrim_together_launcher" / "update"
_ASIDE_SUFFIX = ".viejo"
_LEGACY_SUFFIXES = (".old.exe", ".update.exe", ".update.bat")


def clean_child_env() -> dict[str, str]:
    """Entorno para relanzar el exe, sin rastro del _MEI de este proceso.

    De las variables con varias rutas (PATH) solo se quitan las entradas del
    _MEI: borrar PATH entero rompia la actualizacion en v1.5.2 y v1.5.3.
    """
    mei = str(getattr(sys, "_MEIPASS", "") or "").lower()
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if k.upper().startswith(("_PYI_", "_MEIPASS")):
            continue
        if mei and mei in v.lower():
            v = os.pathsep.join(p for p in v.split(os.pathsep) if mei not in p.lower())
            if not v:
                continue
        env[k] = v
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def new_download_path() -> Path:
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    return UPDATE_DIR / f"nuevo-{os.getpid()}-{int(time.time())}.exe"


def _rename_retry(src: Path, dst: Path, tries: int = 10) -> None:
    """Renombra reintentando si el antivirus tiene el archivo cogido."""
    for i in range(tries):
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.5)


def _set_aside(exe: Path) -> Path:
    """Aparta un exe (aunque este en ejecucion) y devuelve donde ha quedado."""
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    aside = UPDATE_DIR / f"viejo-{os.getpid()}-{int(time.time())}.exe"
    try:
        _rename_retry(exe, aside)
        return aside
    except PermissionError:
        raise
    except OSError:
        # Launcher en otro disco: no se puede mover en marcha, se deja oculto
        # al lado y lo borra el launcher nuevo al arrancar.
        aside = exe.with_name(f"{exe.stem}-{int(time.time())}{_ASIDE_SUFFIX}")
        _rename_retry(exe, aside)
        ctypes.windll.kernel32.SetFileAttributesW(str(aside), 0x2)
        return aside


def swap_exe(new: Path, current: Path) -> None:
    """Pone `new` en el sitio de `current`. Si falla, lo deja como estaba."""
    aside = _set_aside(current) if current.exists() else None
    try:
        try:
            _rename_retry(new, current)
        except PermissionError:
            raise
        except OSError:
            shutil.copyfile(new, current)
            try:
                new.unlink()
            except OSError:
                pass
    except Exception:
        if aside is not None:
            current.unlink(missing_ok=True)
            os.rename(aside, current)
            ctypes.windll.kernel32.SetFileAttributesW(str(current), 0x80)
        raise


def popen_clean(cmd: list[str], cwd: Path, **kwargs) -> subprocess.Popen:
    """Lanza un programa ajeno sin que use las DLL del launcher.

    El bootloader fija la carpeta de DLL a _MEI y los procesos hijos la heredan.
    """
    kernel32 = ctypes.windll.kernel32
    mei = getattr(sys, "_MEIPASS", None)
    kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(cmd, cwd=str(cwd), env=clean_child_env(), close_fds=True, **kwargs)
    finally:
        if mei:
            kernel32.SetDllDirectoryW(str(mei))


def relaunch(exe: Path) -> None:
    popen_clean([str(exe)], exe.parent)


def heal_update_name(exe: Path) -> bool:
    """Si se ha abierto el 'X.update.exe' que dejaban v1.5.2/v1.5.3, ocupa el
    sitio de X.exe y se relanza. Devuelve True si hay que cerrar este proceso."""
    if not exe.name.lower().endswith(".update.exe"):
        return False
    target = exe.with_name(exe.name[: -len(".update.exe")] + ".exe")
    try:
        swap_exe(exe, target)
        relaunch(target)
        log.info(f"UPDATE: {exe.name} ha pasado a ser {target.name}")
        return True
    except Exception as e:
        log.warning(f"UPDATE: no se pudo recolocar {exe.name}: {e}")
        return not exe.exists()


def _leftovers(exe: Path) -> list[Path]:
    files = [exe.with_suffix(s) for s in _LEGACY_SUFFIXES]
    files += exe.parent.glob(f"{exe.stem}-*{_ASIDE_SUFFIX}")
    if UPDATE_DIR.is_dir():
        files += UPDATE_DIR.glob("viejo-*.exe")
        hour_ago = time.time() - 3600
        files += [f for f in UPDATE_DIR.glob("nuevo-*.exe") if f.stat().st_mtime < hour_ago]
    return [f for f in files if f != exe and f.is_file()]


def cleanup(exe: Path, seconds: float = 30) -> None:
    """Borra restos de actualizaciones; reintenta mientras el viejo se cierra."""
    end = time.time() + seconds
    while True:
        pending = _leftovers(exe)
        for f in pending:
            try:
                f.unlink()
                log.info(f"UPDATE: borrado resto {f.name}")
            except OSError:
                pass
        if not _leftovers(exe) or time.time() >= end:
            return
        time.sleep(1)
