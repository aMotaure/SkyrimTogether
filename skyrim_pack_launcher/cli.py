"""CLI del Skyrim Together Visual Pack Launcher."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .core.config import load_pack, PackManifest
from .core.detector import detect_skyrim, GameInfo
from .core.hasher import sha256_file, verify_hash
from .core.importer import scan_downloads, verify_archive
from .core.installer import (
    install_pack, simulate_install, GameRunningError, CancelledError,
)
from .core.journal import Journal, LAUNCHER_DIR
from .core.launcher import find_together_exe, launch_together, TOGETHER_GUIDE
from .core.nexus import DownloadTracker, open_nexus_page, watch_download_folder
from .core.safety import is_game_process_running
from .core.verifier import verify_pack, repair_pack, revert_pack


def _data_dir() -> Path:
    return Path(__file__).parent.parent / "data"


def _load_manifest() -> PackManifest:
    d = _data_dir()
    return load_pack(d / "SkyrimT-Pack-v23.lock.json", d / "SkyrimT-Assets-v23.csv")


def _progress(current: int, total: int) -> None:
    pct = current * 100 // total if total else 0
    print(f"\r  [{pct:3d}%] {current}/{total}", end="", flush=True)


def _progress_install(fase: str, current: int, total: int) -> None:
    pct = current * 100 // total if total else 0
    print(f"\r  {fase}: [{pct:3d}%] {current}/{total}", end="", flush=True)


def cmd_detect(args: argparse.Namespace) -> None:
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ No se encontró Skyrim Special Edition.")
        if not manual:
            print("  Usa --path para indicar la carpeta manualmente.")
        sys.exit(1)

    print(f"✓ Skyrim SE encontrado")
    print(f"  Carpeta:  {info.game_dir}")
    print(f"  Data:     {info.data_dir}")
    print(f"  Versión:  {info.exe_version}")
    print(f"  Together: {info.together_exe or 'no encontrado'}")

    if is_game_process_running():
        print("  ⚠ El juego está en ejecución")


def cmd_status(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    print(f"Pack: {manifest.pack_name}")
    print(f"Mods: {manifest.mod_count} | Archivos: {manifest.archive_count} | Assets: {manifest.asset_count}")
    print(f"Tamaño instalado: {manifest.installed_bytes / (1024**3):.1f} GB")
    print(f"Tamaño descarga:  {manifest.download_bytes / (1024**3):.1f} GB")
    print()

    journal = Journal.load(info.game_dir)
    if journal:
        status = "completa" if journal.is_complete() else "incompleta"
        print(f"Instalación anterior: {status} ({len(journal.entries)} operaciones)")
    else:
        print("Sin instalación previa registrada")


def cmd_import(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"✗ Carpeta no encontrada: {folder}")
        sys.exit(1)

    print(f"Buscando archivos del pack en {folder}...")
    found = scan_downloads(folder, manifest, progress_cb=_progress)
    print()

    if found:
        print(f"✓ Encontrados {len(found)}/{manifest.archive_count} archivos:")
        for key, path in found.items():
            src = manifest.source_for(*key)
            print(f"  • {src.label if src else key}")
    else:
        print("No se encontraron archivos del pack en esa carpeta.")

    missing = manifest.archive_count - len(found)
    if missing > 0:
        print(f"\n⚠ Faltan {missing} archivos por descargar.")


def cmd_simulate(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    journal = Journal.load(info.game_dir)
    plan = simulate_install(manifest, info.data_dir, journal)

    print(f"Simulación de instalación:")
    print(f"  Nuevos:       {len(plan.to_create)}")
    print(f"  Reemplazar:   {len(plan.to_replace)}")
    print(f"  Ya correctos: {len(plan.already_ok)}")
    print(f"  Conflictos:   {len(plan.conflicts)}")

    if plan.conflicts:
        print("\nConflictos:")
        for asset, reason in plan.conflicts[:10]:
            print(f"  ✗ {asset.data_path}: {reason}")
        if len(plan.conflicts) > 10:
            print(f"  ... y {len(plan.conflicts) - 10} más")


def cmd_install(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    manual = Path(args.game) if args.game else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    downloads_folder = Path(args.downloads)
    if not downloads_folder.is_dir():
        print(f"✗ Carpeta de descargas no encontrada: {downloads_folder}")
        sys.exit(1)

    tracker_path = info.game_dir / LAUNCHER_DIR / "downloads.json"
    tracker = DownloadTracker(tracker_path)

    print("Escaneando descargas existentes...")
    found = scan_downloads(downloads_folder, manifest, progress_cb=_progress)
    print()

    archives: dict[tuple[int, int], Path] = {}
    for key, path in found.items():
        src = manifest.source_for(*key)
        if src:
            tracker.mark_verified(src, path)
            archives[key] = path

    missing = tracker.missing_sources(manifest)
    if missing:
        print(f"⚠ Faltan {len(missing)} archivos. Usa 'nexus' para descargarlos.")
        for s in missing[:5]:
            print(f"  • {s.label}")
        if len(missing) > 5:
            print(f"  ... y {len(missing) - 5} más")
        sys.exit(1)

    staging = info.game_dir / LAUNCHER_DIR / "staging"
    staging.mkdir(parents=True, exist_ok=True)

    print(f"\nInstalando pack ({manifest.asset_count} assets)...")
    try:
        journal, errors = install_pack(
            manifest, info.data_dir, archives, staging,
            progress_cb=_progress_install,
        )
    except GameRunningError as e:
        print(f"\n✗ {e}")
        sys.exit(1)
    except CancelledError:
        print("\n⚠ Instalación cancelada. Las descargas se conservan.")
        sys.exit(1)

    print()
    if errors:
        print(f"⚠ Instalación completada con {len(errors)} errores:")
        for asset, reason in errors[:10]:
            print(f"  ✗ {asset.data_path}: {reason}")
    else:
        print(f"✓ Pack instalado correctamente ({manifest.asset_count} assets)")

    import shutil
    if staging.is_dir():
        shutil.rmtree(str(staging), ignore_errors=True)


def cmd_verify(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    print(f"Verificando {manifest.asset_count} assets...")
    result = verify_pack(manifest, info.data_dir, progress_cb=_progress)
    print()

    print(f"  Correctos:   {len(result.ok)}")
    print(f"  Faltantes:   {len(result.missing)}")
    print(f"  Corruptos:   {len(result.corrupted)}")
    print(f"  Errores:     {len(result.errors)}")

    if result.is_clean:
        print("\n✓ Todos los assets verificados correctamente.")
    else:
        print(f"\n⚠ {len(result.missing) + len(result.corrupted)} assets necesitan reparación.")


def cmd_repair(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    manual = Path(args.game) if args.game else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    downloads_folder = Path(args.downloads)
    tracker_path = info.game_dir / LAUNCHER_DIR / "downloads.json"
    tracker = DownloadTracker(tracker_path)

    print("Verificando estado actual...")
    vresult = verify_pack(manifest, info.data_dir, progress_cb=_progress)
    print()

    if vresult.is_clean:
        print("✓ No hay nada que reparar.")
        return

    found = scan_downloads(downloads_folder, manifest)
    archives: dict[tuple[int, int], Path] = {}
    for key, path in found.items():
        archives[key] = path

    journal = Journal.load(info.game_dir)
    staging = info.game_dir / LAUNCHER_DIR / "staging"

    print(f"Reparando {len(vresult.missing) + len(vresult.corrupted)} assets...")
    repaired, errors = repair_pack(
        manifest, info.data_dir, archives, staging, vresult, journal,
        progress_cb=_progress,
    )
    print()

    print(f"  Reparados: {len(repaired)}")
    if errors:
        print(f"  Errores:   {len(errors)}")
        for asset, reason in errors[:5]:
            print(f"    ✗ {asset.data_path}: {reason}")


def cmd_revert(args: argparse.Namespace) -> None:
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    journal = Journal.load(info.game_dir)
    if not journal:
        print("✗ No hay instalación registrada para revertir.")
        sys.exit(1)

    print(f"Revirtiendo {len(journal.entries)} operaciones...")
    result = revert_pack(info.data_dir, journal, progress_cb=_progress)
    print()

    print(f"  Restaurados: {len(result.restored)}")
    print(f"  Eliminados:  {len(result.removed)}")
    print(f"  Omitidos:    {len(result.skipped)}")
    if result.errors:
        print(f"  Errores:     {len(result.errors)}")

    if result.skipped:
        print("\nOmitidos:")
        for path, reason in result.skipped[:5]:
            print(f"  • {path}: {reason}")


def cmd_play(args: argparse.Namespace) -> None:
    manual = Path(args.path) if args.path else None
    info = detect_skyrim(manual)
    if not info:
        print("✗ Skyrim no detectado")
        sys.exit(1)

    exe = None
    if args.exe:
        exe = Path(args.exe)
    elif info.together_exe:
        exe = info.together_exe

    if not exe:
        print("✗ Skyrim Together no encontrado.")
        print(f"  Instálalo siguiendo: {TOGETHER_GUIDE}")
        print("  O indica el ejecutable con --exe")
        sys.exit(1)

    print(f"Lanzando Together: {exe}")
    try:
        launch_together(exe)
        print("✓ Together iniciado")
    except (FileNotFoundError, OSError) as e:
        print(f"✗ {e}")
        sys.exit(1)


def cmd_nexus(args: argparse.Namespace) -> None:
    manifest = _load_manifest()
    downloads_folder = Path(args.downloads)

    tracker_path = Path(args.tracker) if args.tracker else downloads_folder / ".skyrim-pack-tracker.json"
    tracker = DownloadTracker(tracker_path)

    print("Escaneando descargas existentes...")
    found = scan_downloads(downloads_folder, manifest, progress_cb=_progress)
    print()

    for key, path in found.items():
        src = manifest.source_for(*key)
        if src:
            tracker.mark_verified(src, path)

    missing = tracker.missing_sources(manifest)
    if not missing:
        print("✓ Todos los archivos están disponibles.")
        return

    print(f"Faltan {len(missing)} archivos. Abriendo en Nexus...\n")
    for src in missing:
        print(f"  → {src.label}")
        print(f"    {src.nexus_url}")
        if not args.list_only:
            open_nexus_page(src)
            if src != missing[-1]:
                input("    Pulsa Enter para abrir el siguiente...")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="skyrim-pack",
        description="Skyrim Together Visual Pack Launcher"
    )
    sub = parser.add_subparsers(dest="command")

    p_detect = sub.add_parser("detectar", help="Detectar Skyrim SE")
    p_detect.add_argument("--path", help="Carpeta manual del juego")
    p_detect.set_defaults(func=cmd_detect)

    p_status = sub.add_parser("estado", help="Estado del pack")
    p_status.add_argument("--path", help="Carpeta manual del juego")
    p_status.set_defaults(func=cmd_status)

    p_import = sub.add_parser("importar", help="Importar descargas existentes")
    p_import.add_argument("folder", help="Carpeta de descargas")
    p_import.set_defaults(func=cmd_import)

    p_sim = sub.add_parser("simular", help="Simular instalación")
    p_sim.add_argument("--path", help="Carpeta manual del juego")
    p_sim.set_defaults(func=cmd_simulate)

    p_install = sub.add_parser("instalar", help="Instalar pack")
    p_install.add_argument("--game", help="Carpeta del juego")
    p_install.add_argument("--downloads", required=True, help="Carpeta de descargas")
    p_install.set_defaults(func=cmd_install)

    p_verify = sub.add_parser("verificar", help="Verificar pack instalado")
    p_verify.add_argument("--path", help="Carpeta manual del juego")
    p_verify.set_defaults(func=cmd_verify)

    p_repair = sub.add_parser("reparar", help="Reparar pack")
    p_repair.add_argument("--game", help="Carpeta del juego")
    p_repair.add_argument("--downloads", required=True, help="Carpeta de descargas")
    p_repair.set_defaults(func=cmd_repair)

    p_revert = sub.add_parser("revertir", help="Revertir instalación")
    p_revert.add_argument("--path", help="Carpeta manual del juego")
    p_revert.set_defaults(func=cmd_revert)

    p_play = sub.add_parser("jugar", help="Lanzar Skyrim Together")
    p_play.add_argument("--path", help="Carpeta del juego")
    p_play.add_argument("--exe", help="Ejecutable de Together")
    p_play.set_defaults(func=cmd_play)

    p_nexus = sub.add_parser("nexus", help="Abrir descargas en Nexus")
    p_nexus.add_argument("--downloads", required=True, help="Carpeta de descargas")
    p_nexus.add_argument("--tracker", help="Archivo de seguimiento")
    p_nexus.add_argument("--list-only", action="store_true", help="Solo listar, no abrir")
    p_nexus.set_defaults(func=cmd_nexus)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == "__main__":
    main()
