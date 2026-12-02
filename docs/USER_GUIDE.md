# User guide and manual test checklist

## Step 1: try these on your own computer

Run the app with `python -m music_editor` (see the README for setup).

**Opening**
- [ ] Open an MP3 with Ctrl+O. The waveform appears within about 2 seconds.
- [ ] Drag a video file (MP4) onto the window. Its sound opens.
- [ ] File > Open recent lists the files you opened.

**Downloading**
- [ ] Copy a TikTok or YouTube link, open the Downloads panel (Ctrl+D) and press Paste. Title and
      thumbnail show.
- [ ] Tick "Only grab part of it", enter 0:10 and 0:25, and download. Only that part arrives.
- [ ] Queue two links at once; cancel one.
- [ ] Try a private or deleted link: you get a plain message, not an error dump.
- [ ] Press "Update downloader" once.

**Editing**
- [ ] Drag to select, press Space to play, L to loop the selection.
- [ ] Cut (Ctrl+X), move the cursor, paste (Ctrl+V). Undo and redo with Ctrl+Z / Ctrl+Shift+Z.
- [ ] Click an older step in the History panel to jump back.
- [ ] Fade in, fade out, normalise, reverse. Listen for clicks at the edits; turn on
      View > Snap to zero crossings if you hear any.
- [ ] Press M during playback to drop a marker; select a part and press Ctrl+R for a region.
- [ ] Turn on the spectrogram (Ctrl+Shift+G) and see where the vocal starts.

**Exporting**
- [ ] Export a selection as MP3 320 and open it in another player.
- [ ] Export regions as separate WAV files.
- [ ] Export with "Normalise loudness to -14 LUFS" ticked.

**Layout**
- [ ] On your laptop screen, nothing is cut off. Make the window half the screen: panels fold into icons
      on the sides and the transport bar wraps to two rows.
- [ ] Settings (Ctrl+,): switch to the light theme, change the accent, try UI scale 125%.
- [ ] F11 for focus mode, Ctrl+K for the command search.

**Safety**
- [ ] Make an edit, then close the app from the task manager. Reopen it: it offers to recover your work.

Tell me anything that sounds wrong, feels slow, or looks cut off, with a screenshot if you can.

## Step 2: AI splitting

- [ ] AI > Install AI Pack. Tick the NVIDIA box only if you have an NVIDIA card. Wait for it to finish.
- [ ] Open a song and press Ctrl+Shift+S. Pick "4 stems", Balanced. Check the time estimate looks sensible.
- [ ] When it finishes, the Stems panel lists vocals, drums, bass and other. Mute, solo and change volumes,
      press "Play mix".
- [ ] On the drums stem, open the "…" menu and choose "Split into kick, snare, hats".
- [ ] Split the same song again: it should be instant (from cache).
- [ ] Edit > AI > Remove vocals on a short song, then undo.
- [ ] AI > AI models: check sizes, delete one model and download it again.
- [ ] Try "Best" quality on a 30 second selection and note how long it takes on your computer.

## Step 3: make new sounds from beats

- [ ] Open a loop and press Ctrl+B. Check the BPM and key in the transport bar. If the BPM is double or half
      what you hear, press ½ or 2×. Press T in time with the music to tap a tempo.
- [ ] Press S and drag a selection: it should snap to the beat lines.
- [ ] Open the Slicer panel, choose "Hits", press "Find slices". Drag a slice line, double click to add one,
      right click one to delete it. Double click a slice in the list to hear it.
- [ ] Press "Send to pads", then play them with 1 2 3 4 / Q W E R / A S D F / Z X C V.
- [ ] On a drum stem, press "Find one-shots", untick any you don't want, then "Export kit".
- [ ] On the Pads screen, set a pad to "Loop while held" and hold its key. Put two hats in the same choke
      group and check the open hat is cut by the closed one. Save the kit and load it again.
- [ ] On the Sequencer screen, click a simple beat, add swing, press Play pattern. Make pattern B, type
      "A A B A" as the song and press Play song. Press "Record pads" while it plays and hit some pads.
- [ ] Press "Render to track", then on the Timeline add the editor audio, move and trim clips, split one
      with Ctrl+E, undo, mute and solo tracks, then "Mixdown".
- [ ] Save the project, close the app, open the project again.
- [ ] Effects panel: try each viral preset with Preview and the A/B button, then Apply and undo.
- [ ] Audio > Pitch and speed: try each mode. Audio > Learn noise from selection, then Reduce noise.
- [ ] Tools > Generate sound: make an 808 and a riser. Tools > Record with a 1 bar count in.
- [ ] If you have a MIDI pad controller: `pip install mido python-rtmidi`, pick it on the Pads screen.

## Step 4: export, library and installers

- [ ] File > Export, pick "Clipping editor", choose a hand off folder and export a region. Check the WAV
      and the `.wav.json` next to it (BPM, key, markers, beats). Export again: the folder is remembered.
- [ ] Pick "TikTok / Reels / Shorts 15s" on a long song: the file is 15 s with a fade. Try "TikTok loop
      15s" and play the file on repeat: the end should flow into the start.
- [ ] Read the loudness line at the bottom of the export window, then the before and after line in the
      status bar after exporting.
- [ ] Fill in the "Tags and cover" tab (with a cover image) and check the tags in your music player.
- [ ] Pick "Video MP4 (waveform)" and play the MP4.
- [ ] Change some settings and press "Save as preset...". Reopen the export window and find it (marked ★).
- [ ] File > Batch export: try all regions, all stems after a split, all pads, and a folder of files.
- [ ] File > Add folder to library, pick a sample folder. Search, filter by kind and BPM, click to preview
      (tick "Preview at project tempo" for loops), double click to open, right click to rate, favourite or
      tag, drag a sound onto a pad or into another app.
- [ ] Download something: it appears in the library.
- [ ] Help > Check for updates.
- [ ] Install from the release page: Windows setup or portable zip, or the Linux AppImage
      (`chmod +x MusicEditor-*.AppImage`). Split a song: the app downloads the AI Pack zip once.
- [ ] Double click `Open project.mep` inside a saved project folder (Windows installer).

## Finding and saving audio

- In the Downloads panel, type a song name, pick YouTube or SoundCloud, press **Search / Get info**, click
  a result, then **Download audio**. Pasting a link also works.
- **Get audio from video files...** saves the sound of videos on your computer, without re-encoding where
  the format allows.
- Downloads go to your Music folder and exports to `Music/Audio edits`. Change either in Settings.
