# Music Editor

A personal desktop sound workshop for Windows and Linux: grab audio from a link, edit it on a waveform,
split it into parts with AI, chop beats into new sounds, and export for a clip editor or audio platforms.

The full plan and spec is in [docs/BUILD_PROMPT.md](docs/BUILD_PROMPT.md). All four build steps are in:
the editor and downloader, AI splitting, making new sounds from beats, and export, library and installers.
The full manual is [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md), with a short routine in
[docs/DAILY_USE.md](docs/DAILY_USE.md). What changed in each version is in [docs/CHANGELOG.md](docs/CHANGELOG.md), and
[docs/USER_GUIDE.md](docs/USER_GUIDE.md) has a checklist to try every feature.

![Editor, dark theme at 1366x768](docs/screenshots/dark_1366x768.png)

## What it does

- **Get audio:** open audio or the sound from a video, or download from a link (YouTube, TikTok,
  Instagram, SoundCloud and anything yt-dlp supports) with a queue and history.
  Search YouTube or SoundCloud by name, or save the sound of video files on your computer. Downloads
  keep the source's quality and go to your Music folder; exports go to `Music/Audio edits`.
- **Edit:** waveform and spectrogram, cut, copy, paste, trim, fades, gain, LUFS normalise, reverse, remove
  silence, markers and regions, unlimited undo, autosave and crash recovery.
- **Split with AI:** vocals, drums, bass and more, drum parts, lead vs backing vocals, de-reverb, with an
  optional AI Pack so the base app stays small.
- **Make new sounds:** BPM and key detection, slicer, one-shot finder, 64 pad sampler, step sequencer,
  multi-track timeline, 30 effects and one click viral presets, pitch and speed, noise reduction,
  recording and generators.
- **Export:** presets for your clipping editor (with a beat sidecar JSON), TikTok / Reels / Shorts (with a
  seamless loop option), YouTube, SoundCloud, Spotify and MP4 video. True peak limiting, a loudness report,
  tags and cover art, and batch export.
- **Library:** every folder you add, every download and every export, searchable by name, tag, kind, BPM
  and key, with preview, ratings and favourites.

![Sound library](docs/screenshots/dark_1366x768_library.png)

## Install

Download from the [Releases page](https://github.com/Zomby010/Music_editor/releases):

- **Windows:** `MusicEditor-<version>-windows-setup.exe` (Start menu entry, `.mep` project association), or
  the portable zip: unzip anywhere and run `MusicEditor.exe`.
- **Linux:** `MusicEditor-<version>-linux-x86_64.AppImage`. Make it executable (`chmod +x`) and run it.

FFmpeg is included. The first time you split a song, the app offers to download the AI Pack (about 1 GB).
Help > Check for updates looks for a newer release when you click it.

To make a release, push a tag such as `v0.4.0`: GitHub Actions builds the installers, the portable zip, the
AppImage and the AI Pack zips, self tests them, and attaches them to the release. To build on your own
computer: `pip install -e ".[package]"` then `python scripts/build.py` (Windows needs Inno Setup 6 for the
setup file).

## Run it from source

You need Python 3.12 or newer and FFmpeg.

- **Windows:** install Python from python.org, then FFmpeg with `winget install Gyan.FFmpeg`.
- **Ubuntu/Debian:** `sudo apt install python3 python3-venv ffmpeg libportaudio2`

```bash
git clone https://github.com/Zomby010/Music_editor.git
cd Music_editor
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux: source .venv/bin/activate
pip install -e ".[dev]"        # add ,midi for MIDI pad controllers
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
music_editor/core      audio, editing, analysis, effects, sampler, sequencer, projects, export, library
                       (no Qt, fully typed and tested)
music_editor/services  downloader, AI splitting, playback, recording, MIDI, export, video, updates
music_editor/ui        main window, waveform and timeline views, panels, dialogs, theme (QSS + tokens)
packaging/             PyInstaller spec, Inno Setup script, AppImage script and desktop file
scripts/               build, FFmpeg fetch, icon, AI Pack and screenshot scripts
```
