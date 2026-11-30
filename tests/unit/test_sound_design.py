from __future__ import annotations

import numpy as np
import pytest

from music_editor.core import dsp, generators, presets
from music_editor.core.audio_buffer import AudioBuffer
from tests.conftest import sine


def rms(buf: AudioBuffer) -> float:
    return float(np.sqrt(np.mean(buf.samples**2)))


def dominant_hz(buf: AudioBuffer) -> float:
    mono = buf.samples.mean(axis=1)
    spec = np.abs(np.fft.rfft(mono * np.hanning(mono.size)))
    return float(np.fft.rfftfreq(mono.size, 1 / buf.sample_rate)[spec.argmax()])


@pytest.mark.parametrize("kind", sorted(k for k in dsp.EFFECTS if k != "vst3"))
def test_every_effect_runs_with_defaults(kind):
    buf = sine(220, seconds=1.0)
    out = dsp.apply_effect(dsp.make(kind), buf)
    assert out.channels == 2 and out.frames > 0
    assert np.isfinite(out.samples).all()


def test_vst3_without_file_is_a_no_op_and_roundtrips():
    e = dsp.Effect("vst3", path="/plugins/Thing.vst3")
    assert e.label == "Thing (VST3)"
    assert dsp.Effect.from_json(e.to_json()).path == e.path
    buf = sine()
    assert dsp.apply_effect(dsp.Effect("vst3"), buf) is buf
    assert dsp.scan_vst3("/no/such/folder") == []


def test_bypass_and_chain_json_roundtrip():
    chain = [dsp.make("gain", db=-6), dsp.make("reverb", size=0.9)]
    chain[1].bypass = True
    buf = sine()
    out = dsp.apply_chain(chain, buf)
    assert np.allclose(out.samples, buf.samples * 10 ** (-6 / 20), atol=1e-4)
    again = dsp.chain_from_json(dsp.chain_to_json(chain))
    assert [e.kind for e in again] == ["gain", "reverb"] and again[1].bypass


def test_speed_and_pitch():
    buf = sine(440, seconds=1.0)
    vinyl = dsp.resample_speed(buf, 2.0)
    assert abs(vinyl.frames - buf.frames // 2) <= 1
    assert abs(dominant_hz(vinyl) - 880) < 10
    stretched = dsp.change_tempo(buf, 0.5)
    assert abs(stretched.frames - 2 * buf.frames) < 0.05 * buf.frames
    assert abs(dominant_hz(stretched) - 440) < 10
    up = dsp.change_pitch(buf, 12)
    assert up.frames == buf.frames
    assert abs(dominant_hz(up) - 880) < 20


def test_widener_mono_and_autopan():
    from tests.conftest import RATE

    left = sine(440).samples[:, 0]
    st = AudioBuffer(np.stack([left, -left], 1), RATE)
    assert np.allclose(dsp.widen(st, 0).samples, 0, atol=1e-6)
    panned = dsp.autopan(sine(440, seconds=4), rate=0.25, depth=1)
    q = panned.frames // 4
    assert rms(panned.slice(0, q)) > 0
    lr = panned.samples[q - 2000 : q + 2000]
    assert np.abs(lr[:, 1]).mean() > 5 * np.abs(lr[:, 0]).mean()  # hard right at a quarter turn


def test_tail_and_reverse_reverb_lengthen():
    buf = sine(seconds=0.5)
    assert dsp.apply_effect(dsp.make("tail", seconds=1), buf).frames == buf.frames + buf.sample_rate
    rr = dsp.apply_effect(dsp.make("reverse_reverb", length=0.5), buf)
    assert rr.frames == buf.frames + buf.sample_rate // 2
    assert rms(rr.slice(0, buf.sample_rate // 4)) > 0  # swell before the sound


def test_noise_reduction_lowers_noise_keeps_tone():
    rng = np.random.default_rng(0)
    rate = 48_000
    noise = (rng.standard_normal((rate * 2, 1)) * 0.05).astype(np.float32).repeat(2, 1)
    t = sine(440, seconds=2.0).samples * 0.5
    noisy = AudioBuffer(t + noise, rate)
    clean = dsp.reduce_noise(noisy, AudioBuffer(noise[: rate // 2], rate), amount_db=24)
    resid_before = rms(AudioBuffer(noisy.samples - t, rate))
    resid_after = rms(AudioBuffer(clean.samples - t, rate))
    assert resid_after < resid_before * 0.6
    assert abs(dominant_hz(clean) - 440) < 5


def test_viral_presets_all_render():
    buf = sine(330, seconds=1.5)
    for name, chain in presets.VIRAL.items():
        out = dsp.apply_chain(chain, buf)
        assert out.frames > 0 and np.isfinite(out.samples).all(), name
    slowed = dsp.apply_chain(presets.VIRAL["Slowed + reverb"], buf)
    assert slowed.frames > buf.frames


def test_user_presets_save_load(tmp_path):
    chain = [dsp.make("eq", freq=200, db=3)]
    presets.save_preset(tmp_path, "My warm/eq", chain)
    (tmp_path / "broken.json").write_text("{nope")
    loaded = presets.load_presets(tmp_path)
    assert list(loaded) == ["My warm/eq"]
    assert loaded["My warm/eq"][0].params["freq"] == 200
    assert "Lo-fi" in presets.all_presets(tmp_path)
    presets.delete_preset(tmp_path, "My warm/eq")
    assert presets.load_presets(tmp_path) == {}


def test_generators():
    t = generators.tone(generators.Wave.SQUARE, 100, 0.5)
    assert t.frames == 24_000 and abs(dominant_hz(t) - 100) < 5
    for color in generators.NoiseColor:
        n = generators.noise(0.5, color)
        assert n.frames == 24_000 and np.abs(n.samples).max() <= 1
    kick = generators.kick_808(freq=50, click=0)
    tail = kick.slice(kick.sample_rate // 5, kick.sample_rate // 2)
    assert abs(dominant_hz(tail) - 50) < 6
    assert generators.riser(2).frames == 96_000
    assert generators.impact(1).frames > 0 and generators.whoosh(1).frames == 48_000
    assert generators.silence(1).samples.max() == 0
    assert generators.note_to_hz("A4") == 440.0
    assert abs(generators.note_to_hz("C#2") - 69.3) < 0.1
    riser = generators.riser(2)
    assert rms(riser.slice(0, 24_000)) < rms(riser.slice(72_000, 96_000))
