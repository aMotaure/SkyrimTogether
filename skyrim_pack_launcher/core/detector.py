"""Detección de Skyrim SE vía registro de Steam y sistema de archivos."""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import NamedTuple


class GameInfo(NamedTuple):
    game_dir: Path
    data_dir: Path
    exe_path: Path
    exe_version: str
    together_exe: Path | None


SKYRIM_APPID = "489830"


def _read_steam_libraries() -> list[Path]:
    """Lee libraryfolders.vdf para encontrar todas las bibliotecas Steam."""
    libs: list[Path] = []
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Valve\Steam"
        )
        steam_path = Path(winreg.QueryValueEx(key, "InstallPath")[0])
        winreg.CloseKey(key)
    except (OSError, ImportError):
        common_paths = [
            Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")) / "Steam",
            Path("C:\\Program Files\\Steam"),
        ]
        steam_path = None
        for p in common_paths:
            if (p / "steam.exe").is_file():
                steam_path = p
                break
        if not steam_path:
            return libs

    vdf = steam_path / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        libs.append(steam_path)
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                line = line.strip().strip('"')
                if line.startswith("path"):
                    parts = line.split('"')
                    if len(parts) >= 2:
                        p = Path(parts[-2].replace("\\\\", "\\"))
                        if p.is_dir() and p not in libs:
                            libs.append(p)
        except OSError:
            pass
    else:
        libs.append(steam_path)
    return libs


def _get_exe_version(exe: Path) -> str:
    """Extrae la versión del ejecutable vía win32 API o búsqueda binaria."""
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(str(exe), None)
        if size == 0:
            return _get_exe_version_binary(exe)
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(str(exe), 0, size, buf):
            return _get_exe_version_binary(exe)
        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return _get_exe_version_binary(exe)

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]
        info = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        major = (info.dwFileVersionMS >> 16) & 0xFFFF
        minor = info.dwFileVersionMS & 0xFFFF
        build = (info.dwFileVersionLS >> 16) & 0xFFFF
        patch = info.dwFileVersionLS & 0xFFFF
        return f"{major}.{minor}.{build}.{patch}"
    except Exception:
        return _get_exe_version_binary(exe)


def _get_exe_version_binary(exe: Path) -> str:
    try:
        data = exe.read_bytes()
        pattern = b"\xBD\x04\xEF\xFE"
        idx = data.find(pattern)
        if idx < 0 or idx + 52 > len(data):
            return "desconocida"
        ms_ver = struct.unpack_from("<I", data, idx + 8)[0]
        ls_ver = struct.unpack_from("<I", data, idx + 12)[0]
        major = (ms_ver >> 16) & 0xFFFF
        minor = ms_ver & 0xFFFF
        build = (ls_ver >> 16) & 0xFFFF
        patch = ls_ver & 0xFFFF
        return f"{major}.{minor}.{build}.{patch}"
    except Exception:
        return "desconocida"


def detect_skyrim(manual_path: Path | None = None) -> GameInfo | None:
    if manual_path:
        return _check_game_dir(manual_path)

    for lib in _read_steam_libraries():
        candidate = lib / "steamapps" / "common" / "Skyrim Special Edition"
        if candidate.is_dir():
            info = _check_game_dir(candidate)
            if info:
                return info
    return None


def _check_game_dir(game_dir: Path) -> GameInfo | None:
    exe = game_dir / "SkyrimSE.exe"
    if not exe.is_file():
        return None
    data_dir = game_dir / "Data"
    if not data_dir.is_dir():
        return None

    from .safety import find_together_exe
    together = find_together_exe(game_dir)

    return GameInfo(
        game_dir=game_dir,
        data_dir=data_dir,
        exe_path=exe,
        exe_version=_get_exe_version(exe),
        together_exe=together,
    )
