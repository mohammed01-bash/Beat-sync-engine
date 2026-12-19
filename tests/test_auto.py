import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import auto_settings as auto
from tests.test_ai_beats import _accent_track
from tests.test_audio_analyzer import _drop_track

SR = 22050


@pytest.fixture(autouse=True)
def no_neural_trackers(monkeypatch):
    """Never load real models in these tests, even when they are installed."""
    monkeypatch.setattr(auto, "available", lambda module: False)


def _env(beat_times, strengths, seconds=10.0):
    """Onset envelope (HOP frames) with the given strength at each beat time."""
    env = np.zeros(int(seconds * SR / 512) + 1)
    for t, s in zip(beat_times, strengths):
        env[int(round(t * SR / 512))] = s
    return env


def test_half_double_check_halves_when_alternate_beats_are_weak():
    beats = np.arange(0.0, 8.0, 0.34)
    env = _env(beats, [1.0 if i % 2 == 0 else 0.2 for i in range(beats.size)])
    tempo, ratio, why = auto.half_double_check(beats, env, SR, 176.0)
    assert tempo == 88.0 and ratio == pytest.approx(0.2) and "half-time" in why


def test_half_double_check_keeps_when_every_beat_hits():
    beats = np.arange(0.0, 8.0, 0.34)
    env = _env(beats, [1.0 if i % 2 == 0 else 0.8 for i in range(beats.size)])
    tempo, ratio, why = auto.half_double_check(beats, env, SR, 176.0)
    assert tempo == 176.0 and ratio == pytest.approx(0.8) and "kept" in why


def test_half_double_check_never_halves_below_range():
    beats = np.arange(0.0, 8.0, 0.6)
    env = _env(beats, [1.0 if i % 2 == 0 else 0.1 for i in range(beats.size)])
    tempo, _, why = auto.half_double_check(beats, env, SR, 100.0)
    assert tempo == 100.0 and "below 60" in why


def test_half_double_check_doubles_slow_tempo_with_strong_midpoints():
    beats = np.arange(0.0, 8.0, 0.8)  # 75 BPM
    mids = beats[:-1] + 0.4
    env = _env(np.concatenate([beats, mids]), [1.0] * beats.size + [0.9] * mids.size)
    tempo, ratio, why = auto.half_double_check(beats, env, SR, 75.0)
    assert tempo == 150.0 and ratio == pytest.approx(0.9) and "doubled" in why
    env2 = _env(beats, [1.0] * beats.size)
    assert auto.half_double_check(beats, env2, SR, 75.0)[0] == 75.0


def test_half_double_check_too_few_beats():
    assert auto.half_double_check(np.array([0.5, 1.0]), np.ones(100), SR, 120.0)[0] == 120.0
    assert auto.half_double_check(np.arange(8.0), np.ones(1000), SR, 0.0)[0] == 0.0


def test_best_tracker_preference(monkeypatch):
    monkeypatch.setattr(auto, "available", lambda m: m.startswith("beat_this"))
    assert auto.best_tracker()[0] == "beatthis"
    monkeypatch.setattr(auto, "available", lambda m: True)
    assert auto.best_tracker()[0] == "madmom"
    monkeypatch.setattr(auto, "available", lambda m: False)
    name, why = auto.best_tracker()
    assert name == "librosa" and "3:2" in why


@pytest.mark.parametrize("style, mode, step, factor", [("fast", "spikes", None, 0.45),
                                                       ("medium", "beats", 1, 0.9),
                                                       ("smooth", "beats", 2, 1.9)])
def test_styles_on_a_steady_track(tmp_path, style, mode, step, factor):
    path, _ = _accent_track(tmp_path / "a.wav", bpm=120.0, seconds=12.0)
    r = auto.choose(path, style)
    v = r.values()
    assert v["mode"] == mode
    assert v["start_bpm"] == pytest.approx(r.tempo, abs=0.06)
    assert v["min_interval"] == pytest.approx(factor * 60.0 / r.tempo, abs=0.002)
    assert v.get("beat_step") == step
    assert v["min_level_db"] is not None and v["min_level_db"] <= 0


