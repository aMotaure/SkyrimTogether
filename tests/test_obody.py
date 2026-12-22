"""RaceMenu y OBody: la capa se pone y se quita sin dejar rastro, con datos inventados."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_cuerpos import Base

from skyrim_pack_launcher.core import men, obody
from skyrim_pack_launcher.core.hasher import sha256_bytes
from skyrim_pack_launcher.core.installer import GameRunningError

REAL = Path(__file__).resolve().parent.parent / "data" / "SkyrimT-OBody.json"
DLL, PEX = r"skse\plugins\skee64.dll", r"scripts\JsonUtil.pex"
CFG = r"SKSE\Plugins\OBody_presetDistributionConfig.json"
NO_KIDS = {"blacklistedRacesFemale": list(obody.CHILD_RACES),
           "blacklistedRacesMale": list(obody.CHILD_RACES)}


class Obody(Base):
    def setUp(self) -> None:
        super().setUp()
        files = {"RaceMenu.esp": b"racemenu", "OBody.esp": b"obody", DLL: b"dll", PEX: b"pex"}
        self.recipe = obody.ObodyRecipe(
            [], [{"source": 1, "entry": k, "path": k, "size": len(v),
                  "sha256": sha256_bytes(v)} for k, v in files.items()],
            {CFG: json.dumps(NO_KIDS)}, ["RaceMenu.esp", "OBody.esp"], [], "rev")
        self.make("obody/rev/files", {**files, CFG: json.dumps(NO_KIDS).encode()})
        for target, name, value in ((obody, "CACHE_DIR", self.tmp / "obody"),
                                    (men.verifier, "is_game_process_running", lambda: False)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local"),
                                         "USERPROFILE": str(self.tmp / "perfil")})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(obody, "DOCUMENTS", self.tmp / "perfil" / "Documents")
        p.start()
        self.addCleanup(p.stop)
        self.saves = obody.saves_dir(self.data.parent)
        self.saves.mkdir(parents=True)
        (self.saves / "Partida1.ess").write_bytes(b"ess")
        (self.saves / "Partida1.skse").write_bytes(b"skse")
        self.plugins = men.plugins_txt(self.data.parent)
        self.plugins.parent.mkdir(parents=True)
        self.plugins.write_bytes(b"# nota\r\n*Otro.esp")
        self.put(PEX, b"pex de antes")
        self.before = self.read()

    def state(self) -> str:
        return obody.state(self.recipe, self.data)

    def test_poner_y_quitar_no_deja_rastro(self) -> None:
        obody.install(self.recipe, self.data)
        self.assertEqual(self.state(), "ok")
        self.assertEqual(self.read()[PEX], b"pex")
        self.assertEqual(self.plugins.read_bytes(),
                         b"# nota\r\n*Otro.esp\r\n*RaceMenu.esp\r\n*OBody.esp\r\n")
        self.assertEqual(obody.remove(self.recipe, self.data), [])
        self.assertEqual(self.read(), self.before)
        self.assertEqual(self.plugins.read_bytes(), b"# nota\r\n*Otro.esp\r\n")
        self.assertEqual(self.state(), "no")

    def test_copia_las_partidas_antes(self) -> None:
        obody.install(self.recipe, self.data)
        copies = list((self.data.parent / ".skyrim-pack-launcher" / "copias").glob("*/*"))
        self.assertEqual(sorted(p.name for p in copies),
                         ["Partida1.ess", "Partida1.skse", "Plugins.txt"])

    def test_sin_plugin_activo_queda_a_medias(self) -> None:
        obody.install(self.recipe, self.data)
        men._set_plugin("OBody.esp", self.data.parent, False)
        self.assertEqual(self.state(), "parcial")
        obody.install(self.recipe, self.data)
        self.assertEqual(self.state(), "ok")

    def test_no_pisa_un_racemenu_propio(self) -> None:
        self.put("RaceMenu.esp", b"el suyo")
        with self.assertRaises(obody.ObodyError):
            obody.install(self.recipe, self.data)
        self.assertEqual(self.read()["RaceMenu.esp"], b"el suyo")
        self.assertEqual(self.state(), "no")

    def test_con_el_juego_abierto_no_toca_nada(self) -> None:
        with mock.patch.object(men.verifier, "is_game_process_running", lambda: True):
            with self.assertRaises(GameRunningError):
                obody.install(self.recipe, self.data)
        self.assertEqual(self.read(), self.before)

    def test_receta_real_sin_ninos(self) -> None:
        recipe = obody.ObodyRecipe.load(REAL)
        cfg = json.loads(next(t for r, t in recipe.texts.items() if r.lower() == obody.CONFIG))
        self.assertTrue(set(obody.CHILD_RACES) <= set(cfg["blacklistedRacesFemale"]))
        self.assertEqual(recipe.plugins, ["SkyUI_SE.esp", "RaceMenu.esp", "OBody.esp"])
        ini = next(t for r, t in recipe.texts.items() if r.lower().endswith("skee64.ini"))
        self.assertIn("bEnableBodyGen=0", ini)
        self.assertFalse(any(f["path"].lower().endswith(".pdb") for f in recipe.files))
        # Sin el schema OBody no lee el reparto (fallo de la 1.8.0)
        schema = next(t for r, t in recipe.texts.items()
                      if r.lower() == r"skse\plugins\obody_presetdistributionconfig_schema.json")
        self.assertIn("\"title\": \"OBodyConfigModel\"", schema)

    def test_receta_nueva_aprovecha_lo_preparado_sin_descargar(self) -> None:
        obody.install(self.recipe, self.data)
        extra = r"SKSE\Plugins\Nuevo.json"
        new = obody.ObodyRecipe(self.recipe.sources, self.recipe.files,
                                {**self.recipe.texts, extra: "{}"}, self.recipe.plugins, [], "rev2")
        self.assertEqual(obody.state(new, self.data), "parcial")
        self.assertFalse(obody.has_cache(new))
        self.assertTrue(obody.upgrade_cache(new))
        self.assertFalse((self.tmp / "obody" / "rev").exists())
        obody.install(new, self.data)
        self.assertEqual(obody.state(new, self.data), "ok")
        self.assertEqual({k.lower(): v for k, v in self.read().items()}[extra.lower()], b"{}")
        self.assertEqual(obody.remove(new, self.data), [])
        self.assertEqual(self.read(), self.before)

    def test_receta_que_no_bloquea_ninos_no_carga(self) -> None:
        raw = json.loads(REAL.read_text("utf-8"))
        cfg = json.loads(raw["texts"][CFG])
        cfg["blacklistedRacesFemale"].remove("NordRaceChild")
        raw["texts"][CFG] = json.dumps(cfg)
        bad = self.tmp / "mala.json"
        bad.write_text(json.dumps(raw), "utf-8")
        with self.assertRaises(ValueError):
            obody.ObodyRecipe.load(bad)


if __name__ == "__main__":
    unittest.main()
