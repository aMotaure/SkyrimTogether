"""Genera data/but-better.json para la version que use el servidor.

Uso:  python tools/but_better_json.py 1.4.5
Despues: commit y push a master. Los launchers se actualizan solos.
"""
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

version = sys.argv[1]
url = ("https://github.com/IAREBENCH6969/skyrim-together-but-better/releases/download/"
       f"v{version}-addon/SkyrimTogetherButBetter-v{version}-addon.zip")
data = urllib.request.urlopen(url, timeout=120).read()
prefix = "SkyrimTogetherReborn/"
with zipfile.ZipFile(io.BytesIO(data)) as z:
    files = {i.filename[len(prefix):]: hashlib.sha256(z.read(i)).hexdigest().upper()
             for i in z.infolist() if i.filename.startswith(prefix) and not i.is_dir()}
out = Path(__file__).parent.parent / "data" / "but-better.json"
out.write_text(json.dumps({
    "version": version, "url": url,
    "sha256": hashlib.sha256(data).hexdigest().upper(), "files": files,
}, indent=1) + "\n", encoding="utf-8")
print(f"{out}: {version}, {len(files)} archivos")
