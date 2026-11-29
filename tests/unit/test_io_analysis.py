from __future__ import annotations

import numpy as np
import pytest

from music_editor.core import io
from music_editor.core.analysis import PeakCache, loudness_lufs, peak_and_rms_db, spectrogram_db
from tests.conftest import sine


@pytest.mark.parametrize("bits", [16, 24, 32])
def test_wav_roundtrip(tmp_path, stereo_lr, bits):
    p = io.save(stereo_lr, tmp_path / "a.wav", io.ExportOptions(io.ExportFormat.WAV, bit_depth=bits))
    back = io.load(p)
    assert back.frames == stereo_lr.frames and back.channels == 2
    assert np.abs(back.samples - stereo_lr.samples).max() < 1e-3


@pytest.mark.parametrize(
    "fmt",
    [
        io.ExportFormat.MP3,
        io.ExportFormat.FLAC,
        io.ExportFormat.OGG,
        io.ExportFormat.OPUS,
        io.ExportFormat.M4A,
    ],
)
def test_lossy_and_lossless_formats_reload(tmp_path, fmt):
    buf = sine(440, seconds=1.0)
    p = io.save(buf, tmp_path / "a", io.ExportOptions(fmt, bitrate_kbps=192, tags={"title": "Test"}))
    assert p.suffix == "." + fmt.value and p.stat().st_size > 0
    back = io.load(p, sample_rate=48_000, channels=2)
    # Encoders add padding; length should be close and level should be similar.
    assert abs(back.frames - buf.frames) < 48_000 * 0.1
    assert abs(np.abs(back.samples).max() - 0.5) < 0.1
    info = io.probe(p)
    assert info.channels == 2 and info.duration == pytest.approx(1.0, abs=0.1)


def test_load_resamples_and_mixes(tmp_path, stereo_lr):
    p = io.save(stereo_lr, tmp_path / "a.wav")
    back = io.load(p, sample_rate=44_100, channels=1)
    assert back.sample_rate == 44_100 and back.channels == 1
    assert back.frames == pytest.approx(44_100, abs=5)


def test_load_missing_file_has_friendly_error(tmp_path):
    with pytest.raises(io.AudioIOError, match="not found"):
        io.load(tmp_path / "nope.mp3")


def test_load_file_with_unicode_and_spaces(tmp_path, tone):
    p = io.save(tone, tmp_path / "my sóund – 1.wav")
    assert io.load(p).frames == tone.frames


def test_peak_cache_columns_cover_signal(tone):
    cache = PeakCache(tone)
    mins, maxs = cache.columns(0, tone.frames, 400)
    assert mins.shape == (400, 2)
    assert np.nanmax(maxs) == pytest.approx(0.5, abs=0.01)
    assert np.nanmin(mins) == pytest.approx(-0.5, abs=0.01)
    zmins, zmaxs = cache.columns(0, 100, 400)  # zoomed far in
    assert not np.isnan(zmaxs).all()
    past_end_min, _ = cache.columns(tone.frames, tone.frames * 2, 10)
    assert np.isnan(past_end_min).all()


def test_levels_and_loudness(tone):
    peak, rms = peak_and_rms_db(tone.samples)
    assert peak[0] == pytest.approx(-6.02, abs=0.05)
    assert rms[0] == pytest.approx(-9.03, abs=0.05)
    assert np.isfinite(loudness_lufs(tone))


def test_spectrogram_peak_at_tone_frequency(tone):
    spec = spectrogram_db(tone)
    peak_bin = int(spec.mean(axis=1).argmax())
    freq = peak_bin * tone.sample_rate / 2048
    assert abs(freq - 440) < 30
