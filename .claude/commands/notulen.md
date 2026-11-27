---
description: Buat notulen + koreksi salah dengar dari rekaman ATSA (default: rekaman terbaru)
argument-hint: "[nama folder rekaman atau petunjuk, opsional]"
---

Kamu membantu membuat notulen dari rekaman ATSA. Argumen pengguna: $ARGUMENTS

1. Tentukan folder rekaman di `recordings/`: jika argumen menyebut nama folder (atau sebagian namanya), pakai itu; jika tidak, pakai folder terbaru (nama folder diawali tanggal `YYYY-MM-DD_HHMMSS`). Sebutkan folder yang dipakai.
2. Baca `transcript.json` (segmen ber-timestamp, field `corrected` bila sudah dikoreksi) atau `transcript_raw.json`, serta `session.json` (kolom `hint` = petunjuk konteks dari pengguna) dan `context.json` bila ada. Sisa argumen yang bukan nama folder diperlakukan sebagai petunjuk konteks tambahan.
3. Kenali topik, peserta, dan istilah penting. Cari salah dengar yang jelas (nama/istilah yang bunyinya mirip tetapi tidak cocok dengan konteks). Jangan menerjemahkan, jangan merapikan gaya bicara, jangan mengganti sapaan/gelar.
4. Tulis `corrections_claude.md` di folder itu: tabel `| Timestamp | Asli | Koreksi | Alasan |` (tulis "Tidak ada koreksi" jika kosong). Jangan mengubah file transkrip asli.
5. Tulis `summary.md` di folder itu (timpa jika ada; jika sudah ada, tanyakan dulu sebelum menimpa) dalam Bahasa Indonesia, format Markdown:
   - `# <judul singkat>`
   - `**Konteks:**` jenis acara, topik, peserta/pembicara bila diketahui
   - `## Ringkasan` (1–2 paragraf), `## Poin Penting` (bullet urut alur, sertakan angka/fakta, rujuk `[mm:ss]`)
   - `## Keputusan`, `## Tindak Lanjut` (tabel `| Tugas | PIC | Tenggat |`), `## Pertanyaan Terbuka`, `## Glosarium`
   - Hilangkan bagian yang tidak ada isinya. Jangan mengarang informasi yang tidak ada di transkrip (mis. tenggat yang tidak disebut ditulis "tidak disebutkan").
6. Tampilkan ringkasan singkat di chat (judul + 3–5 poin utama + daftar tindak lanjut), lalu tawarkan analisis lanjutan (mis. tanya-jawab tentang isi rapat atau perbandingan dengan rekaman lain).

`summary.md` yang ditulis di folder rekaman otomatis muncul di panel Riwayat ATSA.
