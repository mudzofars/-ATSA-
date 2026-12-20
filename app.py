"""ATSA — server UI lokal.

Jalankan:  run.bat   (atau  .venv\\Scripts\\python app.py)
Lalu buka  http://127.0.0.1:8765
"""

from __future__ import annotations

import json
import subprocess
import sys
import os
import queue
import threading
import time
import traceback
import webbrowser

from pathlib import Path

# Konsol Windows (cp1252) tidak bisa mencetak emoji/⚠: jangan sampai print() mematikan thread
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

from flask import Flask, Response, abort, jsonify, request, send_from_directory

from atsa.config import CONFIG_FILE, RECORDINGS_DIR, ROOT, WEB_DIR, load_config, load_env_file, save_config
from atsa.session import RecordingSession
from atsa.sources import list_sources

load_env_file()
_FIRST_RUN = not CONFIG_FILE.exists()
CFG = load_config()
app = Flask(__name__, static_folder=None)

_clients: list[queue.Queue] = []
_clients_lock = threading.Lock()
_session: RecordingSession | None = None
_reprocessing: set[str] = set()
LOG_FILE = ROOT / "atsa.log"


def log(line: str) -> None:
    """Catat ke atsa.log (status, error, traceback) agar kegagalan bisa ditelusuri setelahnya."""
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 2_000_000:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except OSError:
        pass


def emit(event: str, data: dict) -> None:
    msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
    with _clients_lock:
        for q in list(_clients):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass
    if event in ("status", "error"):
        print(f"[{event}] {data.get('message')}")
        log(f"[{event}] {data.get('message')}")
    elif event in ("state", "stage", "done"):
        log(f"[{event}] {json.dumps(data, ensure_ascii=False)[:300]}")


# ------------------------------------------------------------------ halaman
@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/<any('favicon.ico', 'icon-128.png', 'icon-256.png', 'manifest.webmanifest'):name>")
def app_icon(name):
    # ikon jendela & taskbar (Edge/Chrome --app memakai favicon/manifest halaman)
    return send_from_directory(WEB_DIR, name, max_age=86400)


@app.get("/docs/<path:name>")
def docs(name):
    return send_from_directory(WEB_DIR.parent / "docs", name)


# ------------------------------------------------------------------ API
@app.get("/api/sources")
def api_sources():
    return jsonify(list_sources())


@app.get("/api/config")
def api_config():
    from atsa.llm import has_credentials
    has_key = has_credentials()
    from atsa.config import LLM_PRESETS
    # Layar pilihan AI: sekali di awal, atau bila mode API dipilih tapi key belum ada (pengguna lama tak terganggu)
    needs_setup = not CFG.get("ai_setup_done") and (
        _FIRST_RUN or ((CFG.get("llm_preset") or "standar") in LLM_PRESETS and not has_key))
    return jsonify({"config": CFG, "llm_key": has_key, "llm_presets": LLM_PRESETS, "ai_setup": needs_setup,
                    "state": _session.state if _session else "idle"})


