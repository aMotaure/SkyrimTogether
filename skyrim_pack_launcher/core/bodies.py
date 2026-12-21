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
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import quoteattr

from .extractor import extract_tree
from .hasher import sha256_file
from .journal import Journal
from .safety import is_safe_target, validate_data_path
from .self_update import popen_clean

log = logging.getLogger("launcher")

FEMALE_BODY = "meshes\\actors\\character\\character assets\\femalebody_1.nif"
WORK_NAME = "SkyrimSW-cuerpos-tmp"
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

    @classmethod
    def load(cls, path: Path) -> BodiesRecipe:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(raw["steps"], raw["output_choices"], raw["tool_trees"], raw["files"])


def installed_count(recipe: BodiesRecipe, data_dir: Path) -> int:
    """Cuantas mallas de la receta hay puestas en Skyrim (compara tamaños)."""
    n = 0
    for rel, size in recipe.files.items():
        try:
            n += (data_dir / rel).stat().st_size == size
        except OSError:
            pass
    return n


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
                _merge_tree(src, tools)
                done += 1
                progress(done * 8, 100, f"Descomprimiendo… {done} de {len(trees)}")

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

        lost = [rel for rel in recipe.files if not (out / rel).is_file()]
        if lost:
            tail = ""
            logf = tool / "Log_BS.txt"
            if logf.is_file():
                tail = logf.read_text(encoding="utf-8", errors="replace")[-1500:]
            log.error(f"BODIES: faltan {len(lost)} mallas, p.ej. {lost[:5]}\n{tail}")
            raise BodiesError(f"BodySlide no ha generado {len(lost)} de {total} mallas.")
        log.info(f"BODIES: {total} mallas generadas en {out}")
        return work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def install(
    recipe: BodiesRecipe, out: Path, data_dir: Path, progress: Progress,
) -> tuple[Journal, int]:
    """Copia las mallas a Data apuntandolas en el diario, para poder desinstalarlas."""
    journal = Journal.load(data_dir.parent) or Journal.create(data_dir.parent)
    total = len(recipe.files)
    copied = 0
    try:
        for i, rel in enumerate(recipe.files, 1):
            valid, norm = validate_data_path(rel)
            safe, target = is_safe_target(data_dir, norm) if valid else (False, None)
            if not safe:
                raise BodiesError(f"Ruta no valida: {rel}")
            src = out / rel
            sha = sha256_file(src)
            if target.is_file():
                current = sha256_file(target)
                if current == sha:
                    continue
                backup = journal.backup_existing(data_dir, norm)
                journal.record_replaced(norm, sha, current, backup or "")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                journal.record_created(norm, sha)
            shutil.copy2(src, target)
            copied += 1
            if i % 25 == 0:
                progress(90 + i * 10 // total, 100, f"Copiando a Skyrim… {i} de {total}")
    finally:
        journal.save()
    log.info(f"BODIES: {copied} mallas copiadas, {total - copied} ya estaban")
    return journal, copied
