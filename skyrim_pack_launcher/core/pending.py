"""Comprobación rápida de las fuentes instaladas, sin consultar Descargas."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from stat import S_ISREG

from .config import PackManifest, SourceArchive


def pending_sources(
    manifest: PackManifest, data_dir: Path, *,
    ignored_paths: Iterable[str] = (),
    required: Iterable[tuple[int, int]] = (),
) -> list[SourceArchive]:
    """Devuelve, en orden, fuentes incompletas y herramientas necesarias.

    El llamador conoce las rutas sustituidas por las capas activas y qué
    herramientas necesita la receta. Los índices de un subset aún contienen
    los archivos originales, por eso solo se recorren los assets visibles.
    """
    ignored = {p.replace("/", "\\").casefold() for p in ignored_paths}
    pending = set(required)
    for asset in manifest.assets:
        if asset.source_key in pending or asset.data_path.replace("/", "\\").casefold() in ignored:
            continue
        try:
            info = (data_dir / asset.data_path).stat()
            if S_ISREG(info.st_mode) and info.st_size == asset.size_bytes:
                continue
        except OSError:
            pass
        pending.add(asset.source_key)
    return [s for s in manifest.sources if (s.nexus_mod_id, s.nexus_file_id) in pending]