def test_level_gate_rises_with_smoother_styles(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=12.0)
    med, smooth = auto.choose(path, "medium").values(), auto.choose(path, "smooth").values()
    assert med["min_level_db"] <= smooth["min_level_db"]


def test_drop_song_picks_drops_mode_except_smooth(tmp_path):
    path = _drop_track(tmp_path / "d.wav")
    fast = auto.choose(path, "fast").values()
    assert fast["mode"] == "drops" and fast["min_interval"] is None and "beat_step" not in fast
    assert auto.choose(path, "smooth").values()["mode"] == "beats"


def test_user_set_values_are_never_changed(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    r = auto.choose(path, "medium", user_set={"min_interval", "mode"},
                    user_values={"min_interval": 0.0, "mode": "spikes"})
    v = r.values()
    assert "min_interval" not in v and "mode" not in v
    rows = {c.dest: c for c in r.choices}
    assert rows["min_interval"].overridden and rows["min_interval"].value == 0.0
    # with the user's spikes mode, auto doesn't add beats-only settings
    assert "beat_step" not in rows
    text = auto.format_table(r)
    assert "set by you" in text and "min-interval" in text


def test_external_beats_drive_tempo(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav", bpm=120.0)
    beats = {"bpm": 120.0, "beats": list(np.arange(0.0, 9.5, 0.5)), "downbeats": [0.0], "tracker": "madmom"}
    r = auto.choose(path, "medium", beats=beats, tracker=("madmom", "best installed tracker"))
    rows = {c.dest: c for c in r.choices}
    assert rows["beat_tracker"].value == "madmom" and "(madmom)" in rows["start_bpm"].why
    assert r.tempo in (120.0, 60.0)


def test_invalid_style_and_silence(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=3.0)
    with pytest.raises(ValueError):
        auto.choose(path, "turbo")
    sf.write(str(tmp_path / "z.wav"), np.zeros(2 * SR, dtype=np.float32), SR)
    r = auto.choose(str(tmp_path / "z.wav"), "medium")
    assert r.values()["mode"] == "beats"  # no crash on silence


def test_format_table_layout(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    lines = auto.format_table(auto.choose(path, "fast")).splitlines()
    assert lines[0].startswith("Auto settings (style: fast, tempo")
    assert lines[1].split("|")[0].strip() == "Setting" and lines[1].endswith("Why")
    assert any(l.startswith("min-level-db") for l in lines)


def _capture(monkeypatch):
    seen = {}
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: seen.update(kw) or {
        "bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 1.0, 2.0], "clip_count": 2, "debug": []})
    return seen


def test_explicit_dests():
    assert cli.explicit_dests(["--audio", "a", "--min-interval", "0", "--no-shuffle"]) == {
        "audio", "min_interval", "shuffle"}
    assert cli.explicit_dests([]) == set()


def test_cli_auto_applies_choices(tmp_path, monkeypatch, capsys):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    seen = _capture(monkeypatch)
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--style", "smooth", "--hits", "off",
                     "--subdivide", "1"]) == 0
    out = capsys.readouterr().out
    rows = {l.split("|")[0].strip(): l.split("|")[1].strip() for l in out.splitlines() if l.count("|") >= 2}
    assert "Auto settings (style: smooth" in out and rows["beat-tracker"] == "librosa"
    assert rows["gate-source"] == "mix"  # Demucs "not installed" in these tests
    assert seen["mode"] == "beats" and seen["beat_step"] == 1  # --density auto sets the pacing
    assert seen["min_level_db"] is None and seen["gate"] == "relative"  # percentile replaces the level gate
    assert seen["snap_to_onset"] == 40.0 and seen["lead_frames"] == 2 and "density" in seen
    assert seen["min_interval"] == pytest.approx(1.9 * 60.0 / float(out.split("tempo ")[1].split()[0]) / 2,
                                                 abs=0.002)  # smooth spacing over the sub grid


def test_cli_explicit_flags_and_presets_win(tmp_path, monkeypatch):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    seen = _capture(monkeypatch)
    preset = tmp_path / "p.yaml"
    preset.write_text("min-level-db: -20\nbeat-step: 3\n")
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--preset", str(preset),
                     "--min-interval", "0", "--mode", "beats"]) == 0
    assert seen["min_interval"] == 0.0 and seen["mode"] == "beats"
    assert seen["min_level_db"] == -20.0 and seen["beat_step"] == 3


