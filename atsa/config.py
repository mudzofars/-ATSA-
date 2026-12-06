"""Konfigurasi aplikasi. Nilai default bisa ditimpa lewat config.json di root project."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT / "bin"
WEB_DIR = ROOT / "web"
RECORDINGS_DIR = ROOT / "recordings"
CONFIG_FILE = ROOT / "config.json"
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    # Server UI lokal
    "host": "127.0.0.1",
    "port": 8765,
    "ui_mode": "app",              # app = jendela aplikasi sendiri (Edge/Chrome --app) | browser = tab browser biasa
    "check_updates": True,         # cek rilis baru di GitHub saat aplikasi dibuka (tanpa data pengguna)
    # Transkripsi (faster-whisper, berjalan lokal)
    "whisper_model": "auto",       # auto | tiny | base | small | medium | large-v3 | large-v3-turbo
    "whisper_device": "auto",      # auto | cuda | cpu
    "language": "auto",            # auto | id | en | ...
    "beam_size": 5,
    # Deteksi pembicara (speaker diarization, sherpa-onnx lokal; model ±34 MB diunduh sekali)
    "diarization": True,           # label "Pembicara 1/2/..." live (perkiraan) + final setelah Stop
    "num_speakers": 0,             # 0 = otomatis; isi bila jumlah pembicara diketahui (lebih akurat)
    "diarize_threshold": 0.5,      # clustering final: makin kecil, makin banyak pembicara terpisah
    "diarize_live_sim": 0.6,       # live: kemiripan suara minimum untuk dianggap orang yang sama
    # LLM (Claude) untuk deteksi konteks, koreksi, dan ringkasan
    # Preset biaya: hemat | standar | terbaik (lihat LLM_PRESETS) | offline (Ollama) | claude_code (langganan) | codex (langganan ChatGPT)
    # | manual (tanpa AI; transkrip dikirim sendiri ke ChatGPT/Gemini/Claude gratis). Isi llm_model_live /
    # llm_model_final untuk menimpa model per tahap secara manual.
    "llm_preset": "standar",
    "ai_setup_done": False,        # layar "Pilih cara AI bekerja" sudah dilewati (muncul sekali di awal)
    "llm_model_live": "",          # deteksi konteks (live tiap interval + final)
    "llm_model_final": "",         # koreksi salah dengar + ringkasan
    "llm_server_fallback": True,   # fallback server-side bila request ditolak classifier
    "context_interval_sec": 90,    # seberapa sering konteks live diperbarui
    "summary_language": "Indonesia",
    # Mode offline (llm_preset = "offline"): model lokal lewat Ollama
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3:8b",    # koreksi + ringkasan + konteks final (unduh: ollama pull qwen3:8b)
    "ollama_model_live": "",       # kosong = konteks live dimatikan (hemat VRAM saat merekam)
    # Mode langganan (llm_preset = "claude_code"): lewat Claude Code CLI, tanpa API key
    "claude_code_path": "claude",
    "claude_code_model": "sonnet",  # alias Claude Code: sonnet | opus | haiku
    "claude_code_model_live": "",   # kosong = konteks live mati (hemat kuota langganan)
    # Mode langganan ChatGPT (llm_preset = "codex"): lewat OpenAI Codex CLI, tanpa API key
    "codex_path": "codex",
    "codex_model": "",              # kosong = model bawaan Codex untuk akun ChatGPT
    "codex_model_live": "",         # kosong = konteks live mati (hemat kuota langganan)
    "codex_effort": "low",          # model_reasoning_effort: low | medium | high
}

# (model konteks live, model koreksi + ringkasan). Harga per juta token input/output:
# Haiku 5.5 $0.10/$0.50, Sonnet 5.5 $2/$10, Opus 5.5 $4/$20.
LLM_PRESETS = {
    "hemat": ("claude-haiku-5-5", "claude-haiku-5-5"),
    "standar": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "terbaik": ("claude-sonnet-5-5", "claude-opus-5-5"),
}


def llm_models(cfg: dict) -> tuple[str, str]:
    live, final = LLM_PRESETS.get(cfg.get("llm_preset") or "standar", LLM_PRESETS["standar"])
    return cfg.get("llm_model_live") or live, cfg.get("llm_model_final") or final


def load_env_file() -> None:
    """Muat KEY=VALUE dari .env (jika ada) tanpa menimpa env var yang sudah di-set."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def save_env_value(key: str, value: str) -> None:
    """Tulis/ganti KEY=VALUE di .env (baris lain dipertahankan) dan pakai langsung di proses ini."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    out, done = [], False
    for line in lines:
        if line.strip().partition("=")[0].strip() == key and not line.strip().startswith("#"):
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.environ[key] = value


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except json.JSONDecodeError as e:
            print(f"[config] config.json tidak valid, memakai default: {e}")
    return cfg


def save_config(cfg: dict) -> None:
    data = {k: v for k, v in cfg.items() if k in DEFAULTS}
    CONFIG_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
