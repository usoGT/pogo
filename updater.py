"""GitHub Releases üzerinden kendini güncelleme."""
import hashlib
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import certifi

from version import REPO, __version__

API = f"https://api.github.com/repos/{REPO}/releases/latest"
BUNDLE_ID = "com.usogt.pogo"
MAX_SIZE = 400 * 1024 * 1024


class UpdateError(Exception):
    pass


def parse(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(v))
    return tuple(map(int, m.groups())) if m else (0, 0, 0)


def asset_name():
    if sys.platform == "win32":
        return "Pogo-Setup.exe"
    return f"Pogo-mac-{'arm64' if platform.machine() == 'arm64' else 'x86_64'}.zip"


def _open(url):
    req = urllib.request.Request(url, headers={"User-Agent": f"Pogo/{__version__}"})
    ctx = ssl.create_default_context(cafile=certifi.where())
    return urllib.request.urlopen(req, timeout=20, context=ctx)


def check():
    """Yeni sürüm varsa {version, url, sha256, name}, yoksa None."""
    with _open(API) as r:
        rel = json.load(r)
    if parse(rel["tag_name"]) <= parse(__version__):
        return None
    for a in rel["assets"]:
        digest = a.get("digest") or ""
        if a["name"] == asset_name() and digest.startswith("sha256:"):
            return {"version": rel["tag_name"].lstrip("v"), "name": a["name"],
                    "url": a["browser_download_url"], "sha256": digest[7:]}
    return None


def download(info, progress=lambda f: None):
    folder = Path(tempfile.mkdtemp(prefix="pogo-"))
    path, h, got = folder / info["name"], hashlib.sha256(), 0
    try:
        with _open(info["url"]) as r, open(path, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while part := r.read(1 << 18):
                got += len(part)
                if got > MAX_SIZE:
                    raise UpdateError("Dosya beklenenden büyük.")
                h.update(part)
                f.write(part)
                progress(got / total if total else 0)
        if h.hexdigest() != info["sha256"]:
            raise UpdateError("İndirilen dosya bozuk, kurulmadı.")
        return path
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


# ---------------------------------------------------------------- macOS
def app_bundle():
    p = Path(sys.executable).resolve()
    return next((q for q in p.parents if q.suffix == ".app"), None)


def _team(app):
    out = subprocess.run(["/usr/bin/codesign", "-dv", str(app)], capture_output=True, text=True)
    m = re.search(r"^TeamIdentifier=(\w+)$", out.stderr, re.M)
    return m.group(1) if m else None            # imzasızda "not set" yazar, eşleşmez


def _install_mac(archive):
    cur = app_bundle()
    if not cur:
        raise UpdateError("Uygulama paketi bulunamadı.")
    if "/AppTranslocation/" in str(cur) or str(cur).startswith("/Volumes/") \
            or not os.access(cur.parent, os.W_OK):
        raise UpdateError("Önce Pogo'yu Uygulamalar klasörüne taşı.")
    tmp = archive.parent / "new"
    subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(tmp)], check=True)
    new = tmp / "Pogo.app"
    ok = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new)],
                        capture_output=True).returncode == 0
    team = _team(cur)
    if not ok or (team and _team(new) != team):
        raise UpdateError("Yeni sürümün imzası doğrulanamadı, kurulmadı.")
    old = archive.parent / "old.app"
    shutil.move(str(cur), str(old))
    try:
        shutil.move(str(new), str(cur))
    except OSError:
        shutil.rmtree(cur, ignore_errors=True)
        shutil.move(str(old), str(cur))
        raise
    if not team:       # imzasız sürümde macOS eski izni tanımaz; yenisini temiz sorsun
        subprocess.run(["/usr/bin/tccutil", "reset", "Accessibility", BUNDLE_ID],
                       capture_output=True)
    subprocess.Popen(["/bin/sh", "-c",
                      'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; '
                      'open "$2"; rm -rf "$3"', "sh", str(os.getpid()), str(cur),
                      str(archive.parent)], start_new_session=True)


def install(path):
    """Kurulumu başlatır. Döndükten sonra uygulama kapanmalı."""
    if sys.platform == "win32":
        subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])
    elif sys.platform == "darwin":
        try:
            _install_mac(path)
        except (OSError, subprocess.CalledProcessError) as e:
            raise UpdateError("Güncelleme kurulamadı.") from e
    else:
        raise UpdateError("Bu sistemde otomatik güncelleme yok.")
