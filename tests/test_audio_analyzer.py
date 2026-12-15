import numpy as np
import pytest
import soundfile as sf

from src import audio_analyzer
from src.audio_analyzer import analyze_beats

SR = 22050


def _click_track(path, bpm=120.0, seconds=12.0, quiet_from=None, quiet_gain=0.05):
    """Write a click track; clicks at/after ``quiet_from`` seconds are attenuated."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    click = np.sin(2 * np.pi * 1000 * np.arange(int(0.02 * SR)) / SR) * np.hanning(int(0.02 * SR))
    for t in np.arange(0.0, seconds - 0.05, 60.0 / bpm):
        gain = quiet_gain if quiet_from is not None and t >= quiet_from else 1.0
        i = int(t * SR)
        y[i:i + click.size] += (gain * click).astype(np.float32)
    sf.write(path, y, SR)
    return str(path)


def test_detects_tempo_and_cut_points(tmp_path):
    result = analyze_beats(_click_track(tmp_path / "a.wav"))
    assert 115 <= result["bpm"] <= 125
    cuts = result["cut_points"]
    assert cuts[0] == 0.0 and cuts[-1] == result["duration"]
    assert result["clip_count"] == len(cuts) - 1 > 10


def test_trim_false_keeps_early_beats(tmp_path):
    cuts = analyze_beats(_click_track(tmp_path / "a.wav"), min_interval=0.1)["cut_points"]
    assert cuts[1] < 1.0  # an intro beat survives instead of being trimmed


def test_min_energy_drops_quiet_beats(tmp_path):
    path = _click_track(tmp_path / "a.wav", quiet_from=6.0)
    all_cuts = analyze_beats(path)["cut_points"]
    loud_cuts = analyze_beats(path, min_energy=0.5)["cut_points"]
    assert any(6.2 < t < 11.5 for t in all_cuts)
    interior = loud_cuts[1:-1]
    assert interior and all(t < 6.2 for t in interior)
    assert len(loud_cuts) < len(all_cuts)


def test_uses_percussive_onsets_and_forwards_options(tmp_path, monkeypatch):
    path = _click_track(tmp_path / "a.wav")
    calls = {}
    real_percussive = audio_analyzer.librosa.effects.percussive
    real_track = audio_analyzer.librosa.beat.beat_track

    def spy_percussive(y, **kw):
        calls["percussive"] = True
        return real_percussive(y, **kw)

    def spy_track(**kw):
        calls["track"] = kw
        return real_track(**kw)

    monkeypatch.setattr(audio_analyzer.librosa.effects, "percussive", spy_percussive)
    monkeypatch.setattr(audio_analyzer.librosa.beat, "beat_track", spy_track)

    analyze_beats(path, start_bpm=90.0)
    assert calls["percussive"]
    assert calls["track"]["trim"] is False
    assert calls["track"]["start_bpm"] == 90.0
    assert calls["track"]["onset_envelope"] is not None

    analyze_beats(path)
    assert "start_bpm" not in calls["track"]


@pytest.mark.parametrize("kwargs", [
    {"min_energy": -0.1}, {"min_energy": 1.5}, {"start_bpm": 0.0}, {"beat_step": 0},
])
def test_rejects_invalid_arguments(tmp_path, kwargs):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), **kwargs)


def _event_track(path, events, seconds=6.0):
    """Write clicks at arbitrary ``(time, gain)`` positions (off any tempo grid)."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    click = np.sin(2 * np.pi * 1000 * np.arange(int(0.02 * SR)) / SR) * np.hanning(int(0.02 * SR))
    for t, gain in events:
        i = int(t * SR)
        y[i:i + click.size] += (gain * click).astype(np.float32)
    sf.write(path, y, SR)
    return str(path)


def _near(cuts, t, tol=0.06):
    return any(abs(c - t) <= tol for c in cuts)


def test_spikes_mode_catches_off_grid_transients_and_filters_weak(tmp_path):
    loud = [0.53, 1.37, 2.11, 3.89, 4.66]
    path = _event_track(tmp_path / "a.wav", [(t, 1.0) for t in loud] + [(3.0, 0.03)])

    all_cuts = analyze_beats(path, mode="spikes", min_level_db=-60.0)["cut_points"]
    assert all(_near(all_cuts, t) for t in loud)
    assert _near(all_cuts, 3.0)

    strong = analyze_beats(path, mode="spikes", min_energy=0.5, min_level_db=-60.0)
    cuts = strong["cut_points"]
    assert cuts[0] == 0.0 and cuts[-1] == strong["duration"]
    assert all(_near(cuts, t) for t in loud)
    assert not _near(cuts, 3.0)
    assert strong["clip_count"] == len(cuts) - 1


def test_spikes_mode_loudest_peak_dominates_within_min_interval(tmp_path):
    path = _event_track(tmp_path / "a.wav", [(1.0, 1.0), (2.0, 0.1), (2.15, 1.0), (3.5, 1.0)])

    unconstrained = analyze_beats(path, mode="spikes", min_interval=0.0, min_level_db=-60.0)["cut_points"]
    assert _near(unconstrained, 2.0, tol=0.05) and _near(unconstrained, 2.15, tol=0.05)

    cuts = analyze_beats(path, mode="spikes", min_interval=0.25, min_level_db=-60.0)["cut_points"]
    assert _near(cuts, 2.15, tol=0.05)  # the louder, later spike survives
    assert not _near(cuts, 2.0, tol=0.05)  # the earlier weak spike is suppressed
    assert all(b - a >= 0.25 for a, b in zip(cuts, cuts[1:]))


