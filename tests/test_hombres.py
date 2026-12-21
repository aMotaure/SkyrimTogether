"""Hombres sin ropa interior: la capa se pone y se quita sin dejar rastro, con datos inventados."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_cuerpos import ARMOR, DATA, Base

from skyrim_pack_launcher.core import bodies, men
from skyrim_pack_launcher.core.hasher import sha256_bytes
from skyrim_pack_launcher.core.installer import GameRunningError
from skyrim_pack_launcher.core.journal import Journal

ROOT = r"meshes\actors\character\character assets"
MALE = [rf"{ROOT}\malebody_{i}.nif" for i in (0, 1)]
SKIN, ESP, DLL = r"textures\male\piel.dds", "TNG.esp", r"skse\plugins\TNG.dll"
INI, OWN = r"skse\plugins\TNG\SW_TNG.ini", r"skse\plugins\TNG.ini"


class Hombres(Base):
    def setUp(self) -> None:
        super().setUp()
        files = {SKIN: b"piel nueva", ESP: b"plugin", DLL: b"dll"}
        self.men = men.MenRecipe(
            [], [], [{"source": 1, "entry": k, "path": k, "size": len(v),
                      "sha256": sha256_bytes(v)} for k, v in files.items()],
            {INI: "ExcludeRace = 1"}, {"files": {k: 6 for k in MALE}}, ESP, [OWN], (0, 0), "rev")
        cache = self.tmp / "hombres"
        for style in ("normal", "variado"):
            for i, rel in enumerate(MALE):
                self.make(f"hombres/rev/body/{style}", {Path(rel).name: f"{style[:5]}{i}".encode()})
        self.make("hombres/rev/files", {**files, INI: b"ExcludeRace = 1"})
        for target, name, value in ((men, "CACHE_DIR", cache),
                                    (men.verifier, "is_game_process_running", lambda: False)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local")})
        p.start()
        self.addCleanup(p.stop)
        self.plugins = men.plugins_txt(self.data.parent)
        self.plugins.parent.mkdir(parents=True)
        self.plugins.write_bytes(b"# nota\r\n*Otro.esp\r\n")
        for rel in men.SKELETONS:
            self.put(rel, b"..NPC GenitalsBase..")
        for rel in MALE:
            self.put(rel, b"con ropa")
        self.put(SKIN, b"piel de antes")
        self.before = self.read()

    def men_state(self) -> str:
        return men.state(self.men, self.data)

    def assert_clean(self) -> None:
        self.assertEqual(self.read(), self.before)
        self.assertEqual(self.plugins.read_bytes(), b"# nota\r\n*Otro.esp\r\n")
        self.assertEqual(self.men_state(), "no")

    def test_poner_y_quitar_no_deja_rastro(self) -> None:
        men.install(self.men, self.data, "normal")
        self.assertEqual(self.men_state(), "ok")
        self.assertEqual(self.read()[MALE[1]], b"norma1")
        self.assertEqual(self.plugins.read_bytes(), b"# nota\r\n*Otro.esp\r\n*TNG.esp\r\n")
        self.put(OWN, b"ajustes que crea TNG")
        self.assertEqual(men.remove(self.men, self.data), [])
        self.assert_clean()

    def test_no_borra_los_ajustes_que_ya_tenia_el_jugador(self) -> None:
        self.put(OWN, b"mis ajustes")
        men.install(self.men, self.data, "normal")
        self.assertEqual(men.remove(self.men, self.data), [])
        self.assertEqual(self.read()[OWN], b"mis ajustes")

    def test_plugins_txt_con_marca_bom(self) -> None:
        self.plugins.write_bytes(b"\xef\xbb\xbf*TNG.esp\r\n*Otro.esp\r\n")
        self.assertTrue(men.plugin_active("TNG.esp", self.data.parent))
        men._set_plugin("TNG.esp", self.data.parent, False)
        self.assertEqual(self.plugins.read_bytes(), b"*Otro.esp\r\n")

    def test_corte_de_luz_al_poner_o_al_quitar(self) -> None:
        for step in range(len(self.men.sizes())):
            real, n = os.replace, 0

            def broken(src, dst) -> None:
                nonlocal n
                if str(src).endswith(".sw-nuevo"):
                    if n == step:
                        raise SystemExit("corte")
                    n += 1
                real(src, dst)
            with mock.patch.object(bodies.os, "replace", broken), self.assertRaises(SystemExit):
                men.install(self.men, self.data, "normal")
            self.assertEqual(self.men_state(), "parcial", step)
            if step % 2:        # se puede terminar de poner o quitar directamente
                men.install(self.men, self.data, "normal")
                self.assertEqual(self.men_state(), "ok")
            men.remove(self.men, self.data)
            self.assert_clean()

            men.install(self.men, self.data, "normal")
            left = [step]

            def cut(self_, *a, **k) -> None:
                if left[0] == 0:
                    raise SystemExit("corte")
                left[0] -= 1
                unlink(self_, *a, **k)
            unlink = Path.unlink
            with mock.patch.object(Path, "unlink", cut):
                try:
                    men.remove(self.men, self.data)
                except SystemExit:
                    pass
            men.remove(self.men, self.data)
            self.assert_clean()

    def test_tng_propio_no_se_toca(self) -> None:
        self.put(ESP, b"el suyo")
        before = self.read()
        with self.assertRaises(men.MenError):
            men.install(self.men, self.data, "normal")
        self.assertEqual(self.read(), before)
        men.remove(self.men, self.data)
        self.assertEqual(self.read(), before)

    def test_con_el_juego_abierto_o_sin_esqueleto_no_cambia_nada(self) -> None:
        with mock.patch.object(men.verifier, "is_game_process_running", lambda: True):
            with self.assertRaises(GameRunningError):
                men.install(self.men, self.data, "normal")
        men.install(self.men, self.data, "normal")
        on = self.read()
        with mock.patch.object(men.verifier, "is_game_process_running", lambda: True):
            with self.assertRaises(GameRunningError):
                men.remove(self.men, self.data)
        self.assertEqual((self.read(), self.men_state()), (on, "ok"))
        men.remove(self.men, self.data)
        self.put(men.SKELETONS[0], b"vanilla")
        with self.assertRaises(men.MenError):
            men.install(self.men, self.data, "normal")

    def test_solo_nuestras_rutas_admiten_plugins(self) -> None:
        journal = men.LayerJournal.create(self.data.parent)
        for bad in ("otro.dll", r"skse\plugins\malo.dll", r"..\fuera.esp"):
            src = self.make("x", {"a": b"a"}) / "a"
            with self.assertRaises(bodies.BodiesError):
                bodies.copy_tracked({bad: src}, self.data, journal, extra=self.men.paths())
        self.assertEqual(self.read(), self.before)

    def test_plugins_conserva_lo_demas(self) -> None:
        for raw in (b"", b"*A.esp", b"\xef\xbb\xbf*A.esp\n*tng.ESP\n", "*Ñu.esp\r\n".encode("cp1252")):
            self.plugins.write_bytes(raw)
            men._set_plugin(ESP, self.data.parent, True)
            self.assertTrue(men.plugin_active(ESP, self.data.parent))
            men._set_plugin(ESP, self.data.parent, False)
            left = [x for x in raw.splitlines() if x.lower() != b"*tng.esp"]
            self.assertEqual(self.plugins.read_bytes().splitlines(), left)

    def window(self):
        from skyrim_pack_launcher import gui
        app = gui.LauncherApp.__new__(gui.LauncherApp)
        app.recipe, app.men = self.recipe, self.men
        app.game_info = mock.Mock(data_dir=self.data, game_dir=self.data.parent)
        app.root = mock.Mock()
        app.root.after = lambda ms, fn, *a: fn(*a)
        app._toast = app._refresh_status = app._reset_progress = mock.Mock()
        return gui, app

    def test_instalar_cuerpos_debajo_con_la_capa_puesta(self) -> None:
        _, app = self.window()
        men.install(self.men, self.data, "normal")
        self.put(OWN, b"ajustes")
        self.install(style="normal")
        seen = []

        def change() -> None:
            seen.append((self.men_state(), self.read()[MALE[0]]))
            self.install(style="variado")
        app._layered(True, change)
        self.assertEqual(seen, [("no", b"con ropa")])
        self.assertEqual((self.men_state(), self.read()[MALE[0]]), ("ok", b"varia0"))
        self.assertEqual(self.read()[OWN], b"ajustes")
        app._layered(False, self.uninstall)
        self.assertEqual({k: v for k, v in self.read().items() if k != ARMOR}, self.before)

    def test_si_no_se_puede_quitar_no_se_toca_lo_de_debajo(self) -> None:
        gui, app = self.window()
        men.install(self.men, self.data, "normal")
        fn = mock.Mock()
        with mock.patch.object(men.verifier, "is_game_process_running", lambda: True), \
                mock.patch.object(gui.messagebox, "showwarning") as warn:
            app._layered(True, fn)
        fn.assert_not_called()
        warn.assert_called_once()

    def test_la_capa_no_mezcla_su_diario_con_el_del_pack(self) -> None:
        men.install(self.men, self.data, "normal")
        self.assertIsNone(Journal.load(self.data.parent))

    def test_receta_real(self) -> None:
        recipe = men.MenRecipe.load(DATA / "SkyrimT-Men.json")
        pack = json.loads((DATA / "SkyrimT-Bodies.json").read_text(encoding="utf-8"))
        self.assertTrue(set(recipe.body["files"]) <= set(pack["files"]))
        self.assertEqual(len(recipe.sizes()), len(recipe.files) + len(recipe.texts) + 2)
        self.assertEqual({Path(p).suffix for p in recipe.sizes()},
                         {".dds", ".nif", ".tri", ".hkx", ".dll", ".esp", ".pex", ".txt", ".ini"})
        self.assertEqual({p for p in recipe.sizes() if p.endswith((".dll", ".esp"))},
                         {"thenewgentleman.esp", r"skse\plugins\thenewgentleman.dll"})
        ini = next(iter(recipe.texts.values()))
        for race in ("2c65c", "108272", "2c659", "2c65b", "2c65a"):
            self.assertIn(f"ExcludeRace = 0x{race}~Skyrim.esm\r\n", ini)


if __name__ == "__main__":
    unittest.main()
