# Build Prompt: Music Editor (desktop audio editor, stem splitter and sound maker)

> Paste this whole file into a coding assistant, or keep it in the repo as `docs/BUILD_PROMPT.md`.
> It includes the full styling (Qt stylesheet, colour tokens and loader) in Appendix A.
> It is the single source of truth for what to build. Where it says MUST, do it. Where it says SHOULD, do it unless there is a strong reason not to, and write that reason down in `docs/DECISIONS.md`.

---

## 1. Your role and the goal

You are a senior Python desktop and audio engineer. Build a **personal desktop app for Windows 10/11 and Linux (Ubuntu 22.04+, Fedora 39+)** that lets one person:

1. **Grab audio** from a link (YouTube, TikTok, Instagram, X, SoundCloud and anything else yt-dlp supports) or from files on disk.
2. **Edit it** on a waveform: cut, trim, copy, paste, fade, reverse, change speed and pitch, add effects.
3. **Split it into parts** with AI: vocals, drums, bass, other instruments, and then split the drums again into kick, snare, hi-hats, toms and cymbals.
4. **Chop beats into single hits** and play them on a pad grid or a step sequencer to make brand new beats and sounds.
5. **Make original sounds** by layering, recording a mic, and designing effects chains.
6. **Export** finished sounds for two destinations: the owner's own video **clipping editor**, and **audio platforms** (TikTok sounds, YouTube, SoundCloud, Instagram, Spotify via distributors).

The owner is one person using it for their own work. Favour speed of use, keyboard shortcuts and "one click does the obvious thing" over enterprise features. It is not a full DAW like a commercial studio; it is a fast **sound workshop**.

Working name: **Music Editor** (keep the name in one constant so it is easy to rename).

---

## 2. Tech stack (fixed choices)

