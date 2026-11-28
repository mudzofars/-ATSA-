"""Satu sesi rekaman: Sumber -> Mixer -> (WAV + Whisper live) -> Konteks live -> Koreksi -> Ringkasan."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .capture import Mixer, MicSource, ProcessLoopbackSource, Source
from .config import RECORDINGS_DIR
from .llm import ClaudeEngine, LLMUnavailable, apply_corrections, make_engine
from .transcriber import LiveTranscriber, Segment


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
                 emit: Callable[[str, dict], None]):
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

        try:
            if self.cfg.get("llm_preset") == "manual":
                # Mode manual: tanpa API sama sekali; hasil transkrip dikirim sendiri ke AI chat gratis.
                self.llm = None
                self.emit("status", {"message": "Mode manual: tanpa API. Setelah Stop, kirim transkrip ke ChatGPT/Gemini/Claude."})
            else:
                self.llm: ClaudeEngine | None = make_engine(self.cfg)
        except LLMUnavailable as e:
            self.llm = None
            self.emit("status", {"message": f"AI tidak aktif: {e}"})

        self.transcriber = LiveTranscriber(self.cfg, self._on_segment, lambda m: self.emit("status", {"message": m}))
        if self.hint:
            self.transcriber.set_context(self.hint, [])
        self.sources: list[Source] = [self._make_source(s) for s in sources]
        self.mixer = Mixer(self.sources, self.dir / "audio.wav", self.transcriber.push_audio,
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
            tail = "\n".join(f"[{fmt_ts(s.start)}] {s.text}" for s in segs[-60:])
            ctx = self.llm.detect_context(tail, self.context or None, self.hint)
            self.context = ctx
            self.transcriber.set_context(ctx.get("topic", ""), ctx.get("glossary", []))
            self.emit("context", ctx)
        except Exception as e:
            self.emit("status", {"message": f"Deteksi konteks gagal: {e}"})
        finally:
            self._ctx_last = time.time()
            self._ctx_busy = False

    # ----------------------------------------------------------------- akhir
    def _finalize(self) -> None:
        try:
            self.mixer.stop()
            duration = self.mixer.duration
            self.emit("status", {"message": f"Rekaman disimpan ({fmt_ts(duration)}). Menyelesaikan transkripsi..."})
            self.emit("stage", {"stage": "transcribe"})
            self.transcriber.finish()
            self._ctx_stop.set()
            segments = [s.to_dict() for s in self.transcriber.segments]
            self._write_json("transcript_raw.json", segments)

            corrections: list[dict] = []
            if self.llm and segments:
                self.emit("stage", {"stage": "context"})
                self.emit("status", {"message": "Mendeteksi konteks final & mengoreksi salah dengar..."})
                try:
                    full_tail = "\n".join(f"[{fmt_ts(s['start'])}] {s['text']}" for s in segments[-200:])
                    self.context = self.llm.detect_context(full_tail, self.context or None, self.hint)
                    self.emit("context", self.context)
                    raw_corr = self.llm.correct(segments, self.context, self.hint)
                    segments, corrections = apply_corrections(segments, raw_corr)
                    self.emit("corrections", {"items": corrections, "segments": segments})
                except Exception as e:
                    self.emit("status", {"message": f"Koreksi gagal, memakai transkrip mentah: {e}"})

            self._write_json("transcript.json", segments)
            self._write_json("corrections.json", corrections)
            self._write_json("context.json", self.context)
            text_lines = [f"[{fmt_ts(s['start'])}] {s.get('corrected') or s['text']}" for s in segments]
            (self.dir / "transcript.txt").write_text("\n".join(text_lines), encoding="utf-8")
            self._write_srt(segments)

            summary = ""
            if self.llm and segments:
                self.emit("stage", {"stage": "summary"})
                self.emit("status", {"message": "Membuat ringkasan..."})
                try:
                    summary = self.llm.summarize("\n".join(text_lines), self.context, self.hint,
                                                 self.cfg.get("summary_language", "Indonesia"),
                                                 lambda d: self.emit("summary_delta", {"text": d}))
                    (self.dir / "summary.md").write_text(summary, encoding="utf-8")
                except Exception as e:
                    self.emit("status", {"message": f"Ringkasan gagal: {e}"})
            elif not segments:
                self.emit("status", {"message": "Tidak ada ucapan yang terdeteksi dalam rekaman."})

            meta = {
                "name": self.name, "hint": self.hint, "started_at": self.started_at.isoformat(),
                "duration_sec": round(duration, 2), "sources": [s.label for s in self.sources],
                "whisper_model": self.transcriber.model_name, "device": self.transcriber.device,
                "language": self.transcriber.detected_language or self.cfg.get("language"),
                "llm_model_live": self.llm.model_live if self.llm else None,
                "llm_model_final": self.llm.model_final if self.llm else None,
                "segments": len(segments), "corrections": len(corrections),
                "topic": self.context.get("topic", ""),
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
        (self.dir / name).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _write_srt(self, segments: list[dict]) -> None:
        out = []
        for i, s in enumerate(segments, 1):
            out.append(f"{i}\n{fmt_ts(s['start'], True)} --> {fmt_ts(s['end'], True)}\n{s.get('corrected') or s['text']}\n")
        (self.dir / "transcript.srt").write_text("\n".join(out), encoding="utf-8")
