from __future__ import annotations

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from music_editor.core import edits
from music_editor.core.audio_buffer import AudioBuffer
from tests.conftest import RATE, sine


def test_cut_returns_rest_and_clip(ramp):
    rest, clip = edits.cut(ramp, 100, 300)
    assert rest.frames == 800 and clip.frames == 200
    assert np.array_equal(clip.samples, ramp.samples[100:300])
    assert np.array_equal(rest.samples[99:101], ramp.samples[[99, 300]])


def test_paste_replaces_selection(ramp):
    clip = ramp.slice(0, 50)
    out = edits.paste(ramp, 100, 200, clip)
    assert out.frames == 950
    assert np.array_equal(out.samples[100:150], clip.samples)


def test_insert_converts_mono_clip_to_stereo(ramp):
    mono = AudioBuffer(np.ones((10, 1), np.float32), RATE)
    out = edits.insert(ramp, 5, mono)
    assert out.channels == 2 and out.frames == 1010
    assert np.all(out.samples[5:15] == 1.0)


def test_trim_and_duplicate(ramp):
    assert edits.trim(ramp, 200, 400).frames == 200
    dup = edits.duplicate(ramp, 0, 10)
    assert dup.frames == 1010 and np.array_equal(dup.samples[10:20], ramp.samples[0:10])


def test_insert_silence(ramp):
    out = edits.insert_silence(ramp, 500, 100)
    assert out.frames == 1100 and np.all(out.samples[500:600] == 0)


def test_fades_start_and_end_at_silence(tone):
    n = tone.frames
    fin = edits.fade_in(tone, 0, n)
    fout = edits.fade_out(tone, 0, n)
    assert abs(fin.samples[0]).max() == 0
    assert abs(fout.samples[-1]).max() == 0
    for shape in edits.FadeCurve:
        assert edits.fade_in(tone, 0, n, shape).frames == n


def test_gain_in_db(tone):
    louder = edits.gain(tone, 6.0)
    ratio = np.abs(louder.samples).max() / np.abs(tone.samples).max()
    assert abs(20 * np.log10(ratio) - 6.0) < 0.01


def test_normalize_peak(tone):
    out = edits.normalize_peak(tone, -1.0)
    assert abs(edits.peak_db(out.samples) + 1.0) < 0.01


def test_normalize_lufs_hits_target():
    from music_editor.core.analysis import loudness_lufs

    buf = sine(440, seconds=3, amp=0.1)
    out = edits.normalize_lufs(buf, -14.0)
    assert abs(loudness_lufs(out) + 14.0) < 0.5


def test_reverse_twice_is_identity(stereo_lr):
    assert np.array_equal(edits.reverse(edits.reverse(stereo_lr)).samples, stereo_lr.samples)


def test_invert_and_mono_stereo(stereo_lr):
    assert np.array_equal(edits.invert(stereo_lr).samples, -stereo_lr.samples)
    mono = edits.to_mono(stereo_lr)
    assert mono.channels == 1
    assert edits.to_stereo(mono).channels == 2


def test_crossfade_join_length(tone):
    out = edits.crossfade_join(tone, tone, 480)
    assert out.frames == tone.frames * 2 - 480


def test_remove_silence_shortens_gaps():
    tone = sine(seconds=0.5)
    gap = AudioBuffer.silence(RATE, 2, RATE)  # 1 s gap
    joined = edits.insert(edits.insert(tone, tone.frames, gap), tone.frames + gap.frames, tone)
    out = edits.remove_silence(joined, threshold_db=-50, min_silence=0.3, keep=0.05)
    assert out.frames < joined.frames - int(0.8 * RATE)
    assert out.frames >= tone.frames * 2


def test_zero_crossing(tone):
    f = edits.nearest_zero_crossing(tone, 1000)
    assert abs(tone.samples[f, 0]) < 0.05


@settings(max_examples=60, deadline=None)
@given(st.integers(-50, 1100), st.integers(-50, 1100))
def test_cut_then_paste_back_is_identity(a, b):
    n = 1000
    buf = AudioBuffer(np.random.default_rng(0).standard_normal((n, 2)).astype(np.float32), RATE)
    s, e = sorted((max(0, min(n, a)), max(0, min(n, b))))
    rest, clip = edits.cut(buf, a, b)
    assert rest.frames + clip.frames == n
    back = edits.insert(rest, s, clip)
    assert np.array_equal(back.samples, buf.samples)
