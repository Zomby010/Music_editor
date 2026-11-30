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
