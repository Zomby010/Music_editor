# Decisions

Choices that differ from, or fill gaps in, [BUILD_PROMPT.md](BUILD_PROMPT.md).

## Step 1

- **Python version.** `requires-python >= 3.12`. CI runs 3.12; it was also developed and tested on 3.13.
- **PySide6-Essentials** instead of the full PySide6 package. It has Widgets, SVG and Test, which is all
  the app needs, and keeps the install much smaller.
- **Project files (`.mep`) are not in Step 1.** Step 1 edits one file at a time. Projects with several
  tracks, stems and pads arrive with the timeline in Step 3. Autosave and crash recovery already work for
  the open file.
- **Save means "Save a copy".** To honour "source assets are never overwritten", Ctrl+S opens the export
  dialog with the whole file selected instead of writing over the original.
- **Undo stores whole buffers.** Each step keeps the audio before and after. This is exact and simple; a
  memory cap (Settings, default 2 GB) drops the oldest steps. If this becomes heavy for long files we can
  switch to storing only the changed range.
- **Collapsed panels open in place.** On narrow windows the docks fold to an icon strip; clicking an icon
  shows that panel docked rather than sliding it over the editor.
- **Preview speed changes pitch too** (like a tape). Pitch-preserving speed change is a Step 3 effect.
- **Paste as new track** and **split at cursor** need the multi-track timeline, so they move to Step 3.
- **Bars and beats ruler** needs BPM detection, so it comes with beat analysis in Step 3.
- **Fonts.** Inter and JetBrains Mono are loaded from `music_editor/resources/fonts/` if present; until
  they are bundled with the installer in Step 4 the theme falls back to Segoe UI / Noto Sans / Ubuntu.

## Step 2

- **AI engine.** `audio-separator` runs every model (BS-RoFormer, Mel-RoFormer, MDX-Net, MDX23C DrumSep,
  Demucs, UVR de-reverb and de-noise). It runs in its own process, so a crash or out-of-memory never takes
  the editor down, and Cancel kills it at once.
- **AI Pack from source.** When running from source the AI Pack is installed with pip into the user data
  folder (`.../ai_pack`), not the system Python. Installed builds (Step 4) get a prebuilt AI Pack zip from
  the GitHub release instead, because a frozen app has no pip.
- **DirectML.** Detected and shown when ONNX Runtime offers it; it speeds up the ONNX models (MDX-Net). Torch
  models use CUDA or CPU.
- **Checksums.** Downloads are checked against the SHA-256 list that ships with audio-separator. A model with
  no published checksum is accepted as is.
- **Cache.** Results are cached per audio content + model + mode in the data folder; the model manager has a
  "Clear split cache" button.
- **Stems as tracks.** Until the multi-track timeline (Step 3), stems appear in a Stems panel with mute,
  solo and volume, play together as a mix, and open in the editor one at a time or as a mix.
- **Testing.** Unit and UI tests use a fake separator. A separate CI job installs the real AI Pack on Linux
  and splits a short clip with the fast model.

## Step 3

- **Beat tracking without librosa.** Onsets use spectral flux; tempo uses autocorrelation of the onset
  envelope with a gentle preference for 120 BPM, and the beat grid is phase aligned with a weighted
  circular mean of the onsets. This is accurate on steady loops (tested within 1 BPM on click tracks); for
  live or rubato music the Half, Double and Tap buttons are the fix.
- **Key detection** uses a chroma profile and the Krumhansl key profiles. Relative keys (A minor vs C major)
  are easy to confuse; both are shown as reasonable in tests.
- **One-shot grouping** uses brightness, bass share and "body" share (150 Hz to 1 kHz) with a small
  deterministic k-means. MFCCs were not needed for kick / snare / hat separation and would add a dependency.
- **Effects** come from Spotify's pedalboard where it has them. Widener, auto pan, wobble, vinyl, flanger,
  stutter, vocal chop and reverse reverb are written in numpy because pedalboard lacks them.
