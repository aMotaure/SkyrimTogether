"""Cuerpos, casilla sin ropa interior, desinstalacion y progreso, con datos inventados."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

from skyrim_pack_launcher.core import bodies, drive, verifier
from skyrim_pack_launcher.core.config import Asset
from skyrim_pack_launcher.core.extractor import extract_assets_from_archive
from skyrim_pack_launcher.core.hasher import sha256_bytes
from skyrim_pack_launcher.core.importer import scan_downloads
from skyrim_pack_launcher.core.config import load_pack
from skyrim_pack_launcher.core.journal import Journal
from skyrim_pack_launcher.core.nexus import watch_download_folder

DATA = Path(__file__).parent.parent / "data"
F0, F1 = (rf"meshes\actors\character\character assets\femalebody_{i}.nif" for i in (0, 1))
ARMOR = r"meshes\armor\x\a_1.nif"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sw_cuerpos_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = self.tmp / "juego" / "Data"
        self.data.mkdir(parents=True)
        for target, name, value in ((bodies, "CACHE_DIR", self.tmp / "cache"),
                                    (verifier, "is_game_process_running", lambda: False)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.recipe = bodies.BodiesRecipe(
            [], {}, [], {F0: 6, F1: 6, ARMOR: 5}, {"files": {F0: 4, F1: 4}},
            {ARMOR: sha256_bytes(b"MALA!")}, "rev")
        self.out = self.make("out", {F0: b"normal", F1: b"NORMAL", ARMOR: b"buena"})
        nude = self.make("nude", {F0: b"nude", F1: b"NUDE"})
        bodies._save_cache(self.recipe, self.out, nude)

    def make(self, name: str, files: dict[str, bytes]) -> Path:
        for rel, data in files.items():
            f = self.tmp / name / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        return self.tmp / name

    def put(self, rel: str, data: bytes, age: float = 1e6) -> None:
        f = self.data / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        os.utime(f, (time.time() - age,) * 2)

    def read(self) -> dict[str, bytes]:
        return {str(f.relative_to(self.data)): f.read_bytes()
                for f in self.data.rglob("*") if f.is_file()}

    def install(self, nude: bool = False) -> None:
        bodies.install(self.recipe, self.out, self.data, lambda *a: None, nude)

    def uninstall(self) -> verifier.RevertResult:
        return verifier.revert_pack(self.data, Journal.load(self.data.parent))


class Cuerpos(Base):
    def test_cambiar_y_desinstalar_devuelve_lo_original(self) -> None:
        self.put(F1, b"cuerpo del jugador")
        self.install()
        normal = self.read()
        for nude in (True, False, True, False):
            bodies.set_nude(self.recipe, self.data, nude)
            self.assertEqual(bodies.is_nude(self.recipe, self.data), nude)
            self.assertEqual(bodies.installed_count(self.recipe, self.data), 3)
        self.assertEqual(self.read(), normal)
        backups = [f for f in Journal.load(self.data.parent).backup_dir.rglob("*") if f.is_file()]
        self.assertEqual(len(backups), 1)
        self.uninstall()
        self.assertEqual(self.read(), {F1: b"cuerpo del jugador"})

    def test_instalar_ya_desnuda(self) -> None:
        self.install(nude=True)
        self.assertEqual((self.read()[F0], self.read()[F1]), (b"nude", b"NUDE"))
        self.uninstall()
        self.assertEqual(self.read(), {})

    def test_fallo_en_el_segundo_archivo_deja_los_dos_como_estaban(self) -> None:
        self.install()
        self.put(F0, b"cuerpo personalizado")
        before = self.read()
        entries = Journal.load(self.data.parent).entries
        real, calls = bodies._copy, []

        def broken(src: Path, dst: Path) -> None:
            calls.append(dst)
            if len(calls) % 2 == 0:
                raise error
            real(src, dst)
        for error in (PermissionError("en uso"), bodies.BodiesError("ruta")):
            with mock.patch.object(bodies, "_copy", broken), self.assertRaises(type(error)):
                bodies.set_nude(self.recipe, self.data, True)
            self.assertEqual(self.read(), before)
        self.assertEqual(self.read(), before)
        self.assertEqual(Journal.load(self.data.parent).entries, entries)
        self.uninstall()
        self.assertEqual(self.read(), {F0: b"cuerpo personalizado"})

    def test_malla_mala_de_la_160_se_detecta(self) -> None:
        self.install()
        self.put(ARMOR, b"MALA!")
        self.assertEqual(bodies.installed_count(self.recipe, self.data), 2)

    def test_receta_real(self) -> None:
        recipe = bodies.BodiesRecipe.load(DATA / "SkyrimT-Bodies.json")
        self.assertFalse([r for r in recipe.files if "child" in r])
        self.assertEqual(sorted(recipe.nude["files"]), [F0, F1])
        raw = json.loads((DATA / "SkyrimT-Bodies.json").read_text(encoding="utf-8"))
        raw["files"][r"meshes\actors\character\character assets\childbody.nif"] = 1
        bad = self.tmp / "mala.json"
        bad.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(ValueError):
            bodies.BodiesRecipe.load(bad)


class Desinstalar(Base):
    def journal(self) -> Journal:
        return Journal.load(self.data.parent) or Journal.create(self.data.parent)

    def test_no_toca_lo_que_cambio_otro_programa(self) -> None:
        self.install()
        self.put(ARMOR, b"de otro mod")
        r = self.uninstall()
        self.assertEqual(self.read(), {ARMOR: b"de otro mod"})
        self.assertEqual(r.skipped, [(ARMOR, "modificado después de instalar")])

    def test_diario_viejo_con_hash_esperado_en_vez_del_real(self) -> None:
        self.put("textures\\a.dds", b"otra version", age=5)
        j = self.journal()
        j.record_created("textures\\a.dds", "AA")
        j.entries[-1].exact = False
        j.save()
        self.uninstall()
        self.assertEqual(self.read(), {})

    def test_diario_nuevo_nunca_borra_un_archivo_distinto(self) -> None:
        self.put("textures\\a.dds", b"de otro mod", age=5)
        j = self.journal()
        j.record_created("textures\\a.dds", "AA")
        j.save()
        self.uninstall()
        self.assertEqual(self.read(), {"textures\\a.dds": b"de otro mod"})

    def test_reemplazado_que_ya_no_existe_recupera_el_original(self) -> None:
        self.put(F1, b"original")
        self.install()
        (self.data / F1).unlink()
        self.uninstall()
        self.assertEqual(self.read(), {F1: b"original"})

    def test_copia_danada_no_se_restaura(self) -> None:
        self.put(F1, b"original")
        self.install()
        j = self.journal()
        next(f for f in j.backup_dir.rglob("*") if f.is_file()).write_bytes(b"rota")
        self.assertEqual(len(self.uninstall().errors), 1)
        self.assertEqual(self.read(), {F1: b"NORMAL"})

    def test_apuntado_pero_no_copiado(self) -> None:
        self.put("textures\\a.dds", b"original", age=5)
        j = self.journal()
        backup = j.backup_existing(self.data, "textures\\a.dds")
        j.record_replaced("textures\\a.dds", "BB", sha256_bytes(b"original"), backup)
        j.save()
        self.assertEqual(self.uninstall().skipped, [])
        self.assertEqual(self.read(), {"textures\\a.dds": b"original"})


    def test_modificado_no_se_borra_por_un_apunte_viejo(self) -> None:
        self.put("textures\\a.dds", b"cambiado por el jugador", age=5)
        j = self.journal()
        j.record_created("textures\\a.dds", "AA")
        j.entries[-1].exact = False
        j.record_replaced("textures\\a.dds", "BB", "CC", "")
        j.save()
        self.uninstall()
        self.assertEqual(self.read(), {"textures\\a.dds": b"cambiado por el jugador"})

    def test_actualizar_una_malla_heredada_la_marca_exacta(self) -> None:
        self.put(ARMOR, b"vieja", age=5)
        j = self.journal()
        j.record_created(ARMOR, sha256_bytes(b"vieja"))
        j.entries[-1].exact = False
        j.save()
        self.install()
        self.put(ARMOR, b"de otro mod", age=5)
        self.uninstall()
        self.assertEqual(self.read(), {ARMOR: b"de otro mod"})

    def test_reparar_guarda_lo_que_habia(self) -> None:
        rel = "textures\\a.dds"
        self.put(rel, b"mio")
        arc = self.tmp / "m.zip"
        with zipfile.ZipFile(arc, "w") as z:
            z.writestr("a.dds", b"del pack")
        asset = Asset(1, 1, "a.dds", rel, 8, sha256_bytes(b"del pack"))
        vr = verifier.VerifyResult()
        vr.corrupted.append((asset, "x"))
        done, bad = verifier.repair_pack(
            None, self.data, {(1, 1): arc}, self.tmp / "st", vr, None)
        self.assertEqual((len(done), bad, self.read()), (1, [], {rel: b"del pack"}))
        self.uninstall()
        self.assertEqual(self.read(), {rel: b"mio"})


class Drive(unittest.TestCase):
    PAGE = ('<form id="download-form" action="{}" method="get"><input type="submit" value="ok"/>'
            '<input type="hidden" name="id" value="ABC"><input type="hidden" name="confirm" value="t">'
            '<input type="hidden" name="uuid" value="1-2"></form>')

    def test_formulario(self) -> None:
        url = drive.confirm_url(self.PAGE.format("https://drive.usercontent.google.com/download"))
        self.assertEqual(url, "https://drive.usercontent.google.com/download?id=ABC&confirm=t&uuid=1-2")

    def test_pagina_sin_formulario_o_de_otro_sitio(self) -> None:
        for page in ("<html>cuota superada</html>", self.PAGE.format("https://malo.example/download")):
            with self.assertRaises(drive.DriveError):
                drive.confirm_url(page)


class Descargas(Base):
    def test_progreso_7z_archivo_a_archivo(self) -> None:
        import py7zr
        src = self.make("src", {f"t\\{i}.dds": bytes([i]) * 50 for i in range(9)})
        arc = self.tmp / "a.7z"
        with py7zr.SevenZipFile(arc, "w") as z:
            z.writeall(src, "")
        assets = [Asset(1, 1, f"t/{i}.dds", f"textures\\{n}{i}.dds", 50, sha256_bytes(bytes([i]) * 50))
                  for i in range(5) for n in "ab"]
        seen: list[tuple[int, int]] = []
        ok, bad = extract_assets_from_archive(
            arc, assets, self.tmp / "st", progress_cb=lambda c, t: seen.append((c, t)))
        self.assertEqual((len(ok), bad), (10, []))
        self.assertEqual(seen, [(i, 5) for i in range(1, 6)])

    def test_bodyslide_solo_vale_el_archivo_exacto(self) -> None:
        m = load_pack(DATA / "SkyrimT-Pack-v23.lock.json", DATA / "SkyrimT-Assets-v23.csv")
        folder = self.tmp / "dl"
        folder.mkdir()
        recipe = bodies.BodiesRecipe.load(DATA / "SkyrimT-Bodies.json")
        for t in recipe.tool_trees:
            src = m.source_for(t["nexus_mod_id"], t["nexus_file_id"])
            self.assertTrue(src.optional)
            f = folder / src.archive
            with open(f, "wb") as h:
                h.truncate(int(src.archive_size * 0.8))
            self.assertEqual(scan_downloads(folder, m.subset([src])), {})
            self.assertIsNone(watch_download_folder(folder, src, accept_by_name=True))
            f.unlink()


if __name__ == "__main__":
    unittest.main()
