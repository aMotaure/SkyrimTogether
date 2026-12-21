"""Pone la misma version de Together But Better que usa el servidor.

El servidor solo deja entrar a quien lleva exactamente su version. Cual es se
lee de data/but-better.json en GitHub, asi que al subir el servidor basta con
cambiar ese archivo (tools/but_better_json.py) sin publicar otro launcher.
El zip se baja siempre del repositorio oficial del mod y se comprueba su hash.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from .hasher import sha256_bytes, sha256_cached, sha256_file

log = logging.getLogger("launcher")

REMOTE_JSON = "https://raw.githubusercontent.com/aMotaure/SkyrimTogether/master/data/but-better.json"
OFFICIAL = "https://github.com/IAREBENCH6969/skyrim-together-but-better/releases/download/"
FOLDER = "SkyrimTogetherReborn"
EXE = "SkyrimTogetherButBetter.exe"
_TMP = Path.home() / ".skyrim_together_launcher" / "but-better-tmp"
_ASIDE = ".sw-viejo"
_NEW = ".sw-nuevo"

State = Literal["sin_reborn", "falta", "vieja", "ok"]
Progress = Callable[[int, int, str], None]


class MissingError(RuntimeError):
    """Falta el ejecutable de But Better; puede haberlo quitado el antivirus."""


@dataclass(frozen=True)
class Target:
    version: str
    url: str
    sha256: str
    files: dict[str, str]      # ruta dentro de SkyrimTogetherReborn -> sha256

    @classmethod
    def parse(cls, text: str) -> Target:
        raw = json.loads(text)
        t = cls(raw["version"], raw["url"], raw["sha256"], raw["files"])
        if not t.url.startswith(OFFICIAL):
            raise ValueError("La descarga no es del repositorio oficial")
        if EXE not in t.files:
            raise ValueError(f"Falta {EXE}")
        for rel in t.files:
            if ":" in rel or "\\" in rel or rel.startswith("/") or ".." in rel.split("/"):
                raise ValueError(f"Ruta no valida: {rel}")
        return t


def server_target(bundled: Path) -> tuple[Target, bool]:
    """Version del servidor y si esta confirmada por GitHub.

    Sin internet se devuelve la que trae el launcher, que puede ser mas vieja.
    """
    try:
        with urllib.request.urlopen(REMOTE_JSON, timeout=8) as r:
            return Target.parse(r.read().decode("utf-8")), True
    except Exception as e:
        log.info(f"BB: no se pudo leer la version del servidor ({e}); uso la incluida")
        return Target.parse(bundled.read_text(encoding="utf-8")), False


def _outdated(folder: Path, target: Target) -> list[str]:
    out = []
    for rel, sha in target.files.items():
        f = folder / rel
        if not f.is_file() or sha256_cached(f) != sha.upper():
            out.append(rel)
    return out


def state(data_dir: Path, target: Target) -> State:
    folder = data_dir / FOLDER
    if not (folder / "SkyrimTogether.exe").is_file():
        return "sin_reborn"
    if not (folder / EXE).is_file():
        return "falta"
    return "vieja" if _outdated(folder, target) else "ok"


def _download(target: Target, progress: Progress) -> Path:
    shutil.rmtree(_TMP, ignore_errors=True)
    _TMP.mkdir(parents=True)
    dest = _TMP / "but-better.zip"
    with urllib.request.urlopen(target.url, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            done += len(chunk)
            if total:
                progress(done * 80 // total, 100,
                         f"Descargando But Better {target.version}… "
                         f"{done / 1048576:.0f} de {total / 1048576:.0f} MB")
    if sha256_file(dest) != target.sha256.upper():
        raise RuntimeError("La descarga ha llegado dañada. Vuelve a intentarlo.")
    return dest


def _retry(fn: Callable[[], None], tries: int = 6) -> None:
    """Reintenta mientras el antivirus tenga el archivo cogido."""
    for i in range(tries):
        try:
            fn()
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.5)


def _swap(folder: Path, names: list[str]) -> None:
    """Cambia todos los archivos o ninguno. Un exe en uso se puede renombrar."""
    done: list[tuple[Path, Path | None]] = []
    try:
        for rel in names:
            dst = folder / rel
            aside: Path | None = None
            if dst.exists():
                aside = dst.with_name(f"{dst.name}.{time.time_ns()}{_ASIDE}")
                _retry(lambda: os.rename(dst, aside))
            done.append((dst, aside))
            _retry(lambda: os.rename(dst.with_name(dst.name + _NEW), dst))
    except BaseException:
        for dst, aside in reversed(done):
            try:
                _retry(lambda: dst.unlink(missing_ok=True))
                if aside:
                    _retry(lambda: os.rename(aside, dst))
            except OSError as e:
                log.error(f"BB: no se pudo restaurar {dst.name}: {e}")  # lo repone clean()
        raise


def clean(data_dir: Path) -> None:
    """Borra lo que quedo de una actualizacion; si se corto a mitad, repone."""
    shutil.rmtree(_TMP, ignore_errors=True)
    folder = data_dir / FOLDER
    if not folder.is_dir():
        return
    asides = sorted(folder.rglob(f"*{_ASIDE}"), reverse=True)
    for f in asides + list(folder.rglob(f"*{_NEW}")):
        try:
            original = f.with_name(f.name[: -len(_ASIDE)].rpartition(".")[0])
            if f.name.endswith(_ASIDE) and not original.exists():
                os.rename(f, original)
                log.info(f"BB: repuesto {original.name}")
            else:
                f.unlink()
        except OSError:
            pass


def update(
    data_dir: Path, target: Target, progress: Progress,
    before_swap: Callable[[], None] = lambda: None,
) -> int:
    """Deja But Better en la version del servidor. Devuelve cuantos archivos cambio.

    `before_swap` puede lanzar una excepcion para cancelar sin tocar nada.
    """
    folder = data_dir / FOLDER
    names = _outdated(folder, target)
    if not names:
        return 0
    try:
        archive = _download(target, progress)
        with zipfile.ZipFile(archive) as z:
            for i, rel in enumerate(names, 1):
                data = z.read(f"{FOLDER}/{rel}")
                if sha256_bytes(data) != target.files[rel].upper():
                    raise RuntimeError(f"{rel} no es el esperado")
                new = folder / (rel + _NEW)
                new.parent.mkdir(parents=True, exist_ok=True)
                new.write_bytes(data)
                progress(80 + i * 15 // len(names), 100, f"Preparando {Path(rel).name}…")
        before_swap()
        progress(96, 100, "Instalando But Better…")
        _swap(folder, names)
        log.info(f"BB: actualizado a {target.version} ({len(names)} archivos)")
        return len(names)
    finally:
        clean(data_dir)
