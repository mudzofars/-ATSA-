"""Transkripsi live dengan faster-whisper.

Alur: audio 16 kHz mono -> segmenter berbasis energi (memotong di jeda bicara)
      -> antrean -> worker Whisper -> segmen ber-timestamp.

Konteks yang dideteksi LLM (topik + glosarium istilah) disuntikkan ke Whisper
sebagai `initial_prompt` dan `hotwords`, sehingga istilah khusus/nama orang
lebih jarang salah dengar.
"""

from __future__ import annotations

import os
import queue
import shutil
import sys
import threading
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import diarize, vocab
from .config import ROOT

ASR_SR = 16000
FRAME = 480  # 30 ms


def _add_cuda_dll_dirs() -> None:
    """Daftarkan DLL CUDA dari paket pip nvidia-* (cublas, cudnn) agar ctranslate2 bisa memakai GPU."""
    base = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not base.exists():
        return
    for sub in base.iterdir():
        bin_dir = sub / "bin"
        if bin_dir.is_dir():
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


_add_cuda_dll_dirs()


def _has_cublas() -> bool:
    """cuBLAS tersedia (paket nvidia-cublas-cu12 atau CUDA Toolkit di PATH)? Tanpa ini GPU gagal saat transkripsi."""
    # Jangan pakai shutil.which: sejak Python 3.12.x ia hanya mencocokkan ekstensi PATHEXT (.exe, .bat, ...),
    # sehingga .dll tidak pernah ditemukan dan GPU diam-diam tidak dipakai.
    return any((Path(d) / "cublas64_12.dll").is_file()
               for d in os.environ.get("PATH", "").split(os.pathsep) if d.strip())


def _collapse_repeats(text: str) -> str:
    """Buang kalimat yang terulang berturut-turut (halusinasi umum Whisper)."""
    import re

    parts = re.split(r"(?<=[.!?。])\s+", text)
    out: list[str] = []
    for p in parts:
        key = re.sub(r"\W+", " ", p).strip().lower()
        if out and key and key == re.sub(r"\W+", " ", out[-1]).strip().lower():
            continue
        out.append(p)
    return " ".join(out)


@dataclass
class Segment:
    id: int
    start: float
    end: float
    text: str
    confidence: float          # 0..1, dari avg_logprob
    language: str = ""
    corrected: str | None = None
    words_low: list[str] = field(default_factory=list)
    speaker: int | None = None   # indeks pembicara (perkiraan live; diganti hasil diarisasi final)

    def to_dict(self) -> dict:
        return asdict(self)


_MODEL_CACHE: dict[tuple, object] = {}
_MODEL_LOCK = threading.Lock()

# Salinan model milik ATSA (file biasa, bukan symlink cache HuggingFace). Cache HF di Windows memakai rantai
# symlink yang bisa ditulis ulang aplikasi lain / versi huggingface_hub lain, lalu terbaca "Unable to open
# file 'model.bin'" atau "snapshot incomplete". Dengan salinan sendiri, pemuatan tidak bergantung pada cache itu.
WHISPER_DIR = ROOT / "models" / "whisper"
_WHISPER_FILES = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json",
                  "vocabulary.json", "vocabulary.txt")
_WHISPER_PATTERNS = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]


def _model_dir_ok(d: Path) -> bool:
    try:
        return ((d / "model.bin").stat().st_size > 1_000_000 and (d / "config.json").is_file()
                and (d / "tokenizer.json").is_file()
                and ((d / "vocabulary.json").is_file() or (d / "vocabulary.txt").is_file()))
    except OSError:
        return False


def _fill_from_hf_cache(repo: str, dst: Path) -> bool:
    """Isi dst dari cache HF yang sudah ada: hardlink (tanpa tambahan ruang disk) atau salin."""
    from huggingface_hub import snapshot_download
    try:
        snap = Path(snapshot_download(repo, local_files_only=True, allow_patterns=_WHISPER_PATTERNS))
    except Exception as e:
        print(f"[whisper] cache HF tidak terbaca ({e})")
        return False
    for name in _WHISPER_FILES:
        src = snap / name
        if not os.path.lexists(src):
            continue
        real = Path(os.path.realpath(src))
        try:
            os.link(real, dst / name)
        except OSError:
            shutil.copyfile(real, dst / name)
    return _model_dir_ok(dst)