- **Effects preview renders, then plays.** The chain is rendered for the selection on a worker thread and
  played back, with A/B switching between processed and original at the same position. True real time
  effects on the playback stream would need every effect to work block by block, which the numpy ones don't.
- **Reordering effects** uses up and down buttons on each card rather than drag and drop, which is
  keyboard accessible and works the same on every platform.
- **Noise reduction** is our own spectral gate (no `noisereduce`, which pulls in matplotlib). Without a
  learned noise sample the quietest half second of the file is used.
- **Pads** are rendered when hit (pitch, start/end, filter, envelope) and mixed into the playback stream by
  a fixed pool of 32 voices, so the audio callback never allocates. Pitch on pads is "sampler style" (speed
  and pitch together); use the effects for pitch without speed change.
- **Pad keys beat window shortcuts on the Pads screen.** R (record) and S (snap) are also pad keys; while
  the Pads screen has focus the pads win.
- **MIDI is optional** (`pip install .[midi]`), because python-rtmidi needs a compiler on some systems.
  Notes 36 to 51 play pads 1 to 16 of the current bank.
- **Timeline edits are non destructive.** Clips point at assets with offset, length, gain and fades; the
  audio is only rendered for playback and mixdown. Timeline undo stores the track layout (small JSON), not
  audio. The Effects panel has a target: the editor selection (Apply bakes it in, undoable), or the selected
  timeline clip, track, or the master. Timeline chains stay editable and are applied at mixdown.
- **Timeline playback renders the mix first**, then plays it. For long projects with many effects this
  takes a moment; a streaming mixer can come later if needed.
- **Snap** on the timeline is to 1/16 notes at the project BPM.
- **Space** plays whatever screen you are on: the editor, the timeline mix or the sequencer pattern.

## Step 4

- **Export is one pipeline** (`services/exporter.run_export`): prepare (trim or loop, fade, normalise,
  true peak limit), write, tag, sidecar, video, then add to the library. The single export, batch export and
  stems all use it, so a preset behaves the same everywhere.
- **True peak** is measured on 4x oversampled audio. Limiting runs the limiter half a dB under the ceiling
  and then a tiny safety trim, so the ceiling holds even after resampling on the platform side.
- **Loop point finder** looks in the last quarter before the target length for the end whose next 2048
  samples best match the first 2048 (normalised correlation), coarse then sample accurate. Loop presets do
  not fade.
- **Sidecar JSON** sits next to the file as `name.wav.json`. Times are seconds from the start of that file
  (regions are shifted), so the clipping editor can cut on beats without knowing about the source.
- **Tags** use mutagen. WAV files get an ID3 chunk, which most editors read. A tag failure never fails
  the export.
- **Library** is a single SQLite file in the data folder. Rescans skip files whose modified time hasn't
  changed, keep the user's rating, favourite and tags, and drop files that no longer exist. Background jobs
  open their own connection because SQLite connections belong to one thread.
- **Auto tags** are deliberately simple: under 1.5 s is a one-shot (or fx when it has several hits), over
  90 s is a song, a steady tempo makes a loop, and a strong 200 Hz to 3.5 kHz band with clear harmonics
  marks "has vocals".
- **Video** is made by FFmpeg (`showwaves` or a looped cover image), vertical 1080x1920 by default for
  TikTok, Reels and Shorts.
- **`.mep` association.** Projects are folders, and Windows can't associate a folder, so every saved project
  gets a small `Open project.mep` file inside. Double clicking it (or passing the folder or that file on the
  command line) opens the project.
- **Packaging** is a PyInstaller one folder build (fast start, easy to inspect), wrapped by Inno Setup on
  Windows and appimagetool on Linux. FFmpeg comes from the BtbN static builds. The base app stays under
  250 MB; torch is excluded and shipped as the AI Pack zip built per OS by `scripts/build_ai_pack.py`.
- **Uninstall** never touches downloads, projects, kits or exports. It asks before removing settings, the
  library index, presets, the AI Pack and caches.
- **Updates** are a manual check of the latest GitHub release; nothing is downloaded or installed silently.
