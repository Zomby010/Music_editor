from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from music_editor import config
from music_editor.core import io, render
from music_editor.services import downloader, exporter
from music_editor.services.playback import PlaybackEngine
from music_editor.services.settings import Settings


def test_settings_roundtrip_and_recent():
    s = Settings.load()
    assert s.theme == "dark"
    s.ui_scale = 1.25
    for i in range(20):
        s.add_recent(Path(f"/tmp/{i}.wav"))
    s.save()
    back = Settings.load()
    assert back.ui_scale == 1.25 and len(back.recent_files) == 12 and back.recent_files[0].endswith("19.wav")


def test_settings_ignores_unknown_keys():
    Settings.path().parent.mkdir(parents=True, exist_ok=True)
    Settings.path().write_text('{"theme": "light", "bogus": 1}')
    assert Settings.load().theme == "light"


def test_settings_upgrade_resets_old_folders(tmp_path):
    old_default = config.data_dir() / "downloads"
    Settings.path().parent.mkdir(parents=True, exist_ok=True)
    Settings.path().write_text(
        json.dumps({"export_folder": str(tmp_path), "downloads_folder": str(old_default)})
    )
    s = Settings.load()
    assert s.export_path() == config.edits_dir()
    assert s.downloads_path() == config.downloads_dir()


def test_settings_upgrade_keeps_chosen_folders(tmp_path):
    Settings.path().parent.mkdir(parents=True, exist_ok=True)
    Settings.path().write_text(json.dumps({"downloads_folder": str(tmp_path)}))
    s = Settings.load()
    assert s.downloads_path() == tmp_path

    # Once upgraded, an export folder set in Settings survives a restart.
    s.export_folder = str(tmp_path)
    s.save()
    assert Settings.load().export_path() == tmp_path


def test_find_url():
    assert (
        downloader.find_url("check this https://www.tiktok.com/@a/video/1?x=2 lol")
        == "https://www.tiktok.com/@a/video/1?x=2"
    )
    assert downloader.find_url("no link") is None


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("ERROR: [youtube] abc: Private video", "private"),
        ("ERROR: Unsupported URL: https://x", "isn't supported"),
        ("HTTP Error 429: Too Many Requests", "limiting"),
        ("Video unavailable", "unavailable"),
    ],
)
def test_friendly_errors(msg, expected):
    assert expected in downloader.friendly_error(RuntimeError(msg))


class FakeYDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download):
        out = Path(self.opts.get("outtmpl", "/tmp/x")).parent / "Viral sound [abc].m4a"
        if download:
            for hook in self.opts["progress_hooks"]:
                hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
            out.write_bytes(b"fake")
            hook({"status": "finished"})
        return {
            "title": "Viral sound",
            "uploader": "someone",
            "duration": 12.5,
            "id": "abc",
            "requested_downloads": [{"filepath": str(out)}],
        }

    def prepare_filename(self, data):
        return data["requested_downloads"][0]["filepath"]


def test_download_with_mock(monkeypatch, tmp_path):
    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    seen = []
    res = downloader.download(
        downloader.DownloadRequest("https://x/y", start=2, end=8),
        tmp_path,
        progress=lambda f, t: seen.append(f),
    )
    assert res.path.exists() and res.info.title == "Viral sound"
    assert seen[-1] == 1.0 and 0.5 in seen
    assert downloader.load_history()[0]["title"] == "Viral sound"
    info = downloader.fetch_info("https://x/y")
    assert info.duration == 12.5


def test_download_cancel(monkeypatch, tmp_path):
    import threading

    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    ev = threading.Event()
    ev.set()
    with pytest.raises(downloader.DownloadCancelled):
        downloader.download(downloader.DownloadRequest("https://x/y"), tmp_path, cancel=ev)


@pytest.mark.network
def test_live_download(tmp_path):
    res = downloader.download(
        downloader.DownloadRequest("https://www.youtube.com/watch?v=jNQXAC9IVRw"), tmp_path
    )
    assert res.path.exists()


def test_playback_without_device_moves_playhead(tone):
    eng = PlaybackEngine()
    eng.play(tone, 0, tone.frames // 2)
    time.sleep(0.05)
    assert eng.position > 0 or eng.device_error is None
    eng.stop()
    assert not eng.playing
    eng.close()


def test_playback_callback_fills_and_stops(tone):
    import numpy as np

    eng = PlaybackEngine()
    eng._data = tone.samples
    eng._start, eng._end, eng._pos, eng._playing = 0, 1000, 0.0, True
    out = np.zeros((512, 2), np.float32)
    eng._callback(out, 512, None, None)
    assert np.array_equal(out, tone.samples[:512])
    eng._callback(out, 512, None, None)
    eng._callback(out, 512, None, None)
    assert not eng.playing
    eng._pos, eng._playing, eng._loop = 0.0, True, True
    for _ in range(5):
        eng._callback(out, 512, None, None)
    assert eng.playing and 0 <= eng.position < 1000


def test_default_folders():
    s = Settings()
    assert s.downloads_path() == config.music_dir()
    assert s.export_path() == config.music_dir() / "Audio edits"


def test_search(monkeypatch):
    import yt_dlp

    class Fake(FakeYDL):
        def extract_info(self, url, download):
            assert url == "scsearch10:some song" and not download
            return {"entries": [{"url": "https://sc/x", "title": "X", "duration": 3}, None]}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    found = downloader.search("some song", "SoundCloud")
    assert [(r.url, r.title) for r in found] == [("https://sc/x", "X")]


def test_save_keeps_dots_in_names(tone, tmp_path):
    out = io.save(tone, tmp_path / "Song ft. Someone_edit")
    assert out.name == "Song ft. Someone_edit.wav" and out.exists()
    assert io.save(tone, tmp_path / "a.mp3").name == "a.wav"


@pytest.mark.parametrize("codec,ext", [("aac", "m4a"), ("pcm_s16le", "flac")])
def test_extract_audio_from_video(tone, tmp_path, codec, ext):
    wav = io.save(tone, tmp_path / "in.wav")
    video = tmp_path / "clip ft. me.mkv"
    subprocess.run(
        [
            io.ffmpeg_path(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x64:d=1",
            "-i",
            str(wav),
            "-c:v",
            "mpeg4",
            "-c:a",
            codec,
            "-shortest",
            str(video),
        ],
        check=True,
    )
    first = io.extract_audio(video, tmp_path / "out")
    second = io.extract_audio(video, tmp_path / "out")
    assert first.name == f"clip ft. me.{ext}" and second.name == f"clip ft. me (2).{ext}"
    assert io.load(first).frames > 40_000


def test_batch_export_keeps_dots_in_names(tone, tmp_path):
    preset = render.ExportPreset(name="t", fmt=io.ExportFormat.WAV)
    result = exporter.run_export([exporter.ExportItem(tone, "Song ft. Someone")], preset, tmp_path)
    assert result.paths[0].name == "Song ft. Someone.wav"