@app.get("/api/ai/detect")
def api_ai_detect():
    """Apa yang sudah tersedia di PC ini, untuk menandai pilihan AI yang cocok (semua cek lokal)."""
    import shutil
    import urllib.request
    from pathlib import Path

    from atsa.llm import ClaudeCodeEngine, CodexEngine, has_credentials
    home = Path.home()
    claude = shutil.which(CFG.get("claude_code_path") or "claude") or ClaudeCodeEngine._find_claude()
    codex = shutil.which(CFG.get("codex_path") or "codex") or CodexEngine._find_codex()
    codex_home = Path(os.environ.get("CODEX_HOME") or home / ".codex")
    ollama = {"installed": bool(shutil.which("ollama") or
                                (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe").is_file()),
              "running": False, "models": [], "model": CFG.get("ollama_model") or ""}
    try:
        url = (CFG.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/") + "/api/tags"
        with urllib.request.urlopen(url, timeout=1.5) as r:
            ollama["models"] = [m.get("name", "") for m in json.loads(r.read()).get("models", [])]
        ollama["running"] = ollama["installed"] = True
    except Exception:
        pass
    return jsonify({
        "api_key": has_credentials(),
        "claude_code": {"installed": bool(claude), "logged_in": (home / ".claude" / ".credentials.json").is_file()},
        "codex": {"installed": bool(codex), "logged_in": (codex_home / "auth.json").is_file()},
        "ollama": ollama,
        "preset": CFG.get("llm_preset") or "standar",
    })


@app.post("/api/ai/test")
def api_ai_test():
    """Coba mode AI yang dipilih. API key baru hanya disimpan ke .env bila terbukti valid."""
    from atsa.config import LLM_PRESETS, save_env_value
    if not request.is_json:          # wajib JSON: situs lain tidak bisa memicu (CORS preflight)
        abort(415)
    body = request.get_json(silent=True) or {}
    preset = body.get("preset") or ""
    try:
        if preset in LLM_PRESETS:
            import anthropic
            key = (body.get("api_key") or "").strip()
            if key and not key.startswith("sk-ant-"):
                return jsonify({"ok": False, "message": "Ini bukan API key Anthropic (biasanya diawali sk-ant-)."})
            client = anthropic.Anthropic(api_key=key or None, max_retries=1, timeout=20)
            client.models.list(limit=1)          # gratis: hanya memeriksa key
            if key:
                save_env_value("ANTHROPIC_API_KEY", key)
            return jsonify({"ok": True, "message": "API key valid" + (" dan sudah disimpan." if key else ".")})
        if preset == "manual":
            return jsonify({"ok": True, "message": "Tidak perlu dites."})

        from atsa.llm import make_engine
        engine = make_engine({**CFG, "llm_preset": preset})   # cek CLI / Ollama terpasang
        if preset == "offline":
            return jsonify({"ok": True, "message": f"Ollama siap dengan model {engine.model_final}."})
        result: dict = {}

        def run():
            try:
                if preset == "codex":
                    result["text"] = engine._exec("Jawab sangat singkat.", "Balas hanya dengan kata: OK", "", None,
                                                  timeout=120)
                else:   # claude_code: haiku agar hemat kuota
                    result["text"] = engine._stream_once("haiku", "Jawab sangat singkat.",
                                                         "Balas hanya dengan kata: OK", lambda t: None)
            except Exception as e:
                result["error"] = str(e)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(150)
        if t.is_alive():
            return jsonify({"ok": False, "message": "Tidak ada jawaban dalam 2,5 menit. Coba lagi nanti."})
        if "error" in result:
            raise RuntimeError(result["error"])
        name = "Claude Code" if preset == "claude_code" else "Codex"
        return jsonify({"ok": True, "message": f"{name} terhubung dan menjawab."})
    except Exception as e:
        msg = str(e)
        low = msg.lower()
        if "authentication" in low or "invalid x-api-key" in low or "401" in low:
            msg = "API key ditolak (salah atau sudah dicabut). Periksa lagi di console.anthropic.com."
        elif "connection" in low or "timed out" in low:
            msg = "Tidak bisa terhubung ke server. Periksa koneksi internet."
        elif "login" in low or "not logged" in low:
            msg = "Belum login. " + msg[:200]
        return jsonify({"ok": False, "message": msg[:400]})


@app.post("/api/config")
def api_config_set():
    body = request.get_json(force=True)
    for k, v in body.items():
        if k in CFG:
            CFG[k] = v
    save_config(CFG)
    return jsonify({"ok": True, "config": CFG})


@app.post("/api/start")
def api_start():
    global _session
    if _session and _session.state in ("recording", "paused", "processing"):
        return jsonify({"error": "Masih ada sesi yang berjalan"}), 409
    body = request.get_json(force=True)
    sources = body.get("sources") or []
    if not sources:
        return jsonify({"error": "Pilih minimal satu sumber audio"}), 400
    cfg = dict(CFG)
    for k in ("language", "whisper_model", "llm_preset"):
        if body.get(k):
            cfg[k] = body[k]
    _apply_speakers_opt(cfg, body.get("speakers"))
    try:
        log(f"[start] preset={cfg.get('llm_preset')} whisper={cfg.get('whisper_model')} sources={len(sources)}")
        _session = RecordingSession(cfg, sources, body.get("name", ""), body.get("hint", ""), emit)
        _session.start()
    except Exception as e:
        _session = None
        log("[start gagal] " + traceback.format_exc())
        return jsonify({"error": str(e)}), 500
    return jsonify({"ok": True, "dir": _session.dir.name})


@app.get("/api/update")
def api_update():
    """Versi aplikasi + apakah ada rilis baru di GitHub (bisa dimatikan: check_updates=false)."""
    from atsa import __version__
    if not CFG.get("check_updates", True):
        return jsonify({"current": __version__, "newer": False, "disabled": True})
    from atsa.update import check
    return jsonify(check(force=request.args.get("force") == "1"))


@app.post("/api/import")
def api_import():
    """Impor file audio/video (mp3, m4a, wav, mp4, mkv, ...) lalu proses seperti rekaman: transkrip, pembicara, AI."""
    global _session
    if (_session and _session.state in ("recording", "paused", "processing")) or _reprocessing:
        return jsonify({"error": "Masih ada sesi yang berjalan"}), 409
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "Pilih file audio/video."}), 400
    form = request.form
    cfg = dict(CFG)
    for k in ("language", "whisper_model", "llm_preset"):
        if form.get(k):
            cfg[k] = form[k]
    _apply_speakers_opt(cfg, form.get("speakers"))
    fname = Path(f.filename).name
    try:
        _session = RecordingSession(cfg, [], form.get("name") or Path(fname).stem, form.get("hint", ""), emit,
                                    import_file=fname)
        _session.dir.mkdir(parents=True, exist_ok=True)
        f.save(_session.import_path)
        log(f"[import] {fname} ({_session.import_path.stat().st_size / 1e6:.1f} MB) preset={cfg.get('llm_preset')}")
        _session.start_import()
    except Exception as e:
        log("[import gagal] " + traceback.format_exc())
        _session = None
        return jsonify({"error": str(e)}), 500
    return jsonify({"ok": True, "dir": _session.dir.name})


@app.post("/api/pause")
def api_pause():
    if not _session:
        abort(404)
    _session.pause(bool(request.get_json(force=True).get("paused")))
    return jsonify({"ok": True})


@app.post("/api/stop")
def api_stop():
    if not _session:
        abort(404)
    _session.stop()
    return jsonify({"ok": True})


@app.post("/api/gain")
def api_gain():
    if _session:
        b = request.get_json(force=True)
        _session.set_gain(b["id"], b.get("gain"), b.get("muted"))
    return jsonify({"ok": True})


@app.get("/api/events")
def api_events():
    q: queue.Queue = queue.Queue(maxsize=2000)
    global _last_client, _ever_client
    with _clients_lock:
        _clients.append(q)
    _ever_client = True
    _last_client = time.time()

    def stream():
        try:
            yield "event: hello\ndata: {}\n\n"
            while True:
                try:
                    yield q.get(timeout=5)
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            global _last_client
            with _clients_lock:
                if q in _clients:
                    _clients.remove(q)
            _last_client = time.time()

    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/recordings")
def api_recordings():
    items = []
    if RECORDINGS_DIR.exists():
        for d in sorted(RECORDINGS_DIR.iterdir(), reverse=True):
            meta_f = d / "session.json"
            if d.is_dir():
                meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {"name": d.name}
                meta["dir"] = d.name
                meta["files"] = sorted(p.name for p in d.iterdir() if p.is_file())
                items.append(meta)
    return jsonify(items)


@app.get("/api/recordings/<dirname>/<path:fname>")
def api_recording_file(dirname, fname):
    folder = (RECORDINGS_DIR / dirname).resolve()
    if RECORDINGS_DIR.resolve() not in folder.parents:
        abort(404)
    return send_from_directory(folder, fname, as_attachment=request.args.get("dl") == "1")


@app.post("/api/open-folder/<dirname>")
def api_open_folder(dirname):
    folder = (RECORDINGS_DIR / dirname).resolve()
    if RECORDINGS_DIR.resolve() in folder.parents and folder.exists():
        os.startfile(folder)
    return jsonify({"ok": True})


@app.post("/api/finetune/export")
def api_finetune_export():
    """Ekspor rekaman tersimpan; tidak menjalankan pelatihan maupun mengubah sumber."""
    from atsa.finetune import build_dataset
    if not request.is_json:
        abort(415)
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("include_trusted", False), bool):
        return jsonify({"error": "Isi JSON harus objek; include_trusted harus boolean."}), 400
    if _busy():
        return jsonify({"error": "Tunggu rekaman/proses AI selesai sebelum mengekspor."}), 409
    dirname = body.get("dir")
    if dirname is not None and not isinstance(dirname, str):
        return jsonify({"error": "dir harus berupa nama folder rekaman."}), 400
    folders = [_rec_folder(dirname)] if dirname is not None else None
    try:
        return jsonify({"ok": True, **build_dataset(folders, include_trusted=body.get("include_trusted", False))})
    except (OSError, ValueError) as e:
        return jsonify({"error": f"Ekspor gagal: {e}"}), 400