| Area | Choice | Why |
|---|---|---|
| Language | Python 3.12 | All key audio and AI libraries are Python |
| UI toolkit | PySide6 (Qt 6), Qt Widgets | Native on Windows and Linux, styled with QSS (Qt's CSS) |
| Env and deps | `uv` with `pyproject.toml` and a lock file | Fast, reproducible |
| Decoding and encoding | FFmpeg (bundled binary) called through `subprocess`, plus `soundfile` for WAV/FLAC | Reads every format |
| Playback and recording | `sounddevice` (PortAudio) | Low latency, cross platform |
| DSP and effects | `numpy`, `scipy`, Spotify `pedalboard` (effects, pitch shift, time stretch, VST3 hosting) | Fast and good quality |
| Analysis | `librosa` (onsets, beats, tempo, key, spectrogram) | Standard tool |
| Loudness | `pyloudnorm` | LUFS measuring and normalising |
| Noise reduction | `noisereduce` | Simple and good |
| Downloading | `yt-dlp` (as a library, updatable from inside the app) | Most sites supported |
| AI stem splitting | `audio-separator` (runs BS-RoFormer, Mel-Band RoFormer, MDX23C, Demucs models) | Best free quality in 2026 |
| Drum splitting | DrumSep model family (MDX23C DrumSep, loaded through `audio-separator`) | Kick, snare, toms, hi-hat, ride, crash |
| AI runtime | PyTorch / ONNX Runtime. CUDA on NVIDIA, DirectML on Windows non NVIDIA GPUs where supported, CPU otherwise | Works on any machine |
| Tags | `mutagen` | ID3 and other metadata, cover art |
| MIDI input (optional) | `mido` + `python-rtmidi` | Play pads from a MIDI keyboard |
| Tests | `pytest`, `pytest-qt`, `hypothesis` for DSP edge cases | |
| Lint and types | `ruff` (lint + format), `mypy --strict` on `core/` | |
| Packaging | PyInstaller (one folder build), Inno Setup for the Windows installer, AppImage for Linux | |
| CI | GitHub Actions on `windows-latest` and `ubuntu-latest` | |

Rules:
- **The UI thread never does heavy work.** Decoding, rendering, analysis, AI and downloads run in workers (`QThreadPool` for short jobs, a separate **process** for AI so it can be cancelled and cannot freeze or crash the UI).
- **The AI parts are an optional "AI Pack".** The base installer stays small (aim under 250 MB). On first use of splitting, the app offers to download the AI runtime and models into the user data folder, with a progress bar, size shown up front, and resume on failure.
- No network calls except: downloads the user asks for, model downloads the user agrees to, and the yt-dlp self-update. No telemetry.

---

## 3. Architecture

```
music_editor/
  app.py                 # entry point, QApplication, theme load, crash handler
  config.py              # paths, constants, app name
  core/                  # NO Qt imports here. Pure Python + numpy. Fully unit tested.
    audio_buffer.py      # AudioBuffer: float32 numpy (frames, channels) + sample_rate
    io.py                # load/save any format via ffmpeg/soundfile, probe metadata
    edits.py             # cut, copy, paste, trim, fade, gain, normalise, reverse, silence, crossfade
    dsp.py               # pitch, time stretch, filters, EQ, effects chains (pedalboard)
    analysis.py          # peaks for waveform, onsets, beats, BPM, key, loudness, spectrogram
    slicer.py            # beat/onset slicing, transient detection, one-shot export
    project.py           # Project, Track, Clip, Marker, Region model + JSON save/load
    history.py           # undo/redo command stack
    render.py            # mixdown of tracks to a buffer, export presets
    presets.py           # effect presets and export presets (JSON files)
    library.py           # sound library index (SQLite), tags, search
  services/              # long running jobs, can use Qt signals
    downloader.py        # yt-dlp wrapper
    separator.py         # AI stem + drum splitting, runs in a subprocess
    models.py            # AI model manager: list, download, verify sha256, delete
    playback.py          # audio engine: play, loop, scrub, metronome, record
    jobs.py              # job queue with progress, cancel, retry
  ui/
    main_window.py
    widgets/             # waveform view, spectrogram view, timeline, track header,
                         # pad grid, step sequencer, meters, knobs, transport bar
    panels/              # library, downloader, stems, effects, slicer, export, history
    dialogs/             # settings, model manager, about, shortcut editor
    theme/               # tokens.json, theme.qss.template, icons/
  resources/
tests/
  unit/  ui/  fixtures/  # fixtures are GENERATED in conftest (sine, noise, clicks), not stored
docs/
  BUILD_PROMPT.md  DECISIONS.md  USER_GUIDE.md  CHANGELOG.md
```

### Data model
- **Source asset**: an imported or downloaded file, converted once to a 32 bit float WAV in the project's `assets/` folder. Never modified. Store original URL, title, uploader, duration, download date and a content hash.
- **Clip**: a reference to a source asset with in/out points, gain, fades, speed, pitch, reverse flag and an effects chain. Editing is **non destructive** where practical; destructive "Apply" (bake) is offered for heavy effects.
- **Track**: ordered clips on a timeline, with volume, pan, mute, solo, colour, name and its own effects chain.
- **Project**: tracks, tempo (BPM), time signature, key, markers, regions, pad kits, sequencer patterns. Saved as `MyProject.mep/` folder containing `project.json` + `assets/` + `renders/` + `stems/`. JSON has a `schema_version` and a migration function.
- **History**: every edit is a command object with `do()` and `undo()`. Unlimited undo per session (memory capped, oldest dropped). History panel lists steps and lets you jump back.
- **Autosave** every 2 minutes to a sidecar file, and crash recovery on next launch.

### Audio engine rules
- Internal format: float32, project sample rate (default 48 kHz, option 44.1 kHz). Resample on import with high quality (soxr through ffmpeg or `soxr` package).
- Playback must start within 100 ms of pressing Space. Use a callback stream with a ring buffer; never allocate in the audio callback.
- Live preview of effects while playing, with a bypass toggle (A/B compare).
- Show clipping: meters turn red above 0 dBFS, and export warns if the result clips.

---

## 4. Features, in build order

Each step ends with: working feature, tests passing on Windows and Linux CI, screenshots, a short manual test checklist for the owner, and an entry in `CHANGELOG.md`.

### Step 1: Core editor and downloader

**Import**
- Open files by menu, drag and drop onto the window, or paste a path. Formats: WAV, MP3, FLAC, OGG, OPUS, M4A/AAC, AIFF, WMA, and the audio track from video files (MP4, MOV, MKV, WEBM).
- Recent files and recent projects lists.

**Downloader panel**
- Paste a URL (also auto detect a URL on the clipboard when the panel opens). Show title, thumbnail, duration and uploader before downloading.
- Options: audio only (default) at best quality, optional start and end time so you only grab the viral part, and "open in editor when done".
- Queue several links, see progress, cancel, retry. Download history with source links.
- "Update downloader" button that updates yt-dlp in place, because sites change often.
- Support a cookies file from the browser (user picks it) for sites that need a login. Never store passwords.
- Clear message when a site blocks or a link is private, instead of a stack trace.
- Short, visible note: "Only download what you have the right to use. Reposting others' audio can be flagged for copyright."

**Waveform editor**
- Zoomable, scrollable waveform (mouse wheel zooms around cursor, Shift+wheel scrolls, pinch zoom on touchpads). Multi resolution peak cache so a 1 hour file zooms smoothly.
- Stereo shows two lanes; option to view mid/side or mono.
- Time ruler in min:sec:ms, or bars:beats when a BPM is set. Toggle with one click.
- Click to place the cursor, drag to select, Shift+click to extend. Select all, select to start or end. Zero crossing snap option to avoid clicks.
- Edits: cut, copy, paste, paste as new track, delete, crop to selection (trim), insert silence, split at cursor, duplicate selection, fade in, fade out (linear, log, S curve), crossfade at joins, gain, normalise (peak or LUFS), reverse, invert, mono to stereo and back, remove silence (threshold + minimum length).
- Markers (M key) and named regions; jump between them; export regions as separate files.
- Playback: play/pause (Space), play selection, loop selection (L), stop and return to start, scrub by dragging the playhead, playback speed preview (0.5x to 2x) without changing the file.
- Level meters (peak and RMS), current position, selection length, and selection start/end shown as editable numbers.
- Undo/redo (Ctrl+Z, Ctrl+Shift+Z and Ctrl+Y) and a History panel.
- Spectrogram view toggle (great for spotting where a vocal starts).

**Export (basic)**
- Export whole file, selection, or each region. WAV (16/24/32 float), MP3 (128 to 320 kbps, VBR), FLAC, OGG, OPUS, M4A/AAC.
- Remember last export folder and format.

### Step 2: Split songs into parts (AI)

- **One click "Split"** with a choice of mode:
  - 2 stems: vocals + instrumental (beat)
  - 4 stems: vocals, drums, bass, other
  - 6 stems: vocals, drums, bass, guitar, piano, other (when the model supports it)
  - Extras: lead vs backing vocals, de-reverb / de-echo, crowd or noise removal (via available models)
- **Drum split**: take the drums stem (or any drum loop) and split into kick, snare, toms, hi-hat, ride, crash.
- **Quality setting**: Fast (smaller model, CPU friendly), Balanced, Best (BS-RoFormer / ensemble). Show estimated time before starting, based on file length and detected hardware.
- **Hardware detection**: report NVIDIA CUDA, DirectML, or CPU in Settings and in the split dialog. Let the user force CPU.
- **Model manager** dialog: list models with size, what they are good at, installed or not, download, delete, and a disk space total. Verify each download with a checksum.
- Runs as a job in a separate process: progress bar, time left, cancel. Splitting the same file with the same model again uses the cache (keyed by file hash + model + settings).
- Results open as **new tracks**, coloured and named (e.g. "Song - Vocals"), with mute and solo, so the owner can hear any combination immediately. Option to sum the selected stems back to one track.
- "Remove vocals" and "Keep only vocals" shortcuts in the Edit menu for the most common jobs.
- Run splitting on a selection only, to save time on long files.

### Step 3: Make new sounds from beats

**Beat and key analysis**
- Detect BPM (with half/double correction buttons), downbeats and musical key. Show beat grid lines on the waveform. Tap tempo button.
- Snap edits and selections to the beat grid (toggle with S).

**Slicer**
- Slice a loop or stem by: detected transients (sensitivity slider), beat grid (1/4, 1/8, 1/16 notes), or equal parts. Slice lines are draggable, addable and deletable before committing.
- Preview each slice by clicking it. Auto trim silence and add tiny fades to each slice so there are no clicks.
- **Isolate one-shots**: on a drum stem (or the drum split parts), find every hit, group similar hits (simple feature clustering on MFCC/spectral centroid), and let the user keep the best kick, snare, hat, etc. Export as a named kit (`Kick_01.wav` ...).

**Pad sampler**
- 4x4 pad grid (with 4 banks = 64 pads). Drag slices or any file onto a pad. Play pads with mouse, computer keyboard (rows Q-R, A-F, Z-V, 1-4 layout) or a MIDI controller.
- Per pad: volume, pan, pitch (semitones and cents), start/end, reverse, one-shot vs hold vs loop, choke groups (open hat cuts off with closed hat), ADSR envelope, filter.
- Save and load pad kits.

**Step sequencer**
- 16 or 32 steps per pad row, per-step velocity, swing, pattern length, tempo from project. Patterns A to H, chain patterns into a song.
- "Render pattern to track" so the result becomes normal audio you can edit and export.
- Record pad playing live into the sequencer (quantise option).

**Sound design and effects**
- Effects rack per clip, per track and on the master: EQ (parametric), compressor, limiter, gate, reverb, delay, chorus, phaser, flanger, distortion, bitcrusher, filter (low/high/band pass with resonance and an LFO or envelope), pitch shift, time stretch, stereo widener, gain. Drag to reorder, bypass each, save chains as presets.
- **VST3 plugin hosting** through pedalboard (scan a user chosen folder). Mark this as experimental.
- **Pitch and speed**: change tempo without pitch, pitch without tempo, or both together ("vinyl" style). Formant keep option where available.
- **One click viral style presets** (each is just a saved effects chain, editable):
  - Slowed + reverb
  - Sped up / nightcore
  - Bass boosted
  - 8D audio (auto pan + reverb)
  - Lo-fi (bitcrush, low pass, vinyl noise, wobble)
  - Phonk cowbell style distortion
  - Telephone / radio voice
  - Underwater / muffled
  - Echo tail ending
  - Reverse reverb swell
  - Vocal chop (slice vocal + pitch to key)
  - Stutter / glitch
- **Noise reduction**: pick a noise sample region, then reduce.
- **Record**: from microphone or line in, with input meter, count in, and punch-in over a selection. Monitoring on/off.
- **Generators**: tone (sine, square, saw, noise), simple 808 style kick and sub bass generator with pitch envelope, riser and impact (whoosh) generator, silence. Useful for transitions in the clipping editor.
- **Layering**: simple multi track timeline. Drag clips between tracks, move with snap, trim clip edges, clip gain, per track volume/pan/mute/solo, track colours. Mixdown to one file.

### Step 4: Export, library and installers

**Export presets** (editable and user addable):
- *Clipping editor*: WAV 48 kHz 24 bit, -14 LUFS, true peak -1 dB, filename pattern `{project}_{region}_{date}.wav`, to a chosen "hand off" folder. Also write a small sidecar JSON with BPM, key, duration, markers and beat times so the clipping editor can cut video on the beat.
- *TikTok / Reels / Shorts sound*: MP3 320 or AAC, -14 LUFS, trimmed to a chosen length (15 s, 30 s, 60 s) with an auto fade out, optional "loop point finder" so the end flows into the start.
- *YouTube*: AAC 48 kHz, -14 LUFS.
- *SoundCloud*: WAV or FLAC lossless, -14 LUFS (or -9 to -11 LUFS "loud" option).
- *Spotify via distributor*: WAV 44.1 kHz 16 or 24 bit, -14 LUFS integrated, -1 dBTP.
- *Video for platforms that need video*: MP4 with a static cover image or an animated waveform, made with ffmpeg.
- Metadata: title, artist, album, genre, BPM, key, year, comment, cover art. Remembered per project.
- **Batch export**: all regions, all stems, all pads, or a folder of files with the same preset.
- Show a loudness report (integrated LUFS, short term max, true peak, LRA) before and after.

**Sound library**
- A library panel that indexes chosen folders (and everything the app exports) into SQLite: name, duration, BPM, key, tags, type (loop, one-shot, vocal, fx), source URL, rating, favourite.
- Search box with filters, preview on click (with tempo sync option), drag into the editor or onto a pad.
- Auto tags from analysis (BPM, key, loop vs one-shot, "has vocals").

**Installers and updates**
- Windows: Inno Setup installer and a portable zip. Start menu entry, file association for `.mep` projects, uninstaller that keeps user data unless asked.
- Linux: AppImage (plus a `.desktop` file and icon). Optional `.deb` later.
- FFmpeg bundled for both. AI Pack downloaded on demand (see section 2).
- "Check for updates" against GitHub Releases (manual click, not automatic).

### Later ideas (do not build unless asked)
- Auto-tune / pitch correction for vocals.
- Chord and melody detection to MIDI.
- Text to sound effects or AI music generation with a local model.
- "Meme sound" quick mode: paste link, auto find the loudest or most repeated hook, cut to 10 s, apply a preset, export.
- Sync with the clipping editor over a local folder watch or local HTTP.

---

## 5. User interface

### Layout (main window)
```
+-----------------------------------------------------------------------------+
| Menu bar: File  Edit  View  Audio  AI  Tools  Help                          |
| Toolbar: Open  Download  Undo Redo | Select Cut Copy Paste | Split | Export  |
+--------------+-------------------------------------------+------------------+
| LEFT DOCK    |  CENTRE: tabs                             | RIGHT DOCK       |
| (tabs)       |  [Editor] [Timeline] [Pads] [Sequencer]   | (tabs)           |
| Library      |                                           | Inspector        |
| Downloads    |  ruler                                    | Effects rack     |
| Stems        |  waveform / spectrogram / tracks          | Slicer settings  |
| History      |                                           | Export           |
|              |  overview strip (whole file mini map)     |                  |
+--------------+-------------------------------------------+------------------+
| Transport: |< > || [] O loop  00:01:23.456  sel 00:00:04.000  120 BPM  Am   |
|            metronome  speed 1.0x  meters [|||||||||   ]  CPU 12%  job: 45%   |
+-----------------------------------------------------------------------------+
```
- Docks are Qt dock widgets: movable, closable, tabbable, and the layout is saved per user. "Reset layout" in the View menu.
- A **command palette** (Ctrl+K) to search every action by name.
- Every toolbar button has a tooltip with its shortcut. Every action is in a menu.

### Must fit a laptop screen
- **Minimum supported window: 1280 x 720** (and usable at 1366 x 768 with the taskbar showing). Also look good at 1920 x 1080, 2560 x 1440 and on 4K.
- Respect system scaling (100% to 200%) on Windows and Linux. Enable Qt high DPI scaling with `PassThrough` rounding so 125% and 150% look sharp. Icons are SVG.
- **UI scale setting** in Settings (80% to 150%) that scales fonts, spacing and control sizes from the theme tokens, applied live without restart.
- **Responsive behaviour** based on window width:
  - Width >= 1600: both docks open by default.
  - 1280 to 1599: right dock open, left dock collapses to an icon strip (click an icon to slide the panel out over the editor).
  - Under 1280 (or when the window is snapped to half screen): both docks collapse to icon strips, toolbar shows icons only, transport bar wraps into two rows.
  - Height under 800: hide the overview strip and use the compact transport bar.
- **Compact mode** toggle (View menu, Ctrl+Shift+M) for small screens: smaller paddings, hides labels on toolbar buttons.
- **Focus mode** (F11 or Ctrl+Shift+F): hides all docks so the waveform uses the whole screen.
- Splitters remember their sizes. No control is ever cut off; panels scroll instead of squashing.
- Touchpad friendly: two finger scroll to pan, pinch to zoom, no actions that need a middle mouse button.

### Look and feel
- Dark theme by default, light theme option, and "follow system". Accent colour picker (6 presets plus custom).
- Styled entirely through the QSS theme in `ui/theme/` (the exact files are in **Appendix A** at the end of this prompt; create them verbatim). The template uses `{{token}}` placeholders that a small loader fills from `tokens.json`, multiplies sizes by the UI scale, and applies with `app.setStyleSheet()`. No colours are hard coded in Python except in custom painted widgets, which MUST read the same tokens.
- Custom painted widgets (waveform, meters, pads, knobs) use the tokens for colours: waveform fill, waveform selected, playhead, beat grid, marker, region, and each stem type colour (vocals pink, drums orange, bass purple, other teal, kick red, snare yellow, hats cyan).
- Smooth but quick: animations under 150 ms, and an option to turn them off.
- Accessible: all actions keyboard reachable, visible focus rings, text contrast at least 4.5:1, never rely on colour alone (stems also have icons and names).

### Default keyboard shortcuts (editable in a shortcut editor)
| Action | Keys |
|---|---|
| Play / pause | Space |
| Play selection | Shift+Space |
| Loop toggle | L |
| Stop and go to start | Home / Enter |
| Record | R |
| Undo / redo | Ctrl+Z / Ctrl+Shift+Z, Ctrl+Y |
| Cut, copy, paste, delete | Ctrl+X, Ctrl+C, Ctrl+V, Delete |
| Trim to selection | Ctrl+T |
| Split at cursor | Ctrl+E |
| Fade in / fade out | Ctrl+Shift+I / Ctrl+Shift+O |
| Normalise | Ctrl+Shift+N |
| Add marker | M |
| Snap toggle | S |
| Zoom in / out / fit | Ctrl+= / Ctrl+- / Ctrl+0 |
| Split stems | Ctrl+Shift+S |
| Download from link | Ctrl+D |
| Export | Ctrl+Shift+E |
| Command palette | Ctrl+K |
| Focus mode | F11 |
| Pads | Q W E R / A S D F / Z X C V / 1 2 3 4 (when Pads tab has focus) |

---

## 6. Settings
- Audio: output device, input device, sample rate, buffer size (latency), test tone button.
- Paths: projects folder, downloads folder, export hand off folder, library folders, models folder, cache folder with "clear cache" and size shown.
- AI: device (Auto / NVIDIA / DirectML / CPU), default quality, max parallel jobs.
- Appearance: theme, accent, UI scale, compact mode, animations.
- Editing: default fade length, zero crossing snap, autosave interval, undo memory limit.
- Downloader: default format, cookies file, update yt-dlp.
- Stored as JSON in the OS user config folder (`%APPDATA%/MusicEditor` on Windows, `~/.config/music-editor` on Linux). Data and models in `%LOCALAPPDATA%` / `~/.local/share`.

---

## 7. Quality rules

**Performance targets**
- App opens in under 3 s on a mid range laptop (AI Pack not loaded until needed).
- Open a 5 minute MP3 and show the waveform in under 2 s.
- Edits on a 5 minute file apply in under 200 ms (except heavy effects, which show progress).
- Memory under 1.5 GB with a 10 minute project with 6 stems.

**Reliability**
- Never lose work: autosave, crash recovery, and "you have unsaved changes" prompts.
- Source assets are never overwritten.
- Every failing job shows a plain language message plus a "Copy details" button. Full logs (rotating, 5 files x 2 MB) in the user data folder, "Open logs folder" in Help.
- Global exception hook shows a friendly crash dialog instead of closing silently.

**Code**
- `core/` has no Qt imports and has type hints everywhere; `mypy --strict` passes on it.
- `ruff check` and `ruff format --check` pass. Functions small, names clear, docstrings on public functions.
- No blocking calls on the UI thread (add a debug mode that warns if the event loop stalls over 50 ms).
- All file paths through `pathlib`, works with spaces and non English characters in paths on both OSes.

---

## 8. Testing

- **Unit tests (core/)**: generated fixtures (sine at known frequency, white noise, click track at known BPM, stereo test with different left and right). Assert exact lengths after cut/trim/paste, fade curves, gain in dB, normalise reaches target LUFS within 0.5 dB, reverse twice equals original, BPM detected within 1 BPM on the click track, slicer finds the right number of clicks, export then reload gives the same audio (within codec tolerance), project save then load is identical, undo/redo returns exact buffers. Use `hypothesis` for random selections and edits.
- **UI tests (pytest-qt, offscreen)**: window opens at 1280x720 and 1920x1080 with nothing cut off; open file, select, cut, undo; responsive docks collapse at the right widths; theme switch works; every menu action exists and has a shortcut or is reachable.
- **Screenshot tests**: render main views at 1366x768 and 1920x1080 in dark and light themes to `artifacts/screenshots/` in CI for review.
- **AI tests**: marked `@pytest.mark.ai`, run on a 5 second clip with the smallest model on CPU; check stems are produced with the right length and that vocals + instrumental roughly sum to the input. Skipped by default locally, run nightly in CI.
- **Downloader tests**: mock yt-dlp in unit tests; one optional live test marked `@pytest.mark.network`.
- **CI**: GitHub Actions matrix (Windows + Ubuntu, Python 3.12): lint, types, unit, UI offscreen (`QT_QPA_PLATFORM=offscreen`), screenshots uploaded as artifacts. On tags: build installers and attach them to a GitHub Release.
- **Manual checklist** per step in `docs/USER_GUIDE.md` for the owner to try on their own machine (real sound quality, real downloads, GPU speed).

---

## 9. Legal and safety notes in the app
- Downloader shows a one time notice about copyright and platform rules, with a "don't show again" box.
- Export dialog for platform presets reminds that platforms may flag unchanged copyrighted audio.
- The app never uploads anything by itself.

---

## 10. How to work
1. Build in the order of section 4. Do not start a step until the previous one passes CI.
2. Each step is one pull request with: summary, screenshots, test results, and the manual test checklist.
3. Keep `docs/DECISIONS.md` updated with any choice that changes this prompt.
4. If something in this prompt is impossible or a library does not do what is described, pick the closest option, write it in `DECISIONS.md`, and mention it in the PR.
5. Do not add features that are not listed here without asking; put ideas under "Later ideas".

---

## Appendix A: Styling files (create these exactly)

Qt Widgets are styled with **QSS**, Qt's version of CSS. QSS has no variables, so the colours and sizes live in `tokens.json` and a small loader fills the `{{name}}` placeholders, scales every size by the UI scale setting, and applies the result. Switching theme, accent or UI scale calls `apply_theme()` again and takes effect live.

How widgets opt into styles: set a dynamic property, for example `button.setProperty("variant", "primary")`, `button.setProperty("role", "pad")`, `toolbar.setProperty("compact", "true")`. After changing a property at runtime, call `widget.style().unpolish(widget); widget.style().polish(widget)` so the new style shows.

Laptop rules that the styling supports: sizes come from tokens multiplied by the UI scale (80% to 150%); `compact="true"` on the toolbar and transport bar shrinks padding for 1280 x 720 and 1366 x 768 screens; the `icon-strip` role is used for collapsed docks. Tested: this theme renders with no Qt style warnings in dark and light at 1366 x 768.

Bundle Inter and JetBrains Mono fonts (both free, OFL licence) in `resources/fonts/` and register them with `QFontDatabase.addApplicationFont` at startup; the font lists fall back to system fonts if they are missing.

### A.1 `music_editor/ui/theme/tokens.json`
```json
{
  "sizes": {
    "font_size": 13,
    "font_size_small": 11,
    "font_size_large": 16,
    "radius": 6,
    "radius_small": 4,
    "pad": 8,
    "pad_small": 4,
    "control_height": 30,
    "scrollbar": 10,
    "pad_button": 56
  },
  "fonts": {
    "font_family": "\"Inter\", \"Segoe UI\", \"Noto Sans\", \"Ubuntu\", sans-serif",
    "mono_family": "\"JetBrains Mono\", \"Cascadia Mono\", \"DejaVu Sans Mono\", monospace"
  },
  "dark": {
    "bg": "#121418",
    "surface": "#1a1d23",
    "surface_alt": "#22262e",
    "surface_hover": "#2a2f39",
    "border": "#323844",
    "text": "#e6e8ec",
    "text_muted": "#9aa3b2",
    "text_disabled": "#5c6370",
    "accent": "#7c5cff",
    "accent_hover": "#9277ff",
    "accent_text": "#ffffff",
    "danger": "#ff5c6c",
    "warning": "#ffb547",
    "success": "#3ddc97",
    "waveform": "#4fc3f7",
    "waveform_selected": "#ffffff",
    "selection": "rgba(124, 92, 255, 0.28)",
    "playhead": "#ffde59",
    "beat_grid": "rgba(255, 255, 255, 0.08)",
    "marker": "#ffb547",
    "region": "rgba(61, 220, 151, 0.18)",
    "stem_vocals": "#ff6fb1",
    "stem_drums": "#ff9f43",
    "stem_bass": "#a66cff",
    "stem_other": "#2ec4b6",
    "stem_kick": "#ff5c6c",
    "stem_snare": "#ffd23f",
    "stem_hats": "#4dd8ff",
    "meter_low": "#3ddc97",
    "meter_mid": "#ffb547",
    "meter_high": "#ff5c6c"
  },
  "light": {
    "bg": "#f4f5f7",
    "surface": "#ffffff",
    "surface_alt": "#eceef2",
    "surface_hover": "#e2e5eb",
    "border": "#cfd4dc",
    "text": "#1b1f27",
    "text_muted": "#5a6372",
    "text_disabled": "#a3aab5",
    "accent": "#6243f5",
    "accent_hover": "#4f30e0",
    "accent_text": "#ffffff",
    "danger": "#d92d43",
    "warning": "#b86e00",
    "success": "#178a5a",
    "waveform": "#0a84c6",
    "waveform_selected": "#1b1f27",
    "selection": "rgba(98, 67, 245, 0.20)",
    "playhead": "#d97a00",
    "beat_grid": "rgba(0, 0, 0, 0.08)",
    "marker": "#b86e00",
    "region": "rgba(23, 138, 90, 0.15)",
    "stem_vocals": "#d63d8a",
    "stem_drums": "#d9730d",
    "stem_bass": "#7b3fe4",
    "stem_other": "#138f84",
    "stem_kick": "#d92d43",
    "stem_snare": "#b38f00",
    "stem_hats": "#0a8fb8",
    "meter_low": "#178a5a",
    "meter_mid": "#b86e00",
    "meter_high": "#d92d43"
  }
}
```

### A.2 `music_editor/ui/theme/theme.qss.template`
```css
/* Music Editor theme. Placeholders in double braces come from tokens.json; sizes are scaled by the UI scale. */

/* ---------- Base ---------- */
* {
    font-family: {{font_family}};
    font-size: {{font_size}}px;
    outline: none;
}
QWidget {
    background-color: {{bg}};
    color: {{text}};
    selection-background-color: {{accent}};
    selection-color: {{accent_text}};
}
QWidget:disabled { color: {{text_disabled}}; }
QMainWindow::separator { background: {{border}}; width: 1px; height: 1px; }
QMainWindow::separator:hover { background: {{accent}}; }
QToolTip {
    background-color: {{surface_alt}};
    color: {{text}};
    border: 1px solid {{border}};
    border-radius: {{radius_small}}px;
    padding: {{pad_small}}px {{pad}}px;
}
QLabel { background: transparent; }
QLabel[role="muted"] { color: {{text_muted}}; font-size: {{font_size_small}}px; }
QLabel[role="heading"] { font-size: {{font_size_large}}px; font-weight: 600; }
QLabel[role="time"] {
    font-family: {{mono_family}};
    font-size: {{font_size_large}}px;
    color: {{text}};
    background-color: {{surface_alt}};
    border-radius: {{radius_small}}px;
    padding: {{pad_small}}px {{pad}}px;
}

/* ---------- Menus ---------- */
QMenuBar { background-color: {{surface}}; border-bottom: 1px solid {{border}}; padding: 2px; }
QMenuBar::item { background: transparent; padding: {{pad_small}}px {{pad}}px; border-radius: {{radius_small}}px; }
QMenuBar::item:selected { background-color: {{surface_hover}}; }
QMenu {
    background-color: {{surface}};
    border: 1px solid {{border}};
    border-radius: {{radius}}px;
    padding: {{pad_small}}px;
}
QMenu::item { padding: {{pad_small}}px {{pad}}px; padding-right: 28px; border-radius: {{radius_small}}px; }
QMenu::item:selected { background-color: {{accent}}; color: {{accent_text}}; }
QMenu::separator { height: 1px; background: {{border}}; margin: {{pad_small}}px {{pad}}px; }

/* ---------- Toolbars ---------- */
QToolBar {
    background-color: {{surface}};
    border: none;
    border-bottom: 1px solid {{border}};
    spacing: {{pad_small}}px;
    padding: {{pad_small}}px;
}
QToolBar::separator { background: {{border}}; width: 1px; margin: {{pad_small}}px; }
QToolButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: {{radius_small}}px;
    padding: {{pad_small}}px;
    min-height: {{control_height}}px;
}
QToolButton:hover { background-color: {{surface_hover}}; }
QToolButton:pressed, QToolButton:checked { background-color: {{accent}}; color: {{accent_text}}; }
QToolBar[compact="true"] { padding: 2px; spacing: 2px; }
QToolBar[compact="true"] QToolButton { padding: 2px; min-height: 24px; }

/* ---------- Buttons ---------- */
QPushButton {
    background-color: {{surface_alt}};
    border: 1px solid {{border}};
    border-radius: {{radius}}px;
    padding: {{pad_small}}px {{pad}}px;
    min-height: {{control_height}}px;
}
QPushButton:hover { background-color: {{surface_hover}}; }
QPushButton:pressed { background-color: {{border}}; }
QPushButton:focus { border: 1px solid {{accent}}; }
QPushButton:disabled { color: {{text_disabled}}; background-color: {{surface}}; }
QPushButton[variant="primary"] { background-color: {{accent}}; color: {{accent_text}}; border: 1px solid {{accent}}; }
QPushButton[variant="primary"]:hover { background-color: {{accent_hover}}; }
QPushButton[variant="danger"] { background-color: {{danger}}; color: #ffffff; border: 1px solid {{danger}}; }
QPushButton[variant="ghost"] { background: transparent; border: 1px solid transparent; }
QPushButton[variant="ghost"]:hover { background-color: {{surface_hover}}; }

/* Pads in the sampler grid */
QPushButton[role="pad"] {
    min-width: {{pad_button}}px;
    min-height: {{pad_button}}px;
    border-radius: {{radius}}px;
    background-color: {{surface_alt}};
    border: 2px solid {{border}};
    font-size: {{font_size_small}}px;
    color: {{text_muted}};
}
QPushButton[role="pad"]:hover { border-color: {{accent}}; }
QPushButton[role="pad"][loaded="true"] { color: {{text}}; border-color: {{accent}}; }
QPushButton[role="pad"][playing="true"] { background-color: {{accent}}; color: {{accent_text}}; }

/* Sequencer steps */
QPushButton[role="step"] {
    min-width: 18px; min-height: 22px;
    padding: 0px;
    border-radius: {{radius_small}}px;
    background-color: {{surface_alt}};
    border: 1px solid {{border}};
}
QPushButton[role="step"]:checked { background-color: {{accent}}; border-color: {{accent_hover}}; }
QPushButton[role="step"][beat="true"] { border-color: {{text_muted}}; }

/* Transport buttons */
QToolButton[role="transport"] { min-width: {{control_height}}px; border-radius: {{radius}}px; }
QToolButton[role="record"]:checked { background-color: {{danger}}; color: #ffffff; }

/* ---------- Inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTimeEdit, QPlainTextEdit, QTextEdit {
    background-color: {{surface}};
    border: 1px solid {{border}};
    border-radius: {{radius_small}}px;
    padding: 2px {{pad}}px;
    min-height: {{control_height}}px;
}
QPlainTextEdit, QTextEdit { padding: {{pad_small}}px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTimeEdit:focus,
QPlainTextEdit:focus, QTextEdit:focus { border: 1px solid {{accent}}; }
QLineEdit[role="search"] { border-radius: {{control_height}}px; padding-left: {{pad}}px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background-color: {{surface}};
    border: 1px solid {{border}};
    selection-background-color: {{accent}};
    selection-color: {{accent_text}};
}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 16px; border: none; }
QCheckBox, QRadioButton { spacing: {{pad}}px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px; height: 16px;
    border: 1px solid {{border}};
    background-color: {{surface}};
}
QCheckBox::indicator { border-radius: {{radius_small}}px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked { background-color: {{accent}}; border-color: {{accent}}; }

/* ---------- Sliders (volume, pan, sensitivity) ---------- */
QSlider { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: {{border}}; border-radius: 2px; }
QSlider::sub-page:horizontal { background: {{accent}}; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 14px; height: 14px; margin: -6px 0;
    border-radius: 7px; background: {{text}}; border: 2px solid {{accent}};
}
QSlider::groove:vertical { width: 4px; background: {{border}}; border-radius: 2px; }
QSlider::add-page:vertical { background: {{accent}}; border-radius: 2px; }
QSlider::handle:vertical {
    width: 14px; height: 14px; margin: 0 -6px;
    border-radius: 7px; background: {{text}}; border: 2px solid {{accent}};
}
QSlider::handle:hover { background: {{accent_hover}}; }

/* ---------- Progress (jobs, downloads, AI splitting) ---------- */
QProgressBar {
    background-color: {{surface_alt}};
    border: none;
    border-radius: {{radius_small}}px;
    text-align: center;
    min-height: 14px;
    color: {{text}};
    font-size: {{font_size_small}}px;
}
QProgressBar::chunk { background-color: {{accent}}; border-radius: {{radius_small}}px; }
QProgressBar[state="error"]::chunk { background-color: {{danger}}; }
QProgressBar[state="done"]::chunk { background-color: {{success}}; }

/* ---------- Tabs ---------- */
QTabWidget::pane { border: none; background-color: {{bg}}; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent;
    color: {{text_muted}};
    padding: {{pad_small}}px {{pad}}px;
    margin-right: 2px;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { color: {{text}}; }
QTabBar::tab:selected { color: {{text}}; border-bottom: 2px solid {{accent}}; }

/* ---------- Docks (side panels) ---------- */
QDockWidget { titlebar-close-icon: none; color: {{text_muted}}; }
QDockWidget::title {
    background-color: {{surface}};
    padding: {{pad_small}}px {{pad}}px;
    border-bottom: 1px solid {{border}};
    text-align: left;
}
QDockWidget > QWidget { background-color: {{surface}}; }
QWidget[role="panel"] { background-color: {{surface}}; }
QWidget[role="icon-strip"] { background-color: {{surface}}; border-right: 1px solid {{border}}; }
QWidget[role="icon-strip"] QToolButton { min-width: 36px; min-height: 36px; }
QFrame[role="card"] {
    background-color: {{surface_alt}};
    border: 1px solid {{border}};
    border-radius: {{radius}}px;
}

/* ---------- Lists, trees, tables (library, history, downloads) ---------- */
QListView, QTreeView, QTableView {
    background-color: {{surface}};
    alternate-background-color: {{surface_alt}};
    border: 1px solid {{border}};
    border-radius: {{radius_small}}px;
}
QListView::item, QTreeView::item, QTableView::item { padding: {{pad_small}}px; }
QListView::item:hover, QTreeView::item:hover, QTableView::item:hover { background-color: {{surface_hover}}; }
QListView::item:selected, QTreeView::item:selected, QTableView::item:selected {
    background-color: {{accent}}; color: {{accent_text}};
}
QHeaderView::section {
    background-color: {{surface_alt}};
    color: {{text_muted}};
    border: none;
    border-bottom: 1px solid {{border}};
    padding: {{pad_small}}px {{pad}}px;
}

/* ---------- Scrollbars ---------- */
QScrollBar:vertical { background: transparent; width: {{scrollbar}}px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: {{scrollbar}}px; margin: 0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: {{border}}; border-radius: 4px; min-height: 24px; min-width: 24px;
}
QScrollBar::handle:hover { background: {{text_muted}}; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------- Splitters, group boxes, status bar ---------- */
QSplitter::handle { background-color: {{border}}; }
QSplitter::handle:hover { background-color: {{accent}}; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QGroupBox {
    border: 1px solid {{border}};
    border-radius: {{radius}}px;
    margin-top: 14px;
    padding: {{pad}}px;
    padding-top: 14px;
}
QGroupBox::title { subcontrol-origin: margin; left: {{pad}}px; padding: 0 4px; color: {{text_muted}}; }
QStatusBar { background-color: {{surface}}; border-top: 1px solid {{border}}; color: {{text_muted}}; }
QStatusBar::item { border: none; }

/* ---------- Transport bar ---------- */
QFrame#TransportBar {
    background-color: {{surface}};
    border-top: 1px solid {{border}};
    padding: {{pad_small}}px {{pad}}px;
}
QFrame#TransportBar[compact="true"] { padding: 2px {{pad_small}}px; }

/* ---------- Editor area (custom painted widgets read tokens directly) ---------- */
QWidget#WaveformView, QWidget#SpectrogramView, QWidget#TimelineView { background-color: {{bg}}; }
QWidget#OverviewStrip { background-color: {{surface}}; border-top: 1px solid {{border}}; }
QWidget[role="track-header"] {
    background-color: {{surface}};
    border-right: 1px solid {{border}};
    border-bottom: 1px solid {{border}};
}
QToolButton[role="mute"]:checked { background-color: {{warning}}; color: #000000; }
QToolButton[role="solo"]:checked { background-color: {{success}}; color: #000000; }

/* ---------- Toasts and banners ---------- */
QFrame[role="toast"] {
    background-color: {{surface_alt}};
    border: 1px solid {{border}};
    border-left: 4px solid {{accent}};
    border-radius: {{radius}}px;
    padding: {{pad}}px;
}
QFrame[role="toast"][level="error"] { border-left-color: {{danger}}; }
QFrame[role="toast"][level="warning"] { border-left-color: {{warning}}; }
QFrame[role="toast"][level="success"] { border-left-color: {{success}}; }

/* ---------- Command palette (Ctrl+K) ---------- */
QFrame#CommandPalette {
    background-color: {{surface}};
    border: 1px solid {{border}};
    border-radius: {{radius}}px;
}
QFrame#CommandPalette QLineEdit { font-size: {{font_size_large}}px; border: none; border-bottom: 1px solid {{border}}; border-radius: 0; }
QFrame#CommandPalette QListView { border: none; }
```

### A.3 `music_editor/ui/theme/theme_loader.py`
```python
"""Fill theme.qss.template from tokens.json and apply it. Lives in ui/theme/theme_loader.py."""
from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtWidgets import QApplication

THEME_DIR = Path(__file__).parent
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load_tokens(mode: str = "dark", scale: float = 1.0, accent: str | None = None) -> dict[str, str]:
    """Return every token as a string. mode is "dark" or "light". scale is the UI scale (0.8 to 1.5)."""
    data = json.loads((THEME_DIR / "tokens.json").read_text(encoding="utf-8"))
    tokens: dict[str, str] = {k: str(round(v * scale)) for k, v in data["sizes"].items()}
    tokens.update(data["fonts"])
    tokens.update(data[mode])
    if accent:
        tokens["accent"] = accent
        tokens["accent_hover"] = accent
    return tokens


def build_stylesheet(tokens: dict[str, str]) -> str:
    template = (THEME_DIR / "theme.qss.template").read_text(encoding="utf-8")

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in tokens:
            raise KeyError(f"theme token missing: {name}")
        return tokens[name]

    return _PLACEHOLDER.sub(sub, template)


def apply_theme(app: QApplication, mode: str = "dark", scale: float = 1.0, accent: str | None = None) -> dict[str, str]:
    """Apply live, no restart. Custom painted widgets should read the returned tokens and call update()."""
    tokens = load_tokens(mode, scale, accent)
    app.setStyleSheet(build_stylesheet(tokens))
    return tokens
```

### A.4 Using it in `app.py`
```python
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import Qt
from music_editor.ui.theme.theme_loader import apply_theme

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication(sys.argv)
tokens = apply_theme(app, mode=settings.theme, scale=settings.ui_scale, accent=settings.accent)
# Pass `tokens` to custom painted widgets (waveform, meters, pads) and re-send it when the theme changes.
```
