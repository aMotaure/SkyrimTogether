"""Parseo del lock.json y CSV de assets — modelo de datos del pack."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field, replace
from pathlib import Path


ALLOWED_EXTENSIONS = frozenset((".dds", ".nif", ".tri"))


@dataclass(frozen=True)
class SourceArchive:
    nexus_mod_id: int
    nexus_file_id: int
    archive: str
    archive_sha256: str
    archive_size: int
    label: str
    nexus_url: str
    asset_count: int
    optional: bool = False
    tool: bool = False     # se usa para generar/instalar, no trae assets del pack


@dataclass(frozen=True)
class Asset:
    nexus_mod_id: int
    nexus_file_id: int
    archive_entry: str
    data_path: str          # ruta relativa dentro de Data/
    size_bytes: int
    sha256: str

    @property
    def source_key(self) -> tuple[int, int]:
        return (self.nexus_mod_id, self.nexus_file_id)


@dataclass
class PackManifest:
    pack_name: str
    schema_version: int
    mod_count: int
    archive_count: int
    asset_count: int
    installed_bytes: int
    download_bytes: float
    allowed_extensions: list[str]
    asset_manifest_sha256: str
    recorded_game_exe_version: str
    sources: list[SourceArchive] = field(default_factory=list)
    assets: list[Asset] = field(default_factory=list)
    _source_index: dict[tuple[int, int], SourceArchive] = field(
        default_factory=dict, repr=False
    )
    _assets_by_source: dict[tuple[int, int], list[Asset]] = field(
        default_factory=dict, repr=False
    )

    def source_for(self, mod_id: int, file_id: int) -> SourceArchive | None:
        return self._source_index.get((mod_id, file_id))

    def assets_for_source(self, mod_id: int, file_id: int) -> list[Asset]:
        return self._assets_by_source.get((mod_id, file_id), [])

    def subset(self, sources: list[SourceArchive]) -> PackManifest:
        keys = {(s.nexus_mod_id, s.nexus_file_id) for s in sources}
        assets = [a for a in self.assets if a.source_key in keys]
        return replace(
            self, sources=list(sources), assets=assets,
            asset_count=len(assets), archive_count=len(sources),
            mod_count=len({s.nexus_mod_id for s in sources}),
        )

    def core(self) -> PackManifest:
        """Pack base sin los mods opcionales (cuerpos)."""
        return self.subset([s for s in self.sources if not s.optional])

    def optional_sources(self) -> list[SourceArchive]:
        return [s for s in self.sources if s.optional]

    def archive_by_sha256(self, sha: str) -> SourceArchive | None:
        sha_upper = sha.upper()
        for s in self.sources:
            if s.archive_sha256.upper() == sha_upper:
                return s
        return None


def load_lock(lock_path: Path) -> PackManifest:
    with open(lock_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    sources: list[SourceArchive] = []
    for s in raw["sources"]:
        sources.append(SourceArchive(
            nexus_mod_id=s["nexus_mod_id"],
            nexus_file_id=s["nexus_file_id"],
            archive=s["archive"],
            archive_sha256=s["archive_sha256"],
            archive_size=s["archive_size"],
            label=s["label"],
            nexus_url=s["nexus_url"],
            asset_count=s["asset_count"],
            optional=bool(s.get("optional", False)),
            tool=bool(s.get("tool", False)),
        ))

    manifest = PackManifest(
        pack_name=raw["pack"],
        schema_version=raw["schema_version"],
        mod_count=raw["mod_count"],
        archive_count=raw["archive_count"],
        asset_count=raw["asset_count"],
        installed_bytes=raw["installed_bytes"],
        download_bytes=raw["download_bytes"],
        allowed_extensions=raw["allowed_extensions"],
        asset_manifest_sha256=raw["asset_manifest_sha256"],
        recorded_game_exe_version=raw["recorded_game_exe_version"],
        sources=sources,
    )
    for s in sources:
        manifest._source_index[(s.nexus_mod_id, s.nexus_file_id)] = s
    return manifest


def load_assets(csv_path: Path, manifest: PackManifest) -> PackManifest:
    assets: list[Asset] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            a = Asset(
                nexus_mod_id=int(row["nexus_mod_id"]),
                nexus_file_id=int(row["nexus_file_id"]),
                archive_entry=row["archive_entry"],
                data_path=row["data_path"],
                size_bytes=int(row["size_bytes"]),
                sha256=row["sha256"],
            )
            assets.append(a)
            manifest._assets_by_source.setdefault(a.source_key, []).append(a)

    manifest.assets = assets
    return manifest


def load_pack(lock_path: Path, csv_path: Path) -> PackManifest:
    manifest = load_lock(lock_path)
    load_assets(csv_path, manifest)
    if len(manifest.assets) != manifest.asset_count:
        raise ValueError(
            f"CSV tiene {len(manifest.assets)} assets, "
            f"lock espera {manifest.asset_count}"
        )
    return manifest
