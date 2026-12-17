# INFORME COMPLETO — Skyrim Together Launcher

**Para:** Claude del launcher PZ (referencia de calidad)
**Repo:** github.com/aMotaure/SkyrimTogether (branch master)
**Release actual:** v1.3.1
**Stack:** Python 3.13, tkinter + Pillow, Selenium, PyInstaller single-file exe, Windows 11
**Codigo total:** ~5140 lineas en 19 archivos Python

---

## 1. QUE ES ESTE LAUNCHER

Launcher grafico para el servidor Spanish World de Skyrim Together. Hace dos cosas:
1. **Instala un pack visual** de 63 mods graficos (65 archivos, 7579 texturas, ~17 GB) desde Nexus Mods
2. **Lanza Skyrim Together** directamente

El usuario (Motta) quiere que este launcher sea **igual de funcional e intuitivo que el de Project Zomboid** (github.com/aMotaure/SpanishWorld-PZ-Launcher). Los jugadores son Motta, Tony Jules, Franky y Chatti.

---

## 2. ARQUITECTURA

### Modulos (skyrim_pack_launcher/)

```
gui.py                 (2201 lineas) — GUI principal, toda la logica de interfaz
mod_catalog.py          (390 lineas) — Catalogo de 63 mods con nombres/descripciones en español
cli.py                  (410 lineas) — CLI alternativa (poco usada)
__init__.py / __main__.py             — Entry points

core/
  config.py             (137 lineas) — Modelo de datos: PackManifest, SourceArchive, Asset
  detector.py           (156 lineas) — Deteccion de Skyrim via registro Steam + escaneo de discos
  extractor.py          (252 lineas) — Extraccion de 7z/zip/rar con matching case-insensitive
  hasher.py              (38 lineas) — SHA-256 de archivos y bytes
  importer.py           (151 lineas) — Scanner de archivos: dos pasadas (nombre + hash)
  installer.py          (202 lineas) — Orquestador de instalacion con journal y backup
  journal.py            (132 lineas) — Diario de operaciones para revertir
  launcher.py            (43 lineas) — Lanzador de SkyrimTogether.exe
  nexus.py              (327 lineas) — Cola de descargas + watch_download_folder
  nexus_browser.py      (256 lineas) — Selenium: Chrome automatico para Nexus (Slow Download)
  safety.py              (91 lineas) — Validacion de rutas, extensiones permitidas, game running
  tbb_updater.py        (106 lineas) — Auto-update de scripts Together But Better
  verifier.py           (243 lineas) — Verificacion, reparacion y reversion del pack
```

### Datos

```
data/
  SkyrimT-Pack-v23.lock.json  — Manifiesto: 65 sources con nexus_mod_id, nexus_file_id, SHA-256, tamaño
  SkyrimT-Assets-v23.csv      — 7579 assets con archive_entry, data_path, SHA-256

Recursos-Visuales/
  PNG/                         — Iconos y assets graficos del launcher
  fondo-skyrim.png             — Fondo de la ventana
  SpanishWorld-Skyrim.ico      — Icono del exe
```

### Build

```
build.spec                     — PyInstaller config, single-file exe
  Incluye: UnRAR.exe, vcruntime140.dll, vcruntime140_1.dll (bundled)
  Hidden imports: py7zr, rarfile, PIL, selenium, webdriver_manager

dist/
  SkyrimTogetherLauncher.exe   — El exe final (~52 MB)
```

---

## 3. QUE FUNCIONA

### Deteccion automatica
- Lee registro de Steam (WOW6432Node) → libraryfolders.vdf → encuentra Skyrim SE
- Si no, escanea todas las letras de disco en rutas comunes
- Detecta version del exe via win32 API (VS_FIXEDFILEINFO) o busqueda binaria
- Encuentra SkyrimTogether.exe / SkyrimTogetherButBetter.exe en 3 ubicaciones posibles

### GUI (3 pestañas)

**INICIO:**
- Estado auto-detectado: Skyrim SE ✔/✖, Together ✔/✖, Pack ✔/✖, TBB scripts ✔/✖
- Boton INSTALAR (instalacion completa en 3 fases: validar → instalar → verificar)
- Boton JUGAR (lanza Together directamente)
- Checklist de componentes necesarios (SKSE, Together Reborn, Address Library) con links de descarga
- Si Together no esta, muestra que falta y como conseguirlo

**TOGETHER:**
- Muestra estado de cada componente (SKSE, Together Reborn, Address Library)
- Cards con boton Descargar para los que faltan
- Boton "Detectar componentes" para re-escanear
- Link a guia oficial de instalacion

