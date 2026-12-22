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
from concurrent.futures import Future
from dataclasses import dataclass, replace
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from typing import Callable

LAUNCHER_VERSION = "2.0.0"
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
from .core.pending import pending_sources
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
]

CBPC = {"name": "Físicas CBPC", "optional": True, "local_install": True}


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
# LauncherApp
# =============================================================

@dataclass(frozen=True)
class BodyChoice:
    style: str
    nude: bool
    men: bool
    obody: bool


@dataclass(frozen=True)
class BodyStatus:
    state: str
    style: str | None
    physics: bool
    nude: bool
    men: str
    obody: str
    missing_files: bool = False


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
        self._step_label = ""
        self._download_queue: NexusDownloadQueue | None = None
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
            win, text="Skyrim Together · Primeros pasos",
            font=(F_UI, 11), fg=PAL["muted"], bg=PAL["panel"],
        ).pack(pady=(0, 16))

        steps = [
            ("1", "Comprueba Skyrim y Together",
             "Si falta Skyrim, pulsa Buscar Skyrim en INICIO.\n"
             "En TOGETHER puedes ver qué componentes tienes."),
            ("2", "Instala lo que falte",
             "En INICIO pulsa INSTALAR TODO. Si Together ya está\n"
             "listo, pulsa COMPLETAR INSTALACIÓN para añadir\n"
             "los gráficos y las opciones de CUERPOS."),
            ("3", "Pulsa JUGAR",
             "Puedes jugar en cuanto Together esté listo.\n"
             "En GUÍA encontrarás ayuda para descargar de Nexus,\n"
             "cambiar el aspecto de los NPC y reparar archivos."),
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
            win, text="Puedes jugar sin los mods gráficos · son opcionales",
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

    def _layer_paths(self) -> frozenset[str]:
        layer: frozenset[str] = frozenset()
        if self._men_state() != "no":
            layer |= self.men.paths()
        if self._obody_state() != "no":
            layer |= self.obody.paths()
        return layer

    def _verify_manifest(self) -> PackManifest:
        base = self._keep_bodies(self.manifest)
        layer = self._layer_paths()
        if not layer:
            return base
        assets = [a for a in base.assets if a.data_path.lower() not in layer]
        return replace(base, assets=assets, asset_count=len(assets))

    def _keep_bodies(self, base: PackManifest, *, quick: bool = False) -> PackManifest:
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
            if quick:
                # Las texturas compartidas se comprueban con la receta de cuerpos.
                skip.add(id(a))
                continue
            target = data / a.data_path
            if not target.is_file():
                continue
            try:
                size = target.stat().st_size
            except OSError:
                continue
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
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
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
            ("pack", "MODS GRÁFICOS"),
            ("bodies", "CUERPOS"),
            ("guide", "GUÍA"),
        ]
        for page_id, label in tabs:
            col = tk.Frame(self.tab_bar, bg=PAL["bg"])
            col.pack(side="left", fill="both", expand=True)

            lbl = tk.Label(
                col, text=label,
                font=(F_UI, 9, "bold"),
                fg=PAL["muted"], bg=PAL["bg"],
                cursor="hand2", padx=3, pady=8,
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
        self.pages_box.pack(fill="both", expand=True, padx=18, pady=(10, 12))

        self._pages: dict[str, tk.Frame] = {}
        self._build_page_inicio()
        self._build_page_together()
        self._build_page_pack()
        self._build_page_bodies()
        self._build_page_guide()
        self._build_status_display()
        self.root.after(0, self._refresh_pack_state)
        self._show_page("inicio")

        # Barra de progreso (abajo del todo)
        self._build_progress_bar()

        # Controles de musica (esquina inferior derecha)
        self._build_music_controls()

        self.canvas.bind("<Configure>", self._on_resize)

    def _on_resize(self, _evt: tk.Event = None) -> None:
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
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

        pw = max(500, min(610, int(w * 0.45)))
        ph = h - 146 - PROGRESS_H
        self.canvas.itemconfig(self._panel_win, width=pw, height=ph)

        if self._marco_hero_pil and self._marco_id:
            mi = self._marco_hero_pil.resize((pw + 28, ph + 28), Image.LANCZOS)
            self._marco_photo = ImageTk.PhotoImage(mi)
            self.canvas.itemconfig(self._marco_id, image=self._marco_photo)

        self.canvas.coords(self._progress_win, 0, h)
        self.canvas.itemconfig(self._progress_win, width=max(100, w - 180), height=PROGRESS_H)

        if hasattr(self, "_music_win"):
            self.canvas.coords(self._music_win, w - 8, h - 8)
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
    #  INICIO — estado y acciones principales
    # =========================================================

    def _build_page_inicio(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["inicio"] = page
        self.lbl_headline = tk.Label(page, text="Comprobando tu instalación…",
                                     font=(F_TITLE, 14, "bold"), fg=PAL["primary"], bg=PAL["panel"])
        self.lbl_headline.pack(pady=(2, 9))
        self._status_rows = {}
        for key, name in (("skyrim", "Skyrim"), ("together", "Together But Better"),
                          ("pack", "Mods gráficos"), ("bodies", "Cuerpos y físicas"),
                          ("clothes", "Ropa interior"), ("obody", "RaceMenu + OBody")):
            row = tk.Frame(page, bg=PAL["bg"], padx=8, pady=3)
            row.pack(fill="x", pady=1)
            icon = tk.Label(row, font=(F_UI, 11, "bold"), width=2, bg=PAL["bg"])
            icon.pack(side="left")
            tk.Label(row, text=name, font=(F_UI, 10), fg=PAL["text"],
                     bg=PAL["bg"]).pack(side="left", padx=3)
            value = tk.Label(row, font=(F_UI, 9, "bold"), bg=PAL["bg"])
            value.pack(side="right")
            self._status_rows[key] = icon, value

        self.btn_jugar = tk.Button(
            page, text="JUGAR", font=(F_TITLE, 17, "bold"), fg=PAL["accent"],
            bg=PAL["panel"], activeforeground=PAL["warning"], activebackground=PAL["bg"],
            bd=0, cursor="hand2", command=self._cmd_play)
        if "marco-accion" in self._images:
            self.btn_jugar.configure(image=self._images["marco-accion"], compound="center")
        self.btn_jugar.pack(pady=(9, 2))
        self.btn_complete = tk.Button(
            page, text="COMPLETAR INSTALACIÓN", font=(F_UI, 10, "bold"),
            fg=PAL["bg"], bg=PAL["primary"], activebackground=PAL["success"],
            bd=0, cursor="hand2", padx=15, pady=5, command=self._cmd_install_all)
        self.home_links = tk.Frame(page, bg=PAL["panel"])
        self.home_links.pack(pady=(6, 0))
        for name, command in (("Comprobar instalación", self._cmd_verify),
                              ("Ver detalles", self._show_details)):
            tk.Button(self.home_links, text=name, command=command, font=(F_UI, 9, "underline"),
                      bg=PAL["panel"], fg=PAL["primary"], activebackground=PAL["panel"],
                      activeforeground=PAL["text"], bd=0, cursor="hand2").pack(side="left", padx=6)
        self.btn_find_game = tk.Button(
            self.home_links, text="Buscar Skyrim", command=self._cmd_select_game, bd=0,
            font=(F_UI, 9, "underline"), bg=PAL["panel"], fg=PAL["warning"], cursor="hand2")

    def _has_but_better(self) -> bool:
        return bool(self.game_info and
                    (self.game_info.data_dir / but_better.FOLDER / but_better.EXE).is_file())

    def _build_status_display(self) -> None:
        if not hasattr(self, "_status_rows") or not hasattr(self, "_mod_vars"):
            return

        def row(key: str, sign: str, text: str) -> None:
            color = PAL[{"✔": "success", "!": "warning", "✖": "error", "○": "muted"}[sign]]
            icon, value = self._status_rows[key]
            icon.configure(text=sign, fg=color)
            value.configure(text=text, fg=color)

        game = bool(self.game_info)
        ready = self._is_together_ready()
        better = ready and self._has_but_better()
        row("skyrim", "✔" if game else "✖", "Detectado" if game else "Sin detectar")
        row("together", "✔" if better else "!" if ready else "✖" if game else "○",
            "Listo" if better else "Falta But Better" if ready else "Sin instalar" if game else "Sin comprobar")
        total = len(self._mod_vars)
        missing = self._missing_mods
        checking = game and missing is None and not getattr(self, "_scan_error", False)
        graphics = bool(total and missing is not None
                        and not any(self._mod_vars[mid].get() for mid in missing))
        if not game or checking:
            row("pack", "○", "Comprobando…" if game else "Sin comprobar")
        elif missing is None or not total:
            row("pack", "✖", "Error de lectura")
        else:
            row("pack", "✔" if not missing else "○" if graphics else "!",
                f"{total - len(missing)}/{total}" + (" · selección lista" if missing and graphics else ""))

        s = getattr(self, "_body_snapshot", None)
        body_ok = False
        if not game or not s or checking:
            for key in ("bodies", "clothes", "obody"):
                row(key, "○" if not game or checking else "✖",
                    "Sin comprobar" if not game else "Comprobando…" if checking else "No disponible")
        else:
            choice = self._body_choice()
            body_ok = not self._body_changes(s, choice)
            base_ok = s.state == "ok" and not s.missing_files and s.physics and s.style == choice.style
            style = self._style_name(s.style) if s.style else "Sin instalar"
            if s.state == "parcial" or s.missing_files:
                style = "Incompleto"
            elif s.style and not s.physics:
                style += " · falta CBPC"
            elif s.style and s.style != choice.style:
                style += " · cambio pendiente"
            row("bodies", "✔" if base_ok else "!", style)
            clothes_ok = s.nude == choice.nude and s.men == ("ok" if choice.men else "no")
            women = "desnudas" if s.nude else "con ropa interior"
            men_text = {"ok": "desnudos", "no": "con ropa interior", "parcial": "a medias"}[s.men]
            row("clothes", "✔" if clothes_ok else "!",
                f"Mujeres {women} · Hombres {men_text}")
            ob_ok = s.obody == ("ok" if choice.obody else "no")
            row("obody", ("✔" if choice.obody else "○") if ob_ok else "!",
                {"ok": "Activo", "no": "Desactivado", "parcial": "Incompleto"}[s.obody]
                if ob_ok or s.obody == "parcial" else "Cambio pendiente")

        complete = better and graphics and body_ok
        if checking:
            headline, color = "Comprobando tu instalación…", "primary"
        elif complete:
            headline, color = "✔ TODO INSTALADO CORRECTAMENTE", "success"
        else:
            headline, color = "! Falta completar la instalación", "warning"
        self.lbl_headline.configure(text=headline, fg=PAL[color])
        self._detail_page = "together" if not better else "pack" if not graphics else "bodies"
        if complete:
            self._detail_page = "together"
        self._update_play_button(ready, not complete and not checking)
        if game:
            self.btn_find_game.pack_forget()
        else:
            self.btn_find_game.pack(side="left", padx=6)

    def _show_details(self) -> None:
        if not self.game_info:
            self._cmd_select_game()
        else:
            self._show_page(self._detail_page)

    def _check_component(self, comp: dict) -> bool:
        if not self.game_info:
            return False
        gd = self.game_info.game_dir
        dd = self.game_info.data_dir
        if not comp.get("optional") and is_half_done(gd):
            return False
        if comp.get("local_install"):
            return (dd / "SKSE" / "Plugins" / "cbp.dll").is_file()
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
        self._require_closed()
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
            self._require_closed()
            shutil.copy2(dll, plugins / "cbp.dll")
            log.info(f"CBPC: instalado cbp.dll ({runtime}) desde {archive.name}")
        except Exception as e:
            log.exception("CBPC: error instalando")
            return str(e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._install_cbpc_configs()
        return None

    def _install_cbpc_configs(self) -> None:
        """Si CBPC esta instalado, copia las configs de fisica incluidas."""
        if not self.game_info or is_game_process_running():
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

    def _update_play_button(self, ready: bool, incomplete: bool) -> None:
        # El pack es opcional: solo Together decide la acción principal.
        self.btn_jugar.configure(text="JUGAR" if ready else "INSTALAR TODO",
                                 command=self._cmd_play if ready else self._cmd_install_all)
        if ready and incomplete:
            self.btn_complete.pack(before=self.home_links)
        else:
            self.btn_complete.pack_forget()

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
        guide_lbl.bind("<Button-1>", lambda _: self._show_page("guide"))

    def _refresh_together_list(self) -> None:
        for w in self.together_list_frame.winfo_children():
            w.destroy()

        for comp in TOGETHER_COMPONENTS:
            if not comp.get("optional"):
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
        if self.manifest:
            for src in self.manifest.sources:
                self._mod_groups.setdefault(src.nexus_mod_id, []).append(src)
                if src.nexus_mod_id not in self._mod_labels:
                    self._mod_labels[src.nexus_mod_id] = src.label

        self._mod_vars = {mid: tk.BooleanVar(value=True) for mid in self._mod_groups}
        self._advanced = False
        self._missing_mods: set[int] | None = None
        self._damaged_sources: set[tuple[int, int]] = set()
        self._mod_checks: dict[int, tk.Label] = {}
        top = tk.Frame(page, bg=PAL["panel"])
        top.pack(fill="x")
        tk.Button(top, text="COMPROBAR GRÁFICOS", font=(F_UI, 9, "bold"),
                  fg=PAL["bg"], bg=PAL["primary"], activebackground=PAL["success"],
                  bd=0, cursor="hand2", padx=8, pady=5,
                  command=lambda: self._cmd_verify(graphics_only=True)).pack(side="right")
        self.lbl_pack_state = tk.Label(top, text="Comprobando los mods…", font=(F_UI, 10, "bold"),
                                       fg=PAL["muted"], bg=PAL["panel"])
        self.lbl_pack_state.pack(side="left")
        self.pack_progress = ttk.Progressbar(page, maximum=max(len(self._mod_groups), 1))
        self.pack_progress.pack(fill="x", pady=(6, 8))
        self.btn_advanced = tk.Button(page, text="▸ Opciones avanzadas", anchor="w",
                                      font=(F_UI, 10, "bold"), fg=PAL["primary"], bg=PAL["panel"],
                                      activeforeground=PAL["accent"], activebackground=PAL["panel"],
                                      cursor="hand2", bd=0, command=self._toggle_advanced)
        self.btn_advanced.pack(fill="x")
        self.advanced_frame = tk.Frame(page, bg=PAL["panel"])
        action_row = tk.Frame(self.advanced_frame, bg=PAL["panel"])
        action_row.pack(fill="x", pady=3)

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

        tk.Button(action_row, text="DESINSTALAR MODS", font=(F_UI, 8, "bold"),
                  fg=PAL["error"], bg=PAL["bg"], activeforeground=PAL["bg"],
                  activebackground=PAL["error"], bd=0, cursor="hand2", padx=6, pady=3,
                  command=self._cmd_uninstall_mods).pack(side="right")
        buttons = tk.Frame(self.advanced_frame, bg=PAL["panel"])
        buttons.pack(fill="x", pady=(0, 3))
        self.lbl_archives = tk.Label(buttons, text="", font=(F_UI, 8),
                                     fg=PAL["muted"], bg=PAL["panel"])
        self.lbl_archives.pack(side="left")
        self.btn_install_mods = tk.Button(
            buttons, text="  INSTALAR  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["primary"],
            activeforeground=PAL["bg"], activebackground=PAL["accent"],
            bd=0, cursor="hand2", padx=10, pady=4,
            command=self._cmd_install_mods_only,
        )
        self.btn_install_mods.pack(side="right")

        self.btn_download_install = tk.Button(
            buttons, text="  DESCARGAR  ",
            font=(F_UI, 9, "bold"), fg=PAL["bg"], bg=PAL["accent"],
            activeforeground=PAL["bg"], activebackground=PAL["warning"],
            bd=0, cursor="hand2", padx=10, pady=4,
            command=self._cmd_download_and_install,
        )
        self.btn_download_install.pack(side="right", padx=(0, 6))

        self.mod_search = tk.StringVar()
        self.search_row = search_row = tk.Frame(page, bg=PAL["panel"])
        search_row.pack(fill="x", pady=4)
        tk.Label(search_row, text="Buscar mod", bg=PAL["panel"], fg=PAL["text"]).pack(side="left")
        tk.Entry(search_row, textvariable=self.mod_search, bg=PAL["bg"], fg=PAL["text"],
                 insertbackground=PAL["text"], font=(F_UI, 10), relief="flat").pack(
                     side="left", fill="x", expand=True, padx=(8, 0), ipady=3)
        self.mod_search.trace_add("write", lambda *_: self._populate_mod_checkboxes())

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
        self.root.bind("<MouseWheel>", self._scroll_pack, add="+")
        self._populate_mod_checkboxes()

    def _scroll_pack(self, event: tk.Event) -> None:
        if self._current_page == "pack":
            self._pack_canvas.yview_scroll(-(event.delta // 120), "units")

    def _toggle_advanced(self) -> None:
        self._advanced = not self._advanced
        if self._advanced:
            self.advanced_frame.pack(fill="x", before=self.search_row)
        else:
            self.advanced_frame.pack_forget()
        self.btn_advanced.configure(text=("▾" if self._advanced else "▸") + " Opciones avanzadas")
        self._populate_mod_checkboxes()

    def _populate_mod_checkboxes(self) -> None:
        self._mod_checks.clear()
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
        ROW_ODD = PAL["panel"]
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

        if not row_idx:
            tk.Label(self.mod_list_inner, text="No hay mods que coincidan con la búsqueda.",
                     fg=PAL["muted"], bg=PAL["bg"], font=(F_UI, 9)).pack(pady=12)
        self._update_selected_count()
        self._paint_pack_state()

    def _render_mod_row(self, mod_id: int, info, sources: list, row_bg: str) -> None:
        row = tk.Frame(self.mod_list_inner, bg=row_bg, padx=6, pady=2)
        row.pack(fill="x")

        mark = self._mod_checks[mod_id] = tk.Label(row, width=2, font=(F_UI, 10, "bold"), bg=row_bg)
        mark.pack(side="left", anchor="n")
        if self._advanced:
            tk.Checkbutton(row, variable=self._mod_vars[mod_id], bg=row_bg,
                           activebackground=row_bg, selectcolor=PAL["bg"], fg=PAL["primary"],
                           bd=0, highlightthickness=0, command=self._update_selected_count
                           ).pack(side="left", anchor="n")
            links = tk.Frame(row, bg=row_bg)
            links.pack(side="right", anchor="n")
            for i, src in enumerate(sources, 1):
                name = "Nexus" if len(sources) == 1 else f"Nexus {i}/{len(sources)}"
                tk.Button(links, text=f"{name} · {src.archive_size / 1048576:.0f} MB",
                          font=(F_UI, 8, "underline"), fg=PAL["primary"], bg=row_bg,
                          bd=0, cursor="hand2", command=lambda u=src.nexus_url: self._open_url(u)
                          ).pack(anchor="e")
        text = tk.Frame(row, bg=row_bg)
        text.pack(side="left", fill="x", expand=True, padx=4)
        for label, font, color in [(info.name, (F_UI, 9, "bold"), PAL["text"]),
                                   (info.description, (F_UI, 8), PAL["muted"])]:
            tk.Label(text, text=label, font=font, fg=color, bg=row_bg, anchor="w",
                     wraplength=275 if self._advanced else 390, justify="left").pack(anchor="w")

    def _build_page_guide(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["guide"] = page
        text = tk.Text(page, wrap="word", bg=PAL["panel"], fg=PAL["text"],
                       font=(F_UI, 10), padx=4, pady=4, spacing2=2, bd=0,
                       highlightthickness=0, cursor="arrow", width=1, height=1)
        scroll = tk.Scrollbar(page, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.tag_configure("title", font=(F_TITLE, 14, "bold"), foreground=PAL["accent"],
                           spacing1=6, spacing3=5)
        sections = [
            ("1. Qué hay en cada pestaña",
             "INICIO te dice qué tienes instalado y te deja jugar.\n"
             "TOGETHER reúne los componentes del multijugador.\n"
             "MODS GRÁFICOS muestra los mods del mundo de Skyrim. Usa el buscador para "
             "encontrar uno. En Opciones avanzadas puedes elegirlos, descargarlos, "
             "instalarlos desde tu PC o desinstalar los gráficos.\n"
             "CUERPOS cambia el aspecto de los personajes adultos y sus físicas.\n"
             "GUÍA es la ayuda que estás leyendo."),
            ("2. Tu primera partida",
             "Cierra Skyrim. Si INICIO no lo encuentra, pulsa Buscar Skyrim y elige la "
             "carpeta donde está SkyrimSE.exe.\n"
             "Revisa TOGETHER y elige tus opciones en CUERPOS. Vuelve a INICIO y pulsa "
             "INSTALAR TODO. Primero se instala Together y después el resto. Si ya tienes "
             "Together, usa COMPLETAR INSTALACIÓN para añadir lo que falte.\n"
             "Pulsa JUGAR cuando Together esté listo. Los gráficos y los cuerpos son opcionales."),
            ("3. Descargar desde Nexus",
             "Basta con una cuenta gratuita de Nexus Mods. El launcher busca primero qué "
             "tienes instalado y qué archivos ya has descargado. Si falta alguno, te pedirá "
             "permiso para abrir Nexus.\n"
             "Si aparece un captcha, pulsa PAUSAR. Inicia sesión o resuelve el captcha en el navegador. "
             "Vuelve al launcher y pulsa CONTINUAR cuando aparezca. En modo manual pulsa "
             "«Slow Download» en Nexus y guarda el archivo en la carpeta indicada. "
             "Si cancelas, al volver a empezar se aprovechan las descargas completas."),
            ("4. Actualizar el launcher",
             "Cuando veas «Nueva versión», espera a que termine la tarea en curso y pulsa "
             "ACTUALIZAR AHORA. Deja que el launcher se reinicie. Al volver a INICIO verás "
             "qué sigue instalado aunque hayas vaciado Descargas."),
            ("5. Cuerpos, ropa y físicas",
             "Todos usamos el mismo estilo de cuerpos: «Muy variado». CBPC añade las físicas.\n"
             "La primera casilla quita la ropa interior a las mujeres adultas. La segunda "
             "hace lo mismo con los hombres adultos mediante TNG. La tercera usa RaceMenu "
             "y OBody para dar cuerpos distintos a los NPC adultos. Los niños nunca cambian.\n"
             "Revisa la línea Pendiente y pulsa APLICAR CAMBIOS. Si se abre BodySlide, "
             "deja que termine. Para quitar una opción, desmárcala y vuelve a aplicar.\n"
             "Antes de activar OBody se copian tus últimas partidas y Plugins.txt en "
             "«.skyrim-pack-launcher\\copias» dentro de Skyrim. Si desactivas OBody, una "
             "partida guardada con él puede conservar restos del mod."),
            ("6. Comprobar y reparar",
             "Al abrir el launcher se comprueba el tamaño de los archivos. Para revisar su "
             "contenido, pulsa Comprobar instalación en INICIO. Si solo quieres revisar el "
             "pack gráfico, pulsa COMPROBAR GRÁFICOS. Si hay archivos dañados, acepta la "
             "reparación. Para los cuerpos, revisa lo pendiente en CUERPOS."),
            ("7. Si algo falla",
             "Cierra Skyrim y Together antes de instalar. Windows Defender puede tardar en "
             "revisar archivos grandes. Mira el progreso en la barra inferior.\n"
             "Para consultar el registro, pega esta ruta en el Explorador de archivos:\n"
             r"%USERPROFILE%\.skyrim_together_launcher\launcher.log"),
            ("8. Qué no hace el launcher",
             "El pack gráfico no añade plugins ESP, ESM, ESL ni DLL. Las excepciones son "
             "las físicas CBPC y las opciones de TNG y RaceMenu con OBody y SkyUI.\n"
             "No modifica Creation Club, tus partidas ni el servidor. Solo hace la copia "
             "indicada antes de activar OBody. Tampoco cambia los INI del juego, instala "
             "ENB, reinstala Skyrim ni sustituye al instalador de Skyrim Together.\n"
             "No redistribuye archivos de Nexus. Cada descarga pasa por tu cuenta."),
        ]
        for heading, paragraph in sections:
            text.insert("end", heading + "\n", "title")
            text.insert("end", paragraph + "\n\n")
        text.configure(state="disabled")

    # -- Cuerpos y físicas --

    def _style_name(self, key: str) -> str:
        return "Normal" if key == bodies.DEFAULT_STYLE else self.recipe.styles.get(
            key, {}).get("label", "Desconocido")

    def _build_page_bodies(self) -> None:
        page = tk.Frame(self.pages_box, bg=PAL["panel"])
        self._pages["bodies"] = page
        if not (self.recipe and self.men and self.obody):
            tk.Label(page, text="No se han podido cargar los datos de cuerpos.",
                     fg=PAL["error"], bg=PAL["panel"]).pack()
            return
        tk.Label(page, text="Cuerpos y físicas", font=(F_TITLE, 18, "bold"),
                 fg=PAL["text"], bg=PAL["panel"]).pack(anchor="w")
        self.lbl_bodies = tk.Label(page, font=(F_UI, 10, "bold"), bg=PAL["panel"])
        self.lbl_bodies.pack(anchor="w", pady=(5, 0))
        self.lbl_cbpc = tk.Label(page, font=(F_UI, 9), bg=PAL["panel"])
        self.lbl_cbpc.pack(anchor="w", pady=(0, 8))
        box = tk.Frame(page, bg=PAL["bg"], padx=10, pady=8,
                       highlightbackground=PAL["border"], highlightthickness=1)
        box.pack(fill="x")
        tk.Label(box, text=f"Estilo de cuerpos: «{self._style_name(self.recipe.group_style)}», "
                 "el mismo para todos.", font=(F_UI, 10),
                 fg=PAL["primary"], bg=PAL["bg"]).pack(anchor="w", pady=(0, 6))
        self.var_style = tk.StringVar(value=self._load_style_pref())
        self.var_nude, self.var_men, self.var_obody = (tk.BooleanVar() for _ in range(3))
        common = dict(font=(F_UI, 10), fg=PAL["text"], bg=PAL["bg"],
                      selectcolor=PAL["panel"], activeforeground=PAL["primary"],
                      activebackground=PAL["bg"], bd=0, highlightthickness=0,
                      cursor="hand2", command=self._stage_bodies)
        for var, name in ((self.var_nude, "Mujeres sin ropa interior"),
                          (self.var_men, "Hombres sin ropa interior (TNG)"),
                          (self.var_obody, "Cuerpos distintos en cada NPC (RaceMenu + OBody)")):
            tk.Checkbutton(box, text=name, variable=var, **common).pack(anchor="w", pady=2)
        tk.Label(box, text="Solo para adultos. Los niños nunca cambian.",
                 fg=PAL["muted"], bg=PAL["bg"], font=(F_UI, 9)).pack(anchor="w", pady=(4, 0))
        self.btn_bodies = tk.Button(
            page, font=(F_UI, 11, "bold"), fg=PAL["bg"], bg=PAL["accent"],
            activeforeground=PAL["bg"], activebackground=PAL["success"],
            bd=0, cursor="hand2", pady=7, command=self._cmd_bodies)
        self.btn_bodies.pack(side="bottom", fill="x", pady=(6, 0))
        self.lbl_pending = tk.Label(page, font=(F_UI, 9), fg=PAL["warning"],
                                    bg=PAL["panel"], wraplength=420, justify="left")
        self.lbl_pending.pack(anchor="w", pady=(8, 0))
        self._body_snapshot = BodyStatus("no", None, False, False, "no", "no")
        if not self.game_info:
            self._refresh_bodies_box(self._body_snapshot)
        else:
            self.lbl_bodies.configure(text="Comprobando los cuerpos…", fg=PAL["primary"])
            self.btn_bodies.configure(text="APLICAR CAMBIOS", state="disabled")

    def _body_choice(self) -> BodyChoice:
        return BodyChoice(self.var_style.get(), self.var_nude.get(),
                          self.var_men.get(), self.var_obody.get())

    def _body_status(self) -> BodyStatus:
        state = self._bodies_state()[0]
        data = self.game_info.data_dir if self.game_info else None
        cbpc = CBPC
        missing_files = False
        if state == "ok":
            optional = self.full_manifest.optional_sources()
            if optional:
                missing_files = bool(pending_sources(
                    self.full_manifest.subset(optional), data,
                    ignored_paths=self._layer_paths().union(self.recipe.files)))
        return BodyStatus(state, bodies.installed_style(data) if state == "ok" else None,
                          self._check_component(cbpc),
                          bool(data and bodies.is_nude(self.recipe, data)),
                          self._men_state(), self._obody_state(), missing_files)

    def _body_changes(self, status: BodyStatus, choice: BodyChoice) -> list[str]:
        changes = []
        if status.state != "ok" or status.missing_files:
            changes.append("instalar cuerpos y ropa" if status.state == "no" else "reparar cuerpos y ropa")
        if status.style != choice.style:
            changes.append(f"poner «{self._style_name(choice.style)}»")
        if not status.physics:
            changes.append("instalar CBPC")
        if status.nude != choice.nude:
            changes.append(("quitar" if choice.nude else "poner") + " la ropa interior de mujer")
        for name, state, want in (("TNG", status.men, choice.men),
                                  ("RaceMenu y OBody", status.obody, choice.obody)):
            if state != ("ok" if want else "no"):
                changes.append(("quitar " if not want else
                                "reparar " if state == "parcial" else "poner ") + name)
        return changes

    def _stage_bodies(self) -> None:
        """Las casillas solo modifican la vista. Se aplican al confirmar."""
        self._bodies_staged = True
        self._render_bodies()
        self._build_status_display()

    def _render_bodies(self) -> None:
        changes = self._body_changes(self._body_snapshot, self._body_choice())
        if not changes:
            self._bodies_staged = False
        self.lbl_pending.configure(text="Pendiente: " + ", ".join(changes) if changes
                                   else "Sin cambios pendientes.",
                                   fg=PAL["warning"] if changes else PAL["muted"])
        self.btn_bodies.configure(text="APLICAR CAMBIOS" if changes else "REINSTALAR CUERPOS")

    def _refresh_bodies_box(self, status: BodyStatus | None = None) -> None:
        if not hasattr(self, "btn_bodies"):
            return
        s = self._body_snapshot = status or self._body_status()
        if not getattr(self, "_bodies_staged", False) and self._wanted_nude is None:
            self.var_nude.set(s.nude if s.state == "ok" else bool(self._load_nude_pref()))
            if s.state == "ok" and self._load_nude_pref() not in (None, s.nude):
                self._save_body_prefs(nude=s.nude)
            if hasattr(self, "var_style"):
                self.var_style.set(self._load_style_pref())
                self.var_men.set(s.men != "no")
                self.var_obody.set(s.obody != "no")
        color = PAL["warning"]
        if self._wanted_nude is not None:
            text = "Cambio de ropa interior sin aplicar."
        elif s.state == "ok" and s.physics and not s.missing_files:
            text = f"✔ Cuerpos, ropa y físicas: instalados («{self._style_name(s.style)}»)"
            color = PAL["success"]
        elif s.state == "no":
            text = "○ Cuerpos y ropa sin instalar"
            color = PAL["muted"]
        else:
            text = "! Cuerpos, ropa y físicas: instalación incompleta"
        self.lbl_bodies.configure(text=text, fg=color)
        if hasattr(self, "lbl_pending"):
            self.lbl_cbpc.configure(text="✔ Físicas CBPC instaladas" if s.physics else "○ Faltan las físicas CBPC",
                                    fg=PAL["success"] if s.physics else PAL["muted"])
            self._render_bodies()
            self.btn_bodies.configure(state="normal")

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
        """Desde la 2.0 hay un solo estilo para todos: el de la receta (Muy variado)."""
        return self.recipe.group_style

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
                f"con el estilo «{label}». Después el cambio será inmediato.\n\n"
                "¿Lo hago ahora?",
                parent=self.root,
            ):
                self._wanted_nude = nude    # se guarda cuando este puesto de verdad
                self._refresh_bodies_box()
                self._cmd_bodies()
            else:
                self.var_nude.set(not nude)
            return

        if not self._run_job("cambiar el cuerpo de mujer", self._do_nude, nude):
            self.var_nude.set(not nude)

    def _do_nude(self, nude: bool) -> None:
        self._require_closed()
        self.journal = bodies.set_nude(self.recipe, self.game_info.data_dir, nude)
        self._save_body_prefs(nude=nude)

    # -- Hombres sin ropa interior (capa aparte) --

    men: men.MenRecipe | None = None
    _MEN_NEEDS = "textures\\actors\\character\\male\\malehead.dds"   # la cara, del pack

    def _body_manifest(self, choice: BodyChoice | None = None) -> PackManifest:
        """Cuerpos, ropa y físicas; con TNG, también la piel de la que depende."""
        sources = list(self.full_manifest.optional_sources())
        if choice and choice.men:
            face = next((a for a in self.full_manifest.assets
                         if a.data_path.lower() == self._MEN_NEEDS), None)
            src = face and self.full_manifest.source_for(*face.source_key)
            if src and src not in sources:
                sources.append(src)
        return self.full_manifest.subset(sources)

    def _men_state(self) -> str:
        if not self.men or not self.game_info:
            return "no"
        return men.state(self.men, self.game_info.data_dir)

    def _men_missing(self) -> str | None:
        """Lo que hay que instalar antes, o None."""
        if not self._is_together_ready():
            return "Together (pestaña TOGETHER)"
        if self._bodies_state()[0] != "ok":
            return "los cuerpos (APLICAR CAMBIOS en CUERPOS)"
        face = next((a for a in self.manifest.assets
                     if a.data_path.lower() == self._MEN_NEEDS), None)
        try:
            ok = face is None or (
                self.game_info.data_dir / self._MEN_NEEDS).stat().st_size == face.size_bytes
        except OSError:
            ok = False
        return None if ok else "el mod «Tempered Skins for Males» (pestaña MODS GRÁFICOS)"

    def _men_progress(self, c: int, t: int, text: str) -> None:
        self._set_progress(c, t, text, phase="Hombres sin ropa interior", count=f"{c}%")

    def _do_men(self, on: bool, archives: dict | None = None) -> None:
        data = self.game_info.data_dir
        self._require_closed()
        if archives is not None:
            men.build(self.men, self.recipe, archives, self.game_info.game_dir,
                      self._men_progress)
        self._require_closed()
        if on:
            men.install(self.men, data, bodies.installed_style(data) or "",
                        self._men_progress)
            left: list[str] = []
        else:
            left = men.remove(self.men, data)
        if left:
            raise RuntimeError(f"No se han quitado {len(left)} archivos que cambió otro programa.")

    # -- RaceMenu y OBody (capa aparte) --

    obody: obody.ObodyRecipe | None = None

    def _obody_state(self) -> str:
        if not self.obody or not self.game_info:
            return "no"
        return obody.state(self.obody, self.game_info.data_dir)

    def _obody_progress(self, c: int, t: int, text: str) -> None:
        self._set_progress(c, t, text, phase="RaceMenu y OBody", count=f"{c}%")

    def _do_obody(self, on: bool, archives: dict | None = None) -> None:
        data = self.game_info.data_dir
        self._require_closed()
        if archives is not None:
            obody.build(self.obody, archives, self.game_info.game_dir, self._obody_progress)
        self._require_closed()
        if on:
            obody.install(self.obody, data, self._obody_progress)
            left: list[str] = []
        else:
            left = obody.remove(self.obody, data)
        if left:
            raise RuntimeError(f"No se han quitado {len(left)} archivos que cambió otro programa.")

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
        if not self._check_ready() or self._job:
            return
        choice = self._body_choice()
        reinstall = not self._body_changes(self._body_snapshot, choice)
        self._run_job("aplicar cambios de cuerpos", self._apply_bodies, choice, reinstall)

    def _apply_bodies(self, choice: BodyChoice, reinstall: bool = False) -> None:
        self._require_closed()
        self._install_body_base(choice, reinstall)
        self._apply_body_options(choice)
        self._toast("✔ Cambios aplicados. Los verás al abrir el juego.")

    def _install_body_base(self, choice: BodyChoice, reinstall: bool = False) -> None:
        optional = self._body_manifest(choice)
        pending = self._pending_selection(optional, choice=choice)
        if not pending.sources and not reinstall:
            return
        if not self._game_runtime_folder():
            raise RuntimeError("Instala Together en la pestaña TOGETHER. Las físicas necesitan SKSE.")
        # Una reinstalación explícita reutiliza archivos locales. Nunca pide a
        # Nexus que vuelva a descargar un conjunto que ya está bien instalado.
        local = not pending.sources
        if local:
            pending = self._pending_selection(optional, choice=choice, regenerate=True)
        found = self._get_archives(pending, local_only=local)
        if self._split_complete(pending, found)[1]:
            if local:
                raise CancelledError("Todo está instalado. No necesitas descargar nada.")
            raise RuntimeError("Faltan descargas de cuerpos. Pulsa APLICAR CAMBIOS para reintentarlo.")
        self._install_selection(pending, found, style=choice.style)
        if self._pending_selection(optional, choice=choice).sources:
            raise RuntimeError("La instalación de cuerpos ha quedado incompleta. Revisa CUERPOS.")
        self._save_body_prefs(style=choice.style)

    def _apply_body_options(self, choice: BodyChoice) -> None:
        data = self.game_info.data_dir
        if self._obody_state() != "no" and not choice.obody:
            self._do_obody(False)
        if self._men_state() != "no" and not choice.men:
            self._do_men(False)
        if bodies.is_nude(self.recipe, data) != choice.nude:
            self._do_nude(choice.nude)
        if choice.men and self._men_state() != "ok":
            if missing := self._men_missing():
                raise RuntimeError(f"Para activar TNG, instala primero {missing}.")
            archives = None
            if not men.has_cache(self.men, choice.style):
                tool = self.full_manifest.source_for(*self.men.bodyslide_source)
                archives = self._layer_archives([*self.men.sources, tool])
            self._do_men(True, archives)
        if choice.obody and self._obody_state() != "ok":
            if not self._is_together_ready() or self._bodies_state()[0] != "ok":
                raise RuntimeError("Para activar OBody, instala primero Together y los cuerpos.")
            if not self._ask("RaceMenu y OBody",
                             "Se guardará una copia de tus últimas partidas. Si desactivas OBody "
                             "después de jugar, la partida puede conservar restos del mod.\n\n"
                             "¿Activar RaceMenu y OBody para los NPC adultos?"):
                raise CancelledError()
            archives = None if obody.upgrade_cache(self.obody) else self._layer_archives(self.obody.sources)
            self._do_obody(True, archives)
        if self._body_changes(self._body_status(), choice):
            raise RuntimeError("Quedan cambios sin aplicar. Revisa la pestaña CUERPOS.")
        self._save_body_prefs(style=choice.style, nude=choice.nude)

    def _layer_archives(self, sources) -> dict:
        selection = self.full_manifest.subset(list(sources))
        found = self._get_archives(selection)
        if self._split_complete(selection, found)[1]:
            raise RuntimeError("Faltan descargas. Pulsa APLICAR CAMBIOS para reintentarlo.")
        return found

    def _update_selected_count(self) -> None:
        n = sum(1 for v in self._mod_vars.values() if v.get())
        total = len(self._mod_vars)
        self.lbl_selected.configure(text=f"{n}/{total} seleccionados")
        self._build_status_display()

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

    def _pending_selection(self, selection: PackManifest, *, choice: BodyChoice | None = None,
                           regenerate: bool = False) -> PackManifest:
        """Comprueba Data antes de buscar archivos. Las capas tienen sus propias recetas."""
        data = self.game_info.data_dir
        layers = self._layer_paths()
        base = selection.core()
        needed = pending_sources(self._keep_bodies(base, quick=True), data,
                                 ignored_paths=layers,
                                 required=getattr(self, "_damaged_sources", ())) if base.sources else []
        optional = selection.optional_sources()
        if optional:
            required = set()
            style = choice.style if choice else self._load_style_pref()
            needs_cache = (choice and choice.nude != bodies.is_nude(self.recipe, data)
                           and not bodies.has_cache(self.recipe, style))
            if (regenerate or self._bodies_state()[0] != "ok"
                    or bodies.installed_style(data) != style or needs_cache):
                # BodySlide necesita los árboles completos, incluso si hay mallas en Data.
                required.update((t["nexus_mod_id"], t["nexus_file_id"])
                                for t in self.recipe.tool_trees)
            cbpc = CBPC
            if not self._check_component(cbpc):
                required.update((s.nexus_mod_id, s.nexus_file_id)
                                for s in optional if s.nexus_mod_id == 21224)
            needed.extend(pending_sources(selection.subset(optional), data,
                                          ignored_paths=layers.union(self.recipe.files),
                                          required=required))
        return selection.subset(needed)

    def _cmd_download_and_install(self, selection: PackManifest | None = None,
                                  *, local_only: bool = False) -> None:
        if not self._check_ready():
            return
        selection = selection or self._get_selected_manifest()
        if not selection:
            self._toast("No hay mods seleccionados.")
            return
        self._run_job("instalar mods gráficos", self._install_graphics, selection, local_only)

    def _install_graphics(self, selection: PackManifest, local_only: bool = False,
                          *, automatic: bool = False) -> None:
        self._require_closed()
        self._set_progress(0, 1, "Comprobando lo que ya tienes instalado…",
                           phase="Preparando instalación")
        pending = self._pending_selection(selection)
        if not pending.sources:
            if not automatic:
                self._toast("Todo está instalado. No necesitas descargar nada.")
            return
        found = self._get_archives(pending, local_only=local_only)
        ready, missing = self._split_complete(pending, found)
        if missing and (automatic or not ready):
            names = "\n".join(f"  · {s.label}" for s in missing[:8])
            raise RuntimeError(f"Faltan {len(missing)} descargas. Pulsa DESCARGAR en "
                               f"Opciones avanzadas para reintentarlo.\n{names}")
        if not automatic:
            count = len({s.nexus_mod_id for s in ready})
            note = f"Faltan {len(missing)} descargas. Se omitirán los mods incompletos.\n" if missing else ""
            if not self._ask("Confirmar instalación", f"{note}¿Instalar ahora {count} mods gráficos?"):
                raise CancelledError()
        self._install_selection(pending.subset(ready), found)
        self._damaged_sources.difference_update((s.nexus_mod_id, s.nexus_file_id) for s in ready)
        if not automatic:
            self._toast("✔ Mods gráficos instalados.")

    def _install_selection(self, selection: PackManifest, found: dict, *, style=None) -> None:
        """Las capas tienen que haberse repuesto antes de avanzar al siguiente paso."""
        self._require_closed()
        self._cancelled = False
        installed = False

        def install() -> None:
            nonlocal installed
            installed = self._do_install(selection, found, style=style)

        self._with_layers(install)
        if not installed:
            raise CancelledError("Se ha detenido la instalación.")

    def _with_layers(self, fn: Callable, *args: object) -> None:
        self._require_closed()
        layers = self._layers()
        self._layered(True, fn, *args)
        if any(state() != "ok" for _, state, _, _ in layers):
            self._bodies_staged = True
            raise RuntimeError("No se han podido restaurar todas las capas. Revisa CUERPOS.")

    def _on_ui(self, fn: Callable, *args, **kwargs):
        """Un trabajador puede esperar una respuesta sin bloquear el hilo de tkinter."""
        result = Future()

        def call() -> None:
            try:
                result.set_result(fn(*args, **kwargs))
            except Exception as error:
                result.set_exception(error)

        self.root.after(0, call)
        return result.result()

    def _ask(self, title: str, message: str) -> bool:
        return self._on_ui(messagebox.askyesno, title, message, parent=self.root)

    @staticmethod
    def _require_closed() -> None:
        if is_game_process_running():
            raise GameRunningError("Cierra Skyrim y Together antes de continuar.")

    def _get_archives(self, selection: PackManifest, *, local_only: bool = False) -> dict:
        """Busca solo lo pendiente. La tarea sigue reservada hasta que termine Nexus."""
        folders = self._search_folders()
        checked = 0

        def progress(_, count):
            nonlocal checked
            checked += 1
            total = count * len(folders)
            self._set_progress(checked, total, f"Verificando archivo {checked} de {total}…",
                               phase="Buscando descargas previas")

        self._unverified_archives = set()
        found = scan_multiple_folders(folders, selection, progress_cb=progress,
                                      unverified=self._unverified_archives)
        missing = self._split_complete(selection, found)[1]
        if missing and not local_only:
            self._start_download_queue(missing, found)
        self.archives.update(found)
        return found

    def _start_download_queue(self, missing: list, found: dict) -> None:
        total_mb = sum(s.archive_size for s in missing) / 1024 / 1024
        names = "\n".join(f"  · {s.label}" for s in missing[:6])
        extra = f"\n  … y {len(missing) - 6} más" if len(missing) > 6 else ""
        if not self._ask(
            "Descargar desde Nexus",
            f"Faltan {len(missing)} archivos ({total_mb:.0f} MB):\n{names}{extra}\n\n"
            "El launcher abrirá Nexus. Usa tu cuenta gratuita e inicia sesión si te lo pide. "
            "Si aparece un captcha, resuélvelo en el navegador.\n\n"
            f"Carpeta de descargas: {self.downloads_path}\n\n¿Comenzar la descarga?",
        ):
            raise CancelledError()
        tracker = DownloadTracker(Path.home() / ".skyrim_together_downloads.json")
        done = threading.Event()

        def ready(src, path):
            found[(src.nexus_mod_id, src.nexus_file_id)] = path
            log.info("Descargado: %s", src.label)

        queue = NexusDownloadQueue(
            sources=missing, download_folder=self.downloads_path, tracker=tracker,
            on_progress=self._on_download_progress, on_file_ready=ready,
            on_done=lambda *_: done.set(), on_login_needed=self._ask_nexus_login,
            extra_watch_folders=self._search_folders(),
        )
        self._download_queue = queue
        self._on_ui(self._show_download_controls, True)
        try:
            queue.start()
            while not done.wait(1):
                # Si el navegador falla antes de on_done no dejes la tarea colgada.
                if queue._thread and not queue._thread.is_alive() and not done.is_set():
                    raise RuntimeError("La cola de Nexus se ha interrumpido.")
            if queue.state.name == "CANCELLED" or queue._cancelled:
                raise CancelledError("Descarga cancelada.")
        finally:
            self._download_queue = None
            self._on_ui(self._show_download_controls, False)
        for src in missing:
            key = (src.nexus_mod_id, src.nexus_file_id)
            if key not in found:
                path = tracker.verified_path(src) if not src.optional else None
                for folder in self._search_folders():
                    if path:
                        break
                    path = watch_download_folder(folder, src, accept_by_name=True)
                if path:
                    found[key] = path

    def _show_download_controls(self, show: bool) -> None:
        if show:
            self.btn_cancel_download.pack(side="right", padx=10)
            self.btn_pause_download.configure(text="PAUSAR")
            self.btn_pause_download.pack(side="right")
        else:
            self.btn_cancel_download.pack_forget()
            self.btn_pause_download.pack_forget()

    def _toggle_download_pause(self) -> None:
        queue = self._download_queue
        if not queue:
            return
        if self.btn_pause_download.cget("text") == "PAUSAR":
            queue.pause()
            self.btn_pause_download.configure(text="CONTINUAR")
        else:
            queue.resume()
            self.btn_pause_download.configure(text="PAUSAR")

    def _ask_nexus_login(self) -> bool:
        def prompt() -> bool:
            dialog = tk.Toplevel(self.root)
            dialog.title("Descarga en pausa")
            dialog.transient(self.root)
            dialog.configure(bg=PAL["panel"])
            accepted = tk.BooleanVar(value=False)
            tk.Label(dialog, text="Inicia sesión en Nexus y resuelve el captcha si aparece.\n"
                     "Después vuelve aquí y pulsa CONTINUAR.", justify="left",
                     bg=PAL["panel"], fg=PAL["text"], font=(F_UI, 10)).pack(padx=18, pady=14)
            tk.Button(dialog, text="CONTINUAR", bg=PAL["accent"], fg=PAL["bg"],
                      command=lambda: (accepted.set(True), dialog.destroy())).pack(pady=(0, 12))
            dialog.grab_set()
            self.root.wait_window(dialog)
            return accepted.get()
        answer = self._on_ui(prompt)
        if not answer:
            self._download_queue.cancel()
        return answer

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

    def _split_complete(self, selection, found: dict) -> tuple[list, list]:
        """(archivos de mods completos, archivos que faltan). Un mod con dos archivos
        o el conjunto de cuerpos no se instala a medias."""
        def group(s) -> object:
            return "cuerpos" if s.optional else s.nexus_mod_id
        missing = [s for s in selection.sources
                   if (s.nexus_mod_id, s.nexus_file_id) not in found]
        broken = {group(s) for s in missing}
        return [s for s in selection.sources if group(s) not in broken], missing

    def _cmd_install_mods_only(self) -> None:
        """Mismo filtro de Data, sin abrir Nexus."""
        self._cmd_download_and_install(local_only=True)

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
        """El barrido por tamaño se ejecuta fuera de tkinter y descarta lecturas antiguas."""
        token = self._scan_token = object()
        self._scan_error = False
        self._missing_mods = None
        self._paint_pack_state()
        self._build_status_display()

        def scan() -> None:
            status = None
            try:
                status = self._body_status() if self.recipe else None
                pending = self._pending_selection(self.manifest)
                missing = {s.nexus_mod_id for s in pending.sources}
            except Exception:
                log.exception("No se pudo comprobar el pack")
                missing = None
            self.root.after(0, finish, missing, status)

        def finish(missing, status=None) -> None:
            if token is not self._scan_token or self._job:
                return
            if status is not None:
                self._refresh_bodies_box(status)
            self._missing_mods = missing
            self._scan_error = missing is None
            self._paint_pack_state()
            self._build_status_display()
            if missing is None:
                self.lbl_pack_state.configure(text="No se pudo comprobar", fg=PAL["error"])

        if self.game_info and self.manifest:
            self._run_threaded(scan)
        else:
            finish(set(self._mod_groups))

    def _paint_pack_state(self) -> None:
        missing = self._missing_mods
        total = len(self._mod_groups)
        count = total - len(missing) if missing is not None else 0
        self.pack_progress.configure(value=count)
        if missing is None:
            self.lbl_pack_state.configure(text="Comprobando los mods…", fg=PAL["muted"])
        else:
            mark, color = ("✔", "success") if count == total and total else ("!", "warning")
            self.lbl_pack_state.configure(text=f"{mark} {count} de {total} mods instalados",
                                          fg=PAL[color])
        for mid, label in self._mod_checks.items():
            ok = missing is not None and mid not in missing
            label.configure(text="✔" if ok else "○", fg=PAL["success" if ok else "muted"])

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
            1272, 712, anchor="se", window=mf, width=180, height=40
        )

        self.btn_mute = tk.Label(
            mf, text="\u2715" if self._music_muted else "\u266B", font=(F_UI, 14),
            fg=PAL["muted"] if self._music_muted else PAL["primary"],
            bg=PAL["bg"], cursor="hand2",
        )
        self.btn_mute.pack(side="left", padx=(6, 2))
        self.btn_mute.bind("<Button-1>", lambda _: self._toggle_mute())

        self.vol_scale = tk.Scale(
            mf, from_=0, to=100, orient="horizontal",
            showvalue=False, sliderlength=18, width=14, length=120,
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
        self.btn_pause_download = tk.Button(
            top_row, text="PAUSAR", bg=PAL["bg"], fg=PAL["primary"],
            font=(F_UI, 8, "bold"), bd=0, cursor="hand2", command=self._toggle_download_pause)
        self.btn_cancel_download = tk.Button(
            top_row, text="CANCELAR DESCARGA", bg=PAL["bg"], fg=PAL["warning"],
            font=(F_UI, 8, "bold"), bd=0, cursor="hand2",
            command=lambda: self._download_queue and self._download_queue.cancel())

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
        self.pack_progress.configure(style="SW.Horizontal.TProgressbar")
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
        if getattr(self, "_step_label", ""):
            phase = self._step_label
            count = f"{min(100, value * 100 // max(maximum, 1))} %"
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
        if getattr(self, "_step_label", ""):
            return
        self._prog = None

        def _do() -> None:
            if self._prog:
                return
            self.progress["value"] = 0
            if time.monotonic() >= self._toast_until:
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
        if self._job:
            return  # _layered puede haber quitado capas temporalmente.
        self.together_exe = find_together_exe(self.game_info.game_dir) if self.game_info else None
        self._refresh_together_list()
        self._refresh_pack_state()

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
        self._toast_until = 0.0

        def finish() -> None:
            self._job = None
            self._reset_progress()
            self._refresh_status()

        def work() -> None:
            try:
                fn(*args)
            except CancelledError as error:
                self._toast(str(error) or "Operación cancelada.")
            except Exception as error:
                log.exception("Error al %s", name)
                self.root.after(0, lambda msg=str(error): messagebox.showwarning(
                    "Instalación", msg, parent=self.root))
            finally:
                self.root.after(0, finish)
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
        previous = self.game_info
        self._auto_detect()
        if previous != self.game_info:
            self._damaged_sources.clear()
        self._detect_pack()
        self._refresh_status()

    def _cmd_install_all(self) -> None:
        if self._job:
            self._toast(f"Espera a que termine la tarea de {self._job}.")
            return
        if not self.game_info:
            self._cmd_select_game()
            if not self.game_info:
                return
        if not self._check_ready():
            return
        if getattr(self, "_missing_mods", ()) is None and not self._scan_error:
            self._refresh_bodies_box()
        if not hasattr(self, "var_style"):
            self._toast("No se han podido cargar los datos de cuerpos.")
            return
        if is_game_process_running():
            messagebox.showwarning("Juego abierto", "Cierra Skyrim y Together antes de continuar.",
                                   parent=self.root)
            return
        if not self._is_together_ready() or not self._has_but_better():
            note = ("Si tenías But Better y ha desaparecido, revisa antes el historial del antivirus.\n\n"
                    if self._is_together_ready() else "")
            if not messagebox.askyesno(
                "Instalar Together", f"{note}Se instalarán los componentes que faltan en "
                f"{self.game_info.game_dir}. Después se aplicará tu selección de gráficos y cuerpos."
                "\n\n¿Continuar?", parent=self.root,
            ):
                return
        self._run_job("completar la instalación", self._do_install_all,
                      self._body_choice(), self._get_selected_manifest())

    def _install_together_step(self) -> None:
        if not self._is_together_ready():
            self._do_tbb_install(automatic=True)
        elif not self._has_but_better():
            self._update_but_better(self.game_info.data_dir, may_install=True)
        if not self._is_together_ready() or not self._has_but_better():
            raise RuntimeError("Together ha quedado incompleto. Revisa la pestaña TOGETHER.")

    def _do_install_all(self, choice: BodyChoice, selection: PackManifest | None) -> None:
        """Un solo trabajador reserva todas las fases, incluidas las pausas de Nexus."""
        self._require_closed()
        self._set_progress(0, 1, "Revisando los archivos de Skyrim…", phase="Preparando la instalación")
        steps = []
        if not self._is_together_ready() or not self._has_but_better():
            steps.append(("Instalando Together", self._install_together_step))
        if selection and self._pending_selection(selection).sources:
            steps.append(("Instalando mods gráficos",
                          lambda: self._install_graphics(selection, automatic=True)))
        optional = self._body_manifest(choice)
        if self._pending_selection(optional, choice=choice).sources:
            steps.append(("Instalando cuerpos, ropa y físicas", lambda: self._install_body_base(choice)))
        status = self._body_status()
        if (status.nude != choice.nude or status.men != ("ok" if choice.men else "no")
                or status.obody != ("ok" if choice.obody else "no")):
            steps.append(("Aplicando opciones de cuerpos", lambda: self._apply_body_options(choice)))
        if not steps:
            self._toast("Todo está instalado. No necesitas descargar nada.")
            return
        try:
            for i, (name, action) in enumerate(steps, 1):
                self._require_closed()
                self._step_label = f"Paso {i} de {len(steps)} · {name}…"
                self._set_progress(0, 100, name, phase=name, count="0 %")
                action()
            if selection and self._pending_selection(selection).sources:
                raise RuntimeError("Quedan mods gráficos incompletos. Pulsa COMPROBAR GRÁFICOS.")
            if self._body_changes(self._body_status(), choice):
                raise RuntimeError("Quedan cambios sin aplicar. Revisa la pestaña CUERPOS.")
            self._toast("✔ Instalación completada. Ya puedes jugar.")
        finally:
            self._step_label = ""

    def _cmd_play(self) -> None:
        if not self.game_info:
            self._cmd_select_game()
            if not self.game_info:
                return

        if not self._is_together_ready():
            missing = [
                c["name"] for c in TOGETHER_COMPONENTS
                if not c.get("optional") and not self._check_component(c)
            ]
            messagebox.showwarning(
                "Componentes faltantes",
                "Instala estos componentes antes de jugar:\n\n"
                + "\n".join(f"  - {n}" for n in missing)
                + "\n\nVe a la pestaña TOGETHER para instalarlos.",
            )
            self._show_page("together")
            return

        exe = find_together_exe(self.game_info.game_dir)

        if not exe:
            messagebox.showinfo(
                "Together no encontrado",
                "No se encontró SkyrimTogether.exe.\n\n"
                "Ve a la pestaña TOGETHER para instalarlo.",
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
        if self._job:
            return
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
            self._damaged_sources.clear()
            self._refresh_status()
        else:
            messagebox.showerror(
                "Error", "No se encontró SkyrimSE.exe en esa carpeta."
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

    def _do_install(self, selection=None, archives=None, *, style=None) -> bool:
        manifest = self.manifest if selection is None else selection
        arc = self.archives if archives is None else archives
        with_bodies = any(s.tool and s.nexus_mod_id != 21224 for s in manifest.sources)
        physics = next((s for s in manifest.sources if s.nexus_mod_id == 21224), None)
        bodies_error: str | None = None
        work: Path | None = None
        style = style or self._load_style_pref()
        if with_bodies:
            # Primero se generan: si falla, no se toca nada de los cuerpos en Skyrim
            work, bodies_error = self._build_bodies(arc, style)
            if work:
                recipe_files = self.recipe.files
                keep = [a for a in manifest.assets if a.data_path.lower() not in recipe_files]
                manifest = replace(manifest, assets=keep, asset_count=len(keep))
            else:
                raise RuntimeError(bodies_error or "No se han podido generar los cuerpos.")
        if not work:
            base = self._keep_bodies(manifest.core())
            extra = manifest.subset(manifest.optional_sources())
            keep = base.assets + [a for a in extra.assets if a.data_path.lower() not in self.recipe.files]
            manifest = replace(manifest, assets=keep, asset_count=len(keep))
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
            if work and not errors:
                self._require_closed()
                bodies_error = self._install_bodies(work, arc, style)
            elif physics and not bodies_error and not errors:
                self._require_closed()
                bodies_error = self._install_cbpc_from_archive(
                    arc[(physics.nexus_mod_id, physics.nexus_file_id)])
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
                        "Instalación parcial",
                        f"Instalado con {len(errors)} errores:\n{summary}\n\n"
                        f"Los archivos del pack deben estar en:\n{pack_dir}\n\n"
                        "Puedes buscarlos con el boton 'Abrir carpeta mods'\n"
                        "o reinstalar los que falten.",
                        parent=self.root,
                    )
                self.root.after(0, _show_partial_error)
            elif not bodies_error:
                if not self._step_label and not with_bodies and not physics:
                    self._toast("✔ Instalación completada.")
                return True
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
                "Error de instalación", msg, parent=self.root,
            ))
        finally:
            for tmp in (staging, work):
                if tmp and tmp.is_dir():
                    shutil.rmtree(str(tmp), ignore_errors=True)
            self._reset_progress()
        return False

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
        # Se conserva la ropa actual hasta el paso explícito de opciones.
        nude = bodies.is_nude(self.recipe, self.game_info.data_dir)
        self.journal, _ = bodies.install(
            self.recipe, work / "out", self.game_info.data_dir, style, self._bodies_progress,
            nude=nude)
        self._wanted_nude = None
        cbpc = CBPC
        if not self._check_component(cbpc):
            src = next(s for s in self.full_manifest.sources if s.nexus_mod_id == 21224)
            err = self._install_cbpc_from_archive(archives[(src.nexus_mod_id, src.nexus_file_id)])
            if err:
                return f"Los cuerpos están puestos, pero las físicas no:\n{err}"
        self._install_cbpc_configs()
        return None

    # -- Pack: verificar --

    def _cmd_verify(self, *, graphics_only: bool = False) -> None:
        if self._check_ready():
            self._run_job("comprobar la instalación", self._do_verify, graphics_only)

    def _do_verify(self, graphics_only: bool = False) -> None:
        self._set_progress(0, 1, "Comprobando los archivos instalados…", phase="Verificando")
        vr = verify_pack(
            self._verify_manifest(), self.game_info.data_dir,
            progress_cb=lambda c, t: self._set_progress(c, t, f"Verificando: {c}/{t}"),
        )
        bad = vr.missing + [a for a, _ in vr.corrupted]
        keys = {a.source_key for a in bad}
        self._damaged_sources = keys | {a.source_key for a, _ in vr.errors}
        log.info("VERIFY: ok=%d faltan=%d dañados=%d errores=%d",
                 len(vr.ok), len(vr.missing), len(vr.corrupted), len(vr.errors))
        if not self._on_ui(self._show_verify_report, vr, graphics_only):
            return
        self._require_closed()
        sources = [s for s in self.manifest.sources if (s.nexus_mod_id, s.nexus_file_id) in keys]
        selection = self.manifest.subset(sources)
        found = self._get_archives(selection)
        if self._split_complete(selection, found)[1]:
            raise RuntimeError("Faltan descargas para reparar los gráficos. Vuelve a intentarlo.")
        self._require_closed()
        self._with_layers(self._do_repair, vr, found, self._unverified_archives)

    def _show_verify_report(self, vr, graphics_only: bool = False) -> bool:
        lines = []
        if not graphics_only:
            missing = [c["name"] for c in TOGETHER_COMPONENTS if not self._check_component(c)]
            if not self._has_but_better():
                missing.append("But Better")
            if missing:
                lines.append("TOGETHER · Falta instalar " + ", ".join(missing) + ".")
            if hasattr(self, "var_style"):
                changes = self._body_changes(self._body_status(), self._body_choice())
                if changes:
                    lines.append("CUERPOS · Pendiente: " + ", ".join(changes) + ".")
        if vr.errors:
            lines.append(f"No se han podido leer {len(vr.errors)} archivos.")
        bad = vr.missing + [a for a, _ in vr.corrupted]
        if bad:
            mods = sorted({a.nexus_mod_id for a in bad})
            lines.append(f"Gráficos: faltan {len(vr.missing)} archivos y hay {len(vr.corrupted)} dañados.")
            lines.extend(f"  · {get_mod_info(mid).name}" for mid in mods[:10])
            if len(mods) > 10:
                lines.append(f"  … y {len(mods) - 10} más")
            lines.append("\n¿Reparar ahora? Se buscarán las descargas necesarias.")
            return messagebox.askyesno("Comprobar y reparar", "\n".join(lines), parent=self.root)
        show = messagebox.showwarning if lines else messagebox.showinfo
        lines.append(f"Gráficos: {len(vr.ok)} archivos correctos.")
        show("Resultado de la comprobación", "\n\n".join(lines), parent=self.root)
        return False

    # -- Pack: reparar --

    def _do_repair(self, vr, found: dict, unverified: set) -> None:
        staging = self.game_info.game_dir / LAUNCHER_DIR / "staging"
        try:
            repaired, errors = repair_pack(
                self.manifest, self.game_info.data_dir,
                found, staging, vr, None,   # el diario del disco: es el que esta al dia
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
        self._damaged_sources.difference_update(a.source_key for a in repaired)
        self._damaged_sources.update(a.source_key for a, _ in [*errors, *vr.errors])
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
        if not self._check_ready() or self._job:
            return
        # El diario es compartido con los cuerpos. Mantener sus rutas y la
        # piel de la que depende TNG, incluso al retirar las capas temporalmente.
        base = self._keep_bodies(self.manifest, quick=True)
        face = next((a.nexus_mod_id for a in base.assets
                     if a.data_path.lower() == self._MEN_NEEDS), None)
        keep_face = self._men_state() != "no"
        paths = {a.data_path.lower() for a in base.assets
                 if not keep_face or a.nexus_mod_id != face}
        journal = Journal.load(self.game_info.game_dir)
        if not journal or not any(e.data_path.lower() in paths for e in journal.entries):
            messagebox.showinfo("Desinstalar", "No hay mods gráficos que quitar.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Desinstalar mods gráficos",
            "Se quitarán los mods gráficos del launcher y se recuperarán los archivos anteriores. "
            "Se conservarán los cuerpos, sus opciones y las texturas que necesita TNG.\n\n"
            "¿Continuar?", parent=self.root,
        ):
            return
        self._run_job("desinstalar mods", self._with_layers, self._do_uninstall_mods, paths)

    def _do_uninstall_mods(self, paths: set[str]) -> None:
        try:
            journal = Journal.load(self.game_info.game_dir)
            if not journal:
                return
            graphics = [e for e in journal.entries if e.data_path.lower() in paths]
            result = revert_pack(
                self.game_info.data_dir, replace(journal, entries=graphics),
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
        journal.entries = [e for e in journal.entries
                           if e.data_path.lower() not in paths or e.data_path in pending]
        if journal.entries:
            journal.save()
            self.journal = journal
        else:
            journal.clear()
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
            messagebox.showinfo("Revertir", "No hay instalación registrada.")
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
            text=f"Nueva versión v{version} disponible",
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
        self._refresh_status()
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
            self._build_status_display()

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

    def _do_tbb_install(self, *, automatic: bool = False) -> None:
        """Descarga el paquete de Drive e instala todo en Skyrim."""
        game_dir = self.game_info.game_dir
        data_dir = self.game_info.data_dir
        work = _LOG_DIR / "together-tmp"
        try:
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)

            def step(c: int, t: int, text: str) -> None:
                if c >= 55:
                    self._require_closed()
                self._set_progress(c, t, text, phase="Instalando Together", count=f"{c}%")

            def downloaded(done: int, total: int) -> None:
                size = f" de {total / 1048576:.0f}" if total else ""
                step(done * 50 // total if total else 0, 100,
                     f"Descargando de Google Drive… {done / 1048576:.0f}{size} MB")

            step(0, 100, "Conectando con Google Drive…")
            package = work / "paquete.zip"
            drive.download(self.TBB_DRIVE_ID, package, downloaded)
            self._require_closed()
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
            self._set_progress(100, 100, "Instalación completada")
            if automatic and errors:
                raise RuntimeError("Together ha quedado incompleto:\n" + "\n".join(errors))
            if errors:
                err_msg = "\n".join(f"  · {e}" for e in errors)
                self.root.after(0, lambda: messagebox.showwarning(
                    "Instalación parcial",
                    f"Instalado: {', '.join(installed)}\n\n"
                    f"Errores:\n{err_msg}",
                    parent=self.root,
                ))
            elif not automatic:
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
            if automatic:
                raise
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
            if not automatic:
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