def local_model_path(model_name: str, status: Callable[[str], None] | None = None) -> str:
    """Path folder model berisi file biasa. Diisi sekali dari cache HF (hardlink) atau unduhan langsung."""
    if Path(model_name).is_dir():
        return model_name
    from faster_whisper.utils import _MODELS
    repo = _MODELS.get(model_name, model_name)
    dst = WHISPER_DIR / model_name.replace("/", "--")
    if _model_dir_ok(dst):
        return str(dst)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        if not _fill_from_hf_cache(repo, tmp):
            from huggingface_hub import snapshot_download
            if status:
                status(f"Mengunduh model Whisper {model_name} (sekali saja)...")
            for f in tmp.iterdir():
                f.unlink()
            snapshot_download(repo, local_dir=str(tmp), allow_patterns=_WHISPER_PATTERNS)
            shutil.rmtree(tmp / ".cache", ignore_errors=True)
        if not _model_dir_ok(tmp):
            raise RuntimeError(f"file model {model_name} tidak lengkap")
        shutil.rmtree(dst, ignore_errors=True)
        os.replace(tmp, dst)
        print(f"[whisper] model {model_name} siap di {dst}")
        return str(dst)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def load_whisper(model_name: str = "auto", device: str = "auto",
                 status: Callable[[str], None] | None = None):
    """Muat model sekali saja (cache). 'auto': GPU -> large-v3-turbo fp16, CPU -> small int8."""
    from faster_whisper import WhisperModel
    import ctranslate2

    if device == "auto":
        device = "cuda" if ctranslate2.get_cuda_device_count() > 0 and _has_cublas() else "cpu"
    if model_name == "auto":
        model_name = "large-v3-turbo" if device == "cuda" else "small"
    compute = "float16" if device == "cuda" else "int8"
    key = (model_name, device, compute)
    with _MODEL_LOCK:
        if key not in _MODEL_CACHE:
            print(f"[whisper] memuat model {model_name} di {device} ({compute}) ...")
            try:
                path = local_model_path(model_name, status)
                try:
                    _MODEL_CACHE[key] = WhisperModel(path, device=device, compute_type=compute)
                except Exception as e_load:
                    if "model.bin" in str(e_load) and Path(path).parent == WHISPER_DIR:
                        # salinan rusak (mis. unduhan terputus): buang dan isi ulang sekali
                        print(f"[whisper] salinan model rusak ({e_load}); mengisi ulang...")
                        shutil.rmtree(path, ignore_errors=True)
                        path = local_model_path(model_name, status)
                        _MODEL_CACHE[key] = WhisperModel(path, device=device, compute_type=compute)
                    else:
                        raise
            except Exception as e:
                if device == "cuda" and "model.bin" not in str(e):
                    print(f"[whisper] GPU gagal ({e}); beralih ke CPU")
                    return load_whisper("small" if model_name == "large-v3-turbo" else model_name, "cpu", status)
                raise
        return _MODEL_CACHE[key], model_name, device


def drop_model(model_name: str, device: str) -> None:
    """Buang model dari cache (mis. setelah error CUDA saat transkripsi) agar bisa dimuat ulang."""
    with _MODEL_LOCK:
        for k in [k for k in _MODEL_CACHE if k[0] == model_name and k[1] == device]:
            _MODEL_CACHE.pop(k, None)


