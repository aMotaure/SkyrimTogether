"""Cuerpos distintos para cada NPC (opcional): SkyUI, RaceMenu y OBody NG con un reparto fijo.

Es una capa encima del pack, con su propio diario, como la de hombres: al quitarla vuelve
exactamente lo que habia debajo. El reparto (que NPC lleva que cuerpo) viene en la receta y
es el mismo en todos los PC, asi que todos ven lo mismo. Los personajes infantiles quedan
fuera: sus razas estan bloqueadas y no hay ninguno en el reparto.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import bodies, men, verifier
from .config import SourceArchive
from .extractor import extract_all
from .hasher import sha256_bytes, sha256_file
from .journal import LAUNCHER_DIR

log = logging.getLogger("launcher")

CACHE_DIR = Path.home() / ".skyrim_together_launcher" / "obody"
LAYER = "obody"
SAVES_KEPT = 10
CHILD_RACES = ("NordRaceChild", "ImperialRaceChild", "BretonRaceChild", "RedguardRaceChild")
CONFIG = "skse\\plugins\\obody_presetdistributionconfig.json"

Progress = Callable[[int, int, str], None]
State = str     # "no" | "parcial" | "ok"


class ObodyError(RuntimeError):
    pass


class LayerJournal(men.LayerJournal):
    @property
    def launcher_dir(self) -> Path:
        return self.game_dir / LAUNCHER_DIR / LAYER


@dataclass(frozen=True)
class ObodyRecipe:
    sources: list[SourceArchive]
    files: list[dict]                       # source, entry, path, size, sha256
    texts: dict[str, str]                   # ruta en Data -> contenido
    plugins: list[str]                      # en el orden en que se activan
    leftovers: list[str]
    revision: str

    @classmethod
    def load(cls, path: Path) -> ObodyRecipe:
        data = path.read_bytes()
        raw = json.loads(data)
        sources = [SourceArchive(
            s["nexus_mod_id"], s["nexus_file_id"], s["archive"], s["archive_sha256"],
            s["archive_size"], s["label"], s["nexus_url"], 0, optional=True, tool=True,
        ) for s in raw["sources"]]
        recipe = cls(sources, raw["files"], raw["texts"], raw["plugins"], raw["leftovers"],
                     sha256_bytes(data)[:12])
        config = next((t for rel, t in recipe.texts.items() if rel.lower() == CONFIG), None)
        if config is None:
            raise ValueError("La receta de OBody no trae el reparto")
        cfg = json.loads(config)
        for key in ("blacklistedRacesFemale", "blacklistedRacesMale"):
            if not set(CHILD_RACES) <= set(cfg.get(key, [])):
                raise ValueError("El reparto de OBody no bloquea las razas infantiles")
        if any("child" in rel.lower() for rel in recipe.sizes()):
            raise ValueError("La receta de OBody incluye archivos infantiles")
        return recipe

    def sizes(self) -> dict[str, int]:
        """ruta en Data (minusculas) -> bytes de todo lo que se instala."""
        return ({f["path"].lower(): f["size"] for f in self.files}
                | {rel.lower(): len(text.encode("utf-8")) for rel, text in self.texts.items()})

    def paths(self) -> frozenset[str]:
        return frozenset(self.sizes())

    def cache(self) -> Path:
        return CACHE_DIR / self.revision


# -- Estado --

def state(recipe: ObodyRecipe, data_dir: Path) -> State:
    journal = LayerJournal.load(data_dir.parent)
    if not journal or not journal.entries:
        return "no"
    if recipe.plugins[0].lower() not in journal.last_by_path() or \
            any(e.previous_sha256 for e in journal.entries) or not all(men.plugin_active(p, data_dir.parent) for p in recipe.plugins):
        return "parcial"
    for rel, size in recipe.sizes().items():
        try:
            if (data_dir / rel).stat().st_size != size:
                return "parcial"
        except OSError:
            return "parcial"
    return "ok"


def _payload(recipe: ObodyRecipe) -> list[tuple[str, Path]]:
    """(ruta en Data, archivo preparado), en el mismo orden que recipe.sizes()."""
    root = recipe.cache() / "files"
    return [(rel, root / rel) for rel in [f["path"] for f in recipe.files] + list(recipe.texts)]


def has_cache(recipe: ObodyRecipe) -> bool:
    try:
        return all(src.stat().st_size == size
                   for (_, src), size in zip(_payload(recipe), recipe.sizes().values()))
    except OSError:
        return False


# -- Preparar --

def build(
    recipe: ObodyRecipe, archives: dict[tuple[int, int], Path], game_dir: Path,
    progress: Progress,
) -> None:
    """Prepara los archivos fuera de Skyrim. No toca nada del juego."""
    keys = {s.nexus_mod_id: (s.nexus_mod_id, s.nexus_file_id) for s in recipe.sources}
    if any(k not in archives for k in keys.values()):
        raise ObodyError("Faltan archivos por descargar.")
    work = bodies._pick_work_dir(game_dir, 512 * 1024 ** 2)
    new = CACHE_DIR / "nuevo"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    try:
        total = len(keys)
        progress(0, 100, "Descomprimiendo RaceMenu y OBody…")
        with ThreadPoolExecutor(3) as pool:
            jobs = pool.map(lambda m: extract_all(archives[keys[m]], work / str(m)), keys)
            for i, _ in enumerate(jobs, 1):
                progress(i * 70 // total, 100, f"Descomprimiendo… {i} de {total}")
        progress(75, 100, "Comprobando los archivos…")
        for f in recipe.files:
            src = work / str(f["source"]) / f["entry"]
            if not src.is_file() or sha256_file(src).upper() != f["sha256"].upper():
                raise ObodyError(f"{Path(f['entry']).name} no es el esperado.")
            dst = new / "files" / f["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        for rel, text in recipe.texts.items():
            dst = new / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(text.encode("utf-8"))
        for old in CACHE_DIR.iterdir():
            if old != new:
                shutil.rmtree(old, ignore_errors=True)
        os.replace(new, recipe.cache())
        progress(100, 100, "Preparado")
        log.info("OBODY: archivos preparados")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(new, ignore_errors=True)


# -- Copia de las partidas --

DOCUMENTS: Path | None = None       # solo para pruebas; si no, la carpeta de Windows


def saves_dir(game_dir: Path) -> Path:
    docs = DOCUMENTS
    if docs is None:
        buf = ctypes.create_unicode_buffer(260)
        docs = (Path(buf.value) if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
                == 0 and buf.value else Path.home() / "Documents")
    name = "Skyrim Special Edition GOG" if (game_dir / "Galaxy64.dll").is_file() \
        else "Skyrim Special Edition"
    return docs / "My Games" / name / "Saves"


def backup_saves(game_dir: Path) -> Path | None:
    """Copia las ultimas partidas y Plugins.txt antes de poner OBody. Devuelve la carpeta.

    Si no se puede copiar algo, no se sigue: mejor no poner OBody que ponerlo sin copia.
    """
    saves = saves_dir(game_dir)
    dest = game_dir / LAUNCHER_DIR / "copias" / time.strftime("partidas_%Y%m%d_%H%M%S")
    plugins = men.plugins_txt(game_dir)
    try:
        recent = (sorted(saves.glob("*.ess"), key=lambda p: p.stat().st_mtime)[-SAVES_KEPT:]
                  if saves.is_dir() else [])
        if not recent and not plugins.is_file():
            return None
        dest.mkdir(parents=True, exist_ok=True)
        for ess in recent:
            for f in (ess, ess.with_suffix(".skse")):
                if f.is_file():
                    shutil.copy2(f, dest / f.name)
        if plugins.is_file():
            shutil.copy2(plugins, dest / "Plugins.txt")
    except OSError as e:
        raise ObodyError(f"No se ha podido copiar tus partidas antes de ponerlo: {e}") from e
    log.info(f"OBODY: copia de {len(recent)} partidas en {dest}")
    return dest


# -- Poner y quitar --

def upgrade_cache(recipe: ObodyRecipe) -> bool:
    """Receta nueva con los mismos archivos de Nexus y otros textos: rehace lo
    preparado desde lo de la version anterior, sin volver a descargar."""
    if has_cache(recipe):
        return True
    if not CACHE_DIR.is_dir():
        return False
    for old in CACHE_DIR.iterdir():
        root = old / "files"
        if old == recipe.cache() or not root.is_dir():
            continue
        try:
            same = all((root / f["path"]).stat().st_size == f["size"] for f in recipe.files)
        except OSError:
            same = False
        if not same:
            continue
        new = CACHE_DIR / "nuevo"
        shutil.rmtree(new, ignore_errors=True)
        shutil.copytree(old, new)
        for rel, text in recipe.texts.items():
            dst = new / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(text.encode("utf-8"))
        os.replace(new, recipe.cache())
        shutil.rmtree(old, ignore_errors=True)
        log.info(f"OBODY: preparado de nuevo desde {old.name}, sin descargar")
        return has_cache(recipe)
    return False


def install(recipe: ObodyRecipe, data_dir: Path, progress: Progress = lambda c, t, m: None) -> None:
    """Pone la capa. Los plugins se activan lo ultimo, con todo ya en su sitio."""
    if not upgrade_cache(recipe):
        raise ObodyError("Hay que volver a preparar los archivos.")
    men._check_closed()
    game_dir = data_dir.parent
    journal = LayerJournal.load(game_dir) or LayerJournal.create(game_dir)
    mine = journal.last_by_path()
    for rel in [*recipe.plugins, "skse\\plugins\\skee64.dll", "skse\\plugins\\obody.dll"]:
        if (data_dir / rel).is_file() and rel.lower() not in mine:
            raise ObodyError(f"Ya tienes {Path(rel).stem} instalado por tu cuenta. "
                             "Quítalo primero si quieres que lo lleve el launcher.")
    if not mine:
        backup_saves(game_dir)
    bodies.copy_tracked(dict(_payload(recipe)), data_dir, journal, progress,
                        extra=recipe.paths())
    for plugin in recipe.plugins:
        men._set_plugin(plugin, game_dir, True)
    log.info("OBODY: puesto")


def remove(recipe: ObodyRecipe, data_dir: Path, *, forget: bool = True) -> list[str]:
    """Quita la capa y devuelve lo que habia debajo. Lista lo que no se ha podido tocar."""
    game_dir = data_dir.parent
    journal = LayerJournal.load(game_dir)
    if not journal:
        return []
    men._check_closed()
    for plugin in reversed(recipe.plugins):        # primero: nunca activo a medias
        men._set_plugin(plugin, game_dir, False)
    result = verifier.revert_pack(data_dir, journal, extra=recipe.paths())
    pending = {p for p, _ in result.errors} | {
        p for p, why in result.skipped if why != "ya no existe"}
    if pending:
        journal.entries = [e for e in journal.entries if e.data_path in pending]
        journal.save()
        log.warning(f"OBODY: sin tocar {sorted(pending)[:5]}")
    else:
        journal.clear()
        shutil.rmtree(journal.launcher_dir, ignore_errors=True)
    if forget:
        for rel in recipe.leftovers:
            (data_dir / rel).unlink(missing_ok=True)
    log.info(f"OBODY: quitado ({len(result.removed)} quitados, {len(result.restored)} devueltos)")
    return sorted(pending)
