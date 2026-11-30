# Changelog

## 0.1.0 – Step 1: core editor and downloader

- Open audio and video files; download audio from links with yt-dlp (preview, time range, queue, history,
  update button, cookies file support).
- Waveform editor with zoom, scroll, selection, overview strip, spectrogram view and zero-crossing snap.
- Edits: cut, copy, paste, delete, trim, duplicate, insert silence, fades, gain, peak and LUFS normalise,
  reverse, invert, mono/stereo, remove silence. Unlimited undo with a clickable History panel.
- Markers and regions, with export of each region.
- Playback with loop, play selection, preview speed and level meters.
- Export to WAV, MP3, FLAC, OGG, Opus and M4A with loudness normalising and tags.
- Autosave and crash recovery.
- Dark and light themes from the QSS theme, UI scale, compact and focus modes, laptop friendly panels,
  command palette.
- Tests for the audio core and the interface; CI on Windows and Ubuntu.

## 0.2.0 – Step 2: AI splitting

- Split into 2, 4 or 6 stems, drum parts (kick, snare, toms, hi-hat, ride, crash), lead vs backing vocals,
  and remove reverb or noise, with Fast, Balanced and Best quality.
- Hardware detection (NVIDIA, DirectML, CPU) and a time estimate before starting.
- Optional AI Pack install from inside the app; model manager with sizes, download, delete and checksums.
- Runs in a separate process with progress and cancel; results cached.
- Stems panel with mute, solo, volume, play mix, open stem or mix in the editor, export all.
- Remove vocals and Keep only vocals as undoable one click edits.