class Segmenter:
    """Memotong stream audio menjadi potongan ucapan di titik jeda (silence)."""

    def __init__(self, on_chunk: Callable[[float, np.ndarray], None],
                 min_len=2.5, max_len=18.0, silence_cut=0.6):
        self.on_chunk = on_chunk
        self.min_len, self.max_len, self.silence_cut = min_len, max_len, silence_cut
        self.buf = np.zeros(0, dtype=np.float32)
        self.chunk: list[np.ndarray] = []
        self.chunk_frames = 0
        self.chunk_start = 0.0
        self.t = 0.0                 # waktu (detik) frame berikutnya
        self.noise_db = -60.0
        self.silent_run = 0
        self.speech_frames = 0
        self.frame_db: list[float] = []

    def push(self, audio: np.ndarray) -> None:
        self.buf = np.concatenate([self.buf, audio])
        n = len(self.buf) // FRAME
        for i in range(n):
            self._frame(self.buf[i * FRAME:(i + 1) * FRAME])
        self.buf = self.buf[n * FRAME:]

    def _frame(self, f: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(f * f)) + 1e-9)
        db = 20 * np.log10(rms)
        # estimasi noise floor adaptif
        self.noise_db = min(db, self.noise_db + 0.02) if db < self.noise_db + 3 else self.noise_db + 0.005
        threshold = max(self.noise_db + 9, -52)
        is_speech = db > threshold

        if not self.chunk:
            self.chunk_start = self.t
        self.chunk.append(f)
        self.chunk_frames += 1
        self.frame_db.append(db)
        self.t += FRAME / ASR_SR
        if is_speech:
            self.speech_frames += 1
            self.silent_run = 0
        else:
            self.silent_run += 1

        length = self.chunk_frames * FRAME / ASR_SR
        silence = self.silent_run * FRAME / ASR_SR
        if length >= self.min_len and silence >= self.silence_cut:
            self._emit()
        elif length >= self.max_len:
            # potong di frame paling sunyi pada 2 detik terakhir
            tail = int(2.0 * ASR_SR / FRAME)
            dbs = self.frame_db[-tail:]
            cut = len(self.chunk) - tail + int(np.argmin(dbs)) + 1
            self._emit(cut)
        elif not self.speech_frames and length >= 5:
            self._reset(self.t)  # buang keheningan panjang

    def _reset(self, start: float) -> None:
        self.chunk, self.frame_db = [], []
        self.chunk_frames = self.speech_frames = self.silent_run = 0
        self.chunk_start = start

    def _emit(self, cut: int | None = None) -> None:
        cut = len(self.chunk) if cut is None else cut
        head, rest = self.chunk[:cut], self.chunk[cut:]
        rest_db = self.frame_db[cut:]
        if self.speech_frames >= 8 and head:
            self.on_chunk(self.chunk_start, np.concatenate(head))
        new_start = self.chunk_start + cut * FRAME / ASR_SR
        self._reset(new_start)
        if rest:
            self.chunk, self.frame_db = rest, rest_db
            self.chunk_frames = len(rest)
            self.speech_frames = sum(1 for d in rest_db if d > max(self.noise_db + 9, -52))

    def flush(self) -> None:
        if self.chunk and self.speech_frames >= 8:
            self.on_chunk(self.chunk_start, np.concatenate(self.chunk))
        self._reset(self.t)


