"""Ekspor pasangan audio/teks untuk fine-tune Whisper; modul ini tidak melatih model."""

from __future__ import annotations

import json
import math
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from . import vocab
from .config import RECORDINGS_DIR, ROOT

FINETUNE_DIR = ROOT / "finetune_data"


def _load_pcm16k(audio_f: Path) -> np.ndarray:
    """audio.wav -> int16 mono 16 kHz. Rekaman ATSA umumnya 48 kHz stereo, jadi di-resample dulu."""
    with wave.open(str(audio_f), "rb") as src:
        if (src.getframerate(), src.getnchannels(), src.getsampwidth()) == (16000, 1, 2):
            return np.frombuffer(src.readframes(src.getnframes()), dtype="<i2")
    from .session import decode_16k
    return (np.clip(decode_16k(audio_f), -1.0, 1.0) * 32767).astype("<i2")


def build_dataset(folders: list[Path] | None = None, output_dir: Path | None = None,
                  include_trusted: bool = False) -> dict:
    """Potong WAV PCM 16 kHz mono, padding 0,2 detik, tanpa mengubah sumber.

    audio.wav format apa pun (mis. 48 kHz stereo) di-resample ke 16 kHz mono.
    Secara default pilih koreksi eksplisit atau teks final yang berbeda dari raw
    (dicocokkan lewat id DAN waktu). include_trusted menambah teks ber-confidence
    >=0,8. Audio keluaran harus 1..30 detik; segmen ucapan <1 detik dilewati.
    Jalur audio metadata relatif terhadap metadata.jsonl, sehingga ekspor bisa dipindah.
    """
    if folders is None:
        folders = sorted(p for p in RECORDINGS_DIR.iterdir() if p.is_dir()) if RECORDINGS_DIR.exists() else []
    output = Path(output_dir) if output_dir else FINETUNE_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output.mkdir(parents=True, exist_ok=False)
    clips = output / "clips"
    clips.mkdir()
    items = vocab.load()
    report = {"folder": str(output.resolve()), "export_id": output.name, "segments": 0,
              "recordings": 0, "corrected_segments": 0, "trusted_segments": 0,
              "skipped_segments": 0, "total_seconds": 0.0, "total_hours": 0.0, "errors": []}
    with (output / "metadata.jsonl").open("w", encoding="utf-8") as metadata:
        for folder in folders:
            folder = Path(folder)
            final_f, audio_f = folder / "transcript.json", folder / "audio.wav"
            if not final_f.exists() or not audio_f.exists():
                continue
            count_before = report["segments"]
            try:
                segments = json.loads(final_f.read_text(encoding="utf-8"))
                if not isinstance(segments, list):
                    raise ValueError("transcript.json harus berupa daftar segmen")
                raw_f = folder / "transcript_raw.json"
                raw = json.loads(raw_f.read_text(encoding="utf-8")) if raw_f.exists() else []
                raw_by_id = {s["id"]: s for s in raw if isinstance(s, dict) and "id" in s}
                pcm = _load_pcm16k(audio_f)
                total_frames = len(pcm)
                for seg in segments:
                    try:
                        start, end = float(seg["start"]), float(seg["end"])
                        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end - start < 1:
                            raise ValueError("waktu segmen tidak valid/terlalu pendek")
                        first = max(0, int((start - 0.2) * 16000))
                        last = min(total_frames, int((end + 0.2) * 16000))
                        duration = (last - first) / 16000
                        # Jangan melatih teks utuh dengan audio sumber yang terpotong.
                        if end > total_frames / 16000 + 0.001 or not 1 <= duration <= 30:
                            raise ValueError("durasi klip di luar batas")
                        before_vocab = seg.get("corrected") or seg.get("text") or ""
                        text = vocab.apply(before_vocab, items).strip()
                        baseline = raw_by_id.get(seg.get("id"))
                        matched = (baseline is not None
                                   and abs(float(baseline["start"]) - start) < 0.01
                                   and abs(float(baseline["end"]) - end) < 0.01)
                        corrected = (bool(seg.get("corrected")) or text != before_vocab.strip()
                                     or (matched and text != baseline.get("text", "").strip()))
                        trusted = include_trusted and 0.8 <= float(seg.get("confidence", 0)) <= 1
                        if not text or not (corrected or trusted):
                            raise ValueError("tanpa koreksi atau kepercayaan yang dipilih")
                    except (KeyError, ValueError, TypeError, AttributeError):
                        report["skipped_segments"] += 1
                        continue
                    frames = pcm[first:last].tobytes()
                    if len(frames) != (last - first) * 2:
                        report["skipped_segments"] += 1
                        continue
                    relative = f"clips/{report['segments']:07d}.wav"
                    with wave.open(str(output / relative), "wb") as clip:
                        clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                        clip.writeframes(frames)
                    metadata.write(json.dumps({"audio": relative, "text": text,
                                               "duration": round(duration, 6), "source_dir": folder.name},
                                              ensure_ascii=False) + "\n")
                    report["segments"] += 1
                    report["corrected_segments" if corrected else "trusted_segments"] += 1
                    report["total_seconds"] += duration
            except (OSError, ValueError, TypeError, KeyError, wave.Error, EOFError) as e:
                report["errors"].append({"source_dir": folder.name, "error": str(e)})
            if report["segments"] > count_before:
                report["recordings"] += 1
    report["total_hours"] = round(report["total_seconds"] / 3600, 6)
    report["total_seconds"] = round(report["total_seconds"], 6)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
