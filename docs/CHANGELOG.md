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

## 0.3.0 – Step 3: make new sounds from beats

- BPM, beat grid, downbeats and key detection (Ctrl+B), with Half and Double tempo buttons and tap tempo
  (T). Beat lines on the waveform and snap to beats (S).
- Slicer panel: cut by hits (with sensitivity), beat grid (1/4, 1/8, 1/16) or equal parts. Drag, add and
  delete slice lines, hear any slice, send slices to pads or export them. Every slice gets tiny fades.
- Isolate one-shots: finds every drum hit, groups similar ones, labels them (Kick_01, Snare_01, HiHat_01...)
  and exports the best as a kit or sends them to pads.
- Pad sampler: 4 banks of 16 pads played with the mouse, the keyboard (1-4, Q-R, A-F, Z-V) or a MIDI
  controller. Per pad volume, pan, pitch, fine tune, start and end, reverse, one shot / hold / loop, choke
  groups, ADSR and a resonant filter. Kits save and load.
- Step sequencer: patterns A to H with 16 or 32 steps, velocity, swing, a song chain, live recording of pad
  hits with quantise, and render to a timeline track or the editor.
- Effects rack with 30 effects (EQ, filters with LFO, compressor, limiter, gate, reverb, delay, chorus,
  phaser, flanger, distortion, bitcrusher, pitch, speed, widener, auto pan, tape wobble, vinyl noise,
  stutter, vocal chop, reverse reverb...), preview with A/B compare, undoable apply, user presets and
  experimental VST3 plugins.
- One click viral presets: Slowed + reverb, Nightcore, Bass boosted, 8D, Lo-fi, Phonk, Telephone,
  Underwater, Echo tail, Reverse reverb swell, Vocal chop, Stutter.
- Pitch and speed: tempo without pitch, pitch without tempo (with formant keeping), or both like vinyl.
- Noise reduction from a noise sample you select.
- Record from a microphone or line in with count in, monitoring, input meter and punch in.
- Generators: tone (sine, square, saw, triangle), white/pink/brown noise, 808 kick, sub bass, riser,
  impact, whoosh, silence.
- Multi-track timeline: tracks with colour, volume, pan, mute and solo; move clips with snap, trim edges,
  split (Ctrl+E), clip gain, undo; bars and beats ruler; mixdown to the editor or a file.
- Projects saved as `.mep` folders (project.json, assets, renders, stems, kit) with a schema version and
  migration.

## 0.4.0 – Step 4: export, library and installers

- Export presets: Clipping editor (WAV 48 kHz 24 bit, -14 LUFS, -1 dBTP, `{project}_{region}_{date}`, to a
  remembered hand off folder, with a sidecar JSON of BPM, key, markers and beat times), TikTok / Reels /
  Shorts 15, 30 and 60 s with fade out, a seamless 15 s loop (loop point finder), YouTube, SoundCloud
  lossless and loud, Spotify via distributor, and MP4 video with the cover image or a moving waveform.
  Every field is editable and "Save as preset" adds your own.
- True peak limiting (4x oversampled) after loudness normalising.
- Loudness report (integrated, short term max, true peak, loudness range) before export and before and
  after in the status bar.
- Tags and cover art for MP3, WAV, FLAC, OGG, Opus and M4A, remembered per file.
- Batch export with one preset: all regions, all stems, all pads, or every file in a folder.
- Sound library (Ctrl+Shift+L): indexes chosen folders, every download and every export into SQLite with
  BPM, key, kind (loop, one-shot, vocal, fx, song), "has vocals", tags, rating and favourites. Search and
  filter, preview on click (optionally stretched to the project tempo), double click to open, drag out as
  files, load onto a pad or the timeline.
- Help > Check for updates against GitHub Releases (only when you click).
- Installers: Windows setup (Start menu, desktop icon, `.mep` association, uninstaller that keeps your work
  and asks before deleting settings) and portable zip; Linux AppImage with a desktop entry and icon. FFmpeg
  is bundled. Installed builds download the AI Pack as a ready made zip, with resume.
- `--version` and `--self-test` command line flags. A release workflow builds everything when a `v*` tag
  is pushed; CI builds and self tests the Linux AppImage on every pull request.
