"""Cek versi terbaru di GitHub Releases (satu request ke api.github.com, tanpa data pengguna).

Dimatikan dengan "check_updates": false di config.json.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

from . import __version__

REPO = "mudzofars/-ATSA-"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases/latest"
TTL = 6 * 3600

_cache: dict = {}
_lock = threading.Lock()


def _ver(s: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", s or "")[:3]) or (0,)


def check(force: bool = False) -> dict:
    """{current, latest, newer, url, download, notes}. Gagal jaringan -> newer False + error."""
    with _lock:
        if not force and _cache and time.time() - _cache["_t"] < TTL:
            return {k: v for k, v in _cache.items() if k != "_t"}
    res = {"current": __version__, "latest": None, "newer": False, "url": RELEASES, "download": None}
    try:
        req = urllib.request.Request(API, headers={"User-Agent": f"ATSA/{__version__}",
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.load(r)
        latest = (d.get("tag_name") or "").lstrip("v")
        exe = next((a["browser_download_url"] for a in d.get("assets", []) if a.get("name", "").endswith(".exe")), None)
        res.update(latest=latest, newer=_ver(latest) > _ver(__version__), url=d.get("html_url") or RELEASES,
                   download=exe, notes=(d.get("body") or "")[:3000])
    except Exception as e:
        res["error"] = str(e)
    with _lock:
        _cache.clear()
        _cache.update(res, _t=time.time())
    return res
