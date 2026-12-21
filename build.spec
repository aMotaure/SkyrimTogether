# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.depend.bindepend import get_python_library_path

import os

_python_dll = get_python_library_path()
if not _python_dll or not os.path.isfile(_python_dll):
    raise SystemExit("SkyrimSW: PyInstaller no encontro la DLL de Python.")
_python_dll = os.path.realpath(_python_dll)
_python_dir = os.path.dirname(_python_dll)

_binaries = [('tools/UnRAR.exe', '.')]
for _name in ('vcruntime140.dll', 'vcruntime140_1.dll', 'python3.dll'):
    _p = os.path.join(_python_dir, _name)
    if os.path.isfile(_p):
        _binaries.append((_p, '.'))
_sys32 = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
_ucrt = os.path.join(_sys32, 'ucrtbase.dll')
if os.path.isfile(_ucrt):
    _binaries.append((_ucrt, '.'))
for _d in (_python_dir, os.path.join(_python_dir, 'DLLs'), _sys32):
    if not os.path.isdir(_d):
        continue
    for _f in os.listdir(_d):
        if _f.lower().startswith('api-ms-win-crt-') and _f.lower().endswith('.dll'):
            _binaries.append((os.path.join(_d, _f), '.'))

print(f"[SkyrimSW] Python DLL: {_python_dll}")
print(f"[SkyrimSW] Binaries: {len(_binaries)} archivos")

a = Analysis(
    ['run_gui.py'],
    pathex=[],
    binaries=_binaries,
    datas=[
        ('data/SkyrimT-Pack-v23.lock.json', 'data'),
        ('data/SkyrimT-Assets-v23.csv', 'data'),
        ('data/SkyrimT-Bodies.json', 'data'),
        ('data/SkyrimT-Men.json', 'data'),
        ('data/SkyrimT-OBody.json', 'data'),
        ('data/but-better.json', 'data'),
        ('Recursos-Visuales/PNG', 'Recursos-Visuales/PNG'),
        ('Recursos-Visuales/fondo-skyrim.png', 'Recursos-Visuales'),
        ('Recursos-Visuales/SpanishWorld-Skyrim.ico', 'Recursos-Visuales'),
        ('Recursos-Visuales/launcher.ico', 'Recursos-Visuales'),
        ('Recursos-Visuales/Skyrim-8bit.mp3', 'Recursos-Visuales'),
        ('Recursos-Visuales/SpanishWorld-Skyrim-Mar-de-Nubes-V12.mp4', 'Recursos-Visuales'),
        ('skyrim_pack_launcher/data/cbpc_configs', 'skyrim_pack_launcher/data/cbpc_configs'),
    ],
    hiddenimports=collect_submodules('skyrim_pack_launcher') + [
        'py7zr', 'rarfile', 'PIL', 'pygame', 'cv2',
        'undetected_chromedriver',
        'selenium', 'selenium.webdriver', 'selenium.webdriver.chrome',
        'selenium.webdriver.chrome.service', 'selenium.webdriver.chrome.options',
        'selenium.webdriver.common.by', 'selenium.common.exceptions',
        'webdriver_manager', 'webdriver_manager.chrome',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SkyrimSW',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon='Recursos-Visuales/launcher.ico',
)
