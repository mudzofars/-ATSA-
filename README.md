# ATSA — Audio · Text · Summary · Analysis

**Bahasa Indonesia** · [English](README.en.md)

[![Rilis](https://img.shields.io/github/v/release/mudzofars/-ATSA-?label=rilis)](https://github.com/mudzofars/-ATSA-/releases/latest)
[![Unduhan](https://img.shields.io/github/downloads/mudzofars/-ATSA-/total?label=unduhan)](https://github.com/mudzofars/-ATSA-/releases)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows)
[![Lisensi MIT](https://img.shields.io/badge/lisensi-MIT-green)](LICENSE)
[![Stars](https://img.shields.io/github/stars/mudzofars/-ATSA-?style=social)](https://github.com/mudzofars/-ATSA-/stargazers)

Rekam audio dari Zoom, Teams, YouTube, atau kuliah online, lalu dapatkan **transkrip live** dan **ringkasan/notulen otomatis**. Transkripsi berjalan lokal di laptop (Whisper). Untuk AI bisa pakai Claude API, langganan Claude Pro atau ChatGPT Plus, Ollama offline, atau gratis lewat AI chat.

<p align="center"><a href="https://github.com/mudzofars/-ATSA-/releases/latest"><img alt="Download untuk Windows" src="https://img.shields.io/badge/Download%20untuk%20Windows-ATSA--setup.exe-4f8cff?style=for-the-badge&logo=windows&logoColor=white"></a></p>

![Tampilan ATSA: sumber audio, transkrip live, dan konteks yang terdeteksi](docs/images/screenshot.png)

*by mudzofars*

Perekam audio ala OBS khusus audio untuk Windows: pilih **aplikasi tertentu** (Zoom, Teams, Chrome, Spotify…), **seluruh sistem**, dan/atau **mikrofon**, lalu dapatkan:

* **audio.wav**: rekaman asli 48 kHz stereo
* **impor file**: rekaman yang sudah ada (mp3, m4a, wav, mp4, mkv, …) bisa diproses dengan cara yang sama
* **transkrip live**: muncul beberapa detik setelah diucapkan (Whisper lokal, GPU bila ada)
* **deteksi konteks otomatis**: AI mengenali topik dan istilah, lalu glosariumnya diumpankan balik ke Whisper supaya tidak salah dengar
* **siapa bicara apa** (speaker diarization): label *Pembicara 1/2/…* live, dirapikan setelah Stop, bisa diganti nama; offline di CPU
* **kamus pribadi**: koreksi istilah yang salah dengar langsung dari transkrip; ATSA mengingatnya untuk rekaman berikutnya
* **koreksi transkrip** berdasarkan konteks penuh setelah rekaman selesai
* **ringkasan/notulen** Markdown: poin penting, keputusan, tindak lanjut, glosarium

<table>
<tr><td><img src="docs/images/screenshot-koreksi.png" alt="Koreksi istilah ke kamus pribadi"></td><td><img src="docs/images/screenshot-ringkasan.png" alt="Ringkasan otomatis"></td></tr>
<tr><td align="center">Salah dengar? Blok teksnya → <b>✎ Koreksi</b></td><td align="center">Ringkasan/notulen otomatis setelah Stop</td></tr>
</table>

### Kenapa ATSA?

* **Privasi:** audio dan transkrip disimpan di laptop Anda. Transkripsi tidak butuh internet; ke AI hanya teks yang dikirim, dan mode offline tidak mengirim apa pun.
* **Bisa gratis:** tanpa API key, ringkasan dibuat lewat ChatGPT/Gemini/Claude versi gratis (mode manual), atau Ollama lokal.
* **Rekam per aplikasi:** hanya suara Zoom, tanpa notifikasi WhatsApp atau musik dari aplikasi lain.
* **Paham Bahasa Indonesia** dan istilah teknis: konteks otomatis + kamus pribadi mengurangi salah dengar.
* **Tahu siapa bicara:** deteksi pembicara jalan lokal, tanpa token atau upload; ringkasan menyebut siapa PIC-nya.
* **Tanpa bot di meeting:** tidak ada peserta "notetaker" yang ikut masuk ke rapat.

Penjelasan visual alurnya ada di [docs/alur-sistem.html](docs/alur-sistem.html), atau buka menu **Alur sistem** di aplikasi. Versi video vertikal 30 detik: [gelap](docs/ATSA-alur-sistem-vertikal.mp4) · [terang](docs/ATSA-alur-sistem-vertikal-light.mp4).

## Kebutuhan

* Windows 10 build 20348+ atau Windows 11 (untuk *process loopback* per aplikasi)
* Python 3.10+
* .NET SDK 8/9, hanya untuk mem-build helper `ProcLoopback.exe` satu kali
* Opsional: GPU NVIDIA, supaya model `large-v3-turbo` berjalan real-time
* Opsional: `ANTHROPIC\_API\_KEY` untuk konteks, koreksi, dan ringkasan otomatis. Tanpa key, rekaman dan transkripsi tetap jalan, dan ringkasan bisa dibuat gratis lewat **mode manual** (lihat di bawah).
* Opsional (mode langganan): [Claude Code](https://claude.com/claude-code) yang sudah login dengan akun Claude Pro/Max. Pemakaian dihitung dari kuota langganan, bukan API. Di folder proyek tersedia juga perintah `/notulen` untuk membuat notulen dari rekaman secara manual di Claude Code.
* Opsional (mode langganan ChatGPT): [Codex CLI](https://github.com/openai/codex) (`npm install -g @openai/codex`), lalu `codex login` dengan akun ChatGPT Plus/Pro. Pemakaian dihitung dari kuota langganan ChatGPT, bukan API.
* Opsional (mode offline, gratis): [Ollama](https://ollama.com) + `ollama pull qwen3:8b`. Kualitas koreksi dan ringkasan di bawah Claude.

## Instalasi cepat (installer)

Unduh `ATSA-setup-<versi>.exe` dari halaman [Releases](https://github.com/mudzofars/-ATSA-/releases), jalankan, lalu buka **ATSA** dari Start Menu atau desktop. Tidak perlu Python atau .NET, dan tidak perlu hak admin (terpasang di `%LOCALAPPDATA%\Programs\ATSA`).

* Bila PC punya kartu NVIDIA, centang **Akselerasi GPU NVIDIA**: installer mengunduh pustaka CUDA (±1,5 GB).
* Saat pertama dibuka, ATSA menampilkan layar **Pilih cara AI bekerja**: langganan Claude Pro/Max, langganan ChatGPT Plus/Pro, API key Anthropic (cukup ditempel, langsung dicek), Ollama offline, atau mode manual gratis. Bisa diganti kapan saja dengan klik label AI di bagian atas.
* ATSA terbuka di **jendelanya sendiri** (lewat Microsoft Edge/Chrome mode aplikasi, tanpa tab browser dan tanpa jendela konsol hitam). Menutup jendela juga menghentikan ATSA, kecuali masih merekam/memproses (ditunggu sampai selesai). Membuka ATSA lagi saat masih berjalan hanya memunculkan jendelanya. Butuh log? Start Menu → **ATSA (mode debug, dengan konsol)**.
* Rekaman tersimpan di folder `recordings` di dalam folder instalasi (Start Menu → **Folder rekaman**) dan tidak dihapus saat uninstall.

Membuat installer sendiri: `.venv\Scripts\python installer\build.py` (butuh .NET SDK dan [Inno Setup 6](https://jrsoftware.org/isinfo.php)); hasilnya di `installer\dist\`.

## Instalasi dari kode sumber

```powershell
setup.bat        # venv + dependensi + build helper + membuat .env
notepad .env     # isi ANTHROPIC\_API\_KEY=sk-ant-...   (lewati bila memakai mode manual)
run.bat          # membuka http://127.0.0.1:8765
```

Setelah `git pull` versi baru, tutup jendela `run.bat` lalu jalankan lagi agar kode baru termuat.

Saat pertama kali dijalankan, model Whisper diunduh otomatis (\~1,6 GB untuk large-v3-turbo).

## Cara pakai

1. Centang sumber di panel kiri. Aplikasi yang sedang memutar suara diberi tanda **memutar**. Mikrofon bisa digabung dengan aplikasi; slider mengatur volume per sumber.
2. (Opsional) Isi **petunjuk konteks**: topik, nama peserta, istilah khusus.
3. Tekan **Rekam**. Transkrip muncul di tengah, dan konteks/glosarium di kanan diperbarui ±90 detik sekali.
4. Tekan **Stop**. Aplikasi menyelesaikan transkripsi, mengoreksi salah dengar, lalu ringkasan di-stream di tab **Ringkasan**.
5. Semua file tersimpan di `recordings/<tanggal>\_<nama>/`. Rekaman lama bisa dibuka lagi dari panel **Riwayat**.

### Impor file audio/video

Sudah punya rekaman Zoom, voice note, atau video kuliah? Klik **⇪ Impor** di sebelah tombol Rekam, atau seret file ke area transkrip. Format apa pun yang didukung FFmpeg bisa dipakai (mp3, m4a, wav, ogg, opus, flac, mp4, mkv, mov, webm, …). File diproses seperti rekaman live: transkrip muncul bertahap, lalu deteksi pembicara, koreksi, dan ringkasan. Hasilnya masuk Riwayat seperti rekaman biasa. Yang disimpan hanya salinan audio 16 kHz (`audio.wav`); file asli Anda tidak diubah.

### Mode manual: ringkasan gratis tanpa API

Pilih **AI: Manual** di dropdown AI. ATSA hanya merekam dan mentranskripsi di komputer Anda, tanpa memanggil API apa pun. Setelah Stop (atau saat membuka rekaman dari Riwayat), muncul kartu **Kirim ke AI chat (gratis)**:

1. Klik **ChatGPT**, **Gemini**, atau **Claude**. Prompt berisi instruksi format notulen, info sesi, dan transkrip ber-timestamp disalin ke clipboard, lalu situs chat-nya dibuka.
2. Tempel (Ctrl+V) di chat dan kirim. Akun gratis cukup.
3. Transkrip panjang yang ditolak/terpotong: klik **Tampilkan file prompt** lalu upload `prompt_ringkasan.txt` ke chat.
4. Salin jawaban AI, tempel ke kotak di ATSA, klik **Simpan hasil**. Hasilnya tersimpan sebagai `summary.md` (atau `summary_chat.md` bila ringkasan ATSA sudah ada) dan tampil di tab **Ringkasan**.

Tombol yang sama juga tersedia di mode lain, misalnya untuk membandingkan ringkasan ATSA dengan AI chat.

### Kamus pribadi: ajari ATSA istilah yang sering salah dengar

Kalau transkrip live salah menulis istilah (mis. "eich ji ai" padahal maksudnya **HGI**):

1. Blok (seleksi) teks yang salah di transkrip, atau klik kata bergaris kuning, lalu klik **✎ Koreksi**.
2. Tulis ejaan yang benar, tekan Enter.

Koreksinya langsung berlaku:

* teks yang sama di transkrip saat itu ikut diperbaiki, begitu juga kalimat berikutnya;
* ejaan yang benar diumpankan ke Whisper sebagai *hotwords*, jadi ke depannya lebih jarang salah dengar;
* AI (konteks, koreksi, ringkasan, dan prompt AI chat) wajib memakai ejaan itu.

Semua entri tersimpan di `vocab.json` dan dipakai di setiap rekaman berikutnya. Kelola lewat kartu **Kamus pribadi** di panel kanan: tambah istilah (`HGI`, atau `eich ji ai = HGI`) atau hapus dengan ×. Usulan "Kemungkinan salah dengar" dari AI juga bisa langsung disetujui dengan tombol ✓.

### Siapa bicara apa (deteksi pembicara)

Saat merekam, tiap kalimat diberi label **Pembicara 1**, **Pembicara 2**, dst. dengan warna berbeda (perkiraan cepat). Setelah Stop, ATSA menganalisis ulang seluruh `audio.wav` dan merapikan labelnya sebelum koreksi dan ringkasan, sehingga ringkasan bisa menyebut siapa menyampaikan apa dan siapa PIC tindak lanjut.

* **Ganti nama:** klik label (di transkrip atau kartu **Pembicara** di kanan), ketik mis. *Pak Budi*, Enter. Nama ikut di `transcript.txt`/`.srt` dan prompt AI chat; klik **Proses ulang AI** agar ringkasan memakai nama baru. Tersimpan di `speakers.json`.
* **Jumlah pembicara:** dropdown **Pembicara** di kiri. *Deteksi otomatis* cocok untuk umumnya; bila jumlah orang diketahui (mis. wawancara 2 orang), pilih angkanya supaya lebih akurat. *Tanpa label* mematikan fitur ini.
* **Rekaman lama:** buka dari Riwayat lalu klik **Deteksi pembicara**.

Berjalan lokal di CPU dengan [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (pyannote segmentation 3.0 + WeSpeaker ResNet34), tanpa PyTorch, tanpa token HuggingFace, dan tanpa mengirim audio ke mana pun. Kecepatan ±5 detik per menit audio. Model (±28 MB) sudah termasuk di installer; dari kode sumber diunduh otomatis saat pertama dipakai. Label otomatis bisa keliru bila suara mirip, bicara bersamaan, atau kualitas audio buruk.

### Tata letak

Lebar panel kiri dan kanan bisa digeser lewat garis pembatasnya (klik dua kali untuk reset), dan tiap panel bisa disembunyikan dengan ⟨ / ⟩ supaya transkrip lebih lebar. Di jendela sempit, panel otomatis menjadi 2 kolom, lalu 1 kolom dengan transkrip di atas.

## Konfigurasi (`config.json`, opsional)

|Kunci|Default|Keterangan|
|-|-|-|
|`whisper\_model`|`auto`|`auto` = large-v3-turbo (GPU) / small (CPU); bisa `medium`, `large-v3`, …|
|`whisper\_device`|`auto`|`cuda` / `cpu`|
|`language`|`auto`|`id`, `en`, … (mengunci bahasa membuat transkripsi lebih stabil)|
|`llm\_preset`|`standar`|`hemat` (Haiku), `standar` (Haiku live + Sonnet akhir), `terbaik` (Sonnet + Opus), `claude_code` (langganan Claude Pro, tanpa API), `codex` (langganan ChatGPT Plus lewat Codex CLI, tanpa API), `offline` (Ollama), `manual` (tanpa AI; transkrip dikirim sendiri ke ChatGPT/Gemini/Claude gratis). Bisa dipilih juga di UI.|
|`llm\_model\_live` / `llm\_model\_final`|kosong|menimpa model Claude per tahap secara manual|
|`llm\_server\_fallback`|`true`|fallback server-side bila request ditolak classifier keamanan|
|`context\_interval\_sec`|`90`|jeda antar pembaruan konteks live|
|`claude\_code\_model`|`sonnet`|model untuk mode `claude\_code` (langganan Claude Pro/Max lewat Claude Code CLI, tanpa API key)|
|`codex\_model`|kosong|model untuk mode `codex`; kosong = model bawaan Codex untuk akun ChatGPT|
|`codex\_effort`|`low`|tingkat penalaran Codex (`low` / `medium` / `high`); makin tinggi makin lambat dan makin boros kuota|
|`ollama\_model`|`qwen3:8b`|model lokal untuk mode `offline`|
|`ollama\_model\_live`|kosong|model lokal untuk konteks live; kosong = konteks live mati (hemat VRAM)|
|`diarization`|`true`|deteksi pembicara (label *Pembicara N*)|
|`num\_speakers`|`0`|jumlah pembicara; `0` = otomatis|
|`diarize\_threshold`|`0.5`|ambang clustering final; makin kecil makin banyak pembicara terpisah|
|`summary\_language`|`Indonesia`|bahasa ringkasan|
|`check\_updates`|`true`|cek rilis baru di GitHub saat aplikasi dibuka|
|`ui\_mode`|`app`|`app` = jendela aplikasi sendiri, `browser` = buka di tab browser biasa|
|`port`|`8765`|port UI lokal|

## Struktur

```
app.py                     server Flask + SSE (UI lokal)
atsa/sources.py     enumerasi aplikasi (pycaw + window), mikrofon
atsa/capture.py     sumber audio, mixer, penulis WAV, downsampler
atsa/transcriber.py segmenter + faster-whisper (prompt/hotwords dari konteks)
atsa/llm.py         Claude / Claude Code / Codex / Ollama: deteksi konteks, koreksi, ringkasan
atsa/session.py     orkestrasi satu sesi rekaman
atsa/handoff.py     prompt siap-tempel untuk AI chat (mode manual)
atsa/vocab.py       kamus pribadi: koreksi istilah dari pengguna (vocab.json)
atsa/diarize.py     deteksi pembicara lokal (sherpa-onnx), nama di speakers.json
atsa/update.py      cek rilis baru di GitHub
native/ProcLoopback/       helper C# WASAPI process loopback -> PCM ke stdout
web/index.html             antarmuka
docs/alur-sistem.html      animasi penjelasan alur
installer/                 build.py + atsa.iss: membuat ATSA-setup.exe
```

## Catatan

* Audio diambil secara digital dari aplikasi, jadi volume speaker atau mute di Windows tidak memengaruhi rekaman. Mute **di dalam** aplikasi tetap berpengaruh.
* Mode "Seluruh audio sistem" mengecualikan ATSA sendiri agar tidak terjadi feedback.
* Transkrip mentah selalu disimpan (`transcript\_raw.json`); koreksi AI tercatat terpisah di `corrections.json`.
* Perkiraan biaya Claude per rapat 1 jam: Hemat ±$0,1, Standar ±$0,5, Terbaik ±$2. Mode offline dan manual gratis.
* Di mode Hemat/Standar/Offline, tulis nama peserta dan istilah penting di **petunjuk konteks**: ini cara paling efektif mencegah salah dengar.

## Etika \& privasi

### Penggunaan yang bertanggung jawab

ATSA dibuat untuk membantu mencatat kuliah, rapat, dan webinar yang **Anda ikuti dan boleh Anda rekam**. ATSA tidak ditujukan untuk merekam orang lain secara diam-diam.

* **Minta izin dulu.** Sebelum merekam, minta izin dosen, pembicara, atau semua peserta, dan ikuti aturan kampus, kantor, atau penyelenggara acara.
* **Patuhi hukum yang berlaku.** Di Indonesia, antara lain UU ITE (larangan penyadapan) dan UU Pelindungan Data Pribadi (suara, nama, dan isi pembicaraan bisa termasuk data pribadi). Di negara lain, aturan persetujuan perekaman bisa berbeda.
* **Jangan sebarkan tanpa izin.** Rekaman, transkrip, dan ringkasan berisi ucapan orang lain. Jangan unggah atau bagikan tanpa izin mereka. Materi kuliah dan webinar juga bisa dilindungi hak cipta.
* **Tanggung jawab ada pada pengguna.** Pembuat ATSA tidak bertanggung jawab atas penyalahgunaan aplikasi ini. Sesuai [lisensi MIT](LICENSE), perangkat lunak ini diberikan "apa adanya" tanpa jaminan apa pun, termasuk atas ketepatan transkrip dan ringkasan AI. Periksa kembali hasilnya sebelum dipakai untuk keperluan penting.

### Ke mana data Anda pergi

Rekaman, transkrip, dan ringkasan disimpan hanya di komputer Anda (folder `recordings/`, tidak ikut ke git). Audio tidak pernah dikirim ke layanan AI mana pun, hanya teks transkrip:

* **Claude API** (Hemat/Standar/Terbaik): teks dikirim ke API Anthropic.
* **Claude Code** dan **Codex**: teks dikirim ke Anthropic atau OpenAI lewat akun langganan Anda, dan berlaku kebijakan privasi akun tersebut.
* **Manual**: transkrip hanya keluar saat Anda sendiri menempelkannya ke AI chat. Akun gratis bisa dipakai untuk melatih model; matikan di pengaturan layanan bila perlu.
* **Offline** (Ollama): tidak ada data yang keluar dari komputer.
* **Cek update**: saat dibuka, ATSA menanyakan versi terbaru ke GitHub (`api.github.com`) tanpa mengirim data pengguna, lalu menampilkan tombol **⬆ Versi … tersedia** bila ada rilis baru. Matikan dengan `"check_updates": false`.

ATSA adalah proyek independen dan tidak berafiliasi dengan Anthropic, OpenAI, Google, atau Microsoft. Nama layanan tersebut hanya disebut sebagai layanan yang didukung.

## Kontribusi

Laporan bug, ide fitur, dan pull request sangat diterima. Lihat [CONTRIBUTING.md](CONTRIBUTING.md), atau mampir ke [Discussions](https://github.com/mudzofars/-ATSA-/discussions) untuk tanya jawab. Kalau ATSA bermanfaat, beri ⭐ supaya lebih banyak orang menemukannya.

## Lisensi

MIT. Lihat [LICENSE](LICENSE).

