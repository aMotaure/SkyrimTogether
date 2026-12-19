"""Auto-update para scripts de Together But Better (repo de Tony)."""
from __future__ import annotations

import json
import logging
import urllib.request
from pathlib import Path

log = logging.getLogger("launcher")

TBB_REPO = "tqluengo/skyrim-together-but-better-setup"
TBB_BRANCH = "main"
TBB_API_URL = f"https://api.github.com/repos/{TBB_REPO}/commits/{TBB_BRANCH}"
TBB_RAW_BASE = f"https://raw.githubusercontent.com/{TBB_REPO}/{TBB_BRANCH}"

TBB_FILES = [
    "Install.cmd",
    "Install-SkyrimTogetherButBetter.ps1",
    "Uninstall.cmd",
    "Uninstall-SkyrimTogetherButBetter.ps1",
    "LEEME.txt",
]

STATE_FILE = "tbb_state.json"
_USER_DATA = Path.home() / ".skyrim_together_launcher"


def _state_path(base_dir: Path) -> Path:
    _USER_DATA.mkdir(parents=True, exist_ok=True)
    new = _USER_DATA / STATE_FILE
    old = base_dir / STATE_FILE
    if old.is_file() and not new.is_file():
        try:
            old.rename(new)
        except Exception:
            pass
    if old.is_file():
        try:
            old.unlink()
        except Exception:
            pass
    return new


def _load_state(base_dir: Path) -> dict:
    p = _state_path(base_dir)
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_state(base_dir: Path, state: dict) -> None:
    p = _state_path(base_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2), encoding="utf-8")


def check_tbb_update(base_dir: Path) -> tuple[bool, str, str]:
    """Comprueba si hay commits nuevos en el repo de TBB.

    Returns (needs_update, remote_sha, local_sha).
    """
    state = _load_state(base_dir)
    local_sha = state.get("commit_sha", "")

    try:
        req = urllib.request.Request(
            TBB_API_URL,
            headers={"Accept": "application/vnd.github.v3+json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        remote_sha = data.get("sha", "")
        log.info(f"TBB: local={local_sha[:8] or 'ninguno'}, remoto={remote_sha[:8]}")
        needs = bool(remote_sha and remote_sha != local_sha)
        return needs, remote_sha, local_sha
    except Exception as e:
        log.warning(f"TBB: error al comprobar: {e}")
        return False, "", local_sha


def download_tbb_scripts(base_dir: Path, commit_sha: str) -> list[str]:
    """Descarga los scripts de TBB desde GitHub raw.

    Returns lista de archivos descargados.
    """
    tbb_dir = get_tbb_dir(base_dir)
    tbb_dir.mkdir(parents=True, exist_ok=True)

    downloaded: list[str] = []
    for fname in TBB_FILES:
        url = f"{TBB_RAW_BASE}/{fname}"
        dest = tbb_dir / fname
        try:
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            dest.write_bytes(data)
            downloaded.append(fname)
            log.info(f"TBB: descargado {fname} ({len(data)} bytes)")
        except Exception as e:
            log.warning(f"TBB: error descargando {fname}: {e}")

    if downloaded:
        _save_state(base_dir, {"commit_sha": commit_sha})
        log.info(f"TBB: actualizado a {commit_sha[:8]}, {len(downloaded)} archivos")

    return downloaded


def get_tbb_dir(base_dir: Path) -> Path:
    new_dir = _USER_DATA / "SkyrimTogetherButBetter"
    old_dir = base_dir / "SkyrimTogetherButBetter"
    if old_dir.is_dir() and not new_dir.is_dir():
        try:
            import shutil
            shutil.move(str(old_dir), str(new_dir))
        except Exception:
            return old_dir
    elif old_dir.is_dir() and new_dir.is_dir():
        try:
            import shutil
            shutil.rmtree(old_dir, ignore_errors=True)
        except Exception:
            pass
    return new_dir


def is_tbb_installed(base_dir: Path) -> bool:
    tbb_dir = get_tbb_dir(base_dir)
    return (tbb_dir / "Install.cmd").is_file()
