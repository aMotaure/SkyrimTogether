"""Descarga de un archivo publico de Google Drive.

Con los archivos grandes Drive no da el archivo: da una pagina de aviso con un
formulario ("no se puede analizar en busca de virus, ¿descargar igualmente?").
Se envia ese mismo formulario, tal como venga, en vez de suponer la direccion.
"""
from __future__ import annotations

import logging
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

log = logging.getLogger("launcher")


class DriveError(RuntimeError):
    pass


class _Form(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action = ""
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form" and "download" in a.get("action", ""):
            self.action = a["action"]
        elif tag == "input" and self.action and a.get("name"):
            self.fields[a["name"]] = a.get("value", "")


def confirm_url(page: str) -> str:
    """Direccion real de descarga a partir de la pagina de aviso."""
    form = _Form()
    form.feed(page)
    host = urllib.parse.urlparse(form.action).hostname or ""
    if not host.endswith(".google.com") or "id" not in form.fields:
        raise DriveError("Google Drive no deja descargar el paquete ahora (puede haber "
                         "superado el límite de descargas de hoy).")
    return f"{form.action}?{urllib.parse.urlencode(form.fields)}"


def download(file_id: str, dest: Path, progress: Callable[[int, int], None]) -> int:
    """Descarga a `dest` y devuelve los bytes. progress(descargado, total)."""
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    for _ in range(2):
        req = urllib.request.Request(url, headers={"User-Agent": "SkyrimTogetherLauncher"})
        with urllib.request.urlopen(req, timeout=60) as r:
            if r.headers.get("Content-Type", "").startswith("text/html"):
                url = confirm_url(r.read(1 << 20).decode("utf-8", "replace"))
                continue
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            part = dest.with_name(dest.name + ".part")
            try:
                with open(part, "wb") as f:
                    while chunk := r.read(256 * 1024):
                        f.write(chunk)
                        done += len(chunk)
                        progress(done, total)
                if total and done != total:
                    raise DriveError(f"La descarga se ha cortado ({done} de {total} bytes).")
                part.replace(dest)
            finally:
                part.unlink(missing_ok=True)
            log.info(f"DRIVE: descargados {done} bytes")
            return done
    raise DriveError("Google Drive no ha devuelto el archivo.")
