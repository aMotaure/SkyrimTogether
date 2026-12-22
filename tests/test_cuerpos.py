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
from dataclasses import replace
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).parent.parent))

from skyrim_pack_launcher.core import bodies, drive, together_install, verifier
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
            {ARMOR: sha256_bytes(b"MALA!")}, "rev",
            {"normal": {"label": "N", "sliders": {}}, "variado": {"label": "V", "sliders": {"Base": {"A": [-30, 45], "B": [2, 0]}}}},
            "variado")
        self.out = self.make("out", {F0: b"normal", F1: b"NORMAL", ARMOR: b"buena"})
        nude = self.make("nude", {F0: b"nude", F1: b"NUDE"})
        for style in self.recipe.styles:
            bodies._save_cache(self.recipe, style, self.out, nude)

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

    def install(self, nude: bool = False, style: str = "normal") -> None:
        bodies.install(self.recipe, self.out, self.data, style, lambda *a: None, nude)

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

    def test_estilo_puesto_y_cambio_a_medias(self) -> None:
        self.assertEqual(bodies.installed_style(self.data), "normal")   # PC con la v1.6.2
        self.install(style="variado")
        self.assertEqual(bodies.installed_style(self.data), "variado")
        with mock.patch.object(bodies, "_copy", side_effect=OSError("corte")):
            self.out = self.make("out2", {F0: b"otro..", F1: b"OTRO..", ARMOR: b"otra."})
            with self.assertRaises(OSError):
                self.install(style="normal")
        self.assertIsNone(bodies.installed_style(self.data))
        with self.assertRaises(bodies.BodiesError):
            bodies.set_nude(self.recipe, self.data, True)
        self.install(style="normal")
        self.assertEqual(bodies.installed_style(self.data), "normal")
        self.uninstall()
        self.assertEqual(self.read(), {})

    def cut_at(self, n: int, style: str) -> None:
        """Corte de luz al copiar la malla n: nada de lo que venga despues llega a hacerse."""
        real, calls = bodies._copy, []

        def broken(src: Path, dst: Path) -> None:
            calls.append(dst)
            if len(calls) == n:
                raise SystemExit("corte de luz")
            real(src, dst)
        with mock.patch.object(bodies, "_copy", broken), self.assertRaises(SystemExit), \
                mock.patch.object(Journal, "save", self.save_until(lambda: len(calls) >= n)):
            self.install(style=style)

    @staticmethod
    def save_until(dead):
        real = Journal.save
        return lambda journal: None if dead() else real(journal)

    def test_corte_de_luz_en_cualquier_malla(self) -> None:
        otra = {F0: b"otro..", F1: b"OTRO..", ARMOR: b"otra."}
        for previo in (False, True):            # instalacion nueva / cambio de estilo
            for n in (1, 2, 3):
                for reinstala in ("no", "variado", "normal"):
                    with self.subTest(previo=previo, n=n, reinstala=reinstala):
                        shutil.rmtree(self.data.parent)
                        self.data.mkdir(parents=True)
                        self.put(F1, b"cuerpo del jugador")
                        first = self.out
                        if previo:
                            self.install(style="normal")
                        self.out = self.make("out2", otra)
                        self.cut_at(n, "variado")
                        self.assertIsNone(bodies.installed_style(self.data))
                        if reinstala != "no":
                            self.out = self.out if reinstala == "variado" else first
                            self.install(style=reinstala)
                            self.assertEqual(bodies.installed_style(self.data), reinstala)
                        self.out = first
                        self.uninstall()
                        self.assertEqual(self.read(), {F1: b"cuerpo del jugador"})

    def test_presets_del_estilo(self) -> None:
        tool = self.tmp / "tool"
        (tool / "SliderPresets").mkdir(parents=True)
        (tool / "SliderPresets" / "a.xml").write_text(
            '<SliderPresets><Preset name="Base" set="S"><Group name="G"/>'
            '<SetSlider name="A" size="big" value="10"/></Preset></SliderPresets>', encoding="utf-8")
        recipe = replace(self.recipe, steps=[{"preset": "Base"}, {"preset": "Base"}], nude={
            "files": {}, "base_preset": "Base", "preset": "Desnuda", "zaps": ["No Bra"]})
        bodies._write_presets(tool, recipe, "variado")
        root = ElementTree.parse(tool / "SliderPresets" / "SpanishWorld.xml").getroot()
        got = {p.get("name"): {(s.get("name"), s.get("size")): float(s.get("value"))
                               for s in p.iter("SetSlider")} for p in root}
        style = {("A", "small"): -30, ("A", "big"): 55, ("B", "small"): 2, ("B", "big"): 0}
        self.assertEqual(got, {"SpanishWorld - Base": style, "Desnuda": {
            **style, ("No Bra", "small"): 100, ("No Bra", "big"): 100}})

    def test_los_estilos_no_cambian_el_npc_mediano(self) -> None:
        recipe = bodies.BodiesRecipe.load(DATA / "SkyrimT-Bodies.json")
        self.assertEqual(list(recipe.styles), ["normal", "variado", "muy_variado"])
        self.assertEqual(recipe.styles["normal"]["sliders"], {})
        for style in recipe.styles.values():
            for sliders in style["sliders"].values():
                for name, (small, big) in sliders.items():
                    self.assertAlmostEqual(0.6 * small + 0.4 * big, 0, delta=0.01, msg=name)

    def test_receta_real(self) -> None:
        recipe = bodies.BodiesRecipe.load(DATA / "SkyrimT-Bodies.json")
        self.assertFalse([r for r in recipe.files if "child" in r])
        tri = r"meshes\actors\character\character assets\femalebody.tri"
        self.assertEqual(sorted(recipe.nude["files"]), sorted([F0, F1, tri]))
        # datos de forma para RaceMenu/OBody: uno por malla con forma, ninguno infantil
        self.assertEqual(sum(r.endswith(".nif") for r in recipe.files), 1615)
        self.assertEqual(sum(r.endswith(".tri") for r in recipe.files), 811)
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


