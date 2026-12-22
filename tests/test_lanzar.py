"""JUGAR abre Together sin las DLL de la carpeta temporal del launcher."""
import subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skyrim_pack_launcher.core import launcher


def test_together_se_abre_sin_dll_del_launcher(tmp):
    exe = tmp / "SkyrimTogetherButBetter.exe"; exe.write_bytes(b"MZ" + b"\0" * 64)
    vistos = []
    launcher.popen_clean = lambda cmd, cwd, **k: vistos.append((cmd, cwd, k))
    assert launcher.launch_together(exe)
    assert vistos == [([str(exe)], exe.parent, {"creationflags": subprocess.DETACHED_PROCESS})]


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        test_together_se_abre_sin_dll_del_launcher(Path(d))
    print("1 OK")
