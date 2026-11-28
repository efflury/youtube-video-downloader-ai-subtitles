# YouTube Video Downloader — AI Subtitles

**Windows desktop application** for managing permitted YouTube video/playlist downloads, selecting clips, and creating translated subtitles with local AI.

> [!IMPORTANT]
> An independent community project, **not affiliated with or endorsed by YouTube or Google**. Only download or transform content when you have permission and when doing so complies with applicable laws and platform terms. Respect creators' rights.

## Features

- Single videos and playlists; preview titles/durations and choose individual videos or ranges with **Shift + click**.
- Resolution selection (subject to available streams); MP3 audio option.
- Download an entire video or only a chosen **start/end** interval.
- Built-in media preview of short samples (up to 30 seconds); draggable seek and clip handles.
- Per-video download progress, queue controls, confirmation before quitting during downloads.
- Translated `.srt` subtitles placed beside downloaded videos; subtitle timing shifted for clips.
- Optional AI engines:
  - **Ollama + Qwen3** — contextual, local translation (model installation required).
  - **Argos Translate** — lighter offline translation.
  - **OpenAI API** — optional paid cloud translation requiring your own API key.
- Optional local browser session access for videos requiring sign-in; **off by default**.

### Limitations

- **English source subtitles must exist** (manual or auto-generated). This version does **not** transcribe audio without captions.
- AI translations may contain errors or mistranslate specialized vocabulary. Review important subtitles.
- Some videos cannot be downloaded because of platform restrictions, unavailable streams, permissions, or technical changes.
- The built-in online preview is a *temporary short local sample*, not a full real-time YouTube player.
- No prebuilt/signature-verified `.exe` is included in this source release. Windows Smart App Control may block unsigned batch files.

## Installation (Windows 10/11)

### 1. Prerequisites

Install **Python 3.12 (64-bit)**, **FFmpeg** (including `ffprobe`), and **Deno**. Example using Windows Package Manager:

```powershell
winget install --id Python.Python.3.12 -e
winget install --id Gyan.FFmpeg -e
winget install --id DenoLand.Deno -e
```

Close and reopen your terminal after installing. Verify: `py -3.12 --version`, `ffmpeg -version`, `ffprobe -version`, and `deno --version`.

### 2. Install Python packages

Open a terminal **inside the directory containing `app.py`** (not the ZIP file):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Optional, install only the translation engine you intend to use:

```powershell
# Argos local translation
.\.venv\Scripts\python.exe -m pip install -r requirements-ai-local.txt

# OpenAI API (paid; bring your own API key)
.\.venv\Scripts\python.exe -m pip install -r requirements-ai-openai.txt
```

Ollama uses a locally running HTTP service; it does not require additional Python packages:

```powershell
winget install --id Ollama.Ollama -e
ollama pull qwen3:14b
```

If `ollama` is installed but the command is not found, reopen the terminal or use:

```powershell
"%LOCALAPPDATA%\Programs\Ollama\ollama.exe" pull qwen3:14b
```

The last command is a **CMD** command (not PowerShell); in PowerShell use `& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" pull qwen3:14b`.

### 3. Run the desktop application

```powershell
.\.venv\Scripts\python.exe app.py
```

You can subsequently create a Windows shortcut targeting `.venv\Scripts\pythonw.exe` with `app.py` as its argument and the project folder as its working directory.

## Usage

1. Paste a video or playlist URL and click **Listeyi Getir**.
2. Select individual videos, a Shift-click range, or all; choose quality, output directory, and optional clip times.
3. For subtitles, select the target language and an AI engine. Select **Firefox/Chrome/Edge/Brave** only if you explicitly want the downloader to access that browser's local YouTube session.
4. Use **Önizle / Kesit Seç** to preview a short section and refine clip timing; choose **AI altyazıyı hazırla (30 sn)** to test subtitles.
5. Click **Seçilenleri İndir**. A translated `.srt` may be created next to the media file when source English captions are available.
6. For previously downloaded videos, use **İndirilmiş videoya tam SRT hazırla** to create the subtitle without downloading the video again.

### Technical terminology

The contextual translation engine attempts to preserve domain-specific terms (for example *candle body, wick, FVG* in trading). You can customize `ict_glossary_tr.json`; other video genres are not automatically forced to use the ICT glossary.

## Troubleshooting

- **`Could not copy Chrome cookie database`**: Browser session read failed on your machine. Browser access is optional; try the **Kapalı** setting for public videos, or another browser (e.g. Firefox). Never share cookie files or browser profiles.
- **`Sign in to confirm you're not a bot`**: YouTube may require an authorized session. Browser-session access may help but is not guaranteed.
- **`HTTP Error 403`**: A source request was rejected. Update `yt-dlp` if appropriate; this app cannot guarantee platform access.
- **`ModuleNotFoundError: No module named 'glossary'`**: Download the **complete repository**, not an incremental update ZIP; keep `app.py`, `subtitles.py`, `glossary.py`, and `ict_glossary_tr.json` together.
- **Ollama CLI not found**: Use the explicit executable path shown above or add its directory to your user PATH.
- **Subtitles incorrect**: YouTube auto-captions and machine translation can be inaccurate. Test a 30-second sample before translating long videos.

## Development & tests

Python 3.12, GUI via **PySide6**, downloads via **yt-dlp**, media processing via **FFmpeg**, optional AI. Run the offline unit tests:

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```

The tests cover application logic and source-level integration; **they are not live YouTube or Windows GUI end-to-end tests**. Real downloads and playback depend on your system and available content.

See [CONTRIBUTING.md](CONTRIBUTING.md) for contributions and [SECURITY.md](SECURITY.md) for security reporting. Past updates are summarized in [CHANGELOG.md](CHANGELOG.md).

## Privacy & rights

- The **local Ollama** engine runs on your computer. The **OpenAI API** option sends subtitle text to a paid third-party API if you explicitly select it.
- The app does not bundle your API key or export browser cookies to a repository. Never commit `.env`, cookie databases, credential files, personal videos, or subtitle caches.
- Project code is distributed under the [MIT License](LICENSE); third-party dependencies retain their own licenses.
- Use only with content you are legally entitled to download, process, and translate; follow [YouTube's Terms](https://www.youtube.com/t/terms) and applicable copyright rules.
