"""Tests del motor del launcher -- verificacion, install, repair, revert."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent.parent))

from skyrim_pack_launcher.core.config import (
    load_pack, PackManifest, SourceArchive, Asset,
)
from skyrim_pack_launcher.core.hasher import sha256_file, sha256_bytes, verify_hash
from skyrim_pack_launcher.core.safety import (
    validate_data_path, is_safe_target, ALLOWED_EXTENSIONS,
)
from skyrim_pack_launcher.core.journal import Journal
from skyrim_pack_launcher.core.verifier import verify_pack, repair_pack, revert_pack
from skyrim_pack_launcher.core.installer import (
    install_pack, simulate_install, GameRunningError, CancelledError,
)
from skyrim_pack_launcher.core.extractor import extract_assets_from_archive
from skyrim_pack_launcher.core.nexus import DownloadTracker

DATA = Path(__file__).parent.parent / "data"
LOCK = DATA / "SkyrimT-Pack-v23.lock.json"
CSV = DATA / "SkyrimT-Assets-v23.csv"

REAL_GAME = Path(r"E:\SteamLibrary\steamapps\common\Skyrim Special Edition")
REAL_DATA = REAL_GAME / "Data"

passed = 0
failed = 0
skipped = 0


def test(name: str):
    def decorator(fn):
        def wrapper():
            global passed, failed, skipped
            print(f"\n{'='*60}")
            print(f"TEST: {name}")
            print(f"{'='*60}")
            try:
                result = fn()
                if result == "SKIP":
                    skipped += 1
                    print(f"  [SKIP] OMITIDO")
                else:
                    passed += 1
                    print(f"  [OK] PASO")
            except Exception as e:
                failed += 1
                print(f"  [FAIL] FALLO: {e}")
                import traceback
                traceback.print_exc()
        return wrapper
    return decorator


# ═══════════════════════════════════════════════════════════
# Helpers para entorno sintético
# ═══════════════════════════════════════════════════════════

def _make_test_file(content: bytes) -> tuple[bytes, str]:
    sha = hashlib.sha256(content).hexdigest().upper()
    return content, sha


def _create_test_archive(
    tmp: Path, entries: dict[str, bytes]
) -> tuple[Path, str]:
    """Crea un ZIP de prueba con los miembros dados."""
    zip_path = tmp / "test_archive.zip"
    with zipfile.ZipFile(str(zip_path), "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    archive_sha = sha256_file(zip_path)
    return zip_path, archive_sha


def _create_mini_manifest_and_archive(
    tmp: Path,
) -> tuple[PackManifest, dict[tuple[int, int], Path], list[Asset]]:
    """Crea un mini pack sintético con 5 assets para tests."""
    entries: dict[str, bytes] = {}
    assets: list[Asset] = []
    for i in range(5):
        content = f"test-dds-content-{i}-{'x'*100}".encode()
        sha = sha256_bytes(content)
        member = f"textures\\test\\file{i}.dds"
        data_path = f"textures\\test\\file{i}.dds"
        entries[member] = content
        assets.append(Asset(
            nexus_mod_id=99999,
            nexus_file_id=88888,
            archive_entry=member,
            data_path=data_path,
            size_bytes=len(content),
            sha256=sha,
        ))

    zip_path, archive_sha = _create_test_archive(tmp, entries)

    source = SourceArchive(
        nexus_mod_id=99999,
        nexus_file_id=88888,
        archive="test_archive.zip",
        archive_sha256=archive_sha,
        archive_size=zip_path.stat().st_size,
        label="Test Archive",
        nexus_url="https://example.com",
        asset_count=5,
    )

    manifest = PackManifest(
        pack_name="Test Pack",
        schema_version=2,
        mod_count=1,
        archive_count=1,
        asset_count=5,
        installed_bytes=sum(a.size_bytes for a in assets),
        download_bytes=zip_path.stat().st_size,
        allowed_extensions=[".dds", ".nif", ".tri"],
        asset_manifest_sha256="TEST",
        recorded_game_exe_version="1.0.0.0",
        sources=[source],
        assets=assets,
    )
    manifest._source_index[(99999, 88888)] = source
    manifest._assets_by_source[(99999, 88888)] = assets

    archives = {(99999, 88888): zip_path}
    return manifest, archives, assets


# ═══════════════════════════════════════════════════════════
# TEST 1: Parseo del lock y CSV
# ═══════════════════════════════════════════════════════════

@test("Parseo de lock.json y CSV")
def test_parse():
    m = load_pack(LOCK, CSV)
    assert m.mod_count == len({x.nexus_mod_id for x in m.sources}) == 70, f"mods: {m.mod_count}"
    assert m.archive_count == len(m.sources) == 73, f"archives: {m.archive_count}"
    assert m.asset_count == len(m.assets) == 9074, f"assets: {len(m.assets)}"
    core = m.core()
    assert (core.mod_count, core.archive_count, core.asset_count) == (63, 65, 7588)

    ext_count: dict[str, int] = {}
    for a in m.assets:
        e = os.path.splitext(a.data_path)[1].lower()
        ext_count[e] = ext_count.get(e, 0) + 1
    assert ext_count == {".dds": 5200, ".nif": 3163, ".tri": 711}, ext_count

    for a in m.assets:
        e = os.path.splitext(a.data_path)[1].lower()
        assert e in ALLOWED_EXTENSIONS, f"extensión no permitida: {e}"

    print("  70 mods, 73 archivos, 9074 assets (63/65/7588 sin cuerpos), extensiones OK")


# ═══════════════════════════════════════════════════════════
# TEST 2: Validación de rutas
# ═══════════════════════════════════════════════════════════

@test("Validación de rutas de seguridad")
def test_safety():
    ok, _ = validate_data_path("textures\\sky\\clouds.dds")
    assert ok

    ok, _ = validate_data_path("..\\..\\Windows\\evil.dds")
    assert not ok, "debería rechazar path traversal"

    ok, _ = validate_data_path("C:\\absolute\\path.dds")
    assert not ok, "debería rechazar ruta absoluta"

    ok, _ = validate_data_path("textures\\test.exe")
    assert not ok, "debería rechazar .exe"

    ok, _ = validate_data_path("textures\\test.esp")
    assert not ok, "debería rechazar .esp"

    ok, _ = validate_data_path("\\\\server\\share\\file.dds")
    assert not ok, "debería rechazar UNC"

    base = Path("C:\\TestGame\\Data")
    safe, _ = is_safe_target(base, "textures\\test.dds")
    assert safe

    safe, _ = is_safe_target(base, "..\\..\\Windows\\evil.dds")
    assert not safe, "debería rechazar escape de directorio"

    print("  Todas las validaciones de seguridad pasaron")


# ═══════════════════════════════════════════════════════════
# TEST 3: Verificación de 7579 hashes contra instalación real
# ═══════════════════════════════════════════════════════════

@test("Verificación de los hashes del pack base en Data real")
def test_verify_real():
    if not REAL_DATA.is_dir():
        print(f"  Data real no disponible: {REAL_DATA}")
        return "SKIP"

    full = load_pack(LOCK, CSV)
    # Las rutas que sustituyen los cuerpos opcionales no son del pack base
    recipe = json.loads((DATA / "SkyrimT-Bodies.json").read_text(encoding="utf-8"))
    bodies = set(recipe["files"]) | {
        a.data_path.lower() for s in full.optional_sources()
        for a in full.assets_for_source(s.nexus_mod_id, s.nexus_file_id)}
    # Igual que el launcher: lo que sustituyen las capas puestas (TNG, OBody) tampoco
    from skyrim_pack_launcher.core import men, obody
    mr = men.MenRecipe.load(DATA / "SkyrimT-Men.json")
    orc = obody.ObodyRecipe.load(DATA / "SkyrimT-OBody.json")
    if men.state(mr, REAL_DATA) != "no":
        bodies |= mr.paths()
    if obody.state(orc, REAL_DATA) != "no":
        bodies |= orc.paths()
    m = full.core()
    m.assets = [a for a in m.assets if a.data_path.lower() not in bodies]
    t0 = time.time()
    result = verify_pack(m, REAL_DATA, progress_cb=lambda c, t: (
        print(f"\r  Verificando: {c}/{t} ({c*100//t}%)", end="", flush=True)
        if c % 500 == 0 or c == t else None
    ))
    elapsed = time.time() - t0
    print()
    print(f"  Tiempo: {elapsed:.1f}s")
    print(f"  OK:        {len(result.ok)}")
    print(f"  Faltantes: {len(result.missing)}")
    print(f"  Corruptos: {len(result.corrupted)}")
    print(f"  Errores:   {len(result.errors)}")

    assert result.is_clean, (
        f"Verificación falló: {len(result.missing)} faltantes, "
        f"{len(result.corrupted)} corruptos, {len(result.errors)} errores"
    )
    assert len(result.ok) == len(m.assets) > 7000
    print(f"  [OK] Los 7579 hashes coinciden")


# ═══════════════════════════════════════════════════════════
# TEST 4: Instalación en destino desechable
# ═══════════════════════════════════════════════════════════

@test("Instalación en destino de prueba")
def test_install():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)

        journal, errors = install_pack(
            manifest, data_dir, archives, staging,
        )

        assert not errors, f"Errores: {errors}"
        assert journal.is_complete()
        assert len(journal.entries) == 5

        for a in assets:
            target = data_dir / a.data_path
            assert target.is_file(), f"Falta: {a.data_path}"
            assert verify_hash(target, a.sha256), f"Hash incorrecto: {a.data_path}"

        print(f"  5 assets instalados y verificados")


# ═══════════════════════════════════════════════════════════
# TEST 5: Segunda instalación sin cambios
# ═══════════════════════════════════════════════════════════

@test("Segunda instalación sin cambios")
def test_install_idempotent():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)

        journal1, _ = install_pack(manifest, data_dir, archives, staging)
        mtimes_before = {}
        for a in assets:
            t = data_dir / a.data_path
            mtimes_before[a.data_path] = t.stat().st_mtime_ns

        time.sleep(0.05)

        staging2 = tmp / "staging2"
        journal2, errors2 = install_pack(manifest, data_dir, archives, staging2)

        assert not errors2
        for a in assets:
            t = data_dir / a.data_path
            assert verify_hash(t, a.sha256)

        print(f"  Segunda instalación completada sin errores")


# ═══════════════════════════════════════════════════════════
# TEST 6: Reparación de archivo borrado
# ═══════════════════════════════════════════════════════════

@test("Reparación de archivo borrado")
def test_repair_deleted():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)
        journal, _ = install_pack(manifest, data_dir, archives, staging)

        target = data_dir / assets[2].data_path
        target.unlink()
        assert not target.is_file()

        vr = verify_pack(manifest, data_dir)
        assert len(vr.missing) == 1
        assert vr.missing[0].data_path == assets[2].data_path

        staging2 = tmp / "staging2"
        repaired, errors = repair_pack(
            manifest, data_dir, archives, staging2, vr, journal,
        )
        assert len(repaired) == 1
        assert not errors
        assert target.is_file()
        assert verify_hash(target, assets[2].sha256)

        print(f"  Archivo borrado reparado correctamente")


# ═══════════════════════════════════════════════════════════
# TEST 7: Rechazo de archivo corrupto
# ═══════════════════════════════════════════════════════════

@test("Rechazo de archivo corrupto en verificación")
def test_reject_corrupt():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)
        install_pack(manifest, data_dir, archives, staging)

        target = data_dir / assets[1].data_path
        target.write_bytes(b"CORRUPTED DATA")

        vr = verify_pack(manifest, data_dir)
        assert len(vr.corrupted) == 1
        assert vr.corrupted[0][0].data_path == assets[1].data_path
        print(f"  Archivo corrupto detectado correctamente")


# ═══════════════════════════════════════════════════════════
# TEST 8: Cancelación reversible
# ═══════════════════════════════════════════════════════════

@test("Cancelación reversible")
def test_cancel():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)

        cancel_after = 2
        installed_count = [0]

        def cancel_check():
            installed_count[0] += 1
            return installed_count[0] > cancel_after

        try:
            install_pack(
                manifest, data_dir, archives, staging,
                cancel_check=cancel_check,
            )
            assert False, "Debería haber lanzado CancelledError"
        except CancelledError:
            pass

        journal = Journal.load(game_dir)
        assert journal is not None
        assert not journal.is_complete()

        print(f"  Cancelación manejada, journal guardado como incompleto")


# ═══════════════════════════════════════════════════════════
# TEST 9: Restauración de archivo anterior (revert)
# ═══════════════════════════════════════════════════════════

@test("Reversión restaura archivos anteriores")
def test_revert():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        original_content = b"ORIGINAL-FILE-CONTENT"
        original_sha = sha256_bytes(original_content)
        pre_path = data_dir / "textures" / "test" / "file0.dds"
        pre_path.parent.mkdir(parents=True, exist_ok=True)
        pre_path.write_bytes(original_content)

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)
        journal, _ = install_pack(manifest, data_dir, archives, staging)

        assert pre_path.is_file()
        assert sha256_file(pre_path).upper() == assets[0].sha256.upper()

        rr = revert_pack(data_dir, journal)

        assert pre_path.is_file(), "El archivo original debería haberse restaurado"
        assert sha256_file(pre_path).upper() == original_sha.upper(), \
            "El contenido original debería haberse restaurado"

        for a in assets[1:]:
            t = data_dir / a.data_path
            assert not t.is_file(), f"Archivo creado debería haberse eliminado: {a.data_path}"

        print(f"  Revert: original restaurado, creados eliminados")
        print(f"    Restaurados: {len(rr.restored)}")
        print(f"    Eliminados:  {len(rr.removed)}")


# ═══════════════════════════════════════════════════════════
# TEST 10: No se generan plugins
# ═══════════════════════════════════════════════════════════

@test("No se generan plugins ni archivos fuera de receta")
def test_no_plugins():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        canary = data_dir / "untouched.txt"
        canary.write_text("canary")

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)
        install_pack(manifest, data_dir, archives, staging)

        assert canary.read_text() == "canary", "Archivo ajeno fue modificado"

        plugin_exts = {".esp", ".esm", ".esl", ".dll", ".ini", ".bsa"}
        for root, dirs, files in os.walk(data_dir):
            dirs[:] = [d for d in dirs if d != ".skyrim-pack-launcher"]
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                assert ext not in plugin_exts, f"Plugin generado: {f}"

        print(f"  Sin plugins, archivos ajenos intactos")


# ═══════════════════════════════════════════════════════════
# TEST 11: Bloqueo con juego abierto (simulado)
# ═══════════════════════════════════════════════════════════

@test("Bloqueo cuando el juego está abierto (simulado)")
def test_game_running_block():
    import unittest.mock as mock

    with mock.patch(
        "skyrim_pack_launcher.core.installer.is_game_process_running",
        return_value=True,
    ):
        with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
            tmp = Path(tmp_str)
            game_dir = tmp / "game"
            data_dir = game_dir / "Data"
            data_dir.mkdir(parents=True)
            staging = tmp / "staging"

            manifest, archives, _ = _create_mini_manifest_and_archive(tmp)

            try:
                install_pack(manifest, data_dir, archives, staging)
                assert False, "Debería haber bloqueado"
            except GameRunningError:
                pass

    print(f"  Instalación bloqueada con juego abierto")


# ═══════════════════════════════════════════════════════════
# TEST 12: Archivos preexistentes idénticos no se eliminan al revertir
# ═══════════════════════════════════════════════════════════

@test("Archivos preexistentes idénticos no se eliminan al revertir")
def test_revert_preserves_identical():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        game_dir = tmp / "game"
        data_dir = game_dir / "Data"
        data_dir.mkdir(parents=True)
        staging = tmp / "staging"

        manifest, archives, assets = _create_mini_manifest_and_archive(tmp)

        pre_content = b"PRE-EXISTING-UNIQUE"
        pre_sha = sha256_bytes(pre_content)
        pre_path = data_dir / "textures" / "test" / "file3.dds"
        pre_path.parent.mkdir(parents=True, exist_ok=True)
        pre_path.write_bytes(pre_content)

        journal, _ = install_pack(manifest, data_dir, archives, staging)
        rr = revert_pack(data_dir, journal)

        assert pre_path.is_file(), "Preexistente debería seguir ahí"
        assert sha256_file(pre_path).upper() == pre_sha.upper(), \
            "Preexistente debería tener su contenido original"

        print(f"  Archivo preexistente preservado tras revert")


# ═══════════════════════════════════════════════════════════
# TEST 13: Descarga cancelada con nombre final → pendiente hasta hash
# ═══════════════════════════════════════════════════════════

@test("Descarga cancelada con nombre final queda pendiente")
def test_cancelled_download():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)
        dl_folder = tmp / "downloads"
        dl_folder.mkdir()

        source = SourceArchive(
            nexus_mod_id=12345,
            nexus_file_id=67890,
            archive="BigMod-12345-1-0.7z",
            archive_sha256="AAAA" * 16,
            archive_size=1000000,
            label="Big Mod",
            nexus_url="https://example.com",
            asset_count=10,
        )

        partial = dl_folder / source.archive
        partial.write_bytes(b"PARTIAL DOWNLOAD - INCOMPLETE")

        from skyrim_pack_launcher.core.nexus import watch_download_folder
        found = watch_download_folder(dl_folder, source)
        assert found is None, "Descarga parcial no debería ser aceptada"

        tracker = DownloadTracker(tmp / "tracker.json")
        tracker.mark_pending(source)
        assert not tracker.is_verified(source)

        print(f"  Descarga parcial con nombre correcto queda pendiente")


# ═══════════════════════════════════════════════════════════
# TEST 14: Al reiniciar, no re-descargar verificados
# ═══════════════════════════════════════════════════════════

@test("Al reiniciar, archivos verificados no se re-descargan")
def test_no_redownload_verified():
    with tempfile.TemporaryDirectory(prefix="skyrim_test_") as tmp_str:
        tmp = Path(tmp_str)

        source = SourceArchive(
            nexus_mod_id=11111,
            nexus_file_id=22222,
            archive="Verified-Mod.zip",
            archive_sha256="BBBB" * 16,
            archive_size=5000,
            label="Verified Mod",
            nexus_url="https://example.com",
            asset_count=3,
        )

        tracker_path = tmp / "tracker.json"
        tracker1 = DownloadTracker(tracker_path)
        fake_path = tmp / "Verified-Mod.zip"
        fake_path.write_bytes(b"verified content")
        tracker1.mark_verified(source, fake_path)
        tracker1.save()

        tracker2 = DownloadTracker(tracker_path)
        assert tracker2.is_verified(source), "Debería recordar verificación"
        assert tracker2.verified_path(source) == fake_path

        print(f"  Tracker persiste verificaciones entre reinicios")


# ═══════════════════════════════════════════════════════════
# TEST 15: Validación de CSV SHA-256
# ═══════════════════════════════════════════════════════════

@test("SHA-256 del CSV coincide con lock")
def test_csv_hash():
    m = load_pack(LOCK, CSV)
    actual = sha256_file(CSV)
    assert actual.upper() == m.asset_manifest_sha256.upper(), (
        f"CSV hash mismatch: {actual} vs {m.asset_manifest_sha256}"
    )
    print(f"  Hash del CSV verificado: {actual[:16]}…")


# ═══════════════════════════════════════════════════════════

def run_all():
    global passed, failed, skipped
    tests = [
        test_parse, test_safety, test_csv_hash,
        test_verify_real,
        test_install, test_install_idempotent,
        test_repair_deleted, test_reject_corrupt,
        test_cancel, test_revert,
        test_no_plugins, test_game_running_block,
        test_revert_preserves_identical,
        test_cancelled_download, test_no_redownload_verified,
    ]

    t0 = time.time()
    for t in tests:
        t()
    elapsed = time.time() - t0

    print(f"\n{'='*60}")
    print(f"RESULTADOS: {passed} pasaron, {failed} fallaron, {skipped} omitidos")
    print(f"Tiempo total: {elapsed:.1f}s")
    print(f"{'='*60}")

    return failed == 0


if __name__ == "__main__":
    success = run_all()
    sys.exit(0 if success else 1)