@app.post("/api/finetune/open-folder/<export_id>")
def api_finetune_open_folder(export_id):
    """Buka hanya folder ekspor di bawah finetune_data, tanpa menerima jalur bebas."""
    from atsa.finetune import FINETUNE_DIR
    if not request.is_json:
        abort(415)
    folder = (FINETUNE_DIR / export_id).resolve()
    if folder.parent != FINETUNE_DIR.resolve() or not (folder / "metadata.jsonl").is_file():
        abort(404)
    os.startfile(folder)
    return jsonify({"ok": True})


def _rec_folder(dirname: str) -> Path:
    folder = (RECORDINGS_DIR / dirname).resolve()
    if RECORDINGS_DIR.resolve() not in folder.parents or not folder.is_dir():
        abort(404)
    return folder


@app.get("/api/handoff/<dirname>")
def api_handoff(dirname):
    """Prompt siap-tempel untuk ChatGPT/Gemini/Claude (gratis, tanpa API); juga disimpan sebagai file."""
    from atsa.handoff import build_prompt, CHAT_SITES, PROMPT_FILE
    folder = _rec_folder(dirname)
    text, n = build_prompt(folder, CFG.get("summary_language", "Indonesia"))
    return jsonify({"text": text, "chars": len(text), "lines": n, "file": PROMPT_FILE,
                    "sites": {k: {"name": v[0], "url": v[1]} for k, v in CHAT_SITES.items()}})