def test_spikes_mode_applies_beat_offset_and_ignores_beat_step(tmp_path):
    path = _event_track(tmp_path / "a.wav", [(1.0, 1.0), (2.5, 1.0), (4.0, 1.0)])
    base = analyze_beats(path, mode="spikes")["cut_points"]
    shifted = analyze_beats(path, mode="spikes", beat_offset=-0.1)["cut_points"]
    stepped = analyze_beats(path, mode="spikes", beat_step=3)["cut_points"]
    assert shifted[0] == 0.0 and shifted[-1] == base[-1]
    assert shifted[1:-1] == pytest.approx([t - 0.1 for t in base[1:-1]], abs=1e-6)
    assert stepped == base


def test_suppress_weaker_peaks_keeps_loudest():
    times = np.array([1.0, 1.1, 1.2, 2.0])
    strengths = np.array([0.2, 0.9, 0.5, 0.4])
    kept = audio_analyzer._suppress_weaker_peaks(times, strengths, 0.25)
    assert kept.tolist() == [1.1, 2.0]


def test_rejects_invalid_mode(tmp_path):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), mode="bars")


def test_global_normalize_divides_by_peak_and_handles_silence():
    env = np.array([0.0, 2.0, 4.0, 1.0])
    assert audio_analyzer._global_normalize(env) == pytest.approx([0.0, 0.5, 1.0, 0.25], rel=1e-6)
    silent = audio_analyzer._global_normalize(np.zeros(5))
    assert np.all(silent == 0.0) and np.all(np.isfinite(silent))


def test_spikes_mode_uses_global_peak_normalization(tmp_path, monkeypatch):
    """Spike strengths handed to peak suppression are onset values divided by the global peak."""
    path = _event_track(tmp_path / "a.wav", [(1.0, 1.0), (2.5, 0.3), (4.0, 1.0)])
    seen = {}
    real = audio_analyzer._suppress_weaker_peaks

    def spy(times, strengths, min_interval, **kw):
        seen["strengths"] = strengths
        return real(times, strengths, min_interval, **kw)

    monkeypatch.setattr(audio_analyzer, "_suppress_weaker_peaks", spy)
    analyze_beats(path, mode="spikes")
    assert seen["strengths"].max() == pytest.approx(1.0, abs=1e-6)
    assert seen["strengths"].min() >= 0.0


def test_spikes_mode_silent_audio_yields_no_interior_cuts(tmp_path):
    path = tmp_path / "silent.wav"
    sf.write(path, np.zeros(SR * 2, dtype=np.float32), SR)
    result = analyze_beats(str(path), mode="spikes")
    assert result["cut_points"] == [0.0, result["duration"]]


def test_spikes_mode_global_normalization_drops_quiet_intro(tmp_path):
    """Quiet intro hits score low against the loud drop's peak and fall below min_energy."""
    intro = [0.5, 1.0, 1.5, 2.0, 2.5]
    drop = [6.0, 6.5, 7.0, 7.5, 8.0, 8.5]
    path = _event_track(tmp_path / "a.wav", [(t, 0.05) for t in intro] + [(t, 1.0) for t in drop], seconds=10.0)
    cuts = analyze_beats(path, mode="spikes", min_energy=0.5, min_interval=0.1, min_level_db=-60.0)["cut_points"]
    assert not any(_near(cuts, t, tol=0.05) for t in intro)
    assert all(_near(cuts, t, tol=0.05) for t in drop)


def test_default_min_interval_is_none_meaning_zero_outside_drops():
    import inspect

    params = inspect.signature(analyze_beats).parameters
    assert params["min_interval"].default is None
    assert params["min_level_db"].default is None  # None applies the -4.0 dBFS gate
    assert audio_analyzer.DEFAULT_MIN_LEVEL_DB == -4.0
    assert params["min_energy"].default == 0.0
    assert params["min_bass"].default == 0.0
    assert params["target"].default == "full"
    assert params["debug"].default is False


def test_default_min_interval_allows_close_spikes(tmp_path):
    """With the 0.0 default, spikes 150 ms apart both become cuts."""
    events = [(t, 1.0) for base in (1.0, 2.0, 3.0, 4.0) for t in (base, base + 0.15)]
    path = _event_track(tmp_path / "a.wav", events)
    cuts = analyze_beats(path, mode="spikes")["cut_points"]
    assert _near(cuts, 1.0, tol=0.05) and _near(cuts, 1.15, tol=0.05)


@pytest.mark.parametrize("mode", ["beats", "spikes"])
def test_explicit_min_interval_prevents_frame_flashes(tmp_path, mode):
    """Hits 150 ms apart would make ~4-frame flash clips; min_interval=0.25 never cuts that close."""
    events = [(t, 1.0) for base in (1.0, 2.0, 3.0, 4.0) for t in (base, base + 0.15)]
    path = _event_track(tmp_path / "a.wav", events)
    cuts = analyze_beats(path, mode=mode, min_interval=0.25)["cut_points"]
    assert all(b - a >= 0.25 for a, b in zip(cuts, cuts[1:]))


def test_explicit_min_interval_override_allows_close_cuts(tmp_path):
    events = [(t, 1.0) for base in (1.0, 2.0, 3.0, 4.0) for t in (base, base + 0.15)]
    path = _event_track(tmp_path / "a.wav", events)
    cuts = analyze_beats(path, mode="spikes", min_interval=0.0)["cut_points"]
    assert min(b - a for a, b in zip(cuts, cuts[1:])) < 0.25
    assert _near(cuts, 1.0, tol=0.05) and _near(cuts, 1.15, tol=0.05)


