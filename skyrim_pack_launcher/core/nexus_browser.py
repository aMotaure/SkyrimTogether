"""Automatizacion de Nexus Mods via undetected-chromedriver."""
from __future__ import annotations

import time
import logging
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

_UC_OK = False
_SELENIUM_OK = False
try:
    import undetected_chromedriver as uc
    _UC_OK = True
except ImportError:
    pass

if not _UC_OK:
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service
        from selenium.common.exceptions import (
            TimeoutException, WebDriverException,
        )
        try:
            from webdriver_manager.chrome import ChromeDriverManager
            _SELENIUM_OK = True
        except ImportError:
            pass
    except ImportError:
        pass


def is_available() -> bool:
    return _UC_OK or _SELENIUM_OK


class NexusBrowser:
    """Controla Chrome para descargar desde Nexus Mods."""

    def __init__(
        self,
        download_dir: Path,
        on_status: Callable[[str], None] | None = None,
        on_login_needed: Callable[[], bool] | None = None,
    ):
        self._download_dir = download_dir
        self._on_status = on_status
        self._on_login_needed = on_login_needed
        self._driver = None
        self._logged_in = False
        self._cookies_dismissed = False

    def _status(self, msg: str) -> None:
        if self._on_status:
            self._on_status(msg)
        log.info(msg)

    def start(self) -> bool:
        if _UC_OK:
            return self._start_uc()
        if _SELENIUM_OK:
            return self._start_selenium()
        self._status("Ni undetected-chromedriver ni selenium disponibles")
        return False

    def _start_uc(self) -> bool:
        try:
            self._status("Preparando auto-descarga...")
            profile_dir = Path.home() / ".skyrim_launcher_chrome"
            profile_dir.mkdir(parents=True, exist_ok=True)

            opts = uc.ChromeOptions()
            opts.add_argument("--start-maximized")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            prefs = {
                "download.default_directory": str(self._download_dir),
                "download.prompt_for_download": False,
            }
            opts.add_experimental_option("prefs", prefs)

            self._driver = uc.Chrome(
                options=opts,
                user_data_dir=str(profile_dir),
                use_subprocess=True,
            )
            self._status("Navegador iniciado (anti-deteccion)")
            return True
        except Exception as e:
            if "chrome" in str(e).lower():
                self._status("Chrome no encontrado — instala Google Chrome")
            else:
                self._status(f"Error al iniciar navegador: {e}")
            log.exception("UC start failed")
            return False

    def _start_selenium(self) -> bool:
        try:
            import concurrent.futures
            self._status("Preparando auto-descarga (modo clasico)...")
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(ChromeDriverManager().install)
                try:
                    driver_path = future.result(timeout=60)
                except concurrent.futures.TimeoutError:
                    self._status("Timeout preparando chromedriver")
                    return False

            opts = Options()
            opts.add_argument("--start-maximized")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            profile_dir = Path.home() / ".skyrim_launcher_chrome"
            profile_dir.mkdir(parents=True, exist_ok=True)
            opts.add_argument(f"--user-data-dir={profile_dir}")
            opts.add_experimental_option("prefs", {
                "download.default_directory": str(self._download_dir),
                "download.prompt_for_download": False,
            })
            opts.add_experimental_option("excludeSwitches", ["enable-logging"])

            service = Service(driver_path)
            self._driver = webdriver.Chrome(service=service, options=opts)
            self._status("Navegador iniciado")
            return True
        except Exception as e:
            if "chrome" in str(e).lower():
                self._status("Chrome no encontrado — instala Google Chrome")
            else:
                self._status(f"Error al iniciar navegador: {e}")
            return False

    def close(self) -> None:
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None

    def _dismiss_cookies(self) -> None:
        if self._cookies_dismissed:
            return
        try:
            self._driver.execute_script(
                "if(typeof cmpmngr!=='undefined'){"
                "cmpmngr.setAllPurposes(false);"
                "cmpmngr.setAllVendors(false);"
                "cmpmngr.setConsent(0);}"
            )
            self._cookies_dismissed = True
        except Exception:
            pass

    def _handle_login(self) -> bool:
        if self._logged_in:
            return True

        js_check = """
            var u = window.location.href.toLowerCase();
            if (u.indexOf('users.nexusmods.com') >= 0
                || u.indexOf('signin') >= 0
                || u.indexOf('login') >= 0) return true;
            function checkShadow(root) {
                var t = root.innerHTML || '';
                if (t.indexOf('YOU NEED AN ACCOUNT') >= 0) return true;
                var ch = root.querySelectorAll('*');
                for (var i = 0; i < ch.length; i++) {
                    if (ch[i].shadowRoot && checkShadow(ch[i].shadowRoot)) return true;
                }
                return false;
            }
            if (document.body && document.body.innerText.indexOf('YOU NEED AN ACCOUNT') >= 0) return true;
            var hosts = document.querySelectorAll('*');
            for (var i = 0; i < hosts.length; i++) {
                if (hosts[i].shadowRoot && checkShadow(hosts[i].shadowRoot)) return true;
            }
            return false;
        """
        needs = False
        for _ in range(5):
            needs = self._driver.execute_script(js_check)
            if needs:
                break
            time.sleep(1)

        if not needs:
            self._logged_in = True
            return True

        if self._on_login_needed:
            self._status("Inicia sesion en Nexus en el navegador abierto")
            user_logged_in = self._on_login_needed()
            if user_logged_in:
                self._logged_in = True
                return True
        return False

    def download_file(self, nexus_url: str, label: str) -> bool:
        if not self._driver:
            return False

        try:
            self._status(f"Abriendo: {label}")
            self._driver.get(nexus_url)
            time.sleep(5)

            if not self._cookies_dismissed:
                self._dismiss_cookies()
                time.sleep(1)

            if not self._handle_login():
                self._status(f"Sin login — descarga manual: {label}")
                return False

            if not self._click_download_button("slow download", max_attempts=8):
                self._status(f"Buscando Manual Download...")
                if self._click_download_button("manual download", max_attempts=5) or \
                   self._click_download_button("manual", max_attempts=3):
                    time.sleep(4)
                    if not self._click_download_button("slow download"):
                        self._status(f"No se encontro Slow Download: {label}")
                        return False
                else:
                    self._status(f"No se encontro boton de descarga: {label}")
                    return False

            time.sleep(3)
            if self._needs_redirect_login():
                self._logged_in = False
                if not self._handle_login():
                    self._status(f"Sin login — descarga manual: {label}")
                    return False
                self._driver.get(nexus_url)
                time.sleep(5)
                if not self._click_download_button("manual download", max_attempts=5):
                    self._click_download_button("manual", max_attempts=3)
                time.sleep(3)
                if not self._click_download_button("slow download"):
                    return False
                time.sleep(3)

            self._click_download_button("standard download", max_attempts=5)
            time.sleep(2)

            self._status(f"Descarga iniciada: {label}")
            return True

        except Exception as e:
            self._status(f"Error: {e}")
            log.exception(f"download_file failed for {label}")
            return False

    def _needs_redirect_login(self) -> bool:
        try:
            return self._driver.execute_script(
                "var u = window.location.href.toLowerCase();"
                "return u.indexOf('users.nexusmods.com') >= 0"
                " || u.indexOf('signin') >= 0"
                " || u.indexOf('login') >= 0"
                " || u.indexOf('myaccount') >= 0;"
            )
        except Exception:
            return False

    def _click_download_button(self, text: str, max_attempts: int = 15) -> bool:
        """Localiza un boton por texto con JS y pulsa con WebElement.click() nativo."""
        if self._driver is None or not text.strip():
            return False

        js_find = r"""
            const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const target = norm(arguments[0]);
            const fileId = new URL(location.href).searchParams.get('file_id');
            const candidates = [];
            const selector = 'button, a[href], [role="button"], input[type="button"], input[type="submit"]';

            function locate(root) {
                for (const el of root.querySelectorAll(selector)) {
                    if (el.matches(':disabled') ||
                        el.closest('[hidden], [inert], [aria-hidden="true"], [aria-disabled="true"]')) continue;
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    if (rect.width <= 0 || rect.height <= 0 || style.visibility !== 'visible' ||
                        style.pointerEvents === 'none' || Number(style.opacity) === 0) continue;

                    const names = [el.innerText, el.getAttribute('aria-label'), el.getAttribute('title')];
                    if (el.tagName === 'INPUT') names.push(el.value);
                    const labels = names.map(norm);
                    const exact = labels.includes(target);
                    if (!exact && (target === 'manual' ||
                        !labels.some(s => s.startsWith(target + ' ')))) continue;

                    const row = el.closest('[data-file-id], [data-fileid]');
                    const rowId = row && (row.getAttribute('data-file-id') || row.getAttribute('data-fileid'));
                    let linkId = null;
                    if (el.hasAttribute('href')) {
                        try {
                            linkId = new URL(el.getAttribute('href'), document.baseURI).searchParams.get('file_id');
                        } catch (_) { continue; }
                    }
                    if (fileId && ((rowId && rowId !== fileId) || (linkId && linkId !== fileId))) continue;
                    const scoped = !!fileId && (rowId === fileId || linkId === fileId);
                    const score = (scoped ? 4 : 0) + (exact ? 2 : 0) +
                                  (el.matches('button, a[href], input') ? 1 : 0);
                    candidates.push({el, score});
                }
                for (const host of root.querySelectorAll('*')) {
                    if (host.shadowRoot) locate(host.shadowRoot);
                }
            }

            locate(document);
            candidates.sort((a, b) => b.score - a.score);
            if (!candidates.length) return null;
            if (candidates.length > 1 && candidates[0].score === candidates[1].score) return null;
            return candidates[0].el;
        """
        for attempt in range(max_attempts):
            try:
                element = self._driver.execute_script(js_find, text)
                if element is not None and element.is_displayed() and element.is_enabled():
                    element.click()
                else:
                    element = None
            except Exception as exc:
                log.warning("Nexus: %s, intento %d/%d (%s)",
                            text, attempt + 1, max_attempts, type(exc).__name__)
                element = None
            if element is not None:
                self._status(f"Click en {text.title()}")
                return True
            if attempt + 1 < max_attempts:
                time.sleep(1)
        return False