class Ventana(Base):
    """Metodos de la ventana que no necesitan pantalla."""

    def setUp(self) -> None:
        super().setUp()
        from skyrim_pack_launcher import gui
        self.gui = gui
        self.app = gui.LauncherApp.__new__(gui.LauncherApp)
        self.app.recipe = self.recipe
        self.app.game_info = mock.Mock(data_dir=self.data, game_dir=self.data.parent)
        self.app._BODIES_PREFS = self.tmp / "prefs.json"
        self.app._wanted_nude = None
        self.app.root = None

    def test_preferencias_estropeadas(self) -> None:
        for text in ('{"style":[],"nude":"no"}', '{"style":{},"nude":3}', "[]", "{", "null", '"x"'):
            self.app._BODIES_PREFS.write_text(text, encoding="utf-8")
            self.assertEqual(self.app._load_style_pref(), "variado")
            self.assertIsNone(self.app._load_nude_pref())
        # Desde la 2.0 el estilo es el mismo para todos: lo guardado no lo cambia
        self.app._save_body_prefs(style="normal", nude=True)
        self.assertEqual((self.app._load_style_pref(), self.app._load_nude_pref()), ("variado", True))

    def test_reparar_no_mezcla_un_cuerpo_del_pack_base(self) -> None:
        base = [Asset(1, 1, "x", F0, 9, "a"), Asset(1, 1, "y", "textures\\a.dds", 9, "b")]
        pack = mock.Mock(assets=base)
        self.app.full_manifest = mock.Mock()
        self.app.full_manifest.optional_sources.return_value = []
        self.install()
        (self.data / F0).unlink()
        with mock.patch.object(self.gui, "replace", lambda m, assets, asset_count: assets):
            kept = self.app._keep_bodies(pack)
        self.assertEqual([a.data_path for a in kept], ["textures\\a.dds"])

    def test_corte_con_muy_pocas_mallas_no_parece_sin_instalar(self) -> None:
        self.app.full_manifest = mock.Mock()
        self.app.full_manifest.optional_sources.return_value = []
        with mock.patch.object(bodies, "_copy", side_effect=OSError("corte")), \
                self.assertRaises(OSError):
            self.install()
        self.assertEqual(self.app._bodies_state(), ("parcial", 0))

    def test_rechazar_la_regeneracion_no_cambia_la_casilla(self) -> None:
        self.app._save_body_prefs(nude=True)
        self.app.full_manifest = mock.Mock()
        self.app.full_manifest.optional_sources.return_value = []
        self.install(nude=True)
        shutil.rmtree(bodies.CACHE_DIR)
        self.app.var_nude = mock.Mock()
        self.app.var_nude.get.return_value = False
        with mock.patch.object(self.gui, "is_game_process_running", lambda: False), \
                mock.patch.object(self.gui.messagebox, "askyesno", return_value=False):
            self.app._cmd_nude()
        self.app.var_nude.set.assert_called_with(True)
        # Acepta, pero luego cancela la instalacion: se ve que esta sin aplicar
        self.app._cmd_bodies = mock.Mock()
        self.app.lbl_bodies, self.app.btn_bodies = mock.Mock(), mock.Mock()
        self.app._check_component = lambda c: True
        with mock.patch.object(self.gui, "is_game_process_running", lambda: False), \
                mock.patch.object(self.gui.messagebox, "askyesno", return_value=True):
            self.app._cmd_nude()
        self.assertIn("sin aplicar", self.app.lbl_bodies.configure.call_args.kwargs["text"])
        self.assertTrue(self.app._load_nude_pref())
        self.app.var_nude.get.return_value = True       # vuelve atras
        self.app._cmd_nude()
        self.assertNotIn("sin aplicar", self.app.lbl_bodies.configure.call_args.kwargs["text"])
        self.assertTrue(self.app._load_nude_pref())
        self.assertIsNone(self.app._wanted_nude)

    def test_cancelar_desinstalar_y_elegir_otra_vez(self) -> None:
        self.app.full_manifest = mock.Mock()
        self.app.full_manifest.optional_sources.return_value = []
        self.app._wanted_nude = True
        self.app._toast = mock.Mock()
        self.app.var_nude = mock.Mock()
        self.app.var_nude.get.return_value = False
        self.app._cmd_nude()
        self.assertIsNone(self.app._wanted_nude)
        self.assertIs(self.app._load_nude_pref(), False)

    def test_la_casilla_sigue_lo_que_hay_en_el_juego(self) -> None:
        self.app.full_manifest = mock.Mock()
        self.app.full_manifest.optional_sources.return_value = []
        self.app.lbl_bodies, self.app.btn_bodies, self.app.var_nude = (mock.Mock() for _ in "123")
        self.app._check_component = lambda c: True
        self.app._save_body_prefs(nude=False)
        self.install(nude=True)
        self.app._refresh_bodies_box()
        self.app.var_nude.set.assert_called_with(True)
        self.assertIs(self.app._load_nude_pref(), True)

    def test_but_better_comprobado_quita_solo_su_marca(self) -> None:
        folder = self.data.parent / together_install.LAUNCHER_DIR
        folder.mkdir()
        for part in ("better", "reborn"):
            (folder / (together_install.HALF_DONE + part)).touch()
        bb = self.gui.but_better
        with mock.patch.object(bb, "server_target", return_value=(mock.Mock(version="1"), True)), \
                mock.patch.object(bb, "state", return_value="ok"), \
                mock.patch.object(bb, "clean"):
            self.app._update_but_better(self.data)
        self.assertEqual([f.name for f in folder.iterdir()], [together_install.HALF_DONE + "reborn"])

    def but_better(self, states: list[str], answer: bool | None = None, startup: bool = False,
                   may_install: bool = False) -> tuple[mock.Mock, mock.Mock, mock.Mock]:
        """Pasa por _sync_but_better sin red ni ventana. Devuelve (update, jugar, pregunta)."""
        bb, play = self.gui.but_better, mock.Mock()
        self.app._job = None
        self.app.root = mock.Mock()
        self.app.root.after = lambda ms, fn, *a: fn(*a)
        self.app._run_threaded = lambda fn: fn()
        self.app._toast = self.app._refresh_status = self.app._reset_progress = mock.Mock()
        with mock.patch.object(bb, "server_target", return_value=(mock.Mock(version="1"), True)), \
                mock.patch.object(bb, "state", side_effect=states), \
                mock.patch.object(bb, "clean"), \
                mock.patch.object(self.gui, "is_game_process_running", return_value=False), \
                mock.patch.object(bb, "update", return_value=1) as update, \
                mock.patch.object(self.gui.messagebox, "askyesno", return_value=False) as warn, \
                mock.patch.object(self.gui.messagebox, "askyesnocancel", return_value=answer) as ask:
            self.app._sync_but_better(None if startup else play, may_install)
        self.warned = warn.called
        return update, play, ask

    def test_al_abrir_no_repone_but_better(self) -> None:
        update, _, ask = self.but_better(["falta"], startup=True)
        update.assert_not_called()
        ask.assert_not_called()
        self.assertIn("Falta", self.app._toast.call_args[0][0])

    def test_jugar_pregunta_antes_de_reponer_but_better(self) -> None:
        for answer, states, updates, plays in (
                (True, ["falta", "falta", "ok"], 1, 1), (False, ["falta"], 0, 1), (None, ["falta"], 0, 0)):
            update, play, ask = self.but_better(states, answer)
            self.assertEqual((ask.call_count, update.call_count, play.call_count), (1, updates, plays))

    def test_but_better_viejo_se_actualiza_sin_preguntar(self) -> None:
        update, play, ask = self.but_better(["vieja", "ok"])
        self.assertEqual((ask.call_count, update.call_count, play.call_count), (0, 1, 1))

    def test_si_el_antivirus_lo_vuelve_a_quitar_no_insiste(self) -> None:
        update, play, ask = self.but_better(["falta", "falta", "falta"], True)
        self.assertEqual((ask.call_count, update.call_count, play.call_count), (1, 1, 0))
        self.assertTrue(self.warned)


