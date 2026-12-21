"""GUI del Skyrim Together Launcher — estilo PZ: todo automatico, todo simple."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import string
import threading
import time
import tkinter as tk
import urllib.request
from dataclasses import replace
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from typing import Callable

LAUNCHER_VERSION = "1.8.0"
GITHUB_REPO = "aMotaure/SkyrimTogether"

_LOG_DIR = Path.home() / ".skyrim_together_launcher"
_LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    filename=str(_LOG_DIR / "launcher.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("launcher")

from PIL import Image, ImageTk, ImageDraw

from .core.config import load_pack, PackManifest
from .core.detector import detect_skyrim, GameInfo
from .core.extractor import extract_all
from .core.hasher import sha256_file
from .core.importer import scan_downloads, scan_multiple_folders
from .core.installer import (
    install_pack, simulate_install, GameRunningError, CancelledError,
)
from .core.journal import Journal, LAUNCHER_DIR
from .core.launcher import (
    find_together_exe, launch_together, validate_together_exe,
)
from .core.nexus import DownloadTracker, open_nexus_page, NexusDownloadQueue, watch_download_folder
from .mod_catalog import get_mod_info, get_categories_with_mods
from .core import bodies, but_better, drive, men, obody, self_update
from .core.together_install import clear_half_done, install_package, is_half_done
from .core.safety import is_game_process_running
from .core.tbb_updater import check_tbb_update, download_tbb_scripts, is_tbb_installed
from .core.verifier import verify_pack, repair_pack, revert_pack

# -- Musica --
try:
    import pygame
    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=4096)
    _MUSIC_OK = True
except Exception:
    _MUSIC_OK = False

# -- Video de fondo --
try:
    import cv2
    _VIDEO_OK = True
except Exception:
    _VIDEO_OK = False

# -- Paleta y fuentes --

PAL = {
    "bg": "#0A121D",
    "panel": "#142231",
    "border": "#355167",
    "text": "#EEF5F9",
    "muted": "#A6BAC9",
    "primary": "#A6E1F7",
    "accent": "#D9A665",
    "success": "#9BDBBB",
    "warning": "#F2C577",
    "error": "#FFAAA5",
}
F_UI = "Segoe UI"
F_TITLE = "Georgia"
PROGRESS_H = 68     # caben fase, barra y detalle

TOGETHER_COMPONENTS = [
    {
        "name": "SKSE64 (Script Extender)",
        "desc": "Requerido por Together y la mayoria de mods",
        "url": "https://skse.silverlock.org/",
        "check_file": "skse64_loader.exe",
        "check_in": "game_dir",
    },
    {
        "name": "Skyrim Together Reborn",
        "desc": "El mod multijugador para jugar con amigos",
        "url": "https://www.nexusmods.com/skyrimspecialedition/mods/69993",
        "check_file": "SkyrimTogether.exe",
        "check_in": "together_dir",
    },
    {
        "name": "Address Library for SKSE",
        "desc": "Dependencia necesaria para Together",
        "url": "https://www.nexusmods.com/skyrimspecialedition/mods/32444",
        "check_file": "versionlib",
        "check_in": "data_skse",
    },
    {
        "name": "CBP Physics (fisica de cuerpos)",
        "desc": "Opcional · Añade fisica realista a cuerpos y pelo",
        "url": "https://www.nexusmods.com/skyrimspecialedition/mods/21224",
        "check_file": "cbp",
        "check_in": "data_skse",
        "optional": True,
        "local_install": True,
    },
]


# -- Utilidades de recursos --

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).parent.parent


def _res_dir() -> Path:
    return _base_dir() / "Recursos-Visuales"


def _data_dir() -> Path:
    return _base_dir() / "data"


def _load_png(name: str, size: tuple[int, int] | None = None) -> Image.Image:
    path = _res_dir() / "PNG" / name
    if not path.is_file():
        path = _res_dir() / name
    img = Image.open(str(path)).convert("RGBA")
    if size:
        img = img.resize(size, Image.LANCZOS)
    return img


# =============================================================
# LauncherApp — 2 pantallas: INICIO y PACK
# =============================================================

class LauncherApp:

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Spanish World · Skyrim Together")
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - 1280) // 2
        y = (sh - 720) // 2
        self.root.geometry(f"1280x720+{x}+{y}")
        self.root.minsize(1024, 600)
        self.root.configure(bg=PAL["bg"])
        self.root.overrideredirect(True)
        self._maximized = False
        self._drag_data = {"x": 0, "y": 0}
        self._restore_geo = f"1280x720+{x}+{y}"
        self._hwnd = 0

        ico = _res_dir() / "launcher.ico"
        if not ico.is_file():
            ico = _res_dir() / "SpanishWorld-Skyrim.ico"
        if ico.is_file():
            self.root.iconbitmap(str(ico))

        # Estado
        self.manifest: PackManifest | None = None
        self.full_manifest: PackManifest | None = None
        self.recipe: bodies.BodiesRecipe | None = None
        self.game_info: GameInfo | None = None
        self.together_exe: Path | None = None
        self.journal: Journal | None = None
        self.archives: dict[tuple[int, int], Path] = {}
        self.downloads_path = Path.home() / "Downloads"
        self._pack_dir = self._find_pack_dir()
        self.together_zip: Path | None = None
        self._cancelled = False
        self._installing = False
        self._job: str | None = None       # tarea en marcha que toca archivos
        self._prog: dict | None = None     # lo que enseña la barra de abajo
        self._toast_until = 0.0
        self._images: dict[str, ImageTk.PhotoImage] = {}
        self._resize_job: str | None = None
        self._current_page = "inicio"
        self._music_volume, self._music_muted = self._load_music_prefs()

        # Auto-carga y deteccion
        self._load_manifest()
        self._auto_detect()
        self._detect_pack()
        self._install_cbpc_configs()

        # Limpiar residuos de actualizaciones anteriores
        self._cleanup_update_files()
        if self.game_info:
            threading.Thread(
                target=bodies.remove_stale_work, args=(self.game_info.game_dir,), daemon=True,
            ).start()

        # Construir interfaz
        self._load_images()
        self._init_video()
        self._build_ui()
        self._start_music()
        if self._video_cap:
            self.root.after(500, self._animate_bg)
        self.root.after(50, self._remove_titlebar)

        if self._is_first_run():
            self.root.after(300, self._show_welcome)

    def _cleanup_update_files(self) -> None:
        if not getattr(sys, "frozen", False):
            return
        threading.Thread(
            target=self_update.cleanup, args=(Path(sys.executable),), daemon=True,
        ).start()

    # ---------------------------------------------------------
    # Bienvenida para nuevos usuarios
    # ---------------------------------------------------------

    _WELCOME_FLAG = _LOG_DIR / "welcome_done"

    def _is_first_run(self) -> bool:
        return not self._WELCOME_FLAG.is_file()

    def _mark_welcome_done(self) -> None:
        try:
            self._WELCOME_FLAG.write_text("1")
        except Exception:
            pass

    def _show_welcome(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Bienvenido a Spanish World")
        win.configure(bg=PAL["panel"])
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        ww, wh = 520, 540
        sx = self.root.winfo_x() + (self.root.winfo_width() - ww) // 2
        sy = self.root.winfo_y() + (self.root.winfo_height() - wh) // 2
        win.geometry(f"{ww}x{wh}+{sx}+{sy}")

        tk.Label(
            win, text="Bienvenido a Spanish World",
            font=(F_TITLE, 20, "bold"), fg=PAL["accent"],
            bg=PAL["panel"],
        ).pack(pady=(24, 4))

        tk.Label(
            win, text="Skyrim Together · Launcher automatico",
            font=(F_UI, 11), fg=PAL["muted"], bg=PAL["panel"],
        ).pack(pady=(0, 16))

        steps = [
            ("1", "Instalar Together",
             "Ve a la pestana TOGETHER y pulsa un boton.\n"
             "El launcher descarga e instala SKSE, Address\n"
             "Library y Together But Better automaticamente."),
            ("2", "Descargar mods graficos",
             "Ve a MODS GRAFICOS, selecciona los que quieras\n"
             "y pulsa DESCARGAR. El launcher abre Nexus\n"
             "y descarga cada mod por ti. Luego pulsa INSTALAR."),
            ("3", "Jugar",
             "Cuando todo este instalado, pulsa JUGAR\n"
             "en la pantalla de inicio. El launcher abre\n"
             "Together y te conecta al servidor."),
        ]

        for num, title, desc in steps:
            row = tk.Frame(win, bg=PAL["bg"], padx=12, pady=8)
            row.pack(fill="x", padx=20, pady=4)

            tk.Label(
                row, text=num, font=(F_TITLE, 18, "bold"),
                fg=PAL["accent"], bg=PAL["bg"], width=2,
            ).pack(side="left", padx=(0, 8))

            text_box = tk.Frame(row, bg=PAL["bg"])
            text_box.pack(side="left", fill="x", expand=True)

            tk.Label(
                text_box, text=title,
                font=(F_UI, 11, "bold"), fg=PAL["text"],
                bg=PAL["bg"], anchor="w",
            ).pack(anchor="w")

            tk.Label(
                text_box, text=desc,
                font=(F_UI, 9), fg=PAL["muted"],
                bg=PAL["bg"], anchor="w", justify="left",
            ).pack(anchor="w")

        tk.Label(
            win, text="Puedes jugar sin los mods graficos · son opcionales",
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["panel"],
        ).pack(pady=(12, 4))

        def _close():
            self._mark_welcome_done()
            win.destroy()

        btn_ok = tk.Button(
            win, text="ENTENDIDO",
            font=(F_UI, 14, "bold"), fg=PAL["bg"], bg=PAL["accent"],
            activeforeground=PAL["bg"], activebackground=PAL["warning"],
            bd=0, cursor="hand2", pady=10,
            command=_close,
        )
        btn_ok.pack(fill="x", padx=40, pady=(8, 20))

        win.protocol("WM_DELETE_WINDOW", _close)

    # ---------------------------------------------------------
    # Auto-deteccion: escanea registro + discos comunes
    # ---------------------------------------------------------

    def _auto_detect(self) -> None:
        info = detect_skyrim()
        if not info:
            for letter in string.ascii_uppercase:
                for base in (
                    f"{letter}:\\Steam\\steamapps\\common\\Skyrim Special Edition",
                    f"{letter}:\\SteamLibrary\\steamapps\\common\\Skyrim Special Edition",
                    f"{letter}:\\Program Files (x86)\\Steam\\steamapps\\common\\Skyrim Special Edition",
                    f"{letter}:\\Program Files\\Steam\\steamapps\\common\\Skyrim Special Edition",
                    f"{letter}:\\Games\\Steam\\steamapps\\common\\Skyrim Special Edition",
                    f"{letter}:\\Games\\SteamLibrary\\steamapps\\common\\Skyrim Special Edition",
                ):
                    p = Path(base)
                    if p.is_dir():
                        info = detect_skyrim(p)
                        if info:
                            break
                if info:
                    break
        if info:
            self.game_info = info
            self.together_exe = find_together_exe(info.game_dir)
            self.journal = Journal.load(info.game_dir)

    def _find_pack_dir(self) -> Path:
        """Busca la carpeta del pack: junto al exe, luego fallback."""
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).parent
        else:
            exe_dir = Path(__file__).parent.parent
        for candidate in [exe_dir, exe_dir / "mods", Path("D:/COSAS/DESCARGAS")]:
            if candidate.is_dir():
                has_archives = any(
                    f.suffix.lower() in (".7z", ".rar", ".zip")
                    for f in candidate.rglob("*") if f.is_file()
                )
                if has_archives:
                    return candidate
        return exe_dir

    def _detect_pack(self) -> None:
        bp = self._pack_dir
        if not bp.is_dir():
            return
        zip_path = bp / "SkyrimTogetherButBetter-Installer.zip"
        if zip_path.is_file():
            self.together_zip = zip_path
        self.downloads_path = bp

    def _load_manifest(self) -> None:
        try:
            d = _data_dir()
            self.full_manifest = load_pack(
                d / "SkyrimT-Pack-v23.lock.json",
                d / "SkyrimT-Assets-v23.csv",
            )
            self.manifest = self.full_manifest.core()
            self.recipe = bodies.BodiesRecipe.load(d / "SkyrimT-Bodies.json")
            self.men = men.MenRecipe.load(d / "SkyrimT-Men.json")
            self.obody = obody.ObodyRecipe.load(d / "SkyrimT-OBody.json")
        except Exception:
            log.exception("MANIFEST: no se pudo cargar")

    def _bodies_state(self) -> tuple[str, int]:
        """('no' | 'parcial' | 'ok', mallas del server que hay puestas)."""
        if not self.game_info or not self.recipe or not self.full_manifest:
            return "no", 0
        data = self.game_info.data_dir
        layer = self.men.body["files"] if self._men_state() != "no" else None
        n = bodies.installed_count(self.recipe, data, layer)
        if bodies.installed_style(data) is None:
            return "parcial", n     # se corto a mitad, aunque haya copiado muy pocas
        if n == len(self.recipe.files):
            return "ok", n
        if n > len(self.recipe.files) // 2:
            return "parcial", n
        try:
            size = (data / bodies.FEMALE_BODY).stat().st_size
        except OSError:
            return "no", n
        known = {self.recipe.files[bodies.FEMALE_BODY],
                 self.recipe.nude["files"][bodies.FEMALE_BODY],
                 *self.recipe.previous_female_sizes} | {
            a.size_bytes for s in self.full_manifest.optional_sources()
            for a in self.full_manifest.assets_for_source(s.nexus_mod_id, s.nexus_file_id)
            if a.data_path.lower() == bodies.FEMALE_BODY
        }
        return ("parcial" if size in known else "no"), n

    def _verify_manifest(self) -> PackManifest:
        base = self._keep_bodies(self.manifest)
        layer: frozenset[str] = frozenset()
        if self._men_state() != "no":
            layer |= self.men.paths()
        if self._obody_state() != "no":
            layer |= self.obody.paths()
        if not layer:
            return base
        assets = [a for a in base.assets if a.data_path.lower() not in layer]
        return replace(base, assets=assets, asset_count=len(assets))

    def _keep_bodies(self, base: PackManifest) -> PackManifest:
        """Quita del pack base las rutas que los cuerpos instalados han sustituido."""
        full = self.full_manifest
        if not full or not self.game_info or self._bodies_state()[0] == "no":
            return base
        optional_paths: dict[str, set[tuple[int, str]]] = {}
        for s in full.optional_sources():
            for a in full.assets_for_source(s.nexus_mod_id, s.nexus_file_id):
                optional_paths.setdefault(a.data_path.lower(), set()).add(
                    (a.size_bytes, a.sha256.lower()))
        data = self.game_info.data_dir
        skip = set()
        for a in base.assets:
            path = a.data_path.lower()
            if path in self.recipe.files:
                skip.add(id(a))     # aunque falte: la del pack base no encaja con el resto
                continue
            opts = optional_paths.get(path, set())
            if not opts:
                continue
            target = data / a.data_path
            if not target.is_file():
                continue
            size = target.stat().st_size
            if size != a.size_bytes:
                skip.add(id(a))
            elif any(sz == size for sz, _ in opts) and \
                    (size, sha256_file(target).lower()) in opts:
                # Mismo tamaño que el del pack base: el hash dice que es del cuerpo
                skip.add(id(a))
        if not skip:
            return base
        assets = [a for a in base.assets if id(a) not in skip]
        return replace(base, assets=assets, asset_count=len(assets))

    def _detect_pack_installed(self) -> bool:
        """Detecta si el pack ya esta instalado verificando assets en Data/."""
        if not self.manifest or not self.game_info:
            return False
        data = self.game_info.data_dir
        sample = self.manifest.assets[::max(1, len(self.manifest.assets) // 20)]
        found = sum(1 for a in sample if (data / a.data_path).is_file())
        return found >= len(sample) * 0.7

    # ---------------------------------------------------------
    # Carga de imagenes
    # ---------------------------------------------------------

    def _load_images(self) -> None:
        try:
            self._bg_pil = Image.open(
                str(_res_dir() / "fondo-skyrim.png")
            ).convert("RGBA")
        except Exception:
            self._bg_pil = Image.new("RGBA", (1920, 1080), PAL["bg"])

        try:
            self._marco_hero_pil = _load_png("marco-hero.png")
        except Exception:
            self._marco_hero_pil = None

        try:
            self._logo_sw_pil = _load_png("logo-sw.png", (72, 72))
            self._images["logo-sw"] = ImageTk.PhotoImage(self._logo_sw_pil)
        except Exception:
            pass

        assets = {
            "marco-accion": ("marco-accion.png", (300, 68)),
            "separador": ("separador.png", (360, 10)),
        }
        for key, (name, size) in assets.items():
            try:
                self._images[key] = ImageTk.PhotoImage(_load_png(name, size))
            except Exception:
                pass

    # ---------------------------------------------------------
    # Fondo: video animado o imagen estatica con gradiente
    # ---------------------------------------------------------

    def _init_video(self) -> None:
        self._video_cap = None
        self._video_frames: list[Image.Image] = []
        self._video_fps = 24
        self._grad_np: "None" = None
        self._grad_np_size = (0, 0)
        self._grad_cache: Image.Image | None = None
        self._grad_cache_size = (0, 0)
        if not _VIDEO_OK:
            return
        mp4 = _res_dir() / "SpanishWorld-Skyrim-Mar-de-Nubes-V12.mp4"
        if not mp4.is_file():
            return
        cap = cv2.VideoCapture(str(mp4))
        if not cap.isOpened():
            return
        self._video_fps = cap.get(cv2.CAP_PROP_FPS) or 24
        self._video_cap = cap
        self._next_frame: bytes | None = None
        self._frame_thread: threading.Thread | None = None

    def _build_grad_np(self, w: int, h: int):
        import numpy as np
        if self._grad_np is not None and self._grad_np_size == (w, h):
            return self._grad_np
        alpha = np.zeros((h, w), dtype=np.float32)
        fade = int(w * 0.62)
        for x in range(fade):
            t = x / fade
            alpha[:, x] = (235 * (1 - t ** 1.5)) / 255.0
        rgb_overlay = np.full((h, w, 3), [10, 18, 29], dtype=np.uint8)
        self._grad_np = (rgb_overlay, alpha)
        self._grad_np_size = (w, h)
        return self._grad_np

    def _make_grad(self, w: int, h: int) -> Image.Image:
        if self._grad_cache and self._grad_cache_size == (w, h):
            return self._grad_cache
        grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(grad)
        fade = int(w * 0.62)
        for x in range(fade):
            t = x / fade
            a = int(235 * (1 - t ** 1.5))
            draw.line([(x, 0), (x, h)], fill=(10, 18, 29, a))
        self._grad_cache = grad
        self._grad_cache_size = (w, h)
        return grad

    def _make_bg(self, w: int, h: int, frame: Image.Image | None = None) -> ImageTk.PhotoImage:
        bg = (frame or self._bg_pil).copy().convert("RGBA")
        bw, bh = bg.size
        scale = max(w / bw, h / bh)
        nw, nh = int(bw * scale), int(bh * scale)
        bg = bg.resize((nw, nh), Image.BILINEAR)
        x_off = nw - w
        bg = bg.crop((x_off, 0, x_off + w, h))
        bg = Image.alpha_composite(bg, self._make_grad(w, h))
        return ImageTk.PhotoImage(bg.convert("RGB"))

    def _process_video_frame(self, raw, w: int, h: int) -> bytes:
        import numpy as np
        bh, bw = raw.shape[:2]
        scale = max(w / bw, h / bh)
        nw, nh = int(bw * scale), int(bh * scale)
        resized = cv2.resize(raw, (nw, nh), interpolation=cv2.INTER_LINEAR)
        x_off = nw - w
        cropped = resized[:h, x_off:x_off + w]
        rgb = cv2.cvtColor(cropped, cv2.COLOR_BGR2RGB)
        overlay, alpha = self._build_grad_np(w, h)
        a3 = alpha[:, :, np.newaxis]
        blended = (rgb.astype(np.float32) * (1 - a3) + overlay.astype(np.float32) * a3).astype(np.uint8)
        return blended.tobytes()

    def _prepare_next_frame(self, w: int, h: int) -> None:
        if not self._video_cap:
            return
        ret, raw = self._video_cap.read()
        if not ret:
            self._video_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, raw = self._video_cap.read()
            if not ret:
                self._next_frame = None
                return
        self._next_frame = self._process_video_frame(raw, w, h)

    def _animate_bg(self) -> None:
        if not self._video_cap:
            return
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        if w < 400 or h < 300:
            self.root.after(int(1000 / self._video_fps), self._animate_bg)
            return
        if self._frame_thread and self._frame_thread.is_alive():
            self.root.after(5, self._animate_bg)
            return
        if self._next_frame:
            expected = w * h * 3
            if len(self._next_frame) == expected:
                img = Image.frombytes("RGB", (w, h), self._next_frame)
                self._bg_photo = ImageTk.PhotoImage(img)
                self.canvas.itemconfig(self._bg_id, image=self._bg_photo)
            self._next_frame = None
        self._frame_thread = threading.Thread(
            target=self._prepare_next_frame, args=(w, h), daemon=True
        )
        self._frame_thread.start()
        self.root.after(int(1000 / self._video_fps), self._animate_bg)

    # ---------------------------------------------------------
    # Construccion de la interfaz
    # ---------------------------------------------------------

    def _build_ui(self) -> None:
        self.canvas = tk.Canvas(self.root, highlightthickness=0, bg=PAL["bg"])
        self.canvas.pack(fill="both", expand=True)

        self._bg_photo = self._make_bg(1280, 720)
        self._bg_id = self.canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)

        # Logo SW + texto
        if "logo-sw" in self._images:
            self.canvas.create_image(
                28, 22, anchor="nw", image=self._images["logo-sw"]
            )
            self.canvas.create_text(
                108, 44, anchor="w",
                text="SPANISH WORLD",
                font=(F_UI, 18, "bold"), fill=PAL["text"],
            )
            self.canvas.create_text(
                108, 72, anchor="w",
                text="SKYRIM TOGETHER",
                font=(F_UI, 9), fill=PAL["primary"],
            )

        # Botones de ventana sobre el canvas (estilo runas nordicas)
        self._wnd_btn_ids: list[int] = []
        self._wnd_shadow_ids: list[int] = []
        btn_data = [
            ("\u2014", self._wnd_minimize, 1180),
            ("\u25FB", self._wnd_maximize, 1212),
            ("\u2715", self._wnd_close, 1244),
        ]
        for sym, cmd, x in btn_data:
            for dx, dy, col in [(1, 1, "#000000"), (0, 0, PAL["accent"])]:
                sid = self.canvas.create_text(
                    x + dx, 18 + dy, text=sym, font=(F_TITLE, 16),
                    fill=col, anchor="n",
                )
                if dx:
                    self._wnd_shadow_ids.append(sid)
                else:
                    self._wnd_btn_ids.append(sid)
                    self.canvas.tag_bind(sid, "<Button-1>", lambda _, c=cmd: c())
                    self.canvas.tag_bind(sid, "<Enter>", lambda _, t=sid, s=sym:
                        self.canvas.itemconfig(t, fill=PAL["warning"] if s != "\u2715" else "#E84855"))
                    self.canvas.tag_bind(sid, "<Leave>", lambda _, t=sid:
                        self.canvas.itemconfig(t, fill=PAL["accent"]))
                    self.canvas.tag_raise(sid)

        # Drag para mover la ventana (zona superior del canvas)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<Double-Button-1>", lambda _: self._wnd_maximize())

        # Marco-hero (decorativo, detras del panel)
        self._marco_photo = None
        self._marco_id = None
        if self._marco_hero_pil:
            m = self._marco_hero_pil.resize((528, 508), Image.LANCZOS)
            self._marco_photo = ImageTk.PhotoImage(m)
            self._marco_id = self.canvas.create_image(
                18, 118, anchor="nw", image=self._marco_photo
            )

        # Panel principal
        self.panel = tk.Frame(self.canvas, bg=PAL["panel"])
        self._panel_win = self.canvas.create_window(
            32, 132, anchor="nw", window=self.panel, width=500, height=480
        )

        # Barra de pestanas estilo launcher pro
        self.tab_bar = tk.Frame(self.panel, bg=PAL["bg"])
        self.tab_bar.pack(fill="x", padx=0, pady=0)

        self._tab_buttons: dict[str, tk.Label] = {}
        self._tab_lines: dict[str, tk.Frame] = {}
        tabs = [
            ("inicio", "INICIO"),
            ("together", "TOGETHER"),
            ("pack", "MODS GRAFICOS"),
        ]
        for page_id, label in tabs:
            col = tk.Frame(self.tab_bar, bg=PAL["bg"])
            col.pack(side="left", fill="y")

            lbl = tk.Label(
                col, text=f"  {label}  ",
                font=(F_UI, 9, "bold"),
                fg=PAL["muted"], bg=PAL["bg"],
                cursor="hand2", padx=8, pady=8,
            )
            lbl.pack(side="top")

            line = tk.Frame(col, bg=PAL["bg"], height=3)
            line.pack(side="bottom", fill="x")

            lbl.bind("<Button-1>", lambda _, p=page_id: self._show_page(p))
            lbl.bind("<Enter>", lambda e, l=lbl: l.configure(fg=PAL["primary"]))
            lbl.bind("<Leave>", lambda e, l=lbl, p=page_id: l.configure(
                fg=PAL["primary"] if self._current_page == p else PAL["muted"]
            ))
            self._tab_buttons[page_id] = lbl
            self._tab_lines[page_id] = line

        # Contenedor de paginas
        self.pages_box = tk.Frame(self.panel, bg=PAL["panel"])
        self.pages_box.pack(fill="both", expand=True, padx=24, pady=(12, 20))

        self._pages: dict[str, tk.Frame] = {}
        self._build_page_inicio()
        self._build_page_together()
        self._build_page_pack()
        self._show_page("inicio")

        # Barra de progreso (abajo del todo)
        self._build_progress_bar()

        # Controles de musica (esquina inferior derecha)
        self._build_music_controls()

        self.root.bind("<Configure>", self._on_resize)

    def _on_resize(self, _evt: tk.Event = None) -> None:
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        if hasattr(self, "_last_size") and self._last_size == (w, h):
            return
        self._last_size = (w, h)
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(30, self._do_resize)

    def _do_resize(self) -> None:
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        if w < 400 or h < 300:
            return

        if not self._video_cap:
            self._bg_photo = self._make_bg(w, h)
            self.canvas.itemconfig(self._bg_id, image=self._bg_photo)
        self._grad_cache_size = (0, 0)

        pw = max(420, min(580, int(w * 0.42)))
        ph = h - 122 - PROGRESS_H
        self.canvas.itemconfig(self._panel_win, width=pw, height=ph)

        if self._marco_hero_pil and self._marco_id:
            mi = self._marco_hero_pil.resize((pw + 28, ph + 28), Image.LANCZOS)
            self._marco_photo = ImageTk.PhotoImage(mi)
            self.canvas.itemconfig(self._marco_id, image=self._marco_photo)

        self.canvas.coords(self._progress_win, 0, h)
        self.canvas.itemconfig(self._progress_win, width=max(100, w - 180), height=PROGRESS_H)

        if hasattr(self, "_music_win"):
            self.canvas.coords(self._music_win, w, h)
            self.canvas.itemconfig(self._music_win, width=180)

        offsets = [100, 68, 36]
        for i, tid in enumerate(self._wnd_btn_ids):
            self.canvas.coords(tid, w - offsets[i], 18)
        for i, sid in enumerate(self._wnd_shadow_ids):
            self.canvas.coords(sid, w - offsets[i] + 1, 19)


    # ---------------------------------------------------------
    # Ventana sin bordes: drag, minimizar, maximizar, cerrar
    # ---------------------------------------------------------

    def _drag_start(self, event: tk.Event) -> None:
        if event.y > 100:
            return
        self._drag_data["x"] = event.x
        self._drag_data["y"] = event.y

    def _drag_move(self, event: tk.Event) -> None:
        if self._maximized:
            return
        dx = event.x - self._drag_data["x"]
        dy = event.y - self._drag_data["y"]
        x = self.root.winfo_x() + dx
        y = self.root.winfo_y() + dy
        self.root.geometry(f"+{x}+{y}")

    def _remove_titlebar(self) -> None:
        import ctypes
        self.root.update_idletasks()
        self._hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        ex = ctypes.windll.user32.GetWindowLongW(self._hwnd, GWL_EXSTYLE)
        ex = (ex | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
        ctypes.windll.user32.SetWindowLongW(self._hwnd, GWL_EXSTYLE, ex)
        self.root.withdraw()
        self.root.after(50, self.root.deiconify)

    def _grip_start(self, event: tk.Event) -> None:
        self._grip_x = event.x_root
        self._grip_y = event.y_root
        self._grip_w = self.root.winfo_width()
        self._grip_h = self.root.winfo_height()

    def _grip_drag(self, event: tk.Event) -> None:
        if self._maximized:
            return
        w = max(1024, self._grip_w + (event.x_root - self._grip_x))
        h = max(600, self._grip_h + (event.y_root - self._grip_y))
        self.root.geometry(f"{w}x{h}")

    def _wnd_minimize(self) -> None:
        import ctypes
        if self._hwnd:
            ctypes.windll.user32.ShowWindow(self._hwnd, 6)

    def _wnd_maximize(self) -> None:
        import ctypes
        if self._maximized:
            self.root.geometry(self._restore_geo)
            self._maximized = False
        else:
            self._restore_geo = self.root.geometry()
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
            self.root.geometry(f"{rect.right - rect.left}x{rect.bottom - rect.top}+{rect.left}+{rect.top}")
            self._maximized = True
        self._last_size = (0, 0)
        self.root.after(50, self._do_resize)

    def _wnd_close(self) -> None:
        if self._job and not messagebox.askyesno(
            "Hay algo a medias",
            f"Se está haciendo esto: {self._job}.\n\nSi cierras ahora quedará a medias. ¿Cerrar igualmente?",
            parent=self.root,
        ):
            return
        if _MUSIC_OK:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        self.root.destroy()

    def _show_page(self, page_id: str) -> None:
        for p in self._pages.values():
            p.pack_forget()
        self._pages[page_id].pack(fill="both", expand=True)
        self._current_page = page_id
        for pid, lbl in self._tab_buttons.items():
            line = self._tab_lines[pid]
            if pid == page_id:
                lbl.configure(fg=PAL["primary"])
                line.configure(bg=PAL["primary"])
            else:
                lbl.configure(fg=PAL["muted"])
                line.configure(bg=PAL["bg"])

    # =========================================================
    #  PAGINA INICIO — simple, automatica, un boton
    # =========================================================

    def _build_page_inicio(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["inicio"] = page

        # Titulo
        tk.Label(
            page, text="Entra a Skyrim\nTogether",
            font=(F_TITLE, 26, "bold"), fg=PAL["text"],
            bg=PAL["panel"], justify="left",
        ).pack(anchor="w")

        tk.Label(
            page, text="Together + mods gráficos · Todo incluido",
            font=(F_UI, 11), fg=PAL["muted"], bg=PAL["panel"],
        ).pack(anchor="w", pady=(4, 6))

        # Separador
        if "separador" in self._images:
            tk.Label(
                page, image=self._images["separador"], bg=PAL["panel"]
            ).pack(anchor="center", pady=4)

        # Estado del juego (auto-detectado)
        self.status_frame = tk.Frame(page, bg=PAL["panel"])
        self.status_frame.pack(anchor="w", fill="x", pady=(6, 0))
        self._build_status_display()

        # Espacio flexible
        tk.Frame(page, bg=PAL["panel"]).pack(fill="both", expand=True)

        # Fase de instalación (oculta hasta que se inicia)
        self.install_phase_frame = tk.Frame(page, bg=PAL["panel"])
        self.install_phase_frame.pack(fill="x", pady=(4, 0))

        # Boton JUGAR (unico boton principal)
        btn_box = tk.Frame(page, bg=PAL["panel"])
        btn_box.pack(anchor="center", pady=(8, 0))

        self.btn_jugar = tk.Button(
            btn_box, text="   JUGAR   ",
            font=(F_TITLE, 18, "bold"),
            fg=PAL["accent"], bg=PAL["panel"],
            activeforeground=PAL["warning"],
            activebackground=PAL["bg"],
            bd=0, cursor="hand2",
            command=self._cmd_play,
        )
        if "marco-accion" in self._images:
            self.btn_jugar.configure(
                image=self._images["marco-accion"], compound="center"
            )
        self.btn_jugar.pack(side="left")
        self._update_play_button()

        # Boton buscar (solo si no se detecto)
        if not self.game_info:
            tk.Button(
                btn_box, text="Buscar Skyrim...",
                font=(F_UI, 9), fg=PAL["primary"], bg=PAL["panel"],
                bd=0, cursor="hand2",
                command=self._cmd_select_game,
            ).pack(side="left", padx=(16, 0))


    def _build_status_display(self) -> None:
        for w in self.status_frame.winfo_children():
            w.destroy()

        # Skyrim
        if self.game_info:
            self._status_label(
                self.status_frame, "✔",
                f"Skyrim SE {self.game_info.exe_version}",
                PAL["success"],
            )
        else:
            self._status_label(
                self.status_frame, "✖",
                "Skyrim no detectado",
                PAL["error"],
            )

        # Together
        if self.together_exe:
            self._status_label(
                self.status_frame, "✔",
                f"Cliente detectado: {self.together_exe.name}",
                PAL["success"],
            )
        elif self.game_info:
            self._status_label(
                self.status_frame, "✖",
                "Together no encontrado",
                PAL["warning"],
            )
            self._build_together_checklist()
        else:
            self._status_label(
                self.status_frame, "○",
                "Together: detecta Skyrim primero",
                PAL["muted"],
            )

        # Pack
        pack_installed = self._detect_pack_installed()
        if pack_installed:
            self._status_label(
                self.status_frame, "✔",
                "Archivos gráficos detectados · verificar integridad",
                PAL["success"],
            )
        elif self.manifest:
            self._status_label(
                self.status_frame, "○",
                f"Pack grafico: {self.manifest.mod_count} mods disponibles",
                PAL["muted"],
            )

        # Pack
        if self._pack_dir.is_dir():
            self._status_label(
                self.status_frame, "✔",
                f"Pack: {self._pack_dir}",
                PAL["success"],
            )
        else:
            self._status_label(
                self.status_frame, "○",
                "Archivos del pack no encontrados",
                PAL["warning"],
            )

    def _status_label(self, parent: tk.Frame, icon: str, text: str, color: str) -> None:
        row = tk.Frame(parent, bg=PAL["bg"], padx=8, pady=4)
        row.pack(anchor="w", fill="x", pady=2)
        tk.Label(
            row, text=f" {icon}  {text}",
            font=(F_UI, 10), fg=color, bg=PAL["bg"],
        ).pack(anchor="w")

    def _build_together_checklist(self) -> None:
        """Muestra que componentes faltan con boton de descarga."""
        if not self.game_info:
            return

        box = tk.Frame(self.status_frame, bg=PAL["bg"])
        box.pack(anchor="w", fill="x", padx=(16, 0), pady=(4, 0))

        tk.Label(
            box, text="Componentes necesarios:",
            font=(F_UI, 9, "bold"), fg=PAL["text"], bg=PAL["bg"],
        ).pack(anchor="w", padx=8, pady=(6, 2))

        for comp in TOGETHER_COMPONENTS:
            is_optional = comp.get("optional", False)
            installed = self._check_component(comp)
            row = tk.Frame(box, bg=PAL["bg"])
            row.pack(anchor="w", fill="x", padx=8, pady=1)

            if installed:
                tk.Label(
                    row, text=f"  ✔ {comp['name']}",
                    font=(F_UI, 9), fg=PAL["success"], bg=PAL["bg"],
                ).pack(side="left")
            else:
                miss_color = PAL["muted"] if is_optional else PAL["error"]
                miss_icon = "○" if is_optional else "✖"
                tk.Label(
                    row, text=f"  {miss_icon} {comp['name']}",
                    font=(F_UI, 9), fg=miss_color, bg=PAL["bg"],
                ).pack(side="left")
                if comp.get("local_install") and self._find_cbpc_archive():
                    tk.Button(
                        row, text="Instalar (ya descargado)",
                        font=(F_UI, 8, "bold"), fg=PAL["bg"], bg=PAL["success"],
                        bd=0, cursor="hand2", padx=4,
                        command=self._cmd_install_cbpc,
                    ).pack(side="left", padx=(8, 0))
                else:
                    tk.Button(
                        row, text="Descargar →",
                        font=(F_UI, 8), fg=PAL["primary"], bg=PAL["bg"],
                        bd=0, cursor="hand2",
                        command=lambda url=comp["url"]: self._open_url(url),
                    ).pack(side="left", padx=(8, 0))

        tk.Label(
            box, text="",
            font=(F_UI, 1), bg=PAL["bg"],
        ).pack(pady=(0, 4))

        tk.Button(
            box, text=" Verificar de nuevo ",
            font=(F_UI, 9), fg=PAL["bg"], bg=PAL["primary"],
            activeforeground=PAL["bg"], activebackground=PAL["success"],
            bd=0, cursor="hand2", padx=8, pady=2,
            command=self._cmd_recheck,
        ).pack(anchor="w", padx=8, pady=(2, 8))

    def _check_component(self, comp: dict) -> bool:
        if not self.game_info:
            return False
        gd = self.game_info.game_dir
        dd = self.game_info.data_dir
        if not comp.get("optional") and is_half_done(gd):
            return False
        if comp["check_in"] == "game_dir":
            return (gd / comp["check_file"]).is_file()
        elif comp["check_in"] == "together_dir":
            return (dd / "SkyrimTogetherReborn" / comp["check_file"]).is_file()
        elif comp["check_in"] == "data_skse":
            skse = dd / "SKSE" / "Plugins"
            if skse.is_dir():
                return any(
                    f.name.lower().startswith(comp["check_file"])
                    for f in skse.iterdir() if f.is_file()
                )
        return False

    def _find_cbpc_archive(self) -> Path | None:
        """Busca en las descargas el archivo exacto de CBPC (Nexus 21224) del pack."""
        src = next((x for x in self.full_manifest.sources if x.nexus_mod_id == 21224), None) \
            if self.full_manifest else None
        if src is None:
            return None
        return next(filter(None, (watch_download_folder(d, src) for d in self._search_folders())), None)

    def _game_runtime_folder(self) -> str | None:
        """Carpeta del FOMOD de CBPC para este juego, p.ej. 'SSE 1.7.104'."""
        gd = self.game_info.game_dir
        for f in gd.glob("skse64_*.dll"):
            parts = f.stem.split("_")[1:]
            if len(parts) == 3 and all(p.isdigit() for p in parts):
                store = "GOG" if (gd / "Galaxy64.dll").is_file() else "SSE"
                return f"{store} {'.'.join(parts)}"
        return None

    def _install_cbpc_from_archive(self, archive: Path) -> str | None:
        """Instala cbp.dll de la version correcta. Devuelve None o el error."""
        runtime = self._game_runtime_folder()
        if not runtime:
            return "No se encuentra SKSE instalado (instala Together primero)."
        tmp = self.game_info.game_dir / LAUNCHER_DIR / "cbpc_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            extract_all(archive, tmp)
            dll = next(
                (f for f in tmp.rglob("cbp.dll") if f.parent.name.lower() == runtime.lower()),
                None,
            )
            if dll is None:
                return f"Este CBPC no trae version para tu juego ({runtime})."
            plugins = self.game_info.data_dir / "SKSE" / "Plugins"
            plugins.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dll, plugins / "cbp.dll")
            log.info(f"CBPC: instalado cbp.dll ({runtime}) desde {archive.name}")
        except Exception as e:
            log.exception("CBPC: error instalando")
            return str(e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._install_cbpc_configs()
        return None

    def _cmd_install_cbpc(self) -> None:
        if self._job:
            self._toast(f"Espera a que termine: {self._job}.")
            return
        archive = self._find_cbpc_archive()
        if not archive:
            messagebox.showinfo(
                "CBPC",
                "No encuentro el archivo de CBPC en Descargas.\n"
                "Descargalo desde Nexus (boton Descargar) y pulsa de nuevo.",
                parent=self.root,
            )
            return
        if is_game_process_running():
            messagebox.showwarning("Juego abierto", "Cierra Skyrim y Together antes de instalar.")
            return
        err = self._install_cbpc_from_archive(archive)
        if err:
            messagebox.showwarning("CBPC", f"No se pudo instalar CBPC:\n{err}", parent=self.root)
        else:
            messagebox.showinfo(
                "CBPC", "Fisicas CBPC instaladas con la configuracion del server.",
                parent=self.root,
            )
        self._build_status_display()
        self._update_play_button()
        if hasattr(self, "together_list_frame"):
            self._refresh_together_list()

    def _install_cbpc_configs(self) -> None:
        """Si CBPC esta instalado, copia las configs de fisica incluidas."""
        if not self.game_info:
            return
        skse_plugins = self.game_info.data_dir / "SKSE" / "Plugins"
        if not skse_plugins.is_dir():
            return
        cbp_dll = any(
            f.name.lower() == "cbp.dll"
            for f in skse_plugins.iterdir() if f.is_file()
        )
        if not cbp_dll:
            return
        src = _base_dir() / "skyrim_pack_launcher" / "data" / "cbpc_configs"
        if not src.is_dir():
            return
        copied = 0
        for cfg in src.iterdir():
            if not cfg.is_file():
                continue
            dst = skse_plugins / cfg.name
            if dst.is_file() and dst.read_bytes() == cfg.read_bytes():
                continue
            if dst.is_file():
                orig = dst.with_name(dst.name + ".orig")
                if not orig.exists():
                    shutil.copy2(dst, orig)
            shutil.copy2(cfg, dst)
            copied += 1
        if copied:
            log.info(f"CBPC: {copied} configs copiadas a {skse_plugins}")

    def _is_together_ready(self) -> bool:
        if not self.game_info:
            return False
        return all(
            self._check_component(c)
            for c in TOGETHER_COMPONENTS
            if not c.get("optional")
        )

    def _update_play_button(self) -> None:
        if not hasattr(self, "btn_jugar"):
            return
        ready = self._is_together_ready()
        if ready:
            self.btn_jugar.configure(
                state="normal", cursor="hand2",
                fg=PAL["accent"],
            )
        else:
            self.btn_jugar.configure(
                state="disabled", cursor="",
                disabledforeground=PAL["muted"],
            )

    # =========================================================
    #  PAGINA TOGETHER — checklist de componentes
    # =========================================================

    def _build_page_together(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["together"] = page

        tk.Label(
            page, text="Together But Better",
            font=(F_TITLE, 20, "bold"), fg=PAL["text"], bg=PAL["panel"],
        ).pack(anchor="w")

        tk.Label(
            page,
            text="Instala SKSE, Address Library, Together Reborn\n"
                 "y But Better en la misma versión que el server.",
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["panel"],
            justify="left",
        ).pack(anchor="w", pady=(2, 6))

        # Boton principal de instalacion
        self.btn_tbb_install = tk.Button(
            page, text="  INSTALAR / ACTUALIZAR TOGETHER  ",
            font=(F_UI, 11, "bold"), fg=PAL["bg"], bg="#8E44AD",
            activeforeground=PAL["bg"], activebackground="#6C3483",
            bd=0, cursor="hand2", padx=16, pady=8,
            command=self._cmd_tbb_install,
        )
        self.btn_tbb_install.pack(anchor="w", pady=(0, 8))

        tk.Label(
            page, text="Componentes detectados:",
            font=(F_UI, 9, "bold"), fg=PAL["text"], bg=PAL["panel"],
        ).pack(anchor="w", pady=(4, 2))

        self.together_list_frame = tk.Frame(page, bg=PAL["panel"])
        self.together_list_frame.pack(fill="both", expand=True)
        self._refresh_together_list()

        bottom = tk.Frame(page, bg=PAL["panel"])
        bottom.pack(fill="x", pady=(8, 0))
        tk.Button(
            bottom, text=" Detectar componentes ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["primary"],
            bd=0, cursor="hand2", padx=10, pady=4,
            command=self._cmd_recheck,
        ).pack(side="left")

        guide_lbl = tk.Label(
            bottom, text="Ver instrucciones",
            font=(F_UI, 9, "underline"), fg=PAL["primary"],
            bg=PAL["panel"], cursor="hand2",
        )
        guide_lbl.pack(side="left", padx=(12, 0))
        guide_lbl.bind("<Button-1>", lambda _: self._show_welcome())

    def _refresh_together_list(self) -> None:
        for w in self.together_list_frame.winfo_children():
            w.destroy()

        required = [c for c in TOGETHER_COMPONENTS if not c.get("optional")]
        optional = [c for c in TOGETHER_COMPONENTS if c.get("optional")]

        for comp in required:
            self._together_card(comp)

        if optional:
            tk.Label(
                self.together_list_frame,
                text="Opcionales:",
                font=(F_UI, 9, "bold"), fg=PAL["muted"],
                bg=PAL["panel"],
            ).pack(anchor="w", pady=(8, 2))
            for comp in optional:
                self._together_card(comp)

    def _together_card(self, comp: dict) -> None:
        is_optional = comp.get("optional", False)
        installed = self._check_component(comp)
        card = tk.Frame(
            self.together_list_frame, bg=PAL["bg"],
            highlightbackground=PAL["border"], highlightthickness=1,
        )
        card.pack(fill="x", pady=3)

        top = tk.Frame(card, bg=PAL["bg"])
        top.pack(fill="x", padx=10, pady=(6, 0))

        if installed:
            icon, color = "✔", PAL["success"]
        elif is_optional:
            icon, color = "○", PAL["muted"]
        else:
            icon, color = "✖", PAL["error"]

        tk.Label(
            top, text=f"{icon} {comp['name']}",
            font=(F_UI, 10, "bold"), fg=color, bg=PAL["bg"],
        ).pack(side="left")

        if not installed:
            tk.Button(
                top, text=" Descargar → ",
                font=(F_UI, 9), fg=PAL["bg"], bg=PAL["primary"],
                bd=0, cursor="hand2",
                command=lambda url=comp["url"]: self._open_url(url),
            ).pack(side="right")
            if comp.get("local_install") and self._find_cbpc_archive():
                tk.Button(
                    top, text=" Instalar (ya descargado) ",
                    font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["success"],
                    bd=0, cursor="hand2",
                    command=self._cmd_install_cbpc,
                ).pack(side="right", padx=(0, 6))

        tk.Label(
            card, text=comp["desc"],
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["bg"],
        ).pack(anchor="w", padx=10, pady=(0, 6))

    # =========================================================
    #  PAGINA PACK GRAFICO — lista con checkboxes por mod
    # =========================================================

    def _build_page_pack(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["pack"] = page

        # Agrupar sources por nexus_mod_id
        self._mod_groups: dict[int, list] = {}
        self._mod_labels: dict[int, str] = {}
        if self.full_manifest:
            for src in self.full_manifest.sources:
                self._mod_groups.setdefault(src.nexus_mod_id, []).append(src)
                if src.nexus_mod_id not in self._mod_labels:
                    self._mod_labels[src.nexus_mod_id] = src.label

        # Pack base marcado; cuerpos opcionales solo si ya estan descargados
        self._mod_vars: dict[int, tk.BooleanVar] = {}
        self._body_mods = [
            mod_id for mod_id, srcs in self._mod_groups.items()
            if any(s.optional for s in srcs)
        ]
        body_state = self._bodies_state()[0]
        for mod_id in self._mod_groups:
            self._mod_vars[mod_id] = tk.BooleanVar(
                value=mod_id not in self._body_mods or body_state != "no"
            )

        # Titulo
        tk.Label(
            page, text="Mods Graficos",
            font=(F_TITLE, 20, "bold"), fg=PAL["text"], bg=PAL["panel"],
        ).pack(anchor="w")

        count = len(self._mod_groups) - len(self._body_mods)
        tk.Label(
            page,
            text=f"{count} mods del pack · Marca los que quieras instalar. "
                 "Los cuerpos son opcionales.",
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["panel"],
            justify="left",
        ).pack(anchor="w", pady=(2, 4))

        # Cuerpos y fisicas: un solo boton para todo
        if self.recipe and self._body_mods:
            box = tk.Frame(
                page, bg=PAL["bg"],
                highlightbackground=PAL["accent"], highlightthickness=1,
            )
            box.pack(fill="x", pady=(0, 6))
            styles_row = tk.Frame(box, bg=PAL["bg"])
            styles_row.pack(side="bottom", fill="x", padx=4, pady=(0, 4))
            tk.Label(styles_row, text="Estilo:", font=(F_UI, 8, "bold"),
                     fg=PAL["text"], bg=PAL["bg"]).pack(side="left", padx=(4, 2))
            self.var_style = tk.StringVar(value=self._load_style_pref())
            for key, style in self.recipe.styles.items():
                tk.Radiobutton(
                    styles_row, text=style["label"], value=key, variable=self.var_style,
                    command=self._cmd_style,
                    font=(F_UI, 8), fg=PAL["text"], bg=PAL["bg"], selectcolor=PAL["panel"],
                    activeforeground=PAL["text"], activebackground=PAL["bg"],
                    bd=0, highlightthickness=0, cursor="hand2",
                ).pack(side="left", padx=(0, 6))
            self.btn_bodies = tk.Button(
                box, text="", font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["accent"],
                activeforeground=PAL["bg"], activebackground=PAL["success"],
                disabledforeground=PAL["bg"],
                bd=0, cursor="hand2", padx=10, pady=5, command=self._cmd_bodies,
            )
            self.btn_bodies.pack(side="right", padx=8, pady=6)
            tk.Label(
                box, text="Cuerpos y físicas (opcional)",
                font=(F_UI, 10, "bold"), fg=PAL["text"], bg=PAL["bg"],
            ).pack(anchor="w", padx=8, pady=(5, 0))
            self.lbl_bodies = tk.Label(
                box, text="", font=(F_UI, 8), fg=PAL["muted"], bg=PAL["bg"],
                justify="left", wraplength=290,
            )
            self.lbl_bodies.pack(anchor="w", padx=8)
            self.var_nude = tk.BooleanVar(value=bool(
                self._load_nude_pref() if self._wanted_nude is None else self._wanted_nude))
            tk.Checkbutton(
                box, text="Mujeres sin ropa interior (desnudo completo)",
                variable=self.var_nude, command=self._cmd_nude,
                font=(F_UI, 8), fg=PAL["text"], bg=PAL["bg"], selectcolor=PAL["panel"],
                activeforeground=PAL["text"], activebackground=PAL["bg"],
                bd=0, highlightthickness=0, cursor="hand2",
            ).pack(anchor="w", padx=4)
            if self.men:
                self.var_men = tk.BooleanVar(value=self._men_state() != "no")
                self.chk_men = tk.Checkbutton(
                    box, text="", variable=self.var_men, command=self._cmd_men,
                    font=(F_UI, 8), fg=PAL["text"], bg=PAL["bg"], selectcolor=PAL["panel"],
                    activeforeground=PAL["text"], activebackground=PAL["bg"],
                    bd=0, highlightthickness=0, cursor="hand2",
                )
                self.chk_men.pack(anchor="w", padx=4)
            if self.obody:
                self.var_obody = tk.BooleanVar(value=self._obody_state() != "no")
                self.chk_obody = tk.Checkbutton(
                    box, text="", variable=self.var_obody, command=self._cmd_obody,
                    font=(F_UI, 8), fg=PAL["text"], bg=PAL["bg"], selectcolor=PAL["panel"],
                    activeforeground=PAL["text"], activebackground=PAL["bg"],
                    bd=0, highlightthickness=0, cursor="hand2",
                )
                self.chk_obody.pack(anchor="w", padx=4)
            self._refresh_bodies_box()

        # Barra de seleccion + boton instalar
        action_row = tk.Frame(page, bg=PAL["panel"])
        action_row.pack(fill="x", pady=(0, 2))

        tk.Button(
            action_row, text="Todo",
            font=(F_UI, 8, "bold"), fg=PAL["primary"], bg=PAL["bg"],
            bd=0, cursor="hand2", padx=6, pady=2,
            command=self._cmd_select_all,
        ).pack(side="left")
        tk.Button(
            action_row, text="Ninguno",
            font=(F_UI, 8), fg=PAL["muted"], bg=PAL["bg"],
            bd=0, cursor="hand2", padx=6, pady=2,
            command=self._cmd_deselect_all,
        ).pack(side="left", padx=(4, 0))

        self.lbl_selected = tk.Label(
            action_row, text="",
            font=(F_UI, 8), fg=PAL["muted"], bg=PAL["panel"],
        )
        self.lbl_selected.pack(side="left", padx=(8, 0))

        self.btn_install_mods = tk.Button(
            action_row, text="  INSTALAR  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["primary"],
            activeforeground=PAL["bg"], activebackground=PAL["accent"],
            bd=0, cursor="hand2", padx=10, pady=4,
            command=self._cmd_install_mods_only,
        )
        self.btn_install_mods.pack(side="right")

        self.btn_download_install = tk.Button(
            action_row, text="  DESCARGAR  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["accent"],
            activeforeground=PAL["bg"], activebackground=PAL["warning"],
            bd=0, cursor="hand2", padx=10, pady=4,
            command=self._cmd_download_and_install,
        )
        self.btn_download_install.pack(side="right", padx=(0, 6))

        self.mod_search = tk.StringVar()
        search_row = tk.Frame(page, bg=PAL["panel"])
        search_row.pack(fill="x", pady=4)
        tk.Label(search_row, text="Buscar mod", bg=PAL["panel"], fg=PAL["text"]).pack(side="left")
        tk.Entry(search_row, textvariable=self.mod_search).pack(side="left", fill="x", expand=True, padx=8)
        self.mod_search.trace_add("write", lambda *_: self._populate_mod_checkboxes())

        # Estado
        status_row = tk.Frame(page, bg=PAL["panel"])
        status_row.pack(fill="x")

        self.lbl_archives = tk.Label(
            status_row, text="",
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["panel"],
        )
        self.lbl_archives.pack(side="left")

        self.lbl_pack_state = tk.Label(
            status_row, text="",
            font=(F_UI, 9), fg=PAL["muted"], bg=PAL["panel"],
        )
        self.lbl_pack_state.pack(side="left", padx=(12, 0))
        self._refresh_pack_state()

        # Fila inferior: verificar / desinstalar
        bottom = tk.Frame(page, bg=PAL["panel"])
        bottom.pack(side="bottom", fill="x", pady=(4, 0))

        tk.Button(
            bottom, text="  VERIFICAR / REPARAR  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["primary"],
            activeforeground=PAL["bg"], activebackground=PAL["success"],
            bd=0, cursor="hand2", padx=8, pady=4,
            command=self._cmd_verify,
        ).pack(side="left")

        tk.Button(
            bottom, text="  DESINSTALAR MODS  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg="#c0392b",
            activeforeground=PAL["bg"], activebackground="#e74c3c",
            bd=0, cursor="hand2", padx=8, pady=4,
            command=self._cmd_uninstall_mods,
        ).pack(side="right")

        # Lista de mods scrollable con checkboxes
        list_frame = tk.Frame(page, bg=PAL["panel"])
        list_frame.pack(fill="both", expand=True, pady=(4, 0))

        self._pack_canvas = tk.Canvas(
            list_frame, bg=PAL["bg"], highlightthickness=1,
            highlightbackground=PAL["border"],
        )
        scrollbar = tk.Scrollbar(
            list_frame, orient="vertical", command=self._pack_canvas.yview
        )
        self.mod_list_inner = tk.Frame(self._pack_canvas, bg=PAL["bg"])

        self.mod_list_inner.bind(
            "<Configure>",
            lambda _: self._pack_canvas.configure(
                scrollregion=self._pack_canvas.bbox("all")
            ),
        )
        self._pack_canvas_win = self._pack_canvas.create_window(
            (0, 0), window=self.mod_list_inner, anchor="nw"
        )
        self._pack_canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self._pack_canvas.pack(side="left", fill="both", expand=True)

        def _on_canvas_resize(evt: tk.Event) -> None:
            self._pack_canvas.itemconfig(
                self._pack_canvas_win, width=evt.width
            )

        self._pack_canvas.bind("<Configure>", _on_canvas_resize)
        self._pack_canvas.bind_all(
            "<MouseWheel>",
            lambda e: self._pack_canvas.yview_scroll(
                -1 * (e.delta // 120), "units"
            ),
        )

        self._populate_mod_checkboxes()

        self._update_selected_count()

    def _populate_mod_checkboxes(self) -> None:
        for child in self.mod_list_inner.winfo_children():
            child.destroy()
        if not self.manifest:
            tk.Label(
                self.mod_list_inner, text="Manifest no cargado",
                font=(F_UI, 10), fg=PAL["error"], bg=PAL["bg"],
            ).pack(padx=12, pady=20)
            return

        search = self.mod_search.get().strip().casefold()
        categories = get_categories_with_mods(list(self._mod_groups.keys()))

        ROW_EVEN = PAL["bg"]
        ROW_ODD = "#0F1A28"
        row_idx = 0

        for cat_name, mod_ids in categories:
            visible_in_cat = []
            for mod_id in mod_ids:
                info = get_mod_info(mod_id)
                label = self._mod_labels.get(mod_id, info.name)
                searchable = f"{info.name} {info.description} {info.category} {label}".casefold()
                if search and search not in searchable:
                    continue
                visible_in_cat.append(mod_id)

            if not visible_in_cat:
                continue

            cat_header = tk.Frame(self.mod_list_inner, bg=PAL["panel"], pady=2)
            cat_header.pack(fill="x")
            tk.Label(
                cat_header, text=f"  {cat_name.upper()}",
                font=(F_UI, 7, "bold"), fg=PAL["accent"], bg=PAL["panel"],
                anchor="w",
            ).pack(side="left", fill="x")

            for mod_id in visible_in_cat:
                info = get_mod_info(mod_id)
                sources = self._mod_groups[mod_id]
                row_bg = ROW_EVEN if row_idx % 2 == 0 else ROW_ODD
                row_idx += 1
                self._render_mod_row(mod_id, info, sources, row_bg)

        self._update_selected_count()

    def _render_mod_row(self, mod_id: int, info, sources: list, row_bg: str) -> None:
        row = tk.Frame(self.mod_list_inner, bg=row_bg, padx=6, pady=2)
        row.pack(fill="x")

        cb = tk.Checkbutton(
            row, variable=self._mod_vars[mod_id],
            bg=row_bg, activebackground=row_bg,
            selectcolor=row_bg, fg=PAL["primary"],
            activeforeground=PAL["primary"],
            bd=0, highlightthickness=0,
            command=lambda m=mod_id: self._on_mod_toggled(m),
        )
        cb.pack(side="left", anchor="n", pady=2)

        text_frame = tk.Frame(row, bg=row_bg)
        text_frame.pack(side="left", fill="x", expand=True, padx=(4, 0))

        name_lbl = tk.Label(
            text_frame, text=info.name,
            font=(F_UI, 9, "bold"), fg=PAL["text"], bg=row_bg,
            anchor="w", cursor="hand2",
        )
        name_lbl.pack(anchor="w")
        name_lbl.bind(
            "<Button-1>",
            lambda _, m=mod_id, v=self._mod_vars[mod_id]: (
                v.set(not v.get()), self._on_mod_toggled(m)
            ),
        )

        desc_lbl = tk.Label(
            text_frame, text=info.description,
            font=(F_UI, 8), fg=PAL["muted"], bg=row_bg,
            anchor="w", cursor="hand2",
        )
        desc_lbl.pack(anchor="w")
        desc_lbl.bind(
            "<Button-1>",
            lambda _, m=mod_id, v=self._mod_vars[mod_id]: (
                v.set(not v.get()), self._on_mod_toggled(m)
            ),
        )

        right_frame = tk.Frame(row, bg=row_bg)
        right_frame.pack(side="right", anchor="n", pady=2)

        n_assets = sum(s.asset_count for s in sources)
        n_files = len(sources)
        size_mb = sum(s.archive_size for s in sources) / 1024 / 1024
        detail = f"{size_mb:.0f} MB"
        if n_assets:
            detail += f" · {n_assets} tex"
        if n_files > 1:
            detail += f" · {n_files} arch"

        tk.Label(
            right_frame, text=detail,
            font=(F_UI, 7), fg=PAL["muted"], bg=row_bg,
        ).pack(anchor="e")

        # Un enlace por archivo: con uno solo, los mods de dos archivos se bajaban a medias
        for i, src in enumerate(sources, 1):
            link = tk.Label(
                right_frame, text="Nexus" if n_files == 1 else f"Nexus {i} de {n_files}",
                font=(F_UI, 7, "underline"), fg=PAL["primary"],
                bg=row_bg, cursor="hand2",
            )
            link.pack(anchor="e")
            link.bind("<Button-1>", lambda _, u=src.nexus_url: self._open_url(u))

        def _hover_in(e: tk.Event, r: tk.Frame = row) -> None:
            for w in [r] + list(r.winfo_children()):
                try:
                    w.configure(bg=PAL["border"])
                except Exception:
                    pass
                if isinstance(w, tk.Frame):
                    for ww in w.winfo_children():
                        try:
                            ww.configure(bg=PAL["border"])
                        except Exception:
                            pass

        def _hover_out(
            e: tk.Event, r: tk.Frame = row, bg: str = row_bg
        ) -> None:
            for w in [r] + list(r.winfo_children()):
                try:
                    w.configure(bg=bg)
                except Exception:
                    pass
                if isinstance(w, tk.Frame):
                    for ww in w.winfo_children():
                        try:
                            ww.configure(bg=bg)
                        except Exception:
                            pass

        row.bind("<Enter>", _hover_in)
        row.bind("<Leave>", _hover_out)
        for child in row.winfo_children():
            child.bind("<Enter>", _hover_in)
            child.bind("<Leave>", _hover_out)
            if isinstance(child, tk.Frame):
                for grandchild in child.winfo_children():
                    grandchild.bind("<Enter>", _hover_in)
                    grandchild.bind("<Leave>", _hover_out)

    def _on_mod_toggled(self, mod_id: int) -> None:
        """Los mods de cuerpos se necesitan entre si: se marcan o desmarcan juntos."""
        if mod_id in self._body_mods:
            for m in self._body_mods:
                self._mod_vars[m].set(self._mod_vars[mod_id].get())
        self._update_selected_count()

    def _refresh_bodies_box(self) -> None:
        if not hasattr(self, "btn_bodies"):
            return
        if hasattr(self, "chk_men"):
            men_state = self._men_state()
            self.var_men.set(men_state != "no")
            self.chk_men.configure(
                text="Hombres sin ropa interior (desnudo completo)" if men_state != "parcial"
                else "Hombres: quedó a medias. Desmárcala y vuelve a marcarla.",
                fg=PAL["warning"] if men_state == "parcial" else PAL["text"])
        if hasattr(self, "chk_obody"):
            ob_state = self._obody_state()
            self.var_obody.set(ob_state != "no")
            self.chk_obody.configure(
                text="Cuerpos distintos en cada NPC (RaceMenu + OBody)" if ob_state != "parcial"
                else "RaceMenu y OBody: quedó a medias. Desmárcala y vuelve a marcarla.",
                fg=PAL["warning"] if ob_state == "parcial" else PAL["text"])
        state, n = self._bodies_state()
        if state == "ok" and self._wanted_nude is None:
            # Con los cuerpos puestos manda lo que hay en el juego, no lo que se eligio
            actual = bodies.is_nude(self.recipe, self.game_info.data_dir)
            self.var_nude.set(actual)
            if self._load_nude_pref() not in (None, actual):
                self._save_body_prefs(nude=actual)
        cbpc = next(c for c in TOGETHER_COMPONENTS if c.get("local_install"))
        physics = self._check_component(cbpc)
        chosen, group = self._load_style_pref(), self.recipe.group_style
        installed = bodies.installed_style(self.game_info.data_dir) if state == "ok" else None
        label = {k: v["label"] for k, v in self.recipe.styles.items()}
        if state == "ok" and self._wanted_nude is not None:
            text, color, btn = ("Cambio de ropa interior sin aplicar: hay que generar los cuerpos."
                                ), PAL["warning"], "  APLICAR EL CAMBIO  "
        elif state == "ok" and installed != chosen:
            text = f"Tienes «{label.get(installed, installed)}». "
            text += ("Pulsa para tener el mismo mundo que tu grupo." if chosen == group
                     else f"Con «{label[chosen]}» verás otros cuerpos que tu grupo.")
            color, btn = PAL["warning"], f"  PONER {label[chosen].upper()}  "
        elif state == "ok" and physics and installed != group:
            text, color, btn = (f"Instalados. Tu grupo usa «{label[group]}»: ves otros cuerpos."
                                ), PAL["warning"], "  REINSTALAR  "
        elif state == "ok" and physics:
            text, color, btn = "✔ Instalados: los mismos que todo el server.", PAL["success"], "  REINSTALAR  "
        elif state == "ok":
            text, color, btn = "Cuerpos puestos. Faltan las físicas (CBPC).", PAL["warning"], "  INSTALAR FÍSICAS  "
        elif state == "parcial":
            text, color, btn = "Te faltan los cuerpos y la ropa del server.", PAL["warning"], "  ACTUALIZAR CUERPOS  "
        else:
            size = sum(s.archive_size for s in self.full_manifest.optional_sources()) / 1024 ** 3
            text, color, btn = (f"Descarga {size:.1f} GB de Nexus e instala cuerpos, ropa y físicas."
                                ), PAL["muted"], "  INSTALAR CUERPOS  "
        self.lbl_bodies.configure(text=text, fg=color)
        self.btn_bodies.configure(text=btn)

    _BODIES_PREFS = _LOG_DIR / "bodies_prefs.json"

    _wanted_nude: bool | None = None    # elegido, a falta de generar los cuerpos

    def _load_nude_pref(self) -> bool | None:
        nude = self._body_prefs().get("nude")
        return nude if isinstance(nude, bool) else None

    def _body_prefs(self) -> dict:
        try:
            prefs = json.loads(self._BODIES_PREFS.read_text(encoding="utf-8"))
            return prefs if isinstance(prefs, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_body_prefs(self, **changes: bool | str) -> None:
        self._BODIES_PREFS.write_text(
            json.dumps({**self._body_prefs(), **changes}), encoding="utf-8")

    def _load_style_pref(self) -> str:
        """Estilo elegido; si no ha elegido ninguno, el del grupo."""
        style = self._body_prefs().get("style")
        known = isinstance(style, str) and style in self.recipe.styles
        return style if known else self.recipe.group_style

    def _cmd_style(self) -> None:
        """Solo guarda la eleccion: se aplica al pulsar el boton de instalar."""
        self._save_body_prefs(style=self.var_style.get())
        self._refresh_bodies_box()

    def _cmd_nude(self) -> None:
        """Pone o quita la ropa interior de las mujeres adultas. Solo se ve en este PC."""
        nude = self.var_nude.get()

        def save() -> None:
            self._save_body_prefs(nude=nude)

        state = self._bodies_state()[0]
        if state == "no":
            self._wanted_nude = None
            save()
            self._toast("Guardado. Se aplicará al instalar los cuerpos.")
            return
        if self._wanted_nude is not None:       # se arrepiente antes de aplicarlo
            self._wanted_nude = None
            if state == "ok" and nude == bodies.is_nude(self.recipe, self.game_info.data_dir):
                self._refresh_bodies_box()
                return
        if is_game_process_running():
            self.var_nude.set(not nude)
            messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de cambiarlo.", parent=self.root)
            return
        style = bodies.installed_style(self.game_info.data_dir)
        if state == "parcial" or not style or not bodies.has_cache(self.recipe, style):
            label = self.recipe.styles[self._load_style_pref()]["label"]
            if messagebox.askyesno(
                "Generar los cuerpos",
                "Para aplicarlo hay que generar los cuerpos una vez en tu PC (unos minutos), "
                f"con el estilo elegido: «{label}». Después el cambio será inmediato.\n\n"
                "¿Lo hago ahora?",
                parent=self.root,
            ):
                self._wanted_nude = nude    # se guarda cuando este puesto de verdad
                self._refresh_bodies_box()
                self._cmd_bodies()
            else:
                self.var_nude.set(not nude)
            return

        def work() -> None:
            try:
                self.journal = bodies.set_nude(self.recipe, self.game_info.data_dir, nude)
                save()
                self._toast("✔ Cambiado. Lo verás la próxima vez que abras el juego.")
                self.root.after(0, self._refresh_status)
            except Exception as e:
                log.exception("BODIES: error cambiando el cuerpo de mujer")
                msg = f"No se ha podido cambiar:\n{e}"
                self.root.after(0, lambda: (
                    self.var_nude.set(not nude),
                    messagebox.showerror("Cuerpos", msg, parent=self.root)))
        if not self._run_job("cambiar el cuerpo de mujer", work):
            self.var_nude.set(not nude)

    # -- Hombres sin ropa interior (capa aparte) --

    men: men.MenRecipe | None = None
    _men_selection: PackManifest | None = None
    _MEN_NEEDS = "textures\\actors\\character\\male\\malehead.dds"   # la cara, del pack

    def _men_state(self) -> str:
        if not self.men or not self.game_info:
            return "no"
        return men.state(self.men, self.game_info.data_dir)

    def _men_missing(self) -> str | None:
        """Lo que hay que instalar antes, o None."""
        if not self._is_together_ready():
            return "Together (pestaña TOGETHER)"
        if self._bodies_state()[0] != "ok":
            return "los cuerpos, con el botón de este mismo recuadro"
        face = next((a for a in self.manifest.assets
                     if a.data_path.lower() == self._MEN_NEEDS), None)
        try:
            ok = face is None or (
                self.game_info.data_dir / self._MEN_NEEDS).stat().st_size == face.size_bytes
        except OSError:
            ok = False
        return None if ok else "el mod «Tempered Skins for Males» de la lista"

    def _cmd_men(self) -> None:
        """Pone o quita el desnudo de los hombres adultos. Solo se ve en este PC."""
        want = self.var_men.get()
        self.var_men.set(not want)      # manda lo que hay en el juego: se cambia al terminar
        if not self._check_ready():
            return
        if is_game_process_running():
            messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de cambiarlo.", parent=self.root)
            return
        if not want:
            self._run_job("quitar el desnudo de hombre", self._do_men, False)
            return
        if missing := self._men_missing():
            messagebox.showinfo(
                "Hombres sin ropa interior", f"Primero instala {missing}.", parent=self.root)
            return
        if men.has_cache(self.men, bodies.installed_style(self.game_info.data_dir) or ""):
            self._run_job("poner el desnudo de hombre", self._do_men, True)
            return
        tool = self.full_manifest.source_for(*self.men.bodyslide_source)
        size = sum(s.archive_size for s in self.men.sources) / 1024 ** 2
        if not messagebox.askyesno(
            "Hombres sin ropa interior",
            f"La primera vez descarga {len(self.men.sources)} archivos de Nexus ({size:.0f} MB) "
            "y tarda un par de minutos. Después se pone y se quita al momento.\n\n"
            "Usa el mod The New Gentleman, que añade un plugin a tu juego. Solo lo ves tú, "
            "y los niños no cambian.\n\n¿Seguir?", parent=self.root,
        ):
            return
        self._men_selection = self.full_manifest.subset([*self.men.sources, tool])
        self._cmd_download_and_install(self._men_selection)

    def _men_progress(self, c: int, t: int, text: str) -> None:
        self._set_progress(c, t, text, phase="Hombres sin ropa interior", count=f"{c}%")

    def _do_men(self, on: bool, archives: dict | None = None) -> None:
        data = self.game_info.data_dir
        try:
            if archives is not None:
                men.build(self.men, self.recipe, archives, self.game_info.game_dir,
                          self._men_progress)
            if on:
                men.install(self.men, data, bodies.installed_style(data) or "",
                            self._men_progress)
                left: list[str] = []
            else:
                left = men.remove(self.men, data)
            self._toast(
                "✔ Hecho. Lo verás la próxima vez que abras el juego." if not left else
                f"Quitado, menos {len(left)} archivos que cambió otro programa.", 8000)
        except GameRunningError:
            self.root.after(0, lambda: messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de cambiarlo.",
                parent=self.root))
        except Exception as e:
            log.exception("HOMBRES: error")
            msg = f"No se ha podido cambiar:\n{e}"
            self.root.after(0, lambda: messagebox.showerror(
                "Hombres sin ropa interior", msg, parent=self.root))
        finally:
            self._reset_progress()
            self.root.after(0, self._refresh_status)

    # -- RaceMenu y OBody (capa aparte) --

    obody: obody.ObodyRecipe | None = None
    _obody_selection: PackManifest | None = None

    def _obody_state(self) -> str:
        if not self.obody or not self.game_info:
            return "no"
        return obody.state(self.obody, self.game_info.data_dir)

    def _cmd_obody(self) -> None:
        """Pone o quita RaceMenu y OBody, con el reparto fijo de cuerpos del server."""
        want = self.var_obody.get()
        self.var_obody.set(not want)    # manda lo que hay en el juego: se cambia al terminar
        if not self._check_ready():
            return
        if is_game_process_running():
            messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de cambiarlo.", parent=self.root)
            return
        if not want:
            self._run_job("quitar RaceMenu y OBody", self._do_obody, False)
            return
        missing = ("Together (pestaña TOGETHER)" if not self._is_together_ready() else
                   "los cuerpos, con el botón de este mismo recuadro"
                   if self._bodies_state()[0] != "ok" else None)
        if missing:
            messagebox.showinfo(
                "Cuerpos distintos en cada NPC", f"Primero instala {missing}.", parent=self.root)
            return
        if obody.has_cache(self.obody):
            self._run_job("poner RaceMenu y OBody", self._do_obody, True)
            return
        size = sum(s.archive_size for s in self.obody.sources) / 1024 ** 2
        if not messagebox.askyesno(
            "Cuerpos distintos en cada NPC",
            f"La primera vez descarga {len(self.obody.sources)} archivos de Nexus ({size:.0f} MB): "
            "RaceMenu, OBody NG, SkyUI (el menú de ajustes) y lo que necesitan. Después se pone "
            "y se quita al momento.\n\n"
            "Cada NPC adulto tendrá su propio tipo de cuerpo, el mismo en todos los PC que lo "
            "activen. Quien no lo active verá los cuerpos de siempre. Los niños no cambian.\n\n"
            "Antes se guarda una copia de tus últimas partidas. Si lo quitas después de jugar "
            "con él, la partida puede guardar restos de OBody.\n\n¿Seguir?", parent=self.root,
        ):
            return
        self._obody_selection = self.full_manifest.subset(list(self.obody.sources))
        self._cmd_download_and_install(self._obody_selection)

    def _obody_progress(self, c: int, t: int, text: str) -> None:
        self._set_progress(c, t, text, phase="RaceMenu y OBody", count=f"{c}%")

    def _do_obody(self, on: bool, archives: dict | None = None) -> None:
        data = self.game_info.data_dir
        try:
            if archives is not None:
                obody.build(self.obody, archives, self.game_info.game_dir, self._obody_progress)
            if on:
                obody.install(self.obody, data, self._obody_progress)
                left: list[str] = []
            else:
                left = obody.remove(self.obody, data)
            self._toast(
                "✔ Hecho. Lo verás la próxima vez que abras el juego." if not left else
                f"Quitado, menos {len(left)} archivos que cambió otro programa.", 8000)
        except GameRunningError:
            self.root.after(0, lambda: messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de cambiarlo.",
                parent=self.root))
        except Exception as e:
            log.exception("OBODY: error")
            msg = f"No se ha podido cambiar:\n{e}"
            self.root.after(0, lambda: messagebox.showerror(
                "Cuerpos distintos en cada NPC", msg, parent=self.root))
        finally:
            self._reset_progress()
            self.root.after(0, self._refresh_status)

    # -- Capas encima del pack --

    def _layers(self) -> list[tuple[str, Callable[[], str], Callable[[bool], object],
                                    Callable[[], object]]]:
        """(nombre, estado, quitar, poner) de cada capa puesta, de abajo arriba."""
        data = self.game_info.data_dir
        out: list[tuple[str, Callable[[], str], Callable[[bool], object],
                        Callable[[], object]]] = []
        if self.obody:
            out.append(("RaceMenu y OBody", self._obody_state,
                        lambda forget: obody.remove(self.obody, data, forget=forget),
                        lambda: obody.install(self.obody, data)))
        if self.men:
            out.append(("el desnudo de hombre", self._men_state,
                        lambda forget: men.remove(self.men, data, forget=forget),
                        lambda: men.install(self.men, data, bodies.installed_style(data) or "")))
        return [layer for layer in out if layer[1]() != "no"]

    def _layered(self, again: bool, fn: Callable, *args: object) -> None:
        """Ejecuta `fn` sin las capas puestas y, con `again`, las vuelve a poner.

        Asi lo de debajo se instala, repara o quita como si las capas no existieran.
        """
        on = self._layers()
        off: list = []
        try:
            for layer in reversed(on):          # de arriba abajo
                left = layer[2](not again)
                if left:
                    raise RuntimeError(f"{len(left)} archivos los ha cambiado otro programa")
                off.append(layer)
        except Exception as e:
            log.exception("CAPAS: no se ha podido quitar una capa")
            for name, _, _, put in reversed(off):
                try:
                    put()
                except Exception:
                    log.exception(f"CAPAS: no se ha podido volver a poner {name}")
            msg = ("Cierra Skyrim y Together antes de seguir." if isinstance(e, GameRunningError)
                   else f"No se ha podido quitar {on[len(on) - 1 - len(off)][0]}:\n{e}")
            self.root.after(0, lambda: messagebox.showwarning(
                "Mods gráficos", msg, parent=self.root))
            return
        try:
            fn(*args)
        finally:
            if again:
                for name, _, _, put in on:      # de abajo arriba
                    try:
                        put()
                    except Exception:
                        log.exception(f"CAPAS: no se ha podido volver a poner {name}")
                        self._toast(f"Se ha quitado {name}: vuelve a marcar su casilla.", 9000)
            self.root.after(0, self._refresh_status)

    def _cmd_bodies(self) -> None:
        if not self._check_ready():
            return
        if self._game_runtime_folder() is None:
            messagebox.showwarning(
                "Cuerpos y físicas",
                "Primero instala Together (pestaña TOGETHER): las físicas necesitan SKSE.",
                parent=self.root,
            )
            return
        for m in self._body_mods:
            self._mod_vars[m].set(True)
        self._update_selected_count()
        self._cmd_download_and_install(
            self.full_manifest.subset(self.full_manifest.optional_sources())
        )

    def _update_selected_count(self) -> None:
        n = sum(1 for v in self._mod_vars.values() if v.get())
        total = len(self._mod_vars)
        self.lbl_selected.configure(text=f"{n}/{total} seleccionados")

    def _cmd_select_all(self) -> None:
        for v in self._mod_vars.values():
            v.set(True)
        self._update_selected_count()

    def _cmd_deselect_all(self) -> None:
        for v in self._mod_vars.values():
            v.set(False)
        self._update_selected_count()

    def _selected_sources(self) -> list:
        result = []
        for mod_id, var in self._mod_vars.items():
            if var.get():
                result.extend(self._mod_groups.get(mod_id, []))
        return result

    def _search_folders(self) -> list[Path]:
        folders: list[Path] = []
        seen: set[str] = set()
        for f in (getattr(self, "downloads_path", None), getattr(self, "_pack_dir", None),
                  Path.home() / "Downloads"):
            if f is None:
                continue
            f = Path(f)
            key = str(f).lower()
            if key not in seen and f.is_dir():
                seen.add(key)
                folders.append(f)
        return folders

    def _get_selected_manifest(self) -> PackManifest | None:
        if not self.full_manifest:
            return None
        selected = self._selected_sources()
        if not selected:
            return None
        return self.full_manifest.subset(selected)

    def _cmd_download_selected(self) -> None:
        sources = self._selected_sources()
        if not sources:
            messagebox.showinfo("Descargar", "No hay mods seleccionados.")
            return
        urls = []
        for src in sources:
            urls.append(
                f"https://www.nexusmods.com/skyrimspecialedition/mods/"
                f"{src.nexus_mod_id}?tab=files&file_id={src.nexus_file_id}"
            )
        ok = messagebox.askyesno(
            "Descargar",
            f"Se abriran {len(urls)} paginas de Nexus.\n"
            "Descarga cada archivo manualmente (cuenta gratuita).\n\n"
            "Continuar?",
        )
        if not ok:
            return
        for url in urls:
            self._open_url(url)

    def _cmd_nexus_all(self) -> None:
        if not self.manifest:
            return
        urls = []
        for src in self.manifest.sources:
            urls.append(
                f"https://www.nexusmods.com/skyrimspecialedition/mods/"
                f"{src.nexus_mod_id}?tab=files&file_id={src.nexus_file_id}"
            )
        ok = messagebox.askyesno(
            "Abrir todo",
            f"Se abriran {len(urls)} paginas de Nexus.\nContinuar?",
        )
        if not ok:
            return
        for url in urls:
            self._open_url(url)

    def _cmd_download_and_install(self, selection: PackManifest | None = None) -> None:
        log.info("MODS: boton DESCARGAR E INSTALAR pulsado")
        if getattr(self, "_operation_running", False):
            log.info("MODS: operacion ya en marcha, ignorando")
            return
        if getattr(self, "_download_queue", None) and self._download_queue.state.name == "DOWNLOADING":
            self._download_queue.cancel()
            self._restore_download_button()
            self._reset_progress()
            return
        if not self._check_ready():
            return
        selection = selection or self._get_selected_manifest()
        if not selection:
            self._toast("No hay mods seleccionados.")
            return
        selected = selection.sources
        self._current_selection = selection
        self._operation_running = True
        self.btn_download_install.configure(
            state="disabled", disabledforeground=PAL["bg"], text="  VERIFICANDO…  "
        )
        self._set_progress(0, 1, "Buscando archivos ya descargados…",
                           phase="Preparando descarga", count=f"0/{len(selected)} mods")

        search_folders = []
        seen = set()
        for f in [self.downloads_path, self._pack_dir, Path.home() / "Downloads"]:
            key = str(f).lower()
            if key not in seen and f.is_dir():
                seen.add(key)
                search_folders.append(f)

        total_sources = len(selected)

        def scan_and_queue():
            try:
                checked = 0
                def progress(_, count):
                    nonlocal checked
                    checked += 1
                    self.root.after(0, lambda c=checked, t=count * len(search_folders):
                        self._set_progress(c, t, f"Verificando archivo {c} de {t}…",
                                           phase="Escaneando descargas previas",
                                           count=f"0/{total_sources} mods"))
                unverified: set[tuple[int, int]] = set()
                found = scan_multiple_folders(search_folders, selection, progress_cb=progress, unverified=unverified)
                self._unverified_archives = unverified
                self.root.after(0, self._finish_download_scan, selection, found)
            except Exception as error:
                self.root.after(0, self._download_scan_failed, str(error))

        self._run_threaded(scan_and_queue)

    def _restore_download_button(self) -> None:
        self._operation_running = False
        self.btn_download_install.configure(state="normal", text="  DESCARGAR  ")

    def _finish_download_scan(self, selection, found) -> None:
        self._restore_download_button()
        try:
            self._start_download_queue(selection, found)
        except Exception as error:
            self._download_scan_failed(str(error))

    def _download_scan_failed(self, error: str) -> None:
        self._restore_download_button()
        self._reset_progress()
        self._toast(f"Error: {error}", 6000)

    def _start_download_queue(self, selection, found: dict) -> None:
        log.info(f"MODS: scan completo, {len(found)} archivos encontrados")
        self.archives.update(found)
        selected = selection.sources
        missing = [
            s for s in selected
            if (s.nexus_mod_id, s.nexus_file_id) not in found
        ]

        if not missing:
            self._reset_progress()
            self._all_downloaded(selection, found)
            return

        total_mb = sum(s.archive_size for s in missing) / 1024 / 1024
        names = "\n".join(f"  - {s.label}" for s in missing[:6])
        extra = f"\n  ... y {len(missing) - 6} mas" if len(missing) > 6 else ""

        ok = messagebox.askyesno(
            "Descargar desde Nexus",
            f"Tienes {len(found)} de {len(selected)} mods.\n"
            f"Faltan {len(missing)} ({total_mb:.0f} MB):\n{names}{extra}\n\n"
            "El launcher abrira un navegador y descargara cada mod\n"
            "automaticamente (pulsa «Slow Download» por ti).\n\n"
            "Si es tu primera vez, te pedira iniciar sesion en Nexus.\n\n"
            f"Carpeta de descargas: {self.downloads_path}\n\n"
            "¿Comenzar descarga?",
            parent=self.root,
        )
        if not ok:
            self._reset_progress()
            return

        tracker_path = Path.home() / ".skyrim_together_downloads.json"
        tracker = DownloadTracker(tracker_path)
        for src_key, path in found.items():
            for s in selected:
                if (s.nexus_mod_id, s.nexus_file_id) == src_key:
                    tracker.mark_verified(s, path)
                    break

        extra_folders = []
        for f in [Path.home() / "Downloads", self._pack_dir]:
            if f.is_dir() and str(f).lower() != str(self.downloads_path).lower():
                extra_folders.append(f)

        self._download_queue = NexusDownloadQueue(
            sources=missing,
            download_folder=self.downloads_path,
            tracker=tracker,
            on_progress=lambda p: self.root.after(0, self._on_download_progress, p),
            on_file_ready=lambda src, path: self.root.after(
                0, self._on_file_downloaded, src, path
            ),
            on_done=lambda ok_list, fail_list: self.root.after(
                0, self._on_downloads_done, selection, found, ok_list, fail_list
            ),
            on_login_needed=self._ask_nexus_login,
            extra_watch_folders=extra_folders,
        )

        self.btn_download_install.configure(text="  CANCELAR DESCARGA  ")
        self._download_queue.start()

    def _ask_nexus_login(self) -> bool:
        import threading
        result = [False]
        event = threading.Event()

        def _ask():
            self.root.lift()
            self.root.focus_force()
            r = messagebox.askyesno(
                "Iniciar sesion en Nexus",
                "Se ha abierto un navegador con Nexus Mods.\n\n"
                "1. Inicia sesion en Nexus en ese navegador\n"
                "2. Vuelve aqui y pulsa «Si»\n\n"
                "Las descargas automaticas comenzaran despues.\n\n"
                "¿Ya has iniciado sesion?",
                parent=self.root,
            )
            result[0] = r
            event.set()

        self.root.after(0, _ask)
        event.wait()
        return result[0]

    def _on_download_progress(self, progress) -> None:
        idx = progress.current_index
        total = progress.total
        phase = "Descargando mods desde Nexus"
        count = f"Mod {min(idx + 1, total)} de {total}"
        if progress.state.name == "DONE":
            phase = "Descargas completadas"
            count = f"{total}/{total} mods"
        elif progress.state.name == "CANCELLED":
            phase = "Descarga cancelada"
        self._set_progress(
            idx, total, progress.message,
            phase=phase, count=count,
        )

    def _on_file_downloaded(self, source, path: Path) -> None:
        self.archives[(source.nexus_mod_id, source.nexus_file_id)] = path
        self._log(f"Descargado y verificado: {source.label}")

    def _on_downloads_done(self, selection, found, completed, failed) -> None:
        self.btn_download_install.configure(text="  DESCARGAR  ")
        self._reset_progress()

        def locate() -> None:
            self._set_progress(0, 1, "Comprobando las descargas…", phase="Preparando instalación")
            for src in list(completed) + list(failed):
                key = (src.nexus_mod_id, src.nexus_file_id)
                for d in self._search_folders():
                    if key in found:
                        break
                    path = watch_download_folder(d, src, accept_by_name=True)
                    if path:
                        found[key] = path
            still = [s for s in failed if (s.nexus_mod_id, s.nexus_file_id) not in found]
            self._reset_progress()
            self.root.after(0, self._finish_downloads, selection, found, still)
        self._run_threaded(locate)

    def _finish_downloads(self, selection, found: dict, failed: list) -> None:
        if failed:
            names = "\n".join(f"  - {s.label}" for s in failed)
            ok = messagebox.askyesno(
                "Descargas incompletas",
                f"No se pudieron descargar {len(failed)} archivos:\n{names}\n\n"
                f"¿Instalar los {len(found)} archivos disponibles de todos modos?",
                parent=self.root,
            )
            if not ok:
                return

        self._all_downloaded(selection, found)

    def _split_complete(self, selection, found: dict) -> tuple[list, list]:
        """(archivos de mods completos, archivos que faltan). Un mod con dos archivos
        o el conjunto de cuerpos no se instala a medias."""
        def group(s) -> object:
            return "cuerpos" if s.optional else s.nexus_mod_id
        missing = [s for s in selection.sources
                   if (s.nexus_mod_id, s.nexus_file_id) not in found]
        broken = {group(s) for s in missing}
        return [s for s in selection.sources if group(s) not in broken], missing

    def _all_downloaded(self, selection, found: dict) -> None:
        if selection is self._obody_selection:
            if any((s.nexus_mod_id, s.nexus_file_id) not in found for s in selection.sources):
                messagebox.showwarning(
                    "Faltan descargas", "No se ha descargado todo. Vuelve a marcar la casilla "
                    "para reintentarlo.", parent=self.root)
                return
            self._run_job("poner RaceMenu y OBody", self._do_obody, True, found)
            return
        if selection is self._men_selection:
            if any((s.nexus_mod_id, s.nexus_file_id) not in found for s in selection.sources):
                messagebox.showwarning(
                    "Faltan descargas", "No se ha descargado todo. Vuelve a marcar la casilla "
                    "para reintentarlo.", parent=self.root)
                return
            self._run_job("poner el desnudo de hombre", self._do_men, True, found)
            return
        ready, missing = self._split_complete(selection, found)
        log.info(f"MODS: {len(ready)} archivos listos, faltan {[s.archive for s in missing]}")
        names = "\n".join(f"  · {s.label}" for s in missing[:10])
        if len(missing) > 10:
            names += f"\n  … y {len(missing) - 10} más"
        if not ready:
            messagebox.showwarning(
                "Faltan descargas",
                f"No se puede instalar todavía. Falta descargar:\n{names}\n\n"
                "Pulsa DESCARGAR, o usa el enlace «Nexus» de cada mod.",
                parent=self.root,
            )
            return
        if is_game_process_running():
            messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de instalar.", parent=self.root,
            )
            return

        n_mods = len({s.nexus_mod_id for s in ready})
        text = f"Listos para instalar: {n_mods} mods.\n"
        if missing:
            text += ("\nNO se instalarán los que tienen algo sin descargar. "
                     f"Falta:\n{names}\n")
        if any(s.tool for s in ready):
            text += ("\nSe generarán en tu PC los cuerpos y la ropa del server. "
                     "BodySlide se abrirá solo unos segundos: no lo cierres.\n")
        if not messagebox.askyesno(
            "Confirmar instalación", text + "\n¿Instalar ahora?", parent=self.root,
        ):
            return
        self._cancelled = False
        self._run_job("instalar mods", self._layered, True, self._do_install,
                      self.full_manifest.subset(ready), found)

    def _cmd_install_mods_only(self) -> None:
        """Instala los mods ya descargados sin abrir Nexus."""
        if getattr(self, "_operation_running", False) or not self._check_ready():
            return
        selection = self._get_selected_manifest()
        if not selection:
            self._toast("Selecciona al menos un mod.", 3000)
            return
        self._operation_running = True
        folders = self._search_folders()

        def scan() -> None:
            unverified: set[tuple[int, int]] = set()
            try:
                found = scan_multiple_folders(
                    folders, selection, unverified=unverified,
                    progress_cb=lambda c, t: self._set_progress(
                        c, t, f"Buscando tus descargas… {c} de {t}", phase="Buscando descargas"),
                )
            except Exception as e:
                log.exception("MODS: error buscando descargas")
                self.root.after(0, self._download_scan_failed, str(e))
                return
            self._unverified_archives = unverified
            self._reset_progress()

            def done() -> None:
                self._operation_running = False
                self._all_downloaded(selection, found)
            self.root.after(0, done)

        self._run_threaded(scan)

    def _cmd_install_selected(self) -> None:
        self._cmd_download_and_install()

    def _pack_btn(self, text: str, fg: str, cmd: Callable, parent: tk.Frame) -> None:
        btn = tk.Button(
            parent, text=f"  {text}  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=fg,
            activeforeground=PAL["bg"], activebackground=fg,
            bd=0, cursor="hand2", padx=10, pady=5,
            command=cmd,
            relief="flat",
        )
        btn.pack(side="right", padx=(4, 0))
        btn.bind("<Enter>", lambda _, b=btn, c=fg: b.configure(bg=PAL["text"]))
        btn.bind("<Leave>", lambda _, b=btn, c=fg: b.configure(bg=c))

    def _refresh_pack_state(self) -> None:
        pack_installed = self._detect_pack_installed()
        if pack_installed:
            self.lbl_pack_state.configure(
                text="Archivos detectados · integridad pendiente", fg=PAL["muted"]
            )
        elif self.journal:
            self.lbl_pack_state.configure(
                text="Hay un registro de instalación · verificar", fg=PAL["warning"]
            )
        else:
            self.lbl_pack_state.configure(
                text="Pack no instalado", fg=PAL["muted"]
            )

    # ---------------------------------------------------------
    # Musica de fondo
    # ---------------------------------------------------------

    _MUSIC_PREFS = _LOG_DIR / "music_prefs.json"

    def _load_music_prefs(self) -> tuple[float, bool]:
        try:
            data = json.loads(self._MUSIC_PREFS.read_text())
            return float(data.get("volume", 0.3)), bool(data.get("muted", False))
        except Exception:
            return 0.3, False

    def _save_music_prefs(self) -> None:
        try:
            self._MUSIC_PREFS.write_text(json.dumps({
                "volume": self._music_volume,
                "muted": self._music_muted,
            }))
        except Exception:
            pass

    def _start_music(self) -> None:
        if not _MUSIC_OK:
            return
        mp3 = _res_dir() / "Skyrim-8bit.mp3"
        if not mp3.is_file():
            return
        try:
            pygame.mixer.music.load(str(mp3))
            pygame.mixer.music.set_volume(0 if self._music_muted else self._music_volume)
            pygame.mixer.music.play(loops=-1)
        except Exception:
            log.warning("No se pudo reproducir la musica de fondo")

    def _build_music_controls(self) -> None:
        mf = tk.Frame(self.canvas, bg=PAL["bg"])
        self._music_win = self.canvas.create_window(
            1280, 720, anchor="se", window=mf, width=180, height=28
        )

        self.btn_mute = tk.Label(
            mf, text="\u2715" if self._music_muted else "\u266B", font=(F_UI, 11),
            fg=PAL["muted"] if self._music_muted else PAL["primary"],
            bg=PAL["bg"], cursor="hand2",
        )
        self.btn_mute.pack(side="left", padx=(6, 2))
        self.btn_mute.bind("<Button-1>", lambda _: self._toggle_mute())

        self.vol_scale = tk.Scale(
            mf, from_=0, to=100, orient="horizontal",
            showvalue=False, sliderlength=12, width=10, length=110,
            bg=PAL["bg"], fg=PAL["primary"],
            troughcolor=PAL["border"], highlightthickness=0,
            activebackground=PAL["primary"], bd=0,
            command=self._set_volume,
        )
        self.vol_scale.set(int(self._music_volume * 100))
        self.vol_scale.pack(side="left", padx=(0, 6))

    def _toggle_mute(self) -> None:
        if not _MUSIC_OK:
            return
        self._music_muted = not self._music_muted
        if self._music_muted:
            pygame.mixer.music.set_volume(0)
            self.btn_mute.configure(fg=PAL["muted"], text="\u2715")
        else:
            pygame.mixer.music.set_volume(self._music_volume)
            self.btn_mute.configure(fg=PAL["primary"], text="\u266B")
        self._save_music_prefs()

    def _set_volume(self, val: str) -> None:
        if not _MUSIC_OK:
            return
        self._music_volume = int(val) / 100
        if not self._music_muted:
            pygame.mixer.music.set_volume(self._music_volume)
        self._save_music_prefs()

    # ---------------------------------------------------------
    # Barra de progreso global
    # ---------------------------------------------------------

    def _build_progress_bar(self) -> None:
        pf = tk.Frame(self.canvas, bg=PAL["bg"], height=PROGRESS_H)
        self._progress_win = self.canvas.create_window(
            0, 720, anchor="sw", window=pf, width=1280, height=PROGRESS_H
        )

        inner = tk.Frame(pf, bg=PAL["bg"])
        inner.pack(fill="x", padx=8, pady=2)

        top_row = tk.Frame(inner, bg=PAL["bg"])
        top_row.pack(fill="x")

        self.lbl_progress_phase = tk.Label(
            top_row, text="", font=(F_UI, 9, "bold"),
            fg=PAL["primary"], bg=PAL["bg"], anchor="w",
        )
        self.lbl_progress_phase.pack(side="left")

        self.lbl_progress_count = tk.Label(
            top_row, text="", font=(F_UI, 9),
            fg=PAL["accent"], bg=PAL["bg"], anchor="e",
        )
        self.lbl_progress_count.pack(side="right")

        style = ttk.Style()
        style.theme_use("default")
        style.configure(
            "SW.Horizontal.TProgressbar",
            troughcolor=PAL["bg"],
            background=PAL["primary"],
            bordercolor=PAL["border"],
            lightcolor=PAL["primary"],
            darkcolor=PAL["primary"],
        )
        self.progress = ttk.Progressbar(
            inner, mode="determinate", style="SW.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x", pady=(2, 0))

        self.lbl_progress = tk.Label(
            inner, text="", font=(F_UI, 8),
            fg=PAL["muted"], bg=PAL["bg"],
        )
        self.lbl_progress.pack(anchor="w")
        self._progress_tick()

    # =========================================================
    #  LOG Y PROGRESO
    # =========================================================

    def _log(self, msg: str) -> None:
        def _do() -> None:
            self.lbl_progress.configure(text=msg)
        self.root.after(0, _do)

    def _set_progress(self, value: int, maximum: int, text: str = "",
                      *, phase: str = "", count: str = "") -> None:
        """Se puede llamar desde cualquier hilo: lo pinta _progress_tick."""
        now = time.monotonic()
        old = self._prog or {"start": now, "changed": now, "phase": "", "count": "",
                             "value": None, "text": ""}
        if not text and maximum > 0:
            text = f"{value}/{maximum} ({value * 100 // maximum}%)"
        moved = (value, text) != (old["value"], old["text"])
        self._prog = {
            "value": value, "max": maximum, "text": text or old["text"],
            "phase": phase or old["phase"], "count": count or old["count"],
            "start": old["start"], "changed": now if moved else old["changed"],
        }

    def _progress_tick(self) -> None:
        """Pinta el progreso 4 veces por segundo, con reloj y señal en movimiento,
        para que se vea que sigue vivo aunque un archivo tarde minutos."""
        p = self._prog
        if p:
            now = time.monotonic()

            def clock(seconds: float) -> str:
                return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"
            self.progress["maximum"] = max(p["max"], 1)
            self.progress["value"] = p["value"]
            self.lbl_progress_phase.configure(text=p["phase"] or "Trabajando")
            self.lbl_progress_count.configure(
                text=" · ".join(x for x in (p["count"], clock(now - p["start"])) if x))
            if now >= self._toast_until:
                beat = "●○○ ○●○ ○○● ○●○".split()[int(now * 4) % 4]
                quiet = now - p["changed"]
                wait = (f"  (sin avances desde hace {clock(quiet)}; los archivos grandes tardan)"
                        if quiet >= 60 else "")
                self.lbl_progress.configure(text=f"{beat}  {p['text']}{wait}", fg=PAL["muted"])
        self.root.after(250, self._progress_tick)

    def _reset_progress(self) -> None:
        self._prog = None

        def _do() -> None:
            if self._prog:
                return
            self.progress["value"] = 0
            self.lbl_progress.configure(text="")
            self.lbl_progress_phase.configure(text="")
            self.lbl_progress_count.configure(text="")
        self.root.after(0, _do)

    def _toast(self, msg: str, duration: int = 4000) -> None:
        def _show():
            self._toast_until = time.monotonic() + duration / 1000
            self.lbl_progress.configure(text=msg, fg=PAL["warning"])
            self.root.after(duration, _hide)

        def _hide():
            if time.monotonic() >= self._toast_until - 0.05 and not self._prog:
                self.lbl_progress.configure(text="", fg=PAL["muted"])
        self.root.after(0, _show)

    def _refresh_status(self) -> None:
        self._refresh_bodies_box()
        self._build_status_display()
        self._refresh_pack_state()
        self._update_play_button()

    def _run_job(self, name: str, fn: Callable, *args: object) -> bool:
        """Ejecuta una tarea que toca archivos. Solo una a la vez: False si hay otra."""
        if self._job:
            messagebox.showinfo(
                "Espera un momento",
                f"Ahora mismo se está haciendo esto: {self._job}.\n"
                "Mira la barra de abajo y prueba cuando termine.",
                parent=self.root,
            )
            return False
        self._job = name

        def work() -> None:
            try:
                fn(*args)
            finally:
                self._job = None
        self._run_threaded(work)
        return True

    def _run_threaded(self, fn: Callable, *args: object) -> None:
        threading.Thread(target=fn, args=args, daemon=True).start()

    def _open_url(self, url: str) -> None:
        import webbrowser
        webbrowser.open(url)

    # =========================================================
    #  COMANDOS
    # =========================================================

    def _cmd_recheck(self) -> None:
        """Re-detecta todo y actualiza la interfaz."""
        if self._job:
            self._toast(f"Espera a que termine: {self._job}.")
            return
        self._auto_detect()
        self._detect_pack()
        cbpc_msg = ""
        cbpc = next(c for c in TOGETHER_COMPONENTS if c.get("local_install"))
        if self.game_info and not self._check_component(cbpc) and not is_game_process_running():
            archive = self._find_cbpc_archive()
            if archive:
                err = self._install_cbpc_from_archive(archive)
                cbpc_msg = " · CBPC instalado" if not err else f" · CBPC: {err}"
        self._install_cbpc_configs()
        self._build_status_display()
        self._update_play_button()
        if hasattr(self, "together_list_frame"):
            self._refresh_together_list()
        parts = []
        if self.game_info:
            parts.append(f"Skyrim {self.game_info.exe_version}")
        if self.together_exe:
            parts.append("Together OK")
        if self._detect_pack_installed():
            parts.append("Pack grafico OK")
        summary = " · ".join(parts) if parts else "Nada detectado"
        self._toast(f"Deteccion: {summary}{cbpc_msg}", 5000)

    def _show_install_phase(self, text: str, color: str = "") -> None:
        color = color or PAL["muted"]
        def _do() -> None:
            for w in self.install_phase_frame.winfo_children():
                w.destroy()
            tk.Label(
                self.install_phase_frame, text=text,
                font=(F_UI, 9), fg=color, bg=PAL["panel"],
                wraplength=440, justify="left",
            ).pack(anchor="w")
        self.root.after(0, _do)

    def _cmd_install_base(self) -> None:
        if self._installing:
            return
        if not self.game_info:
            messagebox.showwarning(
                "Skyrim", "Detecta Skyrim primero con 'Buscar Skyrim'."
            )
            return
        if not self.manifest:
            messagebox.showwarning("Pack", "El catálogo v23 no está cargado.")
            return
        if not self._pack_dir.is_dir():
            messagebox.showwarning(
                "Pack",
                "No se encontraron archivos del pack.\n"
                "Descarga el pack completo desde GitHub.",
            )
            return

        if is_game_process_running():
            messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de instalar."
            )
            return

        ok = messagebox.askyesno(
            "Instalar",
            f"Se instalarán los mods gráficos.\n\n"
            f"Destino: {self.game_info.data_dir}\n"
            f"Archivos: {self.manifest.asset_count} texturas\n\n"
            "¿Continuar?",
        )
        if not ok:
            return

        if self._run_job("instalar mods", self._layered, True, self._do_install_base):
            self._installing = True
            self.btn_instalar.configure(state="disabled", text=" INSTALANDO... ")

    def _do_install_base(self) -> None:
        try:
            # Fase 1: Validar archivos del pack
            self._show_install_phase("Fase 1/3 · Validando archivos...", PAL["primary"])
            self._set_progress(0, 1, "Buscando archivos del pack...")
            unverified_base: set[tuple[int, int]] = set()
            found = scan_downloads(
                self._pack_dir, self.manifest,
                progress_cb=lambda c, t: self._set_progress(
                    c, t, f"Validando: {c}/{t}"
                ),
                unverified=unverified_base,
            )
            self.archives.update(found)

            missing = [
                s for s in self.manifest.sources
                if (s.nexus_mod_id, s.nexus_file_id) not in found
            ]
            while missing:
                names = "\n".join(f"  · {s.archive}" for s in missing[:10])
                extra = f"\n  ... y {len(missing) - 10} más" if len(missing) > 10 else ""
                self._show_install_phase(
                    f"Faltan {len(missing)} archivos en el pack.",
                    PAL["warning"],
                )
                result = [None]
                def _ask_missing():
                    r = messagebox.askyesno(
                        "Archivos no encontrados",
                        f"Faltan {len(missing)} archivo(s):\n{names}{extra}\n\n"
                        "¿Quieres buscarlos manualmente?\n"
                        "(Selecciona los .7z/.zip/.rar que falten)",
                    )
                    result[0] = r
                self.root.after(0, _ask_missing)
                while result[0] is None:
                    time.sleep(0.05)
                if not result[0]:
                    return

                selected = [None]
                def _browse():
                    files = filedialog.askopenfilenames(
                        title="Selecciona los archivos que faltan",
                        filetypes=[
                            ("Archivos comprimidos", "*.7z *.zip *.rar"),
                            ("Todos", "*.*"),
                        ],
                    )
                    selected[0] = files if files else ()
                self.root.after(0, _browse)
                while selected[0] is None:
                    time.sleep(0.05)
                if not selected[0]:
                    return

                missing_by_name = {s.archive.lower(): s for s in missing}
                missing_by_hash = {s.archive_sha256.upper(): s for s in missing}
                for fpath in selected[0]:
                    p = Path(fpath)
                    src = missing_by_name.get(p.name.lower())
                    if src:
                        key = (src.nexus_mod_id, src.nexus_file_id)
                        found[key] = p
                        continue
                    try:
                        h = sha256_file(p).upper()
                        src = missing_by_hash.get(h)
                        if src:
                            found[(src.nexus_mod_id, src.nexus_file_id)] = p
                    except Exception:
                        pass

                self.archives.update(found)
                missing = [
                    s for s in self.manifest.sources
                    if (s.nexus_mod_id, s.nexus_file_id) not in found
                ]

            self._show_install_phase(
                f"Fase 1/3 · ✔ {len(found)} archivos OK", PAL["success"]
            )

            # Fase 2: Instalar mods gráficos
            self._show_install_phase("Fase 2/3 · Instalando mods gráficos...", PAL["primary"])
            staging = self.game_info.game_dir / LAUNCHER_DIR / "staging"
            staging.mkdir(parents=True, exist_ok=True)

            journal, errors = install_pack(
                self.manifest, self.game_info.data_dir,
                found, staging,
                progress_cb=lambda f, c, t: self._set_progress(
                    c, t, f, phase="Instalando mods gráficos", count=f"{c * 100 // max(t, 1)}%",
                ),
                cancel_check=lambda: self._cancelled,
                unverified=unverified_base if unverified_base else None,
            )
            self.journal = journal

            if errors:
                self._show_install_phase(
                    f"Fase 2/3 · {len(errors)} errores",
                    PAL["warning"],
                )
            else:
                self._show_install_phase(
                    f"Fase 2/3 · ✔ {self.manifest.asset_count} archivos instalados",
                    PAL["success"],
                )

            # Fase 3: Verificar
            self._show_install_phase("Fase 3/3 · Verificando...", PAL["primary"])
            result = verify_pack(
                self._verify_manifest(), self.game_info.data_dir,
                progress_cb=lambda c, t: self._set_progress(
                    c, t, f"Verificando: {c}/{t}"
                ),
            )

            if result.is_clean:
                self._show_install_phase(
                    "✔ Instalación completa · Todos los archivos verificados",
                    PAL["success"],
                )
                self.root.after(0, lambda: messagebox.showinfo(
                    "Instalación completa",
                    f"Se instalaron {self.manifest.asset_count} archivos gráficos.\n"
                    "Verificación OK.\n\n"
                    "Pulsa JUGAR para abrir Together.",
                ))
            else:
                n_bad = len(result.missing) + len(result.corrupted)
                self._show_install_phase(
                    f"Instalado con {n_bad} archivos pendientes · Reparar en MODS GRÁFICOS",
                    PAL["warning"],
                )

        except CancelledError:
            self._show_install_phase("Instalación cancelada", PAL["warning"])
        except GameRunningError:
            self._show_install_phase("Cierra Skyrim para instalar", PAL["error"])
        except Exception as e:
            self._show_install_phase(f"Error: {e}", PAL["error"])
        finally:
            staging_dir = self.game_info.game_dir / LAUNCHER_DIR / "staging"
            if staging_dir.is_dir():
                shutil.rmtree(str(staging_dir), ignore_errors=True)
            self._installing = False
            self._reset_progress()
            self.root.after(0, self._refresh_status)
            self.root.after(0, lambda: self.btn_instalar.configure(
                state="normal", text="   INSTALAR   "
            ))

    def _cmd_open_pack_dir(self) -> None:
        """Abre la carpeta del pack en el explorador de archivos."""
        import os
        d = self._pack_dir
        if not d.is_dir():
            d = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
        os.startfile(str(d))

    def _cmd_play(self) -> None:
        if not self.game_info:
            self._cmd_select_game()
            if not self.game_info:
                return

        if not self._is_together_ready():
            missing = [
                c["name"] for c in TOGETHER_COMPONENTS
                if not self._check_component(c)
            ]
            messagebox.showwarning(
                "Componentes faltantes",
                "Instala estos componentes antes de jugar:\n\n"
                + "\n".join(f"  - {n}" for n in missing)
                + "\n\nVe a la pestana TOGETHER para instalarlos.",
            )
            self._show_page("together")
            return

        exe = find_together_exe(self.game_info.game_dir)

        if not exe:
            messagebox.showinfo(
                "Together no encontrado",
                "No se encontro SkyrimTogether.exe.\n\n"
                "Ve a la pestana TOGETHER para instalarlo.",
            )
            self._show_page("together")
            return

        ok, msg = validate_together_exe(exe)
        if not ok:
            messagebox.showerror("Error", msg)
            return

        game_dir = self.game_info.game_dir

        def play() -> None:
            # Se busca otra vez: actualizar But Better puede haber creado su exe
            try:
                launch_together(find_together_exe(game_dir) or exe)
            except Exception as e:
                messagebox.showerror("Error", str(e))

        if not self._sync_but_better(play):
            messagebox.showinfo(
                "Espera un momento",
                f"Ahora mismo se está haciendo esto: {self._job}.\n"
                "Mira la barra de abajo y pulsa JUGAR cuando termine.",
            )

    def _cmd_select_game(self) -> None:
        folder = filedialog.askdirectory(
            title="Seleccionar carpeta de Skyrim SE"
        )
        if not folder:
            return
        info = detect_skyrim(Path(folder))
        if info:
            self.game_info = info
            self.together_exe = find_together_exe(info.game_dir)
            self.journal = Journal.load(info.game_dir)
            self._refresh_status()
        else:
            messagebox.showerror(
                "Error", "No se encontro SkyrimSE.exe en esa carpeta."
            )

    def _cmd_select_downloads(self) -> None:
        folder = filedialog.askdirectory(title="Carpeta de archivos")
        if folder:
            self.downloads_path = Path(folder)

    def _check_ready(self) -> bool:
        if not self.manifest:
            messagebox.showwarning("Pack", "El manifest no esta cargado.", parent=self.root)
            return False
        if not self.game_info:
            messagebox.showwarning(
                "Skyrim",
                "Skyrim no detectado.\nUsa el boton 'Buscar Skyrim' en la pantalla de inicio.",
                parent=self.root,
            )
            return False
        return True

    # -- Pack: importar --

    def _cmd_import(self) -> None:
        if not self._check_ready():
            return
        self.downloads_path = self._pack_dir
        self._run_threaded(self._do_import)

    def _do_import(self) -> None:
        self._log("Escaneando descargas...")
        found = scan_downloads(
            self.downloads_path, self.manifest,
            progress_cb=lambda c, t: self._set_progress(c, t, f"Escaneando: {c}/{t}"),
        )
        self.archives.update(found)
        n = len(self.archives)
        total = self.manifest.archive_count
        self.root.after(0, lambda: self.lbl_archives.configure(
            text=f"Archivos encontrados: {n}/{total}",
            fg=PAL["success"] if n == total else PAL["warning"],
        ))
        self._log(f"Encontrados: {n}/{total} archivos")
        for key in found:
            src = self.manifest.source_for(*key)
            if src:
                self._log(f"  + {src.label}")
        self._reset_progress()

    # -- Pack: nexus --

    def _cmd_nexus(self) -> None:
        if not self.manifest:
            return
        missing = [
            s for s in self.manifest.sources
            if (s.nexus_mod_id, s.nexus_file_id) not in self.archives
        ]
        if not missing:
            self._log("Todos los archivos estan disponibles.")
            messagebox.showinfo("Listo", "Todos los archivos estan disponibles.")
            return
        self._log(f"Faltan {len(missing)} archivos. Abriendo Nexus...")
        for s in missing[:10]:
            self._log(f"  -> {s.label}")
            open_nexus_page(s)
        if len(missing) > 10:
            self._log(f"  ... y {len(missing) - 10} mas")

    # -- Pack: instalar --

    def _cmd_install(self) -> None:
        if not self._check_ready():
            return
        self.downloads_path = self._pack_dir

        found = scan_downloads(self.downloads_path, self.manifest)
        self.archives.update(found)

        still_missing = [
            s for s in self.manifest.sources
            if (s.nexus_mod_id, s.nexus_file_id) not in self.archives
        ]
        while still_missing:
            names = "\n".join(f"  · {s.archive}" for s in still_missing[:10])
            extra = f"\n  ... y {len(still_missing) - 10} más" if len(still_missing) > 10 else ""
            browse = messagebox.askyesno(
                "Archivos no encontrados",
                f"Faltan {len(still_missing)} archivo(s):\n{names}{extra}\n\n"
                "¿Quieres buscarlos manualmente?",
            )
            if not browse:
                return
            files = filedialog.askopenfilenames(
                title="Selecciona los archivos que faltan",
                filetypes=[
                    ("Archivos comprimidos", "*.7z *.zip *.rar"),
                    ("Todos", "*.*"),
                ],
            )
            if not files:
                return
            missing_by_name = {s.archive.lower(): s for s in still_missing}
            missing_by_hash = {s.archive_sha256.upper(): s for s in still_missing}
            for fpath in files:
                p = Path(fpath)
                src = missing_by_name.get(p.name.lower())
                if src:
                    self.archives[(src.nexus_mod_id, src.nexus_file_id)] = p
                    continue
                try:
                    h = sha256_file(p).upper()
                    src = missing_by_hash.get(h)
                    if src:
                        self.archives[(src.nexus_mod_id, src.nexus_file_id)] = p
                except Exception:
                    pass
            still_missing = [
                s for s in self.manifest.sources
                if (s.nexus_mod_id, s.nexus_file_id) not in self.archives
            ]

        if is_game_process_running():
            messagebox.showwarning(
                "Juego abierto",
                "Cierra Skyrim y Together antes de instalar.",
            )
            return

        ok = messagebox.askyesno(
            "Confirmar",
            f"Se instalaran {self.manifest.asset_count} texturas.\n\n¿Continuar?",
        )
        if not ok:
            return
        self._cancelled = False
        self._run_job("instalar mods", self._layered, True, self._do_install)

    def _do_install(self, selection=None, archives=None) -> None:
        manifest = self.manifest if selection is None else selection
        arc = self.archives if archives is None else archives
        with_bodies = any(s.tool for s in manifest.sources)
        bodies_error: str | None = None
        work: Path | None = None
        style = self._load_style_pref()
        if with_bodies:
            # Primero se generan: si falla, no se toca nada de los cuerpos en Skyrim
            work, bodies_error = self._build_bodies(arc, style)
            if work:
                recipe_files = self.recipe.files
                keep = [a for a in manifest.assets if a.data_path.lower() not in recipe_files]
                manifest = replace(manifest, assets=keep, asset_count=len(keep))
            else:
                manifest = manifest.core()
        if not work:
            manifest = self._keep_bodies(manifest)
        n = manifest.asset_count
        n_src = len(arc) if isinstance(arc, dict) else 0
        log.info(f"INSTALL: iniciando — {n_src} archivos, {n} assets")
        self.root.after(0, lambda: self._set_progress(
            0, n, f"Preparando instalacion…",
            phase="Instalando mods gráficos", count="0%",
        ))
        staging = self.game_info.game_dir / LAUNCHER_DIR / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        try:
            journal, errors = install_pack(
                manifest, self.game_info.data_dir,
                arc, staging,
                progress_cb=lambda f, c, t: self._set_progress(
                    c, t, f, phase="Instalando mods gráficos", count=f"{c * 100 // max(t, 1)}%",
                ),
                cancel_check=lambda: self._cancelled,
                unverified=getattr(self, '_unverified_archives', None),
            )
            self.journal = journal
            if work:
                bodies_error = self._install_bodies(work, arc, style)
            self.root.after(0, self._refresh_status)
            if bodies_error:
                self.root.after(0, lambda: messagebox.showwarning(
                    "Cuerpos y físicas", bodies_error, parent=self.root,
                ))
            if errors:
                by_source: dict[str, int] = {}
                for _a, reason in errors:
                    src_name = reason.split(": ", 1)[-1] if ": " in reason else reason
                    by_source[src_name] = by_source.get(src_name, 0) + 1
                summary = "\n".join(
                    f"  · {name} ({count} archivos)" for name, count in list(by_source.items())[:8]
                )
                pack_dir = str(self._pack_dir)
                def _show_partial_error():
                    messagebox.showwarning(
                        "Instalacion parcial",
                        f"Instalado con {len(errors)} errores:\n{summary}\n\n"
                        f"Los archivos del pack deben estar en:\n{pack_dir}\n\n"
                        "Puedes buscarlos con el boton 'Abrir carpeta mods'\n"
                        "o reinstalar los que falten.",
                        parent=self.root,
                    )
                self.root.after(0, _show_partial_error)
            elif not (bodies_error and with_bodies):
                done_msg = f"Pack instalado correctamente ({n} archivos)."
                if with_bodies:
                    done_msg = (
                        f"Cuerpos, ropa y físicas instalados: «{self.recipe.styles[style]['label']}»."
                        + ("\nYa tienes lo mismo que todo el server."
                           if style == self.recipe.group_style else ""))
                self.root.after(0, lambda: messagebox.showinfo(
                    "Listo",
                    done_msg,
                    parent=self.root,
                ))
        except GameRunningError:
            self.root.after(0, lambda: messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de instalar.", parent=self.root,
            ))
        except CancelledError:
            pass
        except Exception as e:
            log.exception("INSTALL: error")
            msg = f"{type(e).__name__}: {e}"
            self.root.after(0, lambda: messagebox.showerror(
                "Error de instalacion", msg, parent=self.root,
            ))
        finally:
            for tmp in (staging, work):
                if tmp and tmp.is_dir():
                    shutil.rmtree(str(tmp), ignore_errors=True)
            self._reset_progress()

    def _bodies_progress(self, c: int, t: int, text: str) -> None:
        self._set_progress(c, t, text, phase="Cuerpos y físicas", count=f"{c}%")

    def _build_bodies(self, archives: dict, style: str) -> tuple[Path | None, str | None]:
        """Genera los cuerpos del server en una carpeta temporal: (carpeta, error)."""
        try:
            return bodies.build(
                self.recipe, archives, self.game_info.game_dir, style, self._bodies_progress), None
        except Exception as e:
            log.exception("BODIES: error generando")
            return None, (f"No se han podido generar los cuerpos:\n{e}\n\n"
                          "Los cuerpos de tu Skyrim no se han tocado. "
                          "Vuelve a pulsar el botón para reintentar.")

    def _install_bodies(self, work: Path, archives: dict, style: str) -> str | None:
        """Copia los cuerpos generados e instala las fisicas. Devuelve el error."""
        nude = self._load_nude_pref() if self._wanted_nude is None else self._wanted_nude
        if nude is None:
            nude = bodies.is_nude(self.recipe, self.game_info.data_dir)
        self.journal, _ = bodies.install(
            self.recipe, work / "out", self.game_info.data_dir, style, self._bodies_progress,
            nude=nude)
        self._save_body_prefs(nude=nude)
        self._wanted_nude = None
        cbpc = next(c for c in TOGETHER_COMPONENTS if c.get("local_install"))
        if not self._check_component(cbpc):
            src = next(s for s in self.full_manifest.sources if s.nexus_mod_id == 21224)
            err = self._install_cbpc_from_archive(archives[(src.nexus_mod_id, src.nexus_file_id)])
            if err:
                return f"Los cuerpos están puestos, pero las físicas no:\n{err}"
        self._install_cbpc_configs()
        return None

    # -- Pack: verificar --

    def _cmd_verify(self) -> None:
        if not self._check_ready():
            return
        self._run_job("verificar", self._do_verify)

    def _do_verify(self) -> None:
        """Comprueba Together + pack y muestra que falta, mod a mod."""
        try:
            self._set_progress(0, 1, "Verificando archivos instalados…",
                               phase="Verificando", count="")
            vr = verify_pack(
                self._verify_manifest(), self.game_info.data_dir,
                progress_cb=lambda c, t: self._set_progress(c, t, f"Verificando: {c}/{t}"),
            )
            found: dict = {}
            unverified: set[tuple[int, int]] = set()
            if not vr.is_clean:
                self._set_progress(0, 1, "Buscando archivos descargados…")
                found = scan_multiple_folders(
                    self._search_folders(), self.manifest, unverified=unverified,
                )
            log.info(f"VERIFY: ok={len(vr.ok)} faltan={len(vr.missing)} "
                     f"danados={len(vr.corrupted)} errores={len(vr.errors)}")
        except Exception as e:
            log.exception("VERIFY: error")
            msg = f"{type(e).__name__}: {e}"
            self.root.after(0, lambda: messagebox.showerror("Verificar", msg, parent=self.root))
            self._reset_progress()
            return
        self._reset_progress()
        self.root.after(0, lambda: self._show_verify_report(vr, found, unverified))

    def _show_verify_report(self, vr, found: dict, unverified: set) -> None:
        lines: list[str] = []
        comps_bad = [c["name"] for c in TOGETHER_COMPONENTS
                     if not c.get("optional") and not self._check_component(c)]
        if comps_bad:
            lines.append("Together — falta instalar:")
            lines += [f"  ✖ {n}" for n in comps_bad]
            lines.append("  → Pestaña TOGETHER: INSTALAR / ACTUALIZAR TOGETHER")
            lines.append("")
        cbpc = next(c for c in TOGETHER_COMPONENTS if c.get("local_install"))
        if not self._check_component(cbpc):
            lines.append("Opcional: físicas CBPC no instaladas.")
            lines.append("")
        if self._men_state() == "parcial":
            lines += ["Hombres sin ropa interior: quedó a medias.",
                      "  → Desmarca la casilla y vuelve a marcarla.", ""]
        if self._obody_state() == "parcial":
            lines += ["RaceMenu y OBody: quedó a medias.",
                      "  → Desmarca la casilla y vuelve a marcarla.", ""]
        body_state, n_bodies = self._bodies_state()
        if body_state == "parcial":
            lines.append(f"Cuerpos: tienes {n_bodies} de {len(self.recipe.files)} mallas del server.")
            lines.append("  → Pulsa ACTUALIZAR CUERPOS en la lista de mods.")
            lines.append("")
        elif body_state == "ok":
            styles, group = self.recipe.styles, self.recipe.group_style
            mine = bodies.installed_style(self.game_info.data_dir)
            if mine != group:
                lines.append(f"Cuerpos: llevas «{styles.get(mine, {}).get('label', mine)}» y tu "
                             f"grupo usa «{styles[group]['label']}».")
                lines.append("  → No es un fallo, pero verás a la gente con otro cuerpo.")
                lines.append("")

        bad_assets = list(vr.missing) + [a for a, _ in vr.corrupted]
        by_mod: dict[int, int] = {}
        for a in bad_assets:
            by_mod[a.nexus_mod_id] = by_mod.get(a.nexus_mod_id, 0) + 1
        have = {k[0] for k in found}
        repairable = [m for m in by_mod if m in have]
        if by_mod:
            lines.append(f"Mods gráficos — {len(bad_assets)} archivos faltan o están dañados:")
            for mod_id, n in sorted(by_mod.items(), key=lambda kv: -kv[1])[:14]:
                state = "descargado, se puede reparar" if mod_id in have else "FALTA DESCARGARLO"
                lines.append(f"  · {get_mod_info(mod_id).name}: {n} ({state})")
            if len(by_mod) > 14:
                lines.append(f"  … y {len(by_mod) - 14} mods más")
        else:
            lines.append(f"Mods gráficos: {len(vr.ok)} archivos OK.")

        if vr.errors:
            lines.append(f"{len(vr.errors)} archivos no se han podido leer.")
        if not comps_bad and not by_mod and (body_state == "parcial" or vr.errors):
            messagebox.showwarning("Verificar", "\n".join(lines), parent=self.root)
            return
        if not comps_bad and not by_mod:
            self.lbl_pack_state.configure(text="✔ Verificado OK", fg=PAL["success"])
            messagebox.showinfo("Verificar", "Todo correcto.\n\n" + "\n".join(lines),
                                parent=self.root)
            return
        if repairable:
            lines.append("")
            lines.append(f"¿Reparar ahora {len(repairable)} mods con los archivos descargados?")
            if messagebox.askyesno("Verificar / Reparar", "\n".join(lines), parent=self.root):
                self._run_job("reparar mods", self._layered, True, self._do_repair,
                              vr, found, unverified)
            return
        if by_mod:
            lines.append("")
            lines.append("Descarga los mods marcados con DESCARGAR y vuelve a pulsar.")
        messagebox.showwarning("Verificar / Reparar", "\n".join(lines), parent=self.root)

    # -- Pack: reparar --

    def _do_repair(self, vr, found: dict, unverified: set) -> None:
        self.archives.update(found)
        # Solo lo que tiene archivo descargado; lo demas ya se ha avisado
        vr.missing = [a for a in vr.missing if a.source_key in self.archives]
        vr.corrupted = [(a, h) for a, h in vr.corrupted if a.source_key in self.archives]
        staging = self.game_info.game_dir / LAUNCHER_DIR / "staging"
        try:
            repaired, errors = repair_pack(
                self.manifest, self.game_info.data_dir,
                self.archives, staging, vr, None,   # el diario del disco: es el que esta al dia
                progress_cb=lambda c, t: self._set_progress(c, t, f"Reparando: {c}/{t}"),
                unverified=unverified if unverified else None,
            )
        except Exception as e:
            log.exception("REPAIR: error")
            msg = f"{type(e).__name__}: {e}"
            self.root.after(0, lambda: messagebox.showerror("Reparar", msg, parent=self.root))
            self._reset_progress()
            return
        finally:
            shutil.rmtree(str(staging), ignore_errors=True)
        self._reset_progress()
        self.root.after(0, self._refresh_status)
        if errors:
            msgs = "\n".join(f"  {a.data_path}: {r}" for a, r in errors[:8])
            self.root.after(0, lambda: messagebox.showwarning(
                "Reparacion parcial",
                f"Reparados: {len(repaired)}\nErrores: {len(errors)}\n\n{msgs}",
                parent=self.root,
            ))
        else:
            self.root.after(0, lambda: messagebox.showinfo(
                "Reparacion completa",
                f"Reparados {len(repaired)} archivos. Todo OK.",
                parent=self.root,
            ))

    # -- Pack: revertir --

    def _cmd_uninstall_mods(self) -> None:
        """Elimina todos los mods graficos instalados."""
        if not self._check_ready():
            return
        journal = Journal.load(self.game_info.game_dir)
        if not journal or not journal.entries:
            messagebox.showinfo("Desinstalar", "No hay mods instalados.")
            return
        ok = messagebox.askyesno(
            "Desinstalar mods graficos",
            f"Se quitarán {len({e.data_path for e in journal.entries})} archivos de los mods gráficos.\n"
            "Se devolverán los que tuvieras antes de instalarlos.\n\n"
            "¿Continuar?",
            parent=self.root,
        )
        if not ok:
            return
        self._run_job("desinstalar mods", self._layered, False, self._do_uninstall_mods)

    def _do_uninstall_mods(self) -> None:
        """Quita lo que puso el launcher y devuelve los archivos que habia antes."""
        try:
            # Se lee aqui: mientras se confirmaba pudo terminar otra instalacion
            journal = Journal.load(self.game_info.game_dir)
            if not journal:
                return
            result = revert_pack(
                self.game_info.data_dir, journal,
                progress_cb=lambda c, t: self._set_progress(
                    c, t, f"Quitando archivos… {c} de {t}", phase="Desinstalando mods gráficos",
                    count=f"{c * 100 // max(t, 1)}%"),
            )
        except GameRunningError:
            self._reset_progress()
            self.root.after(0, lambda: messagebox.showwarning(
                "Juego abierto", "Cierra Skyrim y Together antes de desinstalar.", parent=self.root))
            return
        except Exception as e:
            log.exception("UNINSTALL: error")
            msg = f"{type(e).__name__}: {e}"
            self._reset_progress()
            self.root.after(0, lambda: messagebox.showerror("Desinstalar", msg, parent=self.root))
            return
        # Lo que no se ha podido quitar conserva su apunte y la copia del original
        pending = {p for p, _ in result.errors} | {
            p for p, why in result.skipped if why != "ya no existe"}
        log.info(f"UNINSTALL: quitados={len(result.removed)} restaurados={len(result.restored)} "
                 f"pendientes={len(pending)} errores={result.errors[:5]}")
        if pending:
            journal.entries = [e for e in journal.entries if e.data_path in pending]
            journal.save()
        else:
            journal.clear()
        shutil.rmtree(bodies.CACHE_DIR, ignore_errors=True)
        shutil.rmtree(men.CACHE_DIR, ignore_errors=True)
        shutil.rmtree(obody.CACHE_DIR, ignore_errors=True)
        bodies.forget_style(self.game_info.data_dir)
        self.journal = None
        text = f"Quitados {len(result.removed)} archivos."
        if result.restored:
            text += f"\nDevueltos {len(result.restored)} archivos que tenías antes."
        if pending:
            text += (f"\n\n{len(pending)} archivos no se han tocado porque otro programa los "
                     "cambió después o no se han podido leer.")
        self._reset_progress()
        self.root.after(0, self._refresh_status)
        self.root.after(0, lambda: messagebox.showinfo("Desinstalar", text, parent=self.root))

    def _cmd_revert(self) -> None:
        if not self._check_ready():
            return
        journal = Journal.load(self.game_info.game_dir)
        if not journal:
            messagebox.showinfo("Revertir", "No hay instalacion registrada.")
            return
        ok = messagebox.askyesno(
            "Confirmar",
            f"Se revertiran {len(journal.entries)} operaciones.\n"
            "Tus archivos originales se restauraran.\n\nContinuar?",
        )
        if not ok:
            return
        self._run_job("desinstalar mods", self._layered, False, self._do_revert, journal)

    def _do_revert(self, journal: Journal) -> None:
        self._log("Revirtiendo...")
        result = revert_pack(
            self.game_info.data_dir, journal,
            progress_cb=lambda c, t: self._set_progress(c, t),
        )
        self._log(
            f"  Restaurados: {len(result.restored)}  "
            f"Eliminados: {len(result.removed)}  "
            f"Omitidos: {len(result.skipped)}"
        )
        self.journal = None
        self.root.after(0, self._refresh_status)
        self._reset_progress()

    # ---------------------------------------------------------
    # Auto-actualización desde GitHub
    # ---------------------------------------------------------

    def _check_update(self) -> None:
        """Comprueba si hay una version nueva en GitHub Releases."""
        def _do_check() -> None:
            try:
                url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
                req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.v3+json"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read())
                tag = data.get("tag_name", "").lstrip("v")
                log.info(f"UPDATE: version local={LAUNCHER_VERSION}, remota={tag}")
                if not tag or tag == LAUNCHER_VERSION:
                    return
                local_parts = [int(x) for x in LAUNCHER_VERSION.split(".")]
                remote_parts = [int(x) for x in tag.split(".")]
                if remote_parts <= local_parts:
                    return
                exe_url = None
                for asset in data.get("assets", []):
                    name = asset.get("name", "").lower()
                    if name.endswith(".exe"):
                        exe_url = asset.get("browser_download_url")
                        break
                release_url = data.get("html_url", "")
                self.root.after(0, self._show_update_banner, tag, exe_url, release_url)
            except Exception as e:
                log.warning(f"UPDATE: error al comprobar: {e}")
        threading.Thread(target=_do_check, daemon=True).start()

    def _show_update_banner(self, version: str, exe_url: str | None, release_url: str) -> None:
        if hasattr(self, "_update_banner"):
            return
        banner = tk.Frame(self.root, bg=PAL["accent"], padx=8, pady=6)
        banner.pack(fill="x", side="top", before=self.canvas)
        self._update_banner = banner

        tk.Label(
            banner,
            text=f"Nueva version v{version} disponible",
            font=(F_UI, 10, "bold"), fg=PAL["bg"], bg=PAL["accent"],
        ).pack(side="left", padx=(4, 12))

        if exe_url:
            self._update_btn = tk.Button(
                banner, text="  ACTUALIZAR AHORA  ",
                font=(F_UI, 9, "bold"), fg=PAL["accent"], bg=PAL["bg"],
                activeforeground=PAL["bg"], activebackground=PAL["text"],
                bd=0, cursor="hand2", padx=8, pady=2,
                command=lambda: self._start_update(exe_url),
            )
            self._update_btn.pack(side="left")

        if release_url:
            link = tk.Label(
                banner, text="Ver cambios",
                font=(F_UI, 8, "underline"), fg=PAL["bg"], bg=PAL["accent"],
                cursor="hand2",
            )
            link.pack(side="left", padx=(12, 0))
            link.bind("<Button-1>", lambda _: self._open_url(release_url))

        close_btn = tk.Label(
            banner, text="✕", font=(F_UI, 10), fg=PAL["bg"],
            bg=PAL["accent"], cursor="hand2", padx=4,
        )
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda _: banner.pack_forget())

    def _start_update(self, exe_url: str) -> None:
        if self._job:
            messagebox.showinfo(
                "Espera un momento",
                f"Ahora mismo se está haciendo esto: {self._job}.\n"
                "Actualiza el launcher cuando termine.",
                parent=self.root,
            )
            return
        self._job = "actualizar el launcher"
        if hasattr(self, "_update_btn"):
            self._update_btn.configure(state="disabled", text="  DESCARGANDO...  ")
        threading.Thread(
            target=self._download_and_replace, args=(exe_url,), daemon=True,
        ).start()

    def _download_and_replace(self, exe_url: str) -> None:
        tmp_path: Path | None = None
        try:
            current_exe = Path(sys.executable)
            log.info(f"UPDATE: descargando desde {exe_url}")
            log.info(f"UPDATE: exe actual = {current_exe}")
            tmp_path = self_update.new_download_path()
            req = urllib.request.Request(exe_url)
            with urllib.request.urlopen(req, timeout=300) as resp:
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                with open(tmp_path, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total and hasattr(self, "_update_btn"):
                            pct = downloaded * 100 // total
                            self.root.after(0, lambda p=pct: self._update_btn.configure(
                                text=f"  DESCARGANDO {p}%  ",
                            ))
            log.info(f"UPDATE: descarga completa ({downloaded} bytes)")
            with open(tmp_path, "rb") as f:
                is_exe = f.read(2) == b"MZ"
            if downloaded < 1_000_000 or not is_exe or (total and downloaded != total):
                raise RuntimeError(f"Descarga incompleta ({downloaded} de {total} bytes)")
            self_update.swap_exe(tmp_path, current_exe)
            log.info("UPDATE: exe sustituido, relanzando")
            self_update.relaunch(current_exe)
            self.root.after(0, self.root.destroy)
        except Exception as e:
            log.error(f"UPDATE: error: {e}")
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            msg = str(e)
            self.root.after(0, lambda: self._update_failed(msg))

    def _update_failed(self, error: str) -> None:
        self._job = None
        if hasattr(self, "_update_btn"):
            self._update_btn.configure(state="normal", text="  REINTENTAR  ")
        messagebox.showerror(
            "Error al actualizar",
            f"No se pudo actualizar:\n{error}\n\n"
            f"Descarga manualmente desde:\n"
            f"https://github.com/{GITHUB_REPO}/releases/latest",
        )

    # ---------------------------------------------------------

    # ----- Together But Better auto-update -----

    def _check_tbb_update(self) -> None:
        """Actualiza scripts de TBB silenciosamente si hay version nueva."""
        def _do_check() -> None:
            try:
                needs, remote_sha, _local = check_tbb_update(self._pack_dir)
                if needs and remote_sha:
                    download_tbb_scripts(self._pack_dir, remote_sha)
                    log.info(f"TBB: scripts actualizados a {remote_sha[:8]}")
                tbb_ok = is_tbb_installed(self._pack_dir)
                if tbb_ok:
                    self.root.after(0, self._show_tbb_status, True)
            except Exception as e:
                log.warning(f"TBB check: {e}")
        threading.Thread(target=_do_check, daemon=True).start()

    def _sync_but_better(
        self, then: Callable[[], None] | None = None, may_install: bool = False,
    ) -> bool:
        """Pone But Better en la version del server y despues llama a `then`.

        Si no esta instalado solo se descarga con `may_install`: puede haberlo
        quitado el antivirus. Devuelve False si ya hay una actualizacion en marcha.
        """
        if self._job:
            return False
        if not self.game_info:
            return True
        self._job = "actualizar But Better"
        data_dir = self.game_info.data_dir

        def work() -> None:
            error: str | None = None
            changed = 0
            missing = False
            try:
                changed = self._update_but_better(data_dir, may_install)
            except but_better.MissingError as e:
                missing, error = True, str(e)
            except GameRunningError:
                error = "Cierra Skyrim y Together para poder actualizar But Better."
            except PermissionError as e:
                log.exception("BB: sin permiso")
                error = ("Windows no deja cambiar los archivos. Cierra el juego y abre el "
                         f"launcher como administrador.\n\n{e}")
            except Exception as e:
                log.exception("BB: error")
                error = str(e)
            self.root.after(0, done, error, changed, missing)

        def done(error: str | None, changed: int, missing: bool) -> None:
            self._job = None
            if changed:
                self._refresh_status()
            if missing and not may_install:
                if then is None:
                    self._toast("Falta Together But Better. Pulsa JUGAR para ver qué hacer.", 12000)
                    return
                answer = messagebox.askyesnocancel(
                    "Falta Together But Better",
                    f"No está {but_better.EXE}. Si antes lo tenías, puede que lo haya quitado "
                    "tu antivirus: mira su historial antes de seguir.\n\n"
                    "¿Descargarlo de su página oficial?\n\n"
                    "Sí: descargarlo y jugar.\n"
                    "No: abrir Together sin él (el server puede no dejarte entrar).\n"
                    "Cancelar: no hacer nada.",
                    icon="warning", default="cancel", parent=self.root,
                )
                if answer:
                    self._sync_but_better(then, may_install=True)
                elif answer is False:
                    then()
                return
            if then is None:
                if error:
                    self._toast(f"But Better sin actualizar: {error.splitlines()[0]}", 12000)
                return
            if error and not messagebox.askyesno(
                "But Better sin actualizar",
                f"No se ha podido poner la versión del server:\n{error}\n\n"
                "Es posible que el server no te deje entrar. ¿Abrir el juego igualmente?",
                parent=self.root,
            ):
                return
            then()

        self._run_threaded(work)
        return True

    def _update_but_better(self, data_dir: Path, may_install: bool = False) -> int:
        """Compara con la version del server y actualiza si hace falta.

        Sin `may_install` no repone un But Better que falta: lanza MissingError.
        """
        def check_closed() -> None:
            if is_game_process_running():
                raise GameRunningError()

        target, confirmed = but_better.server_target(_data_dir() / "but-better.json")
        if not is_game_process_running():
            but_better.clean(data_dir)
        state = but_better.state(data_dir, target)
        log.info(f"BB: server={target.version} (confirmada={confirmed}), estado={state}")
        if state == "ok":
            clear_half_done(data_dir.parent, "better")
        # Sin confirmar no se cambia una instalada: podria ser mas nueva que la incluida
        if state != "falta" and not (state == "vieja" and confirmed):
            return 0
        if state == "falta" and not may_install:
            raise but_better.MissingError(
                f"Falta {but_better.EXE}. Puede que lo haya quitado tu antivirus: "
                "mira su historial.")
        check_closed()
        try:
            n = but_better.update(
                data_dir, target,
                lambda c, t, text: self._set_progress(
                    c, t, text, phase="Actualizando But Better", count=f"{c}%"),
                check_closed,
            )
        finally:
            self._reset_progress()
        if but_better.state(data_dir, target) == "falta":
            raise but_better.MissingError(
                f"{but_better.EXE} ha desaparecido nada más instalarlo. Lo más probable es que "
                "lo haya quitado tu antivirus: mira su historial.")
        clear_half_done(data_dir.parent, "better")
        self._toast(f"✔ But Better actualizado a la {target.version}, la del server.", 10000)
        return n

    def _show_tbb_status(self, installed: bool) -> None:
        if installed:
            self._status_label(
                self.status_frame, "✔",
                "Together But Better: scripts listos",
                PAL["success"],
            )

    def _cmd_tbb_install(self) -> None:
        """Un solo boton: descarga + instala todo automaticamente."""
        if not self.game_info:
            messagebox.showwarning("Skyrim", "Detecta Skyrim primero con 'Buscar Skyrim'.")
            return
        if is_game_process_running():
            messagebox.showwarning("Juego abierto", "Cierra Skyrim y Together antes de instalar.")
            return

        ok = messagebox.askyesno(
            "Instalar Together",
            "Se instalara automaticamente:\n"
            "  · SKSE64\n"
            "  · Address Library\n"
            "  · Skyrim Together Reborn\n"
            "  · Together But Better\n\n"
            f"Destino: {self.game_info.game_dir}\n\n"
            "¿Continuar?",
        )
        if not ok:
            return

        if self._run_job("instalar Together", self._do_tbb_install):
            self.btn_tbb_install.configure(state="disabled", text="  INSTALANDO...  ")

    TBB_DRIVE_ID = "1xBViK324YEEuKmOYisArU-Hp3YTLXdh2"

    def _do_tbb_install(self) -> None:
        """Descarga el paquete de Drive e instala todo en Skyrim."""
        game_dir = self.game_info.game_dir
        data_dir = self.game_info.data_dir
        work = _LOG_DIR / "together-tmp"
        try:
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)

            def step(c: int, t: int, text: str) -> None:
                self._set_progress(c, t, text, phase="Instalando Together", count=f"{c}%")

            def downloaded(done: int, total: int) -> None:
                size = f" de {total / 1048576:.0f}" if total else ""
                step(done * 50 // total if total else 0, 100,
                     f"Descargando de Google Drive… {done / 1048576:.0f}{size} MB")

            step(0, 100, "Conectando con Google Drive…")
            package = work / "paquete.zip"
            drive.download(self.TBB_DRIVE_ID, package, downloaded)
            installed, errors = install_package(package, work, game_dir, data_dir, step)

            # El paquete de Drive puede traer un But Better mas viejo que el del server
            try:
                # Si se acaba de instalar y ya no esta, no se insiste: lo ha quitado algo
                had = "Together But Better" in installed
                if self._update_but_better(data_dir, may_install=not had) and not had:
                    installed.append("Together But Better")
            except Exception as e:
                log.exception("BB: error tras instalar Together")
                errors.append(f"Versión de But Better: {e}")

            # -- Fase 3: Resultado --
            self._set_progress(100, 100, "Instalacion completada")
            if errors:
                err_msg = "\n".join(f"  · {e}" for e in errors)
                self.root.after(0, lambda: messagebox.showwarning(
                    "Instalacion parcial",
                    f"Instalado: {', '.join(installed)}\n\n"
                    f"Errores:\n{err_msg}",
                    parent=self.root,
                ))
            else:
                ok_msg = "\n".join(f"  ✔ {c}" for c in installed)
                self.root.after(0, lambda: messagebox.showinfo(
                    "Together instalado",
                    f"Todo instalado correctamente:\n{ok_msg}\n\n"
                    f"Ya puedes jugar con Together.",
                    parent=self.root,
                ))

            self.root.after(0, self._refresh_status)
            # Actualizar scripts de Tony si hay version nueva
            try:
                _, remote_sha, _ = check_tbb_update(self._pack_dir)
                if remote_sha:
                    download_tbb_scripts(self._pack_dir, remote_sha)
            except Exception:
                pass

        except Exception as e:
            log.error(f"TBB install: {e}")
            msg = str(e)
            self.root.after(0, lambda: messagebox.showerror(
                "Error",
                f"Error instalando Together:\n{msg}\n\n"
                "Puedes descargar el paquete manualmente desde:\n"
                f"https://drive.google.com/file/d/{self.TBB_DRIVE_ID}/view",
                parent=self.root,
            ))
        finally:
            shutil.rmtree(work, ignore_errors=True)
            self._reset_progress()
            self.root.after(0, lambda: self.btn_tbb_install.configure(
                state="normal", text="  INSTALAR / ACTUALIZAR TOGETHER  ",
            ))

    def run(self) -> None:
        self._check_update()
        self._check_tbb_update()
        self.root.after(1500, self._sync_but_better)
        self.root.mainloop()


def main() -> None:
    if getattr(sys, "frozen", False) and self_update.heal_update_name(Path(sys.executable)):
        return
    app = LauncherApp()
    app.run()


if __name__ == "__main__":
    main()
