"""Speaker diarization lokal (siapa bicara kapan) dengan sherpa-onnx, tanpa PyTorch dan tanpa internet
setelah model terunduh.

* Live: tiap segmen Whisper diberi embedding suara lalu dikelompokkan secara online (perkiraan cepat).
* Setelah Stop: audio.wav didiarisasi penuh (pyannote segmentation + embedding + clustering), lalu tiap
  segmen transkrip diberi pembicara dengan tumpang-tindih waktu terbesar. Hasil ini menggantikan label live.

Label disimpan sebagai indeks (0, 1, ...) di field "speaker" tiap segmen; nama tampilan ada di
speakers.json pada folder rekaman ({"0": "Pak Budi"}), default "Pembicara 1", "Pembicara 2", ...
"""
from __future__ import annotations

import io
import json
import tarfile
import threading
import urllib.request
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .config import ROOT

MODELS_DIR = ROOT / "models" / "diarization"
SEG_MODEL = MODELS_DIR / "pyannote-segmentation-3.0.int8.onnx"
EMB_MODEL = MODELS_DIR / "wespeaker_en_voxceleb_resnet34_LM.onnx"
_REL = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEG_URL = f"{_REL}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
EMB_URL = f"{_REL}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"
SPEAKERS_FILE = "speakers.json"
SR = 16000

_lock = threading.Lock()
_extractor = None


def available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:
        return False


def models_ready() -> bool:
    return SEG_MODEL.exists() and EMB_MODEL.exists()


def ensure_models(status: Callable[[str], None] = print) -> bool:
    """Unduh model (±34 MB) sekali saja bila belum ada. Kembalikan True bila siap."""
    if models_ready():
        return True
    try:
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        if not SEG_MODEL.exists():
            status("Mengunduh model deteksi pembicara (1/2, ±7 MB)...")
            data = urllib.request.urlopen(SEG_URL, timeout=60).read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as t:
                m = next(x for x in t.getmembers() if x.name.endswith("/model.int8.onnx"))
                tmp = SEG_MODEL.with_suffix(".part")
                tmp.write_bytes(t.extractfile(m).read())
                tmp.replace(SEG_MODEL)
        if not EMB_MODEL.exists():
            status("Mengunduh model deteksi pembicara (2/2, ±27 MB)...")
            tmp = EMB_MODEL.with_suffix(".part")
            urllib.request.urlretrieve(EMB_URL, tmp)
            tmp.replace(EMB_MODEL)
        return True
    except Exception as e:
        status(f"⚠ Model deteksi pembicara gagal diunduh: {e}")
        return False


def _threads() -> int:
    import os
    return max(1, min(4, (os.cpu_count() or 2) // 2))


# --------------------------------------------------------------------------- live (online)
def _get_extractor():
    global _extractor
    with _lock:
        if _extractor is None:
            import sherpa_onnx
            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(EMB_MODEL), num_threads=_threads())
            _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        return _extractor


class LiveSpeakers:
    """Pengelompokan online: embedding tiap potongan dibandingkan dengan centroid pembicara yang sudah ada.
    Cepat tapi kasar; label final dibuat ulang dari audio penuh setelah Stop."""

    MIN_SEC = 1.0

    def __init__(self, num_speakers: int = 0, threshold: float = 0.6):
        self.max_spk = num_speakers if num_speakers > 0 else 8
        self.sim = threshold          # kemiripan kosinus minimum untuk dianggap orang yang sama
        self.centroids: list[np.ndarray] = []
        self.counts: list[int] = []
        self.last: int | None = None
        self.ok = models_ready() and available()

    def assign(self, audio: np.ndarray) -> int | None:
        if not self.ok:
            return None
        if len(audio) < self.MIN_SEC * SR:
            return self.last
        try:
            ex = _get_extractor()
            st = ex.create_stream()
            st.accept_waveform(SR, audio.astype(np.float32))
            st.input_finished()
            if not ex.is_ready(st):
                return self.last
            e = np.asarray(ex.compute(st), dtype=np.float32)
        except Exception as err:
            print(f"[diarize] live gagal: {err}")
            self.ok = False
            return None
        e /= np.linalg.norm(e) + 1e-9
        if self.centroids:
            sims = [float(c @ e) / (np.linalg.norm(c) + 1e-9) for c in self.centroids]
            best = int(np.argmax(sims))
            if sims[best] >= self.sim or len(self.centroids) >= self.max_spk:
                self.centroids[best] = self.centroids[best] + e
                self.counts[best] += 1
                self.last = best
                return best
        self.centroids.append(e.copy())
        self.counts.append(1)
        self.last = len(self.centroids) - 1
        return self.last


# --------------------------------------------------------------------------- offline (final)
def read_wav_16k(path: Path) -> np.ndarray:
    """audio.wav (48 kHz stereo dari mixer, atau format lain) -> float32 mono 16 kHz, dibaca bertahap."""
    from .capture import Decimator3, linear_resample
    with wave.open(str(path), "rb") as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        if sw != 2:
            raise ValueError("WAV harus 16-bit")
        dec = Decimator3() if sr == 48000 else None
        out = []
        while True:
            raw = w.readframes(sr * 30)
            if not raw:
                break
            x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            x = x.reshape(-1, ch)
            if dec is not None:
                x = x if ch == 2 else np.repeat(x, 2, axis=1)
                out.append(dec.process(x))
            else:
                out.append(linear_resample(x.mean(axis=1), sr, SR))
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def diarize(samples: np.ndarray, num_speakers: int = 0, threshold: float = 0.5,
            progress: Callable[[float], None] | None = None) -> list[tuple[float, float, int]]:
    """Kembalikan daftar (mulai, selesai, pembicara) terurut waktu."""
    import sherpa_onnx
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(SEG_MODEL)),
            num_threads=_threads()),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(EMB_MODEL), num_threads=_threads()),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=num_speakers if num_speakers > 0 else -1, threshold=threshold),
        min_duration_on=0.3, min_duration_off=0.5)
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)

    def cb(done, total):
        if progress and total:
            progress(done / total)
        return 0

    res = sd.process(samples, callback=cb).sort_by_start_time()
    return [(float(r.start), float(r.end), int(r.speaker)) for r in res]


