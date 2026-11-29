# Music Editor

A personal desktop sound workshop for Windows and Linux: grab audio from a link, edit it on a waveform,
split it into parts with AI, chop beats into new sounds, and export for a clip editor or audio platforms.

The full plan and spec is in [docs/BUILD_PROMPT.md](docs/BUILD_PROMPT.md). This is **Step 1: the core
editor and downloader**.

![Editor, dark theme at 1366x768](docs/screenshots/dark_1366x768.png)

## What works now (Step 1)

- Open audio or the sound from a video (WAV, MP3, FLAC, OGG, Opus, M4A, AIFF, WMA, MP4, MOV, MKV, WEBM)
  by menu, drag and drop, or recent files.
- Download audio from a link (YouTube, TikTok, Instagram, SoundCloud and anything yt-dlp supports), with
  title and thumbnail preview, an optional start/end time, a queue with cancel and retry, and history.
- Waveform editor: zoom (wheel, pinch, Ctrl+= / Ctrl+-), scroll, click and drag to select, Shift+click to
  extend, overview strip, spectrogram view, optional zero-crossing snap.
- Edits: cut, copy, paste, delete, trim, duplicate, insert silence, fade in/out (linear, log, S curve),
  gain, normalise to peak or LUFS, reverse, invert, mono/stereo, remove silence. Unlimited undo with a
  History panel you can click to go back.
- Markers and named regions; export each region as its own file.
- Playback with loop, play selection, preview speed (0.5x to 2x) and level meters.
- Export to WAV (16/24/32 float), MP3 (CBR or V0), FLAC, OGG, Opus and M4A, with optional loudness
  normalising and title/artist tags.
- Autosave every 2 minutes and recovery after a crash. The original file is never overwritten.
- Dark and light themes, accent colours, UI scale 80 to 150%, compact mode, focus mode (F11), and side panels
  that fold into icon strips on laptop screens. Ctrl+K opens a command search.

## Run it from source

You need Python 3.12 or newer and FFmpeg.

- **Windows:** install Python from python.org, then FFmpeg with `winget install Gyan.FFmpeg`.
- **Ubuntu/Debian:** `sudo apt install python3 python3-venv ffmpeg libportaudio2`

```bash
git clone https://github.com/Zomby010/Music_editor.git
cd Music_editor
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m music_editor
```

## Tests

```bash
pytest -q                  # unit and interface tests (interface runs offscreen)
ruff check music_editor tests && mypy music_editor/core
python scripts/screenshots.py artifacts/screenshots
```

GitHub Actions runs all of this on Windows and Ubuntu for every pull request.

## Layout

```
music_editor/core      audio buffer, editing, analysis, file I/O, undo (no Qt, fully tested)
music_editor/services  downloader, playback, settings, background jobs
music_editor/ui        main window, waveform view, panels, dialogs, theme (QSS + tokens)
```