def test_rejects_negative_min_interval(tmp_path):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), min_interval=-0.1)


DROP_START, DROP_END = 8.0, 16.0


def _drop_track(path, seconds=20.0, bpm=120.0, drop=(DROP_START, DROP_END), hat=2.0, quiet_kick=0.05):
    """Build-up (hi-hat clicks + faint 60 Hz kicks), a loud 60 Hz kick drop with off-beat hats, then a breakdown.

    After peak-normalizing to 0.9, kick beats peak near -0.9 dBFS. Build-up
    beats and off-beat hats (no bass) peak near -3 dBFS with ``hat=2.0``
    (above the -4 dB default gate) and near -6 dBFS with ``hat=0.8`` (below it).
    """
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    n = int(0.02 * SR)
    click = np.sin(2 * np.pi * 1000 * np.arange(n) / SR) * np.hanning(n)
    tk = np.arange(int(0.15 * SR)) / SR
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)
    period = 60.0 / bpm
    for t in np.arange(0.0, seconds - 0.2, period):
        i = int(t * SR)
        y[i:i + n] += hat * click
        in_drop = drop is not None and drop[0] <= t < drop[1]
        y[i:i + kick.size] += (1.0 if in_drop else quiet_kick) * kick
        if in_drop:
            j = int((t + period / 2) * SR)
            y[j:j + n] += hat * click
    sf.write(path, (0.9 * y / np.abs(y).max()).astype(np.float32), SR)
    return str(path)


@pytest.fixture(scope="module")
def drop_track(tmp_path_factory):
    """Build-up and off-beat hats around -3 dBFS: they pass the default gate."""
    return _drop_track(tmp_path_factory.mktemp("drops") / "drop.wav")


@pytest.fixture(scope="module")
def quiet_drop_track(tmp_path_factory):
    """Build-up and off-beat hats around -6 dBFS: below the default -4 dB gate."""
    return _drop_track(tmp_path_factory.mktemp("drops") / "quiet.wav", hat=0.8)


def _gaps(cuts):
    return [b - a for a, b in zip(cuts, cuts[1:])]


def test_drops_mode_detects_drop_section(drop_track):
    result = analyze_beats(drop_track, mode="drops")
    assert len(result["drops"]) == 1
    start, end = result["drops"][0]
    assert abs(start - DROP_START) <= 0.06
    assert abs(end - DROP_END) <= 0.5
    cuts = result["cut_points"]
    assert cuts[0] == 0.0 and cuts[-1] == result["duration"]
    assert result["clip_count"] == len(cuts) - 1


def test_drops_mode_slow_pacing_during_build_up(drop_track):
    cuts = analyze_beats(drop_track, mode="drops")["cut_points"]
    intro = [c for c in cuts if 0.0 < c < DROP_START - 0.1]
    assert len(intro) >= 2
    # every 4 beats at 120 BPM = 2.0 s
    for gap in _gaps([0.0] + intro):
        assert 1.8 <= gap <= 2.2
    outro = [c for c in cuts[1:-1] if c > DROP_END + 0.1]
    assert outro and all(gap >= 1.8 for gap in _gaps(outro + [cuts[-1]])[:-1])


@pytest.mark.parametrize("offset", [0.0, -0.033])
def test_drops_mode_hard_cut_on_drop_start_beat(drop_track, offset):
    result = analyze_beats(drop_track, mode="drops", beat_offset=offset)
    snapped_start = result["drops"][0][0]
    assert _near(result["cut_points"], snapped_start + offset, tol=1e-5)
    assert abs(snapped_start + offset - (DROP_START + offset)) <= 0.06


def test_drops_mode_rapid_half_beat_pacing_inside_drop(drop_track):
    result = analyze_beats(drop_track, mode="drops")
    start, end = result["drops"][0]
    inside = [c for c in result["cut_points"] if start <= c < end]
    gaps = _gaps(inside)
    assert len(inside) >= 25  # ~8 s of half-beats at 120 BPM
    assert all(0.12 <= g <= 0.3 for g in gaps)  # half-beat (~0.25 s) spacing, never below 0.12 s
    assert np.median(gaps) == pytest.approx(0.25, abs=0.03)


def test_drops_mode_section_gaps_default_and_exact_override(monkeypatch, drop_track):
    seen = []
    real = audio_analyzer._space_cuts

    def spy(cands, duration, beat_offset):
        seen.append({c.gap for c in cands})
        return real(cands, duration, beat_offset)

    monkeypatch.setattr(audio_analyzer, "_space_cuts", spy)
    analyze_beats(drop_track, mode="drops")
    assert seen[-1] == {0.12, 0.25}
    cuts = analyze_beats(drop_track, mode="drops", min_interval=0.4)["cut_points"]
    assert seen[-1] == {0.4}
    assert all(g >= 0.4 - 1e-6 for g in _gaps(cuts))
    # an explicit 0 is applied exactly as given, not replaced by the section defaults
    zero = analyze_beats(drop_track, mode="drops", min_interval=0.0)["cut_points"]
    assert seen[-1] == {0.0}
    assert _near(zero, 0.023, tol=0.03)  # the first beat, too close for a 0.25 s gap, now survives