def test_cli_auto_off_changes_nothing(tmp_path, monkeypatch):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=4.0)
    seen = _capture(monkeypatch)
    monkeypatch.setattr(auto, "choose", lambda *a, **k: pytest.fail("auto ran"))
    assert cli.main(["--audio", path, "--dry-run", "--style", "fast"]) == 0
    assert seen["mode"] == "beats" and seen["min_interval"] is None and seen["min_level_db"] is None


def test_cli_auto_uses_best_tracker_unless_user_picked(tmp_path, monkeypatch):
    from src.ai import beat_tracking

    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    _capture(monkeypatch)
    used = []
    monkeypatch.setattr(auto, "available", lambda m: m.startswith("madmom"))
    monkeypatch.setattr(beat_tracking, "track", lambda p, t: used.append(t) or {
        "bpm": 120.0, "beats": list(np.arange(0.0, 7.5, 0.5)), "downbeats": [0.0, 2.0], "tracker": t})
    assert cli.main(["--audio", path, "--dry-run", "--auto"]) == 0
    assert used == ["madmom"]
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--beat-tracker", "librosa"]) == 0
    assert used == ["madmom"]  # explicit librosa: no neural tracker


def test_cli_style_validation():
    with pytest.raises(SystemExit):
        cli.parse_args(["--audio", "a", "--dry-run", "--style", "turbo"])
    assert cli.parse_args(["--audio", "a", "--dry-run"]).style == "medium"


def test_user_start_bpm_drives_derived_spacing(tmp_path, monkeypatch):
    path, _ = _accent_track(tmp_path / "a.wav", bpm=120.0, seconds=10.0)
    seeds = []
    real = auto.aa._track_beats

    def spy(env, sr, start_bpm):
        seeds.append(start_bpm)
        return real(env, sr, start_bpm)

    monkeypatch.setattr(auto.aa, "_track_beats", spy)
    r = auto.choose(path, "medium", user_set={"start_bpm"}, user_values={"start_bpm": 120.0})
    rows = {c.dest: c for c in r.choices}
    assert seeds == [120.0] and rows["start_bpm"].overridden and rows["start_bpm"].value == 120.0
    assert "no half/double check" in rows["start_bpm"].why
    assert rows["min_interval"].value == pytest.approx(0.9 * 60.0 / r.tempo, abs=0.002)
    assert r.tempo == pytest.approx(120.0, rel=0.05)


def test_auto_measures_the_analyzed_stem(tmp_path):
    mix, _ = _accent_track(tmp_path / "mix.wav", seconds=8.0)
    y, sr = sf.read(mix)
    rng = np.random.default_rng(1)
    stem = 0.05 * rng.standard_normal(y.size) + 0.1 * y  # quiet, noisy stem
    sf.write(str(tmp_path / "stem.wav"), stem.astype(np.float32), sr)
    on_mix = auto.choose(mix, "medium").values()["min_level_db"]
    on_stem = auto.choose(mix, "medium", analysis_audio=str(tmp_path / "stem.wav")).values()["min_level_db"]
    assert on_stem != on_mix and on_stem <= 0.5  # peak-matched to the mix, so within full scale


def test_cli_auto_passes_stem_to_choose(tmp_path, monkeypatch):
    from tests.ai_fakes import install_fake_demucs

    install_fake_demucs(monkeypatch)
    path, _ = _accent_track(tmp_path / "a.wav", seconds=4.0)
    _capture(monkeypatch)
    seen = {}
    real = auto.choose
    monkeypatch.setattr(auto, "choose", lambda *a, **k: seen.update(k) or real(*a, **k))
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--analyze-on", "drums",
                     "--stems-dir", str(tmp_path / "st")]) == 0
    assert seen["analysis_audio"].endswith("drums.wav")
