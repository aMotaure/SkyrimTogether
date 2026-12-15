# Skyrim Together - Visual Pack Launcher

Launcher propio para instalar el pack grafico visual v23 (63 mods, 7579 assets) en Skyrim Special Edition de Steam, sin Vortex ni MO2.

## Requisitos

- Windows 10/11
- Python 3.10+
- Skyrim Special Edition (Steam)
- ~20 GB de espacio libre para el pack

## Instalacion

```bash
pip install -r requirements.txt
```

## Uso

### GUI (recomendado)

```bash
python run_gui.py
```

### CLI

```bash
# Detectar Skyrim
python -m skyrim_pack_launcher detectar

# Estado del pack
python -m skyrim_pack_launcher estado --path "E:\SteamLibrary\steamapps\common\Skyrim Special Edition"

# Importar descargas existentes
python -m skyrim_pack_launcher importar "D:\COSAS\DESCARGAS"

# Abrir archivos faltantes en Nexus
python -m skyrim_pack_launcher nexus --downloads "D:\COSAS\DESCARGAS" --list-only

# Simular instalacion
python -m skyrim_pack_launcher simular --path "..."

# Instalar
python -m skyrim_pack_launcher instalar --game "..." --downloads "D:\COSAS\DESCARGAS"

# Verificar
python -m skyrim_pack_launcher verificar --path "..."

# Reparar
python -m skyrim_pack_launcher reparar --game "..." --downloads "D:\COSAS\DESCARGAS"

# Revertir
python -m skyrim_pack_launcher revertir --path "..."

# Jugar
python -m skyrim_pack_launcher jugar --path "..."
```

## Tests

```bash
python tests/test_engine.py
```

## Que hace y que NO hace

### Hace
- Detecta Skyrim SE y su version via Steam
- Importa archivos locales por SHA-256 (no descarga automaticamente)
- Abre Nexus para autorizacion manual de descargas gratuitas
- Extrae solo los assets seleccionados (.dds, .nif, .tri)
- Instala con backup y diario de operaciones
- Verifica los 7579 hashes tras instalar
- Repara archivos faltantes o danados
- Revierte restaurando originales
- Bloquea instalacion si el juego esta abierto
- Lanza SkyrimTogether.exe existente

### NO hace
- No descarga automaticamente (requiere autorizacion en Nexus)
- No agrega plugins (ESP/ESM/ESL/DLL)
- No modifica INI, SKSE, ENB, Creation Club, partidas ni servidor
- No reinstala el juego
- No redistribuye archivos de Nexus
- No sustituye el instalador de Skyrim Together

## Estructura

```
skyrim_pack_launcher/
  core/
    config.py     - Modelo de datos del pack (lock + CSV)
    hasher.py     - SHA-256 con progreso
    safety.py     - Validacion de rutas
    detector.py   - Deteccion de Skyrim via Steam
    journal.py    - Diario de operaciones
    extractor.py  - Extraccion de archivos (7z, zip, rar)
    importer.py   - Importacion de descargas existentes
    nexus.py      - Apertura de URLs de Nexus
    installer.py  - Motor de instalacion
    verifier.py   - Verificacion, reparacion y reversion
    launcher.py   - Lanzador de Together
  cli.py          - Interfaz de linea de comandos
  gui.py          - Interfaz grafica (tkinter)
data/
  SkyrimT-Pack-v23.lock.json
  SkyrimT-Assets-v23.csv
tests/
  test_engine.py
```
