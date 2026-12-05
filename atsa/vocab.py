"""Kamus pribadi: koreksi istilah dari pengguna yang dipakai lagi di semua rekaman.

Saat transkrip live salah dengar (mis. "eich ji ai" padahal "HGI"), pengguna memilih teksnya di UI
dan menulis yang benar. Entri disimpan di vocab.json lalu:
  1. langsung mengganti teks itu di transkrip yang sedang berjalan & segmen berikutnya,
  2. diumpankan ke Whisper sebagai hotwords / initial_prompt agar ejaannya benar sejak awal,
  3. disertakan ke AI (konteks, koreksi, ringkasan) sebagai ejaan yang wajib dipakai.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date

from .config import ROOT

VOCAB_FILE = ROOT / "vocab.json"
_lock = threading.Lock()


def load() -> list[dict]:
    try:
        items = json.loads(VOCAB_FILE.read_text(encoding="utf-8"))
        return [i for i in items if isinstance(i, dict) and i.get("right")]
    except (OSError, ValueError):
        return []


def _save(items: list[dict]) -> None:
    tmp = VOCAB_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(VOCAB_FILE)


def _clean(s: str) -> str:
    return " ".join(str(s or "").split())[:80]


def add(wrong: str, right: str) -> dict:
    """Tambah/ubah entri. `wrong` boleh kosong: istilah saja (hanya jadi hotword Whisper)."""
    wrong, right = _clean(wrong), _clean(right)
    if not right:
        raise ValueError("Isi ejaan yang benar.")
    if wrong.lower() == right.lower():
        wrong = ""
    with _lock:
        items = load()
        key = (wrong or right).lower()
        items = [i for i in items if (i.get("wrong") or i["right"]).lower() != key]
        item = {"wrong": wrong, "right": right, "added": date.today().isoformat()}
        items.append(item)
        _save(items)
    return item


def remove(wrong: str, right: str) -> None:
    key = (_clean(wrong) or _clean(right)).lower()
    with _lock:
        _save([i for i in load() if (i.get("wrong") or i["right"]).lower() != key])


def terms(items: list[dict] | None = None) -> list[str]:
    """Ejaan benar (unik, urutan terbaru dulu) untuk hotwords Whisper."""
    seen, out = set(), []
    for i in reversed(items if items is not None else load()):
        k = i["right"].lower()
        if k not in seen:
            seen.add(k)
            out.append(i["right"])
    return out


def _pattern(wrong: str) -> re.Pattern:
    # batas kata yang aman untuk frasa & tanda baca; spasi di frasa boleh lebih dari satu
    body = r"\s+".join(re.escape(w) for w in wrong.split())
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


def apply(text: str, items: list[dict] | None = None) -> str:
    """Ganti semua salah dengar yang sudah diajarkan pengguna."""
    if not text:
        return text
    for i in items if items is not None else load():
        if i.get("wrong"):
            text = _pattern(i["wrong"]).sub(i["right"].replace("\\", "\\\\"), text)
    return text


def as_hint(items: list[dict] | None = None) -> str:
    """Kalimat untuk AI: ejaan wajib dari kamus pengguna."""
    items = items if items is not None else load()
    if not items:
        return ""
    parts = [f"{i['right']} (bukan \"{i['wrong']}\")" if i.get("wrong") else i["right"] for i in items[-60:]]
    return "Kamus pengguna, ejaan yang benar dan wajib dipakai: " + "; ".join(parts) + "."


def with_hint(hint: str, items: list[dict] | None = None) -> str:
    extra = as_hint(items)
    return "\n".join(p for p in (hint.strip(), extra) if p)
