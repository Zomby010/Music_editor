"""Step 4: export presets, loudness, true peak, loop points, names, sidecars, tags, library, updates."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace

import numpy as np
import pytest

from music_editor.core import io, metadata, render
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.io import ExportFormat
from music_editor.core.library import Library, auto_tags
from music_editor.core.project import OPEN_FILE, Project, is_project, project_folder
from music_editor.services import ai, exporter, updates
from tests.conftest import RATE, sine


def noise(seconds: float = 4.0, amp: float = 0.3, seed: int = 1) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    data = (amp * rng.standard_normal((int(seconds * RATE), 2))).astype(np.float32)
    return AudioBuffer(data, RATE)


# ---------------------------------------------------------------- loudness and true peak
def test_loudness_report_values():
    rep = render.loudness_report(sine(1000, 5.0, amp=0.5))
    # A full scale 1 kHz sine in both channels reads about 0 LUFS; half amplitude is about 6 dB lower.
    assert -7.5 < rep.integrated < -4.5
    assert abs(rep.short_term_max - rep.integrated) < 0.5
    assert abs(rep.true_peak - 20 * np.log10(0.5)) < 0.2
    assert rep.lra < 1.0
    assert "LUFS integrated" in rep.text()


def test_loudness_report_silence_and_short():
    silent = AudioBuffer(np.zeros((RATE, 2), np.float32), RATE)
    assert "silent" in render.loudness_report(silent).text()
    short = sine(seconds=0.1)
    assert not np.isfinite(render.loudness_report(short).integrated)


def test_true_peak_sees_intersample_peaks():
    # A sine at a quarter of the rate, sampled 45 degrees off its peak: samples read 0.707, the wave is 1.0.
    n = np.arange(4800)
    x = np.sin(2 * np.pi * n / 4 + np.pi / 4).astype(np.float32)
    buf = AudioBuffer(np.stack([x, x], 1), RATE)
    sample_peak = 20 * np.log10(np.abs(x).max())
    assert render.true_peak_db(buf) > sample_peak + 2.0


def test_limit_true_peak_holds_ceiling():
    loud = noise(3.0, amp=0.6)
    out = render.limit_true_peak(loud, -1.0)
    assert render.true_peak_db(out) <= -1.0 + 1e-3
    quiet = sine(amp=0.1)
    assert render.limit_true_peak(quiet, -1.0) is quiet


# ---------------------------------------------------------------- loops and prepare
def test_find_loop_point_lands_on_period():
    period = 4800  # 10 Hz pattern, exactly repeating
    t = np.arange(RATE * 4)
    x = (0.5 * np.sin(2 * np.pi * t / period) + 0.2 * np.sin(2 * np.pi * 3 * t / period)).astype(np.float32)
    buf = AudioBuffer(np.stack([x, x], 1), RATE)
    target = int(2.33 * RATE)
    end = render.find_loop_point(buf, target)
    assert end <= target
    assert min(end % period, period - end % period) <= 2


def test_prepare_trims_fades_and_normalises():
    preset = next(p for p in render.BUILTIN_PRESETS if p.name == "TikTok / Reels / Shorts 15s")
    out = render.prepare(noise(20.0, amp=0.05), preset)
    assert out.frames == 15 * RATE
    assert np.abs(out.samples[-10:]).max() < 0.01  # faded out
    rep = render.loudness_report(out)
    assert abs(rep.integrated - preset.lufs) < 1.5
    assert rep.true_peak <= -1.0 + 1e-3


def test_prepare_loop_preset_does_not_fade():
    preset = next(p for p in render.BUILTIN_PRESETS if p.loop)
    out = render.prepare(sine(220, 20.0, amp=0.3), preset)
    assert out.frames <= 15 * RATE
    assert np.abs(out.samples[-200:]).max() > 0.05


def test_builtin_presets_cover_platforms():
    names = {p.name for p in render.BUILTIN_PRESETS}
    for want in ("Clipping editor", "YouTube", "SoundCloud (lossless)", "Spotify (via distributor)"):
        assert want in names
    clip = next(p for p in render.BUILTIN_PRESETS if p.name == "Clipping editor")
    assert clip.fmt is ExportFormat.WAV and clip.sample_rate == 48_000 and clip.sidecar
    assert all(p.builtin for p in render.BUILTIN_PRESETS)


def test_user_presets_round_trip(tmp_path):
    p = replace(render.BUILTIN_PRESETS[1], name="My: short/clip", lufs=-12.0)
    p.builtin = False
    path = render.save_user_preset(tmp_path, p)
    assert ":" not in path.name and "/" not in path.stem
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    loaded = render.load_user_presets(tmp_path)
    assert loaded == [p]
    assert len(render.all_presets(tmp_path)) == len(render.BUILTIN_PRESETS) + 1


# ---------------------------------------------------------------- names and sidecars
def test_format_filename():
    name = render.format_filename("{project}_{region}_{date}", project="Beat: 1", region="Hook")
    assert name.startswith("Beat_ 1_Hook_20")
    assert render.format_filename("{name}_{unknown}", name="a") == "a"
    assert render.format_filename("{name}", name="") == "untitled"


def test_sidecar_times_relative_to_export(tmp_path):
    buf = sine(seconds=2.0)
    out = tmp_path / "clip.wav"
    side = render.sidecar(
        out,
        buf,
        bpm=120.0,
        key="A minor",
        markers=[(RATE, "drop"), (RATE * 5, "outside")],
        beats=[RATE // 2, RATE, RATE * 3 // 2, RATE * 2, RATE * 9],
        downbeats=[RATE],
        offset=RATE // 2,
    )
    data = json.loads(side.read_text(encoding="utf-8"))
    assert side.name == "clip.wav.json"
    assert data["bpm"] == 120.0 and data["key"] == "A minor"
    assert data["markers"] == [{"time": 0.5, "name": "drop"}]
    assert data["beats"] == [0.0, 0.5, 1.0, 1.5]
    assert data["downbeats"] == [0.5]


# ---------------------------------------------------------------- tags
@pytest.mark.parametrize("fmt", [ExportFormat.MP3, ExportFormat.FLAC, ExportFormat.WAV, ExportFormat.M4A])
def test_metadata_round_trip(tmp_path, fmt):
    path = io.save(sine(seconds=0.5), tmp_path / "t", io.ExportOptions(fmt))
    cover = tmp_path / "c.png"
    cover.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
        )
    )
    meta = metadata.Metadata("Title", "Artist", "Album", "Genre", "128", "C minor", "2026", "hi", str(cover))
    metadata.write(path, meta)
    tags = metadata.read(path)
    assert tags.get("title") == "Title"
    assert tags.get("artist") == "Artist"
    assert tags.get("bpm", "").startswith("128")


def test_metadata_json():
    m = metadata.Metadata(title="x", bpm="90")
    assert metadata.Metadata.from_json({**m.to_json(), "junk": 1}) == m


# ---------------------------------------------------------------- exporter
def test_run_export_regions_with_sidecar_and_tags(tmp_path):
    preset = next(p for p in render.BUILTIN_PRESETS if p.name == "Clipping editor")
    src = noise(6.0, amp=0.1)
    items = [
        exporter.ExportItem(src.slice(0, RATE * 2), "song_01_Intro", "Intro", 0),
        exporter.ExportItem(src.slice(RATE * 2, RATE * 5), "song_02_Hook", "Hook", RATE * 2),
    ]
    ctx = exporter.Context(project="song", bpm=100.0, key="A minor", beats=[0, RATE * 3])
    seen = []
    result = exporter.run_export(
        items, preset, tmp_path, metadata.Metadata(artist="Me"), ctx, on_file=lambda p, b: seen.append(p)
    )
    assert len(result.paths) == 2 and seen == result.paths
    assert all(p.suffix == ".wav" and p.name.startswith("song_") for p in result.paths)
    assert "Hook" in result.paths[1].name
    data = json.loads(result.paths[1].with_suffix(".wav.json").read_text(encoding="utf-8"))
    assert data["beats"] == [1.0] and data["project"] == "song"
    assert abs(result.after[0].integrated + 14) < 1.0
    assert "Before" in result.summary() and "After" in result.summary()
    assert metadata.read(result.paths[0]).get("artist") == "Me"


def test_run_export_unique_names_and_cancel(tmp_path):
    preset = render.ExportPreset("Plain", ExportFormat.WAV, lufs=None, true_peak=None)
    items = [exporter.ExportItem(sine(seconds=0.2), "same") for _ in range(3)]
    result = exporter.run_export(items, preset, tmp_path)
    assert sorted(p.name for p in result.paths) == ["same.wav", "same_2.wav", "same_3.wav"]
    from threading import Event

    ev = Event()
    ev.set()
    assert exporter.run_export(items, preset, tmp_path / "x", cancel=ev).paths == []


def test_exact_path_is_used(tmp_path):
    preset = render.ExportPreset("Plain", ExportFormat.MP3, lufs=None, true_peak=None)
    item = exporter.ExportItem(sine(seconds=0.3), "n", path=tmp_path / "chosen")
    assert exporter.run_export([item], preset, tmp_path).paths == [tmp_path / "chosen.mp3"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("style", ["waveform", "cover"])
def test_video_export(tmp_path, style):
    from music_editor.services.video import make_video

    wav = io.save(sine(seconds=1.0), tmp_path / "a", io.ExportOptions(ExportFormat.WAV))
    out = make_video(wav, tmp_path / f"v_{style}", style, None, "square")
    assert out.suffix == ".mp4" and out.stat().st_size > 1000


# ---------------------------------------------------------------- library
def test_library_add_search_and_user_fields(tmp_path):
    lib = Library(tmp_path / "lib.sqlite")
    f = tmp_path / "kick 808.wav"
    io.save(sine(60, 0.5), f.with_suffix(""), io.ExportOptions(ExportFormat.WAV))
    sid = lib.add(f, 0.5, None, "", "one-shot", ["drums"])
    lib.set_rating(sid, 9)
    lib.set_favourite(sid, True)
    lib.set_tags(sid, [" drums", "808 ", ""])
    # A rescan updates analysis but keeps the user's rating, favourite and tags.
    assert lib.add(f, 0.5, None, "", "one-shot", ["auto"]) == sid
    s = lib.get(sid)
    assert s and s.rating == 5 and s.favourite and s.tags == ["808", "drums"]
    assert [x.id for x in lib.search("kick 808")] == [sid]
    assert lib.search("snare") == []
    assert lib.search(kind="one-shot", favourites=True)[0].id == sid
    lib.add(tmp_path / "loop.wav", 4.0, 120.0, "A minor", "loop")
    assert [s.name for s in lib.search(bpm_range=(110, 130))] == ["loop"]
    assert lib.prune_missing() == 1  # loop.wav doesn't exist
    assert lib.count() == 1
    lib.close()


def test_library_scan_skips_unchanged(tmp_path):
    folder = tmp_path / "sounds"
    folder.mkdir()
    for n in ("a", "b"):
        io.save(sine(seconds=0.3), folder / n, io.ExportOptions(ExportFormat.WAV))
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    lib = Library(tmp_path / "lib.sqlite")
    calls = []

    def analyze(p):
        calls.append(p.name)
        return 0.3, auto_tags(io.load(p))

    assert lib.scan(folder, analyze) == 2
    assert lib.scan(folder, analyze) == 0
    assert sorted(calls) == ["a.wav", "b.wav"]
    lib.add_folder(folder)
    assert lib.folders() == [folder]
    lib.remove_folder(folder)
    assert lib.count() == 0
    lib.close()


def test_auto_tags_kinds():
    assert auto_tags(sine(seconds=0.3)).kind == "one-shot"
    long_noise = noise(100.0, amp=0.05)
    assert auto_tags(long_noise).kind == "song"


# ---------------------------------------------------------------- updates and AI Pack zip
def test_update_parse():
    info = updates.parse_release(
        {"tag_name": "v0.5.1", "html_url": "https://x", "body": "notes"}, current="0.4.0"
    )
    assert info.newer and info.latest == "0.5.1" and info.url == "https://x"
    assert not updates.parse_release({"tag_name": "v0.4.0"}, current="0.4.0").newer
    assert updates.version_tuple("1.2.3-beta") == (1, 2, 3)


def test_ai_pack_zip_install(tmp_path):
    import zipfile

    z = tmp_path / "pack.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("fakepkg/__init__.py", "X = 1\n")
    msg = ai.install_ai_pack_zip(url=z.as_uri())
    assert "installed" in msg
    assert (ai.ai_pack_dir() / "fakepkg" / "__init__.py").exists()
    url = ai.ai_pack_zip_url("1.2.3")
    assert "/releases/download/v1.2.3/MusicEditor-AI-Pack-1.2.3-" in url and url.endswith("-cpu.zip")


def test_project_launcher_file(tmp_path):
    p = Project()
    folder = p.save(tmp_path / "Song")
    launcher = folder / OPEN_FILE
    assert launcher.is_file() and is_project(launcher) and is_project(folder)
    assert project_folder(launcher) == folder
    assert Project.load(launcher).name == p.name
    assert not is_project(tmp_path)
