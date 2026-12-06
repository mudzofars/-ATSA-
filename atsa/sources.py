"""Enumerasi sumber audio: seluruh sistem, aplikasi (per proses), dan mikrofon."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os

import psutil

# Proses sistem yang tidak perlu ditampilkan
_SKIP = {
    "system", "idle", "audiodg.exe", "svchost.exe", "explorer.exe", "searchhost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "textinputhost.exe",
    "applicationframehost.exe", "systemsettings.exe", "lockapp.exe", "dwm.exe",
}


def _root_of_same_name(proc: psutil.Process) -> psutil.Process:
    """Naik ke parent selama nama exe sama (mis. chrome.exe audio-service -> chrome.exe utama),
    supaya mode INCLUDE_TARGET_PROCESS_TREE menangkap semua child-nya."""
    try:
        name = proc.name().lower()
        cur = proc
        while True:
            parent = cur.parent()
            if parent is None or parent.name().lower() != name:
                return cur
            cur = parent
    except (psutil.Error, OSError):
        return proc


def _windowed_pids() -> dict[int, str]:
    """PID -> judul window untuk semua window top-level yang terlihat."""
    user32 = ctypes.windll.user32
    result: dict[int, str] = {}

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        result.setdefault(pid.value, buf.value)
        return True

    user32.EnumWindows(cb, 0)
    return result


def _audio_session_pids() -> dict[int, bool]:
    """PID -> sedang memutar audio? (dari WASAPI audio sessions via pycaw)."""
    out: dict[int, bool] = {}
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        try:
            for s in AudioUtilities.GetAllSessions():
                if s.Process is None:
                    continue
                active = getattr(s, "State", 0) == 1  # AudioSessionStateActive
                out[s.Process.pid] = out.get(s.Process.pid, False) or active
        finally:
            comtypes.CoUninitialize()
    except Exception as e:  # pycaw opsional
        print(f"[sources] gagal membaca audio session: {e}")
    return out


def _is_atsa_window(proc: psutil.Process) -> bool:
    try:
        if proc.name().lower() not in ("msedge.exe", "chrome.exe"):
            return False
        return any(a.startswith("--user-data-dir=") and a.rstrip("\\/").lower().endswith("\\atsa\\window")
                   for a in proc.cmdline())
    except (psutil.Error, OSError):
        return False


def list_app_sources() -> list[dict]:
    sessions = _audio_session_pids()
    windows = _windowed_pids()
    apps: dict[int, dict] = {}
    me = os.getpid()
    skip_roots: set[int] = set()

    for pid in set(sessions) | set(windows):
        if pid in (0, 4, me):
            continue
        try:
            proc = psutil.Process(pid)
            name = proc.name()
        except (psutil.Error, OSError):
            continue
        if name.lower() in _SKIP and pid not in sessions:
            continue
        root = _root_of_same_name(proc)
        if root.pid in skip_roots or _is_atsa_window(root):
            skip_roots.add(root.pid)      # jendela ATSA sendiri (Edge/Chrome --app) bukan sumber audio
            continue
        entry = apps.setdefault(root.pid, {
            "id": f"app:{root.pid}",
            "kind": "app",
            "pid": root.pid,
            "name": name,
            "title": "",
            "has_audio_session": False,
            "playing": False,
        })
        if pid in windows and not entry["title"]:
            entry["title"] = windows[pid]
        if pid in sessions:
            entry["has_audio_session"] = True
            entry["playing"] = entry["playing"] or sessions[pid]

    items = list(apps.values())
    items.sort(key=lambda a: (not a["playing"], not a["has_audio_session"], a["name"].lower()))
    for a in items:
        a["label"] = a["name"].removesuffix(".exe") + (f" — {a['title'][:60]}" if a["title"] else "")
    return items


def list_mic_sources() -> list[dict]:
    try:
        import sounddevice as sd
    except Exception:
        return []
    out = []
    try:
        default_in = sd.default.device[0]
        hostapis = sd.query_hostapis()
        for idx, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] <= 0:
                continue
            api = hostapis[dev["hostapi"]]["name"]
            # Tampilkan hanya WASAPI agar daftar tidak duplikat (MME/DirectSound/WDM-KS)
            if "WASAPI" not in api:
                continue
            out.append({
                "id": f"mic:{idx}",
                "kind": "mic",
                "device": idx,
                "label": dev["name"],
                "default": idx == default_in,
                "samplerate": int(dev["default_samplerate"]),
                "channels": int(dev["max_input_channels"]),
            })
        if not out:  # fallback: perangkat default saja
            dev = sd.query_devices(kind="input")
            out.append({"id": f"mic:{default_in}", "kind": "mic", "device": default_in,
                        "label": dev["name"], "default": True,
                        "samplerate": int(dev["default_samplerate"]), "channels": int(dev["max_input_channels"])})
    except Exception as e:
        print(f"[sources] gagal membaca mikrofon: {e}")
    return out


def list_sources() -> dict:
    return {
        "system": [{
            "id": "system",
            "kind": "system",
            "label": "Seluruh audio sistem (semua aplikasi)",
            "pid": os.getpid(),
        }],
        "apps": list_app_sources(),
        "mics": list_mic_sources(),
    }
