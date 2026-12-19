# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

import os
_python_dir = os.path.dirname(os.path.realpath(os.sys.executable))

a = Analysis(
    ['run_gui.py'],
    pathex=[],
    binaries=[
        ('tools/UnRAR.exe', '.'),
        (os.path.join(_python_dir, 'vcruntime140.dll'), '.'),
        (os.path.join(_python_dir, 'vcruntime140_1.dll'), '.'),
        (os.path.join(_python_dir, 'python3.dll'), '.'),
        (os.path.join(_python_dir, 'python313.dll'), '.'),
        (os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'ucrtbase.dll'), '.'),
    ],
    datas=[
        ('data/SkyrimT-Pack-v23.lock.json', 'data'),
        ('data/SkyrimT-Assets-v23.csv', 'data'),
        ('Recursos-Visuales/PNG', 'Recursos-Visuales/PNG'),
        ('Recursos-Visuales/fondo-skyrim.png', 'Recursos-Visuales'),
        ('Recursos-Visuales/SpanishWorld-Skyrim.ico', 'Recursos-Visuales'),
        ('Recursos-Visuales/launcher.ico', 'Recursos-Visuales'),
        ('Recursos-Visuales/Skyrim-8bit.mp3', 'Recursos-Visuales'),
        ('Recursos-Visuales/SpanishWorld-Skyrim-Mar-de-Nubes-V12.mp4', 'Recursos-Visuales'),
    ],
    hiddenimports=collect_submodules('skyrim_pack_launcher') + [
        'py7zr', 'rarfile', 'PIL', 'pygame', 'cv2',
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
    upx=True,
    upx_exclude=['vcruntime140.dll', 'vcruntime140_1.dll', 'python3.dll', 'python313.dll', 'ucrtbase.dll', 'UnRAR.exe'],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon='Recursos-Visuales/launcher.ico',
)
