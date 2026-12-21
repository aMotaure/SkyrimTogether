"""SHA-256 de archivos con soporte de progreso."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

CHUNK = 1 << 20  # 1 MiB


def sha256_file(
    path: Path,
    *,
    progress_cb: Callable[[int], None] | None = None,
) -> str:
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
            if progress_cb:
                progress_cb(total)
    return h.hexdigest().upper()


_cache: dict[tuple[str, int, int], str] = {}


def sha256_cached(path: Path) -> str:
    """Como sha256_file, pero no relee un archivo que no ha cambiado."""
    st = path.stat()
    key = (str(path).lower(), st.st_size, st.st_mtime_ns)
    if key not in _cache:
        _cache[key] = sha256_file(path)
    return _cache[key]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def verify_hash(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    actual = sha256_file(path)
    return actual.upper() == expected.upper()
