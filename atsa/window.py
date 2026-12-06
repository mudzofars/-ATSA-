"""Buka ATSA sebagai jendela aplikasi sendiri (tanpa tab/address bar) memakai mode --app Edge atau Chrome.

Edge sudah terpasang di setiap Windows 10/11, jadi tidak ada dependensi tambahan. Profil browser terpisah
(%LOCALAPPDATA%\\ATSA\\window) supaya jendela punya ikon taskbar sendiri, ingat ukuran/posisinya, dan tidak
mengganggu browser utama. Bila Edge/Chrome tidak ditemukan, jatuh kembali ke browser default.
"""
from __future__ import annotations

import os
import subprocess
import webbrowser
from pathlib import Path


def _candidates() -> list[Path]:
    pf, pf86, lad = (os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
    rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    out = []
    for r in rel:
        for base in (pf86, pf, lad):
            if base:
                out.append(Path(base) / r)
    return out


def find_browser() -> Path | None:
    return next((p for p in _candidates() if p.exists()), None)


def profile_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ATSA" / "window"


def open_app_window(url: str, width: int = 1440, height: int = 900) -> str:
    """Buka jendela aplikasi; kembalikan 'app' atau 'browser' (fallback)."""
    exe = find_browser()
    if exe:
        try:
            subprocess.Popen([str(exe), f"--app={url}", f"--user-data-dir={profile_dir()}",
                              f"--window-size={width},{height}", "--no-first-run", "--no-default-browser-check",
                              "--disable-features=Translate,msEdgeSidebarV2,msUndersideButton"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
            return "app"
        except OSError:
            pass
    webbrowser.open(url)
    return "browser"