class LiveTranscriber:
    def __init__(self, cfg: dict, on_segment: Callable[[Segment], None],
                 on_status: Callable[[str], None] | None = None):
        self.cfg = cfg
        self.on_segment = on_segment
        self.on_status = on_status or (lambda s: None)
        self.q: queue.Queue = queue.Queue()
        self.segments: list[Segment] = []
        self.segmenter = Segmenter(lambda st, a: self.q.put((st, a)))
        self.glossary: list[str] = []
        self.vocab: list[dict] = vocab.load()   # kamus pribadi pengguna (selalu diprioritaskan)
        self.topic_hint: str = ""
        self.language = None if cfg.get("language", "auto") == "auto" else cfg["language"]
        self.detected_language = ""
        self._worker = threading.Thread(target=self._run, daemon=True, name="whisper")
        self._stop = False
        self._finishing = False
        self.max_attempts = 0          # 0 = coba terus (rekaman live); impor memakai batas
        self.load_failed = False
        self.model = None
        self.model_name = ""
        self.device = ""
        self.speakers = (diarize.LiveSpeakers(int(cfg.get("num_speakers") or 0), float(cfg.get("diarize_live_sim", 0.6)))
                         if cfg.get("diarization", True) else None)

    # ---- dipanggil oleh session ----
    def start(self) -> None:
        self._worker.start()

    def push_audio(self, audio_16k: np.ndarray) -> None:
        self.segmenter.push(audio_16k)

    def set_context(self, topic: str, glossary: list[str]) -> None:
        self.topic_hint = topic
        self.glossary = [g for g in glossary if g][:40]

    def set_vocab(self, items: list[dict]) -> None:
        self.vocab = list(items)

    def _terms(self) -> list[str]:
        """Istilah untuk Whisper: kamus pengguna dulu, lalu glosarium dari AI (tanpa duplikat)."""
        seen, out = set(), []
        for t in vocab.terms(self.vocab)[:30] + self.glossary:
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
        return out[:50]

    def relabel(self, items: list[dict]) -> list[Segment]:
        """Terapkan koreksi kamus ke segmen yang sudah ada; kembalikan segmen yang berubah."""
        changed = []
        for s in list(self.segments):
            new = vocab.apply(s.text, items)
            if new != s.text:
                s.text = new
                changed.append(s)
        return changed

    def finish(self, timeout: float = 600) -> None:
        self._finishing = True
        self.segmenter.flush()
        self.q.put(None)
        self._worker.join(timeout=timeout)

    def pending(self) -> int:
        return self.q.qsize()

    # ---- worker ----
    def _prompt(self) -> str:
        parts = []
        if self.topic_hint:
            parts.append(f"Topik: {self.topic_hint}.")
        terms = self._terms()
        if terms:
            parts.append("Istilah: " + ", ".join(terms) + ".")
        tail = " ".join(s.text for s in self.segments[-3:])[-300:]
        if tail:
            parts.append(tail)
        return " ".join(parts)[-800:]

    def _load(self, device: str | None = None) -> bool:
        """Muat Whisper; bila gagal, coba lagi otomatis (audio tetap mengantre, tidak ada yang hilang)."""
        delays = [3, 5, 10, 20, 30]
        attempt = 0
        while True:
            attempt += 1
            self.on_status("Memuat model Whisper..." if attempt == 1 else f"Memuat ulang Whisper (percobaan {attempt})...")
            try:
                self.model, self.model_name, self.device = load_whisper(
                    self.cfg.get("whisper_model", "auto"), device or self.cfg.get("whisper_device", "auto"),
                    self.on_status)
                self.on_status(f"Whisper siap: {self.model_name} ({self.device})"
                               + (f" · {self.q.qsize()} potongan audio menunggu" if self.q.qsize() else ""))
                return True
            except Exception as e:
                wait = delays[min(attempt - 1, len(delays) - 1)]
                if self.max_attempts and attempt >= self.max_attempts:
                    self.on_status(f"⚠ Whisper gagal dimuat: {e}")
                    return False
                if self._finishing and attempt >= 3:
                    self.on_status(f"⚠ Whisper gagal dimuat: {e}. Audio tetap tersimpan di audio.wav; "
                                   "impor file itu nanti untuk mentranskripsi ulang.")
                    return False
                self.on_status(f"⚠ Whisper gagal dimuat ({e}). Mencoba lagi dalam {wait} detik; rekaman tetap berjalan.")
                time.sleep(wait)

    def _run(self) -> None:
        if not self._load():
            self.load_failed = True
            while self.q.get() is not None:   # kosongkan antrean agar finish() tidak menunggu
                pass
            return
        while True:
            item = self.q.get()
            if item is None:
                break
            start, audio = item
            try:
                self._transcribe(start, audio)
            except Exception as e:
                msg = str(e)
                if self.device == "cuda" and any(k in msg.lower() for k in ("cuda", "cublas", "cudnn", "out of memory")):
                    # GPU bermasalah di tengah jalan: pindah ke CPU dan ulangi potongan ini
                    self.on_status(f"⚠ GPU error ({msg[:120]}); beralih ke CPU...")
                    drop_model(self.model_name, "cuda")
                    if self._load("cpu"):
                        try:
                            self._transcribe(start, audio)
                        except Exception as e2:
                            self.on_status(f"Error transkripsi: {e2}")
                else:
                    self.on_status(f"Error transkripsi: {e}")

    def _transcribe(self, offset: float, audio: np.ndarray) -> None:
        t0 = time.perf_counter()
        segs, info = self.model.transcribe(
            audio,
            language=self.language or (self.detected_language or None),
            beam_size=int(self.cfg.get("beam_size", 5)),
            initial_prompt=self._prompt() or None,
            hotwords=", ".join(self._terms()) or None,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400},
            condition_on_previous_text=False,
            repetition_penalty=1.1,
            word_timestamps=True,
        )
        for s in segs:
            text = vocab.apply(_collapse_repeats(s.text.strip()), self.vocab)
            if not text:
                continue
            conf = float(np.exp(max(s.avg_logprob, -5)))
            low = [w.word.strip() for w in (s.words or []) if w.probability < 0.45]
            spk = None
            if self.speakers and self.speakers.ok:
                spk = self.speakers.assign(audio[int(s.start * ASR_SR):int(s.end * ASR_SR)])
            seg = Segment(id=len(self.segments), start=round(offset + s.start, 2),
                          end=round(offset + s.end, 2), text=text,
                          confidence=round(conf, 3), language=info.language, words_low=low, speaker=spk)
            self.segments.append(seg)
            self.on_segment(seg)
        # kunci bahasa setelah deteksi yang yakin, agar tidak "loncat" bahasa
        if not self.language and not self.detected_language and info.language_probability > 0.8:
            self.detected_language = info.language
        rtf = (time.perf_counter() - t0) / max(len(audio) / ASR_SR, 0.1)
        self.on_status(f"Transkripsi berjalan ({self.model_name}/{self.device}, RTF {rtf:.2f}, antrean {self.q.qsize()})")
