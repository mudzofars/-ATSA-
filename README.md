# ATSA — Audio · Text · Summary · Analysis

*by mudzofars*

Perekam audio ala OBS khusus audio untuk Windows: pilih **aplikasi tertentu** (Zoom, Teams, Chrome, Spotify…), **seluruh sistem**, dan/atau **mikrofon**, lalu dapatkan:

* **audio.wav**: rekaman asli 48 kHz stereo
* **transkrip live**: muncul beberapa detik setelah diucapkan (Whisper lokal, GPU bila ada)
* **deteksi konteks otomatis**: Claude mengenali topik dan istilah, lalu glosariumnya diumpankan balik ke Whisper supaya tidak salah dengar
* **koreksi transkrip** berdasarkan konteks penuh setelah rekaman selesai
* **ringkasan/notulen** Markdown: poin penting, keputusan, tindak lanjut, glosarium

Penjelasan visual alurnya ada di [docs/alur-sistem.html](docs/alur-sistem.html), atau buka menu **Alur sistem** di aplikasi.

## Kebutuhan

* Windows 10 build 20348+ atau Windows 11 (untuk *process loopback* per aplikasi)
* Python 3.10+
* .NET SDK 8/9, hanya untuk mem-build helper `ProcLoopback.exe` satu kali
* Opsional: GPU NVIDIA, supaya model `large-v3-turbo` berjalan real-time
* Opsional: `ANTHROPIC\_API\_KEY` untuk konteks, koreksi, dan ringkasan. Tanpa key, rekaman dan transkripsi tetap jalan.
* Opsional (mode langganan): [Claude Code](https://claude.com/claude-code) yang sudah login dengan akun Claude Pro/Max. Pemakaian dihitung dari kuota langganan, bukan API. Di folder proyek tersedia juga perintah `/notulen` untuk membuat notulen dari rekaman secara manual di Claude Code.
* Opsional (mode offline, gratis): [Ollama](https://ollama.com) + `ollama pull qwen3:8b`. Kualitas koreksi dan ringkasan di bawah Claude.

## Instalasi \& menjalankan

```powershell
setup.bat        # venv + dependensi + build helper + membuat .env
notepad .env     # isi ANTHROPIC\_API\_KEY=sk-ant-...
run.bat          # membuka http://127.0.0.1:8765
```

Saat pertama kali dijalankan, model Whisper diunduh otomatis (\~1,6 GB untuk large-v3-turbo).

## Cara pakai

1. Centang sumber di panel kiri. Aplikasi yang sedang memutar suara diberi tanda **memutar**. Mikrofon bisa digabung dengan aplikasi; slider mengatur volume per sumber.
2. (Opsional) Isi **petunjuk konteks**: topik, nama peserta, istilah khusus.
3. Tekan **Rekam**. Transkrip muncul di tengah, dan konteks/glosarium di kanan diperbarui ±90 detik sekali.
4. Tekan **Stop**. Aplikasi menyelesaikan transkripsi, mengoreksi salah dengar, lalu ringkasan di-stream di tab **Ringkasan**.
5. Semua file tersimpan di `recordings/<tanggal>\_<nama>/`. Rekaman lama bisa dibuka lagi dari panel **Riwayat**.

## Konfigurasi (`config.json`, opsional)

|Kunci|Default|Keterangan|
|-|-|-|
|`whisper\_model`|`auto`|`auto` = large-v3-turbo (GPU) / small (CPU); bisa `medium`, `large-v3`, …|
|`whisper\_device`|`auto`|`cuda` / `cpu`|
|`language`|`auto`|`id`, `en`, … (mengunci bahasa membuat transkripsi lebih stabil)|
|`llm\_preset`|`standar`|`hemat` (Haiku), `standar` (Haiku live + Sonnet akhir), `terbaik` (Sonnet + Opus), `claude_code` (langganan Pro, tanpa API), `offline` (Ollama). Bisa dipilih juga di UI.|
|`llm\_model\_live` / `llm\_model\_final`|kosong|menimpa model Claude per tahap secara manual|
|`llm\_server\_fallback`|`true`|fallback server-side bila request ditolak classifier keamanan|
|`context\_interval\_sec`|`90`|jeda antar pembaruan konteks live|
|`claude\_code\_model`|`sonnet`|model untuk mode `claude\_code` (langganan Claude Pro/Max lewat Claude Code CLI, tanpa API key)|
|`ollama\_model`|`qwen3:8b`|model lokal untuk mode `offline`|
|`ollama\_model\_live`|kosong|model lokal untuk konteks live; kosong = konteks live mati (hemat VRAM)|
|`summary\_language`|`Indonesia`|bahasa ringkasan|
|`port`|`8765`|port UI lokal|

## Struktur

```
app.py                     server Flask + SSE (UI lokal)
atsa/sources.py     enumerasi aplikasi (pycaw + window), mikrofon
atsa/capture.py     sumber audio, mixer, penulis WAV, downsampler
atsa/transcriber.py segmenter + faster-whisper (prompt/hotwords dari konteks)
atsa/llm.py         Claude / Ollama: deteksi konteks, koreksi, ringkasan
atsa/session.py     orkestrasi satu sesi rekaman
native/ProcLoopback/       helper C# WASAPI process loopback -> PCM ke stdout
web/index.html             antarmuka
docs/alur-sistem.html      animasi penjelasan alur
```

## Catatan

* Audio diambil secara digital dari aplikasi, jadi volume speaker atau mute di Windows tidak memengaruhi rekaman. Mute **di dalam** aplikasi tetap berpengaruh.
* Mode "Seluruh audio sistem" mengecualikan ATSA sendiri agar tidak terjadi feedback.
* Transkrip mentah selalu disimpan (`transcript\_raw.json`); koreksi AI tercatat terpisah di `corrections.json`.
* Perkiraan biaya Claude per rapat 1 jam: Hemat ±$0,1, Standar ±$0,5, Terbaik ±$2. Mode offline gratis.
* Di mode Hemat/Standar/Offline, tulis nama peserta dan istilah penting di **petunjuk konteks**: ini cara paling efektif mencegah salah dengar.

## Etika \& privasi

Minta izin semua peserta sebelum merekam percakapan. Rekaman, transkrip, dan ringkasan disimpan hanya di komputer Anda (folder `recordings/`, tidak ikut ke git). Di mode Claude, teks transkrip dikirim ke API Anthropic untuk diproses; audionya tidak. Di mode offline tidak ada data yang keluar dari komputer.

## Lisensi

MIT. Lihat [LICENSE](LICENSE).