def test_drops_mode_min_energy_does_not_suppress_drop(drop_track):
    loose = analyze_beats(drop_track, mode="drops")
    strict = analyze_beats(drop_track, mode="drops", min_energy=1.0)
    assert strict["drops"] == loose["drops"]
    start, end = strict["drops"][0]
    inside = [c for c in strict["cut_points"] if start <= c < end]
    assert _near(strict["cut_points"], start, tol=1e-5) and len(inside) >= 25


def test_drops_mode_without_jump_falls_back_to_slow_pacing(tmp_path):
    flat = _drop_track(tmp_path / "flat.wav", drop=None, seconds=12.0)  # loudest = build-up hats
    result = analyze_beats(flat, mode="drops")
    assert result["drops"] == []
    gaps = _gaps(result["cut_points"][:-1])
    assert gaps and all(g >= 1.8 for g in gaps[1:])


def test_drops_mode_silent_audio(tmp_path):
    path = tmp_path / "silent.wav"
    sf.write(path, np.zeros(SR * 3, dtype=np.float32), SR)
    result = analyze_beats(str(path), mode="drops")
    assert result["drops"] == []
    assert result["cut_points"][0] == 0.0 and result["cut_points"][-1] == result["duration"]


def test_detect_drop_sections_requires_build_up():
    sr = 22050
    fps = sr / audio_analyzer.HOP_LENGTH
    loud_from_start = np.ones(int(20 * fps))
    assert audio_analyzer._detect_drop_sections(loud_from_start, sr, 20.0) == []
    step = np.concatenate([np.full(int(8 * fps), 0.1), np.ones(int(12 * fps))])
    drops = audio_analyzer._detect_drop_sections(step, sr, 20.0)
    assert len(drops) == 1 and abs(drops[0][0] - 8.0) < 0.05


def test_peak_levels_db_uses_max_abs_in_30ms_window():
    sr = 1000
    y = np.zeros(2000)
    y[1020] = -0.5  # inside +/-30 ms of t=1.0
    y[1100] = 1.0  # outside the window
    lv = audio_analyzer._peak_levels_db(y, sr, [1.0, 1.5])
    assert lv[0] == pytest.approx(20 * np.log10(0.5), abs=1e-6)
    assert lv[1] == audio_analyzer.LEVEL_FLOOR_DB  # digital silence is floored, not -inf


def test_drops_mode_default_level_gate_skips_quiet_hits_keeps_drop_cut(quiet_drop_track):
    result = analyze_beats(quiet_drop_track, mode="drops", debug=True)  # default -4 dBFS
    start, end = result["drops"][0]
    cuts = result["cut_points"]
    assert not any(0.0 < c < start - 0.01 for c in cuts)  # -6 dBFS build-up beats are skipped
    assert _near(cuts, start, tol=1e-5)  # the drop's first-beat hard cut is always kept
    inside = [c for c in cuts if start <= c < end]
    assert len(inside) >= 12 and np.median(_gaps(inside)) == pytest.approx(0.5, abs=0.05)  # kicks only
    rows = result["debug"]
    assert {r["reason"] for r in rows if not r["kept"]} >= {"quiet"}
    assert all(r["level_db"] < -4.0 for r in rows if r["reason"] == "quiet")
    assert all(r["level_db"] >= -4.0 for r in rows if r["kept"])


def test_drops_mode_hard_cut_skipped_when_quieter_than_level_gate(drop_track):
    result = analyze_beats(drop_track, mode="drops", min_level_db=0.0, debug=True)  # nothing is that loud
    start = result["drops"][0][0]
    assert result["cut_points"] == [0.0, result["duration"]]
    hard = [r for r in result["debug"] if r["time"] == pytest.approx(start)]
    assert hard and not hard[0]["kept"] and hard[0]["reason"] == "quiet"


def test_drops_mode_hard_cut_ignores_min_bass_and_min_energy(drop_track):
    result = analyze_beats(drop_track, mode="drops", min_bass=1.0, min_energy=1.0)
    start = result["drops"][0][0]
    assert _near(result["cut_points"], start, tol=1e-5)


def test_drops_mode_explicit_level_gate_checks_every_beat(drop_track):
    calm = analyze_beats(drop_track, mode="drops")
    every = analyze_beats(drop_track, mode="drops", min_level_db=-4.0, debug=True)
    start = every["drops"][0][0]
    calm_intro = [c for c in calm["cut_points"] if 0.0 < c < start - 0.1]
    intro = [c for c in every["cut_points"] if 0.0 < c < start - 0.1]
    assert len(intro) >= 2 * len(calm_intro)
    assert np.median(_gaps(intro)) == pytest.approx(0.5, abs=0.05)  # every beat at 120 BPM
    rows_intro = [r for r in every["debug"] if r["time"] < start - 0.1]
    assert len(rows_intro) >= 14  # all ~16 build-up beats are listed as candidates


def test_drops_mode_min_bass_checks_every_beat_and_drops_bassless_hits(drop_track):
    result = analyze_beats(drop_track, mode="drops", min_bass=0.3, debug=True)
    start, end = result["drops"][0]
    rows = result["debug"]
    intro_rows = [r for r in rows if r["time"] < start - 0.1]
    assert len(intro_rows) >= 14 and all(r["reason"] == "low bass" for r in intro_rows)
    cuts = result["cut_points"]
    assert not any(0.0 < c < start - 0.01 for c in cuts)
    inside = [c for c in cuts if start <= c < end]
    assert len(inside) >= 12 and np.median(_gaps(inside)) == pytest.approx(0.5, abs=0.05)  # kicks, not off-beat hats
    assert all(r["bass"] >= 0.3 for r in rows if r["kept"])


