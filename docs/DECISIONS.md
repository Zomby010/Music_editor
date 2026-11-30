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
