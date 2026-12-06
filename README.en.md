# ATSA — Audio · Text · Summary · Analysis

[Bahasa Indonesia](README.md) · **English**

[![Release](https://img.shields.io/github/v/release/mudzofars/-ATSA-)](https://github.com/mudzofars/-ATSA-/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/mudzofars/-ATSA-/total)](https://github.com/mudzofars/-ATSA-/releases)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Stars](https://img.shields.io/github/stars/mudzofars/-ATSA-?style=social)](https://github.com/mudzofars/-ATSA-/stargazers)

Record audio from Zoom, Teams, YouTube or an online lecture and get a **live transcript** plus an **automatic summary / meeting notes**. Transcription runs locally on your laptop (Whisper). For the AI part you can use the Claude API, a Claude Pro or ChatGPT Plus subscription, offline Ollama, or free AI chat sites.

<p align="center"><a href="https://github.com/mudzofars/-ATSA-/releases/latest"><img alt="Download for Windows" src="https://img.shields.io/badge/Download%20for%20Windows-ATSA--setup.exe-4f8cff?style=for-the-badge&logo=windows&logoColor=white"></a></p>

![ATSA: audio sources, live transcript and detected context](docs/images/screenshot.png)

*by mudzofars* · The UI is in Indonesian; transcription and summaries work in any language Whisper supports (set `summary_language` for the summary).

An OBS-style recorder for audio only, on Windows: pick **specific apps** (Zoom, Teams, Chrome, Spotify…), **the whole system**, and/or **microphones**, and get:

* **audio.wav**: the original 48 kHz stereo recording
* **file import**: existing recordings (mp3, m4a, wav, mp4, mkv, …) go through the same pipeline
* **live transcript**: appears a few seconds after the words are spoken (local Whisper, GPU when available)
* **automatic context detection**: the AI recognizes the topic and terms, and the glossary is fed back to Whisper to prevent mishearings
* **who said what** (speaker diarization): *Pembicara 1/2/…* (Speaker 1/2) labels live, refined after Stop, renamable; runs offline on CPU
* **personal dictionary**: fix a misheard term straight from the transcript; ATSA remembers it for future recordings
* **transcript correction** using the full context after the recording ends
* **Markdown summary / minutes**: key points, decisions, action items, glossary

<table>
<tr><td><img src="docs/images/screenshot-koreksi.png" alt="Correcting a term into the personal dictionary"></td><td><img src="docs/images/screenshot-ringkasan.png" alt="Automatic summary"></td></tr>
<tr><td align="center">Misheard? Select the text → <b>✎ Koreksi</b> (correct)</td><td align="center">Automatic summary after Stop</td></tr>
</table>

### Why ATSA?

* **Privacy:** audio and transcripts stay on your laptop. Transcription works offline; only text goes to an AI, and offline mode sends nothing at all.
* **Can be free:** without an API key, summaries are made with the free tiers of ChatGPT/Gemini/Claude (manual mode) or a local Ollama model.
* **Per-app capture:** record only the Zoom audio, without WhatsApp notifications or music from other apps.
* **Good with technical jargon:** automatic context plus the personal dictionary reduce mishearings.
* **Knows who spoke:** local speaker diarization, no token or upload; the summary names who owns each action item.
* **No meeting bot:** no "notetaker" participant joins your call.

A visual walkthrough is in [docs/alur-sistem.html](docs/alur-sistem.html) (Indonesian), also under **Alur sistem** in the app. 30-second vertical videos: [dark](docs/ATSA-alur-sistem-vertikal.mp4) · [light](docs/ATSA-alur-sistem-vertikal-light.mp4).

## Requirements

* Windows 10 build 20348+ or Windows 11 (for per-app *process loopback*)
* Optional: an NVIDIA GPU, so `large-v3-turbo` runs in real time
* Optional: `ANTHROPIC_API_KEY` for automatic context, correction and summary. Without a key, recording and transcription still work, and summaries can be made for free in **manual mode**.
* Optional (subscription mode): [Claude Code](https://claude.com/claude-code) signed in with a Claude Pro/Max account. Usage counts against the subscription, not the API.
* Optional (ChatGPT subscription mode): [Codex CLI](https://github.com/openai/codex) (`npm install -g @openai/codex`), then `codex login` with a ChatGPT Plus/Pro account.
* Optional (offline, free): [Ollama](https://ollama.com) + `ollama pull qwen3:8b`. Correction and summary quality is below Claude.

## Quick install (installer)

Download `ATSA-setup-<version>.exe` from [Releases](https://github.com/mudzofars/-ATSA-/releases), run it, and open **ATSA** from the Start Menu or desktop. No Python, no .NET and no admin rights needed (installs to `%LOCALAPPDATA%\Programs\ATSA`).

* If the PC has an NVIDIA card, tick **NVIDIA GPU acceleration**: the installer downloads the CUDA libraries (±1.5 GB). Updating later by running a newer installer over the old one does not download them again.
* Set the (optional) Claude API key via Start Menu → **Atur API key (.env)**. Without a key, use **AI: Manual**.
* ATSA opens in **its own window** (Microsoft Edge/Chrome app mode: no browser tabs, no console window). Closing the window stops ATSA, unless it is still recording/processing. Need logs? Start Menu → **ATSA (mode debug, dengan konsol)**. Set `"ui_mode": "browser"` to use a normal browser tab instead.
* Recordings are saved in the `recordings` folder inside the install folder (Start Menu → **Folder rekaman**) and are kept on uninstall.

## Install from source

Needs Python 3.10+ and the .NET SDK 8/9 (only to build the `ProcLoopback.exe` helper once).

```powershell
setup.bat        # venv + dependencies + build helper + create .env
notepad .env     # set ANTHROPIC_API_KEY=sk-ant-...   (skip for manual mode)
run.bat          # opens http://127.0.0.1:8765
```

The Whisper model is downloaded on first run (~1.6 GB for large-v3-turbo). To build the installer yourself: `.venv\Scripts\python installer\build.py` (needs the .NET SDK and [Inno Setup 6](https://jrsoftware.org/isinfo.php)).

## Usage

1. Tick sources in the left panel. Apps currently playing sound are marked **memutar** (playing). Microphones can be mixed with apps; sliders set per-source volume.
2. (Optional) Fill in the **context hint**: topic, participant names, special terms.
3. Press **Rekam** (record). The transcript appears in the middle; context and glossary on the right update about every 90 seconds.
4. Press **Stop**. ATSA finishes transcribing, corrects mishearings, then streams the summary into the **Ringkasan** (summary) tab.
5. Everything is saved in `recordings/<date>_<name>/`. Old recordings can be reopened from **Riwayat** (history).

### Import an audio/video file

Already have a Zoom recording, voice note or lecture video? Click **⇪ Impor** next to Record, or drop the file onto the transcript area. Anything FFmpeg can read works (mp3, m4a, wav, ogg, opus, flac, mp4, mkv, mov, webm, …). It is processed like a live recording: transcript, speaker detection, correction and summary, and it appears in history. Only a 16 kHz audio copy (`audio.wav`) is stored; your original file is untouched.

### Manual mode: free summaries without an API

Choose **AI: Manual**. ATSA only records and transcribes on your computer, without calling any API. After Stop, the **Kirim ke AI chat** card lets you copy a ready-made prompt (instructions + session info + timestamped transcript) and opens ChatGPT, Gemini or Claude. Paste, send, then paste the answer back into ATSA and click **Simpan hasil** (save) to store it as the summary.

### Personal dictionary (Kamus pribadi)

When the live transcript gets a term wrong (e.g. "eich ji ai" instead of **HGI**): select the wrong text, or click a word underlined in yellow, then click **✎ Koreksi**, type the correct spelling and press Enter. The fix applies immediately to the transcript and to the following sentences, the correct spelling is fed to Whisper as *hotwords*, and the AI is told to use it. Entries are stored in `vocab.json` and used in every future recording. Manage them in the **Kamus pribadi** card on the right.

### Who said what (speaker diarization)

While recording, each sentence gets a colored **Pembicara 1**, **Pembicara 2**… (Speaker N) label as a quick estimate. After Stop, ATSA re-analyzes the whole `audio.wav` and refines the labels before correction and summary, so the summary can say who said what and who owns each action item.

* **Rename:** click a label (in the transcript or the **Pembicara** card), type e.g. *Dr. Lee*, press Enter. Names go into `transcript.txt`/`.srt` and the AI chat prompt; click **Proses ulang AI** so the summary uses them. Stored in `speakers.json`.
* **Number of speakers:** the **Pembicara** dropdown on the left. Auto works for most cases; pick a number when you know it (e.g. a 2-person interview) for better accuracy. *Tanpa label* turns it off.
* **Old recordings:** open from history and click **Deteksi pembicara**.

Runs locally on CPU with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (pyannote segmentation 3.0 + WeSpeaker ResNet34): no PyTorch, no HuggingFace token, no audio leaves your PC. About 5 seconds per minute of audio. The models (~28 MB) ship with the installer; from source they download on first use. Labels can be wrong with similar voices, overlapping speech or poor audio.

### Layout

Drag the dividers to resize the side panels (double-click to reset) and hide them with ⟨ / ⟩ for a wider transcript. On narrow windows the layout switches to two columns, then one column with the transcript on top.

## AI presets (`llm_preset` in `config.json`, also selectable in the UI)

|Preset|What it uses|
|-|-|
|`hemat` / `standar` / `terbaik`|Claude API: Haiku / Haiku + Sonnet / Sonnet + Opus (about $0.1 / $0.5 / $2 per hour of audio)|
|`claude_code`|Claude Pro/Max subscription via Claude Code CLI, no API key|
|`codex`|ChatGPT Plus/Pro subscription via Codex CLI, no API key|
|`offline`|Local model via Ollama|
|`manual`|No AI; send the transcript to a free AI chat yourself|

If an AI step fails (e.g. a usage limit), open the recording from history and click **Proses ulang AI** (re-run AI): no need to record again. Other keys (`whisper_model`, `language`, `summary_language`, `port`, …) are listed in the [Indonesian README](README.md#konfigurasi-configjson-opsional).

## Ethics & privacy

ATSA is meant for lectures, meetings and webinars that **you attend and are allowed to record**. It is not meant for covert recording.

* **Ask for consent first** from the lecturer, speakers or all participants, and follow your campus, company or event rules.
* **Follow the law** where you are; recording-consent rules differ by country.
* **Don't share without permission:** recordings, transcripts and summaries contain other people's words, and lecture material may be copyrighted.
* **You are responsible for how you use it.** Under the [MIT license](LICENSE) the software is provided "as is", without warranty, including for the accuracy of AI transcripts and summaries.

Audio is never sent to any AI service, only transcript text: to Anthropic (Claude API, Claude Code), to OpenAI (Codex), or to the chat site you paste it into (manual). Offline mode sends nothing. On startup ATSA asks GitHub (`api.github.com`) for the latest release, without any user data, and shows **⬆ Versi … tersedia** (new version available) when there is one; turn it off with `"check_updates": false`. ATSA is an independent project, not affiliated with Anthropic, OpenAI, Google or Microsoft.

## Contributing

Bug reports, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
