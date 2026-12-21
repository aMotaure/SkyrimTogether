"""Diario de operaciones — registra cada archivo creado/reemplazado para revertir."""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Literal

LAUNCHER_DIR = ".skyrim-pack-launcher"
JOURNAL_FILE = "journal.json"
BACKUP_DIR = "backups"


@dataclass
class JournalEntry:
    op: Literal["created", "replaced"]
    data_path: str
    installed_sha256: str
    original_sha256: str | None = None
    backup_rel: str | None = None
    timestamp: float = 0.0
    exact: bool = False     # installed_sha256 es el del archivo copiado (desde v1.6.2)
    previous_sha256: str | None = None  # lo nuestro que habia antes, mientras dura un cambio

    def __post_init__(self) -> None:
        if self.timestamp == 0.0:
            self.timestamp = time.time()


@dataclass
class Journal:
    game_dir: Path
    started: float = 0.0
    completed: float | None = None
    entries: list[JournalEntry] = field(default_factory=list)
    _dirty: bool = field(default=False, repr=False)

    @property
    def launcher_dir(self) -> Path:
        return self.game_dir / LAUNCHER_DIR

    @property
    def backup_dir(self) -> Path:
        return self.launcher_dir / BACKUP_DIR

    @property
    def journal_path(self) -> Path:
        return self.launcher_dir / JOURNAL_FILE

    def ensure_dirs(self) -> None:
        self.launcher_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(exist_ok=True)

    def record_created(self, data_path: str, sha256: str) -> None:
        self.entries.append(JournalEntry(
            op="created", data_path=data_path, installed_sha256=sha256, exact=True,
        ))
        self._dirty = True

    def record_replaced(
        self, data_path: str, installed_sha256: str,
        original_sha256: str, backup_rel: str
    ) -> None:
        self.entries.append(JournalEntry(
            op="replaced", data_path=data_path,
            installed_sha256=installed_sha256,
            original_sha256=original_sha256,
            backup_rel=backup_rel,
            exact=True,
        ))
        self._dirty = True

    def backup_existing(self, data_dir: Path, data_path: str) -> str | None:
        src = data_dir / data_path
        if not src.is_file():
            return None
        rel = data_path.replace("\\", "/")
        dst = self.backup_dir / rel
        n = 1
        while dst.exists():
            dst = self.backup_dir / f"{rel}.{n}"
            n += 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        return dst.relative_to(self.backup_dir).as_posix()

    def save(self) -> None:
        self.ensure_dirs()
        payload = {
            "version": 1,
            "game_dir": str(self.game_dir),
            "started": self.started,
            "completed": self.completed,
            "entries": [
                {k: v for k, v in asdict(e).items() if k != "previous_sha256" or v}
                for e in self.entries],
        }
        tmp = self.journal_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.journal_path)
        self._dirty = False

    @classmethod
    def load(cls, game_dir: Path) -> Journal | None:
        jp = cls(game_dir=game_dir).journal_path
        if not jp.is_file():
            return None
        with open(jp, "r", encoding="utf-8") as f:
            raw = json.load(f)
        j = cls(game_dir=game_dir, started=raw["started"],
                completed=raw.get("completed"))
        for e in raw.get("entries", []):
            j.entries.append(JournalEntry(**e))
        return j

    @classmethod
    def create(cls, game_dir: Path) -> Journal:
        j = cls(game_dir=game_dir, started=time.time())
        j.ensure_dirs()
        j.save()
        return j

    def mark_complete(self) -> None:
        self.completed = time.time()
        self.save()

    def is_complete(self) -> bool:
        return self.completed is not None

    def clear(self) -> None:
        self.entries.clear()
        if self.journal_path.is_file():
            self.journal_path.unlink()
        if self.backup_dir.is_dir():
            shutil.rmtree(self.backup_dir, ignore_errors=True)

    def last_by_path(self) -> dict[str, JournalEntry]:
        """Ultima operacion de cada ruta (en minusculas)."""
        return {e.data_path.lower(): e for e in self.entries}

    def created_paths(self) -> set[str]:
        return {e.data_path for e in self.entries if e.op == "created"}

    def replaced_paths(self) -> dict[str, JournalEntry]:
        result: dict[str, JournalEntry] = {}
        for e in self.entries:
            if e.op == "replaced":
                result[e.data_path] = e
        return result
