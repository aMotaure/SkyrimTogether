# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ['run_gui.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('data/SkyrimT-Pack-v23.lock.json', 'data'),
        ('data/SkyrimT-Assets-v23.csv', 'data'),
        ('Recursos-Visuales/PNG', 'Recursos-Visuales/PNG'),
        ('Recursos-Visuales/fondo-skyrim.png', 'Recursos-Visuales'),
        ('Recursos-Visuales/SpanishWorld-Skyrim.ico', 'Recursos-Visuales'),
    ],
    hiddenimports=collect_submodules('skyrim_pack_launcher') + [
        'py7zr', 'rarfile', 'PIL',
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
    name='SkyrimTogetherLauncher',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon='Recursos-Visuales/SpanishWorld-Skyrim.ico',
)