def _kick_hat_track(path, kicks, hats, seconds=6.0):
    """60 Hz kicks and 6 kHz hi-hat/vocal-like clicks at the given times, equal peak level."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    tk = np.arange(int(0.15 * SR)) / SR
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)
    n = int(0.03 * SR)
    hat = np.sin(2 * np.pi * 6000 * np.arange(n) / SR) * np.hanning(n)
    for t in kicks:
        i = int(t * SR)
        y[i:i + kick.size] += kick / np.abs(kick).max()
    for t in hats:
        i = int(t * SR)
        y[i:i + n] += hat
    sf.write(path, (0.9 * y / np.abs(y).max()).astype(np.float32), SR)
    return str(path)


KICKS = [0.5, 1.5, 2.5, 3.5, 4.5]
HATS = [1.0, 2.0, 3.0, 4.0, 5.0]


def test_spikes_target_bass_ignores_hats(tmp_path):
    path = _kick_hat_track(tmp_path / "kh.wav", KICKS, HATS)
    full = analyze_beats(path, mode="spikes")["cut_points"]
    assert all(_near(full, t) for t in KICKS) and all(_near(full, t) for t in HATS)
    bass = analyze_beats(path, mode="spikes", target="bass", debug=True)
    assert all(_near(bass["cut_points"], t) for t in KICKS)
    assert not any(_near(bass["cut_points"], t) for t in HATS)
    assert not any(_near([r["time"] for r in bass["debug"]], t) for t in HATS)  # not even candidates


def test_spikes_target_bass_onsets_use_stft_bins_not_mel(tmp_path, monkeypatch):
    path = _kick_hat_track(tmp_path / "kh.wav", KICKS, HATS)
    calls = []
    real_onset = audio_analyzer.librosa.onset.onset_strength

    def spy(*a, **kw):
        calls.append(kw)
        return real_onset(*a, **kw)

    def no_mel(*a, **kw):
        raise AssertionError("bass onsets must not use a mel filterbank")

    monkeypatch.setattr(audio_analyzer.librosa.onset, "onset_strength", spy)
    audio_analyzer._bass_onset_envelope(np.zeros(SR, dtype=np.float32), SR)  # warm-up path
    monkeypatch.setattr(audio_analyzer.librosa.filters, "mel", no_mel)
    monkeypatch.setattr(audio_analyzer.librosa.feature, "melspectrogram", no_mel)
    env = audio_analyzer._bass_onset_envelope(np.zeros(SR, dtype=np.float32), SR)
    assert env.size > 0 and "S" in calls[-1] and calls[-1].get("y") is None


def test_spikes_min_bass_drops_bassless_candidates(tmp_path):
    path = _kick_hat_track(tmp_path / "kh.wav", KICKS, HATS)
    result = analyze_beats(path, mode="spikes", min_bass=0.3, debug=True)
    assert all(_near(result["cut_points"], t) for t in KICKS)
    assert not any(_near(result["cut_points"], t) for t in HATS)
    hat_rows = [r for r in result["debug"] if any(abs(r["time"] - t) <= 0.06 for t in HATS)]
    assert hat_rows and all(r["reason"] == "low bass" and r["bass"] < 0.3 for r in hat_rows)


@pytest.mark.parametrize("kwargs", [{"target": "mid"}, {"min_bass": -0.1}, {"min_bass": 1.1}])
def test_rejects_invalid_target_and_min_bass(tmp_path, kwargs):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), **kwargs)


def test_spikes_mode_level_gate(tmp_path):
    path = _event_track(tmp_path / "a.wav", [(1.0, 1.0), (2.0, 0.3), (3.0, 1.0)])  # 0.3 ~ -10.5 dBFS
    default = analyze_beats(path, mode="spikes")["cut_points"]
    assert _near(default, 1.0) and _near(default, 3.0) and not _near(default, 2.0)
    loose = analyze_beats(path, mode="spikes", min_level_db=-20.0)["cut_points"]
    assert _near(loose, 2.0)


def test_beats_mode_without_level_gate_keeps_every_beat(tmp_path):
    path = _click_track(tmp_path / "a.wav", quiet_from=0.0, quiet_gain=0.1)  # every click ~ -20 dBFS
    rows = analyze_beats(path, debug=True)["debug"]
    assert rows and all(r["reason"] != "quiet" for r in rows)  # no -4.0 default in beats mode


def test_beats_mode_explicit_level_gate_drops_quiet_beats(tmp_path):
    path = _click_track(tmp_path / "a.wav", quiet_from=6.0, quiet_gain=0.1)  # loud then ~ -20 dBFS
    base = analyze_beats(path, debug=True)
    gated = analyze_beats(path, min_level_db=-10.0, debug=True)
    assert any(6.2 < t < 11.5 for t in base["cut_points"])
    interior = gated["cut_points"][1:-1]
    assert interior and all(t < 6.2 for t in interior)
    # The gate uses the same measurement as the debug Level(dB) column.
    assert [r["level_db"] for r in gated["debug"]] == [r["level_db"] for r in base["debug"]]
    for r in gated["debug"]:
        if r["level_db"] < -10.0:
            assert not r["kept"] and r["reason"] == "quiet"
        else:
            assert r["reason"] != "quiet"
    assert any(r["reason"] == "quiet" for r in gated["debug"])


def test_beats_mode_level_gate_threshold_matches_debug_level(tmp_path):
    path = _click_track(tmp_path / "a.wav", seconds=4.0)
    rows = analyze_beats(path, debug=True)["debug"]
    lowest = min(r["level_db"] for r in rows)  # debug rounds to 0.01 dB
    below = analyze_beats(path, min_level_db=lowest - 0.01, debug=True)["debug"]
    assert all(r["reason"] != "quiet" for r in below)
    above = analyze_beats(path, min_level_db=lowest + 0.01, debug=True)["debug"]
    assert [r["reason"] for r in above if r["level_db"] == lowest] == ["quiet"] * sum(
        r["level_db"] == lowest for r in rows)


def test_debug_rows_only_when_requested(tmp_path):
    path = _event_track(tmp_path / "a.wav", [(1.0, 1.0), (1.1, 0.5), (2.0, 0.05), (3.0, 1.0)])
    assert "debug" not in analyze_beats(path, mode="spikes")
    result = analyze_beats(path, mode="spikes", min_interval=0.25, min_level_db=-10.0, debug=True)
    rows = result["debug"]
    assert rows and set(rows[0]) == {"time", "gap", "level_db", "onset", "bass", "kept", "reason", "downbeat"}
    reasons = {r["reason"] for r in rows}
    assert "quiet" in reasons and "weaker neighbor" in reasons
    kept = [r["time"] for r in rows if r["kept"]]
    assert kept == result["cut_points"][1:-1]
    assert all(r["reason"] == "" for r in rows if r["kept"])


def test_debug_reports_too_close(tmp_path):
    path = _click_track(tmp_path / "a.wav", seconds=4.0)
    rows = analyze_beats(path, min_interval=0.9, debug=True)["debug"]
    assert any(r["reason"] == "too close" for r in rows)


def test_onsets_use_full_percussive_signal_and_bass_uses_stft(tmp_path, monkeypatch):
    """onset_strength sees only the full-band percussive signal; the bass band needs no mel filterbank."""
    path = _drop_track(tmp_path / "d.wav", seconds=6.0, drop=(3.0, 6.0))
    perc_out, onset_inputs = {}, []
    real_perc = audio_analyzer.librosa.effects.percussive
    real_onset = audio_analyzer.librosa.onset.onset_strength

    def spy_perc(y, **kw):
        perc_out["y"] = real_perc(y, **kw)
        return perc_out["y"]

    def spy_onset(*a, **kw):
        onset_inputs.append(kw.get("y"))
        return real_onset(*a, **kw)

    def no_mel(*a, **kw):
        raise AssertionError("mel filterbank must not be used for the bass band")

    monkeypatch.setattr(audio_analyzer.librosa.effects, "percussive", spy_perc)
    monkeypatch.setattr(audio_analyzer.librosa.onset, "onset_strength", spy_onset)
    analyze_beats(path, mode="drops", debug=True)
    assert onset_inputs and all(y is perc_out["y"] for y in onset_inputs)

    monkeypatch.setattr(audio_analyzer.librosa.filters, "mel", no_mel)
    monkeypatch.setattr(audio_analyzer.librosa.feature, "melspectrogram", no_mel)
    assert audio_analyzer._bass_band(np.zeros(SR, dtype=np.float32), SR).size > 0


def test_bass_band_isolates_20_to_150_hz():
    t = np.arange(SR * 2) / SR
    low = audio_analyzer._bass_band(np.sin(2 * np.pi * 60 * t).astype(np.float32), SR)
    high = audio_analyzer._bass_band(np.sin(2 * np.pi * 1000 * t).astype(np.float32), SR)
    assert np.median(low) > 100 * np.median(high)


def test_rejects_non_finite_min_level_db(tmp_path):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), min_level_db=float("nan"))


SNARES = [1.0, 2.0, 3.0, 4.0, 5.0]


def _kick_snare_track(path, snare_gain=1.0, seconds=6.0):
    """Full-scale 60 Hz kicks plus noise snares with a weak 60 Hz body (bass ~0.25)."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    tk = np.arange(int(0.15 * SR)) / SR
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)
    kick /= np.abs(kick).max()
    n = int(0.1 * SR)
    ts = np.arange(n) / SR
    noise = np.random.default_rng(0).uniform(-1, 1, n)
    snare = noise * np.exp(-ts * 30) + 0.3 * np.sin(2 * np.pi * 60 * ts) * np.exp(-ts * 25)
    snare = snare_gain * snare / np.abs(snare).max()
    for t in KICKS:
        i = int(t * SR)
        y[i:i + kick.size] += kick
    for t in SNARES:
        i = int(t * SR)
        y[i:i + n] += snare
    sf.write(path, (0.95 * y / np.abs(y).max()).astype(np.float32), SR)
    return str(path)


