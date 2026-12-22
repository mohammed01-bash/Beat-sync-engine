"""--skip-doubles: one cut for a pickup kick + snare, or for a repeated kick; rolls stay."""

import numpy as np
import pytest
import soundfile as sf

from main import parse_args
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats

K, S, H, KS, KH = {"kick"}, {"snare"}, {"hat"}, {"kick", "snare"}, {"kick", "hat"}
BOTH = ["pickup", "repeat"]


def _drop(times, labels, which=BOTH):
    return {round(times[i], 3): w for i, w in dh.doubled_kicks(times, labels, which).items()}


def test_pickup_drops_the_kick_and_keeps_the_snare():
    assert _drop([1.0, 1.14, 2.0], [K, S, K]) == {1.0: "pickup"}
    assert _drop([1.0, 1.14, 2.0], [KH, KS, K]) == {1.0: "pickup"}


@pytest.mark.parametrize("times, labels", [
    ([1.0, 1.14], [KS, KS]),  # the first is a snare too
    ([1.0, 1.21], [K, S]),  # too far apart
    ([0.85, 1.0, 1.14], [S, K, S]),  # another cut close before
    ([1.0, 1.14, 1.30], [K, S, K]),  # another cut close after
    ([1.0, 1.14], [K, K]), ([1.0, 1.14], [H, S]),
    ([1.0, 1.13, 1.26, 1.39], [K, S, K, S]),  # a roll
])
def test_pickup_leaves_everything_else(times, labels):
    assert _drop(times, labels, ["pickup"]) == {}


def test_repeat_drops_the_second_kick():
    assert _drop([1.0, 1.28, 1.55], [KH, K, S], ["repeat"]) == {1.28: "repeat"}
    assert _drop([1.0, 1.2], [KS, K]) == {1.2: "repeat"}
    assert _drop([1.0, 1.3, 1.6, 1.9], [K] * 4) == {1.3: "repeat", 1.9: "repeat"}  # after a kept kick only


@pytest.mark.parametrize("times, labels", [
    ([1.0, 1.28], [K, KS]), ([1.0, 1.34], [K, K]), ([1.0, 1.15], [K, K]), ([1.0, 1.28], [S, K]),
    ([0.7, 0.85, 1.0, 1.25], [K, K, K, S]),
    ([0.75, 1.0, 1.15, 1.3], [K, K, K, K]),  # starts a roll
])
def test_repeat_leaves_everything_else(times, labels):
    assert _drop(times, labels, ["repeat"]) == {}


def test_each_option_only_does_its_own():
    t, k = [1.0, 1.14, 2.0, 2.28], [K, S, K, K]
    assert _drop(t, k, ["pickup"]) == {1.0: "pickup"} and _drop(t, k, ["repeat"]) == {2.28: "repeat"}
    assert _drop(t, k) == {1.0: "pickup", 2.28: "repeat"}
    assert _drop([], []) == {}


def test_flag_values():
    base = ["--audio", "a", "--dry-run", "--auto"]
    assert parse_args(base).skip_doubles is None
    assert parse_args(base + ["--skip-doubles", "repeat, pickup"]).skip_doubles == "pickup,repeat"
    assert parse_args(base + ["--skip-doubles", "off"]).skip_doubles is None
    with pytest.raises(SystemExit):
        parse_args(base + ["--skip-doubles", "kick"])


def test_analyzer_drops_repeated_kicks(tmp_path):
    sr = 22050
    y = np.random.default_rng(0).normal(0, 1e-5, 6 * sr)
    t = np.arange(int(0.1 * sr)) / sr
    times = [1.0, 2.0, 2.28, 3.0, 4.0]
    for h in times:
        i = int(h * sr)
        y[i:i + t.size] += np.sin(2 * np.pi * 60 * t) * np.exp(-t * 40)
    noise = np.diff(np.random.default_rng(1).uniform(-1, 1, t.size + 2), 2)
    for h in (0.5, 1.5, 3.5, 4.5, 5.0, 5.5):  # hats, so the kicks' click is not the brightest sound
        i = int(h * sr)
        y[i:i + t.size] += 0.7 * noise / np.abs(noise).max() * np.exp(-t * 60)
    sf.write(tmp_path / "a.wav", y, sr, subtype="FLOAT")
    kw = dict(mode="spikes", min_level_db=-5.0, min_interval=0.0, drum_hits=dh.classify(y, sr),
              hit_types=["kick", "snare"], debug=True)
    path = str(tmp_path / "a.wav")
    assert analyze_beats(path, **kw)["cut_points"][1:-1] == pytest.approx(times, abs=0.03)
    out = analyze_beats(path, skip_doubles=["repeat"], **kw)
    assert out["cut_points"][1:-1] == pytest.approx([1.0, 2.0, 3.0, 4.0], abs=0.03)
    assert [r["reason"] for r in out["debug"] if r["reason"] == "repeat"] == ["repeat"]
