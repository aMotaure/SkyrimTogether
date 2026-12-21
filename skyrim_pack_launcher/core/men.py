"""Hombres sin ropa interior (opcional): The New Gentleman, piel a juego y cuerpo HIMBO.

Es una capa encima del pack y de los cuerpos, con su propio diario: al quitarla vuelve
exactamente lo que habia debajo. Los archivos salen de lo que cada jugador baja de Nexus
y se guardan preparados, para poder ponerla y quitarla sin descargar ni generar otra vez.
Los personajes infantiles quedan fuera: ni la receta los toca ni TNG les afecta.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import bodies, verifier
from .config import SourceArchive
from .extractor import extract_tree
from .hasher import sha256_bytes, sha256_file
from .installer import GameRunningError
from .journal import LAUNCHER_DIR, Journal

log = logging.getLogger("launcher")

CACHE_DIR = Path.home() / ".skyrim_together_launcher" / "hombres"
LAYER = "hombres"
GROUP = "SpanishWorld hombres"
NEEDED_BYTES = 2 * 1024 ** 3
SKELETONS = tuple(rf"meshes\actors\character\character assets\{n}.nif"
                  for n in ("skeleton", "skeletonbeast"))

Progress = Callable[[int, int, str], None]
State = str     # "no" | "parcial" | "ok"


class MenError(RuntimeError):
    pass


class LayerJournal(Journal):
    """Diario propio de esta capa, con sus copias aparte de las del pack."""

    @property
    def launcher_dir(self) -> Path:
        return self.game_dir / LAUNCHER_DIR / LAYER


@dataclass(frozen=True)
class MenRecipe:
    sources: list[SourceArchive]
    trees: list[tuple[int, str]]            # (mod de Nexus, carpeta que se extrae)
    files: list[dict]                       # source, entry, path, size, sha256
    texts: dict[str, str]                   # ruta en Data -> contenido
    body: dict                              # proyecto de BodySlide y sus mallas
    plugin: str
    leftovers: list[str]                    # lo que crea el propio TNG al jugar
    bodyslide_source: tuple[int, int]
    revision: str

    @classmethod
    def load(cls, path: Path) -> MenRecipe:
        data = path.read_bytes()
        raw = json.loads(data)
        sources = [SourceArchive(
            s["nexus_mod_id"], s["nexus_file_id"], s["archive"], s["archive_sha256"],
            s["archive_size"], s["label"], s["nexus_url"], 0, optional=True, tool=True,
        ) for s in raw["sources"]]
        recipe = cls(sources, [(m, p) for m, p in raw["trees"]], raw["files"], raw["texts"],
                     raw["body"], raw["plugin"], raw["leftovers"],
                     tuple(raw["bodyslide_source"]), sha256_bytes(data)[:12])
        if any("child" in rel.lower() for rel in recipe.sizes()):
            raise ValueError("La receta de hombres incluye archivos infantiles")
        if not any("ExcludeRace" in t for t in recipe.texts.values()):
            raise ValueError("La receta de hombres no excluye las razas infantiles")
        return recipe

    def sizes(self) -> dict[str, int]:
        """ruta en Data (minusculas) -> bytes de todo lo que se instala."""
        return ({f["path"].lower(): f["size"] for f in self.files}
                | {rel.lower(): len(text.encode("utf-8")) for rel, text in self.texts.items()}
                | {rel.lower(): size for rel, size in self.body["files"].items()})

    def paths(self) -> frozenset[str]:
        return frozenset(self.sizes())

    def cache(self) -> Path:
        return CACHE_DIR / self.revision


# -- Plugins.txt --

def plugins_txt(game_dir: Path) -> Path:
    name = "Skyrim Special Edition"
    if (game_dir / "Galaxy64.dll").is_file():
        name += " GOG"
    base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(base) / name / "Plugins.txt"


def _plugin_name(line: bytes) -> bytes:
    return line.strip().removeprefix(b"\xef\xbb\xbf").lstrip(b"*").lower()


def plugin_active(plugin: str, game_dir: Path) -> bool:
    try:
        lines = plugins_txt(game_dir).read_bytes().splitlines()
    except OSError:
        return False
    return b"*" + plugin.lower().encode() in (
        x.strip().removeprefix(b"\xef\xbb\xbf").lower() for x in lines)


def _set_plugin(plugin: str, game_dir: Path, on: bool) -> None:
    """Activa o quita solo nuestra linea; las demas no cambian."""
    path = plugins_txt(game_dir)
    old = path.read_bytes() if path.is_file() else b""
    name = plugin.lower().encode()
    lines = [x for x in old.splitlines(keepends=True) if _plugin_name(x) != name]
    if on:
        if lines and not lines[-1].endswith((b"\n", b"\r")):
            lines[-1] += b"\r\n"
        lines.append(b"*" + plugin.encode() + b"\r\n")
    new = b"".join(lines)
    if new == old:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".sw-nuevo")
    tmp.write_bytes(new)
    os.replace(tmp, path)


# -- Estado --

def state(recipe: MenRecipe, data_dir: Path) -> State:
    journal = LayerJournal.load(data_dir.parent)
    if not journal or not journal.entries:
        return "no"
    if recipe.plugin.lower() not in journal.last_by_path() or \
            any(e.previous_sha256 for e in journal.entries) or \
            not plugin_active(recipe.plugin, data_dir.parent):
        return "parcial"
    for rel, size in recipe.sizes().items():
        try:
            if (data_dir / rel).stat().st_size != size:
                return "parcial"
        except OSError:
            return "parcial"
    return "ok"


def has_cache(recipe: MenRecipe, style: str) -> bool:
    try:
        return all(src.stat().st_size == size
                   for (_, src), size in zip(_payload(recipe, style), recipe.sizes().values()))
    except OSError:
        return False


def _payload(recipe: MenRecipe, style: str) -> list[tuple[str, Path]]:
    """(ruta en Data, archivo preparado), en el mismo orden que recipe.sizes()."""
    root = recipe.cache()
    out = [(rel, root / "files" / rel) for rel in
           [f["path"] for f in recipe.files] + list(recipe.texts)]
    return out + [(rel, root / "body" / style / Path(rel).name) for rel in recipe.body["files"]]


# -- Preparar --

def build(
    recipe: MenRecipe, body_recipe: bodies.BodiesRecipe, archives: dict[tuple[int, int], Path],
    game_dir: Path, progress: Progress,
) -> None:
    """Prepara los archivos fuera de Skyrim. No toca nada del juego."""
    keys = {s.nexus_mod_id: (s.nexus_mod_id, s.nexus_file_id) for s in recipe.sources}
    if any(k not in archives for k in [*keys.values(), recipe.bodyslide_source]):
        raise MenError("Faltan archivos por descargar.")
    himbo = next(s for s in recipe.sources if s.nexus_mod_id not in {m for m, _ in recipe.trees})
    work = bodies._pick_work_dir(game_dir, NEEDED_BYTES)
    new = CACHE_DIR / "nuevo"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    try:
        total = len(recipe.trees)
        progress(0, 100, "Descomprimiendo los archivos…")
        with ThreadPoolExecutor(3) as pool:
            jobs = pool.map(lambda t: extract_tree(
                archives[keys[t[0]]], work / "x" / str(t[0]), t[1]), recipe.trees)
            for i, _ in enumerate(jobs, 1):
                progress(i * 50 // total, 100, f"Descomprimiendo… {i} de {total}")
        progress(50, 100, "Comprobando los archivos…")
        for f in recipe.files:
            src = work / "x" / str(f["source"]) / f["entry"]
            if not src.is_file() or sha256_file(src).upper() != f["sha256"].upper():
                raise MenError(f"{Path(f['entry']).name} no es el esperado.")
            dst = new / "files" / f["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(src, dst)
        for rel, text in recipe.texts.items():
            dst = new / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(text.encode("utf-8"))

        progress(65, 100, "Preparando el cuerpo de hombre…")
        for n, key in enumerate((recipe.bodyslide_source, keys[himbo.nexus_mod_id])):
            extract_tree(archives[key], work / f"t{n}", "CalienteTools")
            bodies._merge_tree(work / f"t{n}" / "CalienteTools", work / "CalienteTools")
        tool = work / "CalienteTools" / "BodySlide"
        project = recipe.body["project"]
        (tool / "SliderGroups" / "SpanishWorld-hombres.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<SliderGroups>\n'
            f'    <Group name="{GROUP}"><Member name="{project}"/></Group>\n</SliderGroups>\n',
            encoding="utf-8")
        for i, (style, info) in enumerate(body_recipe.styles.items()):
            progress(70 + i * 10, 100, f"Generando el cuerpo de hombre «{info['label']}»…")
            out = work / "out" / style
            out.mkdir(parents=True)
            bodies._write_presets(tool, body_recipe, style, only=recipe.body["preset"])
            bodies._write_config(tool, out, {recipe.body["output"]: project})
            bodies._run_step(tool, {
                "label": f"cuerpo de hombre {style}", "group": GROUP,
                "preset": bodies.OWN_PRESET + recipe.body["preset"]}, lambda: None)
            for rel, size in recipe.body["files"].items():
                src = out / rel
                if not src.is_file() or src.stat().st_size != size:
                    raise MenError("BodySlide no ha generado bien el cuerpo de hombre.")
                dst = new / "body" / style / Path(rel).name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(src, dst)
        for old in CACHE_DIR.iterdir():
            if old != new:
                shutil.rmtree(old, ignore_errors=True)
        os.replace(new, recipe.cache())
        log.info("HOMBRES: archivos preparados")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(new, ignore_errors=True)


# -- Poner y quitar --

def _check_closed() -> None:
    if verifier.is_game_process_running():
        raise GameRunningError("Skyrim o Together están en ejecución")


def install(
    recipe: MenRecipe, data_dir: Path, style: str, progress: Progress = lambda c, t, m: None,
) -> None:
    """Pone la capa. El plugin se activa lo ultimo, con todo ya en su sitio."""
    if not has_cache(recipe, style):
        raise MenError("Hay que volver a preparar los archivos.")
    _check_closed()
    for rel in SKELETONS:
        try:
            ok = b"NPC GenitalsBase" in (data_dir / rel).read_bytes()
        except OSError:
            ok = False
        if not ok:
            raise MenError("Falta el esqueleto de los cuerpos. Reinstala los cuerpos.")
    game_dir = data_dir.parent
    journal = LayerJournal.load(game_dir)
    if journal is None:
        journal = LayerJournal.create(game_dir)
        theirs = journal.launcher_dir / "suyos.json"
        if not theirs.is_file():    # lo que ya era del jugador antes de la primera vez
            kept = [rel for rel in recipe.leftovers if (data_dir / rel).exists()]
            theirs.write_text(json.dumps(kept), encoding="utf-8")
    if (data_dir / recipe.plugin).is_file() and recipe.plugin.lower() not in journal.last_by_path():
        raise MenError("Ya tienes The New Gentleman instalado por tu cuenta. "
                       "Quítalo primero si quieres que lo lleve el launcher.")
    bodies.copy_tracked(dict(_payload(recipe, style)), data_dir, journal, progress,
                        extra=recipe.paths())
    _set_plugin(recipe.plugin, game_dir, True)
    log.info(f"HOMBRES: puesto (estilo {style})")


def remove(recipe: MenRecipe, data_dir: Path, *, forget: bool = True) -> list[str]:
    """Quita la capa y devuelve lo que habia debajo. Lista lo que no se ha podido tocar.

    `forget`: tambien borra los ajustes que crea TNG al jugar.
    """
    game_dir = data_dir.parent
    journal = LayerJournal.load(game_dir)
    if not journal:
        return []
    _check_closed()
    _set_plugin(recipe.plugin, game_dir, False)     # primero: nunca activo a medias
    try:
        theirs = set(json.loads((journal.launcher_dir / "suyos.json").read_text("utf-8")))
    except (OSError, ValueError):
        theirs = set(recipe.leftovers)      # sin dato: no se borra nada
    result = verifier.revert_pack(data_dir, journal, extra=recipe.paths())
    pending = {p for p, _ in result.errors} | {
        p for p, why in result.skipped if why != "ya no existe"}
    if pending:
        journal.entries = [e for e in journal.entries if e.data_path in pending]
        journal.save()
        log.warning(f"HOMBRES: sin tocar {sorted(pending)[:5]}")
    else:
        journal.clear()
        shutil.rmtree(journal.launcher_dir, ignore_errors=True)
        if not forget:      # se vuelve a poner enseguida: se recuerda lo que era suyo
            journal.launcher_dir.mkdir(parents=True, exist_ok=True)
            (journal.launcher_dir / "suyos.json").write_text(
                json.dumps(sorted(theirs)), encoding="utf-8")
    if forget:
        for rel in recipe.leftovers:
            if rel not in theirs:
                (data_dir / rel).unlink(missing_ok=True)
    log.info(f"HOMBRES: quitado ({len(result.removed)} quitados, {len(result.restored)} devueltos)")
    return sorted(pending)