**MODS GRAFICOS:**
- Lista scrollable de 63 mods con checkboxes, agrupados por 10 categorias
- Busqueda por nombre/descripcion/categoria
- Cada fila: checkbox, nombre, descripcion, tamaño, link a Nexus, hover highlight
- Boton DESCARGAR E INSTALAR (escanea → descarga faltantes → instala)
- Boton REPARAR INSTALACION (prominente, amarillo)
- Botones Verificar y Revertir
- Conteo de seleccionados

### Descarga automatica desde Nexus

1. Scanner escanea carpetas en busca de archivos ya descargados (nombre exacto + hash, luego solo hash)
2. Los que faltan → cola de descarga con Selenium
3. Selenium: abre Chrome, descarta cookies via JS, va a cada URL de Nexus
4. Detecta si necesita login → pausa y avisa al usuario
5. Busca boton "Slow Download" via JS (recorre Shadow DOM) → click automatico
6. Monitoriza carpeta de descargas: detecta parciales (.crdownload, .part), calcula %
7. Cuando termina, verifica SHA-256 o acepta por nombre si hash difiere (version nueva de Nexus)
8. Si alguna falla, ofrece instalacion parcial

### Instalacion

1. Extrae assets de cada archivo (7z via py7zr, zip via zipfile, rar via rarfile+UnRAR.exe)
2. Matching case-insensitive de entries dentro de archivos
3. Verifica SHA-256 de cada asset extraido (skip si archivo es de version diferente)
4. Valida ruta: solo .dds/.nif/.tri, sin traversal, sin rutas absolutas, sin nombres reservados Windows
5. Si archivo existente → backup en .skyrim-pack-launcher/backups/
6. Copia a Data/
7. Journal registra cada operacion (created/replaced) para revertir

### Auto-update del launcher
- Al arrancar, consulta GitHub API /releases/latest
- Compara version numerica (ej: 1.3.1 > 1.2.9)
- Si hay nueva: banner dorado persistente en la parte superior con:
  - "Nueva version vX.Y.Z disponible"
  - Boton "ACTUALIZAR AHORA" con progreso de descarga
  - Link "Ver cambios"
  - Boton cerrar
- Descarga el exe nuevo, genera un .bat que espera, renombra y relanza

### Auto-update de Together But Better (NUEVO v1.3.1)
- Separado del launcher — comprueba repo de Tony (tqluengo/skyrim-together-but-better-setup)
- Al arrancar, consulta GitHub API /commits/main
- Compara SHA del ultimo commit con el guardado localmente (tbb_state.json)
- Si hay nuevo: banner morado con boton "ACTUALIZAR SCRIPTS"
- Descarga: Install.cmd, Install-SkyrimTogetherButBetter.ps1, Uninstall scripts, LEEME.txt
- Los guarda en carpeta SkyrimTogetherButBetter/ junto al pack

### Verificacion y reparacion
- verify_pack: recorre 7579 assets, compara SHA-256 en disco
- repair_pack: re-extrae solo los archivos faltantes/corruptos de los archivos fuente
- revert_pack: recorre journal al reves, restaura backups o elimina archivos creados

### Seguridad
- Solo extensiones .dds, .nif, .tri
- Validacion de rutas (no traversal, no absoluta, no nombres reservados Windows)
- No captura cookies ni credenciales de Nexus
- Si necesita login, pausa y avisa
- Detecta si Skyrim esta corriendo antes de instalar
- UnRAR.exe bundled para no depender de instalaciones del usuario

---

## 4. PROBLEMAS CONOCIDOS Y CORREGIDOS

### Scanner aceptaba archivos vacios (CORREGIDO v1.3.0)
- **Antes:** scan_downloads aceptaba cualquier archivo con nombre correcto aunque tuviera 0 bytes
- **Despues:** requiere minimo 30% del tamaño esperado o 100KB
- **Consecuencia del bug:** si habia un archivo de 0 bytes con el nombre correcto, el scanner lo daba por bueno → no descargaba nada → Nexus no se abria → texturas vanilla

### ChromeDriverManager colgaba indefinidamente (CORREGIDO v1.3.0)
- **Antes:** ChromeDriverManager().install() se ejecutaba sin timeout, podia colgar si no habia internet
- **Despues:** timeout de 15 segundos con concurrent.futures, si falla → modo manual
- **Consecuencia del bug:** el launcher se quedaba colgado en "Preparando navegador..."

### Descargar e instalar solo descargaba (CORREGIDO v1.2.7)
- watch_download_folder en _on_downloads_done solo aceptaba hash exacto
- Si Nexus servia version mas nueva del mod → hash diferente → archivo no encontrado → no instalaba
- Fix: accept_by_name=True para aceptar por nombre con check de tamaño minimo

### Amigos veian texturas vanilla
- Investigado: 0 conflictos de archivo en el pack (7579 rutas unicas)
- Causa real: errores de instalacion de versiones anteriores → archivos faltantes
- Fix: boton REPARAR INSTALACION prominente + reparacion automatica

