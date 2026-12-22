"""Fuentes que hay que buscar en Descargas, con un juego de prueba."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skyrim_pack_launcher.core.config import Asset, PackManifest, SourceArchive
from skyrim_pack_launcher.core.pending import pending_sources


class Pendientes(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "Data"
        self.data.mkdir()
        (self.data.parent / "Descargas").mkdir()
        self.a, self.b, self.tool = [
            SourceArchive(1, i, f"{i}.zip", "", 0, "", "", n, tool=not n)
            for i, n in [(1, 2), (2, 1), (3, 0)]]
        assets = [Asset(1, i, name, name, 2, "") for i, name in
                  [(1, "cuerpo.nif"), (1, "ropa.nif"), (2, "capa.dds")]]
        for asset in assets:
            (self.data / asset.data_path).write_bytes(b"ok")
        self.pack = PackManifest("test", 1, 1, 3, 3, 6, 0, [], "", "",
                                 [self.a, self.b, self.tool], assets)

    def test_instalado_con_descargas_vacia(self) -> None:
        self.assertEqual(pending_sources(self.pack, self.data), [])

    def test_un_borrado_solo_pide_su_fuente(self) -> None:
        (self.data / "ropa.nif").unlink()
        self.assertEqual(pending_sources(self.pack, self.data), [self.a])

    def test_tamano_incorrecto_sin_duplicar_ni_reordenar(self) -> None:
        for a in self.pack.assets:
            (self.data / a.data_path).write_bytes(b"x")
        self.assertEqual(pending_sources(self.pack, self.data), [self.a, self.b])

    def test_cuerpos_y_capas_reemplazan_rutas(self) -> None:
        (self.data / "cuerpo.nif").unlink()
        (self.data / "capa.dds").write_bytes(b"otra")
        self.assertEqual(pending_sources(
            self.pack, self.data, ignored_paths={"CUERPO.nif", "capa.dds"}), [])
        self.assertEqual(pending_sources(self.pack, self.data), [self.a, self.b])

    def test_herramienta_solo_si_se_necesita(self) -> None:
        self.assertEqual(pending_sources(self.pack, self.data, required={(1, 3)}), [self.tool])


if __name__ == "__main__":
    unittest.main()
