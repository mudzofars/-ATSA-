"""Tanya lintas rapat: kumpulkan transkrip & ringkasan semua rekaman, pilih bagian yang relevan
(BM25 sederhana, tanpa dependensi/embedding agar tetap lokal), lalu susun bahan untuk AI.

Bila semua transkrip muat dalam anggaran, semuanya dikirim utuh (paling akurat). Bila tidak,
dikirim katalog rapat + ringkasan, ditambah potongan transkrip dengan skor tertinggi.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from .config import RECORDINGS_DIR

STOPWORDS = set("""
yang dan di ke dari ini itu untuk dengan pada adalah ada tidak juga akan sudah atau saya kita kami kamu
anda dia mereka nya ya jadi kalau karena bisa dalam oleh sebagai lebih tapi tetapi seperti apa bagaimana
kapan siapa mana kenapa mengapa berapa sih kan dong deh lah pun saja aja gitu gini nah oke ok iya eh ee
hmm mm the a an of to in is are and or what when who how which was were be been rapat meeting
""".split())

_TOKEN = re.compile(r"[0-9a-zA-ZÀ-ɏ]+")


def _stem(w: str) -> str:
    for suf in ("nya", "lah", "kah", "pun"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    for suf in ("kan", "an", "i"):
        if len(w) > len(suf) + 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in (t.lower() for t in _TOKEN.findall(text)) if w not in STOPWORDS and len(w) > 1]


def _fmt(sec: float) -> str:
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60:02d}:{sec % 60:02d}"


def _read_json(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_meetings(root: Path | None = None) -> list[dict]:
    """Semua rekaman yang punya transkrip, urut dari yang terlama."""
    root = root or RECORDINGS_DIR
    out: list[dict] = []
    if not root.exists():
        return out
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        tf = d / "transcript.json"
        if not tf.exists():
            tf = d / "transcript_raw.json"
        segs = _read_json(tf, []) if tf.exists() else []
        segs = [s for s in segs if isinstance(s, dict) and (s.get("corrected") or s.get("text") or "").strip()]
        summary = ""
        for name in ("summary.md", "summary_chat.md"):
            if (d / name).exists():
                summary = (d / name).read_text(encoding="utf-8", errors="replace").strip()
                break
        if not segs and not summary:
            continue
        meta = _read_json(d / "session.json", {})
        names = _read_json(d / "speakers.json", {})
        multi = len({s.get("speaker") for s in segs if s.get("speaker") is not None}) > 1
        lines = []
        for s in segs:
            text = (s.get("corrected") or s.get("text") or "").strip()
            who = ""
            if multi and s.get("speaker") is not None:
                k = str(s["speaker"])
                who = (names.get(k) or f"Pembicara {int(k) + 1}") + ": "
            lines.append({"start": float(s.get("start") or 0), "end": float(s.get("end") or 0),
                          "line": f"[{_fmt(s.get('start'))}] {who}{text}"})
        title = meta.get("name") or d.name
        date = (meta.get("started_at") or d.name[:10]).replace("T", " ")[:16]
        out.append({"dir": d.name, "name": title, "date": date[:10], "datetime": date,
                    "topic": meta.get("topic") or "", "duration": meta.get("duration_sec") or 0,
                    "summary": summary, "lines": lines})
    return out


def _chunks(m: dict, max_chars: int = 900, max_sec: float = 120) -> list[dict]:
    out, cur = [], []
    for ln in m["lines"]:
        if cur and (sum(len(c["line"]) for c in cur) > max_chars or ln["start"] - cur[0]["start"] > max_sec):
            out.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        out.append(cur)
    return [{"dir": m["dir"], "start": c[0]["start"], "text": "\n".join(x["line"] for x in c)} for c in out]


def _bm25(query: list[str], docs: list[list[str]], k1: float = 1.4, b: float = 0.75) -> list[float]:
    if not docs or not query:
        return [0.0] * len(docs)
    n = len(docs)
    avg = sum(len(d) for d in docs) / n or 1
    df = Counter(t for d in docs for t in set(d))
    scores = []
    for d in docs:
        tf = Counter(d)
        s = 0.0
        for t in set(query):
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        scores.append(s)
    return scores


def build_material(question: str, history: list[dict] | None = None, budget: int = 120_000,
                   meetings: list[dict] | None = None) -> tuple[str, list[dict]]:
    """Susun bahan untuk AI. Mengembalikan (teks bahan, daftar sumber untuk UI)."""
    meetings = load_meetings() if meetings is None else meetings
    if not meetings:
        return "", []
    sources: list[dict] = []
    mid: dict[str, str] = {}
    for i, m in enumerate(meetings, 1):
        mid[m["dir"]] = f"M{i}"
        sources.append({"id": f"M{i}", "kind": "meeting", "dir": m["dir"], "name": m["name"], "date": m["date"]})

    def head(m: dict) -> str:
        q = lambda v: str(v).replace('"', "'")
        return (f'<rapat id="{mid[m["dir"]]}" judul="{q(m["name"])}" tanggal="{m["datetime"]}" '
                f'durasi="{_fmt(m["duration"])}" topik="{q(m["topic"])}">')

    full = sum(len(m["summary"]) + sum(len(x["line"]) + 1 for x in m["lines"]) for m in meetings)
    parts: list[str] = []
    if full <= budget:
        # semua muat: kirim utuh, setiap baris transkrip bisa dirujuk lewat potongan per ~2 menit
        n = 0
        for m in meetings:
            parts.append(head(m))
            if m["summary"]:
                parts.append(f"<ringkasan>\n{m['summary']}\n</ringkasan>")
            for c in _chunks(m):
                n += 1
                sid = f"S{n}"
                sources.append({"id": sid, "kind": "excerpt", "dir": m["dir"], "name": m["name"],
                                "date": m["date"], "start": c["start"]})
                parts.append(f'<potongan id="{sid}">\n{c["text"]}\n</potongan>')
            parts.append("</rapat>")
        return "\n".join(parts), sources

    # tidak muat: katalog + ringkasan (dipotong) + potongan transkrip paling relevan
    sum_budget = budget * 2 // 5
    per = sum_budget // len(meetings)  # terlalu banyak rapat: hanya judul/tanggal/topik
    catalog = []
    for m in meetings:
        s = m["summary"] if per >= 300 else ""
        if len(s) > per:
            s = s[:per].rsplit("\n", 1)[0] + "\n[...]"
        catalog.append(head(m) + (f"\n<ringkasan>\n{s}\n</ringkasan>" if s else "") + "\n</rapat>")
    used = sum(len(c) for c in catalog)

    q = tokens(question + " " + " ".join(h.get("q", "") for h in (history or [])[-2:]))
    chunks = [c for m in meetings for c in _chunks(m)]
    by_dir = {m["dir"]: m for m in meetings}
    docs = [tokens(c["text"] + " " + by_dir[c["dir"]]["name"] + " " + by_dir[c["dir"]]["topic"]) for c in chunks]
    scores = _bm25(q, docs)
    order = sorted(range(len(chunks)), key=lambda i: -scores[i])
    picked: list[int] = []
    room = budget - used
    for i in order:
        if scores[i] <= 0 or room <= 0:
            break
        need = len(chunks[i]["text"]) + 40
        if need > room:
            continue
        picked.append(i)
        room -= need
    picked.sort(key=lambda i: (by_dir[chunks[i]["dir"]]["datetime"], chunks[i]["start"]))
    excerpt_parts = []
    for n, i in enumerate(picked, 1):
        c, m = chunks[i], by_dir[chunks[i]["dir"]]
        sid = f"S{n}"
        sources.append({"id": sid, "kind": "excerpt", "dir": c["dir"], "name": m["name"],
                        "date": m["date"], "start": c["start"]})
        excerpt_parts.append(f'<potongan id="{sid}" rapat="{mid[c["dir"]]}">\n{c["text"]}\n</potongan>')
    material = ("<katalog_rapat>\n" + "\n".join(catalog) + "\n</katalog_rapat>\n\n"
                + "<potongan_transkrip_relevan>\n" + ("\n".join(excerpt_parts) or "(tidak ada yang cocok)")
                + "\n</potongan_transkrip_relevan>")
    return material, sources
