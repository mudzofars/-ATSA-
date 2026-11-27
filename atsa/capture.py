"""Capture audio dari beberapa sumber sekaligus, di-mix seperti OBS, lalu:
  * ditulis ke WAV 48 kHz stereo (kualitas asli), dan
  * di-downsample ke 16 kHz mono untuk transkripsi.
"""

from __future__ import annotations

import subprocess
import threading
import time
import wave
from collections import deque
from pathlib import Path
from typing import Callable

import numpy as np

from .config import BIN_DIR

SR = 48000          # sample rate internal mixer
CH = 2              # stereo
ASR_SR = 16000      # sample rate untuk Whisper
HELPER = BIN_DIR / "ProcLoopback.exe"


# ---------------------------------------------------------------------------
# Utilitas DSP kecil (tanpa scipy)
# ---------------------------------------------------------------------------

def linear_resample(x: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample sederhana (linear) untuk perangkat mic yang tidak mendukung 48 kHz."""
    if src_sr == dst_sr or len(x) == 0:
        return x
    n_out = int(round(len(x) * dst_sr / src_sr))
    t_src = np.arange(len(x))
    t_dst = np.linspace(0, len(x) - 1, n_out)
    if x.ndim == 1:
        return np.interp(t_dst, t_src, x).astype(np.float32)
    return np.stack([np.interp(t_dst, t_src, x[:, c]) for c in range(x.shape[1])], axis=1).astype(np.float32)


class Decimator3:
    """48 kHz stereo -> 16 kHz mono dengan FIR low-pass (windowed-sinc) + decimation 3x.
    Menyimpan state antar blok agar tidak ada klik di batas blok."""

    def __init__(self, taps: int = 63):
        n = np.arange(taps) - (taps - 1) / 2
        cutoff = 7200 / SR  # sedikit di bawah Nyquist 8 kHz
        h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)
        self.h = (h / h.sum()).astype(np.float32)
        self.hist = np.zeros(taps - 1, dtype=np.float32)
        self.phase = 0

    def process(self, stereo: np.ndarray) -> np.ndarray:
        mono = stereo.mean(axis=1).astype(np.float32)
        buf = np.concatenate([self.hist, mono])
        filtered = np.convolve(buf, self.h, mode="valid")
        self.hist = buf[-(len(self.h) - 1):]
        out = filtered[self.phase::3]
        self.phase = (self.phase - len(filtered)) % 3
        return out.astype(np.float32)


# ---------------------------------------------------------------------------
# Sumber audio
# ---------------------------------------------------------------------------

class Source:
    """Basis: thread pengisi buffer float32 stereo 48 kHz."""

    def __init__(self, sid: str, label: str, gain: float = 1.0):
        self.id = sid
        self.label = label
        self.gain = gain
        self.muted = False
        self._buf: deque[np.ndarray] = deque()
        self._frames = 0
        self._lock = threading.Lock()
        self.error: str | None = None
        self.peak = 0.0

    def _push(self, block: np.ndarray) -> None:
        with self._lock:
            self._buf.append(block)
            self._frames += len(block)
            # Cegah buffer membengkak (> 2 detik) bila mixer tertinggal
            while self._frames > SR * 2 and self._buf:
                self._frames -= len(self._buf.popleft())

    def available(self) -> int:
        with self._lock:
            return self._frames

    def pull(self, n: int) -> np.ndarray:
        """Ambil tepat n frame; kekurangan diisi nol (silence)."""
        out = np.zeros((n, CH), dtype=np.float32)
        filled = 0
        with self._lock:
            while filled < n and self._buf:
                blk = self._buf[0]
                take = min(n - filled, len(blk))
                out[filled:filled + take] = blk[:take]
                filled += take
                if take == len(blk):
                    self._buf.popleft()
                else:
                    self._buf[0] = blk[take:]
                self._frames -= take
        return out

    def drop_excess(self, keep: int) -> None:
        with self._lock:
            while self._frames > keep and self._buf:
                over = self._frames - keep
                blk = self._buf[0]
                if len(blk) <= over:
                    self._buf.popleft()
                    self._frames -= len(blk)
                else:
                    self._buf[0] = blk[over:]
                    self._frames -= over

    def start(self) -> None: ...
    def stop(self) -> None: ...


class ProcessLoopbackSource(Source):
    """Audio satu aplikasi (include) atau seluruh sistem kecuali proses ini (exclude),
    via helper native ProcLoopback.exe (WASAPI process loopback)."""

    def __init__(self, sid: str, label: str, pid: int, mode: str, gain: float = 1.0):
        super().__init__(sid, label, gain)
        self.pid = pid
        self.mode = mode
        self.proc: subprocess.Popen | None = None
        self._t: threading.Thread | None = None
        self._running = False

    def start(self) -> None:
        if not HELPER.exists():
            raise RuntimeError(f"Helper tidak ditemukan: {HELPER}. Jalankan build_helper.bat terlebih dahulu.")
        self.proc = subprocess.Popen(
            [str(HELPER), self.mode, str(self.pid)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW, bufsize=0,
        )
        self._running = True
        self._t = threading.Thread(target=self._reader, daemon=True, name=f"src-{self.id}")
        self._t.start()
        threading.Thread(target=self._stderr_reader, daemon=True).start()

    def _stderr_reader(self) -> None:
        assert self.proc and self.proc.stderr
        for raw in self.proc.stderr:
            line = raw.decode(errors="replace").strip()
            if line.startswith("ERROR"):
                self.error = line
            print(f"[{self.label}] {line}")

    def _reader(self) -> None:
        assert self.proc and self.proc.stdout
        bytes_per_frame = CH * 2
        chunk = SR // 50 * bytes_per_frame  # 20 ms
        pending = b""
        while self._running:
            data = self.proc.stdout.read(chunk)
            if not data:
                break
            pending += data
            usable = len(pending) - len(pending) % bytes_per_frame
            if usable == 0:
                continue
            pcm = np.frombuffer(pending[:usable], dtype="<i2").reshape(-1, CH)
            pending = pending[usable:]
            self._push(pcm.astype(np.float32) / 32768.0)
        if self._running and self.error is None:
            self.error = "Stream capture berhenti (aplikasi ditutup?)"

    def stop(self) -> None:
        self._running = False
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.kill()


class MicSource(Source):
    def __init__(self, sid: str, label: str, device: int, gain: float = 1.0):
        super().__init__(sid, label, gain)
        self.device = device
        self.stream = None
        self.dev_sr = SR

    def start(self) -> None:
        import sounddevice as sd

        info = sd.query_devices(self.device)
        channels = min(2, int(info["max_input_channels"])) or 1
        try:
            sd.check_input_settings(device=self.device, samplerate=SR, channels=channels)
            self.dev_sr = SR
        except Exception:
            self.dev_sr = int(info["default_samplerate"])

        def cb(indata, frames, t, status):
            x = indata.copy()
            if x.shape[1] == 1:
                x = np.repeat(x, 2, axis=1)
            if self.dev_sr != SR:
                x = linear_resample(x, self.dev_sr, SR)
            self._push(x.astype(np.float32))

        self.stream = sd.InputStream(device=self.device, samplerate=self.dev_sr, channels=channels,
                                     dtype="float32", blocksize=self.dev_sr // 50, callback=cb)
        self.stream.start()

    def stop(self) -> None:
        if self.stream:
            self.stream.stop()
            self.stream.close()


# ---------------------------------------------------------------------------
# Mixer
# ---------------------------------------------------------------------------

class Mixer:
    """Mencampur semua sumber mengikuti jam dinding (wall clock) dengan jitter buffer 200 ms."""

    LATENCY = 0.2
    TICK = 0.05

    def __init__(self, sources: list[Source], wav_path: Path,
                 on_asr_audio: Callable[[np.ndarray], None],
                 on_levels: Callable[[dict], None] | None = None):
        self.sources = sources
        self.wav_path = wav_path
        self.on_asr_audio = on_asr_audio
        self.on_levels = on_levels
        self.decim = Decimator3()
        self.frames_written = 0
        self.paused = False
        self._running = False
        self._t: threading.Thread | None = None
        self._wav: wave.Wave_write | None = None

    @property
    def duration(self) -> float:
        return self.frames_written / SR

    def start(self) -> None:
        self.wav_path.parent.mkdir(parents=True, exist_ok=True)
        self._wav = wave.open(str(self.wav_path), "wb")
        self._wav.setnchannels(CH)
        self._wav.setsampwidth(2)
        self._wav.setframerate(SR)
        for s in self.sources:
            s.start()
        self._running = True
        self._t = threading.Thread(target=self._loop, daemon=True, name="mixer")
        self._t.start()

    def _loop(self) -> None:
        t0 = time.perf_counter()
        produced = 0  # frame yang sudah dihasilkan sejak t0 (termasuk saat pause)
        last_levels = 0.0
        while self._running:
            time.sleep(self.TICK)
            target = int((time.perf_counter() - t0 - self.LATENCY) * SR)
            n = target - produced
            if n <= 0:
                continue
            produced += n
            mix = np.zeros((n, CH), dtype=np.float32)
            for s in self.sources:
                blk = s.pull(n)
                s.drop_excess(int(SR * 0.5))
                s.peak = max(s.peak * 0.85, float(np.abs(blk).max()) if len(blk) else 0.0)
                if not s.muted:
                    mix += blk * s.gain
            np.clip(mix, -1.0, 1.0, out=mix)
            if self.paused:
                continue
            self._wav.writeframes((mix * 32767).astype("<i2").tobytes())
            self.frames_written += n
            self.on_asr_audio(self.decim.process(mix))
            now = time.perf_counter()
            if self.on_levels and now - last_levels > 0.1:
                last_levels = now
                self.on_levels({
                    "duration": round(self.duration, 2),
                    "master": float(np.abs(mix).max()),
                    "sources": {s.id: {"peak": round(s.peak, 3), "error": s.error} for s in self.sources},
                })

    def stop(self) -> None:
        self._running = False
        if self._t:
            self._t.join(timeout=2)
        for s in self.sources:
            try:
                s.stop()
            except Exception as e:
                print(f"[mixer] gagal menghentikan {s.label}: {e}")
        if self._wav:
            self._wav.close()
            self._wav = None