class Together(Base):
    def package(self, extra: bytes = b"") -> Path:
        def zipped(name: str, files: dict[str, bytes]) -> Path:
            with zipfile.ZipFile(self.tmp / name, "w") as z:
                for k, v in files.items():
                    z.writestr(k, v)
            return self.tmp / name
        inner = [
            zipped("Skyrim Together Reborn.zip", {"SkyrimTogetherReborn/SkyrimTogether.exe": b"exe" + extra,
                                                  "SkyrimTogetherReborn/b.dll": b"dll" + extra}),
            zipped("Address Library.zip", {"Data/SKSE/Plugins/versionlib.bin": b"v" + extra}),
        ]
        out = self.tmp / "paquete.zip"
        with zipfile.ZipFile(out, "w") as z:
            for f in inner:
                z.write(f, f.name)
        return out

    def run_install(self, package: Path) -> tuple[list[str], list[str]]:
        work = self.tmp / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        return together_install.install_package(
            package, work, self.data.parent, self.data, lambda *a: None)

    def test_corte_a_mitad_deja_archivos_enteros_y_se_nota(self) -> None:
        self.assertEqual(self.run_install(self.package())[0], ["Address Library", "Together Reborn"])
        self.assertFalse(together_install.is_half_done(self.data.parent))
        before = self.read()
        real = os.replace

        def broken(src, dst) -> None:
            if str(dst).endswith("SkyrimTogether.exe"):
                raise SystemExit("corte de luz")
            real(src, dst)
        with mock.patch.object(together_install.os, "replace", broken), self.assertRaises(SystemExit):
            self.run_install(self.package(b"2"))
        self.assertTrue(together_install.is_half_done(self.data.parent))
        after = {k: v for k, v in self.read().items() if k in before}
        self.assertEqual(after["SkyrimTogetherReborn\\b.dll"], b"dll2")
        self.assertEqual(after["SkyrimTogetherReborn\\SkyrimTogether.exe"], b"exe")
        self.run_install(self.package(b"2"))
        self.assertFalse(together_install.is_half_done(self.data.parent))
        self.assertEqual({k: v[-1:] for k, v in self.read().items()}, {k: b"2" for k in before})

    def test_si_no_llega_a_tocar_nada_no_queda_a_medias(self) -> None:
        self.run_install(self.package())
        with mock.patch.object(together_install.os, "replace", side_effect=OSError("en uso")), \
                mock.patch.object(together_install.time, "sleep"):
            _, errors = self.run_install(self.package(b"2"))
        self.assertEqual(len(errors), 4)
        self.assertFalse(together_install.is_half_done(self.data.parent))


if __name__ == "__main__":
    unittest.main()