### Auto-update con dialog que se perdia (CORREGIDO v1.2.5)
- Antes: messagebox.askyesno que aparecia una vez y se podia perder detras de la ventana
- Despues: banner persistente estilo PZ (dorado, siempre visible)

---

## 5. REGLAS DEL PROYECTO

Estas son las reglas que el usuario impuso y que HAY QUE RESPETAR:

1. **Solo extensiones .dds, .nif, .tri** — no ESP, ESM, ESL, DLL, SKSE, ENB, scripts, INI, gameplay
2. **No tocar la instalacion de Skyrim** en E:\SteamLibrary durante desarrollo
3. **No redistribuir mods** de Nexus — cada descarga pasa por la cuenta del usuario
4. **No capturar cookies ni credenciales** — si pide login, pausa y avisa
5. **v23 es la fuente de verdad** del pack — no usar v6 ni sustituir por ultimo archivo de Nexus
6. **No forzar cierre del juego** — detectar y avisar
7. **Distinguir este launcher del instalador de Together** — son cosas separadas
8. **REGLA DE RELEASE:** compilar → commit → push → tag → release con exe → verificar con gh release view

---

## 6. COSAS QUE FALTAN O SE PUEDEN MEJORAR

Esto es lo que el Claude del PZ deberia revisar y comparar con su launcher:

### Comparado con el launcher PZ, posibles carencias:
1. **¿El flujo de primera vez es suficientemente claro?** — Un usuario nuevo tiene que: abrir el exe → ir a MODS GRAFICOS → pulsar DESCARGAR E INSTALAR → esperar → instalar. ¿Es tan intuitivo como el de PZ?
2. **¿La barra de progreso es suficiente?** — Usa una barra de progreso global abajo. ¿El PZ tiene algo mejor?
3. **¿Los mensajes de error son claros?** — Hay varios messagebox.showwarning. ¿Se entienden?
4. **¿El auto-update funciona bien en todos los casos?** — Bat de actualizacion con retry loop. ¿Hay edge cases?
5. **¿Falta algun tipo de log o diagnostico visible para el usuario?** — Hay un launcher.log pero solo en disco
6. **¿El resize de ventana funciona bien?** — Hay logica de resize pero podria no ser perfecta
7. **¿La paleta de colores y la tipografia son correctas?** — Usa Segoe UI + Georgia, paleta oscura
8. **¿Falta feedback visual durante operaciones largas?** — Hay barra de progreso y texto de fase pero...
9. **¿El scanner de archivos es robusto?** — Dos pasadas (nombre+hash, luego hash), con check de tamaño minimo
10. **¿La cola de descargas maneja bien los edge cases?** — Timeout de 30 min por archivo, partial detection, login handling

### Funcionalidades pendientes que se discutieron:
1. **TBB auto-update ya implementado** (v1.3.1) pero NO probado con usuarios reales todavia
2. **El boton REPARAR INSTALACION funciona** pero los usuarios podrian no saber cuando usarlo
3. **No hay verificacion automatica periodica** — solo manual o post-instalacion

---

## 7. HISTORIAL DE VERSIONES

```
v1.0.0  feat: launcher inicial
v1.1.0  feat: Selenium auto-descarga + auto-update
v1.2.0  feat: UX al nivel del launcher PZ
v1.2.1  fix: extraccion 7z, messageboxes, Slow Download
v1.2.2  fix: bundlear UnRAR.exe + vcruntime
v1.2.3  fix: archivos corruptos no crashean
v1.2.4  fix: scanner busca por hash + matching case-insensitive
v1.2.5  feat: banner de actualizacion + descargar e instalar completo
v1.2.6  fix: quitar dropdown de ordenar — orden fijo para todos
v1.2.7  feat: boton REPARAR INSTALACION visible + mejorado
v1.2.8  auto: session end
v1.2.9  (pre-release, no publicada con fix)
v1.3.0  fix: scanner rechaza archivos vacios + timeout chromedriver
v1.3.1  feat: auto-update Together But Better scripts
```

---

## 8. ESTRUCTURA DE ARCHIVOS CLAVE

