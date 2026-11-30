from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from music_editor.core import io
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.services import ai
from tests.conftest import sine


def test_pick_model_every_mode_has_one():
    for mode in ai.Mode:
        for q in ai.Quality:
            spec = ai.pick_model(mode, q)
            assert spec.mode is mode


def test_best_two_stem_is_roformer():
    assert "roformer" in ai.pick_model(ai.Mode.TWO, ai.Quality.BEST).filename


def test_stem_names_and_colors():
    assert ai.stem_name_from_file(Path("song_(Vocals)_model_bs.wav")) == "Vocals"
    assert ai.stem_name_from_file(Path("x_(hh)_MDX23C.wav")) == "hh"
    assert ai.stem_color_token("Vocals") == "stem_vocals"
    assert ai.stem_color_token("kick") == "stem_kick"
    assert ai.stem_color_token("Weird") == "stem_other"


def test_estimate_scales_with_hardware():
    spec = ai.pick_model(ai.Mode.FOUR, ai.Quality.BALANCED)
    cpu = ai.estimate_seconds(spec, 180, ai.Hardware("cpu", "", 1.0))
    gpu = ai.estimate_seconds(spec, 180, ai.Hardware("cuda", "", 10.0))
    assert cpu > gpu > 0


def test_split_without_ai_pack_has_friendly_error(monkeypatch, tone):
    monkeypatch.setattr(ai, "ai_pack_installed", lambda: False)
    with pytest.raises(ai.AIError, match="AI Pack"):
        ai.split(ai.SplitRequest(tone, ai.Mode.TWO))


def fake_worker(calls):
    """Pretend to be audio-separator: write vocals/instrumental files a bit longer than the input."""

    def run(args, progress, cancel):
        calls.append(args)
        src = io.load(Path(args["input"]))
        out = Path(args["output_dir"])
        half = src.with_samples(src.samples * 0.5)
        longer = AudioBuffer(np.vstack([half.samples, np.zeros((100, 2), np.float32)]), src.sample_rate)
        io.save(longer, out / "x_(Vocals)_m.wav")
        io.save(half, out / "x_(Instrumental)_m.wav")
        if progress:
            progress(0.5, "Splitting")
        return {"type": "result", "files": []}

    return run


def test_split_loads_stems_and_uses_cache(monkeypatch, tone):
    calls = []
    monkeypatch.setattr(ai, "ai_pack_installed", lambda: True)
    monkeypatch.setattr(ai, "run_worker", fake_worker(calls))
    res = ai.split(ai.SplitRequest(tone, ai.Mode.TWO, name="My song!"))
    assert set(res.stems) == {"Vocals", "Instrumental"}
    assert all(b.frames == tone.frames for b in res.stems.values())  # trimmed to the source length
    assert not res.from_cache
    again = ai.split(ai.SplitRequest(tone, ai.Mode.TWO))
    assert again.from_cache and len(calls) == 1


def test_split_failure_clears_partial_cache(monkeypatch, tone):
    monkeypatch.setattr(ai, "ai_pack_installed", lambda: True)

    def boom(args, progress, cancel):
        Path(args["output_dir"], "partial.wav").write_bytes(b"x")
        raise ai.AIError("Split failed: boom")

    monkeypatch.setattr(ai, "run_worker", boom)
    with pytest.raises(ai.AIError):
        ai.split(ai.SplitRequest(tone, ai.Mode.FOUR))
    assert not any(ai.cache_dir().glob("*/partial.wav"))


def test_run_worker_parses_progress_and_errors(monkeypatch, tmp_path):
    script = tmp_path / "w.py"
    script.write_text(
        "import json,sys\n"
        "print('loading 10%|##  ', end='\\r', flush=True)\n"
        "print('@@' + json.dumps({'type':'progress','value':0.5,'text':'Half'}))\n"
        "print('@@' + json.dumps({'type':'error','message':'Ran out of memory.'}))\n"
    )
    monkeypatch.setattr(ai, "worker_command", lambda args: ["python3", str(script)])
    seen = []
    with pytest.raises(ai.AIError, match="memory"):
        ai.run_worker({}, lambda f, t: seen.append((f, t)), None)
    assert (0.5, "Half") in seen
    assert any(t == "Splitting" for _f, t in seen)


def test_run_worker_reports_crash(monkeypatch, tmp_path):
    script = tmp_path / "w.py"
    script.write_text("import sys\nprint('Traceback: kaboom')\nsys.exit(3)\n")
    monkeypatch.setattr(ai, "worker_command", lambda args: ["python3", str(script)])
    with pytest.raises(ai.AIError, match="stopped unexpectedly"):
        ai.run_worker({}, None, None)


def test_worker_without_ai_pack_reports_error(capsys, monkeypatch):
    import builtins

    from music_editor.services import separator_worker

    real_import = builtins.__import__

    def no_separator(name, *a, **k):
        if name.startswith("audio_separator"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_separator)
    code = separator_worker.main(["w", json.dumps({"input": "x", "model": "m", "model_dir": "d"})])
    out = capsys.readouterr().out
    assert code == 2 and '"type": "error"' in out


def test_model_files_and_delete():
    spec = ai.pick_model(ai.Mode.DRUMS, ai.Quality.BALANCED)
    ai.models_dir().mkdir(parents=True)
    (ai.models_dir() / spec.filename).write_bytes(b"123")
    (ai.models_dir() / "config_drumsep_mdx23c.yaml").write_text("x")
    assert ai.model_installed(spec)
    assert ai.model_disk_usage() > 0
    ai.delete_model(spec)
    assert not ai.model_installed(spec)


def test_pip_command_targets_user_folder():
    cmd = ai.pip_command(gpu=False)
    assert "--target" in cmd and str(ai.ai_pack_dir()) in cmd
    assert any("audio-separator[cpu]" in c for c in cmd)
    assert "audioread" in cmd  # imported by audio-separator but not declared by it


def test_mix_stems_mute_solo_volume():
    from music_editor.ui.panels.stems_panel import Stem, mix_stems

    a, b = sine(440), sine(660)
    stems = [Stem("Vocals", a), Stem("Drums", b)]
    full = mix_stems(stems)
    assert np.allclose(full.samples, a.samples + b.samples)
    stems[1].mute = True
    assert np.allclose(mix_stems(stems).samples, a.samples)
    stems[1].solo = True  # solo wins over mute
    assert np.allclose(mix_stems(stems).samples, b.samples)
    stems[1].solo, stems[1].mute, stems[0].volume_db = False, False, -6
    out = mix_stems(stems)
    assert np.allclose(out.samples, a.samples * 10 ** (-6 / 20) + b.samples, atol=1e-6)


@pytest.mark.ai
def test_real_split_with_fast_model():
    """Needs the AI Pack and internet for the first model download. Run with: pytest -m ai"""
    if not ai.ai_pack_installed():
        pytest.skip("AI Pack not installed")
    buf = sine(440, seconds=5)
    res = ai.split(ai.SplitRequest(buf, ai.Mode.TWO, ai.Quality.FAST))
    assert len(res.stems) == 2
    assert all(s.frames == buf.frames for s in res.stems.values())
    total = sum(s.samples for s in res.stems.values())
    ratio = float(np.sqrt(np.mean(total**2)) / np.sqrt(np.mean(buf.samples**2)))
    assert 0.3 < ratio < 3.0  # the parts add back up to roughly the original
