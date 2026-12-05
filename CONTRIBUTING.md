# Kontribusi ke ATSA / Contributing

Terima kasih sudah tertarik membantu! Semua bentuk kontribusi diterima: laporan bug, ide fitur, perbaikan dokumentasi, terjemahan, atau kode.
Thanks for your interest! Bug reports, feature ideas, docs fixes, translations and code are all welcome. English is fine everywhere.

## Melaporkan bug / Reporting bugs

Buka [issue baru](https://github.com/mudzofars/-Audio-Text-Summary-Analysis-ATSA-/issues/new/choose) dan pilih **Laporan bug**. Sertakan versi ATSA, preset AI, dan potongan `atsa.log` (ada di folder instalasi). **Jangan** melampirkan rekaman, transkrip, atau API key pribadi.

Pertanyaan cara pakai lebih cocok di [Discussions](https://github.com/mudzofars/-Audio-Text-Summary-Analysis-ATSA-/discussions).

## Menjalankan dari kode sumber / Running from source

Butuh Windows 10/11, Python 3.10+, dan .NET SDK 8/9.

```powershell
git clone https://github.com/mudzofars/-Audio-Text-Summary-Analysis-ATSA-.git ATSA
cd ATSA
setup.bat     # venv + dependensi + build helper ProcLoopback.exe + .env
run.bat       # http://127.0.0.1:8765
```

Peta kode singkat ada di bagian **Struktur** di [README](README.md#struktur). Bagian penting:

* `atsa/transcriber.py`: segmenter + faster-whisper
* `atsa/llm.py`: engine AI (Claude API, Claude Code, Codex, Ollama)
* `atsa/session.py`: alur satu sesi rekaman
* `web/index.html`: seluruh UI (HTML + CSS + JS tanpa build step)

## Pull request

1. Fork, lalu buat branch dari `main`, mis. `fitur/diarization` atau `fix/codex-timeout`.
2. Jaga perubahan tetap kecil dan fokus pada satu hal.
3. Coba jalankan di Windows: rekam sebentar (mis. audio YouTube) dengan preset **manual** atau preset AI yang Anda ubah.
4. Jelaskan apa yang diubah dan cara mengetesnya di deskripsi PR.

Gaya kode: ikuti gaya yang sudah ada. Teks UI dan komentar boleh Bahasa Indonesia atau Inggris.

## Ide yang sedang dicari / Wanted

* Diarization (siapa berbicara kapan) / speaker diarization
* Antarmuka bahasa Inggris / English UI toggle
* Ekspor ke DOCX/PDF / export to DOCX/PDF
* Dukungan macOS / Linux (perlu pengganti WASAPI process loopback)

Dengan berkontribusi, Anda setuju kontribusi Anda dirilis di bawah [lisensi MIT](LICENSE).