def _rows_near(rows, times):
    return [r for r in rows if any(abs(r["time"] - t) <= 0.06 for t in times)]


def test_spikes_snares_keeps_snare_band_candidates(tmp_path):
    path = _kick_snare_track(tmp_path / "ks.wav")
    off = analyze_beats(path, mode="spikes", min_bass=0.5, debug=True)
    assert all(_near(off["cut_points"], t) for t in KICKS)
    assert not any(_near(off["cut_points"], t) for t in SNARES)
    assert all(r["reason"] == "low bass" for r in _rows_near(off["debug"], SNARES))

    on = analyze_beats(path, mode="spikes", min_bass=0.5, snares=True, debug=True)
    assert all(_near(on["cut_points"], t) for t in KICKS + SNARES)
    snare_rows = _rows_near(on["debug"], SNARES)
    assert snare_rows and all(r["kept"] and r["reason"] == "snare" for r in snare_rows)
    assert all(0.18 <= r["bass"] <= 0.35 for r in snare_rows)
    kick_rows = _rows_near(on["debug"], KICKS)
    assert kick_rows and all(r["kept"] and r["reason"] == "" for r in kick_rows)  # kick rule unchanged


def test_spikes_snares_respects_snare_level_and_band(tmp_path):
    path = _kick_snare_track(tmp_path / "ks.wav", snare_gain=0.6)  # ~ -4.9 dBFS snares
    quiet = analyze_beats(path, mode="spikes", min_bass=0.5, min_level_db=-10.0, snares=True, debug=True)
    assert not any(_near(quiet["cut_points"], t) for t in SNARES)
    assert all(r["reason"] == "low bass" for r in _rows_near(quiet["debug"], SNARES))
    loud_path = _kick_snare_track(tmp_path / "ks2.wav")
    narrow = analyze_beats(loud_path, mode="spikes", min_bass=0.5, snares=True,
                           snare_bass_min=0.4, snare_bass_max=0.45)
    assert not any(_near(narrow["cut_points"], t) for t in SNARES)


