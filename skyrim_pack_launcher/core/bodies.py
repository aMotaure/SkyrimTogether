"""Genera en el PC del jugador los mismos cuerpos y ropa del server con BodySlide.

BodySlide y sus datos salen de los archivos que cada jugador baja de Nexus. Se
ejecuta desde una carpeta temporal: en Skyrim solo se copian las mallas .nif.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

from .extractor import extract_tree
from .hasher import sha256_bytes, sha256_cached, sha256_file
from .journal import Journal, JournalEntry
from .safety import is_safe_target, validate_data_path
from .self_update import popen_clean

log = logging.getLogger("launcher")

FEMALE_BODY = "meshes\\actors\\character\\character assets\\femalebody_1.nif"
WORK_NAME = "SkyrimSW-cuerpos-tmp"
CACHE_DIR = Path.home() / ".skyrim_together_launcher" / "cuerpos"
NEEDED_BYTES = 5 * 1024 ** 3
STEP_TIMEOUT = 600

Progress = Callable[[int, int, str], None]


class BodiesError(RuntimeError):
    pass


@dataclass(frozen=True)
class BodiesRecipe:
    steps: list[dict[str, str]]
    output_choices: dict[str, str]
    tool_trees: list[dict]
    files: dict[str, int]          # ruta en Data (minusculas) -> bytes
    nude: dict                     # cuerpo de mujer sin ropa interior: preset y sus archivos
    outdated: dict[str, str]       # ruta -> sha de la malla defectuosa de la v1.6.0
    revision: str

    @classmethod
    def load(cls, path: Path) -> BodiesRecipe:
        data = path.read_bytes()
        raw = json.loads(data)
        recipe = cls(raw["steps"], raw["output_choices"], raw["tool_trees"], raw["files"],
                     raw["nude"], raw["outdated"], sha256_bytes(data)[:12])
        # Los personajes infantiles no se tocan nunca
        if any("child" in rel.lower() for rel in recipe.files):
            raise ValueError("La receta de cuerpos incluye archivos infantiles")
        if not set(recipe.nude["files"]) <= set(recipe.files):
            raise ValueError("La variante desnuda tiene archivos fuera de la receta")
        return recipe

    @property
    def cache(self) -> Path:
        """Las dos versiones del cuerpo de mujer, para cambiar sin volver a generar."""
        return CACHE_DIR / self.revision


def installed_count(recipe: BodiesRecipe, data_dir: Path) -> int:
    """Cuantas mallas de la receta hay puestas en Skyrim.

    Compara tamaños, y el contenido donde la v1.6.0 dejaba una malla mala igual de grande.
    """
    n = 0
    nude = recipe.nude["files"]
    for rel, size in recipe.files.items():
        try:
            target = data_dir / rel
            if target.stat().st_size not in (size, nude.get(rel, size)):
                continue
            n += rel not in recipe.outdated or sha256_cached(target) != recipe.outdated[rel]
        except OSError:
            pass
    return n


def is_nude(recipe: BodiesRecipe, data_dir: Path) -> bool:
    try:
        return (data_dir / FEMALE_BODY).stat().st_size == recipe.nude["files"][FEMALE_BODY]
    except OSError:
        return False


def _cached(recipe: BodiesRecipe, nude: bool, rel: str) -> Path:
    return recipe.cache / ("nude" if nude else "normal") / Path(rel).name


def has_cache(recipe: BodiesRecipe) -> bool:
    for nude, sizes in ((True, recipe.nude["files"]), (False, recipe.files)):
        for rel in recipe.nude["files"]:
            f = _cached(recipe, nude, rel)
            if not f.is_file() or f.stat().st_size != sizes[rel]:
                return False
    return True


def _save_cache(recipe: BodiesRecipe, normal: Path, nude: Path) -> None:
    shutil.rmtree(CACHE_DIR, ignore_errors=True)
    for is_nude_dir, src in ((False, normal), (True, nude)):
        for rel in recipe.nude["files"]:
            dst = _cached(recipe, is_nude_dir, rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, dst)


def _write_nude_preset(tool: Path, nude: dict) -> None:
    """Copia el preset del server y le añade quitar la ropa interior."""
    folder = tool / "SliderPresets"
    base = next(
        (p for f in sorted(folder.glob("*.xml"))
         for p in ElementTree.parse(f).getroot().iter("Preset")
         if p.get("name") == nude["base_preset"]), None)
    if base is None:
        raise BodiesError(f"No esta el preset {nude['base_preset']}.")
    base.set("name", nude["preset"])
    for name in nude["zaps"]:
        for size in ("small", "big"):
            ElementTree.SubElement(base, "SetSlider", name=name, size=size, value="100")
    root = ElementTree.Element("SliderPresets")
    root.append(base)
    ElementTree.ElementTree(root).write(
        folder / "SpanishWorld.xml", encoding="UTF-8", xml_declaration=True)


def _work_bases(game_dir: Path) -> list[Path]:
    return [Path.home() / ".skyrim_together_launcher", game_dir.parent, game_dir]


def remove_stale_work(game_dir: Path) -> None:
    """Borra lo que quedo si se cerro el launcher a mitad de generar los cuerpos."""
    for base in _work_bases(game_dir):
        work = base / WORK_NAME
        try:
            if work.is_dir() and time.time() - work.stat().st_mtime > 3600:
                shutil.rmtree(work, ignore_errors=True)
        except OSError:
            pass


def _pick_work_dir(game_dir: Path) -> Path:
    """Carpeta temporal con sitio y ruta simple (BodySlide no lleva bien los acentos)."""
    options = _work_bases(game_dir)
    free = 0
    for simple_only in (True, False):
        for base in options:
            if simple_only and not str(base).isascii():
                continue
            try:
                base.mkdir(parents=True, exist_ok=True)
                space = shutil.disk_usage(base).free
            except OSError:
                continue
            free = max(free, space)
            if space >= NEEDED_BYTES:
                return base / WORK_NAME
    raise BodiesError(
        f"Hacen falta 5 GB libres para generar los cuerpos y hay {free / 1024 ** 3:.1f} GB."
    )


def _merge_tree(src: Path, dst: Path) -> None:
    for f in src.rglob("*"):
        if f.is_file():
            target = dst / f.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(f, target)


def _write_config(tool: Path, out: Path, choices: dict[str, str]) -> None:
    cfg = tool / "Config.xml"
    text = cfg.read_text(encoding="utf-8-sig")
    # La barra final es obligatoria: sin ella escribe en "Datameshes"
    target = f"{out}\\".replace("&", "&amp;")
    text = text.replace("<WarnMissingGamePath>true", "<WarnMissingGamePath>false")
    text = text.replace("<BSATextureScan>true", "<BSATextureScan>false")
    for tag, value in (("TargetGame", "4"), ("GameDataPath", target), ("OutputDataPath", target)):
        text, n = re.subn(
            rf"<{tag}>[^<]*</{tag}>|<{tag}\s*/>",
            lambda _m, t=tag, v=value: f"<{t}>{v}</{t}>", text, count=1,
        )
        if not n:
            raise BodiesError(f"Config.xml de BodySlide sin {tag}")
    cfg.write_text(text, encoding="utf-8")
    rows = "".join(
        f"    <OutputChoice path={quoteattr(p)} choice={quoteattr(c)}/>\n"
        for p, c in choices.items()
    )
    (tool / "BuildSelection.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<BuildSelection>\n{rows}</BuildSelection>\n',
        encoding="utf-8",
    )


def _run_step(tool: Path, step: dict[str, str], tick: Callable[[], None]) -> None:
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7  # minimizada y sin quitar el foco
    proc = popen_clean(
        [str(tool / "BodySlide.exe"), "-gbuild", step["group"], "-p", step["preset"]],
        tool, startupinfo=info,
    )
    end = time.time() + STEP_TIMEOUT
    while proc.poll() is None:
        if time.time() > end:
            proc.kill()
            proc.wait()
            raise BodiesError(f"BodySlide no ha terminado ({step['label']}).")
        tick()
        time.sleep(0.5)
    log.info(f"BODIES: {step['label']} terminado (codigo {proc.returncode})")


def build(
    recipe: BodiesRecipe,
    archives: dict[tuple[int, int], Path],
    game_dir: Path,
    progress: Progress,
) -> Path:
    """Genera las mallas y devuelve la carpeta temporal; el resultado esta en <carpeta>/out."""
    work = _pick_work_dir(game_dir)
    shutil.rmtree(work, ignore_errors=True)
    try:
        trees = recipe.tool_trees
        missing = [t for t in trees if (t["nexus_mod_id"], t["nexus_file_id"]) not in archives]
        if missing:
            raise BodiesError("Faltan archivos por descargar.")
        done = 0
        progress(0, 100, "Descomprimiendo BodySlide y la ropa…")

        def unpack(i: int) -> Path:
            t = trees[i]
            dest = work / f"x{i}"
            extract_tree(archives[(t["nexus_mod_id"], t["nexus_file_id"])], dest, t["prefix"])
            return dest / t["prefix"]

        tools = work / "CalienteTools"
        with ThreadPoolExecutor(3) as pool:
            for src in pool.map(unpack, range(len(trees))):
                if not src.is_dir():
                    raise BodiesError(f"El archivo no trae lo esperado ({src.name}).")
                _merge_tree(src, tools / trees[done].get("into", "."))
                done += 1
                progress(done * 40 // len(trees), 100, f"Descomprimiendo… {done} de {len(trees)}")

        tool = tools / "BodySlide"
        out = work / "out"
        out.mkdir(parents=True, exist_ok=True)
        _write_config(tool, out, recipe.output_choices)

        total = len(recipe.files)
        for step in recipe.steps:
            def tick(s: dict[str, str] = step) -> None:
                n = sum(1 for _ in out.rglob("*.nif"))
                progress(40 + n * 50 // total, 100, f"Generando {s['label']}… {n} de {total}")
            _run_step(tool, step, tick)

        progress(90, 100, "Generando el cuerpo de mujer sin ropa interior…")
        nude_out = work / "nude"
        nude_out.mkdir()
        _write_nude_preset(tool, recipe.nude)
        _write_config(tool, nude_out, recipe.output_choices)
        _run_step(tool, {"label": "cuerpo de mujer sin ropa interior",
                         "group": recipe.nude["group"], "preset": recipe.nude["preset"]},
                  lambda: None)

        lost = [rel for rel in recipe.files if not (out / rel).is_file()]
        lost += [rel for rel in recipe.nude["files"] if not (nude_out / rel).is_file()]
        if lost:
            tail = ""
            logf = tool / "Log_BS.txt"
            if logf.is_file():
                tail = logf.read_text(encoding="utf-8", errors="replace")[-1500:]
            log.error(f"BODIES: faltan {len(lost)} mallas, p.ej. {lost[:5]}\n{tail}")
            raise BodiesError(f"BodySlide no ha generado {len(lost)} de {total} mallas.")
        odd = [rel for rel, size in recipe.files.items() if (out / rel).stat().st_size != size]
        odd += [rel for rel, size in recipe.nude["files"].items()
                if (nude_out / rel).stat().st_size != size]
        if odd:
            log.error(f"BODIES: {len(odd)} mallas con otro tamaño, p.ej. {odd[:5]}")
            raise BodiesError(f"{len(odd)} mallas no han salido como las del server.")
        _save_cache(recipe, out, nude_out)
        log.info(f"BODIES: {total} mallas generadas en {out}")
        return work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _put(
    src: Path, data_dir: Path, rel: str, journal: Journal, last: dict[str, JournalEntry],
) -> bool:
    """Copia una malla a Data apuntandola en el diario. False si ya estaba."""
    valid, norm = validate_data_path(rel)
    safe, target = is_safe_target(data_dir, norm) if valid else (False, None)
    if not safe:
        raise BodiesError(f"Ruta no valida: {rel}")
    sha = sha256_file(src)
    current = sha256_file(target) if target.is_file() else None
    if current == sha:
        return False
    own = last.get(norm.lower())
    if current and own and own.installed_sha256.upper() == current:
        # Lo puso el launcher: se cambia sin guardar otra copia
        _copy(src, target)
        own.installed_sha256 = sha
        own.exact = True
        return True
    if current:
        backup = journal.backup_existing(data_dir, norm)
        journal.record_replaced(norm, sha, current, backup or "")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        journal.record_created(norm, sha)
    last[norm.lower()] = journal.entries[-1]
    _copy(src, target)
    return True


def _copy(src: Path, target: Path) -> None:
    """Copia entera o nada: nunca deja una malla cortada."""
    tmp = target.with_name(target.name + ".sw-nuevo")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def install(
    recipe: BodiesRecipe, out: Path, data_dir: Path, progress: Progress, nude: bool = False,
) -> tuple[Journal, int]:
    """Copia las mallas a Data apuntandolas en el diario, para poder desinstalarlas."""
    journal = Journal.load(data_dir.parent) or Journal.create(data_dir.parent)
    last = journal.last_by_path()
    total = len(recipe.files)
    copied = 0
    try:
        for i, rel in enumerate(recipe.files, 1):
            src = _cached(recipe, True, rel) if nude and rel in recipe.nude["files"] else out / rel
            copied += _put(src, data_dir, rel, journal, last)
            if i % 25 == 0:
                progress(90 + i * 10 // total, 100, f"Copiando a Skyrim… {i} de {total}")
            if i % 400 == 0:
                journal.save()
    finally:
        journal.save()
    log.info(f"BODIES: {copied} mallas copiadas, {total - copied} ya estaban (desnuda={nude})")
    return journal, copied


def set_nude(recipe: BodiesRecipe, data_dir: Path, nude: bool) -> Journal:
    """Cambia solo el cuerpo de mujer, con o sin ropa interior. Los dos archivos o ninguno."""
    journal = Journal.load(data_dir.parent) or Journal.create(data_dir.parent)
    entries = [replace(e) for e in journal.entries]
    before = {}
    for rel in recipe.nude["files"]:
        target = data_dir / rel
        before[target] = target.read_bytes() if target.is_file() else None
    try:
        last = journal.last_by_path()
        for rel in recipe.nude["files"]:
            _put(_cached(recipe, nude, rel), data_dir, rel, journal, last)
        journal.save()
    except Exception:
        for target, data in before.items():
            if data is None:
                target.unlink(missing_ok=True)
            elif target.read_bytes() != data:
                target.write_bytes(data)
        journal.entries = entries
        raise
    log.info(f"BODIES: cuerpo de mujer desnuda={nude}")
    return journal