@app.post("/api/handoff/<dirname>/result")
def api_handoff_result(dirname):
    from atsa.handoff import save_chat_result
    folder = _rec_folder(dirname)
    text = (request.get_json(silent=True) or {}).get("text", "")
    if not text.strip():
        return jsonify({"error": "Hasil kosong."}), 400
    return jsonify({"ok": True, "file": save_chat_result(folder, text)})


@app.post("/api/reveal/<dirname>/<fname>")
def api_reveal(dirname, fname):
    """Buka Explorer dengan file terpilih (memudahkan drag & drop ke chat)."""
    folder = _rec_folder(dirname)
    f = (folder / fname).resolve()
    if f.parent != folder or not f.exists():
        abort(404)
    subprocess.Popen(["explorer", "/select,", str(f)])
    return jsonify({"ok": True})


@app.get("/api/vocab")
def api_vocab():
    from atsa import vocab
    return jsonify(vocab.load())


@app.post("/api/vocab")
def api_vocab_add():
    """Koreksi istilah dari pengguna: simpan ke kamus pribadi, terapkan ke sesi live atau rekaman terbuka."""
    from atsa import vocab
    from atsa.session import teach_saved
    body = request.get_json(silent=True) or {}
    try:
        item = vocab.add(body.get("wrong", ""), body.get("right", ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    log(f"[vocab] {item['wrong']!r} -> {item['right']!r}")
    res = {"ok": True, "item": item, "items": vocab.load(), "changed": 0}
    if _session and _session.state in ("recording", "paused", "processing"):
        res["changed"] = _session.teach(item)
    elif body.get("dir") and item["wrong"]:
        folder = _rec_folder(body["dir"])
        if (folder / "transcript.json").exists():
            res["segments"] = teach_saved(folder, item)
    return jsonify(res)


@app.post("/api/vocab/delete")
def api_vocab_delete():
    from atsa import vocab
    body = request.get_json(silent=True) or {}
    vocab.remove(body.get("wrong", ""), body.get("right", ""))
    items = vocab.load()
    if _session and _session.state in ("recording", "paused"):
        _session.transcriber.set_vocab(items)
    return jsonify({"ok": True, "items": items})


@app.post("/api/reprocess/<dirname>")
def api_reprocess(dirname):
    """Jalankan ulang konteks + koreksi + ringkasan pada rekaman tersimpan (mis. setelah AI gagal)."""
    from atsa.session import reprocess
    folder = _rec_folder(dirname)
    if not (folder / "transcript_raw.json").exists():
        return jsonify({"error": "Rekaman ini belum punya transkrip."}), 400
    if (_session and _session.state in ("recording", "paused", "processing")) or _reprocessing:
        return jsonify({"error": "Masih ada proses yang berjalan."}), 409
    cfg = dict(CFG)
    preset = (request.get_json(silent=True) or {}).get("llm_preset")
    if preset:
        cfg["llm_preset"] = preset
    if cfg.get("llm_preset") == "manual":
        return jsonify({"error": "Preset Manual tidak memakai AI. Pilih preset lain, atau pakai tombol AI chat."}), 400

    def job():
        _reprocessing.add(dirname)
        try:
            reprocess(folder, cfg, emit)
        finally:
            _reprocessing.discard(dirname)
    log(f"[reprocess] {dirname} preset={cfg.get('llm_preset')}")
    threading.Thread(target=job, daemon=True, name="reprocess").start()
    return jsonify({"ok": True})


@app.post("/api/ask")
def api_ask():
    """Tanya lintas rapat. Body {"question", "history": [{"q","a"}]}. Balasan NDJSON bertahap:
    sources -> status -> delta... -> done | error."""
    if not request.is_json:
        return jsonify({"error": "Harus JSON."}), 415
    b = request.get_json(silent=True) or {}
    question = str(b.get("question") or "").strip()[:2000]
    history = [h for h in (b.get("history") or []) if isinstance(h, dict)][-3:]
    if not question:
        return jsonify({"error": "Pertanyaan kosong."}), 400
    cfg = dict(CFG)
    if cfg.get("llm_preset") == "manual":
        return jsonify({"error": "Preset Manual tidak memakai AI. Pilih cara AI lain lewat badge AI di atas."}), 400
    from atsa.ask import build_material
    budget = 60_000 if cfg.get("llm_preset") == "offline" else 150_000
    material, sources = build_material(question, history, budget=budget)
    if not material:
        return jsonify({"error": "Belum ada rekaman bertranskrip untuk ditanyai."}), 400
    q: queue.Queue = queue.Queue()

    def job():
        try:
            from atsa.llm import make_engine
            llm = make_engine(cfg)
            q.put({"type": "status", "message": f"Membaca {sum(s['kind'] == 'meeting' for s in sources)} rapat..."})
            llm.answer_question(question, material, history, lambda t: q.put({"type": "delta", "text": t}))
            q.put({"type": "done"})
        except Exception as e:
            log(f"[ask] gagal: {e}\n{traceback.format_exc()}")
            q.put({"type": "error", "message": str(e)[:400] or type(e).__name__})
        finally:
            q.put(None)

    log(f"[ask] preset={cfg.get('llm_preset')} bahan={len(material)} char, sumber={len(sources)}")
    threading.Thread(target=job, daemon=True, name="ask").start()

    def stream():
        yield json.dumps({"type": "sources", "sources": sources}, ensure_ascii=False) + "\n"
        while (item := q.get()) is not None:
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return Response(stream(), mimetype="application/x-ndjson",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _apply_speakers_opt(cfg: dict, opt) -> None:
    """Pilihan UI 'Pembicara': auto | off | 2..8 -> diarization + num_speakers."""
    if opt in (None, ""):
        return
    if str(opt) == "off":
        cfg["diarization"] = False
    else:
        cfg["diarization"] = True
        cfg["num_speakers"] = int(opt) if str(opt).isdigit() else 0


@app.post("/api/speakers/<dirname>")
def api_speakers_rename(dirname):
    """Ganti nama pembicara: {"names": {"0": "Pak Budi"}} (nama kosong = kembali ke 'Pembicara N')."""
    from atsa.session import rename_speakers
    folder = _rec_folder(dirname)   # sesi live juga sudah punya folder sejak Rekam ditekan
    names =(request.get_json(silent=True) or {}).get("names") or {}
    return jsonify({"ok": True, "names": rename_speakers(folder, names)})


@app.get("/api/speaker-suggestions/<dirname>")
def api_speaker_suggestions(dirname):
    from atsa.session import load_speaker_suggestions
    return jsonify({"suggestions": load_speaker_suggestions(_rec_folder(dirname))})


@app.post("/api/speaker-suggestions/<dirname>")
def api_speaker_suggestions_review(dirname):
    from atsa.session import review_speaker_suggestion
    if not request.is_json:
        abort(415)
    body = request.get_json(silent=True)
    if (not isinstance(body, dict) or body.get("action") not in ("accept", "dismiss")
            or not isinstance(body.get("speaker_label"), str)):
        return jsonify({"error": "Isi action accept/dismiss dan speaker_label."}), 400
    folder = _rec_folder(dirname)
    try:
        suggestions, names = review_speaker_suggestion(folder, body["speaker_label"], body["action"])
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    emit("speaker_suggestions", {"dir": dirname, "suggestions": suggestions})
    if body["action"] == "accept":
        transcript = folder / "transcript.json"
        segments = json.loads(transcript.read_text(encoding="utf-8")) if transcript.exists() else []
        emit("speakers", {"dir": dirname, "names": names, "segments": segments})
    return jsonify({"ok": True, "suggestions": suggestions, "names": names})


@app.post("/api/diarize/<dirname>")
def api_diarize(dirname):
    """Deteksi pembicara untuk rekaman lama (dari audio.wav)."""
    from atsa import diarize
    from atsa.session import diarize_saved
    folder = _rec_folder(dirname)
    if not diarize.available():
        return jsonify({"error": "Paket sherpa-onnx belum terpasang (pip install sherpa-onnx)."}), 400
    if (_session and _session.state in ("recording", "paused", "processing")) or _reprocessing:
        return jsonify({"error": "Masih ada proses yang berjalan."}), 409
    cfg = dict(CFG)
    opt = (request.get_json(silent=True) or {}).get("speakers")
    num = int(opt) if str(opt).isdigit() else 0

    def job():
        _reprocessing.add(dirname)
        try:
            diarize_saved(folder, cfg, num, emit)
        finally:
            _reprocessing.discard(dirname)
    log(f"[diarize] {dirname} speakers={num or 'auto'}")
    threading.Thread(target=job, daemon=True, name="diarize").start()
    return jsonify({"ok": True})


def preload_whisper():
    """Muat model Whisper di background saat start agar rekaman pertama tidak menunggu (dicoba ulang bila gagal)."""
    from atsa.transcriber import load_whisper
    for attempt in range(1, 4):
        try:
            _, name, dev = load_whisper(CFG.get("whisper_model", "auto"), CFG.get("whisper_device", "auto"),
                                       lambda m: emit("status", {"message": m}))
            emit("status", {"message": f"Whisper siap: {name} ({dev})"})
            return
        except Exception as e:
            emit("status", {"message": f"⚠ Gagal memuat Whisper (percobaan {attempt}/3): {e}"})
            time.sleep(5 * attempt)
    emit("status", {"message": "⚠ Whisper belum bisa dimuat; akan dicoba lagi otomatis saat Anda menekan Rekam."})


# ------------------------------------------------------------------ jendela aplikasi & satu instance
_window_mode = False      # True bila dibuka sebagai jendela aplikasi (server berhenti saat jendela ditutup)
_last_client = time.time()
_ever_client = False


@app.get("/api/ping")
def api_ping():
    from atsa import __version__
    return jsonify({"app": "ATSA", "version": __version__})


@app.post("/api/open-url")
def api_open_url():
    """Buka link eksternal di browser utama pengguna (jendela aplikasi memakai profil terpisah tanpa login)."""
    if not request.is_json:          # wajib JSON: mencegah situs lain memicu endpoint ini (CORS preflight)
        abort(415)
    url = str((request.get_json(silent=True) or {}).get("url", ""))
    if not url.startswith(("https://", "http://")):
        return jsonify({"error": "URL tidak valid"}), 400
    webbrowser.open(url)
    return jsonify({"ok": True})


def _busy() -> bool:
    return bool((_session and _session.state in ("recording", "paused", "processing")) or _reprocessing)


def _idle_watchdog(grace: float = 20.0) -> None:
    """Mode jendela: hentikan server bila jendela ditutup (tidak ada klien) dan tidak ada proses berjalan."""
    while True:
        time.sleep(2)
        with _clients_lock:
            n = len(_clients)
        if n:
            continue
        if _ever_client and not _busy() and time.time() - _last_client > grace:
            log("[app] jendela ditutup, ATSA berhenti")
            os._exit(0)


def _already_running(base: str) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(base + "/api/ping", timeout=1.5) as r:
            return json.load(r).get("app") == "ATSA"
    except Exception:
        return False


def _quiet_stdio() -> None:
    """pythonw.exe (tanpa jendela konsol) tidak punya stdout/stderr: arahkan ke atsa.log agar print aman."""
    if sys.stdout is None or sys.stderr is None:
        f = open(ROOT / "atsa.console.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


if __name__ == "__main__":
    _quiet_stdio()
    if os.environ.get("ATSA_PORT"):      # untuk pengujian / instance kedua
        CFG["port"] = int(os.environ["ATSA_PORT"])
    url = f"http://{CFG['host']}:{CFG['port']}"
    mode = "none" if os.environ.get("ATSA_NO_BROWSER") == "1" else CFG.get("ui_mode", "app")
    if _already_running(url):
        # Sudah berjalan (mis. ikon diklik lagi): cukup tampilkan jendelanya, jangan jalankan server kedua
        if mode != "none":
            from atsa.window import open_app_window
            open_app_window(url) if mode == "app" else webbrowser.open(url)
        sys.exit(0)
    RECORDINGS_DIR.mkdir(exist_ok=True)
    threading.Thread(target=preload_whisper, daemon=True).start()
    print(f"ATSA berjalan di {url}")
    if mode == "app":
        from atsa.window import open_app_window
        def _open():
            global _window_mode
            _window_mode = open_app_window(url) == "app"
            if _window_mode:
                threading.Thread(target=_idle_watchdog, daemon=True, name="watchdog").start()
        threading.Timer(1.0, _open).start()
    elif mode == "browser":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=CFG["host"], port=int(CFG["port"]), threaded=True, debug=False)