def assign(segments: list[dict], turns: list[tuple[float, float, int]]) -> list[dict]:
    """Beri tiap segmen pembicara dengan tumpang-tindih terbesar; nomori ulang sesuai urutan muncul."""
    if not turns:
        return segments
    for s in segments:
        a, b = float(s["start"]), float(s["end"])
        overlap: dict[int, float] = {}
        for t0, t1, spk in turns:
            if t1 <= a:
                continue
            if t0 >= b:
                break
            overlap[spk] = overlap.get(spk, 0.0) + min(b, t1) - max(a, t0)
        if overlap:
            s["speaker"] = max(overlap, key=overlap.get)
        else:   # segmen di celah: ambil giliran terdekat
            mid = (a + b) / 2
            s["speaker"] = min(turns, key=lambda t: min(abs(t[0] - mid), abs(t[1] - mid)))[2]
    return renumber(segments)


def renumber(segments: list[dict]) -> list[dict]:
    order: dict[int, int] = {}
    for s in segments:
        if s.get("speaker") is not None and s["speaker"] not in order:
            order[s["speaker"]] = len(order)
    for s in segments:
        if s.get("speaker") is not None:
            s["speaker"] = order[s["speaker"]]
    return segments


def run_file(wav: Path, segments: list[dict], num_speakers: int = 0, threshold: float = 0.5,
             status: Callable[[str], None] = print) -> list[dict]:
    """Diarisasi penuh satu rekaman dan tempelkan hasilnya ke segmen. Segmen tidak berubah bila gagal."""
    if not segments or not available() or not ensure_models(status):
        return segments
    import time
    t0 = time.perf_counter()
    samples = read_wav_16k(wav)
    status(f"Mendeteksi pembicara ({len(samples) / SR / 60:.0f} menit audio)...")
    last = [0.0]

    def prog(p):
        if p - last[0] >= 0.1:
            last[0] = p
            status(f"Mendeteksi pembicara... {p * 100:.0f}%")

    turns = diarize(samples, num_speakers, threshold, prog)
    segments = assign(segments, turns)
    n = len({s.get("speaker") for s in segments if s.get("speaker") is not None})
    status(f"Terdeteksi {n} pembicara ({time.perf_counter() - t0:.0f} dtk).")
    return segments


# --------------------------------------------------------------------------- nama pembicara
def load_names(folder: Path) -> dict[str, str]:
    try:
        return {str(k): str(v) for k, v in json.loads((folder / SPEAKERS_FILE).read_text(encoding="utf-8")).items() if v}
    except (OSError, ValueError):
        return {}


def save_names(folder: Path, names: dict) -> dict[str, str]:
    clean = {str(k): str(v).strip()[:40] for k, v in names.items() if str(v).strip()}
    (folder / SPEAKERS_FILE).write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    return clean


def label(spk, names: dict[str, str]) -> str:
    return names.get(str(spk)) or f"Pembicara {int(spk) + 1}"


def has_speakers(segments: list[dict]) -> bool:
    return len({s.get("speaker") for s in segments if s.get("speaker") is not None}) > 1