def test_snares_ignored_outside_spikes_mode(tmp_path):
    path = _kick_snare_track(tmp_path / "ks.wav")
    rows = analyze_beats(path, mode="drops", min_bass=0.5, snares=True, debug=True)["debug"]
    assert not any(r["reason"] == "snare" for r in rows)


def test_gate_snare_rule_unit():
    from src.audio_analyzer import _Candidate, _gate

    rule = (-2.0, 0.18, 0.35)
    kick = _Candidate(time=1.0, level_db=-3.0, bass=0.6, onset=1.0)
    snare = _Candidate(time=2.0, level_db=-1.0, bass=0.25, onset=1.0)
    soft_snare = _Candidate(time=3.0, level_db=-2.5, bass=0.25, onset=1.0)
    thin = _Candidate(time=4.0, level_db=-1.0, bass=0.1, onset=1.0)
    weak = _Candidate(time=5.0, level_db=-1.0, bass=0.25, onset=0.05)
    cands = [kick, snare, soft_snare, thin, weak]
    _gate(cands, 0.1, 0.5, -4.0, rule)
    assert kick.reason is None and kick.tag is None
    assert snare.reason is None and snare.tag == "snare"
    assert soft_snare.reason == "low bass" and thin.reason == "low bass"
    assert weak.reason == "low energy"


@pytest.mark.parametrize("kwargs", [{"snare_min_db": float("nan")}, {"snare_bass_min": -0.1},
                                    {"snare_bass_max": 1.1}, {"snare_bass_min": 0.5, "snare_bass_max": 0.4}])
def test_rejects_invalid_snare_params(tmp_path, kwargs):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), mode="spikes", snares=True, **kwargs)


DOUBLE_KICKS = [0.5, 1.5, 1.65, 2.5, 3.5, 4.5]  # 1.5/1.65 is a double hit (0.15 s apart)


def test_spikes_double_hit_keeps_close_kick_pair(tmp_path):
    path = _kick_hat_track(tmp_path / "dk.wav", DOUBLE_KICKS, [])
    base = dict(mode="spikes", min_bass=0.3, min_interval=0.25, debug=True)
    off = analyze_beats(path, **base)
    assert sum(_near(off["cut_points"], t) for t in (1.5, 1.65)) == 1
    assert any(r["reason"] == "weaker neighbor" for r in off["debug"])
    assert not any(r["reason"] == "double hit" for r in off["debug"])

    on = analyze_beats(path, double_hit_interval=0.1, **base)
    assert all(_near(on["cut_points"], t) for t in DOUBLE_KICKS)
    tagged = [r for r in on["debug"] if r["reason"] == "double hit"]
    assert len(tagged) == 1 and tagged[0]["kept"] and abs(tagged[0]["time"] - 1.65) <= 0.06
    first = next(r for r in on["debug"] if abs(r["time"] - 1.5) <= 0.06)
    assert first["kept"] and first["reason"] == ""

    too_tight = analyze_beats(path, double_hit_interval=0.2, **base)  # gap 0.15 < 0.2
    assert sum(_near(too_tight["cut_points"], t) for t in (1.5, 1.65)) == 1


def test_double_hit_default_equals_min_interval(tmp_path):
    path = _kick_hat_track(tmp_path / "dk.wav", DOUBLE_KICKS, [])
    base = dict(mode="spikes", min_bass=0.3, min_interval=0.25)
    assert analyze_beats(path, **base)["cut_points"] == \
        analyze_beats(path, double_hit_interval=0.25, **base)["cut_points"]


def test_suppress_weaker_peaks_double_hit_rules():
    nms = audio_analyzer._suppress_weaker_peaks
    times = np.array([1.0, 1.15])
    strengths = np.array([1.0, 0.9])
    assert nms(times, strengths, 0.25).tolist() == [1.0]
    both = np.array([True, True])
    assert nms(times, strengths, 0.25, kicks=both, double_hit_interval=0.1).tolist() == [1.0, 1.15]
    assert nms(times, strengths, 0.25, kicks=both, double_hit_interval=0.2).tolist() == [1.0]
    # a non-kick (e.g. snare) never forms a double hit
    for mask in ([True, False], [False, True]):
        assert nms(times, strengths, 0.25, kicks=np.array(mask), double_hit_interval=0.1).tolist() == [1.0]
    # each kick pairs at most once: a roll of three keeps only one pair
    roll = np.array([1.0, 1.15, 1.30])
    kept = nms(roll, np.array([1.0, 0.9, 0.8]), 0.25, kicks=np.ones(3, bool), double_hit_interval=0.1)
    assert kept.tolist() == [1.0, 1.15]


