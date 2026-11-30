from __future__ import annotations

import numpy as np

from music_editor.core import dsp, sampler, sequencer
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.project import Project, migrate
from tests.conftest import RATE, sine


def hit(seconds: float = 0.1) -> AudioBuffer:
    return sine(1000, seconds=seconds)


def test_render_pad_options():
    pad = sampler.Pad("x", hit(), attack=0, release=0)
    base = sampler.render_pad(pad, RATE)
    assert base.frames == hit().frames
    pad.pitch = 12
    assert abs(sampler.render_pad(pad, RATE).frames - base.frames // 2) <= 1
    pad.pitch, pad.start, pad.end = 0, 0.5, 1.0
    assert sampler.render_pad(pad, RATE).frames == base.frames // 2
    pad.start, pad.pan = 0.0, -1.0
    left = sampler.render_pad(pad, RATE)
    assert np.abs(left.samples[:, 1]).max() < 1e-6
    pad.pan, pad.volume_db = 0.0, -6.0
    assert np.isclose(np.abs(sampler.render_pad(pad, RATE).samples).max(), 0.5 * 10 ** (-6 / 20), rtol=0.02)
    soft = sampler.render_pad(pad, RATE, velocity=0.5)
    assert soft.samples.max() < sampler.render_pad(pad, RATE).samples.max()
    pad.volume_db, pad.reverse = 0, True
    assert np.allclose(sampler.render_pad(pad, RATE).samples, base.samples[::-1], atol=1e-6)
    pad.reverse, pad.cutoff = False, 200
    assert np.abs(sampler.render_pad(pad, RATE).samples).max() < 0.2


def test_hold_and_loop_modes():
    pad = sampler.Pad("x", hit(0.5), mode=sampler.PadMode.HOLD, release=0.01)
    held = sampler.render_pad(pad, RATE, hold_seconds=0.1)
    assert abs(held.frames - 0.11 * RATE) <= 1
    assert np.abs(held.samples[-10:]).max() < 0.05
    pad.mode = sampler.PadMode.LOOP
    assert abs(sampler.render_pad(pad, RATE, hold_seconds=2).frames - 2.01 * RATE) <= 1


def test_envelope_shape():
    pad = sampler.Pad(attack=0.01, decay=0.01, sustain=0.5, release=0.01)
    env = sampler.envelope(pad, RATE, RATE)
    assert env[0] == 0 and np.isclose(env[int(0.01 * RATE) - 1], 1, atol=0.01)
    assert np.isclose(env[RATE // 2], 0.5) and env[-1] < 0.01


def test_kit_save_load(tmp_path):
    kit = sampler.Kit("Mine")
    kit.assign(3, "Kick", hit())
    kit.pads[3].pitch, kit.pads[3].choke, kit.pads[3].mode = 2, 1, sampler.PadMode.LOOP
    kit.save(tmp_path / "kit")
    again = sampler.Kit.load(tmp_path / "kit")
    assert again.name == "Mine" and again.pads[3].name == "Kick"
    p3 = again.pads[3]
    assert p3.pitch == 2 and p3.choke == 1 and p3.mode is sampler.PadMode.LOOP
    assert again.pads[3].audio is not None and again.pads[3].audio.frames == hit().frames
    assert again.pads[4].empty
    assert sampler.key_to_pad("q") == 4 and sampler.key_to_pad("v") == 15 and sampler.key_to_pad("p") is None


def test_voice_mixer_mixes_chokes_and_releases():
    mix = sampler.VoiceMixer()
    one = AudioBuffer(np.ones((100, 2), np.float32), RATE)
    mix.trigger(0, one)
    mix.trigger(1, one)
    out = np.zeros((64, 2), np.float32)
    mix.mix_into(out)
    assert np.allclose(out, 2)
    out[:] = 0
    mix.mix_into(out)
    assert np.allclose(out[:36], 2) and np.allclose(out[36:], 0)
    assert mix.active == 0
    mix.trigger(0, one, choke=1, loop=True)
    mix.trigger(1, one, choke=1, loop=True)  # cuts voice 0 with a short fade
    for _ in range(4):
        out[:] = 0
        mix.mix_into(out)
    assert mix.active == 1
    mix.release(1, 32)
    out[:] = 0
    mix.mix_into(out)
    assert mix.active == 0 and out[-1, 0] == 0


def test_sequencer_render_swing_choke_and_json():
    kit = sampler.Kit()
    kit.assign(0, "a", hit(0.05))
    kit.assign(1, "b", AudioBuffer(np.ones((RATE, 2), np.float32) * 0.1, RATE))
    seq = sequencer.Sequencer(bpm=120)
    pat = seq.patterns["A"]
    pat.toggle(0, 0)
    pat.toggle(0, 4, 127)
    out = sequencer.render_pattern(seq, kit, pat, RATE, tail=False)
    step = int(0.125 * RATE)
    assert out.frames == 16 * step
    assert np.abs(out.samples[4 * step : 4 * step + 200]).max() > np.abs(out.samples[:200]).max()
    seq.swing = 0.5
    assert np.isclose(seq.step_time(1), 0.125 * 1.5)
    # choke: pad 1 rings for a second but is cut by the next hit of the same group
    kit.pads[1].choke = kit.pads[0].choke = 2
    pat.clear()
    pat.toggle(1, 0)
    pat.toggle(0, 8)
    seq.swing = 0
    out = sequencer.render_pattern(seq, kit, pat, RATE)
    assert np.abs(out.samples[8 * step + 2600 :]).max() < 1e-6
    seq.song = ["A", "B", "A"]
    seq.patterns["B"].toggle(0, 0)
    assert sequencer.render_song(seq, kit, rate=RATE, tail=False).frames == 3 * 16 * step
    again = sequencer.Sequencer.from_json(seq.to_json())
    assert again.song == ["A", "B", "A"] and again.patterns["A"].rows[0][8] == 100


def test_quantize_live_hits():
    seq = sequencer.Sequencer(bpm=120)
    pat = seq.patterns["A"]
    sequencer.quantize([(0.13, 0, 90), (0.49, 1, 60)], seq, pat)
    assert pat.rows[0][1] == 90 and pat.rows[1][4] == 60


def make_project() -> Project:
    p = Project(sample_rate=RATE, bpm=120)
    a = p.add_asset("tone", sine(440, seconds=1))
    t1, t2 = p.add_track(), p.add_track()
    p.add_clip(t1, a, 0)
    p.add_clip(t2, a, RATE // 2)
    return p


def test_project_edit_and_mixdown():
    p = make_project()
    assert p.length == int(1.5 * RATE)
    mix = p.mixdown()
    assert mix.frames == p.length
    assert np.isclose(np.abs(mix.samples[RATE // 2 + 100 : RATE - 100]).max(), 1.0, atol=0.02)
    p.tracks[1].mute = True
    assert np.abs(p.mixdown().samples[RATE + 100 :]).max() < 1e-6
    p.tracks[1].solo = True
    assert np.abs(p.mixdown().samples[: RATE // 2]).max() < 1e-6
    clip = p.tracks[0].clips[0]
    right = p.split_clip(clip.id, RATE // 4)
    assert right is not None and clip.length == RATE // 4 and right.offset == RATE // 4
    p.trim_clip(right.id, left=RATE // 2)
    assert right.start == RATE // 2 and right.offset == RATE // 2 and right.end == RATE
    p.move_clip(right.id, 1000, track_index=1)
    assert p.find_clip(right.id)[0] is p.tracks[1]
    assert p.snap(int(0.26 * RATE)) == RATE // 2 and p.snap(int(0.26 * RATE), 4) == RATE // 4
    assert p.bars_beats(RATE * 2) == "2.1.000"
    assert p.add_asset("again", sine(440, seconds=1)) is p.assets[clip.asset]  # same audio is stored once


def test_project_save_load_roundtrip(tmp_path):
    p = make_project()
    p.tracks[0].clips[0].effects = [dsp.make("gain", db=-3)]
    p.sequencer.patterns["A"].toggle(2, 3)
    path = p.save(tmp_path / "Song")
    assert path.name == "Song.mep" and (path / "project.json").exists()
    q = Project.load(path)
    assert len(q.tracks) == 2 and q.tracks[0].clips[0].effects[0].kind == "gain"
    assert np.allclose(q.mixdown().samples, p.mixdown().samples, atol=1e-6)
    assert q.sequencer.patterns["A"].rows[2][3] == 100


def test_migrate_v1():
    data = migrate({"schema_version": 1, "name": "x", "sample_rate": 48000, "bpm": 100})
    assert data["schema_version"] == 2 and data["time_signature"] == [4, 4]
    import pytest

    with pytest.raises(ValueError):
        migrate({"schema_version": 99})
