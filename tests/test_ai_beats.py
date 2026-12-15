import sys
import types

import numpy as np
import pytest
import soundfile as sf

from src.ai import MissingDependencyError
from src.ai import beat_tracking
from src.audio_analyzer import _estimate_downbeats, analyze_beats

SR = 22050


def _accent_track(path, bpm=120.0, seconds=10.0, bar=4, phase=1):
    """Clicks on every beat; every ``bar``-th beat (starting at ``phase``) is a loud 60 Hz kick."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    n = int(0.02 * SR)
    click = np.sin(2 * np.pi * 1000 * np.arange(n) / SR) * np.hanning(n)
    tk = np.arange(int(0.12 * SR)) / SR
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)
    times = np.arange(0.0, seconds - 0.2, 60.0 / bpm)
    for i, t in enumerate(times):
        j = int(t * SR)
        y[j:j + n] += 0.3 * click
        if i % bar == phase:
            y[j:j + kick.size] += kick
    sf.write(str(path), 0.9 * y / np.abs(y).max(), SR)
    return str(path), times


def test_librosa_tracker_returns_none_and_bad_name_raises():
    assert beat_tracking.track("x.wav", "librosa") is None
    with pytest.raises(ValueError):
        beat_tracking.track("x.wav", "aubio")


def test_beatthis_without_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "beat_this", None)
    monkeypatch.setitem(sys.modules, "beat_this.inference", None)
    with pytest.raises(MissingDependencyError, match="requirements-ai.txt"):
        beat_tracking.track("x.wav", "beatthis")


def test_madmom_without_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "madmom", None)
    monkeypatch.setitem(sys.modules, "madmom.features", None)
    monkeypatch.setitem(sys.modules, "madmom.features.downbeats", None)
    with pytest.raises(MissingDependencyError, match="madmom"):
        beat_tracking.track("x.wav", "madmom")


def test_beatthis_with_fake_model(tmp_path, monkeypatch):
    sf.write(str(tmp_path / "s.wav"), np.zeros(SR), SR)
    seen = {}

    class FakeAudio2Beats:
        def __init__(self, checkpoint_path, device, dbn):
            seen.update(checkpoint=checkpoint_path, device=device, dbn=dbn)

        def __call__(self, signal, sr):
            seen["sr"] = sr
            return np.array([1.0, 0.5, 1.5, 2.0]), np.array([0.5, 2.0])

    fake = types.ModuleType("beat_this.inference")
    fake.Audio2Beats = FakeAudio2Beats
    monkeypatch.setitem(sys.modules, "beat_this", types.ModuleType("beat_this"))
    monkeypatch.setitem(sys.modules, "beat_this.inference", fake)
    r = beat_tracking.track(str(tmp_path / "s.wav"), "beatthis")
    assert r == {"bpm": 120.0, "beats": [0.5, 1.0, 1.5, 2.0], "downbeats": [0.5, 2.0], "tracker": "beatthis"}
    assert seen == {"checkpoint": "final0", "device": "cpu", "dbn": False, "sr": SR}


def test_madmom_with_fake_model(monkeypatch):
    class RNN:
        def __call__(self, path):
            return "act"

    class DBN:
        def __init__(self, beats_per_bar, fps):
            assert beats_per_bar == [3, 4] and fps == 100

        def __call__(self, act):
            return np.array([[0.4, 1], [0.8, 2], [1.2, 3], [1.6, 4], [2.0, 1]])

    fake = types.ModuleType("madmom.features.downbeats")
    fake.RNNDownBeatProcessor, fake.DBNDownBeatTrackingProcessor = RNN, DBN
    for name in ("madmom", "madmom.features"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "madmom.features.downbeats", fake)
    r = beat_tracking.track("x.wav", "madmom")
    assert r["beats"] == [0.4, 0.8, 1.2, 1.6, 2.0] and r["downbeats"] == [0.4, 2.0]
    assert r["bpm"] == pytest.approx(150.0) and r["tracker"] == "madmom"


def test_tracker_with_no_beats():
    assert beat_tracking._result([], [], "x") == {"bpm": 0.0, "beats": [], "downbeats": [], "tracker": "x"}


def test_external_beats_replace_librosa_in_beats_mode(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    beats = {"bpm": 100.0, "beats": [1.0, 2.0, 3.0, 4.0, 5.0], "downbeats": [1.0, 5.0], "tracker": "beatthis"}
    r = analyze_beats(path, beats=beats, debug=True)
    assert r["cut_points"][1:-1] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert r["bpm"] == 100.0 and r["beat_tracker"] == "beatthis" and r["downbeats"] == [1.0, 5.0]
    assert [row["downbeat"] for row in r["debug"]] == [True, False, False, False, True]


def test_external_beats_without_bpm_use_median_period(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    r = analyze_beats(path, beats={"beats": [1.0, 1.5, 2.0, 2.5], "downbeats": [1.0]})
    assert r["bpm"] == 120.0 and r["beat_tracker"] == "external"


def test_cut_on_downbeats_external(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    beats = {"bpm": 120.0, "beats": list(np.arange(0.5, 9.0, 0.5)), "downbeats": [0.5, 2.5, 4.5, 6.5, 8.5]}
    r = analyze_beats(path, beats=beats, cut_on="downbeats")
    assert r["cut_points"][1:-1] == [0.5, 2.5, 4.5, 6.5, 8.5]
    r2 = analyze_beats(path, beats=beats, cut_on="downbeats", beat_step=2)
    assert r2["cut_points"][1:-1] == [0.5, 4.5, 8.5]


def test_cut_on_downbeats_external_respects_offset_and_min_interval(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    beats = {"bpm": 120.0, "beats": [1.0, 1.5, 2.0], "downbeats": [1.0, 1.1, 3.0]}
    r = analyze_beats(path, beats=beats, cut_on="downbeats", min_interval=0.5, beat_offset=-0.05)
    assert r["cut_points"][1:-1] == [0.95, 2.95]


def test_librosa_downbeat_estimate_finds_accented_beats(tmp_path):
    path, times = _accent_track(tmp_path / "a.wav", phase=1)
    r = analyze_beats(path, cut_on="downbeats", debug=True)
    accented = times[1::4]
    assert len(r["downbeats"]) >= len(accented) - 1
    for d in r["downbeats"]:
        assert np.min(np.abs(accented - d)) < 0.06
    interior = r["cut_points"][1:-1]
    assert interior and all(np.min(np.abs(accented - c)) < 0.06 for c in interior)
    assert r["beat_tracker"] == "librosa"


def test_downbeats_not_estimated_without_debug(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav")
    r = analyze_beats(path)
    assert r["downbeats"] == [] and len(r["beats"]) > 10


def test_estimate_downbeats_edge_cases():
    onset = np.ones(100)
    assert _estimate_downbeats(np.zeros(0), onset, onset, SR).size == 0
    np.testing.assert_allclose(_estimate_downbeats(np.array([0.1, 0.6]), onset, onset, SR), [0.1])
    # flat weights: earliest phase wins
    beats = np.arange(8) * 0.1
    np.testing.assert_allclose(_estimate_downbeats(beats, np.ones(1000), np.ones(1000), SR), [0.0, 0.4])


def test_spikes_mode_marks_external_downbeats(tmp_path):
    path, times = _accent_track(tmp_path / "a.wav")
    beats = {"bpm": 120.0, "beats": times.tolist(), "downbeats": times[1::4].tolist(), "tracker": "beatthis"}
    r = analyze_beats(path, mode="spikes", beats=beats, debug=True, min_level_db=-40)
    assert r["downbeats"] == [round(t, 6) for t in times[1::4]]
    marked = [row["time"] for row in r["debug"] if row["downbeat"]]
    assert marked and all(np.min(np.abs(times[1::4] - t)) <= 0.07 for t in marked)


def test_invalid_cut_on(tmp_path):
    path, _ = _accent_track(tmp_path / "a.wav", seconds=2.0)
    with pytest.raises(ValueError):
        analyze_beats(path, cut_on="bars")
