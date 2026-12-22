"""--steady-hits: steady loud hits without a kick/snare label get cuts where nothing else does."""

import numpy as np
import pytest
import soundfile as sf

from main import parse_args
from src import auto_settings as auto
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats

SR = 22050


def _series(times, levels, plain=None, cuts=(), duration=10.0, gate=-5.0):
    out = dh.steady_hits(times, levels, [True] * len(times) if plain is None else plain, cuts, duration, gate)
    return [[round(times[i], 3) for i in s] for s in out]


STEP = [1.0, 2.0, 3.0, 4.0, 5.0]


def test_steady_loud_hits_make_a_series():
    assert _series(STEP, [-5.0] * 5) == [STEP]


@pytest.mark.parametrize("times, levels", [
    (STEP[:4], [-5.0] * 4),  # too few
    ([1.0, 2.0, 3.2, 4.0, 5.0], [-5.0] * 5),  # not even
    ([1.0, 1.4, 1.8, 2.2, 2.6, 3.0], [-5.0] * 6),  # closer than 0.5 s
    (STEP, [-10.5] * 5),  # quiet
    ([0.1 * k for k in range(1, 70)], [-7.0] * 69),  # a fast hat pattern: nothing stands out
])
def test_everything_else_is_left_alone(times, levels):
    assert _series(times, levels) == []


def test_hits_must_stand_out_from_the_others_around_them():
    times = sorted(STEP + [t + 0.3 for t in STEP])
    assert _series(times, [-5.0, -15.0] * 5) == [STEP]
    assert _series(times, [-5.0, -10.0] * 5) == []


def test_only_in_a_stretch_without_cuts():
    assert _series(STEP, [-5.0] * 5, cuts=[2.4]) == []
    assert _series(STEP, [-5.0] * 5, cuts=[0.5, 5.6]) == [STEP]


def test_kick_and_snare_labels_are_not_steps():
    assert _series(STEP, [-5.0] * 5, plain=[True, True, False, True, True]) == []


def test_one_weaker_real_hit_is_bridged_but_never_an_empty_step():
    six = STEP + [6.0]
    assert _series(six, [-5.0, -5.0, -17.0, -5.0, -5.0, -5.0]) == [six]
    assert _series(six, [-5.0, -5.0, -30.0, -5.0, -5.0, -5.0]) == []  # much too weak
    assert _series([1.0, 2.0, 4.0, 5.0, 6.0], [-5.0] * 5) == []  # nothing at 3.0
    seven = six + [7.0]
    assert _series(seven, [-5.0] * 5 + [-17.0, -5.0]) == [seven]
    assert _series(seven + [8.0], [-5.0] * 5 + [-17.0, -17.0, -5.0]) == [STEP]  # two weak ones end it


def _song(tmp_path):
    """Hats every 0.8 s, then kicks."""
    rng = np.random.default_rng(0)
    y = rng.normal(0, 1e-5, 10 * SR)
    t = np.arange(int(0.1 * SR)) / SR
    hat = np.diff(rng.uniform(-1, 1, t.size + 2), 2)
    hat = 0.7 * hat / np.abs(hat).max() * np.exp(-t * 60)
    for k in range(6):
        i = int((0.8 + 0.8 * k) * SR)
        y[i:i + t.size] += hat
    for k in range(6):
        i = int((6.5 + 0.5 * k) * SR)
        y[i:i + t.size] += 1.1 * np.sin(2 * np.pi * 60 * t) * np.exp(-t * 25)
    sf.write(tmp_path / "a.wav", y, SR, subtype="FLOAT")
    return str(tmp_path / "a.wav"), dh.classify(y, SR)


def test_analyzer_cuts_on_the_steady_hits(tmp_path):
    path, hits = _song(tmp_path)
    kw = dict(mode="spikes", min_level_db=-5.0, min_interval=0.0, drum_hits=hits, debug=True)
    off = analyze_beats(path, hit_types=["kick", "snare"], **kw)
    on = analyze_beats(path, hit_types=["kick", "snare"], steady_hits=True, **kw)
    expected = [0.8 + 0.8 * k for k in range(6)]
    assert "steady_hits" not in off and off["cut_points"][1] == pytest.approx(6.5, abs=0.03)
    assert on["cut_points"][1:7] == pytest.approx(expected, abs=0.03)
    assert on["cut_points"][7:] == off["cut_points"][1:]
    assert on["steady_hits"][0] == pytest.approx(expected, abs=0.03)
    assert [r["reason"] for r in on["debug"] if r["kept"]][:6] == ["steady"] * 6
    # kicks only: the user did not ask for anything but kicks
    assert "steady_hits" not in analyze_beats(path, hit_types=["kick"], steady_hits=True, **kw)


def test_on_with_auto_in_spikes_mode_only():
    assert parse_args(["--audio", "a", "--dry-run"]).steady_hits is False
    spikes = {c.dest: c.value for c in auto.adaptive_choices(hits=True, mode="spikes")}
    assert spikes["steady_hits"] is True
    assert "steady_hits" not in {c.dest for c in auto.adaptive_choices(hits=True, mode="beats")}
    row = [c for c in auto.adaptive_choices({"steady_hits"}, {"steady_hits": False}, True, "spikes") if c.dest == "steady_hits"]
    assert row[0].overridden and row[0].user_value is False