```
d:\SpanishWorld\SkyrimTogether\
├── build.spec                              — Config PyInstaller
├── run_gui.py                              — Entry point
├── README.md                               — README con boton DESCARGAR
├── data/
│   ├── SkyrimT-Pack-v23.lock.json          — 65 sources, SHA-256, URLs
│   └── SkyrimT-Assets-v23.csv              — 7579 assets con rutas y hashes
├── Recursos-Visuales/
│   ├── PNG/                                — Assets graficos
│   ├── fondo-skyrim.png                    — Fondo del launcher
│   └── SpanishWorld-Skyrim.ico             — Icono
├── dist/
│   └── SkyrimTogetherLauncher.exe          — Exe compilado
├── tools/
│   └── UnRAR.exe                           — Bundled para .rar
└── skyrim_pack_launcher/
    ├── gui.py                              — 2201 lineas, GUI completa
    ├── mod_catalog.py                      — 63 mods con categorias
    ├── cli.py                              — CLI alternativa
    └── core/
        ├── config.py                       — PackManifest, SourceArchive, Asset
        ├── detector.py                     — Deteccion de Skyrim via Steam
        ├── extractor.py                    — 7z/zip/rar extraction
        ├── hasher.py                       — SHA-256
        ├── importer.py                     — Scanner de archivos
        ├── installer.py                    — Instalacion con journal
        ├── journal.py                      — Diario de operaciones
        ├── launcher.py                     — Lanzador de Together
        ├── nexus.py                        — Cola de descargas
        ├── nexus_browser.py                — Selenium automation
        ├── safety.py                       — Validacion de rutas
        ├── tbb_updater.py                  — Auto-update TBB scripts
        └── verifier.py                     — Verificacion/reparacion
```

---

## 9. MODELO DE DATOS

### PackManifest
- pack_name, schema_version, mod_count (63), archive_count (65), asset_count (7579)
- installed_bytes, download_bytes (~17 GB)
- allowed_extensions: [".dds", ".nif", ".tri"]
- sources: list[SourceArchive] — ordenados por categoria y alfabeticamente
- assets: list[Asset]
- Indices: _source_index (mod_id, file_id → SourceArchive), _assets_by_source

### SourceArchive
- nexus_mod_id, nexus_file_id, archive (nombre del archivo)
- archive_sha256, archive_size, label (nombre del mod), nexus_url, asset_count

### Asset
- nexus_mod_id, nexus_file_id, archive_entry (ruta dentro del archivo)
- data_path (ruta relativa en Data/), size_bytes, sha256

### Journal
- game_dir, started, completed
- entries: list[JournalEntry] — op (created/replaced), data_path, installed_sha256, original_sha256, backup_rel

---

## 10. FLUJO PRINCIPAL: DESCARGAR E INSTALAR

```
Usuario pulsa "DESCARGAR E INSTALAR"
  → scan_multiple_folders() busca archivos ya descargados
    → Pasada 1: por nombre exacto (si hash coincide → verificado, si no → unverified)
    → Pasada 2: por hash SHA-256 en todos los archivos con extension valida
    → Check de tamaño minimo (30% esperado o 100KB) para archivos por nombre
  → Si faltan archivos:
    → Dialogo: "Ya tienes X/Y archivos. Faltan Z. ¿Comenzar?"
    → NexusDownloadQueue.start()
      → NexusBrowser.start() — ChromeDriverManager con timeout 15s
      → Para cada archivo faltante:
        → Si browser OK → download_file() (abre URL, dismiss cookies, click Slow Download)
        → Si no → open_nexus_page() (abre en browser por defecto)
        → _wait_for_file() — monitoriza carpeta, 30 min max, partial detection
        → Despues de 30s → accept_by_name=True (acepta version diferente)
      → on_done: intenta encontrar archivos por nombre, ofrece instalacion parcial si faltan
  → _all_downloaded():
    → Dialogo de confirmacion
    → install_pack():
      → Para cada source con archivo:
        → extract_assets_from_archive() (7z/zip/rar)
        → Para cada asset extraido:
          → validate_data_path() — solo .dds/.nif/.tri, sin traversal
          → is_safe_target() — no escapa del directorio
          → Si existe → backup + journal.record_replaced()
          → Si no → journal.record_created()
          → shutil.copy2() al Data/
      → journal.save()
```

---

## 11. INSTRUCCIONES PARA EL CLAUDE DEL PZ

Revisa este launcher comparandolo con el de PZ. En concreto necesito que evalues:

1. **UX general** — ¿El flujo de primera instalacion es intuitivo? ¿Los textos son claros?
2. **Robustez** — ¿Hay edge cases que no estamos manejando? ¿El error handling es suficiente?
3. **Auto-update** — ¿El mecanismo de bat+retry es confiable? ¿Se puede mejorar?
4. **Consistencia visual** — ¿La paleta y los elementos son coherentes con el launcher PZ?
5. **Codigo** — ¿Hay duplicacion, complejidad innecesaria, o cosas que el PZ hace mejor?
6. **Features faltantes** — ¿Que tiene el launcher PZ que este no tenga?
7. **Regresiones** — El usuario se queja de que arreglar una cosa rompe otra. ¿Como prevenirlo?

El objetivo es que este launcher quede **al mismo nivel de calidad** que el de Project Zomboid.

---

*Generado el 2026-12-17 por Claude Opus — sesion de desarrollo del Skyrim Together Launcher*
