"""Satu sesi rekaman: Sumber -> Mixer -> (WAV + Whisper live) -> Konteks live -> Koreksi -> Ringkasan."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from . import diarize, vocab
from .capture import Mixer, MicSource, ProcessLoopbackSource, Source
from .config import RECORDINGS_DIR
from .llm import ClaudeEngine, LLMUnavailable, apply_corrections, make_engine
from .transcriber import LiveTranscriber, Segment

SPEAKER_SUGGESTIONS_FILE = "speaker_suggestions.json"
_speaker_lock = threading.RLock()


def load_speaker_suggestions(folder: Path) -> list[dict]:
    """Baca usulan yang masih berlaku untuk label tanpa nama pengguna."""
    try:
        items = json.loads((folder / SPEAKER_SUGGESTIONS_FILE).read_text(encoding="utf-8"))
        names = diarize.load_names(folder)
        return [s for s in items if isinstance(s, dict)
                and re.fullmatch(r"Pembicara [1-9]\d*", s.get("speaker_label", ""))
                and str(int(s["speaker_label"].split()[-1]) - 1) not in names]
    except (OSError, ValueError, TypeError):
        return []


def suggest_saved_speakers(folder: Path, segments: list[dict], context: dict, cfg: dict,
                           emit: Callable, llm=None) -> None:
    """Tahap tambahan opsional; kegagalannya tidak boleh menggagalkan tahap AI lain."""
    try:
        with _speaker_lock:
            if (folder / SPEAKER_SUGGESTIONS_FILE).exists():
                # Label bisa berubah setelah diarisasi ulang; jangan pertahankan usulan lama bila AI gagal.
                _write_json(folder, SPEAKER_SUGGESTIONS_FILE, [])
                emit("speaker_suggestions", {"dir": folder.name, "suggestions": []})
        if cfg.get("llm_preset") == "manual":
            return
        suggestions = []
        names = diarize.load_names(folder)
        pending = {str(s["speaker"]) for s in segments if s.get("speaker") is not None} - names.keys()
        if diarize.has_speakers(segments) and pending:
            engine = llm if llm is not None else make_engine(cfg)
            suggestions = engine.suggest_speaker_names(transcript_lines(segments), names, context)
        with _speaker_lock:
            # Nama bisa berubah saat panggilan AI masih berjalan.
            names = diarize.load_names(folder)
            suggestions = [s for s in suggestions
                           if str(int(s["speaker_label"].split()[-1]) - 1) not in names]
            _write_json(folder, SPEAKER_SUGGESTIONS_FILE, suggestions)
        emit("speaker_suggestions", {"dir": folder.name, "suggestions": suggestions})
    except Exception as e:
        logging.getLogger(__name__).warning("Usulan nama pembicara gagal: %s", e)
        emit("status", {"message": f"Usulan nama pembicara gagal: {e}"})


def review_speaker_suggestion(folder: Path, label: str, action: str) -> tuple[list[dict], dict]:
    """Terima/abaikan satu usulan; nama selalu diambil dari berkas usulan, bukan input klien."""
    with _speaker_lock:
        suggestions = load_speaker_suggestions(folder)
        item = next((s for s in suggestions if s["speaker_label"] == label), None)
        if item is None:
            raise ValueError("Usulan tidak ditemukan atau pembicara sudah diberi nama.")
        names = diarize.load_names(folder)
        if action == "accept":
            names = rename_speakers(folder, {str(int(label.split()[-1]) - 1): item["name"]})
        suggestions = [s for s in suggestions if s["speaker_label"] != label]
        _write_json(folder, SPEAKER_SUGGESTIONS_FILE, suggestions)
        return suggestions, names


def fmt_ts(sec: float, srt: bool = False) -> str:
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    if srt:
        ms = int(round((sec - int(sec)) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:40] or "rekaman"


class RecordingSession:
    def __init__(self, cfg: dict, sources: list[dict], name: str, hint: str,
                 emit: Callable[[str, dict], None], import_file: str | None = None):
        self.cfg = dict(cfg)
        self.emit = emit
        self.hint = hint.strip()
        self.name = name.strip() or "Rekaman"
        self.started_at = datetime.now()
        self.dir: Path = RECORDINGS_DIR / f"{self.started_at:%Y-%m-%d_%H%M%S}_{slug(self.name)}"
        self.state = "idle"
        self.context: dict = {}
        self.source_specs = sources
        self._ctx_last = 0.0
        self._ctx_seg_mark = 0
        self._ctx_busy = False
        self._ctx_stop = threading.Event()

        self.llm_error = ""
        try:
            if self.cfg.get("llm_preset") == "manual":
                # Mode manual: tanpa API sama sekali; hasil transkrip dikirim sendiri ke AI chat gratis.
                self.llm = None
                self.emit("status", {"message": "Mode manual: tanpa API. Setelah Stop, kirim transkrip ke ChatGPT/Gemini/Claude."})
            else:
                self.llm: ClaudeEngine | None = make_engine(self.cfg)
        except LLMUnavailable as e:
            self.llm = None
            self.llm_error = f"AI tidak aktif: {e}"
            self.emit("status", {"message": f"⚠ {self.llm_error}. Rekaman & transkrip tetap jalan; "
                                            "setelah selesai bisa klik 'Proses ulang AI'."})

        self.transcriber = LiveTranscriber(self.cfg, self._on_segment, lambda m: self.emit("status", {"message": m}))
        if self.hint:
            self.transcriber.set_context(self.hint, [])
        # Impor file: tanpa sumber/mixer; file yang di-upload disimpan sementara di folder rekaman
        self.import_file = import_file
        self.import_path: Path | None = (self.dir / ("_upload" + Path(import_file).suffix.lower())) if import_file else None
        self._duration = 0.0
        self.sources: list[Source] = [self._make_source(s) for s in sources]
        self.mixer = None if import_file else Mixer(self.sources, self.dir / "audio.wav", self.transcriber.push_audio,
                                                     lambda lv: self.emit("levels", lv))

    # ----------------------------------------------------------------- setup
    @staticmethod
    def _make_source(spec: dict) -> Source:
        gain = float(spec.get("gain", 1.0))
        kind = spec["kind"]
        if kind == "system":
            # Semua audio sistem KECUALI proses ATSA sendiri (menghindari feedback)
            return ProcessLoopbackSource("system", spec.get("label", "Sistem"), int(spec["pid"]), "exclude", gain)
        if kind == "app":
            return ProcessLoopbackSource(spec["id"], spec.get("label", "App"), int(spec["pid"]), "include", gain)
        if kind == "mic":
            return MicSource(spec["id"], spec.get("label", "Mic"), int(spec["device"]), gain)
        raise ValueError(f"Jenis sumber tidak dikenal: {kind}")

    def set_gain(self, sid: str, gain: float | None = None, muted: bool | None = None) -> None:
        for s in self.sources:
            if s.id == sid:
                if gain is not None:
                    s.gain = float(gain)
                if muted is not None:
                    s.muted = bool(muted)

    # ----------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.transcriber.start()
        self.mixer.start()
        self.state = "recording"
        self.emit("state", {"state": self.state, "dir": self.dir.name})
        threading.Thread(target=self._context_loop, daemon=True, name="context").start()
        if self.transcriber.speakers and not self.transcriber.speakers.ok and diarize.available():
            threading.Thread(target=self._prepare_diarize, daemon=True, name="diarize-models").start()

    def _prepare_diarize(self) -> None:
        if diarize.ensure_models(lambda m: self.emit("status", {"message": m})):
            self.transcriber.speakers.ok = True

    # ----------------------------------------------------------------- impor file
    def start_import(self) -> None:
        """Proses file audio/video yang sudah ada: decode -> audio.wav -> Whisper -> pembicara -> AI."""
        self.state = "processing"
        self.emit("state", {"state": self.state, "dir": self.dir.name, "import": True})
        self.transcriber.max_attempts = 4   # impor: jangan menunggu selamanya bila Whisper tak bisa dimuat
        self.transcriber.start()
        threading.Thread(target=self._run_import, daemon=True, name="import").start()

    def _run_import(self) -> None:
        status = lambda m: self.emit("status", {"message": m})
        try:
            self.emit("stage", {"stage": "transcribe"})
            status(f"Membaca {self.import_file}...")
            try:
                audio = decode_16k(self.import_path)
            except Exception as e:
                raise ValueError(f"File tidak bisa dibaca sebagai audio/video ({getattr(e, 'strerror', None) or e})") from e
            if len(audio) < 16000:
                raise ValueError("File tidak berisi audio (atau kurang dari 1 detik).")
            self._duration = len(audio) / 16000
            with wave.open(str(self.dir / "audio.wav"), "wb") as w:   # salinan 16 kHz mono untuk diputar & diarisasi
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
            try:
                self.import_path.unlink()
            except OSError:
                pass
            threading.Thread(target=self._context_loop, daemon=True, name="context").start()
            if self.transcriber.speakers and not self.transcriber.speakers.ok and diarize.available():
                self._prepare_diarize()
            total, block, last = len(audio), 16000 * 10, -1
            for i in range(0, total, block):
                while self.transcriber.pending() > 2 and self.transcriber._worker.is_alive():
                    time.sleep(0.2)
                self.transcriber.push_audio(audio[i:i + block])
                pct = int(min(i + block, total) * 100 / total)
                if pct // 5 != last:
                    last = pct // 5
                    self.emit("import_progress", {"pct": pct, "pos": min(i + block, total) / 16000, "dur": self._duration})
            tr = self.transcriber
            while tr.model is None and not tr.load_failed and tr._worker.is_alive():
                time.sleep(0.2)
            if tr.load_failed or tr.model is None:
                raise RuntimeError("model Whisper tidak bisa dimuat. Tutup ATSA lalu buka lagi, kemudian impor ulang.")
            self._finalize()
        except Exception as e:
            self.state = "error"
            self._ctx_stop.set()
            self.emit("error", {"message": f"Impor gagal: {e}"})
            self.emit("state", {"state": self.state})
            if self.transcriber._worker.is_alive():
                self.transcriber.finish(timeout=5)
            # folder impor yang gagal sebelum ada transkrip tidak berguna: hapus (hanya berisi salinan upload)
            if not (self.dir / "transcript.json").exists():
                import shutil
                shutil.rmtree(self.dir, ignore_errors=True)

    def pause(self, paused: bool) -> None:
        self.mixer.paused = paused
        self.state = "paused" if paused else "recording"
        self.emit("state", {"state": self.state})

    def stop(self) -> None:
        if self.state not in ("recording", "paused"):
            return
        self.state = "processing"
        self.emit("state", {"state": self.state})
        threading.Thread(target=self._finalize, daemon=True, name="finalize").start()

    # ----------------------------------------------------------------- live
    def _on_segment(self, seg: Segment) -> None:
        self.emit("segment", seg.to_dict())

    def _context_loop(self) -> None:
        interval = float(self.cfg.get("context_interval_sec", 90))
        while not self._ctx_stop.wait(3):
            segs = self.transcriber.segments
            new = len(segs) - self._ctx_seg_mark
            # Update pertama lebih cepat (setelah ~5 segmen), selanjutnya per interval
            due = (not self.context and new >= 5) or (new >= 3 and time.time() - self._ctx_last >= interval)
            if due and self.llm and self.llm.model_live and not self._ctx_busy:
                self._update_context()

    def _update_context(self) -> None:
        self._ctx_busy = True
        try:
            segs = self.transcriber.segments
            self._ctx_seg_mark = len(segs)
            tail = "\n".join(transcript_lines([s.to_dict() for s in segs[-60:]], diarize.load_names(self.dir)))
            ctx = self.llm.detect_context(tail, self.context or None, vocab.with_hint(self.hint))
            self.context = ctx
            self.transcriber.set_context(ctx.get("topic", ""), ctx.get("glossary", []))
            self.emit("context", ctx)
        except Exception as e:
            self.emit("status", {"message": f"Deteksi konteks gagal: {e}"})
        finally:
            self._ctx_last = time.time()
            self._ctx_busy = False

    def teach(self, item: dict) -> int:
        """Koreksi dari pengguna saat live: terapkan ke segmen lama & berikutnya, dan ke Whisper."""
        self.transcriber.set_vocab(vocab.load())
        changed = self.transcriber.relabel([item])
        for s in changed:
            self.emit("segment", s.to_dict())
        return len(changed)

    # ----------------------------------------------------------------- akhir
    def _finalize(self) -> None:
        try:
            if self.mixer:
                self.mixer.stop()
                duration = self.mixer.duration
                self.emit("status", {"message": f"Rekaman disimpan ({fmt_ts(duration)}). Menyelesaikan transkripsi..."})
            else:
                duration = self._duration
                self.emit("status", {"message": "Menyelesaikan transkripsi..."})
            self.emit("stage", {"stage": "transcribe"})
            self.transcriber.finish()
            self._ctx_stop.set()
            segments = [s.to_dict() for s in self.transcriber.segments]
            if self.cfg.get("diarization", True) and segments:
                self.emit("stage", {"stage": "speakers"})
                try:
                    segments = diarize.run_file(self.dir / "audio.wav", segments, int(self.cfg.get("num_speakers") or 0),
                                                float(self.cfg.get("diarize_threshold", 0.5)),
                                                lambda m: self.emit("status", {"message": m}))
                    self.emit("speakers", {"segments": segments, "names": diarize.load_names(self.dir)})
                except Exception as e:
                    self.emit("status", {"message": f"⚠ Deteksi pembicara gagal: {e}"})
            self._write_json("transcript_raw.json", segments)

            segments, corrections, self.context, summary, llm_error = run_ai(
                self.llm, self.dir, segments, self.context, vocab.with_hint(self.hint), self.cfg, self.emit)
            if not segments:
                self.emit("status", {"message": "Tidak ada ucapan yang terdeteksi dalam rekaman."})

            meta = {
                "name": self.name, "hint": self.hint, "started_at": self.started_at.isoformat(),
                "duration_sec": round(duration, 2),
                "sources": [s.label for s in self.sources] or [f"File: {self.import_file}"],
                "source_file": self.import_file,
                "whisper_model": self.transcriber.model_name, "device": self.transcriber.device,
                "language": self.transcriber.detected_language or self.cfg.get("language"),
                "llm_model_live": self.llm.model_live if self.llm else None,
                "llm_model_final": self.llm.model_final if self.llm else None,
                "segments": len(segments), "corrections": len(corrections),
                "topic": self.context.get("topic", ""),
                "llm_preset": self.cfg.get("llm_preset"),
                "llm_error": llm_error or self.llm_error,
            }
            self._write_json("session.json", meta)
            self.state = "done"
            self.emit("stage", {"stage": "done"})
            self.emit("done", {"dir": self.dir.name, "meta": meta, "has_summary": bool(summary)})
        except Exception as e:
            self.state = "error"
            self.emit("error", {"message": f"Gagal menyelesaikan sesi: {e}"})
        finally:
            self.emit("state", {"state": self.state})

    def _write_json(self, name: str, data) -> None:
        _write_json(self.dir, name, data)


def decode_16k(path: Path) -> np.ndarray:
    """Decode audio/video apa pun yang didukung FFmpeg (PyAV) -> float32 mono 16 kHz."""
    import av
    chunks: list[np.ndarray] = []
    with av.open(str(path)) as c:
        if not c.streams.audio:
            raise ValueError("tidak ada trek audio")
        st = c.streams.audio[0]
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in c.decode(st):
            for f in rs.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None):
            chunks.append(f.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def _write_json(folder: Path, name: str, data) -> None:
    (folder / name).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def transcript_lines(segments: list[dict], names: dict | None = None, corrected: bool = True) -> list[str]:
    """Baris '[mm:ss] Pembicara 1: teks'; label hanya bila terdeteksi lebih dari satu pembicara."""
    multi = diarize.has_speakers(segments)
    out = []
    for s in segments:
        text = (s.get("corrected") if corrected else None) or s["text"]
        who = f"{diarize.label(s['speaker'], names or {})}: " if multi and s.get("speaker") is not None else ""
        out.append(f"[{fmt_ts(s['start'])}] {who}{text}")
    return out


def write_transcripts(folder: Path, segments: list[dict]) -> list[str]:
    """transcript.json/.txt/.srt dari segmen (memakai teks koreksi bila ada). Kembalikan baris teks."""
    _write_json(folder, "transcript.json", segments)
    names = diarize.load_names(folder)
    lines = transcript_lines(segments, names)
    (folder / "transcript.txt").write_text("\n".join(lines), encoding="utf-8")
    multi = diarize.has_speakers(segments)

    def body(s: dict) -> str:
        who = f"{diarize.label(s['speaker'], names)}: " if multi and s.get("speaker") is not None else ""
        return who + (s.get("corrected") or s["text"])

    srt = [f"{i}\n{fmt_ts(s['start'], True)} --> {fmt_ts(s['end'], True)}\n{body(s)}\n"
           for i, s in enumerate(segments, 1)]
    (folder / "transcript.srt").write_text("\n".join(srt), encoding="utf-8")
    return lines


def run_ai(llm, folder: Path, segments: list[dict], context: dict, hint: str, cfg: dict,
           emit: Callable[[str, dict], None]):
    """Konteks final -> koreksi -> tulis transkrip -> ringkasan. Tiap tahap berdiri sendiri: bila satu
    gagal, tahap berikutnya tetap dicoba. Kembalikan (segments, corrections, context, summary, error)."""
    corrections: list[dict] = []
    errors: list[str] = []
    if llm and segments:
        emit("stage", {"stage": "context"})
        emit("status", {"message": "Mendeteksi konteks final & mengoreksi salah dengar..."})
        try:
            full_tail = "\n".join(transcript_lines(segments[-200:], diarize.load_names(folder), corrected=False))
            context = llm.detect_context(full_tail, context or None, hint)
            emit("context", context)
        except Exception as e:
            errors.append(f"Deteksi konteks gagal: {e}")
            emit("status", {"message": f"⚠ {errors[-1]}"})
        try:
            raw_corr = llm.correct(segments, context, hint)
            segments, corrections = apply_corrections(segments, raw_corr)
            for s in segments:   # kamus pengguna selalu menang atas usulan AI
                if s.get("corrected"):
                    s["corrected"] = vocab.apply(s["corrected"])
            emit("corrections", {"items": corrections, "segments": segments})
        except Exception as e:
            errors.append(f"Koreksi gagal, memakai transkrip mentah: {e}")
            emit("status", {"message": f"⚠ {errors[-1]}"})

    _write_json(folder, "corrections.json", corrections)
    _write_json(folder, "context.json", context)
    text_lines = write_transcripts(folder, segments)
    if llm:
        suggest_saved_speakers(folder, segments, context, cfg, emit, llm)

    summary = ""
    if llm and segments:
        emit("stage", {"stage": "summary"})
        emit("status", {"message": "Membuat ringkasan..."})
        try:
            summary = llm.summarize("\n".join(text_lines), context, hint, cfg.get("summary_language", "Indonesia"),
                                    lambda d: emit("summary_delta", {"text": d}))
            (folder / "summary.md").write_text(summary, encoding="utf-8")
        except Exception as e:
            errors.append(f"Ringkasan gagal: {e}")
            emit("status", {"message": f"⚠ {errors[-1]}"})
    if errors:
        emit("status", {"message": "Sebagian proses AI gagal. Klik 'Proses ulang AI' untuk mencoba lagi."})
    return segments, corrections, context, summary, "; ".join(errors)


def teach_saved(folder: Path, item: dict) -> list[dict]:
    """Terapkan satu koreksi kamus ke rekaman tersimpan (transcript.json/.txt/.srt)."""
    f = folder / "transcript.json"
    segments = json.loads(f.read_text(encoding="utf-8"))
    changed = 0
    for s in segments:
        for k in ("text", "corrected"):
            if s.get(k):
                new = vocab.apply(s[k], [item])
                if new != s[k]:
                    s[k] = new
                    changed += 1
    if changed:
        write_transcripts(folder, segments)
    return segments


def reprocess(folder: Path, cfg: dict, emit: Callable[[str, dict], None]) -> None:
    """Jalankan ulang tahap AI pada rekaman tersimpan (dari transcript_raw.json)."""
    try:
        segments = json.loads((folder / "transcript_raw.json").read_text(encoding="utf-8"))
        items = vocab.load()
        for s in segments:
            s["text"] = vocab.apply(s["text"], items)
        meta_f = folder / "session.json"
        meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
        llm = make_engine(cfg)
        emit("state", {"state": "processing", "dir": folder.name})
        emit("status", {"message": f"Memproses ulang dengan AI ({cfg.get('llm_preset')})..."})
        segments, corrections, context, summary, err = run_ai(
            llm, folder, segments, {}, vocab.with_hint(meta.get("hint", ""), items), cfg, emit)
        meta.update({"llm_model_live": llm.model_live, "llm_model_final": llm.model_final,
                     "llm_preset": cfg.get("llm_preset"), "corrections": len(corrections),
                     "topic": context.get("topic", ""), "llm_error": err})
        _write_json(folder, "session.json", meta)
        emit("stage", {"stage": "done"})
        emit("done", {"dir": folder.name, "meta": meta, "has_summary": bool(summary)})
    except LLMUnavailable as e:
        emit("error", {"message": f"AI tidak aktif: {e}"})
    except Exception as e:
        emit("error", {"message": f"Proses ulang gagal: {e}"})
    finally:
        emit("state", {"state": "done"})


def diarize_saved(folder: Path, cfg: dict, num_speakers: int, emit: Callable[[str, dict], None]) -> None:
    """Deteksi pembicara untuk rekaman tersimpan (dari audio.wav), lalu tulis ulang transkrip."""
    try:
        wav, main_f, raw_f = folder / "audio.wav", folder / "transcript.json", folder / "transcript_raw.json"
        if not wav.exists():
            raise FileNotFoundError("audio.wav tidak ada di folder rekaman")
        src = main_f if main_f.exists() else raw_f
        segments = json.loads(src.read_text(encoding="utf-8"))
        emit("state", {"state": "processing", "dir": folder.name})
        emit("stage", {"stage": "speakers"})
        segments = diarize.run_file(wav, segments, num_speakers, float(cfg.get("diarize_threshold", 0.5)),
                                    lambda m: emit("status", {"message": m}))
        write_transcripts(folder, segments)
        if raw_f.exists():   # label juga dipakai saat "Proses ulang AI"
            by_id = {s["id"]: s.get("speaker") for s in segments}
            raw = json.loads(raw_f.read_text(encoding="utf-8"))
            for s in raw:
                s["speaker"] = by_id.get(s["id"], s.get("speaker"))
            _write_json(folder, "transcript_raw.json", raw)
        emit("speakers", {"segments": segments, "names": diarize.load_names(folder), "dir": folder.name})
        context_f = folder / "context.json"
        try:
            context = json.loads(context_f.read_text(encoding="utf-8")) if context_f.exists() else {}
        except (OSError, ValueError):
            context = {}
        suggest_saved_speakers(folder, segments, context, cfg, emit)
        emit("stage", {"stage": "done"})
    except Exception as e:
        emit("error", {"message": f"Deteksi pembicara gagal: {e}"})
    finally:
        emit("state", {"state": "done"})


def rename_speakers(folder: Path, names: dict) -> dict:
    """Simpan nama pembicara dan tulis ulang transkrip bila sudah ada."""
    with _speaker_lock:
        names = diarize.save_names(folder, {**diarize.load_names(folder), **names})
        f = folder / "transcript.json"
        if f.exists():
            write_transcripts(folder, json.loads(f.read_text(encoding="utf-8")))
        if (folder / SPEAKER_SUGGESTIONS_FILE).exists():
            _write_json(folder, SPEAKER_SUGGESTIONS_FILE, load_speaker_suggestions(folder))
        return names
