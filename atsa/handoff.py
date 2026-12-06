"""Siapkan prompt siap-tempel untuk AI chat gratis (ChatGPT / Gemini / Claude).

Dipakai saat tidak memakai API: transkrip + petunjuk konteks + instruksi format
digabung menjadi satu teks (juga disimpan sebagai prompt_ringkasan.txt di folder
rekaman) yang tinggal ditempel atau di-upload ke chat.
"""
from __future__ import annotations

import json
from pathlib import Path

PROMPT_FILE = "prompt_ringkasan.txt"

# Situs chat yang didukung tombol "Kirim ke AI chat".
CHAT_SITES = {
    "chatgpt": ("ChatGPT", "https://chatgpt.com/"),
    "gemini": ("Gemini", "https://gemini.google.com/app"),
    "claude": ("Claude", "https://claude.ai/new"),
}

INSTRUCTIONS = """Kamu membantu membuat catatan dari transkrip rekaman (kuliah, rapat, atau webinar).
Transkrip dibuat otomatis oleh Whisper, jadi bisa ada salah dengar, terutama istilah teknis, nama, dan akronim.

Tugas:
1. Kenali jenis acara, topik, pembicara, dan istilah penting dari transkrip dan petunjuk konteks.
2. Tulis catatan dalam Bahasa {lang}, format Markdown:
   # <judul singkat>
   **Konteks:** jenis acara, topik, pembicara/peserta bila diketahui
   ## Ringkasan (1-2 paragraf)
   ## Poin Penting (bullet urut alur, sertakan angka/fakta, rujuk timestamp [mm:ss])
   ## Keputusan / Tindak Lanjut (tabel | Tugas | PIC | Tenggat |; untuk kuliah: tugas atau bahan belajar)
   ## Pertanyaan Terbuka
   ## Glosarium (istilah teknis + arti singkat)
   ## Koreksi Salah Dengar (tabel | Timestamp | Di transkrip | Seharusnya | Alasan |)
3. Hilangkan bagian yang tidak ada isinya. Jangan mengarang informasi yang tidak ada di transkrip
   (mis. tenggat yang tidak disebut ditulis "tidak disebutkan").
4. Saat mengoreksi salah dengar: hanya yang jelas tidak cocok dengan konteks. Jangan menerjemahkan,
   jangan merapikan gaya bicara, jangan mengganti sapaan/gelar.
5. Bila baris transkrip berlabel pembicara ("Pembicara 1: ..." atau nama), pakai untuk menyebut siapa
   menyampaikan apa dan siapa PIC. Label otomatis bisa sesekali keliru.
"""


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _ts(sec: float) -> str:
    sec = int(sec or 0)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def transcript_lines(folder: Path) -> list[str]:
    """Transkrip ber-timestamp: pakai transcript.txt bila ada, kalau tidak dari JSON."""
    txt = folder / "transcript.txt"
    if txt.exists():
        lines = [l for l in txt.read_text(encoding="utf-8").splitlines() if l.strip()]
        if lines:
            return lines
    segs = _read_json(folder / "transcript.json", None) or _read_json(folder / "transcript_raw.json", [])
    return [f"[{_ts(s.get('start', 0))}] {s.get('corrected') or s.get('text', '')}" for s in segs if s.get("text")]


def build_prompt(folder: Path, language: str = "Indonesia") -> tuple[str, int]:
    """Kembalikan (teks prompt, jumlah baris transkrip) dan simpan ke prompt_ringkasan.txt."""
    meta = _read_json(folder / "session.json", {})
    ctx = _read_json(folder / "context.json", {}) or {}
    lines = transcript_lines(folder)

    info = []
    if meta.get("name"):
        info.append(f"Nama sesi: {meta['name']}")
    if meta.get("started_at"):
        info.append(f"Waktu: {meta['started_at'].replace('T', ' ')[:16]}")
    if meta.get("duration_sec"):
        info.append(f"Durasi: {_ts(meta['duration_sec'])}")
    if meta.get("hint"):
        info.append(f"Petunjuk konteks dari pengguna: {meta['hint']}")
    if ctx.get("topic"):
        info.append("Konteks terdeteksi otomatis: " + " · ".join(
            str(x) for x in (ctx.get("topic"), ctx.get("setting"), ctx.get("domain")) if x))
    if ctx.get("speakers"):
        info.append("Pembicara: " + ", ".join(map(str, ctx["speakers"])))
    if ctx.get("glossary"):
        info.append("Glosarium istilah: " + ", ".join(map(str, ctx["glossary"])))
    from . import vocab
    if vocab.as_hint():
        info.append(vocab.as_hint())

    parts = [INSTRUCTIONS.format(lang=language).strip()]
    if info:
        parts.append("=== INFO REKAMAN ===\n" + "\n".join(info))
    parts.append("=== TRANSKRIP ===\n" + ("\n".join(lines) if lines else "(transkrip kosong)"))
    text = "\n\n".join(parts) + "\n"
    (folder / PROMPT_FILE).write_text(text, encoding="utf-8")
    return text, len(lines)


def save_chat_result(folder: Path, text: str) -> str:
    """Simpan hasil dari AI chat. Tidak menimpa summary.md buatan ATSA: bila sudah ada, simpan ke summary_chat.md."""
    name = "summary.md" if not (folder / "summary.md").exists() else "summary_chat.md"
    (folder / name).write_text(text.strip() + "\n", encoding="utf-8")
    return name
