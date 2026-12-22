"""Instalación completa en un Skyrim desechable, sin ventanas ni red."""
from __future__ import annotations

import os
import shutil
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_cuerpos import Base, F1
from test_engine import _create_mini_manifest_and_archive

from skyrim_pack_launcher.core import bodies, but_better, installer
from skyrim_pack_launcher.core.config import SourceArchive
from skyrim_pack_launcher.core.hasher import sha256_file
from skyrim_pack_launcher.core.verifier import verify_pack


class Coordinador(Base):
    def setUp(self) -> None:
        super().setUp()
        # gui prepara el registro y el mezclador al importarse.
        with mock.patch.object(Path, "home", return_value=self.tmp), \
                mock.patch.dict(os.environ, {"SDL_AUDIODRIVER": "dummy"}), \
                mock.patch("logging.basicConfig"):
            from skyrim_pack_launcher import gui

        def patch(target, name, **kwargs):
            p = mock.patch.object(target, name, **kwargs)
            self.addCleanup(p.stop)
            return p.start()

        self.running = patch(gui, "is_game_process_running", return_value=False)
        patch(installer, "is_game_process_running", return_value=False)
        self.dialogs = patch(gui, "messagebox")
        self.dialogs.askyesno.return_value = True
        self.choice = gui.BodyChoice("variado", True, False, False)
        self.app = app = gui.LauncherApp.__new__(gui.LauncherApp)
        app.root = SimpleNamespace(after=lambda ms, fn, *args: fn(*args))
        app._run_threaded = lambda fn, *args: fn(*args)
        app._job = app._prog = app.journal = None
        app._step_label = ""
        app.var_style = mock.Mock()
        app._refresh_status = mock.Mock()
        app._toast = mock.Mock()
        app._reset_progress = mock.Mock()
        app._damaged_sources = set()
        app._BODIES_PREFS = self.tmp / "prefs.json"
        app.game_info = SimpleNamespace(game_dir=self.data.parent, data_dir=self.data)
        (self.data.parent / "SkyrimSE.exe").touch()
        app.downloads_path = self.tmp / "Descargas"
        app.downloads_path.mkdir()
        app._pack_dir = app.downloads_path
        app._search_folders = lambda: [app.downloads_path]
        app.archives = {}
        app.manifest, _, _ = _create_mini_manifest_and_archive(app.downloads_path)
        tool = self.tool(201, "BodySlide.zip", "herramienta.txt")
        cbpc = self.tool(21224, "CBPC.zip", "SSE 1.6.1170/cbp.dll")
        app.full_manifest = app.manifest.subset([*app.manifest.sources, tool, cbpc])
        app.recipe = replace(self.recipe, tool_trees=[{"nexus_mod_id": 201, "nexus_file_id": 1}])
        app._get_selected_manifest = mock.Mock(return_value=app.manifest)
        app._body_choice = mock.Mock(return_value=self.choice)
        app._do_tbb_install = mock.Mock(side_effect=self.together)
        app._update_but_better = mock.Mock(side_effect=self.restore_better)
        app._build_bodies = mock.Mock(side_effect=self.build_bodies)
        app._start_download_queue = mock.Mock(side_effect=AssertionError("Nexus inesperado"))
        app._get_archives = mock.Mock(wraps=app._get_archives)
        app._run_job = mock.Mock(wraps=app._run_job)
        self.better = self.data / but_better.FOLDER / but_better.EXE

    def tool(self, number: int, name: str, member: str) -> SourceArchive:
        archive = self.app.downloads_path / name
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr(member, b"simulado")
        return SourceArchive(number, 1, name, sha256_file(archive), archive.stat().st_size,
                             name, "", 0, optional=True, tool=True)

    def together(self, *, automatic: bool) -> bool:
        self.assertTrue(automatic)
        self.make("juego", {"skse64_loader.exe": b"", "skse64_1_6_1170.dll": b"",
                            "Data/SkyrimTogetherReborn/SkyrimTogether.exe": b"",
                            "Data/SKSE/Plugins/versionlib-1-6-1170-0.bin": b""})
        self.better.write_bytes(b"simulado")
        return True

    def restore_better(self, data_dir: Path, *, may_install: bool) -> int:
        self.assertEqual(data_dir, self.data)
        self.assertTrue(may_install)
        self.better.write_bytes(b"simulado")
        return 1

    def build_bodies(self, archives: dict, style: str) -> tuple[Path, None]:
        # Sustituye solo el proceso externo. La copia a Data y el diario son reales.
        self.assertTrue(self.app._is_together_ready())
        self.assertIn((201, 1), archives)
        self.assertEqual(style, self.choice.style)
        work = self.tmp / "BodySlide"
        shutil.copytree(self.out, work / "out")
        return work, None

    def test_instala_en_orden_y_no_busca_descargas_al_repetir(self) -> None:
        app = self.app
        phases = []
        progress = app._set_progress

        def capture(*args, **kwargs):
            progress(*args, **kwargs)
            phase = app._prog["phase"].split(" · ")[0]
            if phase.startswith("Paso ") and phase not in phases:
                phases.append(phase)

        app._set_progress = capture
        app._cmd_install_all()
        self.dialogs.askyesno.assert_called_once()
        self.dialogs.showwarning.assert_not_called()
        self.dialogs.showerror.assert_not_called()
        self.assertEqual(phases, [f"Paso {i} de 4" for i in range(1, 5)])
        app._run_job.assert_called_once()
        app._do_tbb_install.assert_called_once_with(automatic=True)
        self.assertEqual([[s.nexus_mod_id for s in c.args[0].sources]
                          for c in app._get_archives.call_args_list], [[99999], [201, 21224]])
        self.assertTrue(verify_pack(app.manifest, self.data).is_clean)
        self.assertEqual(bodies.installed_style(self.data), "variado")
        self.assertEqual((self.data / F1).read_bytes(), b"NUDE")
        self.assertEqual((self.data / "SKSE/Plugins/cbp.dll").read_bytes(), b"simulado")
        self.assertEqual(app._body_changes(app._body_status(), self.choice), [])
        self.assertIsNone(app._job)
        self.assertEqual(app._step_label, "")

        for path in app.downloads_path.iterdir():
            path.unlink()
        app.archives.clear()
        app._get_archives.reset_mock()
        app._do_install_all(self.choice, app.manifest)
        app._toast.assert_called_with("Todo está instalado. No necesitas descargar nada.")
        app._get_archives.assert_not_called()
        app._start_download_queue.assert_not_called()
        app._do_tbb_install.assert_called_once()
        app._build_bodies.assert_called_once()

    def test_solo_falta_but_better(self) -> None:
        app = self.app
        app._do_install_all(self.choice, app.manifest)
        self.better.unlink()
        app._get_archives.reset_mock()
        app._do_install_all(self.choice, app.manifest)
        app._do_tbb_install.assert_called_once()
        app._update_but_better.assert_called_once_with(self.data, may_install=True)
        app._get_archives.assert_not_called()
        self.assertTrue(self.better.is_file())

    def test_sin_graficos_elegidos_se_instalan_los_cuerpos(self) -> None:
        self.app._do_install_all(self.choice, None)
        self.assertFalse(any((self.data / a.data_path).exists() for a in self.app.manifest.assets))
        self.assertEqual(self.app._body_changes(self.app._body_status(), self.choice), [])

    def test_juego_abierto_no_empieza(self) -> None:
        self.running.return_value = True
        self.app._cmd_install_all()
        self.dialogs.showwarning.assert_called_once()
        self.app._do_tbb_install.assert_not_called()
        self.app._get_archives.assert_not_called()
        self.assertEqual(self.read(), {})
        self.assertIsNone(self.app._job)

    def test_si_se_abre_el_juego_entre_pasos_se_detiene(self) -> None:
        def finish_together(*, automatic: bool) -> bool:
            self.together(automatic=automatic)
            self.running.return_value = True
            return True

        self.app._do_tbb_install.side_effect = finish_together
        with self.assertRaises(installer.GameRunningError):
            self.app._do_install_all(self.choice, self.app.manifest)
        self.app._get_archives.assert_not_called()
        self.assertEqual(self.app._step_label, "")

    def test_no_interrumpe_otra_tarea(self) -> None:
        self.app._job = "verificar"
        self.app._cmd_install_all()
        self.app._run_job.assert_not_called()
        self.dialogs.askyesno.assert_not_called()
        self.assertEqual(self.app._job, "verificar")

    def test_cancelar_nexus_detiene_los_pasos_siguientes(self) -> None:
        app = self.app
        (app.downloads_path / "test_archive.zip").unlink()
        app._start_download_queue.side_effect = installer.CancelledError("Cancelado")
        with self.assertLogs("launcher", level="WARNING"):
            app._cmd_install_all()
        app._start_download_queue.assert_called_once()
        app._build_bodies.assert_not_called()
        app._toast.assert_called_with("Cancelado")
        self.assertFalse((self.data / F1).exists())
        self.assertIsNone(app._job)

    def test_fallo_de_together_no_inicia_los_mods(self) -> None:
        self.app._do_tbb_install.side_effect = RuntimeError("Error simulado")
        with self.assertLogs("launcher", level="ERROR"):
            self.app._cmd_install_all()
        self.app._do_tbb_install.assert_called_once()
        self.app._get_archives.assert_not_called()
        self.dialogs.showwarning.assert_called_once()
        self.assertIsNone(self.app._job)
        self.assertEqual(self.read(), {})


if __name__ == "__main__":
    unittest.main()
