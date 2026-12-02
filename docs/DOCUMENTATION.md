# Music Editor documentation

Version 0.4.0. For a quick routine, read [DAILY_USE.md](DAILY_USE.md). For a checklist to try every
feature, use [USER_GUIDE.md](USER_GUIDE.md).

## Contents

1. [What the app is](#1-what-the-app-is)
2. [Install and start](#2-install-and-start)
3. [The window](#3-the-window)
4. [Getting audio](#4-getting-audio)
5. [Editing](#5-editing)
6. [Playback and the transport bar](#6-playback-and-the-transport-bar)
7. [Markers and regions](#7-markers-and-regions)
8. [Splitting with AI](#8-splitting-with-ai)
9. [Beats, slicing and one-shots](#9-beats-slicing-and-one-shots)
10. [Pads, sequencer and timeline](#10-pads-sequencer-and-timeline)
11. [Effects, pitch and noise](#11-effects-pitch-and-noise)
12. [Generating and recording](#12-generating-and-recording)
13. [Exporting](#13-exporting)
14. [The sound library](#14-the-sound-library)
15. [Projects](#15-projects)
16. [Settings](#16-settings)
17. [Where your files live](#17-where-your-files-live)
18. [Keyboard shortcuts](#18-keyboard-shortcuts)
19. [Troubleshooting](#19-troubleshooting)
20. [For developers](#20-for-developers)

---

## 1. What the app is

Music Editor is a desktop sound workshop for Windows and Linux. You bring audio in (from a file, a video, or
a link), edit it on a waveform, optionally split it into vocals, drums and bass with AI, chop it into new
sounds, and export it for a clip editor or an audio platform.

Two rules hold everywhere:

- **Your original files are never changed.** Ctrl+S saves a *copy*. Edits happen in memory and in the undo
  history.
- **Everything is undoable** until you close the file (Ctrl+Z, or click an older step in the History panel).

## 2. Install and start

**Installed build.** Windows: run `MusicEditor-<version>-windows-setup.exe`, or unzip the portable zip and
run `MusicEditor.exe`. Linux: `chmod +x MusicEditor-*.AppImage` and run it. FFmpeg is included.

**From source.** Needs Python 3.12 or newer and FFmpeg (Ubuntu also needs `libportaudio2`).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # add ,midi for MIDI pad controllers
python -m music_editor
```

**AI Pack.** Splitting needs an extra download of about 1 GB. The app offers it the first time you split, or
use AI > Install AI Pack. Tick the NVIDIA box only if you have an NVIDIA card.

**Updates.** Help > Check for updates looks for a newer release only when you click it. In the Downloads
panel, "Update downloader" refreshes yt-dlp, which you need to do now and then when a site changes.

## 3. The window

| Area | What it holds |
|---|---|
| Menu bar | File, Edit, View, Audio, AI, Tools, Help |
| Toolbar | Open, Download, Undo/Redo, Cut/Copy/Paste/Trim, Fades, Normalise, Zoom, Spectrogram, Export |
| Centre tabs | **Editor** (Ctrl+1), **Timeline** (Ctrl+2), **Pads** (Ctrl+3), **Sequencer** (Ctrl+4) |
| Left panels | **Downloads**, **History**, **Markers** (tabbed) |
| Right panels | **Inspector**, **Stems** (tabbed); **Effects**, **Slicer** and **Library** open from the menus |
| Transport bar | Play, stop, loop, time, speed, BPM and key, level meters |

On a narrow window the panels fold into icon strips at the sides and the transport bar wraps to two rows.
Click an icon to show its panel.

Useful view controls: **Compact mode** (Ctrl+Shift+M), **Focus mode** (F11) hides everything but the
waveform, **Reset layout** (View menu) fixes a lost panel, and the **command palette** (Ctrl+K) searches
every action by name.

## 4. Getting audio

### Open a file
File > Open (Ctrl+O), or drag a file onto the window. Audio formats and the sound of video files (MP4 and
others) both work. File > Open recent remembers your last files.

### Download from a link
Open the **Downloads** panel (Ctrl+D).

1. Paste a link (YouTube, TikTok, Instagram, SoundCloud, or anything yt-dlp supports) and press **Paste** /
   **Get info**. The title and thumbnail appear.
2. Optional: tick **Only grab part of it** and enter a start and end such as `0:10` and `0:25`.
3. Press **Download audio**. It joins the queue.

Downloads keep the source's quality and go to your downloads folder (default: your Music folder). When one
finishes the queue says **Saved**, and with "open after download" on, it opens in the editor. Finished
downloads are also added to the sound library.

### Search by name
Type a song name, pick YouTube or SoundCloud, press **Search / Get info**, click a result, then Download.

### Sound from video files on your computer
Press **Get audio from video files...** in the Downloads panel and pick one or more videos. The audio is
saved without re-encoding where the format allows (usually `.m4a`) to your downloads folder.

### Queue and history
- The **queue** shows each job with progress. Cancel a job with its cancel button. **Clear** (next to the
  Queue heading) removes finished and failed items only.
- **History** lists what you downloaded before. **Clear** there asks first and then forgets the list. It
  never deletes the audio files.
- Private, deleted or region-locked links give a short plain message instead of an error dump.
- Sites that need a login can use a cookies file (Settings > Folders).

> Only download audio you have the right to use. The app shows a notice about this the first time.

## 5. Editing

Select a part of the waveform by dragging. Everything under Edit and Audio acts on the selection, or on the
whole file when nothing is selected.

| Action | How |
|---|---|
| Cut, copy, paste, delete | Ctrl+X, Ctrl+C, Ctrl+V, Delete (paste goes at the cursor) |
| Trim to selection | Ctrl+T |
| Duplicate selection | Ctrl+Shift+D |
| Insert silence | Edit > Insert silence |
| Fade in / out | Ctrl+Shift+I / Ctrl+Shift+O; shape under Audio > Fade shape (linear, log, S curve) |
| Gain | Ctrl+G |
| Normalise peak | Ctrl+Shift+N |
| Normalise loudness (LUFS) | Audio menu |
| Reverse, invert polarity | Audio menu |
| Convert to mono / stereo | Audio menu |
| Remove silence | Audio menu |
| Select all / none | Ctrl+A / Esc |
| Select to start / end | Shift+Home / Shift+End |

**Zoom:** Ctrl+= and Ctrl+- , Ctrl+0 to fit, Ctrl+Shift+0 to the selection. The strip under the waveform is
the overview.

**Spectrogram** (Ctrl+Shift+G) shows frequencies instead of the waveform, which helps you find where a vocal
or a hit starts.

**Snap to zero crossings** (View menu) removes clicks at cut points. Turn it on if you hear any.
**Snap to beats** (S) snaps selections to the beat grid once beats are detected.

**Undo:** Ctrl+Z, redo Ctrl+Shift+Z or Ctrl+Y. The History panel lists every step; click one to jump there.
The undo memory limit (default 2 GB) drops the oldest steps first.

**Safety:** the app autosaves your work. After a crash it offers to recover on the next start.

## 6. Playback and the transport bar

- **Space** plays or pauses. **Shift+Space** plays the selection. **L** loops the selection.
- **Home** or **Enter** goes to the start, **End** to the end.
- The **speed** control changes preview speed (it changes pitch too, like tape).
- **Level meters** show output level. If playback sounds broken or stutters, see
  [Troubleshooting](#19-troubleshooting).

## 7. Markers and regions

- **M** drops a marker at the cursor (works during playback). **,** and **.** jump to the previous and next
  marker.
- **Ctrl+R** turns the selection into a named region.
- The **Markers** panel lists both. Click to jump. **Export regions** (File menu) saves each region as its
  own file.

## 8. Splitting with AI

AI > **Split into stems** (Ctrl+Shift+S).

- **Stems:** 2 (vocals and rest), 4 (vocals, drums, bass, other) or 6.
- **Quality:** Fast, Balanced or Best. The dialog shows a time estimate for your hardware (NVIDIA, DirectML or
  CPU).
- It runs in a separate process with progress and a Cancel button, so a crash cannot take the editor down.
- Results are cached: splitting the same song again is instant.
- The **Stems** panel lets you mute, solo, set volume, **Play mix**, open one stem or the mix in the editor,
  and export one or all.
- On a drums stem, the "..." menu offers **Split into kick, snare, hats**.
- Also available: lead vs backing vocals, remove reverb, remove noise.
- **Remove vocals (keep the beat)** and **Keep only vocals** are one click, undoable edits on the open file.
- **AI models** shows sizes, and lets you delete or re-download a model, and clear the split cache.

## 9. Beats, slicing and one-shots

- **Detect BPM and key** (Ctrl+B) fills the BPM and key in the transport bar and draws beat lines. If the BPM
  is double or half of what you hear, press **Half tempo** or **Double tempo**. **T** taps a tempo.
- **Slicer panel:** choose Hits (with sensitivity), Beat grid (1/4, 1/8, 1/16) or Equal parts, then **Find
  slices**. Drag a slice line to move it, double click to add one, right click to delete. Double click a
  slice in the list to hear it. Send slices to pads or export them. Each slice gets tiny fades.
- **Find one-shots** (on a drums stem or any drum loop) finds every hit, groups similar ones, names them
  (Kick_01, Snare_01, HiHat_01...) and exports the best as a kit or sends them to pads.

## 10. Pads, sequencer and timeline

### Pads (Ctrl+3)
Four banks of 16 pads. Play them with the mouse, keyboard (`1 2 3 4`, `Q W E R`, `A S D F`, `Z X C V`) or a
MIDI controller (install the `midi` extra). Per pad: volume, pan, pitch, fine tune, start and end, reverse,
play mode (one shot, hold, loop), choke groups (an open hat cut by a closed hat), ADSR and a resonant filter.
Kits save and load.

### Sequencer (Ctrl+4)
Patterns A to H with 16 or 32 steps, velocity, swing, and a song chain (type `A A B A`). **Play pattern**,
**Play song**, and **Record pads** to capture live hits with quantise. **Render to track** sends the result
to the timeline or the editor.

### Timeline (Ctrl+2)
Multi-track arrangement. Add the editor audio, stems or rendered patterns, move and trim clips, split at the
cursor (Ctrl+E), mute and solo tracks, then **Mixdown**. Ctrl+Shift+V pastes the clipboard as a new track,
and Edit > Send to timeline sends the editor audio there.

## 11. Effects, pitch and noise

**Effects panel** (Tools menu): a chain of effects you can reorder with the up and down buttons, bypass one
by one, **Preview** and compare with the **A/B** button, then **Apply** (undoable). Preview renders the
selection first, then plays it.

Available effects: Gain, EQ band, Low shelf, High shelf, High pass, Low pass, Resonant filter + LFO,
Compressor, Limiter, Noise gate, Reverb, Delay / echo, Add tail, Reverse reverb swell, Chorus, Phaser,
Flanger, Auto pan (8D), Tape wobble, Distortion, Bitcrusher, Vinyl noise, Stereo widener, Pitch shift,
Speed, Stutter / glitch, Vocal chop, and VST3 plugin (experimental).

**Viral presets** load a whole chain in one click: Slowed + reverb, Sped up / nightcore, Bass boosted, 8D
audio, Lo-fi, Phonk distortion, Telephone / radio, Underwater / muffled, Echo tail ending, Reverse reverb
swell, Vocal chop, Stutter / glitch. You can save your own.

**Pitch and speed** (Ctrl+Shift+P) changes them together or separately in several modes.

**Noise:** select a stretch of just the noise, Audio > **Learn noise from selection**, then **Reduce noise**.

## 12. Generating and recording

- Tools > **Generate sound** makes tones, 808s, risers and impacts.
- Tools > **Record** (R) records from a microphone or line in, optionally with a bar of count-in.

## 13. Exporting

File > **Export** (Ctrl+Shift+E). Ctrl+S opens the same window set to "all" (save a copy). The window has
tabs for the format and settings, and a **Tags and cover** tab.

**Formats:** WAV, MP3, FLAC, OGG, Opus, M4A, and MP4 video (cover image or waveform).

**Built-in presets**

| Preset | Result |
|---|---|
| Clipping editor | WAV 24-bit, 48 kHz, -14 LUFS, -1 dB true peak, plus a `.wav.json` sidecar (BPM, key, markers, beats) |
| TikTok / Reels / Shorts 15s, 30s, 60s | MP3 320, trimmed to length, with a fade out |
| TikTok loop 15s (seamless) | M4A where the end flows into the start |
| YouTube | M4A 256 |
| SoundCloud (lossless) / SoundCloud loud | FLAC -14 LUFS / WAV -10 LUFS |
| Spotify (via distributor) | WAV 24-bit, 44.1 kHz |
| Video MP4 (cover image) / (waveform) | M4A audio in an MP4 |

Change any setting and press **Save as preset...** to keep your own (marked with a star).

**Checks:** True peak limiting, a loudness line in the window (before export), and a before/after line in the
status bar (after).

**Hand-off folder:** the Clipping editor preset drops files in a folder you choose once and remembers.

**Batch export** (File menu): all regions, all stems after a split, all pads, or a folder of files.

Exports go to `Music/Audio edits` by default, and are added to the sound library unless you turn that off.

## 14. The sound library

Open with Ctrl+Shift+L, or add a folder with File > **Add folder to library**.

- It lists added folders, every download and every export.
- **Search** by name, tag, kind (one-shot, loop, vocal, fx, song), BPM and key.
- Click a sound to preview. Tick **Preview at project tempo** for loops.
- Double click to open in the editor. Right click to rate, favourite or tag.
- Drag a sound onto a pad, or into another app.
- **Rescan** re-reads your folders.
- **Clear** (bottom of the panel, beside the sound count) asks first, then removes every sound and added
  folder from the library. You lose ratings, favourites and tags. **Your audio files stay on disk.**

## 15. Projects

A project (`.mep`) holds the timeline, stems, pads, kit and sequencer so you can come back later. File >
New project, Open project, Save project, Save project as. On Windows, double clicking `Open project.mep`
inside a project folder opens it.

## 16. Settings

Ctrl+, opens four tabs.

- **Appearance:** theme (dark, light, follow system), accent colour, UI scale (such as 125%), animations,
  compact mode.
- **Audio:** output device and sample rate.
- **Editing:** default fade length, zero-crossing snap, undo memory.
- **Folders:** downloads folder, export folder, cookies file, open after download, add exports to library.

If you upgrade from an older version, folders it saved without being asked are reset to the Music folder
defaults the first time. A folder you picked yourself is kept.

## 17. Where your files live

| What | Where |
|---|---|
| Downloads | `~/Music` (or the folder in Settings) |
| Exports | `~/Music/Audio edits` |
| Settings | Linux `~/.config/music-editor/settings.json`; Windows `%APPDATA%\MusicEditor` |
| Data (history, library, logs, AI models, cache) | Linux `~/.local/share/music-editor`; Windows `%LOCALAPPDATA%\MusicEditor` |
| Logs | Help > Open logs folder |

The `MUSIC_EDITOR_HOME` environment variable moves both folders (used by tests).

## 18. Keyboard shortcuts

**File:** Ctrl+O open · Ctrl+D downloads · Ctrl+S save a copy · Ctrl+Shift+E export · Ctrl+Shift+L library ·
Ctrl+W close file · Ctrl+Q quit

**Edit:** Ctrl+Z undo · Ctrl+Shift+Z / Ctrl+Y redo · Ctrl+X / C / V cut, copy, paste · Delete · Ctrl+A ·
Esc select none · Shift+Home / Shift+End · Ctrl+T trim · Ctrl+Shift+D duplicate · Ctrl+Shift+V paste as
track · Ctrl+E split clip · M marker · Ctrl+R region · , and . previous / next marker · Ctrl+, settings

**Audio:** Space play/pause · Shift+Space play selection · L loop · Home / End · Ctrl+Shift+I / O fades ·
Ctrl+G gain · Ctrl+Shift+N normalise · Ctrl+Shift+P pitch and speed · Ctrl+B detect BPM · T tap tempo ·
S snap to beats · R record

**View:** Ctrl+= / Ctrl+- zoom · Ctrl+0 fit · Ctrl+Shift+0 zoom to selection · Ctrl+Shift+G spectrogram ·
Ctrl+1 to 4 Editor, Timeline, Pads, Sequencer · Ctrl+Shift+M compact · F11 focus · Ctrl+K command palette

**AI:** Ctrl+Shift+S split into stems

## 19. Troubleshooting

| Problem | What to try |
|---|---|
| Playback is garbled, stutters or has clicks | Update to the latest build (the waveform used to redraw too slowly during playback on long files). Check Settings > Audio. Very loud downloads can clip; use Normalise peak or lower the gain. |
| A very long song takes many seconds to open | Normal for 10+ minute files; the whole song is decoded first. |
| A download fails | Press "Update downloader" in the Downloads panel and retry. Private or deleted links cannot be downloaded. |
| Nothing was saved from a video | Check the downloads folder (Help > Open downloads folder). The file is usually `.m4a`. |
| Export folder is wrong after an upgrade | Settings > Folders and clear the export folder to use `Music/Audio edits`. |
| AI split is missing | AI > Install AI Pack. |
| A panel disappeared | View > Reset layout, or View > Panels. |
| The app crashed | Reopen it and accept the recovery offer. Send the log from Help > Open logs folder. |

## 20. For developers

```bash
pytest -q                                   # unit and interface tests (interface runs offscreen)
ruff check music_editor tests
mypy music_editor/core
python scripts/screenshots.py artifacts/screenshots
```

```
music_editor/core      audio, editing, analysis, effects, sampler, sequencer, projects, export, library
                       (no Qt, fully typed and tested)
music_editor/services  downloader, AI splitting, playback, recording, MIDI, export, video, updates, settings
music_editor/ui        main window, panels, dialogs, waveform and timeline widgets, theme
packaging/  scripts/   installers and build scripts
```

See [DECISIONS.md](DECISIONS.md) for why things work as they do, [CHANGELOG.md](CHANGELOG.md) for what
changed, and [BUILD_PROMPT.md](BUILD_PROMPT.md) for the original spec. Releases are built by pushing a tag
such as `v0.4.0`.