@pytest.mark.parametrize("value", [-0.1, float("nan")])
def test_rejects_invalid_double_hit_interval(tmp_path, value):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), mode="spikes", double_hit_interval=value)


TIMED_KICKS = [0.5, 0.85, 1.5, 2.5, 3.5, 4.5]  # 0.5 -> 0.85 is a 0.35 s kick grid
TIMED_SNARES = [0.68, 1.68, 2.68]  # 0.18 s after a kick, closer than min_interval
LATE_SNARE = 3.85  # 0.35 s after a kick: outside the timing window


def _kick_noise_track(path, kicks, snares, snare_gain=0.5, seconds=6.0):
    """Full-scale 60 Hz kicks plus bassless noise snares (about -6 dBFS)."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    tk = np.arange(int(0.12 * SR)) / SR
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)
    kick /= np.abs(kick).max()
    n = int(0.08 * SR)
    ts = np.arange(n) / SR
    snare = np.random.default_rng(1).uniform(-1, 1, n) * np.exp(-ts * 40)
    snare = snare_gain * snare / np.abs(snare).max()
    for t in kicks:
        i = int(t * SR)
        y[i:i + kick.size] += kick
    for t in snares:
        i = int(t * SR)
        y[i:i + n] += snare
    sf.write(path, (0.95 * y / np.abs(y).max()).astype(np.float32), SR)
    return str(path)


TIMED = dict(mode="spikes", min_bass=0.5, min_level_db=-8.0, min_interval=0.3, debug=True)


def test_timed_snares_bypass_min_interval_and_keep_next_kick(tmp_path):
    path = _kick_noise_track(tmp_path / "kn.wav", TIMED_KICKS, TIMED_SNARES + [LATE_SNARE])
    off = analyze_beats(path, **TIMED)
    assert all(_near(off["cut_points"], t) for t in TIMED_KICKS)
    assert not any(_near(off["cut_points"], t, tol=0.04) for t in TIMED_SNARES + [LATE_SNARE])

    on = analyze_beats(path, snares=True, snare_min_db=-10.0, **TIMED)
    cuts = on["cut_points"]
    assert all(_near(cuts, t) for t in TIMED_KICKS)  # 0.85 kick survives the 0.68 snare
    assert all(_near(cuts, t, tol=0.04) for t in TIMED_SNARES)
    assert not _near(cuts, LATE_SNARE, tol=0.04)
    tagged = [r for r in on["debug"] if r["reason"] == "snare after kick"]
    assert len(tagged) == len(TIMED_SNARES) and all(r["kept"] for r in tagged)
    assert all(r["bass"] < 0.18 for r in tagged)  # bass is ignored for timing snares


def test_timed_snares_respect_level_window_and_exact_min_interval(tmp_path):
    path = _kick_noise_track(tmp_path / "kn.wav", TIMED_KICKS, TIMED_SNARES)
    loud_only = analyze_beats(path, snares=True, snare_min_db=-2.0, **TIMED)
    assert not any(r["reason"] == "snare after kick" for r in loud_only["debug"])
    narrow = analyze_beats(path, snares=True, snare_min_db=-10.0, snare_after_min=0.25,
                           snare_after_max=0.3, **TIMED)
    assert not any(r["reason"] == "snare after kick" for r in narrow["debug"])
    zero = analyze_beats(path, snares=True, snare_min_db=-10.0, **{**TIMED, "min_interval": 0.0})
    assert all(_near(zero["cut_points"], t) for t in TIMED_KICKS)
    assert all(_near(zero["cut_points"], t, tol=0.04) for t in TIMED_SNARES)
    gaps = np.diff(zero["cut_points"])
    assert (gaps > 0).all()


def test_add_timed_snares_unit():
    from src.audio_analyzer import _Candidate, _add_timed_snares

    def cand(t, reason=None, tag=None, level=-5.0, onset=0.5):
        c = _Candidate(time=t, level_db=level, onset=onset, reason=reason, tag=tag)
        c.cut_time = t
        return c

    kick = cand(1.0)
    dbl = cand(2.0, tag="double hit")
    weak, strong = cand(1.15, "low bass", onset=0.3), cand(1.2, "weaker neighbor", onset=0.9)
    quiet = cand(2.18, "quiet", level=-12.0)
    energy = cand(2.2, "low energy")
    bass_snare = cand(3.0, tag="snare")
    after_bass_snare = cand(3.18, "low bass")
    cands = [kick, dbl, weak, strong, quiet, energy, bass_snare, after_bass_snare]
    cuts = _add_timed_snares(cands, [0.0, 1.0, 2.0, 3.0, 5.0], 5.0, 0.14, 0.23, -6.0)
    assert cuts == [0.0, 1.0, 1.2, 2.0, 3.0, 5.0]
    assert strong.tag == "snare after kick" and strong.reason is None
    assert weak.reason == "low bass" and quiet.reason == "quiet" and energy.reason == "low energy"
    assert after_bass_snare.reason == "low bass"  # only kicks anchor timing snares


@pytest.mark.parametrize("kwargs", [{"snare_after_min": -0.1}, {"snare_after_max": float("nan")},
                                    {"snare_after_min": 0.3, "snare_after_max": 0.2}])
def test_rejects_invalid_snare_after(tmp_path, kwargs):
    with pytest.raises(ValueError):
        analyze_beats(_click_track(tmp_path / "a.wav", seconds=2.0), mode="spikes", snares=True, **kwargs)
