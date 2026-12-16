"""--min-grid-step: coarsen --subdivide when the grid would be too fine; tools/compare_cuts.py helpers."""

import numpy as np
import pytest

import main as cli
from main import parse_args
from src.audio_analyzer import _coarsen_subdivide, analyze_beats
from tests.test_drum_hits import _hits, _song
from tools import compare_cuts as cc

BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


@pytest.mark.parametrize("period, n, step, expected", [
    (0.68, 4, 0.2, 2),    # half-time 88 BPM: 16ths 0.17 s -> 8ths
    (0.88, 4, 0.2, 4),    # 68 BPM: 16ths 0.22 s stay
    (0.68, 4, 0.4, 1),    # even 8ths too fine -> beats only
    (0.5, 6, 0.15, 3),    # largest divisor, not just halving
    (0.5, 3, 0.2, 1),     # 3 has no divisor 2
    (0.68, 4, 0.0, 4),    # off
    (0.68, 1, 0.2, 1),
])
def test_coarsen_subdivide(period, n, step, expected):
    assert _coarsen_subdivide(np.arange(10) * period, n, step) == expected


def test_coarsen_needs_two_points():
    assert _coarsen_subdivide(np.array([1.0]), 4, 0.5) == 4


def _beats(times):
    return {"bpm": 88.0, "beats": list(times), "downbeats": [], "tracker": "beatthis"}


def test_analysis_uses_the_coarser_grid(tmp_path):
    grid = [0.5 + 0.68 * k for k in range(6)]
    off = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, debug=True)
    on = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, min_grid_step=0.2, debug=True)
    assert len(off["debug"]) == 21 and len(on["debug"]) == 11
    assert on["subdivide"] == 2 and on["grid_step"] == {"requested": 4, "used": 2, "min_step": 0.2, "step": 0.34}
    assert "grid_step" not in off


def test_slow_grid_is_unchanged(tmp_path):
    grid = [0.2 + 0.88 * k for k in range(5)]
    a = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, debug=True)
    b = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, min_grid_step=0.2, debug=True)
    assert a["cut_points"] == b["cut_points"] and b["grid_step"]["used"] == 4


def test_odd_sixteenth_hits_are_not_cut_on_a_coarsened_grid(tmp_path):
    grid = [0.5 + 0.68 * k for k in range(6)]
    hits = _hits([0.5, 0.67, 0.84, 1.18], [{"kick"}] * 4)  # beat, +1, +2, beat
    a = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, drum_hits=hits, hit_types=["kick"])
    b = analyze_beats(_song(tmp_path), beats=_beats(grid), subdivide=4, drum_hits=hits, hit_types=["kick"],
                      min_grid_step=0.2)
    assert a["cut_points"][1:-1] == [0.5, 0.67, 0.84, 1.18]
    assert b["cut_points"][1:-1] == [0.5, 0.84, 1.18]


@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf")])
def test_invalid(tmp_path, bad):
    with pytest.raises(ValueError):
        analyze_beats(_song(tmp_path), beats=_beats([0.5, 1.0]), min_grid_step=bad)


def test_cli_default_off_and_not_forwarded():
    a = parse_args(BASE)
    assert a.min_grid_step == 0.0 and "min_grid_step" not in cli.analyzer_kwargs(a)
    a = parse_args(BASE + ["--min-grid-step", "0.2"])
    assert cli.analyzer_kwargs(a)["min_grid_step"] == 0.2


@pytest.mark.parametrize("bad", [["--min-grid-step", "-1"], ["--min-grid-step", "nan"]])
def test_cli_rejects(bad):
    with pytest.raises(SystemExit):
        parse_args(BASE + bad)


def test_debug_summary_line():
    lines = cli.adaptive_summary({"grid_step": {"requested": 4, "used": 2, "min_step": 0.2, "step": 0.34}})
    assert lines == ["Grid: --subdivide 4 -> 2 (step 0.340 s, --min-grid-step 0.2 s)"]
    lines = cli.adaptive_summary({"grid_step": {"requested": 4, "used": 4, "min_step": 0.2, "step": 0.22}})
    assert lines == ["Grid: --subdivide 4 kept (step 0.220 s, --min-grid-step 0.2 s)"]


# ---- tools/compare_cuts.py --------------------------------------------------------------------------

def test_match_is_one_to_one_closest_first():
    pairs, extra, missed = cc.match([1.0, 2.0, 3.0], [1.04, 1.01, 2.2, 3.05], 0.05)
    assert pairs == [(0, 1), (2, 3)] and extra == [0, 2] and missed == [1]
    assert cc.match([], [1.0], 0.05) == ([], [0], [])


def test_prf():
    assert cc.prf(31, 31, 47) == pytest.approx({"precision": 1.0, "recall": 31 / 47, "f1": 62 / 78})
    assert cc.prf(0, 0, 5) == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


def test_kept_hits_remove_lead_and_offset():
    an = {"fps": 30, "debug": [
        {"time": 0.9, "kept": True, "lead": 2, "snap_ms": 10.0},
        {"time": 1.5, "kept": False, "reason": "no hit"},
        {"time": 2.0, "kept": True}]}
    cuts = cc.kept_hits(an, -0.05)
    assert [round(c["hit"], 4) for c in cuts] == [round(0.9 + 2 / 30 + 0.05, 4), 2.05]
    assert round(cuts[0]["grid"], 4) == round(cuts[0]["hit"] - 0.01, 4)


def test_position_names():
    f = cc.Features.__new__(cc.Features)
    f.beats, f.downbeats, f.period = np.array([1.0, 2.0, 3.0]), np.array([1.0]), 1.0
    assert [f.position(t) for t in (1.0, 1.25, 1.5, 1.74, 2.0, 2.98, 0.2)] == ["DB", "+1", "+2", "+3", "B", "B", "pre"]
